#!/usr/bin/env python3
"""Deploy Tinsel to a Fly.io Sprites 2 Sprite.

Zero dependencies: only the Python 3 standard library.
Usage:
    SPRITES_TOKEN=fm2_... python3 deploy/deploy.py --repo owner/repo

The script:
  1. creates (or reuses) a Sprite named tinsel,
  2. uploads the app/ folder as a small tarball,
  3. registers the http service on port 8080 with the operator key,
  4. makes the Sprite URL public (unless --private),
  5. configures the OpenRouter managed connector and scopes connector policies
     to the Sprite's name prefix,
  6. waits for /api/health and prints the live URL and operator key.

Provider keys never touch this script or the Sprite. Only SPRITES_TOKEN is used,
to call the Sprites control-plane API.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import secrets
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any


API_BASE = os.environ.get("SPRITES_API_BASE", "https://api.sprites.dev/v1").rstrip("/")
API_VERSION = "2026-12-01"
SPRITE_LABEL = "tinsel-agent"
APP_DIR = "/home/sprite/tinsel"
APP_TARBALL = "/tmp/tinsel-app.tar.gz"
APP_TARBALL_MAX = 15 * 1024 * 1024
GITHUB_ALLOWED = ["/user", "/repos/*", "/issues", "/issues/*"]
OPENROUTER_ALLOWED = ["/v1/chat/completions", "/v1/models"]

_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SPRITE_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")


class DeployError(RuntimeError):
    pass


def normalize_repo(value: str) -> str | None:
    text = value.strip()
    text = re.sub(r"^https?://(?:www\.)?github\.com/", "", text, flags=re.IGNORECASE)
    text = text.split("?", 1)[0].split("#", 1)[0].rstrip("/")
    if text.lower().endswith(".git"):
        text = text[:-4]
    if not _REPO_RE.fullmatch(text):
        return None
    owner, name = text.split("/", 1)
    if owner in {".", ".."} or name in {".", ".."} or len(text) > 140:
        return None
    return f"{owner}/{name}"


def _error_message(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace").strip()
    if not text:
        return ""
    try:
        data = json.loads(text)
    except ValueError:
        return text[:400]
    if isinstance(data, dict):
        err = data.get("error")
        if isinstance(err, dict):
            return str(err.get("message") or err.get("code") or text[:400])
        if isinstance(err, str):
            return err
        if data.get("message"):
            return str(data["message"])
    return text[:400]


def api_request(
    token: str,
    method: str,
    path: str,
    payload: Any = None,
    raw: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 120.0,
    allow_status: tuple[int, ...] = (),
) -> tuple[int, bytes]:
    url = API_BASE + path
    headers = {
        "Authorization": "Bearer " + token,
        "Sprites-Api-Version": API_VERSION,
        "Accept": "application/json",
        "User-Agent": "Tinsel-Deploy/0.1",
    }
    data: bytes | None = raw
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif raw is not None:
        headers["Content-Type"] = content_type or "application/octet-stream"
    request = urllib.request.Request(url, data=data, headers=headers, method=method.upper())
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read()
        if exc.code in allow_status:
            return exc.code, body
        message = _error_message(body) or f"HTTP {exc.code}"
        if exc.code == 401:
            raise DeployError(
                "The Sprites API rejected SPRITES_TOKEN (401). Create a fresh token at "
                "https://fly.io/dashboard/personal/sprites/tokens and try again."
            ) from None
        raise DeployError(f"{method.upper()} {path} failed ({exc.code}): {message}") from None
    except urllib.error.URLError as exc:
        raise DeployError(f"Could not reach the Sprites API: {exc.reason}") from None


def api_json(token: str, method: str, path: str, payload: Any = None, timeout: float = 120.0) -> Any:
    _, body = api_request(token, method, path, payload=payload, timeout=timeout)
    if not body.strip():
        return {}
    try:
        return json.loads(body.decode("utf-8"))
    except ValueError:
        raise DeployError(f"{method.upper()} {path} returned a non-JSON response.") from None


def parse_events(body: bytes) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in body.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events


def raise_event_error(events: list[dict[str, Any]], context: str) -> None:
    for event in events:
        if event.get("type") == "error":
            err = event.get("error")
            if isinstance(err, dict):
                message = str(err.get("message") or err.get("code") or "unknown error")
            else:
                message = str(err or event.get("message") or "unknown error")
            raise DeployError(f"{context}: {message}")


def exec_in_sprite(
    token: str,
    name: str,
    command: str,
    timeout_ms: int = 60000,
    user: str | None = None,
) -> tuple[str, str]:
    payload: dict[str, Any] = {
        "command": command,
        "stream": False,
        "timeout_ms": max(1000, min(int(timeout_ms), 600000)),
    }
    if user:
        payload["user"] = user
    _, body = api_request(
        token,
        "POST",
        f"/sprites/{name}/exec",
        payload=payload,
        timeout=timeout_ms / 1000.0 + 20,
    )
    events = parse_events(body)
    raise_event_error(events, f"Command in {name} failed")
    result = next((event for event in events if event.get("type") == "exec"), None)
    if result is None:
        raise DeployError(f"Command in {name} returned no result.")
    stdout = str(result.get("stdout") or "")
    stderr = str(result.get("stderr") or "")
    exit_status = result.get("exit_status")
    if exit_status not in (0, None):
        detail = (stderr or stdout).strip()[:500]
        raise DeployError(f"Command in {name} exited with {exit_status}: {detail}")
    return stdout, stderr


def normalize_sprite_name(value: str) -> str:
    name = (value or "").strip().lower()
    if not _SPRITE_RE.fullmatch(name) or "--" in name:
        raise DeployError(
            "Sprite name must start with a letter or digit, use only lowercase letters, digits, '.', '_' or '-', "
            "contain no '--' and be at most 64 characters."
        )
    return name


def build_tar(repo_root: Path) -> bytes:
    app_path = repo_root / "app"
    if not (app_path / "server.py").exists():
        raise DeployError(f"Could not find {app_path / 'server.py'}. Run this script from the Tinsel repository.")
    buffer = io.BytesIO()
    skip_parts = {"__pycache__", ".pytest_cache", ".mypy_cache"}
    with tarfile.open(fileobj=buffer, mode="w:gz", compresslevel=9) as archive:
        for path in sorted(app_path.rglob("*")):
            rel = path.relative_to(repo_root)
            if any(part in skip_parts for part in rel.parts):
                continue
            if path.is_symlink():
                continue
            if path.name.endswith(".pyc") or path.name == ".DS_Store":
                continue
            if not (path.is_dir() or path.is_file()):
                continue
            info = archive.gettarinfo(str(path), arcname=rel.as_posix())
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            info.mtime = 0
            if path.is_file():
                with path.open("rb") as handle:
                    archive.addfile(info, handle)
            else:
                info.mode = 0o755
                archive.addfile(info)
    data = buffer.getvalue()
    if len(data) > APP_TARBALL_MAX:
        raise DeployError(f"App tarball is {len(data)} bytes, above the 16 MiB upload limit.")
    return data


def get_sprite(token: str, name: str) -> dict[str, Any] | None:
    status, body = api_request(token, "GET", f"/sprites/{name}", allow_status=(404,))
    if status == 404:
        return None
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        raise DeployError(f"GET /sprites/{name} returned unexpected JSON.") from None
    return data if isinstance(data, dict) else None


def get_org(token: str) -> str:
    data = api_json(token, "GET", "/sprites")
    if isinstance(data, dict):
        org = data.get("org")
        if isinstance(org, dict) and org.get("name"):
            return str(org["name"])
        if data.get("name"):
            return str(data["name"])
    raise DeployError("Could not determine the organization slug from the Sprites API.")


def create_sprite(token: str, name: str, public: bool) -> dict[str, Any]:
    payload: dict[str, Any] = {"name": name, "labels": [SPRITE_LABEL]}
    if public:
        payload["url_settings"] = {"auth": "public"}
    data = api_json(token, "POST", "/sprites", payload=payload, timeout=180)
    if not isinstance(data, dict):
        raise DeployError("Creating the Sprite returned an unexpected response.")
    return data


def update_url_auth(token: str, name: str, public: bool) -> None:
    payload = {"url_settings": {"auth": "public" if public else "sprite"}}
    _, body = api_request(token, "PUT", f"/sprites/{name}", payload=payload)
    if body.strip():
        try:
            data = json.loads(body.decode("utf-8"))
            if isinstance(data, dict) and data.get("type") == "error":
                raise DeployError(f"Updating URL auth failed: {data.get('error')}")
        except ValueError:
            pass


def upload_app(token: str, name: str, tar_data: bytes) -> None:
    query = urllib.parse.urlencode({"path": APP_TARBALL})
    _, body = api_request(
        token,
        "PUT",
        f"/sprites/{name}/fs/write?{query}",
        raw=tar_data,
        content_type="application/octet-stream",
        timeout=120,
    )
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        data = {}
    if isinstance(data, dict) and data.get("size") not in (None, len(tar_data)):
        raise DeployError(f"Upload size mismatch: sent {len(tar_data)} bytes, Sprite reports {data.get('size')}.")


def extract_app(token: str, name: str) -> None:
    command = (
        f"set -e; mkdir -p {APP_DIR}; rm -rf {APP_DIR}/app; "
        f"tar -xzf {APP_TARBALL} -C {APP_DIR}; rm -f {APP_TARBALL}; "
        f"mkdir -p {APP_DIR}/data; chown -R sprite:sprite {APP_DIR}; chmod 700 {APP_DIR}/data"
    )
    exec_in_sprite(token, name, command, timeout_ms=60000, user="root")


def get_service_env(token: str, name: str) -> dict[str, str]:
    status, body = api_request(
        token,
        "GET",
        f"/sprites/{name}/services/http",
        allow_status=(404,),
    )
    if status == 404:
        return {}
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        return {}
    process = (data.get("data") or {}).get("process") if isinstance(data, dict) else None
    env = process.get("env") if isinstance(process, dict) else None
    if not isinstance(env, dict):
        return {}
    return {str(key): str(value) for key, value in env.items() if value is not None}


def register_service(token: str, name: str, env: dict[str, str]) -> None:
    payload = {
        "endpoint": {"port": 8080, "protocol": "http"},
        "process": {
            "argv": ["/usr/bin/python3", "-m", "app.server"],
            "cwd": APP_DIR,
            "env": env,
        },
        "restart": "always",
        "description": (
            "Tinsel personal GitHub agent. GET /api/health is liveness; GET /api/state returns read-only state; "
            "POST /api/run, /api/apply and /api/settings require an X-Tinsel-Key header."
        ),
    }
    _, body = api_request(token, "PUT", f"/sprites/{name}/services/http", payload=payload, timeout=120)
    events = parse_events(body)
    raise_event_error(events, f"Registering the http service on {name} failed")


def wait_for_service_ready(token: str, name: str, timeout: float = 60.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, body = api_request(
            token,
            "GET",
            f"/sprites/{name}/services/http",
            allow_status=(404,),
        )
        if status == 200:
            try:
                data = json.loads(body.decode("utf-8"))
                runtime = ((data.get("data") or {}).get("runtime") or {}) if isinstance(data, dict) else {}
                if runtime.get("ready"):
                    return True
            except ValueError:
                pass
        time.sleep(1.5)
    return False


def wait_for_health(sprite_url: str, token: str, public: bool, name: str, timeout: float = 90.0) -> dict[str, Any]:
    url = sprite_url.rstrip("/") + "/api/health"
    deadline = time.monotonic() + timeout
    last_error = ""
    while time.monotonic() < deadline:
        headers = {"Accept": "application/json", "User-Agent": "Tinsel-Deploy/0.1"}
        if not public:
            headers["Authorization"] = "Bearer " + token
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                data = json.loads(response.read().decode("utf-8"))
                if isinstance(data, dict) and data.get("status") == "ok":
                    return data
                last_error = "unexpected health response"
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}"
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        time.sleep(2.0)
    raise DeployError(
        f"Tinsel did not answer /api/health within {int(timeout)}s ({last_error}). "
        f"Inspect logs with: GET {API_BASE}/sprites/{name}/logs"
    )


def configure_connectors(token: str, sprite_name: str, org: str) -> dict[str, Any]:
    """Scope OpenRouter and GitHub connectors to this Sprite's name prefix."""
    result: dict[str, Any] = {"openrouter": None, "github": None, "github_setup_url": ""}
    try:
        data = api_json(token, "GET", "/oauth/connections")
    except DeployError as exc:
        result["error"] = str(exc)
        return result
    connections = data.get("connections") if isinstance(data, dict) else None
    if not isinstance(connections, list):
        connections = []

    def find(provider: str) -> dict[str, Any] | None:
        for connection in connections:
            if isinstance(connection, dict) and connection.get("provider") == provider:
                return connection
        return None

    openrouter = find("openrouter")
    if openrouter is None:
        try:
            provisioned = api_json(token, "POST", "/oauth/connections/provision", payload={"provider": "openrouter"})
            openrouter = provisioned.get("connection") if isinstance(provisioned, dict) else None
        except DeployError as exc:
            result["openrouter"] = {"status": "error", "message": str(exc)}
    if isinstance(openrouter, dict) and openrouter.get("id"):
        try:
            updated = api_json(
                token,
                "PUT",
                f"/oauth/connections/{openrouter['id']}",
                payload={
                    "access_policy": {
                        "name_prefix": sprite_name,
                        "allowed_endpoints": OPENROUTER_ALLOWED,
                    }
                },
            )
            connection = updated.get("connection") if isinstance(updated, dict) else updated
            result["openrouter"] = {"status": "connected", "id": openrouter["id"], "connection": connection}
        except DeployError as exc:
            result["openrouter"] = {"status": "error", "id": openrouter.get("id"), "message": str(exc)}

    github = find("github")
    if isinstance(github, dict) and github.get("id"):
        try:
            updated = api_json(
                token,
                "PUT",
                f"/oauth/connections/{github['id']}",
                payload={
                    "access_policy": {
                        "name_prefix": sprite_name,
                        "allowed_endpoints": GITHUB_ALLOWED,
                    }
                },
            )
            connection = updated.get("connection") if isinstance(updated, dict) else updated
            result["github"] = {"status": "connected", "id": github["id"], "connection": connection}
        except DeployError as exc:
            result["github"] = {"status": "error", "id": github.get("id"), "message": str(exc)}
    else:
        setup_url = (
            f"https://fly.io/dashboard/{urllib.parse.quote(org)}/sprites/connectors/new"
            f"?type=github&sprite={urllib.parse.quote(sprite_name)}"
        )
        result["github"] = {"status": "available"}
        result["github_setup_url"] = setup_url
    return result


def parse_repo_args(values: list[str] | None) -> list[str]:
    if not values:
        return []
    repos: list[str] = []
    for value in values:
        for part in re.split(r"[\s,;]+", value.strip()):
            if not part:
                continue
            repo = normalize_repo(part)
            if repo is None:
                raise DeployError(f"Invalid repo '{part}'. Use owner/repo.")
            if repo not in repos:
                repos.append(repo)
            if len(repos) > 4:
                raise DeployError("Tinsel watches at most 4 repos in this version.")
    return repos


def build_env(
    args: argparse.Namespace,
    existing_env: dict[str, str],
    repos: list[str],
) -> tuple[dict[str, str], str]:
    if args.rotate_key:
        key = args.operator_key or ""
    else:
        key = (
            existing_env.get("TINSEL_OPERATOR_KEY")
            or args.operator_key
            or os.environ.get("TINSEL_OPERATOR_KEY")
            or ""
        )
    key = key.strip()
    if not key:
        key = secrets.token_urlsafe(24)

    watch_repos = ",".join(repos) if repos else existing_env.get("TINSEL_WATCH_REPOS", "")
    if args.brief_repo is not None:
        brief = args.brief_repo.strip()
        if brief:
            normalized = normalize_repo(brief)
            if normalized is None:
                raise DeployError("--brief-repo must be owner/repo or empty.")
            brief = normalized
    else:
        brief = existing_env.get("TINSEL_BRIEF_REPO", "")
    model = args.model if args.model is not None else (existing_env.get("TINSEL_MODEL") or "openrouter/free")
    model = model.strip() or "openrouter/free"
    if args.auto_apply:
        auto = "1"
    else:
        auto = existing_env.get("TINSEL_AUTO_APPLY", "0")
    if args.code_url is not None:
        code_url = args.code_url.strip()
    else:
        code_url = existing_env.get("TINSEL_CODE_URL", "")
    if code_url and not re.match(r"^https?://", code_url, flags=re.IGNORECASE):
        raise DeployError("--code-url must start with http:// or https://")

    env = {
        "PYTHONUNBUFFERED": "1",
        "TINSEL_DATA_DIR": APP_DIR + "/data",
        "TINSEL_OPERATOR_KEY": key,
        "TINSEL_WATCH_REPOS": watch_repos,
        "TINSEL_BRIEF_REPO": brief,
        "TINSEL_MODEL": model,
        "TINSEL_AUTO_APPLY": auto,
        "TINSEL_CODE_URL": code_url,
    }
    return env, key


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deploy Tinsel to a Fly.io Sprites 2 Sprite using only the Sprites API.",
        epilog="Tip: create a token at https://fly.io/dashboard/personal/sprites/tokens",
    )
    parser.add_argument("--token", default=os.environ.get("SPRITES_TOKEN", ""), help="Sprites API token (or set SPRITES_TOKEN)")
    parser.add_argument("--name", default="tinsel", help="Sprite name (default: tinsel)")
    parser.add_argument("--repo", action="append", default=None, help="GitHub owner/repo to watch; repeat or comma-separate (up to 4)")
    parser.add_argument("--brief-repo", default=None, help="Optional owner/repo destination for create_issue actions")
    parser.add_argument("--model", default=None, help="OpenRouter model id (default: openrouter/free)")
    parser.add_argument("--auto-apply", action="store_true", help="Send proposed actions automatically instead of waiting for approval")
    parser.add_argument("--private", action="store_true", help="Keep the Sprite URL private instead of public")
    parser.add_argument("--operator-key", default=None, help="Explicit operator key (otherwise reuse or generate one)")
    parser.add_argument("--rotate-key", action="store_true", help="Generate a new operator key even if one exists")
    parser.add_argument("--code-url", default=None, help="Public source URL shown in the dashboard footer")
    parser.add_argument("--connectors-only", action="store_true", help="Only configure connector access policies and exit")
    parser.add_argument("--skip-connectors", action="store_true", help="Do not touch connector access policies")
    args = parser.parse_args(argv)

    token = (args.token or "").strip()
    if not token:
        print(
            "Missing SPRITES_TOKEN. Create one at https://fly.io/dashboard/personal/sprites/tokens and run:\n"
            "  SPRITES_TOKEN='fm2_...' python3 deploy/deploy.py --repo owner/repo",
            file=sys.stderr,
        )
        return 2

    try:
        sprite_name = normalize_sprite_name(args.name)
        repos = parse_repo_args(args.repo)
        repo_root = Path(__file__).resolve().parent.parent

        org = get_org(token)
        existing = get_sprite(token, sprite_name)

        if args.connectors_only:
            if not existing:
                raise DeployError(f"Sprite '{sprite_name}' does not exist yet. Run the full deploy first.")
            if args.skip_connectors:
                print("Nothing to do with --connectors-only --skip-connectors.")
                return 0
            connectors = configure_connectors(token, sprite_name, org)
            print_connector_summary(connectors, sprite_name, org)
            return 0

        if existing is None:
            print(f"Creating Sprite '{sprite_name}' in {org}...")
            created = create_sprite(token, sprite_name, public=not args.private)
            sprite_url = str(created.get("url") or "")
            print(f"Sprite created: {sprite_url or '(no URL yet)'}")
        else:
            sprite_url = str(existing.get("url") or "")
            backend = existing.get("backend") or "unknown"
            print(f"Reusing Sprite '{sprite_name}' ({backend})...")
            if backend and backend != "sprites_2" and backend != "unknown":
                print("Warning: this script targets Sprites 2. Existing Sprites 1 behavior may differ.")
            update_url_auth(token, sprite_name, public=not args.private)
            refreshed = get_sprite(token, sprite_name)
            if refreshed:
                sprite_url = str(refreshed.get("url") or sprite_url)

        tar_data = build_tar(repo_root)
        print(f"Uploading app ({len(tar_data) / 1024:.1f} KiB)...")
        upload_app(token, sprite_name, tar_data)

        print("Unpacking app on the Sprite (data/ is preserved)...")
        extract_app(token, sprite_name)

        existing_env = get_service_env(token, sprite_name)
        env, operator_key = build_env(args, existing_env, repos)
        print("Registering the http service on port 8080...")
        register_service(token, sprite_name, env)

        ready = wait_for_service_ready(token, sprite_name, timeout=60)
        if not ready:
            print("Service is still starting; checking the health endpoint...")
        else:
            print("Service is ready.")
        health = wait_for_health(sprite_url, token, public=not args.private, name=sprite_name, timeout=90)
        print(f"Health check passed: Tinsel {health.get('version', '')} is live.")

        connectors: dict[str, Any] = {}
        if args.skip_connectors:
            print("Skipping connector configuration (--skip-connectors).")
        else:
            connectors = configure_connectors(token, sprite_name, org)
            print_connector_summary(connectors, sprite_name, org)

        public_url = sprite_url.rstrip("/") + "/"
        print("")
        print("=" * 68)
        print("Tinsel is deployed")
        print("=" * 68)
        print(f"Sprite:        {sprite_name}  ({org})")
        print(f"Dashboard URL: {public_url}")
        if args.private:
            print("URL access:    private (use a Sprites token or Fly.io sign-in to open it)")
        else:
            print("URL access:    public")
        print(f"Operator key:  {operator_key}")
        print("               Save this privately. It unlocks Run, Approve and Settings in the dashboard.")
        print("")
        print("Useful commands:")
        print(f"  SPRITES_TOKEN=... python3 deploy/deploy.py --name {sprite_name} --connectors-only")
        print(f"  curl -s {public_url}api/health")
        print("=" * 68)

        if connectors.get("github", {}).get("status") == "available":
            print("")
            print("One step left: connect GitHub.")
            print(f"  1. Open {connectors['github_setup_url']}")
            print("  2. Authorize GitHub and make sure the Sprite prefix matches '" + sprite_name + "'.")
            print("  3. Save the access policy, then run the deploy script again (or --connectors-only).")
        return 0
    except DeployError as exc:
        print(f"Deploy failed: {exc}", file=sys.stderr)
        return 1


def print_connector_summary(connectors: dict[str, Any], sprite_name: str, org: str) -> None:
    openrouter = connectors.get("openrouter")
    if isinstance(openrouter, dict):
        if openrouter.get("status") == "connected":
            print(f"OpenRouter connector: connected (managed by Sprites), policy scoped to prefix '{sprite_name}'.")
        elif openrouter.get("status") == "error":
            print("OpenRouter connector: warning — " + str(openrouter.get("message") or "could not configure"))
    github = connectors.get("github")
    if isinstance(github, dict):
        if github.get("status") == "connected":
            print(f"GitHub connector: connected, policy scoped to prefix '{sprite_name}' and /repos/* endpoints.")
        elif github.get("status") == "error":
            print("GitHub connector: warning — " + str(github.get("message") or "could not configure"))
        else:
            print("GitHub connector: not connected yet.")
            print("  Open: " + str(connectors.get("github_setup_url") or f"https://fly.io/dashboard/{org}/sprites/connectors"))
            print("  Authorize GitHub, save the access policy for this Sprite, then rerun this script or --connectors-only.")


if __name__ == "__main__":
    raise SystemExit(main())

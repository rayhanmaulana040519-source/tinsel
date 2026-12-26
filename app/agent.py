"""The Tinsel agent: read repos via connectors, plan, remember, and act safely."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from typing import Any

from . import APP_NAME, __version__
from .gateway import GatewayClient, GatewayError
from .github import GitHubClient, normalize_repo
from .llm import OpenRouterPlanner, PlannerError, heuristic_plan
from .store import Store, DEFAULT_SETTINGS, utc_now


MAX_REPOS = 4
MAX_ITEMS_PER_REPO = 12
MAX_ITEMS_TOTAL = 48
MAX_ACTIONS = 4

_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,100}$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./-]{0,49}$")


class AgentError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = int(status)
        self.extra = extra or {}

    def to_dict(self) -> dict[str, Any]:
        return {"error": self.code, "message": self.message, **self.extra}


def _trim(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _normalize_labels(value: Any) -> list[str]:
    if isinstance(value, str):
        raw = [part.strip() for part in value.split(",")]
    elif isinstance(value, list):
        raw = [str(part).strip() for part in value]
    else:
        raw = []
    labels: list[str] = []
    for label in raw:
        if not label or not _LABEL_RE.fullmatch(label):
            continue
        if label not in labels:
            labels.append(label)
        if len(labels) >= 3:
            break
    return labels


def validate_settings(payload: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Validate a settings patch and return the merged settings."""
    if not isinstance(payload, dict):
        raise AgentError("invalid_settings", "Settings must be a JSON object.", 400)
    merged = json.loads(json.dumps(current))

    if "watch_repos" in payload:
        raw = payload["watch_repos"]
        if isinstance(raw, str):
            raw_list = re.split(r"[\s,;]+", raw.strip())
        elif isinstance(raw, list):
            raw_list = raw
        else:
            raise AgentError("invalid_settings", "watch_repos must be a list of owner/repo strings.", 400)
        repos: list[str] = []
        for entry in raw_list:
            if not isinstance(entry, str) or not entry.strip():
                continue
            repo = normalize_repo(entry)
            if repo is None:
                raise AgentError(
                    "invalid_settings",
                    f"Invalid repository '{entry}'. Use the owner/repo form, for example octocat/hello-world.",
                    400,
                )
            if repo not in repos:
                repos.append(repo)
        if len(repos) > MAX_REPOS:
            raise AgentError("invalid_settings", f"Tinsel can watch at most {MAX_REPOS} repos in this version.", 400)
        merged["watch_repos"] = repos

    if "brief_repo" in payload:
        raw_brief = payload["brief_repo"]
        if raw_brief is None or str(raw_brief).strip() == "":
            merged["brief_repo"] = ""
        else:
            repo = normalize_repo(str(raw_brief))
            if repo is None:
                raise AgentError("invalid_settings", "brief_repo must be a valid owner/repo.", 400)
            merged["brief_repo"] = repo

    if "auto_apply" in payload:
        merged["auto_apply"] = _bool(payload["auto_apply"])

    if "model" in payload:
        model = str(payload["model"] or "").strip()
        if not _MODEL_RE.fullmatch(model):
            raise AgentError("invalid_settings", "Model must be a short OpenRouter model id.", 400)
        merged["model"] = model

    return merged


def _item_index(items: list[dict[str, Any]]) -> dict[tuple[str, int], dict[str, Any]]:
    index: dict[tuple[str, int], dict[str, Any]] = {}
    for item in items:
        repo = normalize_repo(item.get("repo"))
        number = item.get("number")
        if repo and isinstance(number, int):
            index[(repo, number)] = item
    return index


def _canonical_item(item: dict[str, Any], index: dict[tuple[str, int], dict[str, Any]]) -> dict[str, Any] | None:
    repo = normalize_repo(item.get("repo"))
    try:
        number = int(item.get("number"))
    except (TypeError, ValueError):
        return None
    source = index.get((repo, number))
    if source is None:
        return None
    return {
        "repo": repo,
        "number": number,
        "title": str(source.get("title") or "Untitled"),
        "kind": source.get("kind") or "issue",
        "html_url": source.get("html_url") or f"https://github.com/{repo}/issues/{number}",
        "labels": list(source.get("labels") or []),
        "updated_at": source.get("updated_at") or "",
        "why": _trim(item.get("why"), 240) or "Worth a look today.",
        "next_step": _trim(item.get("next_step"), 240) or "Take a look and decide the next step.",
    }


def finalize_plan(
    raw_plan: dict[str, Any],
    items: list[dict[str, Any]],
    settings: dict[str, Any],
) -> dict[str, Any]:
    """Make an LLM plan safe: canonical items only, bounded allowlisted actions."""
    raw_plan = raw_plan if isinstance(raw_plan, dict) else {}
    index = _item_index(items)
    watch_repos = [r for r in (normalize_repo(x) for x in settings.get("watch_repos") or []) if r]
    brief_repo = normalize_repo(settings.get("brief_repo") or "")
    action_repos = set(watch_repos)
    if brief_repo:
        action_repos.add(brief_repo)

    nice: list[dict[str, Any]] = []
    naughty: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()

    for key, target in (("nice", nice), ("naughty", naughty)):
        entries = raw_plan.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict) or len(target) >= 5:
                continue
            canonical = _canonical_item(entry, index)
            if canonical is None:
                continue
            identity = (canonical["repo"], canonical["number"])
            if identity in seen:
                continue
            seen.add(identity)
            target.append(canonical)

    actions: list[dict[str, Any]] = []
    action_keys: set[tuple[Any, ...]] = set()
    raw_actions = raw_plan.get("actions")
    if isinstance(raw_actions, list):
        for entry in raw_actions:
            if len(actions) >= MAX_ACTIONS:
                break
            if not isinstance(entry, dict):
                continue
            action_type = str(entry.get("type") or "").strip().lower()
            repo = normalize_repo(entry.get("repo"))
            if repo is None or repo not in action_repos:
                continue
            reason = _trim(entry.get("reason"), 200)

            if action_type == "label":
                try:
                    number = int(entry.get("number"))
                except (TypeError, ValueError):
                    continue
                labels = _normalize_labels(entry.get("labels"))
                if not labels or (repo, number) not in index:
                    continue
                action = {
                    "type": "label",
                    "repo": repo,
                    "number": number,
                    "labels": labels,
                    "reason": reason,
                }
                dedupe_key = ("label", repo, number, tuple(labels))
            elif action_type == "comment":
                try:
                    number = int(entry.get("number"))
                except (TypeError, ValueError):
                    continue
                body = _trim(entry.get("body"), 2000)
                if not body or (repo, number) not in index:
                    continue
                action = {
                    "type": "comment",
                    "repo": repo,
                    "number": number,
                    "body": body,
                    "reason": reason,
                }
                dedupe_key = ("comment", repo, number, body)
            elif action_type == "create_issue":
                title = _trim(entry.get("title"), 120)
                body = _trim(entry.get("body"), 5000)
                labels = _normalize_labels(entry.get("labels"))
                if not title or not body:
                    continue
                action = {
                    "type": "create_issue",
                    "repo": repo,
                    "number": None,
                    "title": title,
                    "body": body,
                    "labels": labels,
                    "reason": reason,
                }
                dedupe_key = ("create_issue", repo, title, body[:200], tuple(labels))
            else:
                continue

            if dedupe_key in action_keys:
                continue
            action_keys.add(dedupe_key)
            actions.append(action)

    notes: list[str] = []
    raw_notes = raw_plan.get("memory_notes")
    if isinstance(raw_notes, list):
        for note in raw_notes:
            text = _trim(note, 200)
            if text and text not in notes:
                notes.append(text)
            if len(notes) >= 3:
                break

    headline = _trim(raw_plan.get("headline"), 100)
    summary = _trim(raw_plan.get("summary"), 500)
    if not headline:
        headline = f"{len(nice)} on the Nice List, {len(naughty)} to tidy up" if items else "The workshop is spotless"
    if not summary:
        summary = (
            f"Tinsel checked {len(items)} open issue{'s' if len(items) != 1 else ''} and pull request{'s' if len(items) != 1 else ''}."
            if items
            else "No open issues or pull requests were found in the watched repos."
        )
    return {
        "headline": headline,
        "summary": summary,
        "nice": nice,
        "naughty": naughty,
        "actions": actions,
        "memory_notes": notes,
    }


class TinselAgent:
    """Coordinates connector discovery, planning, persistence and safe actions."""

    def __init__(
        self,
        store: Store,
        gateway: GatewayClient | None = None,
        github: GitHubClient | None = None,
        planner: OpenRouterPlanner | None = None,
    ) -> None:
        self.store = store
        self.gateway = gateway or GatewayClient()
        self.github = github or GitHubClient(self.gateway)
        self.planner = planner or OpenRouterPlanner(self.gateway)

    # -------------------------------------------------------------- settings
    def settings(self) -> dict[str, Any]:
        merged = json.loads(json.dumps(DEFAULT_SETTINGS))
        merged.update(self.store.all_settings())
        return merged

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        merged = validate_settings(payload, self.settings())
        for key in DEFAULT_SETTINGS:
            self.store.set_setting(key, merged[key])
        return merged

    # ------------------------------------------------------------------ state
    def state(self) -> dict[str, Any]:
        listing = self.gateway.list_connectors(force=False)
        settings = self.settings()
        github_status = self.gateway.status_for(listing, "github")
        openrouter_status = self.gateway.status_for(listing, "openrouter")
        github_user: dict[str, Any] | None = None
        github_error = ""
        if github_status.get("status") == "connected":
            try:
                github_user = self.github.get_user(force=False)
            except GatewayError as exc:
                github_error = exc.message
        latest_run = self.store.get_latest_run()
        return {
            "app": {
                "name": APP_NAME,
                "version": __version__,
                "tagline": "Your repos made the Nice List.",
                "code_url": os.environ.get("TINSEL_CODE_URL", "").strip(),
            },
            "gateway": {
                "ok": bool(listing.get("ok")),
                "endpoint": listing.get("endpoint") or "",
                "error": listing.get("error") or "",
            },
            "connectors": {
                "github": github_status,
                "openrouter": openrouter_status,
            },
            "github_user": github_user,
            "github_error": github_error,
            "settings": settings,
            "latest_run": latest_run,
            "runs": self.store.list_runs(limit=8),
            "recent_actions": self.store.list_recent_actions(limit=10),
            "memories": self.store.list_memories(limit=6),
            "stats": self.store.stats(),
            "operator": {"required": True, "authenticated": False},
            "server_time": utc_now(),
        }

    # -------------------------------------------------------------------- run
    def run(self, trigger: str = "manual", apply: bool = False) -> dict[str, Any]:
        started = time.monotonic()
        settings = self.settings()
        warnings: list[str] = []

        listing = self.gateway.list_connectors(force=True)
        if not listing.get("ok"):
            raise AgentError(
                "gateway_unavailable",
                listing.get("error") or "The Sprites connector gateway is unavailable.",
                503,
            )

        github_status = self.gateway.status_for(listing, "github")
        if github_status.get("status") != "connected":
            extra = {
                "setup_url": github_status.get("setup_url") or "",
                "manage_url": github_status.get("manage_url") or "",
            }
            if github_status.get("status") == "available":
                raise AgentError(
                    "github_not_connected",
                    "GitHub is not connected yet. Connect it in the Fly.io dashboard, grant the tinsel Sprite access, then refresh.",
                    409,
                    extra,
                )
            if github_status.get("status") == "restricted":
                raise AgentError(
                    "github_restricted",
                    "GitHub is connected, but its access policy denies this Sprite. "
                    + (github_status.get("reason") or ""),
                    403,
                    extra,
                )
            raise AgentError("github_unavailable", "The GitHub connector is not available for this Sprite.", 404, extra)

        watch_repos: list[str] = []
        for entry in settings.get("watch_repos") or []:
            repo = normalize_repo(entry)
            if repo:
                watch_repos.append(repo)
        if not watch_repos:
            raise AgentError(
                "no_repos",
                "Add at least one GitHub repository to Tinsel's watchlist before running.",
                400,
            )
        settings["watch_repos"] = watch_repos

        try:
            self.github.get_user(force=False)
        except GatewayError as exc:
            raise AgentError("github_error", exc.message, exc.status, {"metadata": exc.metadata}) from None

        items: list[dict[str, Any]] = []
        for repo in watch_repos:
            if len(items) >= MAX_ITEMS_TOTAL:
                break
            remaining = MAX_ITEMS_TOTAL - len(items)
            try:
                repo_items = self.github.list_open_items(repo, limit=min(MAX_ITEMS_PER_REPO, remaining))
            except GatewayError as exc:
                warnings.append(f"Could not read {repo}: {exc.message}")
                continue
            items.extend(repo_items)

        memories = self.store.list_memories(limit=8)
        openrouter_status = self.gateway.status_for(listing, "openrouter")
        openrouter_connected = openrouter_status.get("status") == "connected"
        planner_label = "fallback"
        model_used = "built-in"
        raw_plan: dict[str, Any]

        if items and openrouter_connected:
            try:
                raw_plan = self.planner.plan(items, settings, memories)
                planner_label = "openrouter"
                model_used = str(settings.get("model") or "openrouter/free")
            except (PlannerError, GatewayError) as exc:
                warnings.append("OpenRouter planner was unavailable, so Tinsel used its built-in triage rules: " + str(exc))
                raw_plan = heuristic_plan(items, settings, memories)
        else:
            if items and not openrouter_connected:
                warnings.append("OpenRouter connector is not connected; Tinsel used its built-in triage rules.")
            raw_plan = heuristic_plan(items, settings, memories)

        final = finalize_plan(raw_plan, items, settings)
        if items and not final["nice"] and not final["naughty"]:
            fallback = heuristic_plan(items, settings, memories)
            fallback_final = finalize_plan(fallback, items, settings)
            final["nice"] = fallback_final["nice"]
            final["naughty"] = fallback_final["naughty"]
            if planner_label == "openrouter":
                final["headline"] = fallback["headline"]
                final["summary"] = fallback["summary"]

        duration_ms = int((time.monotonic() - started) * 1000)
        run_data = {
            "trigger": trigger,
            "headline": final["headline"],
            "summary": final["summary"],
            "planner": planner_label,
            "model": model_used,
            "nice": final["nice"],
            "naughty": final["naughty"],
            "warnings": warnings,
            "item_count": len(items),
            "duration_ms": duration_ms,
        }
        run_id = self.store.save_run(run_data, final["actions"], final["memory_notes"])
        if apply or settings.get("auto_apply"):
            return self.apply_actions(run_id)
        run = self.store.get_run(run_id)
        assert run is not None
        return run

    # ------------------------------------------------------------------ apply
    def apply_actions(self, run_id: int, action_ids: list[int] | None = None) -> dict[str, Any]:
        run = self.store.get_run(run_id)
        if run is None:
            raise AgentError("run_not_found", "That Tinsel run does not exist.", 404)
        pending = [a for a in run.get("actions", []) if a.get("status") == "pending"]
        if action_ids is not None:
            try:
                wanted = {int(value) for value in action_ids}
            except (TypeError, ValueError):
                raise AgentError("invalid_actions", "action_ids must be a list of action ids.", 400) from None
            pending = [a for a in pending if a["id"] in wanted]
        if not pending:
            return run

        settings = self.settings()
        watch_repos = {normalize_repo(r) for r in settings.get("watch_repos") or []}
        watch_repos.discard(None)
        brief_repo = normalize_repo(settings.get("brief_repo") or "")
        create_repos = set(watch_repos)
        if brief_repo:
            create_repos.add(brief_repo)

        for action in pending:
            executed_at = utc_now()
            repo = normalize_repo(action.get("repo"))
            allowed = repo in (create_repos if action["type"] == "create_issue" else watch_repos)
            if not allowed:
                self.store.update_action(
                    action["id"],
                    "failed",
                    {"ok": False, "code": "repo_not_allowlisted", "message": "That repository is no longer allowlisted."},
                    executed_at,
                )
                continue
            try:
                if action["type"] == "label":
                    result = self.github.add_labels(repo, int(action["number"]), list(action.get("labels") or []))
                    result["ok"] = True
                elif action["type"] == "comment":
                    result = self.github.comment_issue(repo, int(action["number"]), str(action.get("body") or ""))
                    result["ok"] = True
                elif action["type"] == "create_issue":
                    result = self.github.create_issue(
                        repo,
                        str(action.get("title") or ""),
                        str(action.get("body") or ""),
                        list(action.get("labels") or []),
                    )
                    result["ok"] = True
                else:
                    raise AgentError("unsupported_action", f"Unsupported action type: {action['type']}", 400)
                self.store.update_action(action["id"], "done", result, executed_at)
            except GatewayError as exc:
                self.store.update_action(
                    action["id"],
                    "failed",
                    {
                        "ok": False,
                        "status": exc.status,
                        "code": exc.code,
                        "message": exc.message,
                        "metadata": exc.metadata,
                    },
                    executed_at,
                )
            except Exception as exc:  # keep one bad action from aborting the rest
                self.store.update_action(
                    action["id"],
                    "failed",
                    {"ok": False, "code": "action_error", "message": str(exc)[:300]},
                    executed_at,
                )

        updated = self.store.get_run(run_id)
        assert updated is not None
        return updated

    # ---------------------------------------------------------------- doctors
    def doctor_lines(self) -> list[str]:
        listing = self.gateway.list_connectors(force=True)
        lines = [f"Tinsel {__version__}"]
        if listing.get("ok"):
            lines.append(f"gateway: ok ({listing.get('endpoint')})")
        else:
            lines.append(f"gateway: unavailable ({listing.get('error')})")
        for provider in ("github", "openrouter"):
            status = self.gateway.status_for(listing, provider)
            label = status["display_name"]
            state = status["status"]
            detail = ""
            if state == "connected":
                detail = " as @" + str(status.get("account")) if status.get("account") else ""
            elif state == "available" and status.get("setup_url"):
                detail = " — set up: " + status["setup_url"]
            elif state == "restricted" and status.get("manage_url"):
                detail = " — manage: " + status["manage_url"]
            lines.append(f"{label.lower()}: {state}{detail}")
        settings = self.settings()
        lines.append("watch_repos: " + (", ".join(settings.get("watch_repos") or []) or "(none yet)"))
        lines.append("brief_repo: " + (settings.get("brief_repo") or "(none)"))
        lines.append("model: " + str(settings.get("model") or "openrouter/free"))
        lines.append("data_dir: " + str(self.store.data_dir))
        return lines


def _print_run(run: dict[str, Any]) -> None:
    print(f"Run #{run['id']} · {run['created_at']} · planner: {run['planner']} ({run['model']})")
    print(f"Headline: {run['headline']}")
    print(run["summary"])
    if run.get("warnings"):
        print("Warnings:")
        for warning in run["warnings"]:
            print("  - " + warning)
    for label, key in (("NICE LIST", "nice"), ("NAUGHTY LIST", "naughty")):
        print(f"\n{label}:")
        entries = run.get(key) or []
        if not entries:
            print("  (empty)")
        for entry in entries:
            print(f"  - {entry['repo']}#{entry['number']} [{entry.get('kind', 'issue')}] {entry['title']}")
            print(f"    why: {entry.get('why', '')}")
            print(f"    next: {entry.get('next_step', '')}")
    actions = run.get("actions") or []
    print("\nACTIONS:")
    if not actions:
        print("  (none)")
    for action in actions:
        target = f"{action['repo']}#{action.get('number') or 'new'}"
        print(f"  - [{action['status']}] {action['type']} {target}: {action.get('reason') or ''}")
        if action.get("result"):
            result = action["result"]
            if result.get("html_url"):
                print(f"    {result['html_url']}")
            elif result.get("message"):
                print(f"    error: {result['message']}")


def build_agent() -> TinselAgent:
    store = Store()
    return TinselAgent(store)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tinsel", description="Tinsel personal GitHub agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run_cmd = sub.add_parser("run", help="Ask Tinsel to produce a brief and optional actions")
    run_cmd.add_argument("--trigger", default="manual", choices=["manual", "scheduled"])
    run_cmd.add_argument("--apply", action="store_true", help="Apply proposed actions immediately")

    apply_cmd = sub.add_parser("apply", help="Apply pending actions from a run")
    apply_cmd.add_argument("--run-id", type=int, default=None)
    apply_cmd.add_argument("--action-id", type=int, action="append", default=None)

    sub.add_parser("doctor", help="Print connector and configuration status")
    sub.add_parser("state", help="Print the current state as JSON")

    args = parser.parse_args(argv)
    agent = build_agent()
    try:
        if args.command == "doctor":
            print("\n".join(agent.doctor_lines()))
            return 0
        if args.command == "state":
            print(json.dumps(agent.state(), ensure_ascii=False, indent=2))
            return 0
        if args.command == "run":
            run = agent.run(trigger=args.trigger, apply=bool(args.apply))
            _print_run(run)
            return 0
        if args.command == "apply":
            run_id = args.run_id
            if run_id is None:
                latest = agent.store.get_latest_run()
                if not latest:
                    print("Tinsel has not run yet.", file=sys.stderr)
                    return 2
                run_id = int(latest["id"])
            run = agent.apply_actions(run_id, args.action_id)
            _print_run(run)
            return 0
    except AgentError as exc:
        print(f"Tinsel: {exc.message}", file=sys.stderr)
        if exc.extra.get("setup_url"):
            print("Set up: " + str(exc.extra["setup_url"]), file=sys.stderr)
        if exc.extra.get("manage_url"):
            print("Manage: " + str(exc.extra["manage_url"]), file=sys.stderr)
        return 2
    except GatewayError as exc:
        print(f"Tinsel gateway error: {exc.message}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

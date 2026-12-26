"""Tinsel's HTTP server: festive dashboard, JSON API and health check."""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import APP_NAME, __version__
from .agent import AgentError, TinselAgent, build_agent
from .gateway import GatewayError
from .store import utc_now


WEB_DIR = Path(__file__).resolve().parent / "web"
MAX_BODY_BYTES = 1_000_000
STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
    "/static/extensions.css": ("extensions.css", "text/css; charset=utf-8"),
    "/static/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}


def _security_headers() -> dict[str, str]:
    return {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": (
            "default-src 'self'; img-src 'self' data: https:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'self'"
        ),
    }


class TinselHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], agent: TinselAgent) -> None:
        self.agent = agent
        super().__init__(server_address, TinselHandler)


class TinselHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Tinsel/" + __version__
    sys_version = ""

    @property
    def agent(self) -> TinselAgent:
        return self.server.agent  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ utils
    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("[tinsel] " + (fmt % args) + "\n")
        sys.stderr.flush()

    def _send(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in _security_headers().items():
            self.send_header(key, value)
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, payload: Any, extra: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra)

    def _read_json(self) -> dict[str, Any]:
        length_header = self.headers.get("Content-Length")
        try:
            length = int(length_header or 0)
        except ValueError:
            raise ValueError("Invalid Content-Length") from None
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValueError("Request body is too large")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ValueError("Request body must be valid JSON") from None
        if not isinstance(data, dict):
            raise ValueError("Request body must be a JSON object")
        return data

    def _header_key(self) -> str:
        key = (self.headers.get("X-Tinsel-Key") or "").strip()
        if key:
            return key
        auth = (self.headers.get("Authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            return auth[7:].strip()
        return ""

    def _auth_disabled(self) -> bool:
        return os.environ.get("TINSEL_DISABLE_AUTH", "") == "1"

    def _is_authenticated(self) -> bool:
        if self._auth_disabled():
            return True
        return self.agent.store.check_operator_key(self._header_key())

    def _require_key(self) -> bool:
        if self._is_authenticated():
            return True
        self._send_json(
            401,
            {
                "error": "unauthorized",
                "message": "Enter your Tinsel operator key to unlock controls.",
            },
        )
        return False

    def _state_payload(self) -> dict[str, Any]:
        state = self.agent.state()
        state["operator"] = {
            "required": not self._auth_disabled(),
            "authenticated": self._is_authenticated(),
        }
        return state

    # -------------------------------------------------------------------- GET
    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "app": "tinsel",
                    "version": __version__,
                    "time": utc_now(),
                },
            )
            return
        if path == "/api/state":
            try:
                self._send_json(200, self._state_payload())
            except Exception:
                traceback.print_exc()
                self._send_json(500, {"error": "state_failed", "message": "Tinsel could not load its state."})
            return
        if path in STATIC_FILES:
            filename, content_type = STATIC_FILES[path]
            file_path = WEB_DIR / filename
            try:
                data = file_path.read_bytes()
            except OSError:
                self._send_json(404, {"error": "not_found", "message": "Page not found."})
                return
            self._send(200, data, content_type)
            return
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nDisallow: /api/\n", "text/plain; charset=utf-8")
            return
        if path.startswith("/api/"):
            self._send_json(404, {"error": "not_found", "message": "Unknown API endpoint."})
            return
        # Client-side route fallback: serve the dashboard.
        index = WEB_DIR / "index.html"
        try:
            self._send(200, index.read_bytes(), "text/html; charset=utf-8")
        except OSError:
            self._send_json(404, {"error": "not_found", "message": "Page not found."})

    def do_HEAD(self) -> None:
        self.do_GET()

    # ------------------------------------------------------------------- POST
    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        if path not in {
            "/api/run",
            "/api/apply",
            "/api/settings",
            "/api/ask",
            "/api/ask/apply",
            "/api/ask/dismiss",
            "/api/snooze",
            "/api/mute",
        }:
            self._send_json(404, {"error": "not_found", "message": "Unknown API endpoint."})
            return
        if not self._require_key():
            return
        try:
            payload = self._read_json()
        except ValueError as exc:
            self._send_json(400, {"error": "bad_request", "message": str(exc)})
            return

        try:
            if path == "/api/run":
                apply_now = bool(payload.get("apply", False))
                run = self.agent.run(trigger="manual", apply=apply_now)
                self._send_json(200, {"ok": True, "run": run, "state": self._state_payload()})
                return
            if path == "/api/apply":
                try:
                    run_id = int(payload.get("run_id"))
                except (TypeError, ValueError):
                    self._send_json(400, {"error": "bad_request", "message": "run_id is required."})
                    return
                action_ids = payload.get("action_ids")
                if action_ids is not None and not isinstance(action_ids, list):
                    self._send_json(400, {"error": "bad_request", "message": "action_ids must be a list."})
                    return
                run = self.agent.apply_actions(run_id, action_ids)
                self._send_json(200, {"ok": True, "run": run, "state": self._state_payload()})
                return
            if path == "/api/settings":
                settings = self.agent.update_settings(payload)
                self._send_json(200, {"ok": True, "settings": settings, "state": self._state_payload()})
                return
            if path == "/api/ask":
                prompt = payload.get("prompt")
                if not isinstance(prompt, str):
                    self._send_json(400, {"error": "bad_request", "message": "prompt must be a string."})
                    return
                ask = self.agent.ask(prompt)
                self._send_json(200, {"ok": True, "ask": ask, "state": self._state_payload()})
                return
            if path == "/api/ask/apply":
                try:
                    ask_id = int(payload.get("ask_id"))
                except (TypeError, ValueError):
                    self._send_json(400, {"error": "bad_request", "message": "ask_id is required."})
                    return
                action_ids = payload.get("action_ids")
                if action_ids is not None and not isinstance(action_ids, list):
                    self._send_json(400, {"error": "bad_request", "message": "action_ids must be a list."})
                    return
                ask = self.agent.apply_ask(ask_id, action_ids)
                self._send_json(200, {"ok": True, "ask": ask, "state": self._state_payload()})
                return
            if path == "/api/ask/dismiss":
                try:
                    ask_id = int(payload.get("ask_id"))
                except (TypeError, ValueError):
                    self._send_json(400, {"error": "bad_request", "message": "ask_id is required."})
                    return
                ask = self.agent.dismiss_ask(ask_id)
                self._send_json(200, {"ok": True, "ask": ask, "state": self._state_payload()})
                return
            if path == "/api/snooze":
                self.agent.set_snooze(
                    str(payload.get("repo") or ""),
                    payload.get("number"),
                    payload.get("days", 3),
                    remove=bool(payload.get("remove", False)),
                )
                self._send_json(200, {"ok": True, "state": self._state_payload()})
                return
            if path == "/api/mute":
                self.agent.set_muted(
                    str(payload.get("repo") or ""),
                    payload.get("number"),
                    bool(payload.get("muted", True)),
                )
                self._send_json(200, {"ok": True, "state": self._state_payload()})
                return
        except AgentError as exc:
            self._send_json(exc.status, exc.to_dict())
            return
        except GatewayError as exc:
            status = exc.status if 400 <= exc.status <= 599 else 502
            self._send_json(
                status,
                {"error": "gateway_error", "message": exc.message, "details": exc.to_dict()},
            )
            return
        except Exception:
            traceback.print_exc()
            self._send_json(500, {"error": "internal_error", "message": "Tinsel hit an unexpected error. Check the Sprite logs."})
            return


def create_server(agent: TinselAgent, host: str = "0.0.0.0", port: int = 8080) -> TinselHTTPServer:
    return TinselHTTPServer((host, port), agent)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tinsel dashboard server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    args = parser.parse_args(argv)

    agent = build_agent()
    server = create_server(agent, args.host, args.port)
    print(f"{APP_NAME} {__version__} listening on http://{args.host}:{args.port}", flush=True)
    print(f"data_dir={agent.store.data_dir} watch_repos={agent.settings().get('watch_repos')}", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

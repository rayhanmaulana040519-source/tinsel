"""Sprites connector gateway client.

Tinsel never reads a provider API key. It asks the Sprites gateway which
connectors this Sprite can use, then calls their gateway_base_url. The gateway
identifies the calling Sprite and attaches the stored credential.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


DEFAULT_GATEWAY_ENDPOINTS = (
    "http://sprite.internal/v1/gateway",  # Sprites 2
    "https://api.sprites.dev/v1/gateway",  # Sprites 1 (legacy)
)

PROVIDER_LABELS = {
    "github": "GitHub",
    "openrouter": "OpenRouter",
}


class GatewayError(RuntimeError):
    """A connector or gateway call failed."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = int(status)
        self.code = code
        self.message = message
        self.metadata = metadata or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "metadata": self.metadata,
        }


def _labels(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, provider.replace("_", " ").title())


def _error_from_response(status: int, raw: bytes) -> tuple[str, str, dict[str, Any]]:
    text = raw.decode("utf-8", "replace").strip()
    parsed: Any = None
    try:
        parsed = json.loads(text) if text else None
    except ValueError:
        parsed = None

    code = f"http_{status}"
    message = ""
    metadata: dict[str, Any] = {}
    if isinstance(parsed, dict):
        err = parsed.get("error")
        if isinstance(err, dict):
            code = str(err.get("code") or code)
            message = str(err.get("message") or "").strip()
            if isinstance(err.get("metadata"), dict):
                metadata = err["metadata"]
        elif isinstance(err, str):
            message = err.strip()
            code = str(parsed.get("code") or code)
        if not message:
            message = str(parsed.get("message") or parsed.get("detail") or "").strip()
    if not message:
        message = text[:300] if text else f"Gateway returned HTTP {status}"
    return code, message, metadata


class GatewayClient:
    """Discovers connectors and forwards calls through the Sprites gateway."""

    def __init__(
        self,
        endpoints: list[str] | tuple[str, ...] | None = None,
        cache_ttl: float = 10.0,
        list_timeout: float = 4.0,
        call_timeout: float = 45.0,
    ) -> None:
        if endpoints is None:
            env = os.environ.get("TINSEL_GATEWAY_ENDPOINTS", "").strip()
            if env:
                endpoints = tuple(part.strip().rstrip("/") for part in env.split(",") if part.strip())
            else:
                endpoints = DEFAULT_GATEWAY_ENDPOINTS
        self.endpoints = tuple(e.rstrip("/") for e in endpoints)
        self.cache_ttl = cache_ttl
        self.list_timeout = list_timeout
        self.call_timeout = call_timeout
        self._cached_listing: dict[str, Any] | None = None
        self._cached_at: float = 0.0

    # -------------------------------------------------------------- discovery
    def _empty_listing(self, error: str) -> dict[str, Any]:
        return {
            "ok": False,
            "endpoint": None,
            "error": error,
            "connections": {},
            "restricted": {},
            "available": {},
            "all_connections": [],
            "fetched_at": time.time(),
        }

    @staticmethod
    def normalize_listing(data: dict[str, Any], endpoint: str) -> dict[str, Any]:
        connections: dict[str, dict[str, Any]] = {}
        all_connections: list[dict[str, Any]] = []
        raw_connections = data.get("connections") or []
        if isinstance(raw_connections, list):
            for conn in raw_connections:
                if not isinstance(conn, dict):
                    continue
                provider = str(conn.get("provider") or "").strip()
                if not provider:
                    continue
                all_connections.append(conn)
                connections.setdefault(provider, conn)

        def by_provider(value: Any) -> dict[str, dict[str, Any]]:
            result: dict[str, dict[str, Any]] = {}
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and item.get("provider"):
                        result.setdefault(str(item["provider"]), item)
            elif isinstance(value, dict):
                for provider, item in value.items():
                    if isinstance(item, dict):
                        result.setdefault(str(provider), item)
            return result

        return {
            "ok": True,
            "endpoint": endpoint,
            "error": "",
            "connections": connections,
            "restricted": by_provider(data.get("restricted")),
            "available": by_provider(data.get("available")),
            "all_connections": all_connections,
            "fetched_at": time.time(),
        }

    def list_connectors(self, force: bool = False) -> dict[str, Any]:
        now = time.time()
        if not force and self._cached_listing is not None:
            ttl = self.cache_ttl if self._cached_listing.get("ok") else 2.0
            if now - self._cached_at < ttl:
                return self._cached_listing

        errors: list[str] = []
        for endpoint in self.endpoints:
            url = endpoint + "/list"
            try:
                req = urllib.request.Request(
                    url,
                    headers={"Accept": "application/json", "User-Agent": "Tinsel/0.1"},
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=self.list_timeout) as resp:
                    raw = resp.read()
                    data = json.loads(raw.decode("utf-8"))
                if isinstance(data, dict) and any(
                    key in data for key in ("connections", "restricted", "available")
                ):
                    listing = self.normalize_listing(data, endpoint)
                    self._cached_listing = listing
                    self._cached_at = now
                    return listing
                errors.append(f"{endpoint}: unexpected response")
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", "replace")[:120]
                except Exception:
                    pass
                errors.append(f"{endpoint}: HTTP {exc.code} {detail}".strip())
            except Exception as exc:  # connection refused, timeout, bad JSON
                errors.append(f"{endpoint}: {type(exc).__name__}")

        listing = self._empty_listing(
            "Could not reach the Sprites connector gateway. "
            "This usually means Tinsel is not running inside a Sprite."
        )
        listing["details"] = errors[:2]
        self._cached_listing = listing
        self._cached_at = now
        return listing

    def status_for(self, listing: dict[str, Any], provider: str) -> dict[str, Any]:
        label = _labels(provider)
        status = {
            "provider": provider,
            "display_name": label,
            "status": "missing",
            "account": None,
            "reason": "",
            "setup_url": "",
            "manage_url": "",
            "request_scopes_url": "",
        }
        if not listing.get("ok"):
            status["status"] = "gateway_unavailable"
            status["reason"] = listing.get("error", "Connector gateway unavailable")
            return status

        conn = listing.get("connections", {}).get(provider)
        if conn:
            status["status"] = "connected"
            status["account"] = conn.get("username") or None
            status["manage_url"] = str(conn.get("manage_url") or "")
            status["request_scopes_url"] = str(conn.get("request_scopes_url") or "")
            return status

        restricted = listing.get("restricted", {}).get(provider)
        if restricted:
            status["status"] = "restricted"
            status["reason"] = str(
                restricted.get("access_reason")
                or restricted.get("reason")
                or "This connector exists but does not grant access to this Sprite."
            )
            status["manage_url"] = str(restricted.get("manage_url") or "")
            return status

        available = listing.get("available", {}).get(provider)
        if available:
            status["status"] = "available"
            status["setup_url"] = str(available.get("setup_url") or "")
            return status
        return status

    def connection(self, listing: dict[str, Any], provider: str) -> dict[str, Any] | None:
        if not listing.get("ok"):
            return None
        return listing.get("connections", {}).get(provider)

    # ------------------------------------------------------------------ calls
    def call(
        self,
        provider: str,
        path: str,
        method: str = "GET",
        payload: Any = None,
        timeout: float | None = None,
        headers: dict[str, str] | None = None,
        listing: dict[str, Any] | None = None,
    ) -> Any:
        listing = listing or self.list_connectors(force=False)
        if not listing.get("ok"):
            raise GatewayError(
                503,
                "gateway_unavailable",
                listing.get("error") or "Sprites connector gateway is unavailable.",
            )

        conn = self.connection(listing, provider)
        if conn is None:
            status = self.status_for(listing, provider)
            label = status["display_name"]
            meta = {
                "setup_url": status.get("setup_url") or "",
                "manage_url": status.get("manage_url") or "",
                "request_scopes_url": status.get("request_scopes_url") or "",
            }
            if status["status"] == "available":
                raise GatewayError(
                    409,
                    "connector_not_connected",
                    f"{label} is not connected yet. Set up the {label} connector in the Fly.io dashboard, grant this Sprite access, then try again.",
                    meta,
                )
            if status["status"] == "restricted":
                raise GatewayError(
                    403,
                    "connector_restricted",
                    f"{label} is connected but this Sprite is not allowed to use it. {status.get('reason') or ''}".strip(),
                    meta,
                )
            raise GatewayError(
                404,
                "connector_missing",
                f"{label} connector is not available in this organization.",
                meta,
            )

        base = str(conn.get("gateway_base_url") or "").rstrip("/")
        if not base:
            raise GatewayError(
                502,
                "connector_misconfigured",
                f"The {_labels(provider)} connector has no gateway URL.",
            )
        url = base + "/" + str(path).lstrip("/")
        req_headers = {"Accept": "application/json", "User-Agent": "Tinsel/0.1"}
        if provider == "github":
            req_headers["X-GitHub-Api-Version"] = "2022-11-28"
        if headers:
            req_headers.update(headers)

        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req_headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=req_headers, method=method.upper())
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.call_timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            code, message, metadata = _error_from_response(exc.code, exc.read())
            if exc.code in (401, 403) and not metadata.get("manage_url"):
                metadata["manage_url"] = conn.get("manage_url") or ""
            if exc.code == 403 and "endpoint" in message.lower():
                message += " Check the connector's allowed endpoints in the Fly.io dashboard."
            raise GatewayError(exc.code, code, message, metadata) from None
        except urllib.error.URLError as exc:
            raise GatewayError(
                502,
                "gateway_unreachable",
                f"Could not reach the {_labels(provider)} connector gateway: {exc.reason}",
            ) from None
        except TimeoutError:
            raise GatewayError(
                504,
                "gateway_timeout",
                f"The {_labels(provider)} connector call timed out.",
            ) from None

        if not raw:
            return {}
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            return {"raw": raw.decode("utf-8", "replace")[:2000]}

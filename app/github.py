"""GitHub operations performed through the Sprites GitHub connector."""

from __future__ import annotations

import re
import time
import urllib.parse
from typing import Any

from .gateway import GatewayClient, GatewayError


_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")

_LABEL_COLORS = {
    "urgent": "d93f0b",
    "critical": "b60205",
    "priority": "e9b949",
    "bug": "d73a4a",
    "triage": "1d76db",
    "next": "2da44e",
    "naughty": "9b1c1c",
    "nice": "2da44e",
    "tinsel": "bf8700",
}


def normalize_repo(value: Any) -> str | None:
    """Normalize owner/repo, GitHub URLs and *.git suffixes into owner/repo."""
    if not isinstance(value, str):
        return None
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


def _label_color(name: str) -> str:
    lower = name.lower()
    for word, color in _LABEL_COLORS.items():
        if word in lower:
            return color
    return "bf8700"


class GitHubClient:
    """Thin GitHub REST client that only talks through the connector gateway."""

    def __init__(self, gateway: GatewayClient) -> None:
        self.gateway = gateway
        self._user_cache: tuple[float, dict[str, Any]] | None = None

    def _call(
        self,
        path: str,
        method: str = "GET",
        payload: Any = None,
        listing: dict[str, Any] | None = None,
    ) -> Any:
        return self.gateway.call("github", path, method=method, payload=payload, timeout=30, listing=listing)

    def get_user(self, force: bool = False) -> dict[str, Any]:
        now = time.monotonic()
        if not force and self._user_cache and now - self._user_cache[0] < 60:
            return self._user_cache[1]
        data = self._call("/user")
        if not isinstance(data, dict):
            raise GatewayError(502, "github_bad_response", "GitHub returned an unexpected profile response.")
        user = {
            "login": str(data.get("login") or ""),
            "name": str(data.get("name") or ""),
            "avatar_url": str(data.get("avatar_url") or ""),
            "html_url": str(data.get("html_url") or ""),
        }
        self._user_cache = (now, user)
        return user

    def get_repo(self, repo: str) -> dict[str, Any]:
        data = self._call(f"/repos/{repo}")
        if not isinstance(data, dict):
            raise GatewayError(502, "github_bad_response", "GitHub returned an unexpected repository response.")
        return {
            "full_name": str(data.get("full_name") or repo),
            "private": bool(data.get("private")),
            "default_branch": str(data.get("default_branch") or ""),
            "open_issues_count": int(data.get("open_issues_count") or 0),
            "html_url": str(data.get("html_url") or f"https://github.com/{repo}"),
            "description": str(data.get("description") or ""),
        }

    def list_open_items(self, repo: str, limit: int = 25) -> list[dict[str, Any]]:
        """Return open issues and pull requests for a repo (GitHub lists both)."""
        per_page = max(1, min(int(limit), 50))
        data = self._call(
            f"/repos/{repo}/issues?state=open&per_page={per_page}&sort=updated&direction=desc"
        )
        if not isinstance(data, list):
            return []
        items: list[dict[str, Any]] = []
        for raw in data[:limit]:
            if not isinstance(raw, dict):
                continue
            number = raw.get("number")
            if not isinstance(number, int):
                continue
            labels = []
            raw_labels = raw.get("labels") or []
            if isinstance(raw_labels, list):
                for label in raw_labels:
                    name = label.get("name") if isinstance(label, dict) else label
                    if name:
                        labels.append(str(name)[:60])
            user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
            is_pr = "pull_request" in raw and raw.get("pull_request") is not None
            items.append(
                {
                    "repo": repo,
                    "number": number,
                    "title": str(raw.get("title") or "Untitled")[:240],
                    "kind": "pr" if is_pr else "issue",
                    "body": str(raw.get("body") or "")[:700],
                    "labels": labels[:10],
                    "author": str(user.get("login") or "unknown")[:80],
                    "updated_at": str(raw.get("updated_at") or ""),
                    "created_at": str(raw.get("created_at") or ""),
                    "comments": int(raw.get("comments") or 0),
                    "draft": bool(raw.get("draft")),
                    "html_url": str(raw.get("html_url") or f"https://github.com/{repo}/issues/{number}"),
                }
            )
        return items

    def create_issue(
        self,
        repo: str,
        title: str,
        body: str,
        labels: list[str] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"title": title, "body": body}
        if labels:
            self.ensure_labels(repo, labels)
            payload["labels"] = labels
        data = self._call(f"/repos/{repo}/issues", method="POST", payload=payload)
        if not isinstance(data, dict):
            raise GatewayError(502, "github_bad_response", "GitHub returned an unexpected issue response.")
        return {
            "number": data.get("number"),
            "html_url": str(data.get("html_url") or ""),
            "title": str(data.get("title") or title),
        }

    def find_issue_by_title(self, repo: str, title: str) -> dict[str, Any] | None:
        """Find an issue (not a PR) in repo whose title matches exactly."""
        data = self._call(f"/repos/{repo}/issues?state=all&per_page=50&sort=created&direction=desc")
        if not isinstance(data, list):
            return None
        for raw in data:
            if not isinstance(raw, dict) or raw.get("pull_request") is not None:
                continue
            if str(raw.get("title") or "") == title:
                return {
                    "number": raw.get("number"),
                    "html_url": str(raw.get("html_url") or ""),
                    "title": str(raw.get("title") or ""),
                    "body": str(raw.get("body") or ""),
                }
        return None

    def update_issue(
        self,
        repo: str,
        number: int,
        title: str | None = None,
        body: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if title is not None:
            payload["title"] = title
        if body is not None:
            payload["body"] = body
        data = self._call(f"/repos/{repo}/issues/{int(number)}", method="PATCH", payload=payload)
        if not isinstance(data, dict):
            raise GatewayError(502, "github_bad_response", "GitHub returned an unexpected issue response.")
        return {
            "number": data.get("number"),
            "html_url": str(data.get("html_url") or ""),
            "title": str(data.get("title") or title or ""),
        }

    def ensure_labels(self, repo: str, labels: list[str]) -> None:
        existing: set[str] = set()
        try:
            data = self._call(f"/repos/{repo}/labels?per_page=100")
            if isinstance(data, list):
                for label in data:
                    if isinstance(label, dict) and label.get("name"):
                        existing.add(str(label["name"]))
        except GatewayError:
            pass
        for name in labels:
            if name in existing:
                continue
            try:
                self._call(
                    f"/repos/{repo}/labels",
                    method="POST",
                    payload={"name": name, "color": _label_color(name)},
                )
            except GatewayError as exc:
                # 422 means the label already exists (perhaps a race); other errors
                # will surface when adding the label to the issue.
                if exc.status != 422:
                    raise

    def _ensure_labels(self, repo: str, labels: list[str]) -> None:
        self.ensure_labels(repo, labels)

    def add_labels(self, repo: str, number: int, labels: list[str]) -> dict[str, Any]:
        path = f"/repos/{repo}/issues/{int(number)}/labels"
        try:
            data = self._call(path, method="POST", payload={"labels": labels})
        except GatewayError as exc:
            if exc.status not in (404, 422):
                raise
            self._ensure_labels(repo, labels)
            data = self._call(path, method="POST", payload={"labels": labels})
        applied = []
        if isinstance(data, list):
            applied = [str(x.get("name")) for x in data if isinstance(x, dict) and x.get("name")]
        return {"applied": applied or labels}

    def comment_issue(self, repo: str, number: int, body: str) -> dict[str, Any]:
        data = self._call(
            f"/repos/{repo}/issues/{int(number)}/comments",
            method="POST",
            payload={"body": body},
        )
        if not isinstance(data, dict):
            raise GatewayError(502, "github_bad_response", "GitHub returned an unexpected comment response.")
        return {"id": data.get("id"), "html_url": str(data.get("html_url") or "")}

    def parse_repo(self, repo: str) -> str | None:
        return normalize_repo(repo)

    def repo_url(self, repo: str) -> str:
        return f"https://github.com/{urllib.parse.quote(repo, safe='/')}"

"""The Tinsel agent: connector-backed GitHub briefings, tasks, and safe actions."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import APP_NAME, __version__
from .gateway import GatewayClient, GatewayError
from .github import GitHubClient, normalize_repo
from .llm import (
    OpenRouterPlanner,
    PlannerError,
    allowed_action_repos,
    heuristic_plan,
)
from .store import Store, DEFAULT_SETTINGS, utc_now


MAX_REPOS = 4
MAX_ITEMS_PER_REPO = 12
MAX_FETCH_PER_REPO = 30
MAX_ITEMS_TOTAL = 48
MAX_ACTIONS = 4
MAX_TASK_ACTIONS = 4

_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,100}$")
_LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _./-]{0,49}$")
_PRIORITIES = ("high", "normal", "low")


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


def _normalize_labels(value: Any, limit: int = 3) -> list[str]:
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
        if len(labels) >= limit:
            break
    return labels


def _normalize_int_list(value: Any, limit: int = 50) -> list[int]:
    if value is None:
        return []
    if isinstance(value, str):
        raw: list[Any] = [part.strip() for part in re.split(r"[\s,;]+", value) if part.strip()]
    elif isinstance(value, list):
        raw = value
    else:
        raise AgentError("invalid_settings", "Muted issues must be a list of issue numbers.", 400)
    numbers: list[int] = []
    for entry in raw:
        try:
            number = int(entry)
        except (TypeError, ValueError):
            raise AgentError("invalid_settings", f"Invalid muted issue number: {entry!r}.", 400) from None
        if number <= 0 or number > 1_000_000_000:
            raise AgentError("invalid_settings", f"Invalid muted issue number: {entry!r}.", 400)
        if number not in numbers:
            numbers.append(number)
        if len(numbers) >= limit:
            break
    return numbers


# ----------------------------------------------------------------- config
def default_repo_config() -> dict[str, Any]:
    return {"priority": "normal", "labels": [], "muted_issues": [], "brief_repo": ""}


def normalize_repo_config(value: Any, current: dict[str, Any] | None = None) -> dict[str, Any]:
    base = default_repo_config()
    if isinstance(current, dict):
        base.update({k: current[k] for k in base if k in current})
    if not isinstance(value, dict):
        return base
    priority = str(value.get("priority", base["priority"]) or "normal").strip().lower()
    if priority not in _PRIORITIES:
        raise AgentError("invalid_settings", "Priority must be high, normal or low.", 400)
    base["priority"] = priority
    if "labels" in value:
        base["labels"] = _normalize_labels(value.get("labels"), limit=5)
    if "muted_issues" in value:
        base["muted_issues"] = _normalize_int_list(value.get("muted_issues"))
    if "brief_repo" in value:
        raw_brief = value.get("brief_repo")
        if raw_brief is None or str(raw_brief).strip() == "":
            base["brief_repo"] = ""
        else:
            repo = normalize_repo(str(raw_brief))
            if repo is None:
                raise AgentError("invalid_settings", "Per-repo brief destination must be a valid owner/repo.", 400)
            base["brief_repo"] = repo
    return base


def repo_config(settings: dict[str, Any], repo: str) -> dict[str, Any]:
    configs = settings.get("repo_configs") if isinstance(settings.get("repo_configs"), dict) else {}
    raw = configs.get(repo) if isinstance(configs.get(repo), dict) else {}
    config = default_repo_config()
    config.update({key: raw[key] for key in config if key in raw})
    return config


def destination_for(repo: str, settings: dict[str, Any]) -> str:
    config = repo_config(settings, repo)
    destination = normalize_repo(config.get("brief_repo") or "")
    if destination:
        return destination
    global_brief = normalize_repo(settings.get("brief_repo") or "")
    return global_brief or repo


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

    existing_configs = current.get("repo_configs") if isinstance(current.get("repo_configs"), dict) else {}
    incoming_configs: dict[str, Any] | None = None
    if "repo_configs" in payload:
        if not isinstance(payload.get("repo_configs"), dict):
            raise AgentError("invalid_settings", "repo_configs must be an object keyed by owner/repo.", 400)
        incoming_configs = payload["repo_configs"]
    merged_configs: dict[str, Any] = {}
    for repo in merged.get("watch_repos") or []:
        existing = existing_configs.get(repo) if isinstance(existing_configs.get(repo), dict) else None
        if incoming_configs is not None and repo in incoming_configs:
            merged_configs[repo] = normalize_repo_config(incoming_configs.get(repo), existing)
        elif existing is not None:
            merged_configs[repo] = normalize_repo_config(existing)
        else:
            merged_configs[repo] = default_repo_config()
    merged["repo_configs"] = merged_configs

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


# ------------------------------------------------------------------- plans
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
    max_actions: int = MAX_ACTIONS,
) -> dict[str, Any]:
    """Make an LLM plan safe: canonical items only, bounded allowlisted actions."""
    raw_plan = raw_plan if isinstance(raw_plan, dict) else {}
    index = _item_index(items)
    watch_repos = [r for r in (normalize_repo(x) for x in settings.get("watch_repos") or []) if r]
    allowed_repos = set(allowed_action_repos(settings))
    allowed_repos.update(watch_repos)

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
            if len(actions) >= max_actions:
                break
            if not isinstance(entry, dict):
                continue
            action_type = str(entry.get("type") or "").strip().lower()
            raw_repo = normalize_repo(entry.get("repo"))
            if raw_repo is None or raw_repo not in allowed_repos:
                continue
            reason = _trim(entry.get("reason"), 200)

            if action_type == "label":
                if raw_repo not in watch_repos:
                    continue
                try:
                    number = int(entry.get("number"))
                except (TypeError, ValueError):
                    continue
                labels = _normalize_labels(entry.get("labels"))
                if not labels or (raw_repo, number) not in index:
                    continue
                action = {
                    "type": "label",
                    "repo": raw_repo,
                    "number": number,
                    "labels": labels,
                    "reason": reason,
                }
                dedupe_key = ("label", raw_repo, number, tuple(labels))
            elif action_type == "comment":
                if raw_repo not in watch_repos:
                    continue
                try:
                    number = int(entry.get("number"))
                except (TypeError, ValueError):
                    continue
                body = _trim(entry.get("body"), 2000)
                if not body or (raw_repo, number) not in index:
                    continue
                action = {
                    "type": "comment",
                    "repo": raw_repo,
                    "number": number,
                    "body": body,
                    "reason": reason,
                }
                dedupe_key = ("comment", raw_repo, number, body)
            elif action_type == "create_issue":
                # Route new issues to the repo's configured brief destination.
                repo = destination_for(raw_repo, settings) if raw_repo in watch_repos else raw_repo
                if repo not in allowed_repos:
                    continue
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
        if not isinstance(merged.get("repo_configs"), dict):
            merged["repo_configs"] = {}
        return merged

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        merged = validate_settings(payload, self.settings())
        for key in DEFAULT_SETTINGS:
            self.store.set_setting(key, merged[key])
        return merged

    def set_snooze(self, repo: str, number: int, days: int | None = None, remove: bool = False) -> None:
        settings = self.settings()
        normalized = normalize_repo(repo)
        watch = [normalize_repo(r) for r in settings.get("watch_repos") or []]
        if normalized is None or normalized not in watch:
            raise AgentError("invalid_repo", "That repository is not in Tinsel's watchlist.", 400)
        try:
            issue_number = int(number)
        except (TypeError, ValueError):
            raise AgentError("invalid_issue", "Issue number must be a positive integer.", 400) from None
        if issue_number <= 0:
            raise AgentError("invalid_issue", "Issue number must be a positive integer.", 400)
        if remove or days is None or int(days) == 0:
            self.store.remove_snooze(normalized, issue_number)
            return
        try:
            days_int = int(days)
        except (TypeError, ValueError):
            raise AgentError("invalid_days", "Snooze days must be a number from 1 to 30.", 400) from None
        if days_int < 1 or days_int > 30:
            raise AgentError("invalid_days", "Snooze days must be a number from 1 to 30.", 400)
        until = (datetime.now(timezone.utc) + timedelta(days=days_int)).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.store.add_snooze(normalized, issue_number, until)

    def set_muted(self, repo: str, number: int, muted: bool = True) -> None:
        settings = self.settings()
        normalized = normalize_repo(repo)
        watch = [normalize_repo(r) for r in settings.get("watch_repos") or []]
        if normalized is None or normalized not in watch:
            raise AgentError("invalid_repo", "That repository is not in Tinsel's watchlist.", 400)
        try:
            issue_number = int(number)
        except (TypeError, ValueError):
            raise AgentError("invalid_issue", "Issue number must be a positive integer.", 400) from None
        if issue_number <= 0:
            raise AgentError("invalid_issue", "Issue number must be a positive integer.", 400)
        configs = json.loads(json.dumps(settings.get("repo_configs") or {}))
        cfg = repo_config(settings, normalized)
        muted_list = [int(x) for x in cfg.get("muted_issues") or []]
        if muted:
            if issue_number not in muted_list:
                muted_list.append(issue_number)
            self.store.remove_snooze(normalized, issue_number)
        else:
            muted_list = [x for x in muted_list if x != issue_number]
        cfg["muted_issues"] = muted_list[:50]
        configs[normalized] = cfg
        self.store.set_setting("repo_configs", configs)

    # --------------------------------------------------------------- schedule
    def schedule_info(self, now: datetime | None = None) -> dict[str, Any]:
        stored = self.store.get_setting("brief_schedule")
        stored = stored if isinstance(stored, dict) else {}
        use_env = "TINSEL_BRIEF_ENABLED" in os.environ or not stored
        if use_env:
            enabled = os.environ.get("TINSEL_BRIEF_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}
            try:
                hour = int(os.environ.get("TINSEL_BRIEF_HOUR", "7"))
            except ValueError:
                hour = 7
            try:
                minute = int(os.environ.get("TINSEL_BRIEF_MINUTE", "0"))
            except ValueError:
                minute = 0
            tz_name = (os.environ.get("TINSEL_BRIEF_TIMEZONE") or "UTC").strip() or "UTC"
            automation = (os.environ.get("TINSEL_BRIEF_AUTOMATION") or "morning-brief").strip() or "morning-brief"
        else:
            enabled = bool(stored.get("enabled"))
            try:
                hour = int(stored.get("hour", 7))
            except (TypeError, ValueError):
                hour = 7
            try:
                minute = int(stored.get("minute", 0))
            except (TypeError, ValueError):
                minute = 0
            tz_name = str(stored.get("timezone") or "UTC").strip() or "UTC"
            automation = str(stored.get("automation") or "morning-brief").strip() or "morning-brief"
        hour = hour if 0 <= hour <= 23 else 7
        minute = minute if 0 <= minute <= 59 else 0
        info: dict[str, Any] = {
            "enabled": enabled,
            "automation": automation,
            "hour": hour,
            "minute": minute,
            "timezone": tz_name,
            "cron": f"{minute} {hour} * * *",
            "next_wake": "",
            "next_runs": [],
        }
        if not enabled:
            return info
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            tz = timezone.utc
            info["timezone"] = "UTC"
        now_utc = now or datetime.now(timezone.utc)
        if now_utc.tzinfo is None:
            now_utc = now_utc.replace(tzinfo=timezone.utc)
        now_local = now_utc.astimezone(tz)
        candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now_local:
            candidate += timedelta(days=1)
        info["next_wake"] = candidate.isoformat()
        info["next_runs"] = [(candidate + timedelta(days=offset)).isoformat() for offset in range(5)]
        return info

    def _brief_day(self) -> str:
        tz_name = self.schedule_info().get("timezone") or "UTC"
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            tz = timezone.utc
        return datetime.now(timezone.utc).astimezone(tz).strftime("%Y-%m-%d")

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
            "latest_run": self.store.get_latest_run(),
            "runs": self.store.list_runs(limit=8),
            "recent_actions": self.store.list_recent_actions(limit=10),
            "memories": self.store.list_memories(limit=6),
            "asks": self.store.list_asks(limit=6),
            "snoozes": self.store.list_snoozes(active_only=True),
            "schedule": self.schedule_info(),
            "stats": self.store.stats(),
            "operator": {"required": True, "authenticated": False},
            "server_time": utc_now(),
        }

    # --------------------------------------------------------------- context
    def _assert_github(self, listing: dict[str, Any]) -> None:
        github_status = self.gateway.status_for(listing, "github")
        if github_status.get("status") == "connected":
            return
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

    def _normalized_watch_repos(self, settings: dict[str, Any]) -> list[str]:
        repos: list[str] = []
        for entry in settings.get("watch_repos") or []:
            repo = normalize_repo(entry)
            if repo and repo not in repos:
                repos.append(repo)
        return repos

    def _gather_context(
        self,
        settings: dict[str, Any],
        warnings: list[str],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Fetch open items for watched repos, applying priority order and filters."""
        watch_repos = self._normalized_watch_repos(settings)
        priority_rank = {"high": 0, "normal": 1, "low": 2}
        ordered = sorted(
            watch_repos,
            key=lambda repo: priority_rank.get(repo_config(settings, repo).get("priority", "normal"), 1),
        )
        snoozes = {
            (str(item["repo"]), int(item["number"]))
            for item in self.store.list_snoozes(active_only=True)
        }
        items: list[dict[str, Any]] = []
        repo_stats: list[dict[str, Any]] = []
        warned_cap = False

        for repo in ordered:
            config = repo_config(settings, repo)
            stat = {
                "repo": repo,
                "priority": config.get("priority") or "normal",
                "destination": destination_for(repo, settings),
                "focus_labels": list(config.get("labels") or []),
                "open_items": 0,
                "considered": 0,
                "muted_filtered": 0,
                "snoozed_filtered": 0,
                "label_filtered": 0,
                "status": "ok",
                "error": "",
            }
            try:
                raw_items = self.github.list_open_items(repo, limit=MAX_FETCH_PER_REPO)
            except GatewayError as exc:
                stat["status"] = "error"
                stat["error"] = exc.message
                warnings.append(f"Could not read {repo}: {exc.message}")
                repo_stats.append(stat)
                continue

            stat["open_items"] = len(raw_items)
            muted = {int(n) for n in config.get("muted_issues") or []}
            focus = {str(label).lower() for label in config.get("labels") or []}
            filtered: list[dict[str, Any]] = []
            for item in raw_items:
                number = item.get("number")
                if not isinstance(number, int):
                    continue
                if number in muted:
                    stat["muted_filtered"] += 1
                    continue
                if (repo, number) in snoozes:
                    stat["snoozed_filtered"] += 1
                    continue
                if focus:
                    item_labels = {str(label).lower() for label in item.get("labels") or []}
                    if not (item_labels & focus):
                        stat["label_filtered"] += 1
                        continue
                filtered.append(item)

            remaining = MAX_ITEMS_TOTAL - len(items)
            take = max(0, min(MAX_ITEMS_PER_REPO, remaining))
            chosen = filtered[:take]
            items.extend(chosen)
            stat["considered"] = len(chosen)
            if filtered and len(chosen) < len(filtered) and not warned_cap:
                warnings.append("Some open items were skipped because the brief limit was reached.")
                warned_cap = True
            repo_stats.append(stat)

        return items, repo_stats

    def _require_context(self, force_listing: bool = True) -> tuple[dict[str, Any], dict[str, Any]]:
        settings = self.settings()
        listing = self.gateway.list_connectors(force=force_listing)
        if not listing.get("ok"):
            raise AgentError(
                "gateway_unavailable",
                listing.get("error") or "The Sprites connector gateway is unavailable.",
                503,
            )
        self._assert_github(listing)
        watch_repos = self._normalized_watch_repos(settings)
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
        return settings, listing

    # -------------------------------------------------------------------- run
    def _brief_issue_body(
        self,
        day: str,
        final: dict[str, Any],
        repos: list[str],
        settings: dict[str, Any],
    ) -> str:
        lines = [
            f"## Tinsel Daily Brief — {day}",
            "",
            f"**{final['headline']}**",
            "",
            final["summary"],
            "",
        ]
        for section, key in (("Nice List", "nice"), ("Naughty List", "naughty")):
            lines.append(f"### {section}")
            entries = [entry for entry in final.get(key) or [] if entry.get("repo") in repos]
            if not entries:
                lines.append("- Nothing here today.")
            for entry in entries:
                lines.append(
                    f"- [ ] **{entry['repo']}#{entry['number']} — {entry['title']}** ({entry.get('kind', 'issue')})"
                )
                lines.append(f"  - Why: {entry.get('why', '')}")
                lines.append(f"  - Next: {entry.get('next_step', '')}")
            lines.append("")
        lines.append("### Routed repos")
        for repo in repos:
            config = repo_config(settings, repo)
            focus = ", ".join(config.get("labels") or []) or "all open items"
            lines.append(
                f"- `{repo}` · priority **{config.get('priority', 'normal')}** · focus: {focus} · "
                f"destination `{destination_for(repo, settings)}`"
            )
        lines.extend(
            [
                "",
                "---",
                "_Published by Tinsel on a Fly.io Sprite through the Sprites GitHub connector. "
                "If the morning run repeats today, Tinsel updates this same issue instead of opening another._",
            ]
        )
        return "\n".join(lines).strip() + "\n"

    def _publish_daily_briefs(
        self,
        final: dict[str, Any],
        settings: dict[str, Any],
        warnings: list[str],
    ) -> list[dict[str, Any]]:
        day = self._brief_day()
        groups: dict[str, list[str]] = {}
        for repo in self._normalized_watch_repos(settings):
            dest = destination_for(repo, settings)
            groups.setdefault(dest, []).append(repo)
        published: list[dict[str, Any]] = []
        title = f"Tinsel Daily Brief — {day}"
        for dest, repos in groups.items():
            body = self._brief_issue_body(day, final, repos, settings)
            entry: dict[str, Any] = {
                "repo": dest,
                "repos": repos,
                "number": None,
                "html_url": "",
                "status": "failed",
                "error": "",
                "title": title,
            }
            try:
                existing = self.github.find_issue_by_title(dest, title)
                if existing:
                    entry["number"] = existing.get("number")
                    entry["html_url"] = existing.get("html_url") or ""
                    if str(existing.get("body") or "").strip() == body.strip():
                        entry["status"] = "unchanged"
                    else:
                        updated = self.github.update_issue(dest, int(existing["number"]), body=body)
                        entry["html_url"] = updated.get("html_url") or entry["html_url"]
                        entry["status"] = "updated"
                else:
                    created = self.github.create_issue(dest, title, body, ["tinsel-brief"])
                    entry["number"] = created.get("number")
                    entry["html_url"] = created.get("html_url") or ""
                    entry["status"] = "created"
            except GatewayError as exc:
                entry["status"] = "failed"
                entry["error"] = exc.message
                warnings.append(f"Could not publish the daily brief to {dest}: {exc.message}")
            published.append(entry)
        return published

    def run(self, trigger: str = "manual", apply: bool = False, publish: bool = False) -> dict[str, Any]:
        started = time.monotonic()
        settings, listing = self._require_context(force_listing=True)
        warnings: list[str] = []
        items, repo_stats = self._gather_context(settings, warnings)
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

        published: list[dict[str, Any]] = []
        if publish:
            published = self._publish_daily_briefs(final, settings, warnings)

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
            "published": published,
            "repo_stats": repo_stats,
        }
        run_id = self.store.save_run(run_data, final["actions"], final["memory_notes"])
        if apply or settings.get("auto_apply"):
            return self.apply_actions(run_id)
        run = self.store.get_run(run_id)
        assert run is not None
        return run

    # ---------------------------------------------------------------- actions
    def _execute_action(self, action: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        settings = self.settings()
        watch_repos = set(self._normalized_watch_repos(settings))
        destinations = set(allowed_action_repos(settings))
        action_type = str(action.get("type") or "")
        repo = normalize_repo(action.get("repo"))
        if repo is None:
            return "failed", {"ok": False, "code": "repo_not_allowlisted", "message": "Invalid repository."}
        allowed = repo in destinations if action_type == "create_issue" else repo in watch_repos
        if not allowed:
            return "failed", {
                "ok": False,
                "code": "repo_not_allowlisted",
                "message": "That repository is no longer allowlisted.",
            }
        try:
            if action_type == "label":
                labels = list(action.get("labels") or [])
                if not labels:
                    return "failed", {"ok": False, "code": "invalid_action", "message": "No labels supplied."}
                result = self.github.add_labels(repo, int(action["number"]), labels)
                result["ok"] = True
                return "done", result
            if action_type == "comment":
                body = str(action.get("body") or "").strip()
                if not body:
                    return "failed", {"ok": False, "code": "invalid_action", "message": "Comment body is empty."}
                result = self.github.comment_issue(repo, int(action["number"]), body)
                result["ok"] = True
                return "done", result
            if action_type == "create_issue":
                result = self.github.create_issue(
                    repo,
                    str(action.get("title") or ""),
                    str(action.get("body") or ""),
                    list(action.get("labels") or []),
                )
                result["ok"] = True
                return "done", result
            return "failed", {
                "ok": False,
                "code": "unsupported_action",
                "message": f"Unsupported action type: {action_type}",
            }
        except GatewayError as exc:
            return "failed", {
                "ok": False,
                "status": exc.status,
                "code": exc.code,
                "message": exc.message,
                "metadata": exc.metadata,
            }
        except Exception as exc:  # keep one bad action from aborting the rest
            return "failed", {"ok": False, "code": "action_error", "message": str(exc)[:300]}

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

        for action in pending:
            status, result = self._execute_action(action)
            self.store.update_action(action["id"], status, result, utc_now())
        updated = self.store.get_run(run_id)
        assert updated is not None
        return updated

    # ------------------------------------------------------------------- ask
    def ask(self, prompt: str) -> dict[str, Any]:
        text = _trim(prompt, 500) if isinstance(prompt, str) else ""
        if not text:
            raise AgentError("invalid_prompt", "Tell Tinsel what you would like it to do first.", 400)
        settings, listing = self._require_context(force_listing=True)
        openrouter_status = self.gateway.status_for(listing, "openrouter")
        if openrouter_status.get("status") != "connected":
            extra = {
                "setup_url": openrouter_status.get("setup_url") or "",
                "manage_url": openrouter_status.get("manage_url") or "",
            }
            raise AgentError(
                "openrouter_not_connected",
                "Ask Tinsel needs the OpenRouter connector. Connect it in the Fly.io dashboard, then try again.",
                409,
                extra,
            )
        warnings: list[str] = []
        items, _repo_stats = self._gather_context(settings, warnings)
        memories = self.store.list_memories(limit=8)
        model = str(settings.get("model") or "openrouter/free")
        try:
            raw_plan = self.planner.plan_task(text, items, settings, memories)
        except (PlannerError, GatewayError) as exc:
            raise AgentError("planner_failed", "OpenRouter could not plan that task: " + str(exc), 502) from None

        final = finalize_plan(raw_plan, items, settings, max_actions=MAX_TASK_ACTIONS)
        reply = _trim(raw_plan.get("reply"), 500)
        if not reply:
            if final["actions"]:
                reply = f"Here is a plan with {len(final['actions'])} GitHub action{'s' if len(final['actions']) != 1 else ''}. Review it and approve when ready."
            else:
                reply = "I could not find a safe GitHub action for that request. Try naming an issue or asking me to open an issue."
        memory_note = f'Asked Tinsel: "{_trim(text, 140)}" → {_trim(reply, 180)}'
        ask_id = self.store.save_ask(
            prompt=text,
            reply=reply,
            planner="openrouter",
            model=model,
            memory_note=memory_note,
            warnings=warnings,
            actions=final["actions"],
        )
        for note in final["memory_notes"][:2]:
            self.store.add_memory(note, source="ask")
        if not final["actions"]:
            self.store.add_memory(memory_note, source="ask")
        ask = self.store.get_ask(ask_id)
        assert ask is not None
        return ask

    def apply_ask(self, ask_id: int, action_ids: list[int] | None = None) -> dict[str, Any]:
        ask = self.store.get_ask(ask_id)
        if ask is None:
            raise AgentError("ask_not_found", "That Tinsel request does not exist.", 404)
        pending = [a for a in ask.get("actions", []) if a.get("status") == "pending"]
        if action_ids is not None:
            try:
                wanted = {int(value) for value in action_ids}
            except (TypeError, ValueError):
                raise AgentError("invalid_actions", "action_ids must be a list of action ids.", 400) from None
            pending = [a for a in pending if a["id"] in wanted]
        if not pending:
            return ask

        for action in pending:
            status, result = self._execute_action(action)
            self.store.update_ask_action(action["id"], status, result, utc_now())

        updated = self.store.get_ask(ask_id)
        assert updated is not None
        actions = updated.get("actions", [])
        done = sum(1 for action in actions if action["status"] == "done")
        failed = sum(1 for action in actions if action["status"] == "failed")
        remaining = sum(1 for action in actions if action["status"] == "pending")
        if remaining:
            status = "pending"
        elif failed == 0:
            status = "done"
        elif done > 0:
            status = "partial"
        else:
            status = "failed"
        self.store.update_ask(ask_id, status=status)
        if not remaining:
            summary = f'{done} action{"s" if done != 1 else ""} delivered'
            if failed:
                summary += f", {failed} failed"
            self.store.add_memory(
                f'Asked Tinsel: "{_trim(updated.get("prompt", ""), 140)}" → {summary}.',
                source="ask",
            )
        refreshed = self.store.get_ask(ask_id)
        assert refreshed is not None
        return refreshed

    def dismiss_ask(self, ask_id: int) -> dict[str, Any]:
        ask = self.store.get_ask(ask_id)
        if ask is None:
            raise AgentError("ask_not_found", "That Tinsel request does not exist.", 404)
        pending = [a for a in ask.get("actions", []) if a.get("status") == "pending"]
        if not pending:
            return ask
        for action in pending:
            self.store.update_ask_action(
                action["id"],
                "cancelled",
                {"ok": True, "cancelled": True},
                utc_now(),
            )
        self.store.update_ask(ask_id, status="dismissed")
        self.store.add_memory(
            f'Asked Tinsel: "{_trim(ask.get("prompt", ""), 140)}" → dismissed without running actions.',
            source="ask",
        )
        refreshed = self.store.get_ask(ask_id)
        assert refreshed is not None
        return refreshed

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
        watch_repos = self._normalized_watch_repos(settings)
        lines.append("watch_repos: " + (", ".join(watch_repos) or "(none yet)"))
        for repo in watch_repos:
            config = repo_config(settings, repo)
            lines.append(
                f"  - {repo}: priority={config.get('priority')} focus={','.join(config.get('labels') or []) or 'all'} "
                f"destination={destination_for(repo, settings)} muted={len(config.get('muted_issues') or [])}"
            )
        lines.append("brief_repo: " + (settings.get("brief_repo") or "(none)"))
        lines.append("model: " + str(settings.get("model") or "openrouter/free"))
        schedule = self.schedule_info()
        if schedule.get("enabled"):
            lines.append(
                f"morning_brief: enabled ({schedule.get('automation')}) cron='{schedule.get('cron')}' "
                f"timezone={schedule.get('timezone')} next={schedule.get('next_wake')}"
            )
        else:
            lines.append("morning_brief: not configured (TINSEL_BRIEF_ENABLED is not 1)")
        lines.append(f"snoozed: {len(self.store.list_snoozes(active_only=True))}")
        lines.append(f"asks: {len(self.store.list_asks(limit=20))} recent")
        lines.append("data_dir: " + str(self.store.data_dir))
        return lines


def _print_run(run: dict[str, Any]) -> None:
    print(f"Run #{run['id']} · {run['created_at']} · trigger: {run.get('trigger')} · planner: {run['planner']} ({run['model']})")
    print(f"Headline: {run['headline']}")
    print(run["summary"])
    if run.get("warnings"):
        print("Warnings:")
        for warning in run["warnings"]:
            print("  - " + warning)
    if run.get("published"):
        print("\nPUBLISHED:")
        for entry in run["published"]:
            print(
                f"  - {entry.get('status')} {entry.get('repo')}#{entry.get('number') or '?'} "
                f"{entry.get('html_url') or entry.get('error') or ''}"
            )
    if run.get("repo_stats"):
        print("\nREPOS:")
        for stat in run["repo_stats"]:
            if stat.get("status") == "error":
                print(f"  - {stat.get('repo')}: error — {stat.get('error')}")
            else:
                print(
                    f"  - {stat.get('repo')}: {stat.get('open_items', 0)} open, {stat.get('considered', 0)} considered "
                    f"(muted {stat.get('muted_filtered', 0)}, snoozed {stat.get('snoozed_filtered', 0)}, "
                    f"label-filtered {stat.get('label_filtered', 0)}) → {stat.get('destination')}"
                )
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
    run_cmd.add_argument("--publish", action="store_true", help="Publish the brief as a GitHub issue in destination repos")

    morning_cmd = sub.add_parser("morning", help="Run the scheduled morning brief and publish it to GitHub")
    morning_cmd.add_argument("--apply", action="store_true", help="Also apply any proposed actions")
    morning_cmd.add_argument("--no-publish", action="store_true", help="Do not publish the brief issue")

    apply_cmd = sub.add_parser("apply", help="Apply pending actions from a run")
    apply_cmd.add_argument("--run-id", type=int, default=None)
    apply_cmd.add_argument("--action-id", type=int, action="append", default=None)

    ask_cmd = sub.add_parser("ask", help="Plan a natural-language task with OpenRouter")
    ask_cmd.add_argument("prompt")
    ask_cmd.add_argument("--apply", action="store_true", help="Apply the planned actions immediately")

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
            run = agent.run(trigger=args.trigger, apply=bool(args.apply), publish=bool(args.publish))
            _print_run(run)
            return 0
        if args.command == "morning":
            run = agent.run(trigger="scheduled", apply=bool(args.apply), publish=not args.no_publish)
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
        if args.command == "ask":
            ask = agent.ask(args.prompt)
            if args.apply and ask.get("status") == "pending":
                ask = agent.apply_ask(ask["id"])
            print(f"Ask #{ask['id']} · {ask['status']}")
            print(ask.get("reply") or "")
            for action in ask.get("actions") or []:
                target = f"{action['repo']}#{action.get('number') or 'new'}"
                print(f"  - [{action['status']}] {action['type']} {target}: {action.get('reason') or ''}")
                if action.get("result"):
                    print(f"    {json.dumps(action['result'])[:220]}")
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

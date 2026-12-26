"""SQLite persistence for Tinsel.

Everything Tinsel remembers lives in one SQLite database on the Sprite's disk:
settings, runs, proposed actions, delivered actions and short memory notes.
Provider credentials are never stored here; they stay in the Sprites gateway.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_SETTINGS: dict[str, Any] = {
    "watch_repos": [],
    "brief_repo": "",
    "auto_apply": False,
    "model": "openrouter/free",
    "repo_configs": {},
    "brief_schedule": {},
}

_REPO_RE = re.compile(r"(?:https?://github\.com/)?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")


def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp with a trailing Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _env_bool(value: str | None) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _parse_env_repos(value: str | None) -> list[str]:
    repos: list[str] = []
    for match in _REPO_RE.findall(str(value or "")):
        repo = match.strip()
        owner, name = repo.split("/", 1)
        if owner in {".", ".."} or name in {".", ".."}:
            continue
        if repo not in repos:
            repos.append(repo)
    return repos[:8]


class Store:
    """Small, dependency-free persistence layer."""

    def __init__(
        self,
        data_dir: str | Path | None = None,
        operator_key: str | None = None,
        seed_env: dict[str, str] | None = None,
    ) -> None:
        env = os.environ if seed_env is None else seed_env
        if data_dir is None:
            data_dir = env.get("TINSEL_DATA_DIR") or str(
                Path(__file__).resolve().parent.parent / "data"
            )
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "tinsel.db"
        self.operator_key_path = self.data_dir / "operator_key.txt"
        self._operator_key_generated = False
        self.operator_key = self._load_or_create_operator_key(
            operator_key or env.get("TINSEL_OPERATOR_KEY")
        )
        self._init_schema()
        self._seed_settings(env)

    # ------------------------------------------------------------------ setup
    def _load_or_create_operator_key(self, supplied: str | None) -> str:
        if supplied and supplied.strip():
            return supplied.strip()
        if self.operator_key_path.exists():
            existing = self.operator_key_path.read_text(encoding="utf-8").strip()
            if existing:
                return existing
        key = secrets.token_urlsafe(24)
        self.operator_key_path.write_text(key + "\n", encoding="utf-8")
        try:
            os.chmod(self.operator_key_path, 0o600)
        except OSError:
            pass
        self._operator_key_generated = True
        return key

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _ensure_column(self, conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    trigger TEXT NOT NULL,
                    headline TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    planner TEXT NOT NULL,
                    model TEXT,
                    nice_json TEXT NOT NULL,
                    naughty_json TEXT NOT NULL,
                    warnings_json TEXT NOT NULL DEFAULT '[]',
                    item_count INTEGER NOT NULL DEFAULT 0,
                    duration_ms INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    type TEXT NOT NULL,
                    repo TEXT NOT NULL,
                    number INTEGER,
                    title TEXT,
                    body TEXT,
                    labels_json TEXT,
                    reason TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    result_json TEXT,
                    created_at TEXT NOT NULL,
                    executed_at TEXT,
                    FOREIGN KEY(run_id) REFERENCES runs(id)
                );

                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    note TEXT NOT NULL,
                    source TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS snoozes (
                    repo TEXT NOT NULL,
                    number INTEGER NOT NULL,
                    until TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (repo, number)
                );

                CREATE TABLE IF NOT EXISTS asks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    prompt TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    reply TEXT NOT NULL DEFAULT '',
                    planner TEXT NOT NULL DEFAULT 'openrouter',
                    model TEXT NOT NULL DEFAULT '',
                    memory_note TEXT NOT NULL DEFAULT '',
                    warnings_json TEXT NOT NULL DEFAULT '[]'
                );

                CREATE TABLE IF NOT EXISTS ask_actions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ask_id INTEGER NOT NULL,
                    type TEXT NOT NULL,
                    repo TEXT NOT NULL,
                    number INTEGER,
                    title TEXT,
                    body TEXT,
                    labels_json TEXT,
                    reason TEXT,
                    status TEXT NOT NULL DEFAULT 'pending',
                    result_json TEXT,
                    created_at TEXT NOT NULL,
                    executed_at TEXT,
                    FOREIGN KEY(ask_id) REFERENCES asks(id)
                );

                CREATE INDEX IF NOT EXISTS idx_actions_run ON actions(run_id);
                CREATE INDEX IF NOT EXISTS idx_actions_status ON actions(status);
                CREATE INDEX IF NOT EXISTS idx_ask_actions_ask ON ask_actions(ask_id);
                """
            )
            # Migrations for databases created by Tinsel 0.1.0.
            self._ensure_column(conn, "runs", "published_json", "TEXT NOT NULL DEFAULT '[]'")
            self._ensure_column(conn, "runs", "repo_stats_json", "TEXT NOT NULL DEFAULT '[]'")

    def _seed_settings(self, env: dict[str, str]) -> None:
        """Seed first-run settings from deploy-time environment variables."""
        if self.get_setting("watch_repos") is None:
            self.set_setting("watch_repos", _parse_env_repos(env.get("TINSEL_WATCH_REPOS")))
        if self.get_setting("brief_repo") is None:
            brief = _parse_env_repos(env.get("TINSEL_BRIEF_REPO"))
            self.set_setting("brief_repo", brief[0] if brief else "")
        if self.get_setting("auto_apply") is None:
            self.set_setting("auto_apply", _env_bool(env.get("TINSEL_AUTO_APPLY")))
        if self.get_setting("model") is None:
            model = (env.get("TINSEL_MODEL") or "openrouter/free").strip()
            self.set_setting("model", model or "openrouter/free")
        if self.get_setting("repo_configs") is None:
            self.set_setting("repo_configs", {})
        if self.get_setting("brief_schedule") is None:
            self.set_setting("brief_schedule", {})
        # The HTTP service receives the schedule via environment variables. Persist
        # it so CLI runs (automations) use the same timezone without needing env.
        if "TINSEL_BRIEF_ENABLED" in env or "TINSEL_BRIEF_TIMEZONE" in env:
            try:
                hour = int(env.get("TINSEL_BRIEF_HOUR", "7"))
            except (TypeError, ValueError):
                hour = 7
            try:
                minute = int(env.get("TINSEL_BRIEF_MINUTE", "0"))
            except (TypeError, ValueError):
                minute = 0
            self.set_setting(
                "brief_schedule",
                {
                    "enabled": _env_bool(env.get("TINSEL_BRIEF_ENABLED")),
                    "hour": hour if 0 <= hour <= 23 else 7,
                    "minute": minute if 0 <= minute <= 59 else 0,
                    "timezone": (env.get("TINSEL_BRIEF_TIMEZONE") or "UTC").strip() or "UTC",
                    "automation": (env.get("TINSEL_BRIEF_AUTOMATION") or "morning-brief").strip() or "morning-brief",
                },
            )

    # ------------------------------------------------------------------ auth
    def check_operator_key(self, provided: str | None) -> bool:
        if not provided:
            return False
        return hmac.compare_digest(str(provided), self.operator_key)

    # -------------------------------------------------------------- settings
    def get_setting(self, key: str, default: Any = None) -> Any:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except (TypeError, ValueError):
            return default

    def set_setting(self, key: str, value: Any) -> None:
        if key not in DEFAULT_SETTINGS:
            raise ValueError(f"Unknown setting: {key}")
        now = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), now),
            )

    def all_settings(self) -> dict[str, Any]:
        merged = json.loads(json.dumps(DEFAULT_SETTINGS))
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        for row in rows:
            if row["key"] in merged:
                try:
                    merged[row["key"]] = json.loads(row["value"])
                except (TypeError, ValueError):
                    pass
        return merged

    # ------------------------------------------------------------------ runs
    def save_run(self, run: dict[str, Any], actions: list[dict[str, Any]], notes: list[str]) -> int:
        now = utc_now()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO runs (
                    created_at, trigger, headline, summary, planner, model,
                    nice_json, naughty_json, warnings_json, item_count, duration_ms,
                    published_json, repo_stats_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    run.get("trigger", "manual"),
                    run.get("headline", ""),
                    run.get("summary", ""),
                    run.get("planner", "fallback"),
                    run.get("model", ""),
                    json.dumps(run.get("nice", []), ensure_ascii=False),
                    json.dumps(run.get("naughty", []), ensure_ascii=False),
                    json.dumps(run.get("warnings", []), ensure_ascii=False),
                    int(run.get("item_count", 0)),
                    int(run.get("duration_ms", 0)),
                    json.dumps(run.get("published", []), ensure_ascii=False),
                    json.dumps(run.get("repo_stats", []), ensure_ascii=False),
                ),
            )
            run_id = int(cur.lastrowid)
            for action in actions:
                conn.execute(
                    """
                    INSERT INTO actions (
                        run_id, type, repo, number, title, body, labels_json, reason,
                        status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        run_id,
                        action["type"],
                        action["repo"],
                        action.get("number"),
                        action.get("title"),
                        action.get("body"),
                        json.dumps(action.get("labels", []), ensure_ascii=False),
                        action.get("reason", ""),
                        now,
                    ),
                )
            for note in notes[:3]:
                conn.execute(
                    "INSERT INTO memories (created_at, note, source) VALUES (?, ?, ?)",
                    (now, note, "run"),
                )
        return run_id

    @staticmethod
    def _run_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        for key, column in (
            ("nice", "nice_json"),
            ("naughty", "naughty_json"),
            ("warnings", "warnings_json"),
            ("published", "published_json"),
            ("repo_stats", "repo_stats_json"),
        ):
            raw = data.pop(column, "[]")
            try:
                data[key] = json.loads(raw or "[]")
            except (TypeError, ValueError):
                data[key] = []
        return data

    @staticmethod
    def _action_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        raw_labels = data.pop("labels_json", None)
        raw_result = data.pop("result_json", None)
        try:
            data["labels"] = json.loads(raw_labels or "[]")
        except (TypeError, ValueError):
            data["labels"] = []
        try:
            data["result"] = json.loads(raw_result) if raw_result else None
        except (TypeError, ValueError):
            data["result"] = None
        return data

    def get_run(self, run_id: int, include_actions: bool = True) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (int(run_id),)).fetchone()
        if row is None:
            return None
        run = self._run_to_dict(row)
        if include_actions:
            run["actions"] = self.list_actions_for_run(run["id"])
        return run

    def list_runs(self, limit: int = 8, include_actions: bool = False) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 50))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT r.*,
                    (SELECT COUNT(*) FROM actions a WHERE a.run_id = r.id) AS actions_count,
                    (SELECT COUNT(*) FROM actions a WHERE a.run_id = r.id AND a.status = 'pending') AS pending_count
                FROM runs r
                ORDER BY r.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        runs: list[dict[str, Any]] = []
        for row in rows:
            run = self._run_to_dict(row)
            if include_actions:
                run["actions"] = self.list_actions_for_run(run["id"])
            runs.append(run)
        return runs

    def get_latest_run(self) -> dict[str, Any] | None:
        runs = self.list_runs(limit=1, include_actions=False)
        if not runs:
            return None
        return self.get_run(runs[0]["id"], include_actions=True)

    # --------------------------------------------------------------- actions
    def list_actions_for_run(self, run_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM actions WHERE run_id = ? ORDER BY id ASC", (int(run_id),)
            ).fetchall()
        return [self._action_to_dict(row) for row in rows]

    def get_action(self, action_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM actions WHERE id = ?", (int(action_id),)).fetchone()
        return self._action_to_dict(row) if row else None

    def update_action(
        self,
        action_id: int,
        status: str,
        result: dict[str, Any] | None = None,
        executed_at: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE actions
                SET status = ?, result_json = ?, executed_at = COALESCE(?, executed_at)
                WHERE id = ?
                """,
                (
                    status,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    executed_at,
                    int(action_id),
                ),
            )

    def list_pending_actions(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM actions WHERE status = 'pending' ORDER BY id ASC"
            ).fetchall()
        return [self._action_to_dict(row) for row in rows]

    def list_recent_actions(self, limit: int = 12) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 50))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM actions WHERE status != 'pending' ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._action_to_dict(row) for row in rows]

    # ---------------------------------------------------------------- memory
    def add_memory(self, note: str, source: str = "run") -> None:
        note = (note or "").strip()
        if not note:
            return
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO memories (created_at, note, source) VALUES (?, ?, ?)",
                (utc_now(), note[:240], source),
            )

    def list_memories(self, limit: int = 8) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 50))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, created_at, note, source FROM memories ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    # --------------------------------------------------------------- snoozes
    def add_snooze(self, repo: str, number: int, until_iso: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO snoozes (repo, number, until, created_at) VALUES (?, ?, ?, ?)
                ON CONFLICT(repo, number) DO UPDATE SET until = excluded.until, created_at = excluded.created_at
                """,
                (repo, int(number), until_iso, utc_now()),
            )

    def remove_snooze(self, repo: str, number: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM snoozes WHERE repo = ? AND number = ?", (repo, int(number)))

    def list_snoozes(self, active_only: bool = True) -> list[dict[str, Any]]:
        now = utc_now()
        with self._connect() as conn:
            if active_only:
                conn.execute("DELETE FROM snoozes WHERE until <= ?", (now,))
                rows = conn.execute(
                    "SELECT repo, number, until, created_at FROM snoozes ORDER BY until ASC"
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT repo, number, until, created_at FROM snoozes ORDER BY until ASC"
                ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ asks
    def save_ask(
        self,
        prompt: str,
        reply: str,
        planner: str,
        model: str,
        memory_note: str,
        warnings: list[str],
        actions: list[dict[str, Any]],
    ) -> int:
        now = utc_now()
        status = "pending" if actions else "answered"
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO asks (created_at, updated_at, prompt, status, reply, planner, model, memory_note, warnings_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    now,
                    prompt,
                    status,
                    reply,
                    planner,
                    model,
                    memory_note,
                    json.dumps(warnings, ensure_ascii=False),
                ),
            )
            ask_id = int(cur.lastrowid)
            for action in actions:
                conn.execute(
                    """
                    INSERT INTO ask_actions (
                        ask_id, type, repo, number, title, body, labels_json, reason, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        ask_id,
                        action["type"],
                        action["repo"],
                        action.get("number"),
                        action.get("title"),
                        action.get("body"),
                        json.dumps(action.get("labels", []), ensure_ascii=False),
                        action.get("reason", ""),
                        now,
                    ),
                )
        return ask_id

    def list_ask_actions(self, ask_id: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM ask_actions WHERE ask_id = ? ORDER BY id ASC", (int(ask_id),)
            ).fetchall()
        return [self._action_to_dict(row) for row in rows]

    def _ask_to_dict(self, row: sqlite3.Row, include_actions: bool = True) -> dict[str, Any]:
        data = dict(row)
        raw_warnings = data.pop("warnings_json", "[]")
        try:
            data["warnings"] = json.loads(raw_warnings or "[]")
        except (TypeError, ValueError):
            data["warnings"] = []
        if include_actions:
            data["actions"] = self.list_ask_actions(data["id"])
        return data

    def get_ask(self, ask_id: int, include_actions: bool = True) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM asks WHERE id = ?", (int(ask_id),)).fetchone()
        return self._ask_to_dict(row, include_actions) if row else None

    def list_asks(self, limit: int = 6) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 20))
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM asks ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [self._ask_to_dict(row) for row in rows]

    def update_ask(
        self,
        ask_id: int,
        status: str | None = None,
        reply: str | None = None,
        warnings: list[str] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE asks
                SET status = COALESCE(?, status),
                    reply = COALESCE(?, reply),
                    warnings_json = COALESCE(?, warnings_json),
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    status,
                    reply,
                    json.dumps(warnings, ensure_ascii=False) if warnings is not None else None,
                    utc_now(),
                    int(ask_id),
                ),
            )

    def update_ask_action(
        self,
        action_id: int,
        status: str,
        result: dict[str, Any] | None = None,
        executed_at: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE ask_actions
                SET status = ?, result_json = ?, executed_at = COALESCE(?, executed_at)
                WHERE id = ?
                """,
                (
                    status,
                    json.dumps(result, ensure_ascii=False) if result is not None else None,
                    executed_at,
                    int(action_id),
                ),
            )

    # ----------------------------------------------------------------- stats
    def stats(self) -> dict[str, int]:
        with self._connect() as conn:
            runs = conn.execute("SELECT COUNT(*) AS n FROM runs").fetchone()["n"]
            actions = conn.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END), 0) AS done,
                    COALESCE(SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) AS pending,
                    COALESCE(SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END), 0) AS failed
                FROM actions
                """
            ).fetchone()
        return {
            "runs": int(runs),
            "actions_delivered": int(actions["done"]),
            "actions_pending": int(actions["pending"]),
            "actions_failed": int(actions["failed"]),
        }

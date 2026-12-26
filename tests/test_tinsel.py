"""Unit tests for Tinsel's pure logic and persistence (no network required)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import AgentError, TinselAgent, finalize_plan, validate_settings  # noqa: E402
from app.gateway import GatewayClient, GatewayError  # noqa: E402
from app.github import GitHubClient, normalize_repo  # noqa: E402
from app.llm import PlannerError, extract_json_object, heuristic_plan  # noqa: E402
from app.store import Store  # noqa: E402


class FakeGateway:
    def __init__(self, connections=None):
        self.connections = connections or {"github": {}, "openrouter": {}}
        self.list_calls = 0

    def list_connectors(self, force=False):
        self.list_calls += 1
        return {
            "ok": True,
            "endpoint": "http://sprite.internal/v1/gateway",
            "error": "",
            "connections": {k: {"provider": k, "gateway_base_url": "http://example/"} for k in self.connections},
            "restricted": {},
            "available": {},
            "all_connections": [],
        }

    def status_for(self, listing, provider):
        if provider in listing.get("connections", {}):
            return {
                "provider": provider,
                "display_name": provider.title(),
                "status": "connected",
                "account": None,
                "reason": "",
                "setup_url": "",
                "manage_url": "",
                "request_scopes_url": "",
            }
        return {
            "provider": provider,
            "display_name": provider.title(),
            "status": "available",
            "account": None,
            "reason": "",
            "setup_url": "https://fly.io/setup",
            "manage_url": "",
            "request_scopes_url": "",
        }


class FakeGitHub:
    def __init__(self, items=None):
        self.items = items or []
        self.calls = []

    def get_user(self, force=False):
        return {"login": "tester", "name": "Test", "avatar_url": "", "html_url": "https://github.com/tester"}

    def list_open_items(self, repo, limit=25):
        self.calls.append(("list_open_items", repo, limit))
        return [item for item in self.items if item["repo"] == repo][:limit]

    def add_labels(self, repo, number, labels):
        self.calls.append(("add_labels", repo, number, tuple(labels)))
        return {"applied": list(labels)}

    def comment_issue(self, repo, number, body):
        self.calls.append(("comment_issue", repo, number, body[:40]))
        return {"id": 99, "html_url": f"https://github.com/{repo}/issues/{number}#issuecomment-99"}

    def create_issue(self, repo, title, body, labels=None):
        self.calls.append(("create_issue", repo, title, tuple(labels or ())))
        return {"number": 77, "html_url": f"https://github.com/{repo}/issues/77", "title": title}


class FakePlanner:
    def __init__(self, plan=None, error=None):
        self.plan_data = plan
        self.error = error
        self.calls = 0

    def plan(self, items, settings, memories):
        self.calls += 1
        if self.error:
            raise PlannerError(self.error)
        return self.plan_data


class NormalizeTests(unittest.TestCase):
    def test_normalize_repo(self):
        self.assertEqual(normalize_repo("octocat/hello-world"), "octocat/hello-world")
        self.assertEqual(normalize_repo("https://github.com/octocat/hello-world.git"), "octocat/hello-world")
        self.assertEqual(normalize_repo(" https://github.com/a/b/?x=1 "), "a/b")
        self.assertIsNone(normalize_repo("nope"))
        self.assertIsNone(normalize_repo("a/b/c"))
        self.assertIsNone(normalize_repo(".. /repo"))
        self.assertIsNone(normalize_repo(123))
        self.assertIsNone(normalize_repo("../repo"))

    def test_validate_settings(self):
        current = {"watch_repos": [], "brief_repo": "", "auto_apply": False, "model": "openrouter/free"}
        merged = validate_settings(
            {
                "watch_repos": "https://github.com/o/r, o/r2\no/r",
                "brief_repo": "o/r",
                "auto_apply": "yes",
                "model": "openrouter/free",
            },
            current,
        )
        self.assertEqual(merged["watch_repos"], ["o/r", "o/r2"])
        self.assertEqual(merged["brief_repo"], "o/r")
        self.assertTrue(merged["auto_apply"])
        with self.assertRaises(AgentError):
            validate_settings({"watch_repos": ["not-a-repo"]}, current)
        with self.assertRaises(AgentError):
            validate_settings({"watch_repos": ["a/b", "c/d", "e/f", "g/h", "i/j"]}, current)
        with self.assertRaises(AgentError):
            validate_settings({"model": "model with spaces"}, current)
        with self.assertRaises(AgentError):
            validate_settings({"brief_repo": "bad"}, current)


class GatewayNormalizeTests(unittest.TestCase):
    def test_normalize_listing(self):
        raw = {
            "connections": [
                {
                    "id": "conn1",
                    "provider": "openrouter",
                    "gateway_base_url": "http://sprite.internal/v1/gateway/openrouter/conn1",
                    "username": None,
                    "manage_url": "https://fly.io/manage/conn1",
                }
            ],
            "restricted": [{"provider": "github", "access_reason": "policy", "manage_url": "https://fly.io/manage/gh"}],
            "available": [{"provider": "github", "setup_url": "https://fly.io/setup/gh"}],
        }
        listing = GatewayClient.normalize_listing(raw, "http://sprite.internal/v1/gateway")
        self.assertTrue(listing["ok"])
        self.assertIn("openrouter", listing["connections"])
        self.assertIn("github", listing["restricted"])
        client = GatewayClient(endpoints=("http://unused.invalid",), cache_ttl=0)
        status = client.status_for(listing, "github")
        self.assertEqual(status["status"], "restricted")
        self.assertEqual(status["manage_url"], "https://fly.io/manage/gh")
        self.assertEqual(client.status_for(listing, "openrouter")["status"], "connected")

    def test_github_list_open_items_uses_gateway_and_normalizes(self):
        seen = {}

        class FakeCallGateway:
            def call(self, provider, path, method="GET", payload=None, timeout=None, headers=None, listing=None):
                seen["provider"] = provider
                seen["path"] = path
                return [
                    {
                        "number": 7,
                        "title": "Crash on start",
                        "body": "x" * 1000,
                        "labels": [{"name": "bug"}],
                        "user": {"login": "alice"},
                        "updated_at": "2026-12-26T10:00:00Z",
                        "created_at": "2026-12-25T10:00:00Z",
                        "comments": 2,
                        "draft": False,
                        "html_url": "https://github.com/o/r/issues/7",
                    },
                    {
                        "number": 8,
                        "title": "Add docs",
                        "body": None,
                        "labels": [],
                        "user": {"login": "bob"},
                        "updated_at": "2026-12-24T10:00:00Z",
                        "pull_request": {"url": "https://api.github.com/..."},
                        "comments": 0,
                    },
                ]

        client = GitHubClient(FakeCallGateway())
        items = client.list_open_items("o/r", limit=10)
        self.assertEqual(seen["provider"], "github")
        self.assertTrue(seen["path"].startswith("/repos/o/r/issues?"))
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["kind"], "issue")
        self.assertEqual(items[0]["labels"], ["bug"])
        self.assertLessEqual(len(items[0]["body"]), 700)
        self.assertEqual(items[1]["kind"], "pr")
        self.assertEqual(items[1]["number"], 8)


class LlmTests(unittest.TestCase):
    def test_extract_json_object(self):
        self.assertEqual(extract_json_object('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json_object('Here you go: {"a": {"b": "}"}, "c": 2} done'), {"a": {"b": "}"}, "c": 2})
        self.assertIsNone(extract_json_object("not json"))
        self.assertIsNone(extract_json_object("[1, 2, 3]"))

    def test_heuristic_plan_prioritizes_and_does_not_overlap(self):
        now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        items = [
            {
                "repo": "o/r",
                "number": 1,
                "title": "App crashes on login",
                "kind": "issue",
                "labels": ["bug"],
                "updated_at": "2026-12-26T11:00:00Z",
                "comments": 0,
                "html_url": "https://github.com/o/r/issues/1",
            },
            {
                "repo": "o/r",
                "number": 2,
                "title": "Old idea from October",
                "kind": "issue",
                "labels": [],
                "updated_at": "2026-10-01T11:00:00Z",
                "comments": 0,
                "html_url": "https://github.com/o/r/issues/2",
            },
            {
                "repo": "o/r",
                "number": 3,
                "title": "Add dark mode",
                "kind": "pr",
                "labels": ["enhancement"],
                "updated_at": "2026-12-20T11:00:00Z",
                "comments": 3,
                "html_url": "https://github.com/o/r/pull/3",
            },
        ]
        plan = heuristic_plan(items, {"watch_repos": ["o/r"]}, now=now)
        nice_nums = {entry["number"] for entry in plan["nice"]}
        naughty_nums = {entry["number"] for entry in plan["naughty"]}
        self.assertTrue(nice_nums)
        self.assertTrue(naughty_nums)
        self.assertFalse(nice_nums & naughty_nums)
        self.assertIn(1, nice_nums)
        self.assertIn(2, naughty_nums)
        self.assertEqual(plan["actions"], [])
        self.assertTrue(plan["summary"])

    def test_heuristic_plan_empty(self):
        plan = heuristic_plan([], {"watch_repos": ["o/r"]})
        self.assertEqual(plan["nice"], [])
        self.assertEqual(plan["naughty"], [])
        self.assertIn("spotless", plan["headline"].lower())


class FinalizePlanTests(unittest.TestCase):
    def setUp(self):
        self.items = [
            {
                "repo": "o/r",
                "number": 1,
                "title": "Real issue one",
                "kind": "issue",
                "html_url": "https://github.com/o/r/issues/1",
                "labels": ["bug"],
                "updated_at": "2026-12-26T10:00:00Z",
            },
            {
                "repo": "o/r",
                "number": 2,
                "title": "Real issue two",
                "kind": "issue",
                "html_url": "https://github.com/o/r/issues/2",
                "labels": [],
                "updated_at": "2026-12-20T10:00:00Z",
            },
        ]
        self.settings = {"watch_repos": ["o/r"], "brief_repo": "", "auto_apply": False, "model": "openrouter/free"}

    def test_canonical_items_and_bounded_actions(self):
        raw = {
            "headline": "A festive headline",
            "summary": "A short summary.",
            "nice": [
                {"repo": "o/r", "number": 1, "title": "LLM made up a title", "why": "why 1", "next_step": "step 1"},
                {"repo": "o/other", "number": 99, "title": "Hallucinated", "why": "x", "next_step": "y"},
            ],
            "naughty": [
                {"repo": "o/r", "number": 2, "why": "stale", "next_step": "refresh"},
                {"repo": "o/r", "number": 1, "why": "duplicate", "next_step": "x"},
            ],
            "actions": [
                {"type": "label", "repo": "o/r", "number": 1, "labels": ["tinsel/urgent", "bad label!"], "reason": "triage"},
                {"type": "comment", "repo": "o/r", "number": 99, "body": "unknown issue", "reason": "x"},
                {"type": "create_issue", "repo": "outside/repo", "title": "Nope", "body": "Not allowlisted"},
                {"type": "comment", "repo": "o/r", "number": 2, "body": "Friendly nudge", "reason": "stale"},
                {"type": "create_issue", "repo": "o/r", "title": "Weekly tidy-up", "body": "Body text", "labels": ["tinsel-brief"], "reason": "wrap up"},
                {"type": "close_issue", "repo": "o/r", "number": 1, "reason": "not allowed type"},
                {"type": "label", "repo": "o/r", "number": 2, "labels": ["tinsel/next"], "reason": "extra beyond cap"},
            ],
            "memory_notes": ["note one", "note two", "note three", "note four"],
        }
        final = finalize_plan(raw, self.items, self.settings)
        self.assertEqual(len(final["nice"]), 1)
        self.assertEqual(final["nice"][0]["title"], "Real issue one")
        self.assertEqual(final["nice"][0]["html_url"], "https://github.com/o/r/issues/1")
        self.assertEqual(len(final["naughty"]), 1)
        self.assertEqual(final["naughty"][0]["number"], 2)
        self.assertEqual(len(final["actions"]), 4)
        types = [action["type"] for action in final["actions"]]
        self.assertEqual(types, ["label", "comment", "create_issue", "label"])
        self.assertEqual(final["actions"][0]["labels"], ["tinsel/urgent"])
        self.assertEqual(final["actions"][3]["repo"], "o/r")
        self.assertEqual(len(final["memory_notes"]), 3)

    def test_unknown_only_lists_fall_back_in_agent(self):
        raw = {"nice": [{"repo": "x/y", "number": 1}], "naughty": [], "actions": []}
        final = finalize_plan(raw, self.items, self.settings)
        self.assertEqual(final["nice"], [])
        self.assertEqual(final["naughty"], [])


class StoreTests(unittest.TestCase):
    def test_settings_runs_actions_memory_persist(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "TINSEL_WATCH_REPOS": "o/r, https://github.com/o/r2",
                "TINSEL_BRIEF_REPO": "o/r",
                "TINSEL_AUTO_APPLY": "true",
                "TINSEL_MODEL": "openrouter/free",
                "TINSEL_OPERATOR_KEY": "secret-key",
            }
            store = Store(data_dir=tmp, seed_env=env)
            self.assertEqual(store.all_settings()["watch_repos"], ["o/r", "o/r2"])
            self.assertTrue(store.all_settings()["auto_apply"])
            self.assertTrue(store.check_operator_key("secret-key"))
            self.assertFalse(store.check_operator_key("wrong"))

            store.set_setting("watch_repos", ["o/new"])
            run_id = store.save_run(
                {
                    "trigger": "manual",
                    "headline": "H",
                    "summary": "S",
                    "planner": "fallback",
                    "model": "built-in",
                    "nice": [{"repo": "o/new", "number": 1}],
                    "naughty": [],
                    "warnings": ["w"],
                    "item_count": 1,
                    "duration_ms": 5,
                },
                [
                    {
                        "type": "label",
                        "repo": "o/new",
                        "number": 1,
                        "labels": ["tinsel/next"],
                        "reason": "r",
                    }
                ],
                ["remember this"],
            )
            run = store.get_run(run_id)
            self.assertEqual(run["nice"][0]["number"], 1)
            self.assertEqual(run["warnings"], ["w"])
            self.assertEqual(len(run["actions"]), 1)
            action_id = run["actions"][0]["id"]
            store.update_action(action_id, "done", {"ok": True, "applied": ["tinsel/next"]}, "2026-12-26T12:00:00Z")

            reopened = Store(data_dir=tmp, seed_env=env)
            self.assertEqual(reopened.get_setting("watch_repos"), ["o/new"])
            latest = reopened.get_latest_run()
            self.assertEqual(latest["actions"][0]["status"], "done")
            self.assertEqual(latest["actions"][0]["result"]["applied"], ["tinsel/next"])
            self.assertEqual(len(reopened.list_memories()), 1)
            self.assertEqual(reopened.stats(), {"runs": 1, "actions_delivered": 1, "actions_pending": 0, "actions_failed": 0})


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(
            data_dir=self.tmp.name,
            seed_env={"TINSEL_OPERATOR_KEY": "test-key", "TINSEL_WATCH_REPOS": "o/r"},
        )
        self.items = [
            {
                "repo": "o/r",
                "number": 1,
                "title": "Login crashes",
                "kind": "issue",
                "body": "It crashes",
                "labels": ["bug"],
                "updated_at": "2026-12-26T10:00:00Z",
                "comments": 0,
                "html_url": "https://github.com/o/r/issues/1",
            },
            {
                "repo": "o/r",
                "number": 2,
                "title": "Stale idea",
                "kind": "issue",
                "body": "Old",
                "labels": [],
                "updated_at": "2026-11-01T10:00:00Z",
                "comments": 0,
                "html_url": "https://github.com/o/r/issues/2",
            },
        ]
        self.plan = {
            "headline": "One crash on the Nice List",
            "summary": "Fix login first.",
            "nice": [{"repo": "o/r", "number": 1, "why": "bug", "next_step": "fix it"}],
            "naughty": [{"repo": "o/r", "number": 2, "why": "stale", "next_step": "refresh"}],
            "actions": [
                {"type": "label", "repo": "o/r", "number": 1, "labels": ["tinsel/urgent"], "reason": "triage"},
                {"type": "comment", "repo": "o/r", "number": 2, "body": "Is this still relevant?", "reason": "nudge"},
                {"type": "create_issue", "repo": "someone/else", "title": "Nope", "body": "Outside allowlist"},
            ],
            "memory_notes": ["Login is the top priority"],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_run_apply_and_allowlist(self):
        fake_gateway = FakeGateway()
        fake_github = FakeGitHub(self.items)
        fake_planner = FakePlanner(self.plan)
        agent = TinselAgent(self.store, gateway=fake_gateway, github=fake_github, planner=fake_planner)

        run = agent.run(trigger="manual")
        self.assertEqual(run["planner"], "openrouter")
        self.assertEqual(len(run["nice"]), 1)
        self.assertEqual(len(run["naughty"]), 1)
        self.assertEqual(len(run["actions"]), 2)
        self.assertEqual([a["status"] for a in run["actions"]], ["pending", "pending"])
        self.assertEqual(len(agent.store.list_memories()), 1)

        first = run["actions"][0]
        waited = agent.apply_actions(run["id"], [first["id"]])
        self.assertEqual(waited["actions"][0]["status"], "done")
        self.assertEqual(waited["actions"][1]["status"], "pending")
        self.assertIn(("add_labels", "o/r", 1, ("tinsel/urgent",)), fake_github.calls)

        # Removing the repo from the allowlist turns the remaining action into a safe failure.
        agent.update_settings({"watch_repos": ["other/repo"]})
        updated = agent.apply_actions(run["id"])
        self.assertEqual(updated["actions"][1]["status"], "failed")
        self.assertEqual(updated["actions"][1]["result"]["code"], "repo_not_allowlisted")
        self.assertEqual(agent.store.stats()["actions_delivered"], 1)
        self.assertEqual(agent.store.stats()["actions_failed"], 1)

    def test_fallback_when_planner_fails(self):
        agent = TinselAgent(
            self.store,
            gateway=FakeGateway(),
            github=FakeGitHub(self.items),
            planner=FakePlanner(error="credits exhausted"),
        )
        run = agent.run(trigger="manual")
        self.assertEqual(run["planner"], "fallback")
        self.assertEqual(run["model"], "built-in")
        self.assertTrue(run["warnings"])
        self.assertTrue(run["nice"] or run["naughty"])
        self.assertEqual(run["actions"], [])

    def test_github_available_raises_actionable_error(self):
        agent = TinselAgent(
            self.store,
            gateway=FakeGateway(connections={"openrouter": {}}),
            github=FakeGitHub(self.items),
            planner=FakePlanner(self.plan),
        )
        with self.assertRaises(AgentError) as ctx:
            agent.run(trigger="manual")
        self.assertEqual(ctx.exception.code, "github_not_connected")
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("setup_url", ctx.exception.extra)

    def test_state_shape(self):
        agent = TinselAgent(
            self.store,
            gateway=FakeGateway(),
            github=FakeGitHub(self.items),
            planner=FakePlanner(self.plan),
        )
        state = agent.state()
        self.assertEqual(state["app"]["name"], "Tinsel")
        self.assertEqual(state["connectors"]["github"]["status"], "connected")
        self.assertEqual(state["github_user"]["login"], "tester")
        self.assertIsNone(state["latest_run"])
        self.assertEqual(state["settings"]["model"], "openrouter/free")


if __name__ == "__main__":
    unittest.main()

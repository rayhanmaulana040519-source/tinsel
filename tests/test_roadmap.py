"""Tests for the roadmap features: automation, Ask Tinsel, snooze/mute, multi-repo."""

from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import (  # noqa: E402
    AgentError,
    TinselAgent,
    destination_for,
    finalize_plan,
    validate_settings,
)
from app.gateway import GatewayError  # noqa: E402
from app.llm import PlannerError, heuristic_plan  # noqa: E402
from app.store import Store  # noqa: E402


def item(repo, number, title, *, labels=None, updated_at="2026-12-26T10:00:00Z", kind="issue"):
    return {
        "repo": repo,
        "number": number,
        "title": title,
        "kind": kind,
        "body": "Details",
        "labels": labels or [],
        "author": "tester",
        "updated_at": updated_at,
        "created_at": updated_at,
        "comments": 0,
        "draft": False,
        "html_url": f"https://github.com/{repo}/issues/{number}",
    }


class FakeGateway:
    def __init__(self, connections=("github", "openrouter")):
        self.connections = {name: {} for name in connections}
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
                "account": "tester" if provider == "github" else None,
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
        self.issues = []  # (repo, number, title, body, html_url)
        self.next_number = 100
        self.fail_create_repos = set()
        self.find_calls = []

    def get_user(self, force=False):
        return {"login": "tester", "name": "Test", "avatar_url": "", "html_url": "https://github.com/tester"}

    def list_open_items(self, repo, limit=25):
        self.calls.append(("list_open_items", repo, limit))
        return [dict(i) for i in self.items if i["repo"] == repo][:limit]

    def add_labels(self, repo, number, labels):
        self.calls.append(("add_labels", repo, number, tuple(labels)))
        return {"applied": list(labels)}

    def comment_issue(self, repo, number, body):
        self.calls.append(("comment_issue", repo, number, body[:50]))
        return {"id": 1, "html_url": f"https://github.com/{repo}/issues/{number}#issuecomment-1"}

    def create_issue(self, repo, title, body, labels=None):
        if repo in self.fail_create_repos:
            raise GatewayError(500, "boom", f"Could not create issue in {repo}")
        self.calls.append(("create_issue", repo, title, tuple(labels or ())))
        number = self.next_number + 1
        self.next_number = number
        issue = {
            "repo": repo,
            "number": number,
            "title": title,
            "body": body,
            "html_url": f"https://github.com/{repo}/issues/{number}",
        }
        self.issues.append(issue)
        return {"number": number, "html_url": issue["html_url"], "title": title}

    def ensure_labels(self, repo, labels):
        self.calls.append(("ensure_labels", repo, tuple(labels)))

    def find_issue_by_title(self, repo, title):
        self.find_calls.append((repo, title))
        for issue in self.issues:
            if issue["repo"] == repo and issue["title"] == title:
                return dict(issue)
        return None

    def update_issue(self, repo, number, title=None, body=None):
        self.calls.append(("update_issue", repo, number))
        for issue in self.issues:
            if issue["repo"] == repo and issue["number"] == number:
                if title is not None:
                    issue["title"] = title
                if body is not None:
                    issue["body"] = body
                return {"number": number, "html_url": issue["html_url"], "title": issue["title"]}
        raise GatewayError(404, "not_found", "Issue not found")


class FakePlanner:
    def __init__(self, plan=None, task=None, plan_error=None, task_error=None):
        self.plan_data = plan
        self.task_data = task
        self.plan_error = plan_error
        self.task_error = task_error
        self.last_items = None
        self.last_settings = None
        self.last_prompt = None
        self.plan_calls = 0
        self.task_calls = 0

    def plan(self, items, settings, memories):
        self.plan_calls += 1
        self.last_items = [dict(i) for i in items]
        self.last_settings = settings
        if self.plan_error:
            raise PlannerError(self.plan_error)
        return self.plan_data or {"headline": "H", "summary": "S", "nice": [], "naughty": [], "actions": [], "memory_notes": []}

    def plan_task(self, prompt, items, settings, memories):
        self.task_calls += 1
        self.last_prompt = prompt
        self.last_items = [dict(i) for i in items]
        self.last_settings = settings
        if self.task_error:
            raise PlannerError(self.task_error)
        return self.task_data or {"reply": "Nothing to do.", "actions": [], "memory_notes": []}


def make_agent(tmp, items, plan=None, task=None, plan_error=None, task_error=None, connections=("github", "openrouter")):
    store = Store(data_dir=tmp, seed_env={"TINSEL_OPERATOR_KEY": "test-key", "TINSEL_WATCH_REPOS": ""})
    fake_github = FakeGitHub(items)
    planner = FakePlanner(plan=plan, task=task, plan_error=plan_error, task_error=task_error)
    gateway = FakeGateway(connections=connections)
    agent = TinselAgent(store, gateway=gateway, github=fake_github, planner=planner)
    return agent, fake_github, planner


class MultiRepoSettingsTests(unittest.TestCase):
    def setUp(self):
        self.current = {
            "watch_repos": [],
            "brief_repo": "",
            "auto_apply": False,
            "model": "openrouter/free",
            "repo_configs": {},
        }

    def test_repo_configs_validate_and_persist(self):
        merged = validate_settings(
            {
                "watch_repos": ["a/one", "b/two"],
                "repo_configs": {
                    "a/one": {
                        "priority": "high",
                        "labels": "bug, security",
                        "muted_issues": [2, "3", 3],
                        "brief_repo": "dest/one",
                    },
                    "b/two": {"priority": "low", "labels": ["help wanted"]},
                },
                "brief_repo": "global/dest",
            },
            self.current,
        )
        self.assertEqual(merged["repo_configs"]["a/one"]["priority"], "high")
        self.assertEqual(merged["repo_configs"]["a/one"]["labels"], ["bug", "security"])
        self.assertEqual(merged["repo_configs"]["a/one"]["muted_issues"], [2, 3])
        self.assertEqual(merged["repo_configs"]["a/one"]["brief_repo"], "dest/one")
        self.assertEqual(merged["repo_configs"]["b/two"]["priority"], "low")
        self.assertEqual(destination_for("a/one", merged), "dest/one")
        self.assertEqual(destination_for("b/two", merged), "global/dest")

        # Dropping a repo removes its config; an explicit empty destination falls back to global.
        merged2 = validate_settings(
            {
                "watch_repos": ["b/two"],
                "repo_configs": {"b/two": {"priority": "normal", "brief_repo": ""}},
            },
            merged,
        )
        self.assertEqual(list(merged2["repo_configs"].keys()), ["b/two"])
        self.assertEqual(destination_for("b/two", merged2), "global/dest")

        with self.assertRaises(AgentError):
            validate_settings({"watch_repos": ["a/one"], "repo_configs": {"a/one": {"priority": "urgent"}}}, self.current)
        with self.assertRaises(AgentError):
            validate_settings({"watch_repos": ["a/one"], "repo_configs": {"a/one": {"brief_repo": "bad"}}}, self.current)
        with self.assertRaises(AgentError):
            validate_settings({"watch_repos": ["a/one"], "repo_configs": {"a/one": {"muted_issues": [0]}}}, self.current)

    def test_priority_boosts_heuristic(self):
        now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        items = [
            item("high/repo", 1, "Idea A"),
            item("low/repo", 2, "Idea B"),
        ]
        settings = {
            "watch_repos": ["high/repo", "low/repo"],
            "repo_configs": {
                "high/repo": {"priority": "high", "labels": [], "muted_issues": [], "brief_repo": ""},
                "low/repo": {"priority": "low", "labels": [], "muted_issues": [], "brief_repo": ""},
            },
        }
        plan = heuristic_plan(items, settings, now=now)
        self.assertEqual([x["number"] for x in plan["nice"]], [1])
        self.assertIn(2, [x["number"] for x in plan["naughty"]])


class FinalizeRoutingTests(unittest.TestCase):
    def test_create_issue_routes_to_destination_and_allowlist(self):
        items = [item("a/one", 1, "Bug"), item("b/two", 5, "Feature")]
        settings = {
            "watch_repos": ["a/one", "b/two"],
            "brief_repo": "",
            "repo_configs": {
                "a/one": {"priority": "high", "labels": [], "muted_issues": [], "brief_repo": "dest/one"},
                "b/two": {"priority": "normal", "labels": [], "muted_issues": [], "brief_repo": "dest/two"},
            },
        }
        raw = {
            "nice": [{"repo": "a/one", "number": 1}],
            "naughty": [],
            "actions": [
                {"type": "label", "repo": "a/one", "number": 1, "labels": ["tinsel/triage"], "reason": "triage"},
                {"type": "label", "repo": "a/one", "number": 99, "labels": ["ghost"], "reason": "unknown"},
                {"type": "comment", "repo": "b/two", "number": 5, "body": "Hello", "reason": "nudge"},
                {"type": "create_issue", "repo": "b/two", "title": "Plan", "body": "Steps", "reason": "plan"},
                {"type": "create_issue", "repo": "dest/two", "title": "Already routed", "body": "Body", "reason": "route"},
                {"type": "create_issue", "repo": "outside/repo", "title": "Nope", "body": "Body", "reason": "outside"},
                {"type": "close_issue", "repo": "a/one", "number": 1, "reason": "not allowed"},
            ],
            "memory_notes": ["n1"],
        }
        final = finalize_plan(raw, items, settings)
        self.assertEqual(len(final["actions"]), 4)
        self.assertEqual(final["actions"][0]["repo"], "a/one")
        self.assertEqual(final["actions"][1]["repo"], "b/two")
        self.assertEqual(final["actions"][2]["repo"], "dest/two")
        self.assertEqual(final["actions"][2]["title"], "Plan")
        self.assertEqual(final["actions"][3]["repo"], "dest/two")
        self.assertEqual(final["actions"][3]["title"], "Already routed")
        # Cap applies to ask-style plans too.
        capped = finalize_plan(raw, items, settings, max_actions=2)
        self.assertEqual(len(capped["actions"]), 2)


class GatherAndSnoozeTests(unittest.TestCase):
    def test_filters_priority_snooze_mute_and_repo_stats(self):
        items = [
            item("a/one", 1, "Crash bug", labels=["bug"]),
            item("a/one", 2, "Muted bug", labels=["bug"]),
            item("a/one", 3, "Feature request", labels=["enhancement"]),
            item("b/two", 5, "Low priority bug", labels=["bug"]),
            item("b/two", 6, "Snoozed item", labels=["bug"]),
        ]
        plan = {
            "headline": "H",
            "summary": "S",
            "nice": [
                {"repo": "a/one", "number": 1, "why": "w", "next_step": "n"},
                {"repo": "a/one", "number": 2, "why": "muted", "next_step": "n"},
            ],
            "naughty": [{"repo": "b/two", "number": 5, "why": "low", "next_step": "n"}],
            "actions": [],
            "memory_notes": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            agent, fake_github, planner = make_agent(tmp, items, plan=plan)
            agent.update_settings(
                {
                    "watch_repos": ["a/one", "b/two"],
                    "repo_configs": {
                        "a/one": {
                            "priority": "high",
                            "labels": ["bug"],
                            "muted_issues": [2],
                            "brief_repo": "dest/one",
                        },
                        "b/two": {"priority": "low", "labels": [], "brief_repo": "dest/two"},
                    },
                }
            )
            agent.set_snooze("b/two", 6, 3)
            self.assertEqual(len(agent.store.list_snoozes()), 1)

            run = agent.run(trigger="manual")
            identities = {(i["repo"], i["number"]) for i in planner.last_items}
            self.assertEqual(identities, {("a/one", 1), ("b/two", 5)})
            # High-priority repo is fetched first.
            self.assertEqual(planner.last_items[0]["repo"], "a/one")
            # The muted item #2 from the plan is dropped because it was not in context.
            self.assertEqual([x["number"] for x in run["nice"]], [1])
            stats = {s["repo"]: s for s in run["repo_stats"]}
            self.assertEqual(stats["a/one"]["open_items"], 3)
            self.assertEqual(stats["a/one"]["muted_filtered"], 1)
            self.assertEqual(stats["a/one"]["label_filtered"], 1)
            self.assertEqual(stats["a/one"]["considered"], 1)
            self.assertEqual(stats["a/one"]["destination"], "dest/one")
            self.assertEqual(stats["a/one"]["priority"], "high")
            self.assertEqual(stats["b/two"]["open_items"], 2)
            self.assertEqual(stats["b/two"]["snoozed_filtered"], 1)
            self.assertEqual(stats["b/two"]["considered"], 1)
            self.assertEqual(stats["b/two"]["destination"], "dest/two")

            # Waking a snoozed item removes it.
            agent.set_snooze("b/two", 6, remove=True)
            self.assertEqual(agent.store.list_snoozes(), [])

            # Muting removes any snooze and updates repo_configs; unmuting removes it from the list.
            agent.set_snooze("a/one", 1, 1)
            agent.set_muted("a/one", 1, True)
            self.assertEqual(len(agent.store.list_snoozes()), 0)
            self.assertIn(1, agent.settings()["repo_configs"]["a/one"]["muted_issues"])
            agent.set_muted("a/one", 1, False)
            self.assertNotIn(1, agent.settings()["repo_configs"]["a/one"]["muted_issues"])

            with self.assertRaises(AgentError):
                agent.set_snooze("a/one", 1, 31)
            with self.assertRaises(AgentError):
                agent.set_snooze("outside/repo", 1, 2)
            with self.assertRaises(AgentError):
                agent.set_muted("outside/repo", 1, True)


class ScheduleTests(unittest.TestCase):
    def test_schedule_info_computes_next_wake_in_timezone(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent, _, _ = make_agent(tmp, [])
            env = {
                "TINSEL_BRIEF_ENABLED": "1",
                "TINSEL_BRIEF_HOUR": "7",
                "TINSEL_BRIEF_MINUTE": "30",
                "TINSEL_BRIEF_TIMEZONE": "Asia/Jakarta",
                "TINSEL_BRIEF_AUTOMATION": "morning-brief",
            }
            with patch.dict(os.environ, env, clear=False):
                info = agent.schedule_info(now=datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc))
                self.assertTrue(info["enabled"])
                self.assertEqual(info["cron"], "30 7 * * *")
                self.assertEqual(info["timezone"], "Asia/Jakarta")
                # 20:00 UTC is 03:00 next day in Jakarta, so the next wake is 07:30 that day.
                self.assertEqual(info["next_wake"], "2026-12-27T07:30:00+07:00")
                self.assertEqual(len(info["next_runs"]), 5)
            with patch.dict(os.environ, {**env, "TINSEL_BRIEF_ENABLED": "0"}, clear=False):
                info = agent.schedule_info()
                self.assertFalse(info["enabled"])
                self.assertEqual(info["next_wake"], "")

    def test_schedule_persists_from_service_env_for_cli_automation(self):
        with tempfile.TemporaryDirectory() as tmp:
            service_env = {
                "TINSEL_OPERATOR_KEY": "test-key",
                "TINSEL_BRIEF_ENABLED": "1",
                "TINSEL_BRIEF_HOUR": "7",
                "TINSEL_BRIEF_MINUTE": "30",
                "TINSEL_BRIEF_TIMEZONE": "Asia/Jakarta",
                "TINSEL_BRIEF_AUTOMATION": "morning-brief",
            }
            store = Store(data_dir=tmp, seed_env=service_env)
            self.assertEqual(store.get_setting("brief_schedule")["timezone"], "Asia/Jakarta")
            # A CLI process (automation) has no TINSEL_BRIEF_* env vars; it must read the persisted schedule.
            with patch.dict(os.environ, {}, clear=True):
                agent = TinselAgent(store, gateway=FakeGateway(), github=FakeGitHub([]), planner=FakePlanner())
                info = agent.schedule_info(now=datetime(2026, 12, 26, 20, 0, tzinfo=timezone.utc))
                self.assertTrue(info["enabled"])
                self.assertEqual(info["timezone"], "Asia/Jakarta")
                self.assertEqual(info["cron"], "30 7 * * *")
                self.assertEqual(info["next_wake"], "2026-12-27T07:30:00+07:00")


class PublishTests(unittest.TestCase):
    def test_publish_daily_briefs_routes_and_is_idempotent(self):
        items = [
            item("a/one", 1, "Crash bug"),
            item("b/two", 5, "Feature request"),
        ]
        plan = {
            "headline": "Morning headline",
            "summary": "Morning summary.",
            "nice": [{"repo": "a/one", "number": 1, "why": "w1", "next_step": "n1"}],
            "naughty": [{"repo": "b/two", "number": 5, "why": "w2", "next_step": "n2"}],
            "actions": [],
            "memory_notes": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            agent, fake_github, planner = make_agent(tmp, items, plan=plan)
            agent.update_settings(
                {
                    "watch_repos": ["a/one", "b/two"],
                    "repo_configs": {
                        "a/one": {"priority": "high", "brief_repo": "dest/one"},
                        "b/two": {"priority": "normal", "brief_repo": "dest/two"},
                    },
                }
            )
            run = agent.run(trigger="scheduled", publish=True)
            self.assertEqual(run["trigger"], "scheduled")
            self.assertEqual(len(run["published"]), 2)
            by_repo = {entry["repo"]: entry for entry in run["published"]}
            self.assertEqual(by_repo["dest/one"]["status"], "created")
            self.assertEqual(by_repo["dest/two"]["status"], "created")
            self.assertEqual(len(fake_github.issues), 2)
            one = next(issue for issue in fake_github.issues if issue["repo"] == "dest/one")
            two = next(issue for issue in fake_github.issues if issue["repo"] == "dest/two")
            self.assertTrue(one["title"].startswith("Tinsel Daily Brief — "))
            self.assertIn("a/one#1", one["body"])
            self.assertNotIn("b/two#5", one["body"])
            self.assertIn("b/two#5", two["body"])
            self.assertNotIn("a/one#1", two["body"])
            self.assertIn("Routed repos", one["body"])
            created_calls = [call for call in fake_github.calls if call[0] == "create_issue"]
            self.assertEqual(len(created_calls), 2)
            self.assertTrue(all("tinsel-brief" in call[3] for call in created_calls))

            # Same day, same content: unchanged, no new issues opened.
            run2 = agent.run(trigger="scheduled", publish=True)
            self.assertEqual([entry["status"] for entry in run2["published"]], ["unchanged", "unchanged"])
            self.assertEqual(len(fake_github.issues), 2)

            # Same day, changed content: updates the existing issue instead of opening a new one.
            planner.plan_data = dict(plan, summary="Updated afternoon summary.")
            run3 = agent.run(trigger="scheduled", publish=True)
            self.assertEqual([entry["status"] for entry in run3["published"]], ["updated", "updated"])
            self.assertEqual(len(fake_github.issues), 2)
            self.assertIn("Updated afternoon summary.", fake_github.issues[0]["body"])

            # A publish failure is recorded safely without aborting the run.
            fake_github.fail_create_repos.add("dest/three")
            agent.update_settings(
                {
                    "watch_repos": ["a/one", "b/two"],
                    "repo_configs": {
                        "a/one": {"priority": "high", "brief_repo": "dest/one"},
                        "b/two": {"priority": "normal", "brief_repo": "dest/three"},
                    },
                }
            )
            run4 = agent.run(trigger="scheduled", publish=True)
            by_repo4 = {entry["repo"]: entry for entry in run4["published"]}
            self.assertEqual(by_repo4["dest/three"]["status"], "failed")
            self.assertTrue(any("dest/three" in warning for warning in run4["warnings"]))


class AskFlowTests(unittest.TestCase):
    def setUp(self):
        self.items = [item("a/one", 1, "Crash bug")]
        self.task = {
            "reply": "I will label the bug, nudge it, and open a planning issue.",
            "actions": [
                {"type": "label", "repo": "a/one", "number": 1, "labels": ["tinsel/triage"], "reason": "triage"},
                {"type": "comment", "repo": "a/one", "number": 99, "body": "Ghost", "reason": "unknown item"},
                {"type": "create_issue", "repo": "a/one", "title": "Plan next week", "body": "Steps", "labels": ["planning"], "reason": "plan"},
                {"type": "comment", "repo": "a/one", "number": 1, "body": "Friendly nudge", "reason": "nudge"},
                {"type": "close_issue", "repo": "a/one", "number": 1, "reason": "unsupported type"},
                {"type": "label", "repo": "outside/repo", "number": 1, "labels": ["x"], "reason": "outside"},
            ],
            "memory_notes": ["User is planning next week."],
        }

    def test_ask_plans_preview_apply_and_remembers_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent, fake_github, planner = make_agent(tmp, self.items, task=self.task)
            agent.update_settings(
                {
                    "watch_repos": ["a/one"],
                    "repo_configs": {"a/one": {"priority": "high", "brief_repo": "dest/one"}},
                }
            )
            ask = agent.ask("Label issue 1, nudge it, and open a planning issue")
            self.assertEqual(planner.task_calls, 1)
            self.assertEqual(ask["status"], "pending")
            self.assertIn("label the bug", ask["reply"])
            self.assertEqual([action["type"] for action in ask["actions"]], ["label", "create_issue", "comment"])
            self.assertEqual(ask["actions"][0]["status"], "pending")
            self.assertEqual(ask["actions"][1]["repo"], "dest/one")
            self.assertEqual(ask["actions"][1]["title"], "Plan next week")
            # Nothing has been sent to GitHub yet.
            self.assertFalse(any(call[0] in {"add_labels", "create_issue", "comment_issue"} for call in fake_github.calls))
            notes = [m["note"] for m in agent.store.list_memories()]
            self.assertIn("User is planning next week.", notes)

            applied = agent.apply_ask(ask["id"])
            self.assertEqual(applied["status"], "done")
            self.assertTrue(all(action["status"] == "done" for action in applied["actions"]))
            self.assertIn(("add_labels", "a/one", 1, ("tinsel/triage",)), fake_github.calls)
            self.assertIn(("comment_issue", "a/one", 1, "Friendly nudge"), fake_github.calls)
            self.assertIn(("create_issue", "dest/one", "Plan next week", ("planning",)), fake_github.calls)
            notes = [m["note"] for m in agent.store.list_memories()]
            self.assertTrue(any("Asked Tinsel" in note and "3 actions delivered" in note for note in notes))

    def test_ask_dismiss_and_no_action_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = {
                "reply": "I will leave a comment.",
                "actions": [
                    {"type": "comment", "repo": "a/one", "number": 1, "body": "Hi", "reason": "nudge"}
                ],
                "memory_notes": [],
            }
            agent, fake_github, planner = make_agent(tmp, self.items, task=task)
            agent.update_settings({"watch_repos": ["a/one"]})
            ask = agent.ask("Leave a comment")
            self.assertEqual(ask["status"], "pending")
            dismissed = agent.dismiss_ask(ask["id"])
            self.assertEqual(dismissed["status"], "dismissed")
            self.assertEqual(dismissed["actions"][0]["status"], "cancelled")
            self.assertFalse(any(call[0] == "comment_issue" for call in fake_github.calls))
            notes = [m["note"] for m in agent.store.list_memories()]
            self.assertTrue(any("dismissed without running actions" in note for note in notes))

            planner.task_data = {"reply": "Nothing safe to do.", "actions": [], "memory_notes": []}
            answered = agent.ask("Do something impossible")
            self.assertEqual(answered["status"], "answered")
            self.assertEqual(answered["actions"], [])
            notes = [m["note"] for m in agent.store.list_memories()]
            self.assertTrue(any("Nothing safe to do" in note for note in notes))

    def test_ask_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent, _, planner = make_agent(tmp, self.items, plan={}, task_error="OpenRouter timed out")
            agent.update_settings({"watch_repos": ["a/one"]})
            with self.assertRaises(AgentError) as ctx:
                agent.ask("Do a thing")
            self.assertEqual(ctx.exception.code, "planner_failed")
            with self.assertRaises(AgentError) as ctx2:
                agent.ask("   ")
            self.assertEqual(ctx2.exception.code, "invalid_prompt")

            agent2, _, _ = make_agent(tmp, self.items, connections=("github",))
            agent2.update_settings({"watch_repos": ["a/one"]})
            with self.assertRaises(AgentError) as ctx3:
                agent2.ask("Label something")
            self.assertEqual(ctx3.exception.code, "openrouter_not_connected")


class StoreRoadmapTests(unittest.TestCase):
    def test_legacy_database_migration_and_new_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "tinsel.db"
            conn = sqlite3.connect(db_path)
            conn.executescript(
                """
                CREATE TABLE runs (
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
                """
            )
            conn.execute(
                "INSERT INTO runs (created_at, trigger, headline, summary, planner, model, nice_json, naughty_json) VALUES ('2026-12-26T00:00:00Z','manual','Old','Old','fallback','built-in','[]','[]')"
            )
            conn.commit()
            conn.close()
            store = Store(data_dir=tmp, seed_env={"TINSEL_OPERATOR_KEY": "test-key"})
            old = store.get_latest_run()
            self.assertEqual(old["headline"], "Old")
            self.assertEqual(old["published"], [])
            self.assertEqual(old["repo_stats"], [])
            new_id = store.save_run(
                {
                    "trigger": "scheduled",
                    "headline": "New",
                    "summary": "New",
                    "planner": "openrouter",
                    "model": "openrouter/free",
                    "nice": [],
                    "naughty": [],
                    "warnings": [],
                    "item_count": 0,
                    "duration_ms": 1,
                    "published": [{"repo": "a/b", "number": 1, "status": "created"}],
                    "repo_stats": [{"repo": "a/b", "open_items": 3}],
                },
                [],
                [],
            )
            saved = store.get_run(new_id)
            self.assertEqual(saved["published"][0]["status"], "created")
            self.assertEqual(saved["repo_stats"][0]["open_items"], 3)

    def test_snooze_expiry_purges_and_ask_storage(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(data_dir=tmp, seed_env={"TINSEL_OPERATOR_KEY": "test-key"})
            store.add_snooze("a/b", 1, "2000-01-01T00:00:00Z")
            store.add_snooze("a/b", 2, "2999-01-01T00:00:00Z")
            active = store.list_snoozes()
            self.assertEqual([row["number"] for row in active], [2])
            with store._connect() as conn:
                remaining = conn.execute("SELECT number FROM snoozes").fetchall()
            self.assertEqual([row["number"] for row in remaining], [2])

            ask_id = store.save_ask("Do it", "Plan", "openrouter", "openrouter/free", "note", [], [{"type": "label", "repo": "a/b", "number": 2, "labels": ["x"], "reason": "r"}])
            ask = store.get_ask(ask_id)
            self.assertEqual(ask["status"], "pending")
            self.assertEqual(ask["actions"][0]["status"], "pending")
            store.update_ask_action(ask["actions"][0]["id"], "done", {"ok": True}, "2026-12-26T00:00:00Z")
            store.update_ask(ask_id, status="done")
            refreshed = store.get_ask(ask_id)
            self.assertEqual(refreshed["status"], "done")
            self.assertEqual(refreshed["actions"][0]["status"], "done")


if __name__ == "__main__":
    unittest.main()

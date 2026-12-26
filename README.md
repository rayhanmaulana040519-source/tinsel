# Tinsel

**Your repos made the Nice List.**

Tinsel is a personal GitHub chief-of-staff that lives on a [Fly.io Sprite](https://fly.io/sprites/). It reads your watched repos' open issues and pull requests through the **Sprites GitHub connector**, asks a model through the **Sprites OpenRouter connector** what deserves attention, writes a festive **Nice List / Naughty List** brief, and proposes a small, bounded set of GitHub actions (label, comment, open issue) that you approve before anything is sent.

Built for **Fly.io Hack-mas 2026** (December 26, 2026 – January 1, 2027).

- Live demo: <https://tinsel-camxj.sprites.app/>
- Source: <https://github.com/rayhanmaulana040519-source/tinsel>
- Hack-mas post on X: <https://x.com/rayhanmlna/status/2136931078636269947>
- Built with a zero-dependency Python 3 standard library app and SQLite on the Sprite's persistent disk.

> The demo dashboard is public and read-only. Mutating controls (Run, Approve, Settings) require the operator key printed by the deploy script.

## Why Tinsel fits Hack-mas

| Requirement | How Tinsel does it |
| --- | --- |
| Personal agent on a Fly.io Sprite | Long-running `http` service on a Sprites 2 Sprite, with a web command deck, SQLite memory and a CLI. |
| At least one Sprites connector | Uses **two**: GitHub (OAuth) for issues, PRs and actions; OpenRouter (managed) for planning. |
| Credentials stay off the Sprite | Tinsel never sees a GitHub or OpenRouter API key. It discovers connectors from `http://sprite.internal/v1/gateway/list` and calls each connector's `gateway_base_url`; the Fly.io gateway attaches the credential. |
| Persistent memory | SQLite database on `/home/sprite/tinsel/data/tinsel.db` survives sleep, restart and redeploys. |
| Safe autonomy | Only `label`, `comment`, and `create_issue` actions, only in allowlisted repos, at most four per run. The LLM's output is canonicalised against real GitHub items, and unknown items or repos are dropped. |

## How it works

```
                    Fly.io Sprites gateway (holds provider keys)
                    ├── GitHub connector  ──► api.github.com
                    └── OpenRouter connector ─► openrouter.ai
                              ▲
                              │  gateway_base_url calls (no provider token)
┌─────────────────────────────┴──────────────────────────────────────┐
│  Fly.io Sprite  ·  tinsel                                          │
│                                                                    │
│  app/server.py     dashboard + JSON API (stdlib http.server)       │
│  app/agent.py      run → plan → validate → remember → apply        │
│  app/gateway.py    connector discovery + gateway calls             │
│  app/github.py     GitHub REST via connector                       │
│  app/llm.py        OpenRouter planner + deterministic fallback     │
│  app/store.py      SQLite: settings, runs, actions, memories       │
│  data/tinsel.db    persistent memory on the Sprite disk            │
└────────────────────────────────────────────────────────────────────┘
```

1. **Discover.** On every run Tinsel asks the Sprites gateway which connectors this Sprite may use and which are restricted or available.
2. **Read.** It fetches open issues and pull requests for each watched repo via the GitHub connector.
3. **Plan.** If the OpenRouter connector is connected, it asks the selected model (default `openrouter/free`) for a strict JSON plan: Nice List, Naughty List, at most three proposed actions, and short memory notes. If OpenRouter is unavailable, a deterministic built-in triage keeps the dashboard useful.
4. **Validate.** The server drops any item that does not exist in the fetched data, restricts actions to allowlisted repos, validates label/comment/issue shapes, and caps the plan.
5. **Remember.** The run, proposed actions and memory notes are saved to SQLite.
6. **Act.** With your approval (or auto-send if enabled), Tinsel calls the GitHub connector to add labels, post a comment, or open an issue. Failures are recorded per action and never abort the rest.

## Features

- **Festive command deck** — responsive dashboard with Nice List, Naughty List, action previews, run history, memory notes, per-repo health and connector status. No external fonts, scripts, images or build step.
- **Daily morning briefings** — a native **Sprites 2 scheduled automation** (`morning-brief`, default 07:00 `Asia/Jakarta`) wakes the Sprite, plans the day, and publishes a `Tinsel Daily Brief — YYYY-MM-DD` GitHub issue in each destination repo. Re-running the same day **updates the same issue** (idempotent) instead of opening duplicates; publish failures are recorded safely and never abort the run. The dashboard shows the schedule, next wake time (computed in the configured timezone) and links to published briefs.
- **Ask Tinsel command console** — describe a task in plain English; OpenRouter turns it into a preview of up to four allowlisted GitHub actions. Nothing is sent until you press **Approve & run**; **Dismiss** cancels without touching GitHub. The result is recorded in Tinsel's memory. Unsupported or destructive action types are dropped by the same validator used for daily briefs.
- **Ugly Sweater Mode** — a gloriously tacky theme toggle with a knit-pattern background, blinking fairy lights, falling snow, a marquee banner and festive microcopy. The choice persists in `localStorage`; the dashboard stays readable and responsive, and `prefers-reduced-motion` is respected.
- **Shareable screenshot card** — **Share card** renders a 1200×630 PNG summary of the live Sprite in the browser (Canvas, no dependencies). In Ugly Sweater Mode the card gets the full tacky treatment.
- **Multi-repo watchlist with routing** — watch up to four repos, each with its own **priority** (high/normal/low, used in ordering, prompts and heuristic scoring), **focus labels** (only include items carrying one of these labels), **brief destination** (new issues and daily briefs route there; global fallback available) and **muted issues**. Per-repo status cards show health, counts, filters and destination alongside live connector health.
- **Snooze & mute** — snooze any Nice/Naughty item for 1, 3 or 7 days (stored in SQLite, auto-expiring) or mute it permanently per repo. Snoozed and muted items are hidden from briefs, automatic runs and Ask Tinsel; wake or unmute them from the dashboard.
- **Connector health** — shows GitHub and OpenRouter status, setup links when missing, and the GitHub account connected through the gateway.
- **Approval queue ("Elf Post")** — proposed actions show their exact payload before sending. Select which ones to approve.
- **OpenRouter via connector** — managed connector provisioned by the deploy script, scoped to the `tinsel` name prefix and only `/v1/chat/completions` and `/v1/models`.
- **Deterministic fallback** — if OpenRouter is restricted, slow, out of credits or returns junk, Tinsel still produces a useful brief using built-in signals (bugs, urgent labels, review-ready PRs, stale items and repo priority).
- **Operator key** — mutations require `X-Tinsel-Key` (constant-time comparison). Read-only state is public for the demo.
- **CLI** — `python3 -m app.agent run`, `morning`, `apply`, `ask`, `doctor`, `state` (also available as `python3 tinsel.py …` from any working directory, which is what the Sprites automation runs).

## Automation, Ask Tinsel and watchlist controls

### Daily morning briefings (Sprites 2 automations)

`deploy/deploy.py` creates or updates a Sprites 2 automation named `morning-brief`:

- **Schedule:** cron `M H * * *` in an IANA timezone. Defaults: `07:00 Asia/Jakarta`. Configure with `--brief-hour`, `--brief-minute`, `--brief-tz`; pause with `--no-automation`.
- **Action:** runs `/usr/bin/python3 /home/sprite/tinsel/tinsel.py morning` inside the Sprite (wakes it if asleep, then `sleep_if_woken`).
- **What it does:** reads watched repos through the GitHub connector, applies muted/snoozed/focus-label filters and priorities, plans with OpenRouter (with deterministic fallback), publishes one issue per destination repo (`Tinsel Daily Brief — YYYY-MM-DD`, label `tinsel-brief`) and remembers the run.
- **Idempotent:** the date is computed in the configured timezone; an existing issue with the same title is updated in place when the brief changes, left untouched when identical, and never duplicated.
- **Routing:** repos are grouped by destination (`repo_configs[repo].brief_repo` → global `brief_repo` → the repo itself). Each destination gets only the sections for repos routed to it.
- **Visibility:** the dashboard shows the next wake time and links to published briefs; the automation's `last_exit_code`, `last_run_at` and `next_run_at` remain visible in the Sprites API / `fly sprites` tooling.

Trigger a manual test via SSH/console inside the Sprite (`python3 /home/sprite/tinsel/tinsel.py morning`), via the CLI locally (`python3 tinsel.py morning --no-publish`), or via the Sprites API `POST /v1/sprites/tinsel/automations/morning-brief/run`.

### Ask Tinsel

1. Open **Ask Tinsel**, unlock controls, type a request (or pick an example chip) and press **Plan it**.
2. Tinsel fetches the current filtered items, calls OpenRouter through its connector with the task prompt and current memory, and validates the result: only existing items may be labelled/commented, `create_issue` is routed to the right destination, unsupported action types (including anything destructive) are dropped, and at most four actions survive.
3. The plan is stored as a pending request and shown with exact payload previews. Press **Approve & run** to execute through the GitHub connector, or **Dismiss** to cancel.
4. The outcome is appended to SQLite memory (and shown under **What Tinsel remembers**).

Ask Tinsel requires the OpenRouter connector; it never falls back to a rule-based plan.

### Multi-repo watchlist, snooze and mute

- Each watched repo has `priority` (`high`/`normal`/`low`), `labels` (focus labels), `muted_issues` (numbers hidden forever) and `brief_repo` (destination). The settings UI edits these fields per repo; the API accepts the same structure as `repo_configs`.
- **Snooze** an item for 1, 3 or 7 days; snoozes live in the `snoozes` SQLite table and expire automatically. **Wake now** removes a snooze.
- **Mute** hides an item permanently until unmuted; muting clears an active snooze. Both controls require the operator key and are available on every Nice/Naughty item and in the **Snoozed & muted** panel.
- **Per-repo status** cards show the latest run's open/considered counts, muted/snoozed/label-filtered counts, brief destination, priority and any read error, next to live connector health chips.

### Ugly Sweater Mode and the share card

Toggle **Ugly Sweater** in the header. The theme persists across reloads, swaps in tacky knit stripes, blinking lights, a scrolling marquee, falling snow glyphs and festive copy, and keeps the dashboard usable on phone and desktop. Press **Share card** to open a generated 1200×630 PNG summary (top Nice List item, stats, connectors, live URL) and download it for your social post. The card follows the active theme.

## Deploy to a Fly.io Sprite

### Prerequisites

1. **Fly.io account** — sign up at <https://fly.io/app/sign-up?s=hackmas>. Organizations new to Sprites start on **Sprites 2**, which this repo targets. If your organization already uses Sprites, turn on Sprites 2 in organization settings or create a separate Sprites 2 organization.
2. **Sprites API token** — create one at <https://fly.io/dashboard/personal/sprites/tokens>. It starts with `fm2_` for Sprites 2 organizations. Keep it private.
3. **GitHub connector** — in the Fly.io dashboard open your organization → **Sprites → Connectors → Add connector → GitHub**, authorize GitHub (`public_repo`, `read:org` is enough for public repos; request `repo` if Tinsel should read and act on private repos too), then open the connector and make sure the Sprite named `tinsel` is allowed. Saving a name prefix of `tinsel` is the least-privilege choice.
4. **OpenRouter connector** — nothing to do: the deploy script provisions the managed OpenRouter connector and scopes its access policy. No OpenRouter account is required. The default model `openrouter/free` uses OpenRouter's free routing; paid models require prepaid OpenRouter credits or a BYOK OpenRouter connection.

### Deploy

From the repository root on any machine with Python 3 (no dependencies, no `flyctl` needed):

```bash
export SPRITES_TOKEN='fm2_...'
python3 deploy/deploy.py \
  --repo OWNER/REPO \
  --code-url https://github.com/OWNER/REPO \
  --brief-hour 7 --brief-tz Asia/Jakarta
```

`deploy/deploy.py`:

1. verifies the token and creates or reuses a Sprite named `tinsel` (with the `tinsel-agent` label);
2. uploads `app/` and `tinsel.py` as a small tarball over the Sprites API and unpacks them to `/home/sprite/tinsel` without touching `data/`;
3. registers the `http` service on port 8080 with `/usr/bin/python3 -m app.server`, generating an operator key (or reusing the existing one) and storing the schedule settings in the service environment;
4. makes the Sprite URL public (pass `--private` to keep it private);
5. provisions the managed OpenRouter connector and scopes OpenRouter and GitHub policies to the `tinsel` name prefix;
6. creates or updates the Sprites 2 **`morning-brief` automation** (default 07:00 `Asia/Jakarta`, idempotent timezone recreation when the timezone changes, paused with `--no-automation`);
7. polls `/api/health`, then prints the live URL, connector status, automation schedule and **operator key**.

If GitHub is not connected yet, the script prints a dashboard setup link. After you authorize GitHub and save its access policy, scope the policy from your machine with:

```bash
SPRITES_TOKEN='fm2_...' python3 deploy/deploy.py --connectors-only
```

Save the printed operator key privately. It unlocks Run, Approve, Settings, Snooze/Mute and Ask Tinsel in the dashboard. Redeploys reuse the key and schedule stored in the Sprite service environment unless you pass `--rotate-key` or new schedule flags.

Useful flags: `--name tinsel`, `--repo owner/repo` (repeat or comma-separate, up to four), `--brief-repo owner/repo`, `--model openrouter/free`, `--auto-apply`, `--private`, `--operator-key`, `--rotate-key`, `--code-url`, `--brief-hour` (0–23), `--brief-minute` (0–59), `--brief-tz` (IANA, default `Asia/Jakarta`), `--no-automation`, `--connectors-only`, `--skip-connectors`.

### First run

1. Open the printed dashboard URL.
2. Press **Unlock controls** and paste the operator key.
3. Add one or more `owner/repo` entries in **Tinsel's beat** and save. (The deploy `--repo` values seed this on first boot.)
4. Press **Run Tinsel now**. Review the Nice List, Naughty List and any actions in **Elf Post**.
5. Tick the actions you want and press **Approve & send selected**. Open the linked issues on GitHub to see the result.

## Connector permissions

The deploy script writes least-privilege access policies using the Sprite name prefix:

| Connector | Access policy | Allowed endpoints | Notes |
| --- | --- | --- | --- |
| GitHub | `name_prefix: "tinsel"` | `/user`, `/repos/*`, `/issues`, `/issues/*` | OAuth scopes `public_repo`, `read:org` for public repos (use `repo` for private repos); token stored by Fly.io. |
| OpenRouter (managed) | `name_prefix: "tinsel"` | `/v1/chat/completions`, `/v1/models` | No OpenRouter account or key; usage is billed through Sprites. |

`TINSEL_GATEWAY_ENDPOINTS` can override gateway discovery endpoints. By default Tinsel tries `http://sprite.internal/v1/gateway` (Sprites 2) and `https://api.sprites.dev/v1/gateway` (Sprites 1 legacy).

## Safety model

- **No provider secrets in the Sprite.** GitHub and OpenRouter credentials live in the Fly.io gateway; the app code never reads them.
- **Scoped connectors.** Name-prefix restriction plus endpoint allowlists. Removing the prefix or changing the Sprite name revokes access.
- **Bounded actions.** Only three action types; at most four per run; label names validated; comments capped at 2,000 characters; new issues capped at 120-character titles and 5,000-character bodies.
- **Allowlisted repos.** Label/comment actions must reference a real fetched item in a watched repo. New issues may target watched repos or the configured `brief_repo`.
- **Human in the loop by default.** Proposed actions stay pending until approved. Auto-send is opt-in via settings or `--auto-apply`.
- **No destructive operations.** Tinsel never closes, deletes, merges, pushes code or edits files.
- **Prompt-injection aware.** Issue titles and bodies are passed as untrusted data; unknown items from the model are dropped and titles/URLs come from the fetched GitHub data.
- **Mutating API requires the operator key.** `POST /api/run`, `/api/apply`, `/api/settings` require `X-Tinsel-Key` (or `Authorization: Bearer`). Keys are compared with `hmac.compare_digest`. The public dashboard exposes read-only state.
- **Security headers.** CSP, `nosniff`, `X-Frame-Options: DENY`, no-referrer, no-store API responses, strict static file whitelist.
- **Ask Tinsel guardrails.** Task plans use the same validator as briefs: only `label`, `comment`, `create_issue`; at most four actions; label/comment must reference existing filtered items; `create_issue` routes to a destination; unsupported/destructive types are dropped; nothing executes until **Approve & run**; requests and results are stored and remembered.
- **Morning automation safety.** The daily brief publishes only to routed destination repos, is idempotent per local date and destination (updates the same issue instead of duplicating), and records publish failures in the run without aborting the Sprite command.
- **Watchlist controls.** Snoozes live in SQLite with automatic expiry; muting persists per repo in settings; both require the operator key and immediately exclude items from briefs and Ask Tinsel.

## Dashboard API

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/health` | none | Liveness probe: `{"status":"ok","app":"tinsel","version":"0.1.0"}`. |
| `GET` | `/api/state` | optional | Read-only state including connectors, schedule, latest run, repo stats, asks, snoozes and memory; with a valid `X-Tinsel-Key` sets `operator.authenticated: true`. |
| `POST` | `/api/run` | key | Discover connectors, read filtered watched repos, plan with OpenRouter (or fallback), save run, repo stats and pending actions. Optional `{"publish": true}` publishes the brief issue now. |
| `POST` | `/api/apply` | key | Body `{"run_id": 1, "action_ids": [1, 2]}`; sends selected pending actions through the GitHub connector. |
| `POST` | `/api/settings` | key | Update `watch_repos`, `repo_configs`, `brief_repo`, `model`, `auto_apply`. |
| `POST` | `/api/ask` | key | Body `{"prompt": "…"}`; OpenRouter plans a safe action preview and stores a pending request. |
| `POST` | `/api/ask/apply` | key | Body `{"ask_id": 1}`; executes the pending actions for an Ask Tinsel request and records the result in memory. |
| `POST` | `/api/ask/dismiss` | key | Body `{"ask_id": 1}`; cancels pending actions without calling GitHub. |
| `POST` | `/api/snooze` | key | Body `{"repo": "o/r", "number": 5, "days": 3}` or `{"repo": "o/r", "number": 5, "remove": true}`. |
| `POST` | `/api/mute` | key | Body `{"repo": "o/r", "number": 5, "muted": true}` (or `false` to unmute). |

## Persistence and operations

- Data directory: `/home/sprite/tinsel/data` (`TINSEL_DATA_DIR`).
- SQLite database: `data/tinsel.db` (WAL mode) with `settings`, `runs`, `actions`, `memories`.
- Operator key file is only used when `TINSEL_OPERATOR_KEY` is not set (local development).
- Redeploys replace `app/` and preserve `data/`, so watchlist, history, memories and pending actions survive.
- To reset memory, destroy and recreate the Sprite or remove `data/tinsel.db` inside it.
- Runtime: Python 3 standard library only; no `pip install`, no build step, no external JavaScript/CSS/fonts.

## Local development and tests

```bash
# Run the dashboard locally (connector calls will show gateway unavailable outside a Sprite)
TINSEL_DATA_DIR=./data TINSEL_DISABLE_AUTH=1 python3 -m app.server --port 8080

# Or seed a local instance:
TINSEL_DATA_DIR=./data TINSEL_WATCH_REPOS=owner/repo TINSEL_DISABLE_AUTH=1 python3 -m app.server

# Unit tests (no network, no dependencies)
python3 -m unittest discover -s tests -v

# CLI
python3 -m app.agent doctor
python3 -m app.agent run --trigger scheduled --publish
python3 -m app.agent morning --no-publish
python3 -m app.agent ask "Label the most urgent bug"
python3 -m app.agent apply --run-id 1
```

`TINSEL_DISABLE_AUTH=1` is for local development only; never set it on a public Sprite.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `TINSEL_DATA_DIR` | `<repo>/data` | Where `tinsel.db` and the local operator key live. |
| `TINSEL_OPERATOR_KEY` | generated | Key required for mutations. Deploy sets this in the service environment. |
| `TINSEL_WATCH_REPOS` | empty | Comma-separated `owner/repo` values used to seed the watchlist on first boot. |
| `TINSEL_BRIEF_REPO` | empty | Optional global destination repo for `create_issue` actions and briefs. |
| `TINSEL_MODEL` | `openrouter/free` | OpenRouter model id. |
| `TINSEL_AUTO_APPLY` | `0` | `1` sends proposed actions automatically. |
| `TINSEL_CODE_URL` | empty | Source URL shown in the dashboard footer. |
| `TINSEL_BRIEF_ENABLED` | `0` | `1` when the deploy script configured the morning automation. |
| `TINSEL_BRIEF_HOUR` / `TINSEL_BRIEF_MINUTE` | `7` / `0` | Local morning-brief time used for the dashboard schedule display. |
| `TINSEL_BRIEF_TIMEZONE` | `UTC` in app, `Asia/Jakarta` from deploy | IANA timezone used to compute next wake and brief date. |
| `TINSEL_BRIEF_AUTOMATION` | `morning-brief` | Sprites automation name shown in the dashboard. |
| `TINSEL_GATEWAY_ENDPOINTS` | Sprites 2 + Sprites 1 defaults | Comma-separated gateway base URLs to probe. |
| `TINSEL_DISABLE_AUTH` | unset | `1` disables operator-key checks (local development only). |

## Project layout

```
app/
  server.py          HTTP server, static files, JSON API, auth gate
  agent.py           orchestration, settings/routing, plan finalisation, asks, snooze, CLI
  gateway.py         connector discovery and gateway HTTP client
  github.py          GitHub REST through the connector (issues, labels, comments, brief lookup/update)
  llm.py             OpenRouter brief + task planners, JSON extraction, deterministic fallback
  store.py           SQLite schema and persistence (settings, runs, actions, asks, snoozes, memories)
  web/               index.html, app.css, extensions.css, app.js, favicon.svg
tinsel.py            root CLI entry point used by Sprites automations
deploy/
  deploy.py          zero-dependency Sprites 2 deployment, connector setup and automation setup
docs/
  DEMO_SCRIPT.md     3-minute demo video script
  X_POST.md          X/Bluesky/LinkedIn/Reddit drafts tagging @flydotio
  SUBMISSION.md      copy-paste answers for the Hack-mas Google Form
tests/
  test_tinsel.py     unit tests for logic, store, agent and gateway normalisation
  test_roadmap.py    tests for automation, Ask Tinsel, snooze/mute, routing and migrations
```

## Hack-mas submission checklist

See [docs/SUBMISSION.md](docs/SUBMISSION.md) for the Google Form answers, [docs/X_POST.md](docs/X_POST.md) for the social post drafts, and [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) for the 3-minute demo script.

## License

MIT — see [LICENSE](LICENSE).

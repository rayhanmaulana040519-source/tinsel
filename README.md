# Tinsel

**Your repos made the Nice List.**

Tinsel is a personal GitHub chief-of-staff that lives on a [Fly.io Sprite](https://fly.io/sprites/). It reads your watched repos' open issues and pull requests through the **Sprites GitHub connector**, asks a model through the **Sprites OpenRouter connector** what deserves attention, writes a festive **Nice List / Naughty List** brief, and proposes a small, bounded set of GitHub actions (label, comment, open issue) that you approve before anything is sent.

Built for **Fly.io Hack-mas 2026** (December 26, 2026 – January 1, 2027).

- Live demo: <https://tinsel-camxj.sprites.app/>
- Source: <https://github.com/rayhanmaulana040519-source/tinsel>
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

- **Festive command deck** — responsive dashboard with Nice List, Naughty List, action previews, run history and memory notes. No external fonts, scripts, images or build step.
- **Connector health** — shows GitHub and OpenRouter status, setup links when missing, and the account GitHub is connected as.
- **Approval queue ("Elf Post")** — proposed actions show their exact payload before sending. Select which ones to approve.
- **OpenRouter via connector** — managed connector provisioned by the deploy script, scoped to the `tinsel` name prefix and only `/v1/chat/completions` and `/v1/models`.
- **Deterministic fallback** — if OpenRouter is restricted, out of credits or returns junk, Tinsel still produces a useful brief using built-in signals (bugs, urgent labels, review-ready PRs, stale items).
- **Operator key** — mutations require `X-Tinsel-Key` (constant-time comparison). Read-only state is public for the demo.
- **Automation-ready CLI** — `python3 -m app.agent run --trigger scheduled --apply` can be wired into Sprites 2 scheduled automations (the dashboard's built-in morning-briefing automation is the next planned feature).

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
  --code-url https://github.com/OWNER/REPO
```

`deploy/deploy.py`:

1. verifies the token and creates or reuses a Sprite named `tinsel` (with the `tinsel-agent` label);
2. uploads `app/` as a small tarball over the Sprites API and unpacks it to `/home/sprite/tinsel` without touching `data/`;
3. registers the `http` service on port 8080 with `/usr/bin/python3 -m app.server`, generating an operator key (or reusing the existing one);
4. makes the Sprite URL public (pass `--private` to keep it private);
5. provisions the managed OpenRouter connector and scopes OpenRouter and GitHub policies to the `tinsel` name prefix;
6. polls `/api/health`, then prints the live URL, connector status and **operator key**.

If GitHub is not connected yet, the script prints a dashboard setup link. After you authorize GitHub and save its access policy, scope the policy from your machine with:

```bash
SPRITES_TOKEN='fm2_...' python3 deploy/deploy.py --connectors-only
```

Save the printed operator key privately. It unlocks Run, Approve and Settings in the dashboard. Redeploys reuse the key stored in the Sprite service environment unless you pass `--rotate-key`.

Useful flags: `--name tinsel`, `--repo owner/repo` (repeat or comma-separate, up to four), `--brief-repo owner/repo`, `--model openrouter/free`, `--auto-apply`, `--private`, `--operator-key`, `--rotate-key`, `--code-url`, `--connectors-only`, `--skip-connectors`.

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

## Dashboard API

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/health` | none | Liveness probe: `{"status":"ok","app":"tinsel","version":"0.1.0"}`. |
| `GET` | `/api/state` | optional | Read-only state; with a valid `X-Tinsel-Key` sets `operator.authenticated: true`. |
| `POST` | `/api/run` | key | Discover connectors, read watched repos, plan with OpenRouter (or fallback), save run and pending actions. |
| `POST` | `/api/apply` | key | Body `{"run_id": 1, "action_ids": [1, 2]}`; sends selected pending actions through GitHub connector. |
| `POST` | `/api/settings` | key | Update `watch_repos`, `brief_repo`, `model`, `auto_apply`. |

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
python3 -m app.agent run --trigger scheduled
python3 -m app.agent apply --run-id 1
```

`TINSEL_DISABLE_AUTH=1` is for local development only; never set it on a public Sprite.

## Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `TINSEL_DATA_DIR` | `<repo>/data` | Where `tinsel.db` and the local operator key live. |
| `TINSEL_OPERATOR_KEY` | generated | Key required for mutations. Deploy sets this in the service environment. |
| `TINSEL_WATCH_REPOS` | empty | Comma-separated `owner/repo` values used to seed the watchlist on first boot. |
| `TINSEL_BRIEF_REPO` | empty | Optional destination repo for `create_issue` actions. |
| `TINSEL_MODEL` | `openrouter/free` | OpenRouter model id. |
| `TINSEL_AUTO_APPLY` | `0` | `1` sends proposed actions automatically. |
| `TINSEL_CODE_URL` | empty | Source URL shown in the dashboard footer. |
| `TINSEL_GATEWAY_ENDPOINTS` | Sprites 2 + Sprites 1 defaults | Comma-separated gateway base URLs to probe. |
| `TINSEL_DISABLE_AUTH` | unset | `1` disables operator-key checks (local development only). |

## Project layout

```
app/
  server.py          HTTP server, static files, JSON API, auth gate
  agent.py           orchestration, settings validation, plan finalisation, apply logic, CLI
  gateway.py         connector discovery and gateway HTTP client
  github.py          GitHub REST through the connector
  llm.py             OpenRouter planner, JSON extraction, deterministic fallback
  store.py           SQLite schema and persistence
  web/               index.html, app.css, app.js, favicon.svg
deploy/
  deploy.py          zero-dependency Sprites 2 deployment + connector setup
docs/
  DEMO_SCRIPT.md     3-minute demo video script
  X_POST.md          X/Bluesky/LinkedIn/Reddit drafts tagging @flydotio
  SUBMISSION.md      copy-paste answers for the Hack-mas Google Form
tests/
  test_tinsel.py     unit tests for logic, store, agent and gateway normalisation
```

## Hack-mas submission checklist

See [docs/SUBMISSION.md](docs/SUBMISSION.md) for the Google Form answers, [docs/X_POST.md](docs/X_POST.md) for the social post drafts, and [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) for the 3-minute demo script.

## License

MIT — see [LICENSE](LICENSE).

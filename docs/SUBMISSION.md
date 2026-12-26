# Hack-mas 2026 submission answers

Form: <https://docs.google.com/forms/d/e/1FAIpQLSfyfa0GMCBakU0rt54H54aFKYaVroS7R0yL96fNtbItREuRxg/viewform>

Deadline: **11:59 PM PST, Friday, January 1, 2027** (already January 2 in Indonesia — submit before the deadline).

Fill in the personal fields yourself; copy the project fields as written.

| Form field | Answer |
| --- | --- |
| **Your name** | `[your name]` |
| **Email address** | `[your email]` |
| **The email on your Fly.io account, if it's different from the one above** | `[leave blank if same]` |
| **What is your agent called?** | Tinsel |
| **What does your agent do? A sentence or two is perfect.** | Tinsel is a personal GitHub chief-of-staff that lives on a Fly.io Sprite. It reads my watched repos' open issues and pull requests through the GitHub connector, plans Nice List / Naughty List briefs with OpenRouter (managed Sprites connector), wakes every morning through a native Sprites 2 automation to publish an idempotent daily brief issue in the right destination repo, and proposes bounded GitHub actions (label, comment, open issue) that I approve. It also includes an Ask Tinsel command console, per-repo priorities/focus labels/muting/snoozing, an Ugly Sweater Mode, and a generated shareable summary card. |
| **Which Sprites connector (or connectors) did you use?** | Two: GitHub (OAuth) for issues, pull requests, labels, comments, brief publication and updates; and OpenRouter (managed Sprites connector) for daily planning and Ask Tinsel task plans. Provider credentials stay in the Fly.io gateway and are never present in the Sprite. |
| **Link to your code (public github repo)** | https://github.com/rayhanmaulana040519-source/tinsel |
| **Link to your demo (tell your agent to make the url public)** | https://tinsel-camxj.sprites.app/ |
| **Link to your post on X, Bluesky, LinkedIn, or Reddit (the one where you tagged @flydotio)** | https://x.com/rayhanmlna/status/2136931078636269947 |
| **Is there anything else you'd like the judges to know?** | Tinsel is built on Sprites 2 with a zero-dependency Python stdlib app, SQLite memory on the Sprite's persistent disk, and 25 unit tests. Both connectors are scoped to the `tinsel` Sprite prefix with endpoint allowlists. In the live demo: an OpenRouter-planned run delivered three real GitHub actions (labels `bug` + `tinsel/urgent` and a comment on issue #5, plus a comment on issue #2); the Sprites 2 `morning-brief` automation (07:00 Asia/Jakarta) created and then idempotently updated the single `Tinsel Daily Brief — 2026-12-27` issue (#6); and Ask Tinsel planned, previewed and then executed a label + supportive comment on issue #6, recording the result in memory. A fresh OpenRouter-planned run then delivered three more comments on issues #6, #5 and #2 (six delivered actions in total). The dashboard is public and read-only; mutations require an operator key. LLM output is canonicalised against real GitHub items, limited to four safe actions, and falls back to deterministic triage if OpenRouter is slow. Built during Hack-mas 2026. |

## Pre-submission checklist

- [x] Public code repo exists and opens while logged out: https://github.com/rayhanmaulana040519-source/tinsel
- [x] Public demo URL opens while logged out and shows **Sprite connected**, the published brief link, Ask Tinsel, watchlist status and Ugly Sweater toggle: https://tinsel-camxj.sprites.app/
- [x] GitHub connector is connected, scoped to the `tinsel` prefix, and real actions succeeded on GitHub.
- [x] OpenRouter planner is connected; daily automation `morning-brief` is enabled and next wake is shown in the dashboard.
- [x] The social post is published on X tagging **@flydotio** (with a generated Tinsel share image): https://x.com/rayhanmlna/status/2136931078636269947
- [x] The Google Form was submitted on December 27, 2026 (confirmation: "Jawaban Anda telah direkam.").
- [x] Operator key and Sprites token are stored privately; neither is committed to the repo.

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
| **What does your agent do? A sentence or two is perfect.** | Tinsel is a personal GitHub chief-of-staff that lives on a Fly.io Sprite. It discovers Sprites connectors through the gateway, reads my watched repos' open issues and pull requests through the GitHub connector, asks OpenRouter (via the managed Sprites connector) for a daily Nice List and Naughty List, and proposes a small bounded set of GitHub actions (label, comment, open issue) that I approve before anything is sent. |
| **Which Sprites connector (or connectors) did you use?** | Two: GitHub (OAuth) for issues, pull requests and actions, and OpenRouter (managed Sprites connector) for planning. Provider credentials stay in the Fly.io gateway and are never present in the Sprite. |
| **Link to your code (public github repo)** | https://github.com/rayhanmaulana040519-source/tinsel |
| **Link to your demo (tell your agent to make the url public)** | https://tinsel-camxj.sprites.app/ |
| **Link to your post on X, Bluesky, LinkedIn, or Reddit (the one where you tagged @flydotio)** | `[paste the public post URL after posting]` |
| **Is there anything else you'd like the judges to know?** | Tinsel is built on Sprites 2 with a zero-dependency Python stdlib app and SQLite memory on the Sprite's persistent disk, so watchlist, run history, pending actions and notes survive sleep, restart and redeploy. Both connectors are scoped to the `tinsel` Sprite prefix with endpoint allowlists. The live demo already contains one completed OpenRouter-planned run that delivered three GitHub actions (labels `bug` + `tinsel/urgent` on issue #5 and constructive comments on issues #5 and #2). The dashboard is public and read-only; mutations require an operator key. LLM output is canonicalised against fetched GitHub data and limited to at most four optional labels/comments/new issues in allowlisted repos, with a deterministic fallback when OpenRouter is slow or unavailable. Built during Hack-mas 2026. |

## Pre-submission checklist

- [ ] Public code repo exists and opens while logged out: https://github.com/rayhanmaulana040519-source/tinsel
- [ ] Public demo URL opens while logged out and shows **Sprite connected**: https://tinsel-camxj.sprites.app/
- [ ] GitHub connector is connected, scoped to the `tinsel` prefix, and a test run + approved action succeeded on GitHub.
- [ ] OpenRouter connector is connected (managed) and a run used the OpenRouter planner (or the dashboard shows the deterministic fallback honestly).
- [ ] The social post is published on X, Bluesky, LinkedIn or Reddit and tags **@flydotio**.
- [ ] The Google Form is submitted and the confirmation screen is saved.
- [ ] Operator key and Sprites token are stored privately; neither is committed to the repo.

# Hack-mas social post drafts

Use at least one platform and tag **@flydotio**. X is the primary draft below. Attach a demo video, the generated **Share card** PNG (press **Share card** in the dashboard), or screenshots.

Links:

- Live demo: <https://tinsel-camxj.sprites.app/>
- Code: <https://github.com/rayhanmaulana040519-source/tinsel>

---

## X (Twitter) — main post (under 280 characters)

**Copy:**

> Meet Tinsel — my GitHub chief-of-staff for @flydotio Hack-mas.
>
> Lives on a Fly.io Sprite. Reads issues/PRs via Sprites connectors, asks OpenRouter what matters, runs a daily brief, and only acts when I approve.
>
> https://tinsel-camxj.sprites.app
> https://github.com/rayhanmaulana040519-source/tinsel

**Suggested alt text for the attached screenshot/video:** "Tinsel dashboard on Fly.io Sprites showing the Nice List and Naughty List of GitHub issues, a published daily brief, and Ask Tinsel with an action approval queue."

### X thread (optional replies)

**1/**

> Runs on a Fly.io Sprites 2 machine. A native Sprites automation wakes Tinsel at 07:00 Asia/Jakarta, generates the daily brief, and publishes or updates one `Tinsel Daily Brief — YYYY-MM-DD` issue in the routed destination repo — idempotent, no duplicates, and safe if OpenRouter is slow.

**2/**

> Ask Tinsel: type a task in plain English, OpenRouter plans up to four safe GitHub actions, the server checks every repo/number/payload against real fetched items, and nothing is sent until I press Approve & run. Dismiss cancels cleanly and the result is remembered.

**3/**

> Watchlist superpowers: up to four repos with their own priority, focus labels, muted issues and brief destination, plus 1/3/7-day snoozes. Connector keys stay in the Fly.io gateway; the Sprite only calls gateway URLs. Zero-dependency Python + SQLite on the Sprite disk.

**4/**

> Also included: an Ugly Sweater Mode (knit stripes, blinking lights, falling snow, festive copy) and a built-in Share card that renders a 1200×630 PNG summary in the browser. 🎄
>
> Built for @flydotio Hack-mas 2026.
> Demo: https://tinsel-camxj.sprites.app
> Code: https://github.com/rayhanmaulana040519-source/tinsel

---

## Bluesky

**Copy:**

> Meet Tinsel — my personal GitHub chief-of-staff for @flydotio Hack-mas.
>
> Runs on a Fly.io Sprite, uses Sprites connectors (GitHub + OpenRouter), wakes daily via a Sprites automation to publish the morning brief, and only touches GitHub when I approve.
>
> Live: https://tinsel-camxj.sprites.app
> Code: https://github.com/rayhanmaulana040519-source/tinsel

Attach a screenshot, the Share card PNG, or the demo clip. Mention/tag `@flydotio` in the post if the handle resolves on Bluesky; keep `@flydotio` in the text either way.

---

## LinkedIn

**Copy:**

> I built Tinsel for Fly.io Hack-mas 2026: a personal GitHub chief-of-staff that lives on a Fly.io Sprite.
>
> Tinsel reads my watched repos' open issues and pull requests through the Sprites GitHub connector and asks OpenRouter, through a second managed Sprites connector, to separate what deserves attention from what is quietly going stale. A native Sprites 2 scheduled automation wakes it every morning at 07:00 Asia/Jakarta to publish an idempotent daily brief issue in the right destination repo. When I want something specific, Ask Tinsel turns a plain-English request into a preview of up to four safe GitHub actions and waits for my approval before sending anything.
>
> The part I am proudest of is the security model: GitHub and OpenRouter credentials never enter the Sprite — the Fly.io gateway attaches them — and both connectors are scoped by Sprite prefix and endpoint allowlist. Per-repo priorities, focus labels, muted issues and snoozes decide what Tinsel looks at; its memory is SQLite on the Sprite's persistent disk. The whole app is zero-dependency Python, and it even has a gloriously tacky Ugly Sweater Mode with a generated share card.
>
> Live demo: https://tinsel-camxj.sprites.app
> Code: https://github.com/rayhanmaulana040519-source/tinsel
>
> Thanks to @flydotio for running Hack-mas! 🎄

---

## Reddit (r/SideProject, r/Flyio, or similar)

**Title:** Tinsel — a personal GitHub chief-of-staff on Fly.io Sprites (Hack-mas 2026)

**Body:**

> I built Tinsel for Fly.io Hack-mas 2026. It is a persistent personal agent running on a Fly.io Sprite:
>
> - Discovers connectors through the Sprites gateway and reads my watched repos' open issues/PRs through the GitHub connector.
> - Asks OpenRouter (managed Sprites connector) for a daily Nice List / Naughty List, with a deterministic fallback.
> - Uses a native Sprites 2 automation to wake every morning and publish an idempotent daily brief issue, routed to the right destination repo.
> - Ask Tinsel: turns a plain-English request into a preview of up to four safe actions (label, comment, open issue) and sends them only after I approve.
> - Multi-repo watchlist with per-repo priority, focus labels, muted issues, brief destinations and 1/3/7-day snoozes.
> - Keeps settings, runs, actions, asks, snoozes and memory notes in SQLite on the Sprite disk.
> - Holds no GitHub or OpenRouter keys in the Sprite — the gateway holds both.
> - Bonus: Ugly Sweater Mode and a browser-generated Share card PNG.
>
> Code: https://github.com/rayhanmaulana040519-source/tinsel
> Live read-only demo: https://tinsel-camxj.sprites.app
>
> Built for @flydotio Hack-mas. Feedback welcome!

---

## Posting checklist

- [ ] Post on at least one of X, Bluesky, LinkedIn or Reddit, **tagging @flydotio**.
- [ ] Attach a screenshot, the generated Share card PNG, or the 3-minute demo video if available.
- [ ] Copy the public post URL.
- [ ] Paste it into the Google Form answers in `docs/SUBMISSION.md`.
- [ ] Submit before **11:59 PM PST on Friday, January 1, 2027**.

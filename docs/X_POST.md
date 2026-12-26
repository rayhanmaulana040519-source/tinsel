# Hack-mas social post drafts

Use at least one platform and tag **@flydotio**. X is the primary draft below. Attach the 3-minute video or a short screen recording if you have one.

Links:

- Live demo: <https://tinsel-camxj.sprites.app/>
- Code: <https://github.com/rayhanmaulana040519-source/tinsel>

---

## X (Twitter) — main post (under 280 characters)

**Copy:**

> Meet Tinsel — my personal GitHub chief-of-staff for @flydotio Hack-mas.
>
> Lives on a Fly.io Sprite. Reads issues/PRs via Sprites connectors, asks OpenRouter what matters, and only touches GitHub when I approve.
>
> https://tinsel-camxj.sprites.app
> https://github.com/rayhanmaulana040519-source/tinsel

**Suggested alt text for the attached screenshot/video:** "Tinsel dashboard on Fly.io Sprites showing the Nice List and Naughty List of GitHub issues with an approval queue for proposed labels and comments."

### X thread (optional replies)

**1/**

> How it works: Tinsel asks the Sprites gateway which connectors it can use. GitHub and OpenRouter keys stay in the Fly.io gateway — the Sprite never sees them. Its watchlist, run history and notes live in SQLite on the Sprite's persistent disk, so memory survives sleep and restart.

**2/**

> Safety first: the model can only suggest `label`, `comment` or `create_issue` in allowlisted repos. Every proposed item is checked against real GitHub data, capped at 4 actions per run, and waits in "Elf Post" for my approval. No close, delete, merge or push.

**3/**

> Also inside: connector health panel, action payload previews, deterministic fallback if OpenRouter is unavailable, and a zero-dependency Python stdlib codebase (no pip install, no build step). MIT licensed.

**4/**

> Built for @flydotio Hack-mas 2026 🎄
> Try the read-only demo: https://tinsel-camxj.sprites.app
> Read the code: https://github.com/rayhanmaulana040519-source/tinsel

---

## Bluesky

**Copy:**

> Meet Tinsel — my personal GitHub chief-of-staff for @flydotio Hack-mas.
>
> Runs on a Fly.io Sprite, uses Sprites connectors (GitHub + OpenRouter), and only touches GitHub when I approve.
>
> Live: https://tinsel-camxj.sprites.app
> Code: https://github.com/rayhanmaulana040519-source/tinsel

Attach a screenshot or the demo clip. Mention/tag `@flydotio` in the post if the handle resolves on Bluesky; keep `@flydotio` in the text either way.

---

## LinkedIn

**Copy:**

> I built Tinsel for Fly.io Hack-mas 2026: a personal GitHub chief-of-staff that lives on a Fly.io Sprite.
>
> Tinsel reads my watched repos' open issues and pull requests through the Sprites GitHub connector, asks OpenRouter (through a second managed Sprites connector) to separate what deserves attention from what is quietly going stale, and proposes a few safe GitHub actions. Nothing reaches GitHub until I approve it.
>
> The part I am proudest of is the security model: GitHub and OpenRouter credentials never enter the Sprite — the Fly.io gateway attaches them — and Tinsel's connectors are scoped by Sprite prefix and endpoint allowlist. Its memory is SQLite on the Sprite's persistent disk, and the whole app is zero-dependency Python with no build step.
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
> - Proposes a bounded set of labels, comments or new issues in allowlisted repos, then sends them through the GitHub connector only after I approve.
> - Keeps settings, runs, actions and memory notes in SQLite on the Sprite disk.
> - Holds no GitHub or OpenRouter keys in the Sprite — the gateway holds both.
>
> Code: https://github.com/rayhanmaulana040519-source/tinsel
> Live read-only demo: https://tinsel-camxj.sprites.app
>
> Built for @flydotio Hack-mas. Feedback welcome!

---

## Posting checklist

- [ ] Post on at least one of X, Bluesky, LinkedIn or Reddit, **tagging @flydotio**.
- [ ] Attach a screenshot or the 3-minute demo video if available.
- [ ] Copy the public post URL.
- [ ] Paste it into the Google Form answers in `docs/SUBMISSION.md`.
- [ ] Submit before **11:59 PM PST on Friday, January 1, 2027**.

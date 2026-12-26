# Tinsel — 3-minute demo video script

Target length: **2:45–2:55** (hard cap: 3:00). Video demos are optional but earn bonus points in Hack-mas judging.

## Before you record (5-minute checklist)

- [ ] Sprite is deployed: <https://tinsel-camxj.sprites.app/> loads and shows **Sprite connected**.
- [ ] GitHub connector is connected and the dashboard shows **GitHub · Connected as @rayhanmaulana040519-source**. The Sprite prefix `tinsel` is allowed in the connector's access policy.
- [ ] OpenRouter connector is connected (managed). `openrouter/free` is the selected model.
- [ ] The watchlist contains `rayhanmaulana040519-source/tinsel`. That repo already has five open backlog issues (#1–#5) ready to triage; keep them open for the demo.
- [ ] Keep one issue ready where Tinsel can safely add a label or leave a constructive comment (issue #5 is a good candidate).
- [ ] You have your **operator key** copied somewhere private (from deploy output; not shown on screen while typing).
- [ ] Browser zoom is comfortable and notifications are silenced. Use a clean browser window.
- [ ] Prepare a second tab with the GitHub repo open so you can show the real action result at the end.
- [ ] Dry-run the flow once so the first on-camera run is quick. The OpenRouter `openrouter/free` route can take 20–45 seconds; if it takes longer than 75 seconds, Tinsel automatically falls back to its built-in triage and says so in the brief.
- [ ] The live demo currently has one OpenRouter-planned run with **three delivered actions** (labels `bug` + `tinsel/urgent` on issue #5, and comments on issues #5 and #2). For the video you can either show that completed run as proof, or press **Run Tinsel now** for a fresh brief and approve any new actions.

## Shot list and narration

### 0:00–0:18 — Hook (dashboard hero, no clicks)

**Screen:** The Tinsel dashboard at the top of the page. Slowly scroll a few pixels so the hero and status card are both visible.

**Narration:**
> "It's Hack-mas, and my repos are already on the Naughty List. This is Tinsel: a personal GitHub chief-of-staff that lives on a Fly.io Sprite. It reads my issues and pull requests through Sprites connectors, asks OpenRouter what matters, and only touches GitHub when I say so."

### 0:18–0:40 — Runs on a Sprite, credentials stay in the gateway

**Screen:** Point/highlight the status card: **Sprite connected**, **Watched repos**, and the two connector rows. Hover over **Connector gateway: Linked**.

**Narration:**
> "Tinsel runs as a persistent HTTP service on a Fly.io Sprites 2 Sprite. It discovers connectors through the Sprites gateway, and it never holds a GitHub or OpenRouter key — the Fly.io gateway keeps both credentials off the Sprite. Its memory is a SQLite database on the Sprite's own disk."

### 0:40–0:55 — Unlock controls

**Screen:** Tap **Unlock controls**. The dialog opens. Paste the operator key and tap **Unlock controls**. The button changes to **Lock controls**, and the watchlist fields become editable.

**Narration:**
> "The dashboard is public and read-only so anyone can follow along. Anything that changes state — running Tinsel, approving actions, editing the watchlist — needs the operator key."

### 0:55–1:35 — Run Tinsel now

**Screen:** Tap **Run Tinsel now**. Button shows "Checking the workshop…". Wait for the brief to appear (the free OpenRouter route can take ~20–45 seconds; cut the wait in editing if needed). Then highlight:
1. The **Today's brief** headline and summary, plus the **OpenRouter via connector** chip.
2. **The Nice List**: the bug / important item with its "why" and "next step".
3. **The Naughty List**: the stale or unlabeled item.

**Narration:**
> "I press Run Tinsel now. Tinsel reads the open issues and PRs through the GitHub connector, sends a compact snapshot to OpenRouter through the second connector, and gets back a strict JSON plan. The server checks every proposed item against the real GitHub data — anything hallucinated gets dropped. Here's what deserves attention today on the Nice List, and here's what's quietly going stale on the Naughty List."

### 1:35–2:15 — Review and approve real actions

**Screen:** Scroll to **Elf Post — Actions waiting for your okay**. Show the pending actions and their payload previews (label names, comment text, or new issue title/body). Point out the repo is inside the watchlist. Keep one or two actions ticked and tap **Approve & send selected**. Wait for the toast **Sent N action(s) to GitHub.**

**Narration:**
> "This is the part I like: Tinsel doesn't just chat. It proposes a few bounded GitHub actions — labels, comments, or a new issue — only in allowlisted repos, capped at four. I can read exactly what it will send. I approve, and it calls the GitHub connector. No destructive actions: no closing, merging or deleting."

### 2:15–2:38 — Show the real result on GitHub

**Screen:** Switch to the prepared GitHub tab and refresh the issue. Show the new label, comment, or new issue. Switch back to Tinsel and point at the action now showing **done** with the **View it ↗** link, then briefly show **Recent runs** and **What Tinsel remembers**.

**Narration:**
> "And there it is on GitHub — a real label, comment, or issue, sent through the Sprites GitHub connector. Tinsel remembers the run and any notes in SQLite, so the next brief builds on this one even after the Sprite sleeps or restarts."

### 2:38–2:52 — Close

**Screen:** Scroll to the footer showing **Built for Fly.io Hack-mas 2026** and the source link. Hold on the dashboard.

**Narration:**
> "Tinsel: a persistent personal agent on Fly.io Sprites, two Sprites connectors, zero provider keys in the Sprite, and a zero-dependency Python codebase. Built for Fly.io Hack-mas 2026 — code and live demo are linked below. Thanks, @flydotio!"

## Recording tips

- Record in landscape on a phone/tablet or desktop browser; the layout works in both.
- If OpenRouter's free route is slow, cut the wait in editing (keep a 1-second transition) or point out that the built-in deterministic fallback appears automatically if OpenRouter is unavailable.
- Do not show the operator key, Fly.io dashboard tokens, email address, or any private repo issue titles.
- If GitHub actions fail on camera (e.g., connector scope issue), keep the run and explain the failure pill in Elf Post — it is still a working agent showing safe error handling.
- Upload the video to X, Bluesky, LinkedIn or Reddit together with the post from `docs/X_POST.md`, tagging `@flydotio`.

# Tinsel — 3-minute demo video script

Target length: **2:45–2:55** (hard cap: 3:00). Video demos are optional but earn bonus points in Hack-mas judging.

## Before you record (5-minute checklist)

- [ ] Sprite is deployed: <https://tinsel-camxj.sprites.app/> loads and shows **Sprite connected**, **Morning brief 07:00 Asia/Jakarta** and both connectors connected.
- [ ] The watchlist contains `rayhanmaulana040519-source/tinsel` (the repo has open backlog issues #1–#5, daily brief issue #6, and delivered actions from earlier runs).
- [ ] You copied the **operator key** privately (from deploy output / `docs` credentials); never show it on screen while typing.
- [ ] OpenRouter is connected; `openrouter/free` can take 20–88 seconds. If it exceeds ~88 seconds, Tinsel automatically falls back to deterministic triage and says so in the brief — that is a feature, not a failure.
- [ ] Browser zoom is comfortable, notifications are silenced, and a second tab has the GitHub repo open (issue #5 and issue #6).
- [ ] Dry-run once. You do **not** need to create new labels/comments on camera if using the already-delivered run — simply show the completed actions and history. If you press **Run Tinsel now** and get fresh pending actions, approve one to show the full loop.

## Shot list and narration

### 0:00–0:18 — Hook (dashboard hero)

**Screen:** The top of the Tinsel dashboard. Point at the headline, **Sprite connected**, stats and the two connector rows.

**Narration:**
> "It's Hack-mas, and my repos are already on the Naughty List. This is Tinsel: a personal GitHub chief-of-staff that lives on a Fly.io Sprite. It reads my issues and pull requests through Sprites connectors, plans with OpenRouter, wakes itself every morning, and only touches GitHub when I say so."

### 0:18–0:42 — Runs on a Sprite, keys stay in the gateway

**Screen:** Highlight **Morning brief 07:00 Asia/Jakarta**, **Connector gateway Linked**, **GitHub connected as @…**, **OpenRouter connected · openrouter/free**, then scroll to **Today's brief** showing the published link **Morning brief → …/tinsel#6**.

**Narration:**
> "Tinsel runs as a persistent service on a Fly.io Sprites 2 machine. A native Sprites automation wakes it every morning at seven Jakarta time and publishes an idempotent daily brief issue — if it runs twice, it updates the same issue instead of opening a new one. Both connector keys stay in the Fly.io gateway; the Sprite never holds them."

### 0:42–1:10 — The Nice List, Naughty List and per-repo health

**Screen:** Scroll through the Nice List and Naughty List items. Point at an item's **Snooze / Mute** controls, then briefly show **Your repos at a glance** (priority, destination, counts, connector health).

**Narration:**
> "Each item has a precise why and next step. Tinsel checks every item against real GitHub data, so hallucinated issues get dropped. I can snooze anything for one, three or seven days, mute it, or give each repo its own priority, focus labels and briefing destination."

### 1:10–1:40 — Ugly Sweater Mode and Share card

**Screen:** Tap **Ugly Sweater**. The tacky knit background, marquee, blinkier lights, snow and festive copy appear. Scroll a little to show it stays readable. Tap **Share card** to show the generated PNG summary card; close it. Tap **Ugly Sweater** again to return to the cosy theme (or leave it on for extra style points).

**Narration:**
> "Because it's Hack-mas, there's an Ugly Sweater Mode: knit stripes, blinking lights, falling snow and extra festive copy — still readable on a phone. And Share card renders a ready-to-post 1200 by 630 image right in the browser, with the latest Nice List item and live stats."

### 1:40–2:10 — Run Tinsel now and review

**Screen:** Tap **Run Tinsel now** (unlock with the operator key if controls are locked). Wait for the brief (cut the wait in editing). Highlight the **Today's brief** headline/summary and the OpenRouter or built-in planner chip. Then scroll to **Elf Post — Actions waiting for your okay**.

**Narration:**
> "I press Run Tinsel now. Tinsel reads the filtered open items through the GitHub connector, sends a compact snapshot to OpenRouter through the second connector, and gets back a strict JSON plan. Every item and action is validated on the server — only allowlisted repos, at most four safe actions: labels, comments or a new issue."

### 2:10–2:30 — Approve a real action, or show delivered proof

**Screen:** If there are pending actions, keep them ticked and tap **Approve & send selected**; show the toast **Sent N action(s) to GitHub**. Then scroll to the done action / links and **Recent runs** (show the OpenRouter run and the scheduled morning runs) and **What Tinsel remembers**.

**Narration:**
> "I approve, and it calls the GitHub connector — no closing, merging, deleting or pushing. The action flips to done with a link, the run is remembered in SQLite, and the morning automation shows up in the same history."

### 2:30–2:50 — Ask Tinsel command console

**Screen:** Scroll to **Ask Tinsel**. Point at the completed request card showing the prompt, reply, labels `enhancement` + `planned` and supportive comment on issue #6, or type a new short request and tap **Plan it**; show the pending preview with **Approve & run** / **Dismiss**.

**Narration:**
> "Ask Tinsel goes further: I give it a task in plain English, OpenRouter plans the exact GitHub actions, and nothing is sent until I press Approve and run. Dismiss cancels cleanly, and the result stays in memory."

### 2:50–3:00 — Close

**Screen:** Scroll to the footer with **Built for Fly.io Hack-mas 2026** and the source link.

**Narration:**
> "Tinsel: a persistent personal agent on Fly.io Sprites, two Sprites connectors, a daily automation, zero provider keys in the Sprite, and zero-dependency Python. Built for Fly.io Hack-mas 2026 — thanks, @flydotio!"

## Recording tips

- Record in landscape on a phone/tablet or desktop; the layout is responsive in both themes.
- Do not show the operator key, Fly.io tokens, email address, or private repo issue titles.
- If GitHub actions fail on camera, the failed pill and error message in Elf Post are still a valid demonstration of safe error handling.
- Upload the video with the post from `docs/X_POST.md`, tagging **@flydotio**.

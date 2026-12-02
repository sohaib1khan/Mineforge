# User guide

## First run

1. Start MineForge (`./deploy/mf up`) and open the web UI.
2. If no admin exists yet, you land on **First-time setup** — create the admin username (letters, numbers, `.` `_` `-`) and password (12+ characters). No setup code required.
3. Sign in with that admin account.

## Account

- Change your own password under **Account**.
- Toggle dark/light theme (stored in the browser) from Account or the shell controls.
- On phones, use the bottom nav; on desktop, use the sidebar (theme and sign out stay pinned at the bottom).

## Metrics

- Open **Metrics** for summary peaks, players-online, CPU, memory, network rates, joins-per-day, playtime leaderboard, and disk usage (including last played per world).
- The dashboard also shows the latest CPU/memory sample and weekly playtime.

## Network & Help

- Admins: **Server → Network** to detect public IP, update `server-udp-ports`, and restart.
- Forward **TCP 19132** and **UDP 19140–19155** to the host; keep game DNS DNS-only.
- **Help** has built-in guides (connecting, ports, DNS, versions, carriers, add-ons, console).

## Install as an app (PWA)

- On a supported browser (HTTPS or localhost), use **Install** / **Add to Home Screen**.
- Offline, the app shell still loads; server actions need the MineForge backend reachable.

## Users (admin)

- Create player or admin accounts.
- Reset passwords (user must change password on next login when created/reset).
- Deactivate or delete accounts.

## Worlds (switch here)

- Open **Worlds** in the nav (sidebar or phone bottom bar). Each world shows last played, size, mode, and seed when known.
- Long lists (add-ons, backups, metrics tables) scroll inside the page so the sidebar stays usable.
- The active world is labeled **Active**. On any other world, tap **Switch**.
- MineForge warns in-game, backs up the current world, stops Bedrock, changes `level-name`, starts, and health-checks.
- If the new world fails to come up, it rolls back automatically.
- While other players are online, either everyone approves (2 minutes) or an admin **Force switch**.
- Admins can create, import `.mcworld`, export, rename, clone, **Save snapshot**, **Restore snapshot**, **reset**, and delete (not the active world for delete).
- **Snapshot** is a safe point of that world. It is kept until you delete it (retention does not remove it). Restore puts that snapshot back after a safety backup.
- **Reset** restores the original upload. It also takes a safety backup first. If restore fails, Bedrock is started again.
- **Reset** restores the **original upload baseline** (taken on import), not an empty landscape. Current files are safety-backed-up first; name/folder/add-on profile stay. If no original exists yet, MineForge promotes the oldest backup for that world.
- If you run Bedrock via itzg separately: do **not** set `LEVEL_NAME` (or `GAMEMODE` / `DIFFICULTY`) in that container’s env — itzg will overwrite `server.properties` on every start and undo switches.

### Add a world without losing the others

Creating or importing only **adds** a folder. Existing worlds stay put until you delete one.

1. **Create (empty):** admin → **Worlds** → type a name under **New world** → **Create**. It appears in the list, inactive.
2. **Import:** admin → **Worlds** → **Import .mcworld** (or a zip of a Bedrock world). Same result: new row beside the others.
3. **Play it:** tap **Switch** on that world and follow Review → Players → Confirm. Watch the progress drawer (backup → stop → set world → start → healthy).
4. **Optional:** Clone an existing world if you want a copy to experiment on.

**Not the same as add-ons:** MCPEDL “mods” / ModPE pages are usually `.mcaddon` / `.mcpack` → use **Add-ons**, not Worlds. Only `.mcworld` (or a world folder zip) belongs under Worlds.

## Stream (OBS live)

- Open **Stream** to watch when the admin is live (logged-in users only).
- Admin panel: enable/disable, edit title/description, **Show OBS setup**, **Regenerate key** (OBS values shown once — use Copy).
- OBS → Settings → Stream:
  - Service: **Custom** (not Twitch / YouTube)
  - Server: `rtmp://<host>:1935/live` (must be `rtmp://`, not `https://`)
  - Stream Key: `stream?user=publish&pass=…` (from MineForge after regenerate — must start with `stream?`)
- For remote OBS (different network): forward **TCP 1935** to the MineForge host; set `MINEFORGE_STREAM_RTMP_HOST` and `MINEFORGE_INTERNAL_STREAM_SECRET` in `deploy/.env`.
- **Cloudflare:** HTTPS for the web UI can stay orange-cloud, but RTMP cannot. Add a **DNS-only (grey cloud)** record (e.g. `rtmp.yourdomain` → server public IP), set `MINEFORGE_STREAM_RTMP_HOST=rtmp.yourdomain`, and point OBS at `rtmp://rtmp.yourdomain:1935/live`.
- Recommended: 1280×720 or 1920×1080, 30 fps, CBR 2500–4500 kbps, keyframe interval **1 s**, AAC audio. Capture the **game window** only. Expect roughly **2–5 s** viewer delay (HLS), not true zero-latency.
- Viewers use MineForge HLS proxy; MediaMTX HLS/API ports stay internal. RTMP publish is authenticated with the stream key (RTMP itself is not encrypted).

## Dashboard metrics (world insight + logins)

- **Home** and **Metrics** show a deep read-only scan of the **active** world: `level.dat` (seed, spawn, experiments), enabled packs, and pack content counts (items, entities, blocks, structures, recipes, weapon-like item files, categories such as weapons/builds/furniture/vehicles).
- Packs are classified from names/paths; this is not Mojang Marketplace metadata and does not decode LevelDB inventories.
- **Panel login activity** (recent logins, logins-per-day, user roster) comes from MineForge audit logs. IP addresses and the full user roster are admin-only.

## Backups

- Any signed-in user can tap **Backup now** for the active world.
- Live backups work while players are online.
- Admins can **Restore**, **Save to device**, or **Delete** backups (world and add-on library archives download to your browser).
- Restore takes a safety backup first and rolls back automatically if startup fails.
- Watch live progress in the operation drawer.
- While a job is queued or running, a **Job queue** sits at the top of every page. Admins can **Stop** a stuck switch, backup, reset, or add-on job there. That marks it failed and unlocks the queue. If Bedrock stays stopped afterward, start it from **Server**.

## Lobby TV (login page)

- The **login page** is a public lobby: brand, info, and a shared **Lobby monitor / TV**. The sign-in form stays hidden behind **Members** (key control, top-right) or `#enter`, so random visitors are less likely to spam lockouts.
- Admins open **Lobby TV** in the sidebar (or `/login`) to build a short **playlist**: add multiple **YouTube** links and/or **upload** MP4/WebM/OGG clips (up to 256&nbsp;MB each, max 20 items). Reorder or remove items from the list. Uploads stay on the MineForge host under app-data, not in git.
- Admins pick what happens when a clip ends: **Rotate to next**, **Replay current**, or **Manual only**. An optional **welcome splash** can greet visitors before the playlist starts. Viewers can still use **Prev / Next** on the TV bezel. Playback autoplays muted so browsers allow it; viewers can unmute on the player controls.

## Server & console (admin)

- Start/stop/restart the Bedrock container, edit safe `server.properties` keys, manage allowlist/ops.
- **Allowlist Remove** writes `allowlist.json` and tells the running Bedrock to reload it. A file-only edit is overwritten from Bedrock's memory, so the name comes back. Do not set `ALLOW_LIST_USERS` on the Bedrock container — that rebuilds the allowlist from the env list every time the container is created.
- **Gamemode / difficulty:** saving these also updates the active world's `level.dat` (Bedrock restarts briefly). Turn on **force-gamemode** so existing players pick up the new mode when they rejoin — `server.properties` alone does not override a creative import.
- **World options** (Server page): respawn radius, the experiment toggles from the Bedrock world screen (including Beta APIs and Drop 4 of 2026), Activate cheats, and Education edition. These live in the active world's `level.dat`. Saving restarts Bedrock. Turning an experiment on disables achievements for that world. Activate cheats also sets `allow-cheats`.
- **Server** and **Home** show a live Bedrock container panel (Docker status/health, uptime, CPU/RAM/network, ports, mounts, safe env keys, and live `server.properties` highlights). Polls every few seconds.
- Warnings surface problems like OOM kills, unhealthy healthchecks, or a set `LEVEL_NAME` env that can undo world switches.
- Live console send + stream.

## Add-ons (admin manage; everyone can view)

- Upload `.mcaddon` / `.mcpack` into the library.
- Admins can **Delete** a pack to remove it from the library and from Bedrock `/data` pack folders (so it does not reappear on refresh). Worlds that listed it drop that pack UUID from their pack JSON.
- Admins can **Backup library** / **Restore** under Add-ons to snapshot every pack plus per-world assignments.
- Flags warn about missing BP/RP halves, Marketplace/encrypted packs, and Beta APIs.
- Per-world tab: enable packs, **Save profile** (writes `world_*_packs.json` so refresh cannot revive unchecked packs), then **Apply** or **Test** (Apply also saves the current checkboxes first, syncs packs into `/data`, and restarts Bedrock).
- Compatibility panel (heuristic): encrypted/Marketplace, missing pair, Beta APIs, missing dependency UUIDs, and pack `min_engine_version` vs the Bedrock container `VERSION`.
- Test mode auto-reverts after the configured minutes unless you tap **Keep test**.
- World-embedded packs from imports are always kept when applying profiles.

# Phase 0 audit: Content Garden redesign

Status: **draft for your approval. Nothing has been refactored.** Only `docs/redesign/` was added (brief and two references copied in, this file).
Date: 2026-12-12. Verification: two subagents read the frontend and backend; I then re-checked the claims the recommendations depend on myself (`publishAt` is inside `approval_hash`, `originals.py:250-252`; `api_approve` / `run_due` null-`publish_at` behaviour; `PUT /api/destinations` replaces the record and an unknown id raises `IndexError` → 500, `library.py:650-657`; live destination rows, slots and strategies via a read-only query; the env gates in section 9). Method: full read of `frontend/app|components|lib` and `backend/*.py`, read-only queries on the live `data/openclip.db`, read of the Claude scheduled tasks list. No tokens or secrets were read or printed. References: `file:line`.

Vocabulary in code today: **petal = clip** (cut from a source video), **flower = original** (finished video delivered by Creative Studio), **destination = upload channel = account** (one row per platform account).

---

## 0. Read this first: where the brief and the code disagree

These change the plan. Rule 7 of the brief says to stop and ask, so each is a decision for you in section 9.

1. **"Garden" is not an empty page; it is the only petal-approval UI.** Nav "Garden" is `/library` (`Navbar.tsx:8`). It is the clip grid with approve / needs-edit / reject and per-clip publication status. There is no "Ask me" or Q&A anywhere in the app. 13 petals are approved today and 2 (Chilled Clips) are already uploaded to YouTube and release **today at 13:00 and 18:00** regardless of UI changes. Removing Garden removes the only way to manage petals.
2. **Nav labels and routes are swapped.** "Flowers" = `/originals`, "Garden" = `/library`, "Library" = `/style-library`. "Flowers" is the real Content/Approval source (Creative Studio deliveries) and is **not** clipping.
3. **There is no "brand" entity.** 4 brands map onto 7 `destinations` rows (YouTube + Instagram each; Chilled Clips is YouTube only). The only existing grouping is name-prefix matching in `research.api_channels` (`research.py:90-110`). The IG accounts are named `okapigamer` / `theawarenone` / `goldengeekofficial`, so name equality fails.
4. **Two parallel pipelines with different state machines.** Petals (`clips` + `publications`: slots, upload private, release at slot) and originals (`original_assets` + `original_publications`: human approval hash, **no slots**). The brief's Home / Approval / Calendar mostly describe originals. The slot logic exists only for petals.
5. **Approving an original with no `publish_at` publishes it at once.** `api_approve` (`originals.py:554-571`) sets `approved`, then `run_due` (`originals.py:744-753`) picks up rows where `publish_at IS NULL`. All 4 originals waiting at the last check (2026-12-12 ~00:50) have `publish_at = NULL`. A naive "Approve" button on the new Approval screen would **publish immediately**, contradicting "uploads are private until their slot". "Approve assigns the next open slot" needs new backend (section 6).
6. **Slots are not a fixed 12:00 / 18:00.** Okapi Gamer YouTube = `12:00,18:00,21:00`. Chilled Clips YouTube = `13:00,18:00,21:00` (no 12:00). The other five have two. Total 16 slots/day, not 14.
7. **No Ideas, Drafts, undo-approve, send-back-to-drafts or per-account target toggles exist in the backend.** Drafts live in Creative Studio (outside this repo); ideas are research JSON files. Details in section 6.
8. **"Nightly drafting" is not what `/api/production/*` controls.** The backend flag `production_enabled` (currently 0) only switches off retired clip discovery. Real drafting is done by Claude scheduled tasks outside the backend (`okapi-daily-producer` enabled, daily 10:30; `gg-daily-producer` **disabled**). The backend can neither see nor toggle them. The Automations switch, sidebar mini card and the "turn on nightly drafting" checklist item cannot be honestly wired to the existing API.
9. **No per-post analytics are shown anywhere in the UI**, but real data exists server-side (section 7). Only originals are exposed over HTTP.

---

## 1. Stack and shell today

- Frontend: Next 16.1.6 app router, React 19, Tailwind 3.4, `lucide-react`. All pages `"use client"`. No chart lib, UI kit, state lib or tests. Backend: FastAPI + aiosqlite, one process.
- Run model: launchd `com.openclip.backend` (uvicorn `:8000`, KeepAlive) + frontend (`launchd/install.sh`). Frontend on `:3300`. All background loops are asyncio tasks in the backend process (`api.on_startup`, `api.py:186-198`).
- **Auth/CORS constraints for the redesign dev server:** every route passes `GuardMiddleware` with a default-deny `POLICY` table (`security.py:195-296`): **a new route needs a POLICY row or it returns 403**. UI uses an HttpOnly cookie plus `X-OpenClip-CSRF: 1` and an allowed `Origin`. CORS only allows `http://localhost|127.0.0.1:3300` (+`:5001` when `OPENCLIP_DEV=1`, `security.py:48`).
- **Shell:** top sticky navbar (not a sidebar). 8 links: Dashboard, Garden, Flowers, Channels, Research, Library, Production, Projects. Search box (drives Garden only), gear to `/settings`. No brand switcher, Create button, help, notifications, theme toggle, or global shortcuts.
- **Theme:** dark only (`<html className="dark">`, hard-coded `bg-black`). No light styles, no `dark:` variants, no localStorage anywhere. Font Space Grotesk via CSS `@import` (`globals.css:1`), not Inter.
- **Tokens:** effectively none. 3 in `tailwind.config.ts` (`primary #2e1ded`, `accent-purple`, `bg-dark`), 5 CSS vars in `globals.css:7-13` (mostly unused). Components use ad-hoc Tailwind literals (`white/[0.04]`, `slate-*`, `emerald`, `rose`). Radii mixed.
- **Reusable today:** `Tabs` (roving tabindex), `Toggle` (role=switch), `Badge`/`PlatformBadge`, `EmptyState`, `Skeleton`/`Loading`, `FeedbackProvider` (toast with Undo, confirm dialog), `useFocusTrap`, `useUrlState`, `MediaPreview`, `useReelPreview`, `ErrorBanner`, `req()`/`apiFetch` plumbing.
- **Missing for the brief:** sidebar, DataTable, dialog/drawer/menu/tooltip primitives (each modal hand-rolls `fixed inset-0`), command palette, charts, week grid, theme provider, ring/meter, segmented control.
- Existing keyboard shortcuts (complete): ClipDrawer Esc/←/→, MediaPreview ←/→/Esc, mobile menu Esc, tab arrows. No `C`, `J/K`, `A`, `⌘K`, `?`.

---

## 2. Frontend route map and disposition

| Route (nav label) | File (lines) | What it does | Backend calls | Brief disposition |
|---|---|---|---|---|
| `/` (Dashboard) | `app/page.tsx` (135) | Production strip, 8 clip stat tiles, source-channel table. Polls 15 s | `GET /api/dashboard` | **Replace with Home.** All clip-based; reuse `Stat` and readiness idea only |
| `/library` (Garden) | `app/library/page.tsx` (313) + `components/library/ClipDrawer.tsx` (446) | Petal grid, filters, bulk approve/reject with Undo, drawer edits copy and per-destination publication | `/api/library/clips*`, `/api/channels`, `/api/destinations` | **Decision D1.** Entirely clipping UI, but only petal approval path |
| `/originals` (Flowers) | `app/originals/page.tsx` (355) | Creative Studio deliveries: preview, edit copy, approve/reject, music, thumb | `/api/originals*`, `/api/instagram/*/audio*` | **Core of Content + Approval.** Reuse logic; regroup by `content_id` |
| `/channels` (Channels) | `app/channels/page.tsx` (593) | Tab `source` (clip sources, rights, routes) and tab `upload` (accounts) | `/api/channels*`, `/api/destinations*`, `/api/routes`, `/api/strategies`, `/api/publisher/status`, IG token, logo | `upload` tab becomes **Channels** + Automations. `source` tab removed from UI (see D3: holds rights evidence) |
| `/research` (Research) | `app/research/page.tsx` (270) | Launches, hooks/memes, YouTube niche per channel | `/api/research*`, `/api/trends*` | **Library → Research.** Drop "Cut petals" button |
| `/style-library` (Library) | `app/style-library/page.tsx` (512) | Reel styles, Post styles, Creative Studio templates, Music | `/api/style-library/*`, `/api/instagram/audio/library` | **Library.** Only page with a detail view (reel styles). Tab not in URL |
| `/production` (Production) | `app/production/page.tsx` (208) | Nightly clip schedule card, run now, jobs table. Polls 5 s | `/api/production/*` | **Automations** (see D4). Jobs table retired |
| `/projects` (Projects) | `app/projects/page.tsx` (213) | Paste-YouTube-link project list | `/api/projects*` | **Remove from UI.** Has unfinished `sortProjects` stub (`:47-50`) |
| `/create` (none) | `app/create/page.tsx` (222) | New clip project, live progress over WebSocket | `/api/projects`, `/api/settings`, `WS /ws/progress/{id}` | **Remove from UI** |
| `/project/[id]` (none) | `app/project/[id]/page.tsx` (190) | One project: player, petals, progress | `/api/projects/{id}`, WS | **Remove from UI** |
| `/settings` (gear) | `app/settings/page.tsx` (176) | LLM provider/key/model, Whisper, default caption style | `/api/settings`, `/api/caption-styles` | Not designed. All clipping defaults; only AI-provider block may survive |
| `/trends` | `app/trends/page.tsx` (6) | `redirect("/research")` | none | Keep redirect. Only existing redirect; `next.config.ts` has none |

WebSocket (`lib/websocket.ts`, 109 lines) is used only by `/create` and `/project/[id]`. localStorage/sessionStorage: none.
Polling: Dashboard 15 s, Production 5 s, Projects 10 s (conditional), ClipDrawer 3 s (conditional); everything else loads once.

**Dead code already in the frontend (mention, not deleting):** `app/page.module.css`, `components/ProgressBar.tsx`, `VideoPlayer.tsx`, `create/{ClipGrid,ProgressBar,SettingsWarning,UrlInput}.tsx`, `dashboard/ProjectCard.tsx`, `project/{ClipCard,VideoEmbed}.tsx`, `settings/CaptionStyleCard.tsx`, `lib/utils.ts#cn`, unused `public/` leftovers (hero video, vercel/next svgs).

---

## 3. Old → new mapping (corrected)

| Brief row | Audit finding | Proposed |
|---|---|---|
| Dashboard → Home | agree | Home, built from originals + petals + destinations + research. See section 8 |
| Flowers → Content + Approval | **Flowers = `/originals`**; one card per (asset × destination) | Content table groups by `content_id`; destinations shown as platform icons |
| Projects → Removed | agree | UI removed; routes redirect |
| Production → Automations | `/api/production/*` is retired clip discovery | **D4** |
| Channels/Source → Removed | holds rights/campaign evidence that gates petals **and** originals | **D3** |
| Channels/Upload → Channels + Automations | agree; this tab is nearly reusable as-is | Account cards |
| Research → Library → Research | agree | Move; drop "Cut petals" |
| Library → Library | agree | Add the missing detail views |
| **Garden → "Ask me"** | **wrong:** Garden = petal library | **D1** |

---

## 4. Backend surface

### 4.1 Data model (live counts, `data/openclip.db`)

| Table | Rows | Notes |
|---|---|---|
| destinations | 7 | `slots` (comma `HH:MM`), `timezone`, `strategy`, `platform`, `allow_original`, `monetised`, `yt_channel_*`, `ig_*`, `trend_keywords`. **No brand, enabled, or token column** (tokens live in `secrets/`) |
| original_assets | 31 | `content_id` UNIQUE, `manifest` JSON (rights, copy, hook, `hookFormula`), `format` reel/post/story/carousel. Status never moves past `ready_for_approval` |
| original_publications | 34 | `status`, `publish_at` (UTC `Z`, nullable), `approval_hash`, `privacy`, audio, `trial`. UNIQUE(asset, destination) |
| clips (petals) | 42 | `review_status` generated / ready / needs_edit / rejected |
| publications (petal × dest) | 42 | `status` not_uploaded / scheduled / uploaded / published / failed; `scheduled_at` is **local-naive** |
| channels (clip sources) | 4 | `usage_rights` (none / permission / licensed / own / campaign / cc_by) + evidence |
| routes | 4 | source → destination |
| projects / runs / candidates | 78 / 15 / 151 | clipping jobs and nightly run history |
| video_stats | 36 | views, likes, comments, shares, saves, avg_view_pct, skip_rate, retention JSON |
| ig_audio | 111 | Instagram music saved per destination |
| settings | 8 | key/value |

`dev/openclip.db` is a stale Nov-20 snapshot (no originals, no `slots`/`strategy`). **Not a usable fixture for the redesign.** I will need a seeded copy of the live DB (Phase 3).

### 4.2 State machines

**Originals** (`original_publications.status`, `originals.py` header):
```
awaiting_approval --approve (originals.py:554)--> approved
approved --run_due (744), when publish_at is NULL or due--> uploading --> published
uploading --> failed_retryable | failed_terminal
awaiting_approval|approved --reject (575)--> rejected        (terminal)
awaiting_approval|approved|failed_* --PUT /api/originals/{id}, /audio, /thumb--> awaiting_approval   (the only "undo")
```
There is **no `scheduled` status**: scheduled = `approved` with a future `publish_at`. YouTube originals upload **when due**, not early-and-private. IG/Threads post at due time and must be `public`.

**Petals** (`clips.review_status`, `publications.status`): approve (`PATCH review_status=ready`, `library.py:870` → `_apply_review` 947 → `_place` 916 → `next_slot` 80) assigns the next open slot per destination; the uploader sends it private with `publishAt`. Un-approve is supported (`generated|needs_edit|rejected`, frees slots). Rejects auto-purge after 30 days.

### 4.3 Route inventory (about 90 routes)

Full table with request/response shapes and callers is in **Appendix A**. Summary:

| Area | Routes | Tag |
|---|---|---|
| App/auth | `/auth/login`, `/auth/logout`, `/files/*` | infra |
| Clip projects | `/api/projects*`, `/api/caption-styles`, `WS /ws/progress/{id}` | clipping-only |
| Settings | `/api/settings` | Settings (LLM/whisper/caption = clipping) |
| Source channels, routes | `/api/channels*`, `/api/routes`, `/api/strategies` | clipping-only, **but rights gate originals** |
| Destinations | `/api/destinations*` (CRUD, logo, `/originals` toggles) | Channels, Automations, Calendar |
| Petals | `/api/library/clips*`, `/api/dashboard` | petal path (D1) |
| Originals | `/api/originals*`, `/api/v1/{ingest,assets,originals,destinations,stats,petals,music}` | Content, Approval, Analytics |
| Publisher / IG | `/api/publisher/status`, `/api/destinations/{id}/connect|disconnect`, `/api/oauth/callback`, `/api/instagram/*` | Channels, Library → Music |
| Production | `/api/production/*`, `/api/reference*` | retired clip discovery |
| Research / trends | `/api/research*`, `/api/trends*` | Library → Research |
| Style library | `/api/style-library/*` | Library |

The frontend calls **none** of `/api/v1/*`. `backend/mcp_server.py` is stdio, GET-only (list_originals, get_original, list_destinations, publication_status).

### 4.4 Background jobs (all in the one backend process)

| Job | Trigger | Does |
|---|---|---|
| production `_worker` | queue event / 60 s | Drains clip jobs (download, transcribe, LLM, render) |
| production `_scheduler` | every 30 s | Daily `purge_rejected` (always); nightly discovery if `production_enabled` (currently 0) |
| production `_live_watcher` | 15 min, only if nightly on | Records live streams |
| publisher `_loop` → `tick` | 60 s or `wake()` | Petal uploads, schedule sync, confirm published, `instagram.tick`, `trends.daily`, stats refresh every 6 h |
| originals `_loop` → `run_due` | 60 s or `wake()` | Uploads/posts approved originals that are due or have null `publish_at` |
| repair edit pass | on demand | Fixes a petal flagged needs-edit |

**Outside the backend (invisible to it):** Claude scheduled tasks `gg-launch-tracker` daily 07:45, three trending-reels scouts on Fridays (19:30 / 20:30 / 21:30), `okapi-daily-producer` daily 10:30 **enabled**, `gg-daily-producer` daily 09:00 **disabled**. There is no daily producer for The Aware One or Chilled Clips, and no scout for Chilled Clips. Mac must be awake for IG/Threads posting and for originals' uploads at `publish_at`.

**There is no event log table.** Home → Activity would have to be synthesised from `runs` and row timestamps (`original_publications.created_at/approved_at/rejected_at/updated_at`, `ig_audio.last_seen`, etc.).

---

## 5. Live account configuration (answers to brief section 8)

| Account | Platform | Slots (IST) | Mode (`strategy`) | Routed clip sources |
|---|---|---|---|---|
| Golden Geeks | YouTube | 12:00, 18:00 | originals | none |
| goldengeekofficial | Instagram | 12:00, 18:00 | originals | none |
| Okapi Gamer | YouTube | **12:00, 18:00, 21:00** | streamer | Kai Cenat, IShowSpeed |
| okapigamer | Instagram | 12:00, 18:00 | streamer | none |
| The Aware One | YouTube | 12:00, 18:00 | streamer | none |
| theawarenone | Instagram | 12:00, 18:00 | streamer | none |
| Chilled Clips | YouTube | **13:00, 18:00, 21:00** | chilled | CC: cinematic, CC: clutch |

All accounts have `allow_original = 1`, `monetised = 1`, timezone `Asia/Kolkata`.

1. **Garden?** It is the petal-approval page, not empty. See D1.
2. **Chilled Clips mode?** `chilled` ("Chilled Clips, moment-first"): a clipping mode, blur-fit, 10-45 s, min score 7. It is neither `originals` nor `streamer`, so the brief's "Streamer clips" warning does not cover it.
3. **The two toggles?** **"Flowers" = `allow_original`** (Creative Studio may deliver finished originals here; each still needs approval) and **"Monetised" = `monetised`** (refuse originals whose rights say commercial use is not cleared). Both written by `PUT /api/destinations/{id}/originals` (`channels/page.tsx:339-344`, `originals.py:599`). `allow_original = 0` is the only real per-account stop: approve returns 422 and the uploader re-opens approved rows (`originals.py:701`).
4. **Okapi Gamer third time?** **21:00.** (Chilled Clips also has three.)
5. **Per-post analytics available?** Yes, partially. See section 7.
6. **Safe to retire later?** See section 7b.

Also found: the warning "Streamer clips produces nothing" is **true for 4 accounts** (The Aware One YT/IG, okapigamer IG, theawarenone IG have no routes; Okapi Gamer YT does have routes). The column default for new destinations is `streamer`, so any new account will start in the "retired" mode.

---

## 6. Brief concepts with no backend support (all need a decision before Phase 3/4)

Rule 2 says call out backend changes. Each row below is a **backend behaviour change** or a UI-only workaround.

| Brief concept | Today | Option |
|---|---|---|
| **Approve & schedule** (assign next open slot, Undo restores) | Originals: none, approve with null `publish_at` publishes now. Petals: yes | **Backend change:** in `api_approve`, compute slot with `library.next_slot` using `taken` = petals' `scheduled_at` ∪ originals' `publish_at` (converted to destination tz), write `publish_at` **before** `approval_hash` (the hash includes `publishAt`, `originals.py:252`). Petals and originals do not see each other's occupancy today; all 7 destinations have `allow_original = 1`, so collisions are possible |
| **Undo approve** | Only `PUT /api/originals/{id}` with a full body, before upload claim | **Backend change:** small `unapprove` endpoint (re-open + clear `publish_at` set by approve) |
| **Send back to drafts** | No such state. `reject` is terminal | **Decision:** map to reject-with-reason (terminal, simplest) or add a non-terminal `needs_changes` state |
| **"Where it posts" per-account toggle chips** | Publications are created per target at ingest. Only approve or reject per publication | **Decision:** skipping an account = reject that publication (terminal, no un-reject) or add a skip/restore flag |
| **Ideas / Drafts pipeline stages** | No concept in backend. Drafts live in Creative Studio, ideas are research items | Show honest "n/a" or count research items for Ideas; Drafts empty state |
| **Nightly drafting switch, next run, "Mac must be awake"** | `/api/production/status` is retired clip discovery | **D4** |
| **Account on/off switch** | No per-destination enabled flag; `allow_original` is the only blocker | Back it with `allow_original` |
| **Account health** ready / needs a fix / unknown | Derivable: YT token file (`/api/publisher/status`), `yt_refresh_expires_at`; IG token validity is **not checked**; `/api/v1/destinations.connected` is wrong for IG | Report IG as "unknown" (honest) |
| **"Uploads are private until their slot"** | True only for YouTube petals. Originals upload when due with the approved privacy (can be public). IG/Threads are public only, posted at slot time | Adjust brief copy; or make originals upload private early (backend) |
| **Home Activity / notifications** | No event store | Synthesise from timestamps; honest empties |
| **Calendar** | No endpoint. Must join `/api/library/clips` (heavy: recomputes approval/rights for the whole library) + `/api/originals` + `/api/destinations`. Petals use local-naive `scheduled_at`, originals use UTC `publish_at` | Likely a **new read endpoint** `GET /api/calendar` |
| **Create dialog** (template reel, carousel, from idea) | Backend only lists Creative Studio templates via an MCP subprocess (20 s timeout); nothing starts a draft | Dialog can browse and copy a prompt; actually starting a draft is out of this repo (D5) |
| **Brand switcher scopes every screen** | No brand field; originals list has no filter params | Derive client-side (D2) |

---

## 7. Analytics and dead code

### 7a. Real data (brief rule 4: never invent metrics)

- `video_stats`: 36 rows, refreshed every 6 h and at each restart. All have views; `avg_view_pct` 14, `saves` 8, **retention curve 2** (Golden Geeks only; others lack the `yt-analytics.readonly` scope), `skip_rate` 4 (Instagram only).
- Exposed **only** via `GET /api/v1/stats`, **published originals only**. Petal stats (21 rows) have no route. Frontend never calls it.
- **Not available:** followers, channel-level views, watch time, per-day time series (one latest row per video), top posts over time. So the Analytics empty state in the brief is correct; after connecting, only per-post metrics for originals exist. A real layout is therefore a smaller scope than "views, watch time, followers per account".
- Do not display "views" from Research or Library benchmarks as our metrics: they are other creators' numbers (`views_per_h`, `shares` strings like "50.1K").

### 7b. Dead-looking clipping backend (list only; you decide later)

| Module | Evidence |
|---|---|
| `clipper.py` | Imported by `api.py:59`, no call anywhere |
| `tracker.py`, `layout_detector.py`, `speaker_detector.py` | No importers, no tests |
| `database.save_clip / get_clip / create_project` | No callers. `_get_connection` is used by everything: keep |
| `reframer.py` | Legacy fallback (`api.py:477`); `render.py` imports it |
| Clip pipeline: `downloader`, `transcriber`, `llm`, `copywriter`, `shorts`, `effects`, `assetlib`, `render`, `qa`, `frames_review`, `engagement`, `repair` | Reachable only via `/api/projects` and nightly production. `captioner` and `ffbin` are **still used** by the publisher (#Ad burn-in) and Instagram |
| `/api/projects*`, `/ws/progress`, `/api/caption-styles`, production discovery, `/api/reference*`, `/api/trends/queue` | Clipping-only but reachable |
| `test_gemini.py`, `test_genai.py`, `test_llm.py`, `test_quota.py` | Manual probes needing live keys |

**Not dead, do not touch:** `library.py`, `publisher.py` (also owns shared OAuth/backoff for originals), `instagram.py`, `originals.py`, `ingest.py`, `security.py`, `settings.py`, `learning.py`, `strategies.py`, `trends.py`, `research.py`, `style_library.py`, `mcp_server.py`, and the petal path as **supply to originals** (`/api/v1/petals*`, rights re-checked at approve and upload, `originals.py:183-192,562,668,701`).

---

## 8. Screen-by-screen feasibility (what each tile can honestly show)

Home tiles (brief section 5), classified:

| Tile | Source today | Verdict |
|---|---|---|
| Ready for approval (hero) | `/api/originals` where `awaiting_approval`, grouped by `asset_id`/`content_id` + petals `generated` | **Client-only.** Group by `content_id` (not title: re-exports repeat titles). Now 4 publications (2 okapigamer IG, plus one Golden Geeks asset that fans out to YouTube + IG with the same timestamp, so 3 posts), 0 petals. The live count moves as the producers deliver |
| Published + bar by brand | originals `published` (15) + petal publications `published` (11) by destination | Needs brand map (D2) |
| Approval rate | originals approved 15 / rejected 17 = 47%; petals 13 / 29 | **Scope decision:** I recommend originals only and labelling it. `approved_at` clears on re-open; petal rejects purge after 30 days, so the petal denominator shrinks |
| Slots filled this week | `destinations.slots` × tz + petals `scheduled_at` + originals approved `publish_at` | Client calc once slot semantics for originals are decided (section 6). Use real per-account slot counts (16/day) |
| Automations health | `/api/destinations` + `/api/publisher/status` + `/api/routes` | Partial; IG token validity "unknown" |
| Content pipeline | see below | Ideas/Drafts absent |
| Suggested next | derived | Feasible from real counts (broken accounts, waiting posts vs open slots); hook-ratio needs `video_stats` per format (thin: 36 rows) |
| Activity | no event log | Synthesised from `runs` + timestamps; sparse. Optional new table later |
| Setup checklist | partial | "Connect analytics" real; "turn on nightly drafting" see D4 |
| Hook formats by shares | `/api/research/{slug}` hooks (`formula`, `shares` as display strings) | OK; parse strings client-side. Chilled Clips has no research library |
| Launch radar | `/api/research/{slug}` launches | Only `golden-geek` has launches, all stage `lead` (nothing "verified") |

Pipeline counts, with traps:
- Needs approval = `awaiting_approval` (+ petals `generated`).
- Scheduled = originals `approved` with future `publish_at`, petals `scheduled` without a video.
- **Uploaded · private** = petals `status='scheduled' AND platform_video_id != ''` (2 now). **Do not** use `status='uploaded'`: those 13 rows are hand-recorded or revoked rows that will never release.
- Published = 15 originals + 11 petals. Failed / needs_edit / rejected have no tile ("Needs a fix" exists as a status pill in the brief).

Content / Approval / Calendar / Automations / Library / Channels: see the mapping in sections 2 and 6. Analytics and Settings: empty state and proposals per the brief.

---

## 9. Decisions I need from you before Phase 1 (nothing is blocked until Phase 3)

| # | Question | My recommendation |
|---|---|---|
| **D1** | Garden / petals. The brief says "no clipping", but approved petals are in flight (2 release today) and Garden is the only petal UI. | Hide Garden and Projects from the nav but **keep `/library` reachable by URL** until the last petal publishes; add a line in the Content table for any petal rows. Revisit after Phase 6. Reject "Ask me" |
| **D2** | Brand mapping (no brand entity). | Add a small static mapping in the frontend config (4 brands → destination ids, with fixed order and colour). Zero backend change now; a `brand` column on `destinations` later |
| **D3** | "Source channels removed" also removes the only UI for `usage_rights` / campaign evidence that gates both petals **and** originals. | Keep a small "Rights" panel (read + edit) under Channels or Settings until you decide otherwise |
| **D4** | Nightly drafting: backend `production_*` is retired clip discovery; real drafting is external scheduled tasks. | Show the card **read-only** ("Drafting runs from Claude scheduled tasks") with a status I can read, or hide the switch until it can be real. Do not wire the switch to `/api/production/config` |
| **D5** | Create dialog cannot start a draft from this repo. | Build Create as a template picker that opens/launches the Creative Studio flow you already use; confirm what "Create" should do |
| **D6** | **Backend changes the brief implies** (approve assigns slot + Undo, send-back, per-account skip, calendar read endpoint, brand map). | Approve in principle now, as a Phase 3/4 backend sub-task, each called out and covered by a test in `backend/test_*.py` (script-style, run with `.venv/bin/python`). Specifically: `next_slot`-based approve + `unapprove` for originals; `GET /api/calendar`. **Two sub-choices are yours (see D6 note below):** what "send back" and "skip an account" map to |
| **D7** | Approval-rate scope. | Originals only, labelled |
| **D8** | Dev data and dev safety. `dev/openclip.db` is stale, and a naive dev backend could publish to real accounts. | Run the redesign against a **copy** of the live DB with the publishing loops off and an empty secrets dir. Exact configuration in "Dev safety" below. Confirm I may do that, or give me another fixture |

**D6 note: terminal vs non-terminal.** `reject` is terminal (no un-reject), and `approved_at` stays set on rejected rows. If "send back to drafts" and "skip this account" both map to reject, then (a) a de-selected "Where it posts" chip cannot be turned back on, (b) Undo cannot restore a skipped account, and (c) a skipped account counts as "pruned" in the approval rate. The alternative is a new non-terminal state (for example `skipped` / `needs_changes`) that is excluded from the rate and can be restored: one new `status` value, one transition in `originals.py`, and a test. Pick one.

### Dev safety (blocks Phase 3, applies to D8)

Verified in code: the two publishing loops are gated by `OPENCLIP_PUBLISHER` (`publisher.py:566`, `originals.py:772`; the Instagram tick and `trends.daily` run inside the publisher tick), the clip scheduler by `OPENCLIP_SCHEDULER` (`production.py:457`), the DB path by `DB_PATH` (`database.py:28`) and the tokens by `OPENCLIP_SECRETS_DIR` (`security.py:44`, `publisher.py:48`). The default for all of them is the **live** DB, **live** tokens and loops **on**.

A dev backend must therefore be started like this (I will put it in a `dev-redesign.sh`, not run it until you confirm):
```
cp data/openclip.db /tmp/cg-redesign/openclip.db      # copy taken with the live backend stopped or via sqlite .backup (WAL)
DB_PATH=/tmp/cg-redesign/openclip.db
OPENCLIP_SECRETS_DIR=/tmp/cg-redesign/secrets          # empty: no YouTube/IG tokens, so nothing can be posted
OPENCLIP_PUBLISHER=0  OPENCLIP_SCHEDULER=0  OPENCLIP_DEV=1
uvicorn api:app --port 8001                            # frontend dev on :5001; live app stays on :8000/:3300
```
Consequences: approve/undo/slot logic can be tested against real-shaped rows but nothing uploads, and "Mac must be awake", connection status and token health will read as disconnected in dev. The `library/` media folder is shared read-only in practice (the dev backend only reads it). The frontend needs a `NEXT_PUBLIC_API_URL` pointing at `:8001` and a login via `oc_token.py` against the dev secrets dir. Add a test that the dev script refuses to start if `OPENCLIP_PUBLISHER` is not `0`.

---

## 9b. Conflicts inside the design references (blocks Phase 1 tokens)

I compared `design-system.reference.html` (v5 board), `studio-v6.reference.html` (the prototype the brief calls the source of every token) and the brief. **The colour tokens agree exactly:** the 24 `--*` custom properties in the prototype's dark and light blocks (the brief's list, `--bg … --hi`, is complete) carry the same hex values as the board's 16 swatches and the colours inline in its components (`panel2`, `line2`, `accent-soft`, `accent-text`, `on-accent`). Not re-verified by me: the scheduled-task states in section 4.4 (enabled/disabled, times), which came from the backend subagent's read of the scheduled-tasks list. The disagreements are small, but rule 7 says ask:

| Item | Brief | Design-system board (v5) | Studio v6 prototype | Proposed |
|---|---|---|---|---|
| Card radius | 16 | 14 ("14 · cards") | `.card` is **16** (`border-radius:16px`) | **16** (brief and prototype agree; the board is stale) |
| Card stagger | 80 ms | 50 ms | 80 ms steps for the first 5 children, then ~60 ms (`.stg>*:nth-child(n)`: .08 .16 .24 .32 .40 .46 .52 .58 .64 .70 s) | 80 ms for the first five, then 60 ms, as in the prototype |
| Page change | ≈320 ms | 380 ms skeleton, 320 ms in | `pageIn` .32 s and .42 s both used | 320 ms |
| Status pills | 7 incl. "Uploaded · private" | **6**: no "Uploaded" | 7 (Uploaded · private present) | 7. Add "Uploaded · private" to the board |
| Version label | Studio v6 + DS v5 | header says "v5" | n/a | Treat the board as v5 tokens only |

If you prefer the board's numbers for any row, say so; otherwise I use the proposed column. (Radii otherwise: the prototype also uses 8/9/10/11/12 px in places; I will normalise those to the brief's scale 8 / 10 / 16 and note any that don't fit.)

## 10. What I would change per phase (for planning, not yet approved)

- **Phase 1** (design system): tokens on `data-theme`, Inter via `next/font`, light/dark/auto with `localStorage`, icon set (Lucide, already a dependency), components listed in the brief, `/design-system` sandbox page. Re-skin existing `components/ui` rather than keep two systems. No backend.
- **Phase 2** (shell): sidebar + rail, brand switcher (D2), header, ⌘K, notifications (synthesised), help drawer, redirects (`/projects`, `/create`, `/project/[id]`, `/production` → new homes; `/originals` → `/content`; `/style-library` → `/library`; `/research` → `/library?tab=research`). All routes reachable.
- **Phase 3**: Home, Content, Approval. Includes backend sub-task from D6 (slot-on-approve, unapprove) and POLICY rows for any new route.
- **Phase 4**: Calendar (new read endpoint) + Automations (D4).
- **Phase 5**: Library details, Channels, Analytics empty state, Settings (proposal first).
- **Phase 6**: states, motion, a11y, responsive, `QA.md` regression list of every old workflow (petal approve, original approve/reject/edit/music, OAuth connect, IG token paste, slots/timezone edit, research refresh).

Known a11y debts to fix while rebuilding (from the audit): no skip link, `Tabs` lacks `aria-controls`, channels header row is `aria-hidden` with `title`-only column labels, `Connect` is an `<a aria-disabled>`, music search input unlabelled, 11 px `slate-500/600` on black likely under 4.5:1, icon buttons about 28 px, zoomable `<img onClick>` with no keyboard path.

---

## Appendix A: backend routes

Auth abbreviations: **ui** = UI cookie only; **UM** = ui + mcp; **UC** = ui + creative-studio; **UMC** = all; pub = public. Screen tags: H Home, Ct Content, Ap Approval, Cal Calendar, Au Automations, Lib Library, Chn Channels, Set Settings, X clipping-only, O other.

**api.py:** `GET /auth/login` pub O · `POST /auth/logout` ui O · `POST|GET /api/projects`, `GET|DELETE /api/projects/{id}` X · `GET /api/caption-styles` UM X · `GET|POST /api/settings` ui Set · `WS /ws/progress/{id}` ui X · `GET /files/*` ui X.

**library.py:** `GET|POST /api/channels`, `PUT /api/channels/{id}`, `PUT .../rights`, `PUT .../routes` X (rights gate petals + originals) · `GET /api/strategies`, `GET /api/routes` UM Au · `GET|POST /api/destinations`, `PUT|DELETE /api/destinations/{id}` Chn/Au/Cal/H (**PUT replaces the whole record: omitted fields reset to defaults; unknown id returns 500**) · `GET|PUT /api/destinations/{id}/logo`, `POST .../logo/fetch` Chn · `GET /api/library/clips` (filters in Python over the whole library), `GET|PATCH /api/library/clips/{id}`, `POST .../bulk-status`, `.../needs-edit`, `PUT .../publications/{dest}`, `.../reveal`, `GET .../video|thumb` Ap/Ct (petals) · `GET /api/dashboard` UM H (petals only, no brand).

**originals.py / ingest.py:** `POST /api/v1/ingest` UC · `GET /api/v1/assets/{contentId}` UMC · `GET /api/originals` ui H/Ct/Ap/Cal (richest read, no pagination, 34 rows) · `GET /api/v1/originals|destinations|stats|petals*` UMC/UC · `PUT /api/originals/{id}` (full body) · `POST .../approve|reject` · `PUT .../audio|thumb` · `GET .../video|thumb` · `PUT /api/destinations/{id}/originals`.

**publisher.py / instagram.py:** `GET /api/publisher/status` Chn · `GET /api/destinations/{id}/connect` (302 to Google) · `GET /api/oauth/callback` pub (state-checked) · `POST .../disconnect` · `POST|DELETE /api/instagram/{id}/token` · `GET /api/instagram/{id}/audio`, `/audio/library` Lib · `GET /api/v1/music` UMC · `POST /api/library/clips/{id}/publications/{dest}/retry` Ct.

**production.py:** `GET|PUT /api/production/config`, `GET .../status|jobs|runs`, `POST .../run`, `POST .../jobs/{id}/retry`, `GET /api/reference`, `POST /api/reference/refresh`.

**trends / research / style_library:** `GET /api/trends`, `PUT .../keywords`, `POST .../refresh` (spends YouTube quota), `POST /api/trends/queue` X, `GET /api/trends/library[/{channel}]` · `GET /api/research[/{channel}]` · `GET /api/style-library/reel-styles|post-styles|creative-studio|music-accounts` + demo/sample media.

Other gotchas: `ORDER BY name` is case-sensitive; docs disabled unless `OPENCLIP_DOCS=1`; WAL mode on (a read-only snapshot can lag); Dashboard `readiness()` hard-codes 2 slots/day (`lib/readiness.ts`); `GET /api/v1/destinations.connected` checks only the YouTube token file (IG always false).

## Appendix B: git and workspace notes

- Branch `local/integration` has an **uncommitted modification to `backend/library.py`** (a 2-line change adding `Cache-Control: no-cache` to `GET /api/library/clips/{id}/video`; unrelated to the redesign, my line references above are before it and unaffected) and untracked `assets/`, `previews/`, `.claude/` that predate this work. I did not touch them.
- **launchd serves this very checkout.** `launchd/install.sh` sets `ROOT` to the repo it is run from and runs the backend (`:8000`) and a production `next start` (`:3300`) from it, with `KeepAlive`. The daily app is built once at install time, so editing source does not change it until someone rebuilds or reinstalls. But switching this checkout's branch and running `npm run build` or `install.sh` would replace what you use daily. **Redesign work therefore goes in a separate git worktree** (for example `../Openclip-redesign` on branch `redesign/studio-v6`, cut from `local/integration`), with its own dev ports (backend `:8001`, frontend `:5001`), never `install.sh` from there. About 20 worktrees already exist (`.claude/worktrees/*`, `../Openclip-*`).
- Backend tests are script-style (`.venv/bin/python test_x.py`), not pytest. There are no frontend tests.

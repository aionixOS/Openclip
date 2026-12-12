# Phase 5 proposals: approved and built

The brief asks for a proposal before Settings and the real Analytics layout. Both are below. Approve, change or reject each.

## Settings

**What exists today** (`/legacy/settings`, `/api/settings`): AI provider (OpenAI / Anthropic / Gemini / Ollama), API key, model; Whisper size; default caption style. All three are defaults for the retired clip projects. Nothing else is configurable in the UI: posting slots and time zones live on each account (Channels), and the theme is stored in the browser.

**Proposed structure** (one page, a section nav on the left, same cards as Automations):

| Section | Contents | Source today |
|---|---|---|
| Appearance | Theme: Dark / Light / Auto. Already works from the header toggle; this adds a labelled control | browser storage |
| Time and slots | The default time zone and slots offered when you add an account. Per-account values stay in Channels | new defaults, no API yet |
| Notifications | Which "needs attention" items show in the bell (waiting posts, failed uploads, accounts that need connecting) | none; the bell is derived in the browser |
| Connected services | Read-only list: Google sign-in set up or not, Meta tokens saved, Creative Studio reachable, this Mac's publisher running. Each row links to where it is fixed | `/api/publisher/status`, style-library status |
| AI provider | The existing provider / key / model block, kept only if something still uses it | `/api/settings` |
| About this Mac | Version, "the Mac must be awake" note, data folder | none |

**Not proposed:** Whisper size and caption style (clip-only). They stay reachable at `/legacy/settings`.

**Decisions I need:** (1) is "AI provider" still used by anything you run? If not, drop it. (2) Do you want the Notifications and Time-and-slots sections, which need a small settings table behind them? If not, Settings is Appearance + Connected services + About, with no backend change.

## Analytics (after connecting)

**What data exists** (from the audit): per-post stats for published originals only: views for all 36, average watched % for 14, saves for 8, retention curves for 2 (Golden Geeks only; other channels lack the `yt-analytics.readonly` scope), Instagram skip rate for 4. One latest row per video. **Not available:** followers, channel views, watch time, daily series. The screen reads `GET /api/v1/stats`, which already allows the signed-in UI.

**Proposed layout**, built only from that data:

1. **Top posts**: a table of published posts with views, average watched %, saves and a small retention sparkline where one exists. Sorted by views. Brand-scoped. "Not collected" where a cell has no value, never 0.
2. **Per-account strip**: for each account, post count and the median of what exists. Hidden for an account with fewer than 3 posts.
3. **What worked**: after 10 posts with stats, the hook formats and slots that did best, labelled with the post count behind each.
4. **Not built until the data exists:** the "views across every account" time chart, followers and watch time. The empty-state chart stays for these.

**Decisions I need:** (1) approve the layout above, (no new route was needed: `GET /api/v1/stats` already allows the signed-in UI). (2) Reconnect the YouTube channels with analytics scope, so more than 2 retention curves exist.

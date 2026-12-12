# Content Garden Studio — Redesign Brief for Implementation

Approved direction: **Studio v6** (bento Home) + **Design system v5**.
Reference files in this folder:
- `studio-v6.reference.html` — working prototype of the approved UI (all screens, states, logic). Read it as a spec: layout, copy, tokens, interactions. It is not production code; it needs the design canvas runtime to render.
- `design-system.reference.html` — tokens, type scale, spacing, radii, icon set, components, motion table.

---

## 1. Product reframe (read first)

Content Garden is **no longer a clipping tool**. Video clipping/cutting is retired.
It is now a **multi-platform content creation studio** — like an advanced YouTube Studio covering every account — with automation and a shared library.

Core loop: **Create → Approve → Schedule → Publish → Learn**.

Nothing publishes without human approval. Uploads are private until their slot.

## 2. Ground rules

1. **Audit before touching anything.** Map every route, component, API call, data flow and background job. Produce `docs/redesign/AUDIT.md` and wait for my OK before refactoring.
2. **Preserve business logic, APIs, data flows and working features.** This is a UI/UX rebuild. Change backend behaviour only where a section below says so, and call it out.
3. **Do not delete clipping code paths.** Remove them from the UI only. List backend code that looks dead in the audit; I decide later.
4. **Never invent metrics.** Every number and chart must come from real data. If data does not exist yet (e.g. views), show an honest empty state ("Waiting for data" + connect action), never sample numbers.
5. **Build the design system first**, then screens on top of it. No one-off styles.
6. Work in phases (section 9). After each phase: run the app, test the workflows in that phase, fix regressions, then report.
7. If something in this brief conflicts with how the app actually works, stop and ask rather than guess.

## 3. Information architecture

### Shell
- **Sidebar** (collapsible to a 72 px icon rail; labels become tooltips):
  - Brand switcher at top: *All brands* / Golden Geeks / Okapi Gamer / The Aware One / Chilled Clips. **Scopes every screen.**
  - **Create** (primary button, shortcut `C`) → dialog: template reel (Creative Studio templates), carousel post (post styles), or from a research idea.
  - Workflow: **Home · Content · Calendar · Analytics**
  - Setup: **Automations · Library · Channels**
  - Bottom: nightly-drafting status mini card, **Settings**.
- **Header** (sticky, frosted): page icon + title + one-line description · global search (`⌘K` palette: navigate, run actions, find posts, switch brand or theme) · notifications (bell with count; each item opens the right screen) · help (`?` → "How it works" drawer, 4 steps + shortcuts) · theme toggle (Dark → Light → Auto).

### Old → new mapping

| Old page | New home | Notes |
|---|---|---|
| Dashboard | **Home** | Bento layout (section 5) |
| Flowers (Budding / In bloom / Pruned) | **Content** (status tabs) + **Approval** focus view | One row per post; destinations shown as platform icons, not duplicate rows |
| Projects | **Removed** | Clipping only. "Paste a YouTube link" is gone |
| Production | **Automations** | Nightly run becomes *nightly drafting*. Clipping job list retired; show run history in Home → Activity |
| Channels → Source channels | **Removed from UI** | Clipping sources (CC searches, IShowSpeed, Kai Cenat) |
| Channels → Upload channels | **Channels** (accounts) + **Automations** (per-account rules) | |
| Research | **Library → Research** | Launches, hooks, memes, niche trends |
| Library (Reel styles, Post styles, Creative Studio, Music) | **Library** | Same content, card grid + detail views |
| Garden | **Ask me** | Unclear if it holds anything useful without clipping |

## 4. Design system (implement first)

Use the exact values from `design-system.reference.html`. Summary:

- **Font:** Inter (400/500/600/700). One family. Scale: hero 32–48/600, page 26/600, card title 15/600, body 14/400, meta 12–12.5/400.
- **Theme:** dark-first, warm greys, full light theme, `auto` follows the OS. Implement as CSS custom properties on a root `data-theme` attribute (see the `.v5` blocks in the prototype for every token: `--bg --panel --card --panel2 --line --line2 --text --muted --accent --on-accent --accent-soft --accent-text --bar --b1..--b4 --good --warn --crit --thumb --scrim --shadow --shadow-sm --hi`).
- **Accent** (indigo) is reserved for the one thing to act on. Data marks default to grey (`--bar`); accent only on the item needing action.
- **Brand colours** `--b1..--b4` = Golden Geeks, Okapi Gamer, The Aware One, Chilled Clips (fixed order). Validated colour-blind safe; always shown beside a text label, never colour alone.
- **Status** = icon + word + colour, always together (Idea, Draft, Needs approval, Scheduled, Uploaded · private, Published, Needs a fix).
- **Radius:** 8 controls · 10 buttons · 16 cards · 16 dialogs. Spacing scale 4/8/12/16/20/28/40.
- **Icons:** one set, 24 grid, 1.75 stroke, round caps (Lucide-compatible). Every nav item, action, status, platform and timeline item gets an icon. One meaning per icon (list in the design-system file).
- **Charts:** bars ≤ 24 px, 4 px rounded data end, square at baseline; hairline axes; tooltip on hover **and** keyboard focus; a table view for every chart; no dual axes; legend whenever there are 2+ series.

### Shared components to build
AppShell, Sidebar (+ collapsed rail), BrandSwitcher, Header, CommandPalette, NotificationsPopover, HelpDrawer, ThemeToggle, Card, KpiTile, ProgressRing, Meter, SegmentedBar, BarChart (+ table view), StatusPill, PlatformIcon, BrandDot, Switch, SegmentedControl, Tabs with counts, DataTable, EmptyState, Skeleton, Toast (with Undo), Tooltip, Dialog.

### Motion (from the motion table)
- Page change: skeleton then fade + 6 px rise (≈320 ms).
- Cards: rise in order, 80 ms stagger.
- Charts: bars grow from baseline, rings sweep (≈750 ms); KPI numbers count up (800 ms, ease-out).
- Menus/dialogs: 200 ms pop. Sidebar collapse: 280 ms. Press: scale 0.97.
- Every state change confirms with a toast; reversible actions offer **Undo**.
- `prefers-reduced-motion`: all movement off.

## 5. Screens

### Home (bento, 4 columns → 2 → 1 responsive)
| Area | Tile | Data |
|---|---|---|
| hero (2×2) | **Ready for your approval**: big count, inline queue rows (thumb, title, brand, platform icons, Preview / Approve), "Review N posts" | posts with status needs-approval |
| pub | Published + segmented bar by brand | published posts per brand |
| rate | Approval rate meter | approved ÷ (approved + pruned), all time |
| slots | Slots filled this week (ring) | scheduled uploads ÷ (accounts × 2 slots × remaining days) |
| health | Automations: ready / needs a fix / unknown + "Fix N accounts" | per-account automation mode |
| pipe | Content pipeline bar chart (Ideas, Drafts, Needs approval, Scheduled, Uploaded, Published) + table toggle; click a bar → Content filtered | post counts by status |
| ins | **Suggested next**: up to 3 recommendations derived from real data, each with one action | e.g. best hook format ratio, broken automations, slots the waiting posts would fill |
| act | Activity timeline (icon per event, newest first) | real events: research updates, scout runs, benchmarks, music saves, nightly runs, approvals |
| setup | "Get the studio running" checklist + ring | approve waiting, fix automations, turn on nightly drafting, connect analytics |
| hooks | Hook formats by shares (horizontal bars) + "Use hook" | research scout data |
| radar | Launch radar (verification badge, HN points meter, "Draft reel") | research launches |

### Content
Status tabs with counts (All · Needs approval · Ideas & drafts · Scheduled · Published) · inline filter · New post · DataTable: Post (thumb + title + format), Brand, Posts to (platform icons), Status pill, Action (Review / Draft it / See slot / Open). Empty state per tab.

### Approval (focus view)
9:16 preview · title + brand · "Where it posts" toggle chips per account · next slot line · privacy line · **Approve & schedule · N accounts** (`A`) · Send back to drafts · prev/next (`J`/`K`) · queue strip. Approving assigns the next open slot. Undo restores it.

### Calendar
Week grid; rows 12:00 / 18:00 IST (use each account's real schedule); per-day fill meter; slots show "x of y open"; scheduled posts as brand-coloured chips; hover reveals **Create**; past slots dimmed.

### Automations
Nightly drafting card (switch, next run, "Mac must be awake") · Account health segmented bar + "Use originals for all" · per-account cards: platform, brand, mode pill, schedule, approval required, on/off switch, and a warning + fix when mode is **Streamer clips** (retired — produces nothing).

### Library
Cards: Research (segmented: launches / hooks / memes / niche), Reel styles (with previews), Carousel styles, Creative Studio templates, Music (per-account counts). **Detail views are not designed** — build them with the same components: filterable grid/list, preview, tags, "Use in a post".

### Channels
Brands → account cards (platform icon, handle, connection status, unified-login / music note) · Connect an account.

### Analytics
**Not designed beyond the empty state.** Connect YouTube Analytics + Instagram Insights cards; skeleton chart with "Waiting for data". After connecting, propose the real layout (views, watch time, followers per account, top posts) as a plan before building.

### Settings
**Not designed.** Propose structure (profile, theme, timezone, posting slots, notifications, connected services) before building.

## 6. Accessibility (non-negotiable)
Real `<button>`/`<a>`/`<input>` with labels · visible focus rings · full keyboard path through every flow · `aria-current` on nav, `aria-pressed`/`role="switch"` on toggles · tooltips on focus too · WCAG AA text contrast in both themes · status never colour-only · icon-only buttons have `aria-label` · touch targets ≥ 32 px (44 on mobile) · layouts reflow to phone width.

## 7. States every screen must have
Loading (skeleton) · empty (what to do next + action) · error (what failed + retry) · success (toast) · partial data (honest "unknown" / placeholder).

## 8. Open questions to raise in the audit
1. What should happen to the **Garden** page?
2. Chilled Clips' automation mode was not visible in screenshots — what is it?
3. Each upload channel row had **two unlabelled toggles** — what do they control?
4. Okapi Gamer YouTube had a third posting time cut off — what is it?
5. Is there any real per-post analytics data available today?
6. Which backend parts of the clipping pipeline are safe to retire later?

## 9. Phases

| Phase | Scope | Done when |
|---|---|---|
| 0 | Audit → `docs/redesign/AUDIT.md` (routes, data, APIs, jobs, what maps where, open questions) | I approve it |
| 1 | Design system: tokens, theme switching, icons, shared components, motion utilities | Component sandbox/page shows every component in dark + light |
| 2 | App shell: sidebar, brand switcher, header, ⌘K, notifications, help drawer, routing to new IA | All routes reachable; old routes redirect |
| 3 | Home + Content + Approval | Approve/send-back/undo work against the real API |
| 4 | Calendar + Automations | Scheduling and automation toggles use real data |
| 5 | Library, Channels, Analytics empty state, Settings (after proposals) | |
| 6 | Polish: states, motion, a11y pass (keyboard + contrast), responsive pass, regression test of every old workflow | Checklist in `docs/redesign/QA.md` all green |

At the end of each phase, give me: what changed, what you tested, screenshots of dark + light, and anything you couldn't do.

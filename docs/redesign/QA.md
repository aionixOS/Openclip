# Redesign QA (Phases 1-6)

Run against a copy of the live database with publishing and the scheduler off, so nothing could post. Dev frontend on 127.0.0.1:5001 against a dev backend on :8001.

## Automated (all pass)
| Check | Command (from `frontend/` unless noted) |
|---|---|
| Types | `npx tsc --noEmit -p .` |
| Lint, new code | `npx eslint app/{analytics,approval,automations,calendar,channels,content,design-system,library,settings} components/{ds,posts,shell} lib` |
| Calendar maths | `node scripts/check-calendar.mjs` |
| Stats join | `node scripts/check-stats.mjs` |
| Colour contrast tokens | `node scripts/check-tokens.mjs` (two info-colour fills are 1.8:1 and 4.4:1 on a card; each is always paired with a word, see design-system page) |
| Backend | from `backend/`: `test_originals_review.py`, `test_ingest.py`, `test_security.py`, `test_mcp_server.py`, `test_stats.py` |
| Production build | `NEXT_DIST_DIR=.next-build npx next build`, then delete `.next-build` and `git checkout tsconfig.json` |

Lint has 6 errors in older files that were moved, not changed: `app/_retired/{create,dashboard}`, `app/legacy/{channels,style-library}`, `components/library/ClipDrawer.tsx`.

## Manual sweep, 11 routes at 375 px, real data
Home, Content, Approval, Calendar, Analytics, Automations, Library (overview and Music), Channels, Settings. For each: no horizontal page scroll, every button, link and field has a name, no target under 28 px high. All clean. Console shows only the dev hot-reload socket (another project's server shares port 5001).

## Behaviour checked in the browser
- Approve, un-approve, set aside, restore (Phase 3). Approving takes the next free slot.
- Calendar: week grid, Other row, past slots, phone stack.
- Automations: per-account switch, Use originals (one and all) and Undo; database restored to its starting state.
- Channels: add/edit dialogs, slot save, restore and the validation error.
- Library: every tab loads; reel drawer plays the demo video; carousel contact sheets load 18 of 18.
- Analytics: 15 published posts join to their accounts (15 of 15); retention sparkline on the 2 posts that have one; "What worked" stays hidden until 10 posts have views and 2 share a formula.
- Settings: theme switch changes the page and the header toggle in step.

## Not tested
- Google sign-in and a real Meta token (the dev copy has no secrets).
- Disconnect and remove on a real account (would change data).
- Screen readers; keyboard order was not walked end to end.
- Safari and Firefox.
- No screenshot files are stored; they were reviewed in the session.

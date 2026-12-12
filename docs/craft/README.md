# Craft hub: sound, retention, framing, motion, styles

This is the one place to look first for how our reels should sound, hold attention, frame shots and move.

Each rule is one line, marked with a tier:
- **binding** rules name where they are enforced or owned.
- **guidance** rules name the evidence behind them in the digital garden (`~/personal/digital-garden`, ids are `get_document` ids). Guidance comes from a handful of reels; treat it as a strong default, not a law.

Nothing here is copied from the files it points to. If a line and its source disagree, the source wins, so fix this page.

## Where things are

| What | Where |
|---|---|
| Licensed SFX, stickers and VFX the editor picks from | `assets/library/manifest.json`, built by `backend/assetlib.py` (see `assets/library/README.md`). It includes 68 uisfx cues (CC0; cinematic, glass, minimal and soft styles, plus mechanical `typing` and three scifi cues) mapped in `UISFX_STYLES` / `UISFX_CUES` and `RULES`, and a transition and accent kit (shutters, page and card flips, clicks, typing, blips, glitch+boom, riser into drop, reverse swells, whooshes, sub booms, buzzers, tape stops). Entries cut for a transition carry `pairs_with`. |
| uisfx pack, original copy (936 UI cues, 12 styles, CC0) | `~/.creative-studio/sfx-lib/uisfx` (`PROVENANCE.md`, `SHA256SUMS`). Golden Geek's `scripts/sting.py` reads it there. |
| Seeded procedural SFX | Content Garden: `backend/make_sfx.py` writes `assets/sfx`. Essay: `video-motion/scripts/sfx.py` writes `public/sfx`. Golden Geek: `scripts/sfx.py` and `scripts/reel_sfx.py`. |
| Instagram music catalogue (suggestions only) | `ig_audio` table, read via `openclip_music` |
| Reel styles: 15 styles and 3 proposed | `~/personal/cs-projects/_library/reel-styles/` (`INDEX.json`, `<id>/STYLE.md`, `benchmarks.json`). Written only through the original-video-creator skill. |
| Evidence | Garden research `craft-hub-reels`, `golden-geek-reel-bar` (+ `-retention`, `-motion`, `-sound-tools`) and the learning `reel-self-demonstrating-retention-edits` |

## Sound design

- **binding:** at most 3 effect beats per clip, at least 2.5 s apart, none in the first 1.8 s; a sound and a sticker within 0.35 s count as one beat. Enforced by `backend/effects.py` (`MIN_GAP`, `START_AFTER`, `PAIR`).
- **binding:** at most one announcer line, and never over speech. Enforced by `backend/effects.py`.
- **binding:** cinematic and aura moments never get meme-tone assets. Enforced by `assetlib.TONE_MOMENTS`.
- **binding:** no asset without a licence, a source and a file on disk. Enforced by `assetlib.load()`.
- **binding:** the video carries its own sound (narration, our bed, seeded SFX). Instagram tracks are only suggestions a person attaches at approval. Owned by the skill's `original-video-creator/references/audio.md` rules 1 and 4.
- **binding:** choose the bed from the concept (tempo from the cut rate, mode from the tone, energy from the arc), always ducked under the voice; cuts snap to the beat grid. Owned by the same `audio.md`, rules 2 and 3.
- **binding:** each reel style's sound comes from its `STYLE.md` §11.
- **binding (essay only):** SFX only on physical events (`seat_thunk`, `latch`, `stamp`, `type_hit`, `air`). Owned by `video-motion/docs/ART_DIRECTION.md` "Sound".
- **guidance:** put real quiet before the line or reveal that matters, and step the level up at an act change. Use contrast, not constant density. Evidence: `craft-hub-reels` (−36 LUFS dip before the CTA; −29 and −32 before the key noir lines, then −10 at the tutorial switch).
- **guidance:** a tonal riser into a drop; no looping one-chord "corporate" bed. Evidence: `reel-self-demonstrating-retention-edits`.
- **guidance:** map UI sounds to moments with the Sound kit. Evidence: `golden-geek-reel-bar` ("Sound kit").

### Transitions and SFX

- **guidance:** one sound per visual event, one job per sound. The sound runs about as long as the effect (0.4–0.65 s), with its tail trimmed to end with it. Pairings, from the library's `pairs_with`: flash or flicker → digital blips, leading the flash slightly; glitch or stutter → glitch+boom, from the first glitched frame; wipe or slide → whoosh, peaking as the wipe completes; exposure flash or light leak → camera shutter, on the first bright frame; card or page turn → paper flip; typewriter text → a typing burst. Bass hits can sit near the voice, tonal chimes and buzzers about 9 dB under it. A riser fills a dead stretch and resolves on the payoff; leave a short silence before an impact. Never put a sound on a spoken word, and keep the CTA dry. Evidence: the owner's reference reels (not yet saved in the garden).

## Retention editing

- **binding:** every video's hook and loop-back live in its script, before any render: a first spoken line of at most 8 words with no greeting, a last spoken line that is not a sign-off or CTA, and `<!-- hook: -->` / `<!-- loop: last -> first -->` lines matching both. A Short cut from a longer video gets its own script first. Enforced by `original-video-creator/scripts/hook_loop_check.py` (gate 2 blocker). Evidence: Golden Geek Shorts on 2026-12-11. The one that opens mid-story and loops scored 138 % average viewed. The three without a designed loop scored 42–46 %.
- **guidance:** the first frame proves the first line: a before/after, a rolling counter, or chaos snapping into order within 1 s. Evidence: `reel-self-demonstrating-retention-edits`, `craft-hub-reels`.
- **guidance:** something changes on screen every 0.5–1 s; a cut is only one kind of change (typing, a counter tick, a morph). Evidence: `visual-change-pacing`, plus the Hostinger reel in `craft-hub-reels` (1 cut in 29 s, continuous change).
- **guidance:** every listed point gets a cut, a scale step or a text change on the *onset* of the point. Evidence: `reel-self-demonstrating-retention-edits`.
- **guidance:** keep a progress device on screen that visibly advances (section chip, counter, checklist, stopwatch). Evidence: `craft-hub-reels`, `reel-self-demonstrating-retention-edits`.
- **guidance:** open a loop in the first second and keep it on screen; pay it off at about 80 % of the runtime. Evidence: `curiosity-gap-open-loop`.
- **guidance:** give every abstract word a literal plate (sky and ground, coins, money). Evidence: `craft-hub-reels`, DgkQ34MhaY_.
- **guidance:** a viewer comment, or a story that is itself the proof, makes a strong hook; end on a frame that loops back to the first. Evidence: `craft-hub-reels`.
- **guidance (long-form):** re-hook every 45–60 s. Owned by the rules table in `hosts/golden-geek/docs/PLAYBOOK.md`.

## Composition

- **binding (Golden Geek graphics acts):** content centre at 0.40–0.60 of the frame, bottom third not empty. Enforced by `hosts/golden-geek/scripts/frame_balance.py`.
- **binding (essay):** text at least 28 px, nothing within 60 px of a frame edge, one accent per frame. Owned by `video-motion/docs/SCENE_BUILD.md`.
- **binding (reel styles):** each style's safe box and placement. Owned by `STYLE.md` §3.
- **guidance (footage only):** place subjects on the third lines or their intersections; centred diagrams keep the optical-centre rule above. Evidence: `craft-hub-reels`, DgNN1jjhDkp.
- **guidance:** to teach a framing rule, show the shot, then the grid over it, then a diagram of just the part used. Evidence: same.

## Motion principles

Use the terms by name in specs. Values come from the `motion-design-skills:animation-principles` skill; interactive feel comes from the `apple-ux` skill.

- **guidance:** rolling numbers; staggering (whole group in 600–800 ms); exaggeration on the key beat only; shared-element transition (match cut); origin awareness (grow from the trigger); morph instead of cut; squash and stretch; rubber banding; labour illusion (show the work); anticipation (60–120 ms wind-up); skeleton shape before content; Von Restorff (one accent); change blindness (fly the item to its destination); peak-end (payoff and a strong last frame). Evidence: `craft-hub-reels` (the mapping table).
- **UI only, don't spec for video:** Doherty threshold, Fitts's law, interruptible motion, fling.
- **binding (reel styles):** each style's entrances and easing. Owned by `STYLE.md` §4.

## Reel styles

- **binding:** pick a style from `_library/reel-styles/INDEX.json`, and beat its `benchmarks.json` entries; never copy them. Owned by the original-video-creator skill.
- **proposed:** `product-ui-motion`: product UI parts act out the story in one dark space and a cursor drives each beat. It's in `benchmarks.json` `proposedStyles`. Evidence: `hostinger-reel-style`.

## Quality bar: animated scenes

The owner's target for animated (non-explainer) videos, set 2026-12-11 from three reference reels. Evidence: `animation-quality-bar`, which also measures current renders against it.

- **guidance:** every frame is a full-bleed, lit place, with no panels or UI. Light carries the mood (golden hour, dappled shade, shafts, rain). Use specific small objects, not generic ones.
- **guidance:** match motion texture to the medium. Either drawn-on-twos micro-motion with a locked camera, or one continuous camera move per shot. Never cut fast on stills.
- **guidance:** music edits the piece. Cut on the beat; no narration, at most one line of text. Hook with a montage (7 shots in 2.4 s) or a new world every second.
- **guidance:** measurable floor. Mean saturation (ffmpeg `signalstats` SATAVG) of 8 or more, against 3 in current dark-UI renders. Shots of 1–3 s.
- **rights:** generate with commercially cleared models only (OpenArt Plus; never Wan Turbo or LivePortrait for publishing). Prompt for qualities, never "in the style of" a studio or film. A re-edit of film footage is a mood reference only.

## Rights notes

- **video-shotcraft** (Apache-2.0, Remotion): a candidate tool, not yet audited.
- **pixelfx** (MIT; its Patch Pixel font is excluded): a candidate tool, not yet audited.
- **Lemo-Opuscar:** its style docs are CC BY-NC 4.0, with permission to follow them for our own films (commercial included). Bundling them into this app needs a commercial licence, so not here.
- **Clawd**, the orange mascot seen in several reference reels, is Anthropic's character. Never use it.

## Open items

- `video-motion/CLAUDE.md` still lists `ui_pop`, `alert_buzz` and `verify_chime` for the essay, but `docs/ART_DIRECTION.md` retired them. That repo needs to settle which one wins.

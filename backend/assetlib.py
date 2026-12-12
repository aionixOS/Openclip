"""
assetlib.py — the licensed media-effects library: what each asset is, when it fits, when it doesn't, and where its rights come from.

assets/library/manifest.json is the catalogue. Every entry carries:
  kind (sfx | voice | sticker | vfx), file, duration, categories (situations, see CATEGORIES), emotion, humor, intensity 1-3,
  tone (meme | cinematic | subtle), moments (moment types it suits), use_when, avoid_when, source and license.
An entry without a licence, a source and an existing file is never returned by pick().

Sources (see assets/library/README.md):
  - OpenGameArt packs whose License(s) field lists CC0, fetched by fetch_assets.py with the page saved as proof
  - original procedural SFX (make_sfx.py) and original ffmpeg visual effects
  - Noto Color Emoji glyphs (SIL OFL 1.1, assets/fonts) rendered to stickers, with motion we generate

Build: cd backend && .venv/bin/python assetlib.py build     (idempotent; converts, trims, levels, writes manifest.json)
Look:  .venv/bin/python assetlib.py stats | find <category> [kind]
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from typing import Optional

import numpy as np

import ffbin  # type: ignore

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ASSETS = os.path.join(ROOT, "assets")
LIB = os.path.join(ASSETS, "library")
MANIFEST = os.path.join(LIB, "manifest.json")
DL = os.path.join(LIB, "_downloads")

CATEGORIES = {
    "awkward": "Awkward silence", "confusion": "Confusion", "surprise": "Unexpected surprise", "epic": "Epic / aura moment",
    "fail": "Fail / disappointment", "victory": "Victory / celebration", "suspense": "Suspense / anticipation",
    "sarcasm": "Sarcasm / irony", "reaction": "Funny reaction", "wholesome": "Emotional / wholesome", "chaos": "Chaos / absurdity",
    "reveal": "Dramatic reveal", "timing": "Perfect timing", "transition": "Transition / movement",
}
# Which moment types (strategy picks) an asset of each tone may serve. Cinematic moments never get meme assets.
TONE_MOMENTS = {
    "meme": ["unexpected", "gaming", "reaction"],
    "cinematic": ["aura", "cold", "calm_before_chaos", "gaming", "unexpected", "reaction"],
    "subtle": ["satisfying", "gaming", "unexpected", "reaction", "aura", "cold", "calm_before_chaos"],
}
ORIGINAL = {"name": "Original (made for this project)", "url": "", "attribution_required": False}
CC0 = {"name": "CC0 1.0", "url": "https://creativecommons.org/publicdomain/zero/1.0/", "attribution_required": False}
OFL = {"name": "SIL OFL 1.1 (Noto Color Emoji glyph)", "url": "https://openfontlicense.org", "attribution_required": False}

# (pack, filename regex, kind, categories, emotion, humor, intensity, tone, use_when, avoid_when, max seconds)
# Files a rule doesn't match are not catalogued: mundane foley (doors, dishes; paper only as page/card turns), gunshots,
# war and "kill" lines.
RULES = [
    ("sfx", r"^boom\.wav$", "sfx", ["epic", "reveal"], "awe", "none", 3, "cinematic", "a big reveal, an aura beat, a cold stare landing", "dialogue that's still going; anything goofy", 3),
    ("sfx", r"^riser\.wav$", "sfx", ["suspense"], "tension", "none", 2, "cinematic", "the seconds before something happens", "after the payoff", 3),
    ("sfx", r"^scratch\.wav$", "sfx", ["surprise", "awkward"], "disbelief", "meme", 2, "meme", "a sudden 'wait, what' stop", "serious or emotional moments", 2),
    ("sfx", r"^boing\.wav$", "sfx", ["fail", "chaos"], "silly", "slapstick", 2, "meme", "clumsy moves, bouncing off things", "real injuries, sad moments", 2),
    ("sfx", r"^bonk\.wav$", "sfx", ["fail"], "silly", "slapstick", 2, "meme", "getting hit, a dumb mistake", "real injuries", 2),
    ("sfx", r"^crickets\.wav$", "sfx", ["awkward"], "awkward", "deadpan", 1, "meme", "a joke that dies, nobody answers", "when someone is talking", 3),
    ("sfx", r"^ding\.wav$", "sfx", ["timing", "wholesome"], "realisation", "none", 1, "subtle", "a realisation, a perfect line", "chaos", 2),
    ("sfx", r"^pop\.wav$", "sfx", ["reaction"], "light", "none", 1, "subtle", "a sticker or text appearing", "as the main accent of a big moment", 1),
    ("sfx", r"^stamp\.wav$", "sfx", ["epic", "timing"], "punch", "none", 2, "cinematic", "the loudest reaction spike", "quiet moments", 2),
    ("sfx", r"^whoosh_in\.wav$", "sfx", ["transition"], "motion", "none", 1, "subtle", "text or a hook entering", "mid-sentence", 2),
    ("100-cc0-sfx", r"^bell_\d+", "sfx", ["timing", "wholesome"], "realisation", "none", 1, "subtle", "a lightbulb moment, a clean finish", "loud chaos", 2.5),
    ("100-cc0-sfx", r"^gong_\d+", "sfx", ["sarcasm", "epic", "reveal"], "mock-grand", "ironic", 3, "meme", "an over-the-top 'and that's that' or ironic grandeur", "genuinely tense or sad beats", 3),
    ("100-cc0-sfx", r"^hit_\d+", "sfx", ["fail"], "impact", "slapstick", 2, "meme", "a comedic hit or crash", "real violence", 1.5),
    ("100-cc0-sfx", r"^explosion", "sfx", ["chaos", "epic"], "impact", "none", 3, "cinematic", "something blows up or goes completely wrong", "small moments", 3),
    ("100-cc0-sfx", r"^glass_\d+", "sfx", ["fail", "chaos"], "break", "slapstick", 2, "meme", "a plan shattering, something breaks", "quiet scenes", 2),
    ("100-cc0-sfx", r"^slam_\d+", "sfx", ["reveal", "fail"], "punch", "none", 2, "cinematic", "a door shut on someone, a hard stop", "soft moments", 1.5),
    ("100-cc0-sfx", r"^plop_\d+", "sfx", ["reaction", "awkward"], "light", "deadpan", 1, "subtle", "a small awkward drop, a sticker landing", "big moments", 1),
    ("100-cc0-sfx", r"^spring_\d+", "sfx", ["fail", "chaos"], "silly", "slapstick", 2, "meme", "wobbly, bouncy, clumsy", "serious moments", 1.5),
    ("100-cc0-sfx", r"^weird_\d+", "sfx", ["confusion", "chaos"], "odd", "absurd", 2, "meme", "something makes no sense", "clean cinematic shots", 2.5),
    ("100-cc0-sfx", r"^metal_\d+", "sfx", ["fail"], "clang", "slapstick", 2, "meme", "a clumsy clang, a mistake", "dialogue", 1.5),
    ("30-weird-cc0-sfx", r"^weird_\d+", "sfx", ["confusion", "chaos", "awkward"], "odd", "absurd", 2, "meme", "a weird NPC, glitchy behaviour, 'what is happening'", "cinematic or emotional moments", 2.5),
    ("15-strange-retro-sfx", r"rise\d", "sfx", ["suspense"], "rising", "absurd", 2, "meme", "a goofy build-up", "real tension (use the riser)", 2.5),
    ("15-strange-retro-sfx", r"fall\d", "sfx", ["fail"], "deflate", "slapstick", 2, "meme", "a plan deflating, falling flat", "victories", 2.5),
    ("15-strange-retro-sfx", r"tremolo\d", "sfx", ["confusion"], "wobble", "absurd", 2, "meme", "dizzy, confused, lost", "clean moments", 2.5),
    ("15-strange-retro-sfx", r"complex\d", "sfx", ["chaos"], "glitch", "absurd", 2, "meme", "total nonsense, chaos", "calm moments", 2.5),
    ("interface-sounds", r"^error_\d+", "sfx", ["fail", "sarcasm"], "wrong", "ironic", 1, "meme", "a wrong answer, a bad decision", "real tragedy", 1),
    ("interface-sounds", r"^confirmation_\d+", "sfx", ["timing", "victory"], "correct", "none", 1, "subtle", "it worked, a clean success", "fails", 1),
    ("interface-sounds", r"^glitch_\d+", "sfx", ["confusion", "chaos"], "glitch", "absurd", 2, "meme", "a game glitch, brain freeze", "cinematic shots", 1),
    ("interface-sounds", r"^drop_\d+", "sfx", ["reaction"], "light", "none", 1, "subtle", "a sticker or caption landing", "as a main accent", 1),
    ("interface-sounds", r"^bong_\d+", "sfx", ["timing"], "realisation", "none", 1, "subtle", "a soft realisation", "chaos", 1.5),
    ("swishes-sound-pack", r"^swish-\d+", "sfx", ["transition"], "motion", "none", 1, "subtle", "a zoom, a sticker flying in, a fast move", "silence-sensitive moments", 1),
    ("wierd-whooshes", r".", "sfx", ["transition", "chaos"], "motion", "absurd", 2, "meme", "a chaotic swoop", "calm moments", 1.5),
    ("air-whoosh", r".", "sfx", ["transition"], "motion", "none", 1, "cinematic", "a smooth push-in or fast pass", "comedy beats", 1.5),
    ("75-cc0-breaking-falling-hit-sfx", r"_hit_\d+", "sfx", ["fail"], "impact", "slapstick", 2, "meme", "bumping into something, a fall landing", "real injuries", 1.5),
    ("75-cc0-breaking-falling-hit-sfx", r"glass_breaking", "sfx", ["fail", "chaos"], "break", "slapstick", 3, "meme", "everything goes wrong at once", "quiet moments", 2),
    ("75-cc0-breaking-falling-hit-sfx", r"(metal_)?falling_\d+", "sfx", ["fail", "chaos"], "collapse", "slapstick", 2, "meme", "a pile of things collapsing, a plan falling apart", "victories", 2),
    ("75-cc0-breaking-falling-hit-sfx", r"wood_breaking", "sfx", ["fail"], "break", "slapstick", 2, "meme", "something snaps", "calm moments", 1.5),
    ("punch", r"\.(ogg|flac|wav)$", "sfx", ["fail", "reaction"], "impact", "slapstick", 2, "meme", "a comedic hit, getting owned", "real violence", 1),
    ("impact", r"Impact(Stone|Metal|Wood)", "sfx", ["epic", "reveal"], "impact", "none", 3, "cinematic", "a heavy landing, a reveal, an aura step", "light comedy", 2),
    ("metal-impact-sounds", r".", "sfx", ["epic"], "impact", "none", 2, "cinematic", "a solid hit or landing", "soft moments", 1.5),
    ("4-metal-dingsrings", r".", "sfx", ["timing"], "ring", "none", 1, "subtle", "a perfectly timed beat", "chaos", 2),
    ("do-you-remember-laughter", r".", "sfx", ["reaction"], "laugh", "sitcom", 2, "meme", "an obviously funny beat with no laugh of its own", "when the streamer is already laughing; sad moments", 3),
    ("group-giggling", r".", "sfx", ["reaction", "awkward"], "giggle", "sitcom", 2, "meme", "a cringe beat, someone embarrassing themselves", "real embarrassment of a bystander", 3),
    ("applause-in-a-large-hall-or-church", r".", "sfx", ["victory", "sarcasm"], "applause", "ironic", 2, "meme", "a win, or a slow ironic clap after a fail", "dialogue that matters", 3),
    ("oooooooooooooo", r".", "sfx", ["surprise", "reaction"], "crowd ooh", "sitcom", 2, "meme", "a burn, a risky move, a bold line", "quiet moments", 2.5),
    ("mystery-sting", r".", "sfx", ["suspense", "reveal"], "mystery", "none", 2, "cinematic", "a mystery or twist", "comedy", 3),
    ("long-sci-fi-sting", r".", "sfx", ["suspense"], "tension", "none", 2, "cinematic", "a slow, tense build", "fast comedy", 3),
    ("hyper-ultra-fanfare", r".", "sfx", ["victory"], "triumph", "ironic", 3, "meme", "an over-the-top win, ironic glory", "small wins (overkill unless ironic)", 3),
    ("voiceover-pack-40-lines", r"^(game_over|mission_failed|you_lose|wrong|time_over)\.ogg$", "voice", ["fail", "sarcasm"], "verdict", "ironic", 2, "meme", "an announcer verdict on a fail", "when someone is speaking; real loss", 2),
    ("voiceover-pack-40-lines", r"^(mission_completed|objective_achieved|congratulations|new_highscore|level_up|you_win|correct)\.ogg$", "voice", ["victory", "sarcasm"], "verdict", "ironic", 2, "meme", "an announcer verdict on a win (or ironically on a tiny one)", "when someone is speaking", 2),
    ("voiceover-pack-40-lines", r"^hurry_up\.ogg$", "voice", ["suspense"], "urgency", "ironic", 1, "meme", "someone is too slow", "real danger", 2),
    ("voiceover-pack-fighter-40-taunts", r"^(flawless_victory|winner|combo|multi_kill|combo_breaker)\.ogg$", "voice", ["victory", "timing"], "hype", "ironic", 3, "meme", "a clean play, a streak, total domination", "when someone is speaking", 2),
    ("voiceover-pack-fighter-40-taunts", r"^(you_lose|loser|game_over)\.ogg$", "voice", ["fail"], "verdict", "ironic", 2, "meme", "a fail verdict", "real loss", 2),
    ("voiceover-pack-fighter-40-taunts", r"^(fight|prepare_yourself|sudden_death|final_round)\.ogg$", "voice", ["suspense"], "hype", "ironic", 2, "meme", "a showdown about to start", "calm moments", 2),
    ("gotcha", r".", "voice", ["reaction", "timing"], "gotcha", "ironic", 2, "meme", "a prank or a trap that works", "when someone is speaking", 2),
    ("female-warrior-cheer", r".", "voice", ["victory"], "cheer", "ironic", 2, "meme", "a hype win", "when someone is speaking", 2),
    ("pilot-style-voice-saying-game-over", r".", "voice", ["fail"], "verdict", "ironic", 2, "meme", "a total failure", "real loss", 2.5),
    ("reversing-time-stuck-in-time", r".", "sfx", ["confusion", "suspense"], "time warp", "none", 2, "cinematic", "a rewind, a time-stop, 'wait, go back'", "fast comedy", 3),
    ("genuine-sneeze-sound", r".", "sfx", ["awkward", "chaos"], "awkward", "absurd", 1, "meme", "an awkward pause that needs a dumb sound", "when someone is talking", 2),
    ("old-man-cough", r".", "sfx", ["awkward"], "awkward", "deadpan", 1, "meme", "an awkward silence, a cough-cough moment", "when someone is talking", 2),
    ("muffled-distant-explosion", r".", "sfx", ["epic", "chaos"], "rumble", "none", 2, "cinematic", "distant chaos, an ominous rumble", "comedy", 3),
    ("dynamite-sound-effect", r".", "sfx", ["chaos", "epic"], "impact", "none", 3, "meme", "something blows up spectacularly", "small moments", 3),
    ("little-grunts", r".", "voice", ["reaction", "fail"], "grunt", "slapstick", 1, "meme", "a tiny struggle", "speech", 1.5),
]

# Transition and accent kit (2026-12-12), filling gaps found in the owner's reference reels. use_when / avoid_when carry
# their lessons: one sound per visual event, one job per sound; bass hits may sit near the voice, tonal chimes and
# buzzers about 9 dB under it; a riser fills a dead stretch and resolves on the payoff; a short silence before an impact;
# never on top of a spoken word, and the CTA stays dry. Transition sounds run about as long as the effect (0.4-0.65 s).
NO_WORD = "on top of a spoken word; the CTA (keep it dry)"
RULES += [
    ("sfx", r"^sub_boom\.wav$", "sfx", ["epic", "reveal"], "impact", "none", 3, "cinematic", "the payoff impact, after a short silence; one hit per impact; bass can sit near the voice level", f"{NO_WORD}; comedy beats", 2),
    ("sfx", r"^bass_hit\.wav$", "sfx", ["epic", "reveal"], "impact", "none", 2, "cinematic", "a short punch on a reveal or a hard cut, after a short silence; can sit near the voice level", f"{NO_WORD}; light comedy", 1),
    ("sfx", r"^glitch_boom(_short)?\.wav$", "sfx", ["transition", "reveal"], "glitch", "none", 2, "cinematic", "a glitch or stutter transition: start on the first glitched frame; one per glitch", f"{NO_WORD}; calm clean cuts", 1),
    ("sfx", r"^riser_drop(_long)?\.wav$", "sfx", ["suspense", "reveal"], "build", "none", 2, "cinematic", "a dead stretch before the payoff: place it so the drop lands on the payoff (the short silence before the drop is built in)", f"after the payoff; under a spoken punchline; {NO_WORD}", 4),
    ("sfx", r"^reverse_(cymbal|swell)(_short)?\.wav$", "sfx", ["suspense", "transition"], "swell", "none", 1, "cinematic", "sucking into a cut or reveal: the swell ends exactly on the cut", f"{NO_WORD}; more than one per transition", 2),
    ("sfx", r"^whoosh_(quick|snap)\.wav$", "sfx", ["transition"], "motion", "none", 1, "subtle", "a fast fly-in or snap zoom (0.1-0.3 s): one whoosh per move", f"{NO_WORD}; static shots", 1),
    ("sfx", r"^whoosh_deep(_long)?\.wav$", "sfx", ["transition", "epic"], "weight", "none", 2, "cinematic", "a heavy push-in or a big scene change; the low end can sit near the voice level", f"{NO_WORD}; light comedy; fast cut runs", 2),
    ("sfx", r"^(whip|swipe)\.wav$", "sfx", ["transition"], "motion", "none", 1, "subtle", "a wipe or slide transition: the whoosh peaks as the wipe completes; one per wipe", f"{NO_WORD}; plain cuts", 1),
    ("sfx", r"^buzzer(_double)?\.wav$", "sfx", ["fail"], "wrong", "ironic", 2, "meme", "a wrong answer or a bad call shown on screen; sit it about 9 dB under the voice", f"real loss; {NO_WORD}", 1),
    ("sfx", r"^tape_stop(_long)?\.wav$", "sfx", ["surprise", "awkward"], "halt", "deadpan", 2, "meme", "a hard 'wait, stop' freeze; cut the music bed with it", f"serious moments; {NO_WORD}", 2),
    ("sfx", r"^data_blips(_fast)?\.wav$", "sfx", ["transition"], "digital", "none", 1, "subtle", "a flash or flicker transition: start just before the flash; sit it about 9 dB under the voice", f"{NO_WORD}; warm organic scenes", 1),
    ("sfx", r"^processing_chirps\.wav$", "sfx", ["suspense"], "processing", "none", 1, "subtle", "a short 'computing' wait before an answer or number appears", f"after the payoff; {NO_WORD}", 1),
    ("10-book-page-flips", r"^book_flip\.[1468]\.ogg$", "sfx", ["transition"], "turn", "none", 1, "subtle", "a page-turn or card-flip transition: the flip lasts as long as the turn", f"{NO_WORD}; plain cuts", 0.65),
    ("54-casino-sound-effects-cards-dice-chips", r"^card-(slide-[47]|place-4|shove-3)\.ogg$", "sfx", ["transition"], "flip", "none", 1, "subtle", "a card-flip transition or a card dealt onto the screen: one per card", f"{NO_WORD}; plain cuts", 0.65),
    ("keyboard-soundpack-1-typing-and-single-keystrokes", r"^human_vel-0(06|08|10)\.wav$", "sfx", ["reaction"], "typing", "none", 1, "subtle", "text typing onto the screen: trim it to the typing", f"{NO_WORD}", 1.2),
    ("keyboard-soundpack-1-typing-and-single-keystrokes", r"^keypress-00[14]\.wav$", "sfx", ["reaction"], "keycap", "none", 1, "subtle", "a single key or shortcut pressed on screen", f"{NO_WORD}; typing runs (use a typing burst)", 0.3),
    ("uisfx-mechanical", r"^typing\.mp3$", "sfx", ["reaction"], "keycap", "none", 1, "subtle", "a single mechanical keystroke on screen (60 ms)", f"{NO_WORD}; typing runs (use a typing burst)", 2),
    ("uisfx-scifi", r"^(processing|scanning|progress-step)\.mp3$", "sfx", ["suspense"], "processing", "none", 1, "subtle", "data loading or a scan before a result appears", f"after the payoff; {NO_WORD}", 2),
    ("interface-sounds", r"^(click_001|select_00[3-5]|toggle_00[12])\.ogg$", "sfx", ["reaction"], "click", "none", 1, "subtle", "a cursor click, a button press or a toggle on screen: one click per press", f"{NO_WORD}; as the main accent of a big moment", 1),
    ("interface-sounds", r"^glass_00[1256]\.ogg$", "sfx", ["victory", "timing"], "correct", "none", 1, "subtle", "a right answer or a check appearing; sit it about 9 dB under the voice", f"fails; {NO_WORD}", 1.5),
]
# Freesound CC0 camera shutters (fetch_assets.FREESOUND): one rule per sound page
RULES += [(slug, r".", "sfx", ["transition"], "shutter", "none", 1, "subtle", "an exposure flash or light leak: the shutter lands on the first bright frame",
           f"{NO_WORD}; when nothing flashes", 0.65) for slug in ("freesound-520684", "freesound-376205", "freesound-539140")]

# Optional `pairs_with` on an entry: the visual transitions a sound is cut for (catalogue id regex -> transitions).
# One job per sound: pick() never hands a paired sound to a generic beat; an editor that chose the transition takes it.
TRANSITIONS = ("flash", "flicker", "glitch", "stutter", "wipe", "slide", "exposure_flash", "light_leak", "card_turn", "page_turn", "typewriter")
PAIRS_WITH = {
    r"^orig-data-blips": ["flash", "flicker"], r"^orig-glitch-boom": ["glitch", "stutter"], r"^orig-(whip|swipe)$": ["wipe", "slide"],
    r"^freesound-": ["exposure_flash", "light_leak"], r"^54-casino-sound-ef-": ["card_turn"], r"^10-book-page-flips-": ["page_turn", "card_turn"],
    r"^keyboard-soundpack-human-vel-": ["typewriter"],
}

# uisfx: CC0 UI sounds (~/.creative-studio/sfx-lib/uisfx, proof/uisfx.html), one pack per style in _downloads/uisfx-<style>/.
# Every style ships the same 78 cue names, so a cue rule applies to each style picked below. Cues no rule matches stay out.
# UISFX_STYLES: style -> tone (a TONE_MOMENTS key). UISFX_CUES: filename regex -> (categories, emotion, intensity, use_when, avoid_when).
# The subset (2026-12-11): cinematic for serious beats, three quiet styles for subtle ones; no arcade/rubber (the meme pool is full).
UISFX_STYLES: dict = {"cinematic": "cinematic", "glass": "subtle", "minimal": "subtle", "soft": "subtle"}
UISFX_CUES: dict = {
    r"^success\.mp3$": (["victory", "timing"], "correct", 1, "a clean win, a task finished, a perfectly timed line", "fails, chaos"),
    r"^(level-up|achievement)\.mp3$": (["wholesome"], "warm", 2, "a milestone, a kind or proud moment", "sarcasm, small wins"),
    r"^unlock\.mp3$": (["surprise"], "reveal", 1, "a hidden thing opening up, an 'oh' moment", "under speech"),
    r"^error\.mp3$": (["fail"], "wrong", 1, "a quiet 'that didn't work', a bad call", "real tragedy, slapstick"),
    r"^(notification|mention)\.mp3$": (["reaction"], "light", 1, "a caption, sticker or comment card landing", "as the main accent of a big moment"),
    r"^(swipe|open|snap)\.mp3$": (["transition"], "motion", 1, "a card or panel sliding in, a cut between ideas", "mid-sentence"),
    r"^loading\.mp3$": (["suspense"], "waiting", 1, "a short wait before an answer, a build-up", "after the payoff"),
    r"^(press|select|focus|toggle-on)\.mp3$": (["reaction"], "click", 1, "a cursor click, a button press or a toggle on screen: one click per press",
                                               "on top of a spoken word; as the main accent of a big moment"),
    r"^check\.mp3$": (["timing", "victory"], "confirm", 1, "a checkbox ticking or a step confirmed; sit it about 9 dB under the voice", "fails; on top of a spoken word"),
}
RULES += [(f"uisfx-{style}", rx, "sfx", cats, emotion, "none", inten, tone, use, avoid, 2)
          for style, tone in UISFX_STYLES.items() for rx, (cats, emotion, inten, use, avoid) in UISFX_CUES.items()]

# Noto emoji stickers (OFL glyph, motion generated here): emoji -> (categories, intensity, tone)
STICKERS = {
    "😭": (["reaction", "fail"], 2, "meme"), "😂": (["reaction"], 2, "meme"), "💀": (["reaction", "fail"], 2, "meme"),
    "👀": (["suspense", "reveal"], 1, "meme"), "🤯": (["surprise", "chaos"], 3, "meme"), "😳": (["awkward", "surprise"], 2, "meme"),
    "🗿": (["epic", "sarcasm"], 2, "meme"), "🔥": (["epic", "victory"], 2, "meme"), "🥶": (["epic"], 2, "meme"),
    "😬": (["awkward"], 1, "meme"), "🤔": (["confusion"], 1, "meme"), "❓": (["confusion"], 1, "meme"), "❗": (["surprise"], 1, "meme"),
    "💢": (["chaos", "fail"], 2, "meme"), "💤": (["awkward"], 1, "meme"), "💔": (["fail"], 1, "meme"), "🤡": (["fail", "sarcasm"], 2, "meme"),
    "😐": (["awkward"], 1, "meme"), "🙃": (["sarcasm"], 1, "meme"), "🏆": (["victory"], 2, "meme"), "👑": (["epic", "victory"], 2, "meme"),
    "🎯": (["timing"], 1, "meme"), "😱": (["surprise"], 2, "meme"), "💯": (["victory", "timing"], 1, "meme"), "🫠": (["fail", "awkward"], 1, "meme"),
    "😶": (["awkward"], 1, "meme"), "😈": (["suspense", "sarcasm"], 1, "meme"), "🎉": (["victory"], 2, "meme"), "👏": (["victory", "sarcasm"], 1, "meme"),
    "🤨": (["confusion", "sarcasm"], 1, "meme"), "😮": (["surprise"], 1, "meme"), "❤️": (["wholesome"], 1, "subtle"), "🥹": (["wholesome"], 1, "subtle"),
    "🫡": (["timing", "sarcasm"], 1, "meme"),
}
# Original ffmpeg visual effects (render.py draws them): name -> (categories, intensity, tone, use, avoid)
VFX = {
    "zoom": (["reaction", "surprise", "epic", "reveal", "timing"], 2, "subtle", "punch in on a face or an impact", "wide scenery shots"),
    "freeze": (["timing", "suspense", "reveal", "fail"], 2, "meme", "hold the frame right before the payoff", "more than once per clip"),
    "flash": (["epic", "reveal", "timing"], 2, "cinematic", "a white flash on the exact hit", "people sensitive to flashing: never twice in a row"),
    "shake": (["chaos", "fail", "surprise", "epic"], 2, "meme", "an impact, an explosion, a scream", "calm or cinematic shots"),
    "vignette": (["epic", "suspense"], 1, "cinematic", "aura and tension: darken the edges for a beat", "bright comedy"),
}


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _decode(path: str) -> np.ndarray:
    raw = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-i", path, "-ac", "1", "-ar", "48000", "-f", "f32le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def level_db(x: np.ndarray) -> float:
    """Loudness proxy for a short sound: RMS of its loudest 300 ms, in dBFS."""
    if not len(x):
        return -90.0
    w = 14400
    if len(x) <= w:
        return float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9))
    c = np.cumsum(np.concatenate([[0.0], x.astype(np.float64) ** 2]))
    return float(10 * np.log10((c[w:] - c[:-w]).max() / w + 1e-12))


def convert(src: str, dest: str, max_s: float) -> Optional[dict]:
    """48 kHz stereo WAV, silence trimmed off both ends, capped at max_s with a fade, peak at -1 dBFS."""
    trim = ("silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.02,areverse,"
            "silenceremove=start_periods=1:start_threshold=-50dB:start_silence=0.05,areverse")
    tmp = dest + ".tmp.wav"
    r = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", src, "-af", f"{trim},atrim=0:{max_s},aresample=48000",
                        "-ac", "2", "-c:a", "pcm_s16le", tmp], capture_output=True, text=True)
    if r.returncode or not os.path.exists(tmp):
        return None
    x = _decode(tmp)
    if len(x) < 2400:  # under 50 ms after trimming: nothing usable
        os.remove(tmp)
        return None
    dur = len(x) / 48000
    gain = -1.0 - 20 * np.log10(float(np.abs(x).max()) + 1e-9)
    fade = f",afade=t=out:st={max(0.0, dur - 0.12):.3f}:d=0.12" if dur >= max_s - 0.05 else ""
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", tmp, "-af", f"volume={gain:.2f}dB{fade}", "-c:a", "pcm_s16le", dest],
                   capture_output=True)
    os.remove(tmp)
    y = _decode(dest)
    return {"duration": round(dur, 2), "level_db": round(level_db(y), 1)}


def _entry(id_, kind, file, cats, emotion, humor, intensity, tone, use, avoid, source, license_, extra=None) -> dict:
    return {"id": id_, "kind": kind, "file": file, "categories": cats, "emotion": emotion, "humor": humor, "intensity": intensity,
            "tone": tone, "moments": TONE_MOMENTS[tone], "use_when": use, "avoid_when": avoid, "source": source, "license": license_, **(extra or {})}


def build() -> list[dict]:
    packs = {p["slug"]: p for p in json.load(open(os.path.join(LIB, "proof", "packs.json"))) if p.get("status") == "ok"}
    out, seen = [], set()
    os.makedirs(os.path.join(LIB, "sfx"), exist_ok=True)
    for pack, rx, kind, cats, emotion, humor, inten, tone, use, avoid, max_s in RULES:
        if pack == "sfx":  # the original procedural sounds stay where the running renderer reads them
            files = [os.path.join(ASSETS, "sfx", f) for f in sorted(os.listdir(os.path.join(ASSETS, "sfx")))]
        else:
            base = os.path.join(DL, pack)
            files = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(base) for f in fs if f.lower().endswith((".ogg", ".wav", ".flac", ".mp3")))
            files = [f for f in files if "preview" not in os.path.basename(f).lower()]
        for f in files:
            name = os.path.basename(f)
            if not re.search(rx, name):
                continue
            stem = re.sub(r"[^a-z0-9]+", "-", os.path.splitext(name)[0].lower()).strip("-")
            if pack == "sfx":
                id_, rel = f"orig-{stem}", os.path.relpath(f, ASSETS)
                info = {"duration": round(len(_decode(f)) / 48000, 2), "level_db": round(level_db(_decode(f)), 1)}
                src, lic = {"origin": "procedural (backend/make_sfx.py, assets/sfx/README.md)"}, ORIGINAL
            else:
                id_ = f"{pack[:18].strip('-')}-{stem}"
                if id_ in seen:  # same sound shipped twice in a pack (ogg + flac)
                    continue
                rel = os.path.join("library", "sfx", id_ + ".wav")
                dest = os.path.join(ASSETS, rel)
                info = json.load(open(dest + ".json")) if os.path.exists(dest) and os.path.exists(dest + ".json") else convert(f, dest, max_s)
                if not info:
                    continue
                json.dump(info, open(dest + ".json", "w"))
                p = packs[pack]
                src = {"pack": p["title"], "page": p["url"], "author": p["author"], "original_file": os.path.relpath(f, DL),
                       "archive_sha256": p["files"][0]["sha256"] if p["files"] else None, "proof_page": "library/" + p["proof_page"],
                       "fetched": p["fetched"], "license_field": p["license_field"]}
                lic = CC0
            seen.add(id_)
            pairs = [x for prx, ts in PAIRS_WITH.items() if re.search(prx, id_) for x in ts]
            out.append(_entry(id_, kind, rel, cats, emotion, humor, inten, tone, use, avoid, src, lic, {**info, **({"pairs_with": pairs} if pairs else {})}))
    for e, (cats, inten, tone) in STICKERS.items():
        code = "-".join(f"{ord(c):x}" for c in e if ord(c) != 0xFE0F)
        out.append(_entry(f"emoji-{code}", "sticker", e, cats, "", "meme" if tone == "meme" else "none", inten, tone,
                          "a reaction beat that the face alone doesn't sell", "over a face; more than one at a time",
                          {"origin": "Noto Color Emoji glyph (assets/fonts/NotoColorEmoji.ttf), motion generated by effects.py"}, OFL))
    for name, (cats, inten, tone, use, avoid) in VFX.items():
        out.append(_entry(f"vfx-{name}", "vfx", name, cats, "", "none", inten, tone, use, avoid, {"origin": "ffmpeg filter graph in render.py"}, ORIGINAL))
    json.dump(out, open(MANIFEST, "w"), indent=1, ensure_ascii=False)
    return out


_cache: dict = {}


def load() -> list[dict]:
    """Catalogue entries that are usable: a licence, a source, and (for sound) a file on disk."""
    m = os.path.getmtime(MANIFEST) if os.path.exists(MANIFEST) else 0
    if _cache.get("m") != m:
        items = json.load(open(MANIFEST)) if m else []
        _cache.update(m=m, items=[a for a in items if a.get("license", {}).get("name") and a.get("source")
                                  and (a["kind"] not in ("sfx", "voice") or os.path.exists(os.path.join(ASSETS, a["file"])))])
    return _cache["items"]


def path(a: dict) -> str:
    return os.path.join(ASSETS, a["file"])


def find(category: str, kind: Optional[str] = None, tones: Optional[set] = None, max_intensity: int = 3, moment: Optional[str] = None) -> list[dict]:
    return [a for a in load() if category in a["categories"] and (kind is None or a["kind"] == kind)
            and (tones is None or a["tone"] in tones) and a["intensity"] <= max_intensity and (moment is None or moment in a["moments"])]


def pick(category: str, kinds: tuple, tones: set, intensity: int, recent: set, seed: str, moment: Optional[str] = None) -> Optional[dict]:
    """
    The best-fitting asset for one beat: right situation, kind and tone, intensity as close to the ask as possible
    without going over it, not used recently on this channel, and not reserved for one transition (pairs_with). Ties break on a hash of seed, so the same clip always
    gets the same asset (re-renders are stable) while different clips spread across the library.
    """
    cands = [a for k in kinds for a in find(category, k, tones, intensity, moment) if a["id"] not in recent and "pairs_with" not in a]
    if not cands:
        return None
    return min(cands, key=lambda a: (intensity - a["intensity"], kinds.index(a["kind"]),
                                     hashlib.md5(f"{seed}:{a['id']}".encode()).hexdigest()))


def stats() -> dict:
    items = load()
    by = lambda key: dict(sorted(((v, sum(1 for a in items if (v in a[key] if isinstance(a[key], list) else a[key] == v)))
                                  for v in {x for a in items for x in (a[key] if isinstance(a[key], list) else [a[key]])}), key=lambda p: -p[1]))
    return {"total": len(items), "kind": by("kind"), "tone": by("tone"), "license": by_license(items), "categories": by("categories")}


def by_license(items: list) -> dict:
    out: dict = {}
    for a in items:
        out[a["license"]["name"]] = out.get(a["license"]["name"], 0) + 1
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "stats"
    if cmd == "build":
        print(f"{len(build())} assets catalogued")
    elif cmd == "find":
        for a in find(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None):
            print(f"{a['id']:45} {a['kind']:7} {a['tone']:9} i{a['intensity']} {a.get('duration', '')}s  {a['license']['name']}")
    print(json.dumps(stats(), indent=1, ensure_ascii=False))

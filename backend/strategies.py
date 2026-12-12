"""
strategies.py — per-upload-channel clip strategies.

Each destination (your upload channel) has one strategy. It decides which moments are picked from a
source, how they're scored and cut, the layout, captions, hook, SFX, copy voice, and which rules gate
approval. One source video can feed several strategies: each runs as its own job with its own picks,
so a Kai stream can give Okapi Gamer a facecam reaction and Chilled Clips a cinematic moment.

"streamer" is the original Kai/Speed behaviour, unchanged. "chilled" is moment-first: no facecam, no
streamer naming, scored on aura, atmosphere and payoff, with a minimum quality threshold (zero clips
is an acceptable result).
"""
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

STREAMER_COPY_VOICE = None  # copywriter's built-in fan-of-the-streamer voice


@dataclass(frozen=True)
class Strategy:
    key: str
    label: str
    pick_brief: str               # what a good moment is; replaces the generic "viral editor" brief
    score_weights: dict           # dimension -> weight; empty = use the model's single viral_score
    min_score: float              # weighted score (1-10) a pick must reach, else it's dropped
    max_clips: int                # per source video, best first
    length: tuple                 # (min, max) seconds; the moment decides within this range
    use_reference_length: bool    # trim to the niche's reference Short length (streamer clips)
    layout: str                   # "facecam" (stack if a facecam is found) | "blur_fit" (whole frame, nothing cropped)
    caption_style: Optional[str]  # None = the source channel's setting
    captions_need_talk: bool      # only caption clips that are mostly speech
    burn_hook: bool
    sfx: bool
    min_silence: float            # dead air longer than this is cut
    use_signals: bool             # give the picker audio and scene-cut events, not just the transcript
    copy_voice: Optional[str]     # None = streamer fan voice
    name_streamer: bool
    approval: Callable[[dict], list[str]] = field(compare=False)
    face_open: bool = False       # first 1.2s: the facecam full-screen, then the split (facecam layout only)
    banner: bool = False          # hook stays on screen the whole clip (facecam layout), not just the first 1.5s
    effects: bool = False         # context-aware meme SFX / emoji / zoom / freeze (effects.py), tone-limited per moment type
    takes_clips: bool = True      # False = the destination never picks or receives routed clips (originals only)


# ---------------------------------------------------------------------------
# Source risk (shared): advisory warnings shown in review; strategies decide what blocks
# ---------------------------------------------------------------------------

RISKS = [
    (r"\b(official\s+)?(trailer|teaser)\b|\bpromo\b", "high", "trailer/teaser/promo footage belongs to the publisher and is routinely claimed"),
    (r"\bfull\s+movie\b|\bmovie\s+(clip|scene)\b|\bscene\b|\bepisode\b|\bs\d+e\d+\b", "high", "film/TV footage: raw movie scenes are claimed or blocked unless transformed"),
    (r"\bofficial\s+(music\s+)?video\b|\blyrics?\b|\blyrical\b", "high", "music video: the soundtrack is Content ID matched"),
    (r"\bcompilation\b|\bbest\s+moments\b|\bfunniest\b", "medium", "compilation: likely already re-uploaded footage (reused-content risk)"),
    (r"\bwar\b|\bcombat\s+footage\b|\bbattle\b|\bfrontline\b|\bbodycam\b", "medium", "war/combat footage: check graphic-violence rules and the source's legitimacy"),
    (r"\bnews\b|\bcnn\b|\bbbc\b|\bfox\b|\breuters\b", "medium", "news footage: broadcaster-owned"),
]


def source_warnings(source_title: str, audio_note: Optional[str] = None) -> list[dict]:
    """Rights risks beyond the creator's permission: publisher footage, film/TV, music. High ones block approval until a person
    has checked and acknowledged them (risk_ack)."""
    out = [{"level": lvl, "message": msg} for rx, lvl, msg in RISKS if re.search(rx, source_title or "", re.I)]
    if audio_note:  # mostly non-speech: the audio is the game or the stream's background, which can carry licensed music
        out.append({"level": "high", "message": "mostly non-speech audio: in-game radio or stream music may be Content ID matched. "
                                                "Listen through, then acknowledge the risk to approve"})
    return out


def _common(clip: dict, lo: float, hi: float) -> list[str]:
    out = []
    if not clip.get("file_exists"):
        out.append("the video file is missing")
    dur = clip.get("duration") or 0
    if not lo <= dur <= hi:
        out.append(f"{dur:.0f}s long: this channel's clips must be {lo:.0f}-{hi:.0f}s")
    return out


def streamer_rules(clip: dict) -> list[str]:
    """Okapi Gamer-style streamer clips: the streamer's reaction is the product."""
    problems = _common(clip, 8, 180)
    hook = (clip.get("hook") or "").strip()
    if len(re.findall(r"[A-Za-z0-9']+", hook)) < 2:
        problems.append("no on-screen hook: regenerate the copy so the first 1.5s has a hook")
    if clip.get("layout_mode") != "facecam_stacked":
        problems.append("old crop without the facecam: re-render it with the facecam layout")
    name = (clip.get("channel_name") or "").strip()
    own_tag = "#" + re.sub(r"[^a-z0-9]", "", name.lower())
    tags = [h.lower() for h in clip.get("hashtags") or []]
    if name and name.lower() not in (clip.get("title") or "").lower():
        problems.append(f"the title doesn't name {name}: people search the name, a hashtag isn't enough")
    if not [h for h in tags if h not in ("#shorts", own_tag)]:
        problems.append("add at least one topic hashtag besides #Shorts and the streamer's tag (e.g. #GTA6)")
    if re.search(r"\b(official\s+)?(trailer|teaser)\b|\bpromo\b", clip.get("source_title") or "", re.I):
        problems.append("the source is a trailer/teaser/promo: that footage isn't the streamer's and gets claimed")
    if [w for w in clip.get("warnings") or [] if w.get("level") == "high" and "non-speech audio" in w.get("message", "")] and not clip.get("risk_ack"):
        problems.append("possible music in the audio: listen through and acknowledge the risk before approving")
    return problems


def chilled_rules(clip: dict) -> list[str]:
    """Chilled Clips: the moment is the product. No facecam or streamer rules."""
    problems = _common(clip, 8, 90)
    title = (clip.get("title") or "").strip()
    if not title:
        problems.append("the title is empty")
    elif len(title) > 60:
        problems.append(f"the title is {len(title)} characters: keep it under 60, short and natural")
    elif len(re.findall(r"[\U0001F300-\U0001FAFF☀-➿]", title)) > 1:
        problems.append("more than one emoji in the title")
    if not [h for h in clip.get("hashtags") or [] if h.lower() != "#shorts"]:
        problems.append("add at least one hashtag that describes the moment")
    score = clip.get("moment_score")
    if score is None:
        problems.append("no moment score: this clip wasn't picked by the Chilled Clips strategy")
    elif score < CHILLED.min_score:
        problems.append(f"moment score {score:.1f} is under this channel's threshold of {CHILLED.min_score}")
    high = [w["message"] for w in clip.get("warnings") or [] if w["level"] == "high"]
    if high and not clip.get("risk_ack"):
        problems.append("copyright risk: " + high[0] + ". Tick 'I've checked the rights' if this use is OK")
    return problems


STREAMER = Strategy(
    key="streamer", label="Streamer clips", pick_brief="", score_weights={}, min_score=0, max_clips=0,
    length=(60, 80), use_reference_length=True, layout="facecam", caption_style="punch", captions_need_talk=False,
    burn_hook=True, sfx=True, min_silence=0.6, use_signals=False, copy_voice=STREAMER_COPY_VOICE, name_streamer=True,
    approval=streamer_rules, effects=True, banner=True, face_open=True,  # a near-copy of a stream gets no feed reach; the edit is what makes it ours
)

CHILLED = Strategy(
    key="chilled", label="Chilled Clips (moment-first)",
    pick_brief="""You curate moments for "Chilled Clips", a channel about the MOMENT itself, not the person on screen.
Pick a moment only when it has a reason to be watched and replayed:
- aura: someone does something effortlessly impressive, intimidating or iconic
- calm before chaos: a quiet beat right before something unexpected happens
- cinematic: it looks and sounds like a film scene
- cold: confident actions, silence, comebacks, displays of dominance
- unexpected: unusual, shocking or perfectly timed events
- gaming: clutch plays, boss encounters, insane timing, strange NPC behaviour, beautiful exploration
- satisfying or atmospheric: calm, visually pleasing, genuinely worth watching
Reject random gameplay, generic conversation, dead air, setup without payoff, moments that need
explaining, and anything picked just to fill a quota. Returning no moments is fine.
The clip starts just before the moment (enough context), reaches it quickly, keeps the payoff, and ends cleanly.""",
    score_weights={"moment": 0.22, "aura": 0.18, "cinematic": 0.14, "unexpected": 0.12, "replay": 0.16, "context": 0.18},
    min_score=7.0, max_clips=6, length=(10, 45), use_reference_length=False, layout="blur_fit",  # render the best 6 of the pool
    caption_style="moment", captions_need_talk=True, burn_hook=False, sfx=False, min_silence=1.5, use_signals=True,
    copy_voice="""This clip is for "Chilled Clips", a moment-curation channel. Write about the MOMENT: what happens and why it
lands (its aura, calm, timing or atmosphere). Don't name the streamer, player or creator unless the moment
is about who they are. Titles are short, natural and curiosity-driven, at most one emoji, no fake context,
no hype words, no keyword stuffing. Hashtags describe the moment and its game or setting.""",
    name_streamer=False, approval=chilled_rules, effects=True,
)

# Golden Geek-style channels publish only Creative Studio originals (originals.py / ingest.py), never clips.
# Nothing here is used for originals; it only keeps clip jobs and routes away from these destinations, and fails closed if one runs anyway.
ORIGINALS = Strategy(
    key="originals", label="Originals only (no clips)", pick_brief="", score_weights={}, min_score=11, max_clips=0,  # 11: no pick passes
    length=(0, 0), use_reference_length=False, layout="blur_fit", caption_style=None, captions_need_talk=False,
    burn_hook=False, sfx=False, min_silence=0, use_signals=False, copy_voice=None, name_streamer=False,
    approval=lambda clip: ["this channel publishes only Creative Studio originals: clips never go here"], takes_clips=False,
)

STRATEGIES = {s.key: s for s in (STREAMER, CHILLED, ORIGINALS)}


def get(key: Optional[str]) -> Strategy:
    return STRATEGIES.get(key or "streamer", STREAMER)


def weighted_score(strategy: Strategy, pick: dict) -> float:
    """The strategy's own score. Streamer uses the model's viral_score; others weight per-dimension scores."""
    if not strategy.score_weights:
        return float(pick.get("viral_score") or 0)
    scores = pick.get("scores") or {}
    total = sum(w * float(scores.get(k) or 0) for k, w in strategy.score_weights.items())
    return round(total / sum(strategy.score_weights.values()), 2)


def select(strategy: Strategy, picks: list[dict]) -> list[dict]:
    """Score, drop picks under the threshold, keep the best max_clips. Quality over quantity."""
    for p in picks:
        p["moment_score"] = weighted_score(strategy, p)
    kept = [p for p in picks if p["moment_score"] >= strategy.min_score]
    kept.sort(key=lambda p: -p["moment_score"])
    kept = kept[: strategy.max_clips] if strategy.max_clips else kept
    for p in picks:
        p["selected"] = any(p is k for k in kept)
    return kept

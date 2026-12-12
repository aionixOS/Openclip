"""
effects.py — context-aware edits: the model reads the moment, code picks the asset.

1. The model is told which channel it edits for (IDENTITY) and what the moment is, and answers with the situation
   (one of assetlib.CATEGORIES), why someone would share it, and 0-n beats: a time, an effect type, a situation and
   an intensity. It never names files: a small local model picks situations well and file names badly.
2. validate() keeps only what this channel and moment type allow (kinds, tones, a cap on beats), spaced out,
   never inside the hook, at most one freeze / flash / announcer line, and keeps announcer lines off speech.
3. Each surviving sound or sticker beat is resolved to a catalogued, licensed asset by assetlib.pick(): right
   situation and tone, intensity up to the ask, not used recently on this channel.
An empty plan is a valid answer, and any failure means no effects, never a failed clip.

Assets are licensed or original only: see assetlib.py and assets/library/README.md. Reaction inserts are still
only the files listed in assets/reactions/manifest.json, each with a "license" you filled in.
"""
import json
import logging
import os
import re
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

import assetlib  # type: ignore

logger = logging.getLogger(__name__)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SFX_DIR = os.path.join(ROOT, "assets", "sfx")
EMOJI_DIR = os.path.join(ROOT, "assets", "emoji")
REACTIONS = os.path.join(ROOT, "assets", "reactions", "manifest.json")
EMOJI_FONT = os.path.join(ROOT, "assets", "fonts", "NotoColorEmoji.ttf")  # OFL (see assets/fonts/README.md); not Apple's system emoji

# The original procedural sounds by their old names (older plans and tests use these).
SFX = {"boom": "deep cinematic hit", "riser": "tension build", "scratch": "record scratch", "boing": "cartoon spring",
       "bonk": "hollow knock", "crickets": "crickets", "ding": "bell", "pop": "small pop"}
EMOJI = list(assetlib.STICKERS)

ALL = {"sfx", "voice", "emoji", "zoom", "freeze", "caption", "flash", "shake", "vignette", "insert"}
# What each channel is, and per moment type: which effect kinds and asset tones fit, and how many beats at most.
IDENTITY = {
    "streamer": {
        "who": "Okapi Gamer: streamer clips. The facecam reaction is the product. Energetic, gaming humour, meme sounds "
               "and announcer lines are welcome when they punch up a real reaction.",
        "default": {"tones": {"meme", "subtle", "cinematic"}, "kinds": ALL - {"vignette"}, "max": 3},
    },
    "chilled": {
        "who": "Chilled Clips: moment-first. Funny moments can be expressive; cinematic, cold, aura and atmospheric "
               "moments stay clean, with at most a subtle cinematic accent.",
        "default": {"tones": {"meme", "subtle"}, "kinds": ALL - {"vignette"}, "max": 3},
        "unexpected": {"tones": {"meme", "subtle"}, "kinds": ALL - {"vignette"}, "max": 3},
        "gaming": {"tones": {"meme", "subtle", "cinematic"}, "kinds": {"sfx", "emoji", "zoom", "freeze", "caption", "flash", "shake"}, "max": 2},
        "aura": {"tones": {"cinematic"}, "kinds": {"sfx", "emoji", "zoom", "freeze", "caption", "flash", "vignette"}, "max": 2},
        "cold": {"tones": {"cinematic"}, "kinds": {"sfx", "emoji", "zoom", "freeze", "caption", "vignette"}, "max": 2},
        "calm_before_chaos": {"tones": {"cinematic", "subtle", "meme"}, "kinds": {"sfx", "emoji", "zoom", "freeze", "caption", "vignette", "shake"}, "max": 2},
        "cinematic": {"tones": {"cinematic"}, "kinds": {"zoom", "vignette"}, "max": 1},
        "atmospheric": {"tones": set(), "kinds": set(), "max": 0},
        "satisfying": {"tones": {"subtle"}, "kinds": {"sfx"}, "max": 1},
    },
}
# Aura/cold moments get only cinematic emoji, never laughing faces.
CINEMATIC_EMOJI = {"🗿", "🔥", "🥶", "👀", "😳", "👑"}
MIN_GAP, START_AFTER, PAIR = 2.5, 1.8, 0.35  # seconds between beats; nothing in the hook + a beat; a sound + sticker within PAIR is one beat
FUNNY = IDENTITY["chilled"]["unexpected"]


def tone_for(moment_type: Optional[str], strategy: str = "chilled") -> dict:
    ident = IDENTITY.get(strategy, IDENTITY["chilled"])
    return ident.get((moment_type or "").lower(), ident["default"])


def reactions() -> list[dict]:
    """Licensed reaction inserts you provided. Entries without a license or a file are ignored."""
    try:
        items = json.load(open(REACTIONS))
    except (OSError, ValueError):
        return []
    base = os.path.dirname(REACTIONS)
    return [r for r in items if str(r.get("license", "")).strip() and r.get("name") and os.path.exists(os.path.join(base, r.get("file", "")))]


def _speaking(t: float, lines: list[dict]) -> bool:
    return any(l["start"] - 0.1 <= t <= l.get("end", l["start"] + 1.5) for l in lines)


def _free_slot(t: float, lines: list[dict], limit: float = 0.8) -> Optional[float]:
    """The first moment at or after t (within limit) when nobody is talking."""
    for step in range(int(limit / 0.1) + 1):
        if not _speaking(t + step * 0.1, lines):
            return round(t + step * 0.1, 2)
    return None


def validate(plan: list, moment_type: Optional[str], duration: float, strategy: str = "chilled", lines: Optional[list] = None,
             recent: Optional[set] = None, seed: str = "", situation: str = "") -> list[dict]:
    """
    Keep only effects this channel and moment allow, in order, spaced into beats, capped; resolve sounds and stickers
    to licensed assets. Freeze 0.4-0.9s, zoom 0.5-1.5s. Legacy plans ({"type": "sfx", "name": "boom"}) still work.
    """
    tone, lines, recent = tone_for(moment_type, strategy), lines or [], set(recent or ())
    inserts = {r["name"] for r in reactions()} if "insert" in tone["kinds"] and "meme" in tone["tones"] else set()
    moment = (moment_type or "").lower() or None
    if strategy == "streamer":
        moment = "reaction"
    out, beats, once = [], [], set()

    def at(e):
        try:
            return float(e["t"])
        except (KeyError, TypeError, ValueError):
            return None

    for t, e in sorted(((at(e), e) for e in plan if isinstance(e, dict) and at(e) is not None), key=lambda p: p[0]):
        kind, name = str(e.get("type", "")), str(e.get("name", ""))
        kind = {"sticker": "emoji", "sound": "sfx"}.get(kind, kind)
        if kind not in tone["kinds"] or not START_AFTER <= t <= duration - 0.6:
            continue
        paired = beats and t - beats[-1] <= PAIR and sum(1 for x in out if abs(x["t"] - beats[-1]) <= PAIR) < 2
        if beats and not paired and t - beats[-1] < MIN_GAP:
            continue
        if paired and any(x["type"] == kind for x in out if abs(x["t"] - beats[-1]) <= PAIR):
            continue  # two of the same kind on one beat is clutter
        if not paired and len(beats) >= tone["max"]:
            break
        cat = str(e.get("situation") or situation or "").lower()
        try:
            want = min(3, max(1, int(e.get("intensity") or 2)))
        except (TypeError, ValueError):
            want = 2
        got = None
        if kind in ("sfx", "voice"):
            if kind == "voice" and "voice" in once:
                continue
            a = None
            if name in SFX:  # a legacy name: the original procedural sound, still tone-checked
                a = next((x for x in assetlib.load() if x["id"] == f"orig-{name}"), None)
                a = a if a and a["tone"] in tone["tones"] and a["id"] not in recent else None
            elif cat in assetlib.CATEGORIES:
                kinds = ("voice", "sfx") if kind == "voice" else ("sfx",)
                a = assetlib.pick(cat, kinds, tone["tones"], want, recent, f"{seed}:{t}", moment)
            if not a:
                continue
            if a["kind"] == "voice" or a["id"] in ("orig-crickets",):  # announcer lines and crickets never talk over someone
                slot = _free_slot(t, lines)
                if slot is None or slot > duration - 0.6:
                    continue
                t = slot
            got = {"t": t, "type": "sfx", "name": name if name in SFX else a["id"], "asset": a["id"]}
            if a["kind"] == "voice":
                once.add("voice")
        elif kind == "emoji":
            allowed = {x["file"] for x in assetlib.load() if x["kind"] == "sticker" and x["tone"] in (tone["tones"] | {"meme"} if "meme" in tone["tones"] else tone["tones"])}
            if tone["tones"] == {"cinematic"}:
                allowed = CINEMATIC_EMOJI
            if name in allowed and f"emoji:{name}" not in recent:
                got = {"t": t, "type": "emoji", "name": name, "d": 1.2}
            elif cat in assetlib.CATEGORIES:
                a = assetlib.pick(cat, ("sticker",), tone["tones"] | {"meme"} if "meme" in tone["tones"] else tone["tones"], want, recent, f"{seed}:{t}")
                if a and a["file"] in allowed:
                    got = {"t": t, "type": "emoji", "name": a["file"], "d": 1.2}
        elif kind == "zoom":
            got = {"t": t, "type": "zoom", "d": min(1.5, max(0.5, float(e.get("d") or 0.9)))}
        elif kind in ("freeze", "flash") and kind not in once:
            got = {"t": t, "type": kind, "d": min(0.9, max(0.4, float(e.get("d") or 0.6))) if kind == "freeze" else 0.15}
            once.add(kind)
        elif kind == "shake":
            got = {"t": t, "type": "shake", "d": min(0.8, max(0.3, float(e.get("d") or 0.5)))}
        elif kind == "vignette":
            got = {"t": t, "type": "vignette", "d": min(3.0, max(1.0, float(e.get("d") or 2.0)))}
        elif kind == "caption":
            words = re.sub(r"[^A-Za-z' ]", " ", name).upper().split()
            said = " ".join(l["text"] for l in lines if l["start"] - 2 <= t <= l.get("end", l["start"]) + 2).upper()
            if lines and not all(re.search(rf"\b{re.escape(w)}\b", said) for w in words):
                continue  # the model can't see the video: a caption must quote what is said right then, never guess an action
            if 1 <= len(words) <= 2 and len(" ".join(words)) <= 16:  # a punchy quote, not a sentence: *NO NO*, *HELP ME*
                got = {"t": t, "type": "caption", "name": f"*{' '.join(words)}*", "d": 1.2}
        elif kind == "insert" and name in inserts:
            got = {"t": t, "type": "insert", "name": name}
        if not got:
            continue
        if not paired:
            beats.append(t)
        out.append(got)
    return out


def prompt(moment_type: str, reason: str, lines: list[dict], peaks: list[float], duration: float, strategy: str = "chilled") -> str:
    tone = tone_for(moment_type, strategy)
    kinds = tone["kinds"]
    ins = [f'"{r["name"]}" ({r.get("tags", "")})' for r in reactions()] if "insert" in kinds else []
    talk = "\n".join(f"[{l['start']:.1f}-{l.get('end', l['start']):.1f}s] {l['text']}" for l in lines) or "(no speech)"
    cats = "\n".join(f"  {k}: {v}" for k, v in assetlib.CATEGORIES.items())
    allowed = [f"- sfx: a sound effect for the situation{' (meme, cartoon or cinematic)' if 'meme' in tone['tones'] else ' (cinematic or subtle only)'}" if "sfx" in kinds else "",
               "- voice: an announcer line (\"game over\", \"flawless victory\", \"you win\"), at most one, never over speech" if "voice" in kinds else "",
               "- emoji: a reaction sticker on the beat (name an emoji)" if "emoji" in kinds else "",
               "- zoom: punch in on a face or an impact (d = 0.5-1.5s)" if "zoom" in kinds else "",
               "- freeze: hold the frame right before a payoff, at most one (d = 0.4-0.9s)" if "freeze" in kinds else "",
               "- flash: a white flash on the exact hit, at most one" if "flash" in kinds else "",
               "- shake: camera shake on an impact or a scream (d = 0.3-0.8s)" if "shake" in kinds else "",
               "- vignette: darken the edges for an aura or tension beat (d = 1-3s)" if "vignette" in kinds else "",
               "- caption: 1-2 words quoted from what is said at that moment (the transcript), shown big as *WORDS*; you cannot see the video, so never describe an action" if "caption" in kinds else "",
               ("- insert: " + ", ".join(ins)) if ins else ""]
    return f"""You edit a {duration:.0f}s Short. Channel: {IDENTITY.get(strategy, IDENTITY['chilled'])['who']}
Moment type: {moment_type or 'streamer reaction'}. Why it was picked: {reason}

First understand the moment: what actually happens, and why someone would send it to a friend (relatable, an inside
joke, a hilarious reaction, an unexpected outcome, genuinely impressive). Then decide whether an effect would make
it land harder. Effects must serve the moment: an awkward pause may want a weird sound, a surprise a reaction sound
or sticker, an epic beat a cinematic impact, a fail a meme sound, confusion a sticker, a wholesome beat something
subtle or nothing. Never add an effect to fill space; returning no effects is often right. Never cover an important
line of speech with a sound.

Situations (pick from these):
{cats}

Allowed effect types (anything else is ignored):
{chr(10).join(a for a in allowed if a)}
At most {tone['max']} beats, none before {START_AFTER}s, beats at least {MIN_GAP}s apart. A sound and a sticker on the
same beat (same t) count as one beat.

What is said (clip seconds):
{talk}
Loudest moments (clip seconds): {", ".join(f"{p:.1f}" for p in peaks) or "none"}

Return ONLY JSON:
{{"situation": "<one situation for the whole clip>", "share_reason": "<why someone would share it, a few words>",
 "effects": [{{"t": <seconds>, "type": "<allowed type>", "situation": "<situation of this beat>", "intensity": <1-3>,
   "name": "<emoji or caption words, else empty>", "d": <seconds, timed effects only>, "why": "<few words>"}}]}}"""


def parse(raw: str):
    """The model's answer: a dict {situation, share_reason, effects} or, from older prompts, a bare list of effects."""
    raw = raw or ""
    for rx in (r"\{.*\}", r"\[.*\]"):
        m = re.search(rx, raw, re.S)
        if not m:
            continue
        try:
            v = json.loads(m.group(0))
        except ValueError:
            continue
        if isinstance(v, list):
            return v
        if isinstance(v, dict) and isinstance(v.get("effects"), list):
            return v
    return []


async def plan(moment_type: Optional[str], reason: str, lines: list[dict], peaks: list[float], duration: float,
               strategy: str = "chilled", recent: Optional[set] = None, seed: str = "") -> list[dict]:
    """Model proposal -> validated plan with licensed assets. Any failure means no effects, never a failed clip."""
    if tone_for(moment_type, strategy)["max"] == 0:
        return []
    try:
        import llm  # type: ignore
        import settings as settings_mod  # type: ignore
        provider = await settings_mod.get_setting("llm_provider") or "openai"
        raw = await llm._call_provider_with_retry(provider, await settings_mod.get_setting("llm_api_key") or "",
                                                  await settings_mod.get_setting("llm_model") or "",
                                                  prompt(moment_type or "", reason, lines, peaks, duration, strategy))
        got = parse(raw)
        effects, situation = (got.get("effects", []), str(got.get("situation", ""))) if isinstance(got, dict) else (got, "")
        out = validate(effects, moment_type, duration, strategy, lines, recent, seed, situation)
        if isinstance(got, dict) and out:
            out[0] = {**out[0], "clip_situation": situation, "share_reason": str(got.get("share_reason", ""))[:120]}
        return out
    except Exception:
        logger.exception("effect planning failed; no effects for this clip")
        return []


def emoji_png(e: str, size: int = 200) -> str:
    """Render an emoji once to assets/emoji/<codepoints>.png (cached)."""
    os.makedirs(EMOJI_DIR, exist_ok=True)
    path = os.path.join(EMOJI_DIR, "noto-" + "-".join(f"{ord(c):x}" for c in e) + f"_{size}.png")
    if not os.path.exists(path):
        font = ImageFont.truetype(EMOJI_FONT, 109)  # Noto Color Emoji is a bitmap font with one strike: 109
        im = Image.new("RGBA", (150, 150), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((10, 10), e, font=font, embedded_color=True)
        g = im.crop(im.getbbox() or (0, 0, 150, 150))
        sq = Image.new("RGBA", (max(g.size),) * 2, (0, 0, 0, 0))  # pad to a square: tall glyphs (❗ ❓) must not be stretched
        sq.alpha_composite(g, ((sq.width - g.width) // 2, (sq.height - g.height) // 2))
        sq.resize((size, size), Image.LANCZOS).save(path)
    return path


def sticker_frames(e: str, fps: float, d: float = 1.2, size: int = 220) -> str:
    """
    The emoji as an animated PNG sequence (cached): pops in with an overshoot, settles with a small wobble, fades out.
    Returns an ffmpeg image2 pattern. Motion is ours; the glyph is Noto (OFL).
    """
    import math
    n = max(2, int(round(d * fps)))
    folder = os.path.join(EMOJI_DIR, "anim-" + "-".join(f"{ord(c):x}" for c in e) + f"-{size}-{n}")
    pattern = os.path.join(folder, "%03d.png")
    if os.path.exists(os.path.join(folder, f"{n - 1:03d}.png")):
        return pattern
    os.makedirs(folder, exist_ok=True)
    base = Image.open(emoji_png(e, size))
    box = int(size * 1.35)
    for i in range(n):
        t = i / fps
        s = 1.0 + 0.25 * math.exp(-t * 9) * math.cos(t * 22) if t > 0.12 else 0.3 + 0.95 * (t / 0.12)  # pop, overshoot, settle
        rot = 8 * math.exp(-t * 4) * math.sin(t * 18)
        alpha = 1.0 if t < d - 0.15 else max(0.0, (d - t) / 0.15)
        im = base.resize((max(1, int(size * s)), max(1, int(size * s))), Image.LANCZOS).rotate(rot, resample=Image.BICUBIC, expand=True)
        if alpha < 1:
            im.putalpha(im.getchannel("A").point(lambda a: int(a * alpha)))
        frame = Image.new("RGBA", (box, box), (0, 0, 0, 0))
        frame.alpha_composite(im, ((box - im.width) // 2, (box - im.height) // 2))
        frame.save(os.path.join(folder, f"{i:03d}.png"))
    return pattern

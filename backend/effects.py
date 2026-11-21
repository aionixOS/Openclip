"""
effects.py — context-aware expressive edits (Chilled Clips): meme SFX, emoji pops, punch-in zooms, freeze-pauses,
and licensed reaction inserts.

The model proposes effects for a clip; code decides what's allowed. TONE maps each moment type to the
effects that fit it and a hard cap, so a quiet cinematic moment gets at most one subtle zoom, while an
awkward or weird one can get a record scratch and a 💀. Every effect is validated: known name, after the
hook, inside the clip, spaced out, and at most one freeze. An empty plan is a valid answer.

Assets are original or licensed only:
- SFX: procedurally generated (make_sfx.py), see assets/sfx/README.md
- emoji: rendered from the system Apple Color Emoji font
- reaction inserts: only files listed in assets/reactions/manifest.json, each with a "license" field you filled in
"""
import json
import logging
import os
import re
from typing import Optional

from PIL import Image, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SFX_DIR = os.path.join(ROOT, "assets", "sfx")
EMOJI_DIR = os.path.join(ROOT, "assets", "emoji")
REACTIONS = os.path.join(ROOT, "assets", "reactions", "manifest.json")
EMOJI_FONT = "/System/Library/Fonts/Apple Color Emoji.ttc"

SFX = {
    "boom": "deep cinematic hit (aura, dramatic reveal, cold moment)",
    "riser": "tension build that cuts off (calm before chaos)",
    "scratch": "record scratch (sudden stop, 'wait what')",
    "boing": "cartoon spring (clumsy, silly)",
    "bonk": "hollow knock (fail, got hit)",
    "crickets": "crickets (awkward silence)",
    "ding": "bell (realisation)",
    "pop": "small pop",
}
EMOJI = ["😭", "😂", "💀", "👀", "🤯", "😳", "🗿", "🔥", "🥶", "😬"]

# moment type -> what fits, and how much
TONE = {
    "unexpected": {"sfx": {"scratch", "boing", "bonk", "crickets", "ding", "pop"}, "emoji": {"😭", "😂", "💀", "👀", "🤯", "😳", "😬"}, "zoom": True, "freeze": True, "max": 3},
    "gaming": {"sfx": {"boom", "ding", "pop", "scratch"}, "emoji": {"🔥", "🤯", "💀", "😳"}, "zoom": True, "freeze": True, "max": 2},
    "aura": {"sfx": {"boom", "riser"}, "emoji": {"🗿", "🔥", "🥶"}, "zoom": True, "freeze": True, "max": 2},
    "cold": {"sfx": {"boom"}, "emoji": {"🗿", "🥶"}, "zoom": True, "freeze": True, "max": 2},
    "calm_before_chaos": {"sfx": {"riser", "boom", "scratch"}, "emoji": {"👀", "😳"}, "zoom": True, "freeze": True, "max": 2},
    "cinematic": {"sfx": set(), "emoji": set(), "zoom": True, "freeze": False, "max": 1},
    "atmospheric": {"sfx": set(), "emoji": set(), "zoom": False, "freeze": False, "max": 0},
    "satisfying": {"sfx": {"ding"}, "emoji": set(), "zoom": False, "freeze": False, "max": 1},
}
FUNNY = TONE["unexpected"]
MIN_GAP, START_AFTER = 2.5, 1.8  # seconds between effects; nothing during the first 1.5s hook + a beat


def tone_for(moment_type: Optional[str]) -> dict:
    return TONE.get((moment_type or "").lower(), FUNNY)


def reactions() -> list[dict]:
    """Licensed reaction inserts you provided. Entries without a license or a file are ignored."""
    try:
        items = json.load(open(REACTIONS))
    except (OSError, ValueError):
        return []
    base = os.path.dirname(REACTIONS)
    return [r for r in items if str(r.get("license", "")).strip() and r.get("name") and os.path.exists(os.path.join(base, r.get("file", "")))]


def validate(plan: list, moment_type: Optional[str], duration: float) -> list[dict]:
    """Keep only effects the tone allows, in order, spaced, capped. Freeze lengths 0.4-0.9s, zooms 0.5-1.5s."""
    tone = tone_for(moment_type)
    inserts = {r["name"] for r in reactions()} if tone is FUNNY else set()
    out, freezes = [], 0
    for e in sorted((e for e in plan if isinstance(e, dict)), key=lambda e: float(e.get("t", 0) or 0)):
        try:
            t = float(e["t"])
        except (KeyError, TypeError, ValueError):
            continue
        kind, name = str(e.get("type", "")), str(e.get("name", ""))
        if not START_AFTER <= t <= duration - 0.6 or (out and t - out[-1]["t"] < MIN_GAP):
            continue
        if kind == "sfx" and name in tone["sfx"]:
            out.append({"t": t, "type": "sfx", "name": name})
        elif kind == "emoji" and name in tone["emoji"]:
            out.append({"t": t, "type": "emoji", "name": name, "d": 1.2})
        elif kind == "zoom" and tone["zoom"]:
            out.append({"t": t, "type": "zoom", "d": min(1.5, max(0.5, float(e.get("d") or 0.9)))})
        elif kind == "freeze" and tone["freeze"] and freezes == 0:
            out.append({"t": t, "type": "freeze", "d": min(0.9, max(0.4, float(e.get("d") or 0.6)))})
            freezes += 1
        elif kind == "insert" and name in inserts:
            out.append({"t": t, "type": "insert", "name": name})
        if len(out) >= tone["max"]:
            break
    return out


def prompt(moment_type: str, reason: str, lines: list[dict], peaks: list[float], duration: float) -> str:
    tone = tone_for(moment_type)
    ins = [f'"{r["name"]}" ({r.get("tags", "")})' for r in reactions()] if tone is FUNNY else []
    talk = "\n".join(f"[{l['start']:.1f}s] {l['text']}" for l in lines) or "(no speech)"
    return f"""You are editing a {duration:.0f}s Short for "Chilled Clips". The moment is: {moment_type or 'unknown'}.
Why it's interesting: {reason}
Edit to make the moment land harder WITHOUT drowning it. Most clips need 0-2 effects; a quiet or cinematic
moment may need none. Never add an effect just to fill space. Time effects to what happens: a sound on the
punchline or the hit, an emoji on the reaction, a punch-in zoom on a face or an impact, a short freeze right
before a payoff.

Allowed (anything else is ignored):
- sfx: {", ".join(f'"{n}" = {SFX[n]}' for n in sorted(tone["sfx"])) or "none for this moment"}
- emoji: {", ".join(sorted(tone["emoji"])) or "none for this moment"}
- zoom: {"yes (d = 0.5-1.5s)" if tone["zoom"] else "no"}
- freeze: {"yes, at most one (d = 0.4-0.9s)" if tone["freeze"] else "no"}
{"- insert: " + ", ".join(ins) if ins else ""}
At most {tone["max"]} effects, none before {START_AFTER}s, at least {MIN_GAP}s apart.

What is said (clip seconds):
{talk}
Loudest moments (clip seconds): {", ".join(f"{p:.1f}" for p in peaks) or "none"}

Return ONLY a JSON array, possibly empty:
[{{"t": <seconds>, "type": "sfx|emoji|zoom|freeze|insert", "name": "<name or emoji>", "d": <seconds, zoom/freeze only>, "why": "<few words>"}}]"""


def parse(raw: str) -> list:
    m = re.search(r"\[.*\]", raw or "", re.S)
    try:
        v = json.loads(m.group(0)) if m else []
    except ValueError:
        return []
    return v if isinstance(v, list) else []


async def plan(moment_type: Optional[str], reason: str, lines: list[dict], peaks: list[float], duration: float) -> list[dict]:
    """Model proposal -> validated plan. Any failure means no effects, never a failed clip."""
    if tone_for(moment_type)["max"] == 0:
        return []
    try:
        import llm  # type: ignore
        import settings as settings_mod  # type: ignore
        provider = await settings_mod.get_setting("llm_provider") or "openai"
        raw = await llm._call_provider_with_retry(provider, await settings_mod.get_setting("llm_api_key") or "",
                                                  await settings_mod.get_setting("llm_model") or "",
                                                  prompt(moment_type or "", reason, lines, peaks, duration))
        return validate(parse(raw), moment_type, duration)
    except Exception:
        logger.exception("effect planning failed; no effects for this clip")
        return []


def emoji_png(e: str, size: int = 200) -> str:
    """Render an emoji once to assets/emoji/<codepoints>.png (cached)."""
    os.makedirs(EMOJI_DIR, exist_ok=True)
    path = os.path.join(EMOJI_DIR, "-".join(f"{ord(c):x}" for c in e) + f"_{size}.png")
    if not os.path.exists(path):
        font = ImageFont.truetype(EMOJI_FONT, 160)  # Apple Color Emoji ships fixed bitmap sizes; 160 is one
        im = Image.new("RGBA", (180, 180), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((10, 10), e, font=font, embedded_color=True)
        im.crop(im.getbbox() or (0, 0, 180, 180)).resize((size, size), Image.LANCZOS).save(path)
    return path

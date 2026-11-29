"""
copywriter.py — Per-clip publishing copy (hook, title, description, hashtags, keywords) written
to the channel's copy style, with the style's hard rules enforced in code, and the hook burned
into the clip's first 1.5 seconds.
"""

import json
import logging
import os
import re
import subprocess
import tempfile
from typing import Optional

import ffbin  # type: ignore
import llm  # type: ignore
import settings as settings_mod  # type: ignore

logger = logging.getLogger(__name__)

BANNED = ["insane", "crazy", "epic", "mind-blowing", "mind blowing", "unbelievable", "ultimate", "must-watch", "must watch", "wait till the end", "wait until the end"]
PROFANITY = re.compile(r"\b(f+u+c+k\w*|sh[i1]t\w*|b[i1]tch\w*|n[i1]gg\w*|motherf\w*|a+s+s+h+o+l+e\w*|d[i1]ck\w*|pussy\w*)\b", re.I)
DANGLING = {"i", "we", "of", "the", "a", "an", "to", "and", "in", "on", "with", "for", "at", "his", "her", "my", "your", "is", "was"}
PLAYER_VOICE = re.compile(r"^\s*(i was|i'm|im|i am|i got|i just|i genuinely|i thought|i froze|i played|i almost|i felt|i nearly|my hands|my heart|we were|we just)\b", re.I)
ANGLES = ["deep nostalgia & payoff", "raw vulnerability & panic", "conversational FOMO & regret",
          "slice-of-life / real-world anchor", "dry humor / absurdity"]
FONT = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"


def clip_excerpt(segments: list[dict], start: float, end: float, limit: int = 1800) -> str:
    text = " ".join(s["text"].strip() for s in segments if s["end"] > start and s["start"] < end)
    return text[:limit]


def guide_quotes(copy_style: str) -> list[str]:
    """Quoted example lines in the guide ("12-year-old me wouldn't believe this.") the model tends to copy verbatim."""
    # Quotes ending in "..." are openers the guide wants used ("I genuinely thought..."); complete lines are examples.
    return [q.strip(" .!?…").lower() for q in re.findall(r'"([^"]{12,})"', copy_style)
            if len(q.split()) >= 3 and not q.rstrip().endswith(("...", "…"))]


def names_streamer(text: str, streamer: str) -> bool:
    t = text.lower()
    parts = [w for w in re.split(r"\W+", streamer.lower()) if len(w) >= 3]
    return not streamer or streamer.lower() in t or streamer.lower().replace(" ", "") in t or any(w in t for w in parts)


def _opener(title: str, streamer: str = "") -> str:
    """First two words, ignoring the streamer's name (every streamer title starts with it)."""
    t = title.lower().replace(streamer.lower(), "", 1) if streamer else title.lower()
    return " ".join(t.strip(" :,-").split()[:2])


def problems(c: dict, used_titles: list[str], streamer: str = "", quotes: Optional[list[str]] = None) -> list[str]:
    """Hard rules from the copy style that a model can't be trusted to follow."""
    out = []
    title, hook, desc = c.get("title", ""), c.get("hook", ""), c.get("description", "")
    tags = c.get("hashtags") or []
    if not title.strip():
        out.append("title is empty")
    limit = 70 if streamer else 55  # "<Streamer> <event> In <game> + emoji" needs the room
    if len(title) > limit:
        out.append(f"title is {len(title)} characters; max is {limit}")
    if streamer and streamer.lower() not in title.lower():
        out.append(f"title must start with {streamer}")
    if not 3 <= len(hook.split()) <= 6:
        out.append(f"hook has {len(hook.split())} words; it must be 3-6 words")
    if not desc.strip():
        out.append("description is empty")
    if not 2 <= len(tags) <= 4:  # the streamer's tag and #Shorts are added on top
        out.append(f"{len(tags)} hashtags; use 2-4")
    if not c.get("keywords"):
        out.append("keywords are empty")
    blob = " ".join([title, hook, desc]).lower()
    for w in BANNED:
        if w in blob:
            out.append(f"banned word '{w}'")
    if PROFANITY.search(" ".join([title, hook, desc])):
        out.append("contains profanity")
    if not names_streamer(desc, streamer):
        out.append(f"description must name {streamer}")
    for q in quotes or []:
        q2 = q.rstrip(".")
        if q2 and (q2 in title.lower() or q2 in hook.lower()):
            out.append(f"'{q}' is copied from the guide's examples; write an original line")
    # ponytail: opener heuristic for "reads as if the uploader played"; misses mid-sentence cases
    for field, text in (("title", title), ("hook", hook)):
        if PLAYER_VOICE.match(text) and "watch" not in text.lower():
            out.append(f"{field} reads as if you played; write it as a fan watching {streamer or 'the streamer'}")
    opener = _opener(title, streamer)
    if opener and any(_opener(t, streamer) == opener for t in used_titles):
        out.append(f"title starts with '{opener}', already used by another clip of this video")
    if any(t.lower() in desc.lower() for t in used_titles if len(t) > 12):
        out.append("description repeats another clip's title; describe THIS clip")
    return out


def repair(c: dict, streamer: str, used_titles: Optional[list[str]] = None, fallback_title: str = "") -> dict:
    """
    Last resort after a retry: make the copy rule-compliant without another model call.
    Order matters: fix the voice, then trim, then check repeated openers against the result,
    so two clips can't collapse onto the same fixed-up title.
    """
    def scrub(s: str) -> str:
        for w in BANNED:
            s = re.sub(re.escape(w), "", s, flags=re.I)
        s = PROFANITY.sub("", s)
        return re.sub(r"\s{2,}", " ", s).strip(" -,.?!")

    def trim_words(words: list[str], n: int) -> list[str]:
        words = words[:n]
        while len(words) > 3 and words[-1].lower().strip(",.:;!?'\"") in DANGLING:
            words.pop()
        return words

    used = used_titles or []
    opener = lambda t: _opener(t, streamer)
    limit = 70 if streamer else 55
    fallback = "" if PROFANITY.search(fallback_title or "") else scrub(fallback_title).lower()  # scrubbed profanity leaves "what the ?"

    title = scrub(c.get("title", "")) or fallback or f"{streamer} on GTA 6"
    if streamer and streamer.lower() not in title.lower():
        title = f"{streamer}: {title}"
    elif PLAYER_VOICE.match(title) and "watch" not in title.lower():
        title = f"watching {streamer.split()[0].lower()}: {title}"
    if len(title) > limit:
        title = title[:limit].rsplit(" ", 1)[0]
    if fallback and (any(opener(title) == opener(t) for t in used)):
        title = fallback[:55].rsplit(" ", 1)[0] if len(fallback) > 55 else fallback  # model kept repeating itself
        if streamer and streamer.lower() not in title.lower():
            title = f"{streamer}: {title}"

    hook_words = trim_words(scrub(c.get("hook", "")).split(), 6)
    hook = " ".join(hook_words)
    if not 3 <= len(hook_words) <= 6 or (PLAYER_VOICE.match(hook) and "watch" not in hook.lower()) or hook.lower().startswith("watching"):
        hook = " ".join(trim_words((fallback or title).split(), 6))  # rebuild from the pick's own title

    tags = [t if t.startswith("#") else f"#{t}" for t in (c.get("hashtags") or [])]
    for t in ["#GTA6", "#GTAVI"]:
        if len(tags) >= 2:
            break
        if t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    keywords = c.get("keywords") or [streamer, "GTA 6", f"{streamer} GTA 6", "GTA 6 clips"]
    desc = scrub(c.get("description", "")) or f"{streamer} on stream. What would you have done?"
    if not names_streamer(desc, streamer):
        desc = f"{streamer} on stream: {desc}"
    return {**c, "title": title, "hook": hook, "hashtags": tags[:4], "keywords": keywords, "description": desc}


def _prompt(copy_style: str, streamer: str, source_title: str, excerpt: str, reason: str, used_titles: list[str], used_angles: list[str], issues: list[str], voice: Optional[str] = None) -> str:
    fix = ("\n# FIX THESE PROBLEMS FROM YOUR LAST ATTEMPT\n- " + "\n- ".join(issues) + "\n") if issues else ""
    if voice:  # a strategy with its own voice (e.g. Chilled Clips): no streamer framing, no GTA-only angles
        return f"""{copy_style}

# VOICE (overrides the guide where they conflict)
{voice}

# THIS CLIP
From the video: "{source_title}"
What is said in it (auto-transcribed; may contain errors and profanity, which you must not repeat):
\"\"\"{excerpt}\"\"\"
Why it was picked: {reason}

# TASK
Write ONE set for this moment. Titles already used for this video (do not start with the same first two words): {used_titles or "none"}
No profanity or slurs anywhere.{fix}
Return ONLY this JSON object:
{{"angle": "<what makes the moment land>", "hook": "<3-6 words>", "title": "<max 55 characters>", "description": "<1-2 short lines about the moment>", "hashtags": ["<2-4 tags>"], "keywords": ["<5-10 search phrases>"]}}"""
    return f"""{copy_style}

# FORMAT (overrides the guide wherever they conflict)
This clip shows {streamer} playing live on stream, not the uploader. Viewers find these clips by searching
"{streamer}" plus the game, so write for search, not for mood:
- title: "{streamer} <the one specific thing he does or reacts to> In <game>", Title Case, then 1-2 emoji.
  Max 70 characters. Never first person, never a lowercase mood line, never a quote from the transcript.
- description: the first sentence says plainly who did what in which game, and makes sense to someone who has
  not seen the clip. One more short line at most. No question needed.
- hashtags: 2-4, only the game and the specific topic. Not {streamer}'s own tag or #Shorts (added automatically),
  nothing generic (#GamerLife, #GamingNostalgia, console names).
- hook: 3-6 words shown on screen in the first second; it must be about this exact moment.
- Describe ONLY what the transcript below supports. If it doesn't show what happened, write about the reaction
  itself rather than inventing an event, a place or a vehicle.

# THIS CLIP
From the video: "{source_title}"
Name the game this video is actually about (GTA 6, GTA 3, GTA 5 RP, ...).
What is said in it (auto-transcribed; may contain errors and profanity, which you must not repeat):
\"\"\"{excerpt}\"\"\"
Picker's note (a vague hint; do not title the clip from it): {reason}
Build the title from the most specific thing said above: what is named, called out, found or goes wrong.

# TASK
Write ONE set. Titles already used for this video (describe a different event than these): {used_titles or "none"}
No profanity or slurs anywhere.{fix}
Return ONLY this JSON object:
{{"angle": "<the event in 3-5 words>", "hook": "<3-6 words>", "title": "<max 70 characters>", "description": "<1-2 short lines, first one factual>", "hashtags": ["<2-4 tags>"], "keywords": ["<5-10 search phrases>"]}}"""


def _parse(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {}
    if not isinstance(d, dict):
        return {}
    def dedupe(items):
        seen, out = set(), []
        for x in items:
            if x and x.lower() not in seen:
                seen.add(x.lower())
                out.append(x)
        return out

    raw_tags = d.get("hashtags") if isinstance(d.get("hashtags"), list) else [d.get("hashtags") or ""]
    # models often return all tags as one string; split every item on spaces/commas
    # "#GTA 6" is one tag, not "#GTA" and "#6": only a comma or the next "#" starts a new tag
    d["hashtags"] = dedupe(["#" + re.sub(r"[\s#]", "", t) for x in raw_tags for t in re.split(r",|\s+(?=#)", str(x)) if t.strip("# ")])
    raw_kw = d.get("keywords") if isinstance(d.get("keywords"), list) else str(d.get("keywords") or "").split(",")
    d["keywords"] = dedupe([str(x).strip() for x in raw_kw if str(x).strip()])
    for k in ("hook", "title", "description", "angle"):
        d[k] = str(d.get(k) or "").strip()
    return d


async def write_copy(*, copy_style: str, streamer: str, excerpt: str, reason: str,
                     used_titles: list[str], used_angles: list[str], source_title: str = "",
                     fallback_title: str = "", voice: Optional[str] = None) -> Optional[dict]:
    """One model attempt, one retry with the rule violations listed, then repair. None if the model gave nothing usable."""
    provider = await settings_mod.get_setting("llm_provider") or "openai"
    api_key = await settings_mod.get_setting("llm_api_key") or ""
    model = await settings_mod.get_setting("llm_model") or ""
    issues: list[str] = []
    best: dict = {}
    best_n = 10**6
    for _ in range(2):
        raw = await llm._call_provider_with_retry(provider, api_key, model,
                                                   _prompt(copy_style, streamer, source_title, excerpt, reason, used_titles, used_angles, issues, voice))
        c = _parse(raw)
        if not c:
            continue
        issues = problems(c, used_titles, streamer, guide_quotes(copy_style))
        if len(issues) < best_n:
            best, best_n = c, len(issues)
        if not issues:
            return c
        logger.info("Copy for %s needs fixes: %s", streamer, issues)
    return repair(best, streamer, used_titles, fallback_title) if best else None


def hook_drawtext(hook: str, seconds: float = 1.5, banner: bool = False) -> tuple[str, str]:
    """(drawtext filter, its text file). The caller deletes the file once ffmpeg has run.
    banner: keep it on screen the whole clip as a white bar on the facecam/gameplay seam (y=810), so a viewer
    scrolling past at any second reads what the clip is about."""
    words, lines, line = hook.split(), [], ""
    for w in words:  # wrap at ~20 chars: fontsize 76 on a 1080-wide frame
        if line and len(line) + 1 + len(w) > 20:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
        tf.write("\n".join(lines))  # textfile= sidesteps drawtext's escaping rules for quotes/colons
    if banner:
        return (f"drawtext=fontfile='{FONT}':textfile='{tf.name}':fontsize=66:fontcolor=black:line_spacing=10:"
                f"box=1:boxcolor=white@0.96:boxborderw=22:x=(w-text_w)/2:y=810-text_h/2"), tf.name
    return (f"drawtext=fontfile='{FONT}':textfile='{tf.name}':fontsize=76:fontcolor=white:line_spacing=10:"
            f"box=1:boxcolor=black@0.72:boxborderw=26:x=(w-text_w)/2:y=860:enable='between(t,0,{seconds})'"), tf.name


def burn_hook(video_path: str, hook: str, seconds: float = 1.5) -> None:
    """Overlay the hook for the clip's first `seconds`, centred just below the facecam panel."""
    words, lines, line = hook.split(), [], ""
    for w in words:  # wrap at ~20 chars: fontsize 76 on a 1080-wide frame
        if line and len(line) + 1 + len(w) > 20:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
        tf.write("\n".join(lines))  # textfile= sidesteps drawtext's escaping rules for quotes/colons
    out = video_path[:-4] + ".hook.mp4"
    vf = (f"drawtext=fontfile='{FONT}':textfile='{tf.name}':fontsize=76:fontcolor=white:line_spacing=10:"
          f"box=1:boxcolor=black@0.72:boxborderw=26:x=(w-text_w)/2:y=860:enable='between(t,0,{seconds})'")
    try:
        r = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", video_path, "-vf", vf, "-c:a", "copy", out], capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"Hook overlay failed: {r.stderr[-400:]}")
        os.replace(out, video_path)
    finally:
        os.unlink(tf.name)
        if os.path.exists(out):
            os.remove(out)

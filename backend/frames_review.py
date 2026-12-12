"""
frames_review.py — a local vision model looks at frames of a finished vertical video and reports visible problems.

qa.py measures what can be measured; this covers what only eyes catch: text cut off or overflowing the frame, overlapping
or unreadable text, faces cropped by the frame, leftover stream UI (chat, counters), blur or empty frames.
It is advisory (a model can miss or invent things): findings carry the frame time so a person can look.

    python frames_review.py video.mp4 [--every 2] [--captions captions.txt] [--model qwen3-vl:8b]   -> JSON on stdout
    python frames_review.py --selftest                                     -> exits 1 if the model misses a planted defect
Needs Ollama with a vision model (`ollama pull qwen3-vl:8b`).
"""
import argparse
import base64
import glob
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from typing import Optional

import httpx

import ffbin  # type: ignore

MODEL = "qwen3-vl:8b"
logger = logging.getLogger(__name__)
EDGE = 0.06  # strip height as a share of the frame
EDGE_PROMPT = ("This is a thin strip cut from the top or bottom edge of a video frame. Write out any letters you can actually see in it, "
               "exactly as they appear, including partial ones. Write an empty string if there are none.")
EDGE_SCHEMA = {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}}
TYPES = ["text_cut_off", "text_overlap", "text_unreadable", "face_cropped", "stream_ui", "blurry", "empty_frame", "other"]
SCHEMA = {"type": "object", "required": ["issues"], "properties": {"issues": {"type": "array", "items": {
    "type": "object", "required": ["type", "severity", "detail"], "properties": {
        "type": {"type": "string", "enum": TYPES},
        "severity": {"type": "string", "enum": ["fail", "warn"]},
        "detail": {"type": "string"}}}}}}
PROMPT = """You are checking one frame of a vertical short video before it is published. Report only problems you can actually see:
- text_cut_off: any caption or title whose letters run past the edge of the frame or are clipped (fail)
- text_overlap: two pieces of text drawn on top of each other (fail)
- text_unreadable: text too small, blurred or low-contrast to read on a phone (warn)
- face_cropped: a person's face cut by the frame edge so it is partly missing (warn)
- stream_ui: leftover livestream interface such as a chat box, viewer counter or donation alert (warn)
- blurry: the whole image is soft or smeared (warn)
- empty_frame: black or nearly blank frame (fail)
Most frames have no problems: then return {"issues": []}. Do not report style preferences."""


def frames(path: str, every: float, out_dir: str) -> list[tuple[float, str, str, str]]:
    """Frames at exactly 0, every, 2*every... (select, not fps=1/N, which samples mid-interval and skips the hook frame): a 540-wide frame for the whole-frame check, and
    full-resolution top and bottom strips (6% each) for the edge check."""
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-i", path, "-filter_complex",
                    f"select='isnan(prev_selected_t)+gte(t-prev_selected_t\\,{every})',split=3[a][b][c];[a]scale=540:-2[w];[b]crop=iw:ih*{EDGE}:0:0[t];[c]crop=iw:ih*{EDGE}:0:ih*{1 - EDGE}[u]",
                    "-fps_mode", "vfr", "-map", "[w]", "-q:v", "3", "-pix_fmt", "yuvj420p", f"{out_dir}/f%04d.jpg", "-fps_mode", "vfr", "-map", "[t]", "-q:v", "3", "-pix_fmt", "yuvj420p", f"{out_dir}/t%04d.jpg",
                    "-fps_mode", "vfr", "-map", "[u]", "-q:v", "3", "-pix_fmt", "yuvj420p", f"{out_dir}/b%04d.jpg"], check=True)
    n = len(glob.glob(f"{out_dir}/f*.jpg"))
    return [(i * every, *(f"{out_dir}/{k}{i + 1:04d}.jpg" for k in "ftb")) for i in range(n)]


def _chat(image_path: str, prompt: str, schema: dict, model: str) -> dict:
    img = base64.b64encode(open(image_path, "rb").read()).decode()
    r = httpx.post("http://localhost:11434/api/chat", timeout=300, json={
        "model": model, "stream": False, "think": False, "format": schema, "options": {"temperature": 0},
        "messages": [{"role": "user", "content": prompt, "images": [img]}]})
    r.raise_for_status()
    m = r.json()["message"]
    raw = m["content"] or m.get("thinking") or ""
    if not raw.strip():
        raise RuntimeError(f"{model} returned an empty reply for {image_path}")
    return json.loads(raw)  # ollama 0.34 + qwen3-vl: think=false with a schema answers in 'thinking'


def ask(image_path: str, model: str = MODEL) -> list[dict]:
    return _chat(image_path, PROMPT, SCHEMA, model).get("issues", [])


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z']+", text.lower()) if len(w) >= 3}


def edge(strip_path: str, side: str, captions: Optional[set[str]] = None, model: str = MODEL) -> list[dict]:
    """The whole-frame check misses text sliced by the top/bottom edge (an 8B model reads a clipped line as fine), so each
    edge strip gets one narrow question. Asking for the text itself, not yes/no, cut down invented text in plain strips.
    It can't tell our captions from game or menu text, so: edge text matching the video's caption words is a fail
    (a caption ran off the frame); any other edge text is a warning for a person to look at."""
    text = _chat(strip_path, EDGE_PROMPT, EDGE_SCHEMA, model).get("text", "").strip()
    if len(re.sub(r"[^A-Za-z]", "", text)) < 2:
        return []
    # ponytail: 2 shared words of 3+ letters ("the" + "and" can match; a one-word clipped line only warns). Fuzzy line matching if it misfires.
    hit = captions is not None and len(_words(text) & captions) >= 2
    return [{"type": "text_cut_off", "severity": "fail" if hit else "warn",
             "detail": f"{'caption' if hit else 'text'} at the {side} edge: {text[:80]!r}"}]


def review(path: str, every: float = 2.0, model: str = MODEL, captions: Optional[str] = None) -> dict:
    """captions: the video's caption/title text, if known; it turns edge text that matches a caption into a fail."""
    words = _words(captions) if captions else None
    with tempfile.TemporaryDirectory() as d:
        shots = frames(path, every, d)
        if not shots:
            return {"video": path, "model": model, "every_s": every, "frames": 0, "verdict": "error", "findings": []}
        found = [{"t": round(t, 1), **i} for t, p, top, bottom in shots
                 for i in ask(p, model) + edge(top, "top", words, model) + edge(bottom, "bottom", words, model)]
    return {"video": path, "model": model, "every_s": every, "frames": len(shots),
            "verdict": "fail" if any(f["severity"] == "fail" for f in found) else "warn" if found else "pass", "findings": found}


def available(model: str = MODEL) -> bool:
    try:
        return any(m["name"] == model for m in httpx.get("http://localhost:11434/api/tags", timeout=2).json().get("models", []))
    except Exception:
        return False


def ass_captions(ass_text: str) -> str:
    """The spoken words of an ASS file (Dialogue text, override tags and line breaks removed)."""
    return " ".join(re.sub(r"\{[^}]*\}|\\N", " ", l.split(",", 9)[-1]) for l in ass_text.splitlines() if l.startswith("Dialogue:"))


def qa_findings(path: str, ass_text: str = "", hook: Optional[str] = None) -> list[dict]:
    """For the post-render QA (api.py, next to qa.check): findings in qa.py's shape, or [] when switched off
    (FRAMES_REVIEW=0), when Ollama or the model is missing, or on any error. Advisory: it never stops a clip."""
    if os.getenv("FRAMES_REVIEW", "1") == "0" or not available():
        return []
    try:
        rep = review(path, captions=" ".join(x for x in (ass_captions(ass_text), hook or "") if x) or None)
    except Exception:
        logger.exception("Frame review failed for %s; the clip is kept without it", path)
        return []
    if rep["verdict"] == "error":
        return [{"level": "warn", "check": "frames", "message": "frame review saw no frames"}]
    return [{"level": f["severity"], "check": "frames", "message": f"{f['t']}s: {f['detail']}"} for f in rep["findings"]]


def selftest(model: str = MODEL) -> bool:
    """Planted defects the reviewer must catch: a caption off the right edge (whole-frame check) and a caption running off
    the bottom (edge check, the real failure of the first Okapi test render). A clean card must not get a fail."""
    font = "/System/Library/Fonts/Supplemental/Impact.ttf"
    draw = lambda text, x, y: f"drawtext=fontfile={font}:text='{text}':fontsize=74:fontcolor=white:borderw=6:line_spacing=8:x={x}:y={y}"
    cases = {"right": draw("THIS CAPTION IS WAY TOO LONG", 560, 1400),
             "bottom": draw("DAY ONE IS ALL REALISM\nTHE LIGHTING THE MAP\nTHE DETAIL THATS\nWHAT THE TRAILERS SOLD", "(w-text_w)/2", 1600),
             "clean": draw("SHORT TITLE", "(w-text_w)/2", 1400)}
    with tempfile.TemporaryDirectory() as d:
        filt = "[0:v]split=3[s0][s1][s2];" + ";".join(f"[s{n}]{v}[{k}]" for n, (k, v) in enumerate(cases.items()))
        subprocess.run([ffbin.ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "color=c=0x3b0f4f:s=1080x1920:r=25:d=2", "-filter_complex", "[0:v]noise=alls=40:allf=t[n];" + filt.replace("[0:v]", "[n]", 1),
                        *sum((["-map", f"[{k}]", "-pix_fmt", "yuv420p", f"{d}/{k}.mp4"] for k in cases), [])], check=True)
        got = {k: review(f"{d}/{k}.mp4", 2.0, model, captions="DAY ONE IS ALL REALISM THE LIGHTING THE MAP THE DETAIL THATS WHAT THE TRAILERS SOLD")["findings"] for k in cases}
    ok = (any(i["type"] == "text_cut_off" and i["severity"] == "fail" for i in got["right"])
          and any(i["severity"] == "fail" and i["detail"].startswith("caption at the bottom edge") for i in got["bottom"])
          and not any(i["severity"] == "fail" for i in got["clean"]))
    print(json.dumps({**got, "ok": ok}, indent=1))
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="?")
    ap.add_argument("--every", type=float, default=2.0)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--captions", help="file with the video's caption/title text (edge text matching it is a fail)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(0 if selftest(a.model) else 1)
    print(json.dumps(review(a.video, a.every, a.model, open(a.captions).read() if a.captions else None), indent=1, ensure_ascii=False))

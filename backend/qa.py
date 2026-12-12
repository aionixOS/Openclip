"""
qa.py — measurable checks on a finished Short, run right after the render.

What it measures (no model, no guessing):
  audio      integrated loudness, true peak, clipped samples
  sync       audio vs video stream length
  sfx        each planned sound is audible on its beat (energy rises within 150 ms), not louder than the dialogue,
             and not repeated from this channel's recent clips
  captions   characters per second, words per caption, too-short and overlapping captions (from the ASS file)
  framing    output size, black bars
  pacing     effects not crammed (beats per 10 s), nothing inside the hook, an opening that moves or talks
Whether an effect improves the moment is a human call: the review drawer shows these findings next to the clip,
and preview.py makes before/after side-by-sides for that judgement.
Levels: "fail" (broken output), "warn" (worth a look), "info".
"""
import json
import re
import subprocess
import sys
from typing import Optional

import numpy as np

import ffbin  # type: ignore
import render  # type: ignore

HOP = 0.01


def _audio(path: str, channels: int = 1) -> np.ndarray:
    raw = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-i", path, "-vn", "-ac", str(channels), "-ar", "48000", "-f", "f32le", "-"],
                         capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32)


def _env(x: np.ndarray) -> np.ndarray:
    n = int(48000 * HOP)
    f = x[: len(x) // n * n].reshape(-1, n) if len(x) >= n else np.zeros((1, n), np.float32)
    return 20 * np.log10(np.sqrt((f ** 2).mean(axis=1)) + 1e-6)


def loudness(path: str) -> tuple[Optional[float], Optional[float]]:
    err = subprocess.run([ffbin.ffmpeg(), "-v", "info", "-nostats", "-i", path, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    i = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    p = re.findall(r"Peak:\s+(-?[\d.]+|-inf) dBFS", err)
    return (float(i[-1]) if i else None), (float(p[-1]) if p and p[-1] != "-inf" else None)


def stream_len(path: str, sel: str) -> float:
    out = subprocess.run([ffbin.ffprobe(), "-v", "error", "-select_streams", sel, "-show_entries", "stream=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip().split("\n")[0]
    try:
        return float(out)
    except ValueError:
        return 0.0


def captions(ass_text: str) -> list[tuple[float, float, str]]:
    """Caption phrases as shown: karaoke styles repeat a phrase once per highlighted word, merged back into one span."""
    def secs(s):
        h, m, x = s.split(":")
        return int(h) * 3600 + int(m) * 60 + float(x)
    out = []
    for line in (ass_text or "").splitlines():
        if line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            out.append((secs(parts[1]), secs(parts[2]), " ".join(re.sub(r"\{[^}]*\}|\\N", " ", parts[9]).split())))
    merged: list = []
    for s, e, t in sorted(out):
        if merged and merged[-1][2] == t and s - merged[-1][1] < 0.05:
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]), t)
        else:
            merged.append((s, e, t))
    return merged


def check(path: str, info: dict, ass_text: str = "", lines: Optional[list] = None, recent: Optional[set] = None) -> dict:
    """info: render_clip's result (effects with clip times, keep ranges). lines: transcript lines in clip seconds."""
    found = []
    add = lambda level, chk, msg: found.append({"level": level, "check": chk, "message": msg})
    keep, fx = info.get("keep") or [], info.get("effects") or []
    freezes = [e for e in fx if e["type"] == "freeze" and render.map_time(e["t"], keep) is not None]
    out_t = lambda t: (lambda o: None if o is None else render.shift_for_freezes(o, keep, freezes))(render.map_time(t, keep))

    # audio
    x = _audio(path)
    lufs, peak = loudness(path)
    st = _audio(path, 2)  # per channel: a mono downmix of correlated channels can exceed 1.0 without any clipping
    clipped = float(np.mean(np.abs(st) >= 0.999)) if len(st) else 0.0
    if lufs is not None and not -16.5 <= lufs <= -11.5:
        add("warn", "audio", f"loudness {lufs:.1f} LUFS: Shorts sit around -14")
    if peak is not None and peak > -0.5:
        add("warn", "audio", f"true peak {peak:.1f} dBFS: risk of distortion after YouTube's transcode")
    if clipped > 0.0005:
        add("fail", "audio", f"{clipped * 100:.2f}% of samples clipped")
    env = _env(x)
    speech = float(np.percentile(env, 80)) if len(env) else -90.0
    k = 10  # 10 ms frames per 100 ms window
    env100 = 10 * np.log10(np.mean(10 ** (env[: len(env) // k * k].reshape(-1, k) / 10), axis=1)) if len(env) >= k else env
    speech100 = float(np.percentile(env100, 90)) if len(env100) else -90.0

    # sync
    v, a = stream_len(path, "v:0"), stream_len(path, "a:0")
    if v and a and abs(v - a) > 0.1:
        add("fail", "sync", f"audio is {a - v:+.2f}s longer than the video")

    # sound effects
    for e in fx:
        if e["type"] != "sfx":
            continue
        t = out_t(e["t"])
        if t is None:
            add("warn", "sfx", f"{e['name']} at {e['t']:.1f}s fell inside a removed stretch")
            continue
        i = int(t / HOP)
        before, hit = env[max(0, i - 40):max(1, i - 5)], env[i:i + 15]
        if len(hit) and len(before) and hit.max() - np.median(before) < 3:
            add("warn", "sfx", f"{e['name']} at {t:.1f}s is masked: no audible rise on its beat")
        loud = env100[int(t / 0.1):int(t / 0.1) + 4]  # like with like: 100 ms windows against the dialogue's 100 ms level
        if len(loud) and loud.max() > speech100 + 6:
            add("warn", "sfx", f"{e['name']} at {t:.1f}s is {loud.max() - speech100:.0f} dB over the dialogue")
        if e.get("asset") in (recent or set()):
            add("warn", "repeat", f"{e['asset']} was used on this channel in the last few clips")
    for e in fx:
        if e["type"] == "emoji" and recent and f"emoji:{e['name']}" in recent:
            add("info", "repeat", f"{e['name']} sticker was used on this channel recently")

    # captions
    caps = captions(ass_text)
    for (s, e_, txt), nxt in zip(caps, caps[1:] + [None]):
        d = e_ - s
        if d < 0.25:
            add("warn", "captions", f"'{txt}' at {s:.1f}s is on screen {d * 1000:.0f} ms: too short to read")
        elif len(txt) / d > 20:
            add("warn", "captions", f"'{txt}' at {s:.1f}s: {len(txt) / d:.0f} characters/s, faster than people read")
        if len(txt.split()) > 5:
            add("warn", "captions", f"'{txt}' at {s:.1f}s has {len(txt.split())} words: Shorts captions read best at 1-4")
        if nxt and nxt[0] < e_ - 0.05:
            add("warn", "captions", f"captions overlap at {nxt[0]:.1f}s")

    # framing
    w, h, _ = render.probe(path)
    if (w, h) != (1080, 1920):
        add("fail", "framing", f"output is {w}x{h}, not 1080x1920")
    crop = re.findall(r"crop=(\d+):(\d+):\d+:\d+", subprocess.run(
        [ffbin.ffmpeg(), "-v", "info", "-i", path, "-vf", "fps=2,cropdetect=limit=24:round=2", "-f", "null", "-"], capture_output=True, text=True).stderr)
    if crop:
        cw, ch = map(int, crop[-1])
        if cw < w * 0.96 or ch < h * 0.96:
            add("warn", "framing", f"black bars: picture content is {cw}x{ch} of {w}x{h}")

    # pacing
    beats = sorted({round(e["t"], 1) for e in fx})
    if beats and beats[0] < 1.5:
        add("warn", "pacing", f"an effect at {beats[0]:.1f}s sits on the hook")
    dur = v or a
    if dur and len(beats) / dur * 10 > 2.2:
        add("warn", "pacing", f"{len(beats)} effect beats in {dur:.0f}s: crowded")
    opening_talk = any(l["start"] < 1.5 for l in lines or [])
    if not opening_talk and len(env) > 150 and env[:150].max() < speech - 10:
        add("warn", "opening", "the first 1.5s is quiet and nobody speaks: the opening may not hold attention")
    if len(env) > 60 and env[-60:].max() < speech - 25:
        add("info", "ending", "the last 0.6s is near-silent: consider ending on the payoff")

    return {"ok": not any(f["level"] == "fail" for f in found), "findings": found,
            "metrics": {"lufs": lufs, "true_peak": peak, "clipped_pct": round(clipped * 100, 3), "av_diff_s": round(a - v, 3) if v and a else None,
                        "captions": len(caps), "effects": len(fx), "beats": len(beats)}}


if __name__ == "__main__":
    info = json.load(open(sys.argv[2])) if len(sys.argv) > 2 else {}
    print(json.dumps(check(sys.argv[1], info, info.get("ass_text", "")), indent=1))

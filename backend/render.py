"""
render.py — one ffmpeg pass from the source video to the finished Short.

The legacy path cuts with stream copy, which snaps to a keyframe, then does four full re-encodes:
reframe, captions, hook and dead-air trim. This module plans everything first and encodes once:

  video: fps=<source> (constant frame rate, so setpts after select is exact)
         -> layout (facecam stack | blur fit)
         -> captions (ASS, clip-relative times)
         -> hook drawtext (0-1.5s)
         -> dead-air select + setpts
  audio: aselect + asetpts (the same keep ranges) -> SFX (cue times mapped through the cuts) -> loudnorm -14 LUFS

Captions and the hook are drawn before the cut, so they stay attached to the frames they belong to.
Silence is measured on the source's audio only (fast, nothing re-encoded).
Encoder ladder: h264_videotoolbox (hardware), then libx264, then the caller's legacy path.
Dynamic zoom (the no-facecam fallback for streamer clips) stays on the legacy path; render_clip
returns None for it.
"""
import io
import logging
import os
import subprocess
import time
from typing import Optional

from PIL import Image

import captioner  # type: ignore
import copywriter  # type: ignore
import ffbin  # type: ignore
import reframer  # type: ignore
import shorts  # type: ignore

logger = logging.getLogger(__name__)

ENCODERS = {
    # q:v is VideoToolbox's constant-quality mode (Apple Silicon); value picked by the benchmark
    "h264_videotoolbox": ["-c:v", "h264_videotoolbox", "-q:v", os.getenv("VT_QUALITY", "55"), "-profile:v", "high", "-allow_sw", "0"],
    "hevc_videotoolbox": ["-c:v", "hevc_videotoolbox", "-q:v", os.getenv("VT_QUALITY", "55"), "-tag:v", "hvc1", "-allow_sw", "0"],
    "libx264": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"],
}
RENDERER = os.getenv("RENDERER", "single")  # benchmarked: ~4-9x faster than legacy, higher VMAF
LADDER = [os.getenv("RENDER_ENCODER", "h264_videotoolbox"), "libx264"]


def probe(source: str) -> tuple[int, int, float]:
    out = subprocess.run([ffbin.ffprobe(), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                          "-of", "csv=p=0", source], capture_output=True, text=True).stdout.strip().split(",")
    num, den = (out[2].split("/") + ["1"])[:2]
    return int(out[0]), int(out[1]), float(num) / float(den or 1)


def sample_frames(source: str, start: float, dur: float) -> list[Image.Image]:
    """1 fps frames of exactly [start, start+dur] (accurate seek), for facecam detection."""
    raw = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", source, "-vf", "fps=1",
                          "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"], capture_output=True).stdout
    frames, i = [], 0
    while (i := raw.find(b"\xff\xd8", i)) != -1 and (j := raw.find(b"\xff\xd9", i)) != -1:
        try:
            frames.append(Image.open(io.BytesIO(raw[i:j + 2])))
        except Exception:
            pass
        i = j + 2
    return frames


def layout_filter(layout: str, source: str, start: float, dur: float, w: int, h: int) -> Optional[tuple[str, str, int]]:
    """(filter, layout_mode, face_count), or None when only the legacy path can do it (dynamic zoom)."""
    if layout == "blur_fit":
        return reframer.blur_fit_graph(), "blur_fit", 0
    cam = reframer._find_facecam(sample_frames(source, start, dur))
    if cam:
        return reframer.facecam_graph(w, h, cam), "facecam_stacked", 1
    return None


def map_time(t: float, keep: list[tuple[float, float]]) -> Optional[float]:
    """Source-clip time -> output time after the cuts; None if t falls in a removed stretch."""
    out = 0.0
    for a, b in keep:
        if a <= t <= b:
            return out + (t - a)
        out += b - a
    return None


def snap_ranges(keep: list[tuple[float, float]], fps: float, dur: float) -> list[tuple[float, float]]:
    """Move range edges onto video frame boundaries so audio and video pieces have identical lengths."""
    f = lambda t: round(t * fps) / fps
    out = [(f(a), min(f(b), f(dur))) for a, b in keep]
    return [(a, b) for a, b in out if b - a >= 1 / fps]


def plan_audio(source: str, start: float, dur: float, hook: bool, sfx: bool, min_silence: float, fps: float = 30.0) -> tuple[list, list]:
    """Keep ranges (from silence in the source audio) and SFX cues (file, output seconds)."""
    keep = [(0.0, dur)]
    if min_silence:
        sil = shorts.silences_in(source, start, dur, min_silence)
        cand = snap_ranges(shorts.keep_ranges(sil, dur), fps, dur)
        if dur - sum(b - a for a, b in cand) >= 0.3:
            keep = cand
    cues = []
    if sfx:
        if hook:
            cues.append(("whoosh_in.wav", shorts.HOOK_SECONDS - 0.45))  # inside the protected hook, never cut
        peak = shorts.loudest_peak(shorts.rms_envelope(source, start, dur), 0.1, skip=shorts.HOOK_SECONDS + 0.5)
        if peak is not None and (t := map_time(peak, keep)) is not None:
            cues.append(("stamp.wav", max(0.0, t - 0.03)))
    return keep, cues


def pieces_of(keep: list[tuple[float, float]], freezes: list[dict]) -> list[tuple]:
    """Kept ranges, split where a freeze goes: ("range", a, b) and ("freeze", t, d), in output order."""
    out = []
    for a, b in keep:
        for f in sorted((f for f in freezes if a < f["t"] < b), key=lambda f: f["t"]):
            out.append(("range", a, f["t"]))
            out.append(("freeze", f["t"], f["d"]))
            a = f["t"]
        out.append(("range", a, b))
    return out


def shift_for_freezes(out_t: float, keep: list, freezes: list[dict]) -> float:
    """Output time once freezes are inserted: every freeze that starts before this moment pushes it later."""
    return out_t + sum(f["d"] for f in freezes if (ft := map_time(f["t"], keep)) is not None and ft <= out_t)


def build_command(source: str, start: float, dur: float, fps: float, layout: str, ass: Optional[str], hook_vf: Optional[str],
                  keep: list, cues: list, encoder: str, out: str, fx: Optional[list] = None) -> list[str]:
    """
    cues: [(sfx file, output seconds before freezes)]. fx: validated effects (effects.validate), clip-relative times.
    Overlays (zoom, emoji, insert) are drawn before the cuts so they stay on their frames; freezes become pieces.
    """
    fx = fx or []
    freezes = [e for e in fx if e["type"] == "freeze" and map_time(e["t"], keep) is not None]
    inputs = ["-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", source]
    extra: list[str] = []  # filter chains for extra inputs

    def add_input(*args: str) -> int:
        inputs.extend(args)
        return sum(1 for x in inputs if x == "-i") - 1

    v = f"[0:v]fps={fps:.6g},{layout}"
    if ass:
        v += f",ass='{ass.replace(chr(92), '/').replace(':', chr(92) + ':')}'"
    if hook_vf:
        v += f",{hook_vf}"
    v += "[b0];"
    cur = 0
    for i, e in enumerate(e for e in fx if e["type"] in ("zoom", "emoji", "insert")):
        a0, a1 = e["t"], e["t"] + e.get("d", 1.2)
        en = f"enable='between(t,{a0:.3f},{a1:.3f})'"
        if e["type"] == "zoom":  # punch-in: a 1.18x crop of the same frame laid over it for the window
            v += f"[b{cur}]split[zm{i}][zs{i}];[zs{i}]crop=iw/1.18:ih/1.18,scale=1080:1920,setsar=1[zz{i}];[zm{i}][zz{i}]overlay=0:0:{en}[b{cur + 1}];"
        elif e["type"] == "emoji":
            k = add_input("-loop", "1", "-t", f"{dur:.3f}", "-i", e["png"])
            v += f"[b{cur}][{k}:v]overlay=x=(W-w)/2:y=1150:{en}[b{cur + 1}];"
        else:  # licensed reaction insert: picture-in-picture, its own sound mixed in below
            k = add_input("-i", e["file"])
            v += f"[{k}:v]scale=720:-2,setpts=PTS-STARTPTS+{a0:.3f}/TB[ins{i}];[b{cur}][ins{i}]overlay=x=(W-w)/2:y=(H-h)/2:eof_action=pass:{en}[b{cur + 1}];"
            ot = map_time(a0, keep)
            if ot is not None:
                extra.append(f"[{k}:a]adelay={int(shift_for_freezes(ot, keep, freezes) * 1000)}:all=1")
        cur += 1
    pcs = pieces_of(keep, freezes)
    if len(pcs) > 1 or keep != [(0.0, dur)]:
        # One trim/atrim pair per piece, joined by concat. Range edges sit on frame boundaries (plan_audio), so each
        # video piece and its audio piece are the same length and no drift builds up across cuts. (select/aselect
        # drifted: aselect keeps whole ~21ms audio frames, select whole 33ms video frames.)
        n = len(pcs)
        v += f"[b{cur}]split={n}" + "".join(f"[vs{i}]" for i in range(n)) + ";"
        v += "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=" + str(n) + "".join(f"[as{i}]" for i in range(n)) + ";"
        for i, pc in enumerate(pcs):
            if pc[0] == "range":
                v += f"[vs{i}]trim=start={pc[1]:.6f}:end={pc[2]:.6f},setpts=PTS-STARTPTS[vk{i}];"
                v += f"[as{i}]atrim=start={pc[1]:.6f}:end={pc[2]:.6f},asetpts=PTS-STARTPTS[ak{i}];"
            else:  # freeze: hold one frame for d seconds over silence (the sfx on it is mixed in below)
                t, d = pc[1], pc[2]
                v += f"[vs{i}]trim=start={t:.6f}:end={t + 1 / fps:.6f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={d - 1 / fps:.6f}[vk{i}];"
                v += f"[as{i}]atrim=start=0:end={d:.6f},volume=0,asetpts=PTS-STARTPTS[ak{i}];"
        v += "".join(f"[vk{i}][ak{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[vc][ac];[vc]format=yuv420p[v]"
        a = "[ac]anull"
    else:
        v += f"[b{cur}]format=yuv420p[v]"
        a = "[0:a]aformat=sample_rates=48000:channel_layouts=stereo"
    allcues = [(os.path.join(shorts.SFX_DIR, f), shift_for_freezes(at, keep, freezes)) for f, at in cues]
    for e in fx:
        if e["type"] == "sfx" and (ot := map_time(e["t"], keep)) is not None:
            allcues.append((os.path.join(shorts.SFX_DIR, f"{e['name']}.wav"), shift_for_freezes(ot, keep, freezes)))
    mixes = []
    for f, at in allcues:
        k = add_input("-i", f)
        extra.append(f"[{k}:a]adelay={int(max(0.0, at) * 1000)}:all=1")
    if extra:
        a += "[a0];"
        for j, chain in enumerate(extra):
            a += f"{chain}[s{j}];"
            mixes.append(f"[s{j}]")
        a += "[a0]" + "".join(mixes) + f"amix=inputs={len(mixes) + 1}:normalize=0:duration=first,"
    else:
        a += ","
    a += "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"
    return [ffbin.ffmpeg(), "-v", "error", "-y", *inputs, "-filter_complex", f"{v};{a}", "-map", "[v]", "-map", "[a]",
            *ENCODERS.get(encoder, ["-c:v", encoder]), "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out]


def render_clip(source: str, start: float, end: float, out: str, *, layout: str, transcript: list[dict],
                caption_style: Optional[str], hook: Optional[str], sfx: bool, min_silence: float,
                encoders: Optional[list[str]] = None, effects: Optional[list[dict]] = None) -> Optional[dict]:
    """
    Render [start, end] of source to out in one encode. Returns what was done, or None when the
    layout needs the legacy path. Raises if every encoder fails (the caller then uses the legacy path).
    """
    dur = end - start
    w, h, fps = probe(source)
    lay = layout_filter(layout, source, start, dur, w, h)
    if lay is None:
        return None
    graph, layout_mode, face_count = lay
    ass = out[:-4] + ".ass"
    has_ass = bool(caption_style and caption_style != "none" and captioner.write_ass(transcript, start, end, caption_style, ass))
    hook_vf, hook_file = copywriter.hook_drawtext(hook) if hook else (None, None)
    keep, cues = plan_audio(source, start, dur, bool(hook), sfx, min_silence, fps)
    fx = []
    for e in effects or []:  # attach the asset each effect needs
        if e["type"] == "emoji":
            import effects as fxmod  # type: ignore
            e = {**e, "png": fxmod.emoji_png(e["name"])}
        elif e["type"] == "insert":
            import effects as fxmod  # type: ignore
            r = next((r for r in fxmod.reactions() if r["name"] == e["name"]), None)
            if not r:
                continue
            e = {**e, "file": os.path.join(os.path.dirname(fxmod.REACTIONS), r["file"]), "d": float(r.get("duration", 1.5))}
        fx.append(e)
    errors = []
    try:
        for enc in encoders or LADDER:
            t0 = time.time()
            r = subprocess.run(build_command(source, start, dur, fps, graph, ass if has_ass else None, hook_vf, keep, cues, enc, out, fx),
                               capture_output=True, text=True)
            if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
                return {"layout_mode": layout_mode, "face_count": face_count, "encoder": enc, "seconds": round(time.time() - t0, 2),
                        "removed_s": round(dur - sum(b - a for a, b in keep), 2), "sfx": [f for f, _ in cues],
                        "captions": has_ass, "keep": keep, "effects": [{k: v for k, v in e.items() if k not in ("png", "file")} for e in fx]}
            errors.append(f"{enc}: {r.stderr.strip()[-300:]}")
            logger.warning("Render with %s failed, trying the next encoder: %s", enc, r.stderr.strip()[-300:])
        raise RuntimeError("all encoders failed: " + " | ".join(errors))
    finally:
        for f in (ass, hook_file):
            if f and os.path.exists(f):
                os.remove(f)

"""
shorts.py — shapes a picked moment into a Short. Runs after the LLM picks moments and before reframing.

- Reference profile: the most-viewed Shorts from each source channel, filtered by its title filter.
  Each one is analysed by Creative Studio's analyzer (reelmimic's video-clone analyze.py) for length,
  cut rhythm and hook timing. Only the numbers are kept; the footage itself is never reused.
- fit_window: trims each pick to the niche's typical length. The loudest reaction lands about 65% of
  the way in (build-up, then hit, then a short tail).
- snap_edges: moves the start and end to speech-segment boundaries so no clip starts or ends
  mid-sentence. This is Creative Studio's shorts.ts edge rule, applied to the Whisper transcript.
- tighten: removes dead air (silence of 0.6s or more) after the hook.
- add_sfx / audio_note: mixes in original procedural SFX, and flags gameplay-heavy clips for a
  trending sound added natively in YouTube.

Everything here is best-effort. On any failure the caller keeps the clip exactly as it was rendered.
"""
import json
import logging
import os
import re
import shutil
import statistics
import subprocess
import tempfile
from datetime import datetime
from typing import Optional

import numpy as np

import ffbin  # type: ignore

logger = logging.getLogger(__name__)

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SFX_DIR = os.path.join(ROOT, "assets", "sfx")
REELMIMIC = os.path.expanduser(os.getenv("REELMIMIC_DIR", "~/personal/tools/reelmimic"))
ANALYZE = os.path.join(REELMIMIC, ".claude/skills/video-clone/scripts/analyze.py")
YTDLP = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "bin", "yt-dlp")
HOOK_SECONDS = 1.5


# ---------------------------------------------------------------------------
# Window shaping (pure, given the audio envelope)
# ---------------------------------------------------------------------------

def target_length(profile: Optional[dict]) -> float:
    """Length to cut to. Comes from the reference median, kept inside 12-25s: the top streamer clips run 7-26s."""
    if not profile or not profile.get("samples"):
        return 20.0
    return float(min(25.0, max(12.0, profile["median_duration"])))


def place_window(start: float, end: float, peak: Optional[float], length: float) -> tuple[float, float]:
    """Cut [start, end] down to `length`, putting `peak` (absolute seconds) at about 65% of the window."""
    if end - start <= length:
        return start, end
    centre = peak if peak is not None else start + (end - start) * 0.4  # the padding put the moment around 40%
    s = min(max(start, centre - length * 0.65), end - length)
    return s, s + length


def snap_edges(start: float, end: float, segments: list[dict], video_duration: float, reach: float = 2.5) -> tuple[float, float]:
    """Start on a segment start; end on a segment end, preferring one that ends a sentence. Idempotent."""
    starts = [g["start"] for g in segments if abs(g["start"] - start) <= reach]
    ends = [g for g in segments if abs(g["end"] - (end - 0.25)) <= reach]
    terminal = [g["end"] for g in ends if (g.get("text") or "").rstrip().endswith((".", "!", "?"))]
    pool = terminal or [g["end"] for g in ends]
    s = min(starts, key=lambda t: abs(t - start)) if starts else start
    e = min(min(pool, key=lambda t: abs(t - (end - 0.25))) + 0.25, video_duration) if pool else end
    return (s, e) if e - s >= 5 else (start, end)


def loudest_peak(rms_db: np.ndarray, hop: float, skip: float = 0.0, margin_db: float = 12.0) -> Optional[float]:
    """Time of the loudest 100ms after `skip`, if it stands `margin_db` above the median (a real reaction spike)."""
    i0 = int(skip / hop)
    if len(rms_db) <= i0 + 1:
        return None
    i = i0 + int(np.argmax(rms_db[i0:]))
    return i * hop if rms_db[i] - float(np.median(rms_db)) >= margin_db else None


def audio_note(segments: list[dict], start: float, end: float) -> Optional[str]:
    """Flag clips that are mostly gameplay audio: they have room for a trending sound added in the YouTube app."""
    talk = sum(max(0.0, min(g["end"], end) - max(g["start"], start)) for g in segments)
    if talk / max(end - start, 1e-6) < 0.45:
        return ("Mostly gameplay audio: consider adding a trending sound in the YouTube app at low volume. "
                "No music is embedded in the file.")
    return None


# ---------------------------------------------------------------------------
# Audio helpers (ffmpeg)
# ---------------------------------------------------------------------------

def rms_envelope(path: str, start: float = 0.0, duration: Optional[float] = None, hop: float = 0.1) -> np.ndarray:
    sr = 8000
    cmd = [ffbin.ffmpeg(), "-v", "error", "-ss", str(start)] + (["-t", str(duration)] if duration else []) + \
          ["-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    pcm = np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, dtype=np.int16).astype(np.float32) / 32768
    n = int(sr * hop)
    frames = pcm[: len(pcm) // n * n].reshape(-1, n) if len(pcm) >= n else np.zeros((1, n), np.float32)
    return 20 * np.log10(np.sqrt((frames ** 2).mean(axis=1)) + 1e-6)


def fit_window(source: str, s: dict, segments: list[dict], video_duration: float, length: float) -> dict:
    """The pick, trimmed around its reaction peak and snapped to speech. Never raises."""
    try:
        peak = None
        if s["end"] - s["start"] > length:
            env = rms_envelope(source, s["start"], s["end"] - s["start"])
            p = loudest_peak(env, 0.1, margin_db=8.0)
            peak = s["start"] + p if p is not None else None
        a, b = place_window(s["start"], s["end"], peak, length)
        a, b = snap_edges(a, b, segments, video_duration)
        return {**s, "start": round(a, 2), "end": round(b, 2)}
    except Exception:
        logger.exception("fit_window failed; keeping the pick as is")
        return s


def silences(path: str, min_silence: float = 0.6, noise_db: int = -35) -> list[tuple[float, float]]:
    err = subprocess.run([ffbin.ffmpeg(), "-v", "info", "-i", path, "-af", f"silencedetect=noise={noise_db}dB:d={min_silence}",
                          "-f", "null", "-"], capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    return list(zip(starts, ends))


def silences_in(source: str, start: float, dur: float, min_silence: float, noise_db: int = -35) -> list[tuple[float, float]]:
    """Silences of [start, start+dur] of the source, clip-relative, from its audio alone (no video decode)."""
    err = subprocess.run([ffbin.ffmpeg(), "-v", "info", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", source, "-vn",
                          "-af", f"silencedetect=noise={noise_db}dB:d={min_silence}", "-f", "null", "-"], capture_output=True, text=True).stderr
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", err)]
    if len(starts) > len(ends):  # silence running to the end of the clip
        ends.append(dur)
    return list(zip(starts, ends))


def keep_ranges(sil: list[tuple[float, float]], duration: float, protect: float = HOOK_SECONDS, pad: float = 0.15) -> list[tuple[float, float]]:
    """Ranges to keep once silences are cut, leaving `pad` of air at each cut and never cutting inside the hook."""
    keep, cur = [], 0.0
    for a, b in sil:
        a, b = max(a + pad, protect), b - pad
        if b - a < 0.3:
            continue
        keep.append((cur, a))
        cur = b
    keep.append((cur, duration))
    return [(a, b) for a, b in keep if b - a > 0.05]


def tighten(path: str, min_silence: float = 0.6) -> float:
    """Cut dead air in place. Returns seconds removed (0 when there was nothing to cut)."""
    dur = float(subprocess.run([ffbin.ffprobe(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                               capture_output=True, text=True).stdout.strip() or 0)
    keep = keep_ranges(silences(path, min_silence), dur)
    removed = dur - sum(b - a for a, b in keep)
    if removed < 0.3:
        return 0.0
    expr = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in keep)
    tmp = path[:-4] + ".tight.mp4"
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", path,
                    "-vf", f"select='{expr}',setpts=N/FRAME_RATE/TB", "-af", f"aselect='{expr}',asetpts=N/SR/TB",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k", tmp], check=True, capture_output=True)
    os.replace(tmp, path)
    return removed


def add_sfx(path: str, hook: bool) -> list[str]:
    """
    Mix original SFX under the clip's own audio and normalise to -14 LUFS (the Shorts playback level).
    The SFX sit at -22/-15 dBFS peak, well under speech, so dialogue and game audio stay intelligible.
    """
    cues = []  # (file, at_seconds)
    if hook:
        cues.append(("whoosh_in.wav", HOOK_SECONDS - 0.45))  # the whoosh ends as the hook leaves
    peak = loudest_peak(rms_envelope(path), 0.1, skip=HOOK_SECONDS + 0.5)
    if peak is not None:
        cues.append(("stamp.wav", max(0.0, peak - 0.03)))
    if not cues:
        return []
    inputs, chains = ["-i", path], []
    for k, (f, at) in enumerate(cues, start=1):
        inputs += ["-i", os.path.join(SFX_DIR, f)]
        chains.append(f"[{k}:a]adelay={int(at * 1000)}:all=1[s{k}]")
    mix = "".join(f"[s{k}]" for k in range(1, len(cues) + 1))
    graph = ";".join(chains) + f";[0:a]{mix}amix=inputs={len(cues) + 1}:normalize=0:duration=first,loudnorm=I=-14:TP=-1.5:LRA=11[a]"
    tmp = path[:-4] + ".sfx.mp4"
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", *inputs, "-filter_complex", graph, "-map", "0:v", "-map", "[a]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", tmp], check=True, capture_output=True)
    os.replace(tmp, path)
    return [f for f, _ in cues]


def polish(path: str, hook: bool, sfx: bool = True, min_silence: float = 0.6) -> dict:
    """Dead-air trim, then SFX (when the strategy wants them). A failure in a step leaves the file as it was before it."""
    out = {"removed_s": 0.0, "sfx": []}
    for step in ("tighten", "sfx") if sfx else ("tighten",):
        backup = path + ".bak"
        shutil.copy2(path, backup)
        try:
            if step == "tighten":
                out["removed_s"] = round(tighten(path, min_silence), 2)
            else:
                out["sfx"] = add_sfx(path, hook)
        except Exception:
            logger.exception("polish step %s failed; keeping the clip from before it", step)
            os.replace(backup, path)
        finally:
            if os.path.exists(backup):
                os.remove(backup)
    return out


# ---------------------------------------------------------------------------
# Reference profile (Creative Studio's analyzer on top niche Shorts)
# ---------------------------------------------------------------------------

def top_shorts(channel_url: str, title_filter: str = "", n: int = 3) -> list[dict]:
    url = channel_url.rstrip("/").removesuffix("/featured") + "/shorts"
    r = subprocess.run([YTDLP, "--flat-playlist", "-J", "--playlist-end", "60", "--js-runtimes", "node", url],
                       capture_output=True, text=True, timeout=120)
    entries = json.loads(r.stdout).get("entries", []) if r.returncode == 0 and r.stdout else []
    rx = re.compile(title_filter, re.I) if title_filter else None
    pool = [e for e in entries if e.get("view_count") and (not rx or rx.search(e.get("title") or ""))] or \
           [e for e in entries if e.get("view_count")]
    return sorted(pool, key=lambda e: -e["view_count"])[:n]


def analyze_short(entry: dict, work: str) -> Optional[dict]:
    """Download one Short (720p max) and run Creative Studio's analyzer on it. Only numbers are kept."""
    vid = entry["id"]
    src = os.path.join(work, f"{vid}.mp4")
    subprocess.run([YTDLP, "-q", "--js-runtimes", "node", "-f", "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]",
                    "--merge-output-format", "mp4", "-o", src, f"https://www.youtube.com/shorts/{vid}"], capture_output=True, timeout=300)
    if not os.path.exists(src):
        return None
    out = os.path.join(work, vid)
    home = os.path.join(work, "home")  # keeps reelmimic's cache out of the real home folder
    os.makedirs(home, exist_ok=True)
    subprocess.run([os.path.join(REELMIMIC, ".venv/bin/python"), "-I", ANALYZE, src, "--out", out],
                   capture_output=True, timeout=600, env={**os.environ, "HOME": home})
    rep_path = os.path.join(out, "report.json")
    if not os.path.exists(rep_path):
        return None
    rep = json.load(open(rep_path))
    shots = rep.get("shots") or []
    return {
        "id": vid, "title": entry.get("title"), "views": entry.get("view_count"),
        "duration": round(rep["video"]["duration"], 1),
        "mean_shot_s": (rep.get("pacing") or {}).get("mean_shot_s"),
        "first_cut_s": round(shots[0][1], 2) if shots else None,  # how long the opening shot (the hook) holds
    }


def build_profile(channels: list[dict], per_channel: int = 3) -> dict:
    work = tempfile.mkdtemp(prefix="openclip-ref-")
    try:
        samples = []
        for ch in channels:
            for e in top_shorts(ch["youtube_url"], ch.get("title_filter", ""), per_channel):
                try:
                    if (s := analyze_short(e, work)):
                        samples.append({**s, "channel": ch["name"]})
                except Exception:
                    logger.exception("reference analysis failed for %s", e.get("id"))
        med = lambda k: round(statistics.median([s[k] for s in samples if s.get(k) is not None]), 2) if any(s.get(k) is not None for s in samples) else None
        profile = {"samples": samples, "median_duration": med("duration"), "median_shot_s": med("mean_shot_s"),
                   "median_first_cut_s": med("first_cut_s"), "updated_at": datetime.now().isoformat(timespec="seconds")}
        profile["target_length"] = target_length(profile)
        return profile
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------------------
# Moment signals for strategies that pick beyond the transcript (Chilled Clips)
# ---------------------------------------------------------------------------

def audio_events(env_db: np.ndarray, hop: float) -> list[dict]:
    """Loudness events: calm before chaos, reaction/impact spikes, long held silences."""
    if len(env_db) < 10:
        return []
    med = float(np.median(env_db))
    out, quiet_run = [], 0
    for i, v in enumerate(env_db):
        if v < med - 3:
            quiet_run += 1
        if v >= med + 15 and (i == 0 or env_db[i - 1] < med + 15):
            calm = quiet_run * hop
            kind = f"sudden loud moment after {calm:.0f}s of calm" if calm >= 5 else "loud spike (impact or reaction)"
            out.append({"t": round(i * hop, 1), "kind": kind})
        if v >= med - 3:
            if quiet_run * hop >= 6:
                out.append({"t": round((i - quiet_run) * hop, 1), "kind": f"quiet stretch of {quiet_run * hop:.0f}s (atmosphere or tension)"})
            quiet_run = 0
    return out


def scene_cuts(path: str, threshold: float = 0.4) -> list[float]:
    """Hard cuts in the picture, sampled at 2 fps on a small frame (fast enough for multi-hour VODs)."""
    err = subprocess.run([ffbin.ffmpeg(), "-v", "info", "-i", path, "-an", "-vf",
                          f"fps=2,scale=160:-2,select='gt(scene,{threshold})',showinfo", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return [float(x) for x in re.findall(r"pts_time:([\d.]+)", err)]


def moment_signals(path: str) -> list[dict]:
    """Audio events plus bursts of picture cuts. Best-effort: an empty list just means transcript-only picking."""
    events: list[dict] = []
    try:
        events += audio_events(rms_envelope(path, hop=0.5), 0.5)
    except Exception:
        logger.exception("audio signals failed")
    try:
        cuts = scene_cuts(path)
        for i, t in enumerate(cuts):  # 3+ cuts within 4s = a burst of action or a montage
            if i >= 2 and t - cuts[i - 2] <= 4 and not (events and events[-1]["kind"].startswith("burst") and t - events[-1]["t"] < 10):
                events.append({"t": round(cuts[i - 2], 1), "kind": "burst of fast picture cuts (action or montage)"})
        events += [{"t": round(t, 1), "kind": "scene change"} for t in cuts[:: max(1, len(cuts) // 200)]]
    except Exception:
        logger.exception("scene signals failed")
    return sorted(events, key=lambda e: e["t"])

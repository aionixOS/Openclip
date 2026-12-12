"""
engagement.py — what the audience did at a moment, so picks rest on data and not a hunch.

Two sources, both measured against the same stream:
- live chat, recorded while the stream is live (yt-dlp's live_chat writer, one line per chat action with a
  wall-clock timestampUsec). A live capture records when it ended, so clip time maps to chat time.
- YouTube's "Most replayed" heatmap of a finished video (about 100 buckets, so for a long stream it marks
  regions, not moments).
measure() reads only cached files: no network, safe to call from register_clip.
"""
import json
import logging
import os
import re
import subprocess
import time
from functools import lru_cache
from typing import Optional

logger = logging.getLogger(__name__)

TMP_DIR = os.getenv("TMP_DIR", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tmp"))
CHAT_DIR = os.path.join(TMP_DIR, "chat")
HEAT_DIR = os.path.join(TMP_DIR, "heatmaps")
YTDLP = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv", "bin", "yt-dlp")

CHAT_GATE = 1.5      # a moment's chat rate must reach 1.5x the captured stretch's average
CHAT_LAG = 8.0       # chat reacts a few seconds after the moment
MIN_CHAT = 20        # fewer messages than this in the capture = no usable chat data
HEAT_GATE = 0.75     # the moment's heatmap bucket must be in the video's top quarter
BACKOFF = 30 * 60    # after YouTube says 429, leave it alone this long

_recorders: dict[str, subprocess.Popen] = {}
_blocked_until = 0.0


def _blocked() -> bool:
    return time.time() < _blocked_until


def _note_429(text: str) -> None:
    global _blocked_until
    if "429" in text or "not a bot" in text:
        _blocked_until = time.time() + BACKOFF
        logger.warning("YouTube is rate-limiting: engagement fetches paused for %d min", BACKOFF // 60)


# ---------------------------------------------------------------------------
# Live chat
# ---------------------------------------------------------------------------

def chat_path(video_id: str) -> str:
    base = os.path.join(CHAT_DIR, f"{video_id}.live_chat.json")
    return base if os.path.exists(base) else base + ".part"  # .part while the stream is live


def record_chat(video_id: str) -> None:
    """Keep one chat recorder per live stream. It stops by itself when the stream ends."""
    p = _recorders.get(video_id)
    if p and p.poll() is None:
        return
    if p:  # it ended: a rate limit shows in its log
        try:
            _note_429(open(os.path.join(CHAT_DIR, f"{video_id}.log")).read()[-2000:])
        except OSError:
            pass
        _recorders.pop(video_id, None)
    if _blocked():
        return
    os.makedirs(CHAT_DIR, exist_ok=True)
    log = open(os.path.join(CHAT_DIR, f"{video_id}.log"), "a")
    _recorders[video_id] = subprocess.Popen(
        [YTDLP, "--js-runtimes", "node", "--skip-download", "--write-subs", "--sub-langs", "live_chat", "--quiet",
         "-o", os.path.join(CHAT_DIR, "%(id)s.%(ext)s"), f"https://www.youtube.com/watch?v={video_id}"],
        stdout=log, stderr=subprocess.STDOUT)
    logger.info("Recording live chat for %s", video_id)


_TS = re.compile(r'"timestampUsec":\s*"(\d+)"')


@lru_cache(maxsize=8)
def _chat_times(path: str, mtime: float) -> tuple[float, ...]:
    out = []
    with open(path, errors="ignore") as f:
        for line in f:
            if "liveChatTextMessageRenderer" in line or "liveChatPaidMessageRenderer" in line:
                out += [int(t) / 1e6 for t in _TS.findall(line)[:1]]
    return tuple(sorted(out))


def chat_times(video_id: str) -> tuple[float, ...]:
    """Wall-clock seconds of every chat message recorded for this stream."""
    p = chat_path(video_id)
    return _chat_times(p, os.path.getmtime(p)) if os.path.exists(p) else ()


def save_capture(project_id: str, video_id: str, ended_at: float, duration: float) -> None:
    """A live capture's file ends at ended_at (wall clock): clip time t is ended_at - duration + t."""
    with open(os.path.join(TMP_DIR, project_id, "capture.json"), "w") as f:
        json.dump({"video_id": video_id, "ended_at": ended_at, "duration": duration}, f)


# ---------------------------------------------------------------------------
# Heatmap
# ---------------------------------------------------------------------------

def heatmap(video_id: str) -> list[dict]:
    try:
        return json.load(open(os.path.join(HEAT_DIR, f"{video_id}.json")))
    except (OSError, ValueError):
        return []


def fetch_heatmap(video_id: str) -> list[dict]:
    """One metadata request per video, cached (an empty list is cached too: not every video has one)."""
    path = os.path.join(HEAT_DIR, f"{video_id}.json")
    fresh_empty = os.path.exists(path) and not heatmap(video_id) and time.time() - os.path.getmtime(path) < 86400
    if (os.path.exists(path) and heatmap(video_id)) or fresh_empty or not video_id or _blocked():
        return heatmap(video_id)  # a new video often has no heatmap yet: an empty answer is asked again after a day
    r = subprocess.run([YTDLP, "--js-runtimes", "node", "--skip-download", "--dump-json", "--no-warnings",
                        f"https://www.youtube.com/watch?v={video_id}"], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        _note_429(r.stderr)
        return []
    heat = [{"start": h["start_time"], "end": h["end_time"], "value": h["value"]} for h in json.loads(r.stdout).get("heatmap") or []]
    os.makedirs(HEAT_DIR, exist_ok=True)
    json.dump(heat, open(path, "w"))
    return heat


def top_regions(heat: list[dict], gate: float = HEAT_GATE) -> list[tuple[float, float]]:
    """The buckets in the top (1 - gate) of the video: where the picker should look."""
    if not heat:
        return []
    cut = sorted(h["value"] for h in heat)[int(gate * (len(heat) - 1))]
    return [(h["start"], h["end"]) for h in heat if h["value"] >= cut]


# ---------------------------------------------------------------------------
# The measurement
# ---------------------------------------------------------------------------

def measure(project: dict, start: float, end: float) -> Optional[dict]:
    """What the audience did during [start, end] of this project's source, or None when there is no data."""
    try:
        cap = json.load(open(os.path.join(TMP_DIR, project["id"], "capture.json")))
    except (OSError, ValueError, KeyError):
        cap = None
    if cap:
        t0 = cap["ended_at"] - cap["duration"]
        times = [t for t in chat_times(cap["video_id"]) if t0 <= t <= cap["ended_at"]]
        if len(times) >= MIN_CHAT:
            a, b = t0 + start, t0 + end + CHAT_LAG
            ratio = (sum(a <= t <= b for t in times) / (b - a)) / (len(times) / cap["duration"])
            return {"source": "chat", "ratio": round(ratio, 2), "ok": ratio >= CHAT_GATE,
                    "note": f"chat {ratio:.1f}x the stream's average (needs {CHAT_GATE}x)"}
    heat = heatmap(project.get("video_id") or "")
    over = [h["value"] for h in heat if h["end"] > start and h["start"] < end]
    if over:
        v = max(over)
        pct = sum(h["value"] <= v for h in heat) / len(heat)
        return {"source": "heatmap", "value": round(v, 2), "pct": round(pct, 2), "ok": pct >= HEAT_GATE,
                "note": f"most-replayed {v:.2f}, above {pct:.0%} of the video (needs {HEAT_GATE:.0%})"}
    return None


def focus(segments: list[dict], heat: list[dict], margin: float = 30.0) -> list[dict]:
    """Only the transcript inside the top heatmap regions: the picker looks where viewers did."""
    regions = top_regions(heat)
    kept = [s for s in segments if any(s["end"] > a - margin and s["start"] < b + margin for a, b in regions)]
    return kept if len(kept) >= 20 else segments  # too little left to pick from: don't starve the picker


if __name__ == "__main__":  # self-check on synthetic data
    import tempfile
    TMP_DIR = tempfile.mkdtemp()
    CHAT_DIR = os.path.join(TMP_DIR, "chat")
    HEAT_DIR = os.path.join(TMP_DIR, "heatmaps")
    os.makedirs(os.path.join(TMP_DIR, "p1"))
    os.makedirs(CHAT_DIR)
    os.makedirs(HEAT_DIR)
    # a 600s capture ending at t=10600; chat at 1 msg/s, with a burst of 60 extra messages at clip time 300-310
    msgs = [10000 + i for i in range(600)] + [10300 + i / 6 for i in range(60)]
    with open(os.path.join(CHAT_DIR, "vid.live_chat.json"), "w") as f:
        for t in msgs:
            f.write(json.dumps({"replayChatItemAction": {"actions": [{"addChatItemAction": {"item": {"liveChatTextMessageRenderer": {
                "timestampUsec": str(int(t * 1e6))}}}}]}}) + "\n")
    save_capture("p1", "vid", 10600, 600)
    hot, cold = measure({"id": "p1", "video_id": "vid"}, 295, 305), measure({"id": "p1", "video_id": "vid"}, 100, 120)
    assert hot["source"] == "chat" and hot["ok"] and not cold["ok"], (hot, cold)
    # heatmap: 8 buckets, the moment in the hottest one passes, a cold one doesn't, no data = None
    json.dump([{"start": i * 100, "end": (i + 1) * 100, "value": v} for i, v in enumerate([.1, .2, .9, .3, .1, 1.0, .2, .1])],
              open(os.path.join(HEAT_DIR, "vod.json"), "w"))
    assert measure({"id": "p2", "video_id": "vod"}, 510, 530)["ok"] and not measure({"id": "p2", "video_id": "vod"}, 10, 30)["ok"]
    assert measure({"id": "p3", "video_id": "none"}, 0, 10) is None
    segs = [{"start": i * 10, "end": i * 10 + 9, "text": "x"} for i in range(80)]
    kept = [s["start"] for s in focus(segs, heatmap("vod"))]
    assert kept and all(170 <= t < 430 or 470 <= t < 630 for t in kept), kept  # top buckets 200-400 and 500-600, plus margin
    print("engagement: all checks passed")

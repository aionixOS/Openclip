"""
production.py — Nightly multi-channel production: scheduler, discovery, live capture and
the single job worker.

Every pipeline run (nightly, "Run now", or a manual URL) is a `projects` row with
status 'queued'. One worker drains the queue in order, so jobs never fight over
Ollama/ffmpeg. On startup, jobs interrupted mid-pipeline are re-queued; the pipeline
reuses their cached source, transcript and LLM picks and skips clips already saved.
"""

import asyncio
import json
import logging
import math
import os
import re
import shutil
import subprocess
import time
import uuid
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Optional

from fastapi import APIRouter, HTTPException  # type: ignore
from pydantic import BaseModel  # type: ignore

import database  # type: ignore
import downloader  # type: ignore
import engagement  # type: ignore
import ffbin  # type: ignore
import library  # type: ignore
import settings as settings_mod  # type: ignore
import strategies  # type: ignore

logger = logging.getLogger(__name__)
router = APIRouter()

TMP_DIR = os.getenv("TMP_DIR", os.path.join(os.path.dirname(__file__), "..", "tmp"))
_pipeline: Optional[Callable[[str, str], Awaitable[None]]] = None
_wake = asyncio.Event()
_current_job: Optional[str] = None
_caffeinate: Optional[subprocess.Popen] = None
_run_lock = asyncio.Lock()


# ---------------------------------------------------------------------------
# Config (stored in the settings table)
# ---------------------------------------------------------------------------

LIVE_POLL_MIN = float(os.getenv("LIVE_POLL_MIN", "15"))  # how often to look for live streams between nightly runs
_live_last: dict[str, datetime] = {}  # live video id -> when we last captured it, so windows don't overlap
MAX_ATTEMPTS = 3  # a network blip at night shouldn't lose a video; an age-restricted one stops after 3 nights
DEFAULTS = {"production_enabled": "1", "production_time": "20:00", "production_scheduler": "1"}


async def get_config() -> dict:
    cfg = {}
    for k, v in DEFAULTS.items():
        cfg[k] = await settings_mod.get_setting(k) or v
    return {
        "enabled": cfg["production_enabled"] == "1",
        "time": cfg["production_time"],
        "last_run_date": await settings_mod.get_setting("production_last_run_date") or "",
    }


def next_run_at(cfg: dict, at: Optional[datetime] = None) -> Optional[str]:
    if not cfg["enabled"]:
        return None
    at = at or datetime.now()
    hh, mm = map(int, cfg["time"].split(":"))
    slot = at.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if cfg["last_run_date"] == at.date().isoformat():
        slot += timedelta(days=1)  # already ran today
    elif slot < at:
        slot = at  # today's slot passed without a run (app was down): due now
    return slot.isoformat(sep=" ", timespec="minutes")


class ConfigIn(BaseModel):
    enabled: bool
    time: str


@router.get("/api/production/config")
async def api_get_config():
    return await get_config()


@router.put("/api/production/config")
async def api_put_config(body: ConfigIn):
    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", body.time):
        raise HTTPException(400, "Time must be HH:MM (24h)")
    await settings_mod.set_setting("production_enabled", "1" if body.enabled else "0")
    await settings_mod.set_setting("production_time", body.time)
    return await get_config()


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------

def _ytdlp(*args: str, timeout: int = 120) -> str:
    r = subprocess.run(["yt-dlp", "--js-runtimes", "node", *args], capture_output=True, text=True, timeout=timeout)
    return r.stdout


def list_channel_videos(channel_url: str, limit: int = 30) -> list[dict]:
    """Newest uploads + stream VODs of a channel (flat listing, no downloads)."""
    base = channel_url.rstrip("/")
    base = re.sub(r"/(featured|videos|streams|shorts)$", "", base)
    seen, out = set(), []
    for tab in ("videos", "streams"):
        for line in _ytdlp("--flat-playlist", "--playlist-end", str(limit),
                           "--print", "%(id)s\t%(duration)s\t%(live_status)s\t%(title)s", f"{base}/{tab}").splitlines():
            parts = line.split("\t", 3)
            if len(parts) != 4 or parts[0] in seen:
                continue
            seen.add(parts[0])
            dur = float(parts[1]) if parts[1] not in ("NA", "None", "") else 0.0
            out.append({"id": parts[0], "duration": dur, "live_status": parts[2], "title": parts[3]})
    return out


MAX_SEARCH_S = 90 * 60  # a search can surface 10-hour videos; the whole file is downloaded, so cap it


def is_search(url: str) -> bool:
    """A source that is a YouTube search (e.g. Creative Commons gameplay) instead of one creator's channel."""
    return "/results?" in url


def list_search_videos(search_url: str, limit: int = 30) -> list[dict]:
    out = []
    for line in _ytdlp("--flat-playlist", "--playlist-end", str(limit),
                       "--print", "%(id)s\t%(duration)s\t%(live_status)s\t%(title)s", search_url).splitlines():
        parts = line.split("\t", 3)
        if len(parts) == 4 and parts[1] not in ("NA", "None", ""):
            out.append({"id": parts[0], "duration": float(parts[1]), "live_status": parts[2], "title": parts[3]})
    return out


def video_license(video_id: str) -> dict:
    """The video's own licence as YouTube reports it, with who to credit. A search filter is only a hint; this is the check."""
    try:
        out = _ytdlp("--skip-download", "--print", "%(license)s\t%(channel)s\t%(channel_url)s",
                     f"https://www.youtube.com/watch?v={video_id}", timeout=90).strip()
    except subprocess.TimeoutExpired:
        out = ""
    if not out:  # premiere, age gate, removed, rate limit: unknown, which counts as not CC BY
        return {"license": "", "unreadable": True, "uploader": "", "uploader_url": "", "checked_at": library.now()}
    lic, who, url = (out.split("\t") + ["", ""])[:3]
    return {"license": "" if lic == "NA" else lic, "uploader": who, "uploader_url": url, "checked_at": library.now()}


def current_live(channel_url: str) -> Optional[dict]:
    base = re.sub(r"/(featured|videos|streams|shorts)/?$", "", channel_url.rstrip("/"))
    try:
        line = _ytdlp("--print", "%(id)s\t%(live_status)s\t%(title)s", f"{base}/live", timeout=60).strip().splitlines()
    except subprocess.TimeoutExpired:  # YouTube occasionally stalls this (it normally answers in ~10s): the next poll asks again
        logger.warning("Live check timed out for %s; trying again next poll", base)
        return None
    if not line:
        return None
    vid, status, title = (line[0].split("\t", 2) + ["", ""])[:3]
    return {"id": vid, "title": title} if status == "is_live" else None


def capture_live(video_id: str, minutes: int, out_path: str) -> None:
    """Record the most recent `minutes` of a live stream (DVR window) to out_path."""
    urls = _ytdlp("-g", "-f", "bv*[height<=1080]+ba/b", f"https://www.youtube.com/watch?v={video_id}").split()
    if not urls:
        raise RuntimeError("Could not resolve live stream URLs")
    seg = 2.0
    try:
        import httpx  # type: ignore
        m = re.search(r"#EXTINF:([\d.]+)", httpx.get(urls[0], timeout=20).text)
        seg = float(m.group(1)) if m else seg
    except Exception:
        pass
    back = -math.ceil(minutes * 60 / seg)
    cmd = [ffbin.ffmpeg(), "-v", "error", "-y"]
    for u in urls:
        cmd += ["-live_start_index", str(back), "-i", u]
    if len(urls) == 2:
        cmd += ["-map", "0:v", "-map", "1:a"]
    cmd += ["-t", str(minutes * 60), "-c", "copy", out_path]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=minutes * 60 + 900)
    if r.returncode != 0 or not os.path.exists(out_path):
        raise RuntimeError(f"Live capture failed: {r.stderr[-500:]}")


async def _processed_video_ids() -> set[tuple[str, str]]:
    """(video_id, strategy) pairs already queued: each strategy evaluates a source on its own."""
    rows = await library._rows("SELECT video_id, COALESCE(strategy, 'streamer') AS strategy FROM projects WHERE video_id IS NOT NULL AND COALESCE(kind,'manual') != 'live'")
    return {(r["video_id"], r["strategy"]) for r in rows}


async def channel_strategies(channel: dict) -> list[dict]:
    """
    The strategies this source feeds, each with its own title filters: a route's include filter replaces
    the channel's title filter (NULL keeps it, '' = every title) and its exclude adds to the channel's.
    So Kai -> Okapi Gamer can take GTA titles while Kai -> Chilled Clips takes everything except GTA.
    Unrouted sources keep the original streamer behaviour.
    """
    rows = await library._rows("""SELECT d.strategy, r.include_filter, r.exclude_filter FROM routes r JOIN destinations d ON d.id = r.destination_id
                                  WHERE r.channel_id = ? ORDER BY d.strategy DESC""", (channel["id"],))
    out, seen = [], set()
    for r in rows or [{"strategy": "streamer", "include_filter": None, "exclude_filter": ""}]:
        if r["strategy"] in seen or not strategies.get(r["strategy"]).takes_clips:  # routed only to originals-only channels = no jobs
            continue
        seen.add(r["strategy"])
        inc = channel["title_filter"] if r["include_filter"] is None else r["include_filter"]
        exc = "|".join(x for x in (channel.get("exclude_filter") or "", r["exclude_filter"] or "") if x)
        out.append({"strategy": r["strategy"], "include": re.compile(inc, re.I) if inc else None,
                    "exclude": re.compile(exc, re.I) if exc else None})
    return out


def title_ok(route: dict, title: str) -> bool:
    return (not route["include"] or bool(route["include"].search(title))) and not (route["exclude"] and route["exclude"].search(title))


async def queue_job(youtube_url: str, channel_id: Optional[str], kind: str, run_id: Optional[str],
                    title: Optional[str] = None, source_path: Optional[str] = None, project_id: Optional[str] = None,
                    strategy: str = "streamer", live_status: Optional[str] = None, source_license: Optional[dict] = None) -> str:
    pid = project_id or str(uuid.uuid4())
    await library._exec(
        """INSERT INTO projects (id, youtube_url, title, status, created_at, channel_id, video_id, kind, run_id, queued_at, source_path, strategy,
                                 source_live_status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (pid, youtube_url, title, "queued", library.now(), channel_id, library.video_id_from_url(youtube_url), kind, run_id,
         library.now(), source_path, strategy, live_status),
    )
    if source_license:
        await library._exec("UPDATE projects SET source_license = ? WHERE id = ?", (json.dumps(source_license), pid))
    _wake.set()
    return pid


async def capture_channel_live(ch: dict, routes: list[dict], run_id: Optional[str]) -> int:
    """If the channel is live, record what we haven't captured yet (up to live_minutes) and queue a job per route."""
    live = await asyncio.to_thread(current_live, ch["youtube_url"])
    live_routes = [r for r in routes if live and title_ok(r, live["title"])]
    if not live_routes:
        return 0
    waiting = await library._rows("SELECT 1 FROM projects WHERE video_id = ? AND kind = 'live' AND status = 'queued'", (live["id"],))
    if waiting:  # the worker hasn't reached the last capture; the next one will cover this stretch too
        return 0
    last = _live_last.get(live["id"])
    minutes = ch["live_minutes"] if last is None else max(5, min(ch["live_minutes"], math.ceil((datetime.now() - last).total_seconds() / 60)))
    pid = str(uuid.uuid4())
    pdir = os.path.join(TMP_DIR, pid)
    os.makedirs(pdir, exist_ok=True)
    src = os.path.join(pdir, "live_capture.mp4")
    engagement.record_chat(live["id"])  # runs for the rest of the stream; the next capture's stretch has chat data
    live_edge = time.time()  # the capture reads the DVR backlog up to the live edge as of now, which is what chat was reacting to
    await asyncio.to_thread(capture_live, live["id"], minutes, src)
    try:
        dur = downloader._get_duration(src)
    except Exception:  # timing is only for matching chat; never lose a capture over it
        dur = minutes * 60
    _live_last[live["id"]] = datetime.now()
    for k, strat in enumerate(r["strategy"] for r in live_routes):  # each job deletes its source when done, so each gets its own copy
        spid, ssrc = pid, src
        if k:
            spid = str(uuid.uuid4())
            os.makedirs(os.path.join(TMP_DIR, spid), exist_ok=True)
            ssrc = os.path.join(TMP_DIR, spid, "live_capture.mp4")
            shutil.copy2(src, ssrc)
        engagement.save_capture(spid, live["id"], live_edge, dur)
        await queue_job(f"https://www.youtube.com/watch?v={live['id']}", ch["id"], "live", run_id,
                        f"{live['title']} (live, {datetime.now():%Y-%m-%d %H:%M}, last {minutes} min)", ssrc, spid, strategy=strat)
    return len(live_routes)


async def _live_watcher() -> None:
    """Between nightly runs, catch live streams while they're happening: a clip posted hours later loses to everyone else's."""
    while True:
        await asyncio.sleep(LIVE_POLL_MIN * 60)
        if not (await get_config())["enabled"] or _run_lock.locked():
            continue
        for ch in await library.list_channels(active_only=True):
            if ch["record_live"]:
                try:
                    if n := await capture_channel_live(ch, await channel_strategies(ch), None):
                        logger.info("Live watcher queued %d job(s) for %s", n, ch["name"])
                except Exception:
                    logger.exception("Live watcher failed for %s", ch["name"])


async def start_run(trigger: str) -> dict:
    """Discover new work for every active channel and queue it. Live captures happen right here,
    before the VOD queue, because a stream may end while waiting its turn."""
    async with _run_lock:
        _keep_awake(True)  # discovery + live capture can take a while; the worker releases it when idle
        run_id, run_date = str(uuid.uuid4()), datetime.now().date().isoformat()
        await library._exec("INSERT INTO runs (id, run_date, trigger, status, started_at) VALUES (?,?,?,?,?)",
                            (run_id, run_date, trigger, "discovering", library.now()))
        if trigger == "schedule":  # a manual "Run now" must not cancel tonight's scheduled run
            await settings_mod.set_setting("production_last_run_date", run_date)
        done = await _processed_video_ids()
        queued, notes = 0, []
        retry = await library._rows("SELECT id FROM projects WHERE status = 'error' AND attempts < ? AND COALESCE(kind,'') != 'live'", (MAX_ATTEMPTS,))
        for r in retry:
            await library._exec("UPDATE projects SET status = 'queued', error = NULL, queued_at = ?, run_id = ? WHERE id = ?", (library.now(), run_id, r["id"]))
        if retry:
            notes.append(f"retrying {len(retry)} failed job(s)")
            queued += len(retry)
        for ch in await library.list_channels(active_only=True):
            routes = await channel_strategies(ch)
            try:  # live capture failing (timeout, ended stream) must not skip this channel's VODs
                if ch["record_live"]:
                    queued += await capture_channel_live(ch, routes, run_id)
            except Exception as e:
                logger.exception("Live capture failed for %s", ch["name"])
                notes.append(f"{ch['name']}: live capture failed ({e})")
            try:
                search = is_search(ch["youtube_url"])
                vids = await asyncio.to_thread(list_search_videos if search else list_channel_videos, ch["youtube_url"])
                eligible = [v for v in vids if v["live_status"] not in ("is_live", "is_upcoming") and v["duration"] >= 120
                            and (not search or v["duration"] <= MAX_SEARCH_S)]
                picks = []
                for route in routes:  # newest unprocessed videos that pass this route's filters
                    strat = route["strategy"]
                    for v in [v for v in eligible if (v["id"], strat) not in done and title_ok(route, v["title"])][: ch["max_videos_per_run"]]:
                        lic = None
                        if ch.get("usage_rights") == "cc_by":  # never queue footage whose own licence we haven't read as CC BY
                            lic = await asyncio.to_thread(video_license, v["id"])
                            if not lic["license"].startswith(library.CC_BY):
                                notes.append(f"{ch['name']}: skipped {v['id']} ({'licence unreadable' if lic.get('unreadable') else 'licence: ' + (lic['license'] or 'standard')})")
                                continue
                        await queue_job(f"https://www.youtube.com/watch?v={v['id']}", ch["id"], "vod", run_id, v["title"], strategy=strat,
                                        live_status=v["live_status"], source_license=lic)
                        done.add((v["id"], strat))
                        picks.append(v)
                        queued += 1
                notes.append(f"{ch['name']}: {len(picks)} video(s)")
            except Exception as e:
                logger.exception("Discovery failed for %s", ch["name"])
                notes.append(f"{ch['name']}: discovery failed ({e})")
        try:  # after queueing, so a slow refresh never delays live capture or the queue
            await refresh_reference()
        except Exception as e:
            logger.exception("Reference refresh failed")
            notes.append(f"reference refresh failed ({e})")
        status = "running" if queued else "done"
        await library._exec("UPDATE runs SET status = ?, summary = ?, finished_at = ? WHERE id = ?",
                            (status, "; ".join(notes), None if queued else library.now(), run_id))
        return {"run_id": run_id, "queued": queued, "summary": notes}


async def refresh_reference(force: bool = False) -> dict:
    """Weekly: re-measure the top Shorts of each source with Creative Studio's analyzer (takes a few minutes)."""
    import shorts  # heavy imports stay out of module load
    prof = json.loads(await settings_mod.get_setting("reference_profile") or "{}")
    week_ago = (datetime.now() - timedelta(days=7)).isoformat()
    if not force and prof.get("updated_at", "") > week_ago:
        return prof
    new = await asyncio.to_thread(shorts.build_profile, await library.list_channels(active_only=True))
    if new["samples"]:
        await settings_mod.set_setting("reference_profile", json.dumps(new))
        return new
    return prof


@router.get("/api/reference")
async def api_reference():
    return json.loads(await settings_mod.get_setting("reference_profile") or "{}")


@router.post("/api/reference/refresh")
async def api_reference_refresh():
    asyncio.create_task(refresh_reference(force=True))
    return {"started": True}


@router.post("/api/production/run")
async def api_run_now():
    return await start_run("manual")


# ---------------------------------------------------------------------------
# Worker + scheduler
# ---------------------------------------------------------------------------

def _keep_awake(on: bool) -> None:
    global _caffeinate
    if on and _caffeinate is None:
        _caffeinate = subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])
    elif not on and _caffeinate is not None:
        _caffeinate.terminate()
        _caffeinate = None


async def _finish_runs() -> None:
    for run in await library._rows("SELECT id FROM runs WHERE status = 'running'"):
        left = await library._rows(
            f"SELECT COUNT(*) AS n FROM projects WHERE run_id = ? AND status IN ({','.join('?' * len(library.JOB_ACTIVE))})",
            (run["id"], *library.JOB_ACTIVE))
        if left[0]["n"] == 0:
            await library._exec("UPDATE runs SET status = 'done', finished_at = ? WHERE id = ?", (library.now(), run["id"]))


async def _worker() -> None:
    global _current_job
    while True:
        rows = await library._rows("SELECT id, youtube_url FROM projects WHERE status = 'queued' ORDER BY COALESCE(kind,'') = 'live' DESC, queued_at LIMIT 1")
        if not rows:
            _keep_awake(False)
            await _finish_runs()
            _wake.clear()
            try:
                await asyncio.wait_for(_wake.wait(), timeout=60)
            except asyncio.TimeoutError:
                pass
            continue
        _keep_awake(True)
        job = rows[0]
        _current_job = job["id"]
        await library._exec("UPDATE projects SET status = 'pending', started_at = ?, error = NULL, attempts = attempts + 1 WHERE id = ?", (library.now(), job["id"]))
        try:
            await _pipeline(job["id"], job["youtube_url"])  # type: ignore[misc]
        except Exception as e:  # the pipeline records its own errors; this is a last resort
            logger.exception("Job %s crashed", job["id"])
            await library._exec("UPDATE projects SET status = 'error', error = ?, finished_at = ? WHERE id = ?", (str(e), library.now(), job["id"]))
        _current_job = None
        await _finish_runs()


async def _scheduler() -> None:
    purged_on = ""
    while True:
        try:
            if purged_on != (today := datetime.now().date().isoformat()):  # daily, even with production turned off
                purged_on = today
                if gone := await library.purge_rejected():
                    logger.info("Purged %d rejected clip(s)", len(gone))
            cfg = await get_config()
            nxt = next_run_at(cfg)
            if nxt and nxt <= datetime.now().isoformat(sep=" ", timespec="minutes"):
                logger.info("Scheduled production starting")
                await start_run("schedule")
        except Exception:
            logger.exception("Scheduler tick failed")
        await asyncio.sleep(30)


async def start(pipeline: Callable[[str, str], Awaitable[None]]) -> None:
    """Called once at app startup."""
    global _pipeline
    _pipeline = pipeline
    # Resume: anything interrupted mid-pipeline goes back to the queue (in its original order).
    await library._exec(
        f"UPDATE projects SET status = 'queued', queued_at = COALESCE(queued_at, created_at) WHERE status IN ({','.join('?' * len(library.JOB_ACTIVE))})",
        library.JOB_ACTIVE)
    asyncio.create_task(_worker())
    if os.getenv("OPENCLIP_SCHEDULER", "1") == "1":
        asyncio.create_task(_scheduler())
        asyncio.create_task(_live_watcher())


# ---------------------------------------------------------------------------
# Status + jobs API
# ---------------------------------------------------------------------------

async def status() -> dict:
    cfg = await get_config()
    counts = {r["status"]: r["n"] for r in await library._rows("SELECT status, COUNT(*) AS n FROM projects GROUP BY status")}
    runs = await library._rows("SELECT * FROM runs ORDER BY started_at DESC LIMIT 1")
    current = None
    if _current_job:
        rows = await library._rows("SELECT id, title, status, started_at FROM projects WHERE id = ?", (_current_job,))
        current = rows[0] if rows else None
    return {
        "enabled": cfg["enabled"], "time": cfg["time"], "next_run_at": next_run_at(cfg),
        "queued": counts.get("queued", 0), "failed": counts.get("error", 0),
        "running": bool(_current_job), "current_job": current,
        "last_run": runs[0] if runs else None,
    }


@router.get("/api/production/status")
async def api_status():
    return await status()


@router.get("/api/production/jobs")
async def api_jobs(limit: int = 100):
    return await library._rows(
        """SELECT p.id, p.title, p.youtube_url, p.status, p.kind, p.error, p.created_at, p.queued_at, p.started_at, p.finished_at,
                  ch.name AS channel_name, (SELECT COUNT(*) FROM clips c WHERE c.project_id = p.id) AS clip_count
           FROM projects p LEFT JOIN channels ch ON ch.id = p.channel_id
           ORDER BY COALESCE(p.queued_at, p.created_at) DESC LIMIT ?""", (limit,))


@router.get("/api/production/runs")
async def api_runs(limit: int = 30):
    return await library._rows("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,))


@router.post("/api/production/jobs/{job_id}/retry")
async def api_retry(job_id: str):
    rows = await library._rows("SELECT status FROM projects WHERE id = ?", (job_id,))
    if not rows:
        raise HTTPException(404, "Job not found")
    if rows[0]["status"] not in ("error", "done"):
        raise HTTPException(409, "Job is already queued or running")
    await library._exec("UPDATE projects SET status = 'queued', error = NULL, error_message = NULL, queued_at = ? WHERE id = ?", (library.now(), job_id))
    _wake.set()
    return {"success": True}

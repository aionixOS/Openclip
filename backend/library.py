"""
library.py — Multi-channel clip library: channels (source creators), upload destinations,
per-clip publication records, production jobs and the dashboard.

Channels are the creators clips are cut FROM (e.g. Kai Cenat). Destinations are the
YouTube channels clips are uploaded TO. A clip has a review status of its own
(generated / ready / rejected) and one independent publication record per destination.
"""

import json
import os
import re
import subprocess
import uuid
from datetime import date, datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Request  # type: ignore
from fastapi.responses import FileResponse  # type: ignore
from pydantic import BaseModel  # type: ignore

import database  # type: ignore
import strategies  # type: ignore

router = APIRouter()

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_LIBRARY_DIR = os.path.abspath(os.getenv("LIBRARY_DIR", os.path.join(ROOT, "library")))

USAGE_RIGHTS = ("none", "permission", "licensed", "own")  # a source creator's documented permission for us to publish clips of their content
REVIEW_STATUSES = ("generated", "ready", "rejected")
PUBLICATION_STATUSES = ("not_uploaded", "uploaded", "scheduled", "published", "failed")
JOB_DONE, JOB_ERROR = "done", "error"
LOCAL_TZ = os.path.realpath("/etc/localtime").split("zoneinfo/")[-1] if "zoneinfo/" in os.path.realpath("/etc/localtime") else "UTC"
JOB_ACTIVE = ("pending", "queued", "downloading", "transcribing", "analyzing", "processing")


def now() -> str:
    """Local wall-clock time; SQLite's CURRENT_TIMESTAMP is UTC and would split nights across dates."""
    return datetime.now().isoformat(sep=" ", timespec="seconds")


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "channel"


def video_id_from_url(url: str) -> Optional[str]:
    m = re.search(r"(?:v=|youtu\.be/|/live/|/shorts/)([\w-]{11})", url or "")
    return m.group(1) if m else None


def clip_status(review_status: str, publication_statuses: list[str]) -> str:
    """
    The single status shown for a clip in the library, filters and counts.
    Rejected wins; otherwise the furthest any destination got; otherwise the review status.
    """
    if review_status == "rejected":
        return "rejected"
    for s in ("published", "scheduled", "uploaded", "failed"):
        if s in publication_statuses:
            return s
    return review_status or "generated"


def local_now(tz: str) -> datetime:
    """Wall-clock time in a destination's timezone (naive). Slots and scheduled_at are stored in that zone."""
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo(tz or LOCAL_TZ)).replace(tzinfo=None)


def next_slot(slots: str, taken: set[str], after: datetime) -> str:
    """
    First free daily posting slot after `after`, as 'YYYY-MM-DD HH:MM' local time.
    slots is "12:00,18:00"; taken holds slots already given to other clips on the same destination.
    """
    times = sorted(t.strip() for t in slots.split(",") if t.strip()) or ["18:00"]
    day = after.date()
    while True:  # terminates: taken is finite, every day adds len(times) new candidates
        for t in times:
            cand = f"{day.isoformat()} {t}"
            if cand > after.strftime("%Y-%m-%d %H:%M") and cand not in taken:
                return cand
        day = date.fromordinal(day.toordinal() + 1)


def source_rights_ok(clip: dict) -> tuple[bool, str]:
    """
    The rights gate: a clip made from a creator's content may be approved, scheduled and uploaded only when the source
    has documented usage rights (permission, licence or our own content) with evidence. Credit alone is not permission.
    Used at approval, slot scheduling and just before every upload.
    """
    if not clip.get("channel_id"):
        return False, "no source channel is recorded for this clip, so its usage rights are unknown"
    rights = clip.get("source_rights") or "none"
    if rights == "none" or not (clip.get("source_rights_evidence") or "").strip():
        return False, f"no documented usage rights for {clip.get('channel_name') or 'the source channel'} (status: {rights}); record them on the Channels page"
    return True, ""


def approval_problems(clip: dict) -> list[str]:
    """Why a clip can't be approved yet (empty = it can). The clip's strategy owns the rules."""
    return strategies.get(clip.get("strategy")).approval(clip)


def complete_metadata(s: dict, channel_name: str = "") -> dict:
    """All four publishing fields are mandatory: repair whatever the LLM left out."""
    title = (s.get("title") or "").strip() or f"{channel_name} clip".strip()
    description = (s.get("description") or "").strip() or (s.get("reason") or "").strip() or title
    keywords = [k.strip() for k in s.get("tags") or s.get("keywords") or [] if str(k).strip()]
    hashtags = [h if h.startswith("#") else f"#{h}" for h in (str(h).strip().replace(" ", "") for h in s.get("hashtags") or []) if h.strip("#")]
    if channel_name:
        tag = "#" + re.sub(r"[^A-Za-z0-9]", "", channel_name)
        if tag.lower() not in [h.lower() for h in hashtags]:
            hashtags.insert(0, tag)
        if channel_name.lower() not in [k.lower() for k in keywords]:
            keywords.insert(0, channel_name)
    if "#shorts" not in [h.lower() for h in hashtags]:
        hashtags.append("#Shorts")
    if not keywords:
        keywords = [h.lstrip("#") for h in hashtags]
    return {"title": title, "description": description, "hashtags": hashtags, "keywords": keywords}


def unique_path(folder: str, title: str, clip_id: str) -> str:
    """<folder>/<title-slug>_<id8>.mp4 — the id suffix means an existing clip is never overwritten."""
    base = os.path.join(folder, f"{slugify(title)[:60]}_{clip_id[:8]}")
    path, n = base + ".mp4", 1
    while os.path.exists(path):
        path, n = f"{base}-{n}.mp4", n + 1
    return path


async def register_clip(*, clip_id: str, project_id: str, channel_id: Optional[str], abs_path: str,
                        thumbnail_path: Optional[str], start: float, end: float, meta: dict, reason: str,
                        viral_score: Optional[int], face_count: Optional[int], layout_mode: Optional[str],
                        caption_style: Optional[str], strategy: str = "streamer") -> None:
    ts = now()
    await _exec(
        """INSERT INTO clips (id, project_id, channel_id, file_path, abs_path, thumbnail_path, start_time, end_time, duration,
             reframed, captioned, title, hook, description, reason, viral_score, face_count, layout_mode, caption_style,
             hashtags, tags, review_status, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?,?,?,'generated',?,?)""",
        (clip_id, project_id, channel_id, f"/api/library/clips/{clip_id}/video", abs_path, thumbnail_path, start, end, end - start,
         int(bool(caption_style and caption_style != "none")), meta["title"], meta.get("hook"), meta["description"], reason, viral_score,
         face_count, layout_mode, caption_style, json.dumps(meta["hashtags"]), json.dumps(meta["keywords"]), ts, ts),
    )
    await _exec("UPDATE clips SET strategy = ? WHERE id = ?", (strategy, clip_id))
    # a clip only goes to the routed channels whose strategy picked it
    for r in await _rows("""SELECT r.destination_id FROM routes r JOIN destinations d ON d.id = r.destination_id
                            WHERE r.channel_id = ? AND d.strategy = ?""", (channel_id, strategy)):
        await _exec("INSERT OR IGNORE INTO publications (id, clip_id, destination_id, updated_at) VALUES (?,?,?,?)",
                    (str(uuid.uuid4()), clip_id, r["destination_id"], ts))


# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

async def init_schema() -> None:
    conn = await database._get_connection()
    try:
        await conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS channels (
                id TEXT PRIMARY KEY,
                slug TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL,
                youtube_url TEXT NOT NULL,
                title_filter TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                record_live INTEGER NOT NULL DEFAULT 0,
                live_minutes INTEGER NOT NULL DEFAULT 20,
                max_videos_per_run INTEGER NOT NULL DEFAULT 2,
                clips_per_video INTEGER NOT NULL DEFAULT 5,
                caption_style TEXT NOT NULL DEFAULT 'viral_word',
                output_dir TEXT NOT NULL,
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS destinations (
                id TEXT PRIMARY KEY,
                name TEXT UNIQUE NOT NULL,
                url TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS publications (
                id TEXT PRIMARY KEY,
                clip_id TEXT NOT NULL REFERENCES clips(id),
                destination_id TEXT NOT NULL REFERENCES destinations(id),
                status TEXT NOT NULL DEFAULT 'not_uploaded',
                upload_date TEXT,
                url TEXT NOT NULL DEFAULT '',
                platform_video_id TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE (clip_id, destination_id)
            );
            CREATE TABLE IF NOT EXISTS routes (
                channel_id TEXT NOT NULL REFERENCES channels(id),
                destination_id TEXT NOT NULL REFERENCES destinations(id),
                PRIMARY KEY (channel_id, destination_id)
            );
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY,
                run_date TEXT NOT NULL,
                trigger TEXT NOT NULL,
                status TEXT NOT NULL,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                summary TEXT NOT NULL DEFAULT ''
            );
            """
        )
        new_cols = {
            "channels": ["copy_style TEXT NOT NULL DEFAULT ''", r"exclude_filter TEXT NOT NULL DEFAULT '\btrailer\b|\bteaser\b'",
                         "usage_rights TEXT NOT NULL DEFAULT 'none'", "usage_rights_evidence TEXT NOT NULL DEFAULT ''",
                         "usage_rights_by TEXT NOT NULL DEFAULT ''", "usage_rights_at TEXT"],
            "destinations": ["slots TEXT NOT NULL DEFAULT '12:00,18:00'", "strategy TEXT NOT NULL DEFAULT 'streamer'",
                             f"timezone TEXT NOT NULL DEFAULT '{LOCAL_TZ}'", "yt_channel_id TEXT", "yt_channel_title TEXT",
                             "yt_refresh_expires_at TEXT"],  # set when Google limits the sign-in (app in Testing: 7 days); NULL = no expiry
            # NULL include = use the source channel's title filter; '' = every title. exclude adds to the channel's.
            "routes": ["include_filter TEXT", "exclude_filter TEXT NOT NULL DEFAULT ''"],
            "publications": ["scheduled_at TEXT", "error TEXT", "upload_state TEXT NOT NULL DEFAULT ''", "attempts INTEGER NOT NULL DEFAULT 0",
                             "next_attempt_at TEXT", "upload_progress INTEGER NOT NULL DEFAULT 0",
                             "yt_publish_at TEXT"],  # what we last set on YouTube: an ISO publishAt, or 'public'; NULL = not ours/unknown
            "projects": ["strategy TEXT NOT NULL DEFAULT 'streamer'", "channel_id TEXT", "video_id TEXT", "kind TEXT DEFAULT 'manual'", "run_id TEXT",
                         "error TEXT", "queued_at TEXT", "started_at TEXT", "finished_at TEXT", "source_path TEXT",
                         "attempts INTEGER NOT NULL DEFAULT 0"],
            "clips": ["channel_id TEXT", "description TEXT", "hook TEXT", "abs_path TEXT", "thumbnail_path TEXT",
                      "review_status TEXT DEFAULT 'generated'", "updated_at TEXT", "audio_note TEXT", "sfx TEXT",
                      "strategy TEXT NOT NULL DEFAULT 'streamer'", "moment_score REAL", "moment_type TEXT", "scores TEXT",
                      "warnings TEXT", "risk_ack INTEGER NOT NULL DEFAULT 0", "edit_notes TEXT"],
        }
        for table, cols in new_cols.items():
            existing = {r[1] for r in await (await conn.execute(f"PRAGMA table_info({table})")).fetchall()}
            for col in cols:
                if col.split()[0] not in existing:
                    await conn.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_projects_channel_video ON projects(channel_id, video_id)")
        await conn.commit()
    finally:
        await conn.close()


async def _rows(sql: str, params: tuple = ()) -> list[dict]:
    conn = await database._get_connection()
    try:
        return [dict(r) for r in await (await conn.execute(sql, params)).fetchall()]
    finally:
        await conn.close()


async def _exec(sql: str, params: tuple = ()) -> None:
    conn = await database._get_connection()
    try:
        await conn.execute(sql, params)
        await conn.commit()
    finally:
        await conn.close()


# ---------------------------------------------------------------------------
# Channels
# ---------------------------------------------------------------------------

class ChannelIn(BaseModel):
    name: str
    youtube_url: str
    title_filter: str = ""
    active: bool = True
    record_live: bool = False
    live_minutes: int = 20
    max_videos_per_run: int = 2
    clips_per_video: int = 5
    caption_style: str = "viral_word"
    output_dir: str = ""
    notes: str = ""
    copy_style: str = ""
    exclude_filter: str = r"\btrailer\b|\bteaser\b"


async def list_channels(active_only: bool = False) -> list[dict]:
    chans = await _rows("SELECT * FROM channels" + (" WHERE active = 1" if active_only else "") + " ORDER BY name")
    clips = await _clip_rows()
    for ch in chans:
        ch["active"], ch["record_live"] = bool(ch["active"]), bool(ch["record_live"])
        counts = {s: 0 for s in REVIEW_STATUSES + PUBLICATION_STATUSES[1:]}
        for c in clips:
            if c["channel_id"] == ch["id"]:
                counts[c["status"]] += 1
        ch["counts"] = counts
        ch["total_clips"] = sum(counts.values())
    return chans


async def get_channel(channel_id: str) -> Optional[dict]:
    rows = await _rows("SELECT * FROM channels WHERE id = ?", (channel_id,))
    return rows[0] if rows else None


def _validate_channel(body: ChannelIn) -> None:
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    if not re.match(r"^https?://(www\.)?youtube\.com/", body.youtube_url):
        raise HTTPException(400, "YouTube channel URL must start with https://www.youtube.com/")
    for label, rx in (("Title filter", body.title_filter), ("Exclude filter", body.exclude_filter)):
        try:
            re.compile(rx)
        except re.error as e:
            raise HTTPException(400, f"{label} is not a valid regex: {e}")
    if not (1 <= body.max_videos_per_run <= 50 and 1 <= body.clips_per_video <= 20 and 1 <= body.live_minutes <= 240):
        raise HTTPException(400, "Limits out of range (videos 1-50, clips 1-20, live minutes 1-240)")


@router.get("/api/channels")
async def api_list_channels():
    return await list_channels()


@router.post("/api/channels", status_code=201)
async def api_create_channel(body: ChannelIn):
    _validate_channel(body)
    slug = slugify(body.name)
    if await _rows("SELECT 1 FROM channels WHERE slug = ?", (slug,)):
        raise HTTPException(409, f"A channel named '{body.name}' already exists")
    cid = str(uuid.uuid4())
    out = body.output_dir.strip() or os.path.join(DEFAULT_LIBRARY_DIR, slug)
    os.makedirs(out, exist_ok=True)
    await _exec(
        """INSERT INTO channels (id, slug, name, youtube_url, title_filter, active, record_live, live_minutes,
           max_videos_per_run, clips_per_video, caption_style, output_dir, notes, copy_style, exclude_filter, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (cid, slug, body.name.strip(), body.youtube_url.strip(), body.title_filter, int(body.active), int(body.record_live),
         body.live_minutes, body.max_videos_per_run, body.clips_per_video, body.caption_style, out, body.notes, body.copy_style,
         body.exclude_filter, now()),
    )
    return await get_channel(cid)


@router.put("/api/channels/{channel_id}")
async def api_update_channel(channel_id: str, body: ChannelIn):
    old = await get_channel(channel_id)
    if not old:
        raise HTTPException(404, "Channel not found")
    _validate_channel(body)
    out = body.output_dir.strip()
    if not out:
        raise HTTPException(400, "Output directory is required")
    os.makedirs(out, exist_ok=True)
    await _exec(
        """UPDATE channels SET name=?, youtube_url=?, title_filter=?, active=?, record_live=?, live_minutes=?,
           max_videos_per_run=?, clips_per_video=?, caption_style=?, output_dir=?, notes=?, copy_style=?, exclude_filter=? WHERE id=?""",
        (body.name.strip(), body.youtube_url.strip(), body.title_filter, int(body.active), int(body.record_live), body.live_minutes,
         body.max_videos_per_run, body.clips_per_video, body.caption_style, out, body.notes, body.copy_style, body.exclude_filter, channel_id),
    )
    if old["youtube_url"].strip() != body.youtube_url.strip():  # rights belong to a creator: repointing the channel forfeits them
        await _exec("UPDATE channels SET usage_rights='none', usage_rights_evidence='', usage_rights_by='', usage_rights_at=NULL WHERE id=?", (channel_id,))
    return await get_channel(channel_id)


class RightsIn(BaseModel):
    usage_rights: str
    evidence: str = ""  # a URL or a note naming the document; required unless the status is "none"
    by: str = ""        # the person recording it; defaults to the calling principal


@router.put("/api/channels/{channel_id}/rights")
async def api_set_rights(channel_id: str, body: RightsIn, request: Request):
    """Record whether we may publish clips of this creator. Only the ui principal can call this (see security.POLICY)."""
    if not await get_channel(channel_id):
        raise HTTPException(404, "Channel not found")
    if body.usage_rights not in USAGE_RIGHTS:
        raise HTTPException(400, f"usage_rights must be one of {USAGE_RIGHTS}")
    if body.usage_rights != "none" and not body.evidence.strip():
        raise HTTPException(400, "Evidence (a URL or a note naming the document) is required")
    await _exec("UPDATE channels SET usage_rights=?, usage_rights_evidence=?, usage_rights_by=?, usage_rights_at=? WHERE id=?",
                (body.usage_rights, body.evidence.strip(), body.by.strip() or request.scope.get("oc_principal") or "", now(), channel_id))
    return await get_channel(channel_id)


class RouteFilter(BaseModel):
    include: Optional[str] = None  # None = the channel's title filter
    exclude: str = ""


class RoutesIn(BaseModel):
    destination_ids: list[str]
    filters: dict[str, RouteFilter] = {}


@router.get("/api/strategies")
async def api_strategies():
    return [{"key": s.key, "label": s.label, "min_score": s.min_score, "max_clips": s.max_clips, "length": s.length,
             "layout": s.layout, "burn_hook": s.burn_hook, "sfx": s.sfx, "weights": s.score_weights} for s in strategies.STRATEGIES.values()]


@router.get("/api/routes")
async def api_list_routes():
    return await _rows("SELECT * FROM routes")


@router.put("/api/channels/{channel_id}/routes")
async def api_set_routes(channel_id: str, body: RoutesIn):
    """Which of your upload channels this source feeds. New clips get a publication row per route."""
    if not await get_channel(channel_id):
        raise HTTPException(404, "Channel not found")
    known = {d["id"] for d in await _rows("SELECT id FROM destinations")}
    if set(body.destination_ids) - known:
        raise HTTPException(400, "Unknown destination")
    for f in body.filters.values():
        for rx in (f.include or "", f.exclude):
            try:
                re.compile(rx)
            except re.error as e:
                raise HTTPException(400, f"Route filter is not a valid regex: {e}")
    await _exec("DELETE FROM routes WHERE channel_id = ?", (channel_id,))
    for did in body.destination_ids:
        f = body.filters.get(did, RouteFilter())
        await _exec("INSERT INTO routes (channel_id, destination_id, include_filter, exclude_filter) VALUES (?,?,?,?)",
                    (channel_id, did, f.include, f.exclude))
    return await _rows("SELECT * FROM routes WHERE channel_id = ?", (channel_id,))


# ---------------------------------------------------------------------------
# Destinations (your upload channels)
# ---------------------------------------------------------------------------

class DestinationIn(BaseModel):
    name: str
    url: str = ""
    slots: str = "12:00,18:00"
    strategy: str = "streamer"
    timezone: str = LOCAL_TZ


def _validate_dest(body: "DestinationIn") -> None:
    from zoneinfo import ZoneInfo
    if body.strategy not in strategies.STRATEGIES:
        raise HTTPException(400, f"strategy must be one of {list(strategies.STRATEGIES)}")
    try:
        ZoneInfo(body.timezone)
    except Exception:
        raise HTTPException(400, f"Unknown timezone '{body.timezone}' (use e.g. Asia/Kolkata)")


def _validate_slots(slots: str) -> str:
    times = [t.strip() for t in slots.split(",") if t.strip()]
    if not times or not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in times):
        raise HTTPException(400, "Posting times must be like 12:00,18:00 (24-hour)")
    return ",".join(sorted(set(times)))


@router.get("/api/destinations")
async def api_list_destinations():
    return await _rows("SELECT * FROM destinations ORDER BY name")


@router.post("/api/destinations", status_code=201)
async def api_create_destination(body: DestinationIn):
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    if await _rows("SELECT 1 FROM destinations WHERE name = ?", (body.name.strip(),)):
        raise HTTPException(409, "Destination already exists")
    did = str(uuid.uuid4())
    _validate_dest(body)
    await _exec("INSERT INTO destinations (id, name, url, slots, strategy, timezone, created_at) VALUES (?,?,?,?,?,?,?)",
                (did, body.name.strip(), body.url.strip(), _validate_slots(body.slots), body.strategy, body.timezone, now()))
    return (await _rows("SELECT * FROM destinations WHERE id = ?", (did,)))[0]


@router.put("/api/destinations/{dest_id}")
async def api_update_destination(dest_id: str, body: DestinationIn):
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    _validate_dest(body)
    await _exec("UPDATE destinations SET name = ?, url = ?, slots = ?, strategy = ?, timezone = ? WHERE id = ?",
                (body.name.strip(), body.url.strip(), _validate_slots(body.slots), body.strategy, body.timezone, dest_id))
    return (await _rows("SELECT * FROM destinations WHERE id = ?", (dest_id,)))[0]


@router.delete("/api/destinations/{dest_id}")
async def api_delete_destination(dest_id: str):
    if await _rows("SELECT 1 FROM publications WHERE destination_id = ? AND status != 'not_uploaded'", (dest_id,)):
        raise HTTPException(409, "This destination has publishing history; it can't be deleted")
    await _exec("DELETE FROM publications WHERE destination_id = ?", (dest_id,))
    await _exec("DELETE FROM routes WHERE destination_id = ?", (dest_id,))
    await _exec("DELETE FROM destinations WHERE id = ?", (dest_id,))
    return {"success": True}


# ---------------------------------------------------------------------------
# Clips
# ---------------------------------------------------------------------------

async def _clip_rows(where: str = "", params: tuple = ()) -> list[dict]:
    clips = await _rows(
        f"""SELECT c.*, p.title AS source_title, p.youtube_url AS source_url, p.video_id, p.kind AS source_kind,
                   ch.name AS channel_name, ch.usage_rights AS source_rights, ch.usage_rights_evidence AS source_rights_evidence
            FROM clips c JOIN projects p ON p.id = c.project_id LEFT JOIN channels ch ON ch.id = c.channel_id
            {where} ORDER BY c.created_at DESC""",
        params,
    )
    pubs = await _rows(
        """SELECT pb.*, d.name AS destination_name FROM publications pb
           JOIN destinations d ON d.id = pb.destination_id ORDER BY d.name"""
    )
    by_clip: dict[str, list] = {}
    for pb in pubs:
        by_clip.setdefault(pb["clip_id"], []).append(pb)
    for c in clips:
        c["hashtags"] = json.loads(c["hashtags"]) if c.get("hashtags") else []
        c["keywords"] = json.loads(c.pop("tags")) if c.get("tags") else []
        c["publications"] = by_clip.get(c["id"], [])
        c["review_status"] = c.get("review_status") or "generated"
        c["status"] = clip_status(c["review_status"], [p["status"] for p in c["publications"]])
        c["file_exists"] = bool(c.get("abs_path")) and os.path.exists(c["abs_path"])
        for k in ("scores", "warnings", "edit_notes"):
            c[k] = json.loads(c[k]) if c.get(k) else ({} if k != "warnings" else [])
        c["risk_ack"] = bool(c.get("risk_ack"))
        c["strategy"] = c.get("strategy") or "streamer"
        c["approval_problems"] = approval_problems(c)
    return clips


@router.get("/api/library/clips")
async def api_list_clips(q: str = "", channel: str = "", status: str = "", destination: str = "", date_from: str = "", date_to: str = ""):
    # ponytail: filtering in Python over the whole library; move to SQL if it passes ~10k clips
    clips = await _clip_rows()
    ql = q.lower().strip()
    out = []
    for c in clips:
        if channel and c["channel_id"] != channel:
            continue
        if status and c["status"] != status:
            continue
        if destination and not any(p["destination_id"] == destination and p["status"] != "not_uploaded" for p in c["publications"]):
            continue
        day = (c["created_at"] or "")[:10]
        if (date_from and day < date_from) or (date_to and day > date_to):
            continue
        if ql and ql not in " ".join([c["title"] or "", c["description"] or "", c["source_title"] or "", " ".join(c["hashtags"]), " ".join(c["keywords"])]).lower():
            continue
        out.append(c)
    return out


async def get_library_clip(clip_id: str) -> dict:
    rows = await _clip_rows("WHERE c.id = ?", (clip_id,))
    if not rows:
        raise HTTPException(404, "Clip not found")
    return rows[0]


@router.get("/api/library/clips/{clip_id}")
async def api_get_clip(clip_id: str):
    return await get_library_clip(clip_id)


class ClipPatch(BaseModel):
    review_status: Optional[str] = None
    title: Optional[str] = None
    description: Optional[str] = None
    hashtags: Optional[list[str]] = None
    keywords: Optional[list[str]] = None
    risk_ack: Optional[bool] = None


@router.patch("/api/library/clips/{clip_id}")
async def api_patch_clip(clip_id: str, body: ClipPatch):
    await get_library_clip(clip_id)
    if body.review_status is not None and body.review_status not in REVIEW_STATUSES:
        raise HTTPException(400, f"review_status must be one of {REVIEW_STATUSES}")
    if body.risk_ack is not None:
        await _exec("UPDATE clips SET risk_ack = ?, updated_at = ? WHERE id = ?", (int(body.risk_ack), now(), clip_id))
    if body.review_status == "ready":
        clip = await get_library_clip(clip_id)
        if problems := approval_problems(clip):
            raise HTTPException(400, "Can't approve: " + "; ".join(problems))
        ok, why = source_rights_ok(clip)
        if not ok:
            raise HTTPException(409, "Can't approve: " + why)
    sets, params = [], []
    for field, col, val in (("review_status", "review_status", body.review_status), ("title", "title", body.title),
                            ("description", "description", body.description)):
        if val is not None:
            if field in ("title", "description") and not val.strip():
                raise HTTPException(400, f"{field} can't be empty")
            sets.append(f"{col} = ?"); params.append(val.strip() if field != "review_status" else val)
    for col, val in (("hashtags", body.hashtags), ("tags", body.keywords)):
        if val is not None:
            if not [v for v in val if v.strip()]:
                raise HTTPException(400, f"{col} can't be empty")
            sets.append(f"{col} = ?"); params.append(json.dumps([v.strip() for v in val if v.strip()]))
    if sets:
        await _exec(f"UPDATE clips SET {', '.join(sets)}, updated_at = ? WHERE id = ?", (*params, now(), clip_id))
    if body.review_status is not None:
        await _apply_review(clip_id, body.review_status)
        import publisher  # circular at import time
        publisher.wake()
    return await get_library_clip(clip_id)


async def _apply_review(clip_id: str, review_status: str) -> None:
    """
    Approving schedules every not-yet-uploaded publication into its destination's next free slot;
    un-approving takes back slots that haven't been uploaded (no platform video id) yet.
    """
    if review_status == "ready":
        pubs = await _rows("""SELECT pb.id, d.slots, d.timezone, d.id AS did FROM publications pb JOIN destinations d ON d.id = pb.destination_id
                              WHERE pb.clip_id = ? AND pb.status = 'not_uploaded'""", (clip_id,))
        if not source_rights_ok(await get_library_clip(clip_id))[0]:
            pubs = []  # rights gate: no slot without documented usage rights
        for pb in pubs:
            taken = {r["scheduled_at"] for r in await _rows(
                "SELECT scheduled_at FROM publications WHERE destination_id = ? AND scheduled_at IS NOT NULL", (pb["did"],))}
            await _exec("UPDATE publications SET status = 'scheduled', scheduled_at = ?, updated_at = ? WHERE id = ?",
                        (next_slot(pb["slots"], taken, local_now(pb["timezone"])), now(), pb["id"]))
    else:
        await _exec("""UPDATE publications SET status = 'not_uploaded', scheduled_at = NULL, updated_at = ?
                       WHERE clip_id = ? AND status = 'scheduled' AND platform_video_id = ''""", (now(), clip_id))


class BulkStatus(BaseModel):
    clip_ids: list[str]
    review_status: str


@router.post("/api/library/clips/bulk-status")
async def api_bulk_status(body: BulkStatus):
    if body.review_status not in REVIEW_STATUSES:
        raise HTTPException(400, f"review_status must be one of {REVIEW_STATUSES}")
    skipped = {}
    for cid in body.clip_ids:
        if body.review_status == "ready":
            clip = await get_library_clip(cid)
            if problems := approval_problems(clip) or ([] if (r := source_rights_ok(clip))[0] else [r[1]]):
                skipped[cid] = problems
                continue
        await _exec("UPDATE clips SET review_status = ?, updated_at = ? WHERE id = ?", (body.review_status, now(), cid))
        await _apply_review(cid, body.review_status)
    return {"updated": len(body.clip_ids) - len(skipped), "skipped": skipped}


class PublicationIn(BaseModel):
    status: str
    upload_date: Optional[str] = None
    url: str = ""
    platform_video_id: str = ""
    notes: str = ""
    scheduled_at: Optional[str] = None  # 'YYYY-MM-DD HH:MM' local


@router.put("/api/library/clips/{clip_id}/publications/{dest_id}")
async def api_set_publication(clip_id: str, dest_id: str, body: PublicationIn):
    await get_library_clip(clip_id)
    if not await _rows("SELECT 1 FROM destinations WHERE id = ?", (dest_id,)):
        raise HTTPException(404, "Destination not found")
    if body.status not in PUBLICATION_STATUSES:
        raise HTTPException(400, f"status must be one of {PUBLICATION_STATUSES}")
    if body.scheduled_at and not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", body.scheduled_at):
        raise HTTPException(400, "scheduled_at must be 'YYYY-MM-DD HH:MM'")
    old = await _rows("SELECT platform_video_id, scheduled_at FROM publications WHERE clip_id = ? AND destination_id = ?", (clip_id, dest_id))
    if (old and old[0]["platform_video_id"] or body.platform_video_id.strip()) and (body.scheduled_at or None) != (old[0]["scheduled_at"] if old else None):
        ok, why = source_rights_ok(await get_library_clip(clip_id))
        if not ok:  # a reschedule would be pushed to YouTube by the publisher
            raise HTTPException(409, "Can't reschedule an uploaded video: " + why)
    upload_date = body.upload_date or (now()[:10] if body.status not in ("not_uploaded", "scheduled", "failed") else None)
    await _exec(
        """INSERT INTO publications (id, clip_id, destination_id, status, upload_date, url, platform_video_id, notes, scheduled_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(clip_id, destination_id) DO UPDATE SET status=excluded.status, upload_date=excluded.upload_date,
             url=excluded.url, platform_video_id=excluded.platform_video_id, notes=excluded.notes,
             scheduled_at=excluded.scheduled_at, updated_at=excluded.updated_at""",
        (str(uuid.uuid4()), clip_id, dest_id, body.status, upload_date, body.url.strip(), body.platform_video_id.strip(), body.notes,
         body.scheduled_at or None, now()),
    )
    return await get_library_clip(clip_id)


@router.post("/api/library/clips/{clip_id}/reveal")
async def api_reveal(clip_id: str):
    """Open Finder with this exact clip selected (the path comes from the DB, never the request)."""
    clip = await get_library_clip(clip_id)
    if not clip["file_exists"]:
        raise HTTPException(404, f"File is missing on disk: {clip.get('abs_path')}")
    subprocess.run(["open", "-R", clip["abs_path"]], check=False)
    return {"path": clip["abs_path"]}


@router.get("/api/library/clips/{clip_id}/video")
async def api_video(clip_id: str):
    clip = await get_library_clip(clip_id)
    if not clip["file_exists"]:
        raise HTTPException(404, "File is missing on disk")
    return FileResponse(clip["abs_path"], media_type="video/mp4")


@router.get("/api/library/clips/{clip_id}/thumb")
async def api_thumb(clip_id: str):
    clip = await get_library_clip(clip_id)
    t = clip.get("thumbnail_path")
    if not t or not os.path.exists(t):
        raise HTTPException(404, "No thumbnail")
    return FileResponse(t, media_type="image/jpeg")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------

@router.get("/api/dashboard")
async def api_dashboard():
    import production  # type: ignore  # local import: production imports library
    clips = await _clip_rows()
    totals = {s: 0 for s in REVIEW_STATUSES + PUBLICATION_STATUSES[1:]}
    for c in clips:
        totals[c["status"]] += 1
    failed = await _rows("SELECT COUNT(*) AS n FROM projects WHERE status = 'error'")
    return {
        "active_channels": len([c for c in await list_channels() if c["active"]]),
        "total_clips": len(clips),
        "totals": totals,
        "failed_jobs": failed[0]["n"],
        "channels": await list_channels(),
        "production": await production.status(),
    }

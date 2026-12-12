"""
library.py — Multi-channel clip library: channels (source creators), upload destinations,
per-clip publication records, production jobs and the dashboard.

Channels are the creators clips are cut FROM (e.g. Kai Cenat). Destinations are the
YouTube channels clips are uploaded TO. A clip has a review status of its own
(generated / ready / rejected) and one independent publication record per destination.
"""

import base64
import hashlib
import json
import os
import re
import subprocess
import uuid
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException, Request  # type: ignore
from fastapi.responses import FileResponse  # type: ignore
from pydantic import BaseModel  # type: ignore

import database  # type: ignore
import engagement  # type: ignore
import strategies  # type: ignore

router = APIRouter()

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_LIBRARY_DIR = os.path.abspath(os.getenv("LIBRARY_DIR", os.path.join(ROOT, "library")))

USAGE_RIGHTS = ("none", "permission", "licensed", "own", "campaign", "cc_by")
CC_BY = "Creative Commons Attribution"  # how yt-dlp reports YouTube's CC BY licence; anything else is a standard licence  # a source creator's documented permission for us to publish clips of their content
CAMPAIGN_PLATFORMS = ("youtube", "tiktok", "instagram", "x")
PLATFORMS = ("youtube", "instagram", "threads")  # where a destination publishes
PLATFORM_NAMES = {"youtube": "YouTube", "instagram": "Instagram", "threads": "Threads", "tiktok": "TikTok", "x": "X"}
EVIDENCE_DIR = os.path.join(ROOT, "data", "evidence")
BRAND_DIR = os.path.join(ROOT, "assets", "brand")  # <destination id>.png: the upload channel's logo, burned in by the edit pass
REVIEW_STATUSES = ("generated", "ready", "needs_edit", "rejected")  # needs_edit: approved in principle, held back until edited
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
    Rejected or needs-edit wins; otherwise the furthest any destination got; otherwise the review status.
    """
    if review_status in ("rejected", "needs_edit"):
        return review_status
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


def source_rights_ok(clip: dict, platform: str = "youtube") -> tuple[bool, str]:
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
    if rights == "campaign":  # scoped, not blanket: anything missing or outside the scope fails closed
        try:
            t = json.loads(clip.get("source_rights_terms") or "")
            name, scope = t["name"], t["scope"]
            in_scope = re.search(t["scope_pattern"], clip.get("source_title") or "", re.I)
        except (ValueError, KeyError, TypeError, re.error):
            return False, "the campaign authorization record is incomplete; record it again on the Channels page"
        if not (t.get("joined") and t.get("rules_checked")):
            return False, f"campaign '{name}' is not active (not joined, ended, or its rules not checked)"
        if platform not in t.get("platforms", []):
            return False, f"campaign '{name}' doesn't cover {PLATFORM_NAMES.get(platform, platform)}"
        if t.get("streams_only", True) and not (clip.get("source_kind") == "live" or clip.get("source_live_status") == "was_live"):
            return False, f"outside campaign '{name}': it only covers streams, and this source isn't a recorded livestream"
        if not clip.get("source_title") or not in_scope:
            return False, f"outside campaign '{name}': it only covers {scope}, and this source ('{clip.get('source_title') or 'unknown'}') isn't one"
    if rights == "cc_by":  # per video, not per channel: the source video itself must carry YouTube's CC BY licence
        try:
            lic = json.loads(clip.get("source_license") or "")["license"]
        except (ValueError, KeyError, TypeError):
            lic = ""
        if not lic.startswith(CC_BY):
            return False, f"the source video's own licence isn't Creative Commons Attribution (recorded: {lic or 'nothing'})"
    return True, ""


COMMERCIAL_RIGHTS = ("campaign", "licensed", "own")  # a paid campaign, a licence or our own content; credit-only (cc_by), permission and none: not cleared


def rights_commercial(rights: Optional[str]) -> bool:
    """Whether a source's recorded rights type clears commercial use (the user's rule: from the rights type, nothing else)."""
    return rights in COMMERCIAL_RIGHTS


def campaign_terms(clip: dict, platform: str = "youtube") -> Optional[dict]:
    """The campaign whose rules this clip publishes under (disclosure etc.), or None when its rights aren't a campaign."""
    return json.loads(clip["source_rights_terms"]) if clip.get("source_rights") == "campaign" and source_rights_ok(clip, platform)[0] else None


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
    proj = await _rows("SELECT id, video_id FROM projects WHERE id = ?", (project_id,))
    eng = engagement.measure(proj[0], start, end) if proj else None
    await _exec("UPDATE clips SET strategy = ?, engagement = ? WHERE id = ?", (strategy, json.dumps(eng) if eng else None, clip_id))
    # a clip only goes to the routed channels whose strategy picked it
    for r in await _rows("""SELECT r.destination_id FROM routes r JOIN destinations d ON d.id = r.destination_id
                            WHERE r.channel_id = ? AND d.strategy = ?""", (channel_id, strategy)):
        await _exec("INSERT OR IGNORE INTO publications (id, clip_id, destination_id, updated_at) VALUES (?,?,?,?)",
                    (str(uuid.uuid4()), clip_id, r["destination_id"], ts))


# A clip that reached a platform (its stats feed learning.py) or that an original uses as a petal is never deleted.
_DELETABLE = """NOT EXISTS (SELECT 1 FROM publications p WHERE p.clip_id = c.id AND (p.status != 'not_uploaded' OR COALESCE(p.platform_video_id, '') != ''))
    AND NOT EXISTS (SELECT 1 FROM original_assets a WHERE a.manifest LIKE '%petal:' || c.id || '%')"""


async def deletable_clips(where: str, params: tuple = ()) -> list[dict]:
    """Clips matching `where` (SQL on alias c, internal callers only) that are safe to delete."""
    return await _rows(f"SELECT c.id, c.title, c.created_at, c.review_status, c.abs_path, c.thumbnail_path FROM clips c WHERE ({where}) AND {_DELETABLE}", params)


async def delete_clips(where: str, params: tuple = ()) -> list[str]:
    """Delete the deletable clips matching `where`: their files, their publication rows and their clip rows. Projects stay,
    so the nightly run still knows these sources were processed and never cuts them again."""
    gone = []
    for c in await deletable_clips(where, params):
        base = os.path.basename(c["abs_path"] or "")
        for f in (c["abs_path"], c["thumbnail_path"], base and os.path.join(DEFAULT_LIBRARY_DIR, ".originals", base),
                  os.path.join(ROOT, "tmp", f"disclosed-{c['id']}.mp4")):
            if f and os.path.exists(f):
                os.remove(f)
        await _exec("DELETE FROM publications WHERE clip_id = ?", (c["id"],))
        await _exec("DELETE FROM clips WHERE id = ?", (c["id"],))
        gone.append(c["id"])
    return gone


async def purge_rejected(days: int = 30) -> list[str]:
    """Daily: delete clips rejected more than `days` ago."""
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(sep=" ", timespec="seconds")
    # ponytail: updated_at stands in for a rejected_at; touching a rejected clip restarts its 30 days (only ever later, never sooner)
    return await delete_clips("c.review_status = 'rejected' AND c.updated_at < ?", (cutoff,))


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
            -- every moment a strategy scored, rendered or not: the ranked pool and the selection record of each experiment
            CREATE TABLE IF NOT EXISTS candidates (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                strategy TEXT NOT NULL,
                start_time REAL NOT NULL,
                end_time REAL NOT NULL,
                moment_score REAL,
                moment_type TEXT,
                scores TEXT,
                title TEXT,
                hook TEXT,
                reason TEXT,
                selected INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            -- latest performance of each published video (Data API counts; Analytics API retention when granted)
            CREATE TABLE IF NOT EXISTS video_stats (
                platform_video_id TEXT PRIMARY KEY,
                destination_id TEXT NOT NULL,
                clip_id TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                views INTEGER, likes INTEGER, comments INTEGER,
                shares INTEGER, avg_view_pct REAL, avg_view_s REAL, subs_gained INTEGER
            );
            """
        )
        new_cols = {
            "channels": ["copy_style TEXT NOT NULL DEFAULT ''", r"exclude_filter TEXT NOT NULL DEFAULT '\btrailer\b|\bteaser\b'",
                         "usage_rights TEXT NOT NULL DEFAULT 'none'", "usage_rights_evidence TEXT NOT NULL DEFAULT ''",
                         "usage_rights_by TEXT NOT NULL DEFAULT ''", "usage_rights_at TEXT",
                         "usage_rights_terms TEXT NOT NULL DEFAULT ''"],  # JSON for a campaign: name, url, screenshot, scope, platforms, rules
            "destinations": ["slots TEXT NOT NULL DEFAULT '12:00,18:00'", "strategy TEXT NOT NULL DEFAULT 'streamer'",
                             f"timezone TEXT NOT NULL DEFAULT '{LOCAL_TZ}'", "yt_channel_id TEXT", "yt_channel_title TEXT",
                             "yt_refresh_expires_at TEXT",
                             "platform TEXT NOT NULL DEFAULT 'youtube'", "ig_user_id TEXT", "ig_username TEXT",
                             "trend_keywords TEXT"],  # comma-separated niche keywords for trends.py  # set when Google limits the sign-in (app in Testing: 7 days); NULL = no expiry
            # NULL include = use the source channel's title filter; '' = every title. exclude adds to the channel's.
            "routes": ["include_filter TEXT", "exclude_filter TEXT NOT NULL DEFAULT ''"],
            "publications": ["scheduled_at TEXT", "error TEXT", "upload_state TEXT NOT NULL DEFAULT ''", "attempts INTEGER NOT NULL DEFAULT 0",
                             "next_attempt_at TEXT", "upload_progress INTEGER NOT NULL DEFAULT 0",
                             "yt_publish_at TEXT",
                             # set only when a person approves the clip; required to upload; cleared by the upload it allowed.
                             # One approval = one upload: a row put back to 'scheduled' any other way never uploads.
                             "approved_at TEXT",
                             # the clip's file changed (edit pass) after this video went up: approving again replaces the video
                             "stale_upload INTEGER NOT NULL DEFAULT 0"],  # what we last set on YouTube: an ISO publishAt, or 'public'; NULL = not ours/unknown
            "projects": ["strategy TEXT NOT NULL DEFAULT 'streamer'", "channel_id TEXT", "video_id TEXT", "kind TEXT DEFAULT 'manual'", "run_id TEXT",
                         "error TEXT", "queued_at TEXT", "started_at TEXT", "finished_at TEXT", "source_path TEXT",
                         "attempts INTEGER NOT NULL DEFAULT 0", "source_live_status TEXT",
                         "source_license TEXT"],  # JSON {license, uploader, uploader_url, checked_at}, read from the video at discovery  # yt-dlp live_status: 'was_live' = a stream VOD
            "clips": ["channel_id TEXT", "description TEXT", "hook TEXT", "abs_path TEXT", "thumbnail_path TEXT",
                      "review_status TEXT DEFAULT 'generated'", "updated_at TEXT", "audio_note TEXT", "sfx TEXT",
                      "strategy TEXT NOT NULL DEFAULT 'streamer'", "moment_score REAL", "moment_type TEXT", "scores TEXT",
                      "warnings TEXT", "risk_ack INTEGER NOT NULL DEFAULT 0", "edit_notes TEXT",
                      "review_verdict TEXT",  # JSON: a reviewer's approve/reject/revise with reasons, tied to the version reviewed
                      "engagement TEXT"],  # JSON: what the audience did at this moment (engagement.measure), NULL = no data
            # an original's stats carry its contentId (clip_id is then ''); saves come from Instagram insights
            "video_stats": ["content_id TEXT", "saves INTEGER",
                            "retention TEXT",  # JSON [[time ratio, watch ratio, vs similar videos], ...] from YouTube Analytics
                            "skip_rate REAL"],  # % who swiped away at the start (Instagram reels_skip_rate)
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
        await _exec("UPDATE channels SET usage_rights='none', usage_rights_evidence='', usage_rights_by='', usage_rights_at=NULL, usage_rights_terms='' WHERE id=?",
                    (channel_id,))
    return await get_channel(channel_id)


class CampaignIn(BaseModel):
    """A creator campaign we joined (e.g. on Content Rewards): it authorizes clips of that scope only, not the creator's other content."""
    name: str
    url: str
    joined: bool                # False = left or ended: the authorization stops
    scope: str                  # what it covers, in words: "Kai Cenat's GTA 6 streams"
    scope_pattern: str          # regex a clip's source video title must match
    platforms: list[str]
    rules: str                  # the campaign's requirements as read on its page after joining
    rules_checked: bool         # a person read the full rules and the clips can meet them
    streams_only: bool = True   # covers livestream footage only (live captures and stream VODs), not edited uploads
    screenshot: str = ""        # data:image/...;base64 proof of joining; empty keeps the one on file


class RightsIn(BaseModel):
    usage_rights: str
    evidence: str = ""  # a URL or a note naming the document; required unless the status is "none"
    by: str = ""        # the person recording it; defaults to the calling principal
    campaign: Optional[CampaignIn] = None  # required when usage_rights is "campaign"


def _campaign_terms(channel_id: str, c: CampaignIn, old_terms: str) -> dict:
    if not c.name.strip() or not re.match(r"https://\S+$", c.url.strip()) or not c.scope.strip() or not c.rules.strip():
        raise HTTPException(400, "A campaign needs its name, https URL, scope and the rules as read on its page")
    try:
        re.compile(c.scope_pattern)
    except re.error as e:
        raise HTTPException(400, f"Scope pattern isn't a valid regex: {e}")
    if not c.scope_pattern.strip() or re.search(c.scope_pattern, "", re.I):
        raise HTTPException(400, "Scope pattern must match specific source titles, not everything")
    if not c.platforms or set(c.platforms) - set(CAMPAIGN_PLATFORMS):
        raise HTTPException(400, f"platforms must be some of {CAMPAIGN_PLATFORMS}")
    shot = (json.loads(old_terms).get("screenshot") if old_terms else None) or {}
    if c.screenshot:
        m = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=\s]+)", c.screenshot)
        data = base64.b64decode(m.group(2)) if m else b""
        if not data or len(data) > 10 * 1024 * 1024 or not data[:12].startswith((b"\x89PNG", b"\xff\xd8\xff", b"RIFF")):
            raise HTTPException(400, "Screenshot must be a PNG, JPEG or WebP image under 10 MB")
        os.makedirs(EVIDENCE_DIR, exist_ok=True)
        path = os.path.join(EVIDENCE_DIR, f"{channel_id}-{datetime.now():%Y%m%d%H%M%S}.{m.group(1).replace('jpeg', 'jpg')}")
        with open(path, "wb") as f:
            f.write(data)
        shot = {"path": os.path.relpath(path, ROOT), "sha256": hashlib.sha256(data).hexdigest(), "saved_at": now()}
    if not shot:
        raise HTTPException(400, "A screenshot proving you joined the campaign is required")
    return {"name": c.name.strip(), "url": c.url.strip(), "joined": c.joined, "scope": c.scope.strip(), "scope_pattern": c.scope_pattern,
            "platforms": sorted(set(c.platforms)), "streams_only": c.streams_only, "rules": c.rules.strip(), "rules_checked": c.rules_checked, "screenshot": shot}


@router.put("/api/channels/{channel_id}/rights")
async def api_set_rights(channel_id: str, body: RightsIn, request: Request):
    """Record whether we may publish clips of this creator. Only the ui principal can call this (see security.POLICY)."""
    ch = await get_channel(channel_id)
    if not ch:
        raise HTTPException(404, "Channel not found")
    if body.usage_rights not in USAGE_RIGHTS:
        raise HTTPException(400, f"usage_rights must be one of {USAGE_RIGHTS}")
    terms, evidence = "", body.evidence.strip()
    if body.usage_rights == "campaign":
        if not body.campaign:
            raise HTTPException(400, "Campaign details are required for campaign authorization")
        t = _campaign_terms(channel_id, body.campaign, ch.get("usage_rights_terms") or "")
        terms = json.dumps(t)
        evidence = evidence or f"{t['url']} (screenshot {t['screenshot']['path']}, sha256 {t['screenshot']['sha256'][:12]})"
    if body.usage_rights == "cc_by":
        evidence = evidence or "each source video's own YouTube licence is read at discovery; only CC BY videos are queued or uploaded"
    if body.usage_rights != "none" and not evidence:
        raise HTTPException(400, "Evidence (a URL or a note naming the document) is required")
    await _exec("UPDATE channels SET usage_rights=?, usage_rights_evidence=?, usage_rights_by=?, usage_rights_at=?, usage_rights_terms=? WHERE id=?",
                (body.usage_rights, evidence, body.by.strip() or request.scope.get("oc_principal") or "", now(), terms, channel_id))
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
    known = {d["id"]: d for d in await _rows("SELECT id, name, strategy FROM destinations")}
    if set(body.destination_ids) - set(known):
        raise HTTPException(400, "Unknown destination")
    for did in body.destination_ids:
        if not strategies.get(known[did]["strategy"]).takes_clips:
            raise HTTPException(400, f"{known[did]['name']} publishes only originals: it can't be a route for clips")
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
    platform: str = "youtube"


def _validate_dest(body: "DestinationIn") -> None:
    from zoneinfo import ZoneInfo
    if body.platform not in PLATFORMS:
        raise HTTPException(400, f"Platform must be one of {', '.join(PLATFORMS)}")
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
    await _exec("INSERT INTO destinations (id, name, url, slots, strategy, timezone, platform, created_at) VALUES (?,?,?,?,?,?,?,?)",
                (did, body.name.strip(), body.url.strip(), _validate_slots(body.slots), body.strategy, body.timezone, body.platform, now()))
    return (await _rows("SELECT * FROM destinations WHERE id = ?", (did,)))[0]


@router.put("/api/destinations/{dest_id}")
async def api_update_destination(dest_id: str, body: DestinationIn):
    if not body.name.strip():
        raise HTTPException(400, "Name is required")
    _validate_dest(body)
    await _exec("UPDATE destinations SET name = ?, url = ?, slots = ?, strategy = ?, timezone = ?, platform = ? WHERE id = ?",
                (body.name.strip(), body.url.strip(), _validate_slots(body.slots), body.strategy, body.timezone, body.platform, dest_id))
    return (await _rows("SELECT * FROM destinations WHERE id = ?", (dest_id,)))[0]


def logo_path(dest_id: str) -> str:
    return os.path.join(BRAND_DIR, f"{dest_id}.png")


def save_logo(dest_id: str, data: bytes) -> None:
    """Any image Pillow reads, stored as a PNG of at most 512px. ValueError when it isn't an image."""
    import io
    from PIL import Image  # type: ignore
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise ValueError("that file isn't an image")
    im = im.convert("RGBA")
    im.thumbnail((512, 512))
    os.makedirs(BRAND_DIR, exist_ok=True)
    im.save(logo_path(dest_id) + ".tmp", "PNG")
    os.replace(logo_path(dest_id) + ".tmp", logo_path(dest_id))


async def _destination(dest_id: str) -> dict:
    rows = await _rows("SELECT * FROM destinations WHERE id = ?", (dest_id,))
    if not rows:
        raise HTTPException(404, "Upload channel not found")
    return rows[0]


@router.get("/api/destinations/{dest_id}/logo")
async def api_get_logo(dest_id: str):
    p = logo_path((await _destination(dest_id))["id"])
    if not os.path.exists(p):
        raise HTTPException(404, "No logo yet")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.put("/api/destinations/{dest_id}/logo")
async def api_upload_logo(dest_id: str, request: Request):
    d = await _destination(dest_id)
    data = await request.body()
    if len(data) > 5_000_000:
        raise HTTPException(413, "Keep the logo under 5 MB")
    try:
        save_logo(d["id"], data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"success": True}


def _profile_picture_url(d: dict) -> Optional[str]:
    """The channel's own picture, through the account it's connected with (YouTube or Meta). None: not connected."""
    import instagram, publisher  # circular at import time
    if d["platform"] == "youtube":
        if not (publisher.service_factory or os.path.exists(publisher.token_path(d["id"]))):
            return None
        items = publisher._service(d["id"]).channels().list(part="snippet", mine=True).execute().get("items") or [{}]
        th = (items[0].get("snippet") or {}).get("thumbnails") or {}
        return next((th[k]["url"] for k in ("high", "medium", "default") if k in th), "")
    tok = instagram._load_token(d["id"])
    if not tok:
        return None
    threads = tok.get("graph") == instagram.THREADS
    field = "threads_profile_picture_url" if threads else "profile_picture_url"
    return instagram._call("GET", "me" if threads else tok["user_id"], tok["access_token"], tok.get("graph", instagram.GRAPH), fields=field).get(field, "")


@router.post("/api/destinations/{dest_id}/logo/fetch")
async def api_fetch_logo(dest_id: str):
    import asyncio
    import httpx  # type: ignore
    d = await _destination(dest_id)
    try:
        url = await asyncio.to_thread(_profile_picture_url, d)
    except Exception as e:
        raise HTTPException(502, f"Couldn't read {d['name']}'s profile picture: {type(e).__name__}")
    if url is None:
        raise HTTPException(409, f"Connect {d['name']} first, or upload a logo")
    if not url:
        raise HTTPException(404, f"{d['name']} has no profile picture")
    r = await asyncio.to_thread(httpx.get, url, timeout=30, follow_redirects=True)
    try:
        r.raise_for_status()
        save_logo(d["id"], r.content)
    except Exception as e:
        raise HTTPException(502, f"Couldn't download {d['name']}'s profile picture: {e}")
    return {"success": True}


@router.delete("/api/destinations/{dest_id}")
async def api_delete_destination(dest_id: str):
    if await _rows("SELECT 1 FROM publications WHERE destination_id = ? AND status != 'not_uploaded'", (dest_id,)):
        raise HTTPException(409, "This destination has publishing history; it can't be deleted")
    await _exec("DELETE FROM publications WHERE destination_id = ?", (dest_id,))
    await _exec("DELETE FROM routes WHERE destination_id = ?", (dest_id,))
    await _exec("DELETE FROM destinations WHERE id = ?", (dest_id,))
    if os.path.exists(logo_path(dest_id)):
        os.remove(logo_path(dest_id))
    return {"success": True}


# ---------------------------------------------------------------------------
# Clips
# ---------------------------------------------------------------------------

async def _clip_rows(where: str = "", params: tuple = ()) -> list[dict]:
    clips = await _rows(
        f"""SELECT c.*, p.title AS source_title, p.youtube_url AS source_url, p.video_id, p.kind AS source_kind, p.source_live_status, p.source_license,
                   ch.name AS channel_name, ch.usage_rights AS source_rights, ch.usage_rights_evidence AS source_rights_evidence, ch.usage_rights_terms AS source_rights_terms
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
        c["engagement"] = json.loads(c["engagement"]) if c.get("engagement") else None
        for k in ("scores", "warnings", "edit_notes"):
            c[k] = json.loads(c[k]) if c.get(k) else ({} if k != "warnings" else [])
        c["risk_ack"] = bool(c.get("risk_ack"))
        c["strategy"] = c.get("strategy") or "streamer"
        c["approval_problems"] = approval_problems(c)
        v = json.loads(c["review_verdict"]) if c.get("review_verdict") else None
        c["review_verdict"] = v and {**v, "current": v.get("fingerprint") == verdict_fingerprint(c)}
        # "Approve recommended" offers only these; the approval itself still runs every check (bulk-status, by a person)
        c["recommended"] = bool(v and v["verdict"] == "approve" and c["review_verdict"]["current"] and c["review_status"] == "generated"
                                and not c["approval_problems"] and source_rights_ok(c)[0]
                                and (c["engagement"] is None or c["engagement"]["ok"]))  # audience data, where it exists, gates it
    return clips


def verdict_fingerprint(c: dict) -> str:
    """What a review saw: the rendered file and its metadata. Any re-render or edit makes an old verdict stale."""
    st = os.stat(c["abs_path"]) if c.get("abs_path") and os.path.exists(c["abs_path"]) else None
    seen = [st.st_size if st else 0, st.st_mtime_ns if st else 0, c.get("title"), c.get("hook"), c.get("description"), c.get("hashtags")]
    return hashlib.sha256(json.dumps(seen, ensure_ascii=False).encode()).hexdigest()


async def record_verdict(clip_id: str, verdict: str, reasons: list[str], by: str) -> dict:
    """A review recommendation, never an approval. 'reject' also rejects the clip (no publishing, reversible)."""
    if verdict not in ("approve", "reject", "revise") or not reasons:
        raise ValueError("verdict must be approve, reject or revise, with at least one reason")
    c = await get_library_clip(clip_id)
    v = {"verdict": verdict, "reasons": reasons, "by": by, "at": now(), "fingerprint": verdict_fingerprint(c)}
    await _exec("UPDATE clips SET review_verdict = ?, updated_at = ? WHERE id = ?", (json.dumps(v, ensure_ascii=False), now(), clip_id))
    if verdict == "reject" and c["review_status"] == "generated":
        await _exec("UPDATE clips SET review_status = 'rejected', updated_at = ? WHERE id = ?", (now(), clip_id))
    return await get_library_clip(clip_id)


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
        if ql and ql.lstrip("#") not in c["id"] and ql not in " ".join([c["title"] or "", c["description"] or "", c["source_title"] or "", " ".join(c["hashtags"]), " ".join(c["keywords"])]).lower():
            continue
        out.append(c)
    return out


async def find_clip_id(ref: str) -> str:
    """A full id or the short one the Library shows (#03f83497, the file name's suffix): unique, or an error that says why."""
    ids = [r["id"] for r in await _rows("SELECT id FROM clips WHERE id LIKE ?", (ref.strip().lstrip("#").lower() + "%",))]
    if len(ids) != 1 or len(ref.strip().lstrip("#")) < 6:
        raise HTTPException(404 if not ids else 400, f"No clip {ref}" if not ids else f"{ref} is ambiguous: give at least 6 characters, matching one clip")
    return ids[0]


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
        if _editing(clip_id):
            raise HTTPException(409, "Can't approve while its edit pass is running")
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


# A publication with what slot placement needs. rank: clips from a live stream outrank everything else, newer streams first.
_SLOT_SQL = """SELECT pb.id, pb.status, pb.scheduled_at, pb.platform_video_id, pb.yt_publish_at, d.id AS did, d.slots, d.timezone,
                      c.channel_id, ch.usage_rights AS source_rights, ch.usage_rights_evidence AS source_rights_evidence,
                      ch.usage_rights_terms AS source_rights_terms, p.title AS source_title, p.kind AS source_kind, p.source_live_status, p.source_license,
                      CASE WHEN p.kind = 'live' THEN COALESCE(p.queued_at, '') ELSE '' END AS rank
               FROM publications pb JOIN destinations d ON d.id = pb.destination_id JOIN clips c ON c.id = pb.clip_id
               LEFT JOIN projects p ON p.id = c.project_id LEFT JOIN channels ch ON ch.id = c.channel_id"""


async def _place(pb: dict) -> None:
    """
    Give pb the earliest slot that is free or held by a lower-ranked Short that can still be moved; that Short is placed
    again the same way (so it can only push something ranked lower still). Never deletes or unschedules anything.
    Movable: scheduled, more than 10 minutes out, and, if already on YouTube, a move the publisher can push (sync_schedules).
    """
    held = await _rows(_SLOT_SQL + " WHERE pb.destination_id = ? AND pb.scheduled_at IS NOT NULL AND pb.id != ?", (pb["did"], pb["id"]))
    at = local_now(pb["timezone"])
    soon = (at + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M")
    movable = lambda h: (h["rank"] < pb["rank"] and h["status"] == "scheduled" and h["scheduled_at"] > soon
                         and (not h["platform_video_id"] or (h["yt_publish_at"] and source_rights_ok(h)[0])))
    slot = next_slot(pb["slots"], {h["scheduled_at"] for h in held if not movable(h)}, at)
    await _exec("UPDATE publications SET scheduled_at = ?, updated_at = ? WHERE id = ?", (slot, now(), pb["id"]))
    for h in held:
        if h["scheduled_at"] == slot:
            await _place(h)  # displaced: rescheduled, never dropped; the publisher pushes the new time to YouTube


async def mark_uploads_stale(clip_id: str) -> None:
    """The clip's file was rewritten (edit pass, commentary, repair): a video already up is the old cut, so approving again
    replaces it (publisher.replace_stale) instead of releasing it. Every in-app writer of a clip's file calls this;
    a file changed outside the app isn't noticed."""
    await _exec("""UPDATE publications SET stale_upload = 1 WHERE clip_id = ? AND platform_video_id != '' AND upload_state = 'done'
                   AND status != 'published'""", (clip_id,))


def _editing(clip_id: str) -> bool:
    import repair  # circular at import time
    return clip_id in repair._running


async def _apply_review(clip_id: str, review_status: str) -> None:
    """
    Approving schedules every not-yet-uploaded publication into its destination's next slot, live clips first (_place),
    and gives a video that was un-approved after upload (kept private on YouTube) a slot again: sync_schedules pushes it,
    or, if the file was edited since (stale_upload), publisher.replace_stale swaps the video for the edited file.
    Un-approving takes back slots that haven't been uploaded (no platform video id) yet.
    """
    if review_status == "ready":
        # an edited clip's old video may still be 'scheduled' if the revoke tick hasn't run yet: it needs replacing too
        pubs = await _rows(_SLOT_SQL + """ WHERE pb.clip_id = ? AND (pb.status = 'not_uploaded'
                                         OR (pb.status = 'uploaded' AND pb.upload_state = 'done' AND pb.platform_video_id != '')
                                         OR (pb.status = 'scheduled' AND pb.stale_upload = 1 AND pb.platform_video_id != ''))""", (clip_id,))
        if not source_rights_ok(await get_library_clip(clip_id))[0]:
            pubs = []  # rights gate: no slot without documented usage rights
        for pb in pubs:
            await _place(pb)
            await _exec("""UPDATE publications SET status = 'scheduled', approved_at = ?, error = NULL, updated_at = ?,
                           yt_publish_at = CASE WHEN platform_video_id != '' THEN '' ELSE yt_publish_at END WHERE id = ?""",
                        (now(), now(), pb["id"]))  # '': YouTube holds no publishAt for it now, so sync_schedules pushes the slot
    else:
        await _exec("""UPDATE publications SET status = 'not_uploaded', scheduled_at = NULL, approved_at = NULL, updated_at = ?
                       WHERE clip_id = ? AND status = 'scheduled' AND platform_video_id = ''""", (now(), clip_id))


class NeedsEdit(BaseModel):
    fixes: list[str]  # what the edit has to add: "branding", "hook", "originality"
    note: str = ""


@router.post("/api/library/clips/{clip_id}/needs-edit")
async def api_needs_edit(clip_id: str, body: NeedsEdit):
    """
    Approved in principle but not as it stands: held out of scheduling (like un-approving), the fixes recorded as a
    'revise' verdict, and the edit pass started (repair.edit_pass). Only a person's approval schedules it again.
    """
    reasons = [f.strip() for f in body.fixes if f.strip()] + ([body.note.strip()] if body.note.strip() else [])
    if not reasons:
        raise HTTPException(400, "Say what needs editing")
    import publisher, repair  # circular at import time
    if any(p["status"] == "published" for p in (await get_library_clip(clip_id))["publications"]):
        raise HTTPException(409, "This clip is already public; edit a copy instead")
    if clip_id in repair._running:
        raise HTTPException(409, "An edit pass is already running on this clip")
    await _exec("UPDATE clips SET review_status = 'needs_edit', updated_at = ? WHERE id = ?", (now(), clip_id))
    await _apply_review(clip_id, "needs_edit")
    await record_verdict(clip_id, "revise", reasons, "you")
    publisher.wake()  # revokes a schedule already pushed to YouTube
    await repair.start_edit_pass(clip_id, body.fixes)
    return await get_library_clip(clip_id)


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
            if problems := (["its edit pass is still running"] if _editing(cid) else
                            approval_problems(clip) or ([] if (r := source_rights_ok(clip))[0] else [r[1]])):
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
    old = await _rows("SELECT platform_video_id, scheduled_at, status FROM publications WHERE clip_id = ? AND destination_id = ?", (clip_id, dest_id))
    if body.status == "scheduled" and not body.platform_video_id.strip() and not (old and old[0]["status"] == "scheduled" and not old[0]["platform_video_id"]):
        # Only approval queues an upload. Moving an approved, not-yet-uploaded slot is fine; creating one here is not.
        raise HTTPException(409, "Approve the clip to schedule it: an upload can only be queued by approval")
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

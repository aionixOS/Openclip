"""
originals.py — finished videos ("originals") delivered by Creative Studio (docs/contracts/CREATIVE-STUDIO-CONTRACT.md):
their tables, the one human step (approve to publish) and the uploader. Kept apart from creator clips: own tables, own
loop, no strategies, no slots. Ingest itself is in ingest.py.

Publication lifecycle (one row per contentId x destination):
    awaiting_approval -> approved -> uploading -> published
    uploading -> failed_retryable (backs off, tried again) | failed_terminal (needs a person: an edit reopens it)
    a quota wait stays 'approved' with next_attempt_at (deferred, not failed)
    awaiting_approval | approved -> rejected (a person turned it down before the upload started; terminal, approval cleared)
An approval is {approved_by, approved_at, approval_hash}. The uploader recomputes the hash before every platform call; a
mismatch (or a lost rights/destination permission) sends the row back to awaiting_approval and nothing is uploaded.
A successful upload clears the hash, so one approval is one upload (approved_by/approved_at stay as the audit record).
Uploads happen when publishAt is due (or at once when it is null) with exactly the approved privacy, so a video approved
as private never goes public on a YouTube timer.
Instagram destinations get a Reel (instagram.py). A Reel is always public and can't be scheduled, so only an approval with
privacy 'public' passes, and it posts when publishAt is due. While media_publish is in flight upload_state is 'publishing';
a row found that way, or a publish that got no answer, stops at failed_terminal (it may be live, and can't be looked up).
Threads destinations take the same path (META below) with a 500-character post and one topic hashtag.
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Request  # type: ignore
from fastapi.responses import FileResponse  # type: ignore
from pydantic import BaseModel, Field  # type: ignore

import database  # type: ignore
import instagram  # type: ignore
import library  # type: ignore
import publisher  # type: ignore

logger = logging.getLogger(__name__)
router = APIRouter()

ORIGINALS_DIR = os.path.abspath(os.getenv("OPENCLIP_ORIGINALS_DIR", os.path.join(library.DEFAULT_LIBRARY_DIR, "cs-originals")))
CATEGORY = "27"  # Education: the essays. The manifest carries no category; per-destination field when a channel needs another
PRIVACY = ("private", "unlisted", "public")
EDITABLE = ("awaiting_approval", "approved", "failed_retryable", "failed_terminal")
REJECTABLE = ("awaiting_approval", "approved")  # before the upload starts
SET_ASIDE = REJECTABLE  # set aside = put on hold by a person: not terminal, restorable, and not a rejection in any count
DUE = ("approved", "failed_retryable", "uploading")  # 'uploading' when picked up = a run that crashed mid-way
MAX_THUMB_BYTES = 2 * 1024 * 1024  # YouTube's thumbnail limit
THUMB_TYPES = {b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg"}  # magic bytes -> extension
_IN = lambda statuses: "(" + ",".join(f"'{s}'" for s in statuses) + ")"  # constants only, never request data
_wake = asyncio.Event()


async def init_schema() -> None:
    """Tables for originals, plus two destination flags. Nothing here enables a destination: allow_original starts off,
    and monetised starts on (fail closed: a video not cleared for commercial use is refused until a person says otherwise)."""
    conn = await database._get_connection()
    try:
        await conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS original_assets (
                id TEXT PRIMARY KEY,
                content_id TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL,
                path TEXT,
                bytes INTEGER,
                thumbnail_path TEXT,
                thumbnail_sha256 TEXT,
                manifest TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS original_publications (
                id TEXT PRIMARY KEY,
                asset_id TEXT NOT NULL REFERENCES original_assets(id),
                destination_id TEXT NOT NULL,
                platform TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'awaiting_approval',
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                caption TEXT NOT NULL DEFAULT '',
                hashtags TEXT NOT NULL DEFAULT '[]',
                tags TEXT NOT NULL DEFAULT '[]',
                privacy TEXT NOT NULL DEFAULT 'private',
                publish_at TEXT,
                approved_by TEXT,
                approved_at TEXT,
                approval_hash TEXT,
                platform_video_id TEXT NOT NULL DEFAULT '',
                url TEXT NOT NULL DEFAULT '',
                error TEXT,
                attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at TEXT,
                upload_state TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (asset_id, destination_id)
            );
            """
        )
        existing = {r[1] for r in await (await conn.execute("PRAGMA table_info(destinations)")).fetchall()}
        for col in ("allow_original INTEGER NOT NULL DEFAULT 0", "monetised INTEGER NOT NULL DEFAULT 1"):
            if col.split()[0] not in existing:
                await conn.execute(f"ALTER TABLE destinations ADD COLUMN {col}")
        asset_cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(original_assets)")).fetchall()}
        for col in ("format TEXT NOT NULL DEFAULT 'reel'", "items TEXT NOT NULL DEFAULT '[]'"):  # items: a carousel's pieces after path
            if col.split()[0] not in asset_cols:
                await conn.execute(f"ALTER TABLE original_assets ADD COLUMN {col}")
        pub_cols = {r[1] for r in await (await conn.execute("PRAGMA table_info(original_publications)")).fetchall()}
        for col in ("rejected_by TEXT", "rejected_at TEXT", "audio TEXT", "trial INTEGER NOT NULL DEFAULT 0"):  # audio: a Reel's Instagram track, JSON (AudioIn) or NULL
            if col.split()[0] not in pub_cols:
                await conn.execute(f"ALTER TABLE original_publications ADD COLUMN {col}")
        await conn.commit()
    finally:
        await conn.close()


# ---------------------------------------------------------------------------
# Rules shared by ingest, approval and the uploader
# ---------------------------------------------------------------------------

def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_utc(value: Optional[str]) -> Optional[str]:
    """An RFC 3339 date-time with an offset -> 'YYYY-MM-DDTHH:MM:SSZ' (string order = time order); None stays None."""
    if not value:
        return None
    try:
        t = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, f"publishAt is not a date-time: {value}")
    if t.tzinfo is None:
        raise HTTPException(400, "publishAt needs a timezone offset (e.g. Z or +05:30)")
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def rights_problems(rights: dict) -> list[str]:
    """Creative Studio's assertPublishable, checked again here (defence in depth): an allowlist, every source permitted."""
    if rights.get("publishable") is not True:
        return ["not publishable: " + ("; ".join(rights.get("reasons") or []) or "the rights report says no")]
    assets = rights.get("assets") or []
    if not assets or not all(isinstance(a, dict) and a.get("verdict") == "permitted" and a.get("publish") is not False for a in assets):
        return ["not publishable: the rights report does not say every source may be published"]
    return []


def destination_problems(dest: Optional[dict], rights: dict, dest_id: str = "") -> list[str]:
    """dest has name, allow_original, monetised (a destinations row, or the same fields joined onto a publication)."""
    if not dest:
        return [f"unknown destination {dest_id}".strip()]
    out = []
    if not dest["allow_original"]:
        out.append(f"{dest['name']} does not accept originals (turn it on under Upload channels)")
    if dest["monetised"] and rights.get("commercial") is not True:
        out.append(f"{dest['name']} is monetised and this video is not cleared for commercial use")
    return out


PETAL_PLATFORMS = ("instagram", "youtube")  # where a petal can go; anything else fails closed


def _clip_problem(c: dict, platform: Optional[str]) -> Optional[str]:
    """petal_problem on a _clip_rows row already loaded."""
    if platform not in PETAL_PLATFORMS:
        return f"petals can only go to Instagram or YouTube, not {platform or 'an unknown platform'}"
    if c["review_status"] == "rejected":
        return "the clip was rejected"
    ok, why = library.source_rights_ok(c, platform)
    return None if ok else why


async def petal_problem(clip_id: str, platform: Optional[str]) -> Optional[str]:
    """Why one of our own clips can't go to platform, checked live against the Channels page's record; None when it can."""
    if platform not in PETAL_PLATFORMS:
        return _clip_problem({}, platform)
    rows = await library._clip_rows("WHERE c.id = ?", (clip_id,))
    return _clip_problem(rows[0], platform) if rows else "no such clip in Content Garden"


async def petal_problems(rights: dict, platform: Optional[str]) -> list[str]:
    """Rights rows naming one of our own clips (refId 'petal:<clip id>') are checked live against the Channels page's record,
    never the sender's word: a manifest can't vouch for a petal, and a campaign that ends later blocks approval and upload.
    Only narrows: a passing petal never stands in for publishable, verdict or commercial (rights_problems still runs)."""
    out = []
    for a in rights.get("assets") or []:
        ref = (a.get("refId") or "") if isinstance(a, dict) else ""
        if ref.startswith("petal:") and (why := await petal_problem(ref[len("petal:"):], platform)):
            out.append(f"{ref}: {why}")
    return out


def _dest_of(p: dict) -> Optional[dict]:
    """A publication row's destination fields (LEFT JOINed: None when the destination was deleted)."""
    return None if p["destination_name"] is None else {"name": p["destination_name"], "allow_original": p["allow_original"], "monetised": p["monetised"]}


def youtube_description(p: dict, rights: dict) -> str:
    """The approved description, then its hashtags (YouTube reads them there), then the attribution lines, which the
    person can't remove while the asset carries them."""
    parts = [p["description"].strip(), " ".join(json.loads(p["hashtags"])), "\n".join(rights.get("attribution") or [])]
    return "\n\n".join(x for x in parts if x)


META = {"instagram": 2200, "threads": 500}  # Meta platforms posted through instagram.py, and their caption limit


def instagram_caption(p: dict, rights: dict) -> str:
    """The approved caption (or, when it is empty, the title and description), the hashtags without #Shorts (Threads:
    only the first, its one topic), then the attribution lines. Never cut to fit: copy_problems refuses it instead."""
    text = p["caption"].strip() or "\n\n".join(x for x in (p["title"].strip(), p["description"].strip()) if x)
    tags = [t for t in json.loads(p["hashtags"]) if t.lower() != "#shorts"]
    tags = " ".join(tags[:1] if p["platform"] == "threads" else tags)
    return "\n\n".join(x for x in (text, tags, "\n".join(rights.get("attribution") or [])) if x)


def format_problems(p: dict) -> list[str]:
    """What stops a post, Story or carousel from being approved, beyond what ingest already checked (file types, piece count).
    p has format ('reel' | 'post' | 'story' | 'carousel'), caption, title, description, hashtags (JSON text), audio (JSON text or None)."""
    # A Story's caption and hashtags are allowed: they are simply not sent (the card says so). A post or carousel always has
    # copy to post, since the caption falls back to the title, which ingest and edits require.
    return ["only a Reel can carry music: remove the track"] if p["audio"] and p["format"] != "reel" else []


def copy_problems(p: dict, rights: dict) -> list[str]:
    """The platform's limits on what will actually be sent."""
    if limit := META.get(p["platform"]):
        name = library.PLATFORM_NAMES[p["platform"]]
        out = [] if p["privacy"] == "public" else [f"{name} has no private or unlisted posts: set privacy to public (it posts publicly when due)"]
        out += format_problems(p)
        if len(cap := instagram_caption(p, rights)) > limit:
            out.append(f"caption with hashtags and attribution is {len(cap)} characters ({name} allows {limit})")
        return out
    out = []
    if not p["title"].strip() or len(p["title"]) > 100:
        out.append("title must be 1-100 characters")
    desc = youtube_description(p, rights)
    if len(desc) > 5000:
        out.append(f"description with hashtags and attribution is {len(desc)} characters (YouTube allows 5000)")
    if re.search(r"[<>]", p["title"] + desc):
        out.append("YouTube does not accept < or > in the title or description")
    return out


def approval_hash(p: dict) -> str:
    """sha256 of the canonical JSON (sorted keys, no whitespace) of the contract's field list (section 6).
    account = the YouTube channel (or Instagram user) the destination is connected to, so reconnecting to another account needs a new approval."""
    fields = {"contentId": p["content_id"], "destinationId": p["destination_id"], "platform": p["platform"], "account": p["account"],
              "title": p["title"], "description": p["description"], "caption": p["caption"], "hashtags": json.loads(p["hashtags"]),
              "tags": json.loads(p["tags"]), "thumbnailSha256": p["thumbnail_sha256"], "privacy": p["privacy"], "publishAt": p["publish_at"]}
    # added only when set, so a Reel approved before these existed keeps its hash: what is posted, which pieces, which track
    if p["format"] != "reel":
        fields["format"] = p["format"]
    if items := json.loads(p["items"]):
        fields["items"] = [i["sha256"] for i in items]
    if p["audio"]:
        fields["audio"] = json.loads(p["audio"])
    if p.get("trial"):
        fields["trial"] = True
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def marker(content_id: str) -> str:
    """The duplicate-guard tag carried by every upload (contract section 8)."""
    return "cs" + content_id.split(":", 1)[1][:10]


def original_body(p: dict, rights: dict) -> dict:
    tags, total = [], 0
    for t in [*json.loads(p["tags"]), marker(p["content_id"])][::-1]:  # the marker must survive the 500-char cap
        if total + len(t) + 1 <= 480:
            tags.insert(0, t)
            total += len(t) + 1
    return {
        "snippet": {"title": p["title"], "description": youtube_description(p, rights), "tags": tags, "categoryId": CATEGORY},
        "status": {"privacyStatus": p["privacy"], "selfDeclaredMadeForKids": False, "containsSyntheticMedia": bool(rights.get("syntheticMedia"))},
    }


# ---------------------------------------------------------------------------
# Reads
# ---------------------------------------------------------------------------

_SELECT = """SELECT op.*, a.content_id, a.path, a.thumbnail_path, a.thumbnail_sha256, a.manifest, a.status AS asset_status, a.format, a.items,
                    d.name AS destination_name, CASE WHEN d.platform IN ('instagram', 'threads') THEN d.ig_user_id ELSE d.yt_channel_id END AS account,
                    d.yt_channel_title, d.ig_username, d.allow_original, d.monetised
             FROM original_publications op JOIN original_assets a ON a.id = op.asset_id
             LEFT JOIN destinations d ON d.id = op.destination_id"""


async def _pub(pub_id: str) -> dict:
    rows = await library._rows(_SELECT + " WHERE op.id = ?", (pub_id,))
    if not rows:
        raise HTTPException(404, "Publication not found")
    return rows[0]


def view(p: dict) -> dict:
    """What the approval screen needs. The rights block is shown verbatim."""
    manifest = json.loads(p["manifest"])
    rights = manifest["rights"]
    out = {k: v for k, v in p.items() if k not in ("manifest", "path", "thumbnail_path", "approval_hash")}
    out.update(pieces=[os.path.splitext(x)[1][1:] for x in [p["path"] or "", *(i["path"] for i in json.loads(p["items"]))]], audio=json.loads(p["audio"]) if p["audio"] else None,
               hashtags=json.loads(p["hashtags"]), tags=json.loads(p["tags"]), allow_original=bool(p["allow_original"]),
               monetised=bool(p["monetised"]), trial=bool(p["trial"]), approved=bool(p["approval_hash"]), has_thumbnail=bool(p["thumbnail_path"]),
               rights=rights, source=manifest.get("source"), file=manifest.get("file"), hook=manifest["copy"].get("hook"),
               youtube_description=youtube_description(p, rights),
               instagram_caption=instagram_caption(p, rights) if p["platform"] in META else None,
               problems=copy_problems(p, rights) + rights_problems(rights) + destination_problems(
                   _dest_of(p), rights, p["destination_id"]))
    return out


@router.get("/api/originals")
async def api_list():
    return [view(p) for p in await library._rows(_SELECT + " ORDER BY op.created_at DESC, op.destination_id")]


@router.get("/api/v1/originals")
async def api_v1_list():
    """The approval queue and publication status for agents (mcp): an allowlist, so no copy beyond the title, no file paths,
    no rights block, account or approval hash (only whether an approval is present)."""
    return [{"publicationId": p["id"], "contentId": p["content_id"], "title": p["title"], "destinationId": p["destination_id"],
             "destinationName": p["destination_name"], "platform": p["platform"], "status": p["status"], "privacy": p["privacy"],
             "publishAt": p["publish_at"], "approved": bool(p["approval_hash"]), "approvedAt": p["approved_at"], "url": p["url"],
             "error": p["error"], "attempts": p["attempts"], "updatedAt": p["updated_at"]}
            for p in await library._rows(_SELECT + " ORDER BY op.created_at DESC, op.destination_id")]


@router.get("/api/v1/destinations")
async def api_v1_destinations():
    """Upload channels for agents (mcp): whether each takes originals, is monetised and is connected. No account or token data."""
    return [{"id": d["id"], "name": d["name"], "allowOriginal": bool(d["allow_original"]), "monetised": bool(d["monetised"]),
             "platform": d["platform"], "connected": os.path.exists(publisher.token_path(d["id"]))}
            for d in await library._rows("SELECT id, name, platform, allow_original, monetised FROM destinations ORDER BY name")]


@router.get("/api/v1/stats")
async def api_v1_stats():
    """How each published original did, for Creative Studio and the trend scouts (mcp): the manifest's hook and formula beside
    the latest stats of each publication (video_stats keeps one row per video, refreshed on publisher.STATS_EVERY).
    An allowlist like api_v1_list; a value not known yet is null."""
    out: dict = {}
    for r in await library._rows(
            """SELECT a.content_id, a.format, a.manifest, op.platform, op.url, s.views, s.likes, s.comments, s.shares, s.saves,
                      s.avg_view_pct, s.skip_rate, s.retention, s.fetched_at
               FROM original_publications op JOIN original_assets a ON a.id = op.asset_id
               LEFT JOIN video_stats s ON s.platform_video_id = op.platform_video_id AND s.destination_id = op.destination_id
               WHERE op.status = 'published' ORDER BY a.created_at DESC, op.destination_id"""):
        if r["content_id"] not in out:
            m = json.loads(r["manifest"])
            copy, src = m.get("copy") or {}, m.get("source") or {}
            out[r["content_id"]] = {"contentId": r["content_id"], "format": r["format"], "title": copy.get("title") or None,
                                    "hook": copy.get("hook") or None, "hookFormula": copy.get("hookFormula") or None,
                                    "project": src.get("project") or None, "doc": src.get("doc") or None, "publications": []}
        out[r["content_id"]]["publications"].append(
            {"platform": r["platform"], "url": r["url"] or None, "views": r["views"], "likes": r["likes"], "comments": r["comments"],
             "shares": r["shares"], "saves": r["saves"], "avgViewPct": r["avg_view_pct"], "skipRate": r["skip_rate"],
             "retention": json.loads(r["retention"]) if r["retention"] else None, "fetchedAt": r["fetched_at"]})
    return list(out.values())


async def _petal_platform(destination: str) -> str:
    d = await library._rows("SELECT platform FROM destinations WHERE id = ?", (destination,)) if destination else []
    if not d:
        raise HTTPException(400, "destination must be the id of an upload channel")
    if d[0]["platform"] not in PETAL_PLATFORMS:  # else the list would be a silent [] that reads as "no petals"
        raise HTTPException(400, f"petals can only go to Instagram or YouTube, not {d[0]['platform']}")
    return d[0]["platform"]


async def _used_petals() -> set[str]:
    """Clip ids a stored original already names (refId 'petal:<id>'). Creative Studio's own records of petals it used are its to check."""
    used = set()
    for a in await library._rows("SELECT manifest FROM original_assets"):
        for x in json.loads(a["manifest"])["rights"].get("assets") or []:
            if isinstance(x, dict) and str(x.get("refId") or "").startswith("petal:"):
                used.add(x["refId"][len("petal:"):])
    return used


def _sha256(path: str) -> tuple[str, int]:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest(), os.fstat(f.fileno()).st_size  # file_digest reads in chunks


def _petal_cite(c: dict, platform: str) -> dict:
    """What a cut needs to credit a petal and keep its campaign's rules (the #Ad, the submission window): the source
    video's title and URL, and the campaign terms that cover this platform (null when it is not a campaign petal)."""
    terms = library.campaign_terms(c, platform)
    return {"sourceTitle": c.get("source_title"), "sourceUrl": c.get("source_url"),
            "campaign": terms and {k: terms.get(k) for k in ("name", "url", "scope", "platforms", "rules")} or None}


@router.get("/api/v1/petals")
async def api_v1_petals(destination: str = ""):
    """Petals Creative Studio may cut from for this destination, best first: cleared for its platform (petal_problem), not
    rejected, the file on disk, and not named by a stored original. No paths: GET /api/v1/petals/{clip_id} gives one."""
    platform, used = await _petal_platform(destination), await _used_petals()
    rows = [c for c in await library._clip_rows("WHERE c.review_status != 'rejected'")
            if c["id"] not in used and _clip_problem(c, platform) is None and c.get("abs_path") and os.path.isfile(c["abs_path"])]
    rows.sort(key=lambda c: -(c.get("moment_score") or c.get("viral_score") or 0))
    return [{"clipId": c["id"], "title": c["title"], "durationS": c["duration"], "rights": c["source_rights"], "holder": c["channel_name"],
             "commercial": library.rights_commercial(c["source_rights"]), **_petal_cite(c, platform)} for c in rows]


@router.get("/api/v1/petals/{clip_id}")
async def api_v1_petal(clip_id: str, destination: str = ""):
    """One petal, checked live for the destination's platform, with what Creative Studio needs to cut from it and cite it.
    A cleared petal whose file is gone is not ok either."""
    platform = await _petal_platform(destination)
    rows = await library._clip_rows("WHERE c.id = ?", (clip_id,))
    if not rows:
        raise HTTPException(404, "No such clip")
    c, path = rows[0], rows[0].get("abs_path")
    on_disk = bool(path) and os.path.isfile(path)
    problem = _clip_problem(c, platform) or (None if on_disk else "the clip's file is missing on disk")
    sha, size = await asyncio.to_thread(_sha256, path) if on_disk else (None, None)
    try:
        licence = json.loads(c.get("source_license") or "")["license"]
    except (ValueError, KeyError, TypeError):
        licence = None
    return {"ok": problem is None, "problem": problem, "platform": platform, "path": path, "sha256": sha, "bytes": size,
            "durationS": c["duration"], "rights": c["source_rights"], "licence": licence, "holder": c["channel_name"],
            "commercial": library.rights_commercial(c["source_rights"]), **_petal_cite(c, platform)}


@router.get("/api/originals/{pub_id}/video")
async def api_video(pub_id: str, i: int = 0):
    """The file, or with ?i=N a carousel's Nth piece (0 is the file): a video or a JPEG."""
    p = await _pub(pub_id)
    paths = [p["path"], *(x["path"] for x in json.loads(p["items"]))]
    path = paths[i] if 0 <= i < len(paths) else None
    if not path or not os.path.exists(path):
        raise HTTPException(404, "File is missing on disk")
    return FileResponse(path, media_type="image/jpeg" if path.endswith(".jpg") else "video/mp4")


@router.get("/api/originals/{pub_id}/thumb")
async def api_thumb(pub_id: str):
    p = await _pub(pub_id)
    if not p["thumbnail_path"] or not os.path.exists(p["thumbnail_path"]):
        raise HTTPException(404, "No thumbnail")
    return FileResponse(p["thumbnail_path"], media_type="image/png" if p["thumbnail_path"].endswith(".png") else "image/jpeg")


# ---------------------------------------------------------------------------
# A person edits and approves (ui only: see security.POLICY)
# ---------------------------------------------------------------------------

class CopyIn(BaseModel):
    title: str
    description: str = ""
    caption: str = ""
    hashtags: list[str] = []
    tags: list[str] = []
    privacy: str = "private"
    publish_at: Optional[str] = None
    trial: bool = False  # Instagram only: post as a Trial Reel, shown to non-followers first (graduated to followers in the app)


_REOPEN = """status = 'awaiting_approval', approval_hash = NULL, approved_by = NULL, approved_at = NULL, upload_state = '',
              attempts = 0, next_attempt_at = NULL"""


async def _reopen(pub_id: str, why: str) -> None:
    """The uploader found a change or a lost permission: back to a person (only while the row is still the uploader's to take)."""
    await library._exec(f"UPDATE original_publications SET {_REOPEN}, error = ?, updated_at = ? WHERE id = ? AND status IN {_IN(DUE)}",
                        (why, library.now(), pub_id))


@router.put("/api/originals/{pub_id}")
async def api_edit(pub_id: str, body: CopyIn):
    """Any edit invalidates an earlier approval. A terminal failure is reopened this way too (a new approval, never a silent retry)."""
    p = await _pub(pub_id)
    if p["status"] not in EDITABLE:
        raise HTTPException(409, f"Can't edit a publication that is {p['status']}")
    if body.privacy not in PRIVACY:
        raise HTTPException(400, f"privacy must be one of {PRIVACY}")
    if body.trial and (p["platform"] != "instagram" or p["format"] != "reel"):
        raise HTTPException(400, "trial: only an Instagram Reel can be posted as a trial")
    hashtags = [h.strip() for h in body.hashtags if h.strip()]
    tags = [t.strip() for t in body.tags if t.strip()]
    if len(hashtags) > 30 or not all(re.fullmatch(r"#[^\s#]{1,100}", h) for h in hashtags):
        raise HTTPException(400, "hashtags: at most 30, each like #word")
    if len(tags) > 50 or any(len(t) > 100 for t in tags):
        raise HTTPException(400, "tags: at most 50, each up to 100 characters")
    if not body.title.strip() or len(body.title.strip()) > 100 or len(body.description) > 5000 or len(body.caption) > 2200:
        raise HTTPException(400, "title 1-100, description up to 5000, caption up to 2200 characters")
    stamp = library.now()
    await library._exec(  # one conditional write: an upload that claimed the row in the meantime wins, and the edit is refused below
        f"""UPDATE original_publications SET title = ?, description = ?, caption = ?, hashtags = ?, tags = ?, privacy = ?, publish_at = ?, trial = ?,
            {_REOPEN}, error = NULL, updated_at = ? WHERE id = ? AND status IN {_IN(EDITABLE)}""",
        (body.title.strip(), body.description, body.caption, json.dumps(hashtags), json.dumps(tags), body.privacy, to_utc(body.publish_at),
         int(body.trial), stamp, pub_id))
    p = await _pub(pub_id)
    if p["status"] != "awaiting_approval" or p["updated_at"] != stamp:
        raise HTTPException(409, f"Can't edit a publication that is {p['status']}")
    return view(p)


class AudioIn(BaseModel):
    """A track from Instagram's music library (instagram.audio_search). Title and artist are what the person picked, shown on approval."""
    audio_id: str = Field(pattern=r"^\d{1,30}$")
    title: str = Field(max_length=300)
    artist: str = Field("", max_length=300)
    audio_volume: int = Field(80, ge=1, le=100)
    video_volume: int = Field(50, ge=1, le=100)


@router.put("/api/originals/{pub_id}/audio")
async def api_set_audio(pub_id: str, body: Optional[AudioIn] = None):
    """A person sets (or, with no body, removes) the Instagram track a Reel posts with. Like any edit, it needs a new approval."""
    p = await _pub(pub_id)
    if p["platform"] != "instagram" or p["format"] != "reel":
        raise HTTPException(400, "Only an Instagram Reel can carry a track from Instagram's music library")
    stamp = library.now()
    await library._exec(f"UPDATE original_publications SET audio = ?, {_REOPEN}, error = NULL, updated_at = ? WHERE id = ? AND status IN {_IN(EDITABLE)}",
                        (json.dumps(body.model_dump()) if body else None, stamp, pub_id))
    p = await _pub(pub_id)
    if p["updated_at"] != stamp:
        raise HTTPException(409, f"Can't change the track of a publication that is {p['status']}")
    return view(p)


@router.put("/api/originals/{pub_id}/thumb")
async def api_replace_thumb(pub_id: str, request: Request):
    """A person replaces the asset's thumbnail (the raw PNG or JPEG bytes as the body). The thumbnail belongs to the asset and is
    in every approval hash, so each of its editable publications goes back to awaiting_approval. Refused once any has started uploading."""
    p = await _pub(pub_id)
    data = await request.body()
    ext = next((e for magic, e in THUMB_TYPES.items() if data.startswith(magic)), None)
    if not ext or len(data) > MAX_THUMB_BYTES:
        raise HTTPException(400, "The thumbnail must be a PNG or JPEG of at most 2 MB")
    if any(s["status"] in ("uploading", "published") for s in await library._rows(
            "SELECT status FROM original_publications WHERE asset_id = ?", (p["asset_id"],))):
        raise HTTPException(409, "This video has already started uploading: its thumbnail can't change here")
    path = os.path.splitext(p["path"])[0] + ".thumb" + ext
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)
    if p["thumbnail_path"] and p["thumbnail_path"] != path and os.path.exists(p["thumbnail_path"]):
        os.remove(p["thumbnail_path"])
    stamp = library.now()
    await library._exec("UPDATE original_assets SET thumbnail_path = ?, thumbnail_sha256 = ?, updated_at = ? WHERE id = ?",
                        (path, hashlib.sha256(data).hexdigest(), stamp, p["asset_id"]))
    await library._exec(f"UPDATE original_publications SET {_REOPEN}, error = NULL, updated_at = ? WHERE asset_id = ? AND status IN {_IN(EDITABLE)}",
                        (stamp, p["asset_id"]))
    return view(await _pub(pub_id))


class ApproveIn(BaseModel):
    slot: bool = False  # take the destination's next free posting slot when no publish time was chosen (the approve button sends true)


async def next_free_slot(dest_id: str) -> str:
    """The destination's next free daily slot as UTC 'YYYY-MM-DDTHH:MM:SSZ'. Held: petals' scheduled_at (destination-local) and
    originals approved and not yet published. ponytail: two approvals at the same instant could pick one slot; the UI approves one at a time."""
    d = (await library._rows("SELECT slots, timezone FROM destinations WHERE id = ?", (dest_id,)))[0]
    tz = ZoneInfo(d["timezone"])
    taken = {r["scheduled_at"] for r in await library._rows("SELECT scheduled_at FROM publications WHERE destination_id = ? AND scheduled_at IS NOT NULL", (dest_id,))}
    for r in await library._rows(f"SELECT publish_at FROM original_publications WHERE destination_id = ? AND publish_at IS NOT NULL AND status IN {_IN(DUE)}", (dest_id,)):
        taken.add(datetime.strptime(r["publish_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(tz).strftime("%Y-%m-%d %H:%M"))
    slot = library.next_slot(d["slots"], taken, library.local_now(d["timezone"]))
    return datetime.strptime(slot, "%Y-%m-%d %H:%M").replace(tzinfo=tz).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@router.get("/api/originals/next-slot/{dest_id}")
async def api_next_slot(dest_id: str):
    """What an approve with slot=true would give this destination right now (the approval screen shows it before the click)."""
    if not await library._rows("SELECT 1 FROM destinations WHERE id = ?", (dest_id,)):
        raise HTTPException(404, "Destination not found")
    return {"publish_at": await next_free_slot(dest_id)}


@router.get("/api/calendar/petals")
async def api_calendar_petals(since: str, until: str):
    """Petals holding a slot from `since` up to (not including) `until`, both local dates 'YYYY-MM-DD'. The calendar adds these to the
    originals queue: they take the same slots. scheduled_at stays as stored (the destination's own wall-clock). ponytail: no per-page limit, a week holds a handful."""
    if not all(re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) for d in (since, until)):
        raise HTTPException(400, "since and until must be 'YYYY-MM-DD'")
    return await library._rows("""SELECT pb.destination_id, pb.status, pb.scheduled_at, c.title FROM publications pb JOIN clips c ON c.id = pb.clip_id
                                  WHERE pb.status IN ('scheduled', 'published') AND pb.scheduled_at >= ? AND pb.scheduled_at < ? ORDER BY pb.scheduled_at""", (since, until))


@router.post("/api/originals/{pub_id}/approve")
async def api_approve(pub_id: str, request: Request, body: Optional[ApproveIn] = None):
    p = await _pub(pub_id)
    if p["status"] != "awaiting_approval":
        raise HTTPException(409, f"Only a publication awaiting approval can be approved (this one is {p['status']})")
    rights = json.loads(p["manifest"])["rights"]
    if problems := copy_problems(p, rights):
        raise HTTPException(400, "Can't approve: " + "; ".join(problems))
    if problems := rights_problems(rights) + destination_problems(_dest_of(p), rights, p["destination_id"]) + await petal_problems(rights, p["platform"]):
        raise HTTPException(422, "Can't approve: " + "; ".join(problems))
    if body and body.slot and not p["publish_at"]:  # the slot is part of what the person approves: it is in the hash and shown on screen
        p = {**p, "publish_at": await next_free_slot(p["destination_id"])}
    await library._exec("""UPDATE original_publications SET status = 'approved', approved_by = ?, approved_at = ?, approval_hash = ?, publish_at = ?,
                           error = NULL, updated_at = ? WHERE id = ? AND status = 'awaiting_approval'""",
                        (request.scope.get("oc_principal") or "ui", utc_now(), approval_hash(p), p["publish_at"], library.now(), pub_id))
    wake()
    return view(await _pub(pub_id))


class RejectIn(BaseModel):
    reason: Optional[str] = None


@router.post("/api/originals/{pub_id}/reject")
async def api_reject(pub_id: str, body: RejectIn, request: Request):
    """A person turns a delivery down before its upload starts. Terminal: the approval hash is cleared, so the uploader can
    never claim the row, and rejected isn't EDITABLE, so no edit reopens it. The reason is kept in error."""
    refused = lambda st: HTTPException(409, f"Only a publication awaiting approval or approved (not yet uploading) can be rejected (this one is {st})")
    reason = (body.reason or "").strip()
    if len(reason) > 1000:
        raise HTTPException(400, "reason: up to 1000 characters")
    if (p := await _pub(pub_id))["status"] not in REJECTABLE:
        raise refused(p["status"])
    await library._exec(  # one conditional write: an upload that claimed the row in the meantime wins, and the reject is refused below
        f"""UPDATE original_publications SET status = 'rejected', rejected_by = ?, rejected_at = ?, error = ?, approval_hash = NULL,
            upload_state = '', next_attempt_at = NULL, updated_at = ? WHERE id = ? AND status IN {_IN(REJECTABLE)}""",
        (request.scope.get("oc_principal") or "ui", utc_now(), reason or None, library.now(), pub_id))
    if (p := await _pub(pub_id))["status"] != "rejected":
        raise refused(p["status"])
    return view(p)


class UnapproveIn(BaseModel):
    publish_at: Optional[str] = None  # the time to put back (null clears it): what it was before an approve took a slot


@router.post("/api/originals/{pub_id}/unapprove")
async def api_unapprove(pub_id: str, body: Optional[UnapproveIn] = None):
    """Takes an approval back before the upload starts: back to awaiting approval, hash cleared. Without a body the time is kept."""
    refused = lambda st: HTTPException(409, f"Only an approved publication that has not started uploading can be un-approved (this one is {st})")
    if (p := await _pub(pub_id))["status"] != "approved":
        raise refused(p["status"])
    at = to_utc(body.publish_at) if body else p["publish_at"]
    await library._exec(f"UPDATE original_publications SET {_REOPEN}, publish_at = ?, error = NULL, updated_at = ? WHERE id = ? AND status = 'approved'",
                        (at, library.now(), pub_id))
    if (p := await _pub(pub_id))["status"] != "awaiting_approval":
        raise refused(p["status"])
    return view(p)


@router.post("/api/originals/{pub_id}/set-aside")
async def api_set_aside(pub_id: str, body: Optional[RejectIn] = None):
    """Puts a delivery on hold (send back to drafts, or skip one account). Unlike reject it can be restored, and the approval hash
    is cleared, so the uploader can never claim the row while it is set aside."""
    refused = lambda st: HTTPException(409, f"Only a publication awaiting approval or approved (not yet uploading) can be set aside (this one is {st})")
    reason = ((body.reason if body else None) or "").strip()
    if len(reason) > 1000:
        raise HTTPException(400, "reason: up to 1000 characters")
    if (p := await _pub(pub_id))["status"] not in SET_ASIDE:
        raise refused(p["status"])
    await library._exec(
        f"""UPDATE original_publications SET status = 'set_aside', approved_by = NULL, approved_at = NULL, approval_hash = NULL, upload_state = '',
            next_attempt_at = NULL, error = ?, updated_at = ? WHERE id = ? AND status IN {_IN(SET_ASIDE)}""",
        (reason or None, library.now(), pub_id))
    if (p := await _pub(pub_id))["status"] != "set_aside":
        raise refused(p["status"])
    return view(p)


@router.post("/api/originals/{pub_id}/restore")
async def api_restore(pub_id: str):
    """A set-aside delivery goes back to awaiting approval (it needs a fresh approval like any other)."""
    if (p := await _pub(pub_id))["status"] != "set_aside":
        raise HTTPException(409, f"Only a set-aside publication can be restored (this one is {p['status']})")
    await library._exec(f"UPDATE original_publications SET {_REOPEN}, error = NULL, updated_at = ? WHERE id = ? AND status = 'set_aside'", (library.now(), pub_id))
    return view(await _pub(pub_id))


class DestinationOriginalsIn(BaseModel):
    allow_original: bool
    monetised: bool


@router.put("/api/destinations/{dest_id}/originals")
async def api_destination_flags(dest_id: str, body: DestinationOriginalsIn):
    """Whether this upload channel accepts Creative Studio originals, and whether it is monetised. A person decides (ui only)."""
    if not await library._rows("SELECT 1 FROM destinations WHERE id = ?", (dest_id,)):
        raise HTTPException(404, "Destination not found")
    await library._exec("UPDATE destinations SET allow_original = ?, monetised = ? WHERE id = ?", (int(body.allow_original), int(body.monetised), dest_id))
    return (await library._rows("SELECT * FROM destinations WHERE id = ?", (dest_id,)))[0]


# ---------------------------------------------------------------------------
# Uploader
# ---------------------------------------------------------------------------

def find_marked(yt, tag: str) -> Optional[str]:
    """publisher.find_existing for a content marker: a video already on the channel carrying this tag."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute()
    uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50).execute().get("items", [])
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return None
    for v in yt.videos().list(part="snippet", id=",".join(ids)).execute().get("items", []):
        if tag in (v["snippet"].get("tags") or []):
            return v["id"]
    return None


def set_thumbnail(yt, video_id: str, path: str) -> None:
    from googleapiclient.http import MediaFileUpload  # type: ignore
    yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(path)).execute()


async def _fail_or_retry(p: dict, e: Exception) -> None:
    """publisher._fail_or_retry's rules on the originals table."""
    kind, msg = publisher.classify_error(e)
    attempts = p["attempts"] + 1
    logger.warning("Upload of original %s to %s: %s (%s, attempt %d)", p["content_id"][:19], p["destination_name"], msg, kind, attempts)
    if kind in ("reconnect", "fatal") or (kind == "retry" and attempts >= publisher.MAX_ATTEMPTS):
        status, nxt = "failed_terminal", None
    else:
        status = "approved" if kind == "wait" else "failed_retryable"  # a quota wait is deferred, not failed
        nxt = (datetime.now() + (timedelta(hours=6) if kind == "wait" else publisher.backoff(attempts))).isoformat(sep=" ", timespec="seconds")
    await library._exec("UPDATE original_publications SET status = ?, error = ?, attempts = ?, upload_state = '', next_attempt_at = ?, updated_at = ? WHERE id = ?",
                        (status, msg, attempts, nxt, library.now(), p["id"]))


LOST = "lost contact with Meta while posting, so it may be live: check the account, and edit and approve again only if it isn't there"


async def post_reel(p: dict, rights: dict) -> None:
    """The Instagram/Threads branch of upload_one, on a claimed row. Preparing (Meta fetches the file) posts nothing, so it
    is safe to retry. The publish call is the one irreversible step: it is marked first, and only an answered refusal is retried."""
    name = library.PLATFORM_NAMES[p["platform"]]
    try:
        tok = instagram._load_token(p["destination_id"])
        if not instagram.matches(tok, p["platform"]):
            raise instagram.IGError("reconnect", f"No {name} token for this destination: paste one on the Channels page")
        if p["platform"] == "threads":
            cid = await asyncio.to_thread(instagram.prepare, tok["access_token"], tok["user_id"], p["path"], instagram_caption(p, rights), tok.get("graph", instagram.GRAPH))
        else:
            cid = await asyncio.to_thread(instagram.prepare_media, tok["access_token"], tok["user_id"], p["format"],
                                          [p["path"], *(x["path"] for x in json.loads(p["items"]))], instagram_caption(p, rights),
                                          tok.get("graph", instagram.GRAPH), json.loads(p["audio"]) if p["audio"] else None,
                                          bool(p["trial"]))
    except Exception as e:
        await _fail_or_retry(p, e)
        return
    q = await _pub(p["id"])  # processing can take 15 minutes: check again right before the call that can't be undone
    tok = instagram._load_token(p["destination_id"])
    problems = destination_problems(_dest_of(q), rights, q["destination_id"]) + await petal_problems(rights, q["platform"])
    if q["approval_hash"] != approval_hash(q) or not instagram.matches(tok, q["platform"]) or str(tok["user_id"]) != str(q["account"]) or problems:
        await _reopen(q["id"], "Not posted: " + ("; ".join(problems) or f"the {name} account changed since it was approved"))
        return
    await library._exec("UPDATE original_publications SET upload_state = 'publishing', updated_at = ? WHERE id = ?", (library.now(), p["id"]))
    try:
        mid, link = await asyncio.to_thread(instagram.publish, tok["access_token"], tok["user_id"], cid, tok.get("graph", instagram.GRAPH))
    except Exception as e:
        if isinstance(e, instagram.IGError) and not e.unanswered:  # Meta answered with an error: nothing was posted
            await _fail_or_retry(p, e)
        else:  # no answer: it may be live, so stop (upload_state stays 'publishing')
            await library._exec("UPDATE original_publications SET status = 'failed_terminal', error = ?, updated_at = ? WHERE id = ?",
                                (f"{LOST} ({type(e).__name__})", library.now(), p["id"]))
        return
    await library._exec(
        """UPDATE original_publications SET status = 'published', platform_video_id = ?, url = ?, upload_state = 'done', approval_hash = NULL,
           error = NULL, attempts = 0, next_attempt_at = NULL, updated_at = ? WHERE id = ?""",
        (mid, link, library.now(), p["id"]))
    logger.info("Posted original %s to %s as %s media %s", p["content_id"][:19], p["destination_name"], name, mid)


async def upload_one(snapshot: dict, yt_factory: Callable) -> None:
    p = await _pub(snapshot["id"])  # the snapshot may be minutes old (earlier uploads in this run): decide on the row as it is now
    if p["status"] not in DUE:
        return
    if p["upload_state"] == "publishing":  # first, before anything clears it: a run died inside media_publish
        await library._exec("UPDATE original_publications SET status = 'failed_terminal', error = ?, updated_at = ? WHERE id = ?",
                            (LOST, library.now(), p["id"]))
        return
    rights = json.loads(p["manifest"])["rights"]
    if not p["approval_hash"] or p["approval_hash"] != approval_hash(p):
        await _reopen(p["id"], "Changed since it was approved: approve it again")
        return
    if problems := rights_problems(rights) + destination_problems(_dest_of(p), rights, p["destination_id"]) + await petal_problems(rights, p["platform"]):
        await _reopen(p["id"], "Not uploaded: " + "; ".join(problems))
        return
    await library._exec(f"""UPDATE original_publications SET status = 'uploading', upload_state = 'uploading', updated_at = ?
                            WHERE id = ? AND approval_hash = ? AND status IN {_IN(DUE)}""", (library.now(), p["id"], p["approval_hash"]))
    p = await _pub(p["id"])  # claimed: edits are refused from here on (uploading isn't editable)
    if p["status"] != "uploading" or p["approval_hash"] != approval_hash(p):
        return
    if p["platform"] in META:
        await post_reel(p, rights)
        return
    note = None
    try:
        yt = await asyncio.to_thread(yt_factory, p["destination_id"])
        body = original_body(p, rights)
        vid = await asyncio.to_thread(find_marked, yt, marker(p["content_id"]))  # always: an earlier attempt may be on the channel
        if vid:  # adopt it, and make it carry what was approved this time
            logger.info("Adopting existing upload %s for original %s (no duplicate upload)", vid, p["content_id"][:19])
            await asyncio.to_thread(lambda: yt.videos().update(part="snippet,status", body={"id": vid, **body}).execute())
        else:
            vid = await asyncio.to_thread(publisher.upload_video, yt, p["path"], body, p["id"])
        if p["thumbnail_path"]:
            try:
                await asyncio.to_thread(set_thumbnail, yt, vid, p["thumbnail_path"])
            except Exception as e:  # the video is up; say so rather than upload it again
                note = f"thumbnail not set: {publisher.classify_error(e)[1]}"
        st = await asyncio.to_thread(publisher.verify, yt, vid, None)
    except Exception as e:
        await _fail_or_retry(p, e)
        return
    if st.get("privacyStatus") != p["privacy"]:  # a readback mismatch is a failure, never "published"
        await library._exec("""UPDATE original_publications SET status = 'failed_terminal', platform_video_id = ?, upload_state = '', error = ?,
                               updated_at = ? WHERE id = ?""",
                            (vid, f"YouTube shows video {vid} as {st.get('privacyStatus')}, but {p['privacy']} was approved: check it in YouTube Studio",
                             library.now(), p["id"]))
        return
    await library._exec(
        """UPDATE original_publications SET status = 'published', platform_video_id = ?, url = ?, upload_state = 'done', approval_hash = NULL,
           error = ?, attempts = 0, next_attempt_at = NULL, updated_at = ? WHERE id = ?""",
        (vid, f"https://www.youtube.com/watch?v={vid}", note, library.now(), p["id"]))
    logger.info("Uploaded original %s to %s as %s (%s)", p["content_id"][:19], p["destination_name"], vid, p["privacy"])


async def run_due(yt_factory: Callable, connected: Callable[[str], bool] = lambda dest_id: True) -> None:
    """Upload approved publications whose publishAt is due or null ('uploading' = a run that crashed mid-way)."""
    rows = await library._rows(_SELECT + f""" WHERE op.status IN {_IN(DUE)}
                                             AND (op.next_attempt_at IS NULL OR op.next_attempt_at <= ?)
                                             AND (op.publish_at IS NULL OR op.publish_at <= ?)
                                           ORDER BY op.platform != 'youtube', op.approved_at""",  # a Reel can wait 15 min on Meta: last
                               (library.now(), utc_now()))
    for p in rows:
        if connected(p["destination_id"]):
            await upload_one(p, yt_factory)


async def _loop() -> None:
    while True:
        try:
            await run_due(publisher._service, lambda d: bool(publisher.service_factory) or os.path.exists(publisher.token_path(d))
                          or os.path.exists(instagram.token_path(d)))
        except Exception:
            logger.exception("Originals upload tick failed")
        try:
            await asyncio.wait_for(_wake.wait(), publisher.TICK_SECONDS)
        except asyncio.TimeoutError:
            pass
        _wake.clear()


def start() -> None:
    """Started from api.on_startup only (never at import); OPENCLIP_PUBLISHER=0 turns it off with the clip publisher."""
    if os.getenv("OPENCLIP_PUBLISHER", "1") != "0":
        asyncio.create_task(_loop())


def wake() -> None:
    _wake.set()

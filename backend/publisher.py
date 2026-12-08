"""
publisher.py — uploads approved, scheduled clips to their YouTube channel.

Flow for each publication (one clip × one upload channel):
  approved → "scheduled" with a slot (library._apply_review)
  → uploaded right away as private with publishAt = the slot (YouTube releases it itself, so the Mac
    can be asleep at publish time), or public if the slot has already passed
  → verified with videos.list: the video exists and has the privacy/publishAt we asked for
  → "published" once videos.list reports it public after the slot.

Safety:
- Only publications whose clip is approved (review_status 'ready') are uploaded.
- A clip un-approved after upload is made private and taken off schedule on YouTube (revoke). Approved again, it gets a
  slot again; if its file was edited meanwhile, the old private video is deleted and the edited file uploads (replace_stale).
- Duplicate guard: every upload carries the tag oc<clip id8>. Before retrying a publication that may
  have reached YouTube (state 'uploading' after a crash, or any retry), the channel's recent uploads
  are searched for that tag and an existing video is adopted instead of uploading again.
- Errors: quota or rate limits wait until the next window, network and 5xx errors back off
  exponentially (5 attempts), an expired or revoked token fails with "reconnect", and bad metadata
  fails straight away.

Credentials (never in the DB):
  secrets/client_secret.json   OAuth client (Desktop app) from Google Cloud: you download this
  secrets/yt-<destination>.json the per-channel token, written after you click "Connect YouTube"
"""
import asyncio
import json
import logging
import os
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta
from typing import Optional
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException  # type: ignore
from fastapi.responses import RedirectResponse  # type: ignore

import database  # type: ignore
import learning  # type: ignore
import library  # type: ignore

logger = logging.getLogger(__name__)
router = APIRouter()

SECRETS = os.getenv("OPENCLIP_SECRETS_DIR") or os.path.join(library.ROOT, "secrets")  # tests point this at a temp dir
CLIENT_FILE = os.path.join(SECRETS, "client_secret.json")
SCOPES = ["https://www.googleapis.com/auth/youtube",  # upload + list + update (needed to revoke/verify)
          "https://www.googleapis.com/auth/yt-analytics.readonly"]  # retention/shares/subs for learning.py; read-only
# Google lets people untick a scope on the consent screen; without this oauthlib rejects the token ("Scope has changed")
# instead of connecting with what was granted. _analytics() then simply finds no analytics scope.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
STATS_EVERY = timedelta(hours=6)
_stats_at: Optional[datetime] = None
REDIRECT = os.getenv("OAUTH_REDIRECT", "http://127.0.0.1:8000/api/oauth/callback")
UI = os.getenv("UI_URL", "http://localhost:3300")
MAX_ATTEMPTS = 5
TICK_SECONDS = 60
CATEGORY_GAMING = "20"

_flows: dict[str, tuple[str, object, float]] = {}  # oauth state -> (destination id, Flow, created at)
FLOW_TTL = 15 * 60
_wake = asyncio.Event()
service_factory = None  # tests inject a fake: service_factory(dest_id) -> youtube client


def token_path(dest_id: str) -> str:
    return os.path.join(SECRETS, f"yt-{dest_id}.json")


def marker(clip_id: str) -> str:
    return f"oc{clip_id[:8]}"


def publish_at_utc(scheduled_at: str, tz: str) -> str:
    """'2026-11-21 18:00' in the destination's zone -> '2026-11-21T12:30:00Z'."""
    local = datetime.strptime(scheduled_at, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(tz))
    return local.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")


DISCLOSURE = "#Ad"  # an accepted wording in Content Rewards' FTC guide (6.1); "#Spon"/"#Collab" are not


def attribution(clip: dict) -> str:
    """YouTube's CC BY licence asks for the creator, the source, the licence and a note of changes. Empty for other sources."""
    try:
        lic = json.loads(clip.get("source_license") or "")
    except ValueError:
        return ""
    if not str(lic.get("license", "")).startswith(library.CC_BY):
        return ""
    return (f"\n\nSource: \"{clip.get('source_title') or 'original video'}\" by {lic.get('uploader') or 'the original creator'} ({clip.get('source_url')})"
            f"\nLicensed under CC BY (Creative Commons Attribution). Changes: trimmed, reframed to vertical, captions and effects added")


def video_body(clip: dict, publish_at: Optional[str], paid: bool = False) -> dict:
    """YouTube metadata from the clip. Hashtags go at the end of the description (YouTube reads them there).
    paid (a campaign clip): disclosure at the top of the description plus YouTube's paid-promotion flag (Content Rewards FTC guide 4.3, 5.4)."""
    desc = f"{clip['description'][:3800]}{attribution(clip)}\n\n{' '.join(clip['hashtags'])}".strip()
    if paid:
        desc = f"{DISCLOSURE}\n\n{desc}"
    tags, total = [], 0
    for t in [*clip["keywords"], marker(clip["id"])][::-1]:  # the marker must survive the 500-char cap
        if total + len(t) + 1 <= 480:
            tags.insert(0, t)
            total += len(t) + 1
    status = {"privacyStatus": "private", "publishAt": publish_at} if publish_at else {"privacyStatus": "public"}
    body = {
        "snippet": {"title": clip["title"][:100], "description": desc[:4900], "tags": tags, "categoryId": CATEGORY_GAMING,
                    "defaultLanguage": "en", "defaultAudioLanguage": "en"},  # ponytail: every source is English; per-channel field when one isn't
        "status": {**status, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False},
    }
    if paid:
        body["paidProductPlacementDetails"] = {"hasPaidProductPlacement": True}
    return body


def disclosed_copy(path: str, clip_id: str) -> str:
    """Content Rewards Creator Terms 12.9: a paid clip's disclosure "must appear at the beginning of the video". Burned into an upload copy."""
    import captioner  # type: ignore
    import ffbin  # type: ignore
    out = os.path.join(library.ROOT, "tmp", f"disclosed-{clip_id}.mp4")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    font = os.path.join(captioner.FONTS_DIR, "Anton-Regular.ttf")
    vf = (f"drawtext=fontfile='{font}':text='{DISCLOSURE}':fontsize=h/14:fontcolor=white:box=1:boxcolor=black@0.65:boxborderw=20:"
          f"x=(w-tw)/2:y=h*0.035:enable='lt(t,4)'")
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-i", path, "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-c:a", "copy", "-movflags", "+faststart", out], check=True, capture_output=True, timeout=900)
    return out


def classify_error(e: Exception) -> tuple[str, str]:
    """('retry'|'wait'|'reconnect'|'fatal', message)."""
    if getattr(e, "kind", None) in ("retry", "wait", "reconnect", "fatal"):  # other platforms' errors arrive classified
        return e.kind, str(e)
    from googleapiclient.errors import HttpError  # type: ignore
    from google.auth.exceptions import RefreshError  # type: ignore
    if isinstance(e, RefreshError):
        return "reconnect", "YouTube sign-in expired or was revoked: reconnect this channel on the Channels page"
    if isinstance(e, HttpError):
        code = e.resp.status
        reason = ""
        try:
            reason = json.loads(e.content)["error"]["errors"][0]["reason"]
        except Exception:
            pass
        if code == 401:
            return "reconnect", "YouTube rejected the sign-in: reconnect this channel on the Channels page"
        if reason in ("quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded") or code == 429:
            return "wait", f"YouTube limit reached ({reason or code}); will retry after the limit resets"
        if code >= 500:
            return "retry", f"YouTube server error {code}"
        return "fatal", f"YouTube refused the upload ({code} {reason}): {str(e)[:200]}"
    if isinstance(e, (OSError, TimeoutError, ConnectionError)):
        return "retry", f"network error: {e}"
    return "retry", f"{type(e).__name__}: {e}"


def backoff(attempts: int) -> timedelta:
    return timedelta(minutes=min(2 ** attempts, 360))


# ---------------------------------------------------------------------------
# YouTube client
# ---------------------------------------------------------------------------

def _creds(dest_id: str):
    from google.oauth2.credentials import Credentials  # type: ignore
    from google.auth.transport.requests import Request  # type: ignore
    # The token's own granted scopes, not SCOPES: a channel connected before a scope was added keeps working
    # (asking for a scope it never granted would make the refresh fail).
    creds = Credentials.from_authorized_user_file(token_path(dest_id))
    if not creds.valid:
        creds.refresh(Request())  # RefreshError -> "reconnect"
        _write_token(dest_id, creds.to_json())
    return creds


def _service(dest_id: str):
    if service_factory:
        return service_factory(dest_id)
    from googleapiclient.discovery import build  # type: ignore
    return build("youtube", "v3", credentials=_creds(dest_id), cache_discovery=False)


def _analytics(dest_id: str):
    """YouTube Analytics client, or None when this channel hasn't granted the read-only analytics scope."""
    if service_factory:
        return None
    from googleapiclient.discovery import build  # type: ignore
    creds = _creds(dest_id)
    return build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False) if learning.ANALYTICS_SCOPE in (creds.scopes or []) else None


async def refresh_stats() -> None:
    """Latest performance of every published video, for learning.py. Counts and errors only are logged, never responses."""
    for d in await library._rows("SELECT id, name FROM destinations"):
        if not (service_factory or os.path.exists(token_path(d["id"]))):
            continue
        pubs = await library._rows(
            """SELECT platform_video_id, destination_id, clip_id, substr(COALESCE(scheduled_at, updated_at), 1, 10) AS published
               FROM publications WHERE destination_id = ? AND status = 'published' AND platform_video_id IS NOT NULL""", (d["id"],))
        try:  # originals (originals.py) uploaded here: their own table, keyed by contentId
            pubs += await library._rows(
                """SELECT op.platform_video_id, op.destination_id, '' AS clip_id, a.content_id,
                          substr(COALESCE(op.publish_at, op.updated_at), 1, 10) AS published
                   FROM original_publications op JOIN original_assets a ON a.id = op.asset_id
                   WHERE op.destination_id = ? AND op.platform = 'youtube' AND op.status = 'published' AND op.platform_video_id != ''""", (d["id"],))
        except sqlite3.OperationalError:  # originals tables not created (a test DB without originals.init_schema)
            pass
        if not pubs:
            continue
        try:
            rows = await asyncio.to_thread(learning.fetch_stats, _service(d["id"]), _analytics(d["id"]), pubs)
            await learning.save_stats(rows)
            logger.info("Stats for %s: %d of %d published videos updated", d["name"], len(rows), len(pubs))
        except Exception as e:
            logger.warning("Stats refresh failed for %s: %s", d["name"], type(e).__name__)


def _write_token(dest_id: str, data: str) -> None:
    os.makedirs(SECRETS, mode=0o700, exist_ok=True)
    path = token_path(dest_id)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(data)
    os.replace(path + ".tmp", path)


def find_existing(yt, clip_id: str) -> Optional[str]:
    """A video already on the channel carrying this clip's marker tag (from an upload that crashed before we recorded it)."""
    ch = yt.channels().list(part="contentDetails", mine=True).execute()
    uploads = ch["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    items = yt.playlistItems().list(part="contentDetails", playlistId=uploads, maxResults=50).execute().get("items", [])
    ids = [i["contentDetails"]["videoId"] for i in items]
    if not ids:
        return None
    for v in yt.videos().list(part="snippet", id=",".join(ids)).execute().get("items", []):
        if marker(clip_id) in (v["snippet"].get("tags") or []):
            return v["id"]
    return None


def _set_progress(pub_id: str, pct: int) -> None:
    # sync write from the upload thread; the async DB is busy on the loop
    con = sqlite3.connect(database.DB_PATH, timeout=10)
    try:
        con.execute("UPDATE publications SET upload_progress = ? WHERE id = ?", (pct, pub_id))
        con.commit()
    finally:
        con.close()


def upload_video(yt, path: str, body: dict, pub_id: str) -> str:
    from googleapiclient.http import MediaFileUpload  # type: ignore
    media = MediaFileUpload(path, mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part=",".join(body), body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            _set_progress(pub_id, int(status.progress() * 100))
    _set_progress(pub_id, 100)
    return resp["id"]


def verify(yt, video_id: str, publish_at: Optional[str], paid: bool = False) -> dict:
    """An API 200 isn't proof: read the video back and check it's there with the privacy/schedule (and paid flag) we asked for."""
    items = yt.videos().list(part="status,processingDetails" + (",paidProductPlacementDetails" if paid else ""), id=video_id).execute().get("items", [])
    if not items:
        raise RuntimeError(f"uploaded video {video_id} is not visible on the channel")
    st = items[0]["status"]
    if st.get("uploadStatus") in ("rejected", "failed"):
        raise RuntimeError(f"YouTube {st['uploadStatus']} the video: {st.get('rejectionReason') or st.get('failureReason')}")
    if publish_at and (st.get("privacyStatus") != "private" or (st.get("publishAt") or "")[:16] != publish_at[:16]):
        raise RuntimeError(f"video {video_id} is {st.get('privacyStatus')} with publishAt {st.get('publishAt')}, expected private until {publish_at}")
    if paid and not (items[0].get("paidProductPlacementDetails") or {}).get("hasPaidProductPlacement"):
        raise RuntimeError(f"video {video_id} is missing YouTube's paid-promotion flag, which the campaign's disclosure rules require")
    return st


def notify(title: str, text: str) -> None:
    """A macOS notification with a sound; the text goes in as argv, so no quoting to get wrong."""
    subprocess.Popen(["osascript", "-e", "on run argv", "-e", 'display notification (item 2 of argv) with title (item 1 of argv) sound name "Glass"',
                      "-e", "end run", title, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def go_live_alert(clip: dict, vid: str, live_at: datetime, url: Optional[str] = None, platform: str = "youtube") -> None:
    """A campaign Short just went public: Content Rewards wants it submitted within 30 minutes of that, so say so now."""
    terms = library.campaign_terms(clip, platform)
    if not terms:
        return
    url = url or f"https://www.youtube.com/shorts/{vid}"
    due = (live_at.astimezone() + timedelta(minutes=30)).strftime("%H:%M")
    logger.warning("Campaign post %s is public: submit %s to %s by %s", clip["id"], url, terms["name"], due)
    try:
        notify(f"Submit to {terms['name']} by {due}", f"{clip['title']} is live: {url.split('://')[-1]}")
    except OSError as e:  # the log line above still carries it
        logger.error("Couldn't show the go-live notification: %s", e)


async def _alert_public(pb: dict, live_at: datetime) -> None:
    try:
        clip = await library.get_library_clip(pb["clip_id"])
    except HTTPException:  # clip deleted since: nothing to submit
        return
    go_live_alert(clip, pb["platform_video_id"], live_at)


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------

async def _due() -> list[dict]:
    return await library._rows(
        """SELECT pb.*, d.timezone, d.name AS destination_name FROM publications pb
           JOIN destinations d ON d.id = pb.destination_id JOIN clips c ON c.id = pb.clip_id
           WHERE pb.status = 'scheduled' AND pb.platform_video_id = '' AND c.review_status = 'ready' AND pb.approved_at IS NOT NULL
             AND COALESCE(d.platform, 'youtube') = 'youtube'
             AND pb.scheduled_at IS NOT NULL AND (pb.next_attempt_at IS NULL OR pb.next_attempt_at <= ?)
           ORDER BY pb.scheduled_at""", (library.now(),))


async def _fail_or_retry(pb: dict, e: Exception) -> None:
    kind, msg = classify_error(e)
    attempts = pb["attempts"] + 1
    logger.warning("Upload of %s to %s: %s (%s, attempt %d)", pb["clip_id"], pb["destination_name"], msg, kind, attempts)
    if kind in ("reconnect", "fatal") or (kind == "retry" and attempts >= MAX_ATTEMPTS):
        await library._exec("UPDATE publications SET status = 'failed', error = ?, attempts = ?, upload_state = '', updated_at = ? WHERE id = ?",
                            (msg, attempts, library.now(), pb["id"]))
        return
    wait = timedelta(hours=6) if kind == "wait" else backoff(attempts)
    await library._exec("UPDATE publications SET error = ?, attempts = ?, upload_state = '', next_attempt_at = ?, updated_at = ? WHERE id = ?",
                        (msg, attempts, (datetime.now() + wait).isoformat(sep=" ", timespec="seconds"), library.now(), pb["id"]))


async def unapproved_slots() -> None:
    """A not-yet-uploaded slot that no approval created (an edited row, a script, an old schedule): take it back, visibly."""
    await library._exec(
        """UPDATE publications SET status = 'not_uploaded', scheduled_at = NULL,
           error = 'Not uploaded: this slot was not set by an approval. Approve the clip again to publish it.', updated_at = ?
           WHERE status = 'scheduled' AND platform_video_id = '' AND approved_at IS NULL""", (library.now(),))


async def upload_one(pb: dict) -> None:
    clip = await library.get_library_clip(pb["clip_id"])
    if not pb.get("approved_at"):  # _due already requires it; re-checked here because every path that uploads goes through this
        return
    if clip["review_status"] != "ready" or library.approval_problems(clip):  # re-check at the last moment
        await library._exec("UPDATE publications SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                            ("no longer passes approval: " + "; ".join(library.approval_problems(clip) or ["not approved"]), library.now(), pb["id"]))
        return
    ok, why = library.source_rights_ok(clip)
    if not ok:  # also stops clips approved before the rights gate existed; nothing already on YouTube is touched here
        await library._exec("UPDATE publications SET status = 'not_uploaded', scheduled_at = NULL, error = ?, updated_at = ? WHERE id = ?",
                            (why, library.now(), pb["id"]))
        return
    paid = library.campaign_terms(clip) is not None  # published under a paid campaign: its disclosure rules apply
    tz = pb["timezone"] or library.LOCAL_TZ
    future = pb["scheduled_at"] > (library.local_now(tz) + timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M")
    publish_at = publish_at_utc(pb["scheduled_at"], tz) if future else None
    # any earlier attempt may have reached YouTube (even one that failed verification): look before uploading again
    await library._exec("UPDATE publications SET upload_state = 'uploading', upload_progress = 0, updated_at = ? WHERE id = ?", (library.now(), pb["id"]))
    try:
        yt = await asyncio.to_thread(_service, pb["destination_id"])
        vid = await asyncio.to_thread(find_existing, yt, clip["id"])  # always: an earlier attempt or copy may be on the channel (3 quota units)
        if vid:
            logger.info("Adopting existing upload %s for clip %s (no duplicate upload)", vid, clip["id"])
        else:
            path = await asyncio.to_thread(disclosed_copy, clip["abs_path"], clip["id"]) if paid else clip["abs_path"]
            vid = await asyncio.to_thread(upload_video, yt, path, video_body(clip, publish_at, paid), pb["id"])
            if paid:
                os.remove(path)
        st = await asyncio.to_thread(verify, yt, vid, publish_at, paid)
    except Exception as e:
        await _fail_or_retry(pb, e)
        return
    published = st.get("privacyStatus") == "public"
    await library._exec(
        """UPDATE publications SET platform_video_id = ?, url = ?, upload_date = ?, status = ?, upload_state = 'done',
           error = NULL, next_attempt_at = NULL, yt_publish_at = ?, approved_at = NULL, updated_at = ? WHERE id = ?""",
        (vid, f"https://www.youtube.com/shorts/{vid}", library.now()[:10], "published" if published else "scheduled",
         publish_at or "public", library.now(), pb["id"]))
    logger.info("Uploaded clip %s to %s as %s (%s)", clip["id"], pb["destination_name"], vid, "public" if published else f"scheduled {publish_at}")
    if published:
        go_live_alert(clip, vid, datetime.now())


def expected_publish(scheduled_at: str, tz: str) -> str:
    """What YouTube should hold for this slot: its publishAt, or 'public' when the slot is (nearly) here."""
    soon = (library.local_now(tz) + timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M")
    return publish_at_utc(scheduled_at, tz) if scheduled_at > soon else "public"


async def sync_schedules() -> None:
    """
    A slot changed after upload (rescheduled in the drawer, or "publish now"): push it to YouTube.
    Compares against yt_publish_at, which we store at upload, so this costs no quota until something changed.
    """
    rows = await library._rows("""SELECT pb.*, d.timezone, c.channel_id, ch.name AS channel_name, ch.usage_rights AS source_rights,
                                         ch.usage_rights_evidence AS source_rights_evidence, ch.usage_rights_terms AS source_rights_terms,
                                         p.title AS source_title, p.kind AS source_kind, p.source_live_status, p.source_license
                                  FROM publications pb JOIN destinations d ON d.id = pb.destination_id
                                  JOIN clips c ON c.id = pb.clip_id LEFT JOIN channels ch ON ch.id = c.channel_id
                                  LEFT JOIN projects p ON p.id = c.project_id
                                  WHERE pb.status = 'scheduled' AND pb.platform_video_id != '' AND pb.upload_state = 'done'
                                    AND pb.yt_publish_at IS NOT NULL AND pb.scheduled_at IS NOT NULL AND c.review_status = 'ready'
                                    AND pb.stale_upload = 0""")  # a stale video is replaced, never released
    for pb in rows:
        want = expected_publish(pb["scheduled_at"], pb["timezone"] or library.LOCAL_TZ)
        if want == pb["yt_publish_at"] or (want == "public" and pb["yt_publish_at"] <= datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")):
            continue  # unchanged, or YouTube's own publishAt has already passed (confirm_published handles it)
        ok, why = library.source_rights_ok(pb)
        if not ok:  # rights gate: no YouTube call at all; the video stays exactly as it is on YouTube
            if pb["error"] != why:
                await library._exec("UPDATE publications SET error = ?, updated_at = ? WHERE id = ?", (why, library.now(), pb["id"]))
            continue
        status = {"privacyStatus": "public"} if want == "public" else {"privacyStatus": "private", "publishAt": want}
        try:
            yt = await asyncio.to_thread(_service, pb["destination_id"])
            await asyncio.to_thread(lambda: yt.videos().update(part="status", body={
                "id": pb["platform_video_id"], "status": {**status, "selfDeclaredMadeForKids": False}}).execute())
            st = (await asyncio.to_thread(lambda: yt.videos().list(part="status", id=pb["platform_video_id"]).execute()))["items"][0]["status"]
        except Exception as e:
            logger.warning("Couldn't reschedule %s on YouTube: %s", pb["platform_video_id"], e)
            continue
        ok = st.get("privacyStatus") == "public" if want == "public" else (st.get("publishAt") or "")[:16] == want[:16]
        if not ok:
            await library._exec("UPDATE publications SET error = ?, updated_at = ? WHERE id = ?",
                                (f"reschedule didn't take on YouTube (it shows {st.get('privacyStatus')} {st.get('publishAt') or ''})", library.now(), pb["id"]))
            continue
        await library._exec("UPDATE publications SET yt_publish_at = ?, status = ?, error = NULL, updated_at = ? WHERE id = ?",
                            (want, "published" if want == "public" else "scheduled", library.now(), pb["id"]))
        logger.info("Rescheduled %s on YouTube: %s", pb["platform_video_id"], want)
        if want == "public":
            await _alert_public(pb, datetime.now())


async def confirm_published() -> None:
    """Scheduled-on-YouTube videos whose slot has passed: mark published only when YouTube says public."""
    rows = await library._rows("""SELECT pb.*, d.timezone FROM publications pb JOIN destinations d ON d.id = pb.destination_id
                                  WHERE pb.status = 'scheduled' AND pb.platform_video_id != '' AND pb.upload_state = 'done'""")
    for pb in rows:  # upload_state 'done' = uploaded by us; hand-recorded publications are never touched
        now_local = library.local_now(pb["timezone"])
        if pb["scheduled_at"] and pb["scheduled_at"] > now_local.strftime("%Y-%m-%d %H:%M"):
            continue
        try:
            yt = await asyncio.to_thread(_service, pb["destination_id"])
            items = (await asyncio.to_thread(lambda: yt.videos().list(part="status", id=pb["platform_video_id"]).execute())).get("items", [])
        except Exception as e:
            logger.warning("Couldn't check %s: %s", pb["platform_video_id"], e)
            continue
        if not items:
            await library._exec("UPDATE publications SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                                ("the video is no longer on YouTube (deleted or removed)", library.now(), pb["id"]))
        elif items[0]["status"].get("privacyStatus") == "public":
            await library._exec("UPDATE publications SET status = 'published', error = NULL, updated_at = ? WHERE id = ?", (library.now(), pb["id"]))
            at = pb["yt_publish_at"] or ""  # when YouTube released it, not when this tick noticed
            await _alert_public(pb, datetime.fromisoformat(at.replace("Z", "+00:00")) if at[:2] == "20" else datetime.now())
        elif pb["scheduled_at"] and pb["scheduled_at"] < (now_local - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M"):
            # fail loudly: YouTube should have released it by now
            await library._exec("UPDATE publications SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                                (f"still {items[0]['status'].get('privacyStatus')} on YouTube 2h after its publish time: check it in YouTube Studio",
                                 library.now(), pb["id"]))


async def revoke_unapproved() -> None:
    """Never publish an unapproved clip: if one was un-approved after upload, make it private and drop the schedule."""
    rows = await library._rows("""SELECT pb.* FROM publications pb JOIN clips c ON c.id = pb.clip_id
                                  WHERE pb.status = 'scheduled' AND pb.platform_video_id != '' AND pb.upload_state = 'done'
                                    AND c.review_status != 'ready'""")
    for pb in rows:
        try:
            yt = await asyncio.to_thread(_service, pb["destination_id"])
            await asyncio.to_thread(lambda: yt.videos().update(part="status", body={
                "id": pb["platform_video_id"], "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False}}).execute())
            await library._exec("UPDATE publications SET status = 'uploaded', scheduled_at = NULL, notes = ?, updated_at = ? WHERE id = ?",
                                ("Un-approved after upload: kept private on YouTube, not scheduled", library.now(), pb["id"]))
        except Exception as e:
            logger.error("Could not revoke %s: %s", pb["platform_video_id"], e)


async def replace_stale(connected: set) -> None:
    """
    A clip approved again after an edit, whose old cut is already on YouTube: delete the old video and clear the row, so
    _due uploads the edited file into the new slot. Only a private video with no views is deleted (it may have been public
    for a while before the revoke made it private); any other is left alone, off the schedule, and the row says why.
    The unedited file stays in <library>/.originals/.
    """
    rows = await library._rows("""SELECT pb.* FROM publications pb JOIN clips c ON c.id = pb.clip_id
                                  WHERE pb.stale_upload = 1 AND pb.status = 'scheduled' AND pb.platform_video_id != ''
                                    AND pb.approved_at IS NOT NULL AND c.review_status = 'ready'""")
    for pb in rows:
        if pb["destination_id"] not in connected:
            continue
        old = pb["platform_video_id"]
        try:
            yt = await asyncio.to_thread(_service, pb["destination_id"])
            items = (await asyncio.to_thread(lambda: yt.videos().list(part="status,statistics", id=old).execute())).get("items") or []
            privacy = items[0]["status"].get("privacyStatus") if items else ""
            views = int((items[0].get("statistics") or {}).get("viewCount") or 0) if items else 0
            if items and (privacy != "private" or views):
                await library._exec("""UPDATE publications SET status = 'uploaded', scheduled_at = NULL, approved_at = NULL, error = ?,
                                       updated_at = ? WHERE id = ?""",  # terminal: nothing retries it
                                    (f"the unedited video {old} is {privacy} with {views} views on YouTube, so it wasn't deleted: "
                                     "replace it by hand in YouTube Studio", library.now(), pb["id"]))
                continue
            if items:  # already gone from YouTube: just clear the row
                await asyncio.to_thread(lambda: yt.videos().delete(id=old).execute())
        except Exception as e:
            logger.error("Could not replace %s: %s", old, e)
            continue
        await library._exec("""UPDATE publications SET platform_video_id = '', url = '', upload_state = '', upload_progress = 0,
                               yt_publish_at = NULL, stale_upload = 0, attempts = 0, next_attempt_at = NULL, error = NULL,
                               notes = ?, updated_at = ? WHERE id = ?""",
                            (f"Replaced the unedited upload {old} (deleted while private) with the edited version", library.now(), pb["id"]))
        logger.info("Deleted unedited upload %s of clip %s; the edited file uploads next", old, pb["clip_id"])


async def tick() -> None:
    import instagram  # type: ignore  # local: instagram imports this module
    await revoke_unapproved()
    await unapproved_slots()
    connected = {d["id"] for d in await library._rows("SELECT id FROM destinations") if service_factory or os.path.exists(token_path(d["id"]))}
    await replace_stale(connected)  # before _due: the edited file uploads in the same tick
    for pb in await _due():
        if pb["destination_id"] in connected:
            await upload_one(pb)
    await sync_schedules()
    await confirm_published()
    try:
        await instagram.tick()  # last: a Reel waits on Meta's processing, YouTube work shouldn't wait on it
    except Exception:
        logger.exception("Instagram tick failed")
    try:
        import trends  # type: ignore
        await trends.daily()
    except Exception:
        logger.exception("Daily trends run failed")
    global _stats_at
    if _stats_at is None or datetime.now() - _stats_at >= STATS_EVERY:
        _stats_at = datetime.now()
        await refresh_stats()
        try:
            await instagram.refresh_stats()
        except Exception:
            logger.exception("Instagram stats refresh failed")


async def _loop() -> None:
    while True:
        try:
            await tick()
        except Exception:
            logger.exception("Publisher tick failed")
        try:
            await asyncio.wait_for(_wake.wait(), TICK_SECONDS)
        except asyncio.TimeoutError:
            pass
        _wake.clear()


def start() -> None:
    if os.getenv("OPENCLIP_PUBLISHER", "1") != "0":
        asyncio.create_task(_loop())


def wake() -> None:
    _wake.set()


# ---------------------------------------------------------------------------
# API: connect a channel, retry, status
# ---------------------------------------------------------------------------

@router.get("/api/publisher/status")
async def api_status():
    dests = await library._rows("SELECT id, name, yt_channel_title, yt_channel_id, yt_refresh_expires_at FROM destinations ORDER BY name")
    for d in dests:
        d["connected"] = os.path.exists(token_path(d["id"]))
    return {"client_configured": os.path.exists(CLIENT_FILE), "configured": os.path.exists(CLIENT_FILE), "redirect_uri": REDIRECT, "destinations": dests}


@router.get("/api/destinations/{dest_id}/connect")
async def api_connect(dest_id: str):
    if not await library._rows("SELECT 1 FROM destinations WHERE id = ?", (dest_id,)):
        raise HTTPException(404, "Destination not found")
    if not os.path.exists(CLIENT_FILE):
        raise HTTPException(400, "Put your Google OAuth client file at secrets/client_secret.json first")
    from google_auth_oauthlib.flow import Flow  # type: ignore
    flow = Flow.from_client_secrets_file(CLIENT_FILE, scopes=SCOPES, redirect_uri=REDIRECT, autogenerate_code_verifier=True)
    url, state = flow.authorization_url(access_type="offline", prompt="consent select_account", include_granted_scopes="true")
    cutoff = time.time() - FLOW_TTL
    for k in [k for k, v in _flows.items() if v[2] < cutoff]:
        del _flows[k]
    _flows[state] = (dest_id, flow, time.time())
    return RedirectResponse(url)


@router.get("/api/oauth/callback")
async def api_oauth_callback(state: str = "", code: str = "", error: str = ""):
    if error or state not in _flows:
        return RedirectResponse(f"{UI}/channels?{urlencode({'youtube_error': error or 'expired'})}")
    dest_id, flow, created = _flows.pop(state)
    if time.time() - created > FLOW_TTL:
        return RedirectResponse(f"{UI}/channels?youtube_error=expired")
    try:
        await asyncio.to_thread(flow.fetch_token, code=code)  # type: ignore[attr-defined]
        _write_token(dest_id, flow.credentials.to_json())  # type: ignore[attr-defined]
        ttl = (getattr(flow, "oauth2session", None) and flow.oauth2session.token or {}).get("refresh_token_expires_in")  # type: ignore[attr-defined]
        await library._exec("UPDATE destinations SET yt_refresh_expires_at = ? WHERE id = ?",
                            ((datetime.now() + timedelta(seconds=int(ttl))).isoformat(sep=" ", timespec="minutes") if ttl else None, dest_id))
        yt = await asyncio.to_thread(_service, dest_id)
        items = (await asyncio.to_thread(lambda: yt.channels().list(part="snippet", mine=True).execute())).get("items", [])
        if items:
            await library._exec("UPDATE destinations SET yt_channel_id = ?, yt_channel_title = ? WHERE id = ?",
                                (items[0]["id"], items[0]["snippet"]["title"], dest_id))
    except Exception as e:
        logger.exception("OAuth callback failed")
        return RedirectResponse(f"{UI}/channels?{urlencode({'youtube_error': type(e).__name__})}")
    wake()
    return RedirectResponse(f"{UI}/channels?{urlencode({'connected': dest_id})}")


@router.post("/api/destinations/{dest_id}/disconnect")
async def api_disconnect(dest_id: str):
    if os.path.exists(token_path(dest_id)):
        os.remove(token_path(dest_id))
    await library._exec("UPDATE destinations SET yt_channel_id = NULL, yt_channel_title = NULL, yt_refresh_expires_at = NULL WHERE id = ?", (dest_id,))
    return {"success": True}


@router.post("/api/library/clips/{clip_id}/publications/{dest_id}/retry")
async def api_retry(clip_id: str, dest_id: str):
    rows = await library._rows("SELECT * FROM publications WHERE clip_id = ? AND destination_id = ?", (clip_id, dest_id))
    if not rows or rows[0]["status"] != "failed":
        raise HTTPException(400, "Only a failed upload can be retried")
    clip = await library.get_library_clip(clip_id)
    if clip["review_status"] != "ready":
        raise HTTPException(400, "Approve the clip first")
    # upload_progress is kept, so the retry searches the channel before uploading (no duplicate)
    await library._exec("""UPDATE publications SET status = 'scheduled', error = NULL, attempts = 0, next_attempt_at = NULL,
                           scheduled_at = COALESCE(scheduled_at, ?), updated_at = ? WHERE id = ?""",
                        (library.now()[:16], library.now(), rows[0]["id"]))
    wake()
    return await library.get_library_clip(clip_id)

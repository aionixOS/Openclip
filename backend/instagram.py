"""
instagram.py — Reels to Instagram professional accounts (Instagram API: Instagram Login tokens on graph.instagram.com,
Unified login / system-user tokens on graph.facebook.com; Connect works out which).

Every Instagram account is its own destination (platform 'instagram') with its own token, so several accounts can be
managed side by side. The token comes from Meta's App Dashboard (Instagram > API setup > Generate token) and is pasted
on the Destinations page; it is refreshed here before its 60 days run out.

Instagram Login can't take a file upload: Meta fetches the video from a public URL. So each post briefly serves ONE file
from a throwaway local server (random path, nothing else on it) through a cloudflared quick tunnel, and both are closed
as soon as Meta has processed the video. The OpenClip backend itself is never exposed.

What the API can't do (Meta's docs, Nov 2026): schedule a post (so Reels publish at slot time and the Mac must be awake),
delete or hide a post (so a published Reel can only be removed in the Instagram app), and set the Paid partnership label
(campaign Reels carry '#Ad' on screen and at the top of the caption instead).

Threads destinations (platform 'threads') post the same way through graph.threads.net with a Threads user token: the
token file, the account columns (ig_user_id, ig_username) and the Connect route are shared; `base == THREADS` switches
the endpoint names and limits.
"""
import asyncio
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import threading
import time
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

import httpx  # type: ignore
from fastapi import APIRouter, HTTPException  # type: ignore
from pydantic import BaseModel, Field  # type: ignore

import learning  # type: ignore
import library  # type: ignore
import publisher  # type: ignore

logger = logging.getLogger(__name__)
router = APIRouter()

GRAPH = "https://graph.instagram.com/v27.0"
FB_GRAPH = "https://graph.facebook.com/v27.0"  # Unified login tokens
THREADS = "https://graph.threads.net/v1.0"  # Threads destinations: same two-step video post, own token and endpoint names
POLL = 30            # seconds between container status checks
PROCESS_LIMIT = 15 * 60
REFRESH_AFTER = timedelta(days=7)   # Meta allows a refresh once a token is 24h old; refresh weekly, well before 60 days
CLOUDFLARED = shutil.which("cloudflared") or "/opt/homebrew/bin/cloudflared"
# A named tunnel on your own domain (fixed hostname: no quick-tunnel rate limit, no fresh DNS to wait for). Without
# both, serve() falls back to a quick tunnel on trycloudflare.com. The credentials file lives outside every repo.
TUNNEL_HOST = os.getenv("OPENCLIP_TUNNEL_HOST", "")
TUNNEL_CREDENTIALS = os.path.expanduser(os.getenv("OPENCLIP_TUNNEL_CREDENTIALS", ""))
_named = threading.Lock()  # one connector at a time: two on one tunnel would get each other's requests
graph_call = None    # tests inject a fake: graph_call(method, path, token, params) -> dict
serve_override = None  # tests inject a fake context manager: serve_override(path) -> public url


class IGError(Exception):
    """kind is what publisher.classify_error expects: retry | wait | reconnect | fatal.
    unanswered: the request may have reached Meta but no reply came back (it may have taken effect)."""
    def __init__(self, kind: str, msg: str, unanswered: bool = False):
        super().__init__(msg)
        self.kind = kind
        self.unanswered = unanswered


def token_path(dest_id: str) -> str:
    return os.path.join(publisher.SECRETS, f"ig-{dest_id}.json")


def _save_token(dest_id: str, data: dict) -> None:
    os.makedirs(publisher.SECRETS, mode=0o700, exist_ok=True)
    path = token_path(dest_id)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(path + ".tmp", path)


def matches(tok: Optional[dict], platform: str) -> bool:
    """The saved token is for the destination's platform: the token picks the endpoints, and a destination's platform can
    be edited, so an Instagram token left on a destination switched to Threads must never post a Reel."""
    return bool(tok) and (tok.get("graph", GRAPH) == THREADS) == (platform == "threads")


def _load_token(dest_id: str) -> Optional[dict]:
    try:
        return json.load(open(token_path(dest_id)))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Graph API
# ---------------------------------------------------------------------------

def name_of(base: str) -> str:
    return "Threads" if base == THREADS else "Instagram"


def _classify(status: int, err: dict, token: str = "", name: str = "Instagram") -> IGError:
    code, msg = err.get("code"), (err.get("error_user_msg") or err.get("message") or "")
    msg = (msg.replace(token, "<token>") if token else msg)[:200]  # Meta's reason, never the token itself
    if code == 190 or status == 401:
        return IGError("reconnect", f"{name} rejected the token ({msg or code or status}): paste a new one for this destination on the Destinations page")
    if code in (4, 9, 17, 32, 613) or status == 429:
        return IGError("wait", f"{name} limit reached ({code}): {msg}")
    if code in (1, 2) or status >= 500:
        return IGError("retry", f"{name} server error ({code or status}): {msg}")
    return IGError("fatal", f"{name} refused the request ({code or status}): {msg}")


def _call(method: str, path: str, token: str, base: str = GRAPH, **params) -> dict:
    """One Graph call. The token travels as a parameter and is never logged or put in an error message."""
    if graph_call:
        return graph_call(method, path, token, params)
    try:
        r = httpx.request(method, path if path.startswith("https://") else f"{base}/{path}", params={**params, "access_token": token}, timeout=60)
    except httpx.TransportError as e:
        raise IGError("retry", f"network error talking to {name_of(base)}: {type(e).__name__}",
                      unanswered=not isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout)))  # a failed connect never sent anything
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or "error" in data:
        raise _classify(r.status_code, data.get("error") or {}, token, name_of(base))
    return data


# ---------------------------------------------------------------------------
# One file, briefly public
# ---------------------------------------------------------------------------

def _file_server(*paths: str) -> tuple[ThreadingHTTPServer, list[str]]:
    """A localhost server that answers one random path per file with that file, and 404 to everything else."""
    names = [f"/{secrets.token_urlsafe(24)}{os.path.splitext(p)[1] or '.mp4'}" for p in paths]  # .jpg for a JPEG: name and type agree
    files = dict(zip(names, paths))

    class One(BaseHTTPRequestHandler):
        def _send(self, body: bool) -> None:
            path = files.get(self.path.split("?")[0])
            if not path:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mimetypes.guess_type(path)[0] or "video/mp4")  # carousel slides are JPEGs
            self.send_header("Content-Length", str(os.path.getsize(path)))
            self.end_headers()
            if body:
                with open(path, "rb") as f:
                    shutil.copyfileobj(f, self.wfile)

        def do_GET(self):
            self._send(True)

        def do_HEAD(self):
            self._send(False)

        def log_message(self, fmt, *a):  # who fetched what, so a platform's "couldn't fetch" can be traced
            h = getattr(self, "headers", None) or {}  # a malformed request has no headers
            logger.info("served %s to %s (%s)", fmt % a, h.get("CF-Connecting-IP", "local"), h.get("User-Agent", "-"))

    srv = ThreadingHTTPServer(("127.0.0.1", 0), One)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, names


def _tunnel(port: int) -> tuple[subprocess.Popen, str]:
    """A cloudflared tunnel to one local port: the named one when configured, else a quick tunnel (random hostname)."""
    named = TUNNEL_HOST and TUNNEL_CREDENTIALS
    args = (["--credentials-file", TUNNEL_CREDENTIALS, "--url", f"http://127.0.0.1:{port}", "run",
             json.load(open(TUNNEL_CREDENTIALS))["TunnelID"]] if named else ["--url", f"http://127.0.0.1:{port}"])
    p = subprocess.Popen([CLOUDFLARED, "tunnel", "--no-autoupdate", *args],
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    found: list[str] = [f"https://{TUNNEL_HOST}"] if named else []
    ready = threading.Event()

    def drain():  # keep reading so the pipe never fills; remember the hostname and when the edge is connected
        for line in p.stderr:
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m and not found:
                found.append(m.group(0))
            if "Registered tunnel connection" in line:
                ready.set()
    threading.Thread(target=drain, daemon=True).start()
    if not ready.wait(60) or not found:
        p.terminate()
        raise IGError("retry", "couldn't open the cloudflared tunnel Instagram fetches the video through")
    if not named:
        time.sleep(8)  # the new hostname needs a moment in DNS; asking too early caches "not found" on this Mac
    return p, found[0]


def _public_ip(host: str) -> str | None:
    """The host's IPv4 address from Cloudflare's DNS over HTTPS. This Mac's resolver is often a router that caches the
    "not found" it got while a fresh quick-tunnel hostname didn't exist yet, and then answers it for longer than the
    reachability check waits, though Instagram's servers resolve the name fine (seen 2026-12-10, router 192.168.88.1)."""
    r = httpx.get("https://1.1.1.1/dns-query", params={"name": host, "type": "A"},
                  headers={"accept": "application/dns-json"}, timeout=10)
    return next((a["data"] for a in r.json().get("Answer", []) if a.get("type") == 1), None)  # type 1 = A; skip CNAMEs


@contextmanager
def serve(*paths: str):
    """Yield a public URL for each file, all through one tunnel: Cloudflare rate-limits quick tunnels (429 after a tunnel per
    carousel slide per retry, 2026-12-10). Close the tunnel and the server on the way out, whatever happens."""
    if serve_override:
        with ExitStack() as stack:
            yield [stack.enter_context(serve_override(p)) for p in paths]
        return
    srv, names = _file_server(*paths)
    name = names[0]  # one server behind one tunnel: if the first file answers, they all do
    tun = None
    lock = _named if TUNNEL_HOST and TUNNEL_CREDENTIALS else None
    if lock:
        lock.acquire()
    try:
        tun, base = _tunnel(srv.server_address[1])
        host = base.split("/")[2]
        for _ in range(30):  # a fresh quick-tunnel hostname takes a few seconds to resolve
            try:
                ip = _public_ip(host)  # look as Instagram does: through the tunnel's public IP, not this Mac's DNS
                with httpx.Client(timeout=10) as c:  # only a Client takes extensions (SNI) in httpx 0.28
                    if ip and c.head(f"https://{ip}{name}", headers={"Host": host}, extensions={"sni_hostname": host}).status_code == 200:
                        break
            except (httpx.HTTPError, ValueError):  # ValueError: a DNS answer that isn't JSON
                pass
            time.sleep(2)
        else:
            raise IGError("retry", "the tunnel opened but the video wasn't reachable through it")
        yield [base + n for n in names]
    finally:
        if tun:
            tun.terminate()
            try:
                tun.wait(10)
            except subprocess.TimeoutExpired:
                tun.kill()
        srv.shutdown()
        srv.server_close()
        if lock:
            lock.release()


# ---------------------------------------------------------------------------
# Posting
# ---------------------------------------------------------------------------

def caption(clip: dict, paid: bool) -> str:
    tags = clip.get("hashtags") or []
    tags = json.loads(tags) if isinstance(tags, str) else tags
    tags = [t for t in tags if t.lower() != "#shorts"][:25]  # Instagram allows 30; #Shorts means nothing there
    parts = ([publisher.DISCLOSURE] if paid else []) + [clip.get("title") or "", clip.get("description") or "", " ".join(tags)]
    return "\n\n".join(p for p in parts if p)[:2200]


def threads_text(clip: dict, paid: bool) -> str:
    """A clip's Threads post text: at most 500 characters, and only the first hashtag becomes the post's topic."""
    tags = clip.get("hashtags") or []
    tags = json.loads(tags) if isinstance(tags, str) else tags
    tag = next((t for t in tags if t.lower() != "#shorts"), "")
    head = ([publisher.DISCLOSURE] if paid else []) + [(clip.get("title") or "").strip()]
    desc, room = (clip.get("description") or "").strip(), 500 - len("\n\n".join(head + [tag])) - 4
    if len(desc) > room:  # the description gives way; #Ad, the title and the topic tag stay whole
        desc = desc[:max(room - 1, 0)].rsplit(" ", 1)[0].rstrip() + "…" if room > 1 else ""
    return "\n\n".join(x for x in head + [desc, tag] if x)[:500]  # [:500]: a title alone can't break the limit


def prepare(token: str, user_id: str, path: str, text: str, base: str = GRAPH, trial: bool = False) -> str:
    """Hand Meta the video and wait until it's processed. Nothing is public yet, so a failure here is safe to retry.
    trial: a Trial Reel (non-followers first). MANUAL = a person graduates it to followers in the app; there is no API for that."""
    th = base == THREADS
    with serve(path) as (url,):
        if th:
            cid = _call("POST", f"{user_id}/threads", token, base, media_type="VIDEO", video_url=url, text=text)["id"]
        else:
            cid = _call("POST", f"{user_id}/media", token, base, media_type="REELS", video_url=url, caption=text, share_to_feed="true",
                        **({"trial_params": json.dumps({"graduation_strategy": "MANUAL"})} if trial else {}))["id"]
        return _wait(token, cid, base)


def _wait(token: str, cid: str, base: str = GRAPH) -> str:
    """Poll a container until Meta has processed it (it fetches the file meanwhile, so the caller keeps the tunnel open)."""
    th = base == THREADS
    deadline = time.time() + PROCESS_LIMIT
    while True:
        st = _call("GET", cid, token, base, fields="status,error_message" if th else "status_code,status")
        code = st.get("status" if th else "status_code")
        if code == "FINISHED":
            return cid
        if code in ("ERROR", "EXPIRED"):  # Threads puts the reason in error_message, Instagram in status
            raise IGError("fatal", f"{name_of(base)} couldn't process the media: {st.get('error_message') or st.get('status') or code}")
        if time.time() > deadline:
            raise IGError("retry", f"{name_of(base)} took over 15 minutes to process the media")
        time.sleep(POLL)


def _media(path: str, url: str) -> dict:
    """The container field for one served file: a JPEG is an image_url, anything else a video."""
    return {"image_url": url} if path.endswith(".jpg") else {"video_url": url}


def prepare_media(token: str, user_id: str, fmt: str, paths: list[str], text: str, base: str = GRAPH, audio: Optional[dict] = None,
                  trial: bool = False) -> str:
    """An Instagram container for an original of any format, processed and ready for publish(). Nothing is public yet.
    reel: as prepare(), plus audio_configuration when a track was picked (Meta refuses the Reel if the track is gone: it never
    posts without it). post: one JPEG with the caption. story: one JPEG or video, no caption (Stories have none).
    carousel: each piece is its own container, all fetched through one tunnel, then a parent with the caption."""
    if fmt == "reel" and not audio:
        return prepare(token, user_id, paths[0], text, base, trial)
    if fmt == "carousel":
        kids = []
        with serve(*paths) as urls:
            for path, url in zip(paths, urls):
                extra = {} if path.endswith(".jpg") else {"media_type": "VIDEO"}
                kids.append(_wait(token, _call("POST", f"{user_id}/media", token, base, is_carousel_item="true", **extra, **_media(path, url))["id"], base))
        return _wait(token, _call("POST", f"{user_id}/media", token, base, media_type="CAROUSEL", children=",".join(kids), caption=text)["id"], base)
    params = {"reel": {"media_type": "REELS", "caption": text, "share_to_feed": "true"},
              "post": {"caption": text}, "story": {"media_type": "STORIES"}}[fmt]
    if fmt == "reel":
        params["audio_configuration"] = json.dumps({k: audio[k] for k in ("audio_id", "audio_volume", "video_volume")}, separators=(",", ":"))
        if trial:
            params["trial_params"] = json.dumps({"graduation_strategy": "MANUAL"})
    with serve(paths[0]) as (url,):
        return _wait(token, _call("POST", f"{user_id}/media", token, base, **params, **_media(paths[0], url))["id"], base)


def publish(token: str, user_id: str, cid: str, base: str = GRAPH) -> tuple[str, str]:
    mid = _call("POST", f"{user_id}/{'threads_publish' if base == THREADS else 'media_publish'}", token, base, creation_id=cid)["id"]
    try:
        link = _call("GET", mid, token, base, fields="permalink").get("permalink") or ""
    except IGError:
        link = ""  # it's posted; the link is a nicety
    return mid, link


# Media insights metric names, per media type (Meta, Instagram Platform > Instagram Media > Insights, read Dec 2026):
# https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights
# likes, comments and saved are FEED and REELS only; a story has views and shares, and only for 24 hours. Needs
# instagram_business_manage_insights (Instagram Login) or instagram_manage_insights (Facebook/Unified login).
# Reels also have ig_reels_avg_watch_time in milliseconds (checked live 2026-12-11: ig_reels_video_view_total_time / reach
# gave the same 10.9 s) and reels_skip_rate, a percentage of viewers who swiped away at the start.
INSIGHTS = {"reel": "views,likes,comments,shares,saved,ig_reels_avg_watch_time,reels_skip_rate", "post": "views,likes,comments,shares,saved",
            "carousel": "views,likes,comments,shares,saved", "story": "views,shares"}
_INSIGHT_COLS = {"views": "views", "likes": "likes", "comments": "comments", "shares": "shares", "saved": "saves"}
_insights_warned: set[str] = set()  # kinds of failure already logged in this refresh


def fetch_insights(token: str, media_id: str, fmt: str = "reel", base: str = GRAPH, duration_s: Optional[float] = None) -> Optional[dict]:
    """Lifetime counts of one post as video_stats columns, or None when Meta won't give them (no insights permission, a
    story past 24 hours, a deleted post). A reel also gets avg_view_s and skip_rate, and avg_view_pct when its length is
    known. Each kind of failure is logged once per refresh; _call keeps the token out of errors."""
    try:
        data = _call("GET", f"{media_id}/insights", token, base, metric=INSIGHTS.get(fmt, INSIGHTS["post"])).get("data") or []
    except IGError as e:
        if e.kind not in _insights_warned:
            _insights_warned.add(e.kind)
            logger.warning("Instagram insights unavailable (%s): %s", e.kind, e)
        return None
    out = {}
    for m in data:
        v = (m.get("total_value") or {}).get("value", (m.get("values") or [{}])[0].get("value"))
        if v is None:
            continue
        if m.get("name") in _INSIGHT_COLS:
            out[_INSIGHT_COLS[m["name"]]] = int(v)
        elif m.get("name") == "ig_reels_avg_watch_time":
            out["avg_view_s"] = round(v / 1000, 2)
            if duration_s:  # same meaning as YouTube's averageViewPercentage: rewatches can take it past 100
                out["avg_view_pct"] = round(100 * v / 1000 / duration_s, 2)
        elif m.get("name") == "reels_skip_rate":
            out["skip_rate"] = float(v)
    return out


async def refresh_stats() -> None:
    """Insights of every published Instagram original, on publisher's STATS_EVERY timer. A failure keeps the rows already saved."""
    _insights_warned.clear()
    try:
        pubs = await library._rows("""SELECT op.destination_id, op.platform_video_id, a.content_id, a.format, a.manifest
                                      FROM original_publications op JOIN original_assets a ON a.id = op.asset_id
                                      WHERE op.platform = 'instagram' AND op.status = 'published' AND op.platform_video_id != ''""")
    except sqlite3.OperationalError:  # originals tables not created (a test DB without originals.init_schema)
        return
    for p in pubs:
        tok = _load_token(p["destination_id"])
        if not matches(tok, "instagram"):
            continue
        try:
            duration = (json.loads(p["manifest"] or "{}").get("file") or {}).get("durationS")
            st = await asyncio.to_thread(fetch_insights, tok["access_token"], p["platform_video_id"], p["format"], tok.get("graph", GRAPH), duration)
        except Exception as e:
            logger.warning("Instagram insights failed for media %s: %s", p["platform_video_id"], type(e).__name__)
            continue
        if st:
            await learning.save_stats([{**st, "platform_video_id": p["platform_video_id"], "destination_id": p["destination_id"],
                                        "content_id": p["content_id"]}])


async def upload_one(pb: dict) -> None:
    clip = await library.get_library_clip(pb["clip_id"])
    if not pb.get("approved_at"):
        return
    if clip["review_status"] != "ready" or library.approval_problems(clip):  # re-check at the last moment
        await library._exec("UPDATE publications SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                            ("no longer passes approval: " + "; ".join(library.approval_problems(clip) or ["not approved"]), library.now(), pb["id"]))
        return
    platform = pb.get("platform") or "instagram"
    name = library.PLATFORM_NAMES[platform]
    ok, why = library.source_rights_ok(clip, platform)
    if not ok:
        await library._exec("UPDATE publications SET status = 'not_uploaded', scheduled_at = NULL, error = ?, updated_at = ? WHERE id = ?",
                            (why, library.now(), pb["id"]))
        return
    if pb.get("upload_state") == "publishing":  # an earlier attempt died while posting: it may be live, never post twice
        await library._exec("UPDATE publications SET status = 'failed', upload_state = '', error = ?, updated_at = ? WHERE id = ?",
                            (f"an earlier attempt may have posted this: check the {name} account, then retry from the clip if it isn't there",
                             library.now(), pb["id"]))
        return
    tok = _load_token(pb["destination_id"])
    if not tok:
        return
    if not matches(tok, platform):
        await publisher._fail_or_retry(pb, IGError("reconnect", f"the saved token is for another platform: connect {name} again on the Channels page"))
        return
    paid = library.campaign_terms(clip, platform) is not None
    path = await asyncio.to_thread(publisher.disclosed_copy, clip["abs_path"], clip["id"]) if paid else clip["abs_path"]
    text = threads_text(clip, paid) if platform == "threads" else caption(clip, paid)
    try:
        cid = await asyncio.to_thread(prepare, tok["access_token"], tok["user_id"], path, text, tok.get("graph", GRAPH))
    except Exception as e:
        await publisher._fail_or_retry(pb, e)
        return
    finally:
        if paid and os.path.exists(path):
            os.remove(path)
    await library._exec("UPDATE publications SET upload_state = 'publishing', updated_at = ? WHERE id = ?", (library.now(), pb["id"]))
    try:
        mid, link = await asyncio.to_thread(publish, tok["access_token"], tok["user_id"], cid, tok.get("graph", GRAPH))
    except Exception as e:
        if isinstance(e, IGError) and not e.unanswered:  # Instagram answered with an error: it didn't post
            await library._exec("UPDATE publications SET upload_state = '' WHERE id = ?", (pb["id"],))
            await publisher._fail_or_retry(pb, e)
            return
        # no answer: it may have posted, so stop here (upload_state stays 'publishing')
        await library._exec("UPDATE publications SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                            (f"lost contact while posting ({type(e).__name__}): check the {name} account before retrying", library.now(), pb["id"]))
        return
    await library._exec(
        """UPDATE publications SET platform_video_id = ?, url = ?, upload_date = ?, status = 'published', upload_state = 'done',
           error = NULL, next_attempt_at = NULL, approved_at = NULL, updated_at = ? WHERE id = ?""",
        (mid, link, library.now()[:10], library.now(), pb["id"]))
    logger.info("Posted clip %s to %s as %s media %s", clip["id"], pb["destination_name"], name, mid)
    publisher.go_live_alert(clip, mid, datetime.now(), url=link or f"{platform} media {mid}", platform=platform)


def audio_search(token: str, user_id: str, base: str, query: str = "") -> list[dict]:
    """Instagram's music cleared for apps (the Audio API: Facebook/Unified login tokens on graph.facebook.com only).
    No query = what's trending for this account. Only ids, names and Meta's is_ads_eligible are kept (None = Meta didn't say,
    which on 2026-12-09 was every search hit and half the trending ones): tracks are attached by id, never downloaded.
    ponytail: one page (Meta returned 25); trending carries an undocumented paging.cursors.after, unused until Meta documents it."""
    if base != FB_GRAPH:
        raise IGError("reconnect", "Instagram's music library needs a Unified login (graph.facebook.com) token for this account")
    r = _call("GET", "ig_audio", token, base, user_id=user_id, audio_type="music", **({"search_query": query} if query else {}))
    return [{"audio_id": str(a["audio_id"]), "title": a.get("title") or "", "artist": a.get("display_artist") or "",
             "duration_ms": a.get("duration_in_ms"), "link": a.get("on_platform_audio_preview_link") or "",
             "is_ads_eligible": a.get("is_ads_eligible")} for a in r.get("audio") or []]


@router.get("/api/instagram/{dest_id}/audio")
async def api_audio(dest_id: str, q: str = ""):
    """Trending (no q) or matching tracks for this Instagram account, all kept in ig_audio (the music library) under this account.
    A trending fetch re-ranks this account's tracks; a search keeps their ranks, and neither erases a known is_ads_eligible."""
    tok = _load_token(dest_id)
    if not tok or not matches(tok, "instagram"):
        raise HTTPException(404, "No connected Instagram destination with that id")
    try:
        tracks = await asyncio.to_thread(audio_search, tok["access_token"], tok["user_id"], tok.get("graph", GRAPH), q.strip()[:100])
    except IGError as e:
        raise HTTPException(502, str(e))
    trending, stamp = not q.strip(), library.now()
    if trending:
        await library._exec("UPDATE ig_audio SET trending_rank = NULL WHERE destination_id = ?", (dest_id,))
    for rank, a in enumerate(tracks, 1):
        await library._exec("""INSERT INTO ig_audio (audio_id, destination_id, title, artist, duration_ms, link, is_ads_eligible, trending_rank, first_seen, last_seen)
                               VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(audio_id, destination_id) DO UPDATE SET title = excluded.title,
                               artist = excluded.artist, duration_ms = excluded.duration_ms, link = excluded.link,
                               is_ads_eligible = COALESCE(excluded.is_ads_eligible, ig_audio.is_ads_eligible),
                               trending_rank = COALESCE(excluded.trending_rank, ig_audio.trending_rank), last_seen = excluded.last_seen""",
                            (a["audio_id"], dest_id, a["title"], a["artist"], a["duration_ms"], a["link"], a["is_ads_eligible"],
                             rank if trending else None, stamp, stamp))
    return tracks


@router.get("/api/instagram/audio/library")
async def api_audio_library():
    """Every trending track seen so far, the most recent trend first."""
    return await library._rows("SELECT * FROM ig_audio ORDER BY destination_id, trending_rank IS NULL, trending_rank, last_seen DESC")


@router.get("/api/v1/music")
async def api_v1_music(destination: str = ""):
    """Instagram's licensed tracks seen for this destination (trending or found by a person's search), for agents (mcp) and
    Creative Studio: an allowlist read of ig_audio. Reads the table only: no Graph call, no token, no preview link.
    is_ads_eligible is Meta's flag, ads only: true, false, or null when Meta didn't say."""
    d = await library._rows("SELECT platform FROM destinations WHERE id = ?", (destination,)) if destination else []
    if not d or d[0]["platform"] != "instagram":
        raise HTTPException(400, "destination must be the id of an Instagram upload channel")
    return [{"audio_id": r["audio_id"], "title": r["title"], "artist": r["artist"], "duration_ms": r["duration_ms"],
             "trending_rank": r["trending_rank"], "last_seen": r["last_seen"],
             "is_ads_eligible": None if r["is_ads_eligible"] is None else bool(r["is_ads_eligible"])}
            for r in await library._rows("SELECT * FROM ig_audio WHERE destination_id = ? ORDER BY trending_rank IS NULL, trending_rank, last_seen DESC", (destination,))]


async def init_schema() -> None:
    cols = {r["name"] for r in await library._rows("PRAGMA table_info(ig_audio)")}
    if cols and "is_ads_eligible" not in cols:  # the first shape keyed a track once, whichever account saw it last: move it aside
        await library._exec("ALTER TABLE ig_audio RENAME TO ig_audio_v1")
    await library._exec("""CREATE TABLE IF NOT EXISTS ig_audio (audio_id TEXT NOT NULL, destination_id TEXT NOT NULL, title TEXT NOT NULL,
                           artist TEXT NOT NULL, duration_ms INTEGER, link TEXT NOT NULL, is_ads_eligible INTEGER, trending_rank INTEGER,
                           first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, PRIMARY KEY (audio_id, destination_id))""")
    if cols and "is_ads_eligible" not in cols:
        await library._exec("""INSERT INTO ig_audio (audio_id, destination_id, title, artist, duration_ms, link, trending_rank, first_seen, last_seen)
                               SELECT audio_id, destination_id, title, artist, duration_ms, link, trending_rank, first_seen, last_seen
                               FROM ig_audio_v1 WHERE destination_id IS NOT NULL""")
        await library._exec("DROP TABLE ig_audio_v1")


async def refresh_tokens() -> None:
    for d in await library._rows("SELECT id, name FROM destinations WHERE platform IN ('instagram', 'threads')"):
        tok = _load_token(d["id"])
        host = tok and tok.get("graph", GRAPH)
        if host not in (GRAPH, THREADS) or datetime.now() - datetime.fromisoformat(tok["refreshed_at"]) < REFRESH_AFTER:
            continue  # no token, or a Unified login (system-user) token, which doesn't expire this way
        url, grant = (("https://graph.threads.net/refresh_access_token", "th_refresh_token") if host == THREADS
                      else ("https://graph.instagram.com/refresh_access_token", "ig_refresh_token"))
        try:
            new = await asyncio.to_thread(_call, "GET", url, tok["access_token"], host, grant_type=grant)
            _save_token(d["id"], {**tok, "access_token": new["access_token"], "refreshed_at": datetime.now().isoformat(timespec="seconds")})
            logger.info("Refreshed the %s token for %s", name_of(host), d["name"])
        except IGError as e:
            logger.warning("%s token refresh failed for %s: %s", name_of(host), d["name"], e)


async def tick() -> None:
    """Post every approved Reel or Threads video whose slot has come (the APIs can't schedule, so it posts at slot time)."""
    await refresh_tokens()
    rows = await library._rows(
        """SELECT pb.*, d.timezone, d.name AS destination_name, d.platform FROM publications pb
           JOIN destinations d ON d.id = pb.destination_id JOIN clips c ON c.id = pb.clip_id
           WHERE d.platform IN ('instagram', 'threads') AND pb.status = 'scheduled' AND pb.platform_video_id = '' AND c.review_status = 'ready'
             AND pb.approved_at IS NOT NULL AND pb.scheduled_at IS NOT NULL AND (pb.next_attempt_at IS NULL OR pb.next_attempt_at <= ?)
           ORDER BY pb.scheduled_at""", (library.now(),))
    for pb in rows:
        if pb["scheduled_at"] <= library.local_now(pb["timezone"] or library.LOCAL_TZ).strftime("%Y-%m-%d %H:%M"):
            await upload_one(pb)


# ---------------------------------------------------------------------------
# Connecting an account (a person pastes the token; agents can't)
# ---------------------------------------------------------------------------

class TokenIn(BaseModel):
    access_token: str
    ig_user_id: Optional[str] = Field(None, pattern=r"^\d+$")  # digits only: _call treats an https:// path as a URL


@router.post("/api/instagram/{dest_id}/token")
async def api_connect(dest_id: str, body: TokenIn):
    d = await library._rows("SELECT id, platform FROM destinations WHERE id = ?", (dest_id,))
    if not d or d[0]["platform"] not in ("instagram", "threads"):
        raise HTTPException(404, "No Instagram or Threads destination with that id")
    token, label = body.access_token.strip(), library.PLATFORM_NAMES[d[0]["platform"]]
    try:
        graph, uid, name = await asyncio.to_thread(_identify_threads if d[0]["platform"] == "threads" else _identify, token, body.ig_user_id)
    except IGError as e:
        logger.warning("%s Connect refused a token: %s", label, e)
        raise HTTPException(400, f"{label} didn't accept that token: {e}")
    _save_token(dest_id, {"access_token": token, "user_id": uid, "graph": graph, "refreshed_at": datetime.now().isoformat(timespec="seconds")})
    await library._exec("UPDATE destinations SET ig_user_id = ?, ig_username = ? WHERE id = ?", (uid, name, dest_id))
    return {"connected": True, "username": name}


def _identify(token: str, ig_id: Optional[str] = None) -> tuple[str, str, Optional[str]]:
    """(host, Instagram account id, username) for a pasted token. An Instagram Login token answers /me on
    graph.instagram.com. A Unified login (system-user) token can't name its own account there or through
    debug_token, so it needs the account id from the Meta dashboard, checked here by reading that account."""
    try:
        me = _call("GET", "me", token, fields="user_id,username")
        return GRAPH, me["user_id"], me.get("username")
    except IGError as first:
        if not ig_id:
            raise IGError(first.kind, f"{first}. For a Unified login token, also paste the Instagram account ID from the Meta dashboard")
    acct = _call("GET", ig_id, token, FB_GRAPH, fields="id,username")
    if acct.get("id") != ig_id or not acct.get("username"):  # a 200 can be an empty {}: that isn't access
        raise IGError("fatal", f"the token can't read Instagram account {ig_id}")
    _call("GET", f"{ig_id}/content_publishing_limit", token, FB_GRAPH)  # needs instagram_content_publish
    return FB_GRAPH, ig_id, acct["username"]


def _identify_threads(token: str, _ig_id: Optional[str] = None) -> tuple[str, str, Optional[str]]:
    """A Threads user token names its own profile; reading the post quota proves threads_content_publish."""
    me = _call("GET", "me", token, THREADS, fields="id,username")
    _call("GET", f"{me['id']}/threads_publishing_limit", token, THREADS, fields="quota_usage")
    return THREADS, me["id"], me.get("username")


@router.delete("/api/instagram/{dest_id}/token")
async def api_disconnect(dest_id: str):
    if os.path.exists(token_path(dest_id)):
        os.remove(token_path(dest_id))
    await library._exec("UPDATE destinations SET ig_user_id = NULL, ig_username = NULL WHERE id = ?", (dest_id,))
    return {"connected": False}

"""
trends.py — what's taking off in each upload channel's niche, from the YouTube Data API.

Per destination with niche keywords (e.g. "GTA 6, Kai Cenat"), once a day or on demand:
- taking off: gaming videos on YouTube's trending charts (US, IN) that match the niche or come from a tracked creator,
  ranked by views per hour; plus streams live right now. A tracked creator's finished video can be queued for clipping
  (the rights gate still applies to everything made from it).
- formats that work: Shorts from the last 7 days that beat their own channel's average (views / channel's views per video),
  so titles and hooks can follow what's working.
- hashtags: the tags those outlier Shorts carry, weighted by their views. (Instagram's hashtag search needs Facebook Login,
  which this setup doesn't use, so hashtags come from YouTube.)

Quota: this shares the daily YouTube quota with uploads, so it has its own hard cap (DAILY_UNITS). A run that would go
over stops early and says so; uploads never wait on trends.
"""
import asyncio
import json
import logging
import math
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException  # type: ignore
from pydantic import BaseModel  # type: ignore

import library  # type: ignore
import publisher  # type: ignore
import settings as settings_mod  # type: ignore

logger = logging.getLogger(__name__)
router = APIRouter()

DAILY_UNITS = 1000           # of the project's daily YouTube quota (10,000 by default), shared with uploads
SEARCH, LIST = 100, 1        # YouTube Data API costs per call
REGIONS = ("US", "IN")
MAX_KEYWORDS = 3
RUN_AFTER = "09:00"          # the daily run, local time
OUT_DIR = os.path.join(library.ROOT, "tmp", "trends")


class Capped(Exception):
    pass


async def _spend(units: int) -> None:
    today = datetime.now().date().isoformat()
    raw = json.loads(await settings_mod.get_setting("trends_units") or "{}")
    used = raw.get("used", 0) if raw.get("date") == today else 0
    if used + units > DAILY_UNITS:
        raise Capped(f"today's trend budget ({DAILY_UNITS} quota units) is used up; uploads keep the rest")
    await settings_mod.set_setting("trends_units", json.dumps({"date": today, "used": used + units}))


def keywords(dest: dict) -> list[str]:
    return [k.strip() for k in (dest.get("trend_keywords") or "").split(",") if k.strip()][:MAX_KEYWORDS]


def _matches(item: dict, kws: list[str]) -> bool:
    text = " ".join([item["snippet"].get("title", ""), item["snippet"].get("description", "")[:500], " ".join(item["snippet"].get("tags") or [])]).lower()
    return any(k.lower() in text for k in kws)


def _secs(iso: str) -> int:
    m = re.match(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    d, h, mi, s = (int(x or 0) for x in m.groups()) if m else (0, 0, 0, 0)
    return d * 86400 + h * 3600 + mi * 60 + s


def _item(v: dict, tracked: dict, avg: Optional[float] = None) -> dict:
    sn, st = v["snippet"], v.get("statistics", {})
    views = int(st.get("viewCount", 0))
    age_h = max(1.0, (datetime.now(timezone.utc) - datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))).total_seconds() / 3600)
    live = v.get("liveStreamingDetails") or {}
    return {"id": v["id"], "title": sn["title"], "channel": sn["channelTitle"], "channel_yt_id": sn["channelId"],
            "url": f"https://www.youtube.com/watch?v={v['id']}", "views": views, "age_h": round(age_h, 1),
            "views_per_h": round(views / age_h), "duration_s": _secs(v.get("contentDetails", {}).get("duration", "")),
            "live_now": sn.get("liveBroadcastContent") == "live", "viewers": int(live.get("concurrentViewers", 0) or 0),
            "outlier": round(views / avg, 1) if avg else None, "tracked_channel_id": tracked.get(sn["channelId"])}


async def _tracked(yt) -> dict:
    """Our source creators' YouTube channel ids, resolved from their @handles once and cached."""
    cache = json.loads(await settings_mod.get_setting("trends_handle_ids") or "{}")
    out = {}
    for ch in await library.list_channels(active_only=False):
        handle = (re.search(r"/(@[\w.-]+)", ch["youtube_url"] or "") or [None, None])[1]
        if not handle:
            continue
        if handle not in cache:
            await _spend(LIST)
            items = (await asyncio.to_thread(lambda: yt.channels().list(part="id", forHandle=handle).execute())).get("items", [])
            cache[handle] = items[0]["id"] if items else ""
        if cache[handle]:
            out[cache[handle]] = ch["id"]
    await settings_mod.set_setting("trends_handle_ids", json.dumps(cache))
    return out


async def _videos(yt, ids: list[str], part="snippet,statistics,contentDetails,liveStreamingDetails") -> list[dict]:
    out = []
    for i in range(0, len(ids), 50):
        await _spend(LIST)
        out += (await asyncio.to_thread(lambda: yt.videos().list(part=part, id=",".join(ids[i:i + 50])).execute())).get("items", [])
    return out


async def run(dest: dict) -> dict:
    kws = keywords(dest)
    res = {"fetched_at": library.now(), "keywords": kws, "taking_off": [], "live": [], "formats": [], "hashtags": [], "notes": []}
    yt_dest = next((d for d in await library._rows("SELECT id FROM destinations WHERE COALESCE(platform,'youtube') = 'youtube'")
                    if publisher.service_factory or os.path.exists(publisher.token_path(d["id"]))), None)
    if not kws:
        res["notes"].append("add niche keywords for this channel (e.g. 'GTA 6, Kai Cenat') to find what's trending in it")
    elif not yt_dest:
        res["notes"].append("connect a YouTube channel first: trends read the YouTube Data API through it")
    else:
        yt = await asyncio.to_thread(publisher._service, yt_dest["id"])
        try:
            tracked = await _tracked(yt)
            # 1. trending charts, gaming
            pop = []
            for region in REGIONS:
                await _spend(LIST)
                pop += (await asyncio.to_thread(lambda: yt.videos().list(part="snippet,statistics,contentDetails", chart="mostPopular",
                                                                         videoCategoryId="20", regionCode=region, maxResults=50).execute())).get("items", [])
            seen = set()
            for v in pop:
                if v["id"] not in seen and (_matches(v, kws) or v["snippet"]["channelId"] in tracked):
                    seen.add(v["id"])
                    res["taking_off"].append(_item(v, tracked))
            res["taking_off"].sort(key=lambda x: -x["views_per_h"])
            # 2. live now in the niche
            await _spend(SEARCH)
            ids = [x["id"]["videoId"] for x in (await asyncio.to_thread(lambda: yt.search().list(
                part="id", type="video", eventType="live", q="|".join(kws), order="viewCount", maxResults=15).execute())).get("items", [])]
            res["live"] = sorted((_item(v, tracked) for v in await _videos(yt, ids)), key=lambda x: -x["viewers"])
            # 3. Shorts beating their own channel, last 7 days
            since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
            short_ids = []
            for kw in kws:
                await _spend(SEARCH)
                short_ids += [x["id"]["videoId"] for x in (await asyncio.to_thread(lambda: yt.search().list(
                    part="id", type="video", videoDuration="short", publishedAfter=since, order="viewCount", q=kw, maxResults=25).execute())).get("items", [])]
            shorts = await _videos(yt, list(dict.fromkeys(short_ids)), "snippet,statistics,contentDetails")
            chans = list({v["snippet"]["channelId"] for v in shorts})
            avg = {}
            for i in range(0, len(chans), 50):
                await _spend(LIST)
                for c in (await asyncio.to_thread(lambda: yt.channels().list(part="statistics", id=",".join(chans[i:i + 50])).execute())).get("items", []):
                    s = c["statistics"]
                    avg[c["id"]] = int(s.get("viewCount", 0)) / max(1, int(s.get("videoCount", 1)))
            items = [x for x in (_item(v, tracked, avg.get(v["snippet"]["channelId"])) for v in shorts) if x["duration_s"] <= 180]  # "short" means under 4 min; Shorts are up to 3
            res["formats"] = sorted((x for x in items if x["outlier"] and x["views"] >= 10_000), key=lambda x: -x["outlier"])[:15]
            # 4. hashtags those Shorts use, weighted by views (log, so one huge video doesn't drown the rest)
            weight = Counter()
            for v in shorts:
                text = v["snippet"].get("title", "") + " " + v["snippet"].get("description", "")
                for tag in {t.lower() for t in re.findall(r"#\w+", text)} - {"#shorts", "#short", "#viral", "#fyp"}:
                    weight[tag] += math.log10(1 + int(v.get("statistics", {}).get("viewCount", 0)))
            res["hashtags"] = [{"tag": t, "score": round(s, 1)} for t, s in weight.most_common(20)]
        except Capped as e:
            res["notes"].append(f"stopped early: {e}")
        except Exception as e:
            kind, msg = publisher.classify_error(e)
            res["notes"].append(f"YouTube: {msg}")
    os.makedirs(OUT_DIR, exist_ok=True)
    json.dump(res, open(os.path.join(OUT_DIR, f"{dest['id']}.json"), "w"))
    return res


def latest(dest_id: str) -> Optional[dict]:
    try:
        return json.load(open(os.path.join(OUT_DIR, f"{dest_id}.json")))
    except (OSError, ValueError):
        return None


async def daily() -> None:
    """Once a day after RUN_AFTER, refresh every channel that has niche keywords."""
    if datetime.now().strftime("%H:%M") < RUN_AFTER:
        return
    for d in await library._rows("SELECT * FROM destinations WHERE COALESCE(trend_keywords, '') != ''"):
        last = latest(d["id"])
        if not last or last["fetched_at"][:10] != library.now()[:10]:
            await run(d)


# ---------------------------------------------------------------------------
# API (people only)
# ---------------------------------------------------------------------------

@router.get("/api/trends")
async def api_trends():
    return [{"destination_id": d["id"], "name": d["name"], "platform": d.get("platform") or "youtube", "keywords": d.get("trend_keywords") or "",
             "results": latest(d["id"])} for d in await library._rows("SELECT * FROM destinations ORDER BY name")]


class KeywordsIn(BaseModel):
    keywords: str


@router.put("/api/trends/{dest_id}/keywords")
async def api_keywords(dest_id: str, body: KeywordsIn):
    kws = ", ".join(k.strip() for k in body.keywords.split(",") if k.strip())[:200]
    await library._exec("UPDATE destinations SET trend_keywords = ? WHERE id = ?", (kws, dest_id))
    return {"keywords": kws}


@router.post("/api/trends/{dest_id}/refresh")
async def api_refresh(dest_id: str):
    rows = await library._rows("SELECT * FROM destinations WHERE id = ?", (dest_id,))
    if not rows:
        raise HTTPException(404, "No such upload channel")
    return await run(rows[0])


class QueueIn(BaseModel):
    video_id: str


@router.post("/api/trends/queue")
async def api_queue(body: QueueIn):
    """Clip a trending video. Only a finished video from a creator you track; the rights gate still decides what can be published."""
    import production  # type: ignore  # local: production imports a lot
    if not re.fullmatch(r"[\w-]{11}", body.video_id):
        raise HTTPException(400, "Not a YouTube video id")
    yt_dest = next((d for d in await library._rows("SELECT id FROM destinations WHERE COALESCE(platform,'youtube') = 'youtube'")
                    if publisher.service_factory or os.path.exists(publisher.token_path(d["id"]))), None)
    if not yt_dest:
        raise HTTPException(409, "Connect a YouTube channel first")
    yt = await asyncio.to_thread(publisher._service, yt_dest["id"])
    try:
        v = (await _videos(yt, [body.video_id]))[0]
        tracked = await _tracked(yt)
    except Capped as e:
        raise HTTPException(429, str(e))
    except IndexError:
        raise HTTPException(404, "YouTube has no such video")
    ch_id = tracked.get(v["snippet"]["channelId"])
    if not ch_id:
        raise HTTPException(403, "Only videos from creators you track can be queued: add the creator on the Channels page first")
    if v["snippet"].get("liveBroadcastContent") in ("live", "upcoming"):
        raise HTTPException(409, "Still live: the live watcher records it while it's on (turn on Record live for this creator)")
    ch = await library.get_channel(ch_id)
    live_status = "was_live" if (v.get("liveStreamingDetails") or {}).get("actualStartTime") else "not_live"
    queued = []
    for route in await production.channel_strategies(ch):
        if not production.title_ok(route, v["snippet"]["title"]):
            continue
        if await library._rows("SELECT 1 FROM projects WHERE video_id = ? AND COALESCE(strategy,'streamer') = ?", (v["id"], route["strategy"])):
            continue
        await production.queue_job(f"https://www.youtube.com/watch?v={v['id']}", ch_id, "vod", None, v["snippet"]["title"],
                                   strategy=route["strategy"], live_status=live_status)
        queued.append(route["strategy"])
    return {"queued": queued}


# ---------------------------------------------------------------------------
# Trend libraries: per channel, the hooks and memes a weekly Instagram scout keeps in <root>/<channel>/trends.json.
# Read-only here; only the scout's update.mjs writes them. Override the root with the "trend_library_dir" setting.
# ---------------------------------------------------------------------------

LIBRARY_ROOT = os.path.expanduser("~/personal/cs-projects/_library/trends")
SLUG = re.compile(r"[a-z0-9-]+")


def _squash(name: str) -> str:
    """'Golden Geeks' and 'golden-geek' both squash to 'goldengeek', to match a scout folder to an upload channel."""
    return re.sub(r"[^a-z0-9]", "", name.lower()).rstrip("s")


@router.get("/api/trends/library")
async def api_libraries():
    """Every channel folder, matched to an upload channel by name where it's obvious; ready once its scout has written."""
    root = await settings_mod.get_setting("trend_library_dir") or LIBRARY_ROOT
    try:
        slugs = sorted(d for d in os.listdir(root) if SLUG.fullmatch(d) and os.path.isdir(os.path.join(root, d)))
    except OSError:
        return []
    dests = await library._rows("SELECT id, name FROM destinations ORDER BY name")
    out = []
    for slug in slugs:
        dest = next((d for d in dests if _squash(d["name"]) == _squash(slug)), None)
        out.append({"channel": slug, "name": dest["name"] if dest else slug.replace("-", " ").title(),
                    "destination_id": dest["id"] if dest else None, "ready": os.path.isfile(os.path.join(root, slug, "trends.json"))})
    return out


@router.get("/api/trends/library/{channel}")
async def api_library(channel: str):
    if not SLUG.fullmatch(channel):  # keeps the path inside the root
        raise HTTPException(400, "A channel is lowercase letters, digits and dashes")
    path = os.path.join(await settings_mod.get_setting("trend_library_dir") or LIBRARY_ROOT, channel, "trends.json")
    try:
        with open(path) as f:
            return json.load(f)
    except OSError:
        raise HTTPException(404, f"No trend library for {channel} yet: its scout hasn't written {path}")

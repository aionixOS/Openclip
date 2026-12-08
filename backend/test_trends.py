"""
trends.py against a fake YouTube: niche matching, outliers, hashtags, the daily quota cap, and queue rules.
Run: .venv/bin/python test_trends.py
"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
os.environ["LIBRARY_DIR"] = tmp
os.environ["OPENCLIP_SECRETS_DIR"] = os.path.join(tmp, "secrets")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database  # noqa: E402
import library  # noqa: E402
import publisher  # noqa: E402
import settings as settings_mod  # noqa: E402
import trends  # noqa: E402

ago = lambda h: (datetime.now(timezone.utc) - timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ")


def vid(i, title, ch, views, hours, desc="", live=None, ended=False):
    return {"id": i, "snippet": {"title": title, "description": desc, "channelId": ch, "channelTitle": ch, "publishedAt": ago(hours),
                                 "liveBroadcastContent": live or "none", "tags": []},
            "statistics": {"viewCount": str(views)}, "contentDetails": {"duration": "PT45S"},
            **({"liveStreamingDetails": {"actualStartTime": ago(hours), "concurrentViewers": "5000" if live == "live" else None}} if live or ended else {})}


VIDEOS = {v["id"]: v for v in [
    vid("pop00000001", "GTA 6 heist gone wrong", "UCother", 900_000, 10),
    vid("pop00000002", "Minecraft build", "UCmc", 5_000_000, 10),
    vid("kai00000001", "BEATING GTA 6 FINALE", "UCkai", 2_000_000, 20, ended=True),
    vid("kai00000002", "Kai stream LIVE", "UCkai", 50_000, 1, live="live"),
    vid("sho00000001", "he did NOT see that coming #gta6 #shorts", "UCsmall", 400_000, 30, "#gta6 #kaicenat"),
    vid("sho00000002", "normal gta 6 short #gta6", "UCbig", 300_000, 30),
    vid("sho00000003", "tiny short #gta6", "UCsmall", 500, 30),
]}
CHANNELS = {"UCsmall": {"viewCount": "1000000", "videoCount": "100"}, "UCbig": {"viewCount": "900000000", "videoCount": "900"}}
spent = []


class Exec:
    def __init__(self, fn): self.fn = fn
    def execute(self): return self.fn()


class FakeYT:
    def videos(self): return self
    def search(self): return self.S()
    def channels(self): return self.C()

    def list(self, part, id=None, chart=None, regionCode=None, **kw):
        spent.append(("videos", chart, regionCode))
        if chart == "mostPopular":
            return Exec(lambda: {"items": [VIDEOS["pop00000001"], VIDEOS["pop00000002"], VIDEOS["kai00000001"]] if regionCode == "US" else [VIDEOS["kai00000001"]]})
        return Exec(lambda: {"items": [VIDEOS[i] for i in id.split(",") if i in VIDEOS]})

    class S:
        def list(self, **kw):
            spent.append(("search", kw.get("eventType"), kw.get("q")))
            if kw.get("eventType") == "live":
                return Exec(lambda: {"items": [{"id": {"videoId": "kai00000002"}}]})
            return Exec(lambda: {"items": [{"id": {"videoId": i}} for i in ("sho00000001", "sho00000002", "sho00000003")]})

    class C:
        def list(self, part, id=None, forHandle=None):
            if forHandle:
                return Exec(lambda: {"items": [{"id": "UCkai"}] if forHandle == "@kaicenat" else []})
            return Exec(lambda: {"items": [{"id": c, "statistics": CHANNELS[c]} for c in id.split(",") if c in CHANNELS]})


publisher.service_factory = lambda dest_id: FakeYT()


async def main():
    await database.init_db()
    await library.init_schema()
    kai = await library.api_create_channel(library.ChannelIn(name="Kai Cenat", youtube_url="https://www.youtube.com/@kaicenat", output_dir=tmp))
    okapi = await library.api_create_destination(library.DestinationIn(name="Okapi Gamer"))
    await library.api_set_routes(kai["id"], library.RoutesIn(destination_ids=[okapi["id"]]))

    # no keywords: nothing spent, a note says what to do
    r = await trends.run({**okapi, "trend_keywords": ""})
    assert not spent and "add niche keywords" in r["notes"][0]

    await trends.api_keywords(okapi["id"], trends.KeywordsIn(keywords=" GTA 6 ,  Kai Cenat ,, "))
    d = (await library._rows("SELECT * FROM destinations WHERE id = ?", (okapi["id"],)))[0]
    assert trends.keywords(d) == ["GTA 6", "Kai Cenat"]
    r = await trends.api_refresh(okapi["id"])
    assert not r["notes"], r["notes"]
    # taking off: niche-matching and tracked-creator videos only, fastest first, once each; tracked creator marked
    assert [x["id"] for x in r["taking_off"]] == ["kai00000001", "pop00000001"], r["taking_off"]  # 100k/h beats 90k/h
    assert r["taking_off"][0]["tracked_channel_id"] == kai["id"] and r["taking_off"][1]["tracked_channel_id"] is None
    assert r["live"][0]["id"] == "kai00000002" and r["live"][0]["viewers"] == 5000 and r["live"][0]["live_now"]
    # outliers: 400k on a 10k-average channel beats 300k on a 1M-average one; under 10k views is dropped
    assert [x["id"] for x in r["formats"]] == ["sho00000001", "sho00000002"] and r["formats"][0]["outlier"] == 40.0, r["formats"]
    tags = [h["tag"] for h in r["hashtags"]]
    assert tags[0] == "#gta6" and "#kaicenat" in tags and "#shorts" not in tags, tags
    assert sum(1 for s in spent if s[0] == "search") == 3  # one live search + one Shorts search per keyword
    assert trends.latest(okapi["id"])["fetched_at"] == r["fetched_at"]

    # the daily cap: a run that would pass it stops early and says so
    await settings_mod.set_setting("trends_units", '{"date": "%s", "used": %d}' % (datetime.now().date().isoformat(), trends.DAILY_UNITS - 50))
    r = await trends.api_refresh(okapi["id"])
    assert any("budget" in n for n in r["notes"]) and not r["formats"], r["notes"]
    await settings_mod.set_setting("trends_units", "{}")

    # queueing: a tracked creator's finished stream is queued once (as a stream); others and live ones are refused
    q = await trends.api_queue(trends.QueueIn(video_id="kai00000001"))
    assert q == {"queued": ["streamer"]}
    p = (await library._rows("SELECT * FROM projects WHERE video_id = 'kai00000001'"))[0]
    assert p["channel_id"] == kai["id"] and p["kind"] == "vod" and p["source_live_status"] == "was_live"
    assert await trends.api_queue(trends.QueueIn(video_id="kai00000001")) == {"queued": []}  # not twice
    for bad, code in (("pop00000001", 403), ("kai00000002", 409), ("nope", 400), ("zzzzzzzzzzz", 404)):
        try:
            await trends.api_queue(trends.QueueIn(video_id=bad))
            raise AssertionError(f"{bad} queued")
        except library.HTTPException as e:
            assert e.status_code == code, (bad, e.status_code, e.detail)

    # trend libraries, one folder per channel: listed and matched to upload channels, read as written, 404 until written
    root = os.path.join(tmp, "libraries")
    os.makedirs(os.path.join(root, "golden-geek"))
    os.makedirs(os.path.join(root, "okapi-gamer"))  # scout hasn't written yet
    os.makedirs(os.path.join(root, "Not_A_Slug"))
    with open(os.path.join(root, "golden-geek", "trends.json"), "w") as f:
        f.write('{"channel": "golden-geek", "labels": {"hooks": "Exquisite petals", "memes": "Funny petals"}, "updated": "2026-12-08",'
                ' "hooks": [{"creator": "a", "likes": "1K", "shares": null}], "memes": [{"creator": "b"}]}')
    await settings_mod.set_setting("trend_library_dir", root)
    assert await trends.api_libraries() == [
        {"channel": "golden-geek", "name": "Golden Geek", "destination_id": None, "ready": True},
        {"channel": "okapi-gamer", "name": "Okapi Gamer", "destination_id": okapi["id"], "ready": False}], await trends.api_libraries()
    t = await trends.api_library("golden-geek")
    assert [h["creator"] for h in t["hooks"]] == ["a"] and [m["creator"] for m in t["memes"]] == ["b"], t
    for bad, code in (("okapi-gamer", 404), ("nobody", 404), ("..", 400), ("Not_A_Slug", 400), ("golden-geek/../..", 400)):
        try:
            await trends.api_library(bad)
            raise AssertionError(f"{bad} served")
        except library.HTTPException as e:
            assert e.status_code == code, (bad, e.status_code, e.detail)
    await settings_mod.set_setting("trend_library_dir", os.path.join(tmp, "missing"))
    assert await trends.api_libraries() == []

    print("test_trends: all checks passed")


asyncio.run(main())

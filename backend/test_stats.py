"""
Post performance back to Creative Studio: YouTube and Instagram stats of published originals, keyed by contentId, and
GET /api/v1/stats with each original's hook and hook formula. Run: .venv/bin/python test_stats.py
"""
import asyncio
import json
import logging
import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
os.environ["LIBRARY_DIR"] = tmp
os.environ["OPENCLIP_SECRETS_DIR"] = os.path.join(tmp, "secrets")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database  # noqa: E402
import instagram  # noqa: E402
import library  # noqa: E402
import originals  # noqa: E402
import publisher  # noqa: E402

DENIED = instagram._classify(400, {"code": 10, "message": "Application does not have permission for this action (token TKN)"}, "TKN")
graph = {"fail": None, "calls": []}


def fake_graph(method, path, token, params):
    assert token == "TKN" and method == "GET" and path.endswith("/insights"), (method, path)
    graph["calls"].append((path, params["metric"]))
    if graph["fail"]:
        raise graph["fail"]
    return {"data": [{"name": "views", "period": "lifetime", "values": [{"value": 1500}]},
                     {"name": "likes", "values": [{"value": 90}]}, {"name": "comments", "values": [{"value": 7}]},
                     {"name": "shares", "total_value": {"value": 12}}, {"name": "saved", "values": [{"value": 30}]},
                     {"name": "ig_reels_avg_watch_time", "values": [{"value": 10820}]}, {"name": "reels_skip_rate", "values": [{"value": 40.4}]},
                     {"name": "reach", "values": [{"value": 999}]}]}  # not a video_stats column: ignored


class Q:
    def __init__(self, r): self.r = r
    def execute(self): return self.r


class FakeYT:
    def videos(self): return self
    def list(self, part, id): return Q({"items": [{"id": v, "statistics": {"viewCount": "420", "likeCount": "21", "commentCount": "3"}} for v in id.split(",")]})


instagram.graph_call = fake_graph
publisher.service_factory = lambda dest_id: FakeYT()

# --- fetch_insights maps Meta's names to video_stats columns, per media type
base = {"views": 1500, "likes": 90, "comments": 7, "shares": 12, "saves": 30, "avg_view_s": 10.82, "skip_rate": 40.4}
assert instagram.fetch_insights("TKN", "m1", "reel") == base  # length unknown: no avg_view_pct
assert instagram.fetch_insights("TKN", "m1", "reel", duration_s=11.666667) == {**base, "avg_view_pct": 92.74}  # ms / 1000 / length
assert graph["calls"][-1] == ("m1/insights", "views,likes,comments,shares,saved,ig_reels_avg_watch_time,reels_skip_rate")
instagram.fetch_insights("TKN", "s1", "story")
assert graph["calls"][-1] == ("s1/insights", "views,shares")  # likes/comments/saved don't exist for a story

# --- a missing permission fails soft, logged once, never with the token
logged = []
h = logging.Handler()
h.emit = lambda rec: logged.append(rec.getMessage())
instagram.logger.addHandler(h)
graph["fail"] = DENIED
assert instagram.fetch_insights("TKN", "m1") is None and instagram.fetch_insights("TKN", "m2") is None
assert len(logged) == 1 and "TKN" not in logged[0], logged
graph["fail"] = None


async def seed():
    await database.init_db()
    await library.init_schema()
    await originals.init_schema()
    for did, platform in (("yt1", "youtube"), ("ig1", "instagram")):
        await library._exec("INSERT INTO destinations (id, name, platform, created_at) VALUES (?,?,?,'x')", (did, did, platform))
    instagram._save_token("ig1", {"access_token": "TKN", "user_id": "1784", "graph": instagram.GRAPH, "refreshed_at": "2026-12-01T00:00:00"})
    for aid, cid, copy, src in (("a1", "sha256:" + "1" * 64, {"title": "Why cats sit in boxes", "hook": "Your cat is not weird.", "hookFormula": "myth-bust"},
                                 {"project": "cat-facts", "doc": "boxes"}),
                                ("a2", "sha256:" + "2" * 64, {"title": "No formula", "hook": "", "hookFormula": None}, None),
                                ("a3", "sha256:" + "3" * 64, {"title": "Not posted yet", "hook": "h"}, {})):
        await library._exec("""INSERT INTO original_assets (id, content_id, status, manifest, format, created_at, updated_at)
                               VALUES (?,?,'ready',?,'reel',?,?)""", (aid, cid, json.dumps({"copy": copy, "source": src}), aid, aid))
    for pid, aid, did, platform, status, vid, url in (
            ("p1", "a1", "yt1", "youtube", "published", "v1", "https://www.youtube.com/watch?v=v1"),
            ("p2", "a1", "ig1", "instagram", "published", "m1", "https://www.instagram.com/reel/m1/"),
            ("p3", "a2", "ig1", "instagram", "published", "m2", ""),
            ("p4", "a3", "yt1", "youtube", "awaiting_approval", "", "")):
        await library._exec("""INSERT INTO original_publications (id, asset_id, destination_id, platform, status, title, platform_video_id, url,
                               created_at, updated_at) VALUES (?,?,?,?,?,'t',?,?,'2026-12-01 10:00','2026-12-01 10:00')""",
                            (pid, aid, did, platform, status, vid, url))


async def flow():
    await seed()
    await publisher.refresh_stats()  # YouTube originals ride the clip refresh
    await instagram.refresh_stats()
    rows = {r["platform_video_id"]: r for r in await library._rows("SELECT * FROM video_stats")}
    assert rows["v1"]["content_id"] == "sha256:" + "1" * 64 and rows["v1"]["clip_id"] == "" and rows["v1"]["views"] == 420, rows["v1"]
    assert rows["m1"]["saves"] == 30 and rows["m1"]["content_id"] == "sha256:" + "1" * 64, rows["m1"]

    # a refresh that Meta refuses keeps the rows already saved
    graph["fail"] = DENIED
    await instagram.refresh_stats()
    assert (await library._rows("SELECT views, saves FROM video_stats WHERE platform_video_id = 'm1'"))[0] == {"views": 1500, "saves": 30}
    graph["fail"] = None

    stats = {s["contentId"]: s for s in await originals.api_v1_stats()}
    assert "sha256:" + "3" * 64 not in stats  # nothing published yet
    s = stats["sha256:" + "1" * 64]
    assert (s["format"], s["title"], s["hook"], s["hookFormula"], s["project"], s["doc"]) == (
        "reel", "Why cats sit in boxes", "Your cat is not weird.", "myth-bust", "cat-facts", "boxes"), s
    pubs = {p["platform"]: p for p in s["publications"]}
    assert pubs["youtube"]["views"] == 420 and pubs["youtube"]["url"].endswith("v=v1") and pubs["youtube"]["fetchedAt"]
    assert pubs["instagram"] == {**pubs["instagram"], "views": 1500, "likes": 90, "comments": 7, "shares": 12, "saves": 30, "avgViewPct": None, "skipRate": 40.4}  # no file length in the seed: no %
    assert set(pubs["instagram"]) == {"platform", "url", "views", "likes", "comments", "shares", "saves", "avgViewPct", "skipRate", "retention", "fetchedAt"}
    assert pubs["instagram"]["retention"] is None  # Meta has no curve to give
    s2 = stats["sha256:" + "2" * 64]  # no hook, no formula, no source: nulls
    assert (s2["hook"], s2["hookFormula"], s2["project"], s2["doc"], s2["publications"][0]["url"]) == (None, None, None, None, None), s2


asyncio.run(flow())
print("test_stats: all checks passed")

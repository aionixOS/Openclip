"""Candidate pool, stats and measured learnings. Run: .venv/bin/python test_learning.py"""
import asyncio
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database  # noqa: E402
import learning  # noqa: E402
import library  # noqa: E402
import strategies  # noqa: E402

# --- the pool: every pick is scored; only the best max_clips over the threshold are flagged to render
picks = [{"start": i * 60, "end": i * 60 + 20, "scores": {k: s for k in strategies.CHILLED.score_weights}} for i, s in enumerate([9, 5, 8, 7.5, 6, 9.5, 8.5, 7.2])]
kept = strategies.select(strategies.CHILLED, picks)
assert len(kept) == 6 and [p["moment_score"] for p in kept] == [9.5, 9, 8.5, 8, 7.5, 7.2]
assert sum(p["selected"] for p in picks) == 6 and not any(p["selected"] for p in picks if p["moment_score"] < 7)
few = [{"start": 0, "end": 20, "scores": {k: 6 for k in strategies.CHILLED.score_weights}}]
assert strategies.select(strategies.CHILLED, few) == [] and few[0]["selected"] is False  # never lower the bar to fill a quota


# --- stats from a fake YouTube: Data API counts, Analytics retention merged in
class Q:
    def __init__(self, r): self.r = r
    def execute(self): return self.r


class FakeYT:
    def videos(self): return self
    def list(self, part, id): return Q({"items": [{"id": v, "statistics": {"viewCount": "120", "likeCount": "9", "commentCount": "2"}} for v in id.split(",")]})


class FakeAnalytics:
    def reports(self): return self
    def query(self, **kw):
        assert kw["filters"].startswith("video==")
        if kw["dimensions"] == "elapsedVideoTimeRatio":  # the curve: one video per query
            assert "," not in kw["filters"] and kw["metrics"] == "audienceWatchRatio,relativeRetentionPerformance"
            return Q({"rows": [[0.01, 1.0, 0.6], [1, 0.45, 0.52]]})
        assert "averageViewPercentage" in kw["metrics"]
        return Q({"rows": [[v, 3, 71.5, 14.2, 1] for v in kw["filters"][7:].split(",")]})


pubs = [{"platform_video_id": "v1", "destination_id": "d", "clip_id": "c1", "published": "2026-11-10"}]
rows = learning.fetch_stats(FakeYT(), FakeAnalytics(), pubs)
assert rows[0]["views"] == 120 and rows[0]["avg_view_pct"] == 71.5 and rows[0]["subs_gained"] == 1, rows
assert json.loads(rows[0]["retention"]) == [[0.01, 1.0, 0.6], [1.0, 0.45, 0.52]], rows
assert "avg_view_pct" not in learning.fetch_stats(FakeYT(), None, pubs)[0]  # no analytics scope: counts only


async def flow():
    await database.init_db()
    await library.init_schema()
    await library._exec("INSERT INTO projects (id, youtube_url, status, created_at) VALUES ('p1', 'u', 'done', 'x')")
    await library._exec("INSERT INTO destinations (id, name, created_at) VALUES ('d', 'Chilled Clips', 'x')")
    await learning.record_candidates("p1", "chilled", picks)
    await learning.record_candidates("p1", "chilled", picks)  # a resumed job replaces, doesn't duplicate
    n = (await library._rows("SELECT COUNT(*) AS n, SUM(selected) AS s FROM candidates"))[0]
    assert n["n"] == 8 and n["s"] == 6, n
    old = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d %H:%M")
    for i in range(9):  # 9 mature uploads: aura does better than atmospheric
        kind, pct = ("aura", 70 + i) if i % 2 else ("atmospheric", 40 + i)
        await library._exec("""INSERT INTO clips (id, project_id, file_path, start_time, end_time, duration, title, strategy, moment_type, moment_score, edit_notes, created_at)
                               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", (f"c{i}", "p1", "x.mp4", 0, 18, 18, f"t{i}", "chilled", kind, 8, json.dumps({"effects": []}), old))
        await library._exec("INSERT INTO publications (id, clip_id, destination_id, status, platform_video_id, scheduled_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                            (f"pb{i}", f"c{i}", "d", "published", f"v{i}", old, old))
        await learning.save_stats([{"platform_video_id": f"v{i}", "destination_id": "d", "clip_id": f"c{i}", "views": 100, "likes": 1, "comments": 0, "avg_view_pct": pct}])
    text = await learning.learnings("chilled")
    assert text.index("aura") < text.index("atmospheric") and "% watched" in text and "over 4 uploads" in text, text
    await library._exec("DELETE FROM video_stats WHERE platform_video_id IN ('v0', 'v1')")
    assert await learning.learnings("chilled") == ""  # 7 uploads: not enough to call it a pattern

asyncio.run(flow())
print("test_learning: all checks passed")

"""
learning.py — every upload is an experiment: what was picked (candidates), how it was made (clips.edit_notes),
and how it did (video_stats). Learnings come from patterns over several uploads, never from one video.

  record_candidates()  the scored pool of a job, rendered or not
  fetch_stats()        latest counts (Data API) and retention/shares/subs (Analytics API, when granted)
  learnings()          short, measured lines for the pick prompt; empty until there's enough data
Run `python learning.py chilled` for the experiment table.
"""
import asyncio
import json
import logging
import sys
import uuid
from datetime import date, datetime, timedelta
from typing import Optional

import library  # type: ignore

logger = logging.getLogger(__name__)
ANALYTICS_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
MIN_VIDEOS, MIN_PER_GROUP, MIN_AGE_DAYS = 8, 3, 2  # below these, a "pattern" is noise


async def record_candidates(project_id: str, strategy: str, pool: list[dict]) -> None:
    await library._exec("DELETE FROM candidates WHERE project_id = ? AND strategy = ?", (project_id, strategy))  # resumed job
    for p in pool:
        await library._exec(
            """INSERT INTO candidates (id, project_id, strategy, start_time, end_time, moment_score, moment_type, scores, title, hook,
               reason, selected, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (str(uuid.uuid4()), project_id, strategy, p["start"], p["end"], p.get("moment_score"), p.get("moment_type"),
             json.dumps(p.get("scores") or {}), p.get("title"), p.get("hook"), p.get("reason"), int(bool(p.get("selected"))), library.now()))


def fetch_stats(yt, analytics, pubs: list[dict]) -> list[dict]:
    """pubs: rows with platform_video_id, destination_id, clip_id, published (YYYY-MM-DD). analytics may be None."""
    out = {}
    ids = [p["platform_video_id"] for p in pubs]
    for i in range(0, len(ids), 50):
        for v in yt.videos().list(part="statistics", id=",".join(ids[i:i + 50])).execute().get("items", []):
            s = v.get("statistics", {})
            out[v["id"]] = {"views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)), "comments": int(s.get("commentCount", 0))}
    if analytics and pubs:
        start = min(p["published"] for p in pubs)
        for i in range(0, len(ids), 200):
            r = analytics.reports().query(ids="channel==MINE", startDate=start, endDate=date.today().isoformat(), dimensions="video",
                                          metrics="shares,averageViewPercentage,averageViewDuration,subscribersGained",
                                          filters="video==" + ",".join(ids[i:i + 200])).execute()
            for vid, shares, pct, secs, subs in r.get("rows", []):
                out.setdefault(vid, {}).update({"shares": int(shares), "avg_view_pct": float(pct), "avg_view_s": float(secs), "subs_gained": int(subs)})
        # the retention curve: Analytics serves it for one video per query, 100 points of [time ratio, watch ratio, vs similar videos]
        # ponytail: one request per video on every refresh; skip videos older than ~30 days if quota ever bites
        # lifetime range: from the publish date it can come back empty (Analytics days are Pacific time; private uploads count earlier)
        for vid in ids:
            r = analytics.reports().query(ids="channel==MINE", startDate="2020-01-01", endDate=date.today().isoformat(),
                                          dimensions="elapsedVideoTimeRatio", metrics="audienceWatchRatio,relativeRetentionPerformance",
                                          filters="video==" + vid).execute()
            if r.get("rows"):
                out.setdefault(vid, {})["retention"] = json.dumps([[float(t), round(float(w), 4), round(float(p), 4)] for t, w, p in r["rows"]])
    by_id = {p["platform_video_id"]: p for p in pubs}
    return [{**by_id[vid], **st} for vid, st in out.items() if vid in by_id]


async def save_stats(rows: list[dict]) -> None:
    for r in rows:
        await library._exec(
            """INSERT INTO video_stats (platform_video_id, destination_id, clip_id, fetched_at, views, likes, comments, shares, avg_view_pct,
               avg_view_s, subs_gained, content_id, saves, retention, skip_rate) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(platform_video_id) DO UPDATE SET fetched_at=excluded.fetched_at, views=COALESCE(excluded.views, views),
               likes=COALESCE(excluded.likes, likes), comments=COALESCE(excluded.comments, comments), shares=COALESCE(excluded.shares, shares),
               avg_view_pct=COALESCE(excluded.avg_view_pct, avg_view_pct), avg_view_s=COALESCE(excluded.avg_view_s, avg_view_s),
               subs_gained=COALESCE(excluded.subs_gained, subs_gained), content_id=COALESCE(excluded.content_id, content_id),
               saves=COALESCE(excluded.saves, saves), retention=COALESCE(excluded.retention, retention),
               skip_rate=COALESCE(excluded.skip_rate, skip_rate)""",
            (r["platform_video_id"], r["destination_id"], r.get("clip_id") or "", library.now(), r.get("views"), r.get("likes"), r.get("comments"),
             r.get("shares"), r.get("avg_view_pct"), r.get("avg_view_s"), r.get("subs_gained"), r.get("content_id"), r.get("saves"),
             r.get("retention"), r.get("skip_rate")))


async def experiments(strategy: str) -> list[dict]:
    """One row per published clip: the selection, the edit, the result."""
    rows = await library._rows(
        """SELECT c.id, c.title, c.hook, c.moment_score, c.moment_type, c.edit_notes, c.end_time - c.start_time AS duration,
                  s.views, s.likes, s.comments, s.shares, s.avg_view_pct, s.subs_gained, p.scheduled_at
           FROM clips c JOIN publications p ON p.clip_id = c.id AND p.status = 'published'
           JOIN video_stats s ON s.platform_video_id = p.platform_video_id WHERE c.strategy = ? ORDER BY p.scheduled_at""", (strategy,))
    for r in rows:
        notes = json.loads(r.pop("edit_notes") or "{}")
        fx = [e.get("type") for e in notes.get("effects") or []]
        r["edit"] = "+".join(sorted(set(fx))) or "clean"
        r["length"] = "under 20s" if r["duration"] < 20 else "20-35s" if r["duration"] <= 35 else "over 35s"
    return rows


def _summary(rows: list[dict], key: str, metric: str) -> list[str]:
    groups: dict = {}
    for r in rows:
        if r.get(metric) is not None:
            groups.setdefault(r[key], []).append(r[metric])
    ranked = sorted(((sum(v) / len(v), k, len(v)) for k, v in groups.items() if len(v) >= MIN_PER_GROUP), reverse=True)
    unit = "% watched" if metric == "avg_view_pct" else " views"
    return [f"{k}: {avg:.0f}{unit} on average over {n} uploads" for avg, k, n in ranked]


async def learnings(strategy: str) -> str:
    """Measured patterns for the pick prompt, or '' until there are enough mature uploads to mean anything."""
    cutoff = (datetime.now() - timedelta(days=MIN_AGE_DAYS)).strftime("%Y-%m-%d %H:%M")
    rows = [r for r in await experiments(strategy) if (r["scheduled_at"] or "") <= cutoff]
    if len(rows) < MIN_VIDEOS:
        return ""
    metric = "avg_view_pct" if sum(r["avg_view_pct"] is not None for r in rows) >= MIN_VIDEOS else "views"
    lines = []
    for key, label in (("moment_type", "By moment type"), ("edit", "By editing"), ("length", "By length")):
        if s := _summary(rows, key, metric):
            lines.append(f"{label}: " + "; ".join(s[:4]))
    return "\n".join(lines)


if __name__ == "__main__":
    import database  # type: ignore

    async def main():
        await database.init_db()
        await library.init_schema()
        for r in await experiments(sys.argv[1] if len(sys.argv) > 1 else "chilled"):
            print(f"{r['scheduled_at']} | score {r['moment_score']} {r['moment_type']} | {r['length']} | {r['edit']} | "
                  f"views {r['views']} watched {r['avg_view_pct']}% shares {r['shares']} subs {r['subs_gained']} | {r['title']}")
        print("\nlearnings:\n" + (await learnings(sys.argv[1] if len(sys.argv) > 1 else "chilled") or "(not enough mature uploads yet)"))
    asyncio.run(main())

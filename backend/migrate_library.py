"""
One-off: bring pre-library data into the clip library.
  - channels from ../channels/*.json
  - projects get channel_id (all pre-library jobs were Kai Cenat's GTA batch) and video_id
  - clips get moved into <channel>/<date>/, plus thumbnail and complete metadata
  - hand-made clips (IShowSpeed live, the curated Kai GTA 6 clip) are registered with their metadata
Run with DB_PATH/TMP_DIR pointing at the DB to migrate. Safe to re-run.
"""
import asyncio
import glob
import json
import os
import shutil
import subprocess
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import database  # noqa: E402
import ffbin  # noqa: E402
import library  # noqa: E402

ROOT = library.ROOT
TMP_DIR = os.getenv("TMP_DIR", os.path.join(ROOT, "tmp"))


def thumb(video: str) -> str:
    t = video[:-4] + ".jpg"
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-ss", "3", "-i", video, "-frames:v", "1", "-vf", "scale=360:-1", t], capture_output=True)
    return t


async def main():
    await database.init_db()
    await library.init_schema()

    slugs = {}
    for f in sorted(glob.glob(os.path.join(ROOT, "channels", "*.json"))):
        p = json.load(open(f))
        slug = library.slugify(p["name"])
        rows = await library._rows("SELECT id FROM channels WHERE slug = ?", (slug,))
        if not rows:
            await library.api_create_channel(library.ChannelIn(
                name=p["name"], youtube_url=p["url"], title_filter=p.get("title_filter", ""), record_live=True,
                caption_style=p["settings"].get("caption_style", "viral_word")))
            rows = await library._rows("SELECT id FROM channels WHERE slug = ?", (slug,))
        slugs[slug] = rows[0]["id"]
    kai = slugs["kai-cenat"]

    # Both channels are GTA 6 clip sources: give them the GTA copy guide unless one is already set.
    style = open(os.path.join(ROOT, "channels", "gta6-copy-style.md")).read()
    for cid in slugs.values():
        await library._exec("UPDATE channels SET copy_style = ? WHERE id = ? AND COALESCE(copy_style, '') = ''", (style, cid))

    for p in await library._rows("SELECT id, youtube_url, created_at FROM projects WHERE channel_id IS NULL"):
        # kind: the new column defaulted pre-library rows to 'manual'; they were all batch VOD jobs
        await library._exec("UPDATE projects SET channel_id = ?, video_id = ?, kind = 'vod', queued_at = COALESCE(queued_at, created_at) WHERE id = ?",
                            (kai, library.video_id_from_url(p["youtube_url"]), p["id"]))

    ch_dirs = {c["id"]: c["output_dir"] for c in await library.list_channels()}
    names = {c["id"]: c["name"] for c in await library.list_channels()}
    for c in await library._rows("SELECT c.*, p.channel_id AS pch FROM clips c JOIN projects p ON p.id = c.project_id WHERE c.abs_path IS NULL"):
        src = os.path.join(TMP_DIR, c["file_path"].removeprefix("/files/"))
        if not os.path.exists(src):
            print("missing file, skipped:", src)
            continue
        meta = library.complete_metadata({**c, "hashtags": json.loads(c["hashtags"] or "[]"), "tags": json.loads(c["tags"] or "[]")}, names[c["pch"]])
        day = os.path.join(ch_dirs[c["pch"]], c["created_at"][:10])
        os.makedirs(day, exist_ok=True)
        dst = library.unique_path(day, meta["title"], c["id"])
        shutil.move(src, dst)
        await library._exec(
            """UPDATE clips SET channel_id = ?, abs_path = ?, thumbnail_path = ?, file_path = ?, description = ?, hashtags = ?, tags = ?,
               review_status = COALESCE(review_status, 'generated'), updated_at = ? WHERE id = ?""",
            (c["pch"], dst, thumb(dst), f"/api/library/clips/{c['id']}/video", meta["description"],
             json.dumps(meta["hashtags"]), json.dumps(meta["keywords"]), library.now(), c["id"]))
        print("moved", os.path.relpath(dst, ROOT))

    # Hand-made clips
    curated = [
        {
            "file": os.path.join(TMP_DIR, "ready/kai-cenat/clip_gta6_gym_3935.8.mp4"),
            "channel": kai, "project_url": "https://www.youtube.com/watch?v=7mjhCbFi9Wk", "kind": "vod", "start": 3935.8, "end": 4015.8,
            "replace_start": 3935.8,
            "meta": {"title": "Kai Cenat Can't Believe He's Finally Playing GTA 6 😳",
                     "description": "Kai Cenat finally gets his hands on GTA 6 and can't believe he's actually walking around Jason's place. "
                                    "He checks out the house, finds the shed, and tells chat he's taking his time with every detail of the game.\n\n"
                                    "From Kai Cenat's first GTA 6 stream: https://www.youtube.com/watch?v=7mjhCbFi9Wk",
                     "hashtags": ["#KaiCenat", "#GTA6", "#GTAVI", "#GrandTheftAuto", "#Gaming", "#Streamer", "#Shorts"],
                     "keywords": ["Kai Cenat", "GTA 6", "Kai Cenat GTA 6", "GTA 6 gameplay", "GTA 6 first look", "Jason GTA 6",
                                  "Grand Theft Auto VI", "Kai Cenat reaction", "Kai Cenat stream", "GTA 6 clips"]},
        },
        {
            "file": os.path.join(TMP_DIR, "live-hwSg39yIBGU/clips/clip_speed_facecam_209.0.mp4"),
            "channel": slugs["ishowspeed"], "project_url": "https://www.youtube.com/watch?v=hwSg39yIBGU", "kind": "live", "start": 209.0, "end": 269.0,
            "replace_start": None,
            "meta": {"title": "IShowSpeed Panics When the Dogs Show Up in GTA 6 😭",
                     "description": "IShowSpeed is sneaking around a mansion in GTA 6 when the guard dogs show up, and his reaction says it all. "
                                    "Clipped from his live GTA 6 stream.",
                     "hashtags": ["#IShowSpeed", "#GTA6", "#GTAVI", "#GrandTheftAuto", "#Gaming", "#Streamer", "#Shorts"],
                     "keywords": ["IShowSpeed", "Speed GTA 6", "GTA 6", "GTA 6 gameplay", "IShowSpeed reaction", "IShowSpeed live",
                                  "Grand Theft Auto VI", "GTA 6 clips"]},
        },
    ]
    for k in curated:
        if not os.path.exists(k["file"]):
            continue
        vid = library.video_id_from_url(k["project_url"])
        proj = await library._rows("SELECT id FROM projects WHERE video_id = ? AND COALESCE(kind,'vod') = ?", (vid, k["kind"]))
        if proj:
            pid = proj[0]["id"]
        else:
            pid = str(uuid.uuid4())
            await library._exec("INSERT INTO projects (id, youtube_url, title, status, created_at, channel_id, video_id, kind, queued_at, finished_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (pid, k["project_url"], k["meta"]["title"], "done", library.now(), k["channel"], vid, k["kind"], library.now(), library.now()))
        if k["replace_start"] is not None:  # the old-crop clip of the same moment is superseded
            for old in await library._rows("SELECT id, abs_path FROM clips WHERE project_id = ? AND ROUND(start_time,1) = ? AND COALESCE(reason,'') != 'Hand-picked'",
                                           (pid, k["replace_start"])):
                await library._exec("DELETE FROM publications WHERE clip_id = ?", (old["id"],))
                await library._exec("DELETE FROM clips WHERE id = ?", (old["id"],))
                if old["abs_path"] and os.path.exists(old["abs_path"]):
                    os.remove(old["abs_path"])
                    if os.path.exists(old["abs_path"][:-4] + ".jpg"):
                        os.remove(old["abs_path"][:-4] + ".jpg")
        if await library._rows("SELECT 1 FROM clips WHERE project_id = ? AND ROUND(start_time,1) = ?", (pid, round(k["start"], 1))):
            continue
        cid = str(uuid.uuid4())
        day = os.path.join(ch_dirs[k["channel"]], library.now()[:10])
        os.makedirs(day, exist_ok=True)
        dst = library.unique_path(day, k["meta"]["title"], cid)
        shutil.copy2(k["file"], dst)
        await library.register_clip(clip_id=cid, project_id=pid, channel_id=k["channel"], abs_path=dst, thumbnail_path=thumb(dst),
                                    start=k["start"], end=k["end"], meta=k["meta"], reason="Hand-picked", viral_score=9, face_count=1,
                                    layout_mode="facecam_stacked", caption_style="viral_word")
        print("registered", os.path.relpath(dst, ROOT))

    if "--copy" in sys.argv:
        await rewrite_copy(limit=int(sys.argv[sys.argv.index("--copy") + 1]) if len(sys.argv) > sys.argv.index("--copy") + 1 else 10_000)

    for c in await library.list_channels():
        print(c["name"], c["counts"])


async def rewrite_copy(limit: int) -> None:
    """
    Pre-copy-style clips: write copy in the channel's style and burn the hook onto the existing file.
    The clip's own words come from Whisper on the clip file (old jobs cached no transcript); the
    pre-hook file is kept under <library>/.originals/. Old-crop clips (pre-facecam batch, whose log
    lines lack "facecam") are skipped: they may be re-rendered, which would make a hook wasted work.
    """
    import copywriter  # noqa: E402
    import whisper  # noqa: E402
    log = os.path.join(TMP_DIR, "kai-gta-batch.log")
    old_crop = {ln.split()[2] for ln in open(log)} if os.path.exists(log) else set()
    old_crop -= {ln.split()[2] for ln in open(log) if "facecam" in ln} if os.path.exists(log) else set()
    rows = await library._rows(
        """SELECT c.id, c.project_id, c.title, c.reason, c.start_time, c.end_time, c.abs_path, ch.name, ch.copy_style,
                  p.title AS source_title
           FROM clips c JOIN channels ch ON ch.id = c.channel_id JOIN projects p ON p.id = c.project_id
           WHERE c.hook IS NULL AND COALESCE(ch.copy_style, '') != '' AND COALESCE(c.reason, '') != 'Hand-picked'
           ORDER BY c.project_id, c.start_time LIMIT ?""", (limit,))
    rows = [r for r in rows if r["project_id"] not in old_crop and r["abs_path"] and os.path.exists(r["abs_path"])]
    print(f"rewriting copy for {len(rows)} clips (skipped old-crop projects: {len(old_crop)})")
    model = whisper.load_model("small") if rows else None
    originals = os.path.join(library.DEFAULT_LIBRARY_DIR, ".originals")
    os.makedirs(originals, exist_ok=True)
    used: dict[str, list[str]] = {}
    for r in rows:
        words = model.transcribe(r["abs_path"])["text"].strip()  # type: ignore[union-attr]
        if r["project_id"] not in used:  # titles already written for this video count as used
            used[r["project_id"]] = [t["title"] for t in await library._rows(
                "SELECT title FROM clips WHERE project_id = ? AND hook IS NOT NULL", (r["project_id"],))]
        titles = used[r["project_id"]]
        c = await copywriter.write_copy(copy_style=r["copy_style"], streamer=r["name"], source_title=r["source_title"] or "",
                                        excerpt=words[:1800], reason=r["reason"] or "", used_titles=titles, used_angles=[],
                                        fallback_title=r["title"] or "")
        if not c:
            print("no copy for", r["id"])
            continue
        keep = os.path.join(originals, os.path.basename(r["abs_path"]))
        if not os.path.exists(keep):
            shutil.copy2(r["abs_path"], keep)
        copywriter.burn_hook(r["abs_path"], c["hook"])
        await library._exec("UPDATE clips SET title=?, hook=?, description=?, hashtags=?, tags=?, updated_at=? WHERE id=?",
                            (c["title"], c["hook"], c["description"], json.dumps(c["hashtags"]), json.dumps(c["keywords"]), library.now(), r["id"]))
        titles.append(c["title"])
        print(f"copy: {r['title']!r} -> {c['title']!r} | hook {c['hook']!r}")


asyncio.run(main())

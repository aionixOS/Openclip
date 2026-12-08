"""Self-check for "Needs edit": held out of scheduling, fixes recorded, the edit pass burns hook + logo, approvable again.
Run: .venv/bin/python test_needs_edit.py"""
import asyncio
import os
import subprocess
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
os.environ["LIBRARY_DIR"] = tmp  # .originals/ lands here, not in the real library
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database  # noqa: E402
import ffbin  # noqa: E402
import library  # noqa: E402
import publisher  # noqa: E402
import repair  # noqa: E402

assert library.clip_status("needs_edit", ["uploaded"]) == "needs_edit"  # a held petal shows under its chip, not In bloom

library.BRAND_DIR = tmp
clip_path, logo = os.path.join(tmp, "petal.mp4"), os.path.join(tmp, "logo-src.png")
ff = [ffbin.ffmpeg(), "-v", "error", "-y"]
subprocess.run(ff + ["-f", "lavfi", "-i", "color=c=gray:s=1080x1920:d=2", "-f", "lavfi", "-i", "sine=d=2",
                     "-shortest", "-pix_fmt", "yuv420p", clip_path], check=True)
subprocess.run(ff + ["-f", "lavfi", "-i", "color=c=red:s=200x200", "-frames:v", "1", logo], check=True)
before = os.path.getsize(clip_path)


async def flow():
    await database.init_db()
    await library.init_schema()
    await library._exec("INSERT INTO projects (id, youtube_url, status) VALUES ('p1', 'https://www.youtube.com/watch?v=7mjhCbFi9Wk', 'done')")
    dest = await library.api_create_destination(library.DestinationIn(name="Chilled Clips", strategy="chilled"))

    # the upload channel's logo: pulled from the connected channel's own picture, or uploaded; always stored as a PNG
    class YT:  # channels().list(part="snippet", mine=True).execute()
        def channels(self): return self
        def list(self, **_): return self
        def execute(self): return {"items": [{"snippet": {"thumbnails": {"high": {"url": "https://yt3.example/avatar.jpg"}}}}]}
    publisher.service_factory = lambda _: YT()
    import httpx  # noqa: E402
    got = []
    httpx.get = lambda url, **_: got.append(url) or httpx.Response(200, content=open(logo, "rb").read(), request=httpx.Request("GET", url))
    await library.api_fetch_logo(dest["id"])
    assert got == ["https://yt3.example/avatar.jpg"] and os.path.exists(library.logo_path(dest["id"]))
    publisher.service_factory = None
    try:
        library.save_logo(dest["id"], b"not an image")
        raise AssertionError("a non-image was saved as a logo")
    except ValueError:
        pass
    ch = await library.api_create_channel(library.ChannelIn(name="CC: cinematic gameplay", youtube_url="https://www.youtube.com/@cc", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_evidence = 'test fixture' WHERE id = ?", (ch["id"],))
    await library.api_set_routes(ch["id"], library.RoutesIn(destination_ids=[dest["id"]]))
    await library.register_clip(clip_id="abcdef12-c1", project_id="p1", channel_id=ch["id"], abs_path=clip_path, thumbnail_path=None, start=0, end=20,
                                meta={"title": "Silent Command", "description": "d", "hashtags": ["#a"], "keywords": ["a"], "hook": "calm confidence in chaos"},
                                reason="", viral_score=8, face_count=0, layout_mode="blur_fit", caption_style="moment", strategy="chilled")
    # the short id the Library shows resolves, from the search box and from needs_edit.py
    assert await library.find_clip_id("#abcdef12") == "abcdef12-c1"
    assert [x["id"] for x in await library.api_list_clips(q="#abcdef12")] == ["abcdef12-c1"]
    for bad in ("#abc", "#zzzzzz"):
        try:
            await library.find_clip_id(bad)
            raise AssertionError(f"{bad} resolved")
        except library.HTTPException:
            pass
    await library._exec("UPDATE clips SET moment_score = 9 WHERE id = 'abcdef12-c1'")  # as if Chilled Clips picked it
    c = await library.api_patch_clip("abcdef12-c1", library.ClipPatch(review_status="ready"))
    assert c["publications"][0]["status"] == "scheduled" and [p["clip_id"] for p in await publisher._due()] == ["abcdef12-c1"]

    # marking: out of scheduling, fixes recorded, the pass started
    try:
        await library.api_needs_edit("abcdef12-c1", library.NeedsEdit(fixes=[], note=" "))
        raise AssertionError("needs-edit with nothing to fix accepted")
    except library.HTTPException as e:
        assert e.status_code == 400
    c = await library.api_needs_edit("abcdef12-c1", library.NeedsEdit(fixes=["branding", "hook", "originality"], note="make it the channel's own"))
    assert c["review_status"] == c["status"] == "needs_edit"
    assert c["publications"][0]["status"] == "not_uploaded" and c["publications"][0]["scheduled_at"] is None, c["publications"]
    assert await publisher._due() == []  # never uploads while marked
    assert c["review_verdict"]["verdict"] == "revise" and c["review_verdict"]["reasons"] == ["branding", "hook", "originality", "make it the channel's own"]
    assert c["edit_notes"]["edit_pass"]["running"] is True

    # the pass: hook and logo burned in one encode, the old file kept, the reviewed version now stale
    try:
        await library.api_needs_edit("abcdef12-c1", library.NeedsEdit(fixes=["hook"]))
        raise AssertionError("a second pass started while one was running")
    except library.HTTPException as e:
        assert e.status_code == 409
    await asyncio.gather(*repair._running.values())
    c = await library.get_library_clip("abcdef12-c1")
    ep = c["edit_notes"]["edit_pass"]
    assert ep.get("hook") is True and ep.get("logo") == "Chilled Clips" and not ep.get("error") and ep["skipped"] == [], ep
    assert c["edit_notes"]["hook_burned"] is True and c["edit_notes"]["logo_burned"] == "Chilled Clips"
    assert os.path.getsize(os.path.join(tmp, ".originals", "petal.mp4")) == before and os.path.getsize(clip_path) != before
    assert c["review_verdict"]["current"] is False and c["review_status"] == "needs_edit"  # the pass never approves

    # run again: both already on screen, so nothing is burned twice, and it says why
    size = os.path.getsize(clip_path)
    c = await repair.edit_pass("abcdef12-c1", ["branding", "hook"])
    assert c["edit_notes"]["edit_pass"]["skipped"] == ["branding: logo already on screen", "hook: already on screen"]
    assert os.path.getsize(clip_path) == size
    # no logo for the upload channel: skipped with the path to put one at
    await library._exec("UPDATE clips SET edit_notes = '{}' WHERE id = 'abcdef12-c1'")
    os.remove(library.logo_path(dest["id"]))
    c = await repair.edit_pass("abcdef12-c1", ["branding"])
    assert c["edit_notes"]["edit_pass"]["skipped"] == ["branding: Chilled Clips has no logo yet: add one on the Channels page"]

    # a person approves it again after the edit
    c = await library.api_patch_clip("abcdef12-c1", library.ClipPatch(review_status="ready"))
    assert c["status"] == "scheduled" and [p["clip_id"] for p in await publisher._due()] == ["abcdef12-c1"]


asyncio.run(flow())
print("needs-edit: ok")

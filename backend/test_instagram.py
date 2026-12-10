"""
Instagram posting against a fake Graph API: approval -> slot -> post at slot time, campaign disclosure, the rights gate's
platform check, never posting twice, and the one-file server that is the only thing ever made public.
Run: .venv/bin/python test_instagram.py
"""
import asyncio
import json
import os
import pydantic
import subprocess
import sys
import tempfile
from contextlib import contextmanager

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
os.environ["LIBRARY_DIR"] = tmp
os.environ["OPENCLIP_SECRETS_DIR"] = os.path.join(tmp, "secrets")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import httpx  # noqa: E402

import database  # noqa: E402
import ffbin  # noqa: E402
import instagram  # noqa: E402
import library  # noqa: E402
import publisher  # noqa: E402

calls, served, alerts = [], [], []
fail_publish = {"with": None}


def fake_graph(method, path, token, params):
    calls.append((method, path, params))
    if token.startswith("EAA"):  # a Unified login token: graph.instagram.com refuses it, graph.facebook.com reads account 1785
        if path == "me":
            raise instagram._classify(400, {"code": 190, "message": "Invalid OAuth access token"})
        if path == "1785":
            return {"id": "1785", "username": "goldengeekofficial"}
        if path == "1785/content_publishing_limit":
            return {"data": [{"quota_usage": 0}]}
        if path == "1786":
            return {}  # Meta can answer 200 with nothing in it
    if token.startswith("THR"):  # a Threads user token (graph.threads.net)
        if path == "me":
            return {"id": "2001", "username": "goldengeeks.th"}
        if path == "2001/threads_publishing_limit":
            return {"data": [{"quota_usage": 0}]}
        if path == "2001/threads":
            assert params["video_url"] in served and params["media_type"] == "VIDEO" and len(params["text"]) <= 500, params
            return {"id": f"t{len(calls)}"}
        if path == "2001/threads_publish":
            if fail_publish["with"]:
                raise fail_publish["with"]
            return {"id": "th" + params["creation_id"]}
        if params.get("fields") == "status,error_message":
            return {"status": "FINISHED"}
        if params.get("fields") == "permalink":
            return {"permalink": f"https://www.threads.net/@goldengeeks.th/post/{path}"}
        raise AssertionError((method, path, params))
    assert token == "TKN"
    if path == "me":
        return {"user_id": "1784", "username": "goldengeeks"}
    if path.endswith("/media"):
        assert params["video_url"] in served and params["media_type"] == "REELS"
        return {"id": f"c{len(calls)}"}
    if path.endswith("/media_publish"):
        if fail_publish["with"]:
            raise fail_publish["with"]
        return {"id": "m" + params["creation_id"]}
    if params.get("fields") == "status_code,status":
        return {"status_code": "FINISHED"}
    if params.get("fields") == "permalink":
        return {"permalink": f"https://www.instagram.com/reel/{path}/"}
    raise AssertionError((method, path, params))


@contextmanager
def fake_serve(path):
    assert os.path.exists(path)
    served.append(f"https://x.trycloudflare.com/{os.path.basename(path)}")
    yield served[-1]


instagram.graph_call = fake_graph
instagram.serve_override = fake_serve
publisher.notify = lambda title, text: alerts.append((title, text))
publisher.service_factory = None  # no YouTube in this test


async def make_clip(cid, channel_id, project="p1"):
    path = os.path.join(tmp, f"{cid}.mp4")
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=360x640:d=5:r=30", "-f", "lavfi", "-i", "anullsrc=r=48000",
                    "-shortest", "-c:v", "libx264", "-c:a", "aac", path], check=True)
    meta = {"title": "Kai Cenat loses it in GTA 6", "hook": "he did not see that", "description": "Kai Cenat panics.",
            "hashtags": ["#KaiCenat", "#GTA6", "#Shorts"], "keywords": ["Kai Cenat", "GTA 6"]}
    await library.register_clip(clip_id=cid, project_id=project, channel_id=channel_id, abs_path=path, thumbnail_path=None, start=0, end=30,
                                meta=meta, reason="", viral_score=8, face_count=1, layout_mode="facecam_stacked", caption_style="viral_word")


async def pub(cid, dest):
    return (await library._rows("SELECT * FROM publications WHERE clip_id = ? AND destination_id = ?", (cid, dest)))[0]


async def due_now(cid, dest):
    await library._exec("UPDATE publications SET scheduled_at = '2020-01-01 00:00' WHERE clip_id = ? AND destination_id = ?", (cid, dest))


async def main():
    await database.init_db()
    await library.init_schema()
    await library._exec("INSERT INTO projects (id, youtube_url, title, status, source_live_status) VALUES ('p1', 'https://www.youtube.com/watch?v=7mjhCbFi9Wk', 'PLAYING GTA 6 (DAY 2)', 'done', 'was_live')")
    kai = await library.api_create_channel(library.ChannelIn(name="Kai Cenat", youtube_url="https://www.youtube.com/@kaicenat", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_evidence = 'test fixture' WHERE id = ?", (kai["id"],))
    ig = await library.api_create_destination(library.DestinationIn(name="Golden Geeks IG", platform="instagram", slots="12:00,18:00", timezone="Asia/Kolkata"))
    await library.api_set_routes(kai["id"], library.RoutesIn(destination_ids=[ig["id"]]))
    try:
        await library.api_create_destination(library.DestinationIn(name="Bad", platform="myspace"))
        raise AssertionError("unknown platform accepted")
    except library.HTTPException as e:
        assert e.status_code == 400

    # connecting stores the token privately and records the account
    r = await instagram.api_connect(ig["id"], instagram.TokenIn(access_token=" TKN "))
    assert r == {"connected": True, "username": "goldengeeks"}
    assert oct(os.stat(instagram.token_path(ig["id"])).st_mode & 0o777) == "0o600"
    assert (await library._rows("SELECT ig_username FROM destinations WHERE id = ?", (ig["id"],)))[0]["ig_username"] == "goldengeeks"

    # unapproved: never posted. approved but slot not reached: not yet (the API can't schedule)
    await make_clip("a1", kai["id"])
    await publisher.tick()
    assert not served
    await library.api_patch_clip("a1", library.ClipPatch(review_status="ready"))
    p = await pub("a1", ig["id"])
    assert p["status"] == "scheduled" and p["approved_at"] and p["scheduled_at"] > "2026", p
    await publisher.tick()
    assert not served, "posted before its slot"

    # slot reached: posted once, caption without #Shorts, no disclosure under blanket rights
    await due_now("a1", ig["id"])
    await publisher.tick()
    p = await pub("a1", ig["id"])
    assert p["status"] == "published" and p["platform_video_id"].startswith("m") and p["url"].startswith("https://www.instagram.com/reel/"), p
    cap = next(c[2]["caption"] for c in calls if c[1].endswith("/media"))
    assert "#Shorts" not in cap and not cap.startswith("#Ad") and "#GTA6" in cap, cap
    n = len(served)
    await publisher.tick()
    assert len(served) == n, "posted twice"
    assert not alerts  # not a campaign post

    # a crash between posting and recording it is never retried blindly
    await make_clip("a2", kai["id"])
    await library.api_patch_clip("a2", library.ClipPatch(review_status="ready"))
    await due_now("a2", ig["id"])
    await library._exec("UPDATE publications SET upload_state = 'publishing' WHERE clip_id = 'a2'")
    await publisher.tick()
    p = await pub("a2", ig["id"])
    assert p["status"] == "failed" and "may have posted" in p["error"] and len(served) == n, p

    # Instagram refusing the publish call: nothing posted, retried later; no answer at all: stop, don't retry
    await make_clip("a3", kai["id"])
    await library.api_patch_clip("a3", library.ClipPatch(review_status="ready"))
    await due_now("a3", ig["id"])
    fail_publish["with"] = instagram.IGError("retry", "server error")
    await publisher.tick()
    p = await pub("a3", ig["id"])
    assert p["status"] == "scheduled" and p["upload_state"] == "" and p["next_attempt_at"] and p["attempts"] == 1, p
    fail_publish["with"] = instagram.IGError("retry", "network error talking to Instagram: ReadTimeout", unanswered=True)  # what _call raises
    await library._exec("UPDATE publications SET next_attempt_at = NULL WHERE clip_id = 'a3'")
    await publisher.tick()
    p = await pub("a3", ig["id"])
    assert p["status"] == "failed" and p["upload_state"] == "publishing" and "lost contact" in p["error"], p
    fail_publish["with"] = None

    # campaign rights: in scope and covering Instagram -> '#Ad' first, burned-in copy, go-live alert; not covering it -> refused
    terms = {"name": "Kai GTA 6 Pool", "url": "https://contentrewards.com/c/campaigns/x", "joined": True, "scope": "Kai's GTA 6 streams",
             "scope_pattern": r"\bgta\s*(6|vi)\b", "platforms": ["youtube", "instagram"], "rules": "r", "rules_checked": True,
             "screenshot": {"path": "p", "sha256": "s"}}
    await library._exec("UPDATE channels SET usage_rights = 'campaign', usage_rights_evidence = 'url', usage_rights_terms = ? WHERE id = ?",
                        (json.dumps(terms), kai["id"]))
    await make_clip("c1", kai["id"])
    await library.api_patch_clip("c1", library.ClipPatch(review_status="ready"))
    await due_now("c1", ig["id"])
    await publisher.tick()
    p = await pub("c1", ig["id"])
    assert p["status"] == "published", p
    cap = [c[2]["caption"] for c in calls if c[1].endswith("/media")][-1]
    assert cap.startswith("#Ad\n") and served[-1].endswith("disclosed-c1.mp4") and not os.path.exists(os.path.join(library.ROOT, "tmp", "disclosed-c1.mp4"))
    assert len(alerts) == 1 and "Kai GTA 6 Pool" in alerts[0][0] and "instagram.com/reel/" in alerts[0][1], alerts
    await library._exec("UPDATE channels SET usage_rights_terms = ? WHERE id = ?", (json.dumps({**terms, "platforms": ["youtube"]}), kai["id"]))
    await make_clip("c2", kai["id"])
    await library.api_patch_clip("c2", library.ClipPatch(review_status="ready"))
    await due_now("c2", ig["id"])
    n = len(served)
    await publisher.tick()
    p = await pub("c2", ig["id"])
    assert len(served) == n and p["status"] == "not_uploaded" and "doesn't cover Instagram" in p["error"], p

    # an expired token asks for a reconnect and stops
    def expired(method, path, token, params):
        raise instagram._classify(400, {"code": 190, "message": "Error validating access token"})
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_terms = '' WHERE id = ?", (kai["id"],))
    await make_clip("e1", kai["id"])
    await library.api_patch_clip("e1", library.ClipPatch(review_status="ready"))
    await due_now("e1", ig["id"])
    instagram.graph_call = expired
    await publisher.tick()
    p = await pub("e1", ig["id"])
    assert p["status"] == "failed" and "paste a new one" in p["error"] and "TKN" not in p["error"], p
    instagram.graph_call = fake_graph

    # a Unified login (system-user) token: needs the account id, posts via graph.facebook.com, never "refreshed"
    r = await instagram.api_connect(ig["id"], instagram.TokenIn(access_token="EAA1", ig_user_id="1785"))
    tok = instagram._load_token(ig["id"])
    assert r == {"connected": True, "username": "goldengeekofficial"} and tok["user_id"] == "1785" and tok["graph"] == instagram.FB_GRAPH, (r, tok)
    for bad_id, why in ((None, "account ID"), ("1786", "can't read Instagram account 1786")):  # no id; an empty 200
        try:
            await instagram.api_connect(ig["id"], instagram.TokenIn(access_token="EAA2", ig_user_id=bad_id))
            raise AssertionError(f"accepted with ig_user_id={bad_id}")
        except library.HTTPException as e:
            assert e.status_code == 400 and why in e.detail and "EAA2" not in e.detail, e.detail
    assert instagram._load_token(ig["id"])["access_token"] == "EAA1"  # the refused ones didn't replace it
    try:  # an id that isn't digits never reaches _call, which would treat https://... as the URL to send the token to
        instagram.TokenIn(access_token="EAA1", ig_user_id="https://evil.example/x")
        raise AssertionError("URL accepted as an account id")
    except pydantic.ValidationError:
        pass

    await instagram.api_disconnect(ig["id"])
    assert not os.path.exists(instagram.token_path(ig["id"]))

    # Threads: its own token and endpoints, the same post-once rules
    th = await library.api_create_destination(library.DestinationIn(name="Golden Geeks Threads", platform="threads", slots="12:00", timezone="Asia/Kolkata"))
    await library.api_set_routes(kai["id"], library.RoutesIn(destination_ids=[th["id"]]))
    r = await instagram.api_connect(th["id"], instagram.TokenIn(access_token="THR1"))
    tok = instagram._load_token(th["id"])
    assert r == {"connected": True, "username": "goldengeeks.th"} and tok["graph"] == instagram.THREADS and tok["user_id"] == "2001", (r, tok)
    try:  # an Instagram token pasted on a Threads destination is refused with Threads' name on it
        await instagram.api_connect(th["id"], instagram.TokenIn(access_token="EAA1"))
        raise AssertionError("Instagram token accepted for Threads")
    except (library.HTTPException, AssertionError) as e:
        assert isinstance(e, library.HTTPException) and "Threads didn't accept" in e.detail, e
    await make_clip("t1", kai["id"])
    await library.api_patch_clip("t1", library.ClipPatch(review_status="ready"))
    await due_now("t1", th["id"])
    await publisher.tick()
    p = await pub("t1", th["id"])
    assert p["status"] == "published" and p["platform_video_id"].startswith("th") and "threads.net" in p["url"], p
    text = [c[2]["text"] for c in calls if c[1] == "2001/threads"][-1]
    assert "Kai Cenat loses it in GTA 6" in text and "#Shorts" not in text, text
    n = len(served)
    await publisher.tick()
    assert len(served) == n, "posted twice"
    await make_clip("t2", kai["id"])
    await library.api_patch_clip("t2", library.ClipPatch(review_status="ready"))
    await due_now("t2", th["id"])
    fail_publish["with"] = instagram.IGError("retry", "server error")
    await publisher.tick()
    p = await pub("t2", th["id"])
    assert p["status"] == "scheduled" and p["upload_state"] == "" and p["attempts"] == 1, p
    fail_publish["with"] = instagram.IGError("retry", "network error talking to Threads: ReadTimeout", unanswered=True)
    await library._exec("UPDATE publications SET next_attempt_at = NULL WHERE clip_id = 't2'")
    await publisher.tick()
    p = await pub("t2", th["id"])
    assert p["status"] == "failed" and p["upload_state"] == "publishing" and "Threads account" in p["error"], p
    fail_publish["with"] = None
    long = {"title": "T" * 120, "description": "d " * 400, "hashtags": ["#Shorts", "#GTA6", "#KaiCenat"]}
    for paid in (False, True):
        t = instagram.threads_text(long, paid)
        assert len(t) <= 500 and "#Shorts" not in t and t.startswith("#Ad") == paid, t
        assert t.endswith("…\n\n#GTA6") and t.count("#") == 1 + paid and "T" * 120 in t, t  # description cut, tag and title whole
    # the destination switched to Instagram with the Threads token still saved: no call at all, reconnect asked for
    await library._exec("UPDATE destinations SET platform = 'instagram' WHERE id = ?", (th["id"],))
    await make_clip("t3", kai["id"])
    await library.api_patch_clip("t3", library.ClipPatch(review_status="ready"))
    await due_now("t3", th["id"])
    n = len(calls)
    await publisher.tick()
    p = await pub("t3", th["id"])
    assert len(calls) == n and p["status"] == "failed" and "another platform" in p["error"], p
    await instagram.api_disconnect(th["id"])

    # the one-file server answers its random path with the file and everything else with 404
    f = os.path.join(tmp, "a1.mp4")
    srv, (name,) = instagram._file_server(f)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert httpx.get(base + name).content == open(f, "rb").read()
        assert httpx.head(base + name).headers["content-length"] == str(os.path.getsize(f))
        for other in ("/", "/a1.mp4", name + "x", "/../secrets", "/api/library/clips"):
            assert httpx.get(base + other).status_code == 404, other
    finally:
        srv.shutdown()
        srv.server_close()
    assert len(name) > 30  # unguessable

    # several files behind one server: each random path answers with its own file
    srv, names = instagram._file_server(f, os.path.join(tmp, "a1.mp4"))
    try:
        assert len(set(names)) == 2 and all(httpx.get(f"http://127.0.0.1:{srv.server_address[1]}{n}").status_code == 200 for n in names)
    finally:
        srv.shutdown()
        srv.server_close()

    # a carousel slide is served as an image, not a video
    j = os.path.join(tmp, "slide.jpg")
    open(j, "wb").write(b"\xff\xd8\xff")
    srv, (name,) = instagram._file_server(j)
    try:
        assert name.endswith(".jpg") and httpx.head(f"http://127.0.0.1:{srv.server_address[1]}{name}").headers["content-type"] == "image/jpeg"
    finally:
        srv.shutdown()
        srv.server_close()

    # the tunnel check reads the A record from public DNS (a CNAME may come first) and treats no answer as not yet
    real_get = httpx.get
    try:
        for answer, want in (([{"type": 5, "data": "x.cdn."}, {"type": 1, "data": "104.16.230.132"}], "104.16.230.132"), ([], None)):
            httpx.get = lambda *a, answer=answer, **k: httpx.Response(200, json={"Answer": answer})
            assert instagram._public_ip("a-b.trycloudflare.com") == want, answer
    finally:
        httpx.get = real_get

    print("test_instagram: all checks passed")


asyncio.run(main())

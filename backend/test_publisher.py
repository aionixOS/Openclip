"""
Integration check: approval -> scheduling -> upload -> verify -> published against a fake YouTube, plus
the Chilled Clips strategy's routing and rules. Run: .venv/bin/python test_publisher.py
"""
import asyncio
import json
import os
import sys
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
os.environ["LIBRARY_DIR"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import httplib2  # noqa: E402
from google.auth.exceptions import RefreshError  # noqa: E402
from googleapiclient.errors import HttpError  # noqa: E402

import database  # noqa: E402
import ffbin  # noqa: E402
import library  # noqa: E402
import publisher  # noqa: E402
import strategies  # noqa: E402


class Exec:
    def __init__(self, fn): self.fn = fn
    def execute(self): return self.fn()


class FakeYT:
    """Just enough of the YouTube Data API for publisher.py."""
    def __init__(self):
        self.videos_db: dict[str, dict] = {}
        self.inserts = 0
        self.fail_with: list[Exception] = []
        self.force_status: dict = {}

    # resources
    def videos(self): return self
    def channels(self): return self
    def playlistItems(self): return self

    def insert(self, part, body, media_body):
        yt = self
        class Req:
            def next_chunk(self_inner):
                if yt.fail_with:
                    raise yt.fail_with.pop(0)
                yt.inserts += 1
                vid = f"vid{yt.inserts:03d}"
                st = {**body["status"], "uploadStatus": "uploaded", **yt.force_status}
                yt.videos_db[vid] = {**body, "id": vid, "status": st}
                yt.last_insert = {"part": part, "body": body, "file": media_body._filename}
                return None, {"id": vid}
        return Req()

    def list(self, part, id=None, mine=None, playlistId=None, maxResults=None):
        if mine:  # channels.list
            return Exec(lambda: {"items": [{"id": "UC1", "snippet": {"title": "Test"}, "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        if playlistId:
            return Exec(lambda: {"items": [{"contentDetails": {"videoId": v}} for v in self.videos_db]})
        return Exec(lambda: {"items": [self.videos_db[v] for v in id.split(",") if v in self.videos_db]})

    def update(self, part, body):
        def run():
            self.videos_db[body["id"]]["status"] = {**self.videos_db[body["id"]]["status"], **body["status"]}
            if "publishAt" not in body["status"]:  # like YouTube: an update without publishAt clears the schedule
                self.videos_db[body["id"]]["status"].pop("publishAt", None)
            return self.videos_db[body["id"]]
        return Exec(run)


def http_error(code: int, reason: str) -> HttpError:
    return HttpError(httplib2.Response({"status": code}), json.dumps({"error": {"errors": [{"reason": reason}]}}).encode())


yt = FakeYT()
publisher.service_factory = lambda dest_id: yt
alerts = []
publisher.notify = lambda title, text: alerts.append((title, text))  # no real notifications from tests


async def pub_of(clip_id: str, dest_id: str) -> dict:
    return (await library._rows("SELECT * FROM publications WHERE clip_id = ? AND destination_id = ?", (clip_id, dest_id)))[0]


async def make_clip(cid: str, channel_id: str, strategy: str, **extra) -> None:
    path = os.path.join(tmp, f"{cid}.mp4")
    open(path, "wb").write(b"\0" * 1024)
    meta = {"title": "Kai Cenat loses it in GTA 6", "hook": "he did not see that", "description": "Kai Cenat panics.",
            "hashtags": ["#KaiCenat", "#GTA6", "#Shorts"], "keywords": ["Kai Cenat", "GTA 6"]}
    meta.update(extra.pop("meta", {}))
    await library.register_clip(clip_id=cid, project_id="p1", channel_id=channel_id, abs_path=path, thumbnail_path=None, start=0, end=30,
                                meta=meta, reason="", viral_score=8, face_count=1, layout_mode=extra.pop("layout", "facecam_stacked"),
                                caption_style="viral_word", strategy=strategy)
    for k, v in extra.items():
        await library._exec(f"UPDATE clips SET {k} = ? WHERE id = ?", (v, cid))


async def main():
    await database.init_db()
    await library.init_schema()
    await library._exec("INSERT INTO projects (id, youtube_url, title, status) VALUES ('p1', 'https://www.youtube.com/watch?v=7mjhCbFi9Wk', 'Kai Cenat Plays GTA 6', 'done')")
    kai = await library.api_create_channel(library.ChannelIn(name="Kai Cenat", youtube_url="https://www.youtube.com/@kaicenat", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_evidence = 'test fixture' WHERE id = ?", (kai["id"],))  # rights gate
    okapi = await library.api_create_destination(library.DestinationIn(name="Okapi Gamer", slots="12:00,18:00", timezone="Asia/Kolkata"))
    chill = await library.api_create_destination(library.DestinationIn(name="Chilled Clips", strategy="chilled", timezone="Asia/Kolkata"))
    await library.api_set_routes(kai["id"], library.RoutesIn(destination_ids=[okapi["id"], chill["id"]]))

    # --- strategy routing: a streamer clip goes only to Okapi, a chilled clip only to Chilled Clips
    await make_clip("s1", kai["id"], "streamer")
    await make_clip("m1", kai["id"], "chilled", layout="blur_fit", moment_score=7.6, moment_type="aura",
                    meta={"title": "the calm before he floors it", "hashtags": ["#GTA6", "#Shorts"]})
    s1, m1 = await library.get_library_clip("s1"), await library.get_library_clip("m1")
    assert [p["destination_id"] for p in s1["publications"]] == [okapi["id"]]
    assert [p["destination_id"] for p in m1["publications"]] == [chill["id"]]

    # --- chilled rules: no facecam, no streamer name needed; threshold and copyright gate apply
    assert m1["approval_problems"] == [], m1["approval_problems"]
    assert strategies.chilled_rules({**m1, "moment_score": 6.0})[0].startswith("moment score 6.0")
    risky = {**m1, "warnings": strategies.source_warnings("Heat (1995) bank shootout scene")}
    assert any("copyright risk" in p for p in strategies.chilled_rules(risky))
    assert strategies.chilled_rules({**risky, "risk_ack": True}) == []
    assert any("facecam" in p for p in strategies.streamer_rules({**m1, "channel_name": "Kai Cenat"}))  # streamer rules unchanged
    picks = [{"scores": {k: 9 for k in strategies.CHILLED.score_weights}}, {"scores": {k: 5 for k in strategies.CHILLED.score_weights}}]
    assert [p["moment_score"] for p in strategies.select(strategies.CHILLED, picks)] == [9.0]  # under 7 is dropped

    # --- unapproved clips are never uploaded
    await publisher.tick()
    assert yt.inserts == 0

    # --- approve -> scheduled in the destination's zone -> uploaded private with publishAt, verified
    s1 = await library.api_patch_clip("s1", library.ClipPatch(review_status="ready"))
    pb = await pub_of("s1", okapi["id"])
    assert pb["status"] == "scheduled" and pb["scheduled_at"] > library.local_now("Asia/Kolkata").strftime("%Y-%m-%d %H:%M")
    await publisher.tick()
    pb = await pub_of("s1", okapi["id"])
    v = yt.videos_db[pb["platform_video_id"]]
    assert yt.inserts == 1 and pb["status"] == "scheduled" and pb["upload_state"] == "done" and pb["upload_progress"] == 100
    assert v["status"]["privacyStatus"] == "private" and v["status"]["publishAt"] == publisher.publish_at_utc(pb["scheduled_at"], "Asia/Kolkata")
    assert "oc" + "s1"[:8] in v["snippet"]["tags"] and "#GTA6" in v["snippet"]["description"]
    assert "paidProductPlacementDetails" not in v and not v["snippet"]["description"].startswith("#Ad")  # blanket permission: no campaign disclosure
    await publisher.tick()
    assert yt.inserts == 1  # nothing uploaded twice

    # --- slot passes, YouTube makes it public -> published (only on YouTube's word)
    just_past = (library.local_now("Asia/Kolkata") - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    await library._exec("UPDATE publications SET scheduled_at = ?, yt_publish_at = ? WHERE id = ?",  # time passed: both move
                        (just_past, publisher.publish_at_utc(just_past, "Asia/Kolkata"), pb["id"]))
    await publisher.tick()
    assert (await pub_of("s1", okapi["id"]))["status"] == "scheduled"  # still private on YouTube, within grace
    v["status"]["privacyStatus"] = "public"
    await publisher.tick()
    assert (await pub_of("s1", okapi["id"]))["status"] == "published"
    assert publisher.publish_at_utc("2026-11-21 18:00", "Asia/Kolkata") == "2026-11-21T12:30:00Z"

    # --- crash mid-upload: the video reached YouTube but wasn't recorded -> adopted, not re-uploaded
    await make_clip("s2", kai["id"], "streamer")
    await library.api_patch_clip("s2", library.ClipPatch(review_status="ready"))
    pb2 = await pub_of("s2", okapi["id"])
    yt.videos_db["orphan"] = {"id": "orphan", "snippet": {"tags": [publisher.marker("s2")]},
                              "status": {"privacyStatus": "private", "uploadStatus": "uploaded",
                                         "publishAt": publisher.publish_at_utc(pb2["scheduled_at"], "Asia/Kolkata")}}
    await library._exec("UPDATE publications SET upload_state = 'uploading', upload_progress = 40 WHERE id = ?", (pb2["id"],))
    before = yt.inserts
    await publisher.tick()
    pb2 = await pub_of("s2", okapi["id"])
    assert yt.inserts == before and pb2["platform_video_id"] == "orphan" and pb2["status"] == "scheduled"

    # --- un-approved after upload -> made private on YouTube, off schedule
    await library.api_patch_clip("s2", library.ClipPatch(review_status="generated"))
    await publisher.tick()
    pb2 = await pub_of("s2", okapi["id"])
    assert pb2["status"] == "uploaded" and pb2["scheduled_at"] is None
    assert yt.videos_db["orphan"]["status"]["privacyStatus"] == "private" and "publishAt" not in yt.videos_db["orphan"]["status"]

    # --- 5xx: backoff, then fail after MAX_ATTEMPTS; retry endpoint re-queues
    await make_clip("s3", kai["id"], "streamer")
    await library.api_patch_clip("s3", library.ClipPatch(review_status="ready"))
    yt.fail_with = [http_error(503, "backendError")]
    await publisher.tick()
    pb3 = await pub_of("s3", okapi["id"])
    assert pb3["attempts"] == 1 and pb3["status"] == "scheduled" and pb3["next_attempt_at"] > library.now() and "503" in pb3["error"]
    yt.fail_with = [http_error(503, "backendError")] * publisher.MAX_ATTEMPTS
    for _ in range(publisher.MAX_ATTEMPTS):
        await library._exec("UPDATE publications SET next_attempt_at = NULL WHERE id = ?", (pb3["id"],))
        await publisher.tick()
    pb3 = await pub_of("s3", okapi["id"])
    assert pb3["status"] == "failed" and pb3["attempts"] == publisher.MAX_ATTEMPTS
    yt.fail_with = []
    await publisher.api_retry("s3", okapi["id"])
    await publisher.tick()
    assert (await pub_of("s3", okapi["id"]))["status"] == "scheduled" and (await pub_of("s3", okapi["id"]))["platform_video_id"]

    # --- quota: wait hours, not minutes; expired token: fail with "reconnect"
    await make_clip("s4", kai["id"], "streamer")
    await library.api_patch_clip("s4", library.ClipPatch(review_status="ready"))
    yt.fail_with = [http_error(403, "quotaExceeded")]
    await publisher.tick()
    pb4 = await pub_of("s4", okapi["id"])
    assert pb4["next_attempt_at"] > (library.local_now("Asia/Kolkata") + timedelta(hours=5)).isoformat(sep=" ") or pb4["next_attempt_at"] > library.now()
    assert "limit" in pb4["error"]
    await library._exec("UPDATE publications SET next_attempt_at = NULL WHERE id = ?", (pb4["id"],))
    yt.fail_with = [RefreshError("invalid_grant")]
    await publisher.tick()
    pb4 = await pub_of("s4", okapi["id"])
    assert pb4["status"] == "failed" and "reconnect" in pb4["error"]

    # --- verification: YouTube shows something other than what we asked -> not marked done
    await make_clip("s5", kai["id"], "streamer")
    await library.api_patch_clip("s5", library.ClipPatch(review_status="ready"))
    yt.force_status = {"privacyStatus": "public"}
    await publisher.tick()
    pb5 = await pub_of("s5", okapi["id"])
    assert pb5["platform_video_id"] == "" and pb5["attempts"] == 1 and "expected private" in pb5["error"], pb5
    yt.force_status = {}
    stray = [v for v in yt.videos_db.values() if publisher.marker("s5") in v["snippet"]["tags"]][0]
    stray["status"].update(privacyStatus="private")  # e.g. fixed by hand in Studio
    before = yt.inserts
    await library._exec("UPDATE publications SET next_attempt_at = NULL WHERE id = ?", (pb5["id"],))
    await publisher.tick()
    pb5 = await pub_of("s5", okapi["id"])
    assert yt.inserts == before and pb5["platform_video_id"] == stray["id"] and pb5["upload_state"] == "done", \
        "retry must adopt the earlier upload, not insert again"

    # --- a clip that stops passing approval after scheduling is not uploaded
    await make_clip("s6", kai["id"], "streamer")
    await library.api_patch_clip("s6", library.ClipPatch(review_status="ready"))
    await library._exec("UPDATE clips SET hook = NULL WHERE id = 's6'")
    before = yt.inserts
    await publisher.tick()
    assert yt.inserts == before and (await pub_of("s6", okapi["id"]))["status"] == "failed"

    # --- hand-recorded publications (not uploaded by us) are never revoked, confirmed or failed
    await make_clip("h1", kai["id"], "streamer")
    await library.api_set_publication("h1", okapi["id"], library.PublicationIn(status="scheduled", platform_video_id="handmade",
                                                                             scheduled_at="2020-01-01 00:00"))
    yt.videos_db["handmade"] = {"id": "handmade", "snippet": {"tags": []}, "status": {"privacyStatus": "private"}}
    await publisher.tick()
    assert yt.videos_db["handmade"]["status"]["privacyStatus"] == "private" and (await pub_of("h1", okapi["id"]))["status"] == "scheduled"

    # --- our upload still private 2h after its slot: fail loudly
    await make_clip("s7", kai["id"], "streamer")
    await library.api_patch_clip("s7", library.ClipPatch(review_status="ready"))
    await publisher.tick()
    pb7 = await pub_of("s7", okapi["id"])
    await library._exec("UPDATE publications SET scheduled_at = '2020-01-01 00:00', yt_publish_at = '2019-12-31T18:30:00Z' WHERE id = ?", (pb7["id"],))
    await publisher.tick()
    pb7 = await pub_of("s7", okapi["id"])
    assert pb7["status"] == "failed" and "2h after" in pb7["error"], pb7

    # --- rescheduled after upload: the new slot reaches YouTube; "now" makes it public (the 7sOHtjkjsfs race)
    await make_clip("s8", kai["id"], "streamer")
    await library.api_patch_clip("s8", library.ClipPatch(review_status="ready"))
    await publisher.tick()
    pb8 = await pub_of("s8", okapi["id"])
    v8 = yt.videos_db[pb8["platform_video_id"]]
    later = (library.local_now("Asia/Kolkata") + timedelta(days=3)).strftime("%Y-%m-%d") + " 21:00"
    await library._exec("UPDATE publications SET scheduled_at = ? WHERE id = ?", (later, pb8["id"]))
    await publisher.tick()
    assert v8["status"]["publishAt"] == publisher.publish_at_utc(later, "Asia/Kolkata") and v8["status"]["privacyStatus"] == "private"
    now_slot = library.local_now("Asia/Kolkata").strftime("%Y-%m-%d %H:%M")
    await library._exec("UPDATE publications SET scheduled_at = ? WHERE id = ?", (now_slot, pb8["id"]))
    await publisher.tick()
    pb8 = await pub_of("s8", okapi["id"])
    assert v8["status"]["privacyStatus"] == "public" and pb8["status"] == "published" and pb8["yt_publish_at"] == "public", pb8
    before_calls = yt.inserts
    await publisher.tick()  # nothing changed: no re-upload
    assert yt.inserts == before_calls

    # --- the J5B3jsACXJs incident: a published clip's row is put back to 'scheduled' with no video id by a direct write
    # (the YouTube copy was deleted). The old approval was used up by the first upload, so nothing is uploaded.
    del yt.videos_db[pb8["platform_video_id"]]
    await library._exec("UPDATE publications SET status = 'scheduled', platform_video_id = '', upload_state = '', scheduled_at = ? WHERE id = ?",
                        (now_slot, pb8["id"]))
    before_calls = yt.inserts
    await publisher.tick()
    pb8 = await pub_of("s8", okapi["id"])
    assert yt.inserts == before_calls and pb8["status"] == "not_uploaded" and "Approve the clip again" in pb8["error"], pb8
    # the API can't queue an upload either; only approval can
    try:
        await library.api_set_publication("s8", okapi["id"], library.PublicationIn(status="scheduled", scheduled_at=now_slot))
        raise AssertionError("PUT queued an upload without approval")
    except library.HTTPException as e:
        assert e.status_code == 409
    # a person approving again does queue exactly one upload, and the channel is searched first (no duplicate)
    await library.api_patch_clip("s8", library.ClipPatch(review_status="generated"))
    await library.api_patch_clip("s8", library.ClipPatch(review_status="ready"))
    assert (await pub_of("s8", okapi["id"]))["approved_at"]
    await library._exec("UPDATE publications SET scheduled_at = ? WHERE id = ?", (now_slot, pb8["id"]))
    await publisher.tick()
    pb8 = await pub_of("s8", okapi["id"])
    assert yt.inserts == before_calls + 1 and pb8["status"] == "published" and pb8["approved_at"] is None, pb8

    # --- campaign-scoped rights: an in-scope clip uploads with the disclosure; an out-of-scope source of the same creator can't be approved
    terms = {"name": "Kai GTA 6 Pool", "url": "https://contentrewards.com/c/campaigns/x", "joined": True, "scope": "Kai Cenat's GTA 6 streams",
             "scope_pattern": r"\bgta\s*(6|vi)\b", "platforms": ["youtube"], "rules": "r", "rules_checked": True, "screenshot": {"path": "p", "sha256": "s"}}
    camp = await library.api_create_channel(library.ChannelIn(name="Cenat", youtube_url="https://www.youtube.com/@kaicenat2", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'campaign', usage_rights_evidence = 'url', usage_rights_terms = ? WHERE id = ?",
                        (json.dumps(terms), camp["id"]))
    await library.api_set_routes(camp["id"], library.RoutesIn(destination_ids=[okapi["id"]]))
    await library._exec("INSERT INTO projects (id, youtube_url, title, status) VALUES ('pg', 'https://www.youtube.com/watch?v=ggggggggggg', 'PLAYING GTA 6 FOR THE FIRST TIME (PART 5)', 'done')")
    await library._exec("UPDATE projects SET source_live_status = 'was_live' WHERE id = 'pg'")
    await library._exec("INSERT INTO projects (id, youtube_url, title, status) VALUES ('pr', 'https://www.youtube.com/watch?v=rrrrrrrrrrr', 'Kai Cenat Returns To GTA RP...', 'done')")
    await make_clip("g1", camp["id"], "streamer", project_id="pg")
    await make_clip("g2", camp["id"], "streamer", project_id="pr")
    g1 = os.path.join(tmp, "g1.mp4")
    subprocess.run([ffbin.ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=360x640:d=6:r=30", "-f", "lavfi", "-i", "anullsrc=r=48000",
                    "-shortest", "-c:v", "libx264", "-c:a", "aac", g1], check=True)
    try:
        await library.api_patch_clip("g2", library.ClipPatch(review_status="ready"))
        raise AssertionError("out-of-scope source approved under a campaign")
    except library.HTTPException as e:
        assert e.status_code == 409 and "outside campaign" in e.detail, e.detail
    await library.api_patch_clip("g1", library.ClipPatch(review_status="ready"))
    await publisher.tick()
    pg = await pub_of("g1", okapi["id"])
    sent = yt.last_insert
    assert pg["upload_state"] == "done" and pg["platform_video_id"], pg
    assert "paidProductPlacementDetails" in sent["part"] and sent["body"]["paidProductPlacementDetails"] == {"hasPaidProductPlacement": True}
    assert sent["body"]["snippet"]["description"].startswith("#Ad\n") and sent["file"] != g1 and not os.path.exists(sent["file"])
    assert alerts == [], alerts  # non-campaign Shorts going public, and a campaign one only scheduled, raise no alert
    # "publish now" on a campaign Short announces the 30-minute Content Rewards window, once
    v = yt.videos_db[pg["platform_video_id"]]
    held = dict(v["status"])
    await library._exec("UPDATE publications SET scheduled_at = '2020-01-01 00:00' WHERE id = ?", (pg["id"],))
    await publisher.tick()
    await publisher.tick()
    assert len(alerts) == 1 and "Kai GTA 6 Pool" in alerts[0][0] and pg["platform_video_id"] in alerts[0][1], alerts
    assert (await pub_of("g1", okapi["id"]))["status"] == "published"
    # YouTube releasing it at its own publishAt is announced too, with the deadline counted from that time
    v["status"] = {**held, "privacyStatus": "public"}
    await library._exec("UPDATE publications SET status = 'scheduled', yt_publish_at = '2020-01-01T10:00:00Z' WHERE id = ?", (pg["id"],))
    await publisher.tick()
    due = (datetime(2020, 1, 1, 10, 30, tzinfo=timezone.utc).astimezone()).strftime("%H:%M")
    assert len(alerts) == 2 and alerts[1][0].endswith("by " + due), alerts
    v["status"] = held  # back to scheduled for the next check
    await library._exec("UPDATE publications SET status = 'scheduled', scheduled_at = ?, yt_publish_at = ? WHERE id = ?",
                        (pg["scheduled_at"], pg["yt_publish_at"], pg["id"]))
    # the disclosure is burned into the first seconds only
    shown = publisher.disclosed_copy(g1, "check")
    def top_max(path, t):
        png = subprocess.run([ffbin.ffmpeg(), "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"],
                             capture_output=True, check=True).stdout
        from PIL import Image
        import io
        return max(Image.open(io.BytesIO(png)).convert("L").crop((0, 0, 360, 100)).getdata())
    assert top_max(shown, 1) > 200 and top_max(shown, 5) < 40 and top_max(g1, 1) < 40
    os.remove(shown)
    # leaving the campaign (or it ending) closes the gate: the reschedule of the uploaded Short is not pushed
    await library._exec("UPDATE channels SET usage_rights_terms = ? WHERE id = ?", (json.dumps({**terms, "joined": False}), camp["id"]))
    v9 = yt.videos_db[pg["platform_video_id"]]
    before_at = v9["status"]["publishAt"]
    await library._exec("UPDATE publications SET scheduled_at = ? WHERE id = ?", (later, pg["id"]))
    await publisher.tick()
    assert v9["status"]["publishAt"] == before_at and "not active" in (await pub_of("g1", okapi["id"]))["error"]

    print("test_publisher: all checks passed")


# CC BY sources carry attribution in the description; other sources don't
_cc = {"id": "abcdef12-0000", "title": "t", "description": "d" * 5000, "hashtags": ["#x"], "keywords": [], "source_title": "Steep gameplay",
       "source_url": "https://www.youtube.com/watch?v=EnGiQrWBrko",
       "source_license": json.dumps({"license": "Creative Commons Attribution license (reuse allowed)", "uploader": "joel"})}
_d = publisher.video_body(_cc, None)["snippet"]["description"]
assert 'Source: "Steep gameplay" by joel (https://www.youtube.com/watch?v=EnGiQrWBrko)' in _d and "licensed under cc by" in _d.lower() and "Changes:" in _d and _d.endswith("#x")
for other in [{**_cc, "source_license": None}, {**_cc, "source_license": json.dumps({"license": "", "uploader": "joel"})}]:
    assert "Source:" not in publisher.video_body(other, None)["snippet"]["description"]

asyncio.run(main())

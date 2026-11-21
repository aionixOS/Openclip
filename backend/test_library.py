"""Self-check for the library/production logic. Run: .venv/bin/python test_library.py"""
import asyncio
import os
import sys
import tempfile
from datetime import datetime

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database  # noqa: E402
import library  # noqa: E402
import production  # noqa: E402

# status precedence
assert library.clip_status("rejected", ["published"]) == "rejected"
assert library.clip_status("ready", ["uploaded", "published"]) == "published"
assert library.clip_status("ready", ["not_uploaded"]) == "ready"
assert library.clip_status("", []) == "generated"

# metadata repair: all four fields always present
m = library.complete_metadata({"title": "Big moment", "reason": "Why it hits", "hashtags": ["GTA6"], "tags": []}, "Kai Cenat")
assert m["description"] == "Why it hits" and m["hashtags"][0] == "#KaiCenat" and "#GTA6" in m["hashtags"] and "#Shorts" in m["hashtags"]
assert m["keywords"][0] == "Kai Cenat"
assert all(library.complete_metadata({}, "")[k] for k in ("title", "description", "hashtags", "keywords"))

# never overwrite
p1 = library.unique_path(tmp, "Same Title", "abcdef1234")
open(p1, "w").close()
p2 = library.unique_path(tmp, "Same Title", "abcdef1234")
assert p1 != p2 and not os.path.exists(p2)

assert library.video_id_from_url("https://www.youtube.com/watch?v=7mjhCbFi9Wk&t=3") == "7mjhCbFi9Wk"

# validation keeps short picks (padded around the moment) even when another pick is already 60-80s
import llm  # noqa: E402
import copywriter  # noqa: E402
kept = llm._validate_suggestions([{"start": 100, "end": 180, "title": "a", "viral_score": 7},
                                  {"start": 400, "end": 420, "title": "b", "viral_score": 9},
                                  {"start": 900, "end": 920, "title": "c", "viral_score": 8}], 3000)
assert [(round(k["start"]), round(k["end"])) for k in kept] == [(100, 180), (384, 444), (884, 944)], kept
kept = llm._validate_suggestions([{"start": 10, "end": 30, "title": "lo", "viral_score": 3},
                                  {"start": 25, "end": 40, "title": "hi", "viral_score": 9}], 3000)
assert [k["title"] for k in kept] == ["hi"]  # overlapping pair keeps the higher score
assert "GTA 3 For The First Time" in copywriter._prompt("", "Kai", "I Played GTA 3 For The First Time", "", "", [], [], [])

# schedule
cfg = {"enabled": True, "time": "20:00", "last_run_date": ""}
assert production.next_run_at(cfg, datetime(2026, 1, 1, 9, 0)) == "2026-01-01 20:00"
assert production.next_run_at(cfg, datetime(2026, 1, 1, 21, 30)) == "2026-01-01 21:30"  # missed slot: due now
assert production.next_run_at({**cfg, "last_run_date": "2026-01-01"}, datetime(2026, 1, 1, 21, 30)) == "2026-01-02 20:00"
assert production.next_run_at({**cfg, "enabled": False}) is None


# copy-style hard rules
import copywriter  # noqa: E402
good = {"hook": "13 years for this", "title": "12-year-old me would not believe this", "description": "Kai on stream. What would you do?",
        "hashtags": ["#GTA6", "#ViceCity"], "keywords": ["Kai Cenat GTA 6"]}
assert copywriter.problems(good, []) == []
bad = {**good, "title": "This is an INSANE moment in GTA 6 that nobody saw coming at all", "hook": "wow", "hashtags": ["#GTA6"] * 6}
issues = " | ".join(copywriter.problems(bad, ["12-year-old me again"]))
assert "max is 55" in issues and "banned word 'insane'" in issues and "3-6 words" in issues and "use 2-4" in issues, issues
assert "already used" in " ".join(copywriter.problems(good, ["12-year-old me waited"]))
assert "profanity" in " ".join(copywriter.problems({**good, "title": "what the fuck kai"}, []))
fixed = copywriter.repair({**bad, "title": "what the fuck is this crazy shit kai cenat found in vice city tonight"}, "Kai Cenat")
assert copywriter.problems(fixed, []) == [], copywriter.problems(fixed, [])
assert "must name Kai Cenat" in " ".join(copywriter.problems({**good, "description": "walking around like a dream"}, [], "Kai Cenat"))
named = {**good, "title": "Kai Cenat Steals A Cop Car In GTA 6"}
assert copywriter.problems(named, [], "Kai Cenat") == []  # "Kai" alone counts as naming him in the description
assert "title must start with Kai Cenat" in copywriter.problems(good, [], "Kai Cenat")
assert copywriter.problems({**named, "title": "Kai Cenat Flies A Plane In GTA 6"}, [named["title"]], "Kai Cenat") == []  # the shared name isn't a repeated opener
assert "already used" in " ".join(copywriter.problems({**named, "title": "Kai Cenat Steals A Cop Bike"}, [named["title"]], "Kai Cenat"))
assert "repeats another clip's title" in " ".join(copywriter.problems({**good, "description": "Kai: my heart dropped when the sirens hit. you?"}, ["my heart dropped when the sirens hit"]))
fixed = copywriter.repair({**good, "title": "i wish someone told me", "hashtags": []}, "Kai Cenat")
assert fixed["title"].startswith("Kai Cenat") and copywriter.problems(fixed, [], "Kai Cenat") == [], fixed
q = copywriter.guide_quotes('Say "my hands were literally shaking." Do not say "this was scary."')
assert q == ["my hands were literally shaking", "this was scary"], q  # "do not say" examples are off-limits too
assert "copied from the guide" in " ".join(copywriter.problems({**good, "title": "my hands were literally shaking"}, [], "", q))
assert copywriter._parse('{"hashtags": ["#GTA6 #ViceCity, #GTA6", "Leonida"], "keywords": ["a", "A", "b"]}')["hashtags"] == ["#GTA6", "#ViceCity", "#Leonida"]
assert copywriter._parse('{"keywords": ["a", "A", "b"]}')["keywords"] == ["a", "b"]
fixed2 = copywriter.repair({**good, "description": "walking around"}, "Kai Cenat")
assert copywriter.problems(fixed2, [], "Kai Cenat") == []
assert "reads as if you played" in " ".join(copywriter.problems({**good, "title": "i was literally paralyzed"}, [], "Kai Cenat"))
assert "reads as if you played" not in " ".join(copywriter.problems({**good, "title": "i was watching kai and froze"}, [], "Kai Cenat"))
v = copywriter.repair({**good, "title": "i was literally paralyzed", "hook": "my heart just stopped"}, "IShowSpeed")
assert copywriter.problems(v, [], "IShowSpeed") == [], (v, copywriter.problems(v, [], "IShowSpeed"))
assert copywriter.repair({**good, "hook": "kai just lost control of his car again"}, "Kai Cenat")["hook"] == "kai just lost control"
dup = copywriter.repair({**good, "title": "kai said woods and i panicked"}, "Kai Cenat", ["kai said woods twice"], "Bro Hits the Hill and Gets Lost")
assert dup["title"] == "Kai Cenat: bro hits the hill and gets lost" and copywriter.problems(dup, ["kai said woods twice"], "Kai Cenat") == [], dup
assert not copywriter.repair({**good, "hook": "kai said woods and then i"}, "Kai Cenat")["hook"].endswith(" i")
assert "?" not in copywriter.repair({**good, "hook": "x"}, "Kai Cenat", [], "What the fuck? This is wild")["hook"]
assert copywriter.clip_excerpt([{"start": 0, "end": 5, "text": "a"}, {"start": 5, "end": 9, "text": "b"}, {"start": 20, "end": 25, "text": "c"}], 4, 10) == "a b"

# posting slots: next free slot after now, skipping taken ones, rolling to the next day
at = datetime(2026, 11, 20, 13, 0)
assert library.next_slot("18:00,12:00", set(), at) == "2026-11-20 18:00"
assert library.next_slot("12:00,18:00", {"2026-11-20 18:00"}, at) == "2026-11-21 12:00"
assert library.next_slot("12:00", {"2026-11-21 12:00"}, at) == "2026-11-22 12:00"

# approval rules: each hard block fires on its own, a good clip passes
good = {"file_exists": True, "hook": "he did not see that", "layout_mode": "facecam_stacked", "duration": 60,
        "title": "Kai Cenat loses it in GTA 6", "hashtags": ["#KaiCenat", "#GTA6", "#Shorts"], "channel_name": "Kai Cenat",
        "source_title": "Kai Cenat Plays GTA 6"}
assert library.approval_problems(good) == []
for bad, word in [({"file_exists": False}, "missing"), ({"hook": ""}, "hook"), ({"hook": "wow"}, "hook"),
                  ({"layout_mode": "dynamic_zoom"}, "facecam"), ({"duration": 5}, "8-180"), ({"duration": 200}, "8-180"),
                  ({"title": "Chaos breaks out"}, "doesn't name"),
                  ({"hashtags": ["#KaiCenat", "#Shorts"]}, "topic hashtag"),
                  ({"source_title": "GTA 6 MARATHON | Official Trailer"}, "trailer")]:
    probs = library.approval_problems({**good, **bad})
    assert len(probs) == 1 and word in probs[0], (bad, probs)
assert "doesn't name" in library.approval_problems({**good, "title": "Chaos", "hashtags": ["#KaiCenat", "#GTA6"]})[0]  # a hashtag isn't enough


async def db_flow():
    await database.init_db()
    await library.init_schema()
    await library.init_schema()  # idempotent
    await library._exec("INSERT INTO projects (id, youtube_url, status) VALUES ('p1', 'https://www.youtube.com/watch?v=7mjhCbFi9Wk', 'done')")
    await library.register_clip(clip_id="c1", project_id="p1", channel_id=None, abs_path=p1, thumbnail_path=None, start=0, end=60,
                                meta=m, reason="", viral_score=8, face_count=1, layout_mode="facecam_stacked", caption_style="viral_word")
    a = await library.api_create_destination(library.DestinationIn(name="Channel A"))
    b = await library.api_create_destination(library.DestinationIn(name="Channel B"))
    await library.api_set_publication("c1", a["id"], library.PublicationIn(status="published", url="https://youtu.be/x"))
    clip = await library.api_set_publication("c1", b["id"], library.PublicationIn(status="uploaded"))
    by = {p["destination_name"]: p["status"] for p in clip["publications"]}
    assert by == {"Channel A": "published", "Channel B": "uploaded"}, by  # independent records
    clip = await library.api_set_publication("c1", b["id"], library.PublicationIn(status="scheduled"))
    assert len(clip["publications"]) == 2 and clip["status"] == "published"  # upsert, no duplicates
    assert clip["title"] and clip["description"] and clip["hashtags"] and clip["keywords"]
    # failed jobs are retried by the next run, up to MAX_ATTEMPTS
    await library._exec("INSERT INTO projects (id, youtube_url, status, attempts, kind) VALUES ('f1', 'https://www.youtube.com/watch?v=aaaaaaaaaaa', 'error', 1, 'vod')")
    await library._exec("INSERT INTO projects (id, youtube_url, status, attempts, kind) VALUES ('f2', 'https://www.youtube.com/watch?v=bbbbbbbbbbb', 'error', 3, 'vod')")
    # "Run now" must not mark tonight's scheduled run as done
    r = await production.start_run("manual")
    st = {x["id"]: x["status"] for x in await library._rows("SELECT id, status FROM projects WHERE id IN ('f1','f2')")}
    assert st == {"f1": "queued", "f2": "error"} and r["queued"] == 1, (st, r)
    assert (await production.get_config())["last_run_date"] == ""
    # routes: a source channel's new clips get a publication row on each routed destination
    ch = await library.api_create_channel(library.ChannelIn(name="Kai Cenat", youtube_url="https://www.youtube.com/@kaicenat", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_evidence = 'test fixture' WHERE id = ?", (ch["id"],))  # rights gate
    await library.api_set_routes(ch["id"], library.RoutesIn(destination_ids=[b["id"]]))
    p2 = os.path.join(tmp, "c2.mp4"); open(p2, "w").close()
    await library.register_clip(clip_id="c2", project_id="p1", channel_id=ch["id"], abs_path=p2, thumbnail_path=None, start=0, end=60,
                                meta={**m, "title": "Kai Cenat big moment", "hook": "he did not see that"}, reason="", viral_score=8, face_count=1,
                                layout_mode="facecam_stacked", caption_style="viral_word")
    c2 = await library.get_library_clip("c2")
    assert [(x["destination_id"], x["status"]) for x in c2["publications"]] == [(b["id"], "not_uploaded")]
    # approving schedules into the destination's next free slot; un-approving gives the slot back
    c2 = await library.api_patch_clip("c2", library.ClipPatch(review_status="ready"))
    assert c2["publications"][0]["status"] == "scheduled" and c2["publications"][0]["scheduled_at"], c2["publications"]
    c2 = await library.api_patch_clip("c2", library.ClipPatch(review_status="generated"))
    assert c2["publications"][0]["status"] == "not_uploaded" and c2["publications"][0]["scheduled_at"] is None
    # per-route filters: GTA titles feed the streamer channel, everything else feeds Chilled Clips; trailers neither
    chill = await library.api_create_destination(library.DestinationIn(name="Chill", strategy="chilled"))
    await library.api_update_channel(ch["id"], library.ChannelIn(name="Kai Cenat", youtube_url="https://www.youtube.com/@kaicenat",
                                                                 output_dir=tmp, title_filter="gta|grand theft"))
    await library.api_set_routes(ch["id"], library.RoutesIn(destination_ids=[b["id"], chill["id"]],
                                 filters={chill["id"]: library.RouteFilter(include="", exclude="gta|grand theft")}))
    routes = {r["strategy"]: r for r in await production.channel_strategies(await library.get_channel(ch["id"]))}
    ok = lambda strat, t: production.title_ok(routes[strat], t)
    assert ok("streamer", "PLAYING GTA 6 PART 5") and not ok("chilled", "PLAYING GTA 6 PART 5")
    assert ok("chilled", "Kai Cenat Meets Ronaldo") and not ok("streamer", "Kai Cenat Meets Ronaldo")
    assert not ok("streamer", "GTA 6 Official Trailer") and not ok("chilled", "Official Trailer reaction")
    try:
        await library.api_set_routes(ch["id"], library.RoutesIn(destination_ids=[chill["id"]], filters={chill["id"]: library.RouteFilter(include="(")}))
        raise AssertionError("bad route regex accepted")
    except library.HTTPException as e:
        assert e.status_code == 400

    # a clip whose file is missing can't be approved
    if os.path.exists(p1):
        os.remove(p1)
    try:
        await library.api_patch_clip("c1", library.ClipPatch(review_status="ready"))
        raise AssertionError("approval gate let a missing file through")
    except library.HTTPException as e:
        assert e.status_code == 400
    try:
        await library.api_delete_destination(a["id"])
        raise AssertionError("destination with history must not be deletable")
    except library.HTTPException as e:
        assert e.status_code == 409


asyncio.run(db_flow())
print("test_library: all checks passed")

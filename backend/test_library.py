"""Self-check for the library/production logic. Run: .venv/bin/python test_library.py"""
import asyncio
import base64
import json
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
    clip = await library.api_set_publication("c1", b["id"], library.PublicationIn(status="failed"))  # ('scheduled' is approval-only now)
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
    # an originals-only channel (Golden Geek) never gets clips: the API refuses the route, and a route left over from before a
    # strategy switch queues no job (not the unrouted streamer fallback) and routes no clip there
    import strategies  # noqa: E402
    assert strategies.select(strategies.ORIGINALS, [{"viral_score": 10}]) == [] and strategies.ORIGINALS.approval({})
    gg = await library.api_create_destination(library.DestinationIn(name="Golden Geek", strategy="originals"))
    try:
        await library.api_set_routes(ch["id"], library.RoutesIn(destination_ids=[b["id"], gg["id"]]))
        raise AssertionError("route to an originals-only channel accepted")
    except library.HTTPException as e:
        assert e.status_code == 400
    src = await library.api_create_channel(library.ChannelIn(name="GG source", youtube_url="https://www.youtube.com/@ggsource", output_dir=tmp))
    await library._exec("INSERT INTO routes (channel_id, destination_id, include_filter, exclude_filter) VALUES (?, ?, NULL, '')", (src["id"], gg["id"]))
    assert await production.channel_strategies(await library.get_channel(src["id"])) == []
    for strat in ("streamer", "chilled"):
        pg = os.path.join(tmp, f"gg-{strat}.mp4"); open(pg, "w").close()
        await library.register_clip(clip_id=f"gg-{strat}", project_id="p1", channel_id=src["id"], abs_path=pg, thumbnail_path=None, start=0, end=60,
                                    meta=m, reason="", viral_score=8, face_count=1, layout_mode="facecam_stacked", caption_style="viral_word", strategy=strat)
        assert (await library.get_library_clip(f"gg-{strat}"))["publications"] == []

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


async def live_first():
    """Live clips take the earliest slots, newer streams first; displaced Shorts move to later slots, never off the schedule."""
    real_now = library.local_now
    library.local_now = lambda tz: datetime(2026, 11, 22, 9, 0)
    ch = await library.api_create_channel(library.ChannelIn(name="Streamer", youtube_url="https://www.youtube.com/@streamer", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_evidence = 'test fixture' WHERE id = ?", (ch["id"],))
    d = await library.api_create_destination(library.DestinationIn(name="Slots", slots="12:00,18:00"))
    for pid, kind, at in [("vod", "vod", "2026-11-21 20:00:00"), ("old", "live", "2026-11-20 17:00:00"),
                          ("new", "live", "2026-11-22 04:00:00"), ("newer", "live", "2026-11-22 05:00:00")]:
        await library._exec("INSERT INTO projects (id, youtube_url, status, kind, queued_at) VALUES (?, 'https://www.youtube.com/watch?v=ccccccccccc', 'done', ?, ?)",
                            (pid, kind, at))

    async def approve(cid, pid):
        f = os.path.join(tmp, cid + ".mp4"); open(f, "w").close()
        await library.register_clip(clip_id=cid, project_id=pid, channel_id=ch["id"], abs_path=f, thumbnail_path=None, start=0, end=60,
                                    meta=m, reason="", viral_score=8, face_count=1, layout_mode="facecam_stacked", caption_style="viral_word")
        await library._exec("INSERT INTO publications (id, clip_id, destination_id, status, updated_at) VALUES (?, ?, ?, 'not_uploaded', ?)",
                            (cid + "-pub", cid, d["id"], library.now()))
        await library._exec("UPDATE clips SET review_status = 'ready' WHERE id = ?", (cid,))
        await library._apply_review(cid, "ready")

    async def slots():
        rows = await library._rows("SELECT clip_id, scheduled_at, status, platform_video_id, approved_at FROM publications WHERE destination_id = ?", (d["id"],))
        assert all(r["status"] in ("scheduled", "published") and r["scheduled_at"] and r["approved_at"] for r in rows), rows  # nothing dropped
        assert len({r["scheduled_at"] for r in rows}) == len(rows), rows  # no two Shorts share a slot
        return {r["clip_id"]: r["scheduled_at"][5:] for r in rows}, {r["clip_id"]: r["platform_video_id"] for r in rows}

    await approve("V1", "vod"); await approve("V2", "vod")
    assert (await slots())[0] == {"V1": "11-22 12:00", "V2": "11-22 18:00"}  # VODs never bump each other
    await approve("L0", "old")
    assert (await slots())[0] == {"L0": "11-22 12:00", "V1": "11-23 12:00", "V2": "11-22 18:00"}  # live beats VOD
    await library._exec("UPDATE publications SET platform_video_id = 'yt-V2', yt_publish_at = 'x', upload_state = 'done' WHERE clip_id = 'V2'")
    await approve("N1", "new")  # newer stream: takes 12:00; L0 takes V2's 18:00; uploaded V2 moves on, keeping its video
    assert (await slots()) == ({"N1": "11-22 12:00", "L0": "11-22 18:00", "V1": "11-23 12:00", "V2": "11-23 18:00"},
                               {"N1": "", "L0": "", "V1": "", "V2": "yt-V2"}), await slots()
    await approve("N2", "new")  # same stream as N1: doesn't take N1's slot
    assert (await slots())[0] == {"N1": "11-22 12:00", "N2": "11-22 18:00", "L0": "11-23 12:00", "V1": "11-24 12:00", "V2": "11-23 18:00"}
    library.local_now = lambda tz: datetime(2026, 11, 22, 11, 55)
    await approve("N3", "newer")  # a slot 5 minutes away is locked, even for a newer stream
    assert (await slots())[0] == {"N1": "11-22 12:00", "N3": "11-22 18:00", "N2": "11-23 12:00", "L0": "11-23 18:00", "V1": "11-24 12:00", "V2": "11-24 18:00"}
    # never moved: a published row, an upload whose YouTube time we don't know, an upload whose source has no rights (the move couldn't reach YouTube)
    norights = await library.api_create_channel(library.ChannelIn(name="No Rights", youtube_url="https://www.youtube.com/@norights", output_dir=tmp))
    await library._exec("UPDATE publications SET status = 'published' WHERE clip_id = 'V1'")
    await library._exec("UPDATE publications SET platform_video_id = 'yt-L0', upload_state = 'done' WHERE clip_id = 'L0'")
    await library._exec("UPDATE clips SET channel_id = ? WHERE id = 'V2'", (norights["id"],))
    await library._exec("INSERT INTO projects (id, youtube_url, status, kind, queued_at) VALUES ('newest', 'https://www.youtube.com/watch?v=ccccccccccc', 'done', 'live', '2026-11-22 06:00:00')")
    await approve("N4", "newest")
    assert (await slots())[0] == {"N1": "11-22 12:00", "N4": "11-22 18:00", "N3": "11-23 12:00", "L0": "11-23 18:00", "V1": "11-24 12:00", "V2": "11-24 18:00",
                                  "N2": "11-25 12:00"}, await slots()
    library.local_now = real_now


asyncio.run(live_first())

# campaign-scoped rights: only the campaign's scope, only while active, fail closed on anything missing
GTA6 = r"\bgta\s*(6|vi)\b|\bgrand\s+theft\s+auto\s+(6|vi)\b"
terms = {"name": "Kai Cenat - $10,000 GTA 6 Pool", "url": "https://contentrewards.com/c/campaigns/x", "joined": True, "scope": "Kai Cenat's GTA 6 streams",
         "scope_pattern": GTA6, "platforms": ["instagram", "tiktok", "x", "youtube"], "rules": "r", "rules_checked": True, "screenshot": {"path": "p", "sha256": "s"}}
kai = {"channel_id": "kai", "channel_name": "Kai Cenat", "source_rights": "campaign", "source_rights_evidence": "url", "source_rights_terms": json.dumps(terms),
       "source_kind": "vod", "source_live_status": "was_live"}
ok = lambda **kw: library.source_rights_ok({**kai, **kw})[0]
for t in ["PLAYING GTA 6 FOR THE FIRST TIME (PART 4)", "🌴PLAYING GTA 6 FOR THE FIRST TIME🌴 (DAY 2)", "FINDING EVERY EASTER EGG IN GTA 6", "BEATING GTA VI *FINALE*"]:
    assert ok(source_title=t), t
for t in ["Kai Cenat Returns To GTA RP...", "I Took Big Smoke To McDonald’s In Real Life", "Every 2026 Streamer Award Kai Cenat Won", "GTA 5 heist", "GTA 60 fps", "", None]:
    assert not ok(source_title=t), t
assert "outside campaign" in library.source_rights_ok({**kai, "source_title": "GTA RP"})[1]
# streams only: an edited upload titled GTA 6 isn't stream footage; a live capture is
assert not ok(source_title="How I Filmed My GTA 6 Trailer", source_live_status="not_live")
assert not ok(source_title="PLAYING GTA 6", source_live_status=None) and "only covers streams" in library.source_rights_ok({**kai, "source_title": "GTA 6", "source_live_status": None})[1]
assert ok(source_title="EXPLORING GTA 6", source_kind="live", source_live_status=None)
assert library.source_rights_ok({**kai, "source_title": "edit GTA 6", "source_live_status": "not_live",
                                 "source_rights_terms": json.dumps({**terms, "streams_only": False})})[0]  # a campaign that covers uploads too
for bad in [{**terms, "joined": False}, {**terms, "rules_checked": False}, {**terms, "platforms": ["tiktok"]}, {k: v for k, v in terms.items() if k != "scope_pattern"},
            {**terms, "scope_pattern": "("}]:
    assert not ok(source_title="PLAYING GTA 6", source_rights_terms=json.dumps(bad)), bad
assert not ok(source_title="PLAYING GTA 6", source_rights_terms="") and not ok(source_title="PLAYING GTA 6", source_rights_terms="{bad")
assert library.campaign_terms({**kai, "source_title": "PLAYING GTA 6"})["name"] == terms["name"]
assert library.campaign_terms({**kai, "source_title": "GTA RP"}) is None
assert library.campaign_terms({**kai, "source_rights": "permission", "source_title": "PLAYING GTA 6"}) is None  # blanket rights: no campaign rules

# Creative Commons sources: the gate reads each video's own licence, refusing anything not recorded as CC BY
cc = {"channel_id": "cc", "channel_name": "CC gameplay", "source_rights": "cc_by", "source_rights_evidence": "per video", "source_title": "Steep gameplay"}
lic = lambda l: json.dumps({"license": l, "uploader": "joel", "uploader_url": "u", "checked_at": "t"})
assert not library.source_rights_ok(cc)[0] and "recorded: nothing" in library.source_rights_ok(cc)[1]
for bad in ["", "{bad", lic(""), lic("NA"), lic("Standard YouTube License"), json.dumps({"uploader": "joel"})]:
    assert not library.source_rights_ok({**cc, "source_license": bad})[0], bad
assert not library.source_rights_ok({**cc, "source_rights_evidence": "", "source_license": lic(library.CC_BY)})[0]  # evidence still required
assert library.source_rights_ok({**cc, "source_license": lic("Creative Commons Attribution license (reuse allowed)")})[0]
assert library.campaign_terms({**cc, "source_license": lic(library.CC_BY)}) is None



async def campaign_record():
    class Req:
        scope = {"oc_principal": "ui"}
    ch = await library.api_create_channel(library.ChannelIn(name="Kai Campaign", youtube_url="https://www.youtube.com/@kaicampaign", output_dir=tmp))
    png = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 64).decode()
    good = library.CampaignIn(name=terms["name"], url=terms["url"], joined=True, scope=terms["scope"], scope_pattern=GTA6,
                              platforms=["youtube", "tiktok", "instagram", "x"], rules="Clip Kai Cenat's GTA 6 streams", rules_checked=True, screenshot=png)
    for bad, word in [({"screenshot": ""}, "screenshot"), ({"screenshot": "data:image/png;base64,AAAA"}, "PNG"), ({"scope_pattern": "("}, "regex"),
                      ({"scope_pattern": ".*"}, "not everything"), ({"platforms": ["myspace"]}, "platforms"), ({"url": "ftp://x"}, "https"), ({"rules": " "}, "rules")]:
        try:
            await library.api_set_rights(ch["id"], library.RightsIn(usage_rights="campaign", campaign=good.model_copy(update=bad)), Req())
            raise AssertionError(f"accepted {bad}")
        except library.HTTPException as e:
            assert e.status_code == 400 and word in e.detail, (bad, e.detail)
    try:
        await library.api_set_rights(ch["id"], library.RightsIn(usage_rights="campaign"), Req())
        raise AssertionError("campaign without details accepted")
    except library.HTTPException as e:
        assert e.status_code == 400
    saved = await library.api_set_rights(ch["id"], library.RightsIn(usage_rights="campaign", campaign=good), Req())
    t = json.loads(saved["usage_rights_terms"])
    assert saved["usage_rights"] == "campaign" and terms["url"] in saved["usage_rights_evidence"] and t["screenshot"]["sha256"][:12] in saved["usage_rights_evidence"]
    assert os.path.exists(os.path.join(library.ROOT, t["screenshot"]["path"])) and t["platforms"] == ["instagram", "tiktok", "x", "youtube"]
    os.remove(os.path.join(library.ROOT, t["screenshot"]["path"]))
    again = await library.api_set_rights(ch["id"], library.RightsIn(usage_rights="campaign", campaign=good.model_copy(update={"screenshot": "", "joined": False})), Req())
    assert json.loads(again["usage_rights_terms"])["screenshot"] == t["screenshot"]  # re-saving keeps the screenshot on file
    blanket = await library.api_set_rights(ch["id"], library.RightsIn(usage_rights="permission", evidence="email"), Req())
    assert blanket["usage_rights_terms"] == ""  # switching away drops the campaign terms


asyncio.run(campaign_record())


async def verdicts():
    """Approve recommended offers only clips a review approved, unchanged since, passing every check; a reject rejects."""
    ch = await library.api_create_channel(library.ChannelIn(name="Verdict Streamer", youtube_url="https://www.youtube.com/@verdicts", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_evidence = 'test fixture' WHERE id = ?", (ch["id"],))
    good = {**m, "title": "Verdict Streamer loses it", "hook": "he did not see that", "hashtags": ["#VerdictStreamer", "#GTA6", "#Shorts"]}
    for cid in ("va", "vb", "vc"):
        f = os.path.join(tmp, cid + ".mp4"); open(f, "w").write(cid)
        await library.register_clip(clip_id=cid, project_id="p1", channel_id=ch["id"], abs_path=f, thumbnail_path=None, start=0, end=60,
                                    meta=good, reason="", viral_score=8, face_count=1, layout_mode="facecam_stacked", caption_style="viral_word")
    rec = lambda c: (c["recommended"], c["review_verdict"] and c["review_verdict"]["current"])
    c = await library.record_verdict("va", "approve", ["strong moment"], "test")
    assert c["approval_problems"] == [] and rec(c) == (True, True), (c["approval_problems"], rec(c))
    await library._exec("UPDATE clips SET title = 'Verdict Streamer loses it again' WHERE id = 'va'")  # edited after review
    assert rec(await library.get_library_clip("va")) == (False, False)
    c = await library.record_verdict("va", "approve", ["re-reviewed"], "test")
    assert rec(c) == (True, True)
    open(c["abs_path"], "a").write("re-rendered")  # file changed after review
    assert rec(await library.get_library_clip("va")) == (False, False)
    c = await library.record_verdict("vb", "reject", ["weak"], "test")
    assert c["review_status"] == "rejected" and not c["recommended"]
    await library._exec("UPDATE clips SET hook = NULL WHERE id = 'vc'")  # fails an approval check
    c = await library.record_verdict("vc", "approve", ["looked fine"], "test")
    assert not c["recommended"] and c["approval_problems"]
    await library._exec("UPDATE channels SET usage_rights = 'none' WHERE id = ?", (ch["id"],))  # rights withdrawn
    c = await library.record_verdict("va", "approve", ["again"], "test")
    assert not c["recommended"]
    try:
        await library.record_verdict("va", "maybe", ["x"], "test")
        raise AssertionError("bad verdict accepted")
    except ValueError:
        pass


async def audience():
    """Where audience data exists it gates Approve recommended; where there is none, the clip isn't held back for it."""
    ch = await library.api_create_channel(library.ChannelIn(name="Heat Streamer", youtube_url="https://www.youtube.com/@heat", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'permission', usage_rights_evidence = 'test fixture' WHERE id = ?", (ch["id"],))
    await library._exec("INSERT INTO projects (id, youtube_url, title, status, video_id) VALUES ('ph', 'https://www.youtube.com/watch?v=hhhhhhhhhhh', 'stream', 'done', 'hhhhhhhhhhh')")
    os.makedirs(os.path.join(tmp, "heatmaps"), exist_ok=True)
    json.dump([{"start": i * 100, "end": (i + 1) * 100, "value": v} for i, v in enumerate([.1, .2, .9, .3, .1, 1.0, .2, .1])],
              open(os.path.join(tmp, "heatmaps", "hhhhhhhhhhh.json"), "w"))
    good = {**m, "title": "Heat Streamer loses it", "hook": "he did not see that", "hashtags": ["#HeatStreamer", "#GTA6", "#Shorts"]}
    for cid, start, pid in (("hot", 510, "ph"), ("cold", 10, "ph"), ("nodata", 0, "p1")):
        f = os.path.join(tmp, cid + ".mp4"); open(f, "w").write(cid)
        await library.register_clip(clip_id=cid, project_id=pid, channel_id=ch["id"], abs_path=f, thumbnail_path=None, start=start, end=start + 40,
                                    meta=good, reason="", viral_score=8, face_count=1, layout_mode="facecam_stacked", caption_style="viral_word")
    hot, cold, nodata = [await library.record_verdict(c, "approve", ["looks good"], "test") for c in ("hot", "cold", "nodata")]
    assert hot["engagement"]["ok"] and hot["recommended"], (hot["approval_problems"], library.source_rights_ok(hot))
    assert cold["engagement"] and not cold["engagement"]["ok"] and not cold["recommended"], cold["engagement"]
    assert nodata["engagement"] is None and nodata["recommended"]


asyncio.run(verdicts())
asyncio.run(audience())


async def cc_discovery():
    """A cc_by search source queues only videos whose own licence reads CC BY, and the clip carries that licence to the gate."""
    url = "https://www.youtube.com/results?search_query=cinematic+gameplay&sp=EgIwAQ%3D%3D"
    src = await library.api_create_channel(library.ChannelIn(name="CC gameplay", youtube_url=url, output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'cc_by', usage_rights_evidence = 'per video', max_videos_per_run = 5 WHERE id = ?", (src["id"],))
    chill = await library.api_create_destination(library.DestinationIn(name="Chill CC", strategy="chilled"))
    await library.api_set_routes(src["id"], library.RoutesIn(destination_ids=[chill["id"]], filters={chill["id"]: library.RouteFilter(include=".")}))
    vids = [{"id": i, "duration": d, "live_status": "not_live", "title": f"video {i}"} for i, d in
            [("ccvideo0001", 600), ("stdvideo001", 600), ("unreadable1", 600), ("toolong0001", 6 * 3600), ("tooshort001", 60)]]
    lic = {"ccvideo0001": {"license": "Creative Commons Attribution license (reuse allowed)", "uploader": "joel", "uploader_url": "u", "checked_at": "t"},
           "stdvideo001": {"license": "", "uploader": "someone", "uploader_url": "u", "checked_at": "t"},
           "unreadable1": {"license": "", "unreadable": True, "uploader": "", "uploader_url": "", "checked_at": "t"}}
    seen = []
    production.list_search_videos = lambda u, limit=30: vids if u == url else []
    production.list_channel_videos = lambda u, limit=30: []
    production.video_license = lambda v: seen.append(v) or lic[v]
    production._keep_awake = lambda on: None
    async def no_ref(force=False): return {}
    production.refresh_reference = no_ref
    run = await production.start_run("manual")
    assert sorted(seen) == ["ccvideo0001", "stdvideo001", "unreadable1"], seen  # the length cap applies before any lookup
    assert any("stdvideo001 (licence: standard)" in n for n in run["summary"]) and any("unreadable1 (licence unreadable)" in n for n in run["summary"]), run
    projs = await library._rows("SELECT id, video_id, source_license FROM projects WHERE channel_id = ?", (src["id"],))
    assert [p["video_id"] for p in projs] == ["ccvideo0001"], projs
    f = os.path.join(tmp, "cc.mp4"); open(f, "w").close()
    await library.register_clip(clip_id="CC1", project_id=projs[0]["id"], channel_id=src["id"], abs_path=f, thumbnail_path=None, start=0, end=30,
                                meta=m, reason="", viral_score=8, face_count=0, layout_mode="blur_fit", caption_style="moment", strategy="chilled")
    clip = await library.get_library_clip("CC1")
    assert json.loads(clip["source_license"])["uploader"] == "joel" and library.source_rights_ok(clip) == (True, ""), clip.get("source_license")


asyncio.run(cc_discovery())

async def cleanup():
    """delete_clips never touches a clip that reached a platform or feeds an original; purge_rejected waits 30 days from the rejection."""
    import originals  # noqa: E402
    await originals.init_schema()
    old = "2026-01-01 10:00:00"
    for cid in ("D-plain", "D-live", "D-petal", "D-oldrej", "D-newrej"):
        f = os.path.join(tmp, f"{cid}.mp4"); open(f, "w").close(); open(f[:-4] + ".jpg", "w").close()
        await library.register_clip(clip_id=cid, project_id="p1", channel_id=None, abs_path=f, thumbnail_path=f[:-4] + ".jpg", start=0, end=30,
                                    meta=m, reason="", viral_score=5, face_count=0, layout_mode="blur_fit", caption_style="none")
        await library._exec("UPDATE clips SET created_at = ?, updated_at = ? WHERE id = ?", (old, old, cid))
    dest = await library.api_create_destination(library.DestinationIn(name="Cleanup dest"))
    await library.api_set_publication("D-live", dest["id"], library.PublicationIn(status="uploaded"))
    await library._exec("INSERT INTO original_assets (id, content_id, status, manifest, created_at, updated_at) VALUES ('oa', 'oa', 'stored', ?, ?, ?)",
                        (json.dumps({"rights": {"assets": [{"refId": "petal:D-petal"}]}}), old, old))
    await library._exec("UPDATE clips SET review_status = 'rejected' WHERE id IN ('D-oldrej', 'D-newrej', 'D-live', 'D-petal')")
    await library._exec("UPDATE clips SET updated_at = ? WHERE id = 'D-newrej'", (library.now(),))  # created long ago, rejected today
    gone = await library.purge_rejected()
    assert gone == ["D-oldrej"], gone  # D-live reached a platform, D-petal feeds an original, D-newrej was rejected today
    assert not os.path.exists(os.path.join(tmp, "D-oldrej.mp4")) and not os.path.exists(os.path.join(tmp, "D-oldrej.jpg"))
    gone = await library.delete_clips("c.id LIKE 'D-%'")
    assert sorted(gone) == ["D-newrej", "D-plain"], gone
    left = [r["id"] for r in await library._rows("SELECT id FROM clips WHERE id LIKE 'D-%' ORDER BY id")]
    assert left == ["D-live", "D-petal"] and os.path.exists(os.path.join(tmp, "D-live.mp4")), left
    assert not await library._rows("SELECT 1 FROM publications WHERE clip_id IN ('D-plain', 'D-oldrej', 'D-newrej')")


asyncio.run(cleanup())
print("test_library: all checks passed")

"""Expressive effects and live-capture windows. Run: .venv/bin/python test_effects.py"""
import asyncio
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database  # noqa: E402
import effects  # noqa: E402
import library  # noqa: E402
import production  # noqa: E402
import render  # noqa: E402

# --- validate: tone decides what's allowed, nothing in the hook, spaced out, capped, one freeze
plan = [{"t": 0.5, "type": "sfx", "name": "boing"},           # inside the hook: dropped
        {"t": 3.0, "type": "sfx", "name": "boing"},
        {"t": 4.0, "type": "emoji", "name": "😭"},             # 1s after the last: too close
        {"t": 6.0, "type": "freeze", "d": 3},                  # clamped to 0.9s
        {"t": 9.0, "type": "freeze"},                          # second freeze: dropped
        {"t": 12.0, "type": "zoom"},
        {"t": 15.0, "type": "emoji", "name": "💀"}]            # over the cap of 3
v = effects.validate(plan, "unexpected", 20)
assert [(e["t"], e["type"]) for e in v] == [(3.0, "sfx"), (6.0, "freeze"), (12.0, "zoom")], v
assert v[1]["d"] == 0.9
assert effects.validate(plan, "atmospheric", 20) == []                       # quiet moments stay clean
assert [e["type"] for e in effects.validate(plan, "cinematic", 20)] == ["zoom"]
assert effects.validate([{"t": 19.8, "type": "zoom"}, {"t": "x"}, "junk"], None, 20) == []  # past the end / malformed
assert effects.parse('sure: [{"t": 3, "type": "sfx", "name": "bonk"}]') == [{"t": 3, "type": "sfx", "name": "bonk"}]
assert effects.parse("no idea") == []
cap = effects.validate([{"t": 3, "type": "caption", "name": "speechless!"}, {"t": 6, "type": "caption", "name": "he cannot believe what he sees"}], "unexpected", 20)
assert cap == [{"t": 3.0, "type": "caption", "name": "*SPEECHLESS*", "d": 1.2}], cap   # a sentence is not an action caption
assert effects.validate([{"t": 3, "type": "caption", "name": "stares"}], "atmospheric", 20) == []
assert asyncio.run(effects.plan("atmospheric", "", [], [], 20)) == []        # no model call when nothing is allowed

# --- freezes split the kept ranges and push later output times back
keep = [(0.0, 5.0), (6.0, 12.0)]
fr = [{"t": 8.0, "d": 0.5}]
assert render.pieces_of(keep, fr) == [("range", 0.0, 5.0), ("range", 6.0, 8.0), ("freeze", 8.0, 0.5), ("range", 8.0, 12.0)]
assert render.shift_for_freezes(3.0, keep, fr) == 3.0 and render.shift_for_freezes(9.0, keep, fr) == 9.5

# --- a stalled live check counts as "not live this poll" instead of failing the watcher
real_ytdlp = production._ytdlp
production._ytdlp = lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("yt-dlp", 60))
assert production.current_live("https://www.youtube.com/channel/UCx") is None
production._ytdlp = real_ytdlp

# --- live capture: first capture takes live_minutes, later ones only the stretch since, never while one is waiting
captured = []
production.current_live = lambda url: {"id": "LIVE1234567", "title": "PLAYING GTA 6 PART 6"}
production.capture_live = lambda vid, minutes, out: (captured.append(minutes), open(out, "wb").close())


async def live_flow():
    await database.init_db()
    await library.init_schema()
    ch = {"id": "ch1", "name": "Kai Cenat", "youtube_url": "https://www.youtube.com/@kai", "live_minutes": 30}
    routes = [{"strategy": "streamer", "include": None, "exclude": ""}]
    production.title_ok = lambda r, t: True
    assert await production.capture_channel_live(ch, routes, None) == 1 and captured == [30]
    assert await production.capture_channel_live(ch, routes, None) == 0 and captured == [30]  # first job still queued
    await library._exec("UPDATE projects SET status = 'done'")
    production._live_last["LIVE1234567"] = datetime.now() - timedelta(minutes=16)
    assert await production.capture_channel_live(ch, routes, None) == 1 and captured == [30, 17]
    production._live_last["LIVE1234567"] = datetime.now() - timedelta(minutes=1)
    await library._exec("UPDATE projects SET status = 'done'")
    await production.capture_channel_live(ch, routes, None)
    assert captured[-1] == 5  # never a capture too short to hold a clip
    rows = await library._rows("SELECT kind, title FROM projects ORDER BY queued_at")
    assert all(r["kind"] == "live" for r in rows) and "last 17 min" in rows[1]["title"], rows

asyncio.run(live_flow())

# --- banner: the hook stays for the whole clip, dark-on-white on the seam; the plain hook still leaves after 1.5s
import copywriter  # noqa: E402
vf, f = copywriter.hook_drawtext("he took the cop car", banner=True)
assert "enable=" not in vf and "fontcolor=black" in vf and "y=810-text_h/2" in vf, vf
cmd = " ".join(render.build_command("in.mp4", 0, 20, 30, "null", None, vf, [(0.0, 20.0)], [], "libx264", "o.mp4", [], 1.2))
assert "overlay=0:0:enable='lt(t,1.20)'" in cmd and "enable='gte(t,1.20)'" in cmd, cmd  # face first, banner as it splits
os.remove(f)
vf, f = copywriter.hook_drawtext("he took the cop car")
assert "between(t,0,1.5)" in vf
os.remove(f)
print("test_effects: all checks passed")

# --- music risk: mostly non-speech audio is a high warning that blocks approval on both channels until acknowledged
import strategies  # noqa: E402
w = strategies.source_warnings("PLAYING GTA 6 PART 4", "Mostly gameplay audio: ...")
assert w and w[0]["level"] == "high" and "Content ID" in w[0]["message"]
assert strategies.source_warnings("PLAYING GTA 6 PART 4", None) == []
clip = {"file_exists": True, "duration": 20, "hook": "he did not see that", "layout_mode": "facecam_stacked", "title": "Kai Cenat Panics In GTA 6",
        "hashtags": ["#KaiCenat", "#GTA6"], "channel_name": "Kai Cenat", "source_title": "PLAYING GTA 6", "warnings": w}
assert any("possible music" in p for p in strategies.streamer_rules(clip))
assert strategies.streamer_rules({**clip, "risk_ack": True}) == []
chill = {**clip, "strategy": "chilled", "title": "the calm before he floors it", "moment_score": 8.0}
assert any("copyright risk" in p for p in strategies.chilled_rules(chill))
print("test_effects: music-risk checks passed")

# --- an effect planned inside a stretch that dead-air removal cut moves to the nearest kept moment (or is dropped)
k = [(0.0, 5.0), (6.2, 10.0)]
assert render.snap_into(3.0, k) == 3.0 and render.snap_into(5.5, k) == 4.95 and render.snap_into(6.0, k) == 6.2
assert render.snap_into(20.0, k) is None
print("test_effects: snap checks passed")

# --- captions must quote speech at that moment when a transcript is given (the model can't see the video)
said = [{"start": 2.5, "end": 4.0, "text": "oh no no help me"}]
assert effects.validate([{"t": 3, "type": "caption", "name": "help me"}], "unexpected", 20, lines=said)[0]["name"] == "*HELP ME*"
assert effects.validate([{"t": 3, "type": "caption", "name": "walks away"}], "unexpected", 20, lines=said) == []
assert effects.validate([{"t": 12, "type": "caption", "name": "help me"}], "unexpected", 20, lines=said) == []  # not said then
print("test_effects: caption grounding checks passed")

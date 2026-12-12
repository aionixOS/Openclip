"""Asset library rights and selection. Run: .venv/bin/python test_assetlib.py"""
import hashlib
import json
import os

import assetlib
import effects

items = assetlib.load()
packs = {p["slug"]: p for p in json.load(open(os.path.join(assetlib.LIB, "proof", "packs.json")))}

# --- every usable asset has a licence and a source; CC0 sounds carry their proof page and the archive's hash
assert len(items) >= 250, len(items)
for a in items:
    assert a["license"]["name"] and a["source"], a["id"]
    assert set(a["categories"]) <= set(assetlib.CATEGORIES), a["id"]
    assert a["tone"] in assetlib.TONE_MOMENTS and 1 <= a["intensity"] <= 3, a["id"]
    assert a["use_when"] and a["avoid_when"], a["id"]
    if a["license"]["name"].startswith("CC0"):
        assert os.path.exists(os.path.join(assetlib.ASSETS, a["source"]["proof_page"])), a["id"]
        assert "CC0" in a["source"]["license_field"], a["id"]
        assert not a["license"]["attribution_required"]
for p in packs.values():  # the archives on disk are the ones whose hash was recorded at download
    for f in p.get("files", []):
        assert hashlib.sha256(open(os.path.join(assetlib.LIB, f["file"]), "rb").read()).hexdigest() == f["sha256"], f["file"]
assert not [a for a in items if any(w in a["id"] for w in ("bruh", "kill-him", "kill-her", "kill-it", "war-"))]  # left out on purpose
ui = [a for a in items if a["id"].startswith("uisfx-")]
assert all(a["source"]["proof_page"] == "library/proof/uisfx.html" for a in ui), ui[:1]  # merged uisfx cues carry its CC0 proof
assert len(ui) >= len(assetlib.UISFX_STYLES) * len(assetlib.UISFX_CUES), len(ui)  # every mapped style x cue group is catalogued
pw = [a for a in items if "pairs_with" in a]  # optional transition pairings: known names, sounds only, every transition covered
assert all(a["kind"] == "sfx" and a["pairs_with"] and set(a["pairs_with"]) <= set(assetlib.TRANSITIONS) for a in pw), pw[:1]
assert {x for a in pw for x in a["pairs_with"]} == set(assetlib.TRANSITIONS)
assert not [s for s in range(100) if "pairs_with" in (assetlib.pick("transition", ("sfx",), {"subtle"}, 1, set(), f"s{s}") or {})]  # reserved

# --- pick: situation, tone and intensity cap respected; recent assets skipped; same seed, same pick
a = assetlib.pick("fail", ("sfx",), {"meme"}, 2, set(), "s1")
assert a and "fail" in a["categories"] and a["tone"] == "meme" and a["intensity"] <= 2
assert assetlib.pick("fail", ("sfx",), {"meme"}, 2, set(), "s1")["id"] == a["id"]
b = assetlib.pick("fail", ("sfx",), {"meme"}, 2, {a["id"]}, "s1")
assert b and b["id"] != a["id"]
assert all(x["tone"] == "cinematic" for x in assetlib.find("epic", "sfx", {"cinematic"}))

# --- identities: cinematic Chilled moments never get meme sounds; aura gets cinematic only; streamer allows voice
plan = [{"t": 3, "type": "sfx", "situation": "fail", "intensity": 2}, {"t": 6, "type": "sfx", "situation": "epic", "intensity": 3}]
assert effects.validate(plan, "cinematic", 20, "chilled") == []
aura = effects.validate(plan, "aura", 20, "chilled")
assert aura and all(next(x for x in items if x["id"] == e["asset"])["tone"] == "cinematic" for e in aura), aura
v = effects.validate([{"t": 3, "type": "voice", "situation": "fail"}], None, 20, "streamer", [{"start": 2.5, "end": 3.4, "text": "no"}])
assert v and v[0]["t"] >= 3.4 and next(x for x in items if x["id"] == v[0]["asset"])["kind"] == "voice", v  # moved off the speech
assert effects.validate([{"t": 3, "type": "voice", "situation": "fail"}], None, 20, "streamer", [{"start": 2, "end": 9, "text": "long line"}]) == []
two = effects.validate([{"t": 3, "type": "voice", "situation": "fail"}, {"t": 8, "type": "voice", "situation": "victory"}], None, 20, "streamer")
assert len(two) == 1  # at most one announcer line
pair = effects.validate([{"t": 3, "type": "sfx", "situation": "fail"}, {"t": 3.2, "type": "emoji", "name": "💀"}], "unexpected", 20)
assert [e["type"] for e in pair] == ["sfx", "emoji"]  # a sound and a sticker on one beat
rec = effects.validate([{"t": 3, "type": "emoji", "name": "💀", "situation": "fail"}], "unexpected", 20, recent={"emoji:💀"})
assert rec and rec[0]["name"] != "💀", rec  # a sticker used lately is swapped for another that fits
assert effects.validate([{"t": 3, "type": "emoji", "name": "😂"}], "aura", 20) == []  # no laughing faces on aura

# --- parse: the new object answer and the old bare list
assert effects.parse('x {"situation": "fail", "effects": [{"t": 3}]} y')["effects"] == [{"t": 3}]
assert effects.parse('[{"t": 3}]') == [{"t": 3}]

# --- sticker animation frames exist and pop in small
pat = effects.sticker_frames("💀", 30, 1.2)
from PIL import Image  # noqa: E402
f0, f10 = Image.open(pat % 0), Image.open(pat % 10)
assert f0.getbbox()[2] - f0.getbbox()[0] < f10.getbbox()[2] - f10.getbbox()[0]
print("test_assetlib: all checks passed")

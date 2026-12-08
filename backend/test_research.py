"""
research.py: merging a channel's launch and trend libraries into one index, the stage default, id format and channel list.
Run: .venv/bin/python test_research.py
"""
import asyncio
import json
import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "test.db")
os.environ["TMP_DIR"] = tmp
os.environ["LIBRARY_DIR"] = tmp
os.environ["OPENCLIP_SECRETS_DIR"] = os.path.join(tmp, "secrets")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import database  # noqa: E402
import library  # noqa: E402
import research  # noqa: E402
import settings as settings_mod  # noqa: E402

TRENDS, LAUNCHES = os.path.join(tmp, "trends"), os.path.join(tmp, "launches")


def write(root, channel, name, data):
    os.makedirs(os.path.join(root, channel), exist_ok=True)
    with open(os.path.join(root, channel, name), "w") as f:
        json.dump(data, f)


async def main():
    await database.init_db()
    await library.init_schema()
    okapi = await library.api_create_destination(library.DestinationIn(name="Okapi Gamer"))
    chilled = await library.api_create_destination(library.DestinationIn(name="Chilled Clips"))
    geeks = await library.api_create_destination(library.DestinationIn(name="Golden Geeks"))
    geeks_ig = await library.api_create_destination(library.DestinationIn(name="goldengeekofficial", platform="instagram"))
    await settings_mod.set_setting("trend_library_dir", TRENDS)
    await settings_mod.set_setting("launch_library_dir", LAUNCHES)

    write(LAUNCHES, "golden-geek", "launches.json", {"channel": "golden-geek", "updated": "2026-12-08", "keep": 20, "launches": [
        {"key": "https://a.example/x", "url": "https://a.example/x?ref=hn", "title": "A", "one_liner": "a", "kind": "paper", "stage": "claim_checked"},
        {"key": "https://b.example/", "url": "https://b.example/", "title": "B", "one_liner": "b", "kind": "social"},  # no stage yet
        {"key": "https://c.example/", "url": "https://c.example/", "title": "C", "kind": "blog", "stage": "verified"},  # not a known stage
    ]})
    write(TRENDS, "golden-geek", "trends.json", {"labels": {"hooks": "Exquisite petals", "memes": "Funny petals"}, "updated": "2026-12-01",
                                                 "hooks": [{"code": "H1", "url": "https://www.instagram.com/reel/H1/", "formula": "f", "opening": "o", "shares": "1K", "likes": None}],
                                                 "memes": [{"code": "M1", "url": "https://www.instagram.com/reel/M1/", "format": "fm", "why_it_works": "w"}]})
    write(TRENDS, "okapi-gamer", "trends.json", {"hooks": [{"code": "H2", "url": "u", "formula": "f", "opening": "o"}], "memes": []})
    os.makedirs(os.path.join(TRENDS, "Not_A_Slug"))
    os.makedirs(os.path.join(TRENDS, "golden"))  # a shorter prefix of golden-geek: the longer folder keeps its upload channels

    # both libraries merged: launches, then hooks, then memes; ids are type:key and type:code
    gg = await research.api_channel("golden-geek")
    assert [i["id"] for i in gg["items"]] == ["launch:https://a.example/x", "launch:https://b.example/", "launch:https://c.example/", "hook:H1", "meme:M1"], gg
    a, b, c, h, m = gg["items"]
    assert a["type"] == "launch" and a["summary"] == "a" and a["url"] == "https://a.example/x?ref=hn" and "stage" not in a and "kind" not in a
    # stage: as written when known; missing or unknown reads as lead, never as verified
    assert [i["credibility"] for i in (a, b, c)] == [{"stage": "claim_checked", "source_type": "paper"}, {"stage": "lead", "source_type": "social"},
                                                    {"stage": "lead", "source_type": "unknown"}]
    # Instagram samples: no stage, their own fields kept
    assert h["credibility"] == m["credibility"] == {"stage": None, "source_type": "instagram_sample"}
    assert (h["type"], h["title"], h["summary"], h["formula"]) == ("hook", "f", "o", "f") and h["traction"].startswith("1K shares, not shown likes")
    assert (m["title"], m["summary"]) == ("fm", "w")
    assert gg["libraries"]["launches"]["updated"] == "2026-12-08" and gg["libraries"]["trends"]["labels"]["hooks"] == "Exquisite petals"

    # no launch library: null, not an empty one; the trend items still come through
    ok = await research.api_channel("okapi-gamer")
    assert ok["libraries"]["launches"] is None and [i["id"] for i in ok["items"]] == ["hook:H2"], ok

    # a library caught mid-write counts as missing rather than failing the request
    with open(os.path.join(TRENDS, "okapi-gamer", "trends.json"), "w") as f:
        f.write('{"hooks": [')
    for bad, code in (("okapi-gamer", 404), ("nobody", 404), ("..", 400), ("Not_A_Slug", 400), ("golden-geek/../..", 400)):
        try:
            await research.api_channel(bad)
            raise AssertionError(f"{bad} served")
        except library.HTTPException as e:
            assert e.status_code == code, (bad, e.status_code, e.detail)

    # channels: every library folder (either kind) with the upload channels whose name starts with it, named by the exact match;
    # unmatched upload channels after, channel null
    assert await research.api_channels() == [
        {"channel": "golden", "name": "Golden", "destination_ids": [], "launches": False, "trends": False},
        {"channel": "golden-geek", "name": "Golden Geeks", "destination_ids": [geeks["id"], geeks_ig["id"]], "launches": True, "trends": True},
        {"channel": "okapi-gamer", "name": "Okapi Gamer", "destination_ids": [okapi["id"]], "launches": False, "trends": True},
        {"channel": None, "name": "Chilled Clips", "destination_ids": [chilled["id"]], "launches": False, "trends": False}], await research.api_channels()

    # nothing here wrote into the libraries
    assert sorted(os.listdir(os.path.join(LAUNCHES, "golden-geek"))) == ["launches.json"]

    print("test_research: all checks passed")


asyncio.run(main())

"""
Self-check for petal rows in a delivery's rights report (refId "petal:<clip id>"): Content Garden checks each against its own
Channels page record, live, at ingest, approval and upload, for the platform the publication goes to. The sender's word is not enough.
Everything runs against temp dirs; no network (the Graph API is replaced by a function that fails the test if called).
Run: .venv/bin/python test_petal_rights.py
"""
import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid

tmp = tempfile.mkdtemp()
for k, v in (("DB_PATH", "test.db"), ("TMP_DIR", "tmp"), ("LIBRARY_DIR", "lib"), ("OPENCLIP_SECRETS_DIR", "secrets")):
    os.environ[k] = os.path.join(tmp, v)
os.makedirs(os.path.join(tmp, "tmp"))
for k in ("OPENCLIP_DEV", "OPENCLIP_DOCS", "OPENCLIP_ORIGINALS_DIR"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
import database  # noqa: E402
import instagram  # noqa: E402
import library  # noqa: E402
import originals  # noqa: E402
import security  # noqa: E402

assert database.DB_PATH.startswith(tmp)
security.ensure_tokens()
TOK = security.read_tokens()
client = TestClient(api.app, base_url="http://127.0.0.1:8000", follow_redirects=False)  # no lifespan: nothing starts uploading
r = client.get("/auth/login", params={"t": security.mint_nonce()})
SESSION = re.match(r"oc_session=([^;]+)", r.headers["set-cookie"]).group(1)
client.cookies.clear()
browser = {"cookie": f"oc_session={SESSION}", "origin": "http://localhost:3300", "x-openclip-csrf": "1"}
cs = {"Authorization": f"Bearer {TOK['creative-studio']}"}
run = asyncio.run
run(database.init_db())
run(library.init_schema())
run(originals.init_schema())


def no_graph(*a):
    raise AssertionError(f"nothing may be posted: {a}")


instagram.graph_call = no_graph

# --- fixtures: Kai's campaign covers Instagram only, scoped to GTA 6 streams; another channel has no rights recorded
TERMS = {"name": "Kai Cenat Content Rewards", "url": "https://contentrewards.com/c/x", "joined": True, "rules_checked": True,
         "scope": "Kai Cenat's GTA 6 streams", "scope_pattern": r"\bgta\s*(6|vi)\b", "platforms": ["instagram"], "rules": "r"}


async def seed():
    meta = library.complete_metadata({"title": "Kai in GTA 6", "reason": "r", "hashtags": ["GTA6"], "tags": []}, "Kai Cenat")
    kai = await library.api_create_channel(library.ChannelIn(name="Kai Cenat", youtube_url="https://www.youtube.com/@kaicenat", output_dir=tmp))
    other = await library.api_create_channel(library.ChannelIn(name="Nobody", youtube_url="https://www.youtube.com/@nobody", output_dir=tmp))
    await library._exec("UPDATE channels SET usage_rights = 'campaign', usage_rights_evidence = 'campaign page + screenshot', usage_rights_terms = ? WHERE id = ?",
                        (json.dumps(TERMS), kai["id"]))
    await library._exec("INSERT INTO projects (id, youtube_url, title, status, kind) VALUES ('s1', 'https://www.youtube.com/watch?v=aaaaaaaaaaa', 'PLAYING GTA 6 (DAY 2)', 'done', 'live')")
    for cid, ch in (("good", kai["id"]), ("norights", other["id"]), ("nope", kai["id"])):
        await library.register_clip(clip_id=cid, project_id="s1", channel_id=ch, abs_path=os.path.join(tmp, f"{cid}.mp4"), thumbnail_path=None,
                                    start=0, end=30, meta=meta, reason="", viral_score=8, face_count=1, layout_mode=None, caption_style=None)
    await library._exec("UPDATE clips SET review_status = 'rejected' WHERE id = 'nope'")
    dests = {}
    for name, platform in (("Okapi Gamer", "instagram"), ("Okapi YT", "youtube")):
        dests[platform] = (await library.api_create_destination(library.DestinationIn(name=name, platform=platform)))["id"]
        await library._exec("UPDATE destinations SET allow_original = 1, monetised = 0 WHERE id = ?", (dests[platform],))
    return dests


D = run(seed())
IG, YT = D["instagram"], D["youtube"]
kai_terms = lambda **kw: run(library._exec("UPDATE channels SET usage_rights_terms = ? WHERE name = 'Kai Cenat'", (json.dumps({**TERMS, **kw}),)))


def manifest(refs: list[str], dest: str, commercial: bool = False) -> dict:
    data = os.urandom(50_000)  # a new contentId each time
    path = os.path.join(tmp, f"{uuid.uuid4()}.mp4")
    open(path, "wb").write(data)
    sha = hashlib.sha256(data).hexdigest()
    return {
        "v": 1, "contentId": f"sha256:{sha}",
        "source": {"app": "creative-studio", "appVersion": "v", "projectUid": str(uuid.uuid4()), "project": "okapi", "doc": "reel",
                   "docVersion": 1, "docSha256": "a" * 64, "exportJson": "/tmp/reel.json"},
        "file": {"path": path, "sha256": sha, "bytes": len(data), "durationS": 30, "width": 1080, "height": 1920, "fps": 30, "lufs": -14, "truePeak": -1},
        "thumbnail": None,
        "copy": {"title": "Kai in GTA 6", "description": "d", "caption": "c", "hashtags": ["#GTA6"], "tags": [], "hook": "h", "hookFormula": None},
        "rights": {"publishable": True, "commercial": commercial, "reasons": [], "attribution": [], "syntheticMedia": False,
                   "assets": [{"use": "footage", "verdict": "permitted", "source": "reference", "refId": ref, "rights": "campaign"} for ref in refs]},
        "targets": [{"destinationId": dest, "privacy": "public", "publishAt": None}],
    }


ingest = lambda m: client.post("/api/v1/ingest", json=m, headers=cs)
approve = lambda pid: client.post(f"/api/originals/{pid}/approve", headers=browser)
pub = lambda pid: run(library._rows("SELECT status, error FROM original_publications WHERE id = ?", (pid,)))[0]
assets = lambda: run(library._rows("SELECT COUNT(*) AS n FROM original_assets"))[0]["n"]

# --- the function itself: platform is required, never defaulted to youtube
rights = lambda *refs: {"assets": [{"refId": r} for r in refs]}
assert run(originals.petal_problems(rights("petal:good"), "instagram")) == []
assert "doesn't cover YouTube" in run(originals.petal_problems(rights("petal:good"), "youtube"))[0]
for p in (None, "", "threads", "tiktok"):
    assert "petals can only go to Instagram or YouTube" in run(originals.petal_problems(rights("petal:good"), p))[0], p
assert "no such clip" in run(originals.petal_problems(rights("petal:missing"), "instagram"))[0]
assert "was rejected" in run(originals.petal_problems(rights("petal:nope"), "instagram"))[0]
assert run(originals.petal_problems(rights("", "clip:good", "PETAL:x", None), "threads")) == []  # not a petal row: untouched

# --- commercial comes from the recorded rights type: a paid campaign, a licence or our own content only
assert all(library.rights_commercial(x) for x in ("campaign", "licensed", "own"))
assert not any(library.rights_commercial(x) for x in ("cc_by", "permission", "none", None))

# --- GET /api/v1/petals: what Creative Studio may cut from, for a destination (ui and creative-studio only)
for cid in ("good", "norights", "nope"):
    open(os.path.join(tmp, f"{cid}.mp4"), "wb").write(cid.encode() * 1000)
petals = lambda dest: client.get("/api/v1/petals", params={"destination": dest}, headers=cs)
petal = lambda cid, dest: client.get(f"/api/v1/petals/{cid}", params={"destination": dest}, headers=cs)
# the credit and the campaign's rules travel with the petal (the producer burns in #Ad and keeps the submission window)
CITE = {"sourceTitle": "PLAYING GTA 6 (DAY 2)", "sourceUrl": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
        "campaign": {k: TERMS[k] for k in ("name", "url", "scope", "platforms", "rules")}}
r = petals(IG)
assert r.status_code == 200 and r.json() == [{"clipId": "good", "title": "Kai in GTA 6", "durationS": 30, "rights": "campaign",
                                               "holder": "Kai Cenat", "commercial": True, **CITE}], r.text  # no rights / rejected: left out
assert "path" not in r.text and tmp not in r.text
assert petals(YT).json() == []  # the campaign covers Instagram only
b = petal("good", IG).json()
assert b == {"ok": True, "problem": None, "platform": "instagram", "path": os.path.join(tmp, "good.mp4"),
             "sha256": hashlib.sha256(b"good" * 1000).hexdigest(), "bytes": 4000, "durationS": 30, "rights": "campaign",
             "licence": None, "holder": "Kai Cenat", "commercial": True, **CITE}, b
b = petal("good", YT).json()
assert b["ok"] is False and "doesn't cover YouTube" in b["problem"] and b["platform"] == "youtube", b
assert petal("nope", IG).json()["problem"] == "the clip was rejected"
assert petal("missing", IG).status_code == 404
TH = run(library.api_create_destination(library.DestinationIn(name="Okapi Threads", platform="threads")))["id"]
for dest in ("", "no-such-destination", TH):
    assert petals(dest).status_code == 400 and petal("good", dest).status_code == 400, dest
os.rename(os.path.join(tmp, "good.mp4"), os.path.join(tmp, "gone.mp4"))  # cleared, but the file is gone: not listed, not ok
assert petals(IG).json() == [] and petal("good", IG).json()["problem"] == "the clip's file is missing on disk"
os.rename(os.path.join(tmp, "gone.mp4"), os.path.join(tmp, "good.mp4"))
mcp = {"Authorization": f"Bearer {TOK['mcp']}"}
for url in ("/api/v1/petals", "/api/v1/petals/good"):
    assert client.get(url, params={"destination": IG}, headers=mcp).status_code == 403, url
    assert client.get(url, params={"destination": IG}, headers=browser).status_code == 200, url

# --- ingest: recorded rights pass; no rights, wrong platform, missing or rejected clips are refused and nothing is stored
r = ingest(manifest(["petal:good"], IG))
assert r.status_code == 201, r.text
OK_PID = r.json()["publications"][0]["publicationId"]
assert petals(IG).json() == [] and petal("good", IG).json()["ok"] is True  # a stored original uses it now: not listed again
n = assets()
for refs, dest, why in ((["petal:norights"], IG, "no documented usage rights for Nobody"),
                        (["petal:good"], YT, "doesn't cover YouTube"),
                        (["petal:good", "petal:missing"], IG, "petal:missing: no such clip"),
                        (["petal:nope"], IG, "petal:nope: the clip was rejected")):
    r = ingest(manifest(refs, dest))
    assert r.status_code == 422 and why in r.text, (refs, dest, r.status_code, r.text)
assert assets() == n
# a petal never clears commercial use: a monetised destination still needs the report's commercial: true
run(library._exec("UPDATE destinations SET monetised = 1 WHERE id = ?", (IG,)))
r = ingest(manifest(["petal:good"], IG))
assert r.status_code == 422 and "not cleared for commercial use" in r.text, r.text
assert ingest(manifest(["petal:good"], IG, commercial=True)).status_code == 201
run(library._exec("UPDATE destinations SET monetised = 0 WHERE id = ?", (IG,)))
# a non-petal row behaves as before: its refId is the sender's business
assert ingest(manifest(["", "clip:whatever"], YT)).status_code == 201

# --- the campaign ends after ingest: approval is refused
kai_terms(joined=False)
r = approve(OK_PID)
assert r.status_code == 422 and "is not active" in r.text and pub(OK_PID)["status"] == "awaiting_approval", r.text
kai_terms()
assert approve(OK_PID).status_code == 200 and pub(OK_PID)["status"] == "approved"

# --- approved while valid, then the campaign ends: the upload reopens it and posts nothing
kai_terms(joined=False)
run(originals.upload_one({"id": OK_PID}, lambda dest_id: no_graph(dest_id)))
row = pub(OK_PID)
assert row["status"] == "awaiting_approval" and "Not uploaded" in row["error"] and "is not active" in row["error"], row
kai_terms()

# --- every format, not only Reels: a carousel whose campaign ends while Meta processes it is re-checked and never published
r = ingest(manifest(["petal:good"], IG))
CAR = r.json()["publications"][0]["publicationId"]
run(library._exec("UPDATE original_assets SET format = 'carousel' WHERE id = (SELECT asset_id FROM original_publications WHERE id = ?)", (CAR,)))
run(library._exec("UPDATE destinations SET ig_user_id = '42' WHERE id = ?", (IG,)))
assert approve(CAR).status_code == 200


def prepared(token, user_id, fmt, *a):
    assert fmt == "carousel", fmt
    kai_terms(joined=False)  # the campaign ends during the minutes Meta spends processing
    return "container-1"


instagram._load_token = lambda dest_id: {"access_token": "t", "user_id": "42", "graph": instagram.GRAPH}
instagram.prepare_media, instagram.publish = prepared, no_graph
run(originals.upload_one({"id": CAR}, lambda dest_id: no_graph(dest_id)))
row = pub(CAR)
assert row["status"] == "awaiting_approval" and "Not posted" in row["error"] and "is not active" in row["error"], row
kai_terms()

print("petal rights: OK")

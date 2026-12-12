"""Self-check for the review actions on originals: approve into the next slot, un-approve, set aside and restore.
Temp DB, library and secrets; nothing real is touched. Run: .venv/bin/python test_originals_review.py"""
import asyncio
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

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
import library  # noqa: E402
import originals  # noqa: E402
import security  # noqa: E402

assert originals.ORIGINALS_DIR.startswith(tmp) and database.DB_PATH.startswith(tmp)
security.ensure_tokens()
TOK = security.read_tokens()
bearer = lambda p: {"Authorization": f"Bearer {TOK[p]}"}
client = TestClient(api.app, base_url="http://127.0.0.1:8000", follow_redirects=False)  # no lifespan: nothing starts uploading
r = client.get("/auth/login", params={"t": security.mint_nonce()})
SESSION = re.match(r"oc_session=([^;]+)", r.headers["set-cookie"]).group(1)
client.cookies.clear()
cookie = {"cookie": f"oc_session={SESSION}"}
browser = {**cookie, "origin": "http://localhost:3300", "x-openclip-csrf": "1"}
run = asyncio.run
run(database.init_db())
run(library.init_schema())
run(originals.init_schema())

dest = run(library.api_create_destination(library.DestinationIn(name="Golden Geek", strategy="originals", slots="12:00,18:00", timezone="Asia/Kolkata")))["id"]
assert client.put(f"/api/destinations/{dest}/originals", json={"allow_original": True, "monetised": False}, headers=browser).status_code == 200


def deliver(n: int) -> str:
    """Ingest one original (its own bytes, so its own contentId); returns its publication id."""
    path = os.path.join(tmp, f"v{n}.mp4")
    data = os.urandom(50_000)
    open(path, "wb").write(data)
    sha = hashlib.sha256(data).hexdigest()
    m = {"v": 1, "contentId": f"sha256:{sha}",
         "source": {"app": "creative-studio", "appVersion": "t", "projectUid": str(uuid.uuid4()), "project": "p", "doc": "d", "docVersion": 1, "docSha256": "a" * 64, "exportJson": "/tmp/x.json"},
         "file": {"path": path, "sha256": sha, "bytes": len(data), "durationS": 20, "width": 1080, "height": 1920, "fps": 30, "lufs": -14, "truePeak": -1},
         "thumbnail": None,
         "copy": {"title": f"Post {n}", "description": "d", "caption": "c", "hashtags": ["#a"], "tags": ["t"], "hook": "h", "hookFormula": None},
         "rights": {"publishable": True, "commercial": True, "reasons": [], "assets": [{"use": "footage", "verdict": "permitted", "source": "generated", "refId": "", "rights": "own", "licence": None, "holder": None}],
                    "attribution": [], "syntheticMedia": True},
         "targets": [{"destinationId": dest, "privacy": "private", "publishAt": None}]}
    r = client.post("/api/v1/ingest", json=m, headers=bearer("creative-studio"))
    assert r.status_code == 201, r.text
    return r.json()["publications"][0]["publicationId"]


act = lambda pid, what, body=None, h=browser: client.post(f"/api/originals/{pid}/{what}", json=body, headers=h) if body is not None else client.post(f"/api/originals/{pid}/{what}", headers=h)
row = lambda pid: run(library._rows("SELECT * FROM original_publications WHERE id = ?", (pid,)))[0]
A, B, C = deliver(1), deliver(2), deliver(3)

# --- who may: a person in the browser only (cookie + CSRF); agents and bare cookies are refused
for what in ("unapprove", "set-aside", "restore"):
    for h in (bearer("mcp"), bearer("creative-studio"), cookie):
        assert act(A, what, h=h).status_code == 403, (what, h)

# --- the preview of the slot an approve would take is the slot it takes
assert client.get(f"/api/originals/next-slot/{dest}", headers=bearer("mcp")).status_code == 403
assert client.get("/api/originals/next-slot/nope", headers=cookie).status_code == 404
preview = client.get(f"/api/originals/next-slot/{dest}", headers=cookie).json()["publish_at"]

# --- approve without a body behaves as before: no time is invented
r = act(A, "approve")
assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["publish_at"] is None, r.text
assert row(A)["approval_hash"]
r = act(A, "unapprove")  # no body: the time is kept (none)
assert r.status_code == 200 and r.json()["status"] == "awaiting_approval" and not r.json()["approved"] and row(A)["approved_at"] is None, r.text
assert act(A, "unapprove").status_code == 409  # only an approved one

# --- approve into the next slot: a real slot of the destination, in the future, in the hash, and the next post gets the next one
r = act(A, "approve", {"slot": True})
at = r.json()["publish_at"]
assert r.status_code == 200 and at == preview, (r.text, preview)
local = datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Kolkata"))
assert local.strftime("%H:%M") in ("12:00", "18:00") and local > datetime.now(ZoneInfo("Asia/Kolkata")), local
h_slot = row(A)["approval_hash"]
r = act(B, "approve", {"slot": True})
assert r.status_code == 200 and r.json()["publish_at"] > at, (r.text, at)  # the slot A holds is taken
# an explicit time the person chose is kept, not replaced
assert client.put(f"/api/originals/{C}", json={"title": "Post 3", "description": "d", "caption": "c", "hashtags": ["#a"], "tags": ["t"], "privacy": "private",
                                               "publish_at": "2031-01-01T10:00:00+00:00", "trial": False}, headers=browser).status_code == 200
r = act(C, "approve", {"slot": True})
assert r.json()["publish_at"] == "2031-01-01T10:00:00Z", r.text

# --- un-approve puts back the time given (null clears), and frees the slot for the next approval
r = act(A, "unapprove", {"publish_at": None})
assert r.status_code == 200 and r.json()["publish_at"] is None and not r.json()["approved"], r.text
assert row(A)["approval_hash"] is None and row(A)["approved_by"] is None
r = act(A, "approve", {"slot": True})
assert r.json()["publish_at"] == at and row(A)["approval_hash"] == h_slot, r.text  # same slot again: it was free, and the hash is stable

# --- set aside: from awaiting or approved, restorable, never claimable by the uploader, not a rejection
assert "set_aside" not in originals.DUE and "set_aside" not in originals.EDITABLE
r = act(A, "set-aside", {"reason": "wrong account"})
assert r.status_code == 200 and r.json()["status"] == "set_aside" and not r.json()["approved"], r.text
assert row(A)["approval_hash"] is None and row(A)["rejected_at"] is None and row(A)["error"] == "wrong account"
assert act(A, "approve").status_code == 409 and act(A, "unapprove").status_code == 409 and act(A, "set-aside").status_code == 409
assert client.put(f"/api/originals/{A}", json={"title": "x", "description": "", "caption": "", "hashtags": [], "tags": [], "privacy": "private", "publish_at": None, "trial": False}, headers=browser).status_code == 409
assert act(A, "reject", {}).status_code == 409
listed = {p["publicationId"]: p for p in client.get("/api/v1/originals", headers=bearer("mcp")).json()}
assert listed[A]["status"] == "set_aside" and listed[A]["approved"] is False
r = act(A, "restore")
assert r.status_code == 200 and r.json()["status"] == "awaiting_approval" and r.json()["error"] is None, r.text
assert act(A, "restore").status_code == 409
r = act(D := deliver(4), "set-aside")  # straight from awaiting, no body
assert r.status_code == 200 and r.json()["status"] == "set_aside", r.text

# --- reject is still terminal
assert act(D, "restore").status_code == 200
assert act(D, "reject", {"reason": "no"}).status_code == 200 and act(D, "restore").status_code == 409 and act(D, "set-aside").status_code == 409

# --- once the upload has claimed it, none of these can take it back
run(library._exec("UPDATE original_publications SET status = 'uploading' WHERE id = ?", (B,)))
for what in ("unapprove", "set-aside"):
    assert act(B, what).status_code == 409, what
assert row(B)["status"] == "uploading" and row(B)["approval_hash"]

# --- the calendar lists the petals that hold slots (window is [since, until), local time as stored); ui only
run(library._exec("INSERT INTO projects (id, youtube_url, status, created_at) VALUES ('p', 'u', 'done', 'x')"))
for i, (st, at) in enumerate((("scheduled", "2030-01-02 13:00"), ("published", "2030-01-01 18:00"), ("not_uploaded", "2030-01-02 18:00"), ("scheduled", "2030-01-08 12:00"))):
    run(library._exec("INSERT INTO clips (id, project_id, file_path, start_time, end_time, duration, title, created_at) VALUES (?,?,?,?,?,?,?,?)", (f"c{i}", "p", "x.mp4", 0, 18, 18, f"Petal {i}", library.now())))
    run(library._exec("INSERT INTO publications (id, clip_id, destination_id, status, scheduled_at, updated_at) VALUES (?,?,?,?,?,?)", (f"pb{i}", f"c{i}", dest, st, at, library.now())))
r = client.get("/api/calendar/petals", params={"since": "2030-01-01", "until": "2030-01-08"}, headers=browser)
assert r.status_code == 200 and [(x["title"], x["scheduled_at"]) for x in r.json()] == [("Petal 1", "2030-01-01 18:00"), ("Petal 0", "2030-01-02 13:00")], r.text  # not_uploaded and out-of-window are left out
assert client.get("/api/calendar/petals", params={"since": "soon", "until": "2030-01-08"}, headers=browser).status_code == 400
assert client.get("/api/calendar/petals", params={"since": "2030-01-01", "until": "2030-01-08"}, headers=bearer("mcp")).status_code == 403  # ui only

print("test_originals_review: all checks passed")

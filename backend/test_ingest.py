"""
Self-check for Creative Studio deliveries ("originals"): ingest, the human approval and the private-by-default upload.
Everything runs against temp dirs (DB, library, originals, secrets) and a fake YouTube; nothing real is touched.
Run: .venv/bin/python test_ingest.py
"""
import asyncio
import copy
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone

tmp = tempfile.mkdtemp()
for k, v in (("DB_PATH", "test.db"), ("TMP_DIR", "tmp"), ("LIBRARY_DIR", "lib"), ("OPENCLIP_SECRETS_DIR", "secrets")):
    os.environ[k] = os.path.join(tmp, v)
os.makedirs(os.path.join(tmp, "tmp"))
for k in ("OPENCLIP_DEV", "OPENCLIP_DOCS", "OPENCLIP_ORIGINALS_DIR"):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import httplib2  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from googleapiclient.errors import HttpError  # noqa: E402

import api  # noqa: E402
import database  # noqa: E402
import ingest  # noqa: E402
import library  # noqa: E402
import originals  # noqa: E402
import publisher  # noqa: E402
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


# --- fake YouTube (no network)
class Exec:
    def __init__(self, fn): self.fn = fn
    def execute(self): return self.fn()


class FakeYT:
    def __init__(self):
        self.videos_db: dict[str, dict] = {}
        self.bodies: list[dict] = []
        self.thumbs: list[str] = []
        self.fail_with: list[Exception] = []
        self.force_status: dict = {}

    def videos(self): return self
    def channels(self): return self
    def playlistItems(self): return self
    def thumbnails(self): return self

    def insert(self, part, body, media_body):
        yt = self
        class Req:
            def next_chunk(self_inner):
                if yt.fail_with:
                    raise yt.fail_with.pop(0)
                yt.bodies.append(body)
                vid = f"vid{len(yt.bodies):03d}"
                yt.videos_db[vid] = {"id": vid, "snippet": body["snippet"], "status": {**body["status"], "uploadStatus": "uploaded", **yt.force_status}}
                return None, {"id": vid}
        return Req()

    def list(self, part, id=None, mine=None, playlistId=None, maxResults=None):
        if mine:
            return Exec(lambda: {"items": [{"id": "UCgg", "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]})
        if playlistId:
            return Exec(lambda: {"items": [{"contentDetails": {"videoId": v}} for v in self.videos_db]})
        return Exec(lambda: {"items": [self.videos_db[v] for v in id.split(",") if v in self.videos_db]})

    def set(self, videoId, media_body):
        return Exec(lambda: self.thumbs.append(videoId))

    def update(self, part, body):
        def go():
            v = self.videos_db[body["id"]]
            v["snippet"], v["status"] = body["snippet"], {**v["status"], **body["status"]}
            return v
        return Exec(go)


yt = FakeYT()
factory = lambda dest_id: yt
inserts = lambda: len(yt.bodies)


def http_error(code: int, reason: str) -> HttpError:
    return HttpError(httplib2.Response({"status": code}), json.dumps({"error": {"errors": [{"reason": reason}]}}).encode())


# --- fixtures: three upload channels, two videos and a thumbnail
async def seed():
    out = {}
    for name in ("Golden Geek", "Monetised Main", "Clips Only"):
        # Golden Geek is originals-only, as in production: every ingest/approve/upload check below runs against that strategy
        out[name] = (await library.api_create_destination(library.DestinationIn(name=name, strategy="originals" if name == "Golden Geek" else "streamer")))["id"]
    return out


D = run(seed())
GG, MONO, CLIPS = D["Golden Geek"], D["Monetised Main"], D["Clips Only"]


def write(name: str, data: bytes) -> tuple[str, str]:
    path = os.path.join(tmp, name)
    open(path, "wb").write(data)
    return path, hashlib.sha256(data).hexdigest()


VIDEO, VSHA = write("essay.mp4", os.urandom(300_000))
THUMB, TSHA = write("thumb.jpg", b"\xff\xd8\xff" + os.urandom(5_000))  # JPEG magic: a person can put it back (thumbnail replace)
ATTRIB = '"Inspired" Kevin MacLeod (incompetech.com), CC BY 4.0, http://creativecommons.org/licenses/by/4.0/'


def manifest(path=VIDEO, sha=VSHA, targets=None, **over) -> dict:
    m = {
        "v": 1, "contentId": f"sha256:{sha}",
        "source": {"app": "creative-studio", "appVersion": "studio-v0.3.0", "projectUid": str(uuid.uuid4()), "project": "future-of-se",
                   "doc": "essay", "docVersion": 6, "docSha256": "a" * 64, "exportJson": "/tmp/essay-v6.json"},
        "file": {"path": path, "sha256": sha, "bytes": os.path.getsize(path) if os.path.exists(path) else 1, "durationS": 1380.5,
                 "width": 1920, "height": 1080, "fps": 60, "lufs": -14, "truePeak": -1},
        "thumbnail": None,
        "copy": {"title": "The Next Software Factory", "description": "Why agents are not a factory.", "caption": "agents != factory",
                 "hashtags": ["#AI", "#SoftwareEngineering"], "tags": ["software engineering", "ai agents"], "hook": "Can it prove the code works?",
                 "hookFormula": None},
        "rights": {"publishable": True, "commercial": True, "reasons": [],
                   "assets": [{"use": "footage", "verdict": "permitted", "source": "generated", "refId": "", "rights": "own", "licence": None, "holder": None}],
                   "attribution": [ATTRIB], "syntheticMedia": True},
        "targets": targets or [{"destinationId": GG, "privacy": "private", "publishAt": None}],
    }
    for k, v in over.items():
        cur = m
        *parents, leaf = k.split("__")
        for p in parents:
            cur = cur[p]
        cur[leaf] = v
    return m


cs = bearer("creative-studio")
post = lambda m, h=cs: client.post("/api/v1/ingest", json=m, headers=h)
stored = lambda: sorted(f for f in os.listdir(originals.ORIGINALS_DIR) if not f.startswith(".")) if os.path.isdir(originals.ORIGINALS_DIR) else []
pub_row = lambda pid: run(library._rows("SELECT * FROM original_publications WHERE id = ?", (pid,)))[0]

# --- destination flags: off by default, set by a person only (the migration enables nothing)
assert run(library._rows("SELECT strategy FROM destinations WHERE id = ?", (GG,)))[0]["strategy"] == "originals"
for d in run(library._rows("SELECT * FROM destinations")):
    assert d["allow_original"] == 0 and d["monetised"] == 1, d
flags = f"/api/destinations/{GG}/originals"
for who in ("creative-studio", "mcp"):
    assert client.put(flags, json={"allow_original": True, "monetised": False}, headers=bearer(who)).status_code == 403, who
assert client.put(flags, json={"allow_original": True, "monetised": False}, headers=cookie).status_code == 403  # cookie write without CSRF
r = client.put(flags, json={"allow_original": True, "monetised": False}, headers=browser)
assert r.status_code == 200 and r.json()["allow_original"] == 1 and r.json()["monetised"] == 0, r.text
assert client.put(f"/api/destinations/{MONO}/originals", json={"allow_original": True, "monetised": True}, headers=browser).status_code == 200
assert client.put("/api/destinations/nope/originals", json={"allow_original": True, "monetised": True}, headers=browser).status_code == 404

# --- ingest: authentication and scope
assert client.post("/api/v1/ingest", json=manifest()).status_code == 401
assert post(manifest(), bearer("mcp")).status_code == 403
assert client.post("/api/v1/ingest", json=manifest(), headers=cookie).status_code == 403  # a cookie POST needs Origin + CSRF

# --- 400: schema-invalid
bad = [manifest(v=2), manifest(v=True), manifest(contentId="sha256:XYZ"), manifest(copy__title=""), manifest(extra=1),
       manifest(source__docVersion=True), manifest(file__path="relative.mp4"), manifest(targets=[{"destinationId": GG, "privacy": "secret"}]),
       manifest(targets=[{"destinationId": GG, "privacy": "private", "publishAt": "tomorrow"}]), manifest(copy__hashtags=["#ok\n"]),
       manifest(source__projectUid="not-a-uuid"), manifest(rights__assets=[{"use": "footage"}])]
missing = manifest()
del missing["rights"]
for m in bad + [missing]:
    r = post(m)
    assert r.status_code == 400, (r.status_code, r.text, m.get("v"))
assert post(manifest(targets=[{"destinationId": GG, "privacy": "private"}] * 2)).status_code == 400  # a destination twice
assert client.post("/api/v1/ingest", content=json.dumps(manifest()), headers={**cs, "content-type": "text/plain"}).status_code == 415
# the validator understands every keyword the contract's schema uses (a new one must be handled before it is trusted)
used = set()
def keywords(s):
    if isinstance(s, dict):
        used.update(s)
        for k, v in s.items():
            if k in ("properties", "$defs"):
                [keywords(x) for x in v.values()]
            elif k == "items":
                keywords(v)
keywords(ingest.SCHEMA)
assert used <= {"$schema", "$id", "title", "type", "additionalProperties", "required", "$defs", "properties", "pattern", "maxLength",
                "minLength", "const", "format", "minimum", "exclusiveMinimum", "items", "enum", "maxItems", "minItems", "$ref"}, used

# --- 400: the file is missing or not a regular file
os.makedirs(os.path.join(tmp, "dir.mp4"))
os.symlink(VIDEO, os.path.join(tmp, "link.mp4"))
for path in (os.path.join(tmp, "gone.mp4"), os.path.join(tmp, "dir.mp4"), os.path.join(tmp, "link.mp4")):
    r = post(manifest(path=path, file__bytes=300_000))
    assert r.status_code == 400, (path, r.status_code, r.text)
assert post(manifest(path=os.path.join(tmp, "essay.mov"))).status_code == 400  # only .mp4
assert stored() == []

# --- 409: bytes don't match contentId / file.sha256
assert post(manifest(file__sha256="b" * 64)).status_code == 409  # contentId != file.sha256
r = post(manifest(sha="c" * 64, file__bytes=300_000))  # both say c..., the bytes say otherwise
assert r.status_code == 409 and VSHA not in r.text  # never tells the caller the real digest of a local file
assert post(manifest(file__bytes=12)).status_code == 409  # size differs from the manifest
assert stored() == [] and not run(library._rows("SELECT 1 FROM original_assets"))

# --- 413: over the cap
ingest.MAX_BYTES, cap = 1000, ingest.MAX_BYTES
assert post(manifest()).status_code == 413
ingest.MAX_BYTES = cap

# --- 422: rights and destinations
assert post(manifest(rights__publishable=False, rights__reasons=["music not cleared"])).status_code == 422
assert post(manifest(rights__assets=[{"use": "music", "verdict": "unknown", "source": "reference"}])).status_code == 422
assert post(manifest(rights__assets=[])).status_code == 422
assert post(manifest(rights__assets=[{"use": "music", "verdict": "permitted", "source": "reference", "publish": False}])).status_code == 422
r = post(manifest(rights__commercial=False, targets=[{"destinationId": MONO, "privacy": "private"}]))
assert r.status_code == 422 and "monetised" in r.text, r.text
r = post(manifest(targets=[{"destinationId": CLIPS, "privacy": "private"}]))
assert r.status_code == 422 and "does not accept originals" in r.text, r.text
assert post(manifest(targets=[{"destinationId": "nope", "privacy": "private"}])).status_code == 422
assert stored() == [] and not run(library._rows("SELECT 1 FROM original_assets"))

# --- 201: stored, verified, one publication per target awaiting approval
m1 = manifest(thumbnail={"path": THUMB, "sha256": TSHA}, rights__commercial=False,
              copy__tags=["software engineering"] + [f"long tag number {i} " + "x" * 60 for i in range(12)])  # tags over YouTube's cap
r = post(m1)
assert r.status_code == 201, r.text
body = r.json()
assert body["contentId"] == m1["contentId"] and body["status"] == "ready_for_approval" and body["assetId"]
assert [(p["destinationId"], p["platform"], p["status"]) for p in body["publications"]] == [(GG, "youtube", "awaiting_approval")]
assert set(body["publications"][0]) >= {"destinationId", "platform", "status", "url", "platformId", "error", "attempts", "updatedAt"}
assert stored() == sorted([f"{VSHA}.mp4", f"{VSHA}.thumb.jpg"])
assert hashlib.sha256(open(os.path.join(originals.ORIGINALS_DIR, f"{VSHA}.mp4"), "rb").read()).hexdigest() == VSHA
asset = run(library._rows("SELECT * FROM original_assets"))[0]
assert json.loads(asset["manifest"])["rights"] == m1["rights"]  # verbatim
PID = body["publications"][0]["publicationId"]

# --- idempotent: same contentId and bytes -> 200, same body; even after a destination flag changed
r = post(m1)
assert r.status_code == 200 and r.json() == body, r.text
client.put(flags, json={"allow_original": False, "monetised": False}, headers=browser)
assert post(m1).status_code == 200 and post(m1).json() == body
client.put(flags, json={"allow_original": True, "monetised": False}, headers=browser)
# a new target on a repeat goes through the gates (stored rights: commercial false -> the monetised channel refuses)
assert post(manifest(thumbnail={"path": THUMB, "sha256": TSHA}, targets=[{"destinationId": MONO, "privacy": "private"}])).status_code == 422
# same contentId, different bytes at the path -> 409; a deleted export is fine (OpenClip has its own copy)
os.rename(VIDEO, VIDEO + ".bak")
write("essay.mp4", b"tampered")
assert post(m1).status_code == 409
os.remove(VIDEO)
assert post(m1).status_code == 200
os.rename(VIDEO + ".bak", VIDEO)

# --- GET /api/v1/assets/{contentId}
for who in ("creative-studio", "mcp", "ui"):
    r = client.get(f"/api/v1/assets/{m1['contentId']}", headers=bearer(who))
    assert r.status_code == 200 and r.json() == body, (who, r.text)
assert client.get("/api/v1/assets/sha256:" + "0" * 64, headers=cs).status_code == 404
assert client.get(f"/api/v1/assets/{m1['contentId']}").status_code == 401

# --- the approval screen data and the authenticated preview
assert client.get("/api/originals", headers=bearer("mcp")).status_code == 403
items = client.get("/api/originals", headers=cookie).json()
it = items[0]
assert it["rights"] == m1["rights"] and it["privacy"] == "private" and not it["approved"] and it["has_thumbnail"]
assert it["youtube_description"].endswith(ATTRIB) and "path" not in it and "manifest" not in it
assert client.get(f"/api/originals/{PID}/video", headers=cookie).content == open(VIDEO, "rb").read()
assert client.get(f"/api/originals/{PID}/video", headers=cs).status_code == 403
assert client.get(f"/api/originals/{PID}/thumb", headers=cookie).status_code == 200

# --- replacing the thumbnail: a person only, PNG/JPEG only, and it re-opens an approval
thumb, original_thumb = f"/api/originals/{PID}/thumb", client.get(f"/api/originals/{PID}/thumb", headers=cookie).content
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
assert client.put(thumb, content=PNG, headers=bearer("creative-studio")).status_code == 403
assert client.put(thumb, content=PNG, headers=cookie).status_code == 403  # no CSRF
assert client.put(thumb, content=b"GIF89a", headers=browser).status_code == 400
assert client.put(thumb, content=b"\xff\xd8\xff" + b"0" * originals.MAX_THUMB_BYTES, headers=browser).status_code == 400
r = client.put(thumb, content=PNG, headers=browser)
assert r.status_code == 200 and r.json()["has_thumbnail"], r.text
assert client.get(thumb, headers=cookie).content == PNG and f"{VSHA}.thumb.jpg" not in stored()
assert client.post(f"/api/originals/{PID}/approve", headers=browser).status_code == 200
assert client.put(thumb, content=original_thumb, headers=browser).status_code == 200  # back to the delivered one (TSHA)
assert pub_row(PID)["status"] == "awaiting_approval" and pub_row(PID)["approval_hash"] is None
assert [f for f in stored() if ".thumb" in f] == [f"{VSHA}.thumb.jpg"], stored()  # the .png was removed

# --- approval: a person only, with CSRF on the cookie
approve = f"/api/originals/{PID}/approve"
for who in ("creative-studio", "mcp"):
    assert client.post(approve, headers=bearer(who)).status_code == 403, who
assert client.post(approve, headers=cookie).status_code == 403
assert client.post(approve, headers={**cookie, "x-openclip-csrf": "1"}).status_code == 403  # no Origin
assert pub_row(PID)["status"] == "awaiting_approval" and pub_row(PID)["approval_hash"] is None
run(originals.run_due(factory))
assert inserts() == 0  # nothing uploads without an approval
r = client.post(approve, headers=browser)
assert r.status_code == 200 and r.json()["status"] == "approved", r.text
row = pub_row(PID)
canon = {"contentId": m1["contentId"], "destinationId": GG, "platform": "youtube", "account": None, "title": "The Next Software Factory",
         "description": "Why agents are not a factory.", "caption": "agents != factory", "hashtags": ["#AI", "#SoftwareEngineering"],
         "tags": m1["copy"]["tags"], "thumbnailSha256": TSHA, "privacy": "private", "publishAt": None}
assert row["approval_hash"] == hashlib.sha256(json.dumps(canon, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
assert row["approved_by"] == "ui" and row["approved_at"]
assert client.post(approve, headers=browser).status_code == 409  # already approved

# --- editing copy after approval -> back to awaiting_approval, no upload
edit = lambda **kw: client.put(f"/api/originals/{PID}", json={**{"title": "The Next Software Factory", "description": "Why agents are not a factory.",
                                                                 "caption": "agents != factory", "hashtags": ["#AI", "#SoftwareEngineering"],
                                                                 "tags": m1["copy"]["tags"], "privacy": "private", "publish_at": None}, **kw}, headers=browser)
assert client.put(f"/api/originals/{PID}", json={"title": "x"}, headers=bearer("creative-studio")).status_code == 403
r = edit(title="The Next Software Factory (v2)")
assert r.status_code == 200 and r.json()["status"] == "awaiting_approval" and pub_row(PID)["approval_hash"] is None, r.text
run(originals.run_due(factory))
assert inserts() == 0
assert edit(privacy="secret").status_code == 400 and edit(hashtags=["no hash"]).status_code == 400
assert edit(title="a <b>").status_code == 200 and client.post(approve, headers=browser).status_code == 400  # YouTube refuses < >
edit(title="The Next Software Factory")

# --- approvalHash mismatch at upload time (a change behind the approval's back) -> no upload, back to awaiting_approval
assert client.post(approve, headers=browser).status_code == 200
run(library._exec("UPDATE original_publications SET title = 'Something else' WHERE id = ?", (PID,)))
run(originals.run_due(factory))
assert inserts() == 0 and pub_row(PID)["status"] == "awaiting_approval" and pub_row(PID)["approval_hash"] is None
# connecting the channel to another account is a material change too
run(library._exec("UPDATE original_publications SET title = 'The Next Software Factory' WHERE id = ?", (PID,)))
assert client.post(approve, headers=browser).status_code == 200
run(library._exec("UPDATE destinations SET yt_channel_id = 'UCother' WHERE id = ?", (GG,)))
run(originals.run_due(factory))
assert inserts() == 0 and pub_row(PID)["status"] == "awaiting_approval"
# a destination that stops accepting originals after approval -> no upload
assert client.post(approve, headers=browser).status_code == 200
client.put(flags, json={"allow_original": False, "monetised": False}, headers=browser)
run(originals.run_due(factory))
assert inserts() == 0 and pub_row(PID)["status"] == "awaiting_approval" and "does not accept originals" in pub_row(PID)["error"]
client.put(flags, json={"allow_original": True, "monetised": False}, headers=browser)

# --- a scheduled time in the future waits; then one approval = one upload with exactly the approved metadata
later = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
assert edit(publish_at=later).status_code == 200 and pub_row(PID)["publish_at"].endswith("Z")
assert client.post(approve, headers=browser).status_code == 200
run(originals.run_due(factory))
assert inserts() == 0 and pub_row(PID)["status"] == "approved"
edit(publish_at=None)
assert client.post(approve, headers=browser).status_code == 200
run(originals.run_due(factory))
assert inserts() == 1, inserts()
b = yt.bodies[0]
assert b["status"]["privacyStatus"] == "private" and "publishAt" not in b["status"]
assert b["status"]["containsSyntheticMedia"] is True  # = rights.syntheticMedia
assert b["snippet"]["description"] == f"Why agents are not a factory.\n\n#AI #SoftwareEngineering\n\n{ATTRIB}"
assert b["snippet"]["tags"][-1] == "cs" + VSHA[:10] and sum(len(t) + 1 for t in b["snippet"]["tags"]) <= 480  # marker survives the cap
assert b["snippet"]["title"] == "The Next Software Factory" and b["snippet"]["categoryId"] == originals.CATEGORY
assert yt.thumbs == ["vid001"]
assert client.put(thumb, content=PNG, headers=browser).status_code == 409  # uploaded: the thumbnail can no longer change here
row = pub_row(PID)
assert row["status"] == "published" and row["platform_video_id"] == "vid001" and row["approval_hash"] is None and row["approved_by"] == "ui"
assert row["url"] == "https://www.youtube.com/watch?v=vid001"
run(originals.run_due(factory))
run(library._exec("UPDATE original_publications SET status = 'approved' WHERE id = ?", (PID,)))  # even forced back: no approval hash, no upload
run(originals.run_due(factory))
assert inserts() == 1 and pub_row(PID)["status"] == "awaiting_approval"
run(library._exec("UPDATE original_publications SET status = 'published', error = NULL WHERE id = ?", (PID,)))
assert edit(title="new").status_code == 409 and client.post(approve, headers=browser).status_code == 409  # published is final
assert client.get(f"/api/v1/assets/{m1['contentId']}", headers=cs).json()["publications"][0]["status"] == "published"

# --- second video: verify mismatch -> failed, not published; retries and quota
V2, V2SHA = write("essay2.mp4", os.urandom(200_000))
client.put(f"/api/destinations/{MONO}/originals", json={"allow_original": True, "monetised": True}, headers=browser)
r = post(manifest(path=V2, sha=V2SHA, targets=[{"destinationId": MONO, "privacy": "unlisted", "publishAt": None}]))
assert r.status_code == 201, r.text
P2 = r.json()["publications"][0]["publicationId"]
assert client.post(f"/api/originals/{P2}/approve", headers=browser).status_code == 200
yt.fail_with = [http_error(500, "backendError")]
run(originals.run_due(factory))
assert pub_row(P2)["status"] == "failed_retryable" and pub_row(P2)["attempts"] == 1 and pub_row(P2)["next_attempt_at"]
run(library._exec("UPDATE original_publications SET next_attempt_at = NULL WHERE id = ?", (P2,)))
yt.fail_with = [http_error(403, "quotaExceeded")]
run(originals.run_due(factory))
assert pub_row(P2)["status"] == "approved" and pub_row(P2)["next_attempt_at"]  # deferred, not failed
run(library._exec("UPDATE original_publications SET next_attempt_at = NULL WHERE id = ?", (P2,)))
yt.force_status = {"privacyStatus": "public"}  # YouTube reports something other than what was approved
run(originals.run_due(factory))
row = pub_row(P2)
assert row["status"] == "failed_terminal" and "unlisted was approved" in row["error"] and row["url"] == "", row
assert yt.bodies[-1]["status"]["privacyStatus"] == "unlisted" and inserts() == 2
yt.force_status = {}
run(originals.run_due(factory))
assert inserts() == 2  # terminal stays put until a person reopens it
# reopening by an edit needs a new approval; the retry adopts the video already on the channel (marker), no second upload
r = client.put(f"/api/originals/{P2}", json={"title": "The Next Software Factory", "privacy": "unlisted"}, headers=browser)
assert r.status_code == 200 and r.json()["status"] == "awaiting_approval"
yt.videos_db["vid002"]["status"]["privacyStatus"] = "unlisted"  # fixed by hand in YouTube Studio
assert client.post(f"/api/originals/{P2}/approve", headers=browser).status_code == 200
run(originals.run_due(factory))
assert inserts() == 2 and pub_row(P2)["status"] == "published" and pub_row(P2)["platform_video_id"] == "vid002"
assert yt.videos_db["vid002"]["snippet"]["description"] == ATTRIB and yt.videos_db["vid002"]["snippet"]["tags"] == ["cs" + V2SHA[:10]]  # adopted video gets the approved copy

# --- an ingest killed mid-copy leaves a 'received' asset with no file: a re-POST ingests it again
V3, V3SHA = write("essay3.mp4", os.urandom(100_000))
run(library._exec("INSERT INTO original_assets (id, content_id, status, manifest, created_at, updated_at) VALUES ('stale', ?, 'received', '{}', 'x', 'x')",
                  (f"sha256:{V3SHA}",)))
r = post(manifest(path=V3, sha=V3SHA))
assert r.status_code == 201 and r.json()["assetId"] != "stale" and r.json()["status"] == "ready_for_approval", r.text
P3 = r.json()["publications"][0]["publicationId"]

# --- the uploader re-reads each row: an edit made while an earlier row was uploading is not uploaded from the old snapshot
assert client.post(f"/api/originals/{P3}/approve", headers=browser).status_code == 200
snapshot = run(library._rows(originals._SELECT + " WHERE op.id = ?", (P3,)))[0]
assert client.put(f"/api/originals/{P3}", json={"title": "Edited meanwhile"}, headers=browser).status_code == 200
run(originals.upload_one(snapshot, factory))
assert inserts() == 2 and pub_row(P3)["status"] == "awaiting_approval" and pub_row(P3)["title"] == "Edited meanwhile"
# and an edit can't reopen a row the uploader has claimed
run(library._exec("UPDATE original_publications SET status = 'uploading' WHERE id = ?", (P3,)))
assert client.put(f"/api/originals/{P3}", json={"title": "too late"}, headers=browser).status_code == 409
assert pub_row(P3)["status"] == "uploading" and pub_row(P3)["title"] == "Edited meanwhile"

# --- reject: a person only, before the upload starts; terminal, and it clears the approval so nothing uploads
V4, V4SHA = write("essay4.mp4", os.urandom(100_000))
m4 = manifest(path=V4, sha=V4SHA, targets=[{"destinationId": GG, "privacy": "private", "publishAt": None},
                                           {"destinationId": MONO, "privacy": "private", "publishAt": None}])
r = post(m4)
assert r.status_code == 201, r.text
R1, R2 = ({p["destinationId"]: p["publicationId"] for p in r.json()["publications"]}[d] for d in (GG, MONO))
reject = lambda pid, h=browser, **body: client.post(f"/api/originals/{pid}/reject", json=body, headers=h)
before = inserts()
for who in ("creative-studio", "mcp"):  # agents and apps can never turn a delivery down (nor approve one)
    assert reject(R1, bearer(who), reason="agent says no").status_code == 403, who
assert reject(R1, cookie).status_code == 403 and reject(R1, {**cookie, "x-openclip-csrf": "1"}).status_code == 403  # CSRF, Origin
assert pub_row(R1)["status"] == "awaiting_approval" and pub_row(R1)["rejected_by"] is None
assert reject(R1, reason="x" * 1001).status_code == 400
r = reject(R1, reason="  Wrong thumbnail  ")
assert r.status_code == 200 and r.json()["status"] == "rejected" and not r.json()["approved"], r.text
row = pub_row(R1)
assert row["rejected_by"] == "ui" and row["rejected_at"] and row["error"] == "Wrong thumbnail" and row["approval_hash"] is None, row
# terminal: not rejected twice, edited, approved or uploaded, and a re-delivery of the same video doesn't revive it
assert reject(R1).status_code == 409
assert client.put(f"/api/originals/{R1}", json={"title": "revive"}, headers=browser).status_code == 409
assert client.post(f"/api/originals/{R1}/approve", headers=browser).status_code == 409
assert post(m4).status_code == 200 and pub_row(R1)["status"] == "rejected"
run(originals.run_due(factory))
assert inserts() == before and pub_row(R1)["status"] == "rejected"
# approved but not yet uploading -> rejected (empty reason = none); an uploader holding the older snapshot uploads nothing
assert client.post(f"/api/originals/{R2}/approve", headers=browser).status_code == 200
snapshot = run(library._rows(originals._SELECT + " WHERE op.id = ?", (R2,)))[0]
assert reject(R2, reason=" ").status_code == 200
row = pub_row(R2)
assert row["status"] == "rejected" and row["approval_hash"] is None and row["error"] is None, row
run(originals.upload_one(snapshot, factory))
run(originals.run_due(factory))
assert inserts() == before and pub_row(R2)["status"] == "rejected"
run(library._exec("UPDATE original_publications SET status = 'approved' WHERE id = ?", (R2,)))  # forced back: no approval hash, no upload
run(originals.run_due(factory))
assert inserts() == before
# too late once the upload has started or finished
run(library._exec("UPDATE original_publications SET status = 'uploading', approval_hash = 'claimed' WHERE id = ?", (P3,)))  # claimed mid-upload
assert reject(P3).status_code == 409 and pub_row(P3)["status"] == "uploading" and pub_row(P3)["approval_hash"] == "claimed"
assert reject(PID).status_code == 409 and pub_row(PID)["status"] == "published"

# --- Instagram destinations: an approved original posts as a Reel through instagram.py (fake Graph API, no tunnel)
from contextlib import contextmanager  # noqa: E402
import instagram  # noqa: E402

ig_calls, ig_posts, ig_served, ig_publish_fail, ig_on_media = [], [], [], [], []


def fake_graph(method, path, token, params):
    assert token == "TKN"
    ig_calls.append((method, path, params))
    if path == "me":
        return {"user_id": 1784, "username": "goldengeeks"}  # a number: the token file keeps it, the destinations row stores text
    if path.endswith("/media"):
        if ig_on_media:
            ig_on_media.pop()()
        return {"id": f"c{len(ig_calls)}"}
    if path.endswith("/media_publish"):
        if ig_publish_fail:
            raise ig_publish_fail.pop(0)
        ig_posts.append(params["creation_id"])
        return {"id": "m" + params["creation_id"]}
    if params.get("fields") == "status_code,status":
        return {"status_code": "FINISHED"}
    if params.get("fields") == "permalink":
        return {"permalink": f"https://www.instagram.com/reel/{path}/"}
    raise AssertionError((method, path, params))


@contextmanager
def fake_serve(path):
    ig_served.append(path)
    yield "https://x.trycloudflare.com/one.mp4"


instagram.graph_call, instagram.serve_override = fake_graph, fake_serve
IG = run(library.api_create_destination(library.DestinationIn(name="Golden Geeks IG", platform="instagram")))["id"]
assert client.put(f"/api/destinations/{IG}/originals", json={"allow_original": True, "monetised": False}, headers=browser).status_code == 200
assert client.post(f"/api/instagram/{IG}/token", json={"access_token": "TKN"}, headers=browser).status_code == 200
V5, V5SHA = write("reel.mp4", os.urandom(100_000))
r = post(manifest(path=V5, sha=V5SHA, copy__hashtags=["#AI", "#Shorts"], targets=[{"destinationId": IG, "privacy": "private", "publishAt": None}]))
assert r.status_code == 201 and r.json()["publications"][0]["platform"] == "instagram", r.text  # the destination's platform, not youtube
I1 = r.json()["publications"][0]["publicationId"]
ig_edit = lambda pid, **kw: client.put(f"/api/originals/{pid}", json={"title": "The Next Software Factory", "description": "Why agents are not a factory.",
                                                                     "caption": "agents != factory", "hashtags": ["#AI", "#Shorts"], "privacy": "public", **kw}, headers=browser)
ig_approve = lambda pid: client.post(f"/api/originals/{pid}/approve", headers=browser)
# a Reel is always public: an approval as private is refused, never quietly posted publicly
r = ig_approve(I1)
assert r.status_code == 400 and "Instagram has no private" in r.text, r.text
assert ig_edit(I1).status_code == 200 and ig_approve(I1).status_code == 200
it = next(x for x in client.get("/api/originals", headers=cookie).json() if x["id"] == I1)
assert it["instagram_caption"] == f"agents != factory\n\n#AI\n\n{ATTRIB}" and it["ig_username"] == "goldengeeks", it  # no #Shorts; attribution kept
long = ig_edit(I1, caption="x" * 2200)  # over 2200 once hashtags and attribution are added: refused, not cut
assert long.status_code == 200 and ig_approve(I1).status_code == 400
assert ig_edit(I1).status_code == 200 and ig_approve(I1).status_code == 200
before = inserts()
# a refused publish (Meta answered) retries; a limit defers; then it posts exactly once
ig_publish_fail.append(instagram.IGError("retry", "Instagram server error (2): try later"))
run(originals.run_due(factory))
row = pub_row(I1)
assert row["status"] == "failed_retryable" and row["upload_state"] == "" and row["attempts"] == 1 and not ig_posts, row
run(library._exec("UPDATE original_publications SET next_attempt_at = NULL WHERE id = ?", (I1,)))
ig_publish_fail.append(instagram.IGError("wait", "Instagram limit reached (4): slow down"))
run(originals.run_due(factory))
assert pub_row(I1)["status"] == "approved" and pub_row(I1)["next_attempt_at"] and not ig_posts  # deferred, not failed
run(library._exec("UPDATE original_publications SET next_attempt_at = NULL WHERE id = ?", (I1,)))
run(originals.run_due(factory))
row = pub_row(I1)
assert row["status"] == "published" and row["upload_state"] == "done" and row["approval_hash"] is None and len(ig_posts) == 1, row
assert row["platform_video_id"] == "m" + ig_posts[0] and row["url"] == f"https://www.instagram.com/reel/m{ig_posts[0]}/"
media = [p for m_, path, p in ig_calls if path.endswith("/media")][-1]
assert media["caption"] == f"agents != factory\n\n#AI\n\n{ATTRIB}" and media["media_type"] == "REELS"
assert ig_served[-1] == os.path.join(originals.ORIGINALS_DIR, f"{V5SHA}.mp4") and inserts() == before  # OpenClip's copy; nothing to YouTube
run(originals.run_due(factory))
assert len(ig_posts) == 1  # one approval, one Reel
# a publish that got no answer stops: it may be live, and Instagram has no marker to look it up by
V6, V6SHA = write("reel2.mp4", os.urandom(100_000))
I2 = post(manifest(path=V6, sha=V6SHA, targets=[{"destinationId": IG, "privacy": "public", "publishAt": None}])).json()["publications"][0]["publicationId"]
assert ig_approve(I2).status_code == 200
ig_publish_fail.append(instagram.IGError("retry", "network error talking to Instagram: ReadTimeout", unanswered=True))
run(originals.run_due(factory))
row = pub_row(I2)
assert row["status"] == "failed_terminal" and row["upload_state"] == "publishing" and "may be live" in row["error"] and len(ig_posts) == 1, row
run(originals.run_due(factory))
assert len(ig_posts) == 1 and pub_row(I2)["status"] == "failed_terminal"
# a run that died inside media_publish (row left 'uploading'/'publishing') stops too, before the claim could clear the marker
run(library._exec("UPDATE original_publications SET status = 'uploading' WHERE id = ?", (I2,)))
n = len(ig_calls)
run(originals.run_due(factory))
assert pub_row(I2)["status"] == "failed_terminal" and len(ig_calls) == n  # no Graph call at all
# a token for another account pasted while Meta was processing: not posted, back to a person
assert ig_edit(I2, title="Second").status_code == 200 and pub_row(I2)["upload_state"] == "" and ig_approve(I2).status_code == 200
def other_account():  # runs inside prepare (a worker thread), so a plain sqlite3 write
    import sqlite3
    with sqlite3.connect(database.DB_PATH) as c:
        c.execute("UPDATE destinations SET ig_user_id = '9999' WHERE id = ?", (IG,))


ig_on_media.append(other_account)
run(originals.run_due(factory))
row = pub_row(I2)
assert row["status"] == "awaiting_approval" and "account changed" in row["error"] and len(ig_posts) == 1, row
# the real _call: a timeout may have reached Meta (unanswered), a failed connect never did; the token is never in the error
import httpx  # noqa: E402
real_request, instagram.graph_call = httpx.request, None
try:
    for exc, want in ((httpx.ReadTimeout("t"), True), (httpx.ConnectError("c"), False), (httpx.ConnectTimeout("c"), False)):
        def boom(*a, _e=exc, **k):
            raise _e
        httpx.request = boom
        try:
            instagram._call("POST", "1784/media_publish", "TKN", creation_id="c1")
            raise AssertionError("no error")
        except instagram.IGError as e:
            assert e.unanswered is want and e.kind == "retry" and "TKN" not in str(e), (exc, e.unanswered)
finally:
    httpx.request, instagram.graph_call = real_request, fake_graph
e = instagram._classify(400, {"code": 190, "message": "Cannot parse access token SECRET123"}, "SECRET123")
assert e.kind == "reconnect" and "Cannot parse access token" in str(e) and "SECRET123" not in str(e), str(e)  # Meta's reason, never the token

# --- Threads destinations: the same path through graph.threads.net, a 500-character post with one topic hashtag
th_posts = []


def fake_threads(method, path, token, params):
    assert token == "THR"
    ig_calls.append((method, path, params))
    if path == "me":
        return {"id": "2001", "username": "gg.threads"}
    if path == "2001/threads_publishing_limit":
        return {"data": [{"quota_usage": 0}]}
    if path == "2001/threads":
        assert params["media_type"] == "VIDEO", params
        return {"id": f"t{len(ig_calls)}"}
    if path == "2001/threads_publish":
        if ig_publish_fail:
            raise ig_publish_fail.pop(0)
        th_posts.append(params["creation_id"])
        return {"id": "th" + params["creation_id"]}
    if params.get("fields") == "status,error_message":
        return {"status": "FINISHED"}
    if params.get("fields") == "permalink":
        return {"permalink": f"https://www.threads.net/@gg.threads/post/{path}"}
    raise AssertionError((method, path, params))


instagram.graph_call = fake_threads
TH = run(library.api_create_destination(library.DestinationIn(name="Golden Geeks Threads", platform="threads")))["id"]
assert client.put(f"/api/destinations/{TH}/originals", json={"allow_original": True, "monetised": False}, headers=browser).status_code == 200
assert client.post(f"/api/instagram/{TH}/token", json={"access_token": "THR"}, headers=browser).status_code == 200
V7, V7SHA = write("thread.mp4", os.urandom(100_000))
T1 = post(manifest(path=V7, sha=V7SHA, targets=[{"destinationId": TH, "privacy": "public", "publishAt": None}])).json()["publications"][0]["publicationId"]
assert pub_row(T1)["platform"] == "threads"
assert ig_edit(T1, hashtags=["#Shorts", "#AI", "#Agents"], caption="x" * 500).status_code == 200
r = ig_approve(T1)
assert r.status_code == 400 and "Threads allows 500" in r.text, r.text  # refused, never cut
assert ig_edit(T1, hashtags=["#Shorts", "#AI", "#Agents"]).status_code == 200 and ig_approve(T1).status_code == 200
it = next(x for x in client.get("/api/originals", headers=cookie).json() if x["id"] == T1)
assert it["instagram_caption"] == f"agents != factory\n\n#AI\n\n{ATTRIB}" and it["ig_username"] == "gg.threads", it  # one topic tag
ig_publish_fail.append(instagram.IGError("retry", "Threads server error (2): try later"))
run(originals.run_due(factory))
assert pub_row(T1)["status"] == "failed_retryable" and not th_posts
run(library._exec("UPDATE original_publications SET next_attempt_at = NULL WHERE id = ?", (T1,)))
run(originals.run_due(factory))
run(originals.run_due(factory))
row = pub_row(T1)
assert row["status"] == "published" and len(th_posts) == 1 and row["url"].startswith("https://www.threads.net/"), row
assert [p for m_, path, p in ig_calls if path == "2001/threads"][-1]["text"] == it["instagram_caption"]  # what was shown is what was sent
V8, V8SHA = write("thread2.mp4", os.urandom(100_000))
T2 = post(manifest(path=V8, sha=V8SHA, targets=[{"destinationId": TH, "privacy": "public", "publishAt": None}])).json()["publications"][0]["publicationId"]
assert ig_approve(T2).status_code == 200
ig_publish_fail.append(instagram.IGError("retry", "network error talking to Threads: ReadTimeout", unanswered=True))
run(originals.run_due(factory))
run(originals.run_due(factory))
row = pub_row(T2)
assert row["status"] == "failed_terminal" and row["upload_state"] == "publishing" and len(th_posts) == 1, row
instagram.graph_call = fake_graph

# --- formats: a post (JPEG), a Story (video, no caption), a carousel (pieces, then a parent) all go to Instagram only
ig_target = [{"destinationId": IG, "privacy": "public", "publishAt": None}]
run(library._exec("UPDATE destinations SET ig_user_id = '1784' WHERE id = ?", (IG,)))  # the token's account again (other_account above)
J1, J1SHA = write("post.jpg", b"\xff\xd8\xff" + os.urandom(4_000))
r = post(manifest(path=V5, sha=V5SHA, format="post", targets=ig_target))
assert r.status_code == 400 and "file.path must be .jpg for a post" in r.text, r.text  # a post is a picture
img = {k: v for k, v in manifest(path=J1, sha=J1SHA)["file"].items() if k not in ("durationS", "fps", "lufs", "truePeak")}
r = post(manifest(path=J1, sha=J1SHA, format="post", file=img, targets=[{"destinationId": GG, "privacy": "private", "publishAt": None}]))
assert r.status_code == 422 and "only go to an Instagram destination" in r.text, r.text  # YouTube can't take a picture
r = post(manifest(path=J1, sha=J1SHA, format="post", file=img, targets=ig_target))
assert r.status_code == 201, r.text
P1 = r.json()["publications"][0]["publicationId"]
assert ig_approve(P1).status_code == 200
n = len(ig_calls)
run(originals.run_due(factory))
media = [p for m_, path, p in ig_calls[n:] if path.endswith("/media")]
assert pub_row(P1)["status"] == "published" and len(media) == 1 and media[0]["image_url"] and "media_type" not in media[0], media
assert media[0]["caption"].startswith("agents != factory") and ig_served[-1].endswith(f"{J1SHA}.jpg")
# a Story: STORIES, and no caption is sent (a Story has none)
V9, V9SHA = write("story.mp4", os.urandom(50_000))
S1 = post(manifest(path=V9, sha=V9SHA, format="story", targets=ig_target)).json()["publications"][0]["publicationId"]
assert ig_approve(S1).status_code == 200
n = len(ig_calls)
run(originals.run_due(factory))
media = [p for m_, path, p in ig_calls[n:] if path.endswith("/media")]
assert pub_row(S1)["status"] == "published" and media == [{"media_type": "STORIES", "video_url": "https://x.trycloudflare.com/one.mp4"}], media
# a carousel: file + items; contentId is over the pieces' sha256s in order, so a reorder is another asset
J2, J2SHA = write("slide2.jpg", b"\xff\xd8\xff" + os.urandom(4_000))
pieces = [img, {**img, "path": J2, "sha256": J2SHA}, {**img, "path": V9, "sha256": V9SHA, "bytes": os.path.getsize(V9), "durationS": 3}]
csha = hashlib.sha256("\n".join(p["sha256"] for p in pieces).encode()).hexdigest()
assert post(manifest(path=J1, sha=J1SHA, format="carousel", file=img, items=pieces[1:], targets=ig_target)).status_code == 409  # file's sha isn't the id
assert post(manifest(path=J1, sha=J1SHA, format="post", file=img, items=pieces[1:], targets=ig_target)).status_code == 400  # only a carousel has items
r = post(manifest(path=J1, sha=csha, format="carousel", file=img, items=pieces[1:], targets=ig_target))
assert r.status_code == 201, r.text
C1 = r.json()["publications"][0]["publicationId"]
assert client.get(f"/api/originals/{C1}/video?i=2", headers=cookie).headers["content-type"] == "video/mp4"
assert client.get(f"/api/originals/{C1}/video?i=1", headers=cookie).headers["content-type"] == "image/jpeg"
assert ig_approve(C1).status_code == 200
n, s = len(ig_calls), len(ig_served)
run(originals.run_due(factory))
media = [p for m_, path, p in ig_calls[n:] if path.endswith("/media")]
assert pub_row(C1)["status"] == "published" and len(media) == 4 and len(ig_served) - s == 3, media  # three pieces, each served, one parent
assert [("image_url" in p, p.get("media_type"), p.get("is_carousel_item")) for p in media[:3]] == [(True, None, "true"), (True, None, "true"), (False, "VIDEO", "true")]
assert media[3]["media_type"] == "CAROUSEL" and len(media[3]["children"].split(",")) == 3 and media[3]["caption"].startswith("agents != factory")
p = run(originals._pub(C1))
assert originals.approval_hash({**p, "items": json.dumps(json.loads(p["items"])[::-1])}) != originals.approval_hash(p)  # the pieces' order is approved

# --- Instagram music: tracks come from the Audio API (Unified login only), are attached by id, and are part of the approval
TREND = ["111"]  # what Meta says is trending; a search finds 222 and 111 and, as Meta did live, says nothing about ads


def fake_audio(method, path, token, params):
    if path == "ig_audio":
        assert params["audio_type"] == "music" and params["user_id"] in ("1785", "1786")
        q = params.get("search_query")
        song = lambda i: {"audio_id": i, "title": f"Song {i}", "display_artist": "Artist A", "duration_in_ms": 90000,
                          "on_platform_audio_preview_link": f"https://www.instagram.com/reels/audio/{i}/"}
        if q:
            return {"audio": [] if q == "none" else [song("222"), song("111")]}
        return {"audio": [{**song(i), "is_ads_eligible": False} for i in TREND], "paging": {"cursors": {"after": "c"}}}
    return fake_graph(method, path, token, params)


instagram.graph_call = fake_audio
# the first ig_audio keyed a track once (last account wins): its rows move to the per-account table, a row with no account is dropped
run(library._exec("DROP TABLE IF EXISTS ig_audio"))
run(library._exec("""CREATE TABLE ig_audio (audio_id TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL, duration_ms INTEGER,
                     link TEXT NOT NULL, destination_id TEXT, trending_rank INTEGER, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL)"""))
run(library._exec("INSERT INTO ig_audio VALUES ('old','T','A',1,'l','d1',1,'x','x'), ('orphan','T','A',1,'l',NULL,NULL,'x','x')"))
run(instagram.init_schema())
run(instagram.init_schema())  # and again: nothing left to move
assert [(r["audio_id"], r["destination_id"], r["is_ads_eligible"]) for r in run(library._rows("SELECT * FROM ig_audio"))] == [("old", "d1", None)]
assert not run(library._rows("SELECT name FROM sqlite_master WHERE name = 'ig_audio_v1'"))
run(library._exec("DELETE FROM ig_audio"))
FB = run(library.api_create_destination(library.DestinationIn(name="GG Unified", platform="instagram")))["id"]
assert client.put(f"/api/destinations/{FB}/originals", json={"allow_original": True, "monetised": False}, headers=browser).status_code == 200
instagram._save_token(FB, {"access_token": "TKN", "user_id": "1785", "graph": instagram.FB_GRAPH, "refreshed_at": datetime.now().isoformat()})
run(library._exec("UPDATE destinations SET ig_user_id = '1785' WHERE id = ?", (FB,)))
r = client.get(f"/api/instagram/{FB}/audio", headers=cookie)
assert r.status_code == 200 and r.json()[0]["audio_id"] == "111", r.text
music_lib = lambda: client.get("/api/instagram/audio/library", headers=cookie).json()
assert [x["title"] for x in music_lib()] == ["Song 111"]  # trending is kept
assert client.get(f"/api/instagram/{FB}/audio?q=none", headers=cookie).json() == []
assert [t["audio_id"] for t in client.get(f"/api/instagram/{FB}/audio?q=lofi", headers=cookie).json()] == ["222", "111"]
row = {t["audio_id"]: t for t in music_lib()}
assert row["222"]["trending_rank"] is None and row["222"]["is_ads_eligible"] is None, row  # a search hit is kept too, Meta's silence stays unknown
assert row["111"]["trending_rank"] == 1 and row["111"]["is_ads_eligible"] == 0, row  # a search keeps the rank and the known flag
FB2 = run(library.api_create_destination(library.DestinationIn(name="Okapi Unified", platform="instagram")))["id"]
instagram._save_token(FB2, {"access_token": "TKN2", "user_id": "1786", "graph": instagram.FB_GRAPH, "refreshed_at": datetime.now().isoformat()})
assert client.get(f"/api/instagram/{FB2}/audio", headers=cookie).status_code == 200
assert sorted((t["audio_id"], t["destination_id"]) for t in music_lib()) == sorted([("111", FB), ("222", FB), ("111", FB2)])  # one row per account
TREND[:] = ["222"]
client.get(f"/api/instagram/{FB}/audio", headers=cookie)  # a new trend re-ranks this account only
assert [(t["audio_id"], t["trending_rank"], t["is_ads_eligible"]) for t in client.get("/api/v1/music", params={"destination": FB}, headers=cookie).json()] == \
    [("222", 1, False), ("111", None, False)]
assert [t["trending_rank"] for t in client.get("/api/v1/music", params={"destination": FB2}, headers=cookie).json()] == [1]
run(library._exec("DELETE FROM destinations WHERE id = ?", (FB2,)))
assert client.get(f"/api/instagram/{IG}/audio", headers=cookie).status_code == 502  # an Instagram Login token can't reach the library
V10, V10SHA = write("reel3.mp4", os.urandom(60_000))
A1 = post(manifest(path=V10, sha=V10SHA, targets=[{"destinationId": FB, "privacy": "public", "publishAt": None}])).json()["publications"][0]["publicationId"]
assert ig_approve(A1).status_code == 200
track = {"audio_id": "111", "title": "Song A", "artist": "Artist A", "audio_volume": 70, "video_volume": 40}
r = client.put(f"/api/originals/{A1}/audio", json=track, headers=browser)
assert r.status_code == 200 and r.json()["status"] == "awaiting_approval" and r.json()["audio"]["audio_id"] == "111", r.text  # a new track = a new approval
assert client.put(f"/api/originals/{P1}/audio", json=track, headers=browser).status_code == 400  # a post can't carry one
assert originals.format_problems({"format": "post", "audio": json.dumps(track)}) and not originals.format_problems({"format": "story", "audio": None})  # a Story's caption is allowed
assert ig_approve(A1).status_code == 200
p = run(originals._pub(A1))
assert originals.approval_hash(p) != originals.approval_hash({**p, "audio": json.dumps({**track, "audio_id": "222"})})  # the track is approved
n = len(ig_calls)
run(originals.run_due(factory))
media = [p for m_, path, p in ig_calls[n:] if path.endswith("/media")]
assert pub_row(A1)["status"] == "published" and media[0]["media_type"] == "REELS", media
assert json.loads(media[0]["audio_configuration"]) == {"audio_id": "111", "audio_volume": 70, "video_volume": 40}
instagram.graph_call = fake_graph

# --- a Trial Reel: chosen at approval on an Instagram Reel, part of the approval, sent to Meta as trial_params; YouTube refuses it
run(library._exec("UPDATE destinations SET ig_user_id = '1784' WHERE id = ?", (IG,)))  # undo the other-account check above
VT1, VT1SHA = write("trial.mp4", os.urandom(100_000))
I3 = post(manifest(path=VT1, sha=VT1SHA, targets=[{"destinationId": IG, "privacy": "public", "publishAt": None}])).json()["publications"][0]["publicationId"]
assert ig_approve(I3).status_code == 200
plain = pub_row(I3)["approval_hash"]
assert ig_edit(I3, trial=True).status_code == 200 and pub_row(I3)["status"] == "awaiting_approval"  # switching it needs a fresh approval
assert ig_approve(I3).status_code == 200 and pub_row(I3)["approval_hash"] != plain
assert next(x for x in client.get("/api/originals", headers=cookie).json() if x["id"] == I3)["trial"] is True
run(originals.run_due(factory))
reels = [p for m_, path, p in ig_calls if path.endswith("/media") and p.get("media_type") == "REELS"]
assert pub_row(I3)["status"] == "published" and json.loads(reels[-1]["trial_params"]) == {"graduation_strategy": "MANUAL"}, (pub_row(I3), reels[-1])
assert "trial_params" not in reels[0]  # an ordinary Reel never sends it
VT2, VT2SHA = write("yt-trial.mp4", os.urandom(100_000))
YT2 = post(manifest(path=VT2, sha=VT2SHA, targets=[{"destinationId": MONO, "privacy": "private", "publishAt": None}])).json()["publications"][0]["publicationId"]
r = client.put(f"/api/originals/{YT2}", json={"title": "t", "privacy": "private", "trial": True}, headers=browser)
assert r.status_code == 400 and "only an Instagram Reel" in r.text, r.text

# --- a repeat delivery to a new destination takes its own copy (a Short's link and #Shorts must not reach Instagram)
VC, VCSHA = write("per-dest-copy.mp4", os.urandom(100_000))
assert post(manifest(path=VC, sha=VCSHA, copy__title="YT title #Shorts", targets=[{"destinationId": GG, "privacy": "private", "publishAt": None}])).status_code == 201
r = post(manifest(path=VC, sha=VCSHA, copy__title="IG title", copy__caption="no link", targets=[{"destinationId": MONO, "privacy": "private", "publishAt": None}]))
assert r.status_code == 200, r.text
pubs = {p["destinationId"]: pub_row(p["publicationId"]) for p in r.json()["publications"]}
assert (pubs[MONO]["title"], pubs[MONO]["caption"]) == ("IG title", "no link") and pubs[GG]["title"] == "YT title #Shorts", pubs

# --- nothing uploads at import or startup in tests: the loop is started only from api.on_startup
import inspect  # noqa: E402
assert "originals.start()" in inspect.getsource(api.on_startup) and "create_task" not in inspect.getsource(originals.init_schema)

print("test_ingest: all checks passed")

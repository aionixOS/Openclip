"""
Self-check for authentication, authorisation, CSRF, logging redaction and the rights gate.
Everything runs against temp dirs (DB, tmp, library, secrets); nothing real is touched.
Run: .venv/bin/python test_security.py
"""
import asyncio
import inspect
import io
import logging
import os
import re
import stat
import sys
import tempfile

tmp = tempfile.mkdtemp()
for k, v in (("DB_PATH", "test.db"), ("TMP_DIR", "tmp"), ("LIBRARY_DIR", "lib"), ("OPENCLIP_SECRETS_DIR", "secrets")):
    os.environ[k] = os.path.join(tmp, v)
os.makedirs(os.path.join(tmp, "tmp"))
os.environ.pop("OPENCLIP_DEV", None)
os.environ.pop("OPENCLIP_DOCS", None)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.routing import APIRoute, APIWebSocketRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.routing import Mount  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

import api  # noqa: E402
import database  # noqa: E402
import library  # noqa: E402
import publisher  # noqa: E402
import security  # noqa: E402

assert security.SECRETS_DIR == os.environ["OPENCLIP_SECRETS_DIR"] and publisher.SECRETS == security.SECRETS_DIR

UI_ORIGIN = "http://localhost:3300"
security.ensure_tokens()
TOK = security.read_tokens()
assert set(TOK) == set(security.PRINCIPALS)
bearer = lambda p: {"Authorization": f"Bearer {TOK[p]}"}
client = TestClient(api.app, base_url="http://127.0.0.1:8000", follow_redirects=False)  # no lifespan: startup would start the queue and publisher


def login() -> str:
    """Sign in the way open.sh does: mint a one-time nonce, redeem it at /auth/login, return the session cookie value."""
    r = client.get("/auth/login", params={"t": security.mint_nonce()})
    assert r.status_code == 303, r.status_code
    client.cookies.clear()  # the test client keeps cookies; every request must carry only what it passes
    return re.match(r"oc_session=([^;]+)", r.headers["set-cookie"]).group(1)


SESSION = login()
cookie = {"cookie": f"oc_session={SESSION}"}
browser = {**cookie, "origin": UI_ORIGIN, "x-openclip-csrf": "1"}
asyncio.run(database.init_db())
asyncio.run(library.init_schema())


# --- tokens: 0600 files in a 0700 directory, distinct, constant-time compare
assert stat.S_IMODE(os.stat(security.TOKEN_DIR).st_mode) == 0o700
for p in security.PRINCIPALS:
    assert stat.S_IMODE(os.stat(security.token_file(p)).st_mode) == 0o600
assert len(set(TOK.values())) == 3 and all(len(t) >= 43 for t in TOK.values())
src = inspect.getsource(security.match_token)
assert "hmac.compare_digest" in src and "==" not in src and "return principal" not in src  # compares every principal, no early exit
assert "match_token" in inspect.getsource(security.authenticate)  # bearer tokens go through the constant-time compare
old = TOK["mcp"]
security.write_token("mcp")  # rotation: the old token stops working at once
assert client.get("/api/channels", headers={"Authorization": f"Bearer {old}"}).status_code == 401
TOK = security.read_tokens()
r = client.get("/api/channels", headers=bearer("mcp"))
assert r.status_code == 200, r.text


# --- every route has a policy
def keys(route):
    if isinstance(route, APIWebSocketRoute):
        return [("WS", route.path)]
    if isinstance(route, Mount):
        return [("GET", route.path)]
    return [(m, route.path) for m in route.methods if m not in ("HEAD", "OPTIONS")]


routes = [k for r in security.leaf_routes(api.app) for k in keys(r)]
assert len(api.app.routes) < len(routes), "app.routes only lists the wrapped routers; leaf_routes must unwrap them"
assert len(routes) > 40
missing = [k for k in routes if k not in security.POLICY]
assert not missing, f"routes without a policy: {missing}"
assert not any(p in ("/docs", "/redoc", "/openapi.json") for _, p in routes), "API docs must be off unless OPENCLIP_DOCS=1"
assert client.get("/docs", headers=bearer("ui")).status_code == 404 and client.get("/openapi.json", headers=bearer("ui")).status_code == 404


def concrete(path):
    return re.sub(r"\{[^}]+\}", "x", path) + ("/x" if path == "/files" else "")


def scope(method, path, headers=None):
    return {"type": "http", "method": method, "path": path, "root_path": "", "query_string": b"", "app": api.app,
            "headers": [(b"host", b"127.0.0.1:8000")] + [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]}


for method, path in routes:
    if method == "WS":
        continue
    allowed = security.POLICY[(method, path)]
    url = concrete(path)
    if allowed is security.PUBLIC:
        continue
    # unauthenticated: 401 (handler never runs, so nothing here has side effects)
    r = client.request(method, url, json={})
    assert r.status_code == 401, (method, path, r.status_code)
    for p in security.PRINCIPALS:
        refuse, who = security.decide(api.app, scope(method, url, bearer(p)))
        if p in allowed:
            assert refuse is None and who == p, (method, path, p, refuse)
        else:
            assert refuse and refuse[0] == 403, (method, path, p, refuse)
            assert client.request(method, url, json={}, headers=bearer(p)).status_code == 403, (method, path, p)
assert security.POLICY[("GET", "/api/projects/{project_id}")] >= {"ui", "mcp", "creative-studio"}
assert security.POLICY[("GET", "/api/library/clips/{clip_id}")] >= {"ui", "mcp", "creative-studio"}
assert security.POLICY[("POST", "/api/settings")] == security.UI

# a read route over HTTP for each principal that may use it
for p in ("ui", "mcp"):
    assert client.get("/api/dashboard", headers=bearer(p)).status_code == 200, p
assert client.get("/api/dashboard", headers=bearer("creative-studio")).status_code == 403

# the mcp principal (the agent's MCP server) only ever reads: no write route lists it
assert not [k for k, who in security.POLICY.items() if "mcp" in who and k[0] != "GET"], "mcp must stay read-only"
import originals  # noqa: E402
asyncio.run(originals.init_schema())
for path in ("/api/v1/originals", "/api/v1/destinations", "/api/v1/stats"):  # read-only views of the originals queue and upload channels (agent and Creative Studio)
    assert security.POLICY.get(("GET", path)) == security.UI_MCP_CS, path
    for p in ("ui", "mcp", "creative-studio"):
        assert client.get(path, headers=bearer(p)).status_code == 200, (path, p)
import instagram  # noqa: E402
asyncio.run(instagram.init_schema())  # Instagram's music library, read from the table only (no Graph call)
assert security.POLICY.get(("GET", "/api/v1/music")) == security.UI_MCP_CS
ig = asyncio.run(library.api_create_destination(library.DestinationIn(name="IG", platform="instagram")))
asyncio.run(library._exec("INSERT INTO ig_audio (audio_id, title, artist, duration_ms, link, destination_id, trending_rank, first_seen, last_seen) "
                          "VALUES ('a1', 'T', 'A', 1000, 'https://instagram.com/x', ?, 1, '2026-12-09', '2026-12-09')", (ig["id"],)))
for p in ("ui", "mcp", "creative-studio"):
    r = client.get("/api/v1/music", params={"destination": ig["id"]}, headers=bearer(p))
    assert r.status_code == 200 and r.json() == [{"audio_id": "a1", "title": "T", "artist": "A", "duration_ms": 1000,
                                                  "trending_rank": 1, "last_seen": "2026-12-09", "is_ads_eligible": None}], (p, r.text)
assert client.get("/api/v1/music", headers=bearer("mcp")).status_code == 400
assert client.get("/api/v1/music", params={"destination": "nope"}, headers=bearer("mcp")).status_code == 400
for method in ("POST", "PUT", "PATCH", "DELETE"):
    assert client.request(method, "/api/v1/music", json={}, headers=bearer("mcp")).status_code == 405, method
asyncio.run(library._exec("DELETE FROM ig_audio"))  # later checks take the first destination row; keep it the YouTube one
asyncio.run(library._exec("DELETE FROM destinations WHERE id = ?", (ig["id"],)))
for path in ("/api/v1/petals", "/api/v1/petals/{clip_id}"):  # Creative Studio picks petals; the agent can't
    assert security.POLICY.get(("GET", path)) == security.UI_CS, path
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert client.request(method, path, json={}, headers=bearer("mcp")).status_code == 405, (method, path)

# unmatched paths: 401 without credentials, 404 with
assert client.get("/nope").status_code == 401 and client.get("/nope", headers=bearer("mcp")).status_code == 404
# the unmatched-path / missing-policy fallbacks are default deny
assert security.decide(api.app, scope("GET", "/api/channels", {}))[0][0] == 401

# one credential per request
assert client.get("/api/channels", headers={**bearer("ui"), **cookie}).status_code == 400
assert client.get("/api/channels", headers={"cookie": "oc_session=wrong"}).status_code == 401

# --- host header (DNS rebinding)
assert client.get("/api/channels", headers={**bearer("ui"), "host": "evil.example"}).status_code == 421
assert client.get("/api/channels", headers={**bearer("ui"), "host": "localhost:8000"}).status_code == 200
assert client.get("/api/channels", headers={**bearer("ui"), "host": "127.0.0.1.evil.example"}).status_code == 421

# --- login flow: a one-time nonce becomes a random server-side session; the ui token never goes in a URL or a cookie
nonce = security.mint_nonce()
assert nonce != TOK["ui"]
r = client.get("/auth/login", params={"t": nonce})
assert r.status_code == 303 and r.headers["location"] == security.UI_URL
sc = r.headers["set-cookie"].lower()
sid = re.match(r"oc_session=([^;]+)", r.headers["set-cookie"]).group(1)
assert sid not in (TOK["ui"], nonce) and "httponly" in sc and "samesite=strict" in sc and "path=/" in sc and "max-age=2592000" in sc
assert TOK["ui"] not in r.headers["location"] + r.headers["set-cookie"]
client.cookies.clear()
assert client.get("/auth/login", params={"t": nonce}).status_code == 401  # burned: usable once
stored = open(security.SESSIONS_FILE).read()
assert sid not in stored and stat.S_IMODE(os.stat(security.SESSIONS_FILE).st_mode) == 0o600  # only the sha256 is kept, in a 0600 file
assert client.get("/api/channels", headers={"cookie": f"oc_session={sid}"}).status_code == 200
for bad in ({"t": "wrong"}, {"t": TOK["ui"]}, {"t": TOK["mcp"]}, {"t": sid}, {}):  # the long-lived tokens and a session id are not login credentials
    r = client.get("/auth/login", params=bad)
    assert r.status_code == 401 and "set-cookie" not in r.headers, bad
    client.cookies.clear()
assert client.get("/api/channels", headers={"cookie": f"oc_session={TOK['ui']}"}).status_code == 401  # the ui token is not a cookie value
assert client.get("/api/channels", headers=bearer("ui")).status_code == 200  # but still a Bearer token for scripts
# an expired nonce and an expired session are refused
expired = security.mint_nonce()
def age(d):
    for kind in d.values():
        for h in kind:
            kind[h] = 0
security._update(age)
assert client.get("/auth/login", params={"t": expired}).status_code == 401
assert client.get("/api/channels", headers={"cookie": f"oc_session={sid}"}).status_code == 401
# logout deletes the session (the cookie needs the CSRF headers, like any cookie write)
SESSION = login()
cookie = {"cookie": f"oc_session={SESSION}"}
browser = {**cookie, "origin": UI_ORIGIN, "x-openclip-csrf": "1"}
assert client.post("/auth/logout", headers=cookie).status_code == 403
assert client.post("/auth/logout", headers=browser).status_code == 200
assert client.get("/api/channels", headers=cookie).status_code == 401
# rotating the ui token deletes every session
SESSION = login()
cookie = {"cookie": f"oc_session={SESSION}"}
browser = {**cookie, "origin": UI_ORIGIN, "x-openclip-csrf": "1"}
live = security.mint_nonce()
security.write_token("ui")
TOK = security.read_tokens()
assert client.get("/api/channels", headers=cookie).status_code == 401
assert client.get("/auth/login", params={"t": live}).status_code == 401
SESSION = login()
cookie = {"cookie": f"oc_session={SESSION}"}
browser = {**cookie, "origin": UI_ORIGIN, "x-openclip-csrf": "1"}

# --- CSRF / Origin for cookie-authenticated writes
body = {"usage_rights": "none"}
assert client.put("/api/channels/x/rights", json=body, headers=cookie).status_code == 403  # no Origin, no CSRF header
assert client.put("/api/channels/x/rights", json=body, headers={**cookie, "origin": UI_ORIGIN}).status_code == 403  # no CSRF header
assert client.put("/api/channels/x/rights", json=body, headers={**cookie, "x-openclip-csrf": "1"}).status_code == 403  # no Origin
assert client.put("/api/channels/x/rights", json=body, headers={**browser, "origin": "https://evil.example"}).status_code == 403
assert client.put("/api/channels/x/rights", json=body, headers={**browser, "origin": "http://localhost:5001"}).status_code == 403  # dev origin off
assert client.put("/api/channels/x/rights", json=body, headers=browser).status_code == 404  # passes the guard; the channel doesn't exist
assert client.post("/api/production/run", headers=cookie).status_code == 403  # a body-less POST can't be forged either
assert client.get("/api/channels", headers=cookie).status_code == 200  # reads need only the cookie
# CORS: exact origins, the CSRF header allowed, nothing from replit or other dev ports
pre = lambda o: client.options("/api/channels", headers={"origin": o, "access-control-request-method": "PUT", "access-control-request-headers": "x-openclip-csrf,content-type"})
assert pre(UI_ORIGIN).status_code == 200 and pre(UI_ORIGIN).headers["access-control-allow-credentials"] == "true"
assert all(pre(o).status_code == 400 for o in ("http://localhost:3000", "http://localhost:5000", "http://localhost:5001", "https://x.replit.dev"))

# --- JSON routes refuse a text/plain body (a "simple" cross-site request)
r = client.post("/api/settings", content='{"llm_provider": "x"}', headers={**bearer("ui"), "content-type": "text/plain"})
assert r.status_code in (400, 415, 422), r.status_code

# --- WebSocket: ui cookie + allowed Origin + known project
async def seed():
    await database.init_db()
    await library.init_schema()
    await library._exec("INSERT INTO projects (id, youtube_url, title, status) VALUES ('p1', 'https://www.youtube.com/watch?v=7mjhCbFi9Wk', 'Kai Cenat Plays GTA 6', 'done')")
    ch = await library.api_create_channel(library.ChannelIn(name="Kai Cenat", youtube_url="https://www.youtube.com/@kaicenat", output_dir=tmp))
    ch2 = await library.api_create_channel(library.ChannelIn(name="Other Creator", youtube_url="https://www.youtube.com/@other", output_dir=tmp))
    dest = await library.api_create_destination(library.DestinationIn(name="Okapi Gamer", slots="12:00,18:00", timezone="Asia/Kolkata"))
    for c in (ch, ch2):
        await library.api_set_routes(c["id"], library.RoutesIn(destination_ids=[dest["id"]]))
    return ch, ch2, dest


ch, ch2, dest = asyncio.run(seed())


def ws_refused(path, headers):
    try:
        with client.websocket_connect("ws://127.0.0.1:8000" + path, headers=headers):
            return False
    except WebSocketDisconnect:
        return True


assert ws_refused("/ws/progress/p1", {**cookie, "origin": UI_ORIGIN, "host": "evil.example"})  # bad Host
assert ws_refused("/ws/progress/p1", {"origin": UI_ORIGIN})  # no cookie
assert ws_refused("/ws/progress/p1", {**cookie, "origin": "https://evil.example"})  # bad Origin
assert ws_refused("/ws/progress/p1", cookie)  # no Origin
assert ws_refused("/ws/progress/p1", {**bearer("mcp"), "origin": UI_ORIGIN})  # only ui
assert ws_refused("/ws/progress/nope", {**cookie, "origin": UI_ORIGIN})  # unknown project
try:
    with client.websocket_connect("ws://127.0.0.1:8000/ws/progress/p1", headers={**cookie, "origin": UI_ORIGIN}):
        pass
except Exception as e:
    raise AssertionError(f"ws should connect: {e!r} code={getattr(e, 'code', None)} reason={getattr(e, 'reason', None)}")

# --- /files needs ui
open(os.path.join(os.environ["TMP_DIR"], "a.txt"), "w").write("clip")
assert client.get("/files/a.txt").status_code == 401
assert client.get("/files/a.txt", headers=bearer("mcp")).status_code == 403
assert client.get("/files/a.txt", headers=bearer("creative-studio")).status_code == 403
assert client.get("/files/a.txt", headers=cookie).text == "clip"
assert client.post("/files/a.txt", headers=bearer("ui")).status_code == 403  # no policy for it

# --- OAuth callback is public (the state protects it) and the error redirect is URL-encoded
r = client.get("/api/oauth/callback", params={"error": "a&b=c#d", "state": "s"})
assert r.status_code in (302, 307) and r.headers["location"].endswith("youtube_error=a%26b%3Dc%23d"), r.headers["location"]
# the publisher status reports only whether the client file exists
st = client.get("/api/publisher/status", headers=bearer("ui")).json()
assert st["configured"] is False and "client_path" not in st and tmp not in str(st)
# connecting needs a real destination (and the ui), and prunes OAuth flows older than 15 minutes
assert client.get("/api/destinations/nope/connect", headers=bearer("ui")).status_code == 404
assert client.get("/api/destinations/nope/connect", headers=bearer("mcp")).status_code == 403
os.makedirs(publisher.SECRETS, exist_ok=True)
open(publisher.CLIENT_FILE, "w").write('{"installed": {"client_id": "x", "client_secret": "y", "auth_uri": "https://accounts.google.com/o/oauth2/auth", '
                                       '"token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": ["http://127.0.0.1:8000/api/oauth/callback"]}}')  # fake, in the temp dir
assert client.get("/api/publisher/status", headers=bearer("ui")).json()["configured"] is True
publisher._flows["old"] = (dest_id := "d", object(), 0.0)
r = client.get(f"/api/destinations/{asyncio.run(library._rows('SELECT id FROM destinations'))[0]['id']}/connect", headers=bearer("ui"))
assert r.status_code in (302, 307) and r.headers["location"].startswith("https://accounts.google.com/") and "old" not in publisher._flows and len(publisher._flows) == 1
publisher._flows["stale"] = ("d", object(), 0.0)
assert client.get("/api/oauth/callback", params={"state": "stale", "code": "c"}).headers["location"].endswith("youtube_error=expired")

# --- logging redaction
buf = io.StringIO()
h = logging.StreamHandler(buf)
h.addFilter(security.RedactTokens())
lg = logging.getLogger("t.redact")
lg.propagate, lg.level = False, logging.DEBUG
lg.addHandler(h)
for line in ("auth Bearer abc.DEF-123 end", "got ya29.a0Af_B-9xyz here", "refresh 1//0gAbC-d_e", 'body {"access_token": "S3CRET", "refresh_token":"R3", "id_token" : "I3"}',
             "GET /auth/login?t=SECRETTOKEN HTTP/1.1"):
    lg.info(line)
out = buf.getvalue()
for leak in ("abc.DEF-123", "a0Af_B-9xyz", "0gAbC-d_e", "S3CRET", "R3", "I3", "SECRETTOKEN"):
    assert leak not in out, (leak, out)
assert out.count("REDACTED") >= 7
# chatty google/oauthlib loggers are dropped below WARNING by prefix, kept at WARNING
buf2 = io.StringIO()
h2 = logging.StreamHandler(buf2)
h2.addFilter(security.RedactTokens())
for name in ("googleapiclient.discovery", "google_auth_oauthlib.flow", "google.auth.transport", "requests_oauthlib.oauth2_session", "oauthlib.oauth2"):
    g = logging.getLogger(name)
    g.addHandler(h2)
    g.setLevel(logging.DEBUG)
    g.debug("token ya29.zzz")
    g.warning("warn %s", name)
    g.removeHandler(h2)
assert "ya29" not in buf2.getvalue() and buf2.getvalue().count("warn ") == 5
# uvicorn's access log: the OAuth and login parameters are masked, others are kept
rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                        ("127.0.0.1:1", "GET", "/api/oauth/callback?state=ST&code=4%2F0AX&iss=https%3A%2F%2Fa&q=keep&t=LOGIN&token=TT&access_token=AT&refresh_token=RT&id_token=IT", "1.1", 303), None)
assert security.RedactQuery().filter(rec)
line = rec.getMessage()
for leak in ("ST", "4%2F0AX", "LOGIN", "TT&", "AT&", "RT&", "IT ", "https%3A%2F%2Fa"):
    assert leak not in line.replace("STATE", ""), (leak, line)
assert "q=keep" in line and line.count("REDACTED") == 8, line
assert logging.getLogger().level == logging.INFO

# --- rights gate: documented usage rights are required at approval, slot scheduling and every upload
import strategies  # noqa: E402


async def clip(cid, channel):
    path = os.path.join(tmp, f"{cid}.mp4")
    open(path, "wb").write(b"\0" * 1024)
    meta = {"title": "Kai Cenat loses it in GTA 6", "hook": "he did not see that", "description": "Kai Cenat panics.",
            "hashtags": ["#KaiCenat", "#GTA6", "#Shorts"], "keywords": ["Kai Cenat", "GTA 6"]}
    await library.register_clip(clip_id=cid, project_id="p1", channel_id=channel["id"], abs_path=path, thumbnail_path=None, start=0, end=30,
                                meta=meta, reason="", viral_score=8, face_count=1, layout_mode="facecam_stacked", caption_style="viral_word")


async def pub(cid):
    return (await library._rows("SELECT * FROM publications WHERE clip_id = ? AND destination_id = ?", (cid, dest["id"])))[0]


asyncio.run(clip("r1", ch))
assert library.source_rights_ok({"channel_id": None})[0] is False
assert library.source_rights_ok({"channel_id": "c", "source_rights": "permission", "source_rights_evidence": ""})[0] is False
assert library.source_rights_ok({"channel_id": "c", "source_rights": "own", "source_rights_evidence": "mine"}) == (True, "")

# 1. approval is refused with the reason (409), single and bulk
assert asyncio.run(library.get_library_clip("r1"))["source_rights"] == "none"
r = client.patch("/api/library/clips/r1", json={"review_status": "ready"}, headers=bearer("ui"))
assert r.status_code == 409 and "no documented usage rights" in r.json()["detail"], r.text
bulk = client.post("/api/library/clips/bulk-status", json={"clip_ids": ["r1"], "review_status": "ready"}, headers=bearer("ui")).json()
assert bulk["updated"] == 0 and "r1" in bulk["skipped"] and "usage rights" in bulk["skipped"]["r1"][0]
assert asyncio.run(library.get_library_clip("r1"))["review_status"] == "generated"

# 2. no slot is assigned even if something marks it approved behind the API's back
asyncio.run(library._exec("UPDATE clips SET review_status = 'ready' WHERE id = 'r1'"))
asyncio.run(library._apply_review("r1", "ready"))
p = asyncio.run(pub("r1"))
assert p["status"] == "not_uploaded" and p["scheduled_at"] is None
asyncio.run(library._exec("UPDATE clips SET review_status = 'generated' WHERE id = 'r1'"))

# only the ui principal can record rights, and evidence is required unless the status is none
url = f"/api/channels/{ch['id']}/rights"
for who in ("mcp", "creative-studio"):
    assert client.put(url, json={"usage_rights": "permission", "evidence": "email"}, headers=bearer(who)).status_code == 403
assert client.put(url, json={"usage_rights": "permission"}, headers=browser).status_code == 400
assert client.put(url, json={"usage_rights": "permission", "evidence": "  "}, headers=browser).status_code == 400
assert client.put(url, json={"usage_rights": "maybe", "evidence": "x"}, headers=browser).status_code == 400
assert asyncio.run(library.get_channel(ch["id"]))["usage_rights"] == "none"
r = client.put(url, json={"usage_rights": "permission", "evidence": "email from the creator's manager, 2026-11-01"}, headers=browser)
row = r.json()
assert r.status_code == 200 and row["usage_rights"] == "permission" and row["usage_rights_by"] == "ui" and row["usage_rights_at"], row
assert client.get("/api/library/clips/r1", headers=bearer("mcp")).json()["source_rights"] == "permission"

# with rights recorded, approval schedules into a slot
r = client.patch("/api/library/clips/r1", json={"review_status": "ready"}, headers=bearer("ui"))
assert r.status_code == 200 and r.json()["publications"][0]["status"] == "scheduled", r.text

# 3. the publisher re-checks just before the upload: rights withdrawn (or never recorded for an old approval) -> no upload
calls = []
publisher.service_factory = lambda d: calls.append(d) or (_ for _ in ()).throw(AssertionError("YouTube must not be called"))
asyncio.run(library._exec("UPDATE channels SET usage_rights = 'none' WHERE id = ?", (ch["id"],)))
asyncio.run(library._exec("UPDATE publications SET scheduled_at = '2020-01-01 10:00' WHERE clip_id = 'r1'"))
asyncio.run(publisher.tick())
p = asyncio.run(pub("r1"))
assert not calls and p["status"] == "not_uploaded" and p["scheduled_at"] is None and "no documented usage rights" in p["error"], p
assert p["platform_video_id"] == ""

# already uploaded / scheduled-on-YouTube publications are not touched, even for a source without rights
asyncio.run(clip("r2", ch2))
asyncio.run(library._exec("UPDATE clips SET review_status = 'ready' WHERE id = 'r2'"))
asyncio.run(library._exec("""UPDATE publications SET status = 'scheduled', platform_video_id = 'vidX', upload_state = 'done', scheduled_at = '2099-01-01 18:00',
                             url = 'https://www.youtube.com/shorts/vidX' WHERE clip_id = 'r2'"""))
before = asyncio.run(pub("r2"))
asyncio.run(publisher.tick())
after = asyncio.run(pub("r2"))
assert not calls and before == after and after["status"] == "scheduled" and after["error"] is None, after

# the other principals' tokens can read but never change rights (already asserted); the UI field is returned for display
assert "source_rights_evidence" in client.get("/api/library/clips", headers=bearer("mcp")).json()[0]

# --- review fixes
# M1: a ui "publish now" on an uploaded video must not reach YouTube when the source has no documented rights
from datetime import timedelta  # noqa: E402
yt_calls = []


class _Exec:
    def __init__(self, name): self.name = name
    def execute(self):
        yt_calls.append(self.name)
        return {"items": [{"id": "vidM", "status": {"privacyStatus": "public"}}]}


class _Videos:
    def update(self, **kw): return _Exec("update")
    def list(self, **kw): return _Exec("list")


class _YT:
    def videos(self): return _Videos()


publisher.service_factory = lambda d: _YT()
asyncio.run(clip("m1", ch2))  # ch2 has no rights
asyncio.run(library._exec("UPDATE clips SET review_status = 'ready' WHERE id = 'm1'"))
far = "2099-01-01 18:00"
asyncio.run(library._exec("""UPDATE publications SET status='scheduled', platform_video_id='vidM', upload_state='done', scheduled_at=?, yt_publish_at=?
                             WHERE clip_id='m1'""", (far, publisher.publish_at_utc(far, "Asia/Kolkata"))))
now_local = library.local_now("Asia/Kolkata").strftime("%Y-%m-%d %H:%M")
r = client.put(f"/api/library/clips/m1/publications/{dest['id']}", headers=browser,
               json={"status": "scheduled", "scheduled_at": now_local, "platform_video_id": "vidM"})
assert r.status_code == 409 and "usage rights" in r.json()["detail"], r.text  # the API refuses the reschedule
# even if the row was changed behind the API's back, sync_schedules makes no YouTube call and says why
asyncio.run(library._exec("UPDATE publications SET scheduled_at = ? WHERE clip_id = 'm1'", (now_local,)))
yt_calls.clear()
asyncio.run(publisher.sync_schedules())
assert yt_calls == [], yt_calls
mp = asyncio.run(library._rows("SELECT status, error, yt_publish_at FROM publications WHERE clip_id = 'm1'"))[0]
assert mp["status"] == "scheduled" and "usage rights" in mp["error"] and mp["yt_publish_at"] != "public", mp
# with rights recorded the same reschedule goes through
asyncio.run(library._exec("UPDATE channels SET usage_rights = 'own', usage_rights_evidence = 'ours' WHERE id = ?", (ch2["id"],)))
asyncio.run(publisher.sync_schedules())
assert "update" in yt_calls

# L1: pointing a channel at another creator resets its recorded rights
r = client.put(f"/api/channels/{ch2['id']}/rights", json={"usage_rights": "own", "evidence": "ours"}, headers=browser)
assert r.json()["usage_rights"] == "own"
body = {k: ch2[k] for k in ("title_filter", "live_minutes", "max_videos_per_run", "clips_per_video", "caption_style", "notes", "copy_style", "exclude_filter")}
body.update(name="Other Creator", youtube_url=ch2["youtube_url"], output_dir=tmp, active=True, record_live=False)
assert client.put(f"/api/channels/{ch2['id']}", json=body, headers=browser).json()["usage_rights"] == "own"  # same creator: kept
body["youtube_url"] = "https://www.youtube.com/@someoneelse"
moved = client.put(f"/api/channels/{ch2['id']}", json=body, headers=browser).json()
assert moved["usage_rights"] == "none" and moved["usage_rights_evidence"] == "" and moved["usage_rights_at"] is None, moved

# L2: fail closed. A route the guard cannot map to a policy row is 403 for any authenticated caller; 404 only if nothing matches
from fastapi import APIRouter  # noqa: E402
late = APIRouter()
late.frontend("/admin", directory=tmp)
api.app.include_router(late)
open(os.path.join(tmp, "index.html"), "w").write("<h1>x</h1>")
for who in ("ui", "mcp", "creative-studio"):
    assert client.get("/admin/index.html", headers=bearer(who)).status_code == 403, who
assert client.get("/admin/index.html", headers={**browser}).status_code == 403
r = client.post("/admin/index.html", headers=browser); assert r.status_code == 403, (r.status_code, r.text)
assert client.get("/admin/index.html").status_code == 401
assert client.get("/really-nothing", headers=bearer("ui")).status_code == 404


@api.app.get("/late-route")  # added after the guard first ran: no policy, so refused (the route list must not go stale)
async def _late():
    return {"ok": 1}
assert client.get("/late-route", headers=bearer("ui")).status_code == 403

# L3: tracebacks and lowercase bearer are redacted
buf3 = io.StringIO()
h3 = logging.StreamHandler(buf3)
h3.setFormatter(logging.Formatter("%(message)s"))
h3.addFilter(security.RedactTokens())
lg3 = logging.getLogger("t.exc")
lg3.propagate = False
lg3.addHandler(h3)
try:
    raise RuntimeError("401 https://x/token?code=4/0AXcode with Bearer ya29.a0SECRETACCESS refresh 1//0gREFRESH")
except RuntimeError:
    lg3.exception("callback failed")
lg3.info("authorization: bearer lowercasetoken123 and BEARER upper456", stack_info=True)
out3 = buf3.getvalue()
for leak in ("4/0AXcode", "ya29.a0SECRETACCESS", "1//0gREFRESH", "lowercasetoken123", "upper456"):
    assert leak not in out3, (leak, out3)
assert "Traceback" in out3 and "RuntimeError" in out3  # still a useful traceback
assert logging.getLogger("httpx2").level >= logging.WARNING

# L5: token files: unique 0600 temp, create-only on first start, 0700 parent created
import subprocess  # noqa: E402
d = tempfile.mkdtemp()
security.TOKEN_DIR = os.path.join(d, "api")
os.makedirs(security.TOKEN_DIR, mode=0o700)
stale = security.token_file("mcp") + ".tmp"
open(stale, "w").close()
os.chmod(stale, 0o644)
security.write_token("mcp")
assert stat.S_IMODE(os.stat(security.token_file("mcp")).st_mode) == 0o600
assert not [f for f in os.listdir(security.TOKEN_DIR) if f.endswith(".tmp") and f != "mcp.token.tmp"]  # no stray temp files
fresh = os.path.join(tempfile.mkdtemp(), "secrets")
security.TOKEN_DIR, security.SECRETS_DIR = os.path.join(fresh, "api"), fresh
security.ensure_tokens()
assert stat.S_IMODE(os.stat(fresh).st_mode) == 0o700 and stat.S_IMODE(os.stat(security.TOKEN_DIR).st_mode) == 0o700
security.TOKEN_DIR, security.SECRETS_DIR = os.path.join(os.environ["OPENCLIP_SECRETS_DIR"], "api"), os.environ["OPENCLIP_SECRETS_DIR"]
child = ("import sys; sys.path.insert(0, %r); import security; security.ensure_tokens(); print(security.read_tokens()['ui'])" % os.path.dirname(os.path.abspath(__file__)))
for _ in range(12):  # four first-start writers at once: nobody crashes, everybody sees the winner's token
    race = os.path.join(tempfile.mkdtemp(), "s")
    ps = [subprocess.Popen([sys.executable, "-c", child], env={**os.environ, "OPENCLIP_SECRETS_DIR": race}, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
    res = [p.communicate() for p in ps]
    final = open(os.path.join(race, "api", "ui.token")).read().strip()
    assert all(p.returncode == 0 for p in ps), [e for _, e in res]
    assert all(o.strip() == final for o, _ in res), (res, final)

# Host: malformed is 400 (not a 500), other hosts 421, case-insensitive localhost
quiet = TestClient(api.app, base_url="http://127.0.0.1:8000", follow_redirects=False, raise_server_exceptions=False)
for host, want in (("[", 400), ("evil@127.0.0.1", 400), ("127.0.0.1#.evil", 400), ("localhost:8000, evil.com", 400), ("127.0.0.1:99999", 400),
                   ("LOCALHOST:8000", 200), ("localhost.:8000", 421), ("evil.example", 421), ("", 421)):
    got = quiet.get("/api/channels", headers={**bearer("mcp"), "host": host}).status_code
    assert got == want, (host, got, want)

print("test_security: all checks passed")

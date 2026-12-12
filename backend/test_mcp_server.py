"""
Self-check for mcp_server.py, the read-only MCP server for agents. Runs against temp dirs (DB, library, secrets) and an
in-process OpenClip (TestClient); the stdio check uses a closed loopback port. Nothing real is touched.
Run: .venv/bin/python test_mcp_server.py
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import uuid

tmp = tempfile.mkdtemp()
for k, v in (("DB_PATH", "test.db"), ("TMP_DIR", "tmp"), ("LIBRARY_DIR", "lib"), ("OPENCLIP_SECRETS_DIR", "secrets")):
    os.environ[k] = os.path.join(tmp, v)
os.makedirs(os.path.join(tmp, "tmp"))
for k in ("OPENCLIP_DEV", "OPENCLIP_DOCS", "OPENCLIP_ORIGINALS_DIR", "OPENCLIP_URL"):
    os.environ.pop(k, None)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
import database  # noqa: E402
import library  # noqa: E402
import mcp_server  # noqa: E402
import originals  # noqa: E402
import publisher  # noqa: E402
import security  # noqa: E402

run = asyncio.run
security.ensure_tokens()
TOK = security.read_tokens()
MCP = TOK["mcp"]
client = TestClient(api.app, base_url="http://127.0.0.1:8000", follow_redirects=False)  # no lifespan: nothing starts uploading
run(database.init_db())
run(library.init_schema())
run(originals.init_schema())

# --- data: two destinations (one connected), one original awaiting approval, one approved and scheduled
GG, MONO = str(uuid.uuid4()), str(uuid.uuid4())
for did, name, allow, mon in ((GG, "Gadget Garage", 1, 0), (MONO, "Money Channel", 0, 1)):
    run(library._exec("INSERT INTO destinations (id, name, created_at, allow_original, monetised, yt_channel_id) VALUES (?,?,?,?,?,?)",
                      (did, name, library.now(), allow, mon, "UCsecretaccount")))
os.makedirs(publisher.SECRETS, exist_ok=True)
open(publisher.token_path(GG), "w").write('{"refresh_token": "1//googlerefresh"}')
SHA = "ab" * 32
CID = f"sha256:{SHA}"
HASH = "f" * 64
manifest = {"rights": {"publishable": True, "commercial": True, "assets": [], "attribution": ["Kevin MacLeod"]},
            "file": {"path": "/Users/someone/export/essay.mp4"}, "copy": {"hook": "the hook"}}
run(library._exec("INSERT INTO original_assets (id, content_id, status, path, manifest, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                  ("a1", CID, "ready_for_approval", "/Users/someone/lib/x.mp4", json.dumps(manifest), library.now(), library.now())))
for pid, did, status, h, at in (("p1", GG, "awaiting_approval", None, None), ("p2", MONO, "approved", HASH, "2026-12-01T10:00:00Z")):
    run(library._exec("""INSERT INTO original_publications (id, asset_id, destination_id, platform, status, title, description, privacy,
                         publish_at, approval_hash, approved_by, approved_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (pid, "a1", did, "youtube", status, "The Next Software Factory", "a secret description", "private", at, h,
                       "ui" if h else None, "2026-11-30T08:00:00Z" if h else None, library.now(), library.now())))

# --- the transport: every request the server makes goes through here, and is recorded
sent = []


def transport(method, url, headers):
    sent.append((method, url, headers.get("Authorization") == f"Bearer {MCP}"))
    r = client.request(method, url, headers=headers)
    return r.status_code, r.content


srv = mcp_server.Server("http://127.0.0.1:8000", transport)


def rpc(method, params=None, id=1):
    msg = {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {}), **({"id": id} if id is not None else {})}
    out = srv.receive(json.dumps(msg))
    assert out is None or MCP not in out, "token leaked"
    return None if out is None else json.loads(out)


def call(name, args=None):
    r = rpc("tools/call", {"name": name, "arguments": args or {}})
    assert "result" in r, r
    return r["result"]


def data(result):
    assert result.get("isError") is not True, result
    return json.loads(result["content"][0]["text"])


# --- handshake
r = rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}})
assert r["id"] == 1 and r["result"]["protocolVersion"] == "2025-06-18" and "tools" in r["result"]["capabilities"], r
assert r["result"]["serverInfo"]["name"] == "openclip"
assert rpc("notifications/initialized", id=None) is None  # a notification gets no answer
assert rpc("ping")["result"] == {}
tools = rpc("tools/list")["result"]["tools"]
assert {t["name"] for t in tools} == {"list_originals", "get_original", "list_destinations", "publication_status"}, tools
assert all(t["inputSchema"]["type"] == "object" and t["description"] for t in tools)
assert not any(w in t["name"] for t in tools for w in ("approve", "edit", "set", "update", "delete", "connect", "ingest"))

# --- list_originals: allowlisted fields only
pubs = data(call("list_originals"))
assert len(pubs) == 2
assert set(pubs[0]) == {"publicationId", "contentId", "title", "destinationId", "destinationName", "platform", "status", "privacy",
                        "publishAt", "approved", "approvedAt", "url", "error", "attempts", "updatedAt"}, set(pubs[0])
by = {p["publicationId"]: p for p in pubs}
assert by["p1"]["status"] == "awaiting_approval" and by["p1"]["approved"] is False and by["p1"]["destinationName"] == "Gadget Garage"
assert by["p2"]["approved"] is True and by["p2"]["publishAt"] == "2026-12-01T10:00:00Z" and by["p2"]["privacy"] == "private"
raw = client.get("/api/v1/originals", headers={"Authorization": f"Bearer {MCP}"}).text
for secret in (HASH, "/Users/someone", "a secret description", "Kevin MacLeod", "UCsecretaccount", "rights", "the hook"):
    assert secret not in raw, secret

# --- get_original and publication_status
a = data(call("get_original", {"contentId": CID}))
assert a["contentId"] == CID and {p["destinationId"] for p in a["publications"]} == {GG, MONO}
st = data(call("publication_status", {"contentId": CID}))
assert {p["status"] for p in st["publications"]} == {"awaiting_approval", "approved"}
st = data(call("publication_status"))
assert st["counts"] == {"awaiting_approval": 1, "approved": 1}, st
missing = call("get_original", {"contentId": "sha256:" + "0" * 64})
assert missing["isError"] is True and "404" in missing["content"][0]["text"]
for bad in ("../api/settings", "sha256:" + "0" * 63, "sha256:" + "A" * 64, 5, None):
    n = len(sent)
    res = call("get_original", {"contentId": bad})
    assert res["isError"] is True and len(sent) == n, bad  # refused before any request

# --- list_destinations: no account, no token data
ds = data(call("list_destinations"))
assert ds == [{"id": GG, "name": "Gadget Garage", "allowOriginal": True, "monetised": False, "platform": "youtube", "connected": True},
              {"id": MONO, "name": "Money Channel", "allowOriginal": False, "monetised": True, "platform": "youtube", "connected": False}], ds
raw = client.get("/api/v1/destinations", headers={"Authorization": f"Bearer {MCP}"}).text
assert "UCsecretaccount" not in raw and "googlerefresh" not in raw

# --- only GETs, always with the mcp token
assert sent and all(m == "GET" and authed for m, _, authed in sent), sent

# --- no writes: unknown tools are JSON-RPC errors and send nothing
n = len(sent)
for name in ("approve", "approve_original", "update_original", "ingest"):
    r = rpc("tools/call", {"name": name, "arguments": {"pubId": "p1"}})
    assert r["error"]["code"] == -32602, r
assert len(sent) == n
assert rpc("resources/list")["error"]["code"] == -32601
# and the token the server holds is refused on every write route that matters
mcp_h = {"Authorization": f"Bearer {MCP}"}
assert client.post("/api/originals/p1/approve", headers=mcp_h).status_code == 403
assert client.put("/api/originals/p1", json={"title": "x"}, headers=mcp_h).status_code == 403
assert client.put(f"/api/destinations/{GG}/originals", json={"allow_original": True, "monetised": False}, headers=mcp_h).status_code == 403
assert client.post("/api/v1/ingest", json={}, headers=mcp_h).status_code == 403
assert client.get("/api/originals", headers=mcp_h).status_code == 403

# --- protocol errors
assert json.loads(srv.receive("{not json"))["error"]["code"] == -32700
assert json.loads(srv.receive("[]"))["error"]["code"] == -32600
assert srv.receive(json.dumps({"jsonrpc": "2.0", "id": 9, "result": {}})) is None  # a response from the client: ignored
for params in ([1], "x", {"name": ["list_originals"]}):  # malformed params: an error reply, never a crash
    assert "error" in json.loads(srv.receive(json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": params})))
assert data(call("list_originals")) == pubs  # still serving

# --- the token never leaves the process, even when OpenClip or the network echoes it
for leak in (lambda m, u, h: (_ for _ in ()).throw(OSError(f"connection reset {h['Authorization']}")),
             lambda m, u, h: (500, json.dumps({"detail": f"oops {MCP}"}).encode()),
             lambda m, u, h: (200, json.dumps([{"title": MCP}]).encode())):
    out = mcp_server.Server("http://127.0.0.1:8000", leak).receive(
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_originals", "arguments": {}}}))
    assert MCP not in out and "REDACTED" in out

# --- the mcp token file must be private
os.chmod(security.token_file("mcp"), 0o644)
r = call("list_originals")
assert r["isError"] is True and "0600" in r["content"][0]["text"]
os.chmod(security.token_file("mcp"), 0o600)

# --- only loopback http
for url in ("http://example.com:8000", "https://127.0.0.1:8000", "http://10.0.0.1:8000", "http://user:pw@127.0.0.1:8000",
            "http://127.0.0.1.evil.com", "http://[::1]:8000", "ftp://localhost", "http://localhost:8000/api"):
    try:
        mcp_server.Server(url, transport)
        raise AssertionError(url)
    except ValueError:
        pass
for url in ("http://127.0.0.1:8000", "http://localhost:3300/", "http://127.0.0.1"):
    mcp_server.Server(url, transport)

# --- the real transport (http.client) against a loopback stub: GET, token, a Host OpenClip accepts, and redirects not followed
import http.server  # noqa: E402
import threading  # noqa: E402

seen = []


class Stub(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        seen.append((self.command, self.path, self.headers.get("Authorization") == f"Bearer {MCP}", self.headers.get("Host")))
        if self.path == "/api/v1/destinations":
            self.send_response(302)
            self.send_header("Location", "/stolen")
            self.end_headers()
            return
        body = b"[]"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


stub = http.server.HTTPServer(("127.0.0.1", 0), Stub)
threading.Thread(target=stub.serve_forever, daemon=True).start()
real = mcp_server.Server(f"http://127.0.0.1:{stub.server_port}")
r = json.loads(real.receive(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_originals"}})))
assert data(r["result"]) == []
r = json.loads(real.receive(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_destinations"}})))
assert r["result"]["isError"] is True and "302" in r["result"]["content"][0]["text"], r
stub.shutdown()
assert seen == [("GET", "/api/v1/originals", True, f"127.0.0.1:{stub.server_port}"),
                ("GET", "/api/v1/destinations", True, f"127.0.0.1:{stub.server_port}")], seen  # /stolen never requested

# --- real stdio: handshake, bad JSON, unknown tool, a backend that isn't there, EOF exits
with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]  # closed again before the server connects: nothing listens
env = {**os.environ, "OPENCLIP_URL": f"http://127.0.0.1:{port}"}
lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
         {"jsonrpc": "2.0", "method": "notifications/initialized"},
         {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
         "{bad",
         {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "approve", "arguments": {}}},
         {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_originals", "arguments": {}}}]
stdin = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines) + "\n"
p = subprocess.run([sys.executable, os.path.join(HERE, "mcp_server.py")], input=stdin, capture_output=True, text=True, env=env, timeout=60)
assert p.returncode == 0, p.stderr
assert MCP not in p.stdout + p.stderr
out = [json.loads(line) for line in p.stdout.splitlines()]
assert [o.get("id") for o in out] == [1, 2, None, 3, 4], out
assert len(out[1]["result"]["tools"]) == 4 and out[2]["error"]["code"] == -32700 and out[3]["error"]["code"] == -32602
assert out[4]["result"]["isError"] is True and "reach OpenClip" in out[4]["result"]["content"][0]["text"], out[4]

p = subprocess.run([sys.executable, os.path.join(HERE, "mcp_server.py")], input="", capture_output=True, text=True,
                   env={**env, "OPENCLIP_URL": "http://example.com:8000"}, timeout=60)
assert p.returncode == 2 and p.stdout == "" and "loopback" in p.stderr, (p.returncode, p.stdout, p.stderr)

print("test_mcp_server: all checks passed")

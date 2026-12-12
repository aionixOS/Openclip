"""
style_library.py: the Library page's routes are ui-only and read-only, a demo is served only as an .mp4 under cs-projects,
and Creative Studio is reported unavailable (never an error) when its MCP server can't answer.
Run: .venv/bin/python test_style_library.py
"""
import asyncio
import json
import os
import sys
import tempfile

tmp = tempfile.mkdtemp()
for k, v in (("DB_PATH", "test.db"), ("TMP_DIR", "tmp"), ("LIBRARY_DIR", "lib"), ("OPENCLIP_SECRETS_DIR", "secrets")):
    os.environ[k] = os.path.join(tmp, v)
os.makedirs(os.path.join(tmp, "tmp"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi.testclient import TestClient  # noqa: E402

import api  # noqa: E402
import database  # noqa: E402
import instagram  # noqa: E402
import library  # noqa: E402
import security  # noqa: E402
import style_library as sl  # noqa: E402

security.ensure_tokens()
TOK = security.read_tokens()
bearer = lambda p: {"Authorization": f"Bearer {TOK[p]}"}
client = TestClient(api.app, base_url="http://127.0.0.1:8000")
get = lambda path, p="ui": client.get(path, headers=bearer(p))

cs = os.path.join(tmp, "cs")  # cs-projects: demos may live anywhere under it, e.g. a run folder in originals/
root = os.path.join(cs, "_library", "reel-styles")
sl.ROOT, sl.DEMO_ROOT = root, cs


def put(rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


assert get("/api/style-library/reel-styles").status_code == 404  # no library yet: a clear 404, not a crash

put("inside/demo/out.mp4", "MP4")
put("../../originals/okapi/run/out/final.mp4", "RUN")
put("../../p/studio.json", "{}")
put("inside/STYLE.md", "# Inside\n\n## 1. Style identity\n\nDark.\n")
with open(os.path.join(tmp, "secret.mp4"), "w") as f:
    f.write("SECRET")
os.makedirs(os.path.join(root, "linked"))
os.symlink(os.path.join(tmp, "secret.mp4"), os.path.join(root, "linked", "demo.mp4"))
put("INDEX.json", json.dumps({"updated": "2026-12-08", "styles": [
    {"id": "inside", "status": "demo-rendered", "demo": "inside/demo/out.mp4", "benchmarks": ["bm-inside-1"]},
    {"id": "run", "status": "demo-rendered", "demo": "../../originals/okapi/run/out/final.mp4"},  # a run folder under cs-projects
    {"id": "outside", "status": "demo-rendered", "demo": "../../../secret.mp4"},    # INDEX points outside cs-projects
    {"id": "notvideo", "status": "demo-rendered", "demo": "../../p/studio.json"},  # inside cs-projects, but not a video
    {"id": "absolute", "status": "demo-rendered", "demo": os.path.join(tmp, "secret.mp4")},
    {"id": "linked", "status": "demo-rendered", "demo": "linked/demo.mp4"},       # inside by name, outside by symlink
    {"id": "../escape", "status": "spec-only", "demo": None},                      # not a slug: never listed or used
]}))
put("benchmarks.json", json.dumps({"checked": "2026-12-08", "styles": {"inside": [{"id": "bm-inside-1", "metrics": {"likes": "146k", "views": None}, "weak": "flat"}]}}))
put("ROADMAP.md", "# Roadmap\n")

# --- the list: STYLE.md and benchmarks attached as written, demo_served only for .mp4 files under cs-projects
r = get("/api/style-library/reel-styles")
assert r.status_code == 200, r.text
d = r.json()
by = {s["id"]: s for s in d["styles"]}
assert set(by) == {"inside", "run", "outside", "notvideo", "absolute", "linked"}, by.keys()
assert by["inside"]["markdown"].startswith("# Inside") and by["inside"]["demo_served"] is True and by["run"]["demo_served"] is True
assert by["inside"]["benchmark_items"][0]["metrics"] == {"likes": "146k", "views": None}  # numbers exactly as recorded
assert not any(by[i]["demo_served"] for i in ("outside", "notvideo", "absolute", "linked"))
assert d["roadmap"] == "# Roadmap\n" and d["captionPreset"] is None and d["benchmarksChecked"] == "2026-12-08"

# --- the demo route: served from anywhere under cs-projects, refused for every escape
r = get("/api/style-library/reel-styles/inside/demo")
assert r.status_code == 200 and r.content == b"MP4" and r.headers["content-type"] == "video/mp4"
r = client.get("/api/style-library/reel-styles/inside/demo", headers={**bearer("ui"), "Range": "bytes=0-1"})
assert r.status_code == 206 and r.content == b"MP", r.status_code  # the <video> element seeks with Range requests
assert get("/api/style-library/reel-styles/run/demo").content == b"RUN"
for sid in ("outside", "notvideo", "absolute", "linked"):
    r = get(f"/api/style-library/reel-styles/{sid}/demo")
    assert r.status_code == 404 and b"SECRET" not in r.content and r.content != b"{}", (sid, r.status_code)
assert get("/api/style-library/reel-styles/Not_A_Slug/demo").status_code == 400
assert get("/api/style-library/reel-styles/unknown/demo").status_code == 404
for url in ("/api/style-library/reel-styles/..%2F..%2Fsecret/demo", "/api/style-library/reel-styles/../../secret.mp4/demo"):
    r = get(url)
    assert r.status_code in (400, 403, 404) and b"SECRET" not in r.content, (url, r.status_code)

# --- ui only: agents and Creative Studio are refused, and nothing here accepts a write
for path in ("/api/style-library/reel-styles", "/api/style-library/reel-styles/inside/demo", "/api/style-library/creative-studio", "/api/style-library/music-accounts"):
    assert security.POLICY[("GET", path.replace("inside", "{style_id}"))] == security.UI, path
    for p in ("mcp", "creative-studio"):
        assert get(path, p).status_code == 403, (path, p)
    assert client.get(path).status_code == 401, path
    assert client.post(path, headers=bearer("ui"), json={}).status_code in (403, 405), path

# --- post styles: style folders (style.css + meta.json) sorted by name; a sample is served by id and number, never a path
from fastapi import HTTPException  # noqa: E402

post = os.path.join(cs, "_library", "carousel-styles")
sl.CAROUSEL_ROOT = post
assert get("/api/style-library/post-styles").status_code == 404  # no library yet


def put_post(rel, data):
    path = os.path.join(post, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


put_post("neon/style.css", b"")
put_post("neon/meta.json", json.dumps({"name": "Neon", "mood": ["night"], "topics": ["gaming"], "fonts": ["Futura"], "ai_art": "none"}).encode())
put_post("neon/sample/slide-01.jpg", b"S1")
put_post("neon/sample/slide-02.jpg", b"S2")
put_post("neon/sample/contact.jpg", b"STRIP")
put_post("neon/sample/notes.txt", b"")
put_post("neon-hollow/style.css", b"")
put_post("neon-hollow/meta.json", json.dumps({"name": "Neon Hollow", "extends": "neon", "mood": [], "topics": [], "fonts": [], "ai_art": "optional"}).encode())
put_post("aurora/style.css", b"")
put_post("aurora/meta.json", json.dumps({"name": "Aurora"}).encode())
put_post("cssonly/style.css", b"")  # no meta.json: not a style
put_post("Not_Slug/style.css", b"")
put_post("Not_Slug/meta.json", b"{}")
put_post("base.css", b"")
put_post("render.mjs", b"")
put_post("README.md", b"# Post styles\n")
put_post("history.json", json.dumps({"okapi-gamer": ["neon"]}).encode())
os.symlink(os.path.join(tmp, "secret.mp4"), os.path.join(post, "neon", "sample", "slide-03.jpg"))  # inside by name, outside by symlink
r = get("/api/style-library/post-styles")
assert r.status_code == 200, r.text
d = r.json()
assert [s["id"] for s in d["styles"]] == ["aurora", "neon", "neon-hollow"], d["styles"]
by = {s["id"]: s for s in d["styles"]}
assert by["neon"]["samples"] == 3 and by["neon-hollow"]["samples"] == 0 and by["neon-hollow"]["extends"] == "neon" and by["neon"]["extends"] is None
assert by["neon-hollow"]["ai_art"] == "optional" and by["aurora"]["mood"] == [] and by["neon"]["fonts"] == ["Futura"]
assert d["readme"] == "# Post styles\n" and d["history"] == {"okapi-gamer": ["neon"]}

for n, body in (("1", b"S1"), ("02", b"S2"), ("contact", b"STRIP")):
    r = get(f"/api/style-library/post-styles/neon/sample/{n}")
    assert r.status_code == 200 and r.content == body and r.headers["content-type"] == "image/jpeg", (n, r.status_code)
assert get("/api/style-library/post-styles/Not_Slug/sample/1").status_code == 400
for n in ("0", "abc", "100", "1.5", "²"):
    assert get(f"/api/style-library/post-styles/neon/sample/{n}").status_code == 400, n
for sid, n in (("../x", "1"), ("neon", "../x")):  # over HTTP these never reach the route; the handler itself says 400
    try:
        asyncio.run(sl.api_post_sample(sid, n))
        raise AssertionError((sid, n))
    except HTTPException as e:
        assert e.status_code == 400, (sid, n, e.status_code)
for url in ("/api/style-library/post-styles/neon/sample/..%2F..%2F..%2Fsecret.mp4", "/api/style-library/post-styles/neon/sample/../../x"):
    r = get(url)
    assert r.status_code in (400, 403, 404) and b"SECRET" not in r.content, (url, r.status_code)
for sid, n in (("unknown", "1"), ("cssonly", "1"), ("neon", "4"), ("neon-hollow", "contact"), ("neon", "3")):  # neon 3 is the symlink out
    r = get(f"/api/style-library/post-styles/{sid}/sample/{n}")
    assert r.status_code == 404 and b"SECRET" not in r.content, (sid, n, r.status_code)

for path, key in (("/api/style-library/post-styles", "/api/style-library/post-styles"),
                  ("/api/style-library/post-styles/neon/sample/1", "/api/style-library/post-styles/{style_id}/sample/{n}")):
    assert security.POLICY[("GET", key)] == security.UI, path
    for p in ("mcp", "creative-studio"):
        assert get(path, p).status_code == 403, (path, p)
    assert client.get(path).status_code == 401, path
    assert client.post(path, headers=bearer("ui"), json={}).status_code in (403, 405), path

# --- Creative Studio: unavailable, cleanly, when it isn't built, hangs, fails or answers an error; the libraries when it answers
projects = os.path.join(tmp, "cs-projects")
os.makedirs(os.path.join(projects, "p"))
open(os.path.join(projects, "p", "studio.json"), "w").write("{}")
sl.CS_PROJECTS, sl.CS_TIMEOUT = projects, 5
fake = os.path.join(tmp, "fake-cs.js")


def fake_cs(body):
    with open(fake, "w") as f:
        f.write(body)
    sl.CS_CLI = fake
    return get("/api/style-library/creative-studio").json()


sl.CS_CLI = os.path.join(tmp, "missing.js")
assert get("/api/style-library/creative-studio").json() == {"available": False, "reason": "Creative Studio isn't installed or built here"}
assert fake_cs("process.exit(3)")["available"] is False
answer = """const rl = require('readline').createInterface({input: process.stdin});
const text = {1: {items: [{id: 'reel-structure', source: 'builtin'}], problems: []}, 2: {groups: [{id: 'warm', kind: 'color'}], stacks: []}};
rl.on('line', l => { const m = JSON.parse(l); if (m.id === 0) return console.log(JSON.stringify({jsonrpc: '2.0', id: 0, result: {}}));
  console.log(JSON.stringify({jsonrpc: '2.0', id: m.id, result: {content: [{type: 'text', text: JSON.stringify(text[m.id])}], ERR}})); });"""
assert fake_cs(answer.replace("ERR", "isError: true"))["available"] is False
ok = fake_cs(answer.replace("ERR", "isError: false"))
assert ok["available"] is True and ok["templates"]["items"][0]["id"] == "reel-structure" and ok["styles"]["groups"][0]["kind"] == "color", ok

# --- template demos: <TEMPLATE_DEMOS>/<id>/demo.mp4 only, by template id, never outside the folder
td = os.path.join(tmp, "template-demos")
sl.TEMPLATE_DEMOS = td
assert fake_cs(answer.replace("ERR", "isError: false"))["templates"]["items"][0]["demo_served"] is False  # nothing rendered yet (the folder doesn't even exist)
os.makedirs(os.path.join(td, "reel-structure"))
open(os.path.join(td, "reel-structure", "demo.mp4"), "w").write("MP4")
assert fake_cs(answer.replace("ERR", "isError: false"))["templates"]["items"][0]["demo_served"] is True
r = get("/api/style-library/templates/reel-structure/demo")
assert r.status_code == 200 and r.content == b"MP4" and r.headers["content-type"] == "video/mp4", r.status_code
os.makedirs(os.path.join(td, "escape"))
os.symlink(os.path.join(tmp, "secret.mp4"), os.path.join(td, "escape", "demo.mp4"))  # a symlink out of the folder
assert get("/api/style-library/templates/escape/demo").status_code == 404
assert get("/api/style-library/templates/missing/demo").status_code == 404
assert get("/api/style-library/templates/Bad_Id/demo").status_code == 400
assert get("/api/style-library/templates/..%2Fsecret/demo").status_code in (400, 404)
assert get("/api/style-library/templates/reel-structure/demo", "mcp").status_code == 403
assert client.get("/api/style-library/templates/reel-structure/demo").status_code == 401
sl.CS_TIMEOUT = 1
assert fake_cs("setTimeout(() => {}, 5000)")["reason"] == "Creative Studio didn't answer: TimeoutExpired"
sl.CS_PROJECTS = os.path.join(tmp, "nowhere")
assert fake_cs(answer)["available"] is False

# --- music accounts: whether each Instagram channel's saved token could read Instagram's music, never the token itself
asyncio.run(database.init_db())
asyncio.run(library.init_schema())
for name in ("a-unified", "b-ig-login", "c-no-token"):
    asyncio.run(library.api_create_destination(library.DestinationIn(name=name, platform="instagram")))
ids = {r["name"]: r["id"] for r in asyncio.run(library._rows("SELECT id, name FROM destinations"))}
instagram._save_token(ids["a-unified"], {"access_token": "SECRET-A", "user_id": "1", "graph": instagram.FB_GRAPH})
instagram._save_token(ids["b-ig-login"], {"access_token": "SECRET-B", "user_id": "2", "graph": instagram.GRAPH})
r = get("/api/style-library/music-accounts")
assert r.status_code == 200 and b"SECRET" not in r.content, r.text
assert [(a["name"], a["connected"], a["unified_login"]) for a in r.json()] == [("a-unified", True, True), ("b-ig-login", True, False), ("c-no-token", False, False)], r.json()

print("test_style_library: ok")

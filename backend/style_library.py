"""
style_library.py — the Library page: read-only views of the style libraries kept outside this repo. Nothing here writes.

- Reel styles: the shared Reel Style Library at ROOT (INDEX.json, benchmarks.json, <id>/STYLE.md, the caption preset, README.md,
  ROADMAP.md), written only by the original-video-creator skill. A style's demo is served only when it is an .mp4 whose real
  path is inside DEMO_ROOT (cs-projects: demos may live in a run folder under originals/); the route takes a style id that
  must be in INDEX.json, never a path.
- Creative Studio's short-form templates and style groups: asked of Creative Studio's own MCP server over stdio
  (`list_template_library`, `list_styles`), the same tools agents use, so nothing is copied and no token is needed.
- Music: the tracks themselves are instagram.py's ig_audio table; /music-accounts only says, per Instagram channel, whether its
  saved token could read Instagram's music (booleans; the token never leaves the backend).
"""
import asyncio
import json
import os
import re
import shutil
import subprocess
from typing import Optional

from fastapi import APIRouter, HTTPException  # type: ignore
from fastapi.responses import FileResponse  # type: ignore

import instagram  # type: ignore
import library  # type: ignore

router = APIRouter()

ROOT = os.path.expanduser("~/personal/cs-projects/_library/reel-styles")
CS_CLI = os.path.expanduser("~/personal/creative-studio/dist/cli/main.js")
CS_PROJECTS = os.path.expanduser("~/personal/cs-projects")
TEMPLATE_DEMOS = os.path.expanduser("~/personal/cs-projects/_library/template-demos")  # <template-id>/demo.mp4
DEMO_ROOT = CS_PROJECTS  # INDEX.json demo paths are relative to ROOT and may point into ../../originals/<channel>/<run>/
CS_TIMEOUT = 20
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def _json(name: str) -> Optional[dict]:
    try:
        with open(os.path.join(ROOT, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _text(rel: str) -> Optional[str]:
    try:
        with open(os.path.join(ROOT, rel)) as f:
            return f.read()
    except OSError:
        return None


def demo_path(style: dict) -> Optional[str]:
    """The demo's real path when it is an .mp4 file inside DEMO_ROOT, else None (missing, not a video, or outside)."""
    if not style.get("demo"):
        return None
    root = os.path.realpath(DEMO_ROOT)
    real = os.path.realpath(os.path.join(ROOT, style["demo"]))
    return real if os.path.commonpath([root, real]) == root and real.endswith(".mp4") and os.path.isfile(real) else None


@router.get("/api/style-library/reel-styles")
async def api_reel_styles():
    index = _json("INDEX.json")
    if index is None:
        raise HTTPException(404, f"No Reel Style Library at {ROOT} yet")
    bench = _json("benchmarks.json") or {}
    styles = []
    for s in index.get("styles", []):
        if not SLUG.fullmatch(str(s.get("id", ""))):
            continue  # an id that isn't a slug never reaches a path
        styles.append({**s, "markdown": _text(os.path.join(s["id"], "STYLE.md")), "demo_served": demo_path(s) is not None,
                       "benchmark_items": (bench.get("styles") or {}).get(s["id"], [])})
    return {"updated": index.get("updated"), "styles": styles, "proposedStyles": index.get("proposedStyles", []),
            "captionPresets": index.get("captionPresets", []), "captionPreset": _text("captions/fixed-one-word/PRESET.md"),
            "readme": _text("README.md"), "roadmap": _text("ROADMAP.md"), "benchmarksChecked": bench.get("checked"), "benchmarksMethod": bench.get("method")}


@router.get("/api/style-library/reel-styles/{style_id}/demo")
async def api_demo(style_id: str):
    if not SLUG.fullmatch(style_id):
        raise HTTPException(400, "A style id is lowercase letters, digits and dashes")
    style = next((s for s in (_json("INDEX.json") or {}).get("styles", []) if s.get("id") == style_id), None)
    if style is None:
        raise HTTPException(404, "No such style")
    path = demo_path(style)
    if path is None:
        raise HTTPException(404, "This style has no demo video under cs-projects")
    return FileResponse(path, media_type="video/mp4")


def ask_creative_studio() -> dict:
    """Creative Studio's template library and style library through its MCP server, or {"available": False, "reason"}."""
    node = shutil.which("node") or next((p for p in ("/opt/homebrew/bin/node", "/usr/local/bin/node") if os.path.exists(p)), None)
    if not node or not os.path.isfile(CS_CLI):
        return {"available": False, "reason": "Creative Studio isn't installed or built here"}
    try:
        project = next(os.path.join(CS_PROJECTS, d) for d in sorted(os.listdir(CS_PROJECTS))
                       if os.path.isfile(os.path.join(CS_PROJECTS, d, "studio.json")))
    except (OSError, StopIteration):  # serving one project means the tools need no `project` argument; these two ignore it
        return {"available": False, "reason": f"No Creative Studio project under {CS_PROJECTS}"}
    msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "content-garden", "version": "1"}}},
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_template_library", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "list_styles", "arguments": {}}}]
    try:
        r = subprocess.run([node, CS_CLI, "mcp", project], input="".join(json.dumps(m) + "\n" for m in msgs),
                           capture_output=True, text=True, timeout=CS_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"available": False, "reason": f"Creative Studio didn't answer: {type(e).__name__}"}
    out = {}
    for line in r.stdout.splitlines():
        try:
            m = json.loads(line)
            res = m["result"]
            if m.get("id") in (1, 2) and not res.get("isError"):
                out[m["id"]] = json.loads(res["content"][0]["text"])
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            continue
    if set(out) != {1, 2}:
        return {"available": False, "reason": f"Creative Studio's MCP server answered without the libraries (exit {r.returncode})"}
    return {"available": True, "templates": out[1], "styles": out[2]}


def template_demo_path(template_id: str) -> Optional[str]:
    """A Creative Studio template's demo: <TEMPLATE_DEMOS>/<id>/demo.mp4 when its real path stays inside TEMPLATE_DEMOS, else None."""
    if not SLUG.fullmatch(template_id):
        return None
    root = os.path.realpath(TEMPLATE_DEMOS)
    real = os.path.realpath(os.path.join(root, template_id, "demo.mp4"))
    return real if os.path.commonpath([root, real]) == root and real.endswith(".mp4") and os.path.isfile(real) else None


@router.get("/api/style-library/creative-studio")
async def api_creative_studio():
    d = await asyncio.to_thread(ask_creative_studio)
    for t in d.get("templates", {}).get("items", []) if d["available"] else []:
        t["demo_served"] = template_demo_path(str(t.get("id", ""))) is not None
    return d


@router.get("/api/style-library/templates/{template_id}/demo")
async def api_template_demo(template_id: str):
    if not SLUG.fullmatch(template_id):
        raise HTTPException(400, "A template id is lowercase letters, digits and dashes")
    path = template_demo_path(template_id)
    if not path:
        raise HTTPException(404, "No demo rendered for this template yet")
    return FileResponse(path, media_type="video/mp4")


@router.get("/api/style-library/music-accounts")
async def api_music_accounts():
    """Why the music library may be empty: the Audio API answers only a Unified login (graph.facebook.com) token."""
    out = []
    for d in await library._rows("SELECT id, name, ig_username FROM destinations WHERE platform = 'instagram' ORDER BY name"):
        tok = instagram._load_token(d["id"])
        connected = instagram.matches(tok, "instagram")
        out.append({**d, "connected": connected, "unified_login": connected and tok.get("graph") == instagram.FB_GRAPH})
    return out

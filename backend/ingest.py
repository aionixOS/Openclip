"""
ingest.py — Creative Studio delivers a finished video (contract sections 2-4).

POST /api/v1/ingest  (ui, creative-studio)        manifest -> 201 {assetId, contentId, status, publications}, 200 when it exists
GET  /api/v1/assets/{contentId}  (ui, creative-studio, mcp)

Identity is contentId = "sha256:" + hex(sha256(mp4 bytes)); a publication is (contentId, destinationId). file.path is read
once: a regular .mp4 (not a symlink), within the size cap, hashed while it is copied into OpenClip's own originals
directory, and refused unless the bytes match. A repeat returns what exists (the rights gates run only for new targets).
"""
import asyncio
import hashlib
import json
import os
import re
import stat
import tempfile
import uuid
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request  # type: ignore
from fastapi.responses import JSONResponse  # type: ignore

import library  # type: ignore
import originals  # type: ignore

router = APIRouter()

with open(os.path.join(library.ROOT, "docs", "contracts", "delivery-manifest.v1.schema.json")) as _f:
    SCHEMA = json.load(_f)
MAX_BYTES = int(os.getenv("OPENCLIP_ORIGINALS_MAX_BYTES", str(8 * 1024 ** 3)))
MAX_THUMB_BYTES = originals.MAX_THUMB_BYTES
MAX_MANIFEST_BYTES = 1024 * 1024
_lock = asyncio.Lock()  # ponytail: one ingest at a time (single-process server); per-contentId locks if deliveries ever queue up

_TYPES = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list), "string": lambda v: isinstance(v, str),
          "boolean": lambda v: isinstance(v, bool), "null": lambda v: v is None,
          "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
          "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)}


def schema_errors(v, s: dict, path: str = "manifest") -> list[str]:
    """The subset of JSON Schema 2020-12 the delivery manifest uses, read from the contract's own schema file
    (jsonschema isn't installed). A keyword the file starts using that isn't handled here is caught by test_ingest."""
    if "$ref" in s:
        s = SCHEMA["$defs"][s["$ref"].rsplit("/", 1)[1]]
    if "type" in s:
        types = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not any(_TYPES[t](v) for t in types):
            return [f"{path}: expected {' or '.join(types)}"]
    if "const" in s and (v != s["const"] or type(v) is not type(s["const"])):
        return [f"{path}: must be {s['const']!r}"]
    if "enum" in s and not any(v == e and type(v) is type(e) for e in s["enum"]):
        return [f"{path}: must be one of {s['enum']}"]
    errs = []
    if isinstance(v, str):
        if "pattern" in s and not re.search(re.sub(r"\$$", r"\\Z", s["pattern"]), v):  # Python's $ would accept a trailing newline
            errs.append(f"{path}: does not match {s['pattern']}")
        if len(v) < s.get("minLength", 0) or len(v) > s.get("maxLength", len(v)):
            errs.append(f"{path}: length out of range")
        if s.get("format") == "uuid" and not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", v):
            errs.append(f"{path}: not a UUID")
        if s.get("format") == "date-time":
            try:
                ok = "T" in v and datetime.fromisoformat(v).tzinfo is not None
            except ValueError:
                ok = False
            if not ok:
                errs.append(f"{path}: not an RFC 3339 date-time with an offset")
    if _TYPES["number"](v):
        if ("minimum" in s and v < s["minimum"]) or ("exclusiveMinimum" in s and v <= s["exclusiveMinimum"]):
            errs.append(f"{path}: too small")
    if isinstance(v, list):
        if len(v) < s.get("minItems", 0) or len(v) > s.get("maxItems", len(v)):
            errs.append(f"{path}: wrong number of items")
        for i, item in enumerate(v):
            errs += schema_errors(item, s.get("items", {}), f"{path}[{i}]")
    if isinstance(v, dict):
        props = s.get("properties", {})
        errs += [f"{path}.{k}: required" for k in s.get("required", []) if k not in v]
        if s.get("additionalProperties") is False:
            errs += [f"{path}.{k}: not allowed" for k in v if k not in props]
        for k, sub in props.items():
            if k in v:
                errs += schema_errors(v[k], sub, f"{path}.{k}")
    return errs


def store(src: str, dst, want_sha: str, want_bytes, cap: int) -> int:
    """Read src once (a regular file, not a symlink), hashing while copying to a temp file next to dst; keep it only if the
    sha256 matches. dst None = only check the hash. Returns the size. Runs in a thread: a multi-GB file must not stall the loop."""
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)  # NONBLOCK: a FIFO can't hang the read
    except OSError:
        raise HTTPException(400, f"{src} can't be opened (missing, a symlink or unreadable)")
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode):  # checked on the open descriptor, so the file can't be swapped in between
        os.close(fd)
        raise HTTPException(400, f"{src} is not a regular file")
    with os.fdopen(fd, "rb") as f:
        if st.st_size > cap:
            raise HTTPException(413, f"{src} is over the {cap}-byte limit")
        if want_bytes is not None and st.st_size != want_bytes:
            raise HTTPException(409, f"{src} is not file.bytes long")
        out = None
        if dst:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            out = tempfile.NamedTemporaryFile(dir=os.path.dirname(dst), prefix=".ingest-", delete=False)
        h = hashlib.sha256()
        try:
            while chunk := f.read(1 << 20):
                h.update(chunk)
                if out:
                    out.write(chunk)
            if out:
                out.close()
            if h.hexdigest() != want_sha:
                raise HTTPException(409, f"sha256 of {src} does not match the manifest")  # never echo a local file's digest
            if out:
                os.replace(out.name, dst)
        finally:
            if out:
                out.close()
                if os.path.exists(out.name):
                    os.unlink(out.name)
    return st.st_size


async def asset_body(content_id: str):
    rows = await library._rows("SELECT * FROM original_assets WHERE content_id = ?", (content_id,))
    if not rows:
        return None
    a = rows[0]
    pubs = await library._rows("SELECT * FROM original_publications WHERE asset_id = ? ORDER BY destination_id", (a["id"],))
    return {"assetId": a["id"], "contentId": a["content_id"], "status": a["status"],
            "publications": [{"publicationId": p["id"], "destinationId": p["destination_id"], "platform": p["platform"], "status": p["status"],
                              "url": p["url"], "platformId": p["platform_video_id"], "error": p["error"], "attempts": p["attempts"],
                              "updatedAt": p["updated_at"]} for p in pubs]}


async def check_targets(targets: list[dict], rights: dict) -> None:
    problems = []
    for t in targets:
        d = await library._rows("SELECT * FROM destinations WHERE id = ?", (t["destinationId"],))
        problems += originals.destination_problems(d[0] if d else None, rights, t["destinationId"])
        if d:  # a petal is checked for the platform it is going to, live (originals.petal_problems)
            problems += await originals.petal_problems(rights, d[0]["platform"])
    if problems:
        raise HTTPException(422, "; ".join(problems))


async def add_publications(asset_id: str, targets: list[dict], copy: dict) -> None:
    ts = library.now()
    for t in targets:
        platform = (await library._rows("SELECT platform FROM destinations WHERE id = ?", (t["destinationId"],)))[0]["platform"]  # check_targets: it exists
        await library._exec(
            """INSERT INTO original_publications (id, asset_id, destination_id, platform, title, description, caption, hashtags, tags,
               privacy, publish_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (str(uuid.uuid4()), asset_id, t["destinationId"], platform, copy["title"], copy.get("description", ""),
             copy.get("caption", ""), json.dumps(copy.get("hashtags", [])), json.dumps(copy.get("tags", [])), t["privacy"],
             originals.to_utc(t.get("publishAt")), ts, ts))


@router.post("/api/v1/ingest")
async def api_ingest(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "Send the manifest as application/json")
    raw = await request.body()
    if len(raw) > MAX_MANIFEST_BYTES:
        raise HTTPException(413, "Manifest too large")
    try:
        m = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Body is not JSON")
    if errs := schema_errors(m, SCHEMA):
        raise HTTPException(400, "Manifest does not match delivery-manifest v1: " + "; ".join(errs[:10]))
    ids = [t["destinationId"] for t in m["targets"]]
    if len(set(ids)) != len(ids):
        raise HTTPException(400, "Each destination may appear once in targets")
    if not m["file"]["path"].endswith(".mp4") or (m.get("thumbnail") and not re.search(r"\.(jpe?g|png)$", m["thumbnail"]["path"])):
        raise HTTPException(400, "file.path must be an .mp4 and thumbnail.path a .jpg or .png")
    sha = m["contentId"].split(":", 1)[1]
    if sha != m["file"]["sha256"]:
        raise HTTPException(409, "contentId does not match file.sha256")
    async with _lock:
        existing = await asset_body(m["contentId"])
        if existing and existing["status"] != "ready_for_approval":  # an ingest killed mid-way: no file, no publications; start over
            await library._exec("DELETE FROM original_publications WHERE asset_id = ? AND status = 'awaiting_approval'", (existing["assetId"],))
            await library._exec("DELETE FROM original_assets WHERE id = ?", (existing["assetId"],))
            existing = None
        if existing:
            if os.path.lexists(m["file"]["path"]):  # same contentId, different bytes -> 409; a deleted export is fine
                await asyncio.to_thread(store, m["file"]["path"], None, sha, None, MAX_BYTES)
            have = {p["destinationId"] for p in existing["publications"]}
            new = [t for t in m["targets"] if t["destinationId"] not in have]
            if new:  # only new (contentId, destination) pairs pass the gates; existing ones are returned as they are
                a = (await library._rows("SELECT * FROM original_assets WHERE content_id = ?", (m["contentId"],)))[0]
                stored = json.loads(a["manifest"])
                await check_targets(new, stored["rights"])
                await add_publications(a["id"], new, stored["copy"])
                existing = await asset_body(m["contentId"])
            return JSONResponse(existing, status_code=200)

        if problems := originals.rights_problems(m["rights"]):
            raise HTTPException(422, "; ".join(problems))
        await check_targets(m["targets"], m["rights"])
        asset_id, ts = str(uuid.uuid4()), library.now()
        await library._exec("INSERT INTO original_assets (id, content_id, status, manifest, created_at, updated_at) VALUES (?,?,'received',?,?,?)",
                            (asset_id, m["contentId"], json.dumps(m), ts, ts))
        path = os.path.join(originals.ORIGINALS_DIR, f"{sha}.mp4")
        thumb = os.path.join(originals.ORIGINALS_DIR, f"{sha}.thumb{os.path.splitext(m['thumbnail']['path'])[1].lower()}") if m.get("thumbnail") else None
        try:
            size = await asyncio.to_thread(store, m["file"]["path"], path, sha, m["file"]["bytes"], MAX_BYTES)
            if thumb:
                await asyncio.to_thread(store, m["thumbnail"]["path"], thumb, m["thumbnail"]["sha256"], None, MAX_THUMB_BYTES)
        except BaseException:
            await library._exec("DELETE FROM original_assets WHERE id = ?", (asset_id,))
            for f in (path, thumb):
                if f and os.path.exists(f):
                    os.unlink(f)
            raise
        await library._exec("""UPDATE original_assets SET status = 'stored', path = ?, bytes = ?, thumbnail_path = ?, thumbnail_sha256 = ?,
                               updated_at = ? WHERE id = ?""",
                            (path, size, thumb, m["thumbnail"]["sha256"] if thumb else None, library.now(), asset_id))
        await add_publications(asset_id, m["targets"], m["copy"])
        await library._exec("UPDATE original_assets SET status = 'ready_for_approval', updated_at = ? WHERE id = ?", (library.now(), asset_id))
        return JSONResponse(await asset_body(m["contentId"]), status_code=201)


@router.get("/api/v1/assets/{content_id}")
async def api_asset(content_id: str):
    body = await asset_body(content_id)
    if not body:
        raise HTTPException(404, "No asset with this contentId")
    return body

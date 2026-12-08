"""
mcp_server.py — a read-only MCP server (stdio) so an agent can see OpenClip's originals: the approval queue, publication
status, schedules (publishAt) and upload channels. See docs/MCP.md.

It talks to a running OpenClip over HTTP as the ``mcp`` principal (contract section 7), sends GET requests only, and has no
tool that writes: approving, editing, accounts and settings stay with a person in the browser. OPENCLIP_URL (default
http://127.0.0.1:8000) must be plain http on 127.0.0.1 or localhost. The token is read from <secrets>/api/mcp.token (mode
0600, OPENCLIP_SECRETS_DIR as in security.py) on every call, so a rotation takes effect at once; it is never printed.

Protocol: JSON-RPC 2.0, one message per line on stdin/stdout (initialize, ping, tools/list, tools/call; notifications are
not answered). The `mcp` package isn't installed, and this much of the protocol is small enough to write out.
"""
import http.client
import json
import os
import re
import stat
import sys
from collections import Counter
from typing import Callable, Optional
from urllib.parse import urlsplit

import security  # type: ignore

DEFAULT_URL = "http://127.0.0.1:8000"
PROTOCOL = "2025-06-18"
CONTENT_ID = re.compile(r"sha256:[0-9a-f]{64}")
_NO_ARGS = {"type": "object", "properties": {}, "additionalProperties": False}
_CID = {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$", "description": "sha256:<64 hex> of the video file"}
TOOLS = [
    {"name": "list_originals", "inputSchema": _NO_ARGS,
     "description": "Creative Studio originals in OpenClip, one row per (video, destination): title, status (awaiting_approval, approved, "
                    "uploading, published, failed_retryable, failed_terminal), privacy, publishAt (the schedule, UTC), whether an approval "
                    "is present, URL and last error. Read only."},
    {"name": "get_original", "inputSchema": {"type": "object", "properties": {"contentId": _CID}, "required": ["contentId"]},
     "description": "One original by contentId: asset status and each publication's status, URL, platform id, error and attempts. Read only."},
    {"name": "list_destinations", "inputSchema": _NO_ARGS,
     "description": "OpenClip upload channels: id, name, whether each accepts originals, is monetised and is connected to its account. Read only."},
    {"name": "publication_status", "inputSchema": {"type": "object", "properties": {"contentId": _CID}},
     "description": "Publication status of one original (with contentId), or counts by status plus every publication (without). Read only."},
]


class ToolError(Exception):
    pass


def check_url(url: str) -> str:
    """Only plain http to this machine (the same hostnames OpenClip's Host check accepts), no credentials or path in the URL."""
    u = urlsplit(url)
    try:
        u.port
    except ValueError:
        raise ValueError(f"OPENCLIP_URL has a bad port: {url}")
    if u.scheme != "http" or u.hostname not in security.ALLOWED_HOSTNAMES or u.username or u.password or u.path not in ("", "/") \
            or u.query or u.fragment:
        raise ValueError(f"OPENCLIP_URL must be a loopback http URL like {DEFAULT_URL}, not {url}")
    return url.rstrip("/")


def http_request(method: str, url: str, headers: dict) -> tuple[int, bytes]:
    """http.client, not urllib: no proxies from the environment, no redirects (urllib would carry the token along)."""
    u = urlsplit(url)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=30)
    try:
        conn.request(method, u.path or "/", headers=headers)
        r = conn.getresponse()
        return r.status, r.read()
    finally:
        conn.close()


def read_token() -> str:
    path = security.token_file("mcp")
    try:
        st = os.stat(path)
    except OSError:
        raise ToolError(f"No mcp token at {path}: start OpenClip once, or set OPENCLIP_SECRETS_DIR to its secrets directory")
    if stat.S_IMODE(st.st_mode) & 0o077:
        raise ToolError(f"{path} must be mode 0600 (chmod 600 it)")
    with open(path) as f:
        return f.read().strip()


class Server:
    def __init__(self, base_url: str, transport: Callable[[str, str, dict], tuple[int, bytes]] = http_request):
        self.base = check_url(base_url)
        self.transport = transport
        self.token: Optional[str] = None  # the last one read, kept only to scrub it from anything written out

    def get(self, path: str):
        self.token = read_token()
        try:
            status, body = self.transport("GET", self.base + path, {"Authorization": f"Bearer {self.token}", "Accept": "application/json"})
        except OSError as e:
            raise ToolError(f"Can't reach OpenClip at {self.base}: {e}")
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if status != 200:
            detail = data.get("detail") if isinstance(data, dict) else body[:200].decode(errors="replace")
            raise ToolError(f"OpenClip answered {status}: {detail}")
        return data

    def tool(self, name: str, args: dict):
        if name == "list_originals":
            return self.get("/api/v1/originals")
        if name == "list_destinations":
            return self.get("/api/v1/destinations")
        cid = args.get("contentId")
        if name == "publication_status" and cid is None:
            pubs = self.get("/api/v1/originals")
            return {"counts": dict(Counter(p["status"] for p in pubs)), "publications": pubs}
        if not isinstance(cid, str) or not CONTENT_ID.fullmatch(cid):
            raise ToolError("contentId must be sha256: followed by 64 lowercase hex characters")
        asset = self.get(f"/api/v1/assets/{cid}")
        return asset if name == "get_original" else {"contentId": cid, "status": asset["status"], "publications": asset["publications"]}

    def answer(self, msg: dict):
        """-> the JSON-RPC result, or raises (code, message)."""
        method, params = msg.get("method"), msg.get("params") or {}
        if method == "initialize":
            asked = params.get("protocolVersion")
            # ponytail: echoes the client's version; only initialize/tools are used, and their shapes are the same in every version so far
            return {"protocolVersion": asked if isinstance(asked, str) else PROTOCOL, "capabilities": {"tools": {}},
                    "serverInfo": {"name": "openclip", "version": "1"},
                    "instructions": "Read-only view of OpenClip originals. Approving, editing and accounts are done by a person in OpenClip."}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            name = params.get("name")
            if name not in {t["name"] for t in TOOLS}:
                raise RpcError(-32602, f"Unknown tool: {name}. This server is read only.")
            try:
                text, failed = json.dumps(self.tool(name, params.get("arguments") or {}), indent=1), False
            except ToolError as e:
                text, failed = str(e), True
            except Exception as e:  # never a traceback on stdout
                text, failed = f"{type(e).__name__}: {e}", True
            return {"content": [{"type": "text", "text": text}], "isError": failed}
        raise RpcError(-32601, f"Method not found: {method}")

    def receive(self, line: str) -> Optional[str]:
        """One line in -> one line out, or None for a notification (or a response, which this server never asked for)."""
        try:
            msg = json.loads(line)
        except ValueError:
            return self.out({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
            if isinstance(msg, dict) and "method" not in msg and ("result" in msg or "error" in msg):
                return None
            return self.out({"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None,
                             "error": {"code": -32600, "message": "Invalid request"}})
        if "id" not in msg:
            return None
        try:
            return self.out({"jsonrpc": "2.0", "id": msg["id"], "result": self.answer(msg)})
        except RpcError as e:
            return self.out({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": e.code, "message": e.message}})
        except Exception as e:  # malformed params and the like: an error reply, never a crash or a traceback
            return self.out({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": f"{type(e).__name__}: {e}"}})

    def out(self, reply: dict) -> str:
        text = json.dumps(reply)
        return text.replace(self.token, "REDACTED") if self.token else text


class RpcError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def main() -> None:
    try:
        server = Server(os.getenv("OPENCLIP_URL") or DEFAULT_URL)
    except ValueError as e:
        print(f"openclip mcp: {e} (only loopback is allowed)", file=sys.stderr)
        sys.exit(2)
    for line in sys.stdin:
        if line.strip() and (reply := server.receive(line)) is not None:
            sys.stdout.write(reply + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()

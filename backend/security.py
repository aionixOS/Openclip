"""
security.py — who may call what.

Principals and how they authenticate:
    ui               HttpOnly cookie ``oc_session`` (SameSite=Strict) holding a random session id. Only its sha256 is stored
                     (sessions.json, 0600, 30 days). GET /auth/login?t=<nonce> trades a one-time nonce (5 minutes, minted by
                     ``oc_token.py show-login-url`` / open.sh, stored hashed) for a session. POST /auth/logout ends it.
    creative-studio  ``Authorization: Bearer <token>``
    mcp              ``Authorization: Bearer <token>``
    (any principal's token works as a Bearer token, including ui's, for scripts; the ui token is never put in a URL or cookie)
    (the OAuth callback is public; Google's ``state`` protects it)

Tokens are random, one file per principal in <secrets>/api/<principal>.token, created on first start and read on every
request, so ``oc_token.py rotate`` takes effect without a restart. Rotating the ui token also ends every session.

Authorisation is one default-deny table, POLICY: (method, route path template) -> allowed principals. GuardMiddleware
matches every request against app.routes itself, so mounts, WebSockets, plain Starlette routes and unmatched paths are
covered too, and a refusal happens before the request body is parsed; a route with no row is refused. The global
dependency only asserts that the guard ran.

Cookie-authenticated requests other than GET/HEAD/OPTIONS also need an allowed Origin and ``X-OpenClip-CSRF: 1``, which
forces a CORS preflight. Host must be 127.0.0.1 or localhost (DNS rebinding).
"""
import fcntl
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import tempfile
import time
from typing import Callable, Optional

from fastapi import HTTPException  # type: ignore
from starlette.requests import HTTPConnection  # type: ignore
from starlette.responses import JSONResponse  # type: ignore
from starlette.routing import Match  # type: ignore

PRINCIPALS = ("ui", "creative-studio", "mcp")
COOKIE = "oc_session"
CSRF_HEADER = "x-openclip-csrf"
SECRETS_DIR = os.getenv("OPENCLIP_SECRETS_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "secrets")
TOKEN_DIR = os.path.join(SECRETS_DIR, "api")

DEV = os.getenv("OPENCLIP_DEV") == "1"
ALLOWED_ORIGINS = ["http://127.0.0.1:3300", "http://localhost:3300"] + (["http://127.0.0.1:5001", "http://localhost:5001"] if DEV else [])
ALLOWED_HOSTNAMES = ("127.0.0.1", "localhost")
UI_URL = os.getenv("UI_URL", "http://localhost:3300")


# ---------------------------------------------------------------------------
# Tokens
# ---------------------------------------------------------------------------

def token_file(principal: str) -> str:
    return os.path.join(TOKEN_DIR, f"{principal}.token")


def _private_dirs() -> None:
    for d in (SECRETS_DIR, TOKEN_DIR):  # a missing secrets/ is created 0700 too
        os.makedirs(d, mode=0o700, exist_ok=True)
    os.chmod(TOKEN_DIR, 0o700)


def _write_private(path: str, text: str, replace: bool = True) -> bool:
    """Write a 0600 file via a unique temp name in the same directory. replace=False is create-only: False if it already exists."""
    _private_dirs()
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=os.path.basename(path) + ".")  # mkstemp creates 0600
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        if replace:
            os.replace(tmp, path)
            return True
        try:
            os.link(tmp, path)  # fails if the file exists: the loser reads the winner's file
            return True
        except FileExistsError:
            return False
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def write_token(principal: str) -> str:
    """Replace a principal's token with a fresh random one. Rotating ui also ends every session and login nonce."""
    token = secrets.token_urlsafe(32)
    _write_private(token_file(principal), token)
    if principal == "ui":
        _update(lambda d: [v.clear() for v in d.values()])
    return token


def ensure_tokens() -> None:
    for p in PRINCIPALS:
        if not os.path.exists(token_file(p)):
            _write_private(token_file(p), secrets.token_urlsafe(32), replace=False)


def read_tokens() -> dict[str, str]:
    out = {}
    for p in PRINCIPALS:
        try:
            with open(token_file(p)) as f:
                if t := f.read().strip():
                    out[p] = t
        except OSError:
            pass
    return out


# ---------------------------------------------------------------------------
# Sessions and login nonces: only sha256 hashes are stored, in sessions.json (0600), shared with oc_token.py via a file lock
# ---------------------------------------------------------------------------

SESSIONS_FILE = os.path.join(TOKEN_DIR, "sessions.json")
SESSION_TTL = 30 * 86400
NONCE_TTL = 300


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _load() -> dict:
    try:
        with open(SESSIONS_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    return {k: data.get(k, {}) for k in ("sessions", "nonces")}


def _update(fn: Callable[[dict], object]):
    """Read-modify-write sessions.json under an exclusive lock; expired entries are dropped first. Returns fn's result."""
    _private_dirs()
    with open(os.path.join(TOKEN_DIR, "sessions.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data, now = _load(), time.time()
        for kind in data.values():
            for h in [h for h, exp in kind.items() if exp <= now]:
                del kind[h]
        result = fn(data)
        _write_private(SESSIONS_FILE, json.dumps(data))
        return result


def mint_nonce() -> str:
    """A one-time login credential, valid NONCE_TTL seconds (what the login link carries)."""
    nonce = secrets.token_urlsafe(32)
    _update(lambda d: d["nonces"].__setitem__(_hash(nonce), time.time() + NONCE_TTL))
    return nonce


def redeem_nonce(nonce: str) -> Optional[str]:
    """Burn an unexpired nonce and return a new session id, else None."""
    def go(d):
        if d["nonces"].pop(_hash(nonce), None) is None:
            return None
        sid = secrets.token_urlsafe(32)
        d["sessions"][_hash(sid)] = time.time() + SESSION_TTL
        return sid
    return _update(go)


def session_valid(sid: str) -> bool:
    return _load()["sessions"].get(_hash(sid), 0) > time.time()


def end_session(sid: str) -> None:
    _update(lambda d: d["sessions"].pop(_hash(sid), None))


def match_token(presented: str, tokens: dict[str, str]) -> Optional[str]:
    """The principal this token belongs to. Every principal is compared (no early exit) with a constant-time compare."""
    found = None
    for principal, token in tokens.items():
        if hmac.compare_digest(presented.encode(), token.encode()):
            found = principal
    return found


# ---------------------------------------------------------------------------
# Policy (default deny). ("WS", path) is a WebSocket; ("GET", "/files") is the media mount.
# ---------------------------------------------------------------------------

UI = frozenset({"ui"})
UI_MCP = frozenset({"ui", "mcp"})
UI_MCP_CS = frozenset({"ui", "mcp", "creative-studio"})
UI_CS = frozenset({"ui", "creative-studio"})
PUBLIC = frozenset({"*"})

POLICY: dict[tuple[str, str], frozenset] = {
    ("GET", "/auth/login"): PUBLIC,
    ("POST", "/auth/logout"): UI,
    ("GET", "/api/oauth/callback"): PUBLIC,  # protected by the OAuth state
    ("GET", "/files"): UI,
    ("WS", "/ws/progress/{project_id}"): UI,
    # projects, settings
    ("POST", "/api/projects"): UI,
    ("GET", "/api/projects"): UI_MCP,
    ("GET", "/api/projects/{project_id}"): UI_MCP_CS,
    ("DELETE", "/api/projects/{project_id}"): UI,
    ("POST", "/api/projects/{project_id}/retry"): UI,
    # system requirements check + one-click installer
    ("GET", "/api/health"): UI,
    ("GET", "/api/system/install"): UI,
    ("POST", "/api/system/install"): UI,
    ("GET", "/api/caption-styles"): UI_MCP,
    ("GET", "/api/settings"): UI,
    ("POST", "/api/settings"): UI,
    # library: channels, destinations, clips
    ("GET", "/api/channels"): UI_MCP,
    ("POST", "/api/channels"): UI,
    ("PUT", "/api/channels/{channel_id}"): UI,
    ("PUT", "/api/channels/{channel_id}/rights"): UI,
    ("GET", "/api/strategies"): UI_MCP,
    ("GET", "/api/routes"): UI_MCP,
    ("PUT", "/api/channels/{channel_id}/routes"): UI,
    ("GET", "/api/destinations"): UI_MCP,
    ("POST", "/api/destinations"): UI,
    ("PUT", "/api/destinations/{dest_id}"): UI,
    ("DELETE", "/api/destinations/{dest_id}"): UI,
    ("GET", "/api/destinations/{dest_id}/logo"): UI,
    ("PUT", "/api/destinations/{dest_id}/logo"): UI,
    ("POST", "/api/destinations/{dest_id}/logo/fetch"): UI,
    ("GET", "/api/library/clips"): UI_MCP,
    ("GET", "/api/library/clips/{clip_id}"): UI_MCP_CS,
    ("PATCH", "/api/library/clips/{clip_id}"): UI,
    ("POST", "/api/library/clips/bulk-status"): UI,
    ("POST", "/api/library/clips/{clip_id}/needs-edit"): UI,
    ("PUT", "/api/library/clips/{clip_id}/publications/{dest_id}"): UI,
    ("POST", "/api/library/clips/{clip_id}/reveal"): UI,
    ("GET", "/api/library/clips/{clip_id}/video"): UI,
    ("GET", "/api/library/clips/{clip_id}/thumb"): UI,
    ("GET", "/api/dashboard"): UI_MCP,
    # production
    ("GET", "/api/production/config"): UI_MCP,
    ("PUT", "/api/production/config"): UI,
    ("GET", "/api/reference"): UI_MCP,
    ("POST", "/api/reference/refresh"): UI,
    ("POST", "/api/production/run"): UI,
    ("GET", "/api/production/status"): UI_MCP,
    ("GET", "/api/production/jobs"): UI_MCP,
    ("GET", "/api/production/runs"): UI_MCP,
    ("POST", "/api/production/jobs/{job_id}/retry"): UI,
    # publisher
    ("GET", "/api/publisher/status"): UI,
    ("GET", "/api/destinations/{dest_id}/connect"): UI,
    ("POST", "/api/destinations/{dest_id}/disconnect"): UI,
    # instagram: a person pastes or removes an account's token; no agent can
    ("POST", "/api/instagram/{dest_id}/token"): UI,
    ("DELETE", "/api/instagram/{dest_id}/token"): UI,
    # instagram music: a person browses trending or searched tracks (trending ones are saved) and the library they make
    ("GET", "/api/instagram/{dest_id}/audio"): UI,
    ("GET", "/api/instagram/audio/library"): UI,
    # trends: read, set keywords, refresh (spends quota) and queue a tracked creator's video: people only
    ("GET", "/api/trends"): UI,
    ("PUT", "/api/trends/{dest_id}/keywords"): UI,
    ("POST", "/api/trends/{dest_id}/refresh"): UI,
    ("POST", "/api/trends/queue"): UI,
    ("GET", "/api/trends/library"): UI,  # the Instagram scout's per-channel trends.json, read-only
    ("GET", "/api/trends/library/{channel}"): UI,
    # research index (research.py): read-only and spends nothing, so agents (mcp) may read it too, e.g. to pick a reel topic
    ("GET", "/api/research"): UI_MCP,
    ("GET", "/api/research/{channel}"): UI_MCP,
    # Library page (style_library.py): the Reel Style Library on disk and Creative Studio's template and style libraries, read-only
    ("GET", "/api/style-library/reel-styles"): UI,
    ("GET", "/api/style-library/reel-styles/{style_id}/demo"): UI,
    ("GET", "/api/style-library/post-styles"): UI,  # the carousel style library and its sample slides
    ("GET", "/api/style-library/post-styles/{style_id}/sample/{n}"): UI,
    ("GET", "/api/style-library/creative-studio"): UI,
    ("GET", "/api/style-library/templates/{template_id}/demo"): UI,
    ("GET", "/api/style-library/music-accounts"): UI,
    ("POST", "/api/library/clips/{clip_id}/publications/{dest_id}/retry"): UI,
    # Creative Studio originals (ingest.py, originals.py): the apps deliver and read; only a person edits, approves, rejects, previews and sets the flags
    ("POST", "/api/v1/ingest"): UI_CS,
    ("GET", "/api/v1/assets/{content_id}"): UI_MCP_CS,
    ("GET", "/api/v1/originals"): UI_MCP_CS,  # mcp_server.py: allowlisted fields only
    ("GET", "/api/v1/destinations"): UI_MCP_CS,
    ("GET", "/api/v1/stats"): UI_MCP_CS,  # how each published original did, by contentId and hook formula
    ("GET", "/api/v1/music"): UI_MCP_CS,  # Instagram tracks last seen trending for a destination, read from ig_audio only
    ("GET", "/api/v1/petals"): UI_CS,  # petals Creative Studio may cut from, and one petal's live check, path and sha256
    ("GET", "/api/v1/petals/{clip_id}"): UI_CS,
    ("GET", "/api/originals"): UI,
    ("PUT", "/api/originals/{pub_id}"): UI,
    ("POST", "/api/originals/{pub_id}/approve"): UI,
    ("POST", "/api/originals/{pub_id}/reject"): UI,
    ("GET", "/api/originals/next-slot/{dest_id}"): UI,
    ("GET", "/api/calendar/petals"): UI,
    ("POST", "/api/originals/{pub_id}/unapprove"): UI,
    ("POST", "/api/originals/{pub_id}/set-aside"): UI,
    ("POST", "/api/originals/{pub_id}/restore"): UI,
    ("GET", "/api/originals/{pub_id}/video"): UI,
    ("GET", "/api/originals/{pub_id}/thumb"): UI,
    ("PUT", "/api/originals/{pub_id}/thumb"): UI,
    ("PUT", "/api/originals/{pub_id}/audio"): UI,
    ("PUT", "/api/destinations/{dest_id}/originals"): UI,
    # API docs exist only with OPENCLIP_DOCS=1
    ("GET", "/docs"): UI,
    ("GET", "/redoc"): UI,
    ("GET", "/openapi.json"): UI,
    ("GET", "/docs/oauth2-redirect"): UI,
}


# ---------------------------------------------------------------------------
# Request checks
# ---------------------------------------------------------------------------

_HOST = re.compile(r"([A-Za-z0-9.-]+|\[[0-9A-Fa-f:.]+\])(?::([0-9]{1,5}))?")


def host_problem(conn: HTTPConnection) -> Optional[tuple[int, str]]:
    """400 for a malformed Host header, 421 for a well-formed one that isn't this machine (DNS rebinding)."""
    m = _HOST.fullmatch(conn.headers.get("host", ""))
    if conn.headers.get("host") and (not m or (m.group(2) and int(m.group(2)) > 65535)):
        return 400, "Malformed Host header"
    if not m or m.group(1).lower() not in ALLOWED_HOSTNAMES:
        return 421, "Host not allowed"
    return None


def authenticate(conn: HTTPConnection) -> tuple[Optional[str], bool, Optional[tuple[int, str]]]:
    """-> (principal or None, authenticated by cookie, (status, detail) when the credentials themselves are wrong)."""
    auth = conn.headers.get("authorization", "")
    bearer = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    cookie = conn.cookies.get(COOKIE, "")
    if bearer and cookie:
        return None, False, (400, "Send one credential, not a bearer token and a cookie")
    tokens = read_tokens()
    if bearer:
        return match_token(bearer, tokens), False, None
    if cookie and session_valid(cookie):
        return "ui", True, None
    return None, False, None


def csrf_problem(conn: HTTPConnection) -> Optional[str]:
    if conn.headers.get("origin") not in ALLOWED_ORIGINS:
        return "Origin not allowed"
    if conn.headers.get(CSRF_HEADER) != "1":
        return "Missing X-OpenClip-CSRF header"
    return None


def leaf_routes(app) -> list:
    """Every concrete route, recomputed per call so routes added later are seen. Recent FastAPI wraps each included router in a
    lazy object, so unwrap it (routers here have no prefix)."""
    def walk(routes):
        for r in routes:
            inner = getattr(r, "original_router", None)
            if inner is None:
                yield r
            else:  # low-priority routes (router.frontend()) are only tried after every normal route
                yield from walk(inner.routes)
                yield from walk(getattr(inner, "_low_priority_routes", []))
    return list(walk(app.router.routes))


def find_route(app, scope):
    """(route, matched fully) for the first route that matches; (None, False) if nothing does."""
    partial = None
    for r in leaf_routes(app):
        m, _ = r.matches(scope)
        if m == Match.FULL:
            return r, True
        if m == Match.PARTIAL and partial is None:
            partial = r
    return partial, False


def decide(app, scope) -> tuple[Optional[tuple[int, str]], Optional[str]]:
    """-> ((status, detail) to refuse with, or None to let it through, principal)."""
    conn = HTTPConnection(scope)
    if bad_host := host_problem(conn):
        return bad_host, None
    kind = "WS" if scope["type"] == "websocket" else ("GET" if scope["method"] == "HEAD" else scope["method"])
    route, full = find_route(app, scope)
    allowed = POLICY.get((kind, getattr(route, "path", None))) if route and full else None
    if allowed is PUBLIC:
        return None, None
    principal, by_cookie, bad = authenticate(conn)
    if bad:
        return bad, None
    if principal is None:
        return (401, "Authentication required"), None
    if not full:
        unmapped = route is None and any(r.matches(scope)[0] != Match.NONE for r in app.router.routes)  # the router would serve it
        if unmapped or (route is not None and not any(p == getattr(route, "path", None) for _, p in POLICY)):
            return (403, "No policy for this route"), principal  # fail closed: no CSRF-skip, no handler
        return None, principal  # nothing matches (404), or a policy'd path with the wrong method (405): no handler runs
    if allowed is None:
        return (403, "No policy for this route"), principal
    if principal not in allowed:
        return (403, f"{principal} may not call this route"), principal
    if by_cookie and kind not in ("GET", "WS") and (problem := csrf_problem(conn)):
        return (403, problem), principal
    if kind == "WS" and conn.headers.get("origin") not in ALLOWED_ORIGINS:
        return (403, "Origin not allowed"), principal
    return None, principal


class GuardMiddleware:
    def __init__(self, app):
        self.app = app  # the FastAPI app is reached through scope["app"]

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        refuse, principal = decide(scope["app"], scope)
        if refuse:
            if scope["type"] == "websocket":
                await receive()  # the connect message
                return await send({"type": "websocket.close", "code": 1008})
            return await JSONResponse({"detail": refuse[1]}, status_code=refuse[0])(scope, receive, send)
        scope["oc_guard"] = principal or "public"
        scope["oc_principal"] = principal
        await self.app(scope, receive, send)


async def require_guard(conn: HTTPConnection) -> None:
    """Global dependency: a route reached without passing GuardMiddleware is refused."""
    if "oc_guard" not in conn.scope:
        raise HTTPException(403, "Guard did not run")


# ---------------------------------------------------------------------------
# Logging: nothing secret reaches a log file
# ---------------------------------------------------------------------------

_QUERY = re.compile(r"([?&](?:t|token|code|state|iss|access_token|refresh_token|id_token)=)[^&\s\"]*")
_TOKENS = [
    (re.compile(r"Bearer \S+", re.IGNORECASE), "Bearer REDACTED"),
    (re.compile(r"ya29\.[\w-]+"), "REDACTED"),
    (re.compile(r"1//[\w-]+"), "REDACTED"),
    (re.compile(r'"((?:access|refresh|id)_token)"\s*:\s*"[^"]+"'), r'"\1": "REDACTED"'),
]
_QUIET = ("google", "requests_oauthlib", "oauthlib")  # prefix rule: googleapiclient, google_auth_oauthlib, google.auth...


def redact_query(text: str) -> str:
    return _QUERY.sub(r"\1REDACTED", text)


def _scrub(text: str) -> str:
    for rx, sub in _TOKENS:
        text = rx.sub(sub, text)
    return redact_query(text)


class RedactQuery(logging.Filter):
    """uvicorn's access and error logs print full URLs."""
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(redact_query(a) if isinstance(a, str) else a for a in record.args)
        record.msg = redact_query(record.msg) if isinstance(record.msg, str) else record.msg
        return True


class RedactTokens(logging.Filter):
    """On the root handler: drop chatty third-party DEBUG/INFO and redact bearer and Google tokens from every message."""
    def filter(self, record: logging.LogRecord) -> bool:
        if record.levelno < logging.WARNING and record.name.startswith(_QUIET):
            return False
        record.msg, record.args = _scrub(record.getMessage()), None
        if record.exc_info and not record.exc_text:  # format the traceback now so it can be redacted too
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = _scrub(record.exc_text)
        if record.stack_info:
            record.stack_info = _scrub(record.stack_info)
        return True


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    for h in logging.getLogger().handlers:
        h.addFilter(RedactTokens())
    for name in ("uvicorn.access", "uvicorn.error"):
        logging.getLogger(name).addFilter(RedactQuery())

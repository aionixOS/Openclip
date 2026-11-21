"""
security.py — who may call what.

Principals and how they authenticate:
    ui               HttpOnly cookie ``oc_session`` (SameSite=Strict) whose value is the ui token; set by GET /auth/login?t=<token>.
    creative-studio  ``Authorization: Bearer <token>``
    mcp              ``Authorization: Bearer <token>``
    (the OAuth callback is public; Google's ``state`` protects it)

Tokens are random, one file per principal in <secrets>/api/<principal>.token, created on first start and read on every
request, so ``oc_token.py rotate`` takes effect without a restart.

Authorisation is one default-deny table, POLICY: (method, route path template) -> allowed principals. GuardMiddleware
matches every request against app.routes itself, so mounts, WebSockets, plain Starlette routes and unmatched paths are
covered too, and a refusal happens before the request body is parsed; a route with no row is refused. The global
dependency only asserts that the guard ran.

Cookie-authenticated requests other than GET/HEAD/OPTIONS also need an allowed Origin and ``X-OpenClip-CSRF: 1``, which
forces a CORS preflight. Host must be 127.0.0.1 or localhost (DNS rebinding).
"""
import hmac
import logging
import os
import re
import secrets
from typing import Optional
from urllib.parse import urlsplit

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


def write_token(principal: str) -> str:
    """Replace a principal's token with a fresh random one (atomic, 0600 in a 0700 directory)."""
    os.makedirs(TOKEN_DIR, mode=0o700, exist_ok=True)
    os.chmod(TOKEN_DIR, 0o700)
    token = secrets.token_urlsafe(32)
    path = token_file(principal)
    fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)
    os.replace(path + ".tmp", path)
    return token


def ensure_tokens() -> None:
    for p in PRINCIPALS:
        if not os.path.exists(token_file(p)):
            write_token(p)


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


def match_token(presented: str, tokens: dict[str, str]) -> Optional[str]:
    """The principal this token belongs to. Every principal is compared (no early exit) with a constant-time compare."""
    found = None
    for principal, token in tokens.items():
        if hmac.compare_digest(presented.encode(), token.encode()):
            found = principal
    return found


# ---------------------------------------------------------------------------
# Policy (default deny). ("WS", path) is a WebSocket; ("GET", "/files") is the media mount.
# Phase 2, not built yet: POST /api/v1/ingest (creative-studio); GET /api/v1/assets/* (creative-studio, mcp).
# ---------------------------------------------------------------------------

UI = frozenset({"ui"})
UI_MCP = frozenset({"ui", "mcp"})
UI_MCP_CS = frozenset({"ui", "mcp", "creative-studio"})
PUBLIC = frozenset({"*"})

POLICY: dict[tuple[str, str], frozenset] = {
    ("GET", "/auth/login"): PUBLIC,
    ("GET", "/api/oauth/callback"): PUBLIC,  # protected by the OAuth state
    ("GET", "/files"): UI,
    ("WS", "/ws/progress/{project_id}"): UI,
    # projects, settings
    ("POST", "/api/projects"): UI,
    ("GET", "/api/projects"): UI_MCP,
    ("GET", "/api/projects/{project_id}"): UI_MCP_CS,
    ("DELETE", "/api/projects/{project_id}"): UI,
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
    ("GET", "/api/library/clips"): UI_MCP,
    ("GET", "/api/library/clips/{clip_id}"): UI_MCP_CS,
    ("PATCH", "/api/library/clips/{clip_id}"): UI,
    ("POST", "/api/library/clips/bulk-status"): UI,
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
    ("POST", "/api/library/clips/{clip_id}/publications/{dest_id}/retry"): UI,
    # API docs exist only with OPENCLIP_DOCS=1
    ("GET", "/docs"): UI,
    ("GET", "/redoc"): UI,
    ("GET", "/openapi.json"): UI,
    ("GET", "/docs/oauth2-redirect"): UI,
}


# ---------------------------------------------------------------------------
# Request checks
# ---------------------------------------------------------------------------

def host_ok(conn: HTTPConnection) -> bool:
    return (urlsplit("//" + conn.headers.get("host", "")).hostname or "") in ALLOWED_HOSTNAMES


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
    if cookie and "ui" in tokens and hmac.compare_digest(cookie.encode(), tokens["ui"].encode()):
        return "ui", True, None
    return None, False, None


def csrf_problem(conn: HTTPConnection) -> Optional[str]:
    if conn.headers.get("origin") not in ALLOWED_ORIGINS:
        return "Origin not allowed"
    if conn.headers.get(CSRF_HEADER) != "1":
        return "Missing X-OpenClip-CSRF header"
    return None


def leaf_routes(app) -> list:
    """Every concrete route. Recent FastAPI wraps each included router in a lazy object, so unwrap it (routers here have no prefix)."""
    if not hasattr(app.state, "oc_routes"):
        def walk(routes):
            for r in routes:
                inner = getattr(r, "original_router", None)
                yield from walk(inner.routes) if inner is not None else [r]
        app.state.oc_routes = list(walk(app.router.routes))
    return app.state.oc_routes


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
    if not host_ok(conn):
        return (421, "Host not allowed"), None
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
        return None, principal  # authenticated but no such route: the router answers 404/405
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
    (re.compile(r"Bearer \S+"), "Bearer REDACTED"),
    (re.compile(r"ya29\.[\w-]+"), "REDACTED"),
    (re.compile(r"1//[\w-]+"), "REDACTED"),
    (re.compile(r'"((?:access|refresh|id)_token)"\s*:\s*"[^"]+"'), r'"\1": "REDACTED"'),
]
_QUIET = ("google", "requests_oauthlib", "oauthlib")  # prefix rule: googleapiclient, google_auth_oauthlib, google.auth...


def redact_query(text: str) -> str:
    return _QUERY.sub(r"\1REDACTED", text)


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
        text = record.getMessage()
        for rx, sub in _TOKENS:
            text = rx.sub(sub, text)
        record.msg, record.args = redact_query(text), None
        return True


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    for h in logging.getLogger().handlers:
        h.addFilter(RedactTokens())
    for name in ("uvicorn.access", "uvicorn.error"):
        logging.getLogger(name).addFilter(RedactQuery())

# OpenClip MCP server (read only)

`backend/mcp_server.py` lets an agent such as Claude Code see the Creative Studio originals in OpenClip: the approval queue, publication status, schedules and upload channels. It speaks MCP over stdio. It has no dependencies beyond OpenClip's own `backend/.venv`, and it calls the running OpenClip backend over HTTP as the `mcp` principal (contract section 7).

## Register it with Claude Code

Register it from the OpenClip tree the backend runs from, because the token is read from that tree's `secrets/`:

```bash
claude mcp add openclip -- <OpenClip>/backend/.venv/bin/python <OpenClip>/backend/mcp_server.py
```

To register it from another checkout (for example a worktree), point it at the running instance's secrets and URL:

```bash
claude mcp add openclip -e OPENCLIP_SECRETS_DIR=<OpenClip>/secrets -e OPENCLIP_URL=http://127.0.0.1:8000 \
  -- <checkout>/backend/.venv/bin/python <checkout>/backend/mcp_server.py
```

OpenClip must be running. If it isn't, each tool call returns an error that says so. The backend must also be a build that has `GET /api/v1/originals` and `GET /api/v1/destinations`. On an older build, `list_originals`, `list_destinations` and `publication_status` without a `contentId` return 404.

## Environment

| Variable | Default | Meaning |
|---|---|---|
| `OPENCLIP_URL` | `http://127.0.0.1:8000` | The OpenClip backend. Only plain `http` to `127.0.0.1` or `localhost` is accepted, with no path or credentials in the URL. Anything else exits with status 2. |
| `OPENCLIP_SECRETS_DIR` | `<tree>/secrets` | Where `api/mcp.token` lives, the same setting `security.py` uses. The file must be mode 0600. |

The server reads the token on every call, so `backend/oc_token.py rotate mcp` takes effect at once. The token is never printed. It is also scrubbed from every reply, including error messages.

## Tools

| Tool | Calls | Returns |
|---|---|---|
| `list_originals` | `GET /api/v1/originals` | One row per video and destination: title, destination, status, privacy, `publishAt` (UTC), whether an approval is present, URL, last error and attempts |
| `get_original(contentId)` | `GET /api/v1/assets/{contentId}` | The asset status, and for each publication its status, URL, platform id, error and attempts |
| `list_destinations` | `GET /api/v1/destinations` | Id, name, whether it accepts originals, whether it is monetised, and whether it is connected |
| `publication_status(contentId?)` | either of the above | With a `contentId`, that video's publications. Without one, counts by status plus every publication. |

`contentId` must be `sha256:` followed by 64 lowercase hex characters. The server checks this before it sends anything.

## What it can't do

- **It can't write.** It sends GET requests only, and it has no tool that writes. An unknown tool name gets a JSON-RPC error. OpenClip also refuses every non-GET route to the `mcp` token, and `test_security` checks that no write route lists `mcp`.
- **It can't make account or rights changes.** Approving, editing copy, privacy or schedule, connecting or disconnecting accounts, settings and rights fields all stay with a person in OpenClip's browser UI.
- **It never sees secrets or file paths.** The two `/api/v1` list routes return allowlisted fields only. Responses carry no approval hash, file paths, rights block, YouTube account id, platform tokens or description text.
- **It has no schedule preview.** OpenClip offers no schedule-preview route to `mcp`. For originals, `publishAt` in `list_originals` is the schedule.
- **It can't use the network.** It reaches loopback only, with no proxies and no redirects.

## Tests

```bash
cd backend && .venv/bin/python test_mcp_server.py
```

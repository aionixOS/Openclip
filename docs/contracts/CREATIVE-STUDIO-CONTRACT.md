# Creative Studio ⇄ OpenClip integration contract, v1 (Phase 1 draft)

Status: **Phase 1, accepted for review.** The Creative Studio side is implemented as follows:

- the rights validator, `src/rights/validator.ts`;
- the export sidecar, which carries `sha256` and `rights`;
- `assertPublishable`.

On the OpenClip side, these are implemented:

- authentication (principals and scopes as in section 7);
- a default-deny route policy;
- the CSRF, Origin and Host checks;
- the source-rights gate.

The ingest and asset routes (section 4) are Phase 2 and are not built yet.

Phase 1 implements none of the transfer. This document fixes the shapes, so that Phase 2 builds to them and its tests can check them.

## 1. Roles

| | Creative Studio (creation engine) | OpenClip (publishing engine) |
|---|---|---|
| Owns | references, analysis, hooks, templates, edit docs, render and export, quality checks | library, platform accounts, the approval to publish, schedule, upload, retries, publication status, analytics |
| Source of truth for | the export file and its rights report | publication state and published URLs |
| Never does | publish, hold platform tokens (after the Phase 4 migration) | edit or re-render a Creative Studio export; grant rights |

## 2. Identity

- **Asset identity is `contentId = "sha256:" + hex(sha256(final mp4 bytes))`.** It is computed by Creative Studio at export and written to the export sidecar (`<doc>-v<N>.json` → `sha256`). OpenClip recomputes it from the bytes it stores and refuses a mismatch.
- **Project identity is `projectUid`,** a UUIDv4 kept in the Creative Studio project's `studio.json`. It is created on the first delivery (Phase 2) and stays the same when the project is renamed or served elsewhere. The project slug and path are informational only.
- **Publication identity is `(contentId, destinationId)`, unique.** The same file can go to several destinations or platforms on purpose. A repeat for the same pair always returns the existing publication.
- **OpenClip asset id** is OpenClip's own UUID for the stored asset. It is returned on ingest and is stable.

## 3. The delivery manifest (Creative Studio → OpenClip)

The JSON Schema is in `delivery-manifest.v1.schema.json`, next to this file. Required fields:

```json
{
  "v": 1,
  "contentId": "sha256:<64 hex>",
  "source": {
    "app": "creative-studio", "appVersion": "studio-vX.Y.Z",
    "projectUid": "<uuid>", "project": "<slug>", "doc": "<name>",
    "docVersion": 6, "docSha256": "<hex>", "exportJson": "<path of the sidecar>"
  },
  "file": {
    "path": "<absolute local path>", "sha256": "<hex>", "bytes": 0,
    "durationS": 0, "width": 1080, "height": 1920, "fps": 30,
    "lufs": -14, "truePeak": -1
  },
  "thumbnail": { "path": "<absolute>", "sha256": "<hex>" },
  "copy": {
    "title": "", "description": "", "caption": "",
    "hashtags": [], "tags": [], "hook": "", "hookFormula": null
  },
  "rights": {
    "publishable": true, "commercial": true, "reasons": [],
    "assets": [{ "use": "footage", "verdict": "permitted", "source": "reference",
                 "refId": "", "rights": "own", "licence": null, "holder": null }],
    "attribution": ["\"Inspired\" Kevin MacLeod (incompetech.com), CC BY 4.0, http://creativecommons.org/licenses/by/4.0/"],
    "syntheticMedia": false
  },
  "targets": [{ "destinationId": "<OpenClip destination id>", "privacy": "private", "publishAt": null }]
}
```

Notes on the fields:

- `thumbnail` may be `null`.
- `copy.hookFormula` may be `null`.
- In `targets`, `privacy` is one of `private`, `unlisted` or `public`.

Rules:

- **`rights` is the export sidecar's `rights` block** (`publishable`, `commercial`, `reasons`, `assets`; each row also carries its `asset`) copied verbatim. Creative Studio then adds `attribution` and `syntheticMedia` when it builds the manifest (Phase 2); the sidecar does not carry them today. Creative Studio refuses to send a manifest unless `assertPublishable(rights)` passes, and OpenClip checks it again (defence in depth).
  - `publishable: false` means refused (422).
  - `commercial: false` is refused for any destination marked `monetised`.
- **`attribution` lines are appended to the platform description or caption** by OpenClip. A person cannot remove them at approval time while the asset needs them.
- **`copy` is a proposal.** OpenClip stores it, validates it against platform limits, and the person may edit it at approval. Any edit invalidates an earlier approval (section 6).
- **`file.path` is read once.** OpenClip copies the bytes into its own library and verifies the sha256. After that, Creative Studio may delete or overwrite the export.

## 4. Inter-app API (OpenClip, provisional names)

All requests go to `127.0.0.1` with `Authorization: Bearer <token>`. The token belongs to principal `creative-studio`; see section 7.

| Method | Path | Body / result | Idempotency |
|---|---|---|---|
| POST | `/api/v1/ingest` | manifest → `201 {assetId, contentId, status, publications:[…]}`, or `200` with the same body when it already exists | keyed on `contentId`; same `contentId` with different bytes → `409` |
| GET | `/api/v1/assets/{contentId}` | `{assetId, contentId, status, publications:[{destinationId, platform, status, url, platformId, error, attempts, updatedAt}]}` | read only |
| GET | `/api/v1/destinations` | `[{id, name, platform, allowOriginal, monetised, connected, …}]` | read only |
| GET | `/api/v1/originals` | the asset bodies; each publication also has `privacy`, `publishAt`, `approved`, `approvedAt` (`approved` goes back to false after a successful upload) | read only |
| GET | `/api/v1/petals?destination=<id>` | `[{clipId, title, durationS, rights, holder, commercial, sourceTitle, sourceUrl, campaign}]` (`campaign` is `{name, url, scope, platforms, rules}` for a campaign petal, else `null`): clips cleared for the destination's platform, not rejected, file on disk, not named by a stored original; no path. Unknown, missing or Threads destination → `400` | read only |
| GET | `/api/v1/petals/{clipId}?destination=<id>` | `{ok, problem, platform, path, sha256, bytes, durationS, rights, licence, holder, commercial, sourceTitle, sourceUrl, campaign}`; `ok` is false with a `problem` when the live petal check refuses or the file is missing. Unknown clip → `404`, bad destination → `400`. `commercial` is true only for a paid campaign, a licence or our own content | read only |
| GET | `/api/v1/stats` | `[{contentId, format, title, hook, hookFormula, project, doc, publications:[{platform, url, views, likes, comments, shares, saves, avgViewPct, fetchedAt}]}]`, one entry per original with a published publication; unknown values are `null` | read only; refreshed every 6 h (YouTube Data/Analytics API, Instagram media insights; Instagram `avgViewPct` is always `null`) |

Status codes:

- `400`: schema invalid.
- `401` or `403`: authentication or scope.
- `409`: checksum conflict.
- `413`: file too large.
- `422`: not publishable, rights incomplete, or the format is wrong for a target (for example, a Reel that is not 1080×1920).
- `503`: OpenClip is busy. The caller retries with backoff.

## 5. Status lifecycle (owned by OpenClip)

Asset: `received` → `stored` → `ready_for_approval`.

Publication, per destination:

- Main path: `awaiting_approval` → `approved` → `uploading` → `scheduled` (private plus `publishAt`) → `published`.
- `uploading` can also fail:
  - `failed_retryable` goes back to `uploading` after backoff;
  - `failed_terminal` needs a person.
- `scheduled` and `published` can go to `revoked` (approval withdrawn; the post is made private).
- `awaiting_approval` and `approved` (before the upload starts) can go to `rejected`: a person turned it down in OpenClip. It is terminal, and the video is never uploaded to that destination.

Creative Studio mirrors the last-read state into a versioned artifact `delivery/<doc>` and never writes OpenClip state.

## 6. Approval

There is exactly one required human step: **Approve to publish, in OpenClip.**

- **The approval screen shows:**
  - the video preview;
  - destination platforms and accounts;
  - title and description;
  - caption and hashtags;
  - thumbnail;
  - privacy;
  - time or schedule;
  - rights and compliance status (the `rights` block, attribution lines and reasons).
- **An approval is a record:** `{publicationId, approvedBy, approvedAt, approvalHash}`. `approvalHash = sha256` of the canonical JSON of `{contentId, destinationId, platform, account, title, description, caption, hashtags, tags, thumbnail sha256, privacy, publishAt}`. When the person marks an Instagram publication as a Trial Reel, `trial: true` is added to that JSON (absent otherwise, so earlier approvals keep their hash).
- **Before every platform call, the publisher recomputes `approvalHash`.** A mismatch means a material change, so it returns the publication to `awaiting_approval` and does not upload.
- **Only a human session principal can approve,** never the Creative Studio or MCP principals.
- **After approval, the publisher retries, schedules and verifies without asking again.**
- **Acceptance tests use `privacy: private` only.**

## 7. Principals and scopes (OpenClip)

| Principal | Credential | May | May not |
|---|---|---|---|
| `ui` (a person in the browser) | server-side session cookie `oc_session` (a random id; only its sha256 is stored; 30 days; HttpOnly, SameSite=Strict), started by a one-time login link (5-minute nonce, minted by `open.sh`). Writes made with the cookie also need an allowed `Origin` and `X-OpenClip-CSRF: 1`. The ui token itself is accepted only as a Bearer token, for scripts. | everything, including approve, connect and disconnect accounts, settings, production run, recording source rights | — |
| `creative-studio` (inter-app) | Bearer token (32 random bytes), stored in the macOS Keychain on the Creative Studio side | `POST /api/v1/ingest`, `GET /api/v1/assets/*`, `GET /api/v1/originals`, `GET /api/v1/destinations`, `GET /api/v1/petals*`, `GET /api/v1/stats` | approve, accounts, settings, library edits, the creator-clip pipeline |
| `mcp` (agent) | Bearer token, separate | read library and status, `GET /api/v1/assets/*`, `GET /api/v1/originals`, `GET /api/v1/destinations`, `GET /api/v1/stats`, preview a schedule | approve, accounts, settings, rights fields |

- Tokens are stored as files with mode 0600 in OpenClip's `secrets/` directory (mode 0700) and compared in constant time.
- They are never logged. The access log redacts `Authorization` and `t=`/`code=` query parameters.
- Rotation: `backend/oc_token.py rotate <principal>` (live at once, no restart).

## 8. Failure handling

- **Delivery:** the Creative Studio `deliver` node retries on network errors and `503` with backoff. A re-POST is safe because ingest is idempotent.
- **Upload:** OpenClip's existing classes apply:
  - expired token: needs a reconnect, terminal;
  - quota: wait;
  - 5xx: backoff, 5 attempts;
  - other 4xx: terminal.

  The crash-recovery marker becomes content-keyed (`cs<sha256[:10]>`) for YouTube. For Instagram, a pending marker blocks a blind retry.
- **Quota:** YouTube units are counted per day (an insert costs 1,600). Instagram uses its 24-hour publish limit. A publication over quota is deferred, not failed.

## 9. Separation from creator-derived clips

- Creative Studio deliveries create OpenClip assets of kind `original` and may only target destinations that allow `original`.
- OpenClip's existing creator-clip pipeline (projects from YouTube URLs) keeps its own path.
- **Its automatic scheduling and publishing needs documented usage rights per source** (credit is not permission). Built in OpenClip Phase 1: each channel has `usage_rights` (`none` | `permission` | `licensed` | `own`) with evidence, set only by `ui` through `PUT /api/channels/{id}/rights`. The gate holds at approval, slot scheduling, `sync_schedules` and just before every upload. A clip with no source channel is refused until the user decides how to record its rights.

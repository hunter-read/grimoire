# Architecture

A developer-facing map of how Grimoire fits together: what lives where, how a request
flows end-to-end, how authentication and OIDC work, and how schema changes are applied at
startup. It complements the high-level overview in the [README](../README.md) and the
schema reference in [`docs/data-model.md`](data-model.md).

All `file_path` references point at the current code - if you change a module's shape,
update the matching section here.

## Stack

- **Frontend** - React 19 + Vite 8 SPA in TypeScript, React Router v7, React Context
  (no Redux/Zustand), i18next (see [`frontend/src/locales/`](../frontend/src/locales) for available locales;
  only `en-US` is bundled, the rest load on demand),
  Vitest + React Testing Library.
- **Backend** - FastAPI (async) + SQLAlchemy 2.0, SQLite with FTS5 full-text search
  (or PostgreSQL 15+ with `tsvector` search, when `DATABASE_URL` is set - see
  [PostgreSQL](postgresql.md)), PyMuPDF (`pymupdf`) for PDF→WebP rendering, PyJWT auth.
- **Optional** - Valkey/Redis for in-memory page-image caching (falls back to disk).

The FastAPI backend serves both the REST API under `/api/*` and the static React build
(`frontend/dist/`) via a catch-all route. In development, Vite proxies `/api` to the
backend on port 9481.

## Module map

### Backend

| Path | Responsibility |
| --- | --- |
| [`backend/main.py`](../backend/main.py) | FastAPI app construction, router registration, the `lifespan` startup hook (library scan, user seeding, wiki migrations, scheduler), and the SPA catch-all `serve_frontend`. |
| [`backend/config/`](../backend/config/__init__.py) | Configuration, split by concern: `env.py` reads every environment variable the backend uses, typed, with its default (the one place `os.environ` is read); `paths.py` the data dirs under `DATA_PATH`; `defaults.py` fixed settings such as cache headers; `logs.py` logging setup (incl. the in-memory ring buffer for `/api/logs`); `db.py` the `engine`, `SessionLocal` and the `get_db` dependency; `valkey.py` the optional Valkey client (`valkey_client()`). `backend.config` is a facade over them - `config.X` reads, and assigning it writes, the module that defines `X` - and holds `startup()`, which creates the data dirs, opens and migrates the database and connects Valkey. Importing it does no file, database or network I/O - see [Startup and migrations](#startup-and-migrations). |
| [`backend/models/`](../backend/models/) | ORM models split by domain (`library.py`, `media.py`, `users.py`, `campaigns.py`, `settings.py`, among others); `db.py` holds `init_db`, which applies the Alembic migrations. See [`docs/data-model.md`](data-model.md). |
| [`backend/auth.py`](../backend/auth.py) | JWT creation/validation, the `get_current_user` dependency, and the role-guard dependencies (`require_admin`, `require_gm_or_admin`, `require_not_guest`). |
| [`backend/password_hash.py`](../backend/password_hash.py) | Password hashing and verification in passlib's `bcrypt_sha256` format, on `bcrypt` directly; `backend/auth.py` re-exports `hash_password`/`verify_password`. |
| [`backend/api_keys.py`](../backend/api_keys.py) | Personal API keys: the tag → permission table, the read-only / excluded route markers, the role-derived levels each user is offered, key hashing, and the per-request check `get_current_user` runs when an `X-API-Key` is presented. See [API keys](api.md#api-keys). |
| [`backend/indexer/`](../backend/indexer/) | Library scanning, PDF FTS5 indexing, thumbnail generation, and OPF/metadata parsing. PDF text extraction runs in an isolated subprocess (see below). |
| [`backend/pdf_worker.py`](../backend/pdf_worker.py) | Standalone entry point for the spawned PDF text-extraction process. Imports only `pymupdf`/OCR libs and `backend.config` for its settings, which opens no DB and runs no migrations, so a throwaway extraction child stays light. |
| [`backend/addons/`](../backend/addons/) | Community add-ons: installable metadata scrapers. Manifest validation, on-disk discovery and install state, integrity-verified installation, HTTP fetching with a response cache, the declarative interpreter (records → ranked search → mapped fields), the isolated script runner, and the fetched-vs-current diff. See [`docs/addons.md`](addons.md). |
| [`backend/mcp_server/`](../backend/mcp_server/) | The MCP server for AI assistants, behind `MCP_ENABLED`. `server.py` (the official `mcp` SDK server: it owns JSON-RPC, version negotiation and the transport, and calls Grimoire's tools, resources and prompts), `tools/` (the tools, grouped by area, each calling the REST handler for the same job), `resources.py` (`grimoire://` URIs), `prompts.py` (prompts and argument completion). The HTTP transport is `routers/mcp`. See [`docs/mcp.md`](mcp.md). |
| [`backend/render/`](../backend/render/) | Page rendering: `pool.py` (the API the page, tile, map and MCP routes call, and the pool of render worker processes behind it), `worker.py` (a worker's entry point), `ops.py` (the MuPDF work itself, shared with the in-process path), `documents.py` (`open_document` and the EPUB layout, re-exported by `indexer.formats`), `outline.py` (the table-of-contents reader, re-exported by `indexer.outline`) and `memory.py` (the store-shrink + `malloc_trim` reclaim). See [Page rendering](#page-rendering) below. |
| [`backend/addon_worker.py`](../backend/addon_worker.py) | Standalone entry point for the spawned add-on script process. Unlike `pdf_worker`, imports nothing from `backend`, not even `config` - a child running third-party code must not reach the DB or our internals. |
| [`backend/routers/`](../backend/routers/) | One package per feature area (see the router shape below). |
| [`backend/services/`](../backend/services/) | Domain logic shared by more than one router, or used outside the HTTP layer: access control, app settings, book documents and access, campaign data, the library scan and cleanup, media access, share links, search, and more. Routers, the render pool, the scheduler, the library watcher and the MCP server all call into it. |
| [`backend/library_watch/`](../backend/library_watch/) | Watching the library for changes: `changes.py` decides which filesystem events matter and whether a scoped or full scan covers them, `settings.py` resolves the env pins and detects network shares, `watcher.py` runs the `watchdog` observer, the quiet-period queue, and the supervisor that follows the settings. Started from `lifespan` in the worker that holds the scan lock. |
| [`backend/events/`](../backend/events/__init__.py) | Live updates: telling open pages what changed. `capture.py` turns database commits into events, `audience.py` decides who may be told, `publisher.py` queues them, `hub.py` holds the streams open on this worker, `relay.py` passes events between workers. The stream itself is `routers/events`. See [Live updates](#live-updates). |
| [`backend/scheduler.py`](../backend/scheduler.py), [`backend/backup_scheduler.py`](../backend/backup_scheduler.py) | The scheduled library rescan and the scheduled backup: a thread each, sleeping until the next run. |
| [`backend/session_creator.py`](../backend/session_creator.py) | Campaign session scheduling - apply recurrence on startup and auto-create upcoming sessions. |
| [`backend/sessions.py`](../backend/sessions.py) | Login-session lifecycle behind refresh tokens: issue, rotate, revoke. Access tokens stay stateless; this is what makes a session revocable. |
| [`backend/schedule_owner.py`](../backend/schedule_owner.py) | Picks the one worker that runs the scheduled rescans and backups (`scheduler.py`, `backup_scheduler.py`), by a file lock held for the life of the process, and keeps them in line with their settings. |
| [`backend/session_purger.py`](../backend/session_purger.py) | Daily background thread deleting what has expired: long-dead `auth_sessions` rows, wiki pages past their 30 days in the trash, and the rows of content packs whose folder is gone. Claims a file lock so only one worker runs it. |
| [`backend/seed_users.py`](../backend/seed_users.py) | First-run / env-driven user pre-seeding. |

#### Router package shape

Every package under `backend/routers/` follows the same layout (larger packages add focused
modules like [`books/pages.py`](../backend/routers/books/pages.py) or
`campaigns/sessions.py`):

- `__init__.py` - builds the `APIRouter` and registers routes via `add_api_route(...)`.
  Auth-adjacent packages expose **two** routers: a `public_router` (mounted directly on the
  app, no auth) and a `router` (mounted under the authenticated `/api` parent). See
  [`routers/auth/__init__.py`](../backend/routers/auth/__init__.py).
- `core.py` - the endpoint handler functions (plain functions, no decorators).
- `_schemas.py` - Pydantic request/response models (when needed).
- `_helpers.py` - shared internal helpers (when needed).

A package's `_`-prefixed modules are private to it. Code that two routers share lives in
[`backend/services/`](../backend/services/), or in a top-level `backend/routers/_*.py`
module when it is HTTP-only (response headers, error mapping). Nothing outside
`backend/routers/` imports a router except `main.py`, which mounts them, and the MCP
server, whose tools call the REST handlers.
[`tests/test_layering.py`](../backend/tests/test_layering.py) enforces both rules.

### Frontend

| Path | Responsibility |
| --- | --- |
| [`frontend/src/App.tsx`](../frontend/src/App.tsx) | Router setup, protected routes, and the context-provider tree. |
| [`frontend/src/api.ts`](../frontend/src/api.ts) | The API client everything imports from. [`api/client.ts`](../frontend/src/api/client.ts) is the transport - attaches the JWT, refreshes a stale token once, turns error bodies into `ApiError`s - plus the `client` typed from the OpenAPI schema and the `mediaUrl(...)` helper for image/download URLs; the per-feature namespaces (`campaigns`, `auth`, `settings`, …) live beside it in `api/`. [`api/schema.d.ts`](../frontend/src/api/schema.d.ts) is generated from the backend - see [TypeScript](typescript.md). |
| [`frontend/src/context/`](../frontend/src/context/) | `AuthContext` (sign-in status + current user), `UISettingsContext`, `FavoritesContext`, among others. |
| [`frontend/src/views/`](../frontend/src/views/) | Page-level components - one per route. |
| [`frontend/src/components/`](../frontend/src/components/) | Shared UI components (one component per file - enforced by ESLint). |
| [`frontend/src/hooks/`](../frontend/src/hooks/), [`frontend/src/utils.ts`](../frontend/src/utils.ts) | Reusable hooks and helpers. |

## Request lifecycle

A typical authenticated API call:

```mermaid
sequenceDiagram
    participant UI as React view
    participant API as api.ts
    participant FA as FastAPI (/api)
    participant Dep as get_current_user
    participant H as handler (core.py)
    participant DB as SQLAlchemy / SQLite

    UI->>API: campaigns.get(id)
    API->>FA: fetch('/api/campaigns/:id')<br/>Authorization: Bearer <JWT>
    FA->>Dep: resolve dependency
    Dep-->>FA: CurrentUser (or 401)
    FA->>H: call handler(user, ...)
    H->>DB: query (get_db session)
    DB-->>H: rows
    H-->>FA: dict / Pydantic model
    FA-->>API: JSON response
    API-->>UI: parsed body (on 401: refresh once and retry, else dispatch grimoire:unauthorized)
```

Key points:

- **Frontend** - [`api/client.ts`](../frontend/src/api/client.ts) sends the access token as
  an `Authorization: Bearer` header. The token is held in memory only
  ([`api/accessToken.ts`](../frontend/src/api/accessToken.ts)), never in `localStorage`; after
  a reload `AuthContext` gets a new one from the refresh cookie. On a `401` the client asks
  `/api/auth/refresh` for a new token once and replays the request. If that fails too it
  dispatches a `grimoire:unauthorized` window event; `AuthContext` signs the user out and the
  app shows the login screen.
- **Auth boundary** - the authenticated API is a single parent router built with
  `APIRouter(prefix="/api", dependencies=[Depends(get_current_user)])` in
  [`main.py`](../backend/main.py). Every sub-router mounted under it inherits the JWT
  requirement. Truly public endpoints (`/api/auth/status|setup|login`, OIDC, health, the
  calendar feeds) are registered as separate `public_router`s mounted directly on the app.
- **Handler → DB** - handlers take their session from the `get_db` dependency and return
  dicts/Pydantic models that FastAPI serializes to JSON. Only code outside a request (the
  scanner, the OCR queue, background workers) opens `SessionLocal()` itself.
- **Static assets** - the Vite build's hashed assets are mounted at `/assets` via
  `StaticFiles`. Any path no route takes falls through to `serve_frontend`, which returns
  the requested file if it exists (with a path-traversal guard) or `index.html` with
  `Cache-Control: no-store` so the SPA can client-route. HEAD gets the same answer as GET,
  and other methods a 405. Paths under a server-side prefix - `/api`, `/mcp`, `/opds`,
  `/.well-known`, and the OAuth endpoints `/authorize`, `/token`, `/register` and `/revoke` -
  are never SPA routes, so a miss there gets a JSON 404 (or a 405 when another route takes
  the path under a different method) instead: their callers parse the answer as JSON. See
  [`backend/spa_fallback.py`](../backend/spa_fallback.py).
- **MCP OAuth** - with `MCP_OAUTH_ENABLED`, the `mcp` SDK's OAuth routes are mounted at the
  site root (where clients look for them) ahead of the SPA catch-alls, so they sit outside
  `/api`, its dependencies and the OpenAPI schema. The SDK speaks the protocol; Grimoire's
  provider stores clients, requests and grants in the database, and a grant is an `api_keys`
  row. See [`backend/mcp_oauth`](../backend/mcp_oauth/__init__.py).

### Live updates

An open page keeps one `EventSource` on `GET /api/events` and is told *what* changed,
never the new content. It then asks the ordinary endpoint, so access rules are not
written twice. Job progress is the exception: `scan.status` and `duplicates.status`
carry the status itself. The events are listed in the
[API reference](api.md#live-updates).

```mermaid
flowchart LR
    W[Handler, import,<br/>MCP tool] -->|commit| C[capture.py]
    J[Scan, duplicate scan,<br/>log lines] -->|touch| P
    C -->|publish| P[publisher.py]
    P --> H[hub.py<br/>this worker's streams]
    P --> R[relay.py<br/>Valkey or files]
    R --> H2[hub.py<br/>other workers]
    H --> E1[open pages]
    H2 --> E2[open pages]
```

**On the server** ([`backend/events/`](../backend/events/__init__.py)):

- **Commits publish by themselves.** `capture.py` listens to every SQLAlchemy session. A
  flush notes which characters, notes and GM screen panels changed, the commit works out who
  may be told, and the events go out once it has succeeded; a rollback drops them. A new
  handler therefore publishes nothing. The exception is a bulk `query.update()` or
  `.delete()`, which skips the ORM: say what it changed with `character_left`,
  `note_sharing_changes` or `account_changed`.
- **Each event names its audience**, worked out in `audience.py` by the same rules as the
  endpoint that serves the content: the table for a character, a note's readers for a note,
  the GM whose board it is for a GM screen, admins for jobs and logs. Someone who can't open a note isn't
  told it exists. Change one of those access rules, and change its audience with it.
- **Publishing never blocks or raises.** Scans, OCR and the logger publish from background
  threads, so events are queued and handed to the event loop by a thread of their own.
  Something that changes many times a second calls `touch`, which sends its latest state at
  most once a second.
- **Between workers**, events go through Valkey's publish/subscribe (`grimoire:events:<database number>`), or
  without Valkey through files in the local temp directory: each worker appends to its own
  and reads the others' twice a second, only while it has a stream open. A lone worker does
  neither.
- **A stream outlives its access token**, so it is tied to the login session: it checks that
  every minute, and at once when the session or the account's role changes.
- **Shutdown** closes the streams first (`shutdown.py`). uvicorn otherwise waits for every
  open response, and a stream never ends. An open stream isn't activity either:
  [`backend/idle.py`](../backend/idle.py) ignores it.

**In the browser**, [`lib/liveEvents.ts`](../frontend/src/lib/liveEvents.ts) shares one
connection per tab between everything on the page. It is open only while something listens
and the tab is visible, reconnects with growing waits, and counts as live only once `hello`
has arrived, so a proxy that holds the stream back is noticed. After a gap it tells every
listener to ask again. Use it through these hooks:

- [`useLiveUpdates(matches, refresh)`](../frontend/src/hooks/useLiveUpdates.ts) calls
  `refresh` when an event matches, gathering a burst into one call, and after a gap. A page
  that already shows its own changes leaves them out with `isOwnChange`: every request names
  its tab in `X-Client-Id`, and the event repeats it.
- [`useLiveStatus`](../frontend/src/hooks/useLiveStatus.ts) follows a job's status, and says
  whether the stream is telling it. While it isn't, the page polls.

A page must not overwrite what somebody is changing: the GM screen holds back a refresh while
a value is being saved or a panel dragged, and the note editor says the note has changed and
keeps the draft.

### Page images and caching

Book pages are rendered on demand by
[`routers/books/pages.py`](../backend/routers/books/pages.py) (`serve_book_page`):

1. If a rendered WebP is already in **Valkey** (when configured), stream it back.
2. Else if it's on the **disk cache**
   (`DATA_PATH/page_cache/<path-hash>_<content-token>_<page>_<width>.webp`), serve it (and
   backfill Valkey).
3. Else **render** the page with PyMuPDF, write it to both caches, and stream it. See
   [Page rendering](#page-rendering) for where that render runs.

The small copies of audio covers (`art_<source-hash>_<pixels>.webp`, from
[`services/media/audio_artwork.py`](../backend/services/media/audio_artwork.py)) share the
disk cache and its size limit.

Both cache keys embed a **content token** - the first 8 hex chars of the book's
`content_hash` (`content_token()` in
[`services/content_cache.py`](../backend/services/content_cache.py)). This is what makes the
caches genuinely content-addressed: replacing a file at the same path yields a different
token, so the previous renders become unreachable rather than being served as if they were
current. Rows that predate content hashing fall back to a digest of the path, preserving the
old behaviour until the next scan backfills them.

All three paths send `Cache-Control: private, max-age=31536000, immutable`
(`_PAGE_CACHE_HEADERS` in [`config/defaults.py`](../backend/config/defaults.py)) plus an `ETag` carrying the
same token, so browsers cache aggressively but can still revalidate a replaced file (the
`immutable` policy alone would pin a stale page for a year). Because image/download URLs are
used in `<img>`/download contexts that can't set an `Authorization` header, they authenticate
via the HttpOnly session cookie. Thumbnails work the same way, cached under
`DATA_PATH/thumbnails/`. Map images (`/api/maps/:id/page/:n`, `/api/maps/:id/vtt/image`) keep
one URL when the file is replaced, so they are sent `private, no-cache` with an `ETag` from
the map's content token, page and width; the browser revalidates and gets a `304` while its
copy is current.

The disk cache is bounded by `PAGE_CACHE_MAX_MB` and trimmed oldest-first by
`sweep_page_cache()` at startup and after each library scan - superseded renders are
unreachable but still occupy space, so a sweep is what reclaims them.

### Page rendering

Everything a request asks of PyMuPDF goes through
[`render/pool.py`](../backend/render/pool.py): whole pages, zoom tiles, PDF maps, the MCP
`view_page` tool, the reader's text and word-box lookups, the table of contents, and page
export with its page-size and shape-detection helpers. By default that work runs in spawned
processes rather than in the app process - a pool of `RENDER_WORKERS` (default 1) workers,
plus a one-shot process per export:

- **Crash isolation.** MuPDF is C; a malformed file can crash it. A crash kills one worker,
  fails the requests it had in flight with a 500, and the next request starts a fresh worker.
  The app process, which has no supervisor at `WORKERS=1`, stays up. A request that gets no
  answer in `REQUEST_TIMEOUT` (120 s) stops its worker the same way.
- **One worker per book.** A file path hashes (BLAKE2b) to a worker, which keeps up to ten
  documents open. A book is therefore only ever used by one thread, which PyMuPDF requires,
  with no locking. Hashing rather than balancing means a few busy books can share a worker
  while another sits idle; across many readers it evens out.
- **Parallelism.** PyMuPDF holds the GIL while it rasterises, so threads cannot render in
  parallel; processes can. Inside a worker, rasterizing runs on one thread and WebP encoding
  (which releases the GIL) on two more, so encoding one page overlaps rasterizing the next.
- **Lazy start, idle exit.** A worker starts on the first request routed to it (about 0.2 s)
  and exits after `PAGE_IDLE_RELEASE` seconds without one, returning all of its memory.
- **Light children.** A worker imports only `backend.render` (PyMuPDF and Pillow, about
  50 MB) - not `backend.config`, the indexer or SQLAlchemy; its settings arrive as arguments.

- **Exports run on their own.** An export can take minutes (up to 100 images or 200
  cut-outs), which would hold up every book routed to its worker and trip the request
  timeout, so each one runs in a fresh process
  ([`render.pool.export`](../backend/render/pool.py) and `worker.export_main`, running
  [`services/page_export/run.py`](../backend/services/page_export/run.py)) with its own
  `EXPORT_TIMEOUT` of 10 minutes. The result comes back through a temp file, as text
  extraction's does.

The protocol is a pipe per worker carrying `(request_id, op, args)` and answers matched by
id. Errors the caller turns into a 400 (`PageOutOfRange`, `TileOutOfRange`) cross the pipe
as themselves; anything else arrives as a `RenderError`. `evict(path)`, called when a file is
replaced in place, reaches the worker holding it and is ordered with that worker's other
requests.

`RENDER_WORKERS=0` runs the same operations in the app process through the `open_pdf()`
document cache in [`services/books/documents.py`](../backend/services/books/documents.py), as
rendering worked before: no extra process, no crash isolation. PyMuPDF holds the GIL for
the whole of a rasterise, so there pages and tiles take turns through
`pool._InProcessRaster`: one rasterise at a time, with a short nap before each turn that
stretches while other threads keep taking the interpreter, until they have left it alone for
a few naps in a row. A render expected to take well over `IN_PROCESS_BAND_SECONDS`, going by
how long a pixel took in the renders before it, is drawn in bands of about that long from
one display list (`ops._rasterize`, at most `ops.MAX_BANDS`), napping the same way between
them; a faster one is drawn whole. The event loop and request threads so wait for about a
band, not a queue of whole pages (issue #975).

### Change and move detection

`scan_library` records each file's `content_hash` alongside `file_mtime` + `file_size`. The
stat pair is a cheap gate: a rescan re-hashes a file only when its mtime or size changed, so
an unchanged library is walked without reading any file contents (see
[`indexer/hashing.py`](../backend/indexer/hashing.py)). This matters because a full-library
hash on every scheduled rescan would be I/O-bound on the entire collection.

Two things fall out of storing the hash:

- **Replaced in place** (same path, new bytes) - `_handle_replaced_book` calls
  `invalidate_book_content` to drop the page caches, open PyMuPDF handle, FTS rows, and
  thumbnail, then clears the completeness flags so the normal thumbnail/page-count/indexing
  phases rebuild the book. A map, token or 3D model whose stat moved is hashed in the walk
  (`_refresh_replaced` in [`indexer/media.py`](../backend/indexer/media.py)): an unchanged
  digest only records the new mtime, and a new one runs `refresh_media_file`, the same
  refresh an in-app replace does - new hash, size and thumbnail, a model's triangle count,
  and a map's cached renders dropped. A media row stored before `file_mtime` existed gets
  its stat recorded instead, without a hash, so later changes to it are caught.
- **Moved** (new path, same bytes) - `_detect_moves` runs inside `_reconcile_missing`, which
  already knows exactly which rows just went missing. A match re-points the existing row
  instead of leaving it missing and inserting a duplicate, so tags, favorites, bookmarks, and
  reading progress survive (issue #284). It is accepted only when exactly one gone row and
  exactly one *newly inserted* row share a hash. Restricting destinations to new rows is what
  keeps byte-identical duplicates (common in TTRPG libraries) safe: a file that was already
  there did not move, so it can never be claimed as somewhere else's destination.

## Authentication & OIDC

### JWT and roles

- Access tokens are short-lived HS256 JWTs signed with `SECRET_KEY`, carrying `typ`
  (`access`), `sub` (user id), `username`, `role`, `iat`, `jti`, `sid` (the `auth_sessions`
  row they were issued under) and an `exp` of `ACCESS_TOKEN_EXPIRE_MINUTES` (30 by default) -
  see `create_token` / `decode_token` in [`auth.py`](../backend/auth.py). Logging in also
  sets a refresh token in an `HttpOnly` cookie, good for `REFRESH_TOKEN_EXPIRE_DAYS` (30 by
  default). It is single-use and rotates on every refresh; only its hash is stored (see
  [`sessions.py`](../backend/sessions.py) and [Security](security.md)).
- **Roles**: `admin` (full access incl. user management), `gm` (edit metadata, re-scan
  a single book, manage content), `player` (read-only), plus `guest` - a campaign-scoped, code-only
  account with no library access.
- `get_current_user` accepts the token from the `Authorization: Bearer` header, or on
  `GET`/`HEAD` from the HttpOnly `grimoire_session` cookie, so browser-embedded images and
  downloads authenticate without a header. It requires `typ: "access"` (or no `typ`, for
  tokens minted before the claim) and every identity claim. Role guards (`require_admin`, `require_gm_or_admin`, `require_not_guest`) layer on
  top per-route.
- An `X-API-Key` header takes precedence over any session. `get_current_user` hands it to
  [`api_keys.authenticate`](../backend/api_keys.py), which finds the key by hash, then maps
  the matched route's OpenAPI tag to a permission and its method to a level (Read or Read
  and write). A key that passes becomes a `CurrentUser` for its **owner**, with their
  current role and `api_key_id` set, so role guards and handlers run exactly as for the
  owner's session - the key can only narrow that. Because the check keys off the route's
  tag, every router under `/api` is covered automatically. A new router tag must be added
  to the permission table or to `EXCLUDED_TAGS` - `backend/tests/test_api_keys.py` fails
  until it is. The levels a user is *offered* come from the same routes: each route's role
  guard says which roles can call it (`api_keys.available_levels`).

### Password / guest login

`POST /api/auth/login` verifies a username/password (bcrypt) and returns a JWT.
`POST /api/auth/guest-login` exchanges a 10-char campaign invite code for a guest-scoped
JWT (only when guest access is enabled). First-run `POST /api/auth/setup` creates the
initial admin. All three are public routes - see
[`routers/auth/__init__.py`](../backend/routers/auth/__init__.py).

### OIDC (authorization code + PKCE)

Implemented in [`routers/oidc/`](../backend/routers/oidc/) against any standards-compliant
IdP (Keycloak, Authentik, Authelia, Auth0, Okta, …). The IdP is configured at runtime via
**Settings → Sign-in**; each field can be pinned/locked by an environment variable
(`OIDC_*`, see the `OIDC_ENV` map in [`config/env.py`](../backend/config/env.py)).

```mermaid
sequenceDiagram
    participant B as Browser
    participant G as Grimoire (/api/auth/openid)
    participant S as State store
    participant IdP as OIDC Provider

    B->>G: GET /api/auth/openid/login
    G->>S: put(state → {nonce, code_verifier, return_to})
    G-->>B: 302 to IdP authorize (code_challenge S256)
    B->>IdP: authenticate & consent
    IdP-->>B: 302 to /api/auth/openid/callback?code&state
    B->>G: GET /api/auth/openid/callback
    G->>S: pop(state) → verifier + nonce
    G->>IdP: token exchange (code + code_verifier)
    IdP-->>G: id_token + access_token
    G->>IdP: fetch JWKS, validate id_token (iss/aud/nonce)
    G->>IdP: GET /userinfo (merge groups/roles)
    G->>G: resolve/register user, open a session
    G-->>B: 302 return_to + Set-Cookie (session, refresh)
    B->>G: POST /api/auth/refresh (refresh cookie)
    G-->>B: access token
```

Notes:

- **PKCE + nonce** - `oidc_login` generates a `state`, `nonce`, and PKCE verifier/challenge,
  stashes the per-flow secrets in the state store keyed by `state`, and redirects to the
  IdP's authorization endpoint (endpoints are read from config or auto-discovered from the
  issuer's `.well-known/openid-configuration`).
- **State store** - `_state_store` in
  [`routers/oidc/_state.py`](../backend/routers/oidc/_state.py) holds each flow for 10
  minutes. With `VALKEY_URL` set it is shared through Valkey (`ValkeyStateStore`, single-use
  via `GETDEL`), so a callback can land on a different worker or replica than the login that
  started it; without Valkey it is an in-process dict (`MemoryStateStore`), enough for one
  worker. The IdP's JWKS is cached the same way.
- **Callback** - `oidc_callback` checks and spends `state` before anything else (an IdP
  error included), exchanges the code for tokens, validates the `id_token` against the IdP's
  JWKS (checking issuer/audience/nonce), optionally merges `/userinfo` claims (some IdPs only
  expose groups there) - only when the userinfo `sub` matches the ID token's, and taking
  `email` with its `email_verified` from one response or the other, never a mix - resolves
  or auto-registers the user, then opens a session.
- **Token handoff** - nothing travels in the URL. The callback sets the session and refresh
  cookies and redirects to `return_to`; the SPA then resumes the session from the refresh
  cookie exactly as it does for a returning user (`AuthContext`). An older build put the JWT
  in the fragment (`#oidc_token=...`); the login page now only strips such a fragment, since
  accepting one let a link sign a visitor in to another account.
- **Apps** - a sign-in the desktop or mobile app started ends differently
  ([`app_confirm.py`](../backend/routers/oidc/app_confirm.py),
  [`app_sign_in.py`](../backend/routers/oidc/app_sign_in.py)). The callback opens no session:
  it sends the browser to the web app's `/oauth/app` page, which asks whether to sign the app
  in. A yes sends the browser to the app with a one-time code, traded at `/app-token` with the
  app's own PKCE verifier.
- **Errors** redirect to `/login?oidc_error=...`, URL-encoded. An IdP error is shown as a
  fixed message per OAuth error code; its `error_description` is logged, not shown.

## Startup and migrations

Importing the backend starts nothing. `backend.config` only parses settings and sets up
logging: it creates no directories, opens no database, connects to nothing, and doesn't
load SQLAlchemy. So a worker process, a script or a REPL can import any module without
migrating the database. Configuration problems it finds (a bad `TZ`, `UMASK` or
`CORS_ALLOWED_ORIGINS`) are logged by `startup()`, not at import, so spawned workers don't
repeat them. `auth.SECRET_KEY` is resolved on first use for the same reason, since it may
create `DATA_PATH/secret_key`.

The `lifespan` async context manager in [`main.py`](../backend/main.py) runs once per
process on startup:

1. **`config.startup()`** - log configuration warnings, create the data directories, open
   and migrate the database, and connect to Valkey with a 2 s connect timeout (so an
   unreachable cache costs seconds, not the OS TCP timeout, before falling back to the disk
   cache). Then `auth.SECRET_KEY` is resolved, so a placeholder key still stops the server
   before it serves anything. Code outside the app that never calls `startup()` still
   works: the first `SessionLocal()` initialises the database on demand.
2. **Single-worker guard** - acquire a non-blocking `flock` on `DATA_PATH/.scan.lock`. Only
   the winning worker runs the startup library scan; others skip it. The scan runs on a
   background daemon thread so it doesn't block the app coming up. It is also the lock
   every library scan runs under (see [One scan at a time](#one-scan-at-a-time)), so a
   worker that starts while another one scans skips its startup scan. This lock, like the
   migration, session-purge and job locks, is a [`FileLock`](../backend/file_locks.py):
   it also locks a twin in the local temp directory (under `grimoire-<uid>/`, a folder only
   that user can open), because some data mounts (a Docker Desktop bind mount of a macOS or
   Windows folder) accept `flock` without enforcing it.
3. **User seeding** - `seed_users(...)` applies env-driven / first-run accounts.
4. **Wiki migrations** - `wiki_migration` and `wiki_category_migration` roll legacy session
   notes and flat note-categories into the current nested-page model.
5. **Session creator** - apply campaign session recurrence and start the session creator
   (skipped under pytest).
6. **Library watcher** - in the lock-holding worker only, start the supervisor that keeps a
   `library_watch` watcher running to match the settings (also skipped under pytest), so a
   multi-worker server watches the library once.
7. **Rescan and backup schedules** - every worker starts a
   [`schedule_owner`](../backend/schedule_owner.py) thread (skipped under pytest). The worker
   holding `DATA_PATH/.schedulers.lock`, taken for the life of the process, runs both
   schedulers. With several workers it re-reads their settings every 10 seconds and the
   others try for the lock, so a survivor takes over from a worker that died; a schedule
   saved through another worker changes nothing there and reaches the owner at its next
   look. A single worker, which uvicorn runs in its own process, applies every save at once
   and stops polling once both schedules are applied. A backup also holds
   `DATA_PATH/.backup.lock` while it runs, so a manual backup on one worker and a scheduled
   one on another cannot overlap.

### Crash-isolated PDF indexing

PDF text extraction can crash the interpreter natively - a malformed object that
segfaults MuPDF, or an out-of-memory kill on a low-RAM host - which no
`try/except` can catch. Left unguarded this is catastrophic: the killed worker is
respawned by the server, the respawn re-runs the startup scan, hits the same file,
and crashes again in an endless loop (see issue #204). Two layers prevent this:

1. **Process isolation** - `index_book_text` runs extraction via
   `extract_text_isolated`, which spawns [`pdf_worker.py`](../backend/pdf_worker.py)
   in a separate process (`spawn`, not `fork`, to avoid inheriting threads and the
   SQLite connection). The child writes its result to a temp file; if it dies
   without producing one - signal death, OOM-kill, or exceeding the extraction
   timeout - the parent raises `PdfExtractionCrashError`, marks the book
   `index_failed`, and moves on. The server never goes down.
2. **Crash-loop guard** - before extraction, `index_book_text` commits
   `index_failed=True` up front (cleared on success). So even in the worst case
   where a crash somehow escaped isolation and took the whole worker down, the book
   is already flagged and is skipped on the next scan instead of re-looping. This
   mirrors the `scan_failed` guard used for the thumbnail/page-count phase.

### Keeping the scan from stalling or crash-looping the server

A crash is not the only way a scan can take a worker down. PyMuPDF holds the GIL for
the whole of an open or a render, so a heavy document read on the scan's thread
freezes the process around it: every request waits. With `WORKERS` above 1, uvicorn's
supervisor pings each worker and kills one that does not answer within 5 seconds, and
the replacement starts the same scan over and stalls on the same file, every few
seconds. Three layers cover this:

1. **A helper process for PyMuPDF work** - first-page thumbnails and page counts for
   PDF, EPUB and DjVu go to one helper process
   ([`indexer/isolation.py`](../backend/indexer/isolation.py), running
   [`render/scan_worker.py`](../backend/render/scan_worker.py)), and the scan waits on a
   pipe, which releases the GIL. The helper is kept between files and killed on a
   timeout, a **Stop**, or a crash; the next file gets a fresh one. Text extraction and
   OCR were already isolated (above), and metadata reads go through the render pool.
2. **A quarantine for the thumbnails still made in-process** - images, 3D meshes and
   archive covers. While a library scan runs,
   [`indexer/quarantine.py`](../backend/indexer/quarantine.py) writes the file it is
   thumbnailing to `DATA_PATH/.scan-inflight.json` and clears it after. A note left
   behind means the last scan died there, and the file gets a strike in
   `DATA_PATH/scan-quarantine.json`. Two strikes in a row and scans skip its thumbnail
   until the file's size or modification time changes. Two rather than one, so a
   container killed from outside does not cost an innocent file its thumbnail; a
   normal shutdown clears the note first. This covers maps, tokens and models, which
   unlike books have no row to flag before a new file's thumbnail is made.
3. **A back-off for the startup scan itself**, whatever kills it -
   [`services/library_scan/startup_guard.py`](../backend/services/library_scan/startup_guard.py)
   marks the startup scan as running in `DATA_PATH/.startup-scan.json` and clears it when
   the scan ends or the server stops normally. After three startup scans in a row are
   found still marked running, the next start skips the scan and logs why, and startup
   tries again only 30 minutes after the last attempt. Scans started from the admin
   page or the schedule are never held back.

A file-manager delete renames what it deletes to a hidden name beside it and
removes it only once the deletion is committed
([`services/library_fs/set_aside.py`](../backend/services/library_fs/set_aside.py)).
Until then a note in `DATA_PATH/pending_deletes/` names it, and the note is marked
once the delete commits. Every library scan settles the notes at least ten minutes
old: a marked one is only ever finished (whatever is left is deleted), while an
unmarked one - a crash before the commit - is put back when rows still name its
path and deleted when they do not. The startup scan right after a crash usually
finds its notes too young, so they are settled by the first scan at least ten
minutes after the delete.

### Deferred, checkpointed OCR

Scanned (image-only) PDFs have no embedded text layer and must be OCR'd to be
searchable. OCR is slow - a large scanned book can take tens of minutes to hours - so it runs in a **separate phase behind its own queue** rather than inline
during the scan, where one slow book would stall the whole library (see issue
about OCR timeouts on large scanned books).

1. **Fast phase** - `index_book_text` extracts only the embedded text layer
   (`extract_text_isolated(..., text_only=True)`). Text-layer books and all other
   media index in seconds and are immediately searchable. A book that comes back
   with no text is marked `ocr_pending=1` (not `image-only`) and left unindexed.
   When OCR is unavailable (slim image / `OCR_ENABLED=false`) the pre-OCR
   behaviour is kept: the book is marked `image-only` and `indexed`.
2. **OCR phase** - after the fast phases, `run_ocr_queue` (in
   [`services/library_scan/runner.py`](../backend/services/library_scan/runner.py)) drains
   the `ocr_pending` books. Each book is OCR'd **one page at a time** by
   `indexer.ocr_book`, which spawns [`pdf_worker.py`](../backend/pdf_worker.py)'s
   `ocr_page_main` per page (isolated, per-page-timeout bounded), inserts the
   recognised page into `book_pages` (which the `book_search` index follows), and
   advances `ocr_pages_done` before moving on. Because progress is committed per page, a restart, crash, or cancel resumes
   the book at `ocr_pages_done` rather than re-OCRing it - a multi-hour book makes
   durable progress and never hits a whole-book wall. `OCR_CONCURRENCY` (default 1)
   drains several books in parallel via a thread pool, each on its own session.
   A book being read is claimed
   ([`services/library_scan/claims.py`](../backend/services/library_scan/claims.py)),
   so a replace upload can't swap its file meanwhile. In Valkey a claim lasts two
   minutes and is renewed every 30 seconds, so one left by a process that died
   lapses by itself. The drain leaves claimed books until last and waits just over
   two minutes for them, which is how a restart picks up the books it was reading.
   The queue lives in the DB (source of truth, survives restarts); live progress
   (`total_ocr`/`ocr_done`/`ocr_current`, phase `ocr`) mirrors into the scan-status
   dict/Valkey for the admin UI.
3. **Per-book re-OCR** - `POST /api/books/{id}/reindex` (gm/admin) clears a single
   book's search rows, resets its OCR checkpoint, and re-queues it, optionally with
   an `ocr_dpi` override persisted on `books.ocr_dpi` (NULL = global `OCR_DPI`).
   `ocr_book` threads that DPI through `ocr_page_isolated` → `pdf_worker.ocr_page`
   to the pixmap render, so a specific faint scan can be re-read at higher
   resolution without re-OCRing the whole library.
4. **Books OCR can't read** - a scan whose sampled pages all fail (a PDF MuPDF
   can't rasterise) stays queued, but `books.ocr_failed_runs` counts the runs in
   a row it happened. After `MAX_UNREADABLE_RUNS` (3) it leaves the queue as
   `index_error = 'ocr-failed'` and `indexed`, keeping its own text layer, so
   neither the OCR phase nor the fast phase picks it up again on every scan. A
   manual re-OCR resets the count, and so does `ocr.requeue_failed_books` at
   startup when the languages the book would be read with differ from the ones
   that failed (`books.ocr_failed_languages`). A missing language is not counted:
   that book waits in the queue until the data is installed.

**Stuck-status recovery (issue #524).** Only the thread running a scan clears
its own `running` flag, in a `finally`, so a process killed mid-scan left the
status running - in Valkey, for a day - and every later scan refused to start.
Each scan entry point (`run_rescan_sync`, `rescan_single_book`,
`trigger_ocr_queue`) now starts a daemon heartbeat thread that stamps a separate
`grimoire:scan_heartbeat` key every 30 seconds, independent of progress (a
multi-hour OCR book reports progress far less often). The heartbeat dies with the
process, so `is_stale()` - running, with no heartbeat for five minutes - means
nothing is behind the status. `/cancel-scan` then clears it (`cleared_stale`)
instead of setting a stop flag nobody will read, and every "is a scan running?"
guard goes through `scan_in_progress()`, which ignores a stale status. The
heartbeat has its own key because the status blob is written read-modify-write:
a second writer racing the scan could restore `running: true` over its final
`running: false`.

The status, stop flag, heartbeat and staleness check live in
[`services/jobs.py`](../backend/services/jobs.py) as a `Job`, which the duplicate
scan uses too under keys of its own (`grimoire:duplicate_scan_*`). Without Valkey
each job's stop flag is a file (`DATA_PATH/.<name>.stop`), and a duplicate scan
holds `DATA_PATH/.duplicate_scan.lock` the way a library scan holds
`.scan.lock`, so a Stop that lands on another worker still reaches the run.

### One scan at a time

`run_rescan_sync` is the one way a library scan starts - at startup, on the
schedule, from the library watcher and from `POST /api/rescan` - and it takes
`.scan.lock` (`Job.run_lock()`) before it touches the status or the stop flag.
A call that can't get it returns at once, leaving the running scan alone. The
status check it used to rely on was check-then-act: two calls could both see
nothing running before either said otherwise. The lock covers threads of one
process (an `flock` belongs to the open file, and `run_lock` adds an in-process
guard for a lock file that can't be opened), workers with or without Valkey, and
a crash: the lock is released when the scan's `finally` runs or its process dies.
The startup scan's worker already holds it from the single-worker guard and says
so (`claimed=True`). The rescan endpoint and the watcher still look first
(`scan_busy()`: a live status, or the lock held anywhere), so they can answer
`already_running` or keep their changes queued, but that look is only a fast
path. The OCR drain and the re-index queue share the scan's status without
taking the lock; the scan still defers to their live status once it holds it.

### Schema migrations

Schema changes are managed by **Alembic** (revisions in
[`backend/migrations/`](../backend/migrations/), config in
[`alembic.ini`](../alembic.ini)). `init_db` in
[`backend/models/db.py`](../backend/models/db.py) applies them at startup (called from
`config.init_database()`):

- **Fresh / already-on-Alembic database** → `alembic upgrade head` runs every revision
  from the baseline (or just the new ones), landing at the head revision recorded in
  `alembic_version`.
- **Existing pre-Alembic database** (real tables, but no `alembic_version`) → the legacy
  imperative `ALTER TABLE`/`CREATE INDEX` replay runs one final time to bring the schema
  exactly to the baseline, then the DB is `stamp`ed at head - the baseline migration is
  **not** re-run (which would try to recreate existing tables). This keeps upgrades from
  any prior version transparent, with no manual action.
- **Concurrency** - `init_db` runs once per worker process; a blocking file lock
  (`<db>.migrate.lock`) serializes the migration so, with multiple uvicorn workers, the
  first migrates and the rest wait and then find the DB already at head. On PostgreSQL a
  `pg_advisory_lock` does the same job, across hosts too.
- **PostgreSQL** - a fresh database is created from the models plus
  [`backend/models/postgres.py`](../backend/models/postgres.py) (search configuration and
  tables, the username index, lookup seeds) and stamped at head, since the early revisions
  are SQLite-only; later revisions run on both. Code that differs by dialect asks
  `backend/models/dialect.is_postgres`. See [Data model](data-model.md#postgresql-differences).
- After migrations, idempotent data fixups run on every startup (tag normalization,
  resource-visibility backfill from the legacy `shared`/`gm_only` flags). The page-search
  tables (`book_pages` and the FTS5 `book_search` index over it) are not ORM tables; migration
  0059 creates them with raw SQL, and `env.py` keeps autogenerate from reporting them.

SQLite's limited `ALTER TABLE` support means table rebuilds go through Alembic's **batch
mode** (`render_as_batch=True`, set in [`env.py`](../backend/migrations/env.py)).

**Authoring a migration:** change the models, then autogenerate a revision and review it:

```bash
alembic revision --autogenerate -m "describe the change"   # writes backend/migrations/versions/
alembic upgrade head                                        # apply locally
alembic downgrade -1                                        # verify it reverses
```

`env.py` targets `Base.metadata`, so autogenerate diffs the models against the DB. The
`sqlalchemy.url` isn't in `alembic.ini` - it resolves from the app config (or an
`-x url=sqlite:///...` override). Keep the schema-of-record in
[`docs/data-model.md`](data-model.md) in sync when you add a revision.

`alembic check` must report nothing against a freshly migrated database: the migrations and
the models describe the same schema. The FTS5 tables are created with raw SQL rather than
declared as models, so `env.py` leaves them out of the comparison. A new revision must also
run on PostgreSQL: use `op.*` calls or portable SQL (`TRUE`/`FALSE`, not `1`/`0`, for
booleans), and check `context.dialect.name` for anything SQLite-specific. `test_postgres.py`
runs the same check against a fresh PostgreSQL schema. The backend tests run the
same check (`TestSchemaAlignment` in `backend/tests/test_db_migrations.py`), so a model change
without its migration, or the reverse, fails CI. Rebuilding a table that other tables reference
is risky in batch mode: migrations run with `PRAGMA foreign_keys=ON`, which can't be turned off
inside the migration's transaction, so dropping the old copy would fire the children's
`ON DELETE` actions - see how 0055 sets `ruleset_entries` aside while it rebuilds `rulesets`.

A revision must do on every upgrade what it did the day it was written, so it never imports
app code (`backend.*`) - a later refactor of that code would silently change the old
revision. Logic a revision needs (seed data, a sort key, the token vault's key derivation) is
copied into [`backend/migrations/_frozen/`](../backend/migrations/_frozen/) and never edited
once a revision uses it. `backend/tests/test_migrations_frozen.py` fails on any other import,
and checks the frozen token vault still agrees with the live one.

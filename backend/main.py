"""Grimoire — Self-hosted TTRPG Library Manager."""
import os
import threading
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.cors import CORSMiddleware
from sqlalchemy import text

from slowapi import _rate_limit_exceeded_handler

from . import (
    config,
    events,
    idle,
    library_watch,
    schedule_owner,
    server_tick,
    session_creator,
    session_purger,
    spa_fallback,
)
from ._health_schemas import HealthResponse
from .auth import get_current_user, require_not_guest
from .compression import add_compression
from .log_context import LogUserMiddleware
from .query_limits import QueryLengthMiddleware
from .unicode_guard import JsonTextMiddleware
from .validation_errors import request_validation_handler
from .security import (
    RateLimitExceeded,
    SecurityHeadersMiddleware,
    cors_middleware_options,
    limiter,
)
from .config import (
    API_DOCS,
    CORS_ALLOWED_ORIGINS,
    DATA_PATH,
    API_KEYS_ENABLED,
    COMPRESS_RESPONSES,
    LIBRARY_PATH,
    MCP_ENABLED,
    MCP_OAUTH_ENABLED,
    OPDS_ENABLED,
    SessionLocal,
    VERSION,
    logger,
    purge_valkey_page_cache,
    startup,
    valkey_client,
)
from .routers import (
    addons as addons_router,
    codex as codex_router,
    connectors as connectors_router,
    api_keys as api_keys_router,
    armies as armies_router,
    audio as audio_router,
    audio_sets as audio_sets_router,
    auth as auth_router,
    backups as backups_router,
    bookmarks as bookmarks_router,
    books as books_router,
    campaigns as campaigns_router,
    characters as characters_router,
    compendium as compendium_router,
    content as content_router,
    rulesets as rulesets_router,
    downloads as downloads_router,
    events as events_router,
    favorites as favorites_router,
    files as files_router,
    leagues as leagues_router,
    library as library_router,
    logs as logs_router,
    lookups as lookups_router,
    duplicates as duplicates_router,
    maintenance as maintenance_router,
    maps as maps_router,
    mcp as mcp_router,
    models as models_router,
    naming as naming_router,
    oidc as oidc_router,
    opds as opds_router,
    pins as pins_router,
    saved_filters as saved_filters_router,
    search as search_router,
    settings as settings_router,
    share as share_router,
    share_links as share_links_router,
    systems as systems_router,
    tags as tags_router,
    themes as themes_router,
    token_frames as token_frames_router,
    tokens as tokens_router,
    users as users_router,
)
from .file_locks import FileLock
from .indexer import isolation as scan_isolation, quarantine
from .services.library_scan import startup_guard
from .services.library_scan.runner import SCAN_JOB, run_rescan_sync
from .render import pool as render_pool
from .seed_users import seed_users, warn_published_hashes

_DESCRIPTION = """
**Grimoire** is a self-hosted TTRPG library manager. All endpoints except
`/api/auth/status`, `/api/auth/setup`, and `/api/auth/login` require a valid
JWT passed as `Authorization: Bearer <token>`, or an `X-API-Key`. Browser
`GET`s for embedded images and downloads authenticate with the HttpOnly
`grimoire_session` cookie set at sign-in.

Roles:
- **admin** - full access including user management
- **gm** - can edit metadata, rescan, and manage maps/books
- **player** - read-only access

Scripts and integrations authenticate with an **API key** instead, sent as
`X-API-Key: <key>`. Any user except a guest can create keys under Settings (an
admin can turn this off for non-admins). A key acts as its owner, narrowed to a
No access / Read / Read and Write level per area - an endpoint's tag - plus an
optional "all permissions" level covering every area, including ones added
later. Read covers `GET` plus `POST` routes marked `x-api-key-access: read`.
Routes marked `x-api-key-access: none`, and the auth, api-keys, oauth, share
and api-docs tags, never accept a key - except `GET /api/auth/me`, marked
`x-api-key-access: any`, which tells any key whose it is.
"""

_TAGS = [
    {
        "name": "auth",
        "description": "Authentication - first-run setup, login, and token validation.",
    },
    {"name": "users", "description": "User management. **Admin only.**"},
    {
        "name": "library",
        "description": "Rescanning, cleanup of missing items, and version information.",
    },
    {"name": "stats", "description": "Library-wide counts, e.g. for dashboard widgets."},
    {
        "name": "systems",
        "description": "Game system catalog - browse and edit game system metadata.",
    },
    {
        "name": "books",
        "description": "Book catalog - browse, read, download, and edit book metadata.",
    },
    {"name": "maps", "description": "Map gallery - browse, tag, and download battle maps."},
    {
        "name": "models",
        "description": (
            "3D model library - browse, tag, and download printable miniatures "
            "and terrain."
        ),
    },
    {"name": "audio", "description": "Audio library - browse, tag, stream, and download tracks."},
    {"name": "search", "description": "Full-text search across all indexed book pages."},
    {
        "name": "campaigns",
        "description": "Campaign management - sessions, members, resources, and scheduling.",
    },
    {"name": "settings", "description": "Application settings. **Admin only.**"},
    {"name": "duplicates", "description": "Finding and resolving duplicate files."},
    {"name": "maintenance", "description": "Admin housekeeping tasks."},
    {
        "name": "backups",
        "description": (
            "Database and user-asset snapshots. **Admin only.** A backup is a "
            "timestamped `.zip` holding a consistent copy of the SQLite database "
            "plus campaign uploads, system covers, and audio covers. It does "
            "**not** include your library files \u2014 back those up separately."
        ),
    },
    {
        "name": "files",
        "description": (
            "Structural file management - move, rename, and create library "
            "folders while preserving item metadata. **Admin only.**"
        ),
    },
    {"name": "logs", "description": "Application log retrieval. **Admin only.**"},
    {"name": "events", "description": "The stream of live updates open pages listen to."},
    {
        "name": "api-keys",
        "description": (
            "Personal API keys for scripts and integrations. Never reachable with "
            "an API key."
        ),
    },
]


def startup_scan() -> None:
    """The library work the worker holding ``.scan.lock`` does as it starts.

    Runs on a background thread. ``STARTUP_SCAN=false`` skips the scan itself
    (issue #651); the rest still runs, since it is quick and nothing else does it.
    """
    from .services.library_scan.runner import DEFAULT_STATUS, clear_stop, set_status

    # Clear any stale scan state left in Valkey from a previous crashed/frozen run.
    clear_stop()
    set_status({**DEFAULT_STATUS})

    # If OCR is available, re-queue any books previously skipped as
    # image-only so the next scan runs them through OCR.
    from . import ocr

    db = SessionLocal()
    try:
        ocr.requeue_image_only_books(db)
    except Exception as e:
        logger.error(f"Couldn't queue scanned books for text recognition: {e}")
        db.rollback()
    try:
        ocr.requeue_failed_books(db)
    except Exception as e:
        logger.error(f"Couldn't queue books OCR gave up on to read again: {e}")
        db.rollback()
    finally:
        db.close()

    if not config.STARTUP_SCAN:
        logger.info("Skipping the startup library scan (STARTUP_SCAN=false).")
    # Skipped too after several startup scans in a row died with the server
    # (issue #762); begin() says why.
    elif startup_guard.begin():
        logger.info("Scanning your library…")
        logger.debug(f"Library path: {LIBRARY_PATH}")
        try:
            # This worker holds the scan's run lock already: it took it to be
            # the one that runs the startup scan.
            run_rescan_sync(claimed=True)
        finally:
            startup_guard.finish()

    # Character content packs are server-wide and read from disk, so
    # they are refreshed alongside the library rather than on demand.
    from .services.characters import packs as character_packs

    db = SessionLocal()
    try:
        character_packs.sync_packs(db)
    except Exception as e:
        logger.error(f"Couldn't load character content packs: {e}")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Importing the app does no I/O (issue #585): this is where it starts. Data
    # directories, migrations and the Valkey connection come first, since
    # everything below uses them.
    startup()
    # An idle server should sleep: uvicorn otherwise wakes ten times a second.
    server_tick.slow_down()
    # Open pages hold a live update connection each, which must not hold up a stop.
    events.close_streams_on_shutdown()
    events.watch_logs()
    # Resolved now rather than on the first login, so a published placeholder
    # SECRET_KEY still stops the server before it serves anything.
    from . import auth

    auth.SECRET_KEY  # noqa: B018
    from . import passwords

    passwords.warn_if_relaxed()

    # Clear duplicate-scan state left over from a previous run. A scan only ever
    # clears its own "running" flag from the finally block of the thread running
    # it, so a process that was killed mid-scan leaves the status stuck at
    # running forever: Stop just sets a flag for a thread that no longer exists,
    # and every later scan is refused as "already running" (issue #304).
    #
    # Before the file lock, not inside do_scan(): the lock-losing worker returns
    # early, and it is just as able to serve /duplicates/scan-status as the one
    # that holds it. Without Valkey the status is per-process, so each worker has
    # its own copy to reset; with Valkey they share one key and this is idempotent.
    # Only a *stale* one is cleared, never a live scan. With Valkey the status is
    # shared across workers, so an unconditional reset here would let a worker
    # starting late wipe a scan another worker is still running.
    from .services.duplicates import job as _dup_job

    if _dup_job.is_stale():
        logger.warning("Clearing a duplicate scan left running by a previous process.")
        _dup_job.force_clear()

    # Only one worker should run the startup scan; others skip via file lock.
    # Also taken in the local temp directory, so it holds on a data mount that
    # ignores locks (see backend/file_locks.py). It is the lock every library
    # scan runs under, so a worker starting while another one scans skips its
    # startup scan too, rather than reset the running scan's status.
    scan_lock = FileLock(SCAN_JOB.lock_path())
    if not scan_lock.acquire(blocking=False):
        logger.info("Startup scan already running in another worker, skipping.")
        if not config.under_test_run():
            idle.start(config.IDLE_RELEASE)
            # Every worker follows the schedules, so one can take them over
            # if the worker running them dies.
            schedule_owner.start(DATA_PATH, SessionLocal)
        yield
        idle.stop()
        render_pool.shutdown()
        schedule_owner.stop()
        return

    # Drop cached renders from a previous run. Page keys carry no content hash,
    # so a file replaced while the server was down would otherwise be served
    # stale indefinitely — the responses are marked immutable. Only this worker
    # holds the lock, so the purge runs once per startup rather than per worker.
    purge_valkey_page_cache()

    # The on-disk render cache has no TTL and grows with every page ever viewed;
    # superseded renders (from replaced files) are unreachable but still occupy
    # space, so trim it back under its cap here rather than on any request path.
    from .services.content_cache import sweep_page_cache

    sweep_page_cache()

    def do_scan():
        try:
            startup_scan()
        finally:
            scan_lock.release()

    threading.Thread(target=do_scan, daemon=True).start()

    db = SessionLocal()
    try:
        seed_users(db, DATA_PATH)
        warn_published_hashes(db)
    finally:
        db.close()

    from . import wiki_category_migration, wiki_migration

    db = SessionLocal()
    try:
        # Roll legacy session notes into pages first, then convert the flat
        # note-categories (including any "Session Notes" one just created) into
        # nested parent pages.
        wiki_migration.migrate(db)
        wiki_category_migration.migrate(db)
    except Exception as e:
        logger.error(f"Wiki migration error: {e}")
    finally:
        db.close()

    if not config.under_test_run():
        # Scheduled rescans and backups run in one worker only, whichever
        # takes their lock first; see schedule_owner.
        schedule_owner.start(DATA_PATH, SessionLocal)
        # Rescan by itself when the library changes (issue #670). Here, in the
        # worker that holds the scan lock, so a multi-worker server watches once.
        library_watch.start(LIBRARY_PATH)
        session_creator.start()
        # Trims dead auth_sessions rows so the table stays bounded (issue #157).
        # Self-limits to one worker via its own lock.
        session_purger.start(DATA_PATH)
        # Hands back memory a scan or a busy evening left behind, once nobody
        # has asked for anything for IDLE_RELEASE seconds.
        idle.start(config.IDLE_RELEASE)

    yield

    # Stopping on purpose: a scan still running did not crash the server, so
    # neither the file it was on nor the startup scan counts it as a death.
    quarantine.abandon()
    startup_guard.finish()
    scan_isolation.shutdown(kill_busy=True)
    session_purger.stop()
    library_watch.stop()
    idle.stop()
    render_pool.shutdown()
    schedule_owner.stop()


app = FastAPI(
    title="Grimoire",
    version=VERSION,
    description=_DESCRIPTION,
    openapi_tags=_TAGS,
    # Served by FastAPI itself only when API_DOCS=public; signed-in mode adds
    # the same three routes behind a session below, and "off" leaves them out.
    docs_url="/api/docs" if API_DOCS == "public" else None,
    redoc_url="/api/redoc" if API_DOCS == "public" else None,
    openapi_url="/api/openapi.json" if API_DOCS == "public" else None,
    lifespan=lifespan,
)

if API_DOCS == "signed-in":
    from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html

    _docs = APIRouter(
        tags=["api-docs"], dependencies=[Depends(require_not_guest)], include_in_schema=False
    )

    @_docs.get("/api/openapi.json")
    def _openapi_schema() -> JSONResponse:
        return JSONResponse(app.openapi())

    @_docs.get("/api/docs")
    def _swagger_ui():
        return get_swagger_ui_html(openapi_url="/api/openapi.json", title=f"{app.title} - API")

    @_docs.get("/api/redoc")
    def _redoc():
        return get_redoc_html(openapi_url="/api/openapi.json", title=f"{app.title} - API")

    app.include_router(_docs)

# Rate limiting on auth endpoints (see backend/security.py) and security
# headers on every response.
app.state.limiter = limiter
# slowapi types its handler for RateLimitExceeded, narrower than Starlette's
# Exception; Starlette only ever passes it that exception type.
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)  # type: ignore[arg-type]
app.add_exception_handler(RequestValidationError, request_validation_handler)
# Added first, so it is innermost and sees each response as its route wrote it.
add_compression(app, COMPRESS_RESPONSES)
# A JSON body with a lone surrogate ("\ud800") is a 422 before any handler
# reads it, rather than a UnicodeEncodeError wherever the text is used. Added
# before the security headers so its answer carries them too.
app.add_middleware(JsonTextMiddleware)
# A query parameter longer than any route takes is a 422 before a route reads
# it, rather than a database error wherever it is searched for.
app.add_middleware(QueryLengthMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
# Attributes each request's log lines to the user it authenticates as, for the
# log viewer's user filter (issue #576).
app.add_middleware(LogUserMiddleware)
# Notes which tab sent a request, for the live updates it causes.
app.add_middleware(events.OriginMiddleware)
# Notes when the server was last used, for the idle memory release.
app.add_middleware(idle.IdleTrackingMiddleware)
# Optional CORS allowlist for browser-based integrations (issue #502). Added
# last so it wraps everything above: preflights are answered before auth runs,
# and error responses (401/403/429) carry the headers too.
if CORS_ALLOWED_ORIGINS:
    app.add_middleware(CORSMiddleware, **cors_middleware_options(CORS_ALLOWED_ORIGINS))
    logger.info("CORS enabled for: %s", ", ".join(CORS_ALLOWED_ORIGINS))

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend", "dist")
_assets_dir = os.path.join(FRONTEND_DIR, "assets")
if os.path.isdir(_assets_dir):
    app.mount("/assets", StaticFiles(directory=_assets_dir), name="assets")

# --- Public (unauthenticated) routes -----------------------------------------
# The handler returns a JSONResponse directly (it varies the status code), so the
# schema is declared via `responses=` rather than `response_model=` — this
# documents the body without putting FastAPI's serializer in the response path.
@app.get(
    "/api/health",
    tags=["maintenance"],
    summary="Liveness/readiness probe",
    responses={
        200: {"model": HealthResponse, "description": "All dependencies reachable"},
        503: {"model": HealthResponse, "description": "A dependency is unreachable"},
    },
)
def health():
    """Unauthenticated readiness probe used by the container HEALTHCHECK.

    Verifies the app can reach its dependencies: the database (always) and the
    Valkey/Redis page cache (only when configured). Returns HTTP 200 with a
    per-check status when everything is reachable, and HTTP 503 otherwise so
    orchestrators mark a wedged container unhealthy rather than "up".
    """
    checks = {}
    healthy = True

    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
        healthy = False
    finally:
        db.close()

    if (client := valkey_client()) is not None:
        try:
            client.ping()
            checks["valkey"] = "ok"
        except Exception:
            checks["valkey"] = "error"
            healthy = False

    body = {"status": "ok" if healthy else "unhealthy", "checks": checks}
    return JSONResponse(body, status_code=200 if healthy else 503)


app.include_router(auth_router.public_router)
app.include_router(oidc_router.public_router)
# Calendar feeds carry their credential in the path; see campaigns/calendar.py.
app.include_router(campaigns_router.public_router)
# Share links carry their credential in the path too (issue #541).
app.include_router(share_router.public_router)
if OPDS_ENABLED:
    app.include_router(opds_router.router)
# The MCP server sits outside /api: it authenticates with API keys alone,
# checked per tool call (see routers/mcp/core.py).
if MCP_ENABLED:
    if not API_KEYS_ENABLED:
        logger.warning("MCP_ENABLED is on but API_KEYS_ENABLED is off - /mcp will refuse every key.")
    app.include_router(mcp_router.router)
    # OAuth sign-in for /mcp (issue #906). The SDK's routes - /authorize,
    # /token, /register, /revoke and the /.well-known documents - live at the
    # site root, where OAuth clients look for them, so they sit outside /api,
    # its dependencies and the OpenAPI schema. They must be registered here,
    # ahead of the SPA catch-alls below, which would otherwise answer them.
    if MCP_OAUTH_ENABLED:
        if not API_KEYS_ENABLED:
            logger.warning("MCP_OAUTH_ENABLED is on but API_KEYS_ENABLED is off - OAuth sign-in is off.")
        else:
            from .mcp_oauth.routes import mount as mount_mcp_oauth

            mount_mcp_oauth(app)
elif MCP_OAUTH_ENABLED:
    logger.warning("MCP_OAUTH_ENABLED is on but MCP_ENABLED is off - OAuth sign-in is off.")

# --- Authenticated /api/* routes ---------------------------------------------
api = APIRouter(prefix="/api", dependencies=[Depends(get_current_user)])
api.include_router(auth_router.router)
api.include_router(oidc_router.router)
api.include_router(users_router.router)
api.include_router(systems_router.router)
api.include_router(books_router.router)
api.include_router(lookups_router.router)
api.include_router(maps_router.router)
api.include_router(tokens_router.router)
api.include_router(token_frames_router.router)
api.include_router(audio_router.router)
api.include_router(models_router.router)
api.include_router(library_router.router)
api.include_router(library_router.stats_router)
api.include_router(search_router.router)
api.include_router(campaigns_router.router)
api.include_router(favorites_router.router)
api.include_router(tags_router.router)
api.include_router(audio_sets_router.router)
api.include_router(saved_filters_router.router)
api.include_router(pins_router.router)
api.include_router(bookmarks_router.router)
api.include_router(downloads_router.router)
api.include_router(settings_router.router)
api.include_router(api_keys_router.router)
api.include_router(api_keys_router.oauth_router)
api.include_router(share_links_router.router)
api.include_router(addons_router.router)
api.include_router(codex_router.router)
api.include_router(connectors_router.router)
api.include_router(themes_router.router)
api.include_router(characters_router.router)
api.include_router(content_router.router)
api.include_router(compendium_router.router)
api.include_router(rulesets_router.router)
api.include_router(armies_router.router)
api.include_router(leagues_router.router)
api.include_router(duplicates_router.router)
api.include_router(maintenance_router.router)
api.include_router(backups_router.router)
api.include_router(files_router.router)
api.include_router(naming_router.router)
api.include_router(logs_router.router)
api.include_router(events_router.router)
app.include_router(api)


@app.get(spa_fallback.CATCH_ALL_PATH)
def serve_frontend(full_path: str, request: Request):
    if "\x00" in full_path:
        # No file has a NUL in its name, and os.path refuses one with a ValueError.
        return spa_fallback.not_found()
    frontend_real = os.path.realpath(FRONTEND_DIR)
    candidate = os.path.realpath(os.path.join(FRONTEND_DIR, full_path))
    if full_path and candidate.startswith(frontend_real + os.sep) and os.path.isfile(candidate):
        return FileResponse(candidate)
    if spa_fallback.is_reserved(full_path):
        # /api/*, /mcp, /.well-known/* ... are never SPA routes; their callers
        # parse the answer as JSON (see backend/spa_fallback.py).
        return spa_fallback.not_routed(request, full_path)
    index_path = os.path.join(FRONTEND_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(
            index_path,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse({"error": "Frontend not found"}, status_code=500)


# HEAD gets what GET would, and every other method a JSON 404 or 405 (see
# backend/spa_fallback.py). Kept apart from the GET route so the OpenAPI schema
# still lists the catch-all once; OPTIONS is left to the CORS middleware.
@app.api_route(
    spa_fallback.CATCH_ALL_PATH,
    methods=["HEAD", "POST", "PUT", "PATCH", "DELETE"],
    include_in_schema=False,
)
def serve_frontend_other_methods(full_path: str, request: Request):
    # A HEAD at a path some route answers only for other methods keeps that
    # route's 405, as it had before this catch-all took HEAD.
    if request.method == "HEAD" and not spa_fallback.routed_methods(request):
        return serve_frontend(full_path, request)
    return spa_fallback.not_routed(request, full_path)

"""Shared fixtures for Grimoire backend tests.

All backend modules are imported AFTER the temp DATA_PATH is set: backend/config
reads its settings at import, so this is what puts the database (created by
startup(), or by the first session opened) in a throwaway directory.
"""
import os
import tempfile
import uuid
import pytest

# ── Must happen before any backend import ────────────────────────────────────
_DATA_DIR = tempfile.mkdtemp(prefix="grimoire_test_")
_LIB_DIR = os.path.join(_DATA_DIR, "library")
os.makedirs(_LIB_DIR, exist_ok=True)
os.environ["DATA_PATH"] = _DATA_DIR
os.environ["LIBRARY_PATH"] = _LIB_DIR
# TEST_DATABASE_URL (a PostgreSQL URL) runs the suite on PostgreSQL instead of
# SQLite: each xdist worker gets its own database, dropped and created afresh.
if os.environ.get("TEST_DATABASE_URL", "").strip():
    from backend.tests._postgres import fresh_database

    os.environ["DATABASE_URL"] = fresh_database(
        os.environ["TEST_DATABASE_URL"].strip(), os.environ.get("PYTEST_XDIST_WORKER", "main")
    )
# TestClient's Host header, so the MCP host allow-list admits test requests.
os.environ.setdefault("MCP_ALLOWED_HOSTS", "testserver")
# The TestClient connects as "testclient"; treat it as a reverse proxy so tests
# can give each simulated client its own X-Forwarded-For address.
os.environ.setdefault(
    "TRUSTED_PROXIES",
    "127.0.0.0/8,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,fc00::/7,testclient",
)
# ─────────────────────────────────────────────────────────────────────────────

from fastapi.testclient import TestClient  # noqa: E402
from backend.main import app  # noqa: E402
from backend.config import SessionLocal  # noqa: E402
from backend.tests._postgres import ON_POSTGRES  # noqa: E402
# The get_db every router captured when backend.main was imported just above,
# kept for ``request_sessions``: a test that reloads config replaces the one
# backend.config holds, but not the routers' copy.
from backend.config import get_db as _ROUTER_GET_DB  # noqa: E402
from backend.models import (  # noqa: E402
    GameSystem,
    Book,
    GenericMap,
    Model3D,
    Token,
    Audio,
    Campaign,
)
from backend import indexer, password_hash, pdf_worker  # noqa: E402
from backend.indexer._subprocess import PdfExtractionCrashError  # noqa: E402
from backend.services import tag_service  # noqa: E402
from backend.tests import _read_only_requests, _slices, community_addons  # noqa: E402

_read_only_requests.install(app)


# bcrypt's cheapest cost. At the real one every account a test creates and every
# sign-in costs a quarter of a second of CPU, which added up to a third of the
# suite; what the hashes protect here is "adminpass123". The tests of the cost
# itself (test_password_hash.py) put the real one back.
REAL_BCRYPT_ROUNDS = password_hash.DEFAULT_ROUNDS
password_hash.DEFAULT_ROUNDS = 4


def _extract_text_in_process(filepath, should_stop=None, text_only=False):
    """``extract_text_isolated`` without the child process.

    The app reads a book's text in a spawned process so that a crash in MuPDF
    can't take the server with it. The suite's books are placeholders - a path
    nothing was written to, or a few junk bytes - and every full scan (the
    rescan endpoint, each ``TestClient`` start-up) tries to index all of those
    left in the shared database, paying for a new Python process apiece only
    for it to fail on opening the file. That was the slowest thing the suite did.

    This does what the child does, ``pdf_worker.run``, and turns its failure
    into what the child's death raises, so the books end up marked just as they
    were. The isolation itself - crashes, timeouts, the stop request - is
    tested against the real function, imported from ``backend.indexer._subprocess``.
    """
    if should_stop and should_stop():
        raise TimeoutError(f"Text extraction aborted by stop request for {filepath}")
    try:
        return pdf_worker.run(filepath, text_only=text_only)
    except Exception:
        raise PdfExtractionCrashError("extraction worker exited with code 1") from None


indexer.extract_text_isolated = _extract_text_in_process


def _sync_tags(resource_type: str, resource_id: str, tags) -> None:
    """Mirror a factory's ``tags`` into the shared-tag tables, matching the app's
    write path so join-table reads see them (tags now come from that table)."""
    if not tags:
        return
    db = SessionLocal()
    try:
        tag_service.set_resource_tags(db, resource_type, resource_id, tags)
        db.commit()
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Parallel runs keep the serial order (pytest-xdist, issue #582)
# ---------------------------------------------------------------------------


def pytest_addoption(parser):
    parser.addoption(
        "--shard",
        default="",
        metavar="I/N",
        help="run only the I-th of N contiguous parts of the suite (see _slices.py)",
    )
    parser.addoption(
        "--write-timings",
        action="store_true",
        help="rewrite backend/tests/timings.json from this (full) run",
    )


def _shard(config) -> tuple[int, int]:
    try:
        return _slices.parse_shard(config.getoption("shard"))
    except ValueError as e:
        raise pytest.UsageError(str(e)) from None


_TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
_shard_of: dict[str, int] = {}


def pytest_ignore_collect(collection_path, config):
    """With ``--shard I/N``, leave the other shards' test files uncollected.

    Skipped here rather than deselected later, so a shard doesn't spend its
    start-up importing thousands of tests it won't run. A file named on the
    command line is always collected: pytest doesn't ask about those.
    """
    shard, shards = _shard(config)
    if shards < 2 or str(collection_path.parent) != _TESTS_DIR:
        return None
    if not _shard_of:
        _shard_of.update(_slices.shard_files(_TESTS_DIR, shards, _slices.load_timings()))
    # None for anything that isn't a test file: not ours to rule on.
    return _shard_of.get(collection_path.name, shard - 1) != shard - 1 or None


# tryfirst: xdist's own hook turns xdist_group marks into scheduling groups,
# so they have to be on the items before it runs.
@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Cut the suite into one contiguous run of files per xdist worker.

    With ``--dist loadgroup`` each worker gets one slice of the files, in their
    usual order, and runs it exactly as a serial run would (see ``_slices.py``
    for why, and for how the slices are sized). Under ``--shard`` the files
    are this shard's only. Without xdist this does nothing.
    """
    for item in items:
        if ON_POSTGRES and item.get_closest_marker("sqlite_only"):
            item.add_marker(pytest.mark.skip(reason="SQLite-specific (TEST_DATABASE_URL is set)"))
        if not ON_POSTGRES and item.get_closest_marker("postgres_only"):
            item.add_marker(pytest.mark.skip(reason="needs TEST_DATABASE_URL (PostgreSQL)"))
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT") or 0)
    if workers < 2 or not items:
        return
    counts: dict[str, int] = {}
    for item in items:
        name = _slices.file_of(item.nodeid)
        counts[name] = counts.get(name, 0) + 1
    timings = _slices.load_timings()
    chunk_of = _slices.assign(
        [(name, timings.of_file(name, tests)) for name, tests in counts.items()], workers
    )
    for item in items:
        chunk = chunk_of[_slices.file_of(item.nodeid)]
        item.add_marker(pytest.mark.xdist_group(f"chunk-{chunk}"))


# ---------------------------------------------------------------------------
# Reports must survive the trip from a pytest-xdist worker
# ---------------------------------------------------------------------------


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Escape what UTF-8 can't encode in a test's captured output.

    Several tests deliberately log filenames that aren't valid UTF-8 (issue
    #547), so the captured log holds lone surrogates. That's harmless in one
    process, but xdist sends each report to the controller as UTF-8, and a
    surrogate there crashes the worker and silently drops every test it had
    left to run.
    """
    outcome = yield
    report = outcome.get_result()
    report.sections = [
        (title, text.encode("utf-8", "backslashreplace").decode("utf-8"))
        for title, text in report.sections
    ]


# ---------------------------------------------------------------------------
# Community add-on contract tests must run in CI, not skip (issue #581)
# ---------------------------------------------------------------------------

_community_skips: list[str] = []


_timings = _slices.Recorder()


def pytest_runtest_logreport(report):
    """Note every contract test that skipped for want of the community checkout."""
    _timings.add(report.nodeid, report.duration)
    if (
        community_addons.REQUIRED
        and report.skipped
        and community_addons.MISSING in str(report.longrepr)
    ):
        _community_skips.append(report.nodeid)


def pytest_terminal_summary(terminalreporter):
    if _community_skips:
        terminalreporter.section("community-add-ons contract tests skipped", red=True)
        terminalreporter.write_line(
            f"REQUIRE_COMMUNITY_ADDONS is set, but {len(_community_skips)} test(s) skipped "
            f"because {community_addons.ROOT} (or a file in it) is missing:"
        )
        for nodeid in _community_skips[:20]:
            terminalreporter.write_line(f"  {nodeid}")
        if len(_community_skips) > 20:
            terminalreporter.write_line(f"  ... and {len(_community_skips) - 20} more")


def pytest_sessionfinish(session, exitstatus):
    # Only the process that saw every report writes (not an xdist worker), and
    # only what a clean run of the whole suite measured.
    config = session.config
    whole = not (config.getoption("shard") or config.getoption("keyword") or config.getoption("markexpr"))
    if config.getoption("write_timings") and not hasattr(config, "workerinput"):
        if whole and exitstatus == pytest.ExitCode.OK:
            _timings.write()
        else:
            session.exitstatus = pytest.ExitCode.USAGE_ERROR
            print("\n--write-timings needs a passing run of the whole suite; nothing written.")
    # A skip is not a pass here: it means the contract went unchecked.
    if _community_skips and exitstatus == pytest.ExitCode.OK:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


# ---------------------------------------------------------------------------
# Session-level HTTP client
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def client():
    with TestClient(app, raise_server_exceptions=True) as c:
        wait_for_startup_scan()
        yield c


def wait_for_startup_scan() -> None:
    """Block until the app's start-up library scan has finished.

    Call it after entering any ``TestClient`` that runs the lifespan.

    The lifespan starts it on a background thread, holding DATA_PATH/.scan.lock
    until it's done. Left running, it races whichever tests come first: they
    see "a scan is in progress", or rows appearing and vanishing under them.
    Run serially that was always the same few files, which didn't care; under
    pytest-xdist any file can be first on a worker.
    """
    import fcntl

    with open(os.path.join(_DATA_DIR, ".scan.lock"), "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        fcntl.flock(lock, fcntl.LOCK_UN)


@pytest.fixture
def schedules_here(monkeypatch):
    """Make this process the one that runs the schedulers (see schedule_owner).

    Nothing claims the role under test, so ``scheduler.apply`` and
    ``backup_scheduler.apply`` would change nothing without this.
    """
    from backend import backup_scheduler, schedule_owner, scheduler

    monkeypatch.setattr(schedule_owner, "_lock", object())
    scheduler.stop()
    backup_scheduler.stop()
    yield
    scheduler.stop()
    backup_scheduler.stop()


@pytest.fixture(autouse=True)
def _reset_client_cookies(client):
    """The session-scoped client shares a cookie jar across tests. Auth flows
    now set a session cookie (issue #156), which would otherwise silently
    authenticate later "unauthenticated" requests. Clear it before every test so
    each starts with no ambient credentials."""
    client.cookies.clear()
    yield


@pytest.fixture(autouse=True)
def _unthrottled_scan_status():
    """Let a scan ask ``should_stop`` and report progress on every file.

    A real scan reuses each answer for half a second (see
    ``backend.indexer._context.STATUS_INTERVAL``), but a test library is walked
    in far less than that, and the stop tests count calls per file. The tests of
    the throttle itself set it back.

    Set by hand rather than through ``monkeypatch``: requesting that here would
    create it before every test's own fixtures, and undo its patches only after
    their teardown has run.
    """
    from backend.indexer import _context

    saved = _context.STATUS_INTERVAL
    _context.STATUS_INTERVAL = 0.0
    yield
    _context.STATUS_INTERVAL = saved


@pytest.fixture(autouse=True)
def _reading_writes_nothing():
    """Fail the test in which a GET, or a POST marked ``READ_ONLY``, wrote to the
    database (see ``_read_only_requests.py`` for the few that may)."""
    _read_only_requests.take()
    yield
    found = _read_only_requests.take()
    if found:
        pytest.fail("A request that should only read wrote to the database:\n" + "\n".join(found))


# The variables that pick the suite's database, as conftest set them.
_DATABASE_VARS = ("DATABASE_URL", "TEST_DATABASE_URL")
_DATABASE_ENV = {name: os.environ.get(name) for name in _DATABASE_VARS}
_DIALECT = "postgresql" if ON_POSTGRES else "sqlite"


@pytest.fixture(autouse=True)
def _database_stays_put():
    """Fail the test that moves the suite off its database, and put it back.

    A test that drops ``DATABASE_URL`` from the environment (running the add-on
    worker's credential scrub in-process did) breaks nothing by itself; the next
    ``importlib.reload(backend.config)`` then re-reads the environment and quietly
    opens a SQLite file instead of the PostgreSQL database, and thousands of
    tests later every request is a 401 for a user that no longer exists. So it
    is caught at the test that did it.

    Torn down after monkeypatch has undone the test's own patches, so a test
    that patches the engine or the variables and lets monkeypatch restore them
    passes.
    """
    yield
    problems = []
    for name, value in _DATABASE_ENV.items():
        if os.environ.get(name) != value:
            problems.append(f"{name} was changed in os.environ")
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    from backend.config import db as db_module

    engine = db_module.engine
    if engine is not None and engine.dialect.name != _DIALECT:
        problems.append(f"the app engine is now {engine.dialect.name}, not {_DIALECT}")
    if problems:
        pytest.fail("Test left the suite's database moved: " + "; ".join(problems))


# ---------------------------------------------------------------------------
# Bootstrap admin (runs once per session via /api/auth/setup)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def admin_setup(client):
    """Creates the initial admin account and returns (token, user dict)."""
    resp = client.post(
        "/api/auth/setup",
        json={
            "username": "admin",
            "password": "adminpass123",
        },
    )
    assert resp.status_code == 200, f"setup failed: {resp.text}"
    data = resp.json()
    return data["token"], data["user"]


@pytest.fixture(scope="session")
def admin_token(admin_setup):
    return admin_setup[0]


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="session")
def admin_id(admin_setup):
    return admin_setup[1]["id"]


# ---------------------------------------------------------------------------
# Session-level GM and player accounts
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def gm_setup(client, admin_headers):
    resp = client.post(
        "/api/users",
        json={
            "username": "gmuser",
            "password": "gmpassword123",
            "role": "gm",
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    user = resp.json()
    login = client.post(
        "/api/auth/login",
        json={
            "username": "gmuser",
            "password": "gmpassword123",
        },
    )
    assert login.status_code == 200
    return login.json()["token"], user


@pytest.fixture(scope="session")
def gm_token(gm_setup):
    return gm_setup[0]


@pytest.fixture(scope="session")
def gm_headers(gm_token):
    return {"Authorization": f"Bearer {gm_token}"}


@pytest.fixture(scope="session")
def gm_id(gm_setup):
    return gm_setup[1]["id"]


@pytest.fixture(scope="session")
def player_setup(client, admin_headers):
    resp = client.post(
        "/api/users",
        json={
            "username": "playeruser",
            "password": "playerpass123",
            "role": "player",
        },
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    user = resp.json()
    login = client.post(
        "/api/auth/login",
        json={
            "username": "playeruser",
            "password": "playerpass123",
        },
    )
    assert login.status_code == 200
    return login.json()["token"], user


@pytest.fixture(scope="session")
def player_token(player_setup):
    return player_setup[0]


@pytest.fixture(scope="session")
def player_headers(player_token):
    return {"Authorization": f"Bearer {player_token}"}


@pytest.fixture(scope="session")
def player_id(player_setup):
    return player_setup[1]["id"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def live_scan_status(**extra) -> dict:
    """A library scan status that reads as genuinely running.

    A running status needs a fresh heartbeat to count as live - without one it
    is an abandoned scan (issue #524), which nothing should defer to.
    """
    from datetime import datetime, timezone

    return {"running": True, "heartbeat": datetime.now(timezone.utc).isoformat(), **extra}


def make_game_system(**kwargs) -> GameSystem:
    """Insert a GameSystem row directly and return it (caller must close db)."""
    uid = str(uuid.uuid4())[:8]
    defaults = dict(
        name=f"System-{uid}",
        slug=f"system-{uid}",
        description="",
    )
    defaults.update(kwargs)
    tags = defaults.pop("tags", None)  # shared tags live in the join table now
    db = SessionLocal()
    system = GameSystem(**defaults)
    db.add(system)
    db.commit()
    db.refresh(system)
    db.close()
    _sync_tags("system", system.id, tags)
    return system


def make_book(system_id: str, **kwargs) -> Book:
    uid = str(uuid.uuid4())[:8]
    defaults = dict(
        title=f"Book-{uid}",
        filename=f"book-{uid}.pdf",
        filepath=f"/tmp/book-{uid}.pdf",
        relative_path=f"book-{uid}.pdf",
        game_system_id=system_id,
        category="core",
    )
    defaults.update(kwargs)
    tags = defaults.pop("tags", None)
    db = SessionLocal()
    book = Book(**defaults)
    db.add(book)
    db.commit()
    db.refresh(book)
    db.close()
    _sync_tags("book", book.id, tags)
    return book


def make_map(**kwargs) -> GenericMap:
    uid = str(uuid.uuid4())[:8]
    defaults = dict(
        filename=f"map-{uid}.png",
        filepath=f"/tmp/map-{uid}.png",
        relative_path=f"map-{uid}.png",
    )
    defaults.update(kwargs)
    tags = defaults.pop("tags", None)
    db = SessionLocal()
    m = GenericMap(**defaults)
    db.add(m)
    db.commit()
    db.refresh(m)
    db.close()
    _sync_tags("map", m.id, tags)
    return m


def make_token(**kwargs) -> Token:
    uid = str(uuid.uuid4())[:8]
    defaults = dict(
        filename=f"token-{uid}.png",
        filepath=f"/tmp/token-{uid}.png",
        relative_path=f"token-{uid}.png",
    )
    defaults.update(kwargs)
    tags = defaults.pop("tags", None)
    db = SessionLocal()
    t = Token(**defaults)
    db.add(t)
    db.commit()
    db.refresh(t)
    db.close()
    _sync_tags("token", t.id, tags)
    return t


def make_model3d(**kwargs) -> Model3D:
    uid = str(uuid.uuid4())[:8]
    defaults = dict(
        filename=f"model-{uid}.stl",
        filepath=f"/tmp/model-{uid}.stl",
        relative_path=f"models/model-{uid}.stl",
    )
    defaults.update(kwargs)
    tags = defaults.pop("tags", None)
    db = SessionLocal()
    m = Model3D(**defaults)
    db.add(m)
    db.commit()
    db.refresh(m)
    db.close()
    _sync_tags("model", m.id, tags)
    return m


def make_audio(**kwargs) -> Audio:
    uid = str(uuid.uuid4())[:8]
    defaults = dict(
        filename=f"track-{uid}.mp3",
        filepath=f"/tmp/track-{uid}.mp3",
        relative_path=f"track-{uid}.mp3",
        duration=123.5,
        title=f"Track {uid}",
    )
    defaults.update(kwargs)
    tags = defaults.pop("tags", None)
    db = SessionLocal()
    a = Audio(**defaults)
    db.add(a)
    db.commit()
    db.refresh(a)
    db.close()
    _sync_tags("audio", a.id, tags)
    return a


def make_campaign(owner_id: str, **kwargs) -> Campaign:
    uid = str(uuid.uuid4())[:8]
    defaults = dict(
        name=f"Campaign-{uid}",
        description="",
        owner_id=owner_id,
        is_gm_campaign=False,
        gm_title="Game Master",
    )
    defaults.update(kwargs)
    db = SessionLocal()
    c = Campaign(**defaults)
    db.add(c)
    db.commit()
    db.refresh(c)
    db.close()
    return c


@pytest.fixture
def library_mounted(monkeypatch):
    """Treat the library folder as mounted for cleanup's unmounted-share guard.

    The test library folder is usually empty while the shared database holds
    rows left by other tests - exactly what an unmounted share looks like - so
    tests about what cleanup removes opt out of the guard with this fixture.
    """
    from backend.services import library_cleanup

    monkeypatch.setattr(library_cleanup, "library_root_unavailable", lambda db: False)


@pytest.fixture
def request_sessions():
    """The sessions ``get_db`` hands to handlers during the test, newest last.

    For asserting a handler let go of its connection before a slow wait
    (issue #701): ``request_sessions[-1].in_transaction()`` is False once it has.

    Overrides the ``get_db`` the routers imported as well as the one
    ``backend.config`` holds now: they differ once a test has reloaded config,
    and only the routers' copy is ever consulted.
    """
    from backend import config

    sessions = []

    def tracked():
        db = SessionLocal()
        sessions.append(db)
        try:
            yield db
        finally:
            db.close()

    targets = {_ROUTER_GET_DB, config.get_db}
    for call in targets:
        app.dependency_overrides[call] = tracked
    yield sessions
    for call in targets:
        app.dependency_overrides.pop(call, None)


# A settings patch that makes OIDC count as configured (enabled, with an issuer,
# client id and secret), and one that undoes it. Password sign-in can only be
# turned off while OIDC is configured.
OIDC_CONFIGURED = {
    "oidc_enabled": True,
    "oidc_issuer_url": "https://idp.example.com/realm",
    "oidc_client_id": "grimoire",
    "oidc_client_secret": "secret",
}
OIDC_CLEARED = {
    "oidc_enabled": False,
    "oidc_issuer_url": "",
    "oidc_client_id": "",
    "oidc_client_secret": "__CLEAR__",
}

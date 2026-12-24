"""A scan registers a system even when another connection commits mid-registration.

A system is registered inside a savepoint. On SQLite that savepoint opens a
transaction that reads first, and a write after another connection's commit is
refused at once ("database is locked", SQLITE_BUSY_SNAPSHOT) whatever
busy_timeout says. A startup scan racing the session purge's first pass skipped
the whole system that way, and the Docker smoke test's scan indexed nothing.
"""
import logging
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from backend.config import SessionLocal
from backend.indexer import _db, scan_library, systems
from backend.indexer._db import DatabaseBusyError, _db_call
from backend.models import Book, GameSystem, GenericMap
from backend.models.db import init_db

pytestmark = pytest.mark.sqlite_only


def test_db_call_marks_a_write_refused_on_a_stale_read():
    engine, Session = init_db(os.path.join(tempfile.mkdtemp(), "stale.db"))
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE probe (x INTEGER)"))
        reader, other = Session(), Session()
        with pytest.raises(DatabaseBusyError) as caught:
            with reader.begin_nested():
                reader.execute(text("SELECT count(*) FROM probe")).scalar()
                other.execute(text("INSERT INTO probe VALUES (1)"))
                other.commit()
                _db_call(
                    lambda: reader.execute(text("INSERT INTO probe VALUES (2)")), "probe", reader
                )
        assert caught.value.stale_snapshot
        # Nothing was lost: a fresh transaction writes.
        reader.rollback()
        reader.execute(text("INSERT INTO probe VALUES (2)"))
        reader.commit()
        assert reader.execute(text("SELECT count(*) FROM probe")).scalar() == 2
        reader.close()
        other.close()
    finally:
        engine.dispose()


def test_a_plain_busy_error_is_not_marked_stale():
    class Locked(Exception):
        sqlite_errorcode = 5  # SQLITE_BUSY: the wait ran out

    exc = type("Err", (), {"orig": Locked()})()
    assert not _db.is_stale_snapshot(exc)


def _scan(lib: Path, tmp: str) -> list[str]:
    errors: list[str] = []

    class Catch(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.getMessage().startswith("Could not register the system folder"):
                errors.append(record.getMessage())

    handler = Catch(logging.ERROR)
    logger = logging.getLogger("grimoire.indexer")
    logger.addHandler(handler)
    db = SessionLocal()
    try:
        scan_library(str(lib), tmp, db)
    finally:
        db.close()
        logger.removeHandler(handler)
    return errors


def test_a_commit_elsewhere_mid_registration_does_not_skip_the_system(monkeypatch):
    tmp = tempfile.mkdtemp()
    name = f"Raced {uuid.uuid4().hex[:6]}"
    folder = Path(tmp) / "library" / "books" / name
    folder.mkdir(parents=True)
    (folder / "book.pdf").write_bytes(b"%PDF-1.4")
    real_db_call = systems._db_call
    raced: list[str] = []

    def db_call(fn, label, session):
        # Between the registration's reads and its first write, as the session
        # purge's startup pass can be.
        if label == f"flush system '{name}'" and not raced:
            other = SessionLocal()
            try:
                other.execute(text("CREATE TABLE IF NOT EXISTS race_probe (x INTEGER)"))
                other.execute(text("INSERT INTO race_probe VALUES (1)"))
                other.commit()
            finally:
                other.close()
            raced.append(label)
        return real_db_call(fn, label, session)

    monkeypatch.setattr(systems, "_db_call", db_call)
    try:
        errors = _scan(Path(tmp) / "library", tmp)

        assert raced, "the race was never staged"
        assert errors == []
        db = SessionLocal()
        try:
            assert db.query(GameSystem).filter_by(name=name).count() == 1
        finally:
            db.close()
    finally:
        db = SessionLocal()
        try:
            db.execute(text("DROP TABLE IF EXISTS race_probe"))
            db.commit()
        finally:
            db.close()
        shutil.rmtree(tmp, ignore_errors=True)


def test_a_stale_read_is_retried_only_once(monkeypatch):
    calls: list[int] = []

    def always_stale(*_a, **_k):
        calls.append(1)
        raise DatabaseBusyError("database stayed locked: x", stale_snapshot=True)

    monkeypatch.setattr(systems, "_register_system_row", always_stale)
    db = SessionLocal()
    try:
        ctx = type("Ctx", (), {"session": db, "stats": {"errors": 0}})()
        folder = type("Folder", (), {"path": Path("/library/books/X")})()
        assert systems._register_system(ctx, folder) is None
        assert len(calls) == 2
        assert ctx.stats["errors"] == 1
    finally:
        db.close()


def _commit_elsewhere() -> None:
    other = SessionLocal()
    try:
        other.execute(text("CREATE TABLE IF NOT EXISTS race_probe (x INTEGER)"))
        other.execute(text("INSERT INTO race_probe VALUES (1)"))
        other.commit()
    finally:
        other.close()


def _drop_probe() -> None:
    db = SessionLocal()
    try:
        db.execute(text("DROP TABLE IF EXISTS race_probe"))
        db.commit()
    finally:
        db.close()


def _racing(name: str, real):
    """``_db_call`` with another connection committing just before ``name``'s flush."""
    raced: list[str] = []

    def db_call(fn, label, session):
        if label == f"flush system '{name}'" and not raced:
            _commit_elsewhere()
            raced.append(label)
        return real(fn, label, session)

    return db_call, raced


def test_an_existing_system_that_changes_is_updated_through_the_race(monkeypatch):
    tmp = tempfile.mkdtemp()
    name = f"Covered {uuid.uuid4().hex[:6]}"
    folder = Path(tmp) / "library" / "books" / name
    folder.mkdir(parents=True)
    (folder / "book.pdf").write_bytes(b"%PDF-1.4")
    try:
        assert _scan(Path(tmp) / "library", tmp) == []
        (folder / "cover.jpg").write_bytes(b"\xff\xd8\xff\xe0 not really a jpeg")
        db_call, raced = _racing(name, systems._db_call)
        monkeypatch.setattr(systems, "_db_call", db_call)

        errors = _scan(Path(tmp) / "library", tmp)

        assert raced and errors == []
        db = SessionLocal()
        try:
            row = db.query(GameSystem).filter_by(name=name).one()
            assert row.folder_cover_path.endswith("cover.jpg")
        finally:
            db.close()
    finally:
        _drop_probe()
        shutil.rmtree(tmp, ignore_errors=True)


def test_the_race_on_a_later_system_keeps_the_earlier_ones(monkeypatch):
    tmp = tempfile.mkdtemp()
    tag = uuid.uuid4().hex[:6]
    names = [f"Alpha {tag}", f"Beta {tag}"]
    for name in names:
        folder = Path(tmp) / "library" / "books" / name / "Core"
        folder.mkdir(parents=True)
        (folder / "book.pdf").write_bytes(b"%PDF-1.4")
    db_call, raced = _racing(names[1], systems._db_call)
    monkeypatch.setattr(systems, "_db_call", db_call)
    try:
        errors = _scan(Path(tmp) / "library", tmp)

        assert raced and errors == []
        db = SessionLocal()
        try:
            for name in names:
                system = db.query(GameSystem).filter_by(name=name).one()
                assert db.query(Book).filter_by(game_system_id=system.id).count() == 1, name
        finally:
            db.close()
    finally:
        _drop_probe()
        shutil.rmtree(tmp, ignore_errors=True)


def test_a_failed_registration_leaves_no_stale_view_for_the_next_write(monkeypatch):
    """The CI log's second line: after the system was skipped, a map failed too."""
    tmp = tempfile.mkdtemp()
    tag = uuid.uuid4().hex[:6]
    (Path(tmp) / "library" / "books" / f"Broken {tag}").mkdir(parents=True)
    maps = Path(tmp) / "library" / "maps" / f"Maps {tag}"
    maps.mkdir(parents=True)
    (maps / "cave.png").write_bytes(b"\x89PNG\r\n\x1a\n not really a png")

    def read_then_fail(ctx, *_a, **_k):
        ctx.session.query(GameSystem.id).first()
        _commit_elsewhere()
        raise ValueError("this folder cannot be registered")

    monkeypatch.setattr(systems, "_register_system_row", read_then_fail)
    try:
        _scan(Path(tmp) / "library", tmp)

        db = SessionLocal()
        try:
            assert db.query(GenericMap).filter(GenericMap.filepath == str(maps / "cave.png")).count() == 1
        finally:
            db.close()
    finally:
        _drop_probe()
        shutil.rmtree(tmp, ignore_errors=True)


def test_a_writer_still_at_work_is_waited_for(monkeypatch):
    """Not a stale read but a busy one: the second try holds the write lock first."""
    from backend.config import begin_write

    name = f"Busy-{uuid.uuid4().hex[:6]}"
    tmp = tempfile.mkdtemp()
    core = Path(tmp) / "library" / "books" / name / "core"
    core.mkdir(parents=True)
    (core / "tome.pdf").write_bytes(b"%PDF-1.4")
    real = systems._db_call
    tries: list[str] = []
    locked: list[bool] = []

    def busy_once(fn, label, session):
        if label == f"flush system '{name}'":
            tries.append(label)
            if len(tries) == 1:
                raise DatabaseBusyError(label)
        return real(fn, label, session)

    def begin(session, **kwargs):
        locked.append(kwargs.get("immediate", False))
        return begin_write(session, **kwargs)

    monkeypatch.setattr(systems, "_db_call", busy_once)
    monkeypatch.setattr(systems, "begin_write", begin)
    try:
        assert _scan(Path(tmp) / "library", tmp) == []
        assert len(tries) == 2
        assert locked == [True]
        db = SessionLocal()
        try:
            assert db.query(GameSystem).filter_by(name=name).count() == 1
        finally:
            db.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

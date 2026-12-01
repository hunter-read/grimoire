"""A system registered under a clash-suffixed name survives later scans (issue #1017).

A parent-system shelf named like the family above it - ``books/Cepheus
Engine/Cepheus Engine/1 EN/`` - is registered as ``Cepheus Engine
(cepheus-engine--cepheus-engine)``, since the family holds the plain name. Every
later scan used to try to take the plain name back, hit the unique
``(game_type, name)`` constraint, and skip the whole folder, so nothing new below
it was ever indexed.
"""
import logging
import shutil
import tempfile
from pathlib import Path

from backend.config import SessionLocal
from backend.indexer import scan_library
from backend.models import Book, GameSystem


def _mk_lib() -> tuple[str, Path]:
    tmp = tempfile.mkdtemp()
    lib = Path(tmp) / "library"
    lib.mkdir()
    return tmp, lib


def _dir(lib: Path, *parts: str) -> Path:
    d = lib.joinpath("books", *parts)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _pdf(folder: Path, name: str) -> Path:
    p = folder / name
    p.write_bytes(b"%PDF-1.4")
    return p


class _Skips(logging.Handler):
    """Collects the scanner's "Could not register the system folder" errors."""

    def __init__(self) -> None:
        super().__init__(logging.ERROR)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        message = record.getMessage()
        if message.startswith("Could not register the system folder"):
            self.messages.append(message)


def _scan(lib: Path, tmp: str, **kw) -> list[str]:
    """Scan, returning the folders it skipped. (The fake PDFs count as errors.)"""
    skips = _Skips()
    logger = logging.getLogger("grimoire.indexer")
    logger.addHandler(skips)
    db = SessionLocal()
    try:
        scan_library(str(lib), tmp, db, **kw)
    finally:
        db.close()
        logger.removeHandler(skips)
    return skips.messages


def _system(slug: str) -> GameSystem:
    db = SessionLocal()
    try:
        row = db.query(GameSystem).filter_by(slug=slug).first()
        assert row is not None, slug
        return row
    finally:
        db.close()


def _book_names(slug: str, lib: Path) -> set[str]:
    db = SessionLocal()
    try:
        return {
            Path(b.filepath).name
            for b in db.query(Book).join(GameSystem).filter(GameSystem.slug == slug)
            if b.filepath.startswith(str(lib))
        }
    finally:
        db.close()


def _shelf(lib: Path, name: str) -> Path:
    """``books/<name>/<name>/1 EN/Supplements/`` - a parent named like its family."""
    family = _dir(lib, name)
    (family / ".system-family-container").write_text("")
    parent = _dir(lib, name, name)
    (parent / ".parent-system-container").write_text("")
    return _dir(lib, name, name, "1 EN", "Supplements")


class TestParentNamedLikeItsFamily:
    def test_later_scans_keep_the_suffixed_name_and_index_new_books(self):
        tmp, lib = _mk_lib()
        try:
            shelf = _shelf(lib, "Twin Engine")
            _pdf(shelf, "existing.pdf")
            first = _scan(lib, tmp)
            assert first == []
            parent = _system("twin-engine--twin-engine")
            assert parent.name == "Twin Engine (twin-engine--twin-engine)"

            _pdf(shelf, "new.pdf")
            second = _scan(lib, tmp)

            assert second == []
            assert _system("twin-engine--twin-engine").name == parent.name
            assert _book_names("twin-engine--twin-engine--1-en", lib) == {
                "existing.pdf",
                "new.pdf",
            }
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_scoped_rescan_indexes_the_new_book(self):
        tmp, lib = _mk_lib()
        try:
            shelf = _shelf(lib, "Scoped Twin")
            _pdf(shelf, "existing.pdf")
            _scan(lib, tmp)

            _pdf(shelf, "new.pdf")
            stats = _scan(lib, tmp, scope_path="books/Scoped Twin/Scoped Twin/1 EN")

            assert stats == []
            assert "new.pdf" in _book_names("scoped-twin--scoped-twin--1-en", lib)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_plain_name_is_taken_once_it_is_free(self):
        """Renaming the family frees the name: the shelf and its edition follow."""
        tmp, lib = _mk_lib()
        try:
            _pdf(_shelf(lib, "Freed Twin"), "book.pdf")
            _scan(lib, tmp)
            edition = _system("freed-twin--freed-twin--1-en")
            assert edition.parent_system == "Freed Twin (freed-twin--freed-twin)"

            db = SessionLocal()
            try:
                family = db.query(GameSystem).filter_by(slug="freed-twin").one()
                family.name = "Freed Twin Family"
                family.name_is_custom = True
                db.commit()
            finally:
                db.close()

            stats = _scan(lib, tmp)

            assert stats == []
            assert _system("freed-twin--freed-twin").name == "Freed Twin"
            edition = _system("freed-twin--freed-twin--1-en")
            assert edition.name == "Freed Twin 1 EN"
            assert edition.parent_system == "Freed Twin"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_parent_system_the_user_set_is_left_alone(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(_shelf(lib, "Kept Twin"), "book.pdf")
            _scan(lib, tmp)

            db = SessionLocal()
            try:
                edition = db.query(GameSystem).filter_by(slug="kept-twin--kept-twin--1-en").one()
                edition.parent_system = "Something Else"
                family = db.query(GameSystem).filter_by(slug="kept-twin").one()
                family.name = "Kept Twin Family"
                family.name_is_custom = True
                db.commit()
            finally:
                db.close()

            _scan(lib, tmp)

            assert _system("kept-twin--kept-twin").name == "Kept Twin"
            assert _system("kept-twin--kept-twin--1-en").parent_system == "Something Else"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestShelfMovedUnderAFamily:
    """The issue's second report: an edited top-level shelf moved under a family."""

    def test_the_moved_shelf_keeps_being_scanned(self):
        tmp, lib = _mk_lib()
        try:
            parent = _dir(lib, "Moved Line")
            (parent / ".parent-system-container").write_text("")
            _pdf(_dir(lib, "Moved Line", "1 EN", "core"), "core.pdf")
            _scan(lib, tmp)

            # The old row holds a description, so it outlives its folder.
            db = SessionLocal()
            try:
                old = db.query(GameSystem).filter_by(slug="moved-line").one()
                old.description = "Kept"
                db.commit()
            finally:
                db.close()

            shutil.move(str(parent), str(_dir(lib, "Moved Family") / "Moved Line"))
            (lib / "books" / "Moved Family" / ".system-family-container").write_text("")
            _scan(lib, tmp, scope_path="books/Moved Family")

            core = lib / "books" / "Moved Family" / "Moved Line" / "1 EN" / "core"
            _pdf(core, "later.pdf")
            stats = _scan(lib, tmp, scope_path="books/Moved Family")

            assert stats == []
            moved = _system("moved-family--moved-line")
            assert moved.name == "Moved Line (moved-family--moved-line)"
            assert "later.pdf" in _book_names("moved-family--moved-line--1-en", lib)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

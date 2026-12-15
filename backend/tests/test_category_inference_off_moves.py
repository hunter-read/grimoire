"""With folder-name category inference off, a category is metadata (issue #1112).

Setting a book's category moves its file into the matching folder, because the
next rescan reads the category back from the folders and would otherwise undo
the edit. With inference off - for the whole library, or for one system through
a ``.no-auto-category`` marker - no rescan reads it, so the file stays put. And
moving such a book, in the file manager or outside Grimoire, keeps the category
it has instead of the "uncategorized" its new folders give it.
"""

import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest

from backend import config
from backend.config import LIBRARY_PATH, SessionLocal
from backend.indexer import NO_AUTO_CATEGORY_MARKER, UNCATEGORIZED, scan_library
from backend.models import Book
from backend.services import library_fs as fs

from .conftest import make_book, make_game_system

LIB = LIBRARY_PATH


def _write(rel: str) -> str:
    # Not PDF-shaped, so a background indexer from another test leaves it alone.
    path = os.path.join(LIB, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(b"grimoire-test-fixture")
    return path


def _book_at(system, rel: str, category: str) -> str:
    path = _write(rel)
    return make_book(
        system.id,
        filename=os.path.basename(rel),
        filepath=path,
        relative_path=rel,
        category=category,
    ).id


def _row(book_id: str) -> Book:
    db = SessionLocal()
    try:
        return db.query(Book).filter(Book.id == book_id).first()
    finally:
        db.close()


@pytest.fixture
def system_folder():
    """A system folder in the library; yields (system, folder name)."""
    name = f"Uninferred-{str(uuid.uuid4())[:8]}"
    os.makedirs(os.path.join(LIB, "books", name, "Adventures"))
    yield make_game_system(name=name), name
    shutil.rmtree(os.path.join(LIB, "books", name), ignore_errors=True)


@pytest.fixture
def marked_folder(system_folder):
    """The same, with a ``.no-auto-category`` marker at the system root."""
    _system, name = system_folder
    Path(LIB, "books", name, NO_AUTO_CATEGORY_MARKER).write_text("")
    return system_folder


@pytest.fixture
def inference_off(monkeypatch):
    monkeypatch.setattr(config, "DISABLE_FOLDER_CATEGORY_INFERENCE_ENV", True)


@pytest.fixture
def inference_on(monkeypatch):
    monkeypatch.setattr(config, "DISABLE_FOLDER_CATEGORY_INFERENCE_ENV", False)


class TestCategoryEditLeavesTheFile:
    def test_globally_off(self, client, gm_headers, system_folder, inference_off):
        system, name = system_folder
        rel = f"books/{name}/Adventures/tomb.pdf"
        book_id = _book_at(system, rel, "adventure")

        resp = client.patch(f"/api/books/{book_id}", json={"category": "core"}, headers=gm_headers)

        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "moved_to": None}
        row = _row(book_id)
        assert row.category == "core"
        assert row.relative_path == rel
        assert os.path.exists(os.path.join(LIB, rel))
        assert not os.path.exists(os.path.join(LIB, "books", name, "Core"))

    def test_off_for_the_system(self, client, gm_headers, marked_folder, inference_on):
        system, name = marked_folder
        rel = f"books/{name}/Adventures/tomb.pdf"
        book_id = _book_at(system, rel, "adventure")

        resp = client.patch(f"/api/books/{book_id}", json={"category": "core"}, headers=gm_headers)

        assert resp.json()["moved_to"] is None
        assert _row(book_id).category == "core"
        assert _row(book_id).relative_path == rel

    def test_bulk(self, client, gm_headers, marked_folder, inference_on):
        system, name = marked_folder
        first = _book_at(system, f"books/{name}/Adventures/a.pdf", "adventure")
        second = _book_at(system, f"books/{name}/Adventures/b.pdf", "adventure")

        resp = client.post(
            "/api/books/bulk",
            json={"items": [{"id": first, "category": "core"}, {"id": second, "category": "map"}]},
            headers=gm_headers,
        )

        assert resp.status_code == 200
        assert resp.json()["moved"] == []
        assert _row(first).category == "core"
        assert _row(second).category == "map"
        assert _row(first).relative_path == f"books/{name}/Adventures/a.pdf"

    def test_with_inference_on_the_file_still_moves(
        self, client, gm_headers, system_folder, inference_on
    ):
        system, name = system_folder
        book_id = _book_at(system, f"books/{name}/Adventures/tomb.pdf", "adventure")

        resp = client.patch(f"/api/books/{book_id}", json={"category": "core"}, headers=gm_headers)

        assert resp.json()["moved_to"] == f"books/{name}/Core/tomb.pdf"


class TestFileManagerMoveKeepsTheCategory:
    def test_off_for_the_system(self, marked_folder, inference_on):
        system, name = marked_folder
        book_id = _book_at(system, f"books/{name}/Adventures/tomb.pdf", "core")
        os.makedirs(os.path.join(LIB, "books", name, "Maps"))

        db = SessionLocal()
        try:
            fs.move_paths(db, [f"books/{name}/Adventures/tomb.pdf"], f"books/{name}/Maps")
        finally:
            db.close()

        row = _row(book_id)
        assert row.relative_path == f"books/{name}/Maps/tomb.pdf"
        assert row.category == "core"

    def test_with_inference_on_the_folder_decides(self, system_folder, inference_on):
        system, name = system_folder
        book_id = _book_at(system, f"books/{name}/Adventures/tomb.pdf", "core")
        os.makedirs(os.path.join(LIB, "books", name, "Maps"))

        db = SessionLocal()
        try:
            fs.move_paths(db, [f"books/{name}/Adventures/tomb.pdf"], f"books/{name}/Maps")
        finally:
            db.close()

        assert _row(book_id).category == "map"


def test_a_book_outside_any_system_reads_inference_on(inference_on):
    db = SessionLocal()
    try:
        assert fs.folder_categories_off(db, Path(LIB) / "books" / "loose.pdf") is False
    finally:
        db.close()


# --- The scanner: a scratch library, scanned directly ------------------------


def _scratch_library() -> tuple[str, Path]:
    tmp = tempfile.mkdtemp()
    lib = Path(tmp) / "library"
    (lib / "books").mkdir(parents=True)
    return tmp, lib


def _pdf(folder: Path, name: str, body: bytes) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(b"%PDF-1.4 " + body)
    return path


def _scan(lib: Path, tmp: str) -> None:
    db = SessionLocal()
    try:
        scan_library(str(lib), tmp, db)
    finally:
        db.close()


def _set_category(filepath: Path, category: str) -> str:
    db = SessionLocal()
    try:
        book = db.query(Book).filter_by(filepath=str(filepath)).one()
        book.category = category
        db.commit()
        return book.id
    finally:
        db.close()


class TestScanKeepsTheCategory:
    def test_a_move_found_on_rescan(self, inference_off):
        tmp, lib = _scratch_library()
        try:
            src = _pdf(lib / "books" / "Moved From" / "Adventures", "tome.pdf", uuid.uuid4().bytes)
            _scan(lib, tmp)
            book_id = _set_category(src, "core")

            dest = lib / "books" / "Moved To" / "Maps"
            dest.mkdir(parents=True)
            src.rename(dest / "tome.pdf")
            _scan(lib, tmp)

            row = _row(book_id)
            assert row is not None and row.filepath == str(dest / "tome.pdf")
            assert row.category == "core"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_with_inference_on_a_move_reads_the_new_folder(self, inference_on):
        tmp, lib = _scratch_library()
        try:
            src = _pdf(lib / "books" / "On From" / "Adventures", "tome.pdf", uuid.uuid4().bytes)
            _scan(lib, tmp)
            book_id = _set_category(src, "core")

            dest = lib / "books" / "On To" / "Maps"
            dest.mkdir(parents=True)
            src.rename(dest / "tome.pdf")
            _scan(lib, tmp)

            assert _row(book_id).category == "map"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_book_rehomed_into_a_new_child_system(self, inference_off):
        # A folder turned into a family container hands its books to the child
        # systems: the books stay put, only their system changes.
        tmp, lib = _scratch_library()
        try:
            book = _pdf(lib / "books" / "Fam Off" / "Game" / "core", "rules.pdf", b"x")
            _scan(lib, tmp)
            book_id = _set_category(book, "adventure")

            (lib / "books" / "Fam Off" / ".system-family-container").write_text("")
            _scan(lib, tmp)

            row = _row(book_id)
            assert row.category == "adventure"
            assert row.category != UNCATEGORIZED
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

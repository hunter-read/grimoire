"""A restricted category keeps its folder in the system-agnostic collection.

Since issue #1013 an agnostic ``Maps/`` folder files its books as ``map``, the
category the same folder gives in any other system. Restrictions are keyed by
slug, so where an admin had restricted ``maps`` (migration 0080 leaves those
books on it), the folder's new books - and a book moved there - keep ``maps``
too, and the restriction goes on covering them.
"""
import json
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest

from backend.config import LIBRARY_PATH, SessionLocal
from backend.indexer import scan_library
from backend.indexer.categories import agnostic_category
from backend.models import AppSetting, Book
from backend.models.access import CATEGORY_DEFAULTS_KEY
from backend.services import library_fs as fs

from .conftest import make_book, make_game_system


@pytest.fixture
def restrict_maps():
    db = SessionLocal()
    try:
        db.query(AppSetting).filter_by(key=CATEGORY_DEFAULTS_KEY).delete()
        db.add(AppSetting(key=CATEGORY_DEFAULTS_KEY, value=json.dumps({"maps": "gm"})))
        db.commit()
        yield
        db.query(AppSetting).filter_by(key=CATEGORY_DEFAULTS_KEY).delete()
        db.commit()
    finally:
        db.close()


class TestAgnosticCategoryKept:
    def test_a_kept_slug_is_not_read_as_the_standard_category(self):
        rel = "books/System Agnostic/Maps/Series/a.pdf"
        assert agnostic_category(rel) == "map"
        assert agnostic_category(rel, kept={"maps"}) == "maps"

    def test_keeping_the_standard_slug_changes_nothing(self):
        assert agnostic_category("books/Generic/Maps/a.pdf", kept={"map"}) == "map"
        assert agnostic_category("books/Generic/OSR Zines/a.pdf", kept={"maps"}) == "osr-zines"


class TestScan:
    def test_a_new_book_in_a_restricted_plural_folder_stays_hidden(
        self, restrict_maps, client, player_headers, gm_headers
    ):
        tmp = tempfile.mkdtemp()
        try:
            lib = Path(tmp) / "library"
            folder = lib / "books" / "System Agnostic" / "Maps"
            folder.mkdir(parents=True)
            (folder / "new.pdf").write_bytes(b"%PDF-1.4")
            db = SessionLocal()
            try:
                scan_library(str(lib), tmp, db, scope_path="books/System Agnostic")
                book = db.query(Book).filter(Book.filepath == str(folder / "new.pdf")).one()
                book_id, category = book.id, book.category
            finally:
                db.close()

            assert category == "maps"
            assert client.get(f"/api/books/{book_id}", headers=player_headers).status_code == 404
            assert client.get(f"/api/books/{book_id}", headers=gm_headers).status_code == 200
        finally:
            db = SessionLocal()
            try:
                db.query(Book).filter(Book.filepath.like(f"{tmp}%")).delete(
                    synchronize_session=False
                )
                db.commit()
            finally:
                db.close()
            shutil.rmtree(tmp, ignore_errors=True)


@pytest.fixture
def agnostic_system():
    name = f"Agnostic-{str(uuid.uuid4())[:8]}"
    root = os.path.join(LIBRARY_PATH, "books", name)
    os.makedirs(os.path.join(root, "Maps"))
    with open(os.path.join(root, ".system-agnostic-container"), "w"):
        pass
    yield make_game_system(name=name, is_system_agnostic=True), name
    shutil.rmtree(root, ignore_errors=True)


class TestPlacement:
    def test_a_book_moved_into_the_folder_keeps_the_restricted_category(
        self, restrict_maps, agnostic_system
    ):
        _system, name = agnostic_system
        db = SessionLocal()
        try:
            placement = fs.read_book_placement(
                db, Path(LIBRARY_PATH) / "books" / name / "Maps" / "x.pdf"
            )
        finally:
            db.close()
        assert placement.category == "maps"

    def test_the_restricted_category_finds_its_folder(self, restrict_maps, agnostic_system):
        _system, name = agnostic_system
        book_path = Path(LIBRARY_PATH) / "books" / name / "Maps" / "x.pdf"
        db = SessionLocal()
        try:
            folder = fs.category_folder_for(db, book_path, "maps", create=False)
        finally:
            db.close()
        assert folder is not None and folder.name == "Maps"

    def test_without_a_restriction_the_folder_reads_as_the_standard_category(
        self, agnostic_system
    ):
        _system, name = agnostic_system
        db = SessionLocal()
        try:
            placement = fs.read_book_placement(
                db, Path(LIBRARY_PATH) / "books" / name / "Maps" / "x.pdf"
            )
        finally:
            db.close()
        assert placement.category == "map"

    def test_setting_the_standard_category_leaves_the_book_in_its_series(
        self, restrict_maps, agnostic_system, client, admin_headers
    ):
        """``Maps/`` reads as the restricted ``maps``, so it is no folder for ``map``:
        the book stays in its series rather than being flattened into ``Maps/``."""
        system, name = agnostic_system
        rel = f"books/{name}/Maps/Series/x.pdf"
        path = os.path.join(LIBRARY_PATH, rel)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb") as fh:
            fh.write(b"grimoire-test-fixture")
        book_id = make_book(
            system.id, filename="x.pdf", filepath=path, relative_path=rel, category="maps"
        ).id

        resp = client.patch(
            f"/api/books/{book_id}", json={"category": "map"}, headers=admin_headers
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["moved_to"] is None
        assert os.path.exists(path)

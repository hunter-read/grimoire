"""A category change keeps a book in its subfolder, agnostic or not (issue #1013).

Changing a book's category moves the file into the folder for that category.
It used to move it whenever the category changed, straight into the category
folder, so a book in ``Maps/Some Series/`` set to ``map`` was flattened into
``Maps/``. And in the system-agnostic collection the scanner read ``Maps/`` as
``maps`` while the move counted it as the folder for ``map``, so moving a book
back and correcting its category undid each other forever.
"""

import os
import shutil
import uuid
from pathlib import Path

import pytest

from backend.config import LIBRARY_PATH, SessionLocal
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
    """A book row for a fixture file at ``rel``; returns its id."""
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


def _placement(rel: str):
    db = SessionLocal()
    try:
        return fs.read_book_placement(db, Path(LIB) / rel)
    finally:
        db.close()


@pytest.fixture
def plain_system():
    """An ordinary system folder; yields (system, folder name)."""
    name = f"Plain-{str(uuid.uuid4())[:8]}"
    os.makedirs(os.path.join(LIB, "books", name, "Maps"))
    yield make_game_system(name=name), name
    shutil.rmtree(os.path.join(LIB, "books", name), ignore_errors=True)


@pytest.fixture
def agnostic_system():
    """A system-agnostic collection, declared by marker; yields (system, folder name)."""
    name = f"Agnostic-{str(uuid.uuid4())[:8]}"
    root = os.path.join(LIB, "books", name)
    os.makedirs(os.path.join(root, "Maps"))
    with open(os.path.join(root, ".system-agnostic-container"), "w"):
        pass
    yield make_game_system(name=name, is_system_agnostic=True), name
    shutil.rmtree(root, ignore_errors=True)


class TestBookStaysInItsSubfolder:
    def test_a_book_below_the_category_folder_is_not_moved(self, client, gm_headers, plain_system):
        system, name = plain_system
        rel = f"books/{name}/Maps/Some Series/page.pdf"
        book_id = _book_at(system, rel, "supplement")

        resp = client.patch(f"/api/books/{book_id}", json={"category": "map"}, headers=gm_headers)

        assert resp.status_code == 200
        assert resp.json() == {"status": "ok", "moved_to": None}
        row = _row(book_id)
        assert row.relative_path == rel
        assert os.path.exists(os.path.join(LIB, rel))
        assert row.category == "map"

    def test_a_book_leaving_its_category_still_moves(self, client, gm_headers, plain_system):
        system, name = plain_system
        book_id = _book_at(system, f"books/{name}/Maps/Some Series/page.pdf", "map")

        resp = client.patch(
            f"/api/books/{book_id}", json={"category": "adventure"}, headers=gm_headers
        )

        assert resp.status_code == 200
        moved_to = f"books/{name}/Adventures/page.pdf"
        assert resp.json() == {"status": "ok", "moved_to": moved_to}
        assert _row(book_id).relative_path == moved_to

    def test_bulk_moves_only_what_it_must_and_says_so(self, client, gm_headers, plain_system):
        system, name = plain_system
        stays = _book_at(system, f"books/{name}/Maps/Series A/a.pdf", "supplement")
        goes = _book_at(system, f"books/{name}/Maps/Series B/b.pdf", "map")

        resp = client.post(
            "/api/books/bulk",
            json={"items": [{"id": stays, "category": "map"}, {"id": goes, "category": "core"}]},
            headers=gm_headers,
        )

        assert resp.status_code == 200
        body = resp.json()
        assert sorted(body["updated"]) == sorted([stays, goes])
        assert body["moved"] == [{"id": goes, "relative_path": f"books/{name}/Core/b.pdf"}]
        assert _row(stays).relative_path == f"books/{name}/Maps/Series A/a.pdf"

    def test_bulk_with_no_category_change_moves_nothing(self, client, gm_headers, plain_system):
        system, name = plain_system
        book_id = _book_at(system, f"books/{name}/Maps/m.pdf", "map")

        resp = client.post(
            "/api/books/bulk",
            json={"items": [{"id": book_id, "title": "Renamed"}]},
            headers=gm_headers,
        )

        assert resp.status_code == 200
        assert resp.json()["moved"] == []


class TestAgnosticStandardFolders:
    def test_a_standard_folder_reads_as_the_standard_category(self, agnostic_system):
        system, name = agnostic_system
        placement = _placement(f"books/{name}/Maps/Some Series/page.jpg")
        assert placement.category == "map"
        # The marked folder is the system, not a container of "Maps" systems.
        assert placement.system is not None and placement.system.id == system.id

    def test_any_other_folder_is_its_own_heading(self, agnostic_system):
        _system, name = agnostic_system
        assert _placement(f"books/{name}/OSR Zines/knock.pdf").category == "osr-zines"

    def test_a_reserved_name_reads_the_same_way(self):
        # No system row needed: the category comes from the folders alone.
        assert _placement("books/Any/Maps/Some Series/page.jpg").category == "map"
        assert _placement("books/Any/Dungeon Maps/page.jpg").category == "dungeon-maps"

    def test_a_reserved_name_marked_nsfw_reads_the_same_way(self):
        # The scanner peels "(nsfw)" off before testing the name.
        assert _placement("books/System Agnostic (nsfw)/OSR Zines/x.pdf").category == "osr-zines"

    def test_an_agnostic_folder_inside_a_container_holds_systems(self):
        """Only a top-level agnostic folder is a system; nested, the scanner
        recurses into it like any container, so ``OSR Zines`` is a system here."""
        rel = "books/Pub (publisher)/Generic Stuff (system-agnostic)/OSR Zines/Core/a.pdf"
        assert _placement(rel).category == "core"
        db = SessionLocal()
        try:
            root = fs.system_root_for(db, Path(LIB) / rel)
        finally:
            db.close()
        assert root is not None and root.name == "OSR Zines"

    def test_a_containers_shared_shelf_reads_keywords(self):
        """A reserved name turned container files its shared shelf like any shelf."""
        rel = "books/Generic (publisher)/shared-library/OSR Zines/a.pdf"
        assert _placement(rel).category == "magazine"

    def test_setting_the_standard_category_leaves_the_book_in_its_series(
        self, client, gm_headers, agnostic_system
    ):
        """The issue's reproduction: ``maps`` -> ``map`` must not flatten it."""
        system, name = agnostic_system
        rel = f"books/{name}/Maps/Some Series/page.jpg"
        book_id = _book_at(system, rel, "maps")

        resp = client.patch(f"/api/books/{book_id}", json={"category": "map"}, headers=gm_headers)

        assert resp.status_code == 200
        assert resp.json()["moved_to"] is None
        assert _row(book_id).relative_path == rel

    def test_moving_back_into_a_series_keeps_the_category(self, agnostic_system):
        system, name = agnostic_system
        book_id = _book_at(system, f"books/{name}/Maps/page.jpg", "map")
        os.makedirs(os.path.join(LIB, "books", name, "Maps", "Some Series"))

        db = SessionLocal()
        try:
            fs.move_paths(db, [f"books/{name}/Maps/page.jpg"], f"books/{name}/Maps/Some Series")
            db.commit()
        finally:
            db.close()

        row = _row(book_id)
        assert row.relative_path == f"books/{name}/Maps/Some Series/page.jpg"
        assert row.category == "map"

    def test_a_category_does_not_join_a_heading_that_merely_mentions_it(
        self, client, gm_headers, agnostic_system
    ):
        """"OSR Zines" is its own heading here, so ``magazine`` gets "Magazines"."""
        system, name = agnostic_system
        book_id = _book_at(system, f"books/{name}/OSR Zines/knock.pdf", "osr-zines")

        resp = client.patch(
            f"/api/books/{book_id}", json={"category": "magazine"}, headers=gm_headers
        )

        moved_to = f"books/{name}/Magazines/knock.pdf"
        assert resp.json()["moved_to"] == moved_to
        assert _placement(moved_to).category == "magazine"
        assert _row(book_id).category == "magazine"

    def test_a_custom_category_gets_a_folder_that_reads_back_as_it(
        self, client, gm_headers, agnostic_system
    ):
        system, name = agnostic_system
        book_id = _book_at(system, f"books/{name}/Maps/m.pdf", "map")

        resp = client.patch(
            f"/api/books/{book_id}", json={"category": "random-tables"}, headers=gm_headers
        )

        moved_to = f"books/{name}/Random Tables/m.pdf"
        assert resp.json()["moved_to"] == moved_to
        assert _placement(moved_to).category == "random-tables"


@pytest.fixture
def hidden_system():
    """An admin-only system folder; yields (system, folder name)."""
    name = f"Secret-{str(uuid.uuid4())[:8]}"
    os.makedirs(os.path.join(LIB, "books", name, "Maps"))
    yield make_game_system(name=name, access_level="admin"), name
    shutil.rmtree(os.path.join(LIB, "books", name), ignore_errors=True)


def _open_book_at(system, rel: str, category: str) -> str:
    """A book explicitly open to everyone, inside ``system``."""
    book_id = _book_at(system, rel, category)
    db = SessionLocal()
    try:
        db.query(Book).filter(Book.id == book_id).update({Book.access_level: ""})
        db.commit()
    finally:
        db.close()
    return book_id


class TestMovedPathAsTheEditorSeesIt:
    """A system folder hidden from the editor stays out of the paths a move returns."""

    def test_a_single_edit(self, client, gm_headers, admin_headers, hidden_system):
        system, name = hidden_system
        book_id = _open_book_at(system, f"books/{name}/Maps/open-book.pdf", "map")
        assert client.get(f"/api/systems/{system.id}", headers=gm_headers).status_code == 404

        resp = client.patch(
            f"/api/books/{book_id}", json={"category": "adventure"}, headers=gm_headers
        )

        assert resp.status_code == 200, resp.text
        moved_to = resp.json()["moved_to"]
        assert moved_to and name not in moved_to
        assert moved_to.endswith("/open-book.pdf")
        assert _row(book_id).relative_path == f"books/{name}/Adventures/open-book.pdf"
        # The path matches what the editor's own book view shows.
        shown = client.get(f"/api/books/{book_id}", headers=gm_headers).json()["relative_path"]
        assert moved_to == shown

    def test_an_admin_sees_the_whole_path(self, client, admin_headers, hidden_system):
        system, name = hidden_system
        book_id = _open_book_at(system, f"books/{name}/Maps/admin-book.pdf", "map")

        resp = client.patch(
            f"/api/books/{book_id}", json={"category": "adventure"}, headers=admin_headers
        )

        assert resp.json()["moved_to"] == f"books/{name}/Adventures/admin-book.pdf"

    def test_bulk(self, client, gm_headers, hidden_system):
        system, name = hidden_system
        book_id = _open_book_at(system, f"books/{name}/Maps/bulk-book.pdf", "map")

        resp = client.post(
            "/api/books/bulk",
            json={"items": [{"id": book_id, "category": "adventure"}]},
            headers=gm_headers,
        )

        assert resp.status_code == 200, resp.text
        [entry] = resp.json()["moved"]
        assert entry["id"] == book_id
        assert name not in entry["relative_path"]
        assert entry["relative_path"].endswith("/bulk-book.pdf")


class TestBulkRelocationFailure:
    """A move that fails partway through a bulk edit leaves every row on its file."""

    def test_rows_follow_the_files_around_a_failed_move(
        self, client, gm_headers, plain_system, monkeypatch
    ):
        system, name = plain_system
        ids = [_book_at(system, f"books/{name}/Maps/b{i}.pdf", "map") for i in range(3)]
        real_relink = fs._relink
        calls = []

        def flaky_relink(db, model, record, dest):
            calls.append(record.id)
            if len(calls) == 2:
                raise OSError("network share went away")
            return real_relink(db, model, record, dest)

        monkeypatch.setattr(fs, "_relink", flaky_relink)

        resp = client.post(
            "/api/books/bulk",
            json={"items": [{"id": i, "category": "adventure"} for i in ids]},
            headers=gm_headers,
        )

        assert resp.status_code == 200, resp.text
        assert len(resp.json()["moved"]) == 2
        for book_id in ids:
            row = _row(book_id)
            assert os.path.exists(row.filepath), row.relative_path
            assert os.path.exists(os.path.join(LIB, row.relative_path))

    def test_a_failure_working_out_the_folder_leaves_the_book_put(
        self, client, gm_headers, plain_system, monkeypatch
    ):
        system, name = plain_system
        rel = f"books/{name}/Maps/b.pdf"
        book_id = _book_at(system, rel, "map")
        from backend.services.library_fs import moves

        def boom(*_a, **_k):
            raise OSError("I/O error")

        monkeypatch.setattr(moves, "read_book_placement", boom)

        resp = client.patch(
            f"/api/books/{book_id}", json={"category": "adventure"}, headers=gm_headers
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["moved_to"] is None
        assert _row(book_id).relative_path == rel
        assert os.path.exists(os.path.join(LIB, rel))

    def test_a_failed_move_keeps_a_single_edit(
        self, client, gm_headers, plain_system, monkeypatch
    ):
        """The category edit is saved first; a move that fails after it is undone."""
        system, name = plain_system
        rel = f"books/{name}/Maps/edit.pdf"
        book_id = _book_at(system, rel, "map")

        def broken_relink(*_a, **_k):
            raise OSError("network share went away")

        monkeypatch.setattr(fs, "_relink", broken_relink)

        resp = client.patch(
            f"/api/books/{book_id}",
            json={"category": "adventure", "title": "Kept Title"},
            headers=gm_headers,
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["moved_to"] is None
        row = _row(book_id)
        assert (row.category, row.title, row.relative_path) == ("adventure", "Kept Title", rel)
        assert os.path.exists(os.path.join(LIB, rel))

    @pytest.mark.parametrize("sidecar", [False, True], ids=["alone", "with-sidecar"])
    def test_a_commit_that_fails_after_a_move_puts_the_file_back(
        self, client, gm_headers, plain_system, monkeypatch, sidecar
    ):
        from sqlalchemy.orm import Session

        from backend.routers.books import core as books_core

        system, name = plain_system
        rel = f"books/{name}/Maps/commit.pdf"
        book_id = _book_at(system, rel, "map")
        opf = os.path.join(LIB, f"books/{name}/Maps/commit.opf")
        if sidecar:
            with open(opf, "w") as f:
                f.write("<package/>")
        real_relocate = fs.relocate_book_undoable
        real_commit = Session.commit
        armed = []

        def relocate(db, book, category):
            moved = real_relocate(db, book, category)
            armed.append(bool(moved))
            return moved

        def commit(self):
            if armed and armed.pop():
                raise OSError("database went away")
            return real_commit(self)

        monkeypatch.setattr(books_core.library_fs, "relocate_book_undoable", relocate)
        monkeypatch.setattr(Session, "commit", commit)

        resp = client.post(
            "/api/books/bulk",
            json={"items": [{"id": book_id, "category": "adventure"}]},
            headers=gm_headers,
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["moved"] == []
        assert armed == []  # the relocation moved the file, and its commit failed
        row = _row(book_id)
        assert row.relative_path == rel
        assert os.path.exists(os.path.join(LIB, rel))
        assert not os.path.exists(os.path.join(LIB, f"books/{name}/Adventures/commit.pdf"))
        assert os.path.exists(opf) is sidecar
        assert not os.path.exists(os.path.join(LIB, f"books/{name}/Adventures/commit.opf"))

    def test_a_move_that_cannot_be_undone_is_logged(
        self, client, gm_headers, plain_system, monkeypatch, caplog
    ):
        from sqlalchemy.orm import Session

        from backend.routers.books import core as books_core

        system, name = plain_system
        book_id = _book_at(system, f"books/{name}/Maps/stuck.pdf", "map")
        real_relocate = fs.relocate_book_undoable
        real_commit = Session.commit
        armed = []

        def relocate(db, book, category):
            moved = real_relocate(db, book, category)
            armed.append(bool(moved))
            # Its undo fails: the file could not be put back.
            return (moved[0], lambda: False) if moved else moved

        def commit(self):
            if armed and armed.pop():
                raise OSError("database went away")
            return real_commit(self)

        monkeypatch.setattr(books_core.library_fs, "relocate_book_undoable", relocate)
        monkeypatch.setattr(Session, "commit", commit)
        resp = client.post(
            "/api/books/bulk",
            json={"items": [{"id": book_id, "category": "adventure"}]},
            headers=gm_headers,
        )

        assert resp.status_code == 200, resp.text
        assert resp.json()["moved"] == []
        assert "could not be moved back" in caplog.text

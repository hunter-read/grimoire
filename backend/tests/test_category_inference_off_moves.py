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
from backend.indexer.constants import ONE_PAGE_MARKER, SYSTEM_FAMILY_MARKER
from backend.models import Book, Faction
from backend.models.game_types import GAME_TYPE_TTRPG, GAME_TYPE_WARGAME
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


def _factions(book_id: str) -> list[str]:
    db = SessionLocal()
    try:
        return sorted(f.slug for f in db.get(Book, book_id).factions)
    finally:
        db.close()


def _give_faction(book_id: str, slug: str) -> None:
    db = SessionLocal()
    try:
        book = db.get(Book, book_id)
        book.factions.append(Faction(game_system_id=book.game_system_id, name=slug, slug=slug))
        db.commit()
    finally:
        db.close()


@pytest.fixture
def armory():
    """Two wargame systems in ``armory/`` and a role-playing one in ``books/``.

    Yields ``(stamp, wargame, other wargame, role-playing system)``.
    """
    stamp = str(uuid.uuid4())[:8]
    dirs = [
        os.path.join(LIB, "armory", f"War-{stamp}", "Factions", "Necrons"),
        os.path.join(LIB, "armory", f"War-{stamp}", "Missions"),
        os.path.join(LIB, "armory", f"War2-{stamp}", "Missions"),
        os.path.join(LIB, "books", f"Rpg-{stamp}", "Adventures"),
    ]
    for d in dirs:
        os.makedirs(d)
    war = make_game_system(name=f"War-{stamp}", slug=f"war-{stamp}", game_type=GAME_TYPE_WARGAME)
    war2 = make_game_system(name=f"War2-{stamp}", slug=f"war2-{stamp}", game_type=GAME_TYPE_WARGAME)
    rpg = make_game_system(name=f"Rpg-{stamp}", slug=f"rpg-{stamp}")
    yield stamp, war, war2, rpg
    for name in (f"armory/War-{stamp}", f"armory/War2-{stamp}", f"books/Rpg-{stamp}"):
        shutil.rmtree(os.path.join(LIB, name), ignore_errors=True)
    try:
        os.rmdir(os.path.join(LIB, "armory"))
    except OSError:
        pass


def _codex(stamp: str, war) -> str:
    rel = f"armory/War-{stamp}/Factions/Necrons/Codex.pdf"
    book_id = make_book(
        war.id,
        filename="Codex.pdf",
        filepath=_write(rel),
        relative_path=rel,
        category="army-book",
        game_type=GAME_TYPE_WARGAME,
    ).id
    _give_faction(book_id, "necrons")
    return book_id


class TestFileManagerMoveOfAWargameBook:
    """A category belongs to a game type, and factions to a system."""

    def _move(self, stamp: str, dest: str) -> None:
        db = SessionLocal()
        try:
            result = fs.move_paths(db, [f"armory/War-{stamp}/Factions/Necrons/Codex.pdf"], dest)
        finally:
            db.close()
        assert result.count == 1, result.skipped

    def test_within_its_system_it_keeps_both(self, armory, inference_off):
        stamp, war, _war2, _rpg = armory
        book_id = _codex(stamp, war)

        self._move(stamp, f"armory/War-{stamp}/Missions")

        assert _row(book_id).category == "army-book"
        assert _factions(book_id) == ["necrons"]

    def test_into_another_wargame_it_leaves_its_factions(self, armory, inference_off):
        stamp, war, war2, _rpg = armory
        book_id = _codex(stamp, war)

        self._move(stamp, f"armory/War2-{stamp}/Missions")

        row = _row(book_id)
        assert row.game_system_id == war2.id
        assert row.category == "army-book"
        assert _factions(book_id) == []

    def test_into_books_it_leaves_its_wargame_category(self, armory, inference_off):
        stamp, war, _war2, rpg = armory
        book_id = _codex(stamp, war)

        self._move(stamp, f"books/Rpg-{stamp}/Adventures")

        row = _row(book_id)
        assert row.game_system_id == rpg.id
        assert row.game_type == GAME_TYPE_TTRPG
        assert row.category == UNCATEGORIZED
        assert _factions(book_id) == []


class TestSharedShelf:
    """A container's ``shared-library/`` answers to a marker on the container too."""

    @pytest.fixture
    def family(self):
        name = f"Fam-{str(uuid.uuid4())[:8]}"
        root = Path(LIB, "books", name)
        (root / "shared-library" / "Adventures").mkdir(parents=True)
        (root / SYSTEM_FAMILY_MARKER).write_text("")
        make_game_system(name=name)
        yield root
        shutil.rmtree(root, ignore_errors=True)

    def _off(self, path: Path) -> bool:
        db = SessionLocal()
        try:
            return fs.folder_categories_off(db, path)
        finally:
            db.close()

    def test_a_marker_on_the_container(self, family, inference_on):
        (family / NO_AUTO_CATEGORY_MARKER).write_text("")
        assert self._off(family / "shared-library" / "Adventures" / "a.pdf") is True

    def test_a_marker_on_the_shelf(self, family, inference_on):
        (family / "shared-library" / NO_AUTO_CATEGORY_MARKER).write_text("")
        assert self._off(family / "shared-library" / "Adventures" / "a.pdf") is True

    def test_no_marker(self, family, inference_on):
        assert self._off(family / "shared-library" / "Adventures" / "a.pdf") is False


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

            assert _row(book_id).category == "adventure"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_move_found_on_rescan_into_a_marked_system(self, inference_on):
        tmp, lib = _scratch_library()
        try:
            src = _pdf(lib / "books" / "Plain From" / "Adventures", "tome.pdf", uuid.uuid4().bytes)
            marked = lib / "books" / "Marked To"
            (marked / "Maps").mkdir(parents=True)
            (marked / NO_AUTO_CATEGORY_MARKER).write_text("")
            _scan(lib, tmp)
            book_id = _set_category(src, "core")

            src.rename(marked / "Maps" / "tome.pdf")
            _scan(lib, tmp)

            assert _row(book_id).category == "core"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _armory_scan(self, dest_parts: tuple[str, ...]) -> tuple[str, Path]:
        """Scan a codex, give it a faction, move it to ``dest_parts``; rescan."""
        # Folder names are made unique: the systems outlive the scratch library.
        stamp = str(uuid.uuid4())[:8]
        tmp, lib = _scratch_library()
        src = _pdf(lib / "armory" / f"War A {stamp}" / "Missions", "codex.pdf", uuid.uuid4().bytes)
        dest_dir = lib.joinpath(*(part.format(stamp=stamp) for part in dest_parts))
        dest_dir.mkdir(parents=True, exist_ok=True)
        (lib / "armory" / f"War B {stamp}" / "Missions").mkdir(parents=True, exist_ok=True)
        _scan(lib, tmp)
        book_id = _set_category(src, "army-book")
        _give_faction(book_id, "orks")
        src.rename(dest_dir / "codex.pdf")
        _scan(lib, tmp)
        return book_id, Path(tmp)

    def test_a_wargame_book_moved_within_its_system(self, inference_off):
        book_id, tmp = self._armory_scan(("armory", "War A {stamp}", "Rules"))
        try:
            assert _row(book_id).category == "army-book"
            assert _factions(book_id) == ["orks"]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_wargame_book_moved_to_another_wargame(self, inference_off):
        book_id, tmp = self._armory_scan(("armory", "War B {stamp}", "Missions"))
        try:
            assert _row(book_id).category == "army-book"
            assert _factions(book_id) == []
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_wargame_book_moved_into_books(self, inference_off):
        book_id, tmp = self._armory_scan(("books", "Some Rpg {stamp}", "Adventures"))
        try:
            row = _row(book_id)
            assert row.game_type == GAME_TYPE_TTRPG
            assert row.category == UNCATEGORIZED
            assert _factions(book_id) == []
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_one_page_loose_file(self, inference_off):
        # Each loose file in a one-page collection is a system of its own; with
        # inference off it is uncategorized like any other book, and keeps a
        # category set by hand when renamed.
        tmp, lib = _scratch_library()
        try:
            root = lib / "books" / "One Pagers"
            root.mkdir()
            (root / ONE_PAGE_MARKER).write_text("")
            src = _pdf(root, "honey-heist.pdf", uuid.uuid4().bytes)
            _scan(lib, tmp)
            db = SessionLocal()
            try:
                assert db.query(Book).filter_by(filepath=str(src)).one().category == UNCATEGORIZED
            finally:
                db.close()
            book_id = _set_category(src, "adventure")

            src.rename(root / "honey-heist-2e.pdf")
            _scan(lib, tmp)

            assert _row(book_id).category == "adventure"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

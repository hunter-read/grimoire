"""The library watcher and the folders the scan walks, the armory among them.

The watcher used to keep its own list of top-level folders, which left out the
armory: a wargame book added under ``armory/`` waited for a manual or
scheduled scan. It now reads the scan's own list (``indexer.metadata``).
"""
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from watchdog.events import FileCreatedEvent

from backend.config import SessionLocal
from backend.indexer import scan as scan_module
from backend.indexer import scan_library
from backend.indexer.metadata import LIBRARY_SECTIONS, library_section, resolve_scope
from backend.library_watch.changes import CREATED, DELETED, MOVED, Change, is_relevant, plan_scan
from backend.library_watch.watcher import LibraryWatcher
from backend.models import Book
from backend.models.game_types import ARMORY_FOLDER_NAMES, ARMORY_SECTION, GAME_TYPE_WARGAME


class _NoObserver:
    """Stands in for watchdog's observer: these tests feed events by hand."""

    def schedule(self, *args, **kwargs):
        pass

    def start(self):
        pass

    def stop(self):
        pass

    def join(self, timeout=None):
        pass

    def is_alive(self):
        return True


def _exists(*_args) -> bool:
    return True


@pytest.fixture
def lib():
    tmp = tempfile.mkdtemp()
    library = Path(tmp) / "library"
    library.mkdir()
    yield tmp, library
    shutil.rmtree(tmp, ignore_errors=True)


class TestTheWatcherSeesWhatTheScanWalks:
    @pytest.mark.parametrize(
        "rel",
        [
            "armory/System/book.pdf",
            "armoury/System/book.pdf",
            "Armoury/Warhammer 40,000/10th/Factions/Necrons/Codex - Necrons.pdf",
            "ARMORY/System/.nsfw",
        ],
    )
    def test_armory_changes_count(self, rel):
        assert is_relevant(rel, False, CREATED)

    def test_armory_folders_count(self):
        assert is_relevant("armory/New System", True, CREATED)
        assert is_relevant("Armoury/Old System", True, DELETED)

    def test_every_section_and_spelling_is_relevant_and_scannable(self, lib):
        _tmp, library = lib
        names = [*LIBRARY_SECTIONS, *ARMORY_FOLDER_NAMES]
        for name in names + [n.upper() for n in names] + [n.title() for n in names]:
            assert is_relevant(f"{name}/Shelf/file.pdf", False, CREATED), name
            # And the scope the watcher builds from it is one a scan accepts.
            section, _ = resolve_scope(str(library), f"{name}/Shelf")
            assert section == library_section(name)

    def test_other_top_level_folders_are_not(self):
        assert library_section("videos") is None
        assert not is_relevant("videos/Shelf/clip.mp4", False, CREATED)
        assert not is_relevant("armories/System/book.pdf", False, CREATED)

    def test_every_folder_the_scanner_walks_is_relevant(self, lib, monkeypatch):
        """Asks the scanner which top-level folders it resolves, rather than trusting a list."""
        tmp, library = lib
        walked: list[str] = []
        resolve_collection = scan_module.resolve_collection_dir
        resolve_armory = scan_module.resolve_armory_dir

        def collection(root: Path, section: str) -> Path:
            walked.append(section)
            return resolve_collection(root, section)

        def armory(root: Path) -> Path:
            walked.extend(ARMORY_FOLDER_NAMES)
            return resolve_armory(root)

        monkeypatch.setattr(scan_module, "resolve_collection_dir", collection)
        monkeypatch.setattr(scan_module, "resolve_armory_dir", armory)
        db = SessionLocal()
        try:
            # Scoped to a folder that is not there, so the scan resolves every
            # collection and then touches nothing.
            scan_library(str(library), tmp, db, scope_path="maps/Nothing Here")
        finally:
            db.close()

        assert set(walked) >= {"books", "maps", *ARMORY_FOLDER_NAMES}
        for name in walked:
            assert is_relevant(f"{name}/Shelf/file.pdf", False, CREATED), name


class TestArmoryScans:
    def test_a_change_in_one_armory_system_scans_that_system(self):
        changes = [
            Change("armory/W40K/Codexes/a.pdf", False, CREATED),
            Change("armory/W40K/Factions/Necrons/b.pdf", False, DELETED),
        ]
        assert plan_scan(changes, _exists) == "armory/W40K"
        assert plan_scan([Change("Armoury/W40K/a.pdf", False, CREATED)], _exists) == (
            "Armoury/W40K"
        )

    def test_an_armory_folder_change_scans_everything(self):
        """Armory folders are systems too: only a full scan renames or prunes one."""
        assert plan_scan([Change("armory/W40K/Factions", True, MOVED)], _exists) is None
        assert plan_scan([Change("armoury/Old Game", True, DELETED)], _exists) is None
        assert plan_scan([Change("armory/New Game", True, CREATED)], _exists) is None

    def test_a_move_between_books_and_the_armory_scans_everything(self):
        changes = [
            Change("books/Game/a.pdf", False, DELETED),
            Change("armory/Game/a.pdf", False, CREATED),
        ]
        assert plan_scan(changes, _exists) is None

    @pytest.mark.parametrize("folder", ["armory", "Armoury"])
    def test_a_book_added_to_the_armory_is_indexed(self, lib, folder):
        """From the watcher's event through the scoped scan to a wargame book."""
        tmp, library = lib
        system = f"Game {uuid.uuid4().hex[:8]}"
        pdf = library / folder / system / "Core" / "rules.pdf"
        pdf.parent.mkdir(parents=True)
        pdf.write_bytes(b"%PDF-1.4 " + uuid.uuid4().bytes)

        scopes: list = []

        def scan(scope):
            scopes.append(scope)
            db = SessionLocal()
            try:
                scan_library(str(library), tmp, db, scope_path=scope)
            finally:
                db.close()

        watcher = LibraryWatcher(
            str(library),
            polling=False,
            poll_interval=1,
            delay=0.01,
            scan=scan,
            busy=lambda: False,
            observer_factory=lambda polling, interval: _NoObserver(),
        )
        watcher.handle(FileCreatedEvent(str(pdf)))
        assert watcher.run_pending() == f"{folder}/{system}"
        assert scopes == [f"{folder}/{system}"]

        db = SessionLocal()
        try:
            book = db.query(Book).filter_by(filepath=str(pdf)).one()
            assert book.game_system.name == system
            assert book.game_system.game_type == GAME_TYPE_WARGAME
        finally:
            db.close()

    def test_the_watcher_scope_resolves_to_the_armory(self, lib):
        _tmp, library = lib
        (library / "Armoury" / "Game").mkdir(parents=True)
        section, target = resolve_scope(str(library), "Armoury/Game")
        assert section == ARMORY_SECTION
        assert target == library / "Armoury" / "Game"

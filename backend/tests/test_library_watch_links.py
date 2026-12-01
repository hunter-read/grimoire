"""The library watcher and linked folders (issue #978).

Native observers (inotify, FSEvents) do not descend into a linked folder, so the
watcher watches each link's target on its own and puts the events it reports
back under the link. Polling does follow links, so there the job is the
opposite: never go round a link that loops.
"""
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from watchdog.events import DirCreatedEvent, FileCreatedEvent

from backend.library_watch.changes import CREATED
from backend.library_watch.watcher import LibraryWatcher, _make_observer


class FakeObserver:
    def __init__(self, fail_on: str = "") -> None:
        self.fail_on = fail_on
        self.scheduled: list[tuple[str, bool]] = []
        self.alive = False

    def schedule(self, handler, path, recursive=False, event_filter=None):
        if self.fail_on and path == self.fail_on:
            raise OSError(28, "No space left on device")
        self.scheduled.append((path, recursive))

    def start(self):
        self.alive = True

    def stop(self):
        self.alive = False

    def join(self, timeout=None):
        pass

    def is_alive(self):
        return self.alive


@pytest.fixture
def area():
    tmp = Path(tempfile.mkdtemp())
    library = tmp / "library"
    elsewhere = tmp / "elsewhere"
    (library / "books" / "Sys").mkdir(parents=True)
    (elsewhere / "inner").mkdir(parents=True)
    yield library, elsewhere
    shutil.rmtree(tmp, ignore_errors=True)


def _watcher(library: Path, observer: FakeObserver, *, polling: bool = False) -> LibraryWatcher:
    return LibraryWatcher(
        str(library),
        polling=polling,
        poll_interval=1,
        delay=0.05,
        scan=lambda scope: None,
        busy=lambda: False,
        observer_factory=lambda p, i: observer,
    )


class TestLinkedFoldersAreWatched:
    def test_each_link_target_gets_its_own_watch(self, area):
        library, elsewhere = area
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        observer = FakeObserver()
        watcher = _watcher(library, observer)
        watcher.start()
        try:
            assert observer.scheduled == [
                (str(library), True),
                (os.path.realpath(elsewhere), True),
            ]
        finally:
            watcher.stop()

    def test_a_link_inside_the_library_needs_no_extra_watch(self, area):
        library, _ = area
        (library / "books" / "Alias").symlink_to(library / "books" / "Sys")
        observer = FakeObserver()
        watcher = _watcher(library, observer)
        watcher.start()
        try:
            assert observer.scheduled == [(str(library), True)]
        finally:
            watcher.stop()

    def test_polling_needs_no_extra_watch(self, area):
        library, elsewhere = area
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        observer = FakeObserver()
        watcher = _watcher(library, observer, polling=True)
        watcher.start()
        try:
            assert observer.scheduled == [(str(library), True)]
        finally:
            watcher.stop()

    def test_a_watch_that_cannot_start_is_logged_not_fatal(self, area, caplog):
        library, elsewhere = area
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        observer = FakeObserver(fail_on=os.path.realpath(elsewhere))
        watcher = _watcher(library, observer)
        watcher.start()
        try:
            assert observer.scheduled == [(str(library), True)]
            assert "Could not watch the linked folder" in caplog.text
        finally:
            watcher.stop()


class TestEventsComeBackUnderTheLink:
    def test_an_event_at_the_target_is_queued_at_the_link(self, area):
        library, elsewhere = area
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        watcher = _watcher(library, FakeObserver())
        watcher.start()
        try:
            real = os.path.realpath(elsewhere)
            watcher.handle(FileCreatedEvent(os.path.join(real, "inner", "new.pdf")))
            assert [(c.path, c.kind) for c in watcher.queue.take()] == [
                ("books/Sys/Core/inner/new.pdf", CREATED)
            ]
        finally:
            watcher.stop()

    def test_an_event_reported_under_the_link_is_queued_as_is(self, area):
        library, elsewhere = area
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        watcher = _watcher(library, FakeObserver())
        watcher.handle(FileCreatedEvent(str(library / "books" / "Sys" / "Core" / "a.pdf")))
        assert [c.path for c in watcher.queue.take()] == ["books/Sys/Core/a.pdf"]

    def test_an_event_from_nowhere_known_is_dropped(self, area):
        library, elsewhere = area
        watcher = _watcher(library, FakeObserver())
        watcher.handle(FileCreatedEvent(str(elsewhere / "stray.pdf")))
        assert len(watcher.queue) == 0


class TestALinkMadeWhileWatching:
    def test_is_watched_from_then_on(self, area):
        library, elsewhere = area
        observer = FakeObserver()
        watcher = _watcher(library, observer)
        watcher.start()
        try:
            link = library / "books" / "Sys" / "Core"
            link.symlink_to(elsewhere)
            # inotify reports a new link as a file: the link itself is not a folder.
            watcher.handle(FileCreatedEvent(str(link)))
            assert (os.path.realpath(elsewhere), True) in observer.scheduled
            # Reported again (a move onto it, say): still one watch.
            watcher.handle(DirCreatedEvent(str(link)))
            assert observer.scheduled.count((os.path.realpath(elsewhere), True)) == 1
        finally:
            watcher.stop()

    def test_a_plain_new_folder_adds_no_watch(self, area):
        library, _ = area
        observer = FakeObserver()
        watcher = _watcher(library, observer)
        watcher.start()
        try:
            (library / "books" / "New").mkdir()
            watcher.handle(DirCreatedEvent(str(library / "books" / "New")))
            assert observer.scheduled == [(str(library), True)]
        finally:
            watcher.stop()


class TestPollingDoesNotLoop:
    def test_the_polling_observer_lists_folders_loop_safe(self, area):
        library, _ = area
        (library / "books" / "Sys" / "loop").symlink_to(library)
        observer = _make_observer(True, 0.1)
        try:
            observer.schedule(object(), str(library), recursive=True)
            emitter = next(iter(observer.emitters))
            snapshot = emitter._take_snapshot()
        finally:
            observer.unschedule_all()
        assert all("/loop/" not in p for p in snapshot.paths)
        assert str(library / "books" / "Sys" / "loop") not in snapshot.paths


class TestReviewFollowUps:
    def test_a_link_to_above_the_library_made_while_watching_is_not_watched(self, area):
        library, _ = area
        observer = FakeObserver()
        watcher = _watcher(library, observer)
        watcher.start()
        try:
            link = library / "books" / "Sys" / "up"
            link.symlink_to(library.parent)
            watcher.handle(FileCreatedEvent(str(link)))
            assert observer.scheduled == [(str(library), True)]
        finally:
            watcher.stop()

    def test_ignore_rules_above_a_link_apply_to_its_target_events(self, area):
        library, elsewhere = area
        (library / "books" / ".grimoireignore").write_text("*.tmp\n")
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        watcher = _watcher(library, FakeObserver())
        watcher.start()
        try:
            real = os.path.realpath(elsewhere)
            watcher.handle(FileCreatedEvent(os.path.join(real, "scratch.tmp")))
            watcher.handle(FileCreatedEvent(os.path.join(real, "keep.pdf")))
            assert [c.path for c in watcher.queue.take()] == ["books/Sys/Core/keep.pdf"]
        finally:
            watcher.stop()

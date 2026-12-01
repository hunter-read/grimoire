"""Symbolic links in the library (issue #978).

The library may be assembled from links to folders kept elsewhere. These tests
defend the two halves of that: everything that *reads* follows a link (the walk,
the scan, scoped rescans, ignore rules), and a link that leads back into the
folders the walk is in never sends it round forever.
"""
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest

from backend import library_links
from backend.config import SessionLocal
from backend.indexer import scan_library
from backend.indexer.metadata import resolve_scope
from backend.library_ignore import IGNORE_FILENAME, IgnoreMatcher
from backend.models import Book, GenericMap


@pytest.fixture
def area():
    """A temporary folder holding a ``library`` and an ``elsewhere`` beside it."""
    tmp = tempfile.mkdtemp()
    library = Path(tmp) / "library"
    elsewhere = Path(tmp) / "elsewhere"
    library.mkdir()
    elsewhere.mkdir()
    yield Path(tmp), library, elsewhere
    shutil.rmtree(tmp, ignore_errors=True)


def _walked(top: Path) -> dict[str, tuple[list[str], list[str]]]:
    return {
        os.path.relpath(root, top): (sorted(dirs), sorted(files))
        for root, dirs, files in library_links.walk(top)
    }


def _pdf(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique bytes: a hash another test's book has would read as a move.
    path.write_bytes(b"%PDF-1.4 " + uuid.uuid4().bytes)
    return path


def _scan(tmp: Path, library: Path, **kw) -> dict:
    db = SessionLocal()
    try:
        return scan_library(str(library), str(tmp), db, **kw)
    finally:
        db.close()


def _book_paths(prefix: Path) -> set[str]:
    db = SessionLocal()
    try:
        rows = db.query(Book.filepath).filter(Book.filepath.like(f"{prefix}%")).all()
        return {r[0] for r in rows}
    finally:
        db.close()


# ---------------------------------------------------------------------------
# walk
# ---------------------------------------------------------------------------


class TestWalk:
    def test_lists_like_os_walk_without_links(self, area):
        _, library, _ = area
        (library / "a" / "b").mkdir(parents=True)
        (library / "a" / "one.pdf").write_bytes(b"x")
        (library / "a" / "b" / "two.pdf").write_bytes(b"x")
        expected = {
            os.path.relpath(root, library): (sorted(dirs), sorted(files))
            for root, dirs, files in os.walk(library)
        }
        assert _walked(library) == expected

    def test_follows_a_link_out_of_the_library(self, area):
        _, library, elsewhere = area
        (elsewhere / "Core").mkdir()
        (elsewhere / "Core" / "rules.pdf").write_bytes(b"x")
        (library / "Pathfinder").symlink_to(elsewhere)
        walked = _walked(library)
        assert walked["Pathfinder/Core"] == ([], ["rules.pdf"])

    def test_skips_a_link_to_a_folder_above_it(self, area, caplog):
        _, library, _ = area
        (library / "sys").mkdir()
        (library / "sys" / "loop").symlink_to(library)
        (library / "sys" / "self").symlink_to(library / "sys")
        walked = _walked(library)
        assert walked["."] == (["sys"], [])
        assert walked["sys"] == ([], [])
        assert "leads back to a folder above it" in caplog.text

    def test_skips_a_link_to_an_ancestor_of_where_it_started(self, area):
        tmp, library, _ = area
        (library / "books").mkdir()
        (library / "books" / "up").symlink_to(tmp)
        assert _walked(library / "books") == {".": ([], [])}

    def test_two_folders_linking_to_each_other_end(self, area):
        _, library, elsewhere = area
        (elsewhere / "a").mkdir()
        (elsewhere / "b").mkdir()
        (elsewhere / "a" / "to-b").symlink_to(elsewhere / "b")
        (elsewhere / "b" / "to-a").symlink_to(elsewhere / "a")
        (library / "start").symlink_to(elsewhere / "a")
        walked = _walked(library)
        # a -> b -> (a is on the way down: stop)
        assert walked["start/to-b"] == ([], [])
        assert "start/to-b/to-a" not in walked

    def test_a_link_elsewhere_in_the_library_is_followed(self, area):
        _, library, _ = area
        (library / "real").mkdir()
        (library / "real" / "a.pdf").write_bytes(b"x")
        (library / "alias").symlink_to(library / "real")
        walked = _walked(library)
        assert walked["alias"] == ([], ["a.pdf"])
        assert walked["real"] == ([], ["a.pdf"])

    def test_a_broken_link_is_listed_with_the_files(self, area):
        _, library, _ = area
        (library / "gone").symlink_to(library / "nowhere")
        assert _walked(library) == {".": ([], ["gone"])}

    def test_the_caller_prunes_and_orders_dirs(self, area):
        _, library, _ = area
        for name in ("c", "a", "b"):
            (library / name).mkdir()
        seen = []
        for root, dirs, _files in library_links.walk(library):
            if root == str(library):
                dirs[:] = sorted(d for d in dirs if d != "b")
            seen.append(os.path.relpath(root, library))
        assert seen == [".", "a", "c"]

    def test_an_unreadable_start_yields_nothing(self, area):
        _, library, _ = area
        assert list(library_links.walk(library / "missing")) == []


# ---------------------------------------------------------------------------
# linked_dirs, first_link, contained, loop_safe_scandir
# ---------------------------------------------------------------------------


class TestLinkedDirs:
    def test_lists_each_link_once_with_its_target(self, area):
        _, library, elsewhere = area
        (elsewhere / "inner").mkdir()
        (library / "books" / "A").mkdir(parents=True)
        (library / "books" / "A" / "Core").symlink_to(elsewhere)
        (library / "books" / "B").symlink_to(elsewhere)
        nested = elsewhere / "nested-target"
        nested.mkdir()
        (elsewhere / "inner" / "deeper").symlink_to(nested)
        found = library_links.linked_dirs(library)
        targets = [t for _, t in found]
        assert sorted(targets) == sorted({os.path.realpath(elsewhere), os.path.realpath(nested)})
        assert len(found) == 2

    def test_skips_hidden_folders(self, area):
        _, library, elsewhere = area
        (library / ".hidden").mkdir()
        (library / ".hidden" / "link").symlink_to(elsewhere)
        assert library_links.linked_dirs(library) == []


class TestFirstLink:
    def test_none_without_a_link(self, area):
        _, library, _ = area
        (library / "a" / "b").mkdir(parents=True)
        assert library_links.first_link(library / "a" / "b", library) is None

    def test_finds_the_link_itself_and_below_it(self, area):
        _, library, elsewhere = area
        (library / "a").mkdir()
        (library / "a" / "link").symlink_to(elsewhere)
        link = str(library / "a" / "link")
        assert library_links.first_link(library / "a" / "link", library) == link
        assert library_links.first_link(library / "a" / "link" / "x" / "y.pdf", library) == link

    def test_ignores_a_linked_root_and_paths_outside_it(self, area):
        tmp, library, elsewhere = area
        alias = tmp / "alias"
        alias.symlink_to(library)
        (library / "a").mkdir()
        assert library_links.first_link(alias / "a", alias) is None
        assert library_links.first_link(alias, alias) is None
        assert library_links.first_link(elsewhere, library) is None


class TestContained:
    def test_a_link_out_of_the_library_is_inside_it(self, area):
        _, library, elsewhere = area
        (library / "books").mkdir()
        (library / "books" / "linked").symlink_to(elsewhere)
        assert library_links.contained(library / "books" / "linked" / "x.pdf", library)
        assert library_links.contained("books/linked/x.pdf", library)

    def test_parent_segments_after_a_link_are_refused(self, area):
        _, library, elsewhere = area
        (elsewhere / "deep").mkdir()
        (library / "books").mkdir()
        (library / "books" / "linked").symlink_to(elsewhere / "deep")
        # On paper this is books/; on disk it is elsewhere/.
        assert not library_links.contained("books/linked/../x", library)

    def test_a_path_outside_is_refused(self, area):
        _, library, elsewhere = area
        assert not library_links.contained(elsewhere / "x.pdf", library)
        assert not library_links.contained("../elsewhere/x.pdf", library)

    def test_a_resolved_spelling_of_a_linked_root_is_inside(self, area):
        tmp, library, _ = area
        alias = tmp / "alias"
        alias.symlink_to(library)
        assert library_links.contained(library / "books" / "x.pdf", alias)


class TestLoopSafeScandir:
    def test_drops_only_links_that_lead_above(self, area):
        _, library, elsewhere = area
        (library / "sys").mkdir()
        (library / "sys" / "up").symlink_to(library)
        (library / "sys" / "self").symlink_to(library / "sys")
        (library / "sys" / "out").symlink_to(elsewhere)
        (library / "sys" / "file.pdf").write_bytes(b"x")
        (library / "sys" / "broken").symlink_to(library / "nowhere")
        names = sorted(e.name for e in library_links.loop_safe_scandir(str(library / "sys")))
        assert names == ["broken", "file.pdf", "out"]

    def test_lists_a_folder_without_links_unchanged(self, area):
        _, library, _ = area
        (library / "a").mkdir()
        assert [e.name for e in library_links.loop_safe_scandir(str(library))] == ["a"]


# ---------------------------------------------------------------------------
# The scan, scoped rescans and ignore rules
# ---------------------------------------------------------------------------


class TestScan:
    def test_indexes_books_in_a_linked_category_folder(self, area):
        tmp, library, elsewhere = area
        name = f"Sys {uuid.uuid4().hex[:8]}"
        _pdf(library / "books" / name / "Core" / "core.pdf")
        _pdf(elsewhere / "adv.pdf")
        (library / "books" / name / "Adventures").symlink_to(elsewhere)
        _scan(tmp, library)
        assert _book_paths(library) == {
            str(library / "books" / name / "Core" / "core.pdf"),
            str(library / "books" / name / "Adventures" / "adv.pdf"),
        }

    def test_indexes_a_linked_system_folder(self, area):
        tmp, library, elsewhere = area
        name = f"Sys {uuid.uuid4().hex[:8]}"
        _pdf(elsewhere / "Core" / "core.pdf")
        (library / "books").mkdir()
        (library / "books" / name).symlink_to(elsewhere)
        _scan(tmp, library)
        assert _book_paths(library) == {str(library / "books" / name / "Core" / "core.pdf")}

    def test_a_loop_does_not_hang_the_scan(self, area):
        tmp, library, _ = area
        name = f"Sys {uuid.uuid4().hex[:8]}"
        _pdf(library / "books" / name / "Core" / "core.pdf")
        (library / "books" / name / "Core" / "again").symlink_to(library / "books")
        _scan(tmp, library)
        assert _book_paths(library) == {str(library / "books" / name / "Core" / "core.pdf")}

    def test_maps_in_a_linked_folder_are_indexed(self, area, monkeypatch):
        tmp, library, elsewhere = area
        monkeypatch.setattr("backend.indexer.generate_thumbnail", lambda *a, **k: False)
        (elsewhere / f"cave-{uuid.uuid4().hex[:8]}.png").write_bytes(
            b"\x89PNG\r\n\x1a\n" + uuid.uuid4().bytes
        )
        (library / "maps").mkdir()
        (library / "maps" / "Linked").symlink_to(elsewhere)
        _scan(tmp, library)
        db = SessionLocal()
        try:
            rows = (
                db.query(GenericMap.filepath)
                .filter(GenericMap.filepath.like(f"{library}%"))
                .all()
            )
        finally:
            db.close()
        assert [os.path.dirname(r[0]) for r in rows] == [str(library / "maps" / "Linked")]

    def test_a_scope_inside_a_linked_folder_is_allowed(self, area):
        _, library, elsewhere = area
        (library / "books" / "Sys").mkdir(parents=True)
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        section, target = resolve_scope(str(library), "books/Sys/Core")
        assert (section, target) == ("books", library / "books" / "Sys" / "Core")

    def test_a_scope_climbing_out_through_a_link_is_refused(self, area):
        _, library, elsewhere = area
        (elsewhere / "deep").mkdir()
        (library / "books" / "Sys").mkdir(parents=True)
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere / "deep")
        with pytest.raises(ValueError):
            resolve_scope(str(library), "books/Sys/Core/../../..")


class TestIgnoreRulesThroughALink:
    def test_rules_above_a_link_apply_inside_it(self, area):
        _, library, elsewhere = area
        (library / "books" / "Sys").mkdir(parents=True)
        (library / "books" / IGNORE_FILENAME).write_text("*.tmp\n")
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        m = IgnoreMatcher(str(library))
        assert m.is_ignored(str(library / "books" / "Sys" / "Core" / "x.tmp"), is_dir=False)
        assert not m.is_ignored(str(library / "books" / "Sys" / "Core" / "x.pdf"), is_dir=False)

    def test_rules_inside_the_linked_folder_apply_too(self, area):
        _, library, elsewhere = area
        (library / "books" / "Sys").mkdir(parents=True)
        (elsewhere / IGNORE_FILENAME).write_text("Drafts/\n")
        (library / "books" / "Sys" / "Core").symlink_to(elsewhere)
        m = IgnoreMatcher(str(library))
        drafts = library / "books" / "Sys" / "Core" / "Drafts"
        assert m.is_ignored(str(drafts), is_dir=True)

    def test_a_scan_skips_ignored_books_in_a_linked_folder(self, area):
        tmp, library, elsewhere = area
        name = f"Sys {uuid.uuid4().hex[:8]}"
        _pdf(elsewhere / "keep.pdf")
        _pdf(elsewhere / "Drafts" / "draft.pdf")
        (library / "books" / name).mkdir(parents=True)
        (library / "books" / IGNORE_FILENAME).write_text("Drafts/\n")
        (library / "books" / name / "Core").symlink_to(elsewhere)
        _scan(tmp, library)
        assert _book_paths(library) == {str(library / "books" / name / "Core" / "keep.pdf")}


class TestLoopsReview:
    def test_polling_catches_two_folders_linking_to_each_other(self, area):
        _, library, elsewhere = area
        (elsewhere / "a").mkdir()
        (elsewhere / "b").mkdir()
        (elsewhere / "a" / "to-b").symlink_to(elsewhere / "b")
        (elsewhere / "b" / "to-a").symlink_to(elsewhere / "a")
        (library / "start").symlink_to(elsewhere / "a")
        # Listing start/to-b: its to-a leads back to start's own target.
        names = [e.name for e in library_links.loop_safe_scandir(str(library / "start" / "to-b"))]
        assert names == []

    def test_leads_back_is_false_for_a_plain_folder_or_an_outward_link(self, area):
        _, library, elsewhere = area
        (library / "real").mkdir()
        (library / "out").symlink_to(elsewhere)
        assert library_links.leads_back(library / "real") is False
        assert library_links.leads_back(library / "out") is False

    def test_link_inside_finds_a_nested_link_without_following_it(self, area):
        _, library, elsewhere = area
        (library / "a" / "b").mkdir(parents=True)
        assert library_links.link_inside(library / "a") is None
        (library / "a" / "b" / "out").symlink_to(elsewhere)
        assert library_links.link_inside(library / "a") == str(library / "a" / "b" / "out")
        assert library_links.link_inside(library / "missing") is None

    def test_first_link_finds_the_root_under_another_spelling(self, area):
        tmp, library, elsewhere = area
        alias = tmp / "alias"
        alias.symlink_to(library)
        (library / "books").mkdir()
        (library / "books" / "out").symlink_to(elsewhere)
        got = library_links.first_link(alias / "books" / "out" / "x.pdf", library)
        assert got == str(alias / "books" / "out")
        assert library_links.first_link(alias / "books", library) is None
        assert library_links.first_link(elsewhere / "x.pdf", library) is None

    def test_a_container_holding_a_link_to_itself_registers_once(self, area):
        tmp, library, _ = area
        name = f"Family {uuid.uuid4().hex[:8]}"
        container = library / "books" / name
        _pdf(container / "Child" / "core" / "core.pdf")
        (container / ".parent-system-container").touch()
        (container / "again").symlink_to(container)
        _scan(tmp, library)
        assert _book_paths(library) == {str(container / "Child" / "core" / "core.pdf")}

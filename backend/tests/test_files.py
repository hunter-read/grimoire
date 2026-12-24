"""Tests for admin-only library file management (issue #302).

The behaviours worth defending here are the ones whose failure is silent: a move
that quietly orphans a book's tags looks identical to a successful move until the
user goes looking for the metadata weeks later. So the relink assertions check
the record *id* survives and the attached rows still resolve, not merely that the
endpoint returned 200.
"""
import json
import os
import shutil
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from backend.auth import create_token
from backend.config import SessionLocal, LIBRARY_PATH
from backend.tests._postgres import search_book_ids
from backend.models import Book, GenericMap, Token
from backend.indexer.categories import prettify_collection_name
from backend.services import library_fs as fs
from backend.services import tag_service

from .conftest import make_book, make_game_system, make_map, make_token


LIB = LIBRARY_PATH


@pytest.fixture
def library_tree():
    """A small on-disk library, torn down after each test.

    Uses a unique root per test so the session-scoped DB and the shared library
    directory cannot leak state between cases.
    """
    stamp = str(uuid.uuid4())[:8]
    made = []
    for rel in (
        f"books/System-{stamp}/core",
        f"books/System-{stamp}/adventures",
        f"maps/Battlemaps-{stamp}",
    ):
        path = os.path.join(LIB, rel)
        os.makedirs(path, exist_ok=True)
        made.append(path)
    yield stamp
    for top in (f"books/System-{stamp}", f"maps/Battlemaps-{stamp}"):
        shutil.rmtree(os.path.join(LIB, top), ignore_errors=True)


def _write(rel: str, content: bytes = b"grimoire-test-fixture") -> str:
    """Create a fixture file.

    Deliberately *not* PDF-shaped by default. These tests exercise path and
    record handling, not rendering — but a file starting with ``%PDF`` can be
    picked up by a background indexer worker from another test, which then races
    this fixture's teardown and dies on a file that has already been removed.
    Opaque bytes keep the two from ever meeting.
    """
    path = os.path.join(LIB, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return path


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------


class TestSafeJoin:
    def test_rejects_parent_traversal(self):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.safe_join("books/../../etc/passwd")
        assert exc.value.code == "forbidden"

    def test_rejects_absolute_escape(self):
        with pytest.raises(fs.LibraryFSError):
            fs.safe_join("/etc/passwd")

    def test_rejects_empty(self):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.safe_join("")
        assert exc.value.code == "invalid"

    def test_empty_path_names_the_library_root(self):
        # The empty path is how the browse API represents the root, so this is
        # reached by asking to write *there* — not by sending junk. The message
        # has to say which folder to pick instead, or the user is left looking
        # at a perfectly good file wondering what is wrong with it.
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.safe_join("")
        assert "library root" in str(exc.value)
        assert "books/" in str(exc.value)

    def test_rejects_null_byte(self):
        with pytest.raises(fs.LibraryFSError):
            fs.safe_join("books/x\x00y")

    def test_accepts_inside_library(self, library_tree):
        result = fs.safe_join(f"books/System-{library_tree}/core")
        assert str(result).startswith(str(fs.library_root()))

    def test_must_exist_raises_not_found(self):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.safe_join("books/nope-does-not-exist", must_exist=True)
        assert exc.value.code == "not_found"

    @pytest.mark.parametrize("must_exist", [True, False])
    def test_a_name_longer_than_any_filesystem_allows_is_invalid(self, must_exist):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.safe_join("books/" + "é" * 300, must_exist=must_exist)
        assert exc.value.code == "invalid"
        assert "255 bytes" in exc.value.message
        # 255 bytes exactly is a legal name.
        assert fs.safe_join("books/" + "a" * 255).name == "a" * 255

    def test_a_path_the_filesystem_cannot_look_up_is_invalid(self, monkeypatch):
        import errno
        from pathlib import Path

        def too_long(self, *args, **kwargs):
            raise OSError(errno.ENAMETOOLONG, "File name too long")

        monkeypatch.setattr(Path, "exists", too_long)
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.safe_join("books/a/b/c", must_exist=True)
        assert exc.value.code == "invalid"

    def test_browse_and_naming_answer_an_over_long_name_with_a_client_error(
        self, client, admin_headers
    ):
        long_path = "books/" + "é" * 300
        resp = client.get("/api/files/browse", params={"path": long_path}, headers=admin_headers)
        assert resp.status_code == 400
        resp = client.put(
            "/api/naming/folders",
            json={"path": long_path, "pattern": "{title}"},
            headers=admin_headers,
        )
        assert resp.status_code == 404

    def test_backslashes_normalised(self, library_tree):
        result = fs.safe_join(f"books\\System-{library_tree}\\core")
        assert result.name == "core"

    def test_interior_parent_segment_collapses_to_sibling(self, library_tree):
        result = fs.safe_join(f"books/System-{library_tree}/core/../adventures")
        assert result == fs.library_root() / f"books/System-{library_tree}/adventures"

    def test_missing_destination_is_returned_for_creation(self, library_tree):
        result = fs.safe_join(f"books/System-{library_tree}/core/new/../fresh.pdf")
        assert result == fs.library_root() / f"books/System-{library_tree}/core/fresh.pdf"

    def test_linked_folder_keeps_its_library_spelling(self, library_tree):
        base = f"books/System-{library_tree}"
        os.makedirs(os.path.join(LIB, base, "core/inner/deeper"))
        os.symlink(os.path.join(LIB, base, "core/inner/deeper"), os.path.join(LIB, base, "hop"))
        result = fs.safe_join(f"{base}/hop/x.pdf")
        assert result == fs.library_root() / base / "hop" / "x.pdf"

    def test_parent_segments_after_a_linked_folder_must_agree_with_disk(self, library_tree):
        """``..`` after a linked folder is refused when it would name two places.

        On disk the ``..`` steps out of the link's *target*; written down it
        steps out of the link. The returned path is only ever the location the
        containment check approved.
        """
        base = f"books/System-{library_tree}"
        os.makedirs(os.path.join(LIB, base, "core/inner/deeper"))
        os.symlink(os.path.join(LIB, base, "core/inner/deeper"), os.path.join(LIB, base, "hop"))
        for rel in (f"{base}/hop/../../../../x", f"{base}/hop/../x"):
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.safe_join(rel)
            assert exc.value.code == "forbidden"

    def test_linked_folder_with_parent_segments_is_not_created(self, library_tree):
        base = f"books/System-{library_tree}"
        os.makedirs(os.path.join(LIB, base, "core/inner/deeper"))
        os.symlink(os.path.join(LIB, base, "core/inner/deeper"), os.path.join(LIB, base, "hop"))
        with pytest.raises(fs.LibraryFSError):
            fs.create_folder(f"{base}/hop/../../../..", f"made-{library_tree}")
        assert not os.path.exists(os.path.join(os.path.dirname(LIB), f"made-{library_tree}"))
        assert not os.path.exists(os.path.join(LIB, "books", f"made-{library_tree}"))

    def test_linked_library_root_keeps_its_configured_spelling(self, monkeypatch, tmp_path):
        real = tmp_path / "real"
        (real / "books" / "System").mkdir(parents=True)
        linked = tmp_path / "linked"
        linked.symlink_to(real)
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(linked))
        assert fs.safe_join("books/System") == linked / "books" / "System"
        assert fs.safe_join("books/System/../System/new.pdf") == linked / "books/System/new.pdf"


class TestCollectionOf:
    def test_identifies_books(self, library_tree):
        path = fs.safe_join(f"books/System-{library_tree}/core")
        assert fs.collection_of(path) == "books"

    def test_identifies_maps(self, library_tree):
        path = fs.safe_join(f"maps/Battlemaps-{library_tree}")
        assert fs.collection_of(path) == "maps"

    def test_root_has_no_collection(self):
        assert fs.collection_of(fs.library_root()) is None


# ---------------------------------------------------------------------------
# Moving files — the metadata-preserving relink
# ---------------------------------------------------------------------------


class TestMovePreservesMetadata:
    def test_move_keeps_record_id_and_tags(self, library_tree):
        """The core guarantee: a moved book is the *same row*, tags intact."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/bestiary.pdf")
        book = make_book(
            system.id,
            filename="bestiary.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/bestiary.pdf",
        )
        db = SessionLocal()
        tag_service.set_resource_tags(db, "book", book.id, ["monsters"])
        db.commit()
        db.close()

        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/bestiary.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()

        assert result.count == 1
        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        assert refreshed is not None, "record id must survive the move"
        assert refreshed.filepath.endswith("adventures/bestiary.pdf")
        assert refreshed.filename == "bestiary.pdf"
        assert "adventures" in refreshed.relative_path
        tags = tag_service.display_tags_for_resource(db, "book", book.id)
        db.close()
        assert "monsters" in tags, "tags must follow the book"
        assert os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/adventures/bestiary.pdf")
        )
        assert not os.path.exists(src)

    def test_move_keeps_search_text(self, library_tree):
        """Issue #503 - a moved book is still found by full-text search.

        Its FTS rows are keyed by the record id the move keeps and the bytes
        are unchanged, so dropping them only left an ``indexed`` book that no
        scan would ever re-read.
        """
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/lexicon.pdf")
        book = make_book(
            system.id,
            filename="lexicon.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/lexicon.pdf",
            indexed=True,
        )
        db = SessionLocal()
        db.execute(
            text(
                "INSERT INTO book_pages (book_id, page_number, content) "
                "VALUES (:bid, 1, 'quixotic thaumaturgy')"
            ),
            {"bid": book.id},
        )
        db.commit()
        db.close()

        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/lexicon.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        assert result.count == 1

        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        hits = [(book_id,) for book_id in search_book_ids(db, "thaumaturgy")]
        db.close()
        assert refreshed.indexed is True
        assert [row[0] for row in hits] == [book.id]

    def test_move_recategorises_book(self, library_tree):
        """Category is re-derived from the destination, as a rescan would."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/module.pdf")
        book = make_book(
            system.id,
            filepath=src,
            filename="module.pdf",
            relative_path=f"books/System-{library_tree}/core/module.pdf",
            category="core",
        )
        db = SessionLocal()
        fs.move_paths(
            db, [f"books/System-{library_tree}/core/module.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()

        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        category = refreshed.category
        db.close()
        # "adventures/" maps onto the canonical `adventure` category slug, the
        # same value a rescan would derive for that folder.
        assert category == "adventure"

    def test_move_clears_missing_flag(self, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/found.pdf")
        book = make_book(
            system.id, filepath=src, filename="found.pdf",
            relative_path=f"books/System-{library_tree}/core/found.pdf",
            is_missing=True,
        )
        db = SessionLocal()
        fs.move_paths(
            db, [f"books/System-{library_tree}/core/found.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        db.close()
        # Asserted separately so a missing row reports itself rather than raising
        # an AttributeError on `None.is_missing`.
        assert refreshed is not None, "the moved book's row must still exist"
        assert refreshed.is_missing is False

    def test_move_map_relinks(self, library_tree):
        src = _write(f"maps/Battlemaps-{library_tree}/tavern.png", b"\x89PNG")
        os.makedirs(os.path.join(LIB, f"maps/Battlemaps-{library_tree}/indoor"), exist_ok=True)
        m = make_map(
            filepath=src, filename="tavern.png",
            relative_path=f"maps/Battlemaps-{library_tree}/tavern.png",
        )
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"maps/Battlemaps-{library_tree}/tavern.png"],
            f"maps/Battlemaps-{library_tree}/indoor",
        )
        db.close()
        assert result.count == 1
        db = SessionLocal()
        refreshed = db.query(GenericMap).filter(GenericMap.id == m.id).first()
        assert refreshed.filepath.endswith("indoor/tavern.png")
        db.close()

    def test_move_folder_relinks_contents(self, library_tree):
        """Dragging a whole category must relink every book inside it."""
        system = make_game_system(name=f"System-{library_tree}")
        os.makedirs(os.path.join(LIB, f"books/System-{library_tree}/box"), exist_ok=True)
        src = _write(f"books/System-{library_tree}/box/inner.pdf")
        book = make_book(
            system.id, filepath=src, filename="inner.pdf",
            relative_path=f"books/System-{library_tree}/box/inner.pdf",
        )
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/box"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        assert result.count == 1
        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        db.close()
        assert "adventures/box/inner.pdf" in refreshed.filepath.replace("\\", "/")

    def test_unindexed_file_still_moves(self, library_tree):
        """A loose sidecar has no row to relink, but must still move."""
        _write(f"books/System-{library_tree}/core/notes.txt", b"hi")
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/notes.txt"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        assert result.count == 1
        assert os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/adventures/notes.txt")
        )


class TestMoveConflicts:
    def test_conflict_is_skipped_not_overwritten(self, library_tree):
        _write(f"books/System-{library_tree}/core/dup.pdf", b"original")
        _write(f"books/System-{library_tree}/adventures/dup.pdf", b"existing")
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/dup.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        assert result.count == 0
        assert result.skipped[0]["code"] == "conflict"
        with open(os.path.join(LIB, f"books/System-{library_tree}/adventures/dup.pdf"), "rb") as f:
            assert f.read() == b"existing", "must never overwrite"

    def test_rename_policy_suffixes(self, library_tree):
        _write(f"books/System-{library_tree}/core/dup2.pdf", b"original")
        _write(f"books/System-{library_tree}/adventures/dup2.pdf", b"existing")
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/dup2.pdf"],
            f"books/System-{library_tree}/adventures",
            on_conflict="rename",
        )
        db.close()
        assert result.count == 1
        assert os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/adventures/dup2 (2).pdf")
        )

    def test_folder_into_itself_refused(self, library_tree):
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}"], f"books/System-{library_tree}/core"
        )
        db.close()
        assert result.count == 0
        assert result.skipped[0]["code"] == "invalid"

    def test_move_into_same_folder_is_noop(self, library_tree):
        _write(f"books/System-{library_tree}/core/stay.pdf")
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/stay.pdf"],
            f"books/System-{library_tree}/core",
        )
        db.close()
        assert result.count == 0
        assert result.skipped[0]["code"] == "noop"

    def test_traversal_source_rejected(self, library_tree):
        db = SessionLocal()
        result = fs.move_paths(
            db, ["../../etc/passwd"], f"books/System-{library_tree}/core"
        )
        db.close()
        assert result.count == 0
        assert result.skipped[0]["code"] == "forbidden"


# ---------------------------------------------------------------------------
# Rename
# ---------------------------------------------------------------------------


class TestRename:
    def test_rename_file_keeps_record(self, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/typo.pdf")
        book = make_book(
            system.id, filepath=src, filename="typo.pdf",
            relative_path=f"books/System-{library_tree}/core/typo.pdf",
        )
        db = SessionLocal()
        result = fs.rename_path(db, f"books/System-{library_tree}/core/typo.pdf", "fixed.pdf")
        db.close()
        assert result["records"] == 1
        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        db.close()
        assert refreshed.filename == "fixed.pdf"
        assert refreshed.filepath.endswith("fixed.pdf")

    def test_rename_relinks_a_row_stored_under_a_noncanonical_root(
        self, library_tree, monkeypatch
    ):
        """The row is found by relative path, not by the spelling of the root.

        ``LIBRARY_PATH`` defaults to ``./library``, and the scanner builds
        ``filepath`` by joining onto it verbatim — so rows are stored as
        ``./library/books/…`` while this module's ``Path`` arithmetic yields
        ``library/books/…``. Matching those as strings finds nothing, and the
        rename then succeeds on disk while relinking no rows: the row points at
        a path that no longer exists, and the next scan adds a *second* row
        under a new id, detaching the file's tags, favourites, and variant
        links.

        The suite's own ``LIBRARY_PATH`` is absolute and already canonical, so
        the mismatch cannot arise by accident here — the root is re-spelled with
        a redundant ``/.`` segment to reproduce what the default config does.
        """
        system = make_game_system(name=f"System-{library_tree}")
        rel = f"books/System-{library_tree}/core/typo.pdf"
        _write(rel)
        # Same directory, spelled the way a scanner joining onto a
        # non-canonical LIBRARY_PATH would record it.
        noncanonical = os.path.join(LIB, ".", *rel.split("/"))
        assert noncanonical != str(Path(LIB) / rel), "root must be spelled differently"
        book = make_book(
            system.id, filename="typo.pdf",
            filepath=noncanonical, relative_path=rel,
        )

        db = SessionLocal()
        result = fs.rename_path(db, rel, "fixed.pdf")
        db.close()

        assert result["records"] == 1, "the row must be found despite the root spelling"
        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        db.close()
        assert refreshed is not None, "the row must survive with its id intact"
        assert refreshed.filename == "fixed.pdf"
        assert refreshed.relative_path == f"books/System-{library_tree}/core/fixed.pdf"

    def test_rename_folder_relinks_children(self, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/child.pdf")
        book = make_book(
            system.id, filepath=src, filename="child.pdf",
            relative_path=f"books/System-{library_tree}/core/child.pdf",
        )
        db = SessionLocal()
        fs.rename_path(db, f"books/System-{library_tree}/core", "rulebooks")
        db.close()
        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        db.close()
        assert "rulebooks/child.pdf" in refreshed.filepath.replace("\\", "/")

    def test_rename_rejects_path_separator(self, library_tree):
        _write(f"books/System-{library_tree}/core/a.pdf")
        db = SessionLocal()
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.rename_path(db, f"books/System-{library_tree}/core/a.pdf", "../escape.pdf")
        db.close()
        assert exc.value.code == "invalid"

    def test_rename_conflict_refused(self, library_tree):
        _write(f"books/System-{library_tree}/core/one.pdf")
        _write(f"books/System-{library_tree}/core/two.pdf")
        db = SessionLocal()
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.rename_path(db, f"books/System-{library_tree}/core/one.pdf", "two.pdf")
        db.close()
        assert exc.value.code == "conflict"

    def test_rename_to_same_name_is_noop(self, library_tree):
        _write(f"books/System-{library_tree}/core/same.pdf")
        db = SessionLocal()
        result = fs.rename_path(db, f"books/System-{library_tree}/core/same.pdf", "same.pdf")
        db.close()
        assert result["records"] == 0


# ---------------------------------------------------------------------------
# Folder creation and markers
# ---------------------------------------------------------------------------


class TestCreateFolder:
    def test_creates_plain_folder(self, library_tree):
        result = fs.create_folder(f"books/System-{library_tree}", "supplements")
        assert result["name"] == "supplements"
        assert os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/supplements"))

    def test_writes_container_marker(self, library_tree):
        fs.create_folder("books", f"Family-{library_tree}", container_kind="parent")
        marker = os.path.join(LIB, "books", f"Family-{library_tree}", ".parent-system-container")
        assert os.path.exists(marker), "container marker must be written"
        import shutil

        shutil.rmtree(os.path.join(LIB, "books", f"Family-{library_tree}"), ignore_errors=True)

    def test_writes_nsfw_marker(self, library_tree):
        fs.create_folder(f"books/System-{library_tree}", "mature", nsfw=True)
        assert os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/mature/.nsfw")
        )

    def test_rejects_unknown_container_kind(self, library_tree):
        with pytest.raises(fs.LibraryFSError):
            fs.create_folder(f"books/System-{library_tree}", "x", container_kind="bogus")

    def test_rejects_existing(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.create_folder(f"books/System-{library_tree}", "core")
        assert exc.value.code == "conflict"

    def test_rejects_separator_in_name(self, library_tree):
        with pytest.raises(fs.LibraryFSError):
            fs.create_folder(f"books/System-{library_tree}", "a/b")


class TestThumbnails:
    """A move must carry the thumbnail across, since nothing else regenerates it."""

    def test_thumbnail_follows_the_file(self, library_tree):
        import hashlib

        from backend.config import THUMB_DIR

        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/thumbed.pdf")
        book = make_book(
            system.id, title="Thumbed", filepath=src, filename="thumbed.pdf",
            relative_path=f"books/System-{library_tree}/core/thumbed.pdf",
            has_thumbnail=True,
        )
        # Lay down the thumbnail exactly where the scanner would have put it.
        old_thumb = os.path.join(
            THUMB_DIR, "books",
            f"thumbed_{hashlib.md5(src.encode()).hexdigest()[:8]}.webp",
        )
        os.makedirs(os.path.dirname(old_thumb), exist_ok=True)
        with open(old_thumb, "wb") as f:
            f.write(b"webp")

        db = SessionLocal()
        fs.move_paths(
            db, [f"books/System-{library_tree}/core/thumbed.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()

        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        new_path, still_has = refreshed.filepath, refreshed.has_thumbnail
        db.close()
        new_thumb = os.path.join(
            THUMB_DIR, "books",
            f"thumbed_{hashlib.md5(new_path.encode()).hexdigest()[:8]}.webp",
        )
        assert still_has is True
        assert os.path.exists(new_thumb), "thumbnail must be re-homed under the new key"
        assert not os.path.exists(old_thumb)

    def test_a_title_edited_after_indexing_keeps_its_cover(self, library_tree):
        """Issue #421: the cached file is named from the title *at index time*.

        Editing a book's title does not rename it — the cover route falls back to
        the path hash — so re-homing must resolve the source the same way. Keying
        off the current title names a file that never existed and drops a cover
        that was on disk the whole time.
        """
        import hashlib

        from backend.config import THUMB_DIR

        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/phb.pdf")
        # Indexed as "phb" (from the filename), then retitled in the editor.
        book = make_book(
            system.id, title=f"Retitled Handbook {library_tree}", filepath=src,
            filename="phb.pdf",
            relative_path=f"books/System-{library_tree}/core/phb.pdf",
            has_thumbnail=True,
        )
        old_thumb = os.path.join(
            THUMB_DIR, "books", f"phb_{hashlib.md5(src.encode()).hexdigest()[:8]}.webp",
        )
        os.makedirs(os.path.dirname(old_thumb), exist_ok=True)
        with open(old_thumb, "wb") as f:
            f.write(b"webp")

        db = SessionLocal()
        fs.move_paths(
            db, [f"books/System-{library_tree}/core/phb.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()

        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        new_path, still_has = refreshed.filepath, refreshed.has_thumbnail
        db.close()
        # Re-homed under the slug it actually had, which is what the cover
        # route's glob finds — not under a slug of the edited title.
        new_thumb = os.path.join(
            THUMB_DIR, "books", f"phb_{hashlib.md5(new_path.encode()).hexdigest()[:8]}.webp",
        )
        assert still_has is True, "a retitled book must not lose its cover on a move"
        assert os.path.exists(new_thumb)
        assert not os.path.exists(old_thumb)
        os.unlink(new_thumb)

    def test_a_retitled_book_keeps_its_cover_across_a_rename(self, library_tree):
        """The reported reproduction (issue #421): rename, not move. Both land in
        ``_fix_caches``, but rename is the path four-of-sixteen files hit."""
        import hashlib

        from backend.config import THUMB_DIR

        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/xanathar.pdf")
        book = make_book(
            system.id, title=f"Retitled Guide {library_tree}", filepath=src,
            filename="xanathar.pdf",
            relative_path=f"books/System-{library_tree}/core/xanathar.pdf",
            has_thumbnail=True,
        )
        old_thumb = os.path.join(
            THUMB_DIR, "books", f"xanathar_{hashlib.md5(src.encode()).hexdigest()[:8]}.webp",
        )
        os.makedirs(os.path.dirname(old_thumb), exist_ok=True)
        with open(old_thumb, "wb") as f:
            f.write(b"webp")

        db = SessionLocal()
        fs.rename_path(
            db, f"books/System-{library_tree}/core/xanathar.pdf", "xge.pdf",
        )
        db.close()

        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book.id).first()
        new_path, still_has = refreshed.filepath, refreshed.has_thumbnail
        db.close()
        new_thumb = os.path.join(
            THUMB_DIR, "books",
            f"xanathar_{hashlib.md5(new_path.encode()).hexdigest()[:8]}.webp",
        )
        assert still_has is True, "has_thumbnail must survive a rename after a retitle"
        assert os.path.exists(new_thumb)
        assert not os.path.exists(old_thumb)
        os.unlink(new_thumb)

    def test_a_retitled_book_strands_no_thumbnail_on_delete(self, library_tree):
        """Issue #421, the delete half: the composed name misses the real file
        and the resulting ENOENT is indistinguishable from an already-deleted
        one, so the cover would be left under DATA_PATH with its row gone and
        nothing able to find it again."""
        import hashlib

        from backend.config import THUMB_DIR

        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/dmg.pdf")
        make_book(
            system.id, title=f"Retitled Masters Guide {library_tree}", filepath=src,
            filename="dmg.pdf",
            relative_path=f"books/System-{library_tree}/core/dmg.pdf",
            has_thumbnail=True,
        )
        thumb = os.path.join(
            THUMB_DIR, "books", f"dmg_{hashlib.md5(src.encode()).hexdigest()[:8]}.webp",
        )
        os.makedirs(os.path.dirname(thumb), exist_ok=True)
        with open(thumb, "wb") as f:
            f.write(b"webp")

        db = SessionLocal()
        try:
            fs.delete_path(db, f"books/System-{library_tree}/core/dmg.pdf")
        finally:
            db.close()

        assert not os.path.exists(thumb), "the stale-slug thumbnail must not be stranded"

    def test_missing_thumbnail_clears_flag(self, library_tree):
        """A thumbnail that cannot be moved degrades to a re-render, not a broken image."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/nothumb.pdf")
        book = make_book(
            system.id, title="NoThumb", filepath=src, filename="nothumb.pdf",
            relative_path=f"books/System-{library_tree}/core/nothumb.pdf",
            has_thumbnail=True,  # flag set, but no file on disk
        )
        db = SessionLocal()
        fs.move_paths(
            db, [f"books/System-{library_tree}/core/nothumb.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        db = SessionLocal()
        assert db.query(Book).filter(Book.id == book.id).first().has_thumbnail is False
        db.close()


class TestMapThumbnails:
    """Maps key their thumbnails differently from books, and have no ``title``.

    ``GenericMap`` carries no ``title`` column at all, so any code path that
    reached for one turned a perfectly ordinary map delete or move into a 500.
    The thumbnail name comes from the filename stem instead, with separators
    softened to spaces — the same derivation ``serve_map_thumbnail`` uses to find
    the file it serves.
    """

    def _map_thumb(self, filename: str, filepath: str) -> Path:
        import hashlib

        from backend.config import THUMB_DIR
        from backend.indexer.categories import slugify

        title = Path(filename).stem.replace("_", " ").replace("-", " ")
        return Path(THUMB_DIR) / "maps" / (
            f"{slugify(title)}_{hashlib.md5(filepath.encode()).hexdigest()[:8]}.webp"
        )

    def test_thumb_key_uses_the_filename_stem_for_maps(self):
        m = make_map(filename="Goblin_Cave-01.png", filepath="/tmp/goblin.png")
        assert fs._thumb_key(m) == "Goblin Cave 01"

    def test_thumb_key_uses_the_title_for_books(self):
        system = make_game_system()
        book = make_book(system.id, title="Player Handbook", filename="phb.pdf")
        assert fs._thumb_key(book) == "Player Handbook"

    def test_deleting_a_map_folder_purges_its_thumbnail(self, library_tree):
        """The reported crash: deleting a folder of maps raised AttributeError."""
        src = _write(f"maps/Battlemaps-{library_tree}/tavern_map.png")
        m = make_map(
            filename="tavern_map.png",
            filepath=src,
            relative_path=f"maps/Battlemaps-{library_tree}/tavern_map.png",
            has_thumbnail=True,
        )
        thumb = self._map_thumb("tavern_map.png", src)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"webp")

        db = SessionLocal()
        try:
            result = fs.delete_path(
                db, f"maps/Battlemaps-{library_tree}", confirm_name=f"Battlemaps-{library_tree}"
            )
        finally:
            db.close()

        assert result["records"] == 1
        db = SessionLocal()
        assert db.query(GenericMap).filter(GenericMap.id == m.id).first() is None
        db.close()
        assert not thumb.exists(), "the map's thumbnail must go with its record"

    def test_deleting_a_single_map_file_purges_its_thumbnail(self, library_tree):
        src = _write(f"maps/Battlemaps-{library_tree}/keep_out.png")
        make_map(
            filename="keep_out.png",
            filepath=src,
            relative_path=f"maps/Battlemaps-{library_tree}/keep_out.png",
            has_thumbnail=True,
        )
        thumb = self._map_thumb("keep_out.png", src)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"webp")

        db = SessionLocal()
        try:
            fs.delete_path(db, f"maps/Battlemaps-{library_tree}/keep_out.png")
        finally:
            db.close()

        assert not thumb.exists()

    def test_moving_a_map_rehomes_its_thumbnail(self, library_tree):
        """The same missing attribute broke moves, not just deletes."""
        dest_rel = f"maps/Battlemaps-{library_tree}/nested"
        os.makedirs(os.path.join(LIB, dest_rel), exist_ok=True)
        src = _write(f"maps/Battlemaps-{library_tree}/dungeon-01.png")
        m = make_map(
            filename="dungeon-01.png",
            filepath=src,
            relative_path=f"maps/Battlemaps-{library_tree}/dungeon-01.png",
            has_thumbnail=True,
        )
        old_thumb = self._map_thumb("dungeon-01.png", src)
        old_thumb.parent.mkdir(parents=True, exist_ok=True)
        old_thumb.write_bytes(b"webp")

        db = SessionLocal()
        fs.move_paths(db, [f"maps/Battlemaps-{library_tree}/dungeon-01.png"], dest_rel)
        db.close()

        db = SessionLocal()
        refreshed = db.query(GenericMap).filter(GenericMap.id == m.id).first()
        new_path, still_has = refreshed.filepath, refreshed.has_thumbnail
        db.close()

        new_thumb = self._map_thumb("dungeon-01.png", new_path)
        assert still_has is True
        assert new_thumb.exists(), "thumbnail must be re-homed under the new path key"
        assert not old_thumb.exists()
        new_thumb.unlink()


class TestMoveAndRenameGuards:
    """The refusals and error mappings that keep a bulk move survivable."""

    def test_the_library_root_cannot_be_moved(self, library_tree):
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs._move_one(db, fs.library_root(), fs.safe_join(
                    f"books/System-{library_tree}/core"), "skip", fs.MoveResult())
            assert exc.value.code == "forbidden"
        finally:
            db.close()

    def test_the_library_root_cannot_be_renamed(self, library_tree):
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, ".", "elsewhere")
            assert exc.value.code == "forbidden"
        finally:
            db.close()

    def test_rename_rejects_an_empty_name(self, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        db = SessionLocal()
        try:
            for candidate in ("", "   ", ".", ".."):
                with pytest.raises(fs.LibraryFSError) as exc:
                    fs.rename_path(
                        db, f"books/System-{library_tree}/core/keep.pdf", candidate
                    )
                assert exc.value.code == "invalid"
        finally:
            db.close()

    def test_renaming_to_the_same_name_is_a_no_op(self, library_tree):
        """Not an error — the UI can submit an unchanged field harmlessly."""
        _write(f"books/System-{library_tree}/core/same.pdf")
        db = SessionLocal()
        try:
            result = fs.rename_path(
                db, f"books/System-{library_tree}/core/same.pdf", "same.pdf"
            )
        finally:
            db.close()
        assert result["records"] == 0
        assert os.path.exists(os.path.join(LIB, f"books/System-{library_tree}/core/same.pdf"))

    def test_a_read_only_library_reports_read_only_on_rename(
        self, library_tree, monkeypatch
    ):
        _write(f"books/System-{library_tree}/core/ro.pdf")
        monkeypatch.setattr(
            fs.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(30, "Read-only"))
        )
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, f"books/System-{library_tree}/core/ro.pdf", "rw.pdf")
            assert exc.value.code == "read_only"
        finally:
            db.close()

    def test_a_refused_rename_says_it_is_permissions(self, library_tree, monkeypatch):
        # os.access passed (as it can on NAS ACLs), then the rename was refused.
        _write(f"books/System-{library_tree}/core/denied.pdf")
        monkeypatch.setattr(
            fs.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(13, "Denied"))
        )
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, f"books/System-{library_tree}/core/denied.pdf", "x.pdf")
            assert exc.value.code == "read_only"
            assert "permission" in exc.value.message
            assert f"books/System-{library_tree}/core" in exc.value.message
        finally:
            db.close()

    def test_a_failed_rename_reports_io_error(self, library_tree, monkeypatch):
        _write(f"books/System-{library_tree}/core/io.pdf")
        monkeypatch.setattr(
            fs.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(5, "I/O error"))
        )
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, f"books/System-{library_tree}/core/io.pdf", "ok.pdf")
            assert exc.value.code == "io_error"
        finally:
            db.close()

    def test_a_rename_rollback_restores_the_original_path(
        self, library_tree, monkeypatch
    ):
        """A failed relink must put the file back under its original name."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/rb3.pdf")
        make_book(
            system.id, filepath=src, filename="rb3.pdf",
            relative_path=f"books/System-{library_tree}/core/rb3.pdf",
        )
        monkeypatch.setattr(
            fs, "_relink", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, f"books/System-{library_tree}/core/rb3.pdf", "rb4.pdf")
        finally:
            db.close()
        assert exc.value.code == "io_error"
        assert "left as it was" in exc.value.message
        assert os.path.exists(src), "file must be restored after a failed relink"

    def test_moving_onto_a_file_is_rejected(self, library_tree):
        _write(f"books/System-{library_tree}/core/dest.pdf")
        _write(f"books/System-{library_tree}/core/src.pdf")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.move_paths(
                    db,
                    [f"books/System-{library_tree}/core/src.pdf"],
                    f"books/System-{library_tree}/core/dest.pdf",
                )
            assert exc.value.code == "invalid"
        finally:
            db.close()

    def test_a_bulk_move_skips_the_bad_item_and_moves_the_rest(self, library_tree):
        """One clash must not abort the other thirty-nine files."""
        _write(f"books/System-{library_tree}/core/good.pdf")
        _write(f"books/System-{library_tree}/adventures/clash.pdf", b"existing")
        _write(f"books/System-{library_tree}/core/clash.pdf", b"incoming")
        db = SessionLocal()
        try:
            result = fs.move_paths(
                db,
                [
                    f"books/System-{library_tree}/core/good.pdf",
                    f"books/System-{library_tree}/core/clash.pdf",
                    f"books/System-{library_tree}/core/absent.pdf",
                ],
                f"books/System-{library_tree}/adventures",
            )
        finally:
            db.close()
        assert len(result.moved) == 1
        assert {s["code"] for s in result.skipped} == {"conflict", "not_found"}
        # The colliding destination kept its original contents.
        with open(
            os.path.join(LIB, f"books/System-{library_tree}/adventures/clash.pdf"), "rb"
        ) as f:
            assert f.read() == b"existing"

    def test_rename_conflict_is_refused(self, library_tree):
        _write(f"books/System-{library_tree}/core/a.pdf")
        _write(f"books/System-{library_tree}/core/b.pdf")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, f"books/System-{library_tree}/core/a.pdf", "b.pdf")
            assert exc.value.code == "conflict"
        finally:
            db.close()

    def test_rename_rejects_a_path_separator(self, library_tree):
        """Rename takes a bare name; a path would be an unguarded second move."""
        _write(f"books/System-{library_tree}/core/sep.pdf")
        db = SessionLocal()
        try:
            for candidate in ("sub/x.pdf", "sub\\x.pdf", "x\x00.pdf"):
                with pytest.raises(fs.LibraryFSError) as exc:
                    fs.rename_path(
                        db, f"books/System-{library_tree}/core/sep.pdf", candidate
                    )
                assert exc.value.code == "invalid"
        finally:
            db.close()

    def test_conflict_suffixing_gives_up_rather_than_looping(
        self, library_tree, monkeypatch
    ):
        """With every candidate taken, the caller gets a conflict, not a hang."""
        dest = fs.safe_join(f"books/System-{library_tree}/adventures")
        # ``lexists``, so a broken link in the way counts as taken too.
        monkeypatch.setattr(os.path, "lexists", lambda path: True)
        with pytest.raises(fs.LibraryFSError) as exc:
            fs._dest_for(dest, "busy.pdf", on_conflict="rename")
        assert exc.value.code == "conflict"


class TestFailureSafety:
    def test_indexed_move_rollback_restores_file(self, library_tree, monkeypatch):
        """If the relink fails, the file must return to where it started.

        A move that leaves the file at the destination while the DB still points
        at the source is exactly the split-brain state this feature exists to
        avoid, so the disk is reverted rather than left ahead of the DB.
        """
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/rb2.pdf")
        make_book(
            system.id, filepath=src, filename="rb2.pdf",
            relative_path=f"books/System-{library_tree}/core/rb2.pdf",
        )
        monkeypatch.setattr(
            fs, "_relink", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        db = SessionLocal()
        with pytest.raises(fs.LibraryFSError) as exc:
            fs._move_one(
                db,
                fs.safe_join(f"books/System-{library_tree}/core/rb2.pdf"),
                fs.safe_join(f"books/System-{library_tree}/adventures"),
                "skip",
                fs.MoveResult(),
            )
        db.close()
        assert exc.value.code == "io_error"
        assert "left where it was" in exc.value.message
        assert os.path.exists(src), "file must be restored after a failed relink"

    def test_a_restore_that_fails_says_so(self, library_tree, monkeypatch):
        """When the file cannot go back either, the reason must not claim it did."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/stuck.pdf")
        make_book(
            system.id, filepath=src, filename="stuck.pdf",
            relative_path=f"books/System-{library_tree}/core/stuck.pdf",
        )
        monkeypatch.setattr(
            fs, "_relink", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        real_replace = os.replace
        calls = {"n": 0}

        def replace_once(a, b):
            calls["n"] += 1
            if calls["n"] > 1:
                raise OSError("read-only now")
            return real_replace(a, b)

        monkeypatch.setattr(os, "replace", replace_once)
        db = SessionLocal()
        try:
            result = fs.move_paths(
                db,
                [f"books/System-{library_tree}/core/stuck.pdf"],
                f"books/System-{library_tree}/adventures",
            )
        finally:
            db.close()
        assert result.count == 0
        assert "could not be moved back" in result.skipped[0]["reason"]

    def test_a_failed_relink_skips_only_that_item(self, library_tree, monkeypatch):
        """Issue #784 - the items moved before it keep their relinks.

        The batch commits once, at the end; rolling the whole session back for
        the second item used to discard the first item's relink while its file
        stayed moved, then abort the batch before the third.
        """
        system = make_game_system(name=f"System-{library_tree}")
        core = f"books/System-{library_tree}/core"
        dest = f"books/System-{library_tree}/adventures"
        books = {}
        for name in ("one.pdf", "two.pdf", "three.pdf"):
            books[name] = make_book(
                system.id, filepath=_write(f"{core}/{name}"), filename=name,
                relative_path=f"{core}/{name}",
            )
        real_relink = fs._relink

        def relink(db, model, record, new_path):
            if record.filename == "two.pdf":
                raise RuntimeError("boom")
            return real_relink(db, model, record, new_path)

        monkeypatch.setattr(fs, "_relink", relink)
        db = SessionLocal()
        try:
            result = fs.move_paths(db, [f"{core}/{n}" for n in books], dest)
        finally:
            db.close()

        assert [m["to"] for m in result.moved] == [f"{dest}/one.pdf", f"{dest}/three.pdf"]
        assert len(result.skipped) == 1
        skipped = result.skipped[0]
        assert skipped["path"] == f"{core}/two.pdf"
        assert skipped["code"] == "io_error"
        assert skipped["reason"]

        db = SessionLocal()
        try:
            for name, where in (("one.pdf", dest), ("two.pdf", core), ("three.pdf", dest)):
                row = db.get(Book, books[name].id)
                assert row.relative_path == f"{where}/{name}", name
                assert os.path.isfile(os.path.join(LIB, where, name)), name
                assert os.path.isfile(row.filepath), name
        finally:
            db.close()
        assert not os.path.exists(os.path.join(LIB, dest, "two.pdf"))

    def test_a_folder_whose_child_fails_to_relink_is_left_whole(
        self, library_tree, monkeypatch
    ):
        """Every row under a folder moves with it, or none does."""
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core/Starter"
        dest = f"books/System-{library_tree}/adventures"
        books = {
            name: make_book(
                system.id, filepath=_write(f"{folder}/{name}"), filename=name,
                relative_path=f"{folder}/{name}",
            )
            for name in ("intro.pdf", "maps.pdf")
        }
        real_relink = fs._relink

        def relink(db, model, record, new_path):
            # The first child relinks; the second fails after it.
            if record.filename == "maps.pdf":
                raise RuntimeError("boom")
            return real_relink(db, model, record, new_path)

        monkeypatch.setattr(fs, "_relink", relink)
        db = SessionLocal()
        try:
            result = fs.move_paths(db, [folder], dest)
        finally:
            db.close()

        assert result.count == 0
        assert [s["path"] for s in result.skipped] == [folder]
        assert os.path.isdir(os.path.join(LIB, folder))
        assert not os.path.exists(os.path.join(LIB, dest, "Starter"))
        db = SessionLocal()
        try:
            for name, book in books.items():
                row = db.get(Book, book.id)
                assert row.relative_path == f"{folder}/{name}", name
                assert os.path.isfile(row.filepath), name
        finally:
            db.close()

    def test_cross_filesystem_move_falls_back_to_copy(self, library_tree, monkeypatch):
        """EXDEV (separate mounts) must fall back to shutil.move, not fail."""
        _write(f"books/System-{library_tree}/core/xdev.pdf")
        real_replace = os.replace
        calls = {"n": 0}

        def fake_replace(a, b):
            calls["n"] += 1
            if calls["n"] == 1:
                raise OSError(18, "Invalid cross-device link")
            return real_replace(a, b)

        monkeypatch.setattr(os, "replace", fake_replace)
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/xdev.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        assert result.count == 1
        assert os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/adventures/xdev.pdf")
        )

    def test_readonly_move_reports_read_only(self, library_tree, monkeypatch):
        _write(f"books/System-{library_tree}/core/ro.pdf")
        monkeypatch.setattr(
            os, "replace", lambda *a: (_ for _ in ()).throw(OSError(30, "Read-only fs"))
        )
        db = SessionLocal()
        result = fs.move_paths(
            db, [f"books/System-{library_tree}/core/ro.pdf"],
            f"books/System-{library_tree}/adventures",
        )
        db.close()
        assert result.skipped[0]["code"] == "read_only"


class TestNotWritable:
    """A refused write names its cause: a read-only mount, or the user's permissions."""

    def _deny(self, monkeypatch):
        real_access = os.access
        monkeypatch.setattr(
            fs.os, "access", lambda p, m: False if m & os.W_OK else real_access(p, m)
        )

    def test_permission_denied_names_the_folder_and_the_fix(self, library_tree, monkeypatch):
        self._deny(monkeypatch)
        monkeypatch.setattr(fs.paths, "_on_read_only_mount", lambda path: False)
        folder = Path(LIB) / f"books/System-{library_tree}/core"
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.assert_writable(folder)
        assert exc.value.code == "read_only"
        assert "mounted read-only" not in exc.value.message
        assert f"'books/System-{library_tree}/core'" in exc.value.message
        assert f"uid {os.getuid()}" in exc.value.message
        assert "PUID and PGID" in exc.value.message

    def test_a_read_only_mount_says_so(self, library_tree, monkeypatch):
        self._deny(monkeypatch)
        monkeypatch.setattr(fs.paths, "_on_read_only_mount", lambda path: True)
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.assert_writable(Path(LIB) / f"books/System-{library_tree}/core")
        assert exc.value.code == "read_only"
        assert "mounted read-only" in exc.value.message

    def test_a_folder_outside_the_library_is_not_named(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fs.paths, "_on_read_only_mount", lambda path: False)
        assert "this folder" in fs.paths.not_writable(tmp_path).message

    def test_the_root_is_named_as_such(self, monkeypatch):
        monkeypatch.setattr(fs.paths, "_on_read_only_mount", lambda path: False)
        root = fs.library_root()
        assert "write to the library folder:" in fs.paths.not_writable(root).message

    def test_without_getuid_the_uid_is_left_out(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fs.paths, "_on_read_only_mount", lambda path: False)
        monkeypatch.delattr(fs.paths.os, "getuid")
        assert "uid" not in fs.paths.not_writable(tmp_path).message

    def test_read_only_mount_detection(self, tmp_path, monkeypatch):
        assert fs.paths._on_read_only_mount(tmp_path) is False
        assert fs.paths._on_read_only_mount(tmp_path / "missing") is False

        class _Ro:
            f_flag = os.ST_RDONLY

        monkeypatch.setattr(fs.paths.os, "statvfs", lambda path: _Ro())
        assert fs.paths._on_read_only_mount(tmp_path) is True
        monkeypatch.delattr(fs.paths.os, "statvfs")
        assert fs.paths._on_read_only_mount(tmp_path) is False

    def test_a_refused_move_says_it_is_permissions(self, library_tree, monkeypatch):
        _write(f"books/System-{library_tree}/core/denied.pdf")
        monkeypatch.setattr(
            os, "replace", lambda *a: (_ for _ in ()).throw(OSError(13, "Denied"))
        )
        db = SessionLocal()
        try:
            result = fs.move_paths(
                db, [f"books/System-{library_tree}/core/denied.pdf"],
                f"books/System-{library_tree}/adventures",
            )
        finally:
            db.close()
        assert result.skipped[0]["code"] == "read_only"
        assert "permission" in result.skipped[0]["reason"]


class TestBookPlacement:
    def test_book_outside_system_folder_is_uncategorised(self, library_tree):
        db = SessionLocal()
        system_id, category = fs.resolve_book_placement(
            db, fs.safe_join("books/loose.pdf")
        )
        db.close()
        assert system_id is None
        assert category == "uncategorized"

    def test_unknown_system_leaves_system_unset(self, library_tree):
        db = SessionLocal()
        system_id, _ = fs.resolve_book_placement(
            db, fs.safe_join("books/Never-Seen-System/core/x.pdf")
        )
        db.close()
        assert system_id is None

    def test_move_to_unknown_system_keeps_existing_system(self, library_tree):
        """A book moved somewhere unrecognised keeps its system, not orphaned."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/keepsys.pdf")
        book = make_book(
            system.id, filepath=src, filename="keepsys.pdf",
            relative_path=f"books/System-{library_tree}/core/keepsys.pdf",
        )
        os.makedirs(os.path.join(LIB, f"books/Unregistered-{library_tree}"), exist_ok=True)
        db = SessionLocal()
        fs.move_paths(
            db, [f"books/System-{library_tree}/core/keepsys.pdf"],
            f"books/Unregistered-{library_tree}",
        )
        db.close()
        db = SessionLocal()
        assert db.query(Book).filter(Book.id == book.id).first().game_system_id == system.id
        db.close()
        import shutil

        shutil.rmtree(os.path.join(LIB, f"books/Unregistered-{library_tree}"), ignore_errors=True)


class TestMarkers:
    def test_set_and_clear_nsfw(self, library_tree):
        rel = f"books/System-{library_tree}/core"
        result = fs.set_folder_markers(rel, nsfw=True)
        assert result["nsfw"] is True
        result = fs.set_folder_markers(rel, nsfw=False)
        assert result["nsfw"] is False

    def test_container_kinds_are_exclusive(self, library_tree):
        # A direct child of `books/` — the depth a container is read at. A
        # category folder *inside* a system is not one; see
        # TestContainerKindPlacement.
        rel = f"books/System-{library_tree}"
        fs.set_folder_markers(rel, container_kind="parent")
        result = fs.set_folder_markers(rel, container_kind="publisher")
        assert result["container_kind"] == "publisher"
        assert not os.path.exists(os.path.join(LIB, rel, ".parent-system-container"))

    def test_clear_container_kind(self, library_tree):
        rel = f"books/System-{library_tree}"
        fs.set_folder_markers(rel, container_kind="family")
        result = fs.set_folder_markers(rel, container_kind="")
        assert result["container_kind"] == ""

    def test_set_and_clear_frames_marker(self, library_tree):
        rel = f"tokens/Frames-{library_tree}"
        os.makedirs(os.path.join(LIB, rel), exist_ok=True)
        try:
            result = fs.set_folder_markers(rel, frames_container=True)
            assert result["frames_container"] is True
            assert os.path.exists(os.path.join(LIB, rel, ".frames-container"))
            result = fs.set_folder_markers(rel, frames_container=False)
            assert result["frames_container"] is False
        finally:
            shutil.rmtree(os.path.join(LIB, rel), ignore_errors=True)

    def test_frames_marker_leaves_container_kind_alone(self, library_tree):
        """Each marker is its own axis — toggling one must not clear the other."""
        rel = f"books/System-{library_tree}"
        fs.set_folder_markers(rel, container_kind="publisher")
        result = fs.set_folder_markers(rel, nsfw=True)
        assert result["container_kind"] == "publisher"
        assert result["nsfw"] is True


class TestBrowseMarkerCapabilities:
    """Browse reports where a declaration would mean something.

    The UI offers the container submenu and the frame toggle off these flags, so
    a wrong answer here is what puts an inert marker on a maps/ folder.
    """

    def _rows(self, client, headers, path):
        resp = client.get(f"/api/files/browse?path={path}", headers=headers)
        assert resp.status_code == 200
        return resp.json()

    def test_books_children_accept_kinds(self, client, admin_headers, library_tree):
        body = self._rows(client, admin_headers, "books")
        assert body["children_accept_container_kind"] is True
        row = next(r for r in body["entries"] if r["name"] == f"System-{library_tree}")
        assert row["accepts_container_kind"] is True
        assert row["accepts_frames_marker"] is False

    def test_category_rows_refuse_kinds(self, client, admin_headers, library_tree):
        body = self._rows(client, admin_headers, f"books/System-{library_tree}")
        assert body["children_accept_container_kind"] is False
        row = next(r for r in body["entries"] if r["name"] == "core")
        assert row["accepts_container_kind"] is False

    def test_token_rows_accept_frames(self, client, admin_headers, library_tree):
        name = f"Frames-{library_tree}"
        os.makedirs(os.path.join(LIB, "tokens", name), exist_ok=True)
        try:
            body = self._rows(client, admin_headers, "tokens")
            assert body["children_accept_frames_marker"] is True
            assert body["children_accept_container_kind"] is False
            row = next(r for r in body["entries"] if r["name"] == name)
            assert row["accepts_frames_marker"] is True
            assert row["accepts_container_kind"] is False
        finally:
            shutil.rmtree(os.path.join(LIB, "tokens", name), ignore_errors=True)

    def test_map_rows_accept_neither(self, client, admin_headers, library_tree):
        body = self._rows(client, admin_headers, "maps")
        row = next(r for r in body["entries"] if r["name"] == f"Battlemaps-{library_tree}")
        assert row["accepts_container_kind"] is False
        assert row["accepts_frames_marker"] is False


class TestContainerKindPlacement:
    """A container kind is only offered — and only accepted — where it is read.

    The marker means "my children are game systems", which only the books
    scanner acts on, and only at a depth where a system folder belongs. Written
    anywhere else it is inert at best: a category folder marked a container
    hands the scanner "Core Rulebooks" and "Adventures" as sibling game systems
    and scatters that system's books across them.
    """

    def test_category_folder_refused(self, library_tree):
        """The silent-corruption case: a category folder inside a system."""
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.set_folder_markers(
                f"books/System-{library_tree}/core", container_kind="publisher"
            )
        assert exc.value.code == "invalid"
        assert not os.path.exists(
            os.path.join(LIB, "books", f"System-{library_tree}", "core", ".publisher-container")
        )

    def test_non_books_collection_refused(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.set_folder_markers(f"maps/Battlemaps-{library_tree}", container_kind="family")
        assert exc.value.code == "invalid"

    def test_system_folder_accepted(self, library_tree):
        result = fs.set_folder_markers(f"books/System-{library_tree}", container_kind="family")
        assert result["container_kind"] == "family"

    def test_nested_container_child_accepted(self, library_tree):
        """A container's children are systems, so they may be containers too.

        This is what makes a family holding a parent system holding editions
        work — the chain keeps handing "these are systems" down.
        """
        fs.set_folder_markers(f"books/System-{library_tree}", container_kind="family")
        fs.create_folder(f"books/System-{library_tree}", "Edition", container_kind="parent")
        assert fs.accepts_container_kind(
            Path(LIB) / "books" / f"System-{library_tree}" / "Edition"
        )
        # The chain ends at the first folder that is *not* a container. `core`
        # sits under the plain system folder, so its children are categories and
        # it may not declare a kind.
        assert not fs.accepts_container_kind(
            Path(LIB) / "books" / f"System-{library_tree}" / "core" / "Anything"
        )

    def test_clearing_is_always_allowed(self, library_tree):
        """A marker created by hand in the wrong place stays removable."""
        rel = os.path.join(LIB, "books", f"System-{library_tree}", "core")
        Path(rel, ".publisher-container").touch()
        result = fs.set_folder_markers(
            f"books/System-{library_tree}/core", container_kind=""
        )
        assert result["container_kind"] == ""

    def test_create_refuses_kind_in_wrong_place(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.create_folder(
                f"books/System-{library_tree}/core", "Nested", container_kind="publisher"
            )
        assert exc.value.code == "invalid"


class TestFramesMarkerPlacement:
    """The frame marker is its own axis, read only under ``tokens/``."""

    def test_any_depth_under_tokens_accepted(self, library_tree):
        rel = f"tokens/Cyberpunk-{library_tree}/Neon/Frames"
        os.makedirs(os.path.join(LIB, rel), exist_ok=True)
        try:
            result = fs.set_folder_markers(rel, frames_container=True)
            assert result["frames_container"] is True
        finally:
            shutil.rmtree(
                os.path.join(LIB, "tokens", f"Cyberpunk-{library_tree}"), ignore_errors=True
            )

    def test_outside_tokens_refused(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.set_folder_markers(f"books/System-{library_tree}", frames_container=True)
        assert exc.value.code == "invalid"
        assert not os.path.exists(
            os.path.join(LIB, "books", f"System-{library_tree}", ".frames-container")
        )

    def test_tokens_root_itself_refused(self):
        """The frame walk starts at tokens/ — marking it reads every token as art."""
        assert not fs.accepts_frames_marker(Path(LIB) / "tokens")

    def test_create_folder_writes_marker(self, library_tree):
        name = f"Frames-{library_tree}"
        try:
            result = fs.create_folder("tokens", name, frames_container=True)
            assert result["frames_container"] is True
            assert os.path.exists(os.path.join(LIB, "tokens", name, ".frames-container"))
        finally:
            shutil.rmtree(os.path.join(LIB, "tokens", name), ignore_errors=True)

    def test_create_refuses_marker_outside_tokens(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.create_folder(f"books/System-{library_tree}", "Frames", frames_container=True)
        assert exc.value.code == "invalid"


class TestSingletonContainers:
    """One-of-a-kind collections can only be claimed by one folder."""

    def test_second_one_page_collection_refused(self, library_tree):
        fs.create_folder("books", f"OnePage-{library_tree}", container_kind="one-page")
        try:
            fs.create_folder("books", f"AlsoOnePage-{library_tree}", container_kind="one-page")
            raise AssertionError("expected a conflict")
        except fs.LibraryFSError as e:
            assert e.code == "conflict"
            # The message must name the incumbent, or the user has no idea what
            # to change.
            assert f"OnePage-{library_tree}" in e.message
        finally:
            import shutil

            shutil.rmtree(os.path.join(LIB, "books", f"OnePage-{library_tree}"), ignore_errors=True)

    def test_second_agnostic_collection_refused(self, library_tree):
        import shutil

        fs.create_folder("books", f"Agn-{library_tree}", container_kind="agnostic")
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.set_folder_markers(
                    f"books/System-{library_tree}", container_kind="agnostic"
                )
            assert exc.value.code == "conflict"
        finally:
            shutil.rmtree(os.path.join(LIB, "books", f"Agn-{library_tree}"), ignore_errors=True)

    def test_a_folder_can_keep_its_own_singleton_kind(self, library_tree):
        """Re-applying the kind a folder already has is not a conflict."""
        import shutil

        rel = f"books/OnePageKeep-{library_tree}"
        fs.create_folder("books", f"OnePageKeep-{library_tree}", container_kind="one-page")
        try:
            result = fs.set_folder_markers(rel, container_kind="one-page")
            assert result["container_kind"] == "one-page"
        finally:
            shutil.rmtree(os.path.join(LIB, rel), ignore_errors=True)

    def test_reserved_slug_counts_as_the_incumbent(self, library_tree):
        """A folder merely *named* by the convention already claims the kind."""
        import shutil

        os.makedirs(os.path.join(LIB, "books", "one-page-rpgs"), exist_ok=True)
        try:
            assert fs.find_singleton_container("one-page") == "books/one-page-rpgs"
            with pytest.raises(fs.LibraryFSError):
                fs.set_folder_markers(
                    f"books/System-{library_tree}", container_kind="one-page"
                )
        finally:
            shutil.rmtree(os.path.join(LIB, "books", "one-page-rpgs"), ignore_errors=True)

    def test_repeatable_kinds_are_unaffected(self, library_tree):
        """Publishers, families and parent systems can legitimately repeat."""
        import shutil

        fs.create_folder("books", f"Pub1-{library_tree}", container_kind="publisher")
        fs.create_folder("books", f"Pub2-{library_tree}", container_kind="publisher")
        try:
            assert os.path.exists(
                os.path.join(LIB, "books", f"Pub2-{library_tree}", ".publisher-container")
            )
        finally:
            for n in (f"Pub1-{library_tree}", f"Pub2-{library_tree}"):
                shutil.rmtree(os.path.join(LIB, "books", n), ignore_errors=True)

    def test_singletons_reported_in_browse(self, client, admin_headers, library_tree):
        import shutil

        fs.create_folder("books", f"OP-{library_tree}", container_kind="one-page")
        try:
            resp = client.get("/api/files/browse", headers=admin_headers, params={"path": "books"})
            taken = resp.json()["singletons_taken"]
            assert taken.get("one-page") == f"books/OP-{library_tree}"
        finally:
            shutil.rmtree(os.path.join(LIB, "books", f"OP-{library_tree}"), ignore_errors=True)


class TestScaffoldCategories:
    def test_creates_the_standard_folders(self, library_tree):
        """Every standard category ends up covered, once.

        The fixture already ships lowercase ``core``/``adventures``, so those two
        are reported as existing under their real names rather than being
        duplicated as "Core"/"Adventures".
        """
        from backend.indexer.categories import guess_category

        base = f"books/System-{library_tree}"
        result = fs.scaffold_categories(base)

        covered = set()
        for name in result["created"] + result["existing"]:
            covered.add(guess_category(f"{base}/{name}/x.pdf"))
        wanted = {
            guess_category(f"{base}/{n}/x.pdf") for n in fs.SCAFFOLD_CATEGORY_FOLDERS
        }
        assert wanted <= covered
        assert "core" in covered and "adventure" in covered
        # The pre-existing lowercase folders were reused, not duplicated. Checked
        # against the real directory listing rather than os.path.isdir, which
        # cannot tell "Core" from "core" on a case-insensitive filesystem.
        assert "core" in result["existing"]
        on_disk = os.listdir(os.path.join(LIB, base))
        assert "core" in on_disk
        assert "Core" not in on_disk

    def test_existing_folders_are_left_alone(self, library_tree):
        """Running it on a partly-organised system fills gaps, never fails.

        The fixture already has ``core``/``adventures``, so this also covers the
        case-insensitive filesystems (macOS, Windows) where ``Core`` and ``core``
        are the same directory — those must be reported as existing rather than
        failing to create.
        """
        result = fs.scaffold_categories(f"books/System-{library_tree}")
        assert "Supplements" in result["created"]
        # The fixture's lowercase `core` already covers that category.
        assert "core" in result["existing"]

        again = fs.scaffold_categories(f"books/System-{library_tree}")
        assert again["created"] == [], "a second run must be a no-op"
        assert "Supplements" in again["existing"]

    def test_broad_word_folders_do_not_cover_other_categories(self, library_tree):
        """"Cheat Sheets" and "Player Handouts" are handout shelves (#539).

        Neither may count as the character-sheet folder, so "Character Sheets"
        is still created beside them.
        """
        base = f"books/System-{library_tree}"
        for name in ("Cheat Sheets", "Player Handouts"):
            os.makedirs(os.path.join(LIB, base, name), exist_ok=True)

        result = fs.scaffold_categories(base)
        assert "Character Sheets" in result["created"]
        assert "Handouts" not in result["created"]

    def test_scaffolded_names_infer_back_to_canonical_categories(self, library_tree):
        """The folders must classify correctly on the next scan, not just read well."""
        from backend.indexer.categories import guess_category

        fs.scaffold_categories(f"books/System-{library_tree}")
        expected = {
            "Core": "core",
            "Supplements": "supplement",
            "Adventures": "adventure",
            "Character Sheets": "character-sheet",
            "Magazines": "magazine",
        }
        for folder, category in expected.items():
            assert guess_category(f"books/System-{library_tree}/{folder}/x.pdf") == category

    def test_skips_a_category_already_covered_under_another_name(self, library_tree):
        """A shelf called "Rules" already *is* the core category.

        Creating "Core" beside it would split one category across two folders —
        the opposite of what a tidy-up button should do.
        """
        import shutil

        base = f"books/ScafAlias-{library_tree}"
        os.makedirs(os.path.join(LIB, base, "Rules"), exist_ok=True)
        os.makedirs(os.path.join(LIB, base, "Modules"), exist_ok=True)
        try:
            result = fs.scaffold_categories(base)
            assert "Core" not in result["created"], "Rules already covers `core`"
            assert "Adventures" not in result["created"], "Modules already covers `adventure`"
            # The incumbent folder is reported, so the user can see what matched.
            assert "Rules" in result["existing"]
            assert "Modules" in result["existing"]
            # Uncovered categories are still created.
            assert "Supplements" in result["created"]
            assert not os.path.isdir(os.path.join(LIB, base, "Core"))
        finally:
            shutil.rmtree(os.path.join(LIB, base), ignore_errors=True)

    def test_case_only_difference_is_not_duplicated(self, library_tree):
        import shutil

        base = f"books/ScafCase-{library_tree}"
        os.makedirs(os.path.join(LIB, base, "core"), exist_ok=True)
        try:
            result = fs.scaffold_categories(base)
            assert "Core" not in result["created"]
            assert "core" in result["existing"]
        finally:
            shutil.rmtree(os.path.join(LIB, base), ignore_errors=True)

    def test_refused_outside_books(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.scaffold_categories(f"maps/Battlemaps-{library_tree}")
        assert exc.value.code == "invalid"

    def test_refused_on_the_books_root(self, library_tree):
        # books/ holds systems, not categories.
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.scaffold_categories("books")
        assert exc.value.code == "invalid"

    def test_endpoint(self, client, admin_headers, library_tree):
        resp = client.post(
            "/api/files/folder/scaffold",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}"},
        )
        assert resp.status_code == 200
        assert "Supplements" in resp.json()["created"]

    def test_refused_on_a_container(self, library_tree):
        """A container holds systems, so categories belong one level down.

        Scaffolding onto the container itself would create "Core"/"Adventures"
        folders that the scanner then reads as *systems*, not categories.
        """
        import shutil

        from backend.indexer.constants import PARENT_SYSTEM_MARKER

        base = f"books/Family-{library_tree}"
        os.makedirs(os.path.join(LIB, base), exist_ok=True)
        open(os.path.join(LIB, base, PARENT_SYSTEM_MARKER), "w").close()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.scaffold_categories(base)
            assert exc.value.code == "invalid"
        finally:
            shutil.rmtree(os.path.join(LIB, base), ignore_errors=True)

    def test_refused_on_a_suffix_declared_container(self, library_tree):
        """The `(publisher)` name suffix declares a container just as a marker does."""
        import shutil

        base = f"books/Paizo-{library_tree} (publisher)"
        os.makedirs(os.path.join(LIB, base), exist_ok=True)
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.scaffold_categories(base)
            assert exc.value.code == "invalid"
        finally:
            shutil.rmtree(os.path.join(LIB, base), ignore_errors=True)

    def test_allowed_inside_a_container(self, library_tree):
        """A container's child *is* the system folder, so it takes categories."""
        import shutil

        from backend.indexer.constants import PARENT_SYSTEM_MARKER

        top = f"books/DnD-{library_tree}"
        os.makedirs(os.path.join(LIB, top, "5e"), exist_ok=True)
        open(os.path.join(LIB, top, PARENT_SYSTEM_MARKER), "w").close()
        try:
            result = fs.scaffold_categories(f"{top}/5e")
            # The whole set, not just the first name: reading the category at the
            # top-level depth would resolve every candidate to the container and
            # create only one folder (issue #412).
            assert result["created"] == list(fs.SCAFFOLD_CATEGORY_FOLDERS)
            assert result["existing"] == []
            for name in fs.SCAFFOLD_CATEGORY_FOLDERS:
                assert os.path.isdir(os.path.join(LIB, top, "5e", name))
        finally:
            shutil.rmtree(os.path.join(LIB, top), ignore_errors=True)

    def test_allowed_inside_nested_containers(self, library_tree):
        """A family holding a parent-system holding editions (issue #301)."""
        import shutil

        from backend.indexer.constants import (
            PARENT_SYSTEM_MARKER,
            SYSTEM_FAMILY_MARKER,
        )

        top = f"books/d20-{library_tree}"
        mid = os.path.join(LIB, top, "Pathfinder")
        os.makedirs(os.path.join(mid, "2e"), exist_ok=True)
        open(os.path.join(LIB, top, SYSTEM_FAMILY_MARKER), "w").close()
        open(os.path.join(mid, PARENT_SYSTEM_MARKER), "w").close()
        try:
            # The two containers are refused...
            for container in (top, f"{top}/Pathfinder"):
                with pytest.raises(fs.LibraryFSError):
                    fs.scaffold_categories(container)
            # ...and the edition folder below them is not.
            result = fs.scaffold_categories(f"{top}/Pathfinder/2e")
            assert result["created"] == list(fs.SCAFFOLD_CATEGORY_FOLDERS)
            assert result["existing"] == []
            for name in fs.SCAFFOLD_CATEGORY_FOLDERS:
                assert os.path.isdir(os.path.join(LIB, top, "Pathfinder", "2e", name))
        finally:
            shutil.rmtree(os.path.join(LIB, top), ignore_errors=True)

    def test_nested_system_reports_existing_categories_by_their_own_names(self, library_tree):
        """A partly-organised nested system fills gaps and names what it skipped.

        The `covered` pre-pass reads child folders at the same depth, so before
        issue #412 it too collapsed every child onto one category — reporting the
        categories a nested system already had under whichever child was read
        first, and refusing to create the rest.
        """
        import shutil

        from backend.indexer.constants import PARENT_SYSTEM_MARKER

        top = f"books/Partial-{library_tree}"
        system = os.path.join(LIB, top, "3e")
        # "Rulebooks" and "Modules" infer back to `core` and `adventures`, so the
        # canonical names for those two must be reported as already covered.
        os.makedirs(os.path.join(system, "Rulebooks"), exist_ok=True)
        os.makedirs(os.path.join(system, "Modules"), exist_ok=True)
        open(os.path.join(LIB, top, PARENT_SYSTEM_MARKER), "w").close()
        try:
            result = fs.scaffold_categories(f"{top}/3e")
            assert sorted(result["existing"]) == ["Modules", "Rulebooks"]
            assert "Core" not in result["created"]
            assert "Adventures" not in result["created"]
            assert result["created"] == [
                n
                for n in fs.SCAFFOLD_CATEGORY_FOLDERS
                if n not in ("Core", "Adventures")
            ]
            assert not os.path.isdir(os.path.join(system, "Core"))
        finally:
            shutil.rmtree(os.path.join(LIB, top), ignore_errors=True)

    def test_refused_below_a_plain_system_folder(self, library_tree):
        """A category folder's own children are not another shelf of categories."""
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.scaffold_categories(f"books/System-{library_tree}/core")
        assert exc.value.code == "invalid"


class TestCategoryHostFlag:
    """`category_host` on a browse row — what drives the UI's scaffold action."""

    def test_system_folders_under_books_are_hosts(self, client, admin_headers, library_tree):
        resp = client.get("/api/files/browse", headers=admin_headers, params={"path": "books"})
        rows = {e["name"]: e for e in resp.json()["entries"]}
        assert rows[f"System-{library_tree}"]["category_host"] is True

    def test_a_container_is_not_a_host_but_its_children_are(
        self, client, admin_headers, library_tree
    ):
        import shutil

        from backend.indexer.constants import PARENT_SYSTEM_MARKER

        top = f"books/DnD-{library_tree}"
        os.makedirs(os.path.join(LIB, top, "5e"), exist_ok=True)
        open(os.path.join(LIB, top, PARENT_SYSTEM_MARKER), "w").close()
        try:
            listing = client.get(
                "/api/files/browse", headers=admin_headers, params={"path": "books"}
            ).json()
            container = next(
                e for e in listing["entries"] if e["name"] == f"DnD-{library_tree}"
            )
            assert container["category_host"] is False

            inside = client.get(
                "/api/files/browse", headers=admin_headers, params={"path": top}
            ).json()
            child = next(e for e in inside["entries"] if e["name"] == "5e")
            assert child["category_host"] is True
        finally:
            shutil.rmtree(os.path.join(LIB, top), ignore_errors=True)

    def test_category_folders_are_not_hosts(self, client, admin_headers, library_tree):
        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}"},
        )
        rows = {e["name"]: e for e in resp.json()["entries"]}
        assert rows["core"]["category_host"] is False

    def test_other_collections_are_never_hosts(self, client, admin_headers, library_tree):
        resp = client.get("/api/files/browse", headers=admin_headers, params={"path": "maps"})
        rows = {e["name"]: e for e in resp.json()["entries"]}
        assert rows[f"Battlemaps-{library_tree}"]["category_host"] is False

    def test_the_browsed_folder_reports_its_own_hosting(
        self, client, admin_headers, library_tree
    ):
        """The same flag about the folder itself, not its children.

        The UI offers the scaffold action from a pane's empty space — which is
        all there is once you have navigated *into* a system folder, and all
        there is at all when that folder is empty. Answering only for child rows
        left it unreachable exactly there.
        """
        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}"},
        )
        assert resp.json()["category_host"] is True

    def test_books_itself_does_not_host_categories(self, client, admin_headers):
        resp = client.get("/api/files/browse", headers=admin_headers, params={"path": "books"})
        # books/ holds systems; scaffolding here would invent systems named
        # after categories.
        assert resp.json()["category_host"] is False

    def test_the_library_root_does_not_host_categories(self, client, admin_headers):
        resp = client.get("/api/files/browse", headers=admin_headers, params={"path": ""})
        assert resp.json()["category_host"] is False

    def test_a_category_folder_does_not_host_categories(
        self, client, admin_headers, library_tree
    ):
        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/core"},
        )
        assert resp.json()["category_host"] is False


class TestSystemFolderMetadata:
    """A books/<system> folder maps to the GameSystem row it represents."""

    def test_system_folder_resolves_to_its_row(self, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        db = SessionLocal()
        found = fs.system_for_folder(db, fs.safe_join(f"books/System-{library_tree}"))
        db.close()
        assert found is not None
        assert found.id == system.id

    def test_category_folder_is_not_a_system(self, library_tree):
        make_game_system(name=f"System-{library_tree}")
        db = SessionLocal()
        found = fs.system_for_folder(db, fs.safe_join(f"books/System-{library_tree}/core"))
        db.close()
        # Only direct children of books/ are systems; deeper folders are
        # categories and carry no system metadata.
        assert found is None

    def test_maps_folder_is_not_a_system(self, library_tree):
        db = SessionLocal()
        found = fs.system_for_folder(db, fs.safe_join(f"maps/Battlemaps-{library_tree}"))
        db.close()
        assert found is None

    def test_browse_marks_a_system_folder_as_editable(self, client, admin_headers, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        resp = client.get("/api/files/browse", headers=admin_headers, params={"path": "books"})
        entry = next(
            e for e in resp.json()["entries"] if e["name"] == f"System-{library_tree}"
        )
        # Without these the UI cannot offer "Edit metadata" on a system folder.
        assert entry["record_id"] == system.id
        assert entry["collection"] == "system"

    def test_unregistered_folder_has_no_record(self, client, admin_headers, library_tree):
        import shutil

        os.makedirs(os.path.join(LIB, "books", f"NoSystem-{library_tree}"), exist_ok=True)
        try:
            resp = client.get("/api/files/browse", headers=admin_headers, params={"path": "books"})
            entry = next(
                e for e in resp.json()["entries"] if e["name"] == f"NoSystem-{library_tree}"
            )
            assert entry["record_id"] is None
            assert entry["collection"] is None
        finally:
            shutil.rmtree(os.path.join(LIB, "books", f"NoSystem-{library_tree}"), ignore_errors=True)


class TestUpload:
    """Uploads are the first path that lets arbitrary bytes into the library."""

    @staticmethod
    def _stream(data: bytes):
        import io

        return io.BytesIO(data)

    def test_uploads_a_book(self, library_tree):
        result = fs.save_upload(
            f"books/System-{library_tree}/core",
            "New Book.pdf",
            self._stream(b"%PDF-1.4 hello"),
        )
        assert result["name"] == "New Book.pdf"
        assert result["size"] == 14
        landed = os.path.join(LIB, f"books/System-{library_tree}/core/New Book.pdf")
        assert os.path.exists(landed)
        with open(landed, "rb") as f:
            assert f.read() == b"%PDF-1.4 hello"

    def test_rejects_a_type_the_collection_does_not_index(self, library_tree):
        """An .mp3 under books/ would be invisible to every view in the app."""
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core", "theme.mp3", self._stream(b"ID3")
            )
        assert exc.value.code == "invalid"

    def test_accepts_audio_under_audio(self, library_tree):
        os.makedirs(os.path.join(LIB, f"audio/Tracks-{library_tree}"), exist_ok=True)
        try:
            result = fs.save_upload(
                f"audio/Tracks-{library_tree}", "theme.mp3", self._stream(b"ID3 data")
            )
            assert result["name"] == "theme.mp3"
        finally:
            import shutil

            shutil.rmtree(os.path.join(LIB, f"audio/Tracks-{library_tree}"), ignore_errors=True)

    def test_strips_a_traversal_attempt_from_the_filename(self, library_tree):
        """The client controls the name, so it is reduced to its final component."""
        result = fs.save_upload(
            f"books/System-{library_tree}/core",
            "../../../../etc/evil.pdf",
            self._stream(b"%PDF"),
        )
        assert result["name"] == "evil.pdf"
        assert result["path"].startswith(f"books/System-{library_tree}/core/")
        # Nothing escaped the library.
        assert os.path.exists(os.path.join(LIB, f"books/System-{library_tree}/core/evil.pdf"))

    def test_rejects_a_hidden_file(self, library_tree):
        """A dotfile upload could reclassify a shelf via a container marker."""
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core",
                ".parent-system-container",
                self._stream(b"x"),
            )
        assert exc.value.code == "invalid"

    def test_rejects_an_empty_file(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core", "empty.pdf", self._stream(b"")
            )
        assert exc.value.code == "invalid"
        # The partial file must not be left behind for the scanner to find.
        assert not os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/core/.empty.pdf.part")
        )

    def test_enforces_the_size_ceiling_and_cleans_up(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core",
                "huge.pdf",
                self._stream(b"x" * 5000),
                max_bytes=1000,
            )
        assert exc.value.code == "too_large"
        leftovers = os.listdir(os.path.join(LIB, f"books/System-{library_tree}/core"))
        assert not any(n.endswith(".part") for n in leftovers), "partial upload left behind"
        assert "huge.pdf" not in leftovers

    def test_suffixes_rather_than_overwriting(self, library_tree):
        _write(f"books/System-{library_tree}/core/dup.pdf", b"original")
        result = fs.save_upload(
            f"books/System-{library_tree}/core",
            "dup.pdf",
            self._stream(b"%PDF new"),
            on_conflict="rename",
        )
        assert result["name"] == "dup (2).pdf"
        with open(os.path.join(LIB, f"books/System-{library_tree}/core/dup.pdf"), "rb") as f:
            assert f.read() == b"original", "an upload must never overwrite"

    def test_recreates_a_dropped_folder_structure(self, library_tree):
        """A folder upload keeps its shape via the browser's relative path."""
        result = fs.save_upload(
            f"books/System-{library_tree}",
            "phb.pdf",
            self._stream(b"%PDF"),
            relative_dir="Core Rules/2024",
        )
        assert result["path"].endswith("Core Rules/2024/phb.pdf")
        assert os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/Core Rules/2024"))

    def test_a_relative_dir_cannot_escape(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}",
                "x.pdf",
                self._stream(b"%PDF"),
                relative_dir="../../../../tmp/evil",
            )
        assert exc.value.code == "forbidden"

    @pytest.mark.parametrize(
        "relative_dir",
        ["..", "sub/../..", "sub\\..\\..", "../adventures", "../core-2", "sub/../../made"],
    )
    def test_a_relative_dir_stays_under_the_destination(
        self, client, admin_headers, library_tree, relative_dir
    ):
        """Still inside the library, but not in the folder that was picked."""
        system = f"books/System-{library_tree}"
        os.makedirs(os.path.join(LIB, system, "core", "sub"))
        before = sorted(os.walk(os.path.join(LIB, system)))
        resp = client.post(
            "/api/files/upload",
            data={"destination": f"{system}/core", "relative_dir": relative_dir},
            files={"file": ("x.pdf", b"%PDF", "application/pdf")},
            headers=admin_headers,
        )
        assert resp.status_code == 403, resp.text
        assert sorted(os.walk(os.path.join(LIB, system))) == before

    def test_a_relative_dir_may_wander_inside_the_destination(self, library_tree):
        result = fs.save_upload(
            f"books/System-{library_tree}", "y.pdf", self._stream(b"%PDF"), relative_dir="a/../b"
        )
        assert result["path"] == f"books/System-{library_tree}/b/y.pdf"

    def test_accepts_a_two_part_archive_suffix(self, library_tree):
        result = fs.save_upload(
            f"maps/Battlemaps-{library_tree}", "pack.tar.gz", self._stream(b"\x1f\x8b")
        )
        assert result["name"] == "pack.tar.gz"

    def test_refuses_outside_the_indexed_collections(self, library_tree):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload("", "stray.pdf", self._stream(b"%PDF"))
        # The library root holds collections, not files.
        assert exc.value.code in ("invalid", "forbidden")

    def test_accepts_an_image_under_tokens(self, library_tree):
        """tokens/ takes images and archives — the one collection arm not yet walked."""
        os.makedirs(os.path.join(LIB, f"tokens/Portraits-{library_tree}"), exist_ok=True)
        try:
            result = fs.save_upload(
                f"tokens/Portraits-{library_tree}", "goblin.png", self._stream(b"\x89PNG")
            )
            assert result["name"] == "goblin.png"
        finally:
            import shutil

            shutil.rmtree(
                os.path.join(LIB, f"tokens/Portraits-{library_tree}"), ignore_errors=True
            )

    def test_a_name_that_reduces_to_nothing_is_rejected(self, library_tree):
        """``../`` strips to ``..``, which is not a filename the library can hold."""
        dest = fs.safe_join(f"books/System-{library_tree}/core")
        for candidate in ("", "   ", "../", "."):
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.validate_upload_name(candidate, dest)
            assert exc.value.code == "invalid"

    def test_a_null_byte_in_the_name_is_rejected(self, library_tree):
        """A NUL truncates the path at the syscall boundary, so it never gets there."""
        dest = fs.safe_join(f"books/System-{library_tree}/core")
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.validate_upload_name("evil\x00.pdf", dest)
        assert exc.value.code == "invalid"

    def test_uploading_onto_a_file_is_rejected(self, library_tree):
        """The destination must be a folder; a file path is a caller mistake."""
        _write(f"books/System-{library_tree}/core/target.pdf")
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core/target.pdf",
                "x.pdf",
                self._stream(b"%PDF"),
            )
        assert exc.value.code == "invalid"

    def test_a_relative_dir_that_cannot_be_created_reports_io_error(
        self, library_tree, monkeypatch
    ):
        """A folder upload that cannot build its tree fails loudly, not silently."""
        monkeypatch.setattr(
            Path, "mkdir", lambda self, **k: (_ for _ in ()).throw(OSError(13, "denied"))
        )
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}",
                "phb.pdf",
                self._stream(b"%PDF"),
                relative_dir="Core/2024",
            )
        assert exc.value.code == "io_error"

    def test_a_read_only_library_is_reported_as_such(self, library_tree, monkeypatch):
        """EROFS is worth its own message: the fix is mounting, not retrying."""
        monkeypatch.setattr(
            fs.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(30, "Read-only"))
        )
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core", "ro.pdf", self._stream(b"%PDF")
            )
        assert exc.value.code == "read_only"
        leftovers = os.listdir(os.path.join(LIB, f"books/System-{library_tree}/core"))
        assert not any(n.endswith(".part") for n in leftovers)

    def test_a_full_disk_is_reported_as_such(self, library_tree, monkeypatch):
        monkeypatch.setattr(
            fs.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(28, "No space"))
        )
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core", "full.pdf", self._stream(b"%PDF")
            )
        assert exc.value.code == "io_error"

    def test_an_unremovable_partial_upload_is_logged_not_raised(
        self, library_tree, monkeypatch
    ):
        """Cleanup is best-effort: the original error must reach the caller."""
        monkeypatch.setattr(
            Path, "unlink", lambda self, *a, **k: (_ for _ in ()).throw(OSError("locked"))
        )
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(
                f"books/System-{library_tree}/core", "empty.pdf", self._stream(b"")
            )
        assert exc.value.code == "invalid"

    def test_endpoint_uploads(self, client, admin_headers, library_tree):
        resp = client.post(
            "/api/files/upload",
            headers=admin_headers,
            data={"destination": f"books/System-{library_tree}/core"},
            files={"file": ("api.pdf", b"%PDF-1.4", "application/pdf")},
        )
        assert resp.status_code == 200
        assert resp.json()["name"] == "api.pdf"

    def test_endpoint_rejects_a_bad_type(self, client, admin_headers, library_tree):
        resp = client.post(
            "/api/files/upload",
            headers=admin_headers,
            data={"destination": f"books/System-{library_tree}/core"},
            files={"file": ("song.mp3", b"ID3", "audio/mpeg")},
        )
        assert resp.status_code == 400

    def test_endpoint_requires_admin(self, client, gm_headers, library_tree):
        resp = client.post(
            "/api/files/upload",
            headers=gm_headers,
            data={"destination": f"books/System-{library_tree}/core"},
            files={"file": ("x.pdf", b"%PDF", "application/pdf")},
        )
        assert resp.status_code == 403

    def test_endpoint_marks_an_expired_token(self, client, admin_id, library_tree):
        """The upload queue refreshes and resends on this header, and fails a
        resend refused with it as too slow rather than signing out."""
        expired = create_token(admin_id, "admin", "admin", expires_minutes=-1)
        resp = client.post(
            "/api/files/upload",
            headers={"Authorization": f"Bearer {expired}"},
            data={"destination": f"books/System-{library_tree}/core"},
            files={"file": ("late.pdf", b"%PDF", "application/pdf")},
        )
        assert resp.status_code == 401
        assert resp.headers["X-Token-Expired"] == "1"
        assert not os.path.exists(os.path.join(LIB, f"books/System-{library_tree}/core/late.pdf"))


class TestDeleteFolder:
    def test_deletes_empty(self, library_tree):
        fs.create_folder(f"books/System-{library_tree}", "temp")
        result = fs.delete_empty_folder(f"books/System-{library_tree}/temp")
        assert not os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/temp"))
        assert result["path"].endswith("temp")

    def test_deletes_marker_only_folder(self, library_tree):
        fs.create_folder(f"books/System-{library_tree}", "tempn", nsfw=True)
        fs.delete_empty_folder(f"books/System-{library_tree}/tempn")
        assert not os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/tempn"))

    def test_refuses_non_empty(self, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.delete_empty_folder(f"books/System-{library_tree}/core")
        assert exc.value.code == "conflict"

    def test_refuses_collection_root(self):
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.delete_empty_folder("books")
        assert exc.value.code == "forbidden"

    def test_nested_empty_folders_count_as_empty(self, library_tree):
        """A shell of empty shells holds nothing a user would miss.

        Deleting it one level at a time would be busywork whose only effect is to
        teach people to click through the guard.
        """
        fs.create_folder(f"books/System-{library_tree}", "outer")
        fs.create_folder(f"books/System-{library_tree}/outer", "inner")
        fs.create_folder(f"books/System-{library_tree}/outer/inner", "deepest")

        fs.delete_empty_folder(f"books/System-{library_tree}/outer")
        assert not os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/outer"))

    def test_orphaned_sidecar_still_counts_as_content(self, library_tree):
        """An .opf with no book beside it is not recognised as a sidecar at all.

        That is deliberate (see ``is_sidecar``): a hand-maintained file whose
        content has gone stays visible and manageable rather than being swept up
        as bookkeeping, so the folder holding it is not "empty".
        """
        _write(f"books/System-{library_tree}/orphans/ghost.opf", b"<opf/>")
        assert fs.folder_has_content(
            Path(os.path.join(LIB, f"books/System-{library_tree}/orphans"))
        )

    def test_paired_sidecars_do_not_keep_a_folder_alive(self, library_tree):
        """Once the book is gone, its former sidecars are all that is left."""
        target = Path(os.path.join(LIB, f"books/System-{library_tree}/paired"))
        _write(f"books/System-{library_tree}/paired/tome.pdf")
        _write(f"books/System-{library_tree}/paired/tome.opf", b"<opf/>")
        assert fs.folder_has_content(target), "the book itself is content"

        os.unlink(target / "tome.pdf")
        # The .opf is now unpaired, so it reads as content in its own right —
        # the same rule, applied consistently, rather than a special case.
        assert fs.folder_has_content(target)

    def test_folder_holding_a_file_has_content(self, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        assert fs.folder_has_content(
            Path(os.path.join(LIB, f"books/System-{library_tree}/core"))
        )

    def test_deeply_nested_file_makes_folder_non_empty(self, library_tree):
        _write(f"books/System-{library_tree}/outer/inner/buried.pdf")
        assert fs.folder_has_content(
            Path(os.path.join(LIB, f"books/System-{library_tree}/outer"))
        )


class TestDeletePath:
    def test_deletes_file_and_its_record(self, library_tree):
        """The record goes with the file: a row pointing at nothing is worse
        than no row, since it shows up in every view as permanently missing."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/gone.pdf")
        book = make_book(
            system.id,
            filename="gone.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/gone.pdf",
        )

        db = SessionLocal()
        result = fs.delete_path(db, f"books/System-{library_tree}/core/gone.pdf")
        db.close()

        assert result["records"] == 1
        assert not os.path.exists(src)
        db = SessionLocal()
        assert db.query(Book).filter(Book.id == book.id).first() is None
        db.close()

    def test_deletes_sidecars_with_their_file(self, library_tree):
        """Sidecars describe the file that just went; leaving them orphans them."""
        src = _write(f"books/System-{library_tree}/core/tome.pdf")
        opf = _write(f"books/System-{library_tree}/core/tome.opf", b"<opf/>")

        db = SessionLocal()
        fs.delete_path(db, f"books/System-{library_tree}/core/tome.pdf")
        db.close()

        assert not os.path.exists(src)
        assert not os.path.exists(opf)

    def test_full_folder_requires_the_typed_name(self, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"books/System-{library_tree}/core")
        finally:
            db.close()
        assert exc.value.code == "confirm_required"
        # Nothing was touched by the refusal.
        assert os.path.exists(os.path.join(LIB, f"books/System-{library_tree}/core/keep.pdf"))

    def test_wrong_name_is_refused(self, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"books/System-{library_tree}/core", confirm_name="Core")
        finally:
            db.close()
        assert exc.value.code == "confirm_required"

    def test_confirmed_name_deletes_the_tree_and_its_records(self, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/doomed.pdf")
        book = make_book(
            system.id,
            filename="doomed.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/doomed.pdf",
        )

        db = SessionLocal()
        result = fs.delete_path(db, f"books/System-{library_tree}/core", confirm_name="core")
        db.close()

        assert result["files"] == 1
        assert result["records"] == 1
        assert not os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/core"))
        db = SessionLocal()
        assert db.query(Book).filter(Book.id == book.id).first() is None
        db.close()

    def test_empty_folder_needs_no_name(self, library_tree):
        fs.create_folder(f"books/System-{library_tree}", "hollow")
        db = SessionLocal()
        fs.delete_path(db, f"books/System-{library_tree}/hollow")
        db.close()
        assert not os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/hollow"))

    def test_refuses_library_root_and_collections(self, library_tree):
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, "books", confirm_name="books")
        finally:
            db.close()
        assert exc.value.code == "forbidden"

    def test_traversal_is_refused(self, library_tree):
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError):
                fs.delete_path(db, "../../etc/passwd")
        finally:
            db.close()


class TestCategoryRelocation:
    def _system_with_book(self, stamp, category="core"):
        system = make_game_system(name=f"System-{stamp}")
        src = _write(f"books/System-{stamp}/core/sheet.pdf")
        book = make_book(
            system.id,
            filename="sheet.pdf",
            filepath=src,
            relative_path=f"books/System-{stamp}/core/sheet.pdf",
            category=category,
        )
        return system, book, src

    def test_creates_the_category_folder_and_moves_the_file(self, library_tree):
        """core -> character-sheet with no such folder yet: it gets created."""
        _system, book, src = self._system_with_book(library_tree)
        book_id = book.id

        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        moved = fs.relocate_book_for_category(db, book, "character-sheet")
        db.commit()
        db.close()

        assert moved is not None
        landed = os.path.join(LIB, f"books/System-{library_tree}/Character Sheets/sheet.pdf")
        assert os.path.exists(landed)
        assert not os.path.exists(src)
        db = SessionLocal()
        refreshed = db.query(Book).filter(Book.id == book_id).first()
        db.close()
        assert refreshed.category == "character-sheet"
        assert refreshed.filepath == landed

    def test_reuses_an_existing_folder_however_it_is_spelled(self, library_tree):
        """A library whose handouts live in "Quick Reference" must not gain a
        second "Handouts" folder splitting one category across two shelves.

        The match is on the folder's *inferred category*, not its name — which is
        the only way an existing shelf under a non-canonical spelling can be
        found at all.
        """
        os.makedirs(
            os.path.join(LIB, f"books/System-{library_tree}/Quick Reference"), exist_ok=True
        )
        _system, book, _src = self._system_with_book(library_tree)
        book_id = book.id

        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        moved = fs.relocate_book_for_category(db, book, "handout")
        db.commit()
        db.close()

        assert moved is not None
        assert os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/Quick Reference/sheet.pdf")
        )
        assert not os.path.isdir(
            os.path.join(LIB, f"books/System-{library_tree}/Handouts")
        ), "the canonical name must not be created when a shelf already covers it"

    def test_read_only_library_is_a_silent_no_op(self, library_tree, monkeypatch):
        """A read-only mount records the category and moves nothing — no error.

        This is the documented behaviour: the user asked to change a category,
        not to move a file, and failing their edit over a move they never
        requested would be the wrong trade.
        """
        _system, book, src = self._system_with_book(library_tree)
        book_id = book.id
        monkeypatch.setattr(os, "access", lambda *a, **k: False)

        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        moved = fs.relocate_book_for_category(db, book, "character-sheet")
        db.close()

        assert moved is None
        assert os.path.exists(src), "the file must stay put on a read-only library"

    def test_no_move_when_already_in_the_right_folder(self, library_tree):
        _system, book, src = self._system_with_book(library_tree)
        book_id = book.id
        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        assert fs.relocate_book_for_category(db, book, "core") is None
        db.close()
        assert os.path.exists(src)

    def test_missing_file_is_a_no_op(self, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        book = make_book(
            system.id,
            filename="ghost.pdf",
            filepath=os.path.join(LIB, f"books/System-{library_tree}/core/ghost.pdf"),
            relative_path=f"books/System-{library_tree}/core/ghost.pdf",
        )
        book_id = book.id
        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        assert fs.relocate_book_for_category(db, book, "adventure") is None
        db.close()

    def test_category_change_through_the_api_moves_the_file(
        self, client, admin_headers, library_tree
    ):
        """The endpoint the metadata editor actually calls."""
        _system, book, src = self._system_with_book(library_tree)
        book_id = book.id

        resp = client.patch(
            f"/api/books/{book_id}",
            json={"category": "adventure"},
            headers=admin_headers,
        )
        assert resp.status_code == 200

        assert not os.path.exists(src)
        assert os.path.exists(
            os.path.join(LIB, f"books/System-{library_tree}/adventures/sheet.pdf")
        ), "an existing 'adventures' folder should be reused"

    def test_unrelated_edit_leaves_the_file_alone(self, client, admin_headers, library_tree):
        _system, book, src = self._system_with_book(library_tree)
        book_id = book.id

        resp = client.patch(
            f"/api/books/{book_id}", json={"title": "Renamed"}, headers=admin_headers
        )
        assert resp.status_code == 200
        assert os.path.exists(src), "a title edit must not move anything"


class TestCategoryRelocationInContainer:
    """Issue #395 — a container folder shifts the system one segment right.

    Layout: ``books/<container>/<system>/<category>/``. The container declares
    itself with a ``.parent-system-container`` marker and owns a GameSystem row
    of its own whose ``parent_id`` is None — which is exactly why "does the row
    at parts[1] have a parent?" was the wrong question to ask.
    """

    @pytest.fixture
    def container_tree(self):
        import shutil

        stamp = str(uuid.uuid4())[:8]
        container, system = f"Container-{stamp}", f"System-{stamp}"
        os.makedirs(os.path.join(LIB, f"books/{container}/{system}/core"), exist_ok=True)
        # The marker is what makes this folder a container of systems.
        open(os.path.join(LIB, f"books/{container}/.parent-system-container"), "wb").close()
        yield stamp, container, system
        shutil.rmtree(os.path.join(LIB, f"books/{container}"), ignore_errors=True)

    def _book(self, tree):
        stamp, container, system = tree
        parent = make_game_system(name=container, slug=f"container-{stamp}")
        child = make_game_system(name=system, slug=f"system-{stamp}", parent_id=parent.id)
        rel = f"books/{container}/{system}/core/tome.pdf"
        src = _write(rel)
        book = make_book(
            child.id,
            filename="tome.pdf",
            filepath=src,
            relative_path=rel,
            category="core",
        )
        return parent, child, book, src

    def test_relocation_stays_inside_the_system_folder(self, container_tree):
        """The file must land under the *system*, not in the container root."""
        _stamp, container, system = container_tree
        _parent, _child, book, src = self._book(container_tree)
        book_id = book.id

        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        moved = fs.relocate_book_for_category(db, book, "adventure")
        db.commit()
        db.close()

        assert moved is not None
        landed = os.path.join(LIB, f"books/{container}/{system}/Adventures/tome.pdf")
        assert os.path.exists(landed)
        assert not os.path.exists(src)
        # The bug: the book escaped its system and landed in the container root.
        assert not os.path.exists(os.path.join(LIB, f"books/{container}/Adventures/tome.pdf"))

    def test_placement_matches_what_the_scanner_would_infer(self, container_tree):
        """A move must agree with the scanner, or the next rescan rewrites it.

        Under a container the category folder is at index 3, so reading it at
        index 2 returned the *system folder's* name as the category and pinned
        the book to the container row.
        """
        from backend.indexer.categories import guess_category

        _stamp, container, system = container_tree
        _parent, child, _book, src = self._book(container_tree)

        db = SessionLocal()
        system_id, category = fs.resolve_book_placement(db, Path(src))
        db.close()

        assert category == guess_category(
            f"books/{container}/{system}/core/tome.pdf", system_depth=3
        )
        assert category == "core"
        assert system_id == child.id, "the nested system owns the book, not the container"

    def test_suffix_declared_container_has_no_marker_file(self):
        """A container declared by name suffix carries no marker on disk.

        The depth then has to come from the DB — the nested system's ``parent_id``
        — so this exercises the fallback the marker test never reaches.
        """
        import shutil

        stamp = str(uuid.uuid4())[:8]
        folder = f"Publisher-{stamp} (parent-system)"
        system = f"System-{stamp}"
        rel = f"books/{folder}/{system}/core/tome.pdf"
        src = _write(rel)
        try:
            # The scanner strips the suffix, so the stored parent name lacks it.
            parent = make_game_system(name=f"Publisher-{stamp}", slug=f"pub-{stamp}")
            child = make_game_system(
                name=system, slug=f"sys-{stamp}", parent_id=parent.id
            )
            book = make_book(
                child.id,
                filename="tome.pdf",
                filepath=src,
                relative_path=rel,
                category="core",
            )
            book_id = book.id

            db = SessionLocal()
            book = db.query(Book).filter(Book.id == book_id).first()
            moved = fs.relocate_book_for_category(db, book, "adventure")
            db.commit()
            db.close()

            assert moved == f"books/{folder}/{system}/Adventures/tome.pdf"
            assert not os.path.exists(os.path.join(LIB, f"books/{folder}/Adventures/tome.pdf"))
        finally:
            shutil.rmtree(os.path.join(LIB, "books", folder), ignore_errors=True)


class TestNestedContainerPlacement:
    """A system two containers deep (issue #413).

    ``_system_depth_for`` used to test only the folder at ``parts[1]`` and stop,
    so a family holding a parent-system holding editions — the layout
    ``_scan_container`` recurses through with ``depth + 1`` — resolved to depth 3
    when the category folder actually sits at index 4. Renaming or moving
    anything beneath it then read the *system* folder as the category and pinned
    every book to the inner container.
    """

    @pytest.fixture
    def nested_tree(self):
        """books/<family>/<parent-system>/<system>/Handouts/<title>/x.pdf."""
        import shutil

        stamp = str(uuid.uuid4())[:8]
        family, parent, system = f"Family-{stamp}", f"Parent-{stamp}", f"5 DE-{stamp}"
        title = "Spielkartenset - Vor- und Nachteile"
        base = f"books/{family}/{parent}/{system}/Handouts/{title}"
        os.makedirs(os.path.join(LIB, base), exist_ok=True)
        # Two nested containers, each declared by its own marker.
        open(os.path.join(LIB, f"books/{family}/.system-family-container"), "wb").close()
        open(
            os.path.join(LIB, f"books/{family}/{parent}/.parent-system-container"), "wb"
        ).close()
        yield stamp, family, parent, system, title
        shutil.rmtree(os.path.join(LIB, f"books/{family}"), ignore_errors=True)

    def _rows(self, tree):
        stamp, family, parent, system, title = tree
        family_row = make_game_system(name=family, slug=f"family-{stamp}")
        parent_row = make_game_system(
            name=parent, slug=f"parent-{stamp}", parent_id=family_row.id
        )
        system_row = make_game_system(
            name=system, slug=f"system-{stamp}", parent_id=parent_row.id
        )
        rel = f"books/{family}/{parent}/{system}/Handouts/{title}/karten.pdf"
        src = _write(rel)
        book = make_book(
            system_row.id,
            filename="karten.pdf",
            filepath=src,
            relative_path=rel,
            category="handout",
        )
        return parent_row, system_row, book, src

    def test_depth_counts_every_container_above_the_system(self, nested_tree):
        """Two containers put the category folder at index 4, not 3."""
        _stamp, family, parent, system, title = nested_tree
        db = SessionLocal()
        depth = fs.placement._system_depth_for(
            db, f"books/{family}/{parent}/{system}/Handouts/{title}/karten.pdf".split("/")
        )
        db.close()
        assert depth == 4

    def test_placement_matches_what_the_scanner_would_infer(self, nested_tree):
        """The scanner walks this tree with ``system_depth=2 + depth`` = 4."""
        from backend.indexer.categories import guess_category

        _stamp, family, parent, system, title = nested_tree
        _parent_row, system_row, _book, src = self._rows(nested_tree)

        db = SessionLocal()
        system_id, category = fs.resolve_book_placement(db, Path(src))
        db.close()

        rel = f"books/{family}/{parent}/{system}/Handouts/{title}/karten.pdf"
        assert category == guess_category(rel, system_depth=4)
        assert category == "handout"
        assert system_id == system_row.id, "the innermost system owns the book"

    def test_folder_rename_keeps_system_and_category(self, nested_tree):
        """The reported bug: a folder rename silently reclassified the rows.

        ``relative_path`` was updated correctly and the response read as success,
        while ``game_system`` became the inner container and ``category`` the
        slug of the system folder's own name.
        """
        _stamp, family, parent, system, title = nested_tree
        _parent_row, system_row, book, _src = self._rows(nested_tree)
        book_id = book.id

        db = SessionLocal()
        result = fs.rename_path(
            db,
            f"books/{family}/{parent}/{system}/Handouts/{title}",
            "Spielkartenset Vor- & Nachteile",
        )
        db.close()

        assert result["records"] == 1
        db = SessionLocal()
        row = db.query(Book).filter(Book.id == book_id).first()
        assert row.relative_path == (
            f"books/{family}/{parent}/{system}/Handouts/"
            "Spielkartenset Vor- & Nachteile/karten.pdf"
        )
        assert row.category == "handout", "the rename must not rewrite the category"
        assert row.game_system_id == system_row.id, "must not fall back to the container"
        db.close()

    def test_container_known_only_to_the_db_is_still_a_container(self):
        """Neither marker nor suffix on disk — the parent link is all there is.

        A container declared by suffix and later renamed leaves nothing on disk
        to read, so the depth has to come from the nested system's ``parent_id``.
        This is the fallback branch the marker and suffix cases never reach.
        """
        import shutil

        stamp = str(uuid.uuid4())[:8]
        container, system = f"Plain-{stamp}", f"Edition-{stamp}"
        rel = f"books/{container}/{system}/core/tome.pdf"
        src = _write(rel)
        try:
            parent = make_game_system(name=container, slug=f"plain-{stamp}")
            child = make_game_system(
                name=system, slug=f"edition-{stamp}", parent_id=parent.id
            )
            db = SessionLocal()
            system_id, category = fs.resolve_book_placement(db, Path(src))
            db.close()
            assert category == "core", "the category folder sits one level deeper"
            assert system_id == child.id, "the nested system owns the book"
        finally:
            shutil.rmtree(os.path.join(LIB, "books", container), ignore_errors=True)

    def test_unregistered_nested_system_falls_back_to_the_container(self, nested_tree):
        """A folder with no row of its own must not orphan the book.

        The system is matched by name, and a folder the scanner has not reached
        yet has none. Rather than leaving ``game_system_id`` unset, the nearest
        registered ancestor keeps the book on a shelf.
        """
        _stamp, family, parent, _system, _title = nested_tree
        family_row = make_game_system(name=family, slug=f"fam-only-{_stamp}")
        rel = f"books/{family}/{parent}/Unregistered-{_stamp}/core/tome.pdf"
        src = _write(rel)
        db = SessionLocal()
        system_id, _category = fs.resolve_book_placement(db, Path(src))
        db.close()
        assert system_id == family_row.id

    def test_move_keeps_system_and_category(self, nested_tree):
        """``/api/files/move`` re-infers from the destination too (issue #413)."""
        _stamp, family, parent, system, title = nested_tree
        _parent_row, system_row, book, _src = self._rows(nested_tree)
        book_id = book.id
        # Move the file up out of its per-title folder, into the category folder.
        dest = f"books/{family}/{parent}/{system}/Handouts"

        db = SessionLocal()
        result = fs.move_paths(
            db, [f"{dest}/{title}/karten.pdf"], dest
        )
        db.close()

        assert result.count == 1
        db = SessionLocal()
        row = db.query(Book).filter(Book.id == book_id).first()
        assert row.category == "handout"
        assert row.game_system_id == system_row.id
        db.close()


class TestScannerNamedContainerChildren:
    """A container child matched the way the *scanner* actually names it (issue #434).

    ``_register_system`` keys a child row on the slug ``<container>--<folder>``
    and gives it a display name that is rarely the bare folder name: a
    parent-system shelf stores "{container} {folder}" ("D&D" + "5e" →
    "D&D 5e"), a one-page shelf prettifies the folder, and any of them may have
    been renamed by hand afterwards. Matching only on the bare folder name and
    slug therefore missed the child and fell back to the *container*, silently
    moving every renamed or moved book onto the parent row — while the response
    still reported ``records: N`` as though it had succeeded.

    The category half of #413 shipped correctly; this is the system half.
    """

    @pytest.fixture
    def parent_tree(self):
        """books/<container>/<edition folder>/Core/ under a parent-system marker."""
        import shutil

        stamp = str(uuid.uuid4())[:8]
        container, folder = f"Check-{stamp}", "9 XX"
        rel = f"books/{container}/{folder}/Core/Check Book.pdf"
        src = _write(rel)
        open(
            os.path.join(LIB, f"books/{container}/.parent-system-container"), "wb"
        ).close()
        yield stamp, container, folder, rel, src
        shutil.rmtree(os.path.join(LIB, "books", container), ignore_errors=True)

    def _rows(self, tree, *, child_name=None):
        """The rows a scan of ``parent_tree`` leaves behind.

        Name and slug both follow ``_register_system``: the edition's display
        name is "{container} {folder}" and its slug is namespaced under the
        container's, which is what makes the bare-folder-name lookup miss.
        """
        stamp, container, folder, rel, src = tree
        parent = make_game_system(name=container, slug=f"check-{stamp}")
        child = make_game_system(
            name=child_name or f"{container} {folder}",
            slug=f"check-{stamp}--{folder.lower().replace(' ', '-')}",
            parent_id=parent.id,
        )
        book = make_book(
            child.id,
            filename="Check Book.pdf",
            filepath=src,
            relative_path=rel,
            category="core",
        )
        return parent, child, book

    def test_placement_resolves_the_edition_not_the_container(self, parent_tree):
        _stamp, _container, _folder, _rel, src = parent_tree
        _parent, child, _book = self._rows(parent_tree)

        db = SessionLocal()
        system_id, category = fs.resolve_book_placement(db, Path(src))
        db.close()

        assert category == "core"
        assert system_id == child.id, "the edition owns the book, not the container"

    def test_rename_keeps_the_edition(self, parent_tree):
        """The reported reproduction: rename a book, watch it change systems."""
        _stamp, _container, _folder, rel, _src = parent_tree
        _parent, child, book = self._rows(parent_tree)
        book_id = book.id

        db = SessionLocal()
        result = fs.rename_path(db, rel, "Check Book & Renamed.pdf")
        db.close()

        assert result["records"] == 1
        db = SessionLocal()
        row = db.query(Book).filter(Book.id == book_id).first()
        assert row.category == "core"
        assert row.game_system_id == child.id, "the rename reassigned it to the container"
        db.close()

    def test_move_keeps_the_edition(self, parent_tree):
        """``/api/files/move`` re-infers from the destination the same way."""
        _stamp, container, folder, rel, _src = parent_tree
        _parent, child, book = self._rows(parent_tree)
        book_id = book.id
        dest = f"books/{container}/{folder}/Supplements"
        os.makedirs(os.path.join(LIB, dest), exist_ok=True)

        db = SessionLocal()
        result = fs.move_paths(db, [rel], dest)
        db.close()

        assert result.count == 1
        db = SessionLocal()
        row = db.query(Book).filter(Book.id == book_id).first()
        assert row.category == "supplement", "the category half of #413 still holds"
        assert row.game_system_id == child.id, "the move reassigned it to the container"
        db.close()

    def test_renamed_child_system_is_still_matched(self, parent_tree):
        """A hand-renamed edition keeps its slug, which is what identifies it.

        "Dungeons & Dragons 2e" renamed to "Advanced Dungeons & Dragons" no
        longer resembles its folder at all, so a name-only lookup cannot find it.
        """
        _stamp, _container, _folder, _rel, src = parent_tree
        _parent, child, _book = self._rows(parent_tree, child_name="Advanced Check Rules")

        db = SessionLocal()
        system_id, _category = fs.resolve_book_placement(db, Path(src))
        db.close()

        assert system_id == child.id

    def test_one_page_child_is_matched_by_its_prettified_name(self):
        """A one-page shelf prettifies its children ("honey-heist" → "Honey Heist")."""
        import shutil

        stamp = str(uuid.uuid4())[:8]
        # Stamped so the prettified name cannot collide with the identically
        # named system the indexer tests create in the shared session DB.
        container, folder = f"Jam-{stamp}", f"honey-heist-{stamp}"
        rel = f"books/{container}/{folder}/core/rules.pdf"
        src = _write(rel)
        open(os.path.join(LIB, f"books/{container}/.one-page-container"), "wb").close()
        try:
            parent = make_game_system(name=container, slug=f"jam-{stamp}")
            child = make_game_system(
                name=prettify_collection_name(folder),
                slug=f"jam-{stamp}--{folder}",
                parent_id=parent.id,
            )
            db = SessionLocal()
            system_id, category = fs.resolve_book_placement(db, Path(src))
            db.close()
            assert category == "core"
            assert system_id == child.id
        finally:
            shutil.rmtree(os.path.join(LIB, "books", container), ignore_errors=True)


# ---------------------------------------------------------------------------
# Read-only library
# ---------------------------------------------------------------------------


class TestReadOnly:
    def test_readonly_mount_gives_actionable_error(self, library_tree, monkeypatch):
        """A read-only mount must explain itself, not surface a raw OSError."""
        monkeypatch.setattr(os, "access", lambda *a, **k: False)
        monkeypatch.setattr(fs.paths, "_on_read_only_mount", lambda path: True)
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.create_folder(f"books/System-{library_tree}", "nope")
        assert exc.value.code == "read_only"
        assert "read-only" in exc.value.message.lower()


# ---------------------------------------------------------------------------
# HTTP surface — auth and wiring
# ---------------------------------------------------------------------------


class TestEndpointAuth:
    @pytest.mark.parametrize(
        "method,path,payload",
        [
            ("get", "/api/files/browse", None),
            ("post", "/api/files/move", {"sources": ["a"], "destination": "b"}),
            ("post", "/api/files/rename", {"path": "a", "new_name": "b"}),
            ("post", "/api/files/folder", {"parent": "books", "name": "x"}),
            ("put", "/api/files/folder/markers", {"path": "books", "nsfw": True}),
            ("post", "/api/files/delete", {"path": "books/x"}),
            ("get", "/api/files/folder/contents", None),
        ],
    )
    def test_requires_auth(self, client, method, path, payload):
        resp = getattr(client, method)(path, json=payload) if payload else getattr(client, method)(path)
        assert resp.status_code in (401, 403)

    def test_player_forbidden(self, client, player_headers, library_tree):
        resp = client.get("/api/files/browse", headers=player_headers)
        assert resp.status_code == 403

    def test_gm_forbidden(self, client, gm_headers, library_tree):
        resp = client.post(
            "/api/files/folder",
            headers=gm_headers,
            json={"parent": "books", "name": "gm-should-not"},
        )
        assert resp.status_code == 403


class TestBrowseEndpoint:
    def test_browse_root_lists_collections(self, client, admin_headers, library_tree):
        resp = client.get("/api/files/browse", headers=admin_headers)
        assert resp.status_code == 200
        data = resp.json()
        names = {e["name"] for e in data["entries"]}
        assert "books" in names
        assert data["parent"] is None

    def test_browse_shows_indexed_state(self, client, admin_headers, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/known.pdf")
        make_book(
            system.id, title="Known Book", filepath=src, filename="known.pdf",
            relative_path=f"books/System-{library_tree}/core/known.pdf",
        )
        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/core"},
        )
        assert resp.status_code == 200
        entry = next(e for e in resp.json()["entries"] if e["name"] == "known.pdf")
        assert entry["title"] == "Known Book"
        assert entry["collection"] == "books"

    def test_browse_says_which_folders_can_be_written(
        self, client, admin_headers, library_tree, monkeypatch
    ):
        # Patched rather than chmod'ed: the tests may run as root, which
        # os.access answers yes for whatever the mode is.
        locked = str(Path(LIBRARY_PATH) / f"books/System-{library_tree}/core")
        real = os.access
        monkeypatch.setattr(
            os, "access", lambda p, mode, **kw: str(p) != locked and real(p, mode, **kw)
        )
        _write(f"books/System-{library_tree}/open/a.pdf")
        _write(f"books/System-{library_tree}/loose.pdf")

        def browse(path):
            return client.get(
                "/api/files/browse", headers=admin_headers, params={"path": path}
            ).json()

        listing = browse(f"books/System-{library_tree}")
        writable = {e["name"]: e["writable"] for e in listing["entries"]}
        assert listing["writable"] is True
        assert (writable["core"], writable["open"], writable["loose.pdf"]) == (False, True, None)
        assert browse(f"books/System-{library_tree}/core")["writable"] is False

    def test_browse_hides_marker_files(self, client, admin_headers, library_tree):
        fs.create_folder(f"books/System-{library_tree}", "hidden-markers", nsfw=True)
        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/hidden-markers"},
        )
        assert resp.json()["entries"] == []

    def test_browse_reports_folder_markers(self, client, admin_headers, library_tree):
        fs.set_folder_markers(f"books/System-{library_tree}/core", nsfw=True)
        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}"},
        )
        core = next(e for e in resp.json()["entries"] if e["name"] == "core")
        assert core["nsfw"] is True
        assert core["is_dir"] is True
        fs.set_folder_markers(f"books/System-{library_tree}/core", nsfw=False)

    def test_browse_caps_a_huge_folder(self, client, admin_headers, library_tree):
        """A folder with more files than the cap returns a bounded page.

        Without this, a 40,000-file shelf would serialise every entry into one
        response and hand the browser a list it cannot usefully render.
        """
        big = f"books/System-{library_tree}/big"
        os.makedirs(os.path.join(LIB, big), exist_ok=True)
        for i in range(30):
            _write(f"{big}/file-{i:03d}.pdf")

        resp = client.get(
            "/api/files/browse", headers=admin_headers, params={"path": big, "limit": 10}
        )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["entries"]) == 10
        # The true size is still reported, so the UI can say what it is hiding.
        assert data["total"] == 30
        assert data["truncated"] is True

    def test_browse_reports_untruncated_when_it_fits(self, client, admin_headers, library_tree):
        _write(f"books/System-{library_tree}/core/only.pdf")
        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/core"},
        )
        data = resp.json()
        assert data["truncated"] is False
        assert data["total"] == len(data["entries"])

    def test_browse_does_not_load_descendant_records(self, client, admin_headers, library_tree):
        """Listing a folder must not pull in records for its whole subtree.

        The listing only shows one folder's children, so loading every
        descendant's row was pure waste — and on a system folder holding
        thousands of books, the dominant cost of opening it.
        """
        system = make_game_system(name=f"System-{library_tree}")
        deep_dir = os.path.join(LIB, f"books/System-{library_tree}/core/nested")
        os.makedirs(deep_dir, exist_ok=True)
        deep = _write(f"books/System-{library_tree}/core/nested/deep.pdf")
        make_book(
            system.id,
            title="Deep Book",
            filepath=deep,
            filename="deep.pdf",
            relative_path=f"books/System-{library_tree}/core/nested/deep.pdf",
        )

        resp = client.get(
            "/api/files/browse",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/core"},
        )
        names = {e["name"]: e for e in resp.json()["entries"]}
        # The nested folder is listed, but the book inside it is not.
        assert "nested" in names
        assert "deep.pdf" not in names

    def test_child_count_is_capped(self, library_tree):
        """Counting stops at the cap so a huge folder costs a peek, not a walk."""
        from backend.routers.files import core

        big = os.path.join(LIB, f"books/System-{library_tree}/counted")
        os.makedirs(big, exist_ok=True)
        for i in range(12):
            _write(f"books/System-{library_tree}/counted/f{i}.pdf")

        monkeyed = core.CHILD_COUNT_CAP
        try:
            core.CHILD_COUNT_CAP = 5
            assert core._child_count(Path(big)) == 5
        finally:
            core.CHILD_COUNT_CAP = monkeyed

    def test_child_count_none_when_unreadable(self, library_tree):
        """An unreadable folder reports no count rather than a misleading zero."""
        from backend.routers.files import core

        assert core._child_count(Path(os.path.join(LIB, "books", "does-not-exist"))) is None

    def test_browse_traversal_rejected(self, client, admin_headers):
        resp = client.get(
            "/api/files/browse", headers=admin_headers, params={"path": "../../etc"}
        )
        assert resp.status_code == 403

    def test_browse_missing_folder_404(self, client, admin_headers):
        resp = client.get(
            "/api/files/browse", headers=admin_headers, params={"path": "books/nope-xyz"}
        )
        assert resp.status_code == 404


class TestMutationEndpoints:
    def test_move_endpoint(self, client, admin_headers, library_tree):
        _write(f"books/System-{library_tree}/core/api-move.pdf")
        resp = client.post(
            "/api/files/move",
            headers=admin_headers,
            json={
                "sources": [f"books/System-{library_tree}/core/api-move.pdf"],
                "destination": f"books/System-{library_tree}/adventures",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["count"] == 1

    def test_rename_endpoint(self, client, admin_headers, library_tree):
        _write(f"books/System-{library_tree}/core/api-rename.pdf")
        resp = client.post(
            "/api/files/rename",
            headers=admin_headers,
            json={
                "path": f"books/System-{library_tree}/core/api-rename.pdf",
                "new_name": "renamed.pdf",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["to"].endswith("renamed.pdf")

    def test_create_folder_endpoint(self, client, admin_headers, library_tree):
        resp = client.post(
            "/api/files/folder",
            headers=admin_headers,
            json={
                "parent": "books",
                "name": f"api-folder-{library_tree}",
                "container_kind": "publisher",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["container_kind"] == "publisher"
        shutil.rmtree(os.path.join(LIB, "books", f"api-folder-{library_tree}"), ignore_errors=True)

    def test_create_folder_conflict_409(self, client, admin_headers, library_tree):
        resp = client.post(
            "/api/files/folder",
            headers=admin_headers,
            json={"parent": f"books/System-{library_tree}", "name": "core"},
        )
        assert resp.status_code == 409

    def test_markers_endpoint(self, client, admin_headers, library_tree):
        resp = client.put(
            "/api/files/folder/markers",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/adventures", "nsfw": True},
        )
        assert resp.status_code == 200
        assert resp.json()["nsfw"] is True

    @pytest.mark.parametrize(
        "route,body",
        [
            ("/api/files/folder", lambda t: {"parent": "books/\ud800", "name": "x"}),
            ("/api/files/folder", lambda t: {"parent": "books", "name": "a\ud800"}),
            ("/api/files/rename", lambda t: {"path": "books/\ud800", "new_name": "x"}),
            (
                "/api/files/rename",
                lambda t: {"path": f"books/System-{t}/core", "new_name": "\ud800"},
            ),
            (
                "/api/files/move",
                lambda t: {"sources": ["books/\ud800"], "destination": f"books/System-{t}"},
            ),
            ("/api/files/delete", lambda t: {"path": "books/\ud800"}),
        ],
    )
    def test_a_lone_surrogate_is_refused(
        self, client, admin_headers, library_tree, route, body
    ):
        # Sent as escaped JSON, as a browser would: the text itself is not UTF-8.
        resp = client.post(
            route,
            headers={**admin_headers, "Content-Type": "application/json"},
            content=json.dumps(body(library_tree)),
        )
        assert resp.status_code == 422, resp.text

    @pytest.mark.parametrize("path", ["books/\ud800", "books/a\ud800b/c"])
    def test_safe_join_refuses_a_lone_surrogate(self, path):
        with pytest.raises(fs.LibraryFSError) as raised:
            fs.safe_join(path)
        assert raised.value.code == "invalid"

    def test_delete_folder_endpoint(self, client, admin_headers, library_tree):
        fs.create_folder(f"books/System-{library_tree}", "api-delete")
        resp = client.request(
            "DELETE",
            "/api/files/folder",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/api-delete"},
        )
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Metadata sidecars — hidden from the listing, carried on move/rename (#300)
# ---------------------------------------------------------------------------


class TestSidecarRecognition:
    """``is_sidecar`` decides what the file manager hides, so its edges matter."""

    @pytest.mark.parametrize(
        "name",
        ["guide.opf", "guide.nfo", "guide.grimoire.json", "guide.grimoire.yaml", "guide.cover.jpg"],
    )
    def test_a_paired_companion_is_a_sidecar(self, library_tree, name):
        folder = f"books/System-{library_tree}/core"
        _write(f"{folder}/guide.pdf")
        path = Path(_write(f"{folder}/{name}"))
        assert fs.is_sidecar(path) is True

    def test_an_orphan_is_not_hidden(self, library_tree):
        """Nothing may silently disappear: with no guide.pdf, the .opf is a real file."""
        path = Path(_write(f"books/System-{library_tree}/core/orphan.opf"))
        assert fs.is_sidecar(path) is False

    def test_content_is_never_a_sidecar(self, library_tree):
        path = Path(_write(f"books/System-{library_tree}/core/guide.pdf"))
        assert fs.is_sidecar(path) is False

    def test_a_plain_jpg_beside_a_book_stays_visible(self, library_tree):
        """Only ``.cover.jpg`` is ours. A bare .jpg could be library content."""
        folder = f"books/System-{library_tree}/core"
        _write(f"{folder}/guide.pdf")
        path = Path(_write(f"{folder}/guide.jpg"))
        assert fs.is_sidecar(path) is False

    def test_compound_suffix_resolves_to_the_content_stem(self):
        assert fs.sidecar_stem("guide.grimoire.yaml") == "guide"
        assert fs.sidecar_stem("guide.cover.jpg") == "guide"
        assert fs.sidecar_stem("guide.pdf") is None

    def test_a_dotted_filename_still_pairs(self, library_tree):
        folder = f"books/System-{library_tree}/core"
        _write(f"{folder}/Vol.2 Guide.pdf")
        path = Path(_write(f"{folder}/Vol.2 Guide.opf"))
        assert fs.is_sidecar(path) is True


class TestSidecarsHiddenFromBrowse:
    def test_listing_omits_sidecars_but_keeps_the_book(
        self, client, admin_headers, library_tree
    ):
        folder = f"books/System-{library_tree}/core"
        _write(f"{folder}/guide.pdf")
        for name in ("guide.opf", "guide.nfo", "guide.grimoire.yaml", "guide.cover.jpg"):
            _write(f"{folder}/{name}")

        resp = client.get("/api/files/browse", params={"path": folder}, headers=admin_headers)
        assert resp.status_code == 200
        names = [e["name"] for e in resp.json()["entries"]]
        assert names == ["guide.pdf"]

    def test_total_reflects_the_hidden_ones(self, client, admin_headers, library_tree):
        """``total`` drives the 'showing x of y' hint, so it must not count hidden files."""
        folder = f"books/System-{library_tree}/core"
        _write(f"{folder}/guide.pdf")
        _write(f"{folder}/guide.opf")

        resp = client.get("/api/files/browse", params={"path": folder}, headers=admin_headers)
        assert resp.json()["total"] == 1

    def test_an_orphan_sidecar_is_still_listed(self, client, admin_headers, library_tree):
        folder = f"books/System-{library_tree}/core"
        _write(f"{folder}/orphan.opf")

        resp = client.get("/api/files/browse", params={"path": folder}, headers=admin_headers)
        names = [e["name"] for e in resp.json()["entries"]]
        assert "orphan.opf" in names


class TestSidecarsFollowTheirContent:
    def test_move_carries_every_sidecar(self, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core"
        src = _write(f"{folder}/guide.pdf")
        for name in ("guide.opf", "guide.nfo", "guide.grimoire.yaml", "guide.cover.jpg"):
            _write(f"{folder}/{name}")
        make_book(system.id, filename="guide.pdf", filepath=src)

        db = SessionLocal()
        try:
            dest = f"books/System-{library_tree}/adventures"
            result = fs.move_paths(db, [f"{folder}/guide.pdf"], dest)
            assert result.count == 1
        finally:
            db.close()

        for name in ("guide.opf", "guide.nfo", "guide.grimoire.yaml", "guide.cover.jpg"):
            assert os.path.isfile(os.path.join(LIB, f"{dest}/{name}")), f"{name} left behind"
            assert not os.path.exists(os.path.join(LIB, f"{folder}/{name}"))

    def test_rename_restems_the_sidecars(self, library_tree):
        """The pairing is by stem, so a rename that skips this silently breaks it."""
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core"
        src = _write(f"{folder}/guide.pdf")
        _write(f"{folder}/guide.opf")
        _write(f"{folder}/guide.cover.jpg")
        make_book(system.id, filename="guide.pdf", filepath=src)

        db = SessionLocal()
        try:
            fs.rename_path(db, f"{folder}/guide.pdf", "Monster Manual.pdf")
        finally:
            db.close()

        assert os.path.isfile(os.path.join(LIB, f"{folder}/Monster Manual.opf"))
        assert os.path.isfile(os.path.join(LIB, f"{folder}/Monster Manual.cover.jpg"))
        assert not os.path.exists(os.path.join(LIB, f"{folder}/guide.opf"))

    def test_a_conflict_renamed_move_restems_too(self, library_tree):
        """``on_conflict='rename'`` changes the stem mid-move; sidecars must follow it."""
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core"
        dest = f"books/System-{library_tree}/adventures"
        src = _write(f"{folder}/guide.pdf")
        _write(f"{folder}/guide.opf")
        _write(f"{dest}/guide.pdf")  # forces the conflict
        make_book(system.id, filename="guide.pdf", filepath=src)

        db = SessionLocal()
        try:
            result = fs.move_paths(db, [f"{folder}/guide.pdf"], dest, on_conflict="rename")
            assert result.count == 1
            landed = Path(result.moved[0]["to"]).name
        finally:
            db.close()

        stem = landed[: -len(".pdf")]
        assert os.path.isfile(os.path.join(LIB, f"{dest}/{stem}.opf"))

    def test_an_orphan_sidecar_is_not_dragged_along(self, library_tree):
        """Only sidecars of the moved file move; an unrelated .opf stays put."""
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core"
        src = _write(f"{folder}/guide.pdf")
        _write(f"{folder}/other.opf")
        make_book(system.id, filename="guide.pdf", filepath=src)

        db = SessionLocal()
        try:
            fs.move_paths(db, [f"{folder}/guide.pdf"], f"books/System-{library_tree}/adventures")
        finally:
            db.close()

        assert os.path.isfile(os.path.join(LIB, f"{folder}/other.opf"))

    def test_folder_move_keeps_sidecars_with_their_books(self, library_tree):
        """A folder move carries contents wholesale - sidecars need no special work."""
        system = make_game_system(name=f"System-{library_tree}")
        sub = f"books/System-{library_tree}/core/boxed"
        src = _write(f"{sub}/guide.pdf")
        _write(f"{sub}/guide.opf")
        make_book(system.id, filename="guide.pdf", filepath=src)

        db = SessionLocal()
        try:
            fs.move_paths(db, [sub], f"books/System-{library_tree}/adventures")
        finally:
            db.close()

        moved = f"books/System-{library_tree}/adventures/boxed"
        assert os.path.isfile(os.path.join(LIB, f"{moved}/guide.pdf"))
        assert os.path.isfile(os.path.join(LIB, f"{moved}/guide.opf"))


class TestSidecarCarryEdgeCases:
    """The failure paths: a sidecar problem must never cost the content file."""

    def test_a_colliding_sidecar_is_left_behind_not_clobbered(self, library_tree):
        """The destination's own .opf belongs to whatever is already there."""
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core"
        dest = f"books/System-{library_tree}/adventures"
        src = _write(f"{folder}/guide.pdf")
        _write(f"{folder}/guide.opf", b"the moving one")
        _write(f"{dest}/guide.opf", b"already there")
        make_book(system.id, filename="guide.pdf", filepath=src)

        db = SessionLocal()
        try:
            result = fs.move_paths(db, [f"{folder}/guide.pdf"], dest)
            assert result.count == 1
        finally:
            db.close()

        # The book moved; the colliding sidecar stayed put on both sides.
        assert os.path.isfile(os.path.join(LIB, f"{dest}/guide.pdf"))
        with open(os.path.join(LIB, f"{dest}/guide.opf"), "rb") as fh:
            assert fh.read() == b"already there"
        with open(os.path.join(LIB, f"{folder}/guide.opf"), "rb") as fh:
            assert fh.read() == b"the moving one"

    def test_an_unreadable_sidecar_does_not_fail_the_move(self, library_tree, monkeypatch):
        """A metadata file must never block the content file it describes."""
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core"
        src = _write(f"{folder}/guide.pdf")
        _write(f"{folder}/guide.opf")
        make_book(system.id, filename="guide.pdf", filepath=src)

        real_replace = os.replace

        def _boom(a, b, *args, **kwargs):
            if str(a).endswith(".opf"):
                raise OSError(13, "Permission denied")
            return real_replace(a, b, *args, **kwargs)

        monkeypatch.setattr(os, "replace", _boom)

        db = SessionLocal()
        try:
            dest = f"books/System-{library_tree}/adventures"
            result = fs.move_paths(db, [f"{folder}/guide.pdf"], dest)
            assert result.count == 1
        finally:
            db.close()

        assert os.path.isfile(os.path.join(LIB, f"{dest}/guide.pdf"))

    def test_sidecars_are_restored_when_the_relink_fails(self, library_tree, monkeypatch):
        """A rolled-back move must put the sidecars back with the content."""
        system = make_game_system(name=f"System-{library_tree}")
        folder = f"books/System-{library_tree}/core"
        src = _write(f"{folder}/guide.pdf")
        _write(f"{folder}/guide.opf")
        # relative_path as well as filepath: the lookup that finds this row
        # matches on the relative path, and the indexer always writes both from
        # the same walk, so a row carrying only one is not a state the library
        # can actually be in.
        make_book(
            system.id, filename="guide.pdf", filepath=src,
            relative_path=f"{folder}/guide.pdf",
        )

        monkeypatch.setattr(
            fs, "_relink", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
        )

        db = SessionLocal()
        try:
            result = fs.move_paths(
                db, [f"{folder}/guide.pdf"], f"books/System-{library_tree}/adventures"
            )
        finally:
            db.close()
        assert result.count == 0 and len(result.skipped) == 1

        # Both the book and its sidecar are back where they started.
        assert os.path.isfile(os.path.join(LIB, f"{folder}/guide.pdf"))
        assert os.path.isfile(os.path.join(LIB, f"{folder}/guide.opf"))

    def test_sidecars_for_lists_only_what_exists(self, library_tree):
        folder = f"books/System-{library_tree}/core"
        content = Path(_write(f"{folder}/guide.pdf"))
        _write(f"{folder}/guide.opf")

        found = {p.name for p in fs.sidecars_for(content)}

        assert found == {"guide.opf"}


class TestDeleteEndpoint:
    def test_deletes_a_file(self, client, admin_headers, library_tree):
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/spare.pdf")
        make_book(
            system.id,
            filename="spare.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/spare.pdf",
        )

        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/core/spare.pdf", "delete_files": True},
        )

        assert resp.status_code == 200
        assert resp.json()["records"] == 1
        assert resp.json()["files_deleted"] is True
        assert not os.path.exists(src)

    def test_full_folder_without_a_name_is_428(self, client, admin_headers, library_tree):
        """The UI keys its type-the-name prompt off this status."""
        _write(f"books/System-{library_tree}/core/keep.pdf")

        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/core", "delete_files": True},
        )

        assert resp.status_code == 428
        assert "core" in resp.json()["detail"]
        assert os.path.exists(os.path.join(LIB, f"books/System-{library_tree}/core/keep.pdf"))

    def test_full_folder_with_the_name_succeeds(self, client, admin_headers, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")

        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={
                "path": f"books/System-{library_tree}/core",
                "confirm_name": "core",
                "delete_files": True,
            },
        )

        assert resp.status_code == 200
        assert resp.json()["files"] == 1
        assert not os.path.isdir(os.path.join(LIB, f"books/System-{library_tree}/core"))

    def test_collection_root_is_403(self, client, admin_headers, library_tree):
        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={"path": "books", "confirm_name": "books", "delete_files": True},
        )
        assert resp.status_code == 403

    def test_missing_path_is_404(self, client, admin_headers, library_tree):
        """Only when files are being deleted: there is nothing there to unlink."""
        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/nope.pdf", "delete_files": True},
        )
        assert resp.status_code == 404

    def test_delete_folder_route_shares_the_behaviour(self, client, admin_headers, library_tree):
        """DELETE /folder and POST /delete are one handler; both must guard."""
        _write(f"books/System-{library_tree}/core/keep.pdf")

        refused = client.request(
            "DELETE",
            "/api/files/folder",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/core"},
        )
        assert refused.status_code == 428

        ok = client.request(
            "DELETE",
            "/api/files/folder",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/core", "confirm_name": "core"},
        )
        assert ok.status_code == 200


class TestSoftDeleteEndpoint:
    """`delete_files` false (the default): rows go, files stay, a rescan re-adds.

    The mode exists for libraries where the file is not the problem (a
    `.grimoireignore` was just added, or something was removed from disk outside
    Grimoire), so its tests care most about what it *doesn't* touch.
    """

    def test_default_removes_the_record_and_keeps_the_file(
        self, client, admin_headers, library_tree
    ):
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/spare.pdf")
        book = make_book(
            system.id,
            filename="spare.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/spare.pdf",
        )

        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/core/spare.pdf"},
        )

        assert resp.status_code == 200
        body = resp.json()
        assert body["records"] == 1
        # Nothing was unlinked, and the response says so rather than reporting a
        # file count of 0 that the UI would have to interpret.
        assert body["files"] == 0
        assert body["files_deleted"] is False
        assert os.path.exists(src)

        db = SessionLocal()
        try:
            assert db.get(Book, book.id) is None
        finally:
            db.close()

    def test_forgets_a_record_whose_file_is_already_gone(
        self, client, admin_headers, library_tree
    ):
        """The reason this mode skips the exists-on-disk check.

        A file removed outside Grimoire leaves a row pointing at nothing. The
        hard delete cannot clear it, since there is nothing to unlink and it
        404s, and clearing one stale row should not require a full cleanup.
        """
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/vanished.pdf")
        make_book(
            system.id,
            filename="vanished.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/vanished.pdf",
        )
        os.remove(src)

        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/core/vanished.pdf"},
        )

        assert resp.status_code == 200
        assert resp.json()["records"] == 1

    def test_full_folder_needs_no_typed_name(self, client, admin_headers, library_tree):
        """The typed-name guard is spent on irreversible loss only."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/keep.pdf")
        make_book(
            system.id,
            filename="keep.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/keep.pdf",
        )

        resp = client.post(
            "/api/files/delete",
            headers=admin_headers,
            json={"path": f"books/System-{library_tree}/core"},
        )

        assert resp.status_code == 200
        assert resp.json()["records"] == 1
        # The whole tree survives: only the index forgot it.
        assert os.path.exists(src)

    def test_collection_root_is_still_forbidden(self, client, admin_headers, library_tree):
        """Being reversible does not make emptying a whole collection sane."""
        resp = client.post(
            "/api/files/delete", headers=admin_headers, json={"path": "books"}
        )
        assert resp.status_code == 403

    def test_path_outside_the_library_is_refused(self, client, admin_headers, library_tree):
        """Skipping `must_exist` must not also skip the containment check."""
        resp = client.post(
            "/api/files/delete", headers=admin_headers, json={"path": "../../etc/passwd"}
        )
        assert resp.status_code in (400, 403)

    def test_requires_admin(self, client, gm_headers, library_tree):
        resp = client.post(
            "/api/files/delete",
            headers=gm_headers,
            json={"path": f"books/System-{library_tree}/core"},
        )
        assert resp.status_code == 403


class TestFolderContentsEndpoint:
    def test_reports_an_empty_folder(self, client, admin_headers, library_tree):
        resp = client.get(
            "/api/files/folder/contents",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/adventures"},
        )
        assert resp.status_code == 200
        assert resp.json() == {
            "path": f"books/System-{library_tree}/adventures",
            "name": "adventures",
            "has_content": False,
        }

    def test_reports_a_folder_with_content(self, client, admin_headers, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        resp = client.get(
            "/api/files/folder/contents",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/core"},
        )
        assert resp.json()["has_content"] is True

    def test_a_file_is_not_a_folder(self, client, admin_headers, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        resp = client.get(
            "/api/files/folder/contents",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/core/keep.pdf"},
        )
        assert resp.status_code == 400

    def test_missing_folder_is_404(self, client, admin_headers, library_tree):
        resp = client.get(
            "/api/files/folder/contents",
            headers=admin_headers,
            params={"path": f"books/System-{library_tree}/ghost"},
        )
        assert resp.status_code == 404


def _refuse_deletes(monkeypatch, errno, message, only=lambda path: True):
    """Make the filesystem refuse to let a file or folder go.

    A delete first renames what it deletes aside (``library_fs.set_aside``),
    so that rename is where a read-only mount or a locked folder says no.
    """
    real_rename = os.rename

    def rename(src, dst, *a, **k):
        if only(Path(src)):
            raise OSError(errno, message)
        return real_rename(src, dst, *a, **k)

    monkeypatch.setattr(os, "rename", rename)


class TestDeleteFailureSafety:
    """The paths where a delete goes wrong, which must not leave DB and disk
    disagreeing or surface a raw OSError."""

    def test_readonly_file_delete_reports_read_only(self, library_tree, monkeypatch):
        _write(f"books/System-{library_tree}/core/locked.pdf")
        _refuse_deletes(monkeypatch, 30, "Read-only file system")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"books/System-{library_tree}/core/locked.pdf")
        finally:
            db.close()
        assert exc.value.code == "read_only"
        assert "read-only" in exc.value.message.lower()

    def test_other_file_delete_errors_are_io_errors(self, library_tree, monkeypatch):
        _write(f"books/System-{library_tree}/core/stuck.pdf")
        _refuse_deletes(monkeypatch, 5, "I/O error")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"books/System-{library_tree}/core/stuck.pdf")
        finally:
            db.close()
        assert exc.value.code == "io_error"

    def test_a_sidecar_that_will_not_delete_does_not_abort_the_delete(
        self, library_tree, monkeypatch
    ):
        """The content is already gone; refusing to finish over a leftover .opf
        would leave the worse mess."""
        src = _write(f"books/System-{library_tree}/core/paired.pdf")
        _write(f"books/System-{library_tree}/core/paired.opf", b"<opf/>")

        _refuse_deletes(monkeypatch, 13, "Permission denied", lambda path: path.suffix == ".opf")
        db = SessionLocal()
        result = fs.delete_path(db, f"books/System-{library_tree}/core/paired.pdf")
        db.close()

        assert result["path"].endswith("paired.pdf")
        assert not os.path.exists(src)
        assert os.path.exists(os.path.join(LIB, f"books/System-{library_tree}/core/paired.opf"))

    def test_failed_tree_delete_rolls_the_records_back(self, library_tree, monkeypatch):
        """A folder that will not go must not leave the rows deleted: the DB
        would then describe a library that still has the files."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/survivor.pdf")
        book = make_book(
            system.id,
            filename="survivor.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/survivor.pdf",
        )
        book_id = book.id
        _refuse_deletes(monkeypatch, 5, "I/O error")

        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"books/System-{library_tree}/core", confirm_name="core")
        finally:
            db.close()

        assert exc.value.code == "io_error"
        db = SessionLocal()
        assert db.query(Book).filter(Book.id == book_id).first() is not None
        db.close()
        assert os.path.exists(src)

    def test_a_rolled_back_tree_delete_keeps_the_thumbnails(self, library_tree, monkeypatch):
        """Dropping a thumbnail is not transactional, so it must happen only
        after the files are actually gone — a rollback cannot bring it back, and
        a book that still exists would be left with no cover until a rescan."""
        system = make_game_system(name=f"System-{library_tree}")
        src = _write(f"books/System-{library_tree}/core/covered.pdf")
        book = make_book(
            system.id,
            filename="covered.pdf",
            filepath=src,
            relative_path=f"books/System-{library_tree}/core/covered.pdf",
            title="Covered",
            has_thumbnail=True,
        )
        thumb = fs._thumb_file("books", "Covered", src)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"thumb")
        _refuse_deletes(monkeypatch, 5, "I/O error")

        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError):
                fs.delete_path(db, f"books/System-{library_tree}/core", confirm_name="core")
        finally:
            db.close()

        assert thumb.exists(), "the thumbnail must survive a delete that failed"
        thumb.unlink()
        assert book.id  # the row is still there; asserted in the sibling test

    def test_readonly_tree_delete_reports_read_only(self, library_tree, monkeypatch):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        _refuse_deletes(monkeypatch, 30, "Read-only file system")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"books/System-{library_tree}/core", confirm_name="core")
        finally:
            db.close()
        assert exc.value.code == "read_only"

    def test_unreadable_folder_is_treated_as_holding_content(self, library_tree, monkeypatch):
        """Refusing to sweep a folder we cannot inspect is the safe direction."""
        target = Path(os.path.join(LIB, f"books/System-{library_tree}/core"))
        monkeypatch.setattr(
            fs.os, "scandir", lambda *a, **k: (_ for _ in ()).throw(OSError("denied"))
        )
        assert fs.folder_has_content(target) is True

    def test_delete_empty_folder_rejects_a_file(self, library_tree):
        _write(f"books/System-{library_tree}/core/keep.pdf")
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.delete_empty_folder(f"books/System-{library_tree}/core/keep.pdf")
        assert exc.value.code == "invalid"

    def test_delete_empty_folder_reports_io_errors(self, library_tree, monkeypatch):
        fs.create_folder(f"books/System-{library_tree}", "doomed")
        monkeypatch.setattr(
            fs.shutil, "rmtree", lambda *a, **k: (_ for _ in ()).throw(OSError(5, "I/O error"))
        )
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.delete_empty_folder(f"books/System-{library_tree}/doomed")
        assert exc.value.code == "io_error"


class TestCategoryRelocationEdges:
    """The failure paths of the category move, all of which must stay silent:
    the metadata edit that triggered them has already succeeded."""

    def _book(self, stamp, **kw):
        system = make_game_system(name=f"System-{stamp}")
        src = _write(f"books/System-{stamp}/core/edge.pdf")
        book = make_book(
            system.id,
            filename="edge.pdf",
            filepath=src,
            relative_path=f"books/System-{stamp}/core/edge.pdf",
            category="core",
            **kw,
        )
        return book.id, src

    def test_unreadable_system_folder_is_a_no_op(self, library_tree, monkeypatch):
        book_id, src = self._book(library_tree)
        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        monkeypatch.setattr(
            Path, "iterdir", lambda self: (_ for _ in ()).throw(OSError("denied"))
        )
        assert fs.relocate_book_for_category(db, book, "adventure") is None
        db.close()
        assert os.path.exists(src)

    def test_uncreatable_category_folder_is_a_no_op(self, library_tree, monkeypatch):
        book_id, src = self._book(library_tree)
        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        monkeypatch.setattr(
            Path, "mkdir", lambda self, **k: (_ for _ in ()).throw(OSError(13, "denied"))
        )
        assert fs.relocate_book_for_category(db, book, "homebrew") is None
        db.close()
        assert os.path.exists(src)

    def test_a_failing_rename_leaves_the_file_alone(self, library_tree, monkeypatch):
        book_id, src = self._book(library_tree)
        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        monkeypatch.setattr(
            fs.os, "replace", lambda *a: (_ for _ in ()).throw(OSError(5, "I/O error"))
        )
        assert fs.relocate_book_for_category(db, book, "adventure") is None
        db.close()
        assert os.path.exists(src)

    def test_cross_filesystem_relocation_falls_back_to_copy(self, library_tree, monkeypatch):
        book_id, src = self._book(library_tree)
        moved = {}

        def fake_replace(a, b):
            raise OSError(18, "Invalid cross-device link")

        def fake_move(a, b):
            moved["pair"] = (a, b)
            os.rename(a, b)

        monkeypatch.setattr(fs.os, "replace", fake_replace)
        monkeypatch.setattr(fs.shutil, "move", fake_move)

        db = SessionLocal()
        book = db.query(Book).filter(Book.id == book_id).first()
        result = fs.relocate_book_for_category(db, book, "adventure")
        db.commit()
        db.close()

        assert result is not None
        assert moved["pair"][0] == src

    def test_a_book_outside_books_is_a_no_op(self, library_tree):
        """Categories are a books-tree concept; a map has none to act on."""
        src = _write(f"maps/Battlemaps-{library_tree}/keep.png")
        make_map(
            filename="keep.png",
            filepath=src,
            relative_path=f"maps/Battlemaps-{library_tree}/keep.png",
        )
        db = SessionLocal()
        row = db.query(GenericMap).filter(GenericMap.filepath == src).first()
        assert fs.relocate_book_for_category(db, row, "core") is None
        db.close()
        assert os.path.exists(src)

    def test_no_system_folder_means_no_relocation(self, library_tree):
        """A book sitting directly in books/ has no system to hang a category off."""
        src = _write("books/loose-edge.pdf")
        try:
            book = make_book(
                None,
                filename="loose-edge.pdf",
                filepath=src,
                relative_path="books/loose-edge.pdf",
            )
            db = SessionLocal()
            row = db.query(Book).filter(Book.id == book.id).first()
            assert fs.relocate_book_for_category(db, row, "adventure") is None
            db.close()
        finally:
            os.path.exists(src) and os.unlink(src)


class TestRenamedThumbnailsKeyedByFilename:
    """A rename changes the very thing these thumbnails are keyed by.

    Maps, tokens and models name their thumbnail from the filename stem, so
    unlike a book's title-derived name it was assumed never to go stale. A
    rename is exactly the case that breaks the assumption: the row carries the
    new name before the cache fixup runs, so composing the name looks for a file
    that was never written and the cover is dropped for one that is sitting
    right there under the old stem.
    """

    def _thumb(self, section: str, filename: str, filepath: str) -> Path:
        import hashlib

        from backend.config import THUMB_DIR
        from backend.indexer.categories import slugify

        title = Path(filename).stem.replace("_", " ").replace("-", " ")
        return Path(THUMB_DIR) / section / (
            f"{slugify(title)}_{hashlib.md5(filepath.encode()).hexdigest()[:8]}.webp"
        )

    def test_a_renamed_token_keeps_its_thumbnail(self, library_tree):
        src = _write(f"tokens/Frames-{library_tree}/zone-51-frame-1.png")
        rel = f"tokens/Frames-{library_tree}/zone-51-frame-1.png"
        t = make_token(filename="zone-51-frame-1.png", filepath=src, relative_path=rel,
                       has_thumbnail=True)
        thumb = self._thumb("tokens", "zone-51-frame-1.png", src)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"webp")

        db = SessionLocal()
        try:
            fs.rename_path(db, rel, "area-51-frame-1.png")
        finally:
            db.close()

        db = SessionLocal()
        refreshed = db.query(Token).filter(Token.id == t.id).first()
        new_path, still_has = refreshed.filepath, refreshed.has_thumbnail
        db.close()

        assert still_has is True, "a rename must not drop a thumbnail that is on disk"
        assert not thumb.exists(), "the thumbnail must not be left under the old name"
        assert os.path.exists(
            self._thumb("tokens", "zone-51-frame-1.png", new_path)
        ), "re-homed under its existing slug, where the serving route's fallback finds it"

    def test_a_renamed_map_keeps_its_thumbnail(self, library_tree):
        src = _write(f"maps/Battlemaps-{library_tree}/old-swamp.png")
        rel = f"maps/Battlemaps-{library_tree}/old-swamp.png"
        m = make_map(filename="old-swamp.png", filepath=src, relative_path=rel,
                     has_thumbnail=True)
        thumb = self._thumb("maps", "old-swamp.png", src)
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"webp")

        db = SessionLocal()
        try:
            fs.rename_path(db, rel, "new-swamp.png")
        finally:
            db.close()

        db = SessionLocal()
        refreshed = db.query(GenericMap).filter(GenericMap.id == m.id).first()
        still_has = refreshed.has_thumbnail
        db.close()

        assert still_has is True, "a rename must not drop a thumbnail that is on disk"

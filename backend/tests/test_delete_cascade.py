"""Deleting a library row takes its references with it.

Nothing in the schema does this for us: the polymorphic references
(favorites, resource tags, campaign resources) carry no foreign key, and
``bookmarks.book_id`` has one with no ``ondelete`` — so deleting a bookmarked
book used to raise IntegrityError rather than cascade. See
``services/library_fs/references.py``.
"""
import os
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import text

from backend.config import SessionLocal
from backend.models import (
    Audio,
    Book,
    CampaignResource,
    CampaignResourceShare,
    Favorite,
    GameSystem,
    GenericMap,
    ResourceTag,
    Token,
)
from backend.models.users import Bookmark
from backend.services.library_fs.deletes import delete_record, unindex_path
from backend.services.library_fs.references import (
    item_type_for,
    purge_many_references,
    purge_references,
    purge_search_rows,
    purge_system_references,
    reference_counts,
    reference_counts_for,
)
from backend.tests.conftest import (
    make_audio,
    make_book,
    make_campaign,
    make_game_system,
    make_map,
    make_token,
)


def _attach_all(db, item_type, item_id, user_id, campaign_id):
    """Give a record one of every kind of reference row."""
    db.add(Favorite(user_id=user_id, item_type=item_type, item_id=item_id))
    tag = db.query(ResourceTag).first()
    tag_id = tag.tag_id if tag else None
    if tag_id is None:
        from backend.models import Tag

        t = Tag(internal=f"t-{uuid.uuid4().hex[:8]}", display="T", category=item_type)
        db.add(t)
        db.flush()
        tag_id = t.id
    db.add(ResourceTag(tag_id=tag_id, resource_type=item_type, resource_id=item_id))
    resource = CampaignResource(
        campaign_id=campaign_id, resource_type=item_type, resource_id=item_id
    )
    db.add(resource)
    db.flush()
    db.add(CampaignResourceShare(resource_id=resource.id, user_id=user_id))
    db.commit()
    return resource.id


class TestPurgeReferences:
    def test_item_type_for_each_model(self):
        assert item_type_for(Book) == "book"
        assert item_type_for(GenericMap) == "map"
        assert item_type_for(Token) == "token"
        assert item_type_for(Audio) == "audio"

    def test_unknown_model_is_a_no_op(self):
        class Nope:
            pass

        assert item_type_for(Nope) == ""
        db = SessionLocal()
        try:
            purge_references(db, Nope, "whatever")  # must not raise
            assert reference_counts(db, Nope, "whatever") == {}
        finally:
            db.close()

    def test_book_references_are_all_removed(self, admin_id):
        system = make_game_system()
        book = make_book(system_id=system.id)
        campaign = make_campaign(owner_id=admin_id)
        db = SessionLocal()
        try:
            db.add(Bookmark(user_id=admin_id, book_id=book.id, page_number=3))
            resource_id = _attach_all(db, "book", book.id, admin_id, campaign.id)
            db.execute(
                text(
                    "INSERT INTO book_pages (book_id, page_number, content) "
                    "VALUES (:b, 1, 'dragons')"
                ),
                {"b": book.id},
            )
            db.commit()

            counts = reference_counts(db, Book, book.id)
            assert counts == {
                "favorites": 1,
                "tags": 1,
                "campaigns": 1,
                "bookmarks": 1,
                "leagues": 0,
            }

            purge_references(db, Book, book.id)
            db.delete(db.query(Book).filter_by(id=book.id).first())
            db.commit()

            assert db.query(Bookmark).filter_by(book_id=book.id).count() == 0
            assert db.query(Favorite).filter_by(item_type="book", item_id=book.id).count() == 0
            assert (
                db.query(ResourceTag)
                .filter_by(resource_type="book", resource_id=book.id)
                .count()
                == 0
            )
            assert db.query(CampaignResource).filter_by(id=resource_id).count() == 0
            # Shares cascade off the resource through the ORM relationship, which
            # is why references.py deletes resources one at a time.
            assert db.query(CampaignResourceShare).filter_by(resource_id=resource_id).count() == 0
            fts = db.execute(
                text("SELECT COUNT(*) FROM book_pages WHERE book_id = :b"), {"b": book.id}
            ).scalar()
            assert fts == 0
        finally:
            db.close()

    @pytest.mark.parametrize(
        "factory,model,item_type",
        [(make_map, GenericMap, "map"), (make_token, Token, "token"), (make_audio, Audio, "audio")],
    )
    def test_media_references_are_removed(self, admin_id, factory, model, item_type):
        record = factory()
        campaign = make_campaign(owner_id=admin_id)
        db = SessionLocal()
        try:
            _attach_all(db, item_type, record.id, admin_id, campaign.id)
            counts = reference_counts(db, model, record.id)
            assert counts["favorites"] == 1
            assert counts["tags"] == 1
            assert counts["campaigns"] == 1
            # Only books have bookmarks.
            assert "bookmarks" not in counts

            purge_references(db, model, record.id)
            db.commit()

            assert (
                db.query(Favorite).filter_by(item_type=item_type, item_id=record.id).count() == 0
            )
            assert (
                db.query(ResourceTag)
                .filter_by(resource_type=item_type, resource_id=record.id)
                .count()
                == 0
            )
            assert (
                db.query(CampaignResource)
                .filter_by(resource_type=item_type, resource_id=record.id)
                .count()
                == 0
            )
        finally:
            db.close()

    def test_record_with_no_references_is_fine(self):
        system = make_game_system()
        book = make_book(system_id=system.id)
        db = SessionLocal()
        try:
            assert reference_counts(db, Book, book.id) == {
                "favorites": 0,
                "tags": 0,
                "campaigns": 0,
                "bookmarks": 0,
                "leagues": 0,
            }
            purge_references(db, Book, book.id)  # must not raise
            db.commit()
        finally:
            db.close()


class TestBatchedPurge:
    """Many books at once: one page-text delete per chunk, not per book (issue #748)."""

    @staticmethod
    def _index(db, *book_ids):
        for book_id in book_ids:
            db.execute(
                text(
                    "INSERT INTO book_pages (book_id, page_number, content) "
                    "VALUES (:b, 1, 'goblins')"
                ),
                {"b": book_id},
            )
        db.commit()

    @staticmethod
    def _fts(db, book_id):
        return db.execute(
            text("SELECT COUNT(*) FROM book_pages WHERE book_id = :b"), {"b": book_id}
        ).scalar()

    def test_search_rows_are_deleted_in_chunks(self, monkeypatch):
        import backend.services.library_fs.references as references

        monkeypatch.setattr(references, "_ID_CHUNK", 2)
        ids = [f"fts-{uuid.uuid4().hex}" for _ in range(5)]
        keep = f"fts-{uuid.uuid4().hex}"
        db = SessionLocal()
        try:
            self._index(db, *ids, keep)
            statements = []
            real = db.execute

            def counting(stmt, *args, **kw):
                if "book_pages" in str(stmt):
                    statements.append(stmt)
                return real(stmt, *args, **kw)

            monkeypatch.setattr(db, "execute", counting)
            purge_search_rows(db, ids)
            monkeypatch.undo()
            db.commit()
            assert len(statements) == 3
            assert all(self._fts(db, i) == 0 for i in ids)
            assert self._fts(db, keep) == 1
        finally:
            db.close()

    def test_many_books_lose_every_reference(self, admin_id):
        system = make_game_system()
        books = [make_book(system_id=system.id) for _ in range(3)]
        campaign = make_campaign(owner_id=admin_id)
        db = SessionLocal()
        try:
            for book in books:
                db.add(Bookmark(user_id=admin_id, book_id=book.id, page_number=1))
                _attach_all(db, "book", book.id, admin_id, campaign.id)
            self._index(db, *(b.id for b in books))

            purge_many_references(db, Book, [b.id for b in books])
            db.commit()

            for book in books:
                assert reference_counts(db, Book, book.id) == {
                    "favorites": 0,
                    "tags": 0,
                    "campaigns": 0,
                    "bookmarks": 0,
                    "leagues": 0,
                }
                assert self._fts(db, book.id) == 0
        finally:
            db.close()

    def test_a_system_purge_can_leave_search_rows_to_the_caller(self):
        system = make_game_system()
        book = make_book(system_id=system.id)
        db = SessionLocal()
        try:
            self._index(db, book.id)
            assert purge_system_references(db, system.id, search=False) == [book.id]
            assert self._fts(db, book.id) == 1
            assert purge_system_references(db, system.id) == [book.id]
            assert self._fts(db, book.id) == 0
            db.commit()
        finally:
            db.close()

    def test_no_ids_is_a_no_op(self):
        db = SessionLocal()
        try:
            purge_many_references(db, Book, [])
            purge_search_rows(db, [])
        finally:
            db.close()


class TestUnindexPath:
    """The soft delete: rows and their references go, the file stays put."""

    def test_removes_references_but_leaves_the_file(self, admin_id, monkeypatch, tmp_path):
        """A forgotten book must not leave favorites and tags pointing at it.

        Soft is about the *file*, not about the bookkeeping: a row that is gone
        from the index has to take its references with it, exactly as a permanent
        delete does, or the orphans outlive it and a rescan re-adds the book with
        someone else's stale bookmarks attached.
        """
        library = tmp_path / "lib"
        target = library / "books" / "System" / "keeper.pdf"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"%PDF-1.4 stub")
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        system = make_game_system()
        book = make_book(
            system_id=system.id, filepath=str(target),
            relative_path="books/System/keeper.pdf",
        )
        campaign = make_campaign(owner_id=admin_id)

        db = SessionLocal()
        try:
            db.add(Bookmark(user_id=admin_id, book_id=book.id, page_number=3))
            _attach_all(db, "book", book.id, admin_id, campaign.id)
            db.commit()

            result = unindex_path(db, "books/System/keeper.pdf")

            assert result["records"] == 1
            # The whole point: nothing was unlinked, so a rescan can restore it.
            assert result["files"] == 0
            assert target.exists()
            assert db.query(Book).filter_by(id=book.id).first() is None
            assert reference_counts(db, Book, book.id) == {
                "favorites": 0,
                "tags": 0,
                "campaigns": 0,
                "bookmarks": 0,
                "leagues": 0,
            }
        finally:
            db.close()

    def test_forgets_a_whole_folder(self, monkeypatch, tmp_path):
        library = tmp_path / "lib"
        folder = library / "books" / "System" / "core"
        folder.mkdir(parents=True)
        system = make_game_system()
        for name in ("a.pdf", "b.pdf"):
            path = folder / name
            path.write_bytes(b"%PDF-1.4 stub")
            make_book(
                system_id=system.id, filepath=str(path),
                relative_path=f"books/System/core/{name}",
            )
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        db = SessionLocal()
        try:
            result = unindex_path(db, "books/System/core")
            assert result["records"] == 2
            # Every file survives; only the index forgot the folder.
            assert sorted(p.name for p in folder.iterdir()) == ["a.pdf", "b.pdf"]
        finally:
            db.close()

    def test_a_path_that_no_longer_exists_is_still_forgettable(self, monkeypatch, tmp_path):
        """The `.grimoireignore` / deleted-outside-Grimoire case.

        ``delete_path`` resolves with ``must_exist`` and would 404 here, which is
        precisely the dead end this mode exists to open: the file is already gone
        and the stale row is the only thing left to clean up.
        """
        library = tmp_path / "lib"
        (library / "books" / "System").mkdir(parents=True)
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        system = make_game_system()
        make_book(
            system_id=system.id,
            filepath=str(library / "books/System/ghost.pdf"),
            relative_path="books/System/ghost.pdf",
        )

        db = SessionLocal()
        try:
            result = unindex_path(db, "books/System/ghost.pdf")
            assert result["records"] == 1
        finally:
            db.close()

    def test_forgets_the_system_row_for_an_emptied_system_folder(
        self, monkeypatch, tmp_path
    ):
        """Unindexing a system folder must take the ``GameSystem`` with it.

        ``_records_under`` only sees path-keyed *file* rows, so this used to
        forget the books and leave the system standing — and for a container,
        which owns no books at all, it did nothing whatsoever. "Delete this
        folder from the database" visibly failed to remove the shelf.
        """
        library = tmp_path / "lib"
        folder = library / "books" / "Doomed" / "core"
        folder.mkdir(parents=True)
        path = folder / "a.pdf"
        path.write_bytes(b"%PDF-1.4 stub")
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        system = make_game_system(name="Doomed", slug="doomed")
        make_book(
            system_id=system.id, filepath=str(path),
            relative_path="books/Doomed/core/a.pdf",
        )

        db = SessionLocal()
        try:
            result = unindex_path(db, "books/Doomed")
            # One book plus the system row itself.
            assert result["records"] == 2
            assert db.query(GameSystem).filter_by(id=system.id).first() is None
            assert path.exists()
        finally:
            db.close()

    def test_keeps_a_system_row_that_still_holds_books(self, monkeypatch, tmp_path):
        """Only the folder's own books are forgotten, so a shelf with more stays."""
        library = tmp_path / "lib"
        folder = library / "books" / "Partial" / "core"
        folder.mkdir(parents=True)
        path = folder / "a.pdf"
        path.write_bytes(b"%PDF-1.4 stub")
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        system = make_game_system(name="Partial", slug="partial")
        make_book(system_id=system.id, filepath=str(path))
        # A second book elsewhere under the same system.
        make_book(system_id=system.id, filepath=str(library / "books/Partial/extra/b.pdf"))

        db = SessionLocal()
        try:
            unindex_path(db, "books/Partial/core")
            assert db.query(GameSystem).filter_by(id=system.id).first() is not None
        finally:
            db.close()

    def test_keeps_a_system_row_a_campaign_references(self, monkeypatch, tmp_path, admin_id):
        """``campaigns.system_id`` is a real FK, so a referenced shelf is in use."""
        library = tmp_path / "lib"
        folder = library / "books" / "Played" / "core"
        folder.mkdir(parents=True)
        path = folder / "a.pdf"
        path.write_bytes(b"%PDF-1.4 stub")
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        system = make_game_system(name="Played", slug="played")
        make_book(system_id=system.id, filepath=str(path))
        make_campaign(owner_id=admin_id, system_id=system.id)

        db = SessionLocal()
        try:
            unindex_path(db, "books/Played")
            assert db.query(GameSystem).filter_by(id=system.id).first() is not None
        finally:
            db.close()

    def test_keeps_a_system_row_the_user_has_adapted(self, monkeypatch, tmp_path):
        """A renamed or described shelf is worth keeping even when emptied."""
        library = tmp_path / "lib"
        folder = library / "books" / "Loved" / "core"
        folder.mkdir(parents=True)
        path = folder / "a.pdf"
        path.write_bytes(b"%PDF-1.4 stub")
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        system = make_game_system(name="Loved", slug="loved", description="My shelf")
        make_book(system_id=system.id, filepath=str(path))

        db = SessionLocal()
        try:
            unindex_path(db, "books/Loved")
            assert db.query(GameSystem).filter_by(id=system.id).first() is not None
        finally:
            db.close()

    def test_refuses_a_collection_root(self, monkeypatch, tmp_path):
        library = tmp_path / "lib"
        (library / "books").mkdir(parents=True)
        monkeypatch.setattr("backend.services.library_fs.paths.LIBRARY_PATH", str(library))

        db = SessionLocal()
        try:
            with pytest.raises(Exception) as exc:
                unindex_path(db, "books")
            assert getattr(exc.value, "code", "") == "forbidden"
        finally:
            db.close()


class TestDeleteRecord:
    def test_deletes_row_and_file(self, tmp_path):
        target = tmp_path / "gone.pdf"
        target.write_bytes(b"%PDF-1.4 stub")
        system = make_game_system()
        book = make_book(system_id=system.id, filepath=str(target))

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()
            result = delete_record(db, Book, row)
            assert result["file_deleted"] is True
            assert not target.exists()
            assert db.query(Book).filter_by(id=book.id).first() is None
        finally:
            db.close()

    def test_bookmarked_book_deletes_without_integrity_error(self, admin_id, tmp_path):
        """The regression: PRAGMA foreign_keys=ON + a bookmark used to 500."""
        target = tmp_path / "bookmarked.pdf"
        target.write_bytes(b"%PDF-1.4 stub")
        system = make_game_system()
        book = make_book(system_id=system.id, filepath=str(target))

        db = SessionLocal()
        try:
            db.add(Bookmark(user_id=admin_id, book_id=book.id, page_number=7))
            db.commit()

            row = db.query(Book).filter_by(id=book.id).first()
            delete_record(db, Book, row)

            assert db.query(Book).filter_by(id=book.id).first() is None
            assert db.query(Bookmark).filter_by(book_id=book.id).count() == 0
        finally:
            db.close()

    def test_keeps_file_when_asked(self, tmp_path):
        target = tmp_path / "keep.pdf"
        target.write_bytes(b"%PDF-1.4 stub")
        system = make_game_system()
        book = make_book(system_id=system.id, filepath=str(target))

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()
            result = delete_record(db, Book, row, delete_file=False)
            assert result["file_deleted"] is False
            assert target.exists()
            assert db.query(Book).filter_by(id=book.id).first() is None
        finally:
            db.close()

    def test_missing_file_still_deletes_the_row(self, tmp_path):
        """A duplicate whose file a rescan already lost must still be cleanable."""
        system = make_game_system()
        book = make_book(system_id=system.id, filepath=str(tmp_path / "never-existed.pdf"))

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()
            result = delete_record(db, Book, row)
            assert result["file_deleted"] is False
            assert db.query(Book).filter_by(id=book.id).first() is None
        finally:
            db.close()

    def test_deletes_sidecars_alongside_the_file(self, tmp_path):
        target = tmp_path / "withsidecar.pdf"
        target.write_bytes(b"%PDF-1.4 stub")
        sidecar = tmp_path / "withsidecar.opf"
        sidecar.write_text("<package/>")
        system = make_game_system()
        book = make_book(system_id=system.id, filepath=str(target))

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()
            delete_record(db, Book, row)
            assert not target.exists()
            assert not sidecar.exists()
        finally:
            db.close()

    def test_read_only_mount_rolls_back(self, tmp_path, monkeypatch):
        target = tmp_path / "readonly.pdf"
        target.write_bytes(b"%PDF-1.4 stub")
        system = make_game_system()
        book = make_book(system_id=system.id, filepath=str(target))

        def _erofs(self, *a, **kw):
            raise OSError(30, "Read-only file system")

        monkeypatch.setattr(os, "rename", _erofs)

        db = SessionLocal()
        try:
            from backend.services.library_fs.constants import LibraryFSError

            row = db.query(Book).filter_by(id=book.id).first()
            with pytest.raises(LibraryFSError) as exc:
                delete_record(db, Book, row)
            assert exc.value.code == "read_only"
            db.rollback()
            # The row survived, because nothing was committed.
            assert db.query(Book).filter_by(id=book.id).first() is not None
        finally:
            db.close()


def _book_with_artifacts(tmp_path):
    """A book with its file, a thumbnail and a custom cover all on disk."""
    from backend.config import BOOK_COVER_DIR
    from backend.services.library_fs.deletes import _thumbnails_of

    target = tmp_path / "kept.pdf"
    target.write_bytes(b"%PDF-1.4 stub")
    system = make_game_system()
    book = make_book(system_id=system.id, filepath=str(target), has_thumbnail=True)
    thumbs = _thumbnails_of(Book, book)
    assert thumbs
    for thumb in thumbs:
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"RIFF thumb")
    os.makedirs(BOOK_COVER_DIR, exist_ok=True)
    cover = Path(BOOK_COVER_DIR) / f"{book.id}_custom.webp"
    cover.write_bytes(b"RIFF cover")
    return book, target, thumbs, cover


class TestDeleteRecordOrder:
    """Nothing under DATA_PATH goes until the library file has."""

    @pytest.mark.parametrize("errno, code", [(30, "read_only"), (13, "io_error")])
    def test_failed_unlink_keeps_row_cover_and_thumbnails(
        self, tmp_path, monkeypatch, errno, code
    ):
        from backend.services.library_fs.constants import LibraryFSError

        book, target, thumbs, cover = _book_with_artifacts(tmp_path)
        real_rename = os.rename

        def _refuse_the_library_file(self, *a, **kw):
            if Path(self) == target:
                raise OSError(errno, "refused")
            return real_rename(self, *a, **kw)

        monkeypatch.setattr(os, "rename", _refuse_the_library_file)

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()
            with pytest.raises(LibraryFSError) as exc:
                delete_record(db, Book, row)
            assert exc.value.code == code
        finally:
            db.close()

        db = SessionLocal()
        try:
            assert db.query(Book).filter_by(id=book.id).first() is not None
        finally:
            db.close()
        assert target.exists()
        assert cover.exists()
        assert all(thumb.exists() for thumb in thumbs)

    def test_success_removes_file_cover_and_thumbnails(self, tmp_path):
        book, target, thumbs, cover = _book_with_artifacts(tmp_path)
        sidecar = tmp_path / "kept.opf"
        sidecar.write_text("<package/>")

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()
            result = delete_record(db, Book, row)
            assert result == {
                "id": book.id,
                "path": str(target),
                "file_deleted": True,
                "leftover": False,
            }
            assert db.query(Book).filter_by(id=book.id).first() is None
        finally:
            db.close()
        assert not target.exists()
        assert not sidecar.exists()
        assert not cover.exists()
        assert not any(thumb.exists() for thumb in thumbs)

    @pytest.mark.parametrize("errno, status", [(30, 409), (13, 400)])
    def test_the_duplicates_route_keeps_everything_when_the_file_stays(
        self, client, admin_headers, tmp_path, monkeypatch, errno, status
    ):
        book, target, thumbs, cover = _book_with_artifacts(tmp_path)
        real_rename = os.rename

        def _refuse_the_library_file(self, *a, **kw):
            if Path(self) == target:
                raise OSError(errno, "refused")
            return real_rename(self, *a, **kw)

        monkeypatch.setattr(os, "rename", _refuse_the_library_file)
        with patch("backend.services.content_cache.invalidate_book_content") as pages:
            resp = client.request(
                "DELETE", f"/api/duplicates/items/book/{book.id}", headers=admin_headers
            )
        assert resp.status_code == status, resp.text
        pages.assert_not_called()

        db = SessionLocal()
        try:
            assert db.query(Book).filter_by(id=book.id).first() is not None
        finally:
            db.close()
        assert target.exists() and cover.exists()
        assert all(thumb.exists() for thumb in thumbs)

    def test_a_failed_purge_does_not_fail_the_delete(self, tmp_path):
        book, target, thumbs, cover = _book_with_artifacts(tmp_path)

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()
            with patch(
                "backend.services.books.covers.remove_cover_files", side_effect=OSError("gone")
            ):
                result = delete_record(db, Book, row)
        finally:
            db.close()
        assert result["file_deleted"] is True
        assert not target.exists()

    def test_failed_commit_keeps_cover_and_thumbnails(self, tmp_path, monkeypatch):
        """Derived files go only once the row's deletion is committed."""
        book, target, thumbs, cover = _book_with_artifacts(tmp_path)

        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=book.id).first()

            def _busy():
                raise RuntimeError("database is locked")

            from backend.services.library_fs.constants import LibraryFSError

            monkeypatch.setattr(db, "commit", _busy)
            with pytest.raises(LibraryFSError) as exc:
                delete_record(db, Book, row)
            assert exc.value.code == "io_error"
            db.rollback()
        finally:
            db.close()
        assert cover.exists()
        assert all(thumb.exists() for thumb in thumbs)
        assert target.exists()


class TestBatchedReferenceCounts:
    """``reference_counts_for`` must agree with ``reference_counts``, per record.

    The duplicate listing switched to the batched form to avoid four COUNT
    queries per member; the counts it reports are what a user decides a deletion
    on, so "same answer, fewer queries" is the whole contract.
    """

    def test_matches_the_single_record_function(self, admin_id):
        system = make_game_system()
        loaded = make_book(system_id=system.id)
        bare = make_book(system_id=system.id)
        campaign = make_campaign(owner_id=admin_id)

        db = SessionLocal()
        try:
            db.add(Bookmark(user_id=admin_id, book_id=loaded.id, page_number=1))
            _attach_all(db, "book", loaded.id, admin_id, campaign.id)
            db.commit()

            batched = reference_counts_for(db, Book, [loaded.id, bare.id])
            assert batched[loaded.id] == reference_counts(db, Book, loaded.id)
            assert batched[bare.id] == reference_counts(db, Book, bare.id)
            # A record with nothing pointing at it reports explicit zeros rather
            # than dropping out of the result.
            assert batched[bare.id] == {
                "favorites": 0,
                "tags": 0,
                "campaigns": 0,
                "bookmarks": 0,
                "leagues": 0,
            }
        finally:
            db.close()

    def test_counts_are_not_shared_between_records(self, admin_id):
        """The bug a batched rewrite invites: one record's counts on everyone."""
        system = make_game_system()
        a = make_book(system_id=system.id)
        b = make_book(system_id=system.id)
        db = SessionLocal()
        try:
            db.add(Bookmark(user_id=admin_id, book_id=a.id, page_number=1))
            db.add(Bookmark(user_id=admin_id, book_id=a.id, page_number=2))
            db.commit()

            counts = reference_counts_for(db, Book, [a.id, b.id])
            assert counts[a.id]["bookmarks"] == 2
            assert counts[b.id]["bookmarks"] == 0
        finally:
            db.close()

    def test_media_models_have_no_bookmark_key(self):
        m = make_map()
        db = SessionLocal()
        try:
            counts = reference_counts_for(db, GenericMap, [m.id])
            assert "bookmarks" not in counts[m.id]
            assert counts[m.id] == reference_counts(db, GenericMap, m.id)
        finally:
            db.close()

    def test_unknown_model_and_empty_input(self):
        class Nope:
            pass

        db = SessionLocal()
        try:
            assert reference_counts_for(db, Nope, ["x"]) == {"x": {}}
            assert reference_counts_for(db, Book, []) == {}
        finally:
            db.close()

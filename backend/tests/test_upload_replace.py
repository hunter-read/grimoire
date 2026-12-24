"""Tests for replacing a book's file by upload (issue #497).

What matters is what survives and what does not. Everything the user attached
to the book is keyed by its id, so the id must not change. Everything read from
the old file - size, hash, pages, cover, search text, the OCR checkpoint - must
be rebuilt, because the new file may differ by one corrected word or by every
page, and a stale leftover is invisible until it returns a wrong search hit.
"""
import io
import os
import shutil
import uuid
from unittest.mock import patch

import pymupdf
import pytest
from sqlalchemy import text

from backend.config import LIBRARY_PATH, SessionLocal
from backend.tests._postgres import search_book_ids
from backend.indexer import refresh_book_file, reset_book_index
from backend.models import Book, Bookmark
from backend.services.library_scan import claims, reindex_queue
from backend.services.library_scan import runner
from backend.services import library_fs as fs
from backend.services import tag_service

from .conftest import live_scan_status, make_book, make_game_system

LIB = LIBRARY_PATH


@pytest.fixture(autouse=True)
def _idle_background():
    """No job running, nothing queued or claimed, before and after each test."""

    def reset():
        runner.clear_stop()
        # Cleared, not just reset: a live status carries a heartbeat key too.
        runner.SCAN_JOB._status.clear()
        runner.set_status({**runner.DEFAULT_STATUS})
        reindex_queue._queue.clear()
        claims._claims.clear()

    reset()
    yield
    reset()


@pytest.fixture
def shelf():
    """A unique system folder with a core category, torn down after each test."""
    stamp = str(uuid.uuid4())[:8]
    rel = f"books/Replace-{stamp}/core"
    os.makedirs(os.path.join(LIB, rel), exist_ok=True)
    system = make_game_system(name=f"Replace-{stamp}")
    yield rel, system
    shutil.rmtree(os.path.join(LIB, f"books/Replace-{stamp}"), ignore_errors=True)


# Padding so each page reads as a page of text rather than a running header:
# a page under OCR_MIN_PAGE_CHARS is treated as a scan and queued for OCR.
_FILLER = "The corridor turns north and the air grows cold."


def _pdf(*pages: str) -> bytes:
    doc = pymupdf.open()
    for body in pages:
        page = doc.new_page()
        page.insert_text((72, 72), body)
        for n in range(6):
            page.insert_text((72, 100 + n * 14), _FILLER)
    data = doc.tobytes()
    doc.close()
    return data


def _shelve(rel_dir: str, system_id: str, name: str, content: bytes, **fields) -> Book:
    """Write ``content`` to disk and index it as a book."""
    path = os.path.join(LIB, rel_dir, name)
    with open(path, "wb") as f:
        f.write(content)
    return make_book(
        system_id,
        title=fields.pop("title", "Replaceable"),
        filename=name,
        filepath=path,
        relative_path=f"{rel_dir}/{name}",
        **{"file_size": len(content), **fields},
    )


def _replace(client, headers, rel_dir: str, name: str, content: bytes, **form):
    return client.post(
        "/api/files/upload",
        headers=headers,
        data={"destination": rel_dir, "on_conflict": "replace", **form},
        files={"file": (name, content, "application/octet-stream")},
    )


def _search_hits(term: str) -> list[str]:
    db = SessionLocal()
    try:
        return search_book_ids(db, term)
    finally:
        db.close()


class TestReplaceUploadService:
    def test_overwrites_the_file_and_names_the_record(self, shelf):
        rel, system = shelf
        book = _shelve(rel, system.id, "core.pdf", b"old bytes")
        db = SessionLocal()
        try:
            result = fs.replace_upload(db, rel, "core.pdf", io.BytesIO(b"new bytes!"))
        finally:
            db.close()
        assert result == {
            "path": f"{rel}/core.pdf",
            "name": "core.pdf",
            "size": 10,
            "record_id": book.id,
            "record_type": "book",
            "replaced": True,
        }
        with open(os.path.join(LIB, rel, "core.pdf"), "rb") as f:
            assert f.read() == b"new bytes!"

    def test_refuses_a_file_that_is_not_indexed(self, shelf):
        """A loose file is not a book; replacing it would be a plain overwrite."""
        rel, _ = shelf
        loose = os.path.join(LIB, rel, "loose.pdf")
        with open(loose, "wb") as f:
            f.write(b"loose")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.replace_upload(db, rel, "loose.pdf", io.BytesIO(b"new"))
        finally:
            db.close()
        assert exc.value.code == "conflict"
        with open(loose, "rb") as f:
            assert f.read() == b"loose"

    def test_refuses_a_name_with_nothing_there(self, shelf):
        """A typo must not quietly add a second copy of the book."""
        rel, _ = shelf
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.replace_upload(db, rel, "typo.pdf", io.BytesIO(b"new"))
        finally:
            db.close()
        assert exc.value.code == "conflict"
        assert not os.path.exists(os.path.join(LIB, rel, "typo.pdf"))

    def test_refuses_a_map_that_is_not_indexed(self):
        stamp = str(uuid.uuid4())[:8]
        rel = f"maps/Replace-{stamp}"
        os.makedirs(os.path.join(LIB, rel), exist_ok=True)
        try:
            with open(os.path.join(LIB, rel, "map.png"), "wb") as f:
                f.write(b"png")
            db = SessionLocal()
            try:
                with pytest.raises(fs.LibraryFSError) as exc:
                    fs.replace_upload(db, rel, "map.png", io.BytesIO(b"new"))
            finally:
                db.close()
            assert exc.value.code == "conflict"
        finally:
            shutil.rmtree(os.path.join(LIB, rel), ignore_errors=True)

    def test_refuses_a_folder_of_the_same_name(self, shelf):
        rel, _ = shelf
        os.makedirs(os.path.join(LIB, rel, "nested.pdf"))
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.replace_upload(db, rel, "nested.pdf", io.BytesIO(b"new"))
        finally:
            db.close()
        assert exc.value.code == "invalid"

    def test_a_missing_relative_dir_is_not_created(self, shelf):
        rel, _ = shelf
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.replace_upload(
                    db, rel, "core.pdf", io.BytesIO(b"new"), relative_dir="nowhere"
                )
        finally:
            db.close()
        assert exc.value.code == "not_found"
        assert not os.path.exists(os.path.join(LIB, rel, "nowhere"))

    def test_a_relative_dir_cannot_reach_a_file_beside_the_destination(self, shelf):
        rel, system = shelf
        os.makedirs(os.path.join(LIB, rel, "sub"))
        _shelve(rel, system.id, "kept.pdf", b"old")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.replace_upload(
                    db, f"{rel}/sub", "kept.pdf", io.BytesIO(b"new"), relative_dir=".."
                )
        finally:
            db.close()
        assert exc.value.code == "forbidden"
        with open(os.path.join(LIB, rel, "kept.pdf"), "rb") as f:
            assert f.read() == b"old"

    def test_resolves_through_an_existing_relative_dir(self, shelf):
        rel, system = shelf
        os.makedirs(os.path.join(LIB, rel, "sub"))
        book = _shelve(f"{rel}/sub", system.id, "deep.pdf", b"old")
        db = SessionLocal()
        try:
            result = fs.replace_upload(
                db, rel, "deep.pdf", io.BytesIO(b"newer"), relative_dir="sub"
            )
        finally:
            db.close()
        assert result["record_id"] == book.id

    def test_an_oversized_upload_leaves_the_original(self, shelf):
        """The new bytes only replace the old ones once they are complete."""
        rel, system = shelf
        _shelve(rel, system.id, "core.pdf", b"original")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.replace_upload(
                    db, rel, "core.pdf", io.BytesIO(b"x" * 64), max_bytes=10
                )
        finally:
            db.close()
        assert exc.value.code == "too_large"
        with open(os.path.join(LIB, rel, "core.pdf"), "rb") as f:
            assert f.read() == b"original"
        assert not os.path.exists(os.path.join(LIB, rel, ".core.pdf.part"))


class TestReplaceEndpoint:
    def test_keeps_the_record_and_everything_attached(
        self, client, admin_headers, admin_id, shelf
    ):
        rel, system = shelf
        book = _shelve(
            rel,
            system.id,
            "core.pdf",
            _pdf("alpha", "beta", "gamma"),
            title="My Edited Title",
            description="Written by hand",
            page_count=3,
            indexed=True,
            content_hash="0" * 64,
        )
        db = SessionLocal()
        tag_service.set_resource_tags(db, "book", book.id, ["errata"])
        db.add(Bookmark(user_id=admin_id, book_id=book.id, page_number=2, label="Spells"))
        db.commit()
        db.close()

        with patch.object(reindex_queue, "drain_reindex_queue") as drain:
            resp = _replace(client, admin_headers, rel, "core.pdf", _pdf("revised"))

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["record_id"] == book.id
        assert body["replaced"] is True
        drain.assert_called_once_with()
        assert reindex_queue._pop_queued() == book.id
        assert claims._claims == set()

        db = SessionLocal()
        try:
            row = db.get(Book, book.id)
            assert row.title == "My Edited Title"
            assert row.description == "Written by hand"
            assert row.page_count == 1
            assert row.file_size == body["size"]
            assert row.content_hash not in (None, "0" * 64)
            assert row.indexed is False  # left for the background index
            assert tag_service.display_tags_for_resource(db, "book", book.id) == ["errata"]
            marks = db.query(Bookmark).filter_by(book_id=book.id).all()
            assert [m.label for m in marks] == ["Spells"]
            assert db.query(Book).filter(Book.relative_path == f"{rel}/core.pdf").count() == 1
        finally:
            db.close()

    def test_old_search_text_is_gone_and_new_text_is_found(
        self, client, admin_headers, shelf
    ):
        """A changed word must stop matching, and its replacement must start."""
        rel, system = shelf
        book = _shelve(rel, system.id, "lore.pdf", _pdf("zymurgical"), indexed=True)
        db = SessionLocal()
        db.execute(
            text(
                "INSERT INTO book_pages (book_id, page_number, content) "
                "VALUES (:bid, 1, 'zymurgical')"
            ),
            {"bid": book.id},
        )
        db.commit()
        db.close()
        assert _search_hits("zymurgical") == [book.id]

        # The real background task, so the index is actually rebuilt.
        with patch.object(runner, "run_ocr_queue"):
            resp = _replace(client, admin_headers, rel, "lore.pdf", _pdf("xylographic"))

        assert resp.status_code == 200, resp.text
        assert _search_hits("zymurgical") == []
        assert _search_hits("xylographic") == [book.id]
        db = SessionLocal()
        try:
            assert db.get(Book, book.id).indexed is True
        finally:
            db.close()

    def test_resets_the_ocr_checkpoint_but_keeps_the_dpi_override(
        self, client, admin_headers, shelf
    ):
        """Resuming at the old checkpoint would skip the new file's first pages."""
        rel, system = shelf
        book = _shelve(
            rel,
            system.id,
            "scan.pdf",
            _pdf("one", "two"),
            ocr_pending=True,
            ocr_pages_done=5,
            ocr_pages_skipped=2,
            ocr_dpi=400,
            index_failed=True,
            index_error="timed out",
        )
        with patch.object(reindex_queue, "drain_reindex_queue"):
            resp = _replace(client, admin_headers, rel, "scan.pdf", _pdf("one"))
        assert resp.status_code == 200, resp.text
        db = SessionLocal()
        try:
            row = db.get(Book, book.id)
            assert (row.ocr_pending, row.ocr_pages_done, row.ocr_pages_skipped) == (False, 0, 0)
            assert (row.index_failed, row.index_error) == (False, "")
            assert row.ocr_dpi == 400
        finally:
            db.close()

    def test_restores_a_missing_book(self, client, admin_headers, shelf):
        rel, system = shelf
        book = _shelve(rel, system.id, "lost.pdf", b"gone", is_missing=True)
        os.unlink(book.filepath)
        with patch.object(reindex_queue, "drain_reindex_queue"):
            resp = _replace(client, admin_headers, rel, "lost.pdf", _pdf("found"))
        assert resp.status_code == 200, resp.text
        db = SessionLocal()
        try:
            assert db.get(Book, book.id).is_missing is False
        finally:
            db.close()
        assert os.path.exists(book.filepath)

    def test_a_format_without_text_is_refreshed_without_indexing(
        self, client, admin_headers, shelf
    ):
        rel, system = shelf
        book = _shelve(
            rel, system.id, "cover.png", b"old", mime_type="image/png", page_count=1
        )
        with patch.object(reindex_queue, "drain_reindex_queue") as rescan, patch(
            "backend.indexer.generate_thumbnail", return_value=True
        ):
            resp = _replace(client, admin_headers, rel, "cover.png", b"\x89PNG new image")
        assert resp.status_code == 200, resp.text
        assert not rescan.called
        db = SessionLocal()
        try:
            row = db.get(Book, book.id)
            assert row.file_size == len(b"\x89PNG new image")
            assert row.has_thumbnail is True
        finally:
            db.close()

    def test_a_failed_re_read_still_reports_the_saved_file(
        self, client, admin_headers, shelf
    ):
        """The file is in place; a later scan sees its new size and rebuilds it."""
        rel, system = shelf
        book = _shelve(rel, system.id, "core.pdf", b"old", file_size=3)
        with patch(
            "backend.routers.files.replace.refresh_book_file", side_effect=RuntimeError("boom")
        ), patch.object(reindex_queue, "drain_reindex_queue") as rescan:
            resp = _replace(client, admin_headers, rel, "core.pdf", _pdf("new"))
        assert resp.status_code == 200, resp.text
        assert resp.json()["replaced"] is True
        assert not rescan.called
        db = SessionLocal()
        try:
            assert db.get(Book, book.id).file_size == 3
        finally:
            db.close()

    def test_refused_while_a_scan_runs(self, client, admin_headers, shelf):
        """An OCR worker resuming on the old checkpoint would splice two files."""
        rel, system = shelf
        _shelve(rel, system.id, "core.pdf", b"original")
        with patch.object(runner, "scan_in_progress", return_value=True):
            resp = _replace(client, admin_headers, rel, "core.pdf", b"new")
        assert resp.status_code == 409
        with open(os.path.join(LIB, rel, "core.pdf"), "rb") as f:
            assert f.read() == b"original"

    def test_refused_while_a_single_book_re_index_runs(self, client, admin_headers, shelf):
        """Only the replace re-index accepts replaces; the manual one does not."""
        rel, system = shelf
        _shelve(rel, system.id, "core.pdf", b"original")
        runner.set_status(live_scan_status(phase="indexing"))
        resp = _replace(client, admin_headers, rel, "core.pdf", b"new")
        assert resp.status_code == 409
        assert "scan or OCR run" in resp.json()["detail"]

    def test_accepted_while_the_replace_re_index_works_on_another_book(
        self, client, admin_headers, shelf
    ):
        """The batch case of issue #657: the previous replace's re-index is running."""
        rel, system = shelf
        busy = _shelve(rel, system.id, "first.pdf", _pdf("first"))
        book = _shelve(rel, system.id, "second.pdf", _pdf("second"))
        runner.set_status(
            live_scan_status(phase="indexing", kind=reindex_queue.REINDEX_KIND)
        )
        claims.claim_book(busy.id)
        with patch.object(reindex_queue, "drain_reindex_queue") as drain:
            resp = _replace(client, admin_headers, rel, "second.pdf", _pdf("revised"))
        assert resp.status_code == 200, resp.text
        assert drain.called
        assert reindex_queue._pop_queued() == book.id
        # The running drain's claim is its own; only the replace's was released.
        assert claims._claims == {busy.id}

    def test_refused_while_the_replace_re_index_works_on_this_book(
        self, client, admin_headers, shelf
    ):
        rel, system = shelf
        book = _shelve(rel, system.id, "core.pdf", b"original")
        runner.set_status(
            live_scan_status(phase="ocr", kind=reindex_queue.REINDEX_KIND)
        )
        claims.claim_book(book.id)
        resp = _replace(client, admin_headers, rel, "core.pdf", b"new")
        assert resp.status_code == 409
        assert "being re-indexed" in resp.json()["detail"]
        with open(os.path.join(LIB, rel, "core.pdf"), "rb") as f:
            assert f.read() == b"original"
        assert reindex_queue.queued_count() == 0

    def test_a_claim_left_by_a_dead_job_does_not_block(
        self, client, admin_headers, shelf
    ):
        rel, system = shelf
        book = _shelve(rel, system.id, "core.pdf", b"original")
        claims.claim_book(book.id)
        with patch.object(reindex_queue, "drain_reindex_queue"):
            resp = _replace(client, admin_headers, rel, "core.pdf", _pdf("new"))
        assert resp.status_code == 200, resp.text
        assert claims._claims == set()

    def test_a_batch_of_replaces_is_all_accepted_and_indexed(
        self, client, admin_headers, shelf
    ):
        """Back to back, with the real background drain between them."""
        rel, system = shelf
        names = [f"book{i}.pdf" for i in range(4)]
        books = [_shelve(rel, system.id, n, _pdf("draft")) for n in names]
        with patch.object(runner, "run_ocr_queue"):
            codes = [
                _replace(client, admin_headers, rel, n, _pdf(f"errata{i}")).status_code
                for i, n in enumerate(names)
            ]
        assert codes == [200] * 4
        for i, b in enumerate(books):
            assert _search_hits(f"errata{i}") == [b.id]
        assert reindex_queue.queued_count() == 0
        assert runner.get_status()["running"] is False

    def test_unindexed_path_is_a_409(self, client, admin_headers, shelf):
        rel, _ = shelf
        resp = _replace(client, admin_headers, rel, "nothing.pdf", b"new")
        assert resp.status_code == 409

    def test_unknown_policy_is_a_400(self, client, admin_headers, shelf):
        rel, _ = shelf
        resp = client.post(
            "/api/files/upload",
            headers=admin_headers,
            data={"destination": rel, "on_conflict": "overwrite"},
            files={"file": ("x.pdf", b"%PDF", "application/pdf")},
        )
        assert resp.status_code == 400
        assert not os.path.exists(os.path.join(LIB, rel, "x.pdf"))

    def test_requires_admin(self, client, gm_headers, shelf):
        rel, system = shelf
        _shelve(rel, system.id, "core.pdf", b"original")
        resp = _replace(client, gm_headers, rel, "core.pdf", b"new")
        assert resp.status_code == 403


class TestRefreshBookFile:
    """The format-agnostic re-read, per format family."""

    def _book(self, shelf, name: str, content: bytes, **fields) -> Book:
        rel, system = shelf
        return _shelve(rel, system.id, name, content, **fields)

    def test_an_image_counts_as_one_page(self, shelf):
        book = self._book(shelf, "art.png", b"img", mime_type="image/png", page_count=0)
        db = SessionLocal()
        try:
            row = db.get(Book, book.id)
            with patch("backend.indexer.generate_thumbnail", return_value=False) as thumb:
                refresh_book_file(row, "/tmp", db)
            assert row.page_count == 1
            assert thumb.called
        finally:
            db.close()

    def test_a_comic_is_counted_and_thumbnailed(self, shelf):
        book = self._book(shelf, "issue.cbz", b"zip", mime_type="application/vnd.comicbook+zip")
        db = SessionLocal()
        try:
            row = db.get(Book, book.id)
            with patch("backend.indexer._book_page_count", return_value=24), patch(
                "backend.indexer.generate_thumbnail", return_value=True
            ):
                refresh_book_file(row, "/tmp", db)
            assert row.page_count == 24
            assert row.has_thumbnail is True
        finally:
            db.close()

    def test_an_opaque_archive_is_neither_counted_nor_thumbnailed(self, shelf):
        book = self._book(shelf, "bundle.zip", b"zip", mime_type="application/zip")
        db = SessionLocal()
        try:
            row = db.get(Book, book.id)
            with patch("backend.indexer._book_page_count") as count, patch(
                "backend.indexer.generate_thumbnail"
            ) as thumb:
                refresh_book_file(row, "/tmp", db)
            assert not count.called
            assert not thumb.called
            assert row.file_size == 3
        finally:
            db.close()

    def test_an_unreadable_page_count_is_logged_not_raised(self, shelf):
        book = self._book(shelf, "broken.pdf", b"not a pdf", page_count=7)
        db = SessionLocal()
        try:
            row = db.get(Book, book.id)
            with patch("backend.indexer._book_page_count", side_effect=RuntimeError("bad")), patch(
                "backend.indexer.generate_thumbnail", return_value=False
            ):
                refresh_book_file(row, "/tmp", db)
            assert row.page_count == 7
        finally:
            db.close()

    def test_reset_clears_search_rows(self, shelf):
        book = self._book(shelf, "core.pdf", b"x", indexed=True)
        db = SessionLocal()
        try:
            db.execute(
                text(
                    "INSERT INTO book_pages (book_id, page_number, content) "
                    "VALUES (:bid, 1, 'quillwort')"
                ),
                {"bid": book.id},
            )
            db.commit()
            reset_book_index(db.get(Book, book.id), db)
            assert db.get(Book, book.id).indexed is False
        finally:
            db.close()
        assert _search_hits("quillwort") == []


"""Linked folders in the file manager, downloads and sidecar export (issue #978).

Grimoire reads through a symbolic link in the library and never writes through
one. Each write test checks the disk afterwards, not just the status code: the
failure worth defending against is a refusal that arrives *after* the file in
the admin's own library has already been moved or deleted.
"""
import io
import os
import shutil
import tempfile
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.config import LIBRARY_PATH, SessionLocal
from backend.metadata import export as sidecar_export
from backend.models import Book
from backend.services import library_fs as fs
from backend.services.library_fs import deletes

from .conftest import make_book, make_game_system

LIB = LIBRARY_PATH


@pytest.fixture
def linked():
    """``books/Linked-<stamp>/`` holding ``Core``, a link to a folder outside the library.

    The target holds ``rules.pdf`` and a ``sub/`` folder. Yields the stamp, the
    system folder's relative path, and the target folder.
    """
    stamp = uuid.uuid4().hex[:8]
    outside = Path(tempfile.mkdtemp(prefix="grimoire-elsewhere-"))
    (outside / "sub").mkdir()
    (outside / "rules.pdf").write_bytes(b"grimoire-test-fixture")
    system = f"books/Linked-{stamp}"
    os.makedirs(os.path.join(LIB, system, "Own"))
    os.symlink(outside, os.path.join(LIB, system, "Core"))
    yield stamp, system, outside
    shutil.rmtree(os.path.join(LIB, system), ignore_errors=True)
    shutil.rmtree(outside, ignore_errors=True)


def _book_in(db, stamp: str, filepath: str, **kw) -> Book:
    """A book row at ``filepath``, attached to ``db``."""
    system = make_game_system(name=f"Linked-{stamp}-{uuid.uuid4().hex[:4]}")
    book = make_book(system.id, filepath=filepath, **kw)
    return db.query(Book).filter(Book.id == book.id).one()


def _target_files(outside: Path) -> set[str]:
    return {
        os.path.relpath(os.path.join(root, f), outside)
        for root, _dirs, files in os.walk(outside)
        for f in files
    }


# ---------------------------------------------------------------------------
# Browsing
# ---------------------------------------------------------------------------


class TestBrowse:
    def _browse(self, client, headers, path):
        resp = client.get("/api/files/browse", params={"path": path}, headers=headers)
        assert resp.status_code == 200, resp.text
        return resp.json()

    def test_the_link_row_says_where_it_points(self, client, admin_headers, linked):
        _, system, outside = linked
        body = self._browse(client, admin_headers, system)
        rows = {e["name"]: e for e in body["entries"]}
        assert rows["Core"]["is_dir"] is True
        assert rows["Core"]["linked"] is True
        assert rows["Core"]["link_target"] == str(outside)
        assert rows["Core"]["broken_link"] is False
        assert rows["Own"]["linked"] is False
        assert rows["Own"]["link_target"] is None
        assert body["linked"] is False

    def test_a_linked_folder_opens_read_only(self, client, admin_headers, linked):
        _, system, _ = linked
        body = self._browse(client, admin_headers, f"{system}/Core")
        assert body["linked"] is True
        assert body["writable"] is False
        rows = {e["name"]: e for e in body["entries"]}
        assert set(rows) == {"rules.pdf", "sub"}
        assert all(e["linked"] for e in rows.values())
        # Inside the folder, not links themselves.
        assert all(e["link_target"] is None for e in rows.values())

    def test_a_broken_link_is_flagged(self, client, admin_headers, linked):
        _, system, _ = linked
        os.symlink("/nonexistent/grimoire-host-path", os.path.join(LIB, system, "Gone"))
        body = self._browse(client, admin_headers, system)
        gone = {e["name"]: e for e in body["entries"]}["Gone"]
        assert gone["is_dir"] is False
        assert gone["broken_link"] is True
        assert gone["link_target"] == "/nonexistent/grimoire-host-path"

    def test_climbing_out_through_a_link_is_still_refused(self, client, admin_headers, linked):
        _, system, _ = linked
        resp = client.get(
            "/api/files/browse",
            params={"path": f"{system}/Core/../.."},
            headers=admin_headers,
        )
        assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Writes are refused, and nothing on disk changes
# ---------------------------------------------------------------------------


class TestWritesAreRefused:
    def test_moving_out_of_a_linked_folder(self, client, admin_headers, linked):
        _, system, outside = linked
        resp = client.post(
            "/api/files/move",
            json={"sources": [f"{system}/Core/rules.pdf"], "destination": f"{system}/Own"},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["moved"] == []
        assert body["skipped"][0]["code"] == "read_only"
        assert _target_files(outside) == {"rules.pdf"}

    def test_moving_the_link_itself(self, client, admin_headers, linked):
        _, system, outside = linked
        resp = client.post(
            "/api/files/move",
            json={"sources": [f"{system}/Core"], "destination": f"{system}/Own"},
            headers=admin_headers,
        )
        assert resp.json()["skipped"][0]["code"] == "read_only"
        assert os.path.islink(os.path.join(LIB, system, "Core"))

    def test_moving_into_a_linked_folder(self, client, admin_headers, linked):
        _, system, outside = linked
        own = os.path.join(LIB, system, "Own", "mine.pdf")
        Path(own).write_bytes(b"grimoire-test-fixture")
        resp = client.post(
            "/api/files/move",
            json={"sources": [f"{system}/Own/mine.pdf"], "destination": f"{system}/Core"},
            headers=admin_headers,
        )
        assert resp.status_code == 409
        assert "only reads it" in resp.json()["detail"]
        assert os.path.exists(own)
        assert _target_files(outside) == {"rules.pdf"}

    @pytest.mark.parametrize("path", ["Core/rules.pdf", "Core"])
    def test_renaming(self, client, admin_headers, linked, path):
        _, system, outside = linked
        resp = client.post(
            "/api/files/rename",
            json={"path": f"{system}/{path}", "new_name": "renamed"},
            headers=admin_headers,
        )
        assert resp.status_code == 409
        assert _target_files(outside) == {"rules.pdf"}
        assert os.path.islink(os.path.join(LIB, system, "Core"))

    @pytest.mark.parametrize("path", ["Core/rules.pdf", "Core/sub", "Core"])
    def test_deleting_files(self, client, admin_headers, linked, path):
        _, system, outside = linked
        resp = client.post(
            "/api/files/delete",
            json={"path": f"{system}/{path}", "delete_files": True, "confirm_name": "Core"},
            headers=admin_headers,
        )
        assert resp.status_code == 409
        assert _target_files(outside) == {"rules.pdf"}
        assert (outside / "sub").is_dir()

    def test_removing_from_the_index_is_allowed(self, client, admin_headers, linked):
        # The soft delete forgets rows and touches nothing on disk.
        _, system, outside = linked
        resp = client.post(
            "/api/files/delete",
            json={"path": f"{system}/Core/rules.pdf"},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert _target_files(outside) == {"rules.pdf"}

    def test_deleting_an_empty_linked_folder(self, client, admin_headers, linked):
        _, system, outside = linked
        resp = client.request(
            "DELETE", "/api/files/folder", json={"path": f"{system}/Core/sub"}, headers=admin_headers
        )
        assert resp.status_code == 409
        assert (outside / "sub").is_dir()

    def test_creating_a_folder(self, client, admin_headers, linked):
        _, system, outside = linked
        resp = client.post(
            "/api/files/folder",
            json={"parent": f"{system}/Core", "name": "New"},
            headers=admin_headers,
        )
        assert resp.status_code == 409
        assert not (outside / "New").exists()

    def test_setting_a_marker(self, client, admin_headers, linked):
        _, system, outside = linked
        resp = client.put(
            "/api/files/folder/markers",
            json={"path": f"{system}/Core/sub", "nsfw": True},
            headers=admin_headers,
        )
        assert resp.status_code == 409
        assert os.listdir(outside / "sub") == []

    def test_uploading_into_a_linked_folder(self, linked):
        _, system, outside = linked
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.save_upload(f"{system}/Core", "new.pdf", io.BytesIO(b"%PDF-1.4"))
        assert exc.value.code == "read_only"
        assert _target_files(outside) == {"rules.pdf"}

    def test_a_folder_upload_through_a_link_creates_nothing(self, linked):
        _, system, outside = linked
        with pytest.raises(fs.LibraryFSError):
            fs.save_upload(
                system, "new.pdf", io.BytesIO(b"%PDF-1.4"), relative_dir="Core/made/here"
            )
        assert not (outside / "made").exists()

    def test_replacing_a_file_in_a_linked_folder(self, linked):
        stamp, system, outside = linked
        db = SessionLocal()
        try:
            _book_in(db, stamp, os.path.join(LIB, system, "Core", "rules.pdf"), relative_path=f"{system}/Core/rules.pdf")
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.replace_upload(db, f"{system}/Core", "rules.pdf", io.BytesIO(b"%PDF-new"))
            assert exc.value.code == "read_only"
        finally:
            db.close()
        assert (outside / "rules.pdf").read_bytes() == b"grimoire-test-fixture"

    def test_deleting_a_record_with_its_file(self, linked):
        stamp, system, outside = linked
        db = SessionLocal()
        try:
            book = _book_in(db, stamp, os.path.join(LIB, system, "Core", "rules.pdf"))
            with pytest.raises(fs.LibraryFSError):
                deletes.assert_records_deletable([book])
            with pytest.raises(fs.LibraryFSError):
                deletes.delete_record(db, Book, book, delete_file=True)
            assert db.query(Book).filter(Book.id == book.id).count() == 1
            # Forgetting the row alone is fine.
            deletes.delete_record(db, Book, book, delete_file=False)
        finally:
            db.close()
        assert _target_files(outside) == {"rules.pdf"}

    def test_changing_a_category_does_not_move_the_file(self, linked):
        stamp, system, outside = linked
        db = SessionLocal()
        try:
            book = _book_in(db, stamp, os.path.join(LIB, system, "Core", "rules.pdf"))
            assert fs.relocate_book_for_category(db, book, "adventures") is None
        finally:
            db.close()
        assert _target_files(outside) == {"rules.pdf"}

    def test_a_category_move_into_a_linked_folder_is_refused(self, linked):
        stamp, system, outside = linked
        own = os.path.join(LIB, system, "Own", "mine.pdf")
        Path(own).write_bytes(b"grimoire-test-fixture")
        db = SessionLocal()
        try:
            book = _book_in(db, stamp, own)
            # "Core" is the linked folder, and the one the core category maps to.
            assert fs.relocate_book_for_category(db, book, "core") is None
        finally:
            db.close()
        assert os.path.exists(own)
        assert _target_files(outside) == {"rules.pdf"}


# ---------------------------------------------------------------------------
# Downloads
# ---------------------------------------------------------------------------


@pytest.fixture
def dl_root(tmp_path):
    """A throwaway library whose ``books/Sys/Core`` links out of it."""
    import backend.routers.downloads as dl_mod
    from backend.services.library_fs import paths as fs_paths

    root = tmp_path / "library"
    outside = tmp_path / "elsewhere"
    (outside / "deep").mkdir(parents=True)
    (outside / "rules.pdf").write_bytes(b"%PDF-rules")
    (outside / "deep" / "appendix.pdf").write_bytes(b"%PDF-deep")
    (root / "books" / "Sys").mkdir(parents=True)
    (root / "books" / "Sys" / "own.pdf").write_bytes(b"%PDF-own")
    (root / "books" / "Sys" / "Core").symlink_to(outside)
    (root / "books" / "Sys" / "Loop").symlink_to(root / "books")
    with patch.object(dl_mod, "_LIBRARY_ROOT", root.resolve()), \
         patch.object(dl_mod, "_LIBRARY_DIR", str(root)), \
         patch.object(fs_paths, "LIBRARY_PATH", str(root)):
        yield root, outside


class TestDownloads:
    def test_a_linked_file_passes_the_path_guard(self, dl_root):
        from backend.routers.downloads._helpers import _safe_filepath

        root, outside = dl_root
        got = _safe_filepath(str(root / "books" / "Sys" / "Core" / "rules.pdf"))
        assert got == str((outside / "rules.pdf").resolve())

    def test_a_file_outside_the_library_still_fails_it(self, dl_root):
        from backend.routers.downloads._helpers import _safe_filepath

        root, outside = dl_root
        assert _safe_filepath(str(outside / "rules.pdf")) is None
        assert _safe_filepath(str(root / "books" / "Sys" / "Core" / ".." / "rules.pdf")) is None

    def test_a_folder_archive_follows_the_link_and_not_the_loop(
        self, client, admin_headers, dl_root
    ):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder", "folder": "books/Sys"},
        )
        assert resp.status_code == 200, resp.text
        names = set(zipfile.ZipFile(io.BytesIO(resp.content)).namelist())
        assert names == {"own.pdf", "Core/rules.pdf", "Core/deep/appendix.pdf"}


# ---------------------------------------------------------------------------
# Sidecar export
# ---------------------------------------------------------------------------


class TestSidecarExport:
    def test_a_book_in_a_linked_folder_is_skipped(self, linked):
        stamp, system, outside = linked
        db = SessionLocal()
        try:
            book = _book_in(db, stamp, os.path.join(LIB, system, "Core", "rules.pdf"))
            result = sidecar_export.export_book(db, book, ["opf"])
        finally:
            db.close()
        assert result.skipped_linked == 1
        assert result.written == 0
        assert _target_files(outside) == {"rules.pdf"}

    def test_the_count_is_merged_and_reported(self):
        total = sidecar_export.ExportResult()
        total.merge(sidecar_export.ExportResult(skipped_linked=2))
        assert total.skipped_linked == 2


# ---------------------------------------------------------------------------
# Review follow-ups: links that are not on the path from the root
# ---------------------------------------------------------------------------


class TestLinksInTheWay:
    def test_an_upload_never_replaces_a_broken_link(self, linked):
        _, system, _ = linked
        link = os.path.join(LIB, system, "Own", "Book.pdf")
        os.symlink("/nonexistent/grimoire-host/Book.pdf", link)
        result = fs.save_upload(
            f"{system}/Own", "Book.pdf", io.BytesIO(b"%PDF-1.4"), on_conflict="rename"
        )
        assert result["name"] == "Book (2).pdf"
        assert os.path.islink(link)

    def test_a_move_never_lands_on_a_broken_link(self, linked):
        _, system, _ = linked
        link = os.path.join(LIB, system, "Own", "mine.pdf")
        os.symlink("/nonexistent/grimoire-host/mine.pdf", link)
        Path(LIB, system, "mine.pdf").write_bytes(b"grimoire-test-fixture")
        result = fs.move_paths(SessionLocal(), [f"{system}/mine.pdf"], f"{system}/Own")
        assert result.skipped[0]["code"] == "conflict"
        assert os.path.islink(link)

    def test_a_rename_never_lands_on_a_broken_link(self, linked):
        _, system, _ = linked
        os.symlink("/nonexistent/grimoire-host/x", os.path.join(LIB, system, "Own", "taken"))
        Path(LIB, system, "Own", "mine.pdf").write_bytes(b"grimoire-test-fixture")
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, f"{system}/Own/mine.pdf", "taken")
        finally:
            db.close()
        assert exc.value.code == "conflict"
        assert os.path.islink(os.path.join(LIB, system, "Own", "taken"))

    @pytest.mark.parametrize("action", ["move", "rename", "delete"])
    def test_a_folder_holding_a_link_stays_put(self, linked, action):
        # The folder's own path has no link on it; the link is *inside* it.
        _, system, outside = linked
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                if action == "move":
                    os.makedirs(os.path.join(LIB, "books", f"Dest-{system[-8:]}"), exist_ok=True)
                    result = fs.move_paths(db, [system], f"books/Dest-{system[-8:]}")
                    raise fs.LibraryFSError(result.skipped[0]["reason"], code=result.skipped[0]["code"])
                if action == "rename":
                    fs.rename_path(db, system, "Renamed")
                if action == "delete":
                    fs.delete_path(db, system, confirm_name=os.path.basename(system))
        finally:
            db.close()
            shutil.rmtree(os.path.join(LIB, "books", f"Dest-{system[-8:]}"), ignore_errors=True)
        assert exc.value.code == "read_only"
        assert "holds a link" in exc.value.message
        assert os.path.islink(os.path.join(LIB, system, "Core"))
        assert _target_files(outside) == {"rules.pdf"}

    def test_a_folder_holding_a_link_is_not_empty(self, linked):
        _, system, _ = linked
        os.makedirs(os.path.join(LIB, system, "Own", "shell"))
        os.symlink(".", os.path.join(LIB, system, "Own", "shell", "self"))
        # A self-link once sent this round until the OS link limit.
        assert deletes.folder_has_content(Path(LIB, system, "Own", "shell")) is True

    def test_a_marker_that_is_a_link_is_not_written_through(self, linked):
        _, system, outside = linked
        os.symlink(outside / "rules.pdf", os.path.join(LIB, system, "Own", ".nsfw"))
        before = (outside / "rules.pdf").stat().st_mtime_ns
        with pytest.raises(fs.LibraryFSError):
            fs.set_folder_markers(f"{system}/Own", nsfw=True)
        assert (outside / "rules.pdf").stat().st_mtime_ns == before

    def test_a_path_spelled_through_an_alias_of_the_root_is_still_checked(self, linked, tmp_path):
        _, system, _ = linked
        alias = tmp_path / "alias"
        alias.symlink_to(LIB)
        via_alias = alias / system / "Core" / "rules.pdf"
        with pytest.raises(fs.LibraryFSError):
            fs.assert_not_linked(via_alias)


class TestExportLinkFiles:
    def _book(self, stamp, path):
        db = SessionLocal()
        return db, _book_in(db, stamp, path)

    def test_a_cover_that_is_a_link_is_not_written_through(self, linked, monkeypatch):
        stamp, system, outside = linked
        own = os.path.join(LIB, system, "Own", "mine.pdf")
        Path(own).write_bytes(b"grimoire-test-fixture")
        victim = outside / "victim.jpg"
        victim.write_bytes(b"theirs")
        os.symlink(victim, os.path.join(LIB, system, "Own", "mine.cover.jpg"))
        thumb = Path(tempfile.mkdtemp()) / "t.webp"
        thumb.write_bytes(b"ours")
        monkeypatch.setattr(sidecar_export, "_thumbnail_source", lambda book: str(thumb))
        db, book = self._book(stamp, own)
        try:
            result = sidecar_export.export_book(
                db, book, ["opf"], covers=True, overwrite_foreign=True
            )
        finally:
            db.close()
        assert victim.read_bytes() == b"theirs"
        assert result.skipped_linked == 1

    def test_a_sidecar_that_is_a_link_is_left_alone(self, linked):
        stamp, system, outside = linked
        own = os.path.join(LIB, system, "Own", "mine.pdf")
        Path(own).write_bytes(b"grimoire-test-fixture")
        target = outside / "theirs.opf"
        target.write_text("theirs")
        sidecar = os.path.join(LIB, system, "Own", "mine.opf")
        os.symlink(target, sidecar)
        db, book = self._book(stamp, own)
        try:
            result = sidecar_export.export_book(db, book, ["opf"], overwrite_foreign=True)
        finally:
            db.close()
        assert os.path.islink(sidecar)
        assert target.read_text() == "theirs"
        assert result.skipped_linked == 1

    def test_the_library_run_asks_once_per_folder(self, linked, monkeypatch):
        calls = []
        real = sidecar_export.library_links.first_link

        def counting(path, root):
            calls.append(path)
            return real(path, root)

        monkeypatch.setattr(sidecar_export.library_links, "first_link", counting)
        cache: dict[str, bool] = {}
        assert sidecar_export._in_linked_folder("/x/y", cache) is False
        assert sidecar_export._in_linked_folder("/x/y", cache) is False
        assert calls == ["/x/y"]

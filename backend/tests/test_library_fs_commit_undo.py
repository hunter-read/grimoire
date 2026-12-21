"""A file-manager move or delete whose COMMIT fails leaves the disk as it was.

The files move (or go) before the database writes are committed, so a COMMIT
that fails - the database busy past its timeout, a full disk, a lost connection
- used to leave them at their new paths (or gone) while every row, folder tag
and folder access rule stayed at the old ones. These tests make that COMMIT
fail and check nothing on disk or in the database changed. They run on SQLite
and, with ``TEST_DATABASE_URL`` set, on PostgreSQL.
"""
import json
import logging
import os
import shutil
import threading
import uuid
from pathlib import Path

import pytest

from backend import config
from backend.config import LIBRARY_PATH, SessionLocal
from backend.models import Book, FolderAccessRule, GameSystem, MapFolder
from backend.models.access import LEVEL_GM
from backend.services import library_fs as fs
from backend.services.library_fs import moves
from backend.services.library_fs.deletes import delete_record
from backend.services.library_fs import set_aside
from backend.services.library_fs.set_aside import SetAside, is_aside_name, sweep_pending_deletes

from .conftest import make_book, make_game_system


@pytest.fixture
def shelf():
    """A unique system folder under books/ with ``Core/GM`` and ``Vault`` in it."""
    name = f"Undo-{uuid.uuid4().hex[:8]}"
    root = Path(LIBRARY_PATH) / "books" / name
    (root / "Core" / "GM").mkdir(parents=True)
    (root / "Vault").mkdir()
    system = make_game_system(name=name)
    yield {"name": name, "root": root, "rel": f"books/{name}", "system": system}
    for path, _dirs, _files in os.walk(root):
        os.chmod(path, 0o755)
    shutil.rmtree(root, ignore_errors=True)
    # Folder access rules are global: one left behind would hide books elsewhere.
    db = SessionLocal()
    try:
        db.query(FolderAccessRule).filter(FolderAccessRule.path.contains(name)).delete(
            synchronize_session=False
        )
        db.query(MapFolder).filter(MapFolder.path.contains(name)).delete(
            synchronize_session=False
        )
        db.query(Book).filter(Book.relative_path.contains(name)).delete(
            synchronize_session=False
        )
        db.commit()
    finally:
        db.close()


def _book(shelf, rel_in_shelf, **kw):
    path = shelf["root"] / rel_in_shelf
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"grimoire-test-fixture")
    return make_book(
        shelf["system"].id,
        filename=path.name,
        filepath=str(path),
        relative_path=f"{shelf['rel']}/{rel_in_shelf}",
        **kw,
    )


def _sidecar(shelf, rel_in_shelf):
    path = shelf["root"] / rel_in_shelf
    path.write_text("<package/>")
    return path


def _thumbnail(book):
    thumb = fs._thumb_file("books", book.title, book.filepath)
    thumb.parent.mkdir(parents=True, exist_ok=True)
    thumb.write_bytes(b"RIFF thumb")
    return thumb


def _guard(shelf):
    """A folder access rule and a gallery tag row on ``Core/GM``."""
    db = SessionLocal()
    try:
        db.add(FolderAccessRule(path=f"{shelf['rel']}/Core/GM", level=LEVEL_GM))
        db.add(MapFolder(path=f"{shelf['rel']}/Core/GM", tags=["secret"]))
        db.commit()
    finally:
        db.close()


def _failing_commit(db, monkeypatch, before=None):
    """Make ``db``'s next COMMIT fail, after running ``before`` if given."""

    def commit():
        if before is not None:
            before()
        raise RuntimeError("COMMIT failed")

    monkeypatch.setattr(db, "commit", commit)


def _rows(book_ids):
    db = SessionLocal()
    try:
        return {
            book_id: (row.relative_path, row.filepath)
            for book_id in book_ids
            if (row := db.get(Book, book_id)) is not None
        }
    finally:
        db.close()


def _guards(shelf):
    db = SessionLocal()
    try:
        rules = sorted(
            (r.path, r.level)
            for r in db.query(FolderAccessRule).filter(
                FolderAccessRule.path.contains(shelf["name"])
            )
        )
        tags = sorted(
            (f.path, tuple(f.tags or []))
            for f in db.query(MapFolder).filter(MapFolder.path.contains(shelf["name"]))
        )
        return rules, tags
    finally:
        db.close()


def _hidden(directory):
    return [n for n in os.listdir(directory) if is_aside_name(n)]


def _notes():
    directory = Path(config.PENDING_DELETE_DIR)
    return sorted(directory.glob("*.json")) if directory.is_dir() else []


def _outside_book(path):
    """A book row for a file outside the library, known only by its absolute path."""
    return make_book(
        make_game_system().id,
        filepath=str(path),
        relative_path=f"outside-{uuid.uuid4().hex}.pdf",
    )


def _forget(book_id):
    db = SessionLocal()
    try:
        db.query(Book).filter_by(id=book_id).delete()
        db.commit()
    finally:
        db.close()


def _settle_everything():
    """Settle every note a test left, so none outlives it."""
    db = SessionLocal()
    try:
        sweep_pending_deletes(db, min_age=0)
    finally:
        db.close()
    assert _notes() == []


# ---------------------------------------------------------------------------
# Moves
# ---------------------------------------------------------------------------


class TestMoveCommitFails:
    def test_every_item_goes_back_with_its_rows_and_rules(self, shelf, monkeypatch):
        root, rel = shelf["root"], shelf["rel"]
        dmg = _book(shelf, "Core/GM/dmg.pdf", title="DMG", has_thumbnail=True)
        thumb = _thumbnail(dmg)
        inner_opf = _sidecar(shelf, "Core/GM/dmg.opf")
        loose = _book(shelf, "Core/loose.pdf", title="Loose", has_thumbnail=True)
        loose_thumb = _thumbnail(loose)
        loose_opf = _sidecar(shelf, "Core/loose.opf")
        _guard(shelf)
        rows, guards = _rows([dmg.id, loose.id]), _guards(shelf)

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.move_paths(db, [f"{rel}/Core/GM", f"{rel}/Core/loose.pdf"], f"{rel}/Vault")
        finally:
            db.close()

        assert exc.value.code == "io_error"
        assert "left where it was" in exc.value.message
        for path in (dmg.filepath, inner_opf, loose.filepath, loose_opf, thumb, loose_thumb):
            assert os.path.isfile(path), path
        assert os.listdir(root / "Vault") == []
        assert _rows([dmg.id, loose.id]) == rows
        assert _guards(shelf) == guards
        assert guards[0] == [(f"{rel}/Core/GM", LEVEL_GM)]

    def test_nothing_is_committed_before_the_batch_commits(self, shelf, monkeypatch):
        """On SQLite a savepoint released outside a transaction commits on its own.

        The first item's relink must still be invisible to another connection
        when the batch's own COMMIT runs, or that COMMIT failing could no
        longer take it back.
        """
        rel = shelf["rel"]
        one = _book(shelf, "Core/one.pdf")
        two = _book(shelf, "Core/two.pdf")
        rows = _rows([one.id, two.id])
        seen = {}

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch, before=lambda: seen.update(_rows([one.id, two.id])))
            with pytest.raises(fs.LibraryFSError):
                fs.move_paths(db, [f"{rel}/Core/one.pdf", f"{rel}/Core/two.pdf"], f"{rel}/Vault")
        finally:
            db.close()

        assert seen == rows
        assert _rows([one.id, two.id]) == rows
        assert os.path.isfile(one.filepath) and os.path.isfile(two.filepath)

    def test_an_item_that_cannot_go_back_is_reported(self, shelf, monkeypatch):
        root, rel = shelf["root"], shelf["rel"]
        _book(shelf, "Core/GM/dmg.pdf")

        def take_its_place():
            # Something new at the old path: the folder cannot be put back onto it.
            (root / "Core" / "GM").mkdir()
            (root / "Core" / "GM" / "new.txt").write_text("new")

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch, before=take_its_place)
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.move_paths(db, [f"{rel}/Core/GM"], f"{rel}/Vault")
        finally:
            db.close()

        assert exc.value.code == "io_error"
        assert "could not be moved back" in exc.value.message
        assert (root / "Vault" / "GM" / "dmg.pdf").is_file()

    def test_a_successful_batch_still_commits(self, shelf):
        rel = shelf["rel"]
        one = _book(shelf, "Core/one.pdf")
        db = SessionLocal()
        try:
            result = fs.move_paths(db, [f"{rel}/Core/one.pdf"], f"{rel}/Vault")
        finally:
            db.close()
        assert result.count == 1
        assert _rows([one.id])[one.id][0] == f"{rel}/Vault/one.pdf"


class TestUndoRelocation:
    def _moved(self, tmp_path):
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        dest = tmp_path / "b" / "x.pdf"
        dest.write_bytes(b"x")
        return tmp_path / "a" / "x.pdf", dest

    def test_it_crosses_filesystems_back(self, tmp_path, monkeypatch):
        src, dest = self._moved(tmp_path)

        def exdev(*a, **k):
            raise OSError(18, "Invalid cross-device link")

        monkeypatch.setattr(os, "replace", exdev)
        assert moves._undo_relocation(src, dest, []) is True
        assert src.is_file() and not dest.exists()

    @pytest.mark.parametrize("errno", [13, 18])
    def test_it_answers_false_when_the_item_stays(self, tmp_path, monkeypatch, errno):
        src, dest = self._moved(tmp_path)

        def refuse(*a, **k):
            raise OSError(errno, "refused")

        monkeypatch.setattr(os, "replace", refuse)
        monkeypatch.setattr(shutil, "move", refuse)
        assert moves._undo_relocation(src, dest, []) is False
        assert dest.is_file()

    def test_a_thumbnail_that_will_not_go_back_is_logged(self, tmp_path, monkeypatch, caplog):
        src, dest = self._moved(tmp_path)
        thumb = fs._thumb_file("books", "Undo", str(dest))
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(b"RIFF")
        was = fs._thumb_file("books", "Undo", str(src))
        real_replace = os.replace

        def refuse_thumbnails(a, b, *rest, **k):
            if str(a).endswith(".webp"):
                raise OSError(13, "refused")
            return real_replace(a, b, *rest, **k)

        monkeypatch.setattr(os, "replace", refuse_thumbnails)
        with caplog.at_level(logging.WARNING):
            assert moves._undo_relocation(src, dest, [], [(was, thumb)])
        assert "Could not move thumbnail" in caplog.text
        thumb.unlink()


# ---------------------------------------------------------------------------
# Deletes
# ---------------------------------------------------------------------------


class TestDeleteCommitFails:
    def test_delete_record_keeps_the_file_and_its_sidecar(self, tmp_path, monkeypatch):
        target = tmp_path / "kept.pdf"
        target.write_bytes(b"%PDF-1.4 stub")
        opf = tmp_path / "kept.opf"
        opf.write_text("<package/>")
        book = make_book(make_game_system().id, filepath=str(target))

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            with pytest.raises(fs.LibraryFSError):
                delete_record(db, Book, db.get(Book, book.id))
        finally:
            db.close()

        assert target.is_file() and opf.is_file()
        assert sorted(os.listdir(tmp_path)) == ["kept.opf", "kept.pdf"]
        assert _rows([book.id])

    def test_a_file_delete_keeps_the_file_sidecar_thumbnail_and_row(self, shelf, monkeypatch):
        rel = shelf["rel"]
        book = _book(shelf, "Core/doomed.pdf", title="Doomed", has_thumbnail=True)
        thumb = _thumbnail(book)
        opf = _sidecar(shelf, "Core/doomed.opf")
        rows = _rows([book.id])

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            with pytest.raises(fs.LibraryFSError):
                fs.delete_path(db, f"{rel}/Core/doomed.pdf")
        finally:
            db.close()

        assert os.path.isfile(book.filepath) and opf.is_file() and thumb.is_file()
        assert _hidden(shelf["root"] / "Core") == []
        assert _rows([book.id]) == rows

    def test_a_folder_delete_keeps_the_tree_rows_rules_and_system(self, shelf, monkeypatch):
        root, rel = shelf["root"], shelf["rel"]
        dmg = _book(shelf, "Core/GM/dmg.pdf", title="DMG", has_thumbnail=True)
        thumb = _thumbnail(dmg)
        opf = _sidecar(shelf, "Core/GM/dmg.opf")
        loose = _book(shelf, "Core/loose.pdf")
        _guard(shelf)
        rows, guards = _rows([dmg.id, loose.id]), _guards(shelf)

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            with pytest.raises(fs.LibraryFSError):
                fs.delete_path(db, rel, confirm_name=shelf["name"])
        finally:
            db.close()

        for path in (dmg.filepath, opf, loose.filepath, thumb):
            assert os.path.isfile(path), path
        assert _hidden(root.parent) == []
        assert _rows([dmg.id, loose.id]) == rows
        assert _guards(shelf) == guards
        db = SessionLocal()
        try:
            assert db.get(GameSystem, shelf["system"].id) is not None
        finally:
            db.close()

    def test_an_unindex_keeps_the_covers_of_rows_it_could_not_drop(self, shelf, monkeypatch):
        rel = shelf["rel"]
        book = _book(shelf, "Core/kept.pdf", title="Kept", has_thumbnail=True)
        thumb = _thumbnail(book)

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            with pytest.raises(fs.LibraryFSError):
                fs.unindex_path(db, f"{rel}/Core/kept.pdf")
        finally:
            db.close()
        assert thumb.is_file() and _rows([book.id])

        db = SessionLocal()
        try:
            fs.unindex_path(db, f"{rel}/Core/kept.pdf")
        finally:
            db.close()
        assert not thumb.exists() and not _rows([book.id])
        assert os.path.isfile(book.filepath)

    def test_a_delete_that_commits_leaves_nothing_hidden(self, shelf):
        root, rel = shelf["root"], shelf["rel"]
        book = _book(shelf, "Core/gone.pdf")
        _sidecar(shelf, "Core/gone.opf")
        _book(shelf, "Core/GM/dmg.pdf")
        db = SessionLocal()
        try:
            fs.delete_path(db, f"{rel}/Core/gone.pdf")
            fs.delete_path(db, f"{rel}/Core/GM", confirm_name="GM")
        finally:
            db.close()
        assert sorted(os.listdir(root / "Core")) == []
        assert _rows([book.id]) == {}

    def test_a_rollback_that_fails_still_puts_everything_back(self, shelf, monkeypatch):
        rel = shelf["rel"]
        moved = _book(shelf, "Core/moved.pdf")
        doomed = _book(shelf, "Core/doomed.pdf")

        def broken_rollback():
            raise RuntimeError("ROLLBACK failed")

        for action in (
            lambda db: fs.move_paths(db, [f"{rel}/Core/moved.pdf"], f"{rel}/Vault"),
            lambda db: fs.delete_path(db, f"{rel}/Core/doomed.pdf"),
        ):
            db = SessionLocal()
            try:
                _failing_commit(db, monkeypatch)
                monkeypatch.setattr(db, "rollback", broken_rollback)
                with pytest.raises((RuntimeError, fs.LibraryFSError)):
                    action(db)
            finally:
                monkeypatch.undo()
                db.close()
        assert os.path.isfile(moved.filepath) and os.path.isfile(doomed.filepath)
        assert os.listdir(shelf["root"] / "Vault") == []
        assert _hidden(shelf["root"] / "Core") == []
        assert _notes() == []


class TestMoveAlongsideOtherWriters:
    def test_a_commit_from_another_connection_mid_move_does_not_spoil_it(
        self, shelf, monkeypatch
    ):
        """The batch reads, moves files, then writes. On SQLite another writer
        committing in between used to leave the batch's snapshot stale, and
        SQLite then refused it the write lock outright - every item skipped."""
        rel = shelf["rel"]
        one = _book(shelf, "Core/one.pdf")
        two = _book(shelf, "Core/two.pdf")
        system_id = shelf["system"].id
        other = {}

        def write_elsewhere():
            s = SessionLocal()
            try:
                s.get(GameSystem, system_id).description = "written meanwhile"
                s.commit()
                other["done"] = True
            except Exception as e:  # noqa: BLE001 - reported by the assertion below
                other["error"] = e
            finally:
                s.close()

        real_replace = os.replace

        def replace(a, b, *rest, **k):
            if "thread" not in other:
                other["thread"] = threading.Thread(target=write_elsewhere)
                other["thread"].start()
                # Long enough for it to commit, unless the move holds the
                # write lock - then it waits for the move to finish instead.
                other["thread"].join(timeout=1)
            return real_replace(a, b, *rest, **k)

        monkeypatch.setattr(os, "replace", replace)
        db = SessionLocal()
        try:
            result = fs.move_paths(
                db, [f"{rel}/Core/one.pdf", f"{rel}/Core/two.pdf"], f"{rel}/Vault"
            )
        finally:
            db.close()
        other["thread"].join(timeout=60)

        assert result.skipped == [] and result.count == 2
        assert other.get("done") and "error" not in other
        rows = _rows([one.id, two.id])
        assert rows[one.id][0] == f"{rel}/Vault/one.pdf"
        assert rows[two.id][0] == f"{rel}/Vault/two.pdf"
        check = SessionLocal()
        try:
            assert check.get(GameSystem, system_id).description == "written meanwhile"
        finally:
            check.close()


def _stubborn_rmtree(monkeypatch):
    """Make removing anything a delete set aside fail, as a locked folder would."""
    real_rmtree = shutil.rmtree

    def stubborn(path, *a, **k):
        if is_aside_name(Path(path).name):
            raise OSError(1, "Operation not permitted")
        return real_rmtree(path, *a, **k)

    monkeypatch.setattr(shutil, "rmtree", stubborn)


class TestLeftoversAfterACommittedDelete:
    def test_what_is_left_stays_hidden_and_is_reported(self, shelf, monkeypatch):
        root, rel = shelf["root"], shelf["rel"]
        dmg = _book(shelf, "Core/GM/dmg.pdf")
        _guard(shelf)
        _stubborn_rmtree(monkeypatch)
        db = SessionLocal()
        try:
            result = fs.delete_path(db, f"{rel}/Core/GM", confirm_name="GM")
        finally:
            db.close()
        monkeypatch.undo()

        assert result["leftover"] is True
        # The rows and the GM-only rule are gone, so nothing may be left where
        # a scan would index it again - open to everyone.
        assert not (root / "Core" / "GM").exists()
        assert _rows([dmg.id]) == {}
        assert _guards(shelf) == ([], [])
        assert len(_hidden(root / "Core")) == 1
        db = SessionLocal()
        try:
            assert fs.folder_has_content(root / "Core") is False
            # A young note may be a delete still in progress elsewhere.
            assert sweep_pending_deletes(db) == 0
            assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert _hidden(root / "Core") == []
        assert not (root / "Core" / "GM").exists()
        assert _notes() == []

    def test_the_route_reports_the_leftover(self, client, admin_headers, shelf, monkeypatch):
        rel = shelf["rel"]
        _book(shelf, "Core/GM/dmg.pdf")
        _stubborn_rmtree(monkeypatch)
        resp = client.post(
            "/api/files/delete",
            json={"path": f"{rel}/Core/GM", "confirm_name": "GM", "delete_files": True},
            headers=admin_headers,
        )
        monkeypatch.undo()
        assert resp.status_code == 200, resp.text
        assert resp.json()["leftover"] is True
        _settle_everything()


class TestSweep:
    def test_a_delete_that_never_committed_is_put_back_with_its_sidecars(self, shelf):
        rel = shelf["rel"]
        book = _book(shelf, "Core/kept.pdf")
        opf = _sidecar(shelf, "Core/kept.opf")
        dmg = _book(shelf, "Core/GM/dmg.pdf")
        held = SetAside(Path(book.filepath))
        held.hold(Path(book.filepath))
        held.hold(opf)
        SetAside(shelf["root"] / "Core" / "GM").hold(shelf["root"] / "Core" / "GM")
        assert len(_notes()) == 2  # one per delete, its sidecars included
        # A crash here: renamed aside, nothing committed, the rows still there.
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 2
        finally:
            db.close()
        assert os.path.isfile(book.filepath) and opf.is_file()
        assert os.path.isfile(dmg.filepath)
        assert _hidden(shelf["root"] / "Core") == []
        assert _rows([book.id])[book.id][0] == f"{rel}/Core/kept.pdf"

    def test_a_committed_delete_takes_its_sidecars_too(self, shelf):
        book = _book(shelf, "Core/gone.pdf")
        opf = _sidecar(shelf, "Core/gone.opf")
        held = SetAside(Path(book.filepath))
        held.hold(Path(book.filepath))
        held.hold(opf)
        _forget(book.id)
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert os.listdir(shelf["root"] / "Core") == ["GM"]

    def test_a_folder_kept_only_by_its_access_rule_is_put_back(self, shelf):
        (shelf["root"] / "Core" / "GM" / "notes.txt").write_text("x")
        _guard(shelf)
        SetAside(shelf["root"] / "Core" / "GM").hold(shelf["root"] / "Core" / "GM")
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert (shelf["root"] / "Core" / "GM" / "notes.txt").is_file()

    def test_a_row_outside_the_library_counts_too(self, tmp_path, monkeypatch):
        target = tmp_path / "outside.pdf"
        target.write_bytes(b"x")
        _outside_book(target)
        # A relative path is held by its absolute one.
        monkeypatch.chdir(tmp_path)
        held = SetAside(Path("outside.pdf"))
        held.hold(Path("outside.pdf"))
        monkeypatch.undo()
        assert held.primary == target
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert target.is_file()

    def test_a_name_taken_meanwhile_gets_a_restored_name(self, tmp_path, caplog):
        taken = tmp_path / "taken.pdf"
        taken.write_bytes(b"old")
        _outside_book(taken)
        held = SetAside(taken)
        held.hold(taken)
        taken.write_bytes(b"new")
        (tmp_path / "taken (restored).pdf").write_bytes(b"older")
        db = SessionLocal()
        try:
            with caplog.at_level(logging.WARNING):
                assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert taken.read_bytes() == b"new"
        assert (tmp_path / "taken (restored 2).pdf").read_bytes() == b"old"
        assert "taken (restored 2).pdf" in caplog.text

    def test_a_young_note_waits(self, tmp_path):
        target = tmp_path / "doomed.pdf"
        target.write_bytes(b"x")
        SetAside(target).hold(target)
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db) == 0
        finally:
            db.close()
        assert len(_notes()) == 1
        _settle_everything()

    def test_notes_it_cannot_act_on_are_kept_or_dropped(self, tmp_path, caplog):
        # Gone already, from a folder that is there: nothing to do but forget it.
        gone = tmp_path / "gone.pdf"
        gone.write_bytes(b"x")
        held = SetAside(gone)
        held.hold(gone)
        held.held[0][1].unlink()
        # Unreadable, or naming paths no delete would: kept, and said so.
        broken = Path(config.PENDING_DELETE_DIR) / "broken.json"
        broken.write_text("{not json")
        odd = Path(config.PENDING_DELETE_DIR) / "odd.json"
        odd.write_text(
            json.dumps(
                {
                    "primary": str(tmp_path / "x"),
                    "stamp": 0,
                    "items": [[str(tmp_path / "x"), str(tmp_path / "elsewhere" / "x")]],
                }
            )
        )

        db = SessionLocal()
        try:
            with caplog.at_level(logging.WARNING):
                assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert "unreadable" in caplog.text and "unexpected paths" in caplog.text
        assert sorted(n.name for n in _notes()) == ["broken.json", "odd.json"]
        broken.unlink()
        odd.unlink()

    def test_a_folder_that_is_not_there_right_now_keeps_its_note(self, tmp_path, caplog):
        """A volume not mounted is not proof the delete finished."""
        mount = tmp_path / "mount"
        mount.mkdir()
        target = mount / "doomed.pdf"
        target.write_bytes(b"x")
        held = SetAside(target)
        held.hold(target)
        aside = held.held[0][1]
        os.rename(mount, tmp_path / "unmounted")
        db = SessionLocal()
        try:
            with caplog.at_level(logging.WARNING):
                assert sweep_pending_deletes(db, min_age=0) == 0
        finally:
            db.close()
        assert len(_notes()) == 1 and "right now" in caplog.text
        os.rename(tmp_path / "unmounted", mount)
        assert aside.exists()
        _settle_everything()
        assert not aside.exists()

    def test_one_that_cannot_be_settled_yet_keeps_what_is_left(self, tmp_path, monkeypatch):
        doomed = tmp_path / "doomed.pdf"
        doomed.write_bytes(b"x")
        opf = tmp_path / "doomed.opf"
        opf.write_text("<package/>")
        held = SetAside(doomed)
        held.hold(doomed)
        held.hold(opf)
        stubborn = held.held[1][1]
        real_unlink = Path.unlink

        def refuse_one(self, *a, **k):
            if self == stubborn:
                raise OSError(13, "Permission denied")
            return real_unlink(self, *a, **k)

        monkeypatch.setattr(Path, "unlink", refuse_one)
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 0
        finally:
            db.close()
        monkeypatch.undo()
        (note,) = _notes()
        assert json.loads(note.read_text())["items"] == [[str(opf), str(stubborn)]]
        _settle_everything()
        assert _hidden(tmp_path) == []

    def test_a_scan_settles_them(self, monkeypatch):
        from backend.services.library_scan import runner

        calls = []
        monkeypatch.setattr(runner, "sweep_pending_deletes", lambda db: calls.append(db) or 1)
        db = SessionLocal()
        try:
            runner._settle_pending_deletes(db)

            def broken(db):
                raise RuntimeError("boom")

            monkeypatch.setattr(runner, "sweep_pending_deletes", broken)
            runner._settle_pending_deletes(db)  # logged, never raised
        finally:
            db.close()
        assert len(calls) == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write to any folder")
class TestFolderDeleteChecksEveryFolder:
    @pytest.mark.parametrize("mode", [0o555, 0o000], ids=["read-only", "unreadable"])
    def test_a_locked_subfolder_is_refused_before_anything_goes(self, shelf, mode):
        root, rel = shelf["root"], shelf["rel"]
        loose = _book(shelf, "Core/loose.pdf")
        dmg = _book(shelf, "Core/GM/dmg.pdf")
        rows = _rows([loose.id, dmg.id])
        os.chmod(root / "Core" / "GM", mode)
        try:
            db = SessionLocal()
            try:
                with pytest.raises(fs.LibraryFSError) as exc:
                    fs.delete_path(db, f"{rel}/Core", confirm_name="Core")
            finally:
                db.close()
        finally:
            os.chmod(root / "Core" / "GM", 0o755)

        assert exc.value.code == "io_error"
        assert os.path.isfile(loose.filepath) and os.path.isfile(dmg.filepath)
        assert _rows([loose.id, dmg.id]) == rows

    def test_an_empty_read_only_subfolder_is_no_obstacle(self, shelf):
        root, rel = shelf["root"], shelf["rel"]
        loose = _book(shelf, "Core/loose.pdf")
        os.chmod(root / "Core" / "GM", 0o555)
        db = SessionLocal()
        try:
            result = fs.delete_path(db, f"{rel}/Core", confirm_name="Core")
        finally:
            db.close()
        assert result["files"] == 1 and result["leftover"] is False
        assert not (root / "Core").exists()
        assert _rows([loose.id]) == {}


class TestSetAside:
    def test_a_name_is_hidden_and_marked(self, tmp_path):
        target = tmp_path / ("x" * 250)
        target.write_bytes(b"x")
        held = SetAside(target)
        held.hold(target)
        aside = held.held[0][1]
        assert aside.name.startswith(".") and is_aside_name(aside.name)
        assert len(aside.name) < 64
        held.restore()
        assert target.is_file() and _notes() == []

    def test_a_held_item_that_will_not_go_stays_hidden(self, tmp_path, monkeypatch, caplog):
        folder = tmp_path / "doomed"
        folder.mkdir()
        (folder / "kept.pdf").write_bytes(b"x")
        held = SetAside(folder)
        held.hold(folder)

        def refuse(*a, **k):
            raise OSError(13, "Permission denied")

        monkeypatch.setattr(shutil, "rmtree", refuse)
        with caplog.at_level(logging.ERROR):
            assert held.discard() == [folder]
        monkeypatch.undo()
        assert not folder.exists()
        assert len(_hidden(tmp_path)) == 1
        assert "stays hidden" in caplog.text
        _settle_everything()

    def test_a_note_that_cannot_be_written_refuses_the_hold(self, tmp_path, monkeypatch):
        target = tmp_path / "doomed.pdf"
        target.write_bytes(b"x")
        monkeypatch.setattr(config, "PENDING_DELETE_DIR", str(target / "not-a-folder"))
        with pytest.raises(OSError):
            SetAside(target).hold(target)
        assert target.is_file()

    def test_a_note_that_cannot_be_updated_is_logged(self, tmp_path, monkeypatch, caplog):
        target = tmp_path / "doomed.pdf"
        target.write_bytes(b"x")
        held = SetAside(target)
        held.hold(target)
        real_write = set_aside._write_json

        def refuse(note, data):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(set_aside, "_write_json", refuse)
        monkeypatch.setattr(shutil, "rmtree", refuse)
        monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: refuse(None, None))
        with caplog.at_level(logging.ERROR):
            assert held.discard() == [target]
        monkeypatch.undo()
        assert "Could not update pending-delete note" in caplog.text
        assert real_write is set_aside._write_json
        _settle_everything()

    def test_a_note_is_written_whole_or_not_at_all(self, tmp_path, monkeypatch):
        note = tmp_path / "note.json"
        note.write_text('{"kept": true}')

        def refuse(*a, **k):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(os, "replace", refuse)
        with pytest.raises(OSError):
            set_aside._write_json(note, {"new": True})
        monkeypatch.undo()
        assert json.loads(note.read_text()) == {"kept": True}
        assert os.listdir(tmp_path) == ["note.json"]

    def test_a_hold_the_filesystem_refuses_leaves_no_note(self, tmp_path, monkeypatch):
        def refuse(*a, **k):
            raise OSError(30, "Read-only file system")

        monkeypatch.setattr(os, "rename", refuse)
        with pytest.raises(OSError):
            SetAside(tmp_path / "x.pdf").hold(tmp_path / "x.pdf")
        assert _notes() == []

    def test_a_sidecar_that_will_not_move_is_logged_and_skipped(
        self, tmp_path, monkeypatch, caplog
    ):
        held = SetAside(tmp_path / "book.pdf")
        held.hold_quietly(tmp_path / "missing.opf")  # gone already: nothing to say
        opf = tmp_path / "locked.opf"
        opf.write_text("<package/>")

        def refuse(*a, **k):
            raise OSError(13, "Permission denied")

        monkeypatch.setattr(os, "rename", refuse)
        with caplog.at_level(logging.WARNING):
            held.hold_quietly(opf)
        assert held.held == []
        assert "locked.opf" in caplog.text and "missing.opf" not in caplog.text
        assert _notes() == []

    def test_a_restore_that_fails_keeps_its_note(self, tmp_path, monkeypatch, caplog):
        target = tmp_path / "doomed.pdf"
        target.write_bytes(b"x")
        held = SetAside(target)
        held.hold(target)

        def refuse(*a, **k):
            raise OSError(13, "Permission denied")

        monkeypatch.setattr(os, "rename", refuse)
        with caplog.at_level(logging.ERROR):
            held.restore()
        monkeypatch.undo()
        assert "Could not put" in caplog.text
        assert held.held == []
        assert len(_notes()) == 1
        _settle_everything()
        assert target.is_file() is False  # no row names it, so the sweep deletes it

    def test_a_note_that_will_not_go_is_logged(self, monkeypatch, caplog):
        note = Path(config.PENDING_DELETE_DIR) / "stuck.json"
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("{}")

        def refuse(self, *a, **k):
            raise OSError(13, "Permission denied")

        monkeypatch.setattr(Path, "unlink", refuse)
        with caplog.at_level(logging.WARNING):
            set_aside._drop_note(note)
        monkeypatch.undo()
        assert "Could not remove pending-delete note" in caplog.text
        note.unlink()
        set_aside._drop_note(note)  # already gone: nothing to say


class TestMoveFailuresMidBatch:
    def test_a_later_items_database_error_puts_the_earlier_ones_back(self, shelf, monkeypatch):
        from sqlalchemy.exc import OperationalError

        rel = shelf["rel"]
        one = _book(shelf, "Core/one.pdf")
        two = _book(shelf, "Core/two.pdf")
        rows = _rows([one.id, two.id])
        real_records_under = moves._records_under
        calls = []

        def records_under(db, path):
            calls.append(path)
            if len(calls) == 2:
                raise OperationalError("SELECT", {}, Exception("connection lost"))
            return real_records_under(db, path)

        monkeypatch.setattr(moves, "_records_under", records_under)
        db = SessionLocal()
        try:
            with pytest.raises(OperationalError):
                fs.move_paths(db, [f"{rel}/Core/one.pdf", f"{rel}/Core/two.pdf"], f"{rel}/Vault")
        finally:
            db.close()
        assert os.path.isfile(one.filepath) and os.path.isfile(two.filepath)
        assert os.listdir(shelf["root"] / "Vault") == []
        assert _rows([one.id, two.id]) == rows

    def test_a_savepoint_that_cannot_open_puts_the_item_back(self, shelf, monkeypatch):
        rel = shelf["rel"]
        one = _book(shelf, "Core/one.pdf")
        db = SessionLocal()
        try:

            def refuse():
                raise RuntimeError("SAVEPOINT failed")

            monkeypatch.setattr(db, "begin_nested", refuse)
            result = fs.move_paths(db, [f"{rel}/Core/one.pdf"], f"{rel}/Vault")
        finally:
            db.close()
        assert result.count == 0
        assert result.skipped[0]["code"] == "io_error"
        assert os.path.isfile(one.filepath)
        assert os.listdir(shelf["root"] / "Vault") == []

    def test_a_busy_database_moves_nothing(self, shelf, monkeypatch):
        from sqlalchemy.exc import OperationalError

        rel = shelf["rel"]
        one = _book(shelf, "Core/one.pdf")

        def busy(db, immediate=False):
            raise OperationalError("BEGIN IMMEDIATE", {}, Exception("database is locked"))

        monkeypatch.setattr(moves, "begin_write", busy)
        db = SessionLocal()
        try:
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.move_paths(db, [f"{rel}/Core/one.pdf"], f"{rel}/Vault")
        finally:
            db.close()
        assert exc.value.code == "io_error" and "busy" in exc.value.message
        assert os.path.isfile(one.filepath)

    def test_a_rename_that_cannot_go_back_is_reported(self, shelf, monkeypatch):
        rel = shelf["rel"]
        book = _book(shelf, "Core/one.pdf")
        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            monkeypatch.setattr(moves, "_undo_relocation", lambda *a, **k: False)
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.rename_path(db, f"{rel}/Core/one.pdf", "renamed.pdf")
        finally:
            db.close()
        assert exc.value.code == "io_error"
        assert "could not be renamed back" in exc.value.message
        assert _rows([book.id])[book.id][0] == f"{rel}/Core/one.pdf"


class TestCommittedDeletesOnlyFinish:
    def test_a_folder_recreated_after_a_committed_delete_gets_nothing_back(
        self, shelf, monkeypatch
    ):
        """The leftover of a GM-only folder must never come back unguarded."""
        root, rel = shelf["root"], shelf["rel"]
        _book(shelf, "Core/GM/dmg.pdf")
        _guard(shelf)
        _stubborn_rmtree(monkeypatch)
        db = SessionLocal()
        try:
            result = fs.delete_path(db, f"{rel}/Core/GM", confirm_name="GM")
        finally:
            db.close()
        monkeypatch.undo()
        assert result["leftover"] is True
        (note,) = _notes()
        assert json.loads(note.read_text())["committed"] is True

        # The admin makes the folder again, with a new book and a new rule.
        fresh = _book(shelf, "Core/GM/new.pdf")
        _guard(shelf)
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert sorted(os.listdir(root / "Core")) == ["GM"]
        assert os.listdir(root / "Core" / "GM") == ["new.pdf"]
        assert _rows([fresh.id])
        assert _notes() == []

    def test_a_committed_item_whose_folder_went_is_settled(self, shelf):
        book = _book(shelf, "Core/GM/dmg.pdf")
        held = SetAside(Path(book.filepath))
        held.hold(Path(book.filepath))
        held.mark_committed()
        shutil.rmtree(shelf["root"] / "Core" / "GM")
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert _notes() == []

    def test_an_uncommitted_item_that_cannot_be_found_is_kept(self, shelf, caplog):
        book = _book(shelf, "Core/GM/dmg.pdf")
        SetAside(Path(book.filepath)).hold(Path(book.filepath))
        # Its folder is gone, but the library is there: not offline.
        shutil.rmtree(shelf["root"] / "Core" / "GM")
        db = SessionLocal()
        try:
            with caplog.at_level(logging.WARNING):
                assert sweep_pending_deletes(db, min_age=0) == 0
        finally:
            db.close()
        assert "Cannot find" in caplog.text
        _forget(book.id)
        _settle_everything()

    def test_a_missing_library_is_offline(self, shelf, monkeypatch, caplog):
        book = _book(shelf, "Core/doomed.pdf")
        held = SetAside(Path(book.filepath))
        held.hold(Path(book.filepath))
        held.mark_committed()
        aside = held.held[0][1]
        aside.rename(shelf["root"] / "away")
        monkeypatch.setattr(set_aside, "library_root", lambda: shelf["root"] / "unmounted")
        db = SessionLocal()
        try:
            with caplog.at_level(logging.WARNING):
                assert sweep_pending_deletes(db, min_age=0) == 0
        finally:
            db.close()
        monkeypatch.undo()
        assert "right now" in caplog.text
        (shelf["root"] / "away").rename(aside)
        _settle_everything()
        assert not aside.exists()

    def test_a_folder_put_back_keeps_its_whole_name(self, tmp_path):
        folder = tmp_path / "Vol. 2"
        folder.mkdir()
        (folder / "a.pdf").write_bytes(b"x")
        _outside_book(folder / "a.pdf")
        SetAside(folder).hold(folder)
        folder.mkdir()
        db = SessionLocal()
        try:
            assert sweep_pending_deletes(db, min_age=0) == 1
        finally:
            db.close()
        assert (tmp_path / "Vol. 2 (restored)" / "a.pdf").is_file()

    def test_marking_a_note_that_cannot_be_written_is_logged(
        self, tmp_path, monkeypatch, caplog
    ):
        target = tmp_path / "doomed.pdf"
        target.write_bytes(b"x")
        held = SetAside(target)
        held.hold(target)

        def refuse(note, data):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(set_aside, "_write_json", refuse)
        with caplog.at_level(logging.ERROR):
            held.mark_committed()
        monkeypatch.undo()
        assert "as saved" in caplog.text
        held.discard()
        assert _notes() == []


class TestHeldItemsAndEmptyFolders:
    def test_an_uncommitted_held_item_is_content(self, shelf):
        rel = shelf["rel"]
        empty = shelf["root"] / "Core" / "Empty"
        empty.mkdir()
        target = empty / "pending.pdf"
        target.write_bytes(b"x")
        held = SetAside(target)
        held.hold(target)
        assert fs.folder_has_content(empty) is True
        with pytest.raises(fs.LibraryFSError) as exc:
            fs.delete_empty_folder(f"{rel}/Core/Empty")
        assert exc.value.code == "conflict"
        held.mark_committed()
        assert fs.folder_has_content(empty) is False
        held.discard()


class TestSlowMoves:
    def test_a_long_hold_on_the_write_lock_is_logged(self, shelf, monkeypatch, caplog):
        rel = shelf["rel"]
        _book(shelf, "Core/one.pdf")
        monkeypatch.setattr(moves, "_SLOW_LOCK_SECONDS", -1.0)
        db = SessionLocal()
        try:
            on_sqlite = db.get_bind().dialect.name == "sqlite"
            with caplog.at_level(logging.WARNING):
                fs.move_paths(db, [f"{rel}/Core/one.pdf"], f"{rel}/Vault")
        finally:
            db.close()
        assert ("held the database's write lock" in caplog.text) is on_sqlite


class TestRound5:
    def test_a_guarded_folder_is_not_put_back_under_another_name(self, shelf, caplog):
        root = shelf["root"]
        dmg = _book(shelf, "Core/GM/dmg.pdf")
        _guard(shelf)
        held = SetAside(root / "Core" / "GM")
        held.hold(root / "Core" / "GM")
        aside = held.held[0][1]
        # A crash before the commit, then someone makes the folder again.
        (root / "Core" / "GM").mkdir()
        db = SessionLocal()
        try:
            with caplog.at_level(logging.ERROR):
                assert sweep_pending_deletes(db, min_age=0) == 0
        finally:
            db.close()
        assert "open to everyone" in caplog.text
        assert aside.is_dir() and sorted(os.listdir(root / "Core")) == sorted(
            ["GM", aside.name]
        )
        # Once its name is free, it goes back where its rule guards it.
        (root / "Core" / "GM").rmdir()
        _settle_everything()
        assert os.path.isfile(dmg.filepath)

    def test_a_commit_that_applied_then_raised_finishes_the_delete(
        self, shelf, monkeypatch, caplog
    ):
        rel = shelf["rel"]
        book = _book(shelf, "Core/doomed.pdf")
        opf = _sidecar(shelf, "Core/doomed.opf")
        db = SessionLocal()
        try:
            real_commit = db.commit

            def applied_then_lost():
                real_commit()
                raise RuntimeError("connection lost after COMMIT")

            monkeypatch.setattr(db, "commit", applied_then_lost)
            with caplog.at_level(logging.WARNING):
                result = fs.delete_path(db, f"{rel}/Core/doomed.pdf")
        finally:
            db.close()
        assert result["records"] == 1 and result["leftover"] is False
        assert "was saved although" in caplog.text
        assert not os.path.exists(book.filepath) and not opf.exists()
        assert _hidden(shelf["root"] / "Core") == []
        assert _rows([book.id]) == {} and _notes() == []

    def test_a_commit_that_cannot_be_checked_is_left_to_the_sweep(self, shelf, monkeypatch):
        rel = shelf["rel"]
        book = _book(shelf, "Core/unsure.pdf")
        answers = iter([True, None])
        monkeypatch.setattr(set_aside, "_recorded_elsewhere", lambda primary: next(answers))
        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"{rel}/Core/unsure.pdf")
        finally:
            monkeypatch.undo()
            db.close()
        assert "could not be confirmed" in exc.value.message
        assert not os.path.exists(book.filepath)
        assert len(_hidden(shelf["root"] / "Core")) == 1
        # The commit never happened, so the sweep puts it back.
        _settle_everything()
        assert os.path.isfile(book.filepath) and _rows([book.id])

    def test_a_check_that_fails_answers_none(self, monkeypatch, tmp_path):
        def broken():
            raise RuntimeError("no database")

        monkeypatch.setattr(config, "SessionLocal", broken)
        assert set_aside._recorded_elsewhere(tmp_path / "x") is None

    def test_a_rollback_that_fails_is_logged_and_the_files_go_back(
        self, shelf, monkeypatch, caplog
    ):
        rel = shelf["rel"]
        book = _book(shelf, "Core/doomed.pdf")
        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)

            def broken_rollback():
                raise RuntimeError("ROLLBACK failed")

            monkeypatch.setattr(db, "rollback", broken_rollback)
            with caplog.at_level(logging.ERROR), pytest.raises(fs.LibraryFSError):
                fs.delete_path(db, f"{rel}/Core/doomed.pdf")
        finally:
            monkeypatch.undo()
            db.close()
        assert "Rolling back a failed delete failed too" in caplog.text
        assert os.path.isfile(book.filepath)

    def test_what_will_not_go_back_is_reported(self, shelf, monkeypatch):
        rel = shelf["rel"]
        book = _book(shelf, "Core/stuck.pdf")
        real_rename = os.rename

        def refuse_going_back(src, dst, *a, **k):
            if is_aside_name(Path(src).name):
                raise OSError(13, "Permission denied")
            return real_rename(src, dst, *a, **k)

        db = SessionLocal()
        try:
            _failing_commit(db, monkeypatch)
            monkeypatch.setattr(os, "rename", refuse_going_back)
            with pytest.raises(fs.LibraryFSError) as exc:
                fs.delete_path(db, f"{rel}/Core/stuck.pdf")
        finally:
            monkeypatch.undo()
            db.close()
        assert "could not be put back" in exc.value.message
        _settle_everything()
        assert os.path.isfile(book.filepath)

    @pytest.mark.parametrize("action", ["move", "rename"])
    def test_a_folder_with_a_delete_in_it_stays_put(self, shelf, action):
        root, rel = shelf["root"], shelf["rel"]
        (root / "Core" / "GM" / "deep").mkdir()
        (root / "Core" / "GM" / "deep" / ".grimoire-deleting-abc").write_bytes(b"x")
        db = SessionLocal()
        try:
            if action == "move":
                result = fs.move_paths(db, [f"{rel}/Core/GM"], f"{rel}/Vault")
                assert result.count == 0
                skipped = result.skipped[0]
                code, reason = skipped["code"], skipped["reason"]
            else:
                with pytest.raises(fs.LibraryFSError) as exc:
                    fs.rename_path(db, f"{rel}/Core/GM", "Game Master")
                code, reason = exc.value.code, exc.value.message
        finally:
            db.close()
        assert code == "conflict" and "still being finished" in reason
        assert (root / "Core" / "GM" / "deep" / ".grimoire-deleting-abc").is_file()

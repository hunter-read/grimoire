"""A map, token or 3D model overwritten outside Grimoire is re-read by the next scan.

Its stored size and mtime no longer match the file, so the scan runs the same
refresh an in-app replace does: a new content hash (the image routes' ETags are
built from it), size, mtime and thumbnail, a model's triangle count, and a
map's cached page renders dropped. A file nothing happened to still costs no
row load.
"""
from __future__ import annotations

import hashlib
import os
import struct
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from backend.config import SessionLocal
from backend.indexer import hashing, scan_library
from backend.models import GenericMap, Model3D, Token
from backend.services.content_cache import content_token


def _thumbnail_of(filepath, thumb_path, size=None, should_stop=None) -> bool:
    """Stand in for the renderer: a thumbnail that names the bytes it was made from."""
    os.makedirs(os.path.dirname(thumb_path), exist_ok=True)
    with open(thumb_path, "w") as fh:
        fh.write(hashing.hash_file(filepath) or "")
    return True


def _scan(lib: Path, tmp: str, db) -> dict:
    with patch("backend.indexer.generate_thumbnail", side_effect=_thumbnail_of):
        return scan_library(str(lib), tmp, db)


def _stl(triangles: int) -> bytes:
    return b"\0" * 80 + struct.pack("<I", triangles) + b"\0" * (50 * triangles)


def _replace(path: Path, data: bytes) -> None:
    path.write_bytes(data)
    stamp = time.time() + 10  # past the clock's resolution
    os.utime(path, (stamp, stamp))


def _thumbnails(tmp: str, section: str) -> list[Path]:
    return list((Path(tmp) / "thumbnails" / section).glob("*.webp"))


CASES = [
    pytest.param("maps", GenericMap, "cave.png", b"\x89PNG first", b"\x89PNG second, longer", id="map"),
    pytest.param("tokens", Token, "goblin.png", b"\x89PNG gob", b"\x89PNG hob goblin", id="token"),
    pytest.param("models", Model3D, "statue.stl", _stl(2), _stl(5), id="model"),
]


@pytest.mark.parametrize("section, model, name, before, after", CASES)
def test_a_replaced_file_is_read_again(section, model, name, before, after):
    tmp = tempfile.mkdtemp()
    lib = Path(tmp) / "library"
    folder = lib / section / "Set"
    folder.mkdir(parents=True)
    path = folder / name
    path.write_bytes(before)

    db = SessionLocal()
    try:
        _scan(lib, tmp, db)
        row: Any = db.query(model).filter_by(filepath=str(path)).one()
        row_id, old_hash = row.id, row.content_hash
        assert row.has_thumbnail is True
        [thumb] = _thumbnails(tmp, section)
        assert thumb.read_text() == old_hash

        _replace(path, after)
        with patch("backend.services.content_cache.invalidate_map_renders") as renders:
            stats = _scan(lib, tmp, db)

        db.expire_all()
        row = db.query(model).filter_by(filepath=str(path)).one()
        assert row.id == row_id
        assert row.content_hash == hashlib.sha256(after).hexdigest() != old_hash
        assert row.file_size == len(after)
        assert row.file_mtime == os.stat(path).st_mtime
        assert row.has_thumbnail is True
        [thumb] = _thumbnails(tmp, section)
        assert thumb.read_text() == row.content_hash
        assert stats[f"updated_{section}"] == 1
        if section == "maps":
            renders.assert_called_once_with(str(path))
        if section == "models":
            assert row.triangle_count == 5
    finally:
        db.close()


@pytest.mark.parametrize("section, model, name, before, after", CASES)
def test_an_unchanged_file_loads_no_row(section, model, name, before, after):
    tmp = tempfile.mkdtemp()
    lib = Path(tmp) / "library"
    folder = lib / section / "Set"
    folder.mkdir(parents=True)
    (folder / name).write_bytes(before)

    db = SessionLocal()
    try:
        _scan(lib, tmp, db)
        with patch.object(db, "get", wraps=db.get) as loads, patch(
            "backend.indexer.media.refresh_media_file"
        ) as refresh:
            stats = _scan(lib, tmp, db)
        assert not [c for c in loads.call_args_list if c.args and c.args[0] is model]
        refresh.assert_not_called()
        assert stats[f"updated_{section}"] == 0
    finally:
        db.close()


def _one_token(name: str, data: bytes):
    tmp = tempfile.mkdtemp()
    lib = Path(tmp) / "library"
    folder = lib / "tokens" / "Set"
    folder.mkdir(parents=True)
    path = folder / name
    path.write_bytes(data)
    return tmp, lib, path


def test_a_row_with_no_stored_mtime_gets_one_without_a_refresh():
    """Rows from before the column are not all re-read on one rescan, but are from then on."""
    tmp, lib, path = _one_token("old.png", b"\x89PNG old")
    db = SessionLocal()
    try:
        _scan(lib, tmp, db)
        row = db.query(Token).filter_by(filepath=str(path)).one()
        row.file_mtime = None
        db.commit()
        with patch("backend.indexer.media.refresh_media_file") as refresh:
            _scan(lib, tmp, db)
        refresh.assert_not_called()
        db.expire_all()
        assert db.query(Token).filter_by(filepath=str(path)).one().file_mtime == os.stat(
            path
        ).st_mtime

        _replace(path, b"\x89PNG old, but changed")
        _scan(lib, tmp, db)
        db.expire_all()
        assert db.query(Token).filter_by(filepath=str(path)).one().content_hash == (
            hashlib.sha256(b"\x89PNG old, but changed").hexdigest()
        )
    finally:
        db.close()


def test_a_file_only_touched_keeps_its_thumbnail():
    """A copy without its times costs one hash and nothing more."""
    tmp, lib, path = _one_token("touched.png", b"\x89PNG same bytes")
    db = SessionLocal()
    try:
        _scan(lib, tmp, db)
        [thumb] = _thumbnails(tmp, "tokens")
        written = thumb.stat().st_mtime_ns
        old_hash = db.query(Token).filter_by(filepath=str(path)).one().content_hash

        _replace(path, b"\x89PNG same bytes")
        with patch("backend.indexer.media.refresh_media_file") as refresh:
            stats = _scan(lib, tmp, db)
        refresh.assert_not_called()
        assert stats["updated_tokens"] == 0
        assert thumb.stat().st_mtime_ns == written

        db.expire_all()
        row = db.query(Token).filter_by(filepath=str(path)).one()
        assert row.content_hash == old_hash
        assert row.file_mtime == os.stat(path).st_mtime
        # Recorded, so the next rescan loads nothing.
        with patch.object(db, "get", wraps=db.get) as loads:
            _scan(lib, tmp, db)
        assert not [c for c in loads.call_args_list if c.args and c.args[0] is Token]
    finally:
        db.close()


def test_an_unreadable_changed_file_is_left_for_the_next_scan():
    tmp, lib, path = _one_token("flaky.png", b"\x89PNG first")
    db = SessionLocal()
    try:
        _scan(lib, tmp, db)
        before = db.query(Token).filter_by(filepath=str(path)).one()
        old = (before.content_hash, before.file_mtime)
        _replace(path, b"\x89PNG second read fails")
        with patch("backend.indexer.media.hash_file_signature", return_value=None):
            stats = _scan(lib, tmp, db)
        assert stats["errors"] >= 1
        db.expire_all()
        row = db.query(Token).filter_by(filepath=str(path)).one()
        assert (row.content_hash, row.file_mtime) == old

        # Readable again: the next scan finds it changed and reads it.
        _scan(lib, tmp, db)
        db.expire_all()
        row = db.query(Token).filter_by(filepath=str(path)).one()
        assert row.content_hash == hashlib.sha256(b"\x89PNG second read fails").hexdigest()
    finally:
        db.close()


def test_a_replaced_token_serves_a_new_thumbnail_etag(client, admin_headers, monkeypatch):
    tmp, lib, path = _one_token("etag.png", b"\x89PNG before")
    db = SessionLocal()
    try:
        _scan(lib, tmp, db)
        row = db.query(Token).filter_by(filepath=str(path)).one()
        url = f"/api/tokens/{row.id}/thumbnail"
        # The tag a browser holding the old thumbnail sends back.
        cached = {**admin_headers, "If-None-Match": f'"{content_token(row.content_hash, str(path))}"'}
        assert client.get(url, headers=cached).status_code == 304

        _replace(path, b"\x89PNG after, and longer")
        _scan(lib, tmp, db)
        assert client.get(url, headers=cached).status_code != 304
    finally:
        db.close()


def test_a_scan_stopped_mid_refresh_keeps_the_old_row():
    """A hash cut short is not committed, so the next scan still finds the file changed."""
    from types import SimpleNamespace

    from backend.indexer import media

    tmp = tempfile.mkdtemp()
    lib = Path(tmp) / "library"
    folder = lib / "tokens" / "Set"
    folder.mkdir(parents=True)
    path = folder / "stop.png"
    path.write_bytes(b"\x89PNG before")

    db = SessionLocal()
    try:
        _scan(lib, tmp, db)
        row = db.query(Token).filter_by(filepath=str(path)).one()
        old = (row.content_hash, row.file_mtime, row.file_size)
        _replace(path, b"\x89PNG after the stop")

        ctx = SimpleNamespace(
            session=db,
            thumb_dir=Path(tmp) / "thumbnails",
            stop_requested=lambda: True,
            stats={},
        )
        with patch("backend.indexer.generate_thumbnail", side_effect=_thumbnail_of):
            media._refresh_replaced(ctx, "tokens", row, str(path))  # type: ignore[arg-type]

        db.expire_all()
        row = db.query(Token).filter_by(filepath=str(path)).one()
        assert (row.content_hash, row.file_mtime, row.file_size) == old
        assert ctx.stats == {}
    finally:
        db.close()

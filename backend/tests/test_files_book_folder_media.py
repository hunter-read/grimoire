"""The file manager carries gallery rows read from book folders (issue #1008).

A map in ``books/<System>/Maps/`` is a book row and a map row for the same file.
Renaming or moving that folder relinks both, so the gallery keeps the map's id
(and with it its tags, favourites and campaign links) and its folder tags.
"""
import os
import shutil
import uuid

import pytest

from backend.config import LIBRARY_PATH, SessionLocal
from backend.models import GenericMap, MapFolder
from backend.services import library_fs as fs

from .conftest import make_book, make_game_system, make_map

LIB = LIBRARY_PATH


@pytest.fixture
def shelf():
    stamp = uuid.uuid4().hex[:8]
    name = f"Shelf-{stamp}"
    yield name
    shutil.rmtree(os.path.join(LIB, "books", name), ignore_errors=True)


def _shelf_map(system_name: str):
    system = make_game_system(name=system_name, slug=system_name.lower())
    rel = f"books/{system_name}/Maps/cave.png"
    path = os.path.join(LIB, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"grimoire-test-fixture")
    make_book(system.id, filename="cave.png", filepath=path, relative_path=rel, category="map")
    return make_map(
        filename="cave.png",
        filepath=path,
        relative_path=rel,
        source_system_id=system.id,
        source_category="map",
    )


def test_renaming_a_shelf_folder_relinks_its_gallery_rows(shelf):
    m = _shelf_map(shelf)
    db = SessionLocal()
    db.add(MapFolder(path=f"books/{shelf}/Maps", tags=["caves"]))
    db.commit()
    try:
        fs.rename_path(db, f"books/{shelf}/Maps", "Battle Maps")
        db.commit()
    finally:
        db.close()

    db = SessionLocal()
    try:
        row = db.get(GenericMap, m.id)
        assert row.relative_path == f"books/{shelf}/Battle Maps/cave.png"
        assert os.path.exists(row.filepath)
        assert db.query(MapFolder).filter_by(path=f"books/{shelf}/Maps").count() == 0
        assert db.query(MapFolder).filter_by(path=f"books/{shelf}/Battle Maps").one().tags == [
            "caves"
        ]
    finally:
        db.close()


def test_moving_onto_another_shelf_moves_its_access_with_it(shelf):
    m = _shelf_map(shelf)
    other = f"{shelf}-locked"
    target = make_game_system(name=other, slug=other.lower(), access_level="gm")
    os.makedirs(os.path.join(LIB, "books", other, "Maps"), exist_ok=True)
    db = SessionLocal()
    try:
        fs.move_paths(db, [f"books/{shelf}/Maps/cave.png"], f"books/{other}/Maps")
    finally:
        db.close()
        shutil.rmtree(os.path.join(LIB, "books", other), ignore_errors=True)

    db = SessionLocal()
    try:
        row = db.get(GenericMap, m.id)
        assert row.relative_path == f"books/{other}/Maps/cave.png"
        assert row.source_system_id == target.id
    finally:
        db.close()


def test_deleting_a_shelf_folder_drops_its_gallery_folder_tags(shelf):
    _shelf_map(shelf)
    db = SessionLocal()
    db.add(MapFolder(path=f"books/{shelf}/Maps", tags=["caves"]))
    db.commit()
    try:
        fs.delete_path(db, f"books/{shelf}/Maps", confirm_name="Maps")
        db.commit()
        assert db.query(MapFolder).filter_by(path=f"books/{shelf}/Maps").count() == 0
    finally:
        db.close()


def test_an_own_folder_named_like_a_shelf_keeps_its_tags_on_rename():
    stamp = uuid.uuid4().hex[:8]
    src = os.path.join(LIB, "maps", "Armory", f"Keep-{stamp}")
    os.makedirs(src, exist_ok=True)
    db = SessionLocal()
    db.add(MapFolder(path=f"maps/Armory/Keep-{stamp}", tags=["castle"]))
    db.commit()
    try:
        fs.rename_path(db, f"maps/Armory/Keep-{stamp}", f"Hall-{stamp}")
        db.commit()
        assert db.query(MapFolder).filter_by(path=f"maps/Armory/Hall-{stamp}").one().tags == [
            "castle"
        ]
    finally:
        db.close()
        shutil.rmtree(os.path.join(LIB, "maps", "Armory"), ignore_errors=True)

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


def test_a_category_change_moves_its_gallery_rows_with_the_book(shelf):
    from backend.models import Book

    m = _shelf_map(shelf)
    os.makedirs(os.path.join(LIB, "books", shelf, "Adventures"), exist_ok=True)
    db = SessionLocal()
    try:
        book = db.query(Book).filter_by(filepath=m.filepath).one()
        moved_to = fs.relocate_book_for_category(db, book, "adventure")
        db.commit()
    finally:
        db.close()

    assert moved_to == f"books/{shelf}/Adventures/cave.png"
    db = SessionLocal()
    try:
        row = db.get(GenericMap, m.id)
        assert row.relative_path == moved_to
        assert row.filepath == db.query(Book).filter_by(relative_path=moved_to).one().filepath
    finally:
        db.close()


def test_a_restricted_book_keeps_its_map_hidden_after_a_category_change(
    shelf, client, admin_headers, player_headers
):
    from backend.models import Book

    m = _shelf_map(shelf)
    os.makedirs(os.path.join(LIB, "books", shelf, "Adventures"), exist_ok=True)
    db = SessionLocal()
    book = db.query(Book).filter_by(filepath=m.filepath).one()
    book.access_level = "gm"
    book_id = book.id
    db.commit()
    db.close()

    resp = client.patch(
        f"/api/books/{book_id}", json={"category": "adventure"}, headers=admin_headers
    )
    assert resp.json()["moved_to"] == f"books/{shelf}/Adventures/cave.png"
    assert client.get(f"/api/maps/{m.id}", headers=player_headers).status_code == 404
    listed = client.get("/api/maps", params={"q": "cave"}, headers=player_headers).json()
    assert m.id not in [x["id"] for x in listed["maps"]]


def test_deleting_the_book_record_and_file_takes_its_gallery_row(shelf):
    from backend.models import Book
    from backend.services.library_fs.deletes import delete_record

    m = _shelf_map(shelf)
    db = SessionLocal()
    try:
        book = db.query(Book).filter_by(filepath=m.filepath).one()
        delete_record(db, Book, book, delete_file=True)
        assert db.get(GenericMap, m.id) is None
        assert not os.path.exists(m.filepath)
    finally:
        db.close()


def test_forgetting_only_the_book_record_keeps_its_gallery_row(shelf):
    from backend.models import Book
    from backend.services.library_fs.deletes import delete_record

    m = _shelf_map(shelf)
    db = SessionLocal()
    try:
        book = db.query(Book).filter_by(filepath=m.filepath).one()
        delete_record(db, Book, book, delete_file=False)
        assert db.get(GenericMap, m.id) is not None
    finally:
        db.close()


def test_a_merge_deleting_the_book_takes_its_gallery_row(shelf):
    from backend.models import Book
    from backend.services.library_fs.deletes import delete_records, finish_deletes

    m = _shelf_map(shelf)
    db = SessionLocal()
    try:
        book = db.query(Book).filter_by(filepath=m.filepath).one()
        staged = delete_records(db, Book, [book], delete_files=True)
        db.commit()
        finish_deletes(staged)
        assert db.get(GenericMap, m.id) is None
        assert not os.path.exists(m.filepath)
    finally:
        db.close()


def test_a_category_change_moves_a_token_twin_too(shelf):
    from backend.models import Book, Token

    from .conftest import make_token

    system = make_game_system(name=shelf, slug=shelf.lower())
    rel = f"books/{shelf}/Tokens/orc.png"
    path = os.path.join(LIB, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"grimoire-test-fixture")
    make_book(system.id, filename="orc.png", filepath=path, relative_path=rel, category="tokens")
    token = make_token(
        filename="orc.png",
        filepath=path,
        relative_path=rel,
        source_system_id=system.id,
        source_category="tokens",
    )
    os.makedirs(os.path.join(LIB, "books", shelf, "Adventures"), exist_ok=True)
    db = SessionLocal()
    try:
        book = db.query(Book).filter_by(filepath=path).one()
        moved_to = fs.relocate_book_for_category(db, book, "adventure")
        db.commit()
        assert moved_to == f"books/{shelf}/Adventures/orc.png"
        assert db.get(Token, token.id).relative_path == moved_to
    finally:
        db.close()


def test_a_leftover_row_at_the_destination_does_not_stop_the_move(shelf):
    from backend.models import Book

    m = _shelf_map(shelf)
    dest_rel = f"books/{shelf}/Adventures/cave.png"
    os.makedirs(os.path.join(LIB, "books", shelf, "Adventures"), exist_ok=True)
    # A map row whose file left the destination long ago.
    leftover = make_map(
        filename="cave.png",
        filepath=os.path.join(LIB, dest_rel),
        relative_path=dest_rel,
        source_system_id=m.source_system_id,
        source_category="adventure",
        is_missing=True,
    )
    db = SessionLocal()
    try:
        book = db.query(Book).filter_by(filepath=m.filepath).one()
        moved_to = fs.relocate_book_for_category(db, book, "adventure")
        db.commit()
    finally:
        db.close()

    assert moved_to == dest_rel
    assert os.path.exists(os.path.join(LIB, dest_rel))
    db = SessionLocal()
    try:
        twin = db.get(GenericMap, m.id)
        assert twin.relative_path == f"books/{shelf}/Maps/cave.png" and twin.is_missing
        assert db.get(GenericMap, leftover.id).relative_path == dest_rel
    finally:
        db.close()

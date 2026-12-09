"""Maps, tokens and audio kept in book folders, read into their galleries (issue #1008)."""
import os
import tempfile
import wave
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from backend.config import SessionLocal
from backend.indexer import scan_library
from backend.indexer.categories import book_folder_media_kind
from backend.models import (
    AppSetting,
    Audio,
    Book,
    Favorite,
    GameSystem,
    GenericMap,
    Token,
)

SETTING = "book_folder_media_in_galleries"


def _set(value):
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=SETTING).first()
        if value is None:
            if row:
                db.delete(row)
        elif row:
            row.value = value
        else:
            db.add(AppSetting(key=SETTING, value=value))
        db.commit()
    finally:
        db.close()


@pytest.fixture
def enabled():
    _set("true")
    yield
    _set(None)


@pytest.fixture
def lib():
    tmp = tempfile.mkdtemp()
    root = Path(tmp) / "library"
    root.mkdir()
    return tmp, root


def _png(path: Path, size: int = 8) -> Path:
    """A small image. ``size`` sets its bytes apart from the other tests' (the
    database is shared, so equal bytes make move detection ambiguous)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (size, size), "red").save(path)
    return path


def _wav(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 800)
    return path


def _scan(lib, scope=None):
    tmp, root = lib
    db = SessionLocal()
    try:
        return scan_library(str(root), tmp, db, scope_path=scope)
    finally:
        db.close()


def _rows(model, path: Path):
    db = SessionLocal()
    try:
        return db.query(model).filter(model.filepath == str(path)).all()
    finally:
        db.close()


def _system_id(slug):
    db = SessionLocal()
    try:
        return db.query(GameSystem).filter_by(slug=slug).one().id
    finally:
        db.close()


class TestFolderKind:
    @pytest.mark.parametrize(
        "name, kind",
        [
            ("Maps", "maps"),
            ("Battle Maps", "maps"),
            ("Adventure Maps", "maps"),
            ("battlemaps", "maps"),
            ("Tokens", "tokens"),
            ("Monster Tokens", "tokens"),
            ("Soundtrack", "audio"),
            ("Ambience", "audio"),
            ("Music", "audio"),
            ("Core Rules", None),
            ("Mapping Guides", None),
            ("Handouts", None),
        ],
    )
    def test_name(self, name, kind):
        assert book_folder_media_kind(name) == kind


class TestOff:
    def test_files_stay_books_only(self, lib):
        tmp, root = lib
        art = _png(root / "books" / "Off System" / "Maps" / "cave.png")
        _scan(lib)
        assert _rows(Book, art)
        assert _rows(GenericMap, art) == []


class TestOn:
    def test_maps_folder_feeds_the_gallery_and_stays_on_the_shelf(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Maps" / "Maps" / "cave.png")
        stats = _scan(lib)
        [book] = _rows(Book, art)
        [gallery] = _rows(GenericMap, art)
        assert gallery.relative_path == os.path.join("books", "Shelf Maps", "Maps", "cave.png")
        assert gallery.source_system_id == book.game_system_id == _system_id("shelf-maps")
        assert gallery.source_category == book.category == "map"
        assert stats["new_maps"] == 1

    def test_maps_inside_an_adventure_keep_the_adventure_category(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Adv" / "Adventures" / "Crypt" / "Maps" / "crypt.png")
        _scan(lib)
        [gallery] = _rows(GenericMap, art)
        assert gallery.source_category == "adventure"

    def test_subfolders_inherit_and_the_innermost_folder_wins(self, lib, enabled):
        tmp, root = lib
        deep = _png(root / "books" / "Shelf Deep" / "Maps" / "Dungeons" / "Level 1" / "a.png")
        track = _wav(root / "books" / "Shelf Deep" / "Maps" / "Ambience" / "drip.wav")
        stray = _png(root / "books" / "Shelf Deep" / "Maps" / "Ambience" / "cover.png")
        _scan(lib)
        assert _rows(GenericMap, deep)
        assert _rows(Audio, track)
        assert _rows(GenericMap, stray) == []

    def test_tokens_and_audio_folders(self, lib, enabled):
        tmp, root = lib
        token = _png(root / "books" / "Shelf Tok" / "Monster Tokens" / "orc.png")
        track = _wav(root / "books" / "Shelf Tok" / "Soundtrack" / "theme.wav")
        _scan(lib)
        [t] = _rows(Token, token)
        [a] = _rows(Audio, track)
        assert t.source_system_id == a.source_system_id == _system_id("shelf-tok")

    def test_a_marker_declares_a_folder_its_name_does_not(self, lib, enabled):
        tmp, root = lib
        folder = root / "books" / "Shelf Mark" / "Extras"
        art = _png(folder / "goblin.png")
        (folder / ".tokens-container").write_text("")
        _scan(lib)
        assert _rows(Token, art)
        assert _rows(GenericMap, art) == []

    def test_the_system_folder_itself_never_feeds_a_gallery(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "books" / "Map Makers Guild" / "Core" / "cover art.png")
        _scan(lib)
        assert _rows(GenericMap, art) == []

    def test_armory_folders_feed_the_galleries_too(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "armory" / "Skirmish Game" / "Battlemaps" / "field.png")
        _scan(lib)
        [gallery] = _rows(GenericMap, art)
        assert gallery.source_system_id == _system_id("skirmish-game")

    def test_env_pins_the_setting(self, lib):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Env" / "Maps" / "a.png")
        with patch("backend.config.BOOK_FOLDER_MEDIA_IN_GALLERIES_ENV", True):
            _scan(lib)
        assert _rows(GenericMap, art)


class TestDropped:
    def test_turning_the_setting_off_removes_gallery_rows_only(self, lib, enabled, player_id):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Drop" / "Maps" / "a.png")
        _scan(lib)
        [gallery] = _rows(GenericMap, art)
        db = SessionLocal()
        db.add(Favorite(user_id=player_id, item_type="map", item_id=gallery.id))
        db.commit()
        db.close()

        _set("false")
        stats = _scan(lib)
        assert _rows(GenericMap, art) == []
        assert _rows(Book, art)
        assert stats["removed_book_media"] == 1
        db = SessionLocal()
        try:
            assert db.query(Favorite).filter_by(item_id=gallery.id).count() == 0
        finally:
            db.close()

    def test_a_folder_renamed_away_from_maps_is_not_read_again(self, lib, enabled):
        # The old row's file is gone from its path, so the sweep flags it missing
        # like any other moved-away file (and the cleanup removes it); the new
        # folder is not a map folder, so nothing takes its place.
        tmp, root = lib
        art = _png(root / "books" / "Shelf Rename" / "Maps" / "a.png")
        _scan(lib)
        assert _rows(GenericMap, art)
        moved = root / "books" / "Shelf Rename" / "Handouts"
        (root / "books" / "Shelf Rename" / "Maps").rename(moved)
        _scan(lib)
        [old] = _rows(GenericMap, art)
        assert old.is_missing
        assert _rows(GenericMap, moved / "a.png") == []

    def test_a_marker_removed_drops_rows_whose_files_stay(self, lib, enabled):
        tmp, root = lib
        folder = root / "books" / "Shelf Unmark" / "Extras"
        art = _png(folder / "goblin.png")
        (folder / ".tokens-container").write_text("")
        _scan(lib)
        assert _rows(Token, art)
        (folder / ".tokens-container").unlink()
        _scan(lib)
        assert _rows(Token, art) == []
        assert _rows(Book, art)

    def test_a_file_moved_between_map_folders_keeps_its_row(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Move" / "Maps" / "a.png")
        _scan(lib)
        [before] = _rows(GenericMap, art)
        dest = root / "books" / "Shelf Move" / "Maps" / "Caves" / "a.png"
        dest.parent.mkdir()
        art.rename(dest)
        _scan(lib)
        [after] = _rows(GenericMap, dest)
        assert after.id == before.id

    def test_a_scoped_books_rescan_reconciles_its_gallery_rows(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Scope" / "Maps" / "a.png")
        _scan(lib)
        _set("false")
        _scan(lib, scope="books/Shelf Scope")
        assert _rows(GenericMap, art) == []

    def test_the_maps_collection_is_never_touched(self, lib, enabled):
        tmp, root = lib
        own = _png(root / "maps" / "Own" / "a.png")
        _scan(lib)
        _set("false")
        _scan(lib)
        [row] = _rows(GenericMap, own)
        assert row.source_system_id is None


class TestSourceFollowsTheFile:
    def test_moved_into_the_maps_folder_it_sheds_its_shelf(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Leave" / "Maps" / "a.png", size=11)
        _scan(lib)
        [before] = _rows(GenericMap, art)
        assert before.source_system_id is not None
        dest = root / "maps" / "Own" / "a.png"
        dest.parent.mkdir(parents=True)
        art.rename(dest)
        _scan(lib)
        [after] = _rows(GenericMap, dest)
        assert after.id == before.id
        assert (after.source_system_id, after.source_category) == (None, None)

    def test_moved_onto_a_shelf_it_takes_that_shelf(self, lib, enabled):
        tmp, root = lib
        own = _png(root / "maps" / "Own" / "b.png", size=13)
        _scan(lib)
        [before] = _rows(GenericMap, own)
        dest = root / "books" / "Shelf Arrive" / "Maps" / "b.png"
        dest.parent.mkdir(parents=True)
        own.rename(dest)
        _scan(lib)
        [after] = _rows(GenericMap, dest)
        assert after.id == before.id
        assert after.source_system_id == _system_id("shelf-arrive")
        assert after.source_category == "map"


    def test_a_restricted_book_moved_away_keeps_its_map_hidden(self, lib, enabled):
        from backend.models import User
        from backend.services.media import book_folders

        tmp, root = lib
        art = _png(root / "books" / "Shelf Locked" / "Maps" / "a.png", size=17)
        _scan(lib)
        db = SessionLocal()
        try:
            [book] = db.query(Book).filter(Book.filepath == str(art)).all()
            book.access_level = "gm"
            db.commit()
        finally:
            db.close()
        [gallery] = _rows(GenericMap, art)
        dest = root / "books" / "Shelf Locked" / "Adventures" / "a.png"
        dest.parent.mkdir()
        art.rename(dest)
        _scan(lib)
        [after] = _rows(GenericMap, art)
        assert after.id == gallery.id and after.is_missing
        assert _rows(Book, art) == []
        player = User(id="p", username="p", role="player")
        db = SessionLocal()
        try:
            assert not book_folders.can_read_id(db, player, "map", gallery.id)
            q = book_folders.narrow(db, player, db.query(GenericMap.id), GenericMap)
            assert q.filter(GenericMap.id == gallery.id).all() == []
        finally:
            db.close()


    def test_a_scan_stopped_before_the_missing_flags_still_hides_it(self, lib, enabled):
        """The book's move commits before the gallery's missing flags are written;
        a scan that fails between the two must not leave the map open."""
        from sqlalchemy.exc import SQLAlchemyError

        from backend.indexer import reconcile
        from backend.models import User
        from backend.services.media import book_folders

        tmp, root = lib
        art = _png(root / "books" / "Shelf Halt" / "Maps" / "a.png", size=19)
        _scan(lib)
        db = SessionLocal()
        try:
            db.query(Book).filter(Book.filepath == str(art)).one().access_level = "gm"
            db.commit()
        finally:
            db.close()
        [gallery] = _rows(GenericMap, art)
        dest = root / "books" / "Shelf Halt" / "Adventures" / "a.png"
        dest.parent.mkdir()
        art.rename(dest)

        def fail(*_args, **_kwargs):
            raise SQLAlchemyError("stopped")

        with patch.object(reconcile, "_set_missing", fail):
            _scan(lib)
        assert _rows(Book, art) == []
        [after] = _rows(GenericMap, art)
        assert after.is_missing
        player = User(id="p", username="p", role="player")
        db = SessionLocal()
        try:
            assert not book_folders.can_read_id(db, player, "map", gallery.id)
        finally:
            db.close()

    def test_a_flagged_twin_moved_with_its_book_is_found_again(self, lib, enabled):
        tmp, root = lib
        art = _png(root / "books" / "Shelf Both" / "Maps" / "a.png", size=23)
        _scan(lib)
        [before] = _rows(GenericMap, art)
        dest = root / "books" / "Shelf Both" / "Maps" / "Caves" / "a.png"
        dest.parent.mkdir()
        art.rename(dest)
        _scan(lib)
        [after] = _rows(GenericMap, dest)
        assert after.id == before.id and not after.is_missing


class TestAFailedWalk:
    def test_keeps_the_gallery_rows_of_the_system_it_failed_on(self, lib, enabled):
        from backend.indexer import books as books_mod

        tmp, root = lib
        art = _png(root / "books" / "Shelf Broken" / "Maps" / "a.png")
        _scan(lib)
        [before] = _rows(GenericMap, art)
        real = books_mod._scan_system_folder

        def flaky(ctx, system_dir, *args, **kwargs):
            if system_dir.name == "Shelf Broken":
                raise RuntimeError("disk hiccup")
            return real(ctx, system_dir, *args, **kwargs)

        with patch.object(books_mod, "_scan_system_folder", flaky):
            _scan(lib)
        [after] = _rows(GenericMap, art)
        assert after.id == before.id


class TestContainerLooseFiles:
    def test_a_nested_container_named_like_music_is_not_an_audio_folder(self, lib, enabled):
        tmp, root = lib
        family = root / "books" / "Shelf Family"
        (family / ".family-container").parent.mkdir(parents=True)
        (family / ".family-container").write_text("")
        nested = family / "Music Games"
        nested.mkdir()
        (nested / ".parent-container").write_text("")
        loose = _png(nested / "cover-art.png")
        _scan(lib)
        assert _rows(Audio, loose) == []
        assert _rows(GenericMap, loose) == []

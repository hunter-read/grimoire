"""Folders whose names give the same plain slug get a system each.

``slugify`` drops punctuation, so ``books/Gun&Slinger`` and ``books/Gunslinger``
are both ``gunslinger``. Systems were found by slug alone, so the two games
shared one row. A punctuated name now adds a hash of itself to its slug
(``system_slugs.system_slug``), and rows from before move onto it once.
"""
import json
import shutil
import tempfile
import unicodedata
from pathlib import Path
from unittest.mock import patch

from backend.config import SessionLocal
from backend.indexer import scan_library
from backend.indexer.system_slugs import system_slug
from backend.models import Book, GameSystem
from backend.services.library_fs import folders, paths, placement
from backend.services.tag_service import display_tags_for_resource


def _mk_lib() -> tuple[str, Path]:
    tmp = tempfile.mkdtemp()
    lib = Path(tmp) / "library"
    lib.mkdir()
    return tmp, lib


def _pdf(lib: Path, *parts: str) -> Path:
    p = lib.joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    # Unique bytes: identical files would read as one book moved between tests.
    p.write_bytes(b"%PDF-1.4\n%" + str(p).encode())
    return p


def _container(lib: Path, *parts: str) -> Path:
    d = lib.joinpath("books", *parts)
    d.mkdir(parents=True, exist_ok=True)
    (d / ".parent-system-container").write_text("")
    return d


def _scan(lib: Path, tmp: str, **kw) -> dict:
    db = SessionLocal()
    try:
        return scan_library(str(lib), tmp, db, **kw)
    finally:
        db.close()


def _homes(lib: Path) -> dict[str, tuple[str, str]]:
    """Each book file under ``lib``, by name: its system's (id, name)."""
    db = SessionLocal()
    try:
        return {
            Path(b.filepath).name: (b.game_system.id, b.game_system.name)
            for b in db.query(Book).all()
            if b.filepath.startswith(str(lib))
        }
    finally:
        db.close()


def _names(lib: Path) -> dict[str, str]:
    return {f: name for f, (_, name) in _homes(lib).items()}


def _row(name: str) -> GameSystem:
    db = SessionLocal()
    try:
        row = db.query(GameSystem).filter_by(name=name).first()
        assert row is not None, name
        return row
    finally:
        db.close()


def _update(row_id: str, **values) -> None:
    db = SessionLocal()
    try:
        row = db.query(GameSystem).filter_by(id=row_id).one()
        for key, value in values.items():
            setattr(row, key, value)
        db.commit()
    finally:
        db.close()


def _legacy_share(lib: Path, name: str, owner: str = "Mix&Match") -> str:
    """Both folders' books on one row with the legacy slug, as the old scanner left them.

    The row is named ``name`` - the last folder the old scanner saw, or whatever
    the user renamed it to.
    """
    db = SessionLocal()
    try:
        shared = db.query(GameSystem).filter_by(name=owner).one()
        others = db.query(GameSystem).filter(
            GameSystem.name.in_(["Mix&Match", "Mixmatch"]), GameSystem.id != shared.id
        )
        for book in db.query(Book).all():
            if book.filepath.startswith(str(lib)):
                book.game_system_id = shared.id
        db.flush()
        for row in others:
            db.delete(row)
        db.flush()
        shared.slug = "mixmatch"
        shared.name = name
        db.commit()
        return shared.id
    finally:
        db.close()


def _two_folders(lib: Path, tmp: str) -> None:
    _pdf(lib, "books", "Mix&Match", "Core", "amp-1.pdf")
    _pdf(lib, "books", "Mix&Match", "Core", "amp-2.pdf")
    _pdf(lib, "books", "Mixmatch", "Core", "plain.pdf")
    _scan(lib, tmp)


class TestSystemSlug:
    def test_a_plain_name_keeps_its_plain_slug(self):
        assert system_slug("Dungeon World") == "dungeon-world"
        assert system_slug("Blades_in-the Dark") == "blades-in-the-dark"

    def test_punctuation_adds_a_hash_of_the_name(self):
        amp, apostrophe = system_slug("Gun&Slinger"), system_slug("Gun'Slinger")
        assert amp.startswith("gunslinger-") and apostrophe.startswith("gunslinger-")
        assert len({amp, apostrophe, system_slug("Gunslinger")}) == 3

    def test_both_unicode_forms_give_one_slug(self):
        name = "Mörk Borg"
        nfd = unicodedata.normalize("NFD", name)
        assert system_slug(nfd) == system_slug(name) == "mörk-borg"


class TestTopLevelFolders:
    def test_each_folder_gets_its_own_system(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Amp&Gunner", "Core", "amp.pdf")
            _pdf(lib, "books", "Ampgunner", "Core", "plain.pdf")
            _scan(lib, tmp)

            assert _names(lib) == {"amp.pdf": "Amp&Gunner", "plain.pdf": "Ampgunner"}
            assert _row("Ampgunner").slug == "ampgunner"
            assert _row("Amp&Gunner").slug == system_slug("Amp&Gunner")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_rescans_full_and_scoped_keep_the_same_rows(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Stay&Put", "Core", "amp.pdf")
            _pdf(lib, "books", "Stayput", "Core", "plain.pdf")
            _scan(lib, tmp)
            before = _homes(lib)

            _scan(lib, tmp, scope_path="books/Stayput")
            _scan(lib, tmp, scope_path="books/Stay&Put")
            _scan(lib, tmp)

            assert _homes(lib) == before
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_new_folder_leaves_the_old_system_alone(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Oldslinger", "Core", "old.pdf")
            _scan(lib, tmp)
            old = _row("Oldslinger")
            _update(old.id, description="The western one.")

            _pdf(lib, "books", "Old&Slinger", "Core", "new.pdf")
            _scan(lib, tmp)

            assert _names(lib) == {"old.pdf": "Oldslinger", "new.pdf": "Old&Slinger"}
            kept = _row("Oldslinger")
            assert (kept.id, kept.description) == (old.id, "The western one.")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_removing_one_folder_leaves_the_others_row_alone(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Del&Me", "Core", "amp.pdf")
            _pdf(lib, "books", "Delme", "Core", "plain.pdf")
            _scan(lib, tmp)
            plain, amp = _row("Delme").id, _row("Del&Me").id
            # Described, so neither row is pruned while its folder is away.
            _update(plain, description="Plain.")
            _update(amp, description="Amp.")

            shutil.move(lib / "books" / "Del&Me", Path(tmp) / "away")
            _scan(lib, tmp)
            assert _homes(lib)["plain.pdf"] == (plain, "Delme")

            shutil.move(Path(tmp) / "away", lib / "books" / "Del&Me")
            shutil.move(lib / "books" / "Delme", Path(tmp) / "away")
            _scan(lib, tmp)
            assert _homes(lib)["amp.pdf"] == (amp, "Del&Me")
            assert _row("Delme").id == plain
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_new_folder_does_not_take_a_gone_folders_row(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Gonegame", "Core", "plain.pdf")
            _scan(lib, tmp)
            plain = _row("Gonegame").id
            _update(plain, description="Kept for its metadata.")
            # An older scan gave the row the slug both names share.
            shutil.rmtree(lib / "books" / "Gonegame")
            _pdf(lib, "books", "Gone&Game", "Core", "amp.pdf")
            _scan(lib, tmp)

            assert _homes(lib)["amp.pdf"][0] != plain
            assert _row("Gonegame").description == "Kept for its metadata."
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_folders_that_give_one_name_still_share_a_system(self):
        """``Zork Game`` and ``Zork Game (nsfw)`` are the same system, as before."""
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Zork Game", "Core", "a.pdf")
            _pdf(lib, "books", "Zork Game (nsfw)", "Core", "b.pdf")
            _scan(lib, tmp)
            _scan(lib, tmp, scope_path="books/Zork Game (nsfw)")

            homes = _homes(lib)
            assert homes["a.pdf"] == homes["b.pdf"]
            assert homes["a.pdf"][1] == "Zork Game"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_an_ignored_folder_does_not_count(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Hide&Seek", "Core", "hidden.pdf")
            _pdf(lib, "books", "Hideseek", "Core", "plain.pdf")
            (lib / ".grimoireignore").write_text("books/Hide&Seek/\n")
            _scan(lib, tmp)

            assert _names(lib) == {"plain.pdf": "Hideseek"}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_the_armory_is_kept_apart_the_same_way(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "armory", "War&Band", "Core", "amp.pdf")
            _pdf(lib, "armory", "Warband", "Core", "plain.pdf")
            _scan(lib, tmp)
            _scan(lib, tmp, scope_path="armory/Warband")

            assert _names(lib) == {"amp.pdf": "War&Band", "plain.pdf": "Warband"}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestRowsFromBefore:
    """A library scanned by an older release: rows carry the plain, legacy slug."""

    def test_a_punctuated_system_keeps_its_row(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Dice & Dragons", "Core", "core.pdf")
            _scan(lib, tmp)
            row = _row("Dice & Dragons")
            _update(row.id, slug="dice-dragons", name="My D&D", name_is_custom=True)

            _scan(lib, tmp, scope_path="books/Dice & Dragons")

            moved = _row("My D&D")
            assert moved.id == row.id
            assert moved.slug == system_slug("Dice & Dragons")
            assert _names(lib) == {"core.pdf": "My D&D"}
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_shared_row_goes_to_the_folder_it_is_named_after(self):
        tmp, lib = _mk_lib()
        try:
            _two_folders(lib, tmp)
            shared = _legacy_share(lib, "Mix&Match")

            _scan(lib, tmp)

            homes = _homes(lib)
            assert homes["amp-1.pdf"] == homes["amp-2.pdf"] == (shared, "Mix&Match")
            assert homes["plain.pdf"][1] == "Mixmatch" and homes["plain.pdf"][0] != shared
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_scoped_rescan_of_either_folder_agrees(self):
        tmp, lib = _mk_lib()
        try:
            _two_folders(lib, tmp)
            shared = _legacy_share(lib, "Mix&Match")

            _scan(lib, tmp, scope_path="books/Mixmatch")
            _scan(lib, tmp, scope_path="books/Mix&Match")
            _scan(lib, tmp)

            homes = _homes(lib)
            assert homes["amp-1.pdf"] == (shared, "Mix&Match")
            assert homes["plain.pdf"][1] == "Mixmatch" and homes["plain.pdf"][0] != shared
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_row_named_after_the_plain_folder_stays_with_it(self):
        tmp, lib = _mk_lib()
        try:
            _two_folders(lib, tmp)
            shared = _legacy_share(lib, "Mixmatch")

            _scan(lib, tmp, scope_path="books/Mix&Match")
            _scan(lib, tmp)

            homes = _homes(lib)
            assert homes["plain.pdf"] == (shared, "Mixmatch")
            assert homes["amp-1.pdf"][1] == "Mix&Match" and homes["amp-1.pdf"][0] != shared
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_renamed_shared_row_stays_with_the_plain_folder(self):
        tmp, lib = _mk_lib()
        try:
            _two_folders(lib, tmp)
            shared = _legacy_share(lib, "Something Else")
            _update(shared, name_is_custom=True)

            _scan(lib, tmp)

            homes = _homes(lib)
            assert homes["plain.pdf"] == (shared, "Something Else")
            assert homes["amp-1.pdf"][1] == "Mix&Match"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestContainerChildren:
    def test_editions_stay_apart_through_scoped_rescans(self):
        tmp, lib = _mk_lib()
        try:
            _container(lib, "Pq Line")
            _pdf(lib, "books", "Pq Line", "A&B", "Core", "amp.pdf")
            _pdf(lib, "books", "Pq Line", "AB", "Core", "plain.pdf")
            _scan(lib, tmp)
            before = _homes(lib)

            _scan(lib, tmp, scope_path="books/Pq Line/AB")
            _scan(lib, tmp, scope_path="books/Pq Line/A&B")
            _scan(lib, tmp)

            assert before["amp.pdf"] != before["plain.pdf"]
            assert _homes(lib) == before
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_new_edition_leaves_the_old_one_alone(self):
        tmp, lib = _mk_lib()
        try:
            _container(lib, "Rs Line")
            _pdf(lib, "books", "Rs Line", "AB", "Core", "plain.pdf")
            _scan(lib, tmp)
            old = _homes(lib)["plain.pdf"]

            _pdf(lib, "books", "Rs Line", "A&B", "Core", "amp.pdf")
            _scan(lib, tmp)

            homes = _homes(lib)
            assert homes["plain.pdf"] == old
            assert homes["amp.pdf"][0] != old[0]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_children_of_containers_that_slug_alike_stay_apart(self):
        tmp, lib = _mk_lib()
        try:
            _container(lib, "Kk&Zz")
            _container(lib, "Kkzz")
            _pdf(lib, "books", "Kk&Zz", "1e", "Core", "amp.pdf")
            _pdf(lib, "books", "Kkzz", "1e", "Core", "plain.pdf")
            _scan(lib, tmp)
            before = _homes(lib)

            _scan(lib, tmp, scope_path="books/Kkzz/1e")
            _scan(lib, tmp, scope_path="books/Kk&Zz/1e")

            assert before["amp.pdf"] != before["plain.pdf"]
            assert _homes(lib) == before
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_loose_one_page_files_get_a_system_each(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "!One Page RPGs", "Gun&Slinger.pdf")
            _pdf(lib, "books", "!One Page RPGs", "Gunslinger.pdf")
            _scan(lib, tmp)
            before = _homes(lib)
            _scan(lib, tmp, scope_path="books/!One Page RPGs")

            assert before["Gun&Slinger.pdf"] != before["Gunslinger.pdf"]
            assert _homes(lib) == before
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestReadersOutsideTheScan:
    """tags.json, moves and folder metadata find the row the scan gave the folder."""

    def test_tags_json_tags_its_own_folders_system(self):
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Tag&Me", "Core", "amp.pdf")
            _pdf(lib, "books", "Tagme", "Core", "plain.pdf")
            (lib / "books" / "Tagme" / "tags.json").write_text(json.dumps({".": ["plainonly"]}))
            _scan(lib, tmp)

            db = SessionLocal()
            try:
                plain = display_tags_for_resource(db, "system", _row("Tagme").id)
                amp = display_tags_for_resource(db, "system", _row("Tag&Me").id)
            finally:
                db.close()
            assert "plainonly" in plain and "plainonly" not in amp
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_placement_and_folder_metadata_find_the_right_system(self):
        tmp, lib = _mk_lib()
        try:
            _container(lib, "Uv Line")
            _pdf(lib, "books", "Uv Line", "A&B", "Core", "amp.pdf")
            _pdf(lib, "books", "Uv Line", "AB", "Core", "plain.pdf")
            _pdf(lib, "books", "Top&Level", "Core", "top-amp.pdf")
            _pdf(lib, "books", "Toplevel", "Core", "top-plain.pdf")
            _scan(lib, tmp)
            homes = _homes(lib)
            plain_child = homes["plain.pdf"][0]
            amp_child = homes["amp.pdf"][0]
            # A renamed system is still found by its folder's slug.
            _update(_row("Top&Level").id, name="Renamed Top", name_is_custom=True)

            db = SessionLocal()
            with patch.object(paths, "LIBRARY_PATH", str(lib)):
                try:
                    child_ab = placement.read_book_placement(
                        db, lib / "books" / "Uv Line" / "AB" / "Core" / "new.pdf"
                    ).system
                    child_amp = placement.read_book_placement(
                        db, lib / "books" / "Uv Line" / "A&B" / "Core" / "new.pdf"
                    ).system
                    top = folders.system_for_folder(db, lib / "books" / "Top&Level")
                    top_plain = folders.system_for_folder(db, lib / "books" / "Toplevel")
                    folder_ab = folders.system_for_folder(db, lib / "books" / "Uv Line" / "AB")
                finally:
                    db.close()
            assert (child_ab.id, child_amp.id) == (plain_child, amp_child)
            assert folder_ab.id == plain_child
            assert top.name == "Renamed Top"
            assert top_plain.name == "Toplevel"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def _set_slugs(**by_name: str) -> dict[str, str]:
    """Give the rows named as keys the legacy slugs given; return their ids by name."""
    db = SessionLocal()
    try:
        ids = {}
        for name, slug in by_name.items():
            row = db.query(GameSystem).filter_by(name=name).one()
            row.slug = slug
            row.description = f"About {name}."
            ids[name] = row.id
        db.commit()
        return ids
    finally:
        db.close()


class TestUpgradingALibrary:
    """Every punctuated system and its children move onto new slugs, keeping their rows."""

    def _legacy_line(self, lib: Path, tmp: str) -> dict[str, str]:
        _container(lib, "Upd D&D")
        _pdf(lib, "books", "Upd D&D", "5e", "Core", "five.pdf")
        _pdf(lib, "books", "Upd D&D", "3.5e", "Core", "three.pdf")
        _pdf(lib, "books", "!One Page RPGs", "Lasers & Feelings.pdf")
        _pdf(lib, "books", "Upd Plain", "Core", "plain.pdf")
        _scan(lib, tmp)
        return _set_slugs(**{
            "Upd D&D": "upd-dd",
            "Upd D&D 5e": "upd-dd--5e",
            "Upd D&D 3.5e": "upd-dd--35e",
            "Lasers & Feelings": "one-page-rpgs--lasers-feelings",
        })

    def _assert_kept(self, lib: Path, ids: dict[str, str]) -> None:
        homes = _homes(lib)
        assert homes["five.pdf"][0] == ids["Upd D&D 5e"]
        assert homes["three.pdf"][0] == ids["Upd D&D 3.5e"]
        assert homes["Lasers & Feelings.pdf"][0] == ids["Lasers & Feelings"]
        db = SessionLocal()
        try:
            for row_id in ids.values():
                row = db.query(GameSystem).filter_by(id=row_id).one()
                assert row.description.startswith("About ")
                assert row.slug.split("--")[-1] != "dd"
            assert db.query(GameSystem).filter(GameSystem.name.like("Upd%")).count() == 4
        finally:
            db.close()

    def test_a_full_scan_moves_every_row(self):
        tmp, lib = _mk_lib()
        try:
            ids = self._legacy_line(lib, tmp)
            _scan(lib, tmp)
            _scan(lib, tmp)
            self._assert_kept(lib, ids)
            assert _row("Upd D&D 5e").slug == f"{system_slug('Upd D&D')}--5e"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_scoped_scan_first_moves_them_too(self):
        tmp, lib = _mk_lib()
        try:
            ids = self._legacy_line(lib, tmp)
            _scan(lib, tmp, scope_path="books/Upd D&D/3.5e")
            _scan(lib, tmp)
            self._assert_kept(lib, ids)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_child_keeps_its_row_after_its_container_was_renamed(self):
        """Its scan-given name is stale, but its books are in its folder."""
        tmp, lib = _mk_lib()
        try:
            ids = self._legacy_line(lib, tmp)
            _update(ids["Upd D&D"], name="Upd Dungeons", name_is_custom=True)
            _scan(lib, tmp)
            homes = _homes(lib)
            assert homes["five.pdf"][0] == ids["Upd D&D 5e"]
            assert homes["three.pdf"][0] == ids["Upd D&D 3.5e"]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_a_row_with_a_clash_suffix_is_its_folders(self):
        tmp, lib = _mk_lib()
        try:
            db = SessionLocal()
            try:
                row = GameSystem(name="Sfx&Name (sfxname)", slug="sfxname", description="Mine.")
                db.add(row)
                db.commit()
                row_id = row.id
            finally:
                db.close()
            _pdf(lib, "books", "Sfx&Name", "Core", "book.pdf")
            _scan(lib, tmp)
            assert _homes(lib)["book.pdf"][0] == row_id
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class TestSeparatorsAreOneName:
    def test_a_hyphen_and_a_space_give_one_system(self):
        """``Gunq Fu`` and ``Gunq-Fu`` are one name typed two ways, like ``X (nsfw)``."""
        tmp, lib = _mk_lib()
        try:
            _pdf(lib, "books", "Gunq Fu", "Core", "space.pdf")
            _pdf(lib, "books", "Gunq-Fu", "Core", "hyphen.pdf")
            _scan(lib, tmp)
            homes = _homes(lib)
            assert homes["space.pdf"][0] == homes["hyphen.pdf"][0]
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

"""The titles a scan reads from filenames, and what must not change with them."""
import shutil

import pytest

from backend.config import SessionLocal
from backend.indexer._context import _title_from_filename, stem_words
from backend.indexer.categories import slugify
from backend.indexer.system_slugs import system_slug
from backend.models import Book, GameSystem
from backend.services.token_frames import _frame_name
from backend.tests.test_indexer_slug_clash import _homes, _mk_lib, _pdf, _scan


@pytest.mark.parametrize(
    "filename, title",
    [
        ("Codex - Copper Legion.pdf", "Codex Copper Legion"),
        ("core__rules--v2.pdf", "core rules v2"),
        ("  Loose   Leaf  .pdf", "Loose Leaf"),
        ("Plain.pdf", "Plain"),
    ],
)
def test_a_title_holds_no_runs_of_spaces(filename, title):
    assert _title_from_filename(filename) == title
    # Covers are found by this slug, so files made before must keep theirs.
    assert slugify(title) == slugify(stem_words(filename))


def test_a_frame_is_named_the_same_way():
    assert _frame_name("Ring - Gold_01") == "Ring Gold 01"
    assert _frame_name("--") == "--"


def test_a_scanned_book_gets_the_tidy_title():
    tmp, lib = _mk_lib()
    try:
        path = _pdf(lib, "books", "Titled Game", "Codex - Copper Legion.pdf")
        _scan(lib, tmp)
        with SessionLocal() as db:
            assert db.query(Book).filter_by(filepath=str(path)).one().title == "Codex Copper Legion"
    finally:
        shutil.rmtree(tmp)


def test_a_one_page_game_keeps_the_system_an_earlier_scan_gave_it():
    """Its slug holds a hash of the name with the spaces in, which must not move."""
    tmp, lib = _mk_lib()
    try:
        name = "Heist - Bears & Honey.pdf"
        _pdf(lib, "books", "one-page-rpgs", name)
        _scan(lib, tmp)
        system_id, shown = _homes(lib)[name]
        assert shown == "Heist Bears & Honey"
        with SessionLocal() as db:
            slug = db.get(GameSystem, system_id).slug
        assert slug.endswith(system_slug("Heist   Bears & Honey"))
        _scan(lib, tmp)
        assert _homes(lib)[name] == (system_id, shown)
    finally:
        shutil.rmtree(tmp)

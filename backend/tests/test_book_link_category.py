"""A linked book filed under a category of its own on the linked shelf (issue #1062).

A link (issue #446) shows a book on a second system's shelf under the book's
own category. The link may name another one instead - a Core Rulebook at home
standing under "crossover" where it is linked - without touching the book's
own category, its file, or its place on its own shelf.
"""
import os
import uuid
from pathlib import Path

from backend.config import SessionLocal
from backend.models import Book, BookSystemLink
from backend.services import book_links

from .conftest import make_book, make_game_system


def _uid(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def _system(**kwargs):
    name = _uid("Sys")
    return make_game_system(name=name, slug=name.lower(), **kwargs)


def _book(system, title=None, **kwargs):
    title = title or _uid("Book")
    kwargs.setdefault("category", "core")
    return make_book(
        system.id,
        title=title,
        filename=f"{title}.pdf",
        relative_path=f"books/{system.name}/Core/{title}.pdf",
        **kwargs,
    )


def _link(client, headers, book, system, category=None):
    body = {"system_id": system.id}
    if category is not None:
        body["category"] = category
    return client.post(f"/api/books/{book.id}/systems", json=body, headers=headers)


def _set(client, headers, book, system, category):
    return client.patch(
        f"/api/books/{book.id}/systems/{system.id}", json={"category": category}, headers=headers
    )


def _groups(client, headers, system, **params):
    resp = client.get(f"/api/systems/{system.id}/book-groups", params=params, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _shelf(client, headers, system, category, folder=""):
    resp = client.get(
        f"/api/systems/{system.id}/books",
        params={"category": category, "folder": folder},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["books"]


def _stored(book) -> str | None:
    db = SessionLocal()
    try:
        return db.get(Book, book.id).category
    finally:
        db.close()


class TestSettingTheCategory:
    def test_a_link_made_with_a_category_reports_it(self, client, gm_headers):
        home, other = _system(), _system()
        book = _book(home)
        resp = _link(client, gm_headers, book, other, category="crossover")
        assert resp.status_code == 200, resp.text
        assert [(s["id"], s["category"]) for s in resp.json()] == [(other.id, "crossover")]
        detail = client.get(f"/api/books/{book.id}", headers=gm_headers).json()
        assert detail["linked_systems"][0]["category"] == "crossover"
        # The book's own category is untouched.
        assert detail["category"] == "core"
        assert _stored(book) == "core"

    def test_a_link_made_without_one_uses_the_books_own(self, client, gm_headers):
        home, other = _system(), _system()
        book = _book(home)
        resp = _link(client, gm_headers, book, other)
        assert resp.json()[0]["category"] is None

    def test_a_blank_category_is_the_books_own(self, client, gm_headers):
        home, other = _system(), _system()
        book = _book(home)
        resp = _link(client, gm_headers, book, other, category="   ")
        assert resp.json()[0]["category"] is None

    def test_patch_changes_it_and_null_clears_it(self, client, gm_headers):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, gm_headers, book, other)
        resp = _set(client, gm_headers, book, other, " setting ")
        assert resp.status_code == 200, resp.text
        assert resp.json()[0]["category"] == "setting"
        listed = client.get(f"/api/books/{book.id}/systems", headers=gm_headers).json()
        assert listed[0]["category"] == "setting"
        cleared = _set(client, gm_headers, book, other, None)
        assert cleared.json()[0]["category"] is None
        assert _stored(book) == "core"

    def test_linking_again_leaves_the_category_alone(self, client, gm_headers):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, gm_headers, book, other, category="crossover")
        again = _link(client, gm_headers, book, other, category="setting")
        assert again.json()[0]["category"] == "crossover"

    def test_patch_must_name_the_category(self, client, gm_headers):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, gm_headers, book, other, category="crossover")
        resp = client.patch(
            f"/api/books/{book.id}/systems/{other.id}", json={}, headers=gm_headers
        )
        assert resp.status_code == 422
        listed = client.get(f"/api/books/{book.id}/systems", headers=gm_headers).json()
        assert listed[0]["category"] == "crossover"

    def test_a_link_left_on_the_books_own_system_cannot_be_changed(
        self, client, admin_headers
    ):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, admin_headers, book, other)
        db = SessionLocal()
        try:
            db.query(Book).filter_by(id=book.id).update({"game_system_id": other.id})
            db.commit()
        finally:
            db.close()
        assert _set(client, admin_headers, book, other, "crossover").status_code == 404

    def test_a_book_not_linked_there_is_404(self, client, gm_headers):
        home, other = _system(), _system()
        resp = _set(client, gm_headers, _book(home), other, "crossover")
        assert resp.status_code == 404

    def test_a_player_cannot_change_it(self, client, admin_headers, player_headers):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, admin_headers, book, other)
        assert _set(client, player_headers, book, other, "crossover").status_code == 403

    def test_a_gm_cannot_change_it_on_a_system_they_cannot_see(
        self, client, admin_headers, gm_headers
    ):
        home, secret = _system(), _system(access_level="admin")
        book = _book(home)
        _link(client, admin_headers, book, secret)
        resp = _set(client, gm_headers, book, secret, "crossover")
        assert resp.status_code == 404
        assert resp.json()["detail"] == "System not found"

    def test_a_category_must_be_one_folder_name(self, client, gm_headers):
        home, other = _system(), _system()
        book = _book(home)
        assert _link(client, gm_headers, book, other, category="a/b").status_code == 422
        _link(client, gm_headers, book, other)
        assert _set(client, gm_headers, book, other, "..").status_code == 422
        assert _set(client, gm_headers, book, other, "x" * 101).status_code == 422


class TestTheShelf:
    def test_the_linked_shelf_files_it_under_the_links_category(self, client, admin_headers):
        home, other = _system(), _system()
        book = _book(home, title="Midgard")
        _book(other, title="Own")
        _link(client, admin_headers, book, other, category="crossover")

        groups = _groups(client, admin_headers, other)
        assert sorted((g["category"], g["path"], g["count"]) for g in groups["groups"]) == [
            ("core", "", 1),
            ("crossover", "", 1),
        ]
        assert [b["title"] for b in _shelf(client, admin_headers, other, "core")] == ["Own"]
        rows = _shelf(client, admin_headers, other, "crossover")
        assert [b["title"] for b in rows] == ["Midgard"]
        # `category` stays the book's own, which is what an edit changes.
        assert rows[0]["category"] == "core"
        assert rows[0]["shelf_category"] == "crossover"

        facets = client.get(f"/api/systems/{other.id}/book-facets", headers=admin_headers).json()
        assert facets["categories"] == ["core", "crossover"]

    def test_its_own_shelf_is_unchanged(self, client, admin_headers):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, admin_headers, book, other, category="crossover")
        groups = _groups(client, admin_headers, home)
        assert [(g["category"], g["count"]) for g in groups["groups"]] == [("core", 1)]
        rows = _shelf(client, admin_headers, home, "core")
        assert rows[0]["shelf_category"] == "core"
        assert rows[0]["is_linked"] is False

    def test_without_a_category_it_stands_under_its_own(self, client, admin_headers):
        home, other = _system(), _system()
        book = _book(home, category="adventures")
        _link(client, admin_headers, book, other)
        rows = _shelf(client, admin_headers, other, "adventures")
        assert rows[0]["shelf_category"] == "adventures"

    def test_linked_groups_report_the_sorts_first_value(self, client, admin_headers):
        home, other = _system(), _system()
        old = _book(home, year=1990, page_count=10, product_code="PZO9001")
        new = _book(home, year=2020, page_count=300, product_code="PZO10000")
        undated = _book(home)
        for book in (old, new, undated):
            _link(client, admin_headers, book, other, category="crossover")

        def first(sort, order="asc"):
            body = _groups(client, admin_headers, other, sort=sort, order=order)
            (group,) = body["groups"]
            assert group["count"] == 3
            return group["first"]

        assert first("year") == 1990
        assert first("year", "desc") == 2020
        assert first("page_count", "desc") == 300
        assert first("product_code") == "PZO9001"
        assert first("product_code", "desc") == "PZO10000"
        assert first("title") is None

    def test_a_link_left_on_the_books_new_home_is_ignored(self, client, admin_headers):
        """A move can carry a book onto a shelf it was linked to, category and all."""
        home, other = _system(), _system()
        book = _book(home)
        _link(client, admin_headers, book, other, category="crossover")
        db = SessionLocal()
        try:
            db.query(Book).filter_by(id=book.id).update({"game_system_id": other.id})
            db.commit()
        finally:
            db.close()
        groups = _groups(client, admin_headers, other)
        assert [g["category"] for g in groups["groups"]] == ["core"]

    def test_a_link_never_shows_a_book_its_reader_cannot_open(
        self, client, admin_headers, player_headers
    ):
        home, other = _system(), _system()
        _book(other, title="Open")
        hidden = _book(home, access_level="gm")
        _link(client, admin_headers, hidden, other, category="crossover")
        groups = _groups(client, player_headers, other)
        assert [g["category"] for g in groups["groups"]] == ["core"]
        facets = client.get(f"/api/systems/{other.id}/book-facets", headers=player_headers).json()
        assert facets["categories"] == ["core"]


class TestHiddenShelf:
    """A link's category belongs to its system, so it stays hidden with it."""

    def _hidden(self, client, admin_headers):
        home, secret = _system(), _system(access_level="admin")
        book = _book(home)
        _link(client, admin_headers, book, secret, category="strahd-dies")
        return home, secret, book

    def test_the_book_list_shows_only_its_own_category(
        self, client, admin_headers, player_headers
    ):
        _home, secret, book = self._hidden(client, admin_headers)

        def listed(headers, **params):
            resp = client.get(
                "/api/books", params={"system_id": secret.id, **params}, headers=headers
            )
            assert resp.status_code == 200, resp.text
            return {b["id"]: b for b in resp.json()["books"]}

        row = listed(player_headers)[book.id]
        assert (row["category"], row["shelf_category"]) == ("core", "core")
        assert listed(player_headers, category="strahd-dies") == {}
        # Someone who can see the system gets the link's category.
        assert listed(admin_headers)[book.id]["shelf_category"] == "strahd-dies"
        assert book.id in listed(admin_headers, category="strahd-dies")

    def test_search_cannot_spell_it_out(self, client, admin_headers, player_headers):
        _home, secret, book = self._hidden(client, admin_headers)

        def found(headers, q):
            resp = client.get(
                "/api/search", params={"q": q, "system_id": secret.id}, headers=headers
            )
            assert resp.status_code == 200, resp.text
            return book.id in {m["id"] for m in resp.json()["book_matches"]}

        assert not found(player_headers, "category:strahd")
        assert found(player_headers, "category:core")
        assert found(admin_headers, "category:strahd")


class TestElsewhere:
    def test_the_full_system_filters_and_sorts_by_it(self, client, admin_headers):
        home, other = _system(), _system()
        book = _book(home, title="Linked")
        _book(other, title="Own", category="adventures")
        _link(client, admin_headers, book, other, category="crossover")
        full = client.get(
            f"/api/systems/{other.id}", params={"category": "crossover"}, headers=admin_headers
        ).json()
        assert [(b["title"], b["shelf_category"]) for b in full["books"]] == [
            ("Linked", "crossover")
        ]
        everything = client.get(f"/api/systems/{other.id}", headers=admin_headers).json()
        assert [b["title"] for b in everything["books"]] == ["Own", "Linked"]
        own = client.get(
            f"/api/systems/{other.id}", params={"category": "core"}, headers=admin_headers
        ).json()
        assert own["books"] == []

    def test_the_shelfs_category_search_follows_it(self, client, admin_headers):
        home, other = _system(), _system()
        book = _book(home, title="Linked")
        _link(client, admin_headers, book, other, category="crossover")

        def titles(url, **params):
            resp = client.get(url, params=params, headers=admin_headers)
            assert resp.status_code == 200, resp.text
            body = resp.json()
            rows = body["books"] if isinstance(body, dict) else body
            return [b["title"] for b in rows]

        shelf = f"/api/systems/{other.id}/books"
        assert titles(shelf, q="category:crossover") == ["Linked"]
        assert titles(shelf, q="category:core") == []
        # Its own shelf still matches its own category.
        assert titles(f"/api/systems/{home.id}/books", q="category:core") == ["Linked"]

    def test_search_within_a_system_follows_it(self, client, admin_headers):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, admin_headers, book, other, category="crossover")

        def found(system, q):
            resp = client.get(
                "/api/search", params={"q": q, "system_id": system.id}, headers=admin_headers
            )
            assert resp.status_code == 200, resp.text
            return book.id in {m["id"] for m in resp.json()["book_matches"]}

        assert found(other, "category:crossover")
        assert not found(other, "category:core")
        assert found(home, "category:core")

    def test_the_book_list_by_system_and_category_follows_it(self, client, admin_headers):
        home, other = _system(), _system()
        book = _book(home)
        _link(client, admin_headers, book, other, category="crossover")

        def ids(**params):
            resp = client.get("/api/books", params=params, headers=admin_headers)
            assert resp.status_code == 200, resp.text
            return {b["id"] for b in resp.json()["books"]}

        assert book.id in ids(system_id=other.id, category="crossover")
        rows = client.get(
            "/api/books", params={"system_id": other.id}, headers=admin_headers
        ).json()["books"]
        row = next(b for b in rows if b["id"] == book.id)
        assert (row["category"], row["shelf_category"]) == ("core", "crossover")
        home_rows = client.get(
            "/api/books", params={"system_id": home.id}, headers=admin_headers
        ).json()["books"]
        assert next(b for b in home_rows if b["id"] == book.id)["shelf_category"] == "core"
        assert book.id not in ids(system_id=other.id, category="core")
        assert book.id in ids(system_id=home.id, category="core")

    def test_downloads_file_it_under_the_links_category(self, client, admin_headers):
        from backend.routers.downloads._helpers import (
            _files_for_system,
            _files_for_system_category,
        )

        home, other = _system(), _system()
        root = Path(os.environ["LIBRARY_PATH"], "books", _uid("link-dl"))
        root.mkdir(parents=True)
        path = root / "linked.pdf"
        path.write_bytes(b"%PDF-1.4")
        book = _book(home, filepath=str(path))
        _link(client, admin_headers, book, other, category="crossover")
        db = SessionLocal()
        try:
            files, _name = _files_for_system(db, other.id, True)
            assert [arc for _path, arc in files] == [f"crossover/{book.filename}"]
            crossover, _name = _files_for_system_category(db, other.id, "crossover", True)
            assert len(crossover) == 1
            core, _name = _files_for_system_category(db, other.id, "core", True)
            assert core == []
            at_home, _name = _files_for_system(db, home.id, True)
            assert [arc for _path, arc in at_home] == [f"core/{book.filename}"]
        finally:
            db.close()

    def test_a_merged_duplicate_keeps_the_links_category(self, client, admin_headers):
        from backend.services.library_fs.rehome import rehome_references

        home, other = _system(), _system()
        dupe, keeper = _book(home), _book(home)
        _link(client, admin_headers, dupe, other, category="crossover")
        db = SessionLocal()
        try:
            report = rehome_references(db, Book, dupe.id, keeper.id)
            db.commit()
            assert report["system_links"]["moved"] == 1
            link = db.query(BookSystemLink).filter_by(book_id=keeper.id).one()
            assert (link.game_system_id, link.category) == (other.id, "crossover")
        finally:
            db.close()

    def test_a_merge_gives_the_keepers_own_link_the_duplicates_category(
        self, client, admin_headers
    ):
        from backend.services.library_fs.rehome import rehome_references

        home, other = _system(), _system()
        dupe, keeper = _book(home), _book(home)
        _link(client, admin_headers, dupe, other, category="crossover")
        _link(client, admin_headers, keeper, other)
        db = SessionLocal()
        try:
            report = rehome_references(db, Book, dupe.id, keeper.id)
            db.commit()
            assert report["system_links"]["deduplicated"] == 1
            link = db.query(BookSystemLink).filter_by(book_id=keeper.id).one()
            assert link.category == "crossover"
        finally:
            db.close()

    def test_link_categories_is_empty_for_no_books(self):
        db = SessionLocal()
        try:
            assert book_links.link_categories(db, "any", []) == {}
        finally:
            db.close()

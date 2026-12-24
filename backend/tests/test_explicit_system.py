"""Marking a game system explicit covers every book on its shelf.

A book answers to the system it belongs to, wherever it is shown. Nothing is
copied onto the books, so marking and clearing the system takes effect at once.
"""
import io
import uuid
import zipfile
from types import SimpleNamespace

import pytest

from backend.config import SessionLocal
from backend.models import Book, User
from backend.routers import downloads
from backend.services.armies import links
from backend.services.books.explicit import is_explicit_book, not_explicit_clause
from backend.tests._mcp import index_page
from backend.tests.conftest import make_book, make_game_system, make_token

PASSWORD = "explicit-system-passphrase"


def _player(client, admin_headers, allow_explicit):
    username = f"exsys-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/users",
        json={
            "username": username, "password": PASSWORD, "role": "player",
            "allow_explicit": allow_explicit,
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    login = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    return {"Authorization": f"Bearer {login.json()['token']}"}


@pytest.fixture(scope="module")
def reader(client, admin_headers):
    """A player with explicit content off."""
    return _player(client, admin_headers, False)


@pytest.fixture(scope="module")
def open_reader(client, admin_headers):
    """A player with it on, and favorites of their own."""
    return _player(client, admin_headers, True)


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    """An explicit system with one unmarked book, and a plain system with another."""
    # Only files inside the library go into a download.
    monkeypatch.setattr(downloads, "_LIBRARY_DIR", str(tmp_path))
    monkeypatch.setattr(downloads, "_LIBRARY_ROOT", tmp_path.resolve())
    word = f"zy{uuid.uuid4().hex[:10]}"
    made = {"word": word, "tag": f"tag-{word}"}
    for kind, explicit in (("spicy", True), ("plain", False)):
        path = tmp_path / f"{kind}-{word}.pdf"
        path.write_bytes(b"%PDF-1.4")
        system = make_game_system(name=f"{kind} {word}", is_explicit=explicit)
        book = make_book(
            system.id,
            title=f"{kind} {word}",
            filename=path.name,
            filepath=str(path),
            tags=[made["tag"]],
        )
        index_page(book.id, 1, f"the {word} passage")
        made[f"{kind}_system"], made[kind] = system.id, book.id
    return SimpleNamespace(**made)


def test_the_rule_and_its_query_agree(admin_setup):
    system = make_game_system(is_explicit=True)
    plain = make_game_system()
    books = [
        make_book(system.id),
        make_book(system.id, is_explicit=True),
        make_book(plain.id),
        make_book(plain.id, is_explicit=True),
        make_book(None),
    ]
    ids = [b.id for b in books]
    db = SessionLocal()
    try:
        rows = {b.id: b for b in db.query(Book).filter(Book.id.in_(ids))}
        assert [is_explicit_book(rows[i]) for i in ids] == [True, True, False, True, False]
        kept = {i for (i,) in db.query(Book.id).filter(Book.id.in_(ids), not_explicit_clause())}
        assert kept == {ids[2], ids[4]}
    finally:
        db.close()


def test_lists_leave_its_books_out(client, reader, admin_headers, shelf):
    def listed(headers):
        rows = client.get("/api/books", params={"q": shelf.word, "limit": 500}, headers=headers)
        return {b["id"] for b in rows.json()["books"]} & {shelf.spicy, shelf.plain}

    assert listed(reader) == {shelf.plain}
    assert listed(admin_headers) == {shelf.spicy, shelf.plain}


def test_search_leaves_its_books_out(client, reader, admin_headers, shelf):
    def found(headers):
        body = client.get("/api/search", params={"q": shelf.word}, headers=headers).json()
        return {r["id"] for r in body["results"]}, {b["id"] for b in body["book_matches"]}

    assert found(reader) == ({shelf.plain}, {shelf.plain})
    assert found(admin_headers) == ({shelf.spicy, shelf.plain},) * 2


def test_tag_page_leaves_its_books_out(client, reader, admin_headers, shelf):
    def tagged(headers):
        body = client.get(f"/api/tags/{shelf.tag}/items", headers=headers).json()
        return {i["item_id"] for i in body["items"]}

    assert tagged(reader) == {shelf.plain}
    assert tagged(admin_headers) == {shelf.spicy, shelf.plain}


def test_its_books_do_not_open(client, reader, admin_headers, shelf):
    assert client.get(f"/api/books/{shelf.spicy}", headers=reader).status_code == 404
    assert client.get(f"/api/books/{shelf.spicy}/systems", headers=reader).status_code == 404
    assert client.get(f"/api/books/{shelf.spicy}/file", headers=reader).status_code == 403
    assert client.get(f"/api/books/{shelf.plain}/file", headers=reader).status_code == 200
    assert client.get(f"/api/books/{shelf.spicy}", headers=admin_headers).status_code == 200


def _link_to_the_plain_shelf(client, admin_headers, shelf) -> None:
    link = client.post(
        f"/api/books/{shelf.spicy}/systems",
        json={"system_id": shelf.plain_system},
        headers=admin_headers,
    )
    assert link.status_code < 300, link.text


def test_its_books_do_not_download(client, reader, admin_headers, shelf):
    _link_to_the_plain_shelf(client, admin_headers, shelf)

    def archived(headers, **params):
        resp = client.get("/api/downloads/archive", headers=headers, params=params)
        assert resp.status_code == 200, resp.text
        with zipfile.ZipFile(io.BytesIO(resp.content)) as archive:
            return {name.rsplit("/", 1)[-1].split("-")[0] for name in archive.namelist()}

    for params in (
        {"type": "system", "id": shelf.plain_system},
        {"type": "system_category", "id": shelf.plain_system, "category": "core"},
        {"type": "tag", "tag": shelf.tag},
    ):
        assert archived(reader, **params) == {"plain"}
        assert archived(admin_headers, **params) == {"plain", "spicy"}


def test_shelves_and_counts_leave_out_a_book_linked_from_it(client, reader, admin_headers, shelf):
    """On another system's shelf the book still answers to its own system."""
    _link_to_the_plain_shelf(client, admin_headers, shelf)

    def shelved(headers):
        url = f"/api/systems/{shelf.plain_system}"
        full = client.get(url, headers=headers).json()
        summary = client.get(url, params={"include_books": False}, headers=headers).json()
        page = client.get(f"{url}/books", headers=headers).json()
        cards = client.get("/api/systems", headers=headers).json()
        cards = cards["systems"] if isinstance(cards, dict) else cards
        card = next(s for s in cards if s["id"] == shelf.plain_system)
        return (
            {b["id"] for b in full["books"]},
            summary["book_count"],
            {b["id"] for b in page["books"]},
            card["book_count"],
        )

    assert shelved(reader) == ({shelf.plain}, 1, {shelf.plain}, 1)
    full, summary, page, _card = shelved(admin_headers)
    assert (full, summary, page) == ({shelf.spicy, shelf.plain}, 2, {shelf.spicy, shelf.plain})


def test_clearing_the_mark_brings_them_back(client, reader, admin_headers, shelf):
    assert client.get(f"/api/books/{shelf.spicy}", headers=reader).status_code == 404
    client.patch(
        f"/api/systems/{shelf.spicy_system}", json={"is_explicit": False}, headers=admin_headers
    )
    assert client.get(f"/api/books/{shelf.spicy}", headers=reader).status_code == 200


def test_pickers_leave_its_books_out(client, reader, admin_headers, shelf):
    def offered(headers):
        found = client.get(
            "/api/campaigns/resources/search",
            params={"q": shelf.word, "resource_type": "book"},
            headers=headers,
        ).json()
        suggested = client.get(
            f"/api/campaigns/resources/suggested/{shelf.spicy_system}", headers=headers
        ).json()
        return {r["resource_id"] for r in found}, [r["resource_id"] for r in suggested]

    assert offered(reader) == ({shelf.plain}, [])
    assert offered(admin_headers) == ({shelf.spicy, shelf.plain}, [shelf.spicy])


def test_army_book_links_leave_its_books_out(admin_setup, shelf):
    db = SessionLocal()
    try:
        db.query(Book).filter(Book.id.in_([shelf.spicy, shelf.plain])).update(
            {Book.game_type: "wargame"}
        )
        db.commit()
        users = {}
        for allowed in (True, False):
            user = User(username=f"army-{uuid.uuid4().hex[:8]}", role="gm", allow_explicit=allowed)
            db.add(user)
            db.commit()
            users[allowed] = user
        for allowed, titles in ((True, ["plain", "spicy"]), (False, ["plain"])):
            found = links.search_books(db, users[allowed], shelf.word)
            assert [b["title"].split()[0] for b in found] == titles
            assert (links.readable_book(db, users[allowed], shelf.spicy) is not None) is allowed
    finally:
        db.close()


def test_picker_and_favorites_leave_explicit_tokens_out(client, reader, open_reader):
    word = f"tk{uuid.uuid4().hex[:10]}"
    token = make_token(filename=f"{word}.png", is_explicit=True).id

    def found(headers):
        rows = client.get(
            "/api/campaigns/resources/search", params={"q": word}, headers=headers
        ).json()
        client.post(
            "/api/favorites", json={"item_type": "token", "item_id": token}, headers=headers
        )
        kept = client.get("/api/favorites", headers=headers).json()["items"]
        return [r["resource_id"] for r in rows], token in {i["item_id"] for i in kept}

    assert found(reader) == ([], False)
    assert found(open_reader) == ([token], True)


def test_favorites_leave_it_and_its_books_out(client, reader, open_reader, shelf):
    wanted = [
        ("book", shelf.spicy),
        ("book", shelf.plain),
        ("system", shelf.spicy_system),
        ("system", shelf.plain_system),
    ]

    def kept(headers):
        for kind, item in wanted:
            client.post(
                "/api/favorites", json={"item_type": kind, "item_id": item}, headers=headers
            )
        items = client.get("/api/favorites", headers=headers).json()["items"]
        return {i["item_id"] for i in items} & {item for _, item in wanted}

    assert kept(reader) == {shelf.plain, shelf.plain_system}
    assert kept(open_reader) == {item for _, item in wanted}

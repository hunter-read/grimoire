"""``GET /api/systems?fields=card``: the listing's rows cut to what a card shows."""
import pytest

from backend.config import SessionLocal
from backend.models import GameSystem

from .conftest import make_book, make_game_system

CARD_FIELDS = {
    "id",
    "name",
    "description",
    "publishers",
    "tags",
    "genres",
    "dice_materials",
    "system_family",
    "parent_system",
    "edition",
    "year",
    "book_count",
    "total_page_count",
    "collection_book_count",
    "collection_page_count",
    "cover_book_id",
    "has_cover",
    "is_explicit",
    "is_system_agnostic",
    "is_one_page",
    "container_kind",
    "parent_id",
    "parent_is_one_page",
    "child_count",
}


def _expected(full: dict) -> dict:
    """The card row ``full`` should have become."""
    row = {k: v for k, v in full.items() if k in CARD_FIELDS}
    row["publishers"] = [{"name": p["name"]} for p in row["publishers"]]
    return {k: v for k, v in row.items() if v}


@pytest.fixture(scope="module")
def shelf():
    """A container open to all, one hidden from players, and systems in both."""
    collection = make_game_system(container_kind="one-page", is_one_page=True)
    hidden = make_game_system(container_kind="family", access_level="gm")
    full = make_game_system(
        name="Card Row System",
        description="A long description " * 40,
        publishers=[{"name": "Pub", "url": "https://example.com"}, "Bare Name"],
        urls=[{"label": "Site", "url": "https://example.com"}],
        genres=["Fantasy", None, " "],
        dice_materials=["d20"],
        system_family="d20 System",
        parent_system="Dungeons",
        edition="5e",
        license="OGL",
        year=2014,
        is_explicit=True,
        parent_id=collection.id,
        tags=["Cards"],
    )
    make_book(full.id, has_thumbnail=True, page_count=12)
    nested = make_game_system(name="Nested Row System", parent_id=hidden.id, license="OGL")
    make_book(nested.id, page_count=3)
    secret = make_game_system(name="Secret Row System", access_level="admin")
    legacy = make_game_system(name="Legacy Row System")
    db = SessionLocal()
    try:
        # As rows from before these columns were lists hold them.
        db.query(GameSystem).filter_by(id=legacy.id).update(
            {"publishers": None, "genres": None, "dice_materials": None, "description": None}
        )
        db.commit()
    finally:
        db.close()
    return {
        "collection": collection.id,
        "hidden": hidden.id,
        "full": full.id,
        "nested": nested.id,
        "secret": secret.id,
        "legacy": legacy.id,
    }


def _rows(client, headers, query: str) -> list[dict]:
    resp = client.get(f"/api/systems?{query}", headers=headers)
    assert resp.status_code == 200
    return resp.json()


class TestCardRows:
    @pytest.mark.parametrize("role", ["admin", "player"])
    @pytest.mark.parametrize(
        "query",
        [
            "include_children=true",
            "include_children=true&description_chars=20",
            "include_children=true&sort=book_count&order=desc",
            "include_children=true&sort=page_count",
            "include_children=true&sort=year",
            "sort=name&order=desc",
            "include_children=true&license=ogl",
            "include_children=true&genre=fantasy",
            "include_children=true&explicit=true",
        ],
    )
    def test_match_the_full_rows(self, request, client, shelf, role, query):
        headers = request.getfixturevalue(f"{role}_headers")
        full = _rows(client, headers, query)
        assert full
        assert _rows(client, headers, f"{query}&fields=card") == [_expected(r) for r in full]

    def test_match_for_one_containers_children(self, client, admin_headers, shelf):
        query = f"parent_id={shelf['collection']}"
        rows = _rows(client, admin_headers, f"{query}&fields=card")
        assert [r["id"] for r in rows] == [shelf["full"]]
        assert rows[0]["parent_is_one_page"] is True
        assert rows == [_expected(r) for r in _rows(client, admin_headers, query)]

    def test_a_player_learns_nothing_hidden(self, client, player_headers, shelf):
        rows = {
            r["id"]: r for r in _rows(client, player_headers, "include_children=true&fields=card")
        }
        assert shelf["secret"] not in rows and shelf["hidden"] not in rows
        # The system is theirs to see; that it sits in a hidden container is not.
        assert "parent_id" not in rows[shelf["nested"]]

    def test_explicit_systems_go_with_the_preference(self, client, player_headers, shelf):
        query = "include_children=true&fields=card"
        assert shelf["full"] in {r["id"] for r in _rows(client, player_headers, query)}
        prefs = "/api/users/me/preferences"
        off = client.patch(prefs, json={"allow_explicit": False}, headers=player_headers)
        assert off.status_code == 200
        try:
            assert shelf["full"] not in {r["id"] for r in _rows(client, player_headers, query)}
        finally:
            client.patch(prefs, json={"allow_explicit": True}, headers=player_headers)

    def test_an_unknown_set_of_fields_is_refused(self, client, admin_headers):
        resp = client.get("/api/systems?fields=everything", headers=admin_headers)
        assert resp.status_code == 422

    def test_a_blank_name_is_still_sent(self, client, admin_headers):
        """Only a hand-edited database can hold one, and the list sorts on it."""
        blank = make_game_system(name="").id
        try:
            resp = client.get("/api/systems?fields=card", headers=admin_headers)
            assert resp.status_code == 200
            assert next(r for r in resp.json() if r["id"] == blank)["name"] == ""
        finally:
            with SessionLocal() as db:
                db.query(GameSystem).filter_by(id=blank).delete()
                db.commit()

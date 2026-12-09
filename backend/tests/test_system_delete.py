"""DELETE /api/systems/{id}: removing an empty system (issue #1017).

The scanner keeps an emptied system a user had edited, so moving or renaming
system folders left rows with 0 books that nothing could remove.
"""
import os

from backend.config import SYSTEM_COVER_DIR, SessionLocal
from backend.models import (
    Book,
    BookFolder,
    Bookmark,
    Favorite,
    GameSystem,
    Pin,
    ResourceTag,
    User,
    UserAccessGrant,
)
from backend.models.compendium import SystemContentPack
from backend.tests.conftest import make_book, make_campaign, make_game_system


def _exists(model, **filters) -> bool:
    db = SessionLocal()
    try:
        return db.query(model).filter_by(**filters).first() is not None
    finally:
        db.close()


def _add(*rows) -> None:
    db = SessionLocal()
    try:
        db.add_all(rows)
        db.commit()
    finally:
        db.close()


class TestDeleteEmptySystem:
    def test_deletes_an_empty_system_with_everything_pointing_at_it(
        self, client, gm_headers, admin_id
    ):
        system = make_game_system(description="Kept by the scanner", tags=["stale"])
        missing = make_book(system.id, is_missing=True)
        _add(
            Favorite(user_id=admin_id, item_type="system", item_id=system.id),
            Bookmark(user_id=admin_id, book_id=missing.id, page_number=1),
            BookFolder(path=f"{system.id}/core/Old", tags=[]),
            UserAccessGrant(user_id=admin_id, scope_type="system", scope_id=system.id),
            SystemContentPack(game_system_id=system.id, pack_id="srd"),
            Pin(user_id=admin_id, collection="systems", target=system.id),
        )
        os.makedirs(SYSTEM_COVER_DIR, exist_ok=True)
        cover = os.path.join(SYSTEM_COVER_DIR, f"{system.id}.png")
        with open(cover, "wb") as f:
            f.write(b"png")

        resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)

        assert resp.status_code == 200, resp.text
        assert resp.json() == {"status": "deleted"}
        assert not _exists(GameSystem, id=system.id)
        assert not _exists(Book, id=missing.id)
        assert not _exists(Bookmark, book_id=missing.id)
        assert not _exists(Favorite, item_type="system", item_id=system.id)
        assert not _exists(ResourceTag, resource_type="system", resource_id=system.id)
        assert not _exists(BookFolder, path=f"{system.id}/core/Old")
        assert not _exists(UserAccessGrant, scope_type="system", scope_id=system.id)
        assert not _exists(SystemContentPack, game_system_id=system.id)
        assert not _exists(Pin, collection="systems", target=system.id)
        assert not os.path.exists(cover)

    def test_the_freed_name_can_be_used_again(self, client, admin_headers):
        old = make_game_system(name="Retired Line")
        successor = make_game_system(name="Retired Line (family--line)")

        assert client.delete(f"/api/systems/{old.id}", headers=admin_headers).status_code == 200
        resp = client.patch(
            f"/api/systems/{successor.id}", json={"name": "Retired Line"}, headers=admin_headers
        )
        assert resp.status_code == 200

    def test_a_variant_in_another_system_stands_on_its_own(self, client, admin_headers):
        system = make_game_system()
        parent = make_book(system.id, is_missing=True)
        other = make_game_system()
        child = make_book(other.id, variant_parent_id=parent.id, variant_kind="scan")

        resp = client.delete(f"/api/systems/{system.id}", headers=admin_headers)

        assert resp.status_code == 200
        db = SessionLocal()
        try:
            row = db.query(Book).filter_by(id=child.id).one()
            assert row.variant_parent_id is None and row.variant_kind == ""
        finally:
            db.close()

    def test_unlinks_the_codex_record(self, client, admin_headers, monkeypatch):
        from backend.routers.systems import delete as delete_module

        pushed = []
        monkeypatch.setattr(
            delete_module.codex_collection,
            "push_link_changes",
            lambda db, kind, before: pushed.append((kind, before)),
        )
        system = make_game_system(codex_id="codex-123")

        client.delete(f"/api/systems/{system.id}", headers=admin_headers)

        assert pushed == [("system", {system.id: "codex-123"})]


class TestDeleteRefused:
    def test_a_system_with_books(self, client, admin_headers):
        system = make_game_system(name="Still Full")
        make_book(system.id)
        make_book(system.id)

        resp = client.delete(f"/api/systems/{system.id}", headers=admin_headers)

        assert resp.status_code == 409
        assert "still holds books" in resp.json()["detail"]
        assert _exists(GameSystem, id=system.id)

    def test_a_system_whose_only_book_the_gm_cannot_see(self, client, gm_headers):
        """Counting only visible books would let a GM delete admin-only ones unseen."""
        system = make_game_system()
        make_book(system.id, access_level="admin")

        resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)

        assert resp.status_code == 409
        assert _exists(GameSystem, id=system.id)

    def test_a_missing_book_the_gm_cannot_see(self, client, gm_headers, admin_headers):
        """Its row would go with the system, and its access level with it: a file
        that came back would start afresh, open to everyone."""
        system = make_game_system()
        book = make_book(system.id, access_level="admin", is_missing=True)
        assert client.get(f"/api/books/{book.id}", headers=gm_headers).status_code == 404

        resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)

        assert resp.status_code == 409
        assert _exists(GameSystem, id=system.id) and _exists(Book, id=book.id)

        resp = client.delete(f"/api/systems/{system.id}", headers=admin_headers)

        assert resp.status_code == 200
        assert not _exists(Book, id=book.id)

    def test_a_missing_book_the_gm_can_see_goes_with_it(self, client, gm_headers):
        system = make_game_system()
        book = make_book(system.id, is_missing=True)

        resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)

        assert resp.status_code == 200
        assert not _exists(Book, id=book.id)

    def test_the_reason_counts_nothing_the_gm_cannot_see(
        self, client, gm_headers, admin_id
    ):
        system = make_game_system(name="Hidden Shelf")
        for _ in range(3):
            make_book(system.id, access_level="admin")
        resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)
        assert resp.status_code == 409
        assert not any(ch.isdigit() for ch in resp.json()["detail"])

        other = make_game_system(name="Played Shelf")
        make_campaign(admin_id, system_id=other.id)
        make_campaign(admin_id, system_id=other.id)
        resp = client.delete(f"/api/systems/{other.id}", headers=gm_headers)
        assert resp.status_code == 409
        assert not any(ch.isdigit() for ch in resp.json()["detail"])

    def test_a_restricted_system_is_an_admins_to_delete(self, client, gm_headers, admin_headers):
        """Its level goes with it, and a folder that comes back would be open."""
        system = make_game_system(access_level="gm")

        resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)

        assert resp.status_code == 409
        assert "only an admin" in resp.json()["detail"]
        assert client.delete(f"/api/systems/{system.id}", headers=admin_headers).status_code == 200

    def test_missing_books_with_their_own_settings_are_an_admins_to_let_go(
        self, client, gm_headers, admin_headers
    ):
        for marks in ({"access_level": "gm"}, {"is_explicit": True}):
            system = make_game_system()
            book = make_book(system.id, is_missing=True, **marks)

            resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)

            assert resp.status_code == 409, marks
            assert _exists(Book, id=book.id)
            assert (
                client.delete(f"/api/systems/{system.id}", headers=admin_headers).status_code
                == 200
            )

    def test_an_explicit_system_hidden_from_the_editor_is_unknown(self, client, gm_headers, gm_id):
        system = make_game_system(is_explicit=True)
        db = SessionLocal()
        try:
            user = db.query(User).filter_by(id=gm_id).one()
            before = user.allow_explicit
            user.allow_explicit = False
            db.commit()
        finally:
            db.close()
        try:
            resp = client.delete(f"/api/systems/{system.id}", headers=gm_headers)
            assert resp.status_code == 404
            assert _exists(GameSystem, id=system.id)
        finally:
            db = SessionLocal()
            try:
                db.query(User).filter_by(id=gm_id).one().allow_explicit = before
                db.commit()
            finally:
                db.close()

    def test_a_shelf_holding_only_linked_books(self, client, gm_headers):
        """The links would cascade away with it."""
        from backend.models import BookSystemLink

        home = make_game_system()
        shelf = make_game_system(name="Linked Shelf")
        book = make_book(home.id)
        _add(BookSystemLink(book_id=book.id, game_system_id=shelf.id))

        resp = client.delete(f"/api/systems/{shelf.id}", headers=gm_headers)

        assert resp.status_code == 409
        assert "still holds books" in resp.json()["detail"]
        assert _exists(GameSystem, id=shelf.id)
        assert _exists(BookSystemLink, book_id=book.id, game_system_id=shelf.id)

    def test_a_link_to_a_book_the_gm_cannot_see_still_refuses(self, client, gm_headers):
        from backend.models import BookSystemLink

        home = make_game_system()
        shelf = make_game_system(name="Quiet Shelf")
        book = make_book(home.id, access_level="admin")
        _add(BookSystemLink(book_id=book.id, game_system_id=shelf.id))

        resp = client.delete(f"/api/systems/{shelf.id}", headers=gm_headers)

        assert resp.status_code == 409
        assert not any(ch.isdigit() for ch in resp.json()["detail"])
        assert _exists(BookSystemLink, book_id=book.id, game_system_id=shelf.id)

    def test_a_link_to_its_own_missing_book_does_not_keep_it(self, client, admin_headers):
        from backend.models import BookSystemLink

        system = make_game_system()
        book = make_book(system.id, is_missing=True)
        _add(BookSystemLink(book_id=book.id, game_system_id=system.id))

        resp = client.delete(f"/api/systems/{system.id}", headers=admin_headers)

        assert resp.status_code == 200, resp.text
        assert not _exists(GameSystem, id=system.id)

    def test_a_container_with_systems_inside(self, client, admin_headers):
        container = make_game_system(container_kind="family")
        make_game_system(parent_id=container.id)

        resp = client.delete(f"/api/systems/{container.id}", headers=admin_headers)

        assert resp.status_code == 409
        assert "holds other systems" in resp.json()["detail"]
        assert _exists(GameSystem, id=container.id)

    def test_a_system_a_campaign_is_played_in(self, client, admin_headers, admin_id):
        system = make_game_system()
        make_campaign(admin_id, system_id=system.id)

        resp = client.delete(f"/api/systems/{system.id}", headers=admin_headers)

        assert resp.status_code == 409
        assert "Campaigns are played in" in resp.json()["detail"]
        assert _exists(GameSystem, id=system.id)

    def test_a_player(self, client, player_headers):
        system = make_game_system()

        resp = client.delete(f"/api/systems/{system.id}", headers=player_headers)

        assert resp.status_code == 403
        assert _exists(GameSystem, id=system.id)

    def test_an_unknown_system(self, client, admin_headers):
        resp = client.delete("/api/systems/no-such-system", headers=admin_headers)
        assert resp.status_code == 404

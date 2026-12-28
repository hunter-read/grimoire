"""The wiki's trash: deleted pages, kept so they can be restored (issue #1091).

Deleting a page moves it to the trash whole, and restoring puts it back as it
was: its id, place in the tree, sharing, links and pins. The trash follows the
wiki's rules - a page is listed to whoever could read it, restored or deleted
for good by whoever could delete it - and empties itself after TRASH_DAYS.
"""

import datetime
import uuid

import pytest

from backend.config import SessionLocal
from backend.models import WikiPageRevision, WikiPageShare, WikiTrashedPage
from backend.models.wiki_maps import WikiMapPin
from backend.services.campaigns import wiki_history
from backend.tests.conftest import make_map


def uid():
    return uuid.uuid4().hex[:8]


@pytest.fixture()
def cid(client, gm_headers, player_headers, player_id):
    c = client.post(
        "/api/campaigns",
        json={"name": f"Trash {uid()}", "is_gm_campaign": True},
        headers=gm_headers,
    ).json()
    client.post(f"/api/campaigns/{c['id']}/invite", json={"user_id": player_id}, headers=gm_headers)
    client.patch(
        f"/api/campaigns/{c['id']}/members/{player_id}",
        json={"status": "accepted"},
        headers=player_headers,
    )
    return c["id"]


def _create(client, headers, cid, **kwargs):
    kwargs.setdefault("title", f"Page {uid()}")
    resp = client.post(f"/api/campaigns/{cid}/wiki", json=kwargs, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _get(client, headers, cid, pid):
    return client.get(f"/api/campaigns/{cid}/wiki/{pid}", headers=headers)


def _delete(client, headers, cid, pid):
    resp = client.delete(f"/api/campaigns/{cid}/wiki/{pid}", headers=headers)
    assert resp.status_code == 204, resp.text


def _trash(client, headers, cid):
    resp = client.get(f"/api/campaigns/{cid}/wiki/trash", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _restore(client, headers, cid, pid):
    return client.post(f"/api/campaigns/{cid}/wiki/trash/{pid}/restore", headers=headers)


def _purge(client, headers, cid, pid):
    return client.delete(f"/api/campaigns/{cid}/wiki/trash/{pid}", headers=headers)


def _make_user(client, admin_headers):
    name = f"trash{uid()}"
    user = client.post(
        "/api/users",
        json={"username": name, "password": "trashpass1234", "role": "player"},
        headers=admin_headers,
    ).json()
    token = client.post("/api/auth/login", json={"username": name, "password": "trashpass1234"})
    return user, {"Authorization": f"Bearer {token.json()['token']}"}


def _join(client, gm_headers, cid, user_id, headers):
    client.post(f"/api/campaigns/{cid}/invite", json={"user_id": user_id}, headers=gm_headers)
    client.patch(
        f"/api/campaigns/{cid}/members/{user_id}", json={"status": "accepted"}, headers=headers
    )


class TestDeleting:
    def test_a_deleted_page_goes_to_the_trash(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, title="Lost notes", body="Precious")
        _delete(client, gm_headers, cid, page["id"])
        assert _get(client, gm_headers, cid, page["id"]).status_code == 404
        [item] = _trash(client, gm_headers, cid)
        assert item["id"] == page["id"]
        assert item["title"] == "Lost notes"
        assert item["can_restore"] is True and item["can_purge"] is True
        assert item["deleted_by_name"] and item["created_by_name"]
        deleted = datetime.datetime.fromisoformat(item["deleted_at"])
        expires = datetime.datetime.fromisoformat(item["expires_at"])
        assert expires - deleted == datetime.timedelta(days=wiki_history.TRASH_DAYS)

    def test_the_trash_is_read_by_who_could_read_the_page(
        self, client, gm_headers, player_headers, cid
    ):
        private = _create(client, player_headers, cid, body="Mine", visibility="gm")
        public = _create(client, player_headers, cid, body="Ours", visibility="group")
        _delete(client, player_headers, cid, private["id"])
        _delete(client, player_headers, cid, public["id"])
        assert {i["id"] for i in _trash(client, player_headers, cid)} == {
            private["id"], public["id"]
        }
        [seen] = _trash(client, gm_headers, cid)
        assert seen["id"] == public["id"]
        # The GM reads it, but it was never theirs to delete.
        assert seen["can_restore"] is False and seen["can_purge"] is False
        assert _restore(client, gm_headers, cid, public["id"]).status_code == 403
        assert _purge(client, gm_headers, cid, public["id"]).status_code == 403
        assert _restore(client, gm_headers, cid, private["id"]).status_code == 404

    def test_whoever_deleted_a_page_may_restore_it(
        self, client, gm_headers, player_headers, cid
    ):
        # The GM may delete an empty page a player's link created.
        stub = _create(client, player_headers, cid, title=f"Stub {uid()}", visibility="group")
        _delete(client, gm_headers, cid, stub["id"])
        assert _restore(client, gm_headers, cid, stub["id"]).status_code == 200

    def test_deleting_a_restored_page_again_replaces_its_entry(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="Twice")
        _delete(client, gm_headers, cid, page["id"])
        assert _restore(client, gm_headers, cid, page["id"]).status_code == 200
        _delete(client, gm_headers, cid, page["id"])
        assert [i["id"] for i in _trash(client, gm_headers, cid)] == [page["id"]]

    def test_a_non_member_sees_no_trash(self, client, admin_headers, cid):
        _, outsider = _make_user(client, admin_headers)
        resp = client.get(f"/api/campaigns/{cid}/wiki/trash", headers=outsider)
        assert resp.status_code == 403
        assert _restore(client, outsider, cid, "anything").status_code == 403


class TestRestoring:
    def test_restore_puts_the_page_back_as_it_was(self, client, gm_headers, cid):
        parent = _create(client, gm_headers, cid, title=f"Places {uid()}")
        page = _create(
            client, gm_headers, cid, title="Waterdeep", body="City of splendors",
            parent_id=parent["id"], icon="castle", session_date="2026-03-04",
        )
        _delete(client, gm_headers, cid, page["id"])
        resp = _restore(client, gm_headers, cid, page["id"])
        assert resp.status_code == 200, resp.text
        got = _get(client, gm_headers, cid, page["id"]).json()
        assert got["title"] == "Waterdeep"
        assert got["body"] == "City of splendors"
        assert got["parent_id"] == parent["id"]
        assert got["icon"] == "castle"
        assert got["session_date"] == "2026-03-04"
        assert _trash(client, gm_headers, cid) == []

    def test_its_history_comes_back_with_it(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="Kept")
        _delete(client, gm_headers, cid, page["id"])
        _restore(client, gm_headers, cid, page["id"])
        history = client.get(f"/api/campaigns/{cid}/wiki/{page['id']}/history", headers=gm_headers)
        assert len(history.json()["revisions"]) == 1

    def test_a_page_whose_parent_is_gone_comes_back_at_the_top(self, client, gm_headers, cid):
        parent = _create(client, gm_headers, cid)
        page = _create(client, gm_headers, cid, parent_id=parent["id"])
        _delete(client, gm_headers, cid, page["id"])
        _delete(client, gm_headers, cid, parent["id"])
        _restore(client, gm_headers, cid, page["id"])
        assert _get(client, gm_headers, cid, page["id"]).json()["parent_id"] is None

    def test_under_a_parent_the_restorer_cannot_write_it_comes_back_at_the_top(
        self, client, gm_headers, player_headers, cid
    ):
        parent = _create(client, gm_headers, cid, visibility="group")
        page = _create(client, player_headers, cid, visibility="group", parent_id=parent["id"])
        _delete(client, player_headers, cid, page["id"])
        client.patch(
            f"/api/campaigns/{cid}/wiki/{parent['id']}", json={"visibility": "gm"},
            headers=gm_headers,
        )
        _restore(client, player_headers, cid, page["id"])
        assert _get(client, player_headers, cid, page["id"]).json()["parent_id"] is None

    def test_a_title_taken_since_gets_its_own_slug(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, title="Duplicate")
        _delete(client, gm_headers, cid, page["id"])
        taken = _create(client, gm_headers, cid, title="Duplicate")
        restored = _restore(client, gm_headers, cid, page["id"]).json()
        assert restored["title"] == "Duplicate"
        assert restored["slug"] != taken["slug"]

    def test_sharing_comes_back(self, client, gm_headers, player_headers, player_id, cid):
        page = _create(
            client, gm_headers, cid, visibility="members", shared_user_ids=[player_id],
            shared_write_user_ids=[player_id],
        )
        _delete(client, gm_headers, cid, page["id"])
        assert [i["id"] for i in _trash(client, player_headers, cid)] == [page["id"]]
        _restore(client, gm_headers, cid, page["id"])
        got = _get(client, gm_headers, cid, page["id"]).json()
        assert got["shared_user_ids"] == [player_id]
        assert got["shared_write_user_ids"] == [player_id]
        assert _get(client, player_headers, cid, page["id"]).status_code == 200

    def test_links_to_it_work_again(self, client, gm_headers, cid):
        target = _create(client, gm_headers, cid, title="Neverwinter", body="")
        _create(client, gm_headers, cid, title="Travel", body="Go to [[Neverwinter]].")
        pinned = _create(
            client, gm_headers, cid, title="Pinned",
            body=f"See [[Neverwinter:id-{target['id']}]].",
        )
        # Give the target text, so the GM's delete isn't of an empty stub.
        client.patch(
            f"/api/campaigns/{cid}/wiki/{target['id']}", json={"body": "Jewel of the North"},
            headers=gm_headers,
        )
        _delete(client, gm_headers, cid, target["id"])
        _restore(client, gm_headers, cid, target["id"])
        backlinks = _get(client, gm_headers, cid, target["id"]).json()["backlinks"]
        assert {b["title"] for b in backlinks} == {"Travel", "Pinned"}
        assert pinned["id"] in {b["id"] for b in backlinks}

    def test_a_restore_needs_an_open_campaign(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="Archive me")
        _delete(client, gm_headers, cid, page["id"])
        client.put(f"/api/campaigns/{cid}/archive", json={"archived": True}, headers=gm_headers)
        assert _restore(client, gm_headers, cid, page["id"]).status_code == 409
        assert _purge(client, gm_headers, cid, page["id"]).status_code == 409

    def test_unknown_page(self, client, gm_headers, cid):
        assert _restore(client, gm_headers, cid, "nope").status_code == 404
        assert _purge(client, gm_headers, cid, "nope").status_code == 404


class TestPins:
    @pytest.fixture()
    def map_id(self, client, gm_headers, cid):
        m = make_map()
        resp = client.post(
            f"/api/campaigns/{cid}/resources",
            json={"resource_type": "map", "resource_id": m.id, "visibility": "public"},
            headers=gm_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        return m.id

    def _pin(self, client, headers, cid, map_page, **kwargs):
        kwargs.setdefault("x", 0.5)
        kwargs.setdefault("y", 0.5)
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/{map_page}/pins", json=kwargs, headers=headers
        )
        assert resp.status_code == 201, resp.text
        return resp.json()

    def _pins(self, client, headers, cid, map_page):
        return _get(client, headers, cid, map_page).json()["pins"]

    def test_a_map_pages_pins_come_back(self, client, gm_headers, cid, map_id):
        town = _create(client, gm_headers, cid, title="Town", body="x", visibility="group")
        atlas = _create(
            client, gm_headers, cid, title="Atlas", page_type="map", map_id=map_id,
            visibility="group",
        )
        self._pin(client, gm_headers, cid, atlas["id"], label="Town", target_page_id=town["id"])
        self._pin(client, gm_headers, cid, atlas["id"], label="Loose")
        _delete(client, gm_headers, cid, atlas["id"])
        _restore(client, gm_headers, cid, atlas["id"])
        pins = self._pins(client, gm_headers, cid, atlas["id"])
        assert {p["label"] for p in pins} == {"Town", "Loose"}

    def test_a_pin_whose_target_has_gone_stays_gone(self, client, gm_headers, cid, map_id):
        town = _create(client, gm_headers, cid, title="Gone town", body="x", visibility="gm")
        atlas = _create(
            client, gm_headers, cid, title="Atlas", page_type="map", map_id=map_id,
            visibility="group",
        )
        self._pin(client, gm_headers, cid, atlas["id"], label="Gone", target_page_id=town["id"])
        _delete(client, gm_headers, cid, atlas["id"])
        _delete(client, gm_headers, cid, town["id"])
        _restore(client, gm_headers, cid, atlas["id"])
        assert self._pins(client, gm_headers, cid, atlas["id"]) == []

    def test_a_pin_the_delete_unlinked_is_linked_again(self, client, gm_headers, cid, map_id):
        atlas = _create(
            client, gm_headers, cid, title="Atlas", page_type="map", map_id=map_id,
            visibility="group",
        )
        town = _create(client, gm_headers, cid, title="Public town", body="x", visibility="group")
        self._pin(client, gm_headers, cid, atlas["id"], label="Here", target_page_id=town["id"])
        _delete(client, gm_headers, cid, town["id"])
        [unlinked] = self._pins(client, gm_headers, cid, atlas["id"])
        assert unlinked["target_page_id"] is None
        _restore(client, gm_headers, cid, town["id"])
        [pin] = self._pins(client, gm_headers, cid, atlas["id"])
        assert pin["target_page_id"] == town["id"]
        backlinks = _get(client, gm_headers, cid, town["id"]).json()["backlinks"]
        assert [b["id"] for b in backlinks] == [atlas["id"]]

    def test_a_pin_the_delete_removed_comes_back(
        self, client, gm_headers, player_headers, cid, map_id
    ):
        atlas = _create(
            client, gm_headers, cid, title="Atlas", page_type="map", map_id=map_id,
            visibility="group",
        )
        hideout = _create(client, player_headers, cid, title="Hideout", body="x", visibility="gm")
        pin = self._pin(
            client, player_headers, cid, atlas["id"], label="Secret", target_page_id=hideout["id"]
        )
        _delete(client, player_headers, cid, hideout["id"])
        db = SessionLocal()
        try:
            assert db.get(WikiMapPin, pin["id"]) is None
        finally:
            db.close()
        _restore(client, player_headers, cid, hideout["id"])
        [back] = self._pins(client, player_headers, cid, atlas["id"])
        assert back["id"] == pin["id"] and back["target_page_id"] == hideout["id"]
        # Still hidden from the GM, who cannot read the page it links.
        assert self._pins(client, gm_headers, cid, atlas["id"]) == []


class TestPurging:
    def test_delete_forever(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="Bye")
        _delete(client, gm_headers, cid, page["id"])
        assert _purge(client, gm_headers, cid, page["id"]).status_code == 204
        assert _trash(client, gm_headers, cid) == []
        db = SessionLocal()
        try:
            assert db.query(WikiPageRevision).filter_by(page_id=page["id"]).count() == 0
        finally:
            db.close()

    def test_a_page_past_its_time_is_gone_before_it_is_purged(self, client, gm_headers, cid):
        old = _create(client, gm_headers, cid, body="Old")
        new = _create(client, gm_headers, cid, body="New")
        _delete(client, gm_headers, cid, old["id"])
        _delete(client, gm_headers, cid, new["id"])
        db = SessionLocal()
        try:
            row = db.get(WikiTrashedPage, old["id"])
            row.deleted_at = row.deleted_at - datetime.timedelta(days=wiki_history.TRASH_DAYS + 1)
            db.commit()
        finally:
            db.close()
        assert [i["id"] for i in _trash(client, gm_headers, cid)] == [new["id"]]
        assert _restore(client, gm_headers, cid, old["id"]).status_code == 404
        assert _purge(client, gm_headers, cid, old["id"]).status_code == 404
        db = SessionLocal()
        try:
            # Reading it purged nothing; the daily pass does, and only that one.
            assert db.get(WikiTrashedPage, old["id"]) is not None
            assert db.query(WikiPageRevision).filter_by(page_id=old["id"]).count() == 1
            assert wiki_history.purge_expired_trash(db) >= 1
            assert db.get(WikiTrashedPage, old["id"]) is None
            assert db.query(WikiPageRevision).filter_by(page_id=old["id"]).count() == 0
            assert db.get(WikiTrashedPage, new["id"]) is not None
            assert wiki_history.purge_expired_trash(db) == 0
        finally:
            db.close()


class TestAccountDeletion:
    def test_private_trash_and_drafts_go_with_their_author(
        self, client, gm_headers, admin_headers, cid
    ):
        user, headers = _make_user(client, admin_headers)
        _join(client, gm_headers, cid, user["id"], headers)
        private = _create(client, headers, cid, body="Only mine", visibility="gm")
        public = _create(client, headers, cid, body="For all", visibility="group")
        shared = _create(client, headers, cid, body="Draft", visibility="gm")
        client.patch(
            f"/api/campaigns/{cid}/wiki/{shared['id']}",
            json={"body": "Published", "visibility": "group"},
            headers=headers,
        )
        _delete(client, headers, cid, private["id"])
        _delete(client, headers, cid, public["id"])
        assert client.delete(f"/api/users/{user['id']}", headers=admin_headers).status_code == 204
        db = SessionLocal()
        try:
            assert db.get(WikiTrashedPage, private["id"]) is None
            kept = db.get(WikiTrashedPage, public["id"])
            assert kept is not None and kept.created_by_id is None and kept.deleted_by_id is None
            drafts = db.query(WikiPageRevision).filter_by(page_id=shared["id"]).all()
            assert [r.visibility for r in drafts] == ["group"]
            assert drafts[0].edited_by_id is None
        finally:
            db.close()

    def test_drafts_of_a_trashed_page_go_with_their_author(
        self, client, gm_headers, admin_headers, cid
    ):
        user, headers = _make_user(client, admin_headers)
        _join(client, gm_headers, cid, user["id"], headers)
        page = _create(client, headers, cid, body="Draft", visibility="gm")
        client.patch(
            f"/api/campaigns/{cid}/wiki/{page['id']}",
            json={"body": "Published", "visibility": "group"},
            headers=headers,
        )
        _delete(client, headers, cid, page["id"])
        client.delete(f"/api/users/{user['id']}", headers=admin_headers)
        db = SessionLocal()
        try:
            assert db.get(WikiTrashedPage, page["id"]) is not None
            kept = db.query(WikiPageRevision).filter_by(page_id=page["id"]).all()
            assert [r.visibility for r in kept] == ["group"]
        finally:
            db.close()

    def test_a_merge_moves_shares_and_pins_in_the_trash(self, client, gm_headers, cid):
        from backend.services.campaigns.wiki_pages import reassign_trashed_pages

        page = _create(client, gm_headers, cid, body="x")
        _delete(client, gm_headers, cid, page["id"])
        db = SessionLocal()
        try:
            row = db.get(WikiTrashedPage, page["id"])
            row.shares = [
                {"user_id": "src", "can_write": True},
                {"user_id": "tgt", "can_write": False},
                {"user_id": "other", "can_write": False},
            ]
            row.pins = [{"id": "pin1", "created_by_id": "src"}, {"id": "pin2"}]
            row.inbound_pins = [{"id": "pin3", "created_by_id": "other"}]
            reassign_trashed_pages(db, "src", "tgt")
            assert row.shares == [
                {"user_id": "tgt", "can_write": True},
                {"user_id": "other", "can_write": False},
            ]
            assert row.pins == [{"id": "pin1", "created_by_id": "tgt"}, {"id": "pin2"}]
            assert row.inbound_pins == [{"id": "pin3", "created_by_id": "other"}]
            db.rollback()
        finally:
            db.close()

    def test_a_restored_page_drops_shares_with_users_since_deleted(
        self, client, gm_headers, admin_headers, cid
    ):
        user, headers = _make_user(client, admin_headers)
        _join(client, gm_headers, cid, user["id"], headers)
        page = _create(
            client, gm_headers, cid, body="x", visibility="members", shared_user_ids=[user["id"]]
        )
        _delete(client, gm_headers, cid, page["id"])
        client.delete(f"/api/users/{user['id']}", headers=admin_headers)
        assert _restore(client, gm_headers, cid, page["id"]).status_code == 200
        db = SessionLocal()
        try:
            assert db.query(WikiPageShare).filter_by(page_id=page["id"]).count() == 0
        finally:
            db.close()

"""Who may delete a wiki page, and change who sees it.

The author may, while they are still in the campaign. The campaign owner
stands in for an author whose account is gone, and may delete an empty page
someone else's `[[link]]` created. A page nobody else can read goes with its
author's account.
"""

import uuid

import pytest

from backend.config import SessionLocal
from backend.models import WikiPage, WikiPageLink


def uid():
    return uuid.uuid4().hex[:8]


def _set_guest_access(client, admin_headers, enabled: bool):
    resp = client.patch(
        "/api/settings", json={"guest_access_enabled": enabled}, headers=admin_headers
    )
    assert resp.status_code == 200, resp.text


@pytest.fixture()
def cid(client, gm_headers, player_headers, player_id):
    c = client.post(
        "/api/campaigns",
        json={"name": f"Deletes {uid()}", "is_gm_campaign": True},
        headers=gm_headers,
    ).json()
    client.post(f"/api/campaigns/{c['id']}/invite", json={"user_id": player_id}, headers=gm_headers)
    client.patch(
        f"/api/campaigns/{c['id']}/members/{player_id}",
        json={"status": "accepted"},
        headers=player_headers,
    )
    return c["id"]


@pytest.fixture()
def guest(client, gm_headers, admin_headers, cid):
    """A guest in `cid`: (member id, user id, headers)."""
    was = client.get("/api/settings", headers=admin_headers).json()["guest_access_enabled"]
    _set_guest_access(client, admin_headers, True)
    created = client.post(
        f"/api/campaigns/{cid}/guests", json={"nickname": f"G{uid()}"}, headers=gm_headers
    ).json()
    login = client.post("/api/auth/guest-login", json={"code": created["guest_code"]})
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    yield created["id"], created["user_id"], headers
    _set_guest_access(client, admin_headers, was)


def _create(client, headers, cid, **kwargs):
    resp = client.post(f"/api/campaigns/{cid}/wiki", json=kwargs, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _page(pid):
    db = SessionLocal()
    try:
        return db.query(WikiPage).filter_by(id=pid).first()
    finally:
        db.close()


class TestRemovedMember:
    def test_a_removed_member_cannot_delete_their_page(
        self, client, gm_headers, player_headers, player_id, cid
    ):
        page = _create(
            client, player_headers, cid, title="Party log", body="shared", visibility="group"
        )
        removed = client.delete(f"/api/campaigns/{cid}/members/{player_id}", headers=gm_headers)
        assert removed.status_code == 204, removed.text

        url = f"/api/campaigns/{cid}/wiki/{page['id']}"
        assert client.get(url, headers=player_headers).status_code == 403
        assert client.delete(url, headers=player_headers).status_code == 403
        assert client.get(url, headers=gm_headers).status_code == 200


class TestAuthorGone:
    def test_the_owner_can_delete_a_removed_guests_page(
        self, client, gm_headers, cid, guest
    ):
        member_id, user_id, headers = guest
        page = _create(client, headers, cid, title="Guest recap", body="hi", visibility="group")
        assert client.delete(
            f"/api/campaigns/{cid}/guests/{member_id}", headers=gm_headers
        ).status_code == 204
        assert _page(page["id"]).created_by_id is None

        got = client.get(f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers).json()
        assert got["can_delete"] is True
        listed = client.get(f"/api/campaigns/{cid}/wiki", headers=gm_headers).json()
        assert next(p for p in listed if p["id"] == page["id"])["can_delete"] is True
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers
        ).status_code == 204
        assert _page(page["id"]) is None

    def test_the_owner_can_change_who_sees_it_and_keeps_it(
        self, client, gm_headers, gm_id, player_headers, cid, guest
    ):
        member_id, _, headers = guest
        page = _create(client, headers, cid, title="Guest recap", body="hi", visibility="group")
        client.delete(f"/api/campaigns/{cid}/guests/{member_id}", headers=gm_headers)

        url = f"/api/campaigns/{cid}/wiki/{page['id']}"
        got = client.get(url, headers=gm_headers).json()
        assert got["can_classify"] is True and got["is_mine"] is False
        listed = client.get(f"/api/campaigns/{cid}/wiki", headers=gm_headers).json()
        assert next(p for p in listed if p["id"] == page["id"])["can_classify"] is True

        resp = client.patch(url, json={"visibility": "gm"}, headers=gm_headers)
        assert resp.status_code == 200, resp.text
        stored = _page(page["id"])
        assert stored.visibility == "gm" and stored.created_by_id == gm_id
        # Theirs now, so they can still read and change it.
        assert client.get(url, headers=gm_headers).status_code == 200
        assert client.patch(url, json={"visibility": "group"}, headers=gm_headers).status_code == 200

    def test_sharing_it_makes_the_owner_its_author(
        self, client, gm_headers, gm_id, player_id, cid, guest
    ):
        member_id, _, headers = guest
        page = _create(client, headers, cid, title="Guest recap", body="hi", visibility="group")
        client.delete(f"/api/campaigns/{cid}/guests/{member_id}", headers=gm_headers)
        url = f"/api/campaigns/{cid}/wiki/{page['id']}"
        # Opening the page to the GM's choice of readers first needs `members`.
        resp = client.patch(
            url, json={"visibility": "members", "shared_user_ids": [player_id]},
            headers=gm_headers,
        )
        assert resp.status_code == 200, resp.text
        assert _page(page["id"]).created_by_id == gm_id
        assert client.get(url, headers=gm_headers).json()["shared_user_ids"] == [player_id]

    def test_an_authorless_page_the_owner_only_reads_or_cannot_read(
        self, client, admin_headers, gm_headers, gm_id, player_id, cid
    ):
        name = f"sharer{uid()}"
        user = client.post(
            "/api/users", json={"username": name, "password": "sharerpass123", "role": "player"},
            headers=admin_headers,
        ).json()
        token = client.post(
            "/api/auth/login", json={"username": name, "password": "sharerpass123"}
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        client.post(f"/api/campaigns/{cid}/invite", json={"user_id": user["id"]}, headers=gm_headers)
        client.patch(
            f"/api/campaigns/{cid}/members/{user['id']}", json={"status": "accepted"},
            headers=headers,
        )
        read_only = _create(
            client, headers, cid, title="For the GM", body="x", visibility="members",
            shared_user_ids=[gm_id],
        )
        not_theirs = _create(
            client, headers, cid, title="For the player", body="x", visibility="members",
            shared_user_ids=[player_id],
        )
        assert client.delete(f"/api/users/{user['id']}", headers=admin_headers).status_code == 204

        # Shared read-only with the GM: they may delete it but not reclassify it.
        url = f"/api/campaigns/{cid}/wiki/{read_only['id']}"
        got = client.get(url, headers=gm_headers).json()
        assert got["can_edit"] is False and got["can_classify"] is False
        listed = client.get(f"/api/campaigns/{cid}/wiki", headers=gm_headers).json()
        assert next(p for p in listed if p["id"] == read_only["id"])["can_classify"] is False
        assert client.patch(url, json={"visibility": "gm"}, headers=gm_headers).status_code == 403
        # Shared only with the player: the GM can't reach it to delete it.
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{not_theirs['id']}", headers=gm_headers
        ).status_code == 403
        assert _page(not_theirs["id"]) is not None
        assert client.delete(url, headers=gm_headers).status_code == 204

    def test_a_removed_guests_private_pages_go_with_them(
        self, client, gm_headers, player_headers, player_id, cid, guest
    ):
        member_id, _, headers = guest
        private = _create(
            client, headers, cid, title="Guest private", body="[[Guest stub]]", visibility="gm"
        )
        unshared = _create(
            client, headers, cid, title="Guest unshared", body="x", visibility="members"
        )
        shared = _create(
            client, headers, cid, title="Guest shared", body="x", visibility="members",
            shared_user_ids=[player_id],
        )
        public = _create(client, headers, cid, title="Guest public", body="x", visibility="group")
        # Someone else's page under the private one, and a link to it.
        child = _create(
            client, player_headers, cid, title="Under it", body="[[Guest private]]",
            visibility="group", parent_id=None,
        )
        db = SessionLocal()
        try:
            row = db.query(WikiPage).filter_by(id=child["id"]).first()
            row.parent_id = private["id"]
            db.commit()
        finally:
            db.close()
        stub = next(
            p for p in client.get(f"/api/campaigns/{cid}/wiki", headers=headers).json()
            if p["title"] == "Guest stub"
        )

        assert client.delete(
            f"/api/campaigns/{cid}/guests/{member_id}", headers=gm_headers
        ).status_code == 204

        assert _page(private["id"]) is None
        assert _page(stub["id"]) is None
        assert _page(unshared["id"]) is None
        assert _page(shared["id"]) is not None and _page(shared["id"]).created_by_id is None
        assert _page(public["id"]) is not None
        assert _page(child["id"]).parent_id is None
        db = SessionLocal()
        try:
            assert db.query(WikiPageLink).filter_by(target_page_id=private["id"]).count() == 0
        finally:
            db.close()
        # The title is free again: a new page takes it rather than a "-2".
        again = _create(client, gm_headers, cid, title="Guest private", visibility="group")
        assert again["slug"] == "guest-private"

    def test_a_deleted_users_private_pages_go_with_them(
        self, client, admin_headers, gm_headers, cid
    ):
        name = f"leaver{uid()}"
        user = client.post(
            "/api/users", json={"username": name, "password": "leaverpass123", "role": "player"},
            headers=admin_headers,
        ).json()
        token = client.post(
            "/api/auth/login", json={"username": name, "password": "leaverpass123"}
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        client.post(f"/api/campaigns/{cid}/invite", json={"user_id": user["id"]}, headers=gm_headers)
        client.patch(
            f"/api/campaigns/{cid}/members/{user['id']}", json={"status": "accepted"},
            headers=headers,
        )
        private = _create(client, headers, cid, title="Diary", body="x", visibility="gm")
        public = _create(client, headers, cid, title="Recap", body="x", visibility="group")

        resp = client.delete(f"/api/users/{user['id']}", headers=admin_headers)
        assert resp.status_code in (200, 204), resp.text
        assert _page(private["id"]) is None
        assert _page(public["id"]).created_by_id is None

    def test_other_members_still_cannot(
        self, client, gm_headers, player_headers, cid, guest
    ):
        member_id, _, headers = guest
        page = _create(client, headers, cid, title="Guest recap", body="hi", visibility="group")
        client.delete(f"/api/campaigns/{cid}/guests/{member_id}", headers=gm_headers)

        url = f"/api/campaigns/{cid}/wiki/{page['id']}"
        assert client.delete(url, headers=player_headers).status_code == 403
        resp = client.patch(url, json={"visibility": "gm"}, headers=player_headers)
        assert resp.status_code == 403


class TestEmptyPages:
    def test_the_owner_can_delete_an_empty_page_a_link_created(
        self, client, gm_headers, player_headers, cid
    ):
        _create(client, player_headers, cid, title="Src", body="[[Nowhere]]", visibility="group")
        listed = client.get(f"/api/campaigns/{cid}/wiki", headers=gm_headers).json()
        stub = next(p for p in listed if p["title"] == "Nowhere")
        assert stub["can_delete"] is True
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{stub['id']}", headers=gm_headers
        ).status_code == 204

    @pytest.mark.parametrize(
        "extra",
        [{"icon": "skull"}, {"session_date": "2026-01-02"}],
    )
    def test_not_once_someone_has_set_it_up(
        self, client, gm_headers, player_headers, cid, extra
    ):
        page = _create(
            client, player_headers, cid, title="Set up", body="", visibility="group", **extra
        )
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers
        ).status_code == 403

    def test_not_a_category_page_or_one_inside_it(
        self, client, gm_headers, player_headers, cid
    ):
        parent = _create(client, player_headers, cid, title="My NPCs", body="", visibility="group")
        child = _create(
            client, player_headers, cid, title="Bob", body="", visibility="group",
            parent_id=parent["id"],
        )
        listed = {
            p["id"]: p for p in client.get(f"/api/campaigns/{cid}/wiki", headers=gm_headers).json()
        }
        assert listed[parent["id"]]["can_delete"] is False
        assert listed[child["id"]]["can_delete"] is False
        for page in (parent, child):
            got = client.get(f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers)
            assert got.json()["can_delete"] is False
            assert client.delete(
                f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers
            ).status_code == 403

    def test_not_once_it_has_text(self, client, gm_headers, player_headers, cid):
        page = _create(client, player_headers, cid, title="Mine", body="words", visibility="group")
        got = client.get(f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers).json()
        assert got["can_delete"] is False
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers
        ).status_code == 403

    def test_not_one_the_owner_cannot_see(self, client, gm_headers, player_headers, cid):
        page = _create(client, player_headers, cid, title="Private", body="", visibility="gm")
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{page['id']}", headers=gm_headers
        ).status_code == 403

    def test_other_members_cannot_delete_an_empty_page(
        self, client, gm_headers, player_headers, cid
    ):
        page = _create(client, gm_headers, cid, title="Blank", body="", visibility="group")
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{page['id']}", headers=player_headers
        ).status_code == 403

"""Autosaving a wiki page while it is being written (issue #1046)."""
import uuid

import pytest


@pytest.fixture()
def cid(client, gm_headers, player_headers, player_id):
    """A group campaign with an accepted player."""
    campaign_id = client.post(
        "/api/campaigns",
        json={"name": f"Autosave {uuid.uuid4().hex[:8]}", "is_gm_campaign": True},
        headers=gm_headers,
    ).json()["id"]
    client.post(
        f"/api/campaigns/{campaign_id}/invite", json={"user_id": player_id}, headers=gm_headers
    )
    client.patch(
        f"/api/campaigns/{campaign_id}/members/{player_id}",
        json={"status": "accepted"},
        headers=player_headers,
    )
    return campaign_id


def _create(client, headers, cid, **kwargs):
    resp = client.post(f"/api/campaigns/{cid}/wiki", json=kwargs, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def _patch(client, headers, cid, pid, **kwargs):
    return client.patch(f"/api/campaigns/{cid}/wiki/{pid}", json=kwargs, headers=headers)


def _body(client, headers, cid, pid):
    return client.get(f"/api/campaigns/{cid}/wiki/{pid}", headers=headers).json()["body"]


def _titles(client, headers, cid):
    pages = client.get(f"/api/campaigns/{cid}/wiki", headers=headers).json()
    return sorted(p["title"] for p in pages)


class TestLinkStubs:
    def test_an_autosave_creates_no_page_for_a_half_typed_link(self, client, gm_headers, cid):
        pid = _create(client, gm_headers, cid, title="Log", body="To [[Wat]]", autosave=True)
        assert _patch(
            client, gm_headers, cid, pid, body="To [[Water]]", autosave=True
        ).status_code == 200
        assert _titles(client, gm_headers, cid) == ["Log"]

        # Saving the finished text does.
        _patch(client, gm_headers, cid, pid, body="To [[Waterdeep]]")
        assert _titles(client, gm_headers, cid) == ["Log", "Waterdeep"]

    def test_an_autosave_still_links_pages_that_exist(self, client, gm_headers, cid):
        target = _create(client, gm_headers, cid, title="Waterdeep")
        pid = _create(client, gm_headers, cid, title="Log")
        _patch(client, gm_headers, cid, pid, body="To [[Waterdeep]]", autosave=True)
        page = client.get(f"/api/campaigns/{cid}/wiki/{target}", headers=gm_headers).json()
        assert [b["id"] for b in page["backlinks"]] == [pid]


class TestSharedPages:
    @pytest.mark.parametrize("visibility", ["group", "members"])
    def test_a_page_others_can_see_is_not_autosaved(self, client, gm_headers, cid, visibility):
        pid = _create(client, gm_headers, cid, title="Log", body="Old", visibility=visibility)
        resp = _patch(client, gm_headers, cid, pid, body="The king is", autosave=True)
        assert resp.status_code == 409
        assert _body(client, gm_headers, cid, pid) == "Old"

    def test_an_autosave_cannot_share_a_page(self, client, gm_headers, player_headers, cid):
        pid = _create(
            client, gm_headers, cid, title="Log", visibility="group", autosave=True
        )
        assert _titles(client, player_headers, cid) == []
        resp = _patch(client, gm_headers, cid, pid, body="x", visibility="group", autosave=True)
        assert resp.status_code == 409
        assert _titles(client, player_headers, cid) == []

    def test_a_personal_campaign_page_always_is(self, client, gm_headers):
        own = client.post(
            "/api/campaigns", json={"name": "Solo", "is_gm_campaign": False}, headers=gm_headers
        ).json()["id"]
        pid = _create(client, gm_headers, own, title="Log", visibility="group")
        assert _patch(client, gm_headers, own, pid, body="New", autosave=True).status_code == 200


class TestBaseBody:
    def test_refuses_to_replace_text_written_since(self, client, gm_headers, cid):
        pid = _create(client, gm_headers, cid, title="Log", body="One")
        assert _patch(client, gm_headers, cid, pid, body="Two", base_body="One").status_code == 200
        resp = _patch(client, gm_headers, cid, pid, title="New", body="Three", base_body="One")
        assert resp.status_code == 412
        assert _body(client, gm_headers, cid, pid) == "Two"

    def test_a_players_own_pipes_do_not_read_as_a_change(self, client, player_headers, cid):
        pid = _create(client, player_headers, cid, title="Log", body="a ||b|| c")
        for base, body in (("a ||b|| c", "a ||b|| d"), ("a ||b|| d", "e")):
            resp = _patch(
                client, player_headers, cid, pid, body=body, base_body=base, autosave=True
            )
            assert resp.status_code == 200, resp.text

    def test_hidden_secrets_do_not_read_as_a_change(self, client, gm_headers, player_headers, cid):
        pid = _create(
            client, gm_headers, cid, title="Inn", body="Cozy. ||Cursed.|| Warm.", visibility="group"
        )
        seen = _body(client, player_headers, cid, pid)
        assert "Cursed" not in seen
        resp = _patch(client, player_headers, cid, pid, body=f"{seen} Loud.", base_body=seen)
        assert resp.status_code == 200, resp.text
        assert "||Cursed.||" in _body(client, gm_headers, cid, pid)

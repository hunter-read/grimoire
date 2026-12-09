"""Which pages a `[[link]]` creates and links, by who can read it.

A link written inside a GM's ||secret|| is read by the GM alone, so the page it
creates and the backlink it adds are the GM's alone too. And one save creates a
bounded number of new pages, however many links it holds.
"""

import uuid

import pytest

from backend.config import SessionLocal
from backend.models import WikiPage
from backend.routers.campaigns._wiki_helpers import MAX_NEW_PAGES_PER_SAVE


def uid():
    return uuid.uuid4().hex[:8]


@pytest.fixture()
def cid(client, gm_headers, player_headers, player_id):
    """A GM campaign with the player as an accepted member."""
    c = client.post(
        "/api/campaigns",
        json={"name": f"Readers {uid()}", "is_gm_campaign": True},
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
    resp = client.post(f"/api/campaigns/{cid}/wiki", json=kwargs, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _patch(client, headers, cid, pid, **kwargs):
    resp = client.patch(f"/api/campaigns/{cid}/wiki/{pid}", json=kwargs, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _get(client, headers, cid, pid):
    resp = client.get(f"/api/campaigns/{cid}/wiki/{pid}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _titles(client, headers, cid, path="wiki"):
    resp = client.get(f"/api/campaigns/{cid}/{path}", headers=headers)
    assert resp.status_code == 200, resp.text
    return {p["title"] for p in resp.json()}


def _pages_by_title(cid):
    db = SessionLocal()
    try:
        return {p.title: p for p in db.query(WikiPage).filter_by(campaign_id=cid).all()}
    finally:
        db.close()


class TestLinksInsideSecrets:
    BODY = (
        "public text ||The traitor is [[Lord Vex the Betrayer]] and the phylactery"
        " is under [[Old Mill]]|| tail"
    )

    def test_a_secret_link_makes_no_page_the_players_can_see(
        self, client, gm_headers, player_headers, cid
    ):
        before_list = _titles(client, player_headers, cid)
        before_titles = _titles(client, player_headers, cid, "wiki/titles")
        _create(client, gm_headers, cid, title="Group A", body=self.BODY, visibility="group")

        assert _titles(client, player_headers, cid) == before_list | {"Group A"}
        assert _titles(client, player_headers, cid, "wiki/titles") == before_titles | {"Group A"}
        export = client.get(f"/api/campaigns/{cid}/wiki/export", headers=player_headers)
        assert export.status_code == 200
        assert b"Lord Vex" not in export.content and b"Old Mill" not in export.content

    def test_the_gm_still_gets_their_own_pages_for_secret_links(
        self, client, gm_headers, cid
    ):
        _create(client, gm_headers, cid, title="Group A", body=self.BODY, visibility="group")
        pages = _pages_by_title(cid)
        assert pages["Lord Vex the Betrayer"].visibility == "gm"
        assert pages["Old Mill"].visibility == "gm"
        assert "Old Mill" in _titles(client, gm_headers, cid)

    def test_a_link_also_in_the_open_text_makes_a_shared_page(
        self, client, gm_headers, player_headers, cid
    ):
        body = "See [[Old Mill]]. ||The phylactery is under [[Old Mill]]||"
        _create(client, gm_headers, cid, title="Group B", body=body, visibility="group")
        assert _pages_by_title(cid)["Old Mill"].visibility == "group"
        assert "Old Mill" in _titles(client, player_headers, cid)

    def test_a_secret_link_to_a_shared_page_adds_no_backlink_for_players(
        self, client, gm_headers, player_headers, cid
    ):
        target = _create(client, gm_headers, cid, title="Old Mill", body="x", visibility="group")
        _create(
            client, gm_headers, cid, title="Group A",
            body="public ||the phylactery is under [[Old Mill]]||", visibility="group",
        )
        assert _get(client, player_headers, cid, target["id"])["backlinks"] == []
        # The GM, who can read the secret, still sees where it is linked from.
        gm_backlinks = _get(client, gm_headers, cid, target["id"])["backlinks"]
        assert [b["title"] for b in gm_backlinks] == ["Group A"]

    def test_an_open_link_still_shows_as_a_backlink(
        self, client, gm_headers, player_headers, cid
    ):
        target = _create(client, gm_headers, cid, title="Old Mill", body="x", visibility="group")
        _create(
            client, gm_headers, cid, title="Group A",
            body="visit [[Old Mill]] ||soon||", visibility="group",
        )
        backlinks = _get(client, player_headers, cid, target["id"])["backlinks"]
        assert [b["title"] for b in backlinks] == ["Group A"]

    def test_a_player_saving_around_a_secret_link_creates_nothing(
        self, client, gm_headers, player_headers, cid
    ):
        # The GM writes a secret link to a page that is then deleted. When a
        # player next saves the page, the secret is woven back into their body,
        # but they never saw it, so it must not make a page in their name.
        page = _create(
            client, gm_headers, cid, title="Group C",
            body="open ||see [[Hidden Lair]]||", visibility="group",
        )
        lair = _pages_by_title(cid)["Hidden Lair"]
        assert client.delete(
            f"/api/campaigns/{cid}/wiki/{lair.id}", headers=gm_headers
        ).status_code == 204
        _patch(client, player_headers, cid, page["id"], body="open and more")
        assert "Hidden Lair" not in _pages_by_title(cid)


class TestNewPagesPerSave:
    def test_a_save_creates_at_most_the_cap(self, client, player_headers, cid):
        body = " ".join(f"[[Stub {i}]]" for i in range(1000))
        page = _create(client, player_headers, cid, title="Many", body=body, visibility="group")
        pages = _pages_by_title(cid)
        stubs = [t for t in pages if t.startswith("Stub ")]
        assert len(stubs) == MAX_NEW_PAGES_PER_SAVE
        # The links past the cap stay as they are, and a later save carries on.
        _patch(client, player_headers, cid, page["id"], body=body + " ")
        stubs = [t for t in _pages_by_title(cid) if t.startswith("Stub ")]
        assert len(stubs) == 2 * MAX_NEW_PAGES_PER_SAVE

    def test_links_to_pages_that_exist_are_not_counted(self, client, gm_headers, cid):
        for i in range(3):
            _create(client, gm_headers, cid, title=f"Known {i}", visibility="group")
        body = " ".join(f"[[Known {i}]]" for i in range(3))
        body += " " + " ".join(f"[[Fresh {i}]]" for i in range(MAX_NEW_PAGES_PER_SAVE))
        page = _create(client, gm_headers, cid, title="Mixed", body=body, visibility="group")
        pages = _pages_by_title(cid)
        assert sum(t.startswith("Fresh ") for t in pages) == MAX_NEW_PAGES_PER_SAVE
        got = _get(client, gm_headers, cid, pages["Known 0"].id)
        assert [b["id"] for b in got["backlinks"]] == [page["id"]]

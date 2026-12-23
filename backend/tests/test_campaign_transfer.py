"""Handing a campaign on: who may, to whom, and what goes with it."""
import io
import json
import os

import pytest
from PIL import Image

from backend.services.campaigns.token_recipes import TOKEN_SOURCE_DIR
from backend.services.campaigns.upload_files import TOKEN_DIR
from backend.tests._tables import make_person, make_table
from backend.tests.share_link_helpers import create, token_of


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


def _png(color):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="PNG")
    return buf.getvalue()


_RECIPE = json.dumps(
    {
        "size": 512,
        "frame_id": "generic:circle",
        "frame_color": "gold",
        "background": "#112233",
        "transform": {
            "scale": 1,
            "offsetX": 0,
            "offsetY": 0,
            "rotation": 0,
            "flipX": False,
            "flipY": False,
        },
        "source": {"type": "upload"},
    }
)


def _stored(directory, stem):
    names = os.listdir(directory) if os.path.isdir(directory) else []
    return [name for name in names if os.path.splitext(name)[0] == stem]


def _hand_on(table, to, expect=200):
    return table.call("POST", "/transfer", table.owner, expect, user_id=to.id)


class TestWho:
    def test_the_old_owner_stays_on_as_a_gm(self, table):
        after = _hand_on(table, table.cogm)
        assert after["owner_id"] == table.cogm.id
        assert (after["viewer_is_owner"], after["viewer_is_gm"]) == (False, True)
        assert [g["user_id"] for g in after["gms"]] == [table.cogm.id, table.owner.id]
        # Each is listed once, though the new owner was a member before.
        ids = [m["user_id"] for m in table.get("", table.player)["members"]]
        assert ids == [table.cogm.id, table.owner.id, table.player.id]
        table.call("PUT", "/archive", table.owner, 403, archived=True)
        table.call("DELETE", f"/members/{table.owner.id}", table.cogm, 204)
        table.get("", table.owner, 403)

    def test_it_can_be_handed_back(self, table):
        _hand_on(table, table.cogm)
        table.call("POST", "/transfer", table.cogm, user_id=table.owner.id)
        assert table.get("", table.owner)["viewer_is_owner"]
        assert table.get("", table.cogm)["viewer_is_gm"]

    def test_the_owner_alone_is_told_to_whom(self, table):
        def can_own(viewer):
            return [m.get("can_own") for m in table.get("", viewer)["members"]]

        assert can_own(table.owner) == [None, True, False]
        assert can_own(table.cogm) == [None, None, None]

    def test_only_to_somebody_who_could_have_made_it(self, table, client, admin_headers):
        _hand_on(table, table.player, 400)
        _hand_on(table, table.owner, 404)
        invited = make_person(client, admin_headers, "gm")
        _hand_on(table, invited, 404)
        table.call("POST", "/invite", table.owner, 201, user_id=invited.id)
        _hand_on(table, invited, 400)
        client.patch(
            f"/api/users/{table.cogm.id}",
            json={"campaign_access": False},
            headers=admin_headers,
        )
        _hand_on(table, table.cogm, 400)
        assert table.get("", table.owner)["viewer_is_owner"]

    def test_the_new_owner_cannot_act_as_the_member_they_were(self, table):
        _hand_on(table, table.cogm)
        table.call("PATCH", f"/members/{table.cogm.id}", table.cogm, 404, status="declined")
        table.call("DELETE", f"/members/{table.cogm.id}", table.cogm, 400)
        assert len(table.get("/availability", table.player)["rows"]) == 3


class TestWhatGoesWithIt:
    def test_secrets_and_notes_stay_their_writers(self, table):
        page = table.page(table.owner, body="A ||mine|| ||@gms ours||")["id"]
        private = table.page(table.owner, visibility="gm", body="Plan")["id"]
        table.call("POST", "/gm-screen/panels", table.owner, kind="counter", title="Fear")
        _hand_on(table, table.cogm)
        assert table.body(page, table.owner) == "A ||mine|| ||@gms ours||"
        assert table.body(page, table.cogm) == "A  ||@gms ours||"
        assert table.body(private, table.owner) == "Plan"
        table.get(f"/wiki/{private}", table.cogm, 403)
        assert len(table.get("/gm-screen", table.owner)["panels"]) == 1
        assert table.get("/gm-screen", table.cogm)["panels"] == []
        # Once they go, what they hid is the owner's to find.
        table.call("DELETE", f"/members/{table.owner.id}", table.owner, 204)
        assert "||mine||" in table.body(page, table.cogm)

    def test_it_leaves_the_campaigns_it_sat_among(self, table, client):
        def make(name, **fields):
            return client.post(
                "/api/campaigns",
                json={"name": name, "is_gm_campaign": True, **fields},
                headers=table.owner.headers,
            ).json()["id"]

        above = make("Above")
        table.call("PATCH", "", table.owner, parent_campaign_id=above)
        below = make("Below", parent_campaign_id=table.id)
        assert _hand_on(table, table.cogm)["parent_campaign_id"] is None
        after = client.get(f"/api/campaigns/{below}", headers=table.owner.headers).json()
        assert after["parent_campaign_id"] is None

    def test_the_two_tokens_change_places(self, table, client):
        """Each keeps their own picture, and replacing one leaves the other's file."""
        theirs, ours, art = _png((200, 0, 0)), _png((0, 0, 200)), _png((9, 9, 9))
        member = table.member_row(table.cogm, table.owner)["id"]

        def upload(rest, who, data, **files):
            resp = client.post(
                table.url(rest),
                files={"file": ("t.png", data, "image/png"), **files},
                data={"recipe": _RECIPE} if files else {},
                headers=who.headers,
            )
            assert resp.status_code < 300, resp.text

        def token(rest, who):
            return client.get(table.url(rest), headers=who.headers).content

        # Made in the token editor from a picture of their own, kept beside it.
        upload("/owner/token", table.owner, ours, source=("a.png", art, "image/png"))
        upload(f"/members/{member}/token", table.cogm, theirs)
        _hand_on(table, table.cogm)
        assert token("/owner/token", table.cogm) == theirs
        old_owner = f"/members/{table.member_row(table.owner, table.cogm)['id']}/token"
        assert token(old_owner, table.owner) == ours
        row = table.member_row(table.owner, table.owner)["id"]
        source = f"/token-recipes/member/{row}/source"
        assert token(source, table.owner) == art
        assert not _stored(TOKEN_SOURCE_DIR, f"owner-{table.id}")
        # Nothing is left of the file the new owner's membership named.
        assert not _stored(TOKEN_DIR, member)

        upload("/owner/token", table.cogm, _png((0, 200, 0)))
        assert token(old_owner, table.owner) == ours
        table.call("POST", "/transfer", table.cogm, user_id=table.owner.id)
        assert token("/owner/token", table.owner) == ours
        assert _stored(TOKEN_SOURCE_DIR, f"owner-{table.id}")
        assert not _stored(TOKEN_SOURCE_DIR, f"member-{row}")

    def test_a_share_link_stays_on_the_token_it_was_made_for(self, table, client):
        theirs, ours = _png((200, 0, 0)), _png((0, 0, 200))
        member = table.member_row(table.cogm, table.owner)["id"]
        links = []
        for rest, who, data, kind, picture in (
            ("/owner/token", table.owner, ours, "owner_token", table.id),
            (f"/members/{member}/token", table.cogm, theirs, "member_token", member),
        ):
            files = {"file": ("t.png", data, "image/png")}
            sent = client.post(table.url(rest), files=files, headers=who.headers)
            assert sent.status_code < 300, sent.text
            made = create(client, who.headers, kind, picture)
            assert made.status_code == 200, made.text
            links.append(token_of(made.json()))

        def served():
            return [client.get(f"/api/share/{link}").content for link in links]

        assert served() == [ours, theirs]
        _hand_on(table, table.cogm)
        assert served() == [ours, theirs]
        table.call("POST", "/transfer", table.cogm, user_id=table.owner.id)
        assert served() == [ours, theirs]

    def test_without_tokens_there_is_nothing_to_move(self, table):
        _hand_on(table, table.cogm)
        assert not _stored(TOKEN_DIR, f"owner-{table.id}")

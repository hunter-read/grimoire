"""What a save tells whom (issue #1155): the events a commit publishes.

The GM runs a table with one player at it. The admin is at no table, and an
outsider is a player of nothing here. An event is judged by whether each of
them would receive it, and none may hear of a thing they can't open.
"""
import io
import uuid

import pytest
from PIL import Image

from backend.config import SessionLocal
from backend.events import capture
from backend.models import Character, CharacterSchema, GmScreenPanel, User, WikiPage
from backend.services.campaigns.user_data import reassign_user_data
from backend.tests.conftest import make_campaign

SCHEMA_ID = "events-demo"


@pytest.fixture
def published(monkeypatch):
    seen = []
    monkeypatch.setattr(capture, "publish", seen.append)
    return seen


@pytest.fixture
def outsider(client, admin_headers):
    name = f"outsider-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/users",
        json={"username": name, "password": "outsiderpass123", "role": "player"},
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    login = client.post(
        "/api/auth/login", json={"username": name, "password": "outsiderpass123"}
    ).json()
    return {"id": created.json()["id"], "headers": {"Authorization": f"Bearer {login['token']}"}}


def _join(client, campaign_id, gm_headers, user_id, headers):
    assert client.post(
        f"/api/campaigns/{campaign_id}/invite", json={"user_id": user_id}, headers=gm_headers
    ).status_code < 300
    assert client.patch(
        f"/api/campaigns/{campaign_id}/members/{user_id}",
        json={"status": "accepted"},
        headers=headers,
    ).status_code == 200


@pytest.fixture
def table(client, gm_id, gm_headers, player_id, player_headers):
    campaign = make_campaign(gm_id, name="Events Table", is_gm_campaign=True)
    _join(client, campaign.id, gm_headers, player_id, player_headers)
    return campaign.id


@pytest.fixture
def character(client, player_id, table):
    db = SessionLocal()
    try:
        if not db.query(CharacterSchema).filter_by(user_id=player_id, schema_id=SCHEMA_ID).first():
            db.add(
                CharacterSchema(
                    user_id=player_id,
                    schema_id=SCHEMA_ID,
                    name="Demo",
                    document={"id": SCHEMA_ID, "name": "Demo", "fields": {"hp": {"type": "number"}}},
                )
            )
        row = Character(
            user_id=player_id, schema_ref=SCHEMA_ID, name="Bria", campaign_id=table, data={}
        )
        db.add(row)
        db.commit()
        return row.id
    finally:
        db.close()


def _of(published, kind):
    return [event for event in published if event.type == kind]


def _readers(event, *people):
    return {name for name, user_id, role in people if event.reaches(user_id, role)}


@pytest.fixture
def people(admin_id, gm_id, player_id, outsider):
    return [
        ("admin", admin_id, "admin"),
        ("gm", gm_id, "gm"),
        ("player", player_id, "player"),
        ("outsider", outsider["id"], "player"),
    ]


class TestCharacters:
    def test_a_changed_value_reaches_the_table_only(
        self, client, player_headers, character, table, published, people
    ):
        published.clear()
        resp = client.put(
            f"/api/characters/{character}", json={"data": {"hp": 3}}, headers=player_headers
        )
        assert resp.status_code == 200, resp.text
        (event,) = _of(published, "character.updated")
        assert event.data == {"id": character, "campaign_id": table}
        assert _readers(event, *people) == {"gm", "player"}

    def test_leaving_the_campaign_is_told_to_the_table_it_left(
        self, client, player_headers, character, table, published, people
    ):
        published.clear()
        resp = client.put(
            f"/api/characters/{character}", json={"campaign_id": ""}, headers=player_headers
        )
        assert resp.status_code == 200, resp.text
        (removed,) = _of(published, "character.removed")
        assert removed.data == {"id": character, "campaign_id": table}
        assert "gm" in _readers(removed, *people)
        (updated,) = _of(published, "character.updated")
        assert updated.data["campaign_id"] is None
        assert _readers(updated, *people) == {"player"}

    def test_a_deleted_character(
        self, client, player_headers, character, table, published, people
    ):
        published.clear()
        assert client.delete(
            f"/api/characters/{character}", headers=player_headers
        ).status_code in (200, 204)
        (event,) = _of(published, "character.removed")
        assert event.data == {"id": character, "campaign_id": table}
        assert _readers(event, *people) == {"gm", "player"}
        assert not _of(published, "character.updated")

    def test_a_removed_player_takes_their_characters_along(
        self, client, gm_headers, player_id, character, table, published, people
    ):
        published.clear()
        assert client.delete(
            f"/api/campaigns/{table}/members/{player_id}", headers=gm_headers
        ).status_code < 300
        (removed,) = _of(published, "character.removed")
        assert removed.data == {"id": character, "campaign_id": table}
        assert _readers(removed, *people) == {"gm"}

    def test_a_rolled_back_change_is_not_told(self, character, published):
        published.clear()
        db = SessionLocal()
        try:
            db.get(Character, character).name = "Nobody"
            db.flush()
            db.rollback()
            db.commit()
        finally:
            db.close()
        assert published == []

    def test_a_new_portrait_of_the_same_type(
        self, client, player_headers, character, published
    ):
        for colour in ("red", "blue"):
            published.clear()
            picture = io.BytesIO()
            Image.new("RGB", (8, 8), colour).save(picture, "PNG")
            assert client.post(
                f"/api/characters/{character}/portrait",
                files={"file": ("a.png", picture.getvalue(), "image/png")},
                headers=player_headers,
            ).status_code < 300
            assert len(_of(published, "character.updated")) == 1

    def test_a_merged_account_takes_its_characters_from_a_table_it_is_not_at(
        self, client, gm_headers, player_id, outsider, table, character, published, people
    ):
        # Invited but not yet playing, which wins over the other's membership.
        assert client.post(
            f"/api/campaigns/{table}/invite", json={"user_id": outsider["id"]}, headers=gm_headers
        ).status_code < 300
        published.clear()
        db = SessionLocal()
        try:
            reassign_user_data(db, player_id, outsider["id"])
            db.flush()
            capture._before_commit(db)
            events = db.info[capture._KEY].events
            db.rollback()
        finally:
            db.close()
        (event,) = _of(events, "character.removed")
        assert event.data == {"id": character, "campaign_id": table}
        assert "gm" in _readers(event, *people)

    def test_a_savepoint_does_not_tell_early(self, character, published):
        published.clear()
        db = SessionLocal()
        try:
            row = db.get(Character, character)
            with db.begin_nested():
                row.name = "Bria the Bold"
            assert published == []
            db.commit()
        finally:
            db.close()
        assert len(_of(published, "character.updated")) == 1

    def test_a_failure_to_resolve_does_not_cost_the_save(
        self, character, published, monkeypatch
    ):
        def broken(*_args):
            raise RuntimeError("no")

        monkeypatch.setattr(capture, "_resolve", broken)
        db = SessionLocal()
        try:
            db.get(Character, character).name = "Kept"
            db.commit()
            db.expire_all()
            assert db.get(Character, character).name == "Kept"
        finally:
            db.close()


class TestNotes:
    def _create(self, client, headers, table, **body):
        resp = client.post(
            f"/api/campaigns/{table}/wiki", json={"title": uuid.uuid4().hex, **body}, headers=headers
        )
        assert resp.status_code in (200, 201), resp.text
        return resp.json()["id"]

    def _save(self, client, headers, table, page_id, **body):
        resp = client.patch(f"/api/campaigns/{table}/wiki/{page_id}", json=body, headers=headers)
        assert resp.status_code == 200, resp.text

    @pytest.mark.parametrize(
        "visibility, readers", [("gm", {"gm"}), ("group", {"gm", "player"}), ("members", {"gm"})]
    )
    def test_a_note_is_told_to_whoever_can_read_it(
        self, client, gm_headers, table, published, people, visibility, readers
    ):
        page = self._create(client, gm_headers, table, visibility=visibility)
        self._save(client, gm_headers, table, page, body="More")
        events = _of(published, "note.updated")
        assert len(events) == 2
        for event in events:
            assert event.data == {"id": page, "campaign_id": table}
            assert _readers(event, *people) == readers

    def test_sharing_a_note_tells_those_it_is_shared_with(
        self, client, gm_headers, player_id, table, published, people
    ):
        page = self._create(client, gm_headers, table, visibility="gm")
        published.clear()
        self._save(
            client, gm_headers, table, page, visibility="members", shared_user_ids=[player_id],
            title="Now shared",
        )
        (event,) = _of(published, "note.updated")
        assert _readers(event, *people) == {"gm", "player"}

    def test_sharing_with_one_more_player_tells_them_though_the_note_is_the_same(
        self, client, gm_headers, player_id, table, published, people
    ):
        page = self._create(client, gm_headers, table, visibility="members")
        published.clear()
        self._save(client, gm_headers, table, page, shared_user_ids=[player_id])
        (event,) = _of(published, "note.updated")
        assert _readers(event, *people) == {"gm", "player"}
        assert _of(published, "note.deleted") == []

    @pytest.mark.parametrize("change", [{"visibility": "gm"}, {"shared_user_ids": []}])
    def test_a_note_taken_back_is_gone_for_whoever_lost_it(
        self, client, gm_headers, player_id, table, published, people, change
    ):
        page = self._create(
            client, gm_headers, table, visibility="members", shared_user_ids=[player_id]
        )
        published.clear()
        self._save(client, gm_headers, table, page, title="Secret plan", body="x", **change)
        (event,) = _of(published, "note.updated")
        assert _readers(event, *people) == {"gm"}
        (event,) = _of(published, "note.deleted")
        assert event.data == {"id": page, "campaign_id": table}
        assert _readers(event, *people) == {"player"}

    def test_a_save_that_shares_as_before_takes_it_from_nobody(
        self, client, gm_headers, player_id, table, published, people
    ):
        page = self._create(
            client, gm_headers, table, visibility="members", shared_user_ids=[player_id]
        )
        published.clear()
        self._save(
            client, gm_headers, table, page, body="More", visibility="members",
            shared_user_ids=[player_id],
        )
        assert _of(published, "note.deleted") == []
        assert _readers(_of(published, "note.updated")[0], *people) == {"gm", "player"}

    def test_a_players_own_note_is_not_told_to_the_gm(
        self, client, player_headers, table, published, people
    ):
        self._create(client, player_headers, table, visibility="gm")
        (event,) = _of(published, "note.updated")
        assert _readers(event, *people) == {"player"}

    @pytest.mark.parametrize("visibility, readers", [("gm", {"gm"}), ("group", {"gm", "player"})])
    def test_a_deleted_note(
        self, client, gm_headers, table, published, people, visibility, readers
    ):
        page = self._create(client, gm_headers, table, visibility=visibility)
        published.clear()
        assert client.delete(
            f"/api/campaigns/{table}/wiki/{page}", headers=gm_headers
        ).status_code < 300
        (event,) = _of(published, "note.deleted")
        assert event.data == {"id": page, "campaign_id": table}
        assert _readers(event, *people) == readers

    def test_very_many_notes_are_one_event(self, gm_id, table, published, people):
        db = SessionLocal()
        try:
            for n in range(capture._MANY_NOTES + 5):
                db.add(
                    WikiPage(
                        campaign_id=table, title=f"N{n}", slug=f"n{n}", created_by_id=gm_id,
                        visibility="gm",
                    )
                )
            db.commit()
        finally:
            db.close()
        (event,) = _of(published, "note.updated")
        assert event.data == {"id": None, "campaign_id": table}
        assert _readers(event, *people) == {"gm"}

    def test_deleting_the_campaign_does_not_tell_page_by_page(
        self, client, gm_headers, table, published
    ):
        self._create(client, gm_headers, table)
        published.clear()
        assert client.delete(f"/api/campaigns/{table}", headers=gm_headers).status_code < 300
        assert not _of(published, "note.deleted")


class TestGmScreen:
    def test_the_board_is_the_gms_alone(self, client, gm_headers, table, published, people):
        panel = client.post(
            f"/api/campaigns/{table}/gm-screen/panels", json={"kind": "counter"}, headers=gm_headers
        ).json()
        client.patch(
            f"/api/campaigns/{table}/gm-screen/panels/{panel['id']}",
            json={"state": {"value": 2}},
            headers=gm_headers,
        )
        client.delete(
            f"/api/campaigns/{table}/gm-screen/panels/{panel['id']}", headers=gm_headers
        )
        events = _of(published, "gm_screen.updated")
        assert len(events) == 3
        for event in events:
            assert event.data == {"campaign_id": table}
            assert _readers(event, *people) == {"gm"}

    def test_a_board_replaced_whole_is_one_event(self, client, gm_id, gm_headers, table, published):
        db = SessionLocal()
        try:
            for n in range(5):
                db.add(GmScreenPanel(
                        campaign_id=table, user_id=gm_id, kind="counter", title=str(n)
                    ))
            db.commit()
        finally:
            db.close()
        assert len(_of(published, "gm_screen.updated")) == 1


class TestAccounts:
    def test_signing_out_has_the_streams_checked(self, client, outsider, published):
        # The refresh cookie names the session to end; the client kept it.
        assert client.post("/api/auth/logout", headers=outsider["headers"]).status_code < 300
        events = _of(published, "account.changed")
        assert events and events[0].users == {outsider["id"]}

    def test_a_role_change_has_the_streams_checked(
        self, client, admin_headers, outsider, published
    ):
        resp = client.patch(
            f"/api/users/{outsider['id']}", json={"role": "gm"}, headers=admin_headers
        )
        assert resp.status_code == 200, resp.text
        assert any(e.users == {outsider["id"]} for e in _of(published, "account.changed"))

    def test_a_deleted_account_has_its_streams_checked(
        self, client, admin_headers, outsider, published
    ):
        assert client.delete(
            f"/api/users/{outsider['id']}", headers=admin_headers
        ).status_code < 300
        assert any(e.users == {outsider["id"]} for e in _of(published, "account.changed"))

    def test_an_ordinary_change_to_an_account_is_not(self, outsider, published):
        db = SessionLocal()
        try:
            published.clear()
            db.get(User, outsider["id"]).display_name = "Someone"
            db.commit()
        finally:
            db.close()
        assert published == []

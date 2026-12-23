"""A campaign with several GMs: what each may do, read and keep to themselves.

``owner`` made the campaign and ``cogm`` is a GM of it; ``player`` is neither.
"""
import uuid

import pytest

from backend.config import SessionLocal
from backend.events import capture
from backend.models import GmScreenPanel
from backend.tests._tables import make_person, make_table, stored_body


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


class TestWhoIsAGm:
    def test_the_campaign_names_its_gms_and_what_the_viewer_is(self, table):
        for who, gm, owner in (
            (table.owner, True, True),
            (table.cogm, True, False),
            (table.player, False, False),
        ):
            c = table.get("", who)
            assert (c["viewer_is_gm"], c["viewer_is_owner"]) == (gm, owner)
            assert [g["user_id"] for g in c["gms"]] == [table.owner.id, table.cogm.id]
        roles = [m["role"] for m in table.get("", table.player)["members"]]
        assert roles == ["gm", "gm", "player"]

    def test_an_invited_gm_is_one_only_once_they_accept(self, table, client, admin_headers):
        person = make_person(client, admin_headers)
        table.call("POST", "/invite", table.owner, 201, user_id=person.id, role="gm")
        assert person.id not in {g["user_id"] for g in table.get("", table.owner)["gms"]}
        table.call("PATCH", "", person, 403, description="Mine now")
        table.call("PATCH", f"/members/{person.id}", person, status="accepted")
        table.call("PATCH", "", person, description="Ours now")

    def test_only_the_owner_chooses_the_gms(self, table, client, admin_headers):
        role = f"/members/{table.player.id}/role"
        table.call("PUT", role, table.cogm, 403, role="gm")
        table.call("PUT", role, table.player, 403, role="gm")
        other = make_person(client, admin_headers)
        table.call("POST", "/invite", table.cogm, 403, user_id=other.id, role="gm")
        # A player's account may run a campaign: it is this one they run.
        table.call("PUT", role, table.owner, role="gm")
        assert table.get("", table.player)["viewer_is_gm"]
        table.call("PUT", role, table.owner, role="player")
        assert not table.get("", table.player)["viewer_is_gm"]
        table.call("PUT", role, table.owner, 422, role="owner")

    def test_the_owner_and_strangers_have_no_role_to_change(self, table, client, admin_headers):
        table.call("PUT", f"/members/{table.owner.id}/role", table.owner, 404, role="player")
        stranger = make_person(client, admin_headers)
        table.call("PUT", f"/members/{stranger.id}/role", table.owner, 404, role="gm")

    def test_a_guest_is_never_one(self, table, client, admin_headers):
        client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
        guest = table.call("POST", "/guests", table.cogm, 201, nickname="Gus")
        table.call("PUT", f"/members/{guest['user_id']}/role", table.owner, 400, role="gm")

    def test_neither_is_somebody_whose_access_is_off(self, table, client, admin_headers):
        off = {"campaign_access": False}
        for person in (table.player, table.cogm):
            assert client.patch(
                f"/api/users/{person.id}", json=off, headers=admin_headers
            ).status_code == 200
        table.call("PUT", f"/members/{table.player.id}/role", table.owner, 403, role="gm")
        table.call("PATCH", "", table.cogm, 403, description="x")


    def test_a_gm_whose_access_goes_off_reads_and_changes_nothing(
        self, table, client, admin_headers
    ):
        client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
        guest = table.call("POST", "/guests", table.owner, 201, nickname="Gus")
        note = table.page(table.owner, visibility="gms", body="Plan")["id"]
        table.call("PUT", "/schedule", table.owner, frequency="weekly", days=[2])
        when = table.get("/availability", table.cogm)["next_sessions"][0]
        assert table.get("", table.cogm)["viewer_can_manage"]
        client.patch(
            f"/api/users/{table.cogm.id}", json={"campaign_access": False}, headers=admin_headers
        )
        player = table.player.id
        table.call("PATCH", f"/members/{player}", table.cogm, 403, character_name="X")
        table.call("DELETE", f"/members/{player}", table.cogm, 403)
        for extra in ({"user_id": player}, {"is_cancelled": True}):
            table.call(
                "PUT", f"/availability/{when}", table.cogm, 403, status="available", **extra
            )
        art = table.member_row(table.player, table.owner)["id"]
        table.call("DELETE", f"/members/{art}/art", table.cogm, 403)
        seen = table.get("", table.cogm)
        assert (seen["viewer_is_gm"], seen["viewer_can_manage"]) == (True, False)
        codes = {m["user_id"]: m.get("guest_code") for m in seen["members"]}
        assert codes[guest["user_id"]] is None
        assert table.body(note, table.cogm) == "Plan"


class TestWhatAGmDoes:
    def test_runs_the_campaign_but_does_not_dispose_of_it(self, table, client, admin_headers):
        table.call("PATCH", "", table.cogm, name="Renamed", labels=["online"])
        table.call("PUT", "/archive", table.cogm, 403, archived=True)
        table.call("DELETE", "", table.cogm, 403)
        table.call("POST", "/transfer", table.cogm, 403, user_id=table.cogm.id)
        person = make_person(client, admin_headers)
        table.call("POST", "/invite", table.cogm, 201, user_id=person.id)
        table.call("DELETE", f"/members/{person.id}", table.cogm, 204)

    def test_removes_players_but_not_gms(self, table):
        other = table.join("gm", as_gm=True)
        table.call("DELETE", f"/members/{other.id}", table.cogm, 403)
        table.call("DELETE", f"/members/{table.player.id}", table.cogm, 204)
        table.call("DELETE", f"/members/{other.id}", table.owner, 204)

    def test_the_owner_cannot_leave(self, table):
        table.call("DELETE", f"/members/{table.owner.id}", table.owner, 400)
        table.call("DELETE", f"/members/{table.owner.id}", table.cogm, 400)

    def test_only_the_owner_moves_it_under_another_campaign(self, table, client):
        made = client.post(
            "/api/campaigns",
            json={"name": "Above", "is_gm_campaign": True},
            headers=table.owner.headers,
        ).json()
        table.call("PATCH", "", table.cogm, 403, parent_campaign_id=made["id"])
        table.call("PATCH", "", table.owner, parent_campaign_id=made["id"])
        # Saving the settings form sends it back unchanged.
        table.call("PATCH", "", table.cogm, parent_campaign_id=made["id"], description="x")

    def test_the_schedule_marks_each_of_them(self, table):
        table.call("PUT", "/schedule", table.cogm, frequency="weekly", days=[2])
        rows = table.get("/availability", table.cogm)["rows"]
        assert [r["is_gm"] for r in rows] == [True, True, False]


class TestNotes:
    def test_a_note_for_the_gms_is_every_gms_and_no_players(self, table):
        page = table.page(table.cogm, visibility="gms", body="Plan")
        assert table.body(page["id"], table.owner) == "Plan"
        table.get(f"/wiki/{page['id']}", table.player, 403)
        assert page["id"] not in {p["id"] for p in table.get("/wiki", table.player)}
        table.call("PATCH", f"/wiki/{page['id']}", table.owner, body="A better plan")
        assert table.body(page["id"], table.cogm) == "A better plan"

    def test_a_gms_own_note_is_not_the_other_gms(self, table):
        page = table.page(table.cogm, visibility="gm", body="Mine")
        table.get(f"/wiki/{page['id']}", table.owner, 403)

    def test_a_player_may_write_to_the_gms(self, table):
        page = table.page(table.player, visibility="gms", body="Can we skip Friday?")
        for who in (table.owner, table.cogm, table.player):
            assert table.body(page["id"], who) == "Can we skip Friday?"
        other = table.join()
        table.get(f"/wiki/{page['id']}", other, 403)

    def test_a_gm_made_a_player_again_no_longer_reads_them(self, table):
        page = table.page(table.owner, visibility="gms", body="Plan")
        table.call("PUT", f"/members/{table.cogm.id}/role", table.owner, role="player")
        table.get(f"/wiki/{page['id']}", table.cogm, 403)

    def test_the_notes_they_wrote_for_the_gms_become_the_owners(self, table):
        page = table.page(table.cogm, visibility="gm", body="My own draft")["id"]
        table.call("PATCH", f"/wiki/{page}", table.cogm, visibility="gms", body="Plan")
        binned = table.page(table.cogm, visibility="gms", body="Old plan")["id"]
        table.call("DELETE", f"/wiki/{binned}", table.cogm, 204)
        mine = table.page(table.cogm, visibility="gm", body="Mine")["id"]
        table.call("PUT", f"/members/{table.cogm.id}/role", table.owner, role="player")

        table.get(f"/wiki/{page}", table.cogm, 403)
        table.call("PATCH", f"/wiki/{page}", table.cogm, 403, visibility="group")
        assert table.get("/wiki/trash", table.cogm) == []
        assert table.body(mine, table.cogm) == "Mine"
        found = table.get(f"/wiki/{page}", table.owner)
        assert (found["body"], found["is_mine"], found["can_classify"]) == ("Plan", True, True)
        assert [row["id"] for row in table.get("/wiki/trash", table.owner)] == [binned]

        # The draft it began as is still its writer's alone, wherever the page goes.
        def bodies(who):
            versions = table.get(f"/wiki/{page}/history", who)["revisions"]
            return {
                table.get(f"/wiki/{page}/history/{v['id']}", who)["body"] for v in versions
            }

        assert bodies(table.owner) == {"Plan"}
        table.call("PATCH", f"/wiki/{page}", table.owner, visibility="group", body="Out now")
        assert bodies(table.player) == {"Out now"}
        assert bodies(table.cogm) == {"Out now", "My own draft"}

    def test_what_the_gms_kept_on_a_page_since_opened_up_closes_to_them(self, table):
        page = table.page(table.cogm, visibility="gms", body="Plan")["id"]
        table.call("PATCH", f"/wiki/{page}", table.owner, body="Plan, and a twist")
        table.call("PATCH", f"/wiki/{page}", table.cogm, visibility="group", body="Out now")
        table.call("PUT", f"/members/{table.cogm.id}/role", table.owner, role="player")

        def versions(who):
            return len(table.get(f"/wiki/{page}/history", who)["revisions"])

        assert [versions(who) for who in (table.owner, table.cogm, table.player)] == [3, 1, 1]
        # They are the GMs', whoever those are from now on.
        for person in (table.cogm, table.player):
            role = f"/members/{person.id}/role"
            table.call("PUT", role, table.owner, role="gm")
            assert versions(person) == 3
            table.call("PUT", role, table.owner, role="player")
            assert versions(person) == 1

    def test_so_do_those_of_a_gm_who_leaves(self, table):
        page = table.page(table.cogm, visibility="gms", body="Plan")["id"]
        table.call("DELETE", f"/members/{table.cogm.id}", table.cogm, 204)
        assert table.get(f"/wiki/{page}", table.owner)["is_mine"]

    def test_a_secret_is_its_writers_until_marked_for_all(self, table):
        page = table.page(table.cogm, body="Duke ||vampire|| ||@gms owes 50gp||")["id"]
        assert table.body(page, table.cogm) == "Duke ||vampire|| ||@gms owes 50gp||"
        assert table.body(page, table.owner) == "Duke  ||@gms owes 50gp||"
        assert table.body(page, table.player) == "Duke  "
        assert table.cogm.id in stored_body(page)

    def test_every_reader_saves_without_losing_the_others(self, table):
        page = table.page(table.cogm, body="Duke. ||vampire|| End.")["id"]
        for who in (table.owner, table.player):
            seen = table.body(page, who)
            table.call("PATCH", f"/wiki/{page}", who, body=seen.replace("End", "The end"))
            assert table.body(page, table.cogm).count("||vampire||") == 1
            assert "vampire" not in table.body(page, who)

    def test_searching_does_not_find_another_gms_secret(self, table):
        word = uuid.uuid4().hex
        table.page(table.cogm, body=f"Duke ||{word}||")
        for who, found in ((table.cogm, 1), (table.owner, 0), (table.player, 0)):
            assert len(table.get(f"/wiki/search?q={word}", who)["results"]) == found
        # Nor by the name the secret is stored under.
        assert not table.get(f"/wiki/search?q={table.cogm.id}", table.cogm)["results"]

    def test_history_and_exports_keep_them_apart(self, table, client):
        page = table.page(table.cogm, body="v1 ||vampire||")["id"]
        table.call("PATCH", f"/wiki/{page}", table.cogm, body="v2 ||vampire||")
        for revision in table.get(f"/wiki/{page}/history", table.owner)["revisions"]:
            shown = table.get(f"/wiki/{page}/history/{revision['id']}", table.owner)
            assert "vampire" not in str(shown) and "@u:" not in str(shown)
        out = client.get(table.url("/wiki/export"), headers=table.owner.headers)
        assert out.status_code == 200
        assert b"vampire" not in out.content


class TestGmScreens:
    def _add(self, table, who, title):
        return table.call(
            "POST", "/gm-screen/panels", who, kind="counter", title=title
        )

    def _titles(self, table, who):
        return [p["title"] for p in table.get("/gm-screen", who)["panels"]]

    def test_each_gm_has_their_own(self, table):
        mine = self._add(table, table.owner, "Fear")
        self._add(table, table.cogm, "Hope")
        assert self._titles(table, table.owner) == ["Fear"]
        assert self._titles(table, table.cogm) == ["Hope"]
        panel = f"/gm-screen/panels/{mine['id']}"
        table.call("PATCH", panel, table.cogm, 404, title="x")
        table.call("DELETE", panel, table.cogm, 404)
        table.get("/gm-screen", table.player, 403)

    def test_a_board_is_copied_from_ones_own(self, table, client, admin_headers):
        self._add(table, table.owner, "Fear")
        self._add(table, table.cogm, "Hope")
        there = make_table(client, admin_headers)
        there.call("POST", "/invite", there.owner, 201, user_id=table.cogm.id, role="gm")
        there.call("PATCH", f"/members/{table.cogm.id}", table.cogm, status="accepted")
        sources = there.get("/gm-screen/sources", table.cogm)["campaigns"]
        assert [(s["id"], s["panel_count"]) for s in sources] == [(table.id, 1)]
        board = there.call(
            "POST", "/gm-screen/copy", table.cogm, source_campaign_id=table.id, replace=True
        )
        assert [p["title"] for p in board["panels"]] == ["Hope"]
        there.call(
            "POST", "/gm-screen/copy", there.owner, 404, source_campaign_id=table.id, replace=True
        )

    def test_it_waits_for_a_gm_asked_back_and_goes_with_one_who_leaves(self, table):
        self._add(table, table.cogm, "Hope")
        role = f"/members/{table.cogm.id}/role"
        table.call("PUT", role, table.owner, role="player")
        table.get("/gm-screen", table.cogm, 403)
        table.call("PUT", role, table.owner, role="gm")
        assert self._titles(table, table.cogm) == ["Hope"]
        table.call("DELETE", f"/members/{table.cogm.id}", table.cogm, 204)
        db = SessionLocal()
        try:
            assert not db.query(GmScreenPanel).filter_by(user_id=table.cogm.id).count()
        finally:
            db.close()


class TestLabels:
    def test_any_number_of_them_in_one_order(self, table):
        saved = table.call("PATCH", "", table.owner, labels=["solo", "online", "solo"])
        assert saved["labels"] == ["online", "solo"]
        assert table.get("", table.player)["labels"] == ["online", "solo"]
        # Another change leaves them; an empty list clears them.
        assert table.call("PATCH", "", table.owner, name="N")["labels"] == ["online", "solo"]
        assert table.call("PATCH", "", table.owner, labels=[])["labels"] == []

    def test_an_unknown_one_is_refused(self, table, client):
        table.call("PATCH", "", table.owner, 422, labels=["haunted"])
        made = client.post(
            "/api/campaigns",
            json={"name": "L", "is_gm_campaign": False, "labels": ["gm_less", "in_person"]},
            headers=table.player.headers,
        ).json()
        assert made["labels"] == ["in_person", "gm_less"]


class TestCharactersAndRules:
    @pytest.fixture
    def sheet(self, client, table):
        """A character of ``player``'s in the campaign."""
        document = {"id": "mg", "name": "MG", "fields": {"hp": {"type": "number"}}}
        for who in (table.player, table.cogm):
            assert client.post(
                "/api/characters/schemas", json={"document": document}, headers=who.headers
            ).status_code == 200

        def make(who):
            resp = client.post(
                "/api/characters",
                json={"schema_ref": "mg", "name": "Bria", "campaign_id": table.id},
                headers=who.headers,
            )
            assert resp.status_code < 300, resp.text
            return resp.json()["id"]

        return make

    def _edit(self, client, character, who, **fields):
        return client.put(
            f"/api/characters/{character}", json=fields, headers=who.headers
        ).status_code

    def test_any_gm_edits_a_sheet_its_player_let_them_into(self, client, table, sheet):
        mine = sheet(table.player)
        assert self._edit(client, mine, table.cogm, name="B") == 404
        assert self._edit(client, mine, table.player, gm_can_edit=True) == 200
        for gm in (table.owner, table.cogm):
            assert self._edit(client, mine, gm, name="B") == 200
            seen = client.get(f"/api/characters/{mine}", headers=gm.headers).json()
            assert seen["editable"] and not seen["owned"]
        other = table.join()
        assert self._edit(client, mine, other, name="B") == 404

    def test_a_gm_gives_a_character_to_anyone_at_the_table(self, client, table, sheet):
        pregen = sheet(table.cogm)
        seen = client.get(f"/api/characters/{pregen}", headers=table.cogm.headers).json()
        # The owner may let their own characters' GMs in: there is another one.
        assert seen["campaign_has_gm"]
        people = {p["user_id"] for p in seen["transfer_candidates"]}
        assert people == {table.owner.id, table.player.id}

    def test_any_gm_adds_and_edits_the_tables_rules(self, table, client, sheet):
        def add(who):
            return client.post(
                "/api/rulesets",
                json={"schema_id": "mg", "name": "House", "campaign_id": table.id},
                headers=who.headers,
            )

        assert add(table.player).status_code == 403
        made = add(table.cogm)
        assert made.status_code < 300, made.text
        for who, status in ((table.owner, 200), (table.player, 403)):
            assert client.put(
                f"/api/rulesets/{made.json()['id']}", json={"name": "H"}, headers=who.headers
            ).status_code == status


class TestResources:
    def test_one_kept_for_the_gm_is_every_gms(self, table, client):
        resp = client.post(
            table.url("/files"),
            files={"file": ("plan.pdf", b"%PDF-1.4 plan", "application/pdf")},
            headers=table.cogm.headers,
        )
        assert resp.status_code < 300, resp.text
        for who, count in ((table.cogm, 1), (table.owner, 1), (table.player, 0)):
            assert len(table.get("", who)["resources"]) == count


class TestAccountsGoing:
    def test_a_gms_account_leaves_the_campaign_whole(self, table, client, admin_headers):
        """Its board and private notes go; what the table reads stays, and so
        does what it hid, for the owner."""
        shared = table.page(table.cogm, body="Duke ||vampire||")["id"]
        plan = table.page(table.cogm, visibility="gms", body="Plan")["id"]
        table.call("POST", "/gm-screen/panels", table.cogm, kind="counter")
        resp = client.delete(f"/api/users/{table.cogm.id}", headers=admin_headers)
        assert resp.status_code < 300, resp.text
        assert table.body(shared, table.owner) == "Duke ||vampire||"
        assert table.body(plan, table.owner) == "Plan"
        assert [g["user_id"] for g in table.get("", table.owner)["gms"]] == [table.owner.id]


class TestLiveUpdates:
    @pytest.fixture
    def readers(self, monkeypatch):
        """Who each event published was for, by its type."""
        seen = []
        monkeypatch.setattr(capture, "publish", seen.append)

        def read(kind):
            out = [set(event.users) for event in seen if event.type == kind]
            seen.clear()
            return out

        return read

    def test_a_note_for_the_gms_is_told_to_them_alone(self, table, readers):
        page = table.page(table.owner, visibility="gms", body="Plan")["id"]
        assert readers("note.updated") == [{table.owner.id, table.cogm.id}]
        table.call("DELETE", f"/wiki/{page}", table.owner, 204)
        assert readers("note.deleted") == [{table.owner.id, table.cogm.id}]

    def test_a_note_closes_for_the_gm_it_leaves(self, table, readers):
        table.page(table.cogm, visibility="gms", body="Plan")
        readers("note.updated")
        table.call("PUT", f"/members/{table.cogm.id}/role", table.owner, role="player")
        assert readers("note.deleted") == [{table.cogm.id}]

    def test_a_board_is_told_to_the_gm_whose_it_is(self, table, readers):
        table.call("POST", "/gm-screen/panels", table.cogm, kind="counter")
        assert readers("gm_screen.updated") == [{table.cogm.id}]

"""Sessions players propose and sign up for, GMs schedule, and who came (issue #138)."""
import datetime
import uuid

import pytest

from backend.config import SessionLocal
from backend.events import capture
from backend.models import (
    CampaignMember,
    CampaignSchedule,
    GameSession,
    GameSessionPerson,
    GameSessionReport,
    User,
    WikiPage,
)
from backend.services.campaigns.user_data import purge_user_data, reassign_user_data
from backend.services.campaigns.wiki_pages import delete_unreadable_pages
from backend.sessions import delete_user_sessions
from backend.tests._tables import make_person, make_table

URL = "/game-sessions"
SOON = (datetime.date.today() + datetime.timedelta(days=9)).isoformat()
LATER = (datetime.date.today() + datetime.timedelta(days=20)).isoformat()
PAST = (datetime.date.today() - datetime.timedelta(days=9)).isoformat()


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


def propose(table, who, expect=201, **fields):
    return table.call("POST", URL, who, expect, **{"title": "The Sunken Keep", **fields})


def change(table, session, who, expect=200, **fields):
    return table.call("PATCH", f"{URL}/{session['id']}", who, expect, **fields)


def join(table, session, who, whom=None, expect=200):
    return table.call("PUT", f"{URL}/{session['id']}/players/{(whom or who).id}", who, expect)


def drop(table, session, who, whom=None, expect=200):
    return table.call("DELETE", f"{URL}/{session['id']}/players/{(whom or who).id}", who, expect)


def attend(table, session, who, *people, expect=200, **fields):
    return table.call(
        "PUT",
        f"{URL}/{session['id']}/attendance",
        who,
        expect,
        user_ids=[p.id for p in people],
        **fields,
    )


def listed(table, who, state="open", **params):
    query = "&".join(f"{k}={v}" for k, v in {"state": state, **params}.items())
    return table.get(f"{URL}?{query}", who)


def ids(session, **wanted):
    return [
        p["user_id"] for p in session["players"] if all(p[k] == v for k, v in wanted.items())
    ]


class TestProposing:
    def test_a_player_proposes_and_everyone_sees_it(self, table):
        made = propose(table, table.player, details="Past the old bridge", seats=4, join=True)
        assert made["status"] == "proposed"
        assert made["created_by"]["user_id"] == table.player.id
        assert ids(made, waiting=False) == [table.player.id]
        for who in (table.owner, table.cogm, table.player):
            assert listed(table, who)["sessions"][0]["id"] == made["id"]

    def test_only_a_gm_schedules_or_records_one(self, table):
        for fields in (
            {"status": "scheduled", "session_date": SOON},
            {"status": "played", "session_date": PAST, "attended": [table.player.id]},
            {"gm_id": table.owner.id},
        ):
            propose(table, table.player, 403, **fields)
            assert propose(table, table.cogm, 201, **fields)

    def test_it_is_not_for_outsiders_or_personal_campaigns(self, table, client, admin_headers):
        stranger = make_person(client, admin_headers)
        table.get(URL, stranger, 403)
        propose(table, stranger, 403)
        personal = client.post(
            "/api/campaigns", json={"name": "Alone"}, headers=table.player.headers
        ).json()
        resp = client.get(f"/api/campaigns/{personal['id']}{URL}", headers=table.player.headers)
        assert resp.status_code == 400

    @pytest.mark.parametrize(
        "fields, status",
        [
            ({"title": "   "}, 422),
            ({"session_date": "tomorrow"}, 400),
            ({"session_date": "2999-01-01"}, 400),
            ({"session_date": SOON, "time_local": "26:00"}, 400),
            ({"session_date": SOON, "time_local": "19:30", "timezone": "Mars/Base"}, 400),
            ({"seats": 0}, 422),
            ({"details": "Beware: ||it is a trap||"}, 422),
            ({"status": "scheduled"}, 400),
            ({"status": "proposed", "attended": ["x"]}, 400),
            ({"gm_id": "nobody"}, 400),
        ],
    )
    def test_what_is_refused(self, table, fields, status):
        propose(table, table.owner, status, **fields)
        assert listed(table, table.owner)["total"] == 0

    def test_a_time_is_kept_with_its_zone_and_told_in_utc(self, table):
        made = propose(
            table, table.player,
            session_date="2027-01-15", time_local="19:30", timezone="America/New_York",
        )
        assert made["starts_at"] == "2027-01-16T00:30:00Z"
        # A time without a day says nothing, and without a zone it can't be placed.
        assert propose(table, table.player, time_local="19:30")["time_local"] is None
        floating = propose(table, table.player, session_date=SOON, time_local="9:30")
        assert (floating["time_local"], floating["starts_at"]) == ("09:30", None)

    def test_a_campaign_has_only_so_many_ahead(self, table, monkeypatch):
        monkeypatch.setattr("backend.routers.campaigns.game_sessions.MAX_OPEN_SESSIONS", 1)
        propose(table, table.player)
        propose(table, table.player, 409)
        propose(table, table.owner, 201, status="played", session_date=PAST)

    def test_no_one_player_can_fill_it(self, table, monkeypatch):
        monkeypatch.setattr("backend.routers.campaigns.game_sessions.MAX_OWN_PROPOSALS", 1)
        made = propose(table, table.player)
        propose(table, table.player, 409)
        propose(table, table.join())
        for _ in range(2):
            propose(table, table.owner)
        # One that is scheduled no longer counts.
        change(table, made, table.owner, status="scheduled", session_date=SOON)
        propose(table, table.player)


class TestChanging:
    def test_its_author_rewrites_a_proposal_until_it_is_scheduled(self, table):
        made = propose(table, table.player, seats=3)
        other = table.join()
        change(table, made, other, 403, title="Mine now")
        changed = change(table, made, table.player, title="The Drowned Keep", seats=None)
        assert (changed["title"], changed["seats"]) == ("The Drowned Keep", None)
        assert changed["can_edit"]
        change(table, made, table.player, 403, status="scheduled", session_date=SOON)
        change(table, made, table.player, 403, gm_id=table.owner.id)

        scheduled = change(
            table, made, table.cogm, status="scheduled", session_date=SOON, gm_id=table.cogm.id
        )
        assert scheduled["gm"]["user_id"] == table.cogm.id
        change(table, made, table.player, 403, title="Too late")
        assert listed(table, table.player)["sessions"][0]["can_edit"] is False
        assert listed(table, table.owner)["sessions"][0]["can_edit"] is True

    def test_a_scheduled_one_needs_its_date(self, table):
        made = propose(table, table.player)
        change(table, made, table.owner, 400, status="scheduled")
        change(table, made, table.owner, status="scheduled", session_date=SOON)
        change(table, made, table.owner, 400, session_date=None)
        change(table, made, table.owner, 422, status=None)
        change(table, made, table.owner, 422, status="played")
        assert listed(table, table.owner)["sessions"][0]["session_date"] == SOON

    def test_only_a_gm_of_the_campaign_runs_it(self, table):
        made = propose(table, table.player, join=True)
        change(table, made, table.owner, 400, gm_id=table.player.id)
        # A GM who had signed up to play runs it instead.
        join(table, made, table.cogm)
        run = change(table, made, table.owner, gm_id=table.cogm.id)
        assert ids(run) == [table.player.id]
        join(table, made, table.cogm, expect=400)

    def test_withdrawing_and_removing(self, table):
        first, second = propose(table, table.player), propose(table, table.player)
        path = f"{URL}/{first['id']}"
        table.call("DELETE", path, table.join(), 403)
        table.call("DELETE", path, table.player, 204)
        table.call("DELETE", path, table.player, 404)
        change(table, second, table.owner, status="scheduled", session_date=SOON)
        table.call("DELETE", f"{URL}/{second['id']}", table.player, 403)
        table.call("DELETE", f"{URL}/{second['id']}", table.owner, 204)

    def test_an_archived_campaign_takes_none(self, table):
        made = propose(table, table.player)
        table.call("PUT", "/archive", table.owner, archived=True)
        join(table, made, table.player, expect=409)
        assert listed(table, table.player)["total"] == 1


class TestSigningUp:
    def test_the_first_ones_get_the_seats_and_the_rest_wait(self, table):
        people = [table.player, table.join(), table.join()]
        made = propose(table, table.owner, seats=2)
        for person in people:
            session = join(table, made, person)
        assert ids(session, waiting=False) == [p.id for p in people[:2]]
        assert ids(session, waiting=True) == [people[2].id]
        # Signing up again keeps the place.
        assert ids(join(table, made, people[0])) == [p.id for p in people]

        session = drop(table, made, people[0])
        assert ids(session, waiting=False) == [p.id for p in people[1:]]
        assert ids(drop(table, made, people[0])) == [p.id for p in people[1:]]

    def test_a_gm_signs_others_up_and_nobody_else_does(self, table, client, admin_headers):
        other = table.join()
        made = propose(table, table.player)
        join(table, made, table.player, other, expect=403)
        assert ids(join(table, made, table.cogm, other)) == [other.id]
        drop(table, made, table.player, other, expect=403)
        assert ids(drop(table, made, table.cogm, other)) == []
        join(table, made, table.cogm, make_person(client, admin_headers), expect=404)

    def test_a_gm_chooses_several_at_once(self, table, client, admin_headers):
        first, second, late = table.join(), table.join(), table.join()
        made = propose(table, table.player, join=True, seats=2)
        path = f"{URL}/{made['id']}/players"
        join(table, made, late)
        add = [second.id, first.id, second.id, late.id]
        table.call("PATCH", path, table.player, 403, add=add)
        chosen = table.call("PATCH", path, table.cogm, add=add, remove=[table.player.id, "nobody"])
        # Whoever signed up in the meantime keeps their place.
        assert ids(chosen, waiting=False) == [late.id, second.id]
        assert ids(chosen, waiting=True) == [first.id]
        stranger = make_person(client, admin_headers)
        table.call("PATCH", path, table.cogm, 404, add=[stranger.id])
        change(table, made, table.owner, status="cancelled")
        table.call("PATCH", path, table.cogm, 409, add=[table.player.id])

    def test_it_closes_once_played_or_called_off(self, table):
        made = propose(table, table.player, join=True)
        change(table, made, table.owner, status="cancelled")
        join(table, made, table.owner, expect=409)
        change(table, made, table.owner, status="proposed")
        assert ids(join(table, made, table.owner)) == [table.player.id, table.owner.id]


class TestAttendance:
    def test_who_came_and_who_ran_it(self, table):
        absent, walk_in = table.join(), table.join()
        made = propose(
            table, table.owner, status="scheduled", session_date=PAST, gm_id=table.owner.id
        )
        for person in (table.player, absent):
            join(table, made, person)
        attend(table, made, table.player, table.player, expect=403)
        played = attend(
            table, made, table.cogm, table.player, walk_in, table.cogm, gm_id=table.cogm.id
        )
        assert played["status"] == "played"
        assert played["gm"]["user_id"] == table.cogm.id
        assert ids(played, attended=True) == [table.player.id, walk_in.id]
        assert ids(played, attended=False) == [absent.id]
        assert ids(played, signed_up=False) == [walk_in.id]
        # A correction replaces the list, and leaves the GM alone.
        again = attend(table, made, table.owner, absent)
        assert ids(again, attended=True) == [absent.id]
        assert walk_in.id not in ids(again)
        assert again["gm"]["user_id"] == table.cogm.id

    def test_going_back_forgets_it(self, table):
        walk_in = table.join()
        made = propose(
            table, table.owner, status="played", session_date=PAST,
            attended=[walk_in.id, table.owner.id], gm_id=table.owner.id,
        )
        assert ids(made, attended=True) == [walk_in.id]
        assert change(table, made, table.owner, status="scheduled")["players"] == []

    def test_what_is_refused(self, table, client, admin_headers):
        made = propose(table, table.player)
        attend(table, made, table.owner, table.player, expect=400)
        change(table, made, table.owner, session_date=PAST)
        attend(table, made, table.owner, make_person(client, admin_headers), expect=404)
        attend(table, made, table.owner, expect=400, gm_id=table.player.id)
        assert listed(table, table.owner)["sessions"][0]["status"] == "proposed"

    def test_the_regular_schedules_answers_say_whom_to_expect(self, table):
        table.call("PUT", f"/availability/{PAST}", table.player, status="unavailable")
        found = table.get(f"/availability/{PAST}", table.owner)
        assert found["answers"] == [{"user_id": table.player.id, "status": "unavailable"}]
        table.get("/availability/lately", table.owner, 400)
        # Not somebody who has left since.
        table.call("DELETE", f"/members/{table.player.id}", table.owner, 204)
        assert table.get(f"/availability/{PAST}", table.owner)["answers"] == []


class TestLists:
    def test_scheduled_by_date_then_proposals_then_the_past_latest_first(self, table):
        propose(table, table.player, title="Someday")
        for title, status, date in (
            ("Second", "scheduled", LATER),
            ("First", "scheduled", SOON),
            ("Older", "played", "2026-01-05"),
            ("Newer", "played", "2026-02-05"),
        ):
            propose(table, table.owner, title=title, status=status, session_date=date)
        titles = [s["title"] for s in listed(table, table.player)["sessions"]]
        assert titles == ["First", "Second", "Someday"]
        page = listed(table, table.player, "past", limit=1, offset=1)
        assert ([s["title"] for s in page["sessions"]], page["total"]) == (["Older"], 2)


class TestReports:
    def _played(self, table, *people, **fields):
        return propose(
            table, table.owner, status="played", session_date=PAST,
            attended=[p.id for p in people], **fields,
        )

    def test_those_who_were_there_write_for_everyone(self, table):
        away = table.join()
        made = self._played(table, table.player)
        path = f"{URL}/{made['id']}/reports"
        table.call("POST", path, away, 403)
        first = table.call("POST", path, table.player, 201)["page_id"]
        table.call("POST", path, table.cogm, 201)
        session = listed(table, away, "past")["sessions"][0]
        assert not session["can_report"]
        assert session["reports"][0] == {
            "page_id": first,
            "title": f"The Sunken Keep - {PAST}",
            "author_name": table.player.username,
        }
        assert session["reports"][1]["title"] == f"The Sunken Keep - {PAST} ({table.cogm.username})"
        page = table.get(f"/wiki/{first}", away)
        assert (page["page_type"], page["session_date"]) == ("session", PAST)

    def test_one_made_private_or_thrown_away_is_not_listed_until_it_is_back(self, table):
        made = self._played(table, table.player)
        page = table.call("POST", f"{URL}/{made['id']}/reports", table.player, 201)["page_id"]

        def seen(who):
            return [r["page_id"] for r in listed(table, who, "past")["sessions"][0]["reports"]]

        table.call("PATCH", f"/wiki/{page}", table.player, visibility="gm")
        assert (seen(table.owner), seen(table.player)) == ([], [page])
        table.call("DELETE", f"/wiki/{page}", table.player, 204)
        assert seen(table.player) == []
        trashed = table.get("/wiki/trash", table.player)
        row = next(r for r in trashed if r["title"].startswith("The Sunken Keep"))
        table.call("POST", f"/wiki/trash/{row['id']}/restore", table.player)
        assert seen(table.player) == [page]
        # Removing the session leaves the page.
        table.call("DELETE", f"{URL}/{made['id']}", table.owner, 204)
        assert table.get(f"/wiki/{page}", table.player)["title"].startswith("The Sunken Keep")

    def test_asking_again_gives_the_one_already_started(self, table):
        path = f"{URL}/{self._played(table, table.player)['id']}/reports"
        page = table.call("POST", path, table.player, 201)
        assert table.call("POST", path, table.player, 201) == page
        assert table.call("POST", path, table.owner, 201) != page

    def test_a_title_no_page_could_have(self, table):
        made = self._played(table, table.player, title="Keep [part 2] | finale")
        path = f"{URL}/{made['id']}/reports"
        table.call("POST", path, table.player, 201)
        table.call("POST", path, table.owner, 201)
        titles = [r["title"] for r in listed(table, table.owner, "past")["sessions"][0]["reports"]]
        assert titles == [
            f"Keep part 2 finale - {PAST}",
            f"Keep part 2 finale - {PAST} ({table.owner.username})",
        ]

    def test_a_long_title_leaves_room_for_the_second_author(self, table):
        second = table.join(username="u" * 37 + uuid.uuid4().hex[:8])
        made = self._played(table, table.player, second, title="T" * 200)
        path = f"{URL}/{made['id']}/reports"
        table.call("POST", path, table.player, 201)
        page = table.call("POST", path, second, 201)["page_id"]
        title = table.get(f"/wiki/{page}", second)["title"]
        assert len(title) == 255
        assert title.endswith(f"T - {PAST} ({second.username[:40]})")

    def test_a_failure_leaves_no_page_behind(self, table, monkeypatch):
        made = self._played(table, table.player)
        path = f"{URL}/{made['id']}/reports"
        pages = len(table.get("/wiki", table.player))

        def fail(_session):
            raise RuntimeError("the disk is full")

        with monkeypatch.context() as broken:
            broken.setattr("backend.routers.campaigns.game_sessions.touch", fail)
            with pytest.raises(RuntimeError):
                table.call("POST", path, table.player)
        assert len(table.get("/wiki", table.player)) == pages
        table.call("POST", path, table.player, 201)
        assert len(table.get("/wiki", table.player)) == pages + 1

    def test_a_page_gone_for_good_is_forgotten(self, table):
        path = f"{URL}/{self._played(table, table.player)['id']}/reports"
        purged = table.call("POST", path, table.player, 201)["page_id"]
        private = table.call("POST", path, table.owner, 201)["page_id"]
        table.call("DELETE", f"/wiki/{purged}", table.player, 204)
        table.call("DELETE", f"/wiki/trash/{purged}", table.player, 204)
        table.call("PATCH", f"/wiki/{private}", table.owner, visibility="gm")
        db = SessionLocal()
        try:
            delete_unreadable_pages(db, table.owner.id)
            db.commit()
            assert db.get(WikiPage, private) is None
            left = db.query(GameSessionReport).filter(
                GameSessionReport.page_id.in_([purged, private])
            )
            assert left.count() == 0
        finally:
            db.close()

    def test_not_before_it_was_played(self, table):
        made = propose(table, table.owner, status="scheduled", session_date=SOON)
        table.call("POST", f"{URL}/{made['id']}/reports", table.owner, 409)


class TestLeaving:
    def test_a_member_who_goes_gives_up_their_place_but_stays_on_the_record(self, table):
        ahead = propose(table, table.player, join=True)
        behind = propose(
            table, table.owner, status="played", session_date=PAST, attended=[table.player.id]
        )
        table.call("DELETE", f"/members/{table.player.id}", table.owner, 204)
        assert ids(listed(table, table.owner)["sessions"][0]) == []
        # Correcting the record keeps somebody who has left since.
        assert ids(attend(table, behind, table.owner, table.player)) == [table.player.id]
        join(table, ahead, table.owner, table.player, expect=404)

    @pytest.mark.parametrize("how", ["demoted", "removed"])
    def test_a_gm_no_longer_one_runs_nothing_ahead(self, table, how):
        fields = {"gm_id": table.cogm.id}
        propose(table, table.owner, status="scheduled", session_date=SOON, **fields)
        propose(table, table.owner, status="played", session_date=PAST, **fields)
        if how == "demoted":
            table.call("PUT", f"/members/{table.cogm.id}/role", table.owner, role="player")
        else:
            table.call("DELETE", f"/members/{table.cogm.id}", table.owner, 204)
        assert listed(table, table.owner)["sessions"][0]["gm"] is None
        past = listed(table, table.owner, "past")["sessions"][0]
        assert past["gm"]["user_id"] == table.cogm.id
        attend(table, past, table.owner, table.player)

    def test_a_guest_in_two_campaigns_gives_up_their_place_in_one(
        self, table, client, admin_headers
    ):
        client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
        guest = table.call("POST", "/guests", table.owner, 201, nickname="Passer-by")
        elsewhere = make_table(client, admin_headers)
        made = propose(table, table.player, seats=1)
        db = SessionLocal()
        try:
            member = db.get(CampaignMember, guest["id"])
            guest_id = member.user_id
            db.add(
                CampaignMember(
                    campaign_id=elsewhere.id, user_id=guest_id, status="accepted", is_guest=True
                )
            )
            db.commit()
        finally:
            db.close()
        table.call("PUT", f"{URL}/{made['id']}/players/{guest_id}", table.owner)
        join(table, made, table.player)
        table.call("DELETE", f"/guests/{guest['id']}", table.owner, 204)
        assert ids(listed(table, table.owner)["sessions"][0], waiting=False) == [table.player.id]

    def test_a_merge_keeps_the_better_of_two_places(self, table):
        other, third = table.join(), table.join()
        ahead = propose(table, table.owner)
        for who in (other, third, table.player):
            join(table, ahead, who)
        played = propose(table, table.owner, status="scheduled", session_date=PAST)
        join(table, played, table.player)
        attend(table, played, table.owner, other)
        self._merge(other, table.player)
        assert ids(listed(table, table.owner)["sessions"][0]) == [table.player.id, third.id]
        past = listed(table, table.owner, "past")["sessions"][0]
        assert ids(past, attended=True, signed_up=True) == [table.player.id]

    def test_a_merge_brings_no_place_the_account_may_not_have(self, table, client, admin_headers):
        other, invited = table.join(), make_person(client, admin_headers)
        table.call("POST", "/invite", table.owner, 201, user_id=invited.id)
        run = propose(
            table, table.owner, status="scheduled", session_date=SOON, gm_id=table.cogm.id
        )
        join(table, run, other)
        self._merge(table.cogm, table.player)
        self._merge(other, invited)
        session = listed(table, table.owner)["sessions"][0]
        assert (session["gm"], session["players"]) == (None, [])

    @staticmethod
    def _merge(source, target):
        db = SessionLocal()
        try:
            reassign_user_data(db, source.id, target.id)
            db.commit()
        finally:
            db.close()

    def test_accounts_merged_and_deleted(self, table):
        other = table.join()
        both = propose(table, table.player, join=True)
        join(table, both, other)
        propose(table, table.owner, status="played", session_date=PAST, attended=[other.id])
        db = SessionLocal()
        try:
            reassign_user_data(db, other.id, table.player.id)
            db.commit()
            assert ids(listed(table, table.owner)["sessions"][0]) == [table.player.id]
            assert ids(listed(table, table.owner, "past")["sessions"][0]) == [table.player.id]
            delete_user_sessions(db, table.player.id)
            purge_user_data(db, table.player.id)
            db.delete(db.get(User, table.player.id))
            db.commit()
        finally:
            db.close()
        session = listed(table, table.owner)["sessions"][0]
        assert (session["created_by"], session["players"]) == (None, [])

    def test_a_deleted_campaign_takes_them_with_it(self, table):
        made = propose(table, table.player, join=True)
        table.call("DELETE", "", table.owner, 204)
        db = SessionLocal()
        try:
            assert db.get(GameSession, made["id"]) is None
            left = db.query(GameSessionPerson).filter_by(game_session_id=made["id"]).count()
            assert left == 0
        finally:
            db.close()


class TestCalendarAndNextSession:
    def _next(self, table, who):
        return table.get("", who)["next_session"]

    def _feed(self, table, who):
        resp = table.client.get(table.url("/calendar.ics"), headers=who.headers)
        assert resp.status_code == 200
        return resp.text.replace("\r\n ", "")

    def test_only_for_those_with_a_part_in_it(self, table):
        waiting = table.join()
        made = propose(
            table, table.owner, status="scheduled", session_date=SOON, seats=1,
            time_local="19:30", timezone="Europe/Paris", gm_id=table.cogm.id, details="Bring rope",
        )
        join(table, made, table.player)
        join(table, made, waiting)
        for who, date in (
            (table.player, SOON), (table.cogm, SOON), (table.owner, None), (waiting, None),
        ):
            assert self._next(table, who) == date
            assert ("The Sunken Keep" in self._feed(table, who)) is (date is not None)
        feed = self._feed(table, table.player)
        assert f"DTSTART;TZID=Europe/Paris:{SOON.replace('-', '')}T193000" in feed
        assert "Bring rope" in feed

        change(table, made, table.cogm, status="cancelled")
        assert self._next(table, table.player) is None
        assert "STATUS:CANCELLED" in self._feed(table, table.player)

    def test_the_earlier_of_it_and_the_regular_schedule(self, table):
        made = propose(table, table.owner, status="scheduled", session_date=LATER)
        join(table, made, table.player)
        db = SessionLocal()
        try:
            db.add(
                CampaignSchedule(
                    campaign_id=table.id,
                    definition={"frequency": "custom", "custom_dates": [SOON]},
                    enabled=True,
                )
            )
            db.commit()
        finally:
            db.close()
        assert self._next(table, table.player) == SOON
        assert self._next(table, table.owner) == SOON


class TestLiveUpdates:
    def test_the_table_hears_of_every_change(self, table, monkeypatch):
        seen = []
        monkeypatch.setattr(capture, "publish", seen.append)
        made = propose(table, table.player)
        join(table, made, table.player)
        drop(table, made, table.player)
        change(table, made, table.owner, title="Elsewhere")
        table.call("DELETE", f"{URL}/{made['id']}", table.owner, 204)
        told = [e for e in seen if e.type == capture.GAME_SESSIONS_UPDATED]
        assert len(told) == 5
        assert all(e.data == {"campaign_id": table.id} for e in told)
        assert {frozenset(e.users) for e in told} == {
            frozenset({table.owner.id, table.cogm.id, table.player.id})
        }


def test_a_large_table_costs_the_same_queries(table):
    from sqlalchemy import event

    from backend.config import engine

    db = SessionLocal()
    try:
        people = [
            User(
                id=str(uuid.uuid4()), username=f"crowd-{uuid.uuid4().hex[:10]}",
                role="player",
            )
            for _ in range(40)
        ]
        db.add_all(people)
        db.flush()
        crowd = [p.id for p in people]
    finally:
        db.commit()
        db.close()

    def add(count):
        session = SessionLocal()
        try:
            for i in range(count):
                row = GameSession(campaign_id=table.id, title=f"Outing {i}")
                row.people = [
                    GameSessionPerson(user_id=uid, signed_up_at=datetime.datetime(2026, 1, 1))
                    for uid in crowd
                ]
                session.add(row)
            session.commit()
        finally:
            session.close()

    def cost():
        count = [0]

        def on_execute(*_args):
            count[0] += 1

        event.listen(engine, "before_cursor_execute", on_execute)
        try:
            found = listed(table, table.player, limit=100)
        finally:
            event.remove(engine, "before_cursor_execute", on_execute)
        return count[0], found

    add(1)
    small, _ = cost()
    add(20)
    large, found = cost()
    assert large == small
    assert len(found["sessions"][-1]["players"]) == 40

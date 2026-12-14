"""A wiki page's history: its earlier versions, and restoring one (issue #1090).

Every save that changes a page's title or text is kept, a run of quick saves by
one person folded into one version. History follows the page's own rules: whoever
reads the page reads its history, without the GM's secrets unless they are the
GM, and a version saved while the page was its author's alone stays theirs.
Restoring is a save, recorded in turn so it can be undone.
"""

import datetime
import uuid

import pytest

from backend.config import SessionLocal
from backend.models import WikiPageRevision
from backend.services.campaigns import wiki_history


def uid():
    return uuid.uuid4().hex[:8]


@pytest.fixture()
def cid(client, gm_headers, player_headers, player_id):
    c = client.post(
        "/api/campaigns",
        json={"name": f"History {uid()}", "is_gm_campaign": True},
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


def _save(client, headers, cid, pid, **kwargs):
    resp = client.patch(f"/api/campaigns/{cid}/wiki/{pid}", json=kwargs, headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _history(client, headers, cid, pid):
    resp = client.get(f"/api/campaigns/{cid}/wiki/{pid}/history", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _version(client, headers, cid, pid, rid):
    resp = client.get(f"/api/campaigns/{cid}/wiki/{pid}/history/{rid}", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _restore(client, headers, cid, pid, rid):
    return client.post(f"/api/campaigns/{cid}/wiki/{pid}/history/{rid}/restore", headers=headers)


def _body(client, headers, cid, pid):
    return client.get(f"/api/campaigns/{cid}/wiki/{pid}", headers=headers).json()["body"]


def _age_revisions(pid, minutes):
    """Move a page's revisions `minutes` into the past, as if saved then."""
    db = SessionLocal()
    try:
        for rev in db.query(WikiPageRevision).filter_by(page_id=pid):
            delta = datetime.timedelta(minutes=minutes)
            rev.created_at = rev.created_at - delta
            rev.updated_at = rev.updated_at - delta
        db.commit()
    finally:
        db.close()


class TestRecording:
    def test_a_new_page_starts_its_history(self, client, gm_headers, gm_id, cid):
        page = _create(client, gm_headers, cid, body="First draft")
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        assert len(revisions) == 1
        assert revisions[0]["edited_by_id"] == gm_id
        assert revisions[0]["edited_by_name"]
        assert revisions[0]["is_current"] is True

    def test_quick_saves_by_one_person_fold_into_one_version(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="One")
        _save(client, gm_headers, cid, page["id"], body="One two")
        _save(client, gm_headers, cid, page["id"], body="One two three", autosave=True)
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        assert len(revisions) == 1
        latest = _version(client, gm_headers, cid, page["id"], revisions[0]["id"])
        assert latest["body"] == "One two three"

    def test_a_save_after_the_window_starts_a_new_version(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="Morning notes")
        _age_revisions(page["id"], 11)
        _save(client, gm_headers, cid, page["id"], body="Evening notes")
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        assert len(revisions) == 2
        older = _version(client, gm_headers, cid, page["id"], revisions[1]["id"])
        assert older["body"] == "Morning notes"
        assert [r["is_current"] for r in revisions] == [True, False]

    def test_another_persons_save_is_its_own_version(
        self, client, gm_headers, player_headers, player_id, cid
    ):
        page = _create(client, gm_headers, cid, body="Party plan", visibility="group")
        _save(client, player_headers, cid, page["id"], body="Party plan, amended")
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        assert [r["edited_by_id"] for r in revisions][0] == player_id
        assert len(revisions) == 2

    def test_a_rename_is_a_version(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, title="Old name", body="Same")
        _age_revisions(page["id"], 11)
        _save(client, gm_headers, cid, page["id"], title="New name")
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        assert [r["title"] for r in revisions] == ["New name", "Old name"]

    def test_a_change_to_anything_else_is_not(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="Text")
        _age_revisions(page["id"], 11)
        _save(client, gm_headers, cid, page["id"], icon="user", session_date="2026-01-02")
        assert len(_history(client, gm_headers, cid, page["id"])["revisions"]) == 1

    def test_a_page_from_before_history_keeps_its_old_text(self, client, gm_headers, gm_id, cid):
        page = _create(client, gm_headers, cid, body="Written long ago")
        db = SessionLocal()
        try:
            db.query(WikiPageRevision).filter_by(page_id=page["id"]).delete()
            db.commit()
        finally:
            db.close()
        _save(client, gm_headers, cid, page["id"], body="Rewritten")
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        assert len(revisions) == 2
        assert revisions[0]["edited_by_id"] == gm_id
        assert revisions[1]["edited_by_id"] is None
        old = _version(client, gm_headers, cid, page["id"], revisions[1]["id"])
        assert old["body"] == "Written long ago"

    def test_text_a_rename_rewrote_is_kept_before_the_next_save(self, client, gm_headers, cid):
        target = _create(client, gm_headers, cid, title="Old town", body="x")
        page = _create(client, gm_headers, cid, body="Go to [[Old town]].")
        _save(client, gm_headers, cid, target["id"], title="New town")
        # The rename rewrote the link without a save of the page's own.
        _save(client, gm_headers, cid, page["id"], body="Go to [[New town]] at dawn.")
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        bodies = [_version(client, gm_headers, cid, page["id"], r["id"])["body"] for r in revisions]
        assert bodies == ["Go to [[New town]] at dawn.", "Go to [[New town]].", "Go to [[Old town]]."]
        assert revisions[1]["edited_by_id"] is None

    def test_a_stubs_empty_start_is_not_kept(self, client, gm_headers, cid):
        _create(client, gm_headers, cid, title="Index", body=f"See [[Stub {uid()}]].")
        stub = next(
            p for p in client.get(f"/api/campaigns/{cid}/wiki", headers=gm_headers).json()
            if p["title"].startswith("Stub ")
        )
        _save(client, gm_headers, cid, stub["id"], body="Filled in")
        revisions = _history(client, gm_headers, cid, stub["id"])["revisions"]
        assert len(revisions) == 1 and revisions[0]["is_current"]

    def test_the_oldest_versions_go_past_the_cap(self, client, gm_headers, cid, monkeypatch):
        monkeypatch.setattr(wiki_history, "MAX_REVISIONS_PER_PAGE", 2)
        page = _create(client, gm_headers, cid, body="v1")
        for body in ("v2", "v3"):
            _age_revisions(page["id"], 11)
            _save(client, gm_headers, cid, page["id"], body=body)
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        bodies = [_version(client, gm_headers, cid, page["id"], r["id"])["body"] for r in revisions]
        assert bodies == ["v3", "v2"]


class TestReading:
    def test_a_player_reads_versions_without_the_gms_secrets(
        self, client, gm_headers, player_headers, cid
    ):
        page = _create(
            client, gm_headers, cid, body="Open. ||The duke is a doppelganger|| Rest.",
            visibility="group",
        )
        rid = _history(client, player_headers, cid, page["id"])["revisions"][0]["id"]
        assert "doppelganger" not in _version(client, player_headers, cid, page["id"], rid)["body"]
        assert "doppelganger" in _version(client, gm_headers, cid, page["id"], rid)["body"]

    def test_drafts_saved_before_sharing_stay_the_authors(
        self, client, gm_headers, player_headers, cid
    ):
        page = _create(client, gm_headers, cid, body="Private draft", visibility="gm")
        _age_revisions(page["id"], 11)
        _save(client, gm_headers, cid, page["id"], body="Ready for the party", visibility="group")
        mine = _history(client, gm_headers, cid, page["id"])["revisions"]
        theirs = _history(client, player_headers, cid, page["id"])["revisions"]
        assert len(mine) == 2
        assert len(theirs) == 1
        draft = mine[1]["id"]
        resp = client.get(
            f"/api/campaigns/{cid}/wiki/{page['id']}/history/{draft}", headers=player_headers
        )
        assert resp.status_code == 404
        assert _restore(client, player_headers, cid, page["id"], draft).status_code == 404

    def test_someone_who_cannot_read_the_page_cannot_read_its_history(
        self, client, gm_headers, player_headers, cid
    ):
        page = _create(client, gm_headers, cid, body="Mine alone", visibility="gm")
        resp = client.get(f"/api/campaigns/{cid}/wiki/{page['id']}/history", headers=player_headers)
        assert resp.status_code == 403

    def test_unknown_page_and_version(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid)
        assert client.get(
            f"/api/campaigns/{cid}/wiki/nope/history", headers=gm_headers
        ).status_code == 404
        assert client.get(
            f"/api/campaigns/{cid}/wiki/{page['id']}/history/nope", headers=gm_headers
        ).status_code == 404

    def test_a_reader_is_not_offered_a_restore(
        self, client, gm_headers, player_headers, player_id, cid
    ):
        page = _create(
            client, gm_headers, cid, body="Read only", visibility="members",
            shared_user_ids=[player_id],
        )
        assert _history(client, player_headers, cid, page["id"])["can_restore"] is False
        assert _history(client, gm_headers, cid, page["id"])["can_restore"] is True


class TestRestoring:
    def test_restore_puts_back_the_title_and_text(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, title="Keep", body="The good text")
        _age_revisions(page["id"], 11)
        _save(client, gm_headers, cid, page["id"], title="Oops", body="Vandalised")
        old = _history(client, gm_headers, cid, page["id"])["revisions"][1]
        resp = _restore(client, gm_headers, cid, page["id"], old["id"])
        assert resp.status_code == 200, resp.text
        assert resp.json()["title"] == "Keep"
        assert _body(client, gm_headers, cid, page["id"]) == "The good text"

    def test_a_restore_is_a_version_of_its_own(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="A")
        _age_revisions(page["id"], 11)
        _save(client, gm_headers, cid, page["id"], body="B")
        first = _history(client, gm_headers, cid, page["id"])["revisions"][1]["id"]
        _restore(client, gm_headers, cid, page["id"], first)
        revisions = _history(client, gm_headers, cid, page["id"])["revisions"]
        # B is kept, though the restore came within a minute of it.
        assert len(revisions) == 3
        bodies = [_version(client, gm_headers, cid, page["id"], r["id"])["body"] for r in revisions]
        assert bodies == ["A", "B", "A"]

    def test_a_players_restore_keeps_the_gms_current_secrets(
        self, client, gm_headers, player_headers, cid
    ):
        page = _create(client, gm_headers, cid, body="Intro. Old text.", visibility="group")
        _age_revisions(page["id"], 11)
        _save(client, gm_headers, cid, page["id"], body="Intro. ||Secret plan|| New text.")
        old = _history(client, player_headers, cid, page["id"])["revisions"][1]["id"]
        resp = _restore(client, player_headers, cid, page["id"], old)
        assert resp.status_code == 200, resp.text
        stored = _body(client, gm_headers, cid, page["id"])
        assert "Secret plan" in stored
        assert "Old text." in stored
        assert "Secret plan" not in _body(client, player_headers, cid, page["id"])

    def test_restoring_needs_write_access(
        self, client, gm_headers, player_headers, player_id, cid
    ):
        page = _create(
            client, gm_headers, cid, body="Look, don't touch", visibility="members",
            shared_user_ids=[player_id],
        )
        rid = _history(client, player_headers, cid, page["id"])["revisions"][0]["id"]
        assert _restore(client, player_headers, cid, page["id"], rid).status_code == 403

    def test_a_locked_campaign_offers_no_restore(
        self, client, gm_headers, admin_headers, player_headers, gm_id, cid
    ):
        page = _create(client, gm_headers, cid, body="Group notes", visibility="group")
        client.patch(f"/api/users/{gm_id}", json={"campaign_access": False}, headers=admin_headers)
        try:
            assert _history(client, player_headers, cid, page["id"])["can_restore"] is False
        finally:
            client.patch(
                f"/api/users/{gm_id}", json={"campaign_access": True}, headers=admin_headers
            )

    def test_an_archived_campaign_refuses_a_restore(self, client, gm_headers, cid):
        page = _create(client, gm_headers, cid, body="Frozen")
        rid = _history(client, gm_headers, cid, page["id"])["revisions"][0]["id"]
        archived = client.put(
            f"/api/campaigns/{cid}/archive", json={"archived": True}, headers=gm_headers
        )
        assert archived.status_code == 200
        assert _history(client, gm_headers, cid, page["id"])["can_restore"] is False
        assert _restore(client, gm_headers, cid, page["id"], rid).status_code == 409

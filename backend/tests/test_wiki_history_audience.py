"""A version saved while a wiki page was shared with named members stays theirs.

History follows the page, but a version is read by the people it was written
for: one saved while the page was the author's alone stays the author's, and
one saved while it was shared with named members stays with those members and
the author, even after the page is opened up or shared with others.
"""

import uuid

import pytest

from backend.config import SessionLocal
from backend.models import WikiPage, WikiPageRevision
from backend.services.campaigns import wiki_history


def uid():
    return uuid.uuid4().hex[:8]


def _player(client, admin_headers):
    name = f"aud_{uid()}"
    resp = client.post(
        "/api/users",
        json={"username": name, "password": "testpass123-long", "role": "player"},
        headers=admin_headers,
    )
    assert resp.status_code == 201, resp.text
    token = client.post(
        "/api/auth/login", json={"username": name, "password": "testpass123-long"}
    ).json()["token"]
    return resp.json()["id"], {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def table(client, admin_headers, gm_headers):
    """A group campaign with two accepted players: (cid, (id1, h1), (id2, h2))."""
    c = client.post(
        "/api/campaigns",
        json={"name": f"Audience {uid()}", "is_gm_campaign": True},
        headers=gm_headers,
    ).json()
    players = []
    for _ in range(2):
        pid, headers = _player(client, admin_headers)
        client.post(f"/api/campaigns/{c['id']}/invite", json={"user_id": pid}, headers=gm_headers)
        resp = client.patch(
            f"/api/campaigns/{c['id']}/members/{pid}", json={"status": "accepted"}, headers=headers
        )
        assert resp.status_code == 200, resp.text
        players.append((pid, headers))
    return c["id"], players[0], players[1]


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
    return resp.json()["revisions"]


def _version(client, headers, cid, pid, rid):
    return client.get(f"/api/campaigns/{cid}/wiki/{pid}/history/{rid}", headers=headers)


def _first_revision(pid):
    db = SessionLocal()
    try:
        return wiki_history.page_revisions(db, pid)[-1].id
    finally:
        db.close()


def test_a_members_version_stays_with_those_it_was_shared_with(client, gm_headers, table):
    cid, (p1, h1), (_p2, h2) = table
    page = _create(
        client, gm_headers, cid, body="for player1 eyes only", visibility="members",
        shared_user_ids=[p1],
    )
    assert client.get(f"/api/campaigns/{cid}/wiki/{page['id']}", headers=h2).status_code == 403
    _save(client, gm_headers, cid, page["id"], body="for everyone", visibility="group")
    rid = _first_revision(page["id"])

    assert _version(client, h2, cid, page["id"], rid).status_code == 404
    assert rid not in [r["id"] for r in _history(client, h2, cid, page["id"])]
    restore = client.post(f"/api/campaigns/{cid}/wiki/{page['id']}/history/{rid}/restore", headers=h2)
    assert restore.status_code == 404

    seen = _version(client, h1, cid, page["id"], rid)
    assert seen.status_code == 200 and seen.json()["body"] == "for player1 eyes only"
    assert _version(client, gm_headers, cid, page["id"], rid).status_code == 200


def test_widening_the_share_list_does_not_widen_older_versions(client, gm_headers, table):
    cid, (p1, h1), (p2, h2) = table
    page = _create(
        client, gm_headers, cid, body="first", visibility="members", shared_user_ids=[p1],
    )
    _save(client, gm_headers, cid, page["id"], shared_user_ids=[p1, p2])
    # The share change alone is no version; the next text is for both.
    _save(client, gm_headers, cid, page["id"], body="second")
    revisions = _history(client, h2, cid, page["id"])
    assert [_version(client, h2, cid, page["id"], r["id"]).json()["body"] for r in revisions] == [
        "second"
    ]
    assert len(_history(client, h1, cid, page["id"])) == 2


def test_narrowing_the_share_list_starts_a_new_version(client, gm_headers, table):
    # A quick save after p2 is dropped is not folded into the version p2 read.
    cid, (p1, h1), (p2, h2) = table
    page = _create(
        client, gm_headers, cid, body="for both", visibility="members", shared_user_ids=[p1, p2],
    )
    _save(client, gm_headers, cid, page["id"], body="for p1 only", shared_user_ids=[p1])
    _save(client, gm_headers, cid, page["id"], visibility="group")
    bodies = [
        _version(client, h2, cid, page["id"], r["id"]).json()["body"]
        for r in _history(client, h2, cid, page["id"])
    ]
    assert bodies == ["for both"]
    assert len(_history(client, gm_headers, cid, page["id"])) == 2


def test_a_members_version_from_before_audiences_were_kept_is_the_authors(
    client, gm_headers, table
):
    cid, (p1, h1), _ = table
    page = _create(client, gm_headers, cid, body="old", visibility="members", shared_user_ids=[p1])
    db = SessionLocal()
    try:
        for rev in db.query(WikiPageRevision).filter_by(page_id=page["id"]):
            rev.shared_with = None
        db.commit()
    finally:
        db.close()
    rid = _first_revision(page["id"])
    assert _version(client, h1, cid, page["id"], rid).status_code == 404
    assert _version(client, gm_headers, cid, page["id"], rid).status_code == 200


def test_the_author_gone_leaves_a_members_version_to_its_members(
    client, gm_headers, gm_id, table
):
    # With the author's account gone the GM stands in for them on the page, but
    # a version shared with named members is not the GM's to read.
    cid, (p1, h1), (p2, h2) = table
    page = _create(client, h1, cid, body="between us", visibility="members", shared_user_ids=[p2])
    rid = _first_revision(page["id"])
    db = SessionLocal()
    try:
        # As removing the author's account leaves it, once the page is open.
        row = db.get(WikiPage, page["id"])
        row.created_by_id = None
        row.visibility = "group"
        db.commit()
    finally:
        db.close()
    assert _version(client, h2, cid, page["id"], rid).status_code == 200
    assert _version(client, gm_headers, cid, page["id"], rid).status_code == 404


def test_a_merge_moves_its_place_among_whom_versions_were_shared_with(client, gm_headers, table):
    from backend.services.campaigns.wiki_pages import reassign_revision_audiences

    cid, (p1, _h1), (p2, _h2) = table
    page = _create(
        client, gm_headers, cid, body="x", visibility="members", shared_user_ids=[p1, p2],
    )
    db = SessionLocal()
    try:
        reassign_revision_audiences(db, p1, p2)
        db.commit()
        rows = db.query(WikiPageRevision).filter_by(page_id=page["id"]).all()
        assert [r.shared_with for r in rows] == [[p2]]
    finally:
        db.close()

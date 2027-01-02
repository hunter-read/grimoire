"""Campaigns with several GMs, for the tests that need one.

Every person is a new account, so a role or a hand-over never touches the
shared ``gm``/``player`` accounts other files rely on.
"""
import uuid
from dataclasses import dataclass
from typing import Any

from backend.config import SessionLocal
from backend.models import WikiPage

_PASSWORD = "several-gms-pass"


@dataclass
class Person:
    id: str
    username: str
    headers: dict


@dataclass
class Table:
    """A group campaign: ``owner``, ``cogm`` (a GM account) and ``player`` (a player's)."""

    client: Any
    admin_headers: dict
    id: str
    owner: Person
    cogm: Person
    player: Person

    def url(self, rest: str = "") -> str:
        return f"/api/campaigns/{self.id}{rest}"

    def call(self, method: str, rest: str, who: Person, expect: int = 200, **json):
        """Call a route of the campaign's as ``who``; the answer, checked."""
        resp = self.client.request(
            method, self.url(rest), json=json or None, headers=who.headers
        )
        assert resp.status_code == expect, f"{resp.status_code}: {resp.text}"
        return resp.json() if resp.content else None

    def get(self, rest: str, who: Person, expect: int = 200):
        return self.call("GET", rest, who, expect)

    def join(self, role: str = "player", as_gm: bool = False, username: str = "") -> Person:
        person = make_person(self.client, self.admin_headers, role, username)
        self.call(
            "POST", "/invite", self.owner, 201, user_id=person.id, role="gm" if as_gm else "player"
        )
        self.call("PATCH", f"/members/{person.id}", person, status="accepted")
        return person

    def page(self, who: Person, **fields) -> dict:
        body = {"title": f"Page {uuid.uuid4().hex[:8]}", "visibility": "group", **fields}
        return self.call("POST", "/wiki", who, 201, **body)

    def body(self, page_id: str, who: Person) -> str:
        return self.get(f"/wiki/{page_id}", who)["body"]

    def member_row(self, person: Person, viewer: Person) -> dict:
        members = self.get("", viewer)["members"]
        rows = [m for m in members if m["user_id"] == person.id]
        assert len(rows) == 1, rows
        return rows[0]


def make_person(client, admin_headers, role: str = "player", username: str = "") -> Person:
    username = username or f"table-{uuid.uuid4().hex[:10]}"
    made = client.post(
        "/api/users",
        json={"username": username, "password": _PASSWORD, "role": role},
        headers=admin_headers,
    )
    assert made.status_code == 201, made.text
    login = client.post("/api/auth/login", json={"username": username, "password": _PASSWORD})
    assert login.status_code == 200, login.text
    return Person(
        made.json()["id"], username, {"Authorization": f"Bearer {login.json()['token']}"}
    )


def make_table(client, admin_headers) -> Table:
    owner = make_person(client, admin_headers, "gm")
    made = client.post(
        "/api/campaigns",
        json={"name": f"Table {uuid.uuid4().hex[:8]}", "is_gm_campaign": True},
        headers=owner.headers,
    )
    assert made.status_code == 201, made.text
    table = Table(client, admin_headers, made.json()["id"], owner, owner, owner)
    table.cogm = table.join("gm", as_gm=True)
    table.player = table.join()
    return table


def stored_body(page_id: str) -> str:
    """A page's body as the database has it, secrets named and all."""
    db = SessionLocal()
    try:
        return db.query(WikiPage.body).filter_by(id=page_id).scalar() or ""
    finally:
        db.close()

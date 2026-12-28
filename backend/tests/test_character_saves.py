"""Saves of one character at the same moment, each keeping what the others wrote.

A sheet's values are one JSON column, saved by merging into what is stored, so
two saves that both read it before either wrote would lose one's fields.
"""
import io
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from backend.config import SessionLocal
from backend.models import Character
from backend.routers.characters import core
from backend.tests._tables import make_table

FIELDS = [f"stat_{n}" for n in range(8)]
SHEET = {
    "id": "saves-demo",
    "name": "Saves Demo",
    "fields": {
        **{name: {"type": "number", "label": name, "default": 0} for name in FIELDS},
        "crest": {"type": "image", "label": "Crest"},
    },
}


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


@pytest.fixture
def sheet(table):
    """The player's character, which both GMs may edit."""
    client = table.client
    for who in (table.owner, table.cogm, table.player):
        client.post("/api/characters/schemas", json={"document": SHEET}, headers=who.headers)
    made = client.post(
        "/api/characters",
        json={"schema_ref": SHEET["id"], "name": "Hero", "campaign_id": table.id},
        headers=table.player.headers,
    )
    assert made.status_code == 200, made.text
    url = f"/api/characters/{made.json()['id']}"
    client.put(url, json={"gm_can_edit": True}, headers=table.player.headers)
    return url


@pytest.fixture
def at_once(monkeypatch):
    """Run every save it is given, holding each until all have read the character."""

    def run(saves):
        all_have_read = threading.Barrier(len(saves), timeout=20)
        coerce = core._coerce_all

        def wait_for_the_rest(document, submitted):
            all_have_read.wait()
            return coerce(document, submitted)

        monkeypatch.setattr(core, "_coerce_all", wait_for_the_rest)
        with ThreadPoolExecutor(len(saves)) as pool:
            answers = [future.result(60) for future in [pool.submit(save) for save in saves]]
        monkeypatch.setattr(core, "_coerce_all", coerce)
        return answers

    return run


def _stored(sheet, who, client):
    return client.get(sheet, headers=who.headers).json()


def test_saves_of_different_fields_all_last(table, sheet, at_once):
    client = table.client
    people = [table.player, table.cogm, table.owner]

    def save(n):
        return lambda: client.put(
            sheet, json={"data": {FIELDS[n]: n + 1}}, headers=people[n % len(people)].headers
        )

    answers = at_once([save(n) for n in range(len(FIELDS))])
    assert [resp.status_code for resp in answers] == [200] * len(FIELDS)
    data = _stored(sheet, table.player, client)["data"]
    assert {name: data[name] for name in FIELDS} == {name: n + 1 for n, name in enumerate(FIELDS)}
    # The last of them answered with everybody's.
    assert max(sum(1 for f in FIELDS if resp.json()["data"].get(f)) for resp in answers) == len(
        FIELDS
    )


def test_so_do_clearing_one_and_renaming(table, sheet, at_once):
    client, headers = table.client, table.player.headers
    client.put(sheet, json={"data": {"stat_0": 5, "stat_1": 6}}, headers=headers)
    at_once(
        [
            lambda: client.put(sheet, json={"unset": ["stat_0"]}, headers=headers),
            lambda: client.put(sheet, json={"data": {"stat_2": 9}}, headers=headers),
            lambda: client.put(sheet, json={"name": "Renamed"}, headers=headers),
        ]
    )
    db = SessionLocal()
    try:
        row = db.get(Character, sheet.rsplit("/", 1)[1])
        assert row.name == "Renamed"
        assert "stat_0" not in row.data
        assert (row.data["stat_1"], row.data["stat_2"]) == (6, 9)
    finally:
        db.close()


def test_a_picture_saved_meanwhile_is_kept(table, sheet, monkeypatch):
    """Its value is stored beside the others, through a route of its own."""
    client, headers = table.client, table.player.headers
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(buffer, "PNG")
    coerce = core._coerce_all

    def upload_after_the_read(document, submitted):
        monkeypatch.setattr(core, "_coerce_all", coerce)
        resp = client.post(
            f"{sheet}/images/crest",
            files={"file": ("a.png", buffer.getvalue(), "image/png")},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        return coerce(document, submitted)

    monkeypatch.setattr(core, "_coerce_all", upload_after_the_read)
    client.put(sheet, json={"data": {"stat_0": 3}}, headers=headers)
    data = _stored(sheet, table.player, client)["data"]
    assert data["stat_0"] == 3
    assert data["crest"]


def test_holding_a_character_does_not_count_as_changing_it(table, sheet):
    from backend.services.characters.access import locked

    db = SessionLocal()
    try:
        query = db.query(Character).filter_by(id=sheet.rsplit("/", 1)[1])
        before = query.one().updated_at
        assert locked(query).one().updated_at == before
        db.commit()
        db.expire_all()
        assert query.one().updated_at == before
    finally:
        db.close()

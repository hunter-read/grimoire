"""What a campaign's other GM reaches when their own account falls short of it.

``table.join(as_gm=True)`` is a player's account made a GM of the campaign.
"""
import io
import json
import uuid

import pytest
from PIL import Image

from backend.config import SessionLocal
from backend.models import SessionNote, WikiMapFog
from backend.tests._tables import make_table
from backend.tests.conftest import make_book, make_game_system, make_map


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


@pytest.fixture
def helper(table):
    return table.join(as_gm=True)


class TestRestrictedMaps:
    """A map on a shelf only GM accounts may see."""

    @pytest.fixture
    def shelf_map(self, tmp_path):
        system = make_game_system()
        name = f"KEYED-{uuid.uuid4().hex[:8]}.png"
        path = tmp_path / name
        Image.new("RGB", (40, 20), "red").save(path)
        where = {
            "filename": name,
            "filepath": str(path),
            "relative_path": f"books/{system.name}/Maps/{name}",
        }
        make_book(system_id=system.id, category="map", access_level="gm", **where)
        return make_map(source_system_id=system.id, source_category="map", **where)

    @pytest.fixture
    def page(self, table, shelf_map):
        table.call(
            "POST", "/resources", table.owner, 201, resource_type="map", resource_id=shelf_map.id
        )
        return table.page(table.owner, page_type="map", map_id=shelf_map.id)["id"]

    def test_its_page_names_it_to_nobody_who_cannot_open_it(self, table, helper, page, shelf_map):
        for who in (table.owner, table.cogm):
            assert table.get(f"/wiki/{page}", who)["map"]["id"] == shelf_map.id
        for who in (helper, table.player):
            shown = table.get(f"/wiki/{page}", who)["map"]
            assert (shown["source"], shown["id"], shown["name"]) == ("hidden", None, None)

    def test_nor_does_changing_its_link(self, table, helper, page, shelf_map):
        [link] = [
            r for r in table.get("/resources", table.owner) if r["resource_id"] == shelf_map.id
        ]
        assert not [r for r in table.get("/resources", helper) if r["id"] == link["id"]]
        url = f"/resources/{link['id']}"
        table.call("PATCH", url, helper, 404, visibility="gm")
        assert table.call("PATCH", url, table.cogm, visibility="gm")["name"] == link["name"]

    def test_neither_may_they_put_it_on_a_page(self, table, helper, page, shelf_map):
        table.call(
            "POST", "/wiki", helper, 400, title="Mine", page_type="map", map_id=shelf_map.id
        )
        assert "Link the map" not in table.client.post(
            table.url("/wiki"),
            json={"title": "Mine", "page_type": "map", "map_id": shelf_map.id},
            headers=helper.headers,
        ).json()["detail"]

    def test_nor_reveal_it(self, table, helper, page):
        table.call("PUT", f"/wiki/{page}/fog", helper, 403, enabled=True)
        table.call("PUT", f"/wiki/{page}/fog", table.cogm, enabled=True)
        table.call("POST", f"/wiki/{page}/fog/cells", helper, 403, reveal=[[0, 0]])
        table.call("POST", f"/wiki/{page}/fog/cells", table.cogm, reveal=[[0, 0]])

    def test_nor_by_importing_it_revealed(self, table, helper, shelf_map):
        def revealed(who, title):
            fog = {"enabled": True, "shape": "square", "size": 0.1, "revealed": [[0, 0], [1, 0]]}
            bundle = {
                "grimoire_wiki_version": 1,
                "pages": [{
                    "title": title, "slug": title.lower(), "body": "", "visibility": "group",
                    "page_type": "map", "map_id": shelf_map.id, "fog": fog,
                }],
            }
            sent = table.client.post(
                table.url("/wiki/import"),
                files={"file": ("w.json", json.dumps(bundle).encode(), "application/json")},
                headers=who.headers,
            )
            assert sent.status_code == 201, sent.text
            [page] = [p for p in table.get("/wiki", who) if p["title"] == title]
            db = SessionLocal()
            try:
                return db.get(WikiMapFog, page["id"]).revealed
            finally:
                db.close()

        assert revealed(helper, "Theirs") == []
        assert revealed(table.cogm, "Ours") == [[0, 0], [1, 0]]


class TestEndedSession:
    def test_a_players_account_stops_reading_what_gms_read(
        self, table, helper, client, admin_headers
    ):
        client.patch(
            "/api/settings", json={"guest_access_enabled": True}, headers=admin_headers
        )
        note = table.page(table.owner, visibility="gms", body="Plan")["id"]
        sheet = client.post(
            "/api/characters/schemas",
            json={"document": {"id": "es", "name": "ES", "fields": {"hp": {"type": "number"}}}},
            headers=table.player.headers,
        )
        assert sheet.status_code == 200, sheet.text
        urls = [
            table.url(rest) for rest in ("", "/guests", "/gm-screen", f"/wiki/{note}")
        ] + ["/api/characters"]
        for url in urls:
            assert client.get(url, headers=helper.headers).status_code == 200, url
        reset = client.patch(
            f"/api/users/{helper.id}", json={"password": "another-pass-123"},
            headers=admin_headers,
        )
        assert reset.status_code == 200, reset.text
        for url in urls:
            assert client.get(url, headers=helper.headers).status_code == 401, url


class TestFoggedImage:
    """A campaign's own image, shown on a page a player made before the fog."""

    @pytest.fixture
    def image(self, table):
        picture = io.BytesIO()
        Image.new("RGB", (400, 200), "blue").save(picture, "PNG")
        sent = table.client.post(
            table.url("/images"),
            files={"file": ("cave.png", picture.getvalue(), "image/png")},
            headers=table.owner.headers,
        )
        assert sent.status_code < 300, sent.text
        return sent.json()["resource_id"]

    def test_another_page_does_not_show_what_is_hidden(self, table, image):
        theirs = table.page(table.owner, page_type="map", map_file_id=image)["id"]
        mine = table.page(
            table.player, page_type="map", map_file_id=image, visibility="gm"
        )["id"]

        def status(who):
            return table.client.get(table.url(f"/files/{image}"), headers=who.headers).status_code

        assert status(table.player) == 200
        table.call("PUT", f"/wiki/{theirs}/fog", table.owner, enabled=True)
        assert status(table.player) == 403
        assert table.get(f"/wiki/{mine}", table.player)["map"]["source"] == "hidden"
        assert status(table.cogm) == 200
        table.call("PUT", f"/wiki/{theirs}/fog", table.owner, enabled=False)
        assert status(table.player) == 200


class TestHandingOnOldSessionNotes:
    def test_they_become_the_old_owners_pages(self, table):
        made = table.call("POST", "/sessions", table.owner, 201, session_date="2026-05-01")["id"]
        table.call(
            "PUT", f"/sessions/{made}/notes/gm", table.owner,
            internal_content="The duke did it", external_content="A feast",
        )
        table.call("PUT", f"/sessions/{made}/notes/player", table.player, content="We ate")
        table.call("POST", "/transfer", table.owner, user_id=table.cogm.id)

        db = SessionLocal()
        try:
            assert db.query(SessionNote).filter_by(campaign_id=table.id).count() == 0
        finally:
            db.close()
        table.get(f"/sessions/{made}", table.cogm, 404)

        def read(who):
            pages = table.get("/wiki", who)
            # All of them sit under one page, as after a restart.
            [parent] = [p for p in pages if p["title"] == "Session Notes"]
            notes = [p for p in pages if p is not parent]
            assert {p["parent_id"] for p in notes} == {parent["id"]}
            return {table.body(p["id"], who): p["visibility"] for p in notes}

        assert read(table.owner) == {
            "The duke did it": "gm", "A feast": "group", "We ate": "group",
        }
        assert read(table.cogm) == {"A feast": "group", "We ate": "group"}
        assert table.get("/categories", table.cogm) == []


class TestReadOnlyRulesets:
    """A campaign's rulesets are as read-only as the campaign."""

    @pytest.fixture
    def rules(self, table):
        document = {
            "id": "ro",
            "name": "RO",
            "fields": {"hp": {"type": "number"}},
            "content_types": {"spell": {"fields": {"name": {"type": "text", "label": "Name"}}}},
        }
        for who in (table.owner, table.cogm):
            sent = table.client.post(
                "/api/characters/schemas", json={"document": document}, headers=who.headers
            )
            assert sent.status_code == 200, sent.text
        made = self._add(table, table.cogm)
        assert made.status_code < 300, made.text
        return f"/api/rulesets/{made.json()['id']}"

    def _add(self, table, who):
        return table.client.post(
            "/api/rulesets",
            json={"schema_id": "ro", "name": "House", "campaign_id": table.id},
            headers=who.headers,
        )

    def _writes(self, table, rules, who):
        client, headers = table.client, who.headers
        entry = {"content_type": "spell", "data": {"name": "Bolt"}}
        return [
            self._add(table, who),
            client.put(rules, json={"name": "H"}, headers=headers),
            client.post(f"{rules}/entries", json=entry, headers=headers),
            client.delete(rules, headers=headers),
        ]

    @pytest.mark.parametrize("state, status", [("archived", 409), ("locked", 403)])
    def test_no_gm_changes_them(self, table, rules, admin_headers, state, status):
        if state == "archived":
            table.call("PUT", "/archive", table.owner, archived=True)
        else:
            off = table.client.patch(
                f"/api/users/{table.owner.id}", json={"campaign_access": False},
                headers=admin_headers,
            )
            assert off.status_code == 200, off.text
        for who in (table.cogm, table.owner):
            answers = self._writes(table, rules, who)
            assert [(r.status_code, state in r.json()["detail"]) for r in answers] == [
                (status, True)
            ] * 4
        assert table.client.get(rules, headers=table.cogm.headers).json()["editable"] is False
        # Somebody who never could is told nothing new.
        assert table.client.put(
            rules, json={"name": "H"}, headers=table.player.headers
        ).status_code == 403

"""What a GM may do is asked with ``runs_now``: one whose own campaign access is
off still reads what the GMs do, and changes nothing as one.

Two nets, then the cases they can't describe. Every campaign write is either in
``GM_WRITES``, and is sent here by a GM whose access is off, or in
``NOT_THE_GMS`` with the reason it isn't theirs: a new route has to be put in one
of them. And every use of the other question, ``is_gm``, is listed with the
reason it is only about reading.
"""
import ast
import io
import pathlib
from types import SimpleNamespace

import pytest
from PIL import Image

from backend.config import SessionLocal
from backend.models import WikiPage, WikiTrashedPage
from backend.tests._tables import make_person, make_table
from backend.tests.conftest import make_map
from backend.tests.test_campaign_locked_writes import PREFIX, WRITE_ROUTES

BACKEND = pathlib.Path(__file__).resolve().parents[1]

_buffer = io.BytesIO()
Image.new("RGB", (300, 300), (200, 40, 40)).save(_buffer, "PNG")
PICTURE = {"file": ("a.png", _buffer.getvalue(), "image/png")}
WHEN = "2030-01-01"


def _json(**body):
    return {"json": body}


#: A request only a GM may make, for each write a GM makes: the ids are looked
#: up in the campaign ``_furnish`` sets up, and so are the strings in a body
#: that start with a colon.
GM_WRITES = {
    "PATCH ": _json(description="x"),
    "POST /convert-to-group": _json(),
    "POST /invite": _json(user_id=":stranger"),
    "PATCH /members/{user_id}": _json(character_name="Vex"),
    "DELETE /members/{user_id}": {},
    "POST /guests": _json(nickname="Gus"),
    "POST /guests/{member_id}/regenerate": {"ids": {"member_id": ":guest"}},
    "DELETE /guests/{member_id}": {"ids": {"member_id": ":guest"}},
    "POST /banner": {"files": PICTURE},
    "DELETE /banner": {},
    "POST /banner/from-source": _json(source_type="map", source_id=":map_id"),
    "PUT /banner/focus": _json(focus_y=20),
    "POST /members/{member_id}/art": {"files": PICTURE},
    "DELETE /members/{member_id}/art": {},
    "POST /members/{member_id}/token": {"files": PICTURE},
    "DELETE /members/{member_id}/token": {},
    "PUT /files/{file_id}/token": {"files": PICTURE},
    "POST /members/{member_id}/sheet": {"files": PICTURE},
    "DELETE /members/{member_id}/sheet": {},
    "POST /members/{member_id}/sheet/duplicate": _json(source_type="file", source_id="missing"),
    "POST /resources": _json(resource_type="map", resource_id=":map_id"),
    "POST /resources/bulk": _json(resources=[]),
    "PUT /resources/reorder": _json(ordered_ids=[]),
    "PATCH /resources/{resource_id}": _json(visibility="gm"),
    "DELETE /resources/{resource_id}": {},
    "POST /files": {"files": PICTURE},
    "POST /images": {"files": PICTURE},
    "PATCH /sessions/{session_id}": _json(title="x"),
    "DELETE /sessions/{session_id}": {},
    "PUT /schedule": _json(days=[2]),
    "DELETE /schedule": {},
    # Somebody else's answer; their own is any member's to give.
    "PUT /availability/{session_date}": _json(status="available", user_id=":user_id"),
    "PUT /availability/{session_date}/cancel": _json(is_cancelled=True),
    # The trashed page's author is gone, so the GMs stand in for them.
    "POST /wiki/trash/{page_id}/restore": {"ids": {"page_id": ":trashed_id"}},
    "DELETE /wiki/trash/{page_id}": {"ids": {"page_id": ":trashed_id"}},
    "POST /wiki/import": {"files": {"file": ("a.md", b"# A page", "text/markdown")}},
    "POST /wiki/templates": _json(name="NPC", body="x"),
    "POST /wiki/templates/upload": {"files": {"file": ("a.md", b"# A page", "text/markdown")}},
    "POST /wiki/templates/download/{template_id}": {},
    "PATCH /wiki/templates/{template_id}": _json(name="x"),
    "DELETE /wiki/templates/{template_id}": {},
    "POST /wiki/templates/{template_id}/use": _json(),
    # Another GM's page for the GMs, unless the ids say otherwise.
    "PATCH /wiki/{page_id}": _json(body="x"),
    "DELETE /wiki/{page_id}": {"ids": {"page_id": ":orphan_id"}},
    "POST /wiki/{page_id}/history/{revision_id}/restore": _json(),
    "POST /wiki/{page_id}/pins": _json(x=0.5, y=0.5, visibility="gm")
    | {"ids": {"page_id": ":map_page_id"}},
    "PATCH /wiki/{page_id}/pins/{pin_id}": _json(label="x") | {"ids": {"page_id": ":map_page_id"}},
    "DELETE /wiki/{page_id}/pins/{pin_id}": {"ids": {"page_id": ":map_page_id"}},
    "PUT /wiki/{page_id}/fog": _json(enabled=True) | {"ids": {"page_id": ":map_page_id"}},
    "POST /wiki/{page_id}/fog/cells": _json(reveal=[[0, 0]])
    | {"ids": {"page_id": ":map_page_id"}},
    "POST /categories": _json(name="Handouts", kind="resource"),
    "PUT /categories/reorder": _json(ordered_ids=[]),
    "PUT /resource-group-order": _json(ordered_keys=[]),
    "PATCH /categories/{category_id}": _json(name="x"),
    "DELETE /categories/{category_id}": {},
    "POST /gm-screen/panels": _json(kind="text"),
    "PATCH /gm-screen/panels/{panel_id}": _json(title="x"),
    "DELETE /gm-screen/panels/{panel_id}": {},
    "PUT /gm-screen/layout": _json(panels=[]),
    "POST /gm-screen/reset": _json(scope="scene"),
    "POST /gm-screen/copy": _json(source_campaign_id="missing"),
    "POST /gm-screen/import": _json(document={}),
    "POST /gm-screen/presets/apply": _json(preset_id="missing"),
    # A player may only propose a session, and change one they proposed.
    "POST /game-sessions": _json(title="x", status="scheduled", session_date=WHEN),
    "PATCH /game-sessions/{session_id}": _json(title="x"),
    "DELETE /game-sessions/{session_id}": {},
    "PATCH /game-sessions/{session_id}/players": _json(add=[":user_id"]),
    "PUT /game-sessions/{session_id}/players/{user_id}": {},
    "DELETE /game-sessions/{session_id}/players/{user_id}": {},
    "PUT /game-sessions/{session_id}/attendance": _json(user_ids=[":user_id"]),
    "POST /game-sessions/{session_id}/reports": {"ids": {"session_id": ":played_id"}},
}

_OWNER = "the owner's alone; turning their access off locks the campaign"
_MEMBER = "any member's"
NOT_THE_GMS = {
    "DELETE ": _OWNER,
    "PUT /archive": _OWNER,
    "POST /transfer": _OWNER,
    "PUT /members/{user_id}/role": _OWNER,
    "POST /owner/token": _OWNER,
    "DELETE /owner/token": _OWNER,
    "PUT /sessions/{session_id}/notes/gm": _OWNER,
    "POST /sessions": _MEMBER,
    "PUT /sessions/{session_id}/notes/player": _MEMBER,
    "POST /open": _MEMBER,
    "POST /wiki": _MEMBER,
    # Pages they may not edit are left where they are: see TestPages.
    "PUT /wiki/reorder": _MEMBER,
    "POST /wiki/{page_id}/hide": _MEMBER,
    "DELETE /wiki/{page_id}/hide": _MEMBER,
    "POST /wiki/{page_id}/send/{connector_id}": "changes nothing; whoever reads the page sends it",
}

#: What the ids in a path stand for, where ``GM_WRITES`` doesn't say.
_IDS = {
    "user_id": ":user_id",
    "member_id": ":member_id",
    "page_id": ":page_id",
    "revision_id": ":revision_id",
    "pin_id": ":pin_id",
    "session_date": WHEN,
}


def _switch(table, person, on):
    resp = table.client.patch(
        f"/api/users/{person.id}", json={"campaign_access": on}, headers=table.admin_headers
    )
    assert resp.status_code == 200, resp.text


def _orphan(page_id):
    """What deleting its author's account does to a page."""
    db = SessionLocal()
    try:
        for model in (WikiPage, WikiTrashedPage):
            db.query(model).filter_by(id=page_id).update({"created_by_id": None})
        db.commit()
    finally:
        db.close()


def _furnish(client, admin_headers):
    """A campaign with something of everything a GM changes."""
    client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
    table = make_table(client, admin_headers)
    owner = table.owner
    guest = table.call("POST", "/guests", owner, 201, nickname="Gus")
    page = table.page(owner, visibility="gms", body="Plan")
    map_page = table.page(owner, page_type="map")
    trashed = table.page(owner, visibility="gms", body="Old plan")
    table.call("DELETE", f"/wiki/{trashed['id']}", owner, 204)
    orphan = table.page(owner, visibility="gms", body="Whose?")
    _orphan(trashed["id"])
    _orphan(orphan["id"])
    pin = table.call(
        "POST", f"/wiki/{map_page['id']}/pins", owner, 201, x=0.1, y=0.1, visibility="gm"
    )
    game = table.call(
        "POST", "/game-sessions", owner, 201, title="One", status="scheduled", session_date=WHEN
    )
    played = table.call(
        "POST", "/game-sessions", owner, 201, title="Zero", status="played",
        session_date="2020-01-01", attended=[table.player.id],
    )
    history = table.get(f"/wiki/{page['id']}/history", owner)
    return SimpleNamespace(
        table=table,
        user_id=table.player.id,
        member_id=table.member_row(table.player, owner)["id"],
        guest=guest["id"],
        stranger=make_person(client, admin_headers).id,
        page_id=page["id"],
        revision_id=(history["revisions"] if isinstance(history, dict) else history)[0]["id"],
        map_page_id=map_page["id"],
        trashed_id=trashed["id"],
        orphan_id=orphan["id"],
        pin_id=pin["id"],
        map_id=make_map().id,
        game_id=game["id"],
        played_id=played["id"],
        session_id=table.call("POST", "/sessions", owner, 201, session_date=WHEN)["id"],
        category_id=table.call(
            "POST", "/categories", owner, 201, name="Maps", kind="resource"
        )["id"],
        template_id=table.call("POST", "/wiki/templates", owner, 201, name="NPC", body="x")["id"],
    )


@pytest.fixture(scope="module")
def shut_out(client, admin_headers):
    """Everything a GM does here is refused, so one campaign serves every request."""
    furnished = _furnish(client, admin_headers)
    _switch(furnished.table, furnished.table.cogm, False)
    return furnished


@pytest.fixture
def running(client, admin_headers):
    return _furnish(client, admin_headers)


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


def _look_up(value, there):
    if isinstance(value, str) and value.startswith(":"):
        return getattr(there, value[1:])
    if isinstance(value, dict):
        return {key: _look_up(item, there) for key, item in value.items()}
    if isinstance(value, list):
        return [_look_up(item, there) for item in value]
    return value


def _send(route, there):
    """Make ``route``'s request as the campaign's other GM."""
    method, path = route.split(" ", 1)
    spec = dict(GM_WRITES[route])
    named = {
        **dict.fromkeys(("resource_id", "file_id", "panel_id"), "missing"),
        "session_id": there.game_id if "/game-sessions" in path else there.session_id,
        "category_id": there.category_id,
        "template_id": there.template_id,
        **{name: _look_up(value, there) for name, value in _IDS.items()},
        **_look_up(spec.pop("ids", {}), there),
    }
    files = spec.pop("files", None)
    return there.table.client.request(
        method,
        there.table.url(path.format(**named)),
        json=_look_up(spec.get("json"), there),
        files=files,
        headers=there.table.cogm.headers,
    )


def test_every_campaign_write_is_a_gms_or_is_not():
    routes = [f"{method} {path[len(PREFIX):]}" for method, path, _ in WRITE_ROUTES]
    assert sorted(routes) == sorted([*GM_WRITES, *NOT_THE_GMS])


@pytest.mark.parametrize("route", sorted(GM_WRITES))
def test_a_gm_whose_access_is_off_makes_none_of_them(shut_out, route):
    resp = _send(route, shut_out)
    assert resp.status_code == 403, f"{resp.status_code}: {resp.text}"


@pytest.mark.parametrize("route", sorted(GM_WRITES))
def test_the_same_request_is_a_gms_to_make(running, route):
    """So that the test above is refused for who asks, not for what it asks."""
    resp = _send(route, running)
    assert resp.status_code not in (403, 405, 422), f"{resp.status_code}: {resp.text}"


_READS = "what they may read"
_NAMES = "who the GMs are, to say so"
_NARROWED = "passed to `acting_gm_ids`"
_WORDING = "which refusal to give, once `runs_now` has said no"

#: Where the backend asks who the GMs are rather than who may act as one, and
#: why nothing is changed on the strength of it.
ASKED_TO_READ = {
    "events/audience.py": {"Audiences.gms": "who hears of a change"},
    "routers/campaigns/_file_access.py": {"can_read_campaign_file": _READS},
    "routers/campaigns/_game_session_helpers.py": {
        "set_gm": "whom a session may name as its GM; the caller has checked who names them"
    },
    "routers/campaigns/_helpers.py": {
        "assert_can_manage": "then asks whether their access is on",
        "CampaignLookups": _NAMES,
        "campaign_lookups": _NAMES,
        "serialize_campaign": _NAMES,
    },
    "routers/campaigns/_response_schemas.py": {"AvailabilityRow": _NAMES},
    "routers/campaigns/_wiki_helpers.py": {
        "PageAccess.__init__": _READS,
        "can_view_page": _READS,
        "rewrite_inbound_titles": "who reads both pages",
    },
    "routers/campaigns/_wiki_maps.py": {
        "_visible_map_resource": _READS,
        "_can_see_library_map": _READS,
        "resolve_page_map": _READS,
        "release_pins_to": "who reads both pages",
        "resolve_pin_target": "who will read the page a pin starts",
    },
    "routers/campaigns/gm_screen.py": {
        "_gm_campaign": "a write has been through `assert_can_manage`",
        "copy_gm_screen": "reads the board it copies",
    },
    "routers/campaigns/resources.py": {"list_resources": _READS},
    "routers/campaigns/schedule.py": {"get_availability": _NAMES},
    "routers/campaigns/token_recipes.py": {"_recipe_for": _READS},
    "routers/campaigns/wiki.py": {
        "get_page": _READS,
        "apply_page_update": "whether the text they were sent had the secrets in it",
    },
    "routers/campaigns/wiki_history.py": {"_revision_or_404": _READS, "list_history": _READS},
    "routers/campaigns/wiki_pins.py": {"_check_revealed": _WORDING},
    "routers/campaigns/wiki_trash.py": {"list_trash": _READS, "_trashed_or_404": _READS},
    "routers/characters/_helpers.py": {
        "editable_character_or_404": _WORDING,
        "transfer_candidates": _NARROWED,
        "CampaignLabel": _NAMES,
        "campaign_labels": _NAMES,
    },
    "routers/characters/core.py": {"_serialize_character": _NAMES},
    "routers/rulesets/core.py": {"_explain_lock": _WORDING},
    "services/characters/rulesets.py": {"_may_change": _NARROWED},
}
# Where they are defined, and who reads which secret on a page.
_DEFINED = ("services/campaigns/access.py", "text/gm_secrets.py")


def _asks_who_the_gms_are(path):
    """The functions and classes of ``path`` that do, by their dotted names."""
    asked = {"is_gm", "gm_ids", "gm_ids_by_campaign"}
    found = set()

    def look(node, inside):
        for child in ast.iter_child_nodes(node):
            name = child.id if isinstance(child, ast.Name) else getattr(child, "attr", None)
            if name in asked:
                found.add(".".join(inside))
            named = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            look(child, [*inside, child.name] if named else inside)

    look(ast.parse(path.read_text(encoding="utf-8")), [])
    return found


def test_who_the_gms_are_is_asked_only_to_read():
    """A new write that asks ``is_gm`` fails here: ask ``runs_now`` instead. A new
    read is added to the list with what it is for."""
    found = {}
    for path in sorted(BACKEND.rglob("*.py")):
        name = path.relative_to(BACKEND).as_posix()
        if name.startswith("tests/") or name in _DEFINED:
            continue
        askers = _asks_who_the_gms_are(path)
        if askers:
            found[name] = askers
    assert found == {name: set(reasons) for name, reasons in ASKED_TO_READ.items()}


SHEET = {
    "id": "gm-writes-demo",
    "name": "GM Writes Demo",
    "fields": {"hp": {"type": "number", "label": "HP", "default": 10}},
}
ACCESS_OFF = "Your campaign access has been disabled"


class TestSheets:
    """A player's sheet, whose routes are no campaign's."""

    @pytest.fixture
    def sheet(self, table):
        client, player = table.client, table.player
        for who in (table.owner, table.cogm, player):
            resp = client.post(
                "/api/characters/schemas", json={"document": SHEET}, headers=who.headers
            )
            assert resp.status_code == 200, resp.text
        made = client.post(
            "/api/characters",
            json={"schema_ref": SHEET["id"], "name": "Hero", "campaign_id": table.id},
            headers=player.headers,
        ).json()
        url = f"/api/characters/{made['id']}"
        assert client.put(url, json={"gm_can_edit": True}, headers=player.headers).is_success
        return url

    def test_only_a_gm_whose_access_is_on_edits_it(self, table, sheet):
        client = table.client
        for gm in (table.cogm, table.owner):
            wound = {"json": {"data": {"hp": 3}}, "headers": gm.headers}
            assert client.put(sheet, **wound).status_code == 200
            assert client.get(sheet, headers=gm.headers).json()["editable"] is True
            _switch(table, gm, False)
            for refused in (
                client.put(sheet, **wound),
                client.post(f"{sheet}/portrait", files=PICTURE, headers=gm.headers),
            ):
                assert (refused.status_code, refused.json()["detail"]) == (403, ACCESS_OFF)
            # They read it still, and are not offered what would be refused.
            assert client.get(sheet, headers=gm.headers).json()["editable"] is False
            _switch(table, gm, True)
            assert client.put(sheet, **wound).status_code == 200

    def test_the_player_edits_their_own_whatever_the_gms_access(self, table, sheet):
        _switch(table, table.cogm, False)
        resp = table.client.put(sheet, json={"data": {"hp": 7}}, headers=table.player.headers)
        assert resp.json()["data"]["hp"] == 7

    def test_a_sheet_the_gm_was_not_let_into_is_still_not_found(self, table, sheet):
        table.client.put(sheet, json={"gm_can_edit": False}, headers=table.player.headers)
        for on in (True, False):
            _switch(table, table.cogm, on)
            resp = table.client.put(sheet, json={"name": "x"}, headers=table.cogm.headers)
            assert resp.status_code == 404

    def test_nor_hands_on_a_character_they_made_for_a_player(self, table, sheet):
        client, gm = table.client, table.cogm
        made = client.post(
            "/api/characters",
            json={"schema_ref": SHEET["id"], "name": "Pregen", "campaign_id": table.id},
            headers=gm.headers,
        ).json()
        url = f"/api/characters/{made['id']}/transfer"
        _switch(table, gm, False)
        resp = client.post(url, json={"user_id": table.player.id}, headers=gm.headers)
        assert resp.status_code == 400, resp.text
        assert client.get(f"/api/characters/{made['id']}", headers=gm.headers).json()["owned"]


def test_the_campaigns_rulesets(table):
    client, gm = table.client, table.cogm
    client.post("/api/characters/schemas", json={"document": SHEET}, headers=gm.headers)
    rules = {"schema_id": SHEET["id"], "name": "House", "campaign_id": table.id}
    made = client.post("/api/rulesets", json=rules, headers=gm.headers)
    assert made.is_success, made.text
    url = f"/api/rulesets/{made.json()['id']}"
    assert client.get(url, headers=gm.headers).json()["editable"] is True
    _switch(table, gm, False)
    assert client.post("/api/rulesets", json=rules, headers=gm.headers).status_code == 403
    assert client.delete(url, headers=gm.headers).status_code == 403
    assert client.get(url, headers=gm.headers).json()["editable"] is False


class TestPages:
    FLAGS = ("can_edit", "can_delete", "can_classify")

    def _flags(self, table, page_id):
        listed = [p for p in table.get("/wiki", table.cogm) if p["id"] == page_id]
        return [
            [body[flag] for flag in self.FLAGS]
            for body in (*listed, table.get(f"/wiki/{page_id}", table.cogm))
        ]

    def test_a_page_says_what_they_may_do(self, table):
        note = table.page(table.owner, visibility="gms", body="Plan")["id"]
        nobodys = table.page(table.owner, visibility="gms", body="Whose?")["id"]
        _orphan(nobodys)
        assert self._flags(table, note) == [[True, False, False]] * 2
        assert self._flags(table, nobodys) == [[True, True, True]] * 2
        _switch(table, table.cogm, False)
        for page_id in (note, nobodys):
            assert self._flags(table, page_id) == [[False] * 3] * 2
        assert table.body(note, table.cogm) == "Plan"

    def test_reclassifying_a_page_nobody_owns(self, table):
        page = table.page(table.owner, body="Whose?")["id"]
        _orphan(page)
        _switch(table, table.cogm, False)
        # A public page is any member's to edit, but not to take away.
        table.call("PATCH", f"/wiki/{page}", table.cogm, body="Mine")
        table.call("PATCH", f"/wiki/{page}", table.cogm, 403, visibility="gm")
        _switch(table, table.cogm, True)
        table.call("PATCH", f"/wiki/{page}", table.cogm, visibility="gm")

    def test_reordering_leaves_the_gms_pages_where_they_are(self, table):
        first, second = (table.page(table.owner, visibility="gms")["id"] for _ in "ab")

        def order():
            ids = [p["id"] for p in table.get("/wiki", table.owner)]
            return sorted((first, second), key=ids.index)

        table.call("PUT", "/wiki/reorder", table.owner, ordered_ids=[first, second])
        _switch(table, table.cogm, False)
        table.call("PUT", "/wiki/reorder", table.cogm, ordered_ids=[second, first])
        assert order() == [first, second]
        _switch(table, table.cogm, True)
        table.call("PUT", "/wiki/reorder", table.cogm, ordered_ids=[second, first])
        assert order() == [second, first]

    def test_the_trash_lists_what_they_can_no_longer_restore(self, table):
        page = table.page(table.owner, visibility="gms", body="Old plan")["id"]
        table.call("DELETE", f"/wiki/{page}", table.owner, 204)
        _orphan(page)

        def offered():
            [item] = table.get("/wiki/trash", table.cogm)
            return item["can_restore"], item["can_purge"]

        assert offered() == (True, True)
        _switch(table, table.cogm, False)
        assert offered() == (False, False)


class TestFoggedMap:
    """A public map page: any member pins it, where they can see it."""

    @pytest.fixture
    def pins(self, table, tmp_path):
        path = tmp_path / "map.png"
        path.write_bytes(_buffer.getvalue())
        shown = make_map(filename="map.png", filepath=str(path)).id
        table.call(
            "POST", "/resources", table.owner, 201,
            resource_type="map", resource_id=shown, visibility="public",
        )
        page = table.page(table.owner, page_type="map", map_id=shown)["id"]
        table.call(
            "PUT", f"/wiki/{page}/fog", table.owner,
            enabled=True, shape="square", size=0.5, offset_x=0.25, offset_y=0.25,
        )
        table.call("POST", f"/wiki/{page}/fog/cells", table.owner, reveal=[[0, 0]])
        return f"/wiki/{page}/pins"

    def test_pins_under_the_fog(self, table, pins):
        hidden = table.call("POST", pins, table.cogm, 201, x=0.75, y=0.75)["id"]
        _switch(table, table.cogm, False)
        refused = table.call("POST", pins, table.cogm, 403, x=0.75, y=0.75)
        assert refused["detail"] == ACCESS_OFF
        table.call("PATCH", f"{pins}/{hidden}", table.cogm, 403, label="x")
        table.call("DELETE", f"{pins}/{hidden}", table.cogm, 403)
        # In the open they pin as anybody does, but don't push one into the fog.
        shown = table.call("POST", pins, table.cogm, 201, x=0.25, y=0.25)["id"]
        table.call("PATCH", f"{pins}/{shown}", table.cogm, label="Camp")
        table.call("PATCH", f"{pins}/{shown}", table.cogm, 403, x=0.75, y=0.75)
        page = table.get(pins.removesuffix("/pins"), table.cogm)
        assert {p["id"]: p["can_edit"] for p in page["pins"]} == {hidden: False, shown: True}

    def test_choosing_another_picture(self, table, pins):
        page = pins.removesuffix("/pins")
        _switch(table, table.cogm, False)
        table.call("PATCH", page, table.cogm, 403, map_id="")
        _switch(table, table.cogm, True)
        table.call("PATCH", page, table.cogm, map_id="")

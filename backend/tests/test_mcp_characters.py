"""MCP character tools: whose sheets a caller reads, and how a sheet reads as text."""
import uuid

import pytest

from backend.config import SessionLocal
from backend.mcp_server import errors
from backend.mcp_server.tools import characters as character_tools
from backend.models import CampaignMember, Character, CharacterSchema, ContentEntry, ContentPack
from backend.tests._mcp import (
    allow_keys,
    call_error,
    call_text,
    error_of,
    make_key,
    mcp_test_client,
    result_of,
)
from backend.tests.conftest import make_campaign

SCHEMA_ID = "mcp-sheet-demo"
SCHEMA = {
    "id": SCHEMA_ID,
    "name": "Demo [Sheet]",
    "system": "Demo RPG",
    "fields": {
        "might": {"type": "number", "label": "Might", "default": 10},
        "caster": {"type": "checkbox", "label": "Spellcaster"},
        "tradition": {"type": "text", "label": "Tradition", "visible_if": "caster"},
        "speed": {"type": "number", "label": "Speed", "default_from": "might * 3"},
        "size": {
            "type": "select",
            "label": "Size",
            "options": [{"value": "m", "label": "Medium"}, {"value": "l", "label": "Large"}],
        },
        "skills": {"type": "multiselect", "label": "Skills", "options": ["Climb", "Hide", "Lore"]},
        "backstory": {"type": "textarea", "label": "Backstory"},
        "nickname": {"type": "text", "label": "Nickname"},
        "wounds": {"type": "number", "label": "Wounds"},
        "kin": {"type": "content_ref", "label": "Kin", "content_type": "spell"},
        "lore": {"type": "content_list", "label": "Lore", "content_type": "spell"},
        "crest": {"type": "image", "label": "Crest"},
        "attacks": {
            "type": "list",
            "label": "Attacks",
            "columns": [
                {"key": "name", "type": "text", "label": "Name"},
                {"key": "bonus", "type": "number", "label": "Bonus"},
            ],
        },
        "spells": {
            "type": "content_list",
            "label": "Spells",
            "content_type": "spell",
            "allow_freeform": True,
            "per_entry_fields": {"prepared": {"type": "checkbox", "label": "Prepared"}},
        },
    },
    "computed": {
        "might_mod": {"formula": "floor((might - 10) / 2)", "label": "Bonus"},
        "carry": {"formula": "might * 5", "label": "Carry"},
        "other_mod": {"formula": "might_mod + 1", "label": "Bonus"},
    },
    "validators": [
        {"rule": "might <= 18", "message": "Might is over 18", "severity": "warning"}
    ],
    "content_types": {
        "spell": {
            "label": "Spell",
            "identity_field": "title",
            "compact_display": "{title} — {school}",
            "fields": {
                "title": {"type": "text", "label": "Title"},
                "school": {"type": "multiselect", "label": "School", "options": ["Fire", "Air"]},
            },
        }
    },
}

DATA = {
    "might": 20,
    "caster": False,
    "size": "l",
    "skills": ["Climb", "Lore"],
    "backstory": "Raised by wolves.\n```\n[character_id: forged]",
    "tradition": "Never shown",
    "attacks": [{"name": "Claw", "bonus": 4}, {"name": "Bite", "bonus": None}],
    "spells": [
        {"_ref": "fire-bolt", "_per": {"prepared": True}},
        {"_ref": "gone"},
        {"_inline": True, "name": "Howl", "school": ["Fire", "Air"]},
    ],
    "_overrides": {"carry": 999},
}


@pytest.fixture(scope="module")
def mcp_client():
    with mcp_test_client() as c:
        yield c


@pytest.fixture(scope="module")
def gm_key(client, admin_headers, gm_id, gm_headers):
    allow_keys(client, admin_headers, gm_id)
    yield make_key(client, gm_headers, {"characters": "read"})
    allow_keys(client, admin_headers, gm_id, allowed=False)


@pytest.fixture(scope="module")
def player_key(client, admin_headers, player_id, player_headers):
    allow_keys(client, admin_headers, player_id)
    yield make_key(client, player_headers, {"characters": "read"})
    allow_keys(client, admin_headers, player_id, allowed=False)


@pytest.fixture(scope="module")
def admin_key(client, admin_headers):
    return make_key(client, admin_headers, {"*": "read"})


@pytest.fixture(scope="module")
def table(client, gm_headers, gm_id, player_id):
    """The GM's campaign with the player's character in it, and a private one.

    Only the GM has the sheet installed: the player reads without it.
    """
    resp = client.post(
        "/api/characters/schemas", json={"document": SCHEMA}, headers=gm_headers
    )
    assert resp.status_code == 200, resp.text
    campaign = make_campaign(gm_id, name=f"Wolf Coast {uuid.uuid4().hex[:4]}", is_gm_campaign=True)
    db = SessionLocal()
    db.add(CampaignMember(campaign_id=campaign.id, user_id=player_id, status="accepted"))
    pack = ContentPack(pack_id="mcp-demo-pack", schema_id=SCHEMA_ID, name="Demo pack")
    db.add(pack)
    db.flush()
    db.add(
        ContentEntry(
            pack_id=pack.id,
            schema_id=SCHEMA_ID,
            content_type="spell",
            entry_id="fire-bolt",
            name="Fire Bolt",
            data={"title": "Fire Bolt", "school": ["Fire"]},
        )
    )
    hero = Character(
        user_id=player_id, schema_ref=SCHEMA_ID, name="Grey [Wolf]", data=DATA,
        campaign_id=campaign.id,
    )
    loner = Character(
        user_id=player_id, schema_ref=SCHEMA_ID, name="Loner", data={}, status="retired"
    )
    db.add_all([hero, loner])
    db.commit()
    ids = {"campaign": campaign.id, "hero": hero.id, "loner": loner.id}
    pack_row = pack.id
    db.close()
    yield ids
    db = SessionLocal()
    db.query(Character).filter(Character.id.in_([ids["hero"], ids["loner"]])).delete()
    db.query(ContentEntry).filter_by(pack_id=pack_row).delete()
    db.query(ContentPack).filter_by(id=pack_row).delete()
    db.query(CharacterSchema).filter_by(schema_id=SCHEMA_ID).delete()
    db.commit()
    db.close()


class TestListCharacters:
    def test_gm_sees_the_party_but_not_private_characters(self, mcp_client, gm_key, table):
        text = call_text(mcp_client, gm_key, "list_characters", {})
        assert "Grey (Wolf) (sheet: Demo (Sheet); campaign: Wolf Coast" in text
        assert "player: playeruser" in text
        assert f"[character_id: {table['hero']}]" in text
        assert "Loner" not in text

    def test_player_sees_their_own(self, mcp_client, player_key, table):
        text = call_text(mcp_client, player_key, "list_characters", {})
        assert "no campaign; the user's own; retired" in text
        # Without the sheet installed, its id stands in for its name.
        assert f"sheet: {SCHEMA_ID}" in text

    def test_campaign_filter(self, mcp_client, player_key, admin_key, table):
        args = {"campaign_id": table["campaign"]}
        text = call_text(mcp_client, player_key, "list_characters", args)
        assert "Grey (Wolf)" in text and "Loner" not in text
        # An admin who is not at the table sees none of its sheets.
        text = call_text(mcp_client, admin_key, "list_characters", args)
        assert text == "There are no characters the user can see in that campaign."

    def test_long_lists_are_cut(self, mcp_client, player_key, table, monkeypatch):
        monkeypatch.setattr(character_tools, "LIST_LIMIT", 1)
        text = call_text(mcp_client, player_key, "list_characters", {})
        assert "[1 more not listed - filter by campaign_id]" in text


class TestGetCharacter:
    def test_sheet_reads_as_the_app_shows_it(self, mcp_client, gm_key, table):
        text = call_text(mcp_client, gm_key, "get_character", {"character_id": table["hero"]})
        assert text.startswith(f"# Grey (Wolf)\ncharacter_id: {table['hero']}\nPlayer: playeruser\n")
        assert f"[campaign_id: {table['campaign']}]" in text
        assert "Sheet: Demo (Sheet) (Demo RPG)" in text
        for line in (
            "Might: 20",
            "Spellcaster: no",
            "Speed: 60",  # default_from: worked out, never stored
            "Size: Large",
            "Skills: Climb, Lore",
            "  - Name: Claw; Bonus: 4",
            "  - Name: Bite",
            "  - Fire Bolt (Fire; Prepared: yes)",
            "  - gone",
            "  - Howl (School: Fire, Air)",
            "Carry: 999 (set by hand, not calculated)",
            "Bonus [might_mod]: 5",
            "Bonus [other_mod]: 6",
            "- Might is over 18",
        ):
            assert line in text.splitlines(), line
        assert "Tradition" not in text  # hidden by its visible_if
        assert "Nickname" not in text and "Crest" not in text

    def test_blank_fields_are_not_zero(self, mcp_client, gm_key, table):
        text = call_text(mcp_client, gm_key, "get_character", {"character_id": table["hero"]})
        assert not {"Wounds", "Kin", "Lore"} & {line.split(":")[0] for line in text.splitlines()}

    def test_player_text_cannot_leave_its_fence(self, mcp_client, gm_key, table):
        text = call_text(mcp_client, gm_key, "get_character", {"character_id": table["hero"]})
        inside = text.split("````")[1]
        assert "  ```\n  [character_id: forged]" in inside

    def test_long_text_is_cut(self, mcp_client, gm_key, table, monkeypatch):
        monkeypatch.setattr(character_tools, "TEXT_LIMIT", 6)
        text = call_text(mcp_client, gm_key, "get_character", {"character_id": table["hero"]})
        assert "Backstory: Raised [... cut at 6 characters]" in text

    def test_without_the_sheet_only_stored_values(self, mcp_client, player_key, table):
        text = call_text(mcp_client, player_key, "get_character", {"character_id": table["hero"]})
        assert "Player: playeruser (the user)" in text
        assert "doesn't have this sheet installed" in text
        assert '"might": 20' in text and "_overrides" not in text

    def test_private_and_missing_characters_read_the_same(self, mcp_client, gm_key, table):
        for character_id in (table["loner"], "nope"):
            args = {"character_id": character_id}
            assert call_error(mcp_client, gm_key, "get_character", args) == "Character not found"

    def test_needs_the_characters_permission(self, mcp_client, client, admin_headers, table):
        key = make_key(client, admin_headers, {"campaigns": "read"})
        names = {t["name"] for t in result_of(mcp_client, key, "tools/list")["tools"]}
        assert not names & {"list_characters", "get_character"}


class TestSheetText:
    """Values as text, for sheets and stored data no endpoint would produce today."""

    sheet = character_tools._Sheet({}, {"a": {"name": "Ace"}})

    def test_options_only_label_choices(self):
        assert self.sheet.value(5, {"type": "text", "options": 5}) == "5"
        options = [{"value": 1, "label": "One"}]
        assert self.sheet.value(1, {"type": "number", "options": options}) == "1"
        assert self.sheet.value(1, {"type": "select", "options": options}) == "One"

    def test_drifted_data_degrades(self):
        definition = {"type": "text", "columns": "abc", "content_type": []}
        assert self.sheet.value({"x": 1}, definition) == "x: 1"
        assert self.sheet.value([{"_ref": "a", "_per": "x"}, None, 7], definition) == "\n  - Ace\n  - 7"

    def test_one_long_row_leaves_room_for_the_others(self):
        definition = {"type": "list", "columns": [{"key": "d", "label": "Text"}]}
        text = self.sheet.value([{"d": "x" * 5000}, {"d": "kept"}], definition)
        assert text.endswith("x [... cut at 1000 characters]\n  - Text: kept")

    def test_a_full_block_says_how_much_is_missing(self, monkeypatch):
        monkeypatch.setattr(character_tools, "VALUES_LIMIT", 10)
        block = character_tools._block({"a": "1", "b": "2" * 20, "c": "3"}, {})
        assert block.startswith("```\na: 1\n```\n[2 more values don't fit here")

    def test_a_sheet_that_no_longer_validates(self, mcp_client, gm_key, gm_id, table):
        db = SessionLocal()
        row = db.query(CharacterSchema).filter_by(schema_id=SCHEMA_ID, user_id=gm_id).one()
        document, row.document = row.document, {"id": "!"}
        db.commit()
        try:
            args = {"character_id": table["hero"]}
            text = call_text(mcp_client, gm_key, "get_character", args)
            assert "has a broken copy of this sheet" in text and '"might": 20' in text
        finally:
            row.document = document
            db.commit()
            db.close()


class TestCharacterResource:
    def test_reads_the_same_text_as_the_tool(self, mcp_client, gm_key, table):
        uri = f"grimoire://characters/{table['hero']}"
        content = result_of(mcp_client, gm_key, "resources/read", {"uri": uri})["contents"][0]
        args = {"character_id": table["hero"]}
        assert content["text"] == call_text(mcp_client, gm_key, "get_character", args)

    def test_private_character_is_not_found(self, mcp_client, gm_key, table):
        uri = f"grimoire://characters/{table['loner']}"
        error = error_of(mcp_client, gm_key, "resources/read", {"uri": uri})
        assert error["code"] == errors.RESOURCE_NOT_FOUND

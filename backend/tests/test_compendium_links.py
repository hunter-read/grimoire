"""Reading links between compendium entries out of their ordinary fields.

No pack declares a link, so these pin down what counts as one: which fields are
taken to refer to other entries, and which entry a value means when several
share its name. The endpoint that serves them is tested in ``test_compendium``.
"""
from itertools import count

import pytest

from backend.services.characters.catalog_query import CatalogRow
from backend.services.characters.compendium_links import LinkIndex, id_fields, references

_ids = count()


def _fields(*names, **typed):
    return {**{name: {"type": "text"} for name in ("name", *names)}, **typed}


#: The shape the 5e sheets use, with a type (monster) nothing comes from.
TYPES = {
    "class": _fields("feature_ids", "feature_names", "saving_throws"),
    "subclass": _fields("class", "level", "feature_ids"),
    "feature": _fields("class", "origin", description={"type": "textarea"}),
    "spell": _fields("classes", "traits"),
    "feat": _fields("prerequisite"),
    "ancestry": _fields("ancestry_points"),
    "monster": _fields("condition_immunities", "armor_class"),
    "condition": _fields(),
    "item": _fields("item_type"),
    "magic_item": _fields(),
    "deity": _fields("signature_spells", "magic_item_ids"),
}
REFS = references(TYPES)


def _row(content_type, name, *, origin="srd", schema_id="s", entry_id=None, ruleset=False, **data):
    return CatalogRow(
        id=str(next(_ids)), entry_id=entry_id or name.lower().replace(" ", "-"), source="srd",
        name=name, data=data, content_type=content_type, schema_id=schema_id, origin=origin,
        ruleset=ruleset,
    )


def _follow(source, *rows, packs=("srd", "extra")):
    index = LinkIndex([source, *rows], list(packs))
    return [(row.content_type, row.name) for row in index.follow(source, REFS[source.content_type])]


def _keys(content_type):
    return {ref.key: ref.targets for ref in REFS[content_type]}


class TestReferences:
    def test_a_field_named_after_a_type_refers_to_it(self):
        assert _keys("class") == {"feature_ids": ("feature",), "feature_names": ("feature",)}
        assert _keys("spell")["classes"] == ("class",)
        assert _keys("deity")["signature_spells"] == ("spell",)
        assert references({"ancestry": {}, "feat": _fields("ancestries")})["feat"][0].targets == (
            "ancestry",
        )

    def test_ids_come_first_and_the_longest_type_wins(self):
        assert REFS["class"][0].by_id
        assert _keys("deity")["magic_item_ids"] == ("magic_item",)

    def test_a_field_that_only_resembles_a_type_is_not_a_reference(self):
        # What a monster shrugs off is not what it is about, and an armor class,
        # an item's type and a point total name no entry.
        assert REFS["monster"] == []
        assert REFS["item"] == []
        assert REFS["ancestry"] == []

    def test_origin_means_what_things_come_from_never_a_part_first(self):
        targets = _keys("feature")["origin"]
        assert {"class", "subclass"} <= set(targets)
        assert "monster" not in targets and "spell" not in targets
        assert targets[-1] == "feature"

    def test_prose_is_not_read_for_names(self):
        types = {"trait": {}, "species": _fields(traits={"type": "textarea"})}
        assert references(types)["species"] == []


class TestIdFields:
    def test_only_fields_holding_another_types_ids_are_named(self):
        fields = ["name", "feature_ids", "feature_names", "guild_id", "class", "magic_item_ids"]
        assert id_fields(fields, TYPES) == ["feature_ids", "magic_item_ids"]


class TestFollowing:
    def test_ids_and_names_lead_to_entries(self):
        druid = _row("class", "Druid")
        moon = _row("subclass", "Circle of the Moon", **{"class": "druid"}, feature_ids="wild-shape")
        shape = _row("feature", "Wild Shape")
        assert _follow(moon, druid, shape) == [("feature", "Wild Shape"), ("class", "Druid")]

    @pytest.mark.parametrize("value", ["Bard, Wizard", "Bard; Wizard", ["Bard", "Wizard"]])
    def test_a_list_of_names_leads_to_each(self, value):
        spell = _row("spell", "Sleep", classes=value)
        assert _follow(spell, _row("class", "Bard"), _row("class", "Wizard")) == [
            ("class", "Bard"), ("class", "Wizard"),
        ]

    def test_a_name_with_a_comma_is_matched_whole(self):
        feat = _row("feat", "Study", prerequisite="Sword, Shield and Song")
        assert _follow(feat, _row("feat", "Sword, Shield and Song"), _row("feat", "Sword")) == [
            ("feat", "Sword, Shield and Song"),
        ]

    def test_names_are_ignored_where_ids_were_given(self):
        fighter = _row("class", "Fighter", feature_ids="fighter-style", feature_names="Style")
        meant = _row("feature", "Fighting Style", entry_id="fighter-style")
        assert _follow(fighter, meant, _row("feature", "Style")) == [("feature", "Fighting Style")]

    def test_a_shared_name_means_the_type_that_fits(self):
        feature = _row("feature", "Druidic", origin="Druid")
        feature.data = {"origin": "Druid"}
        assert _follow(feature, _row("monster", "Druid"), _row("class", "Druid")) == [
            ("class", "Druid"),
        ]

    def test_an_origin_can_name_a_part_of_a_parent(self):
        rage = _row("feature", "Primordial Cunning")
        rage.data = {"origin": "Fury (Berserker)"}
        assert _follow(rage, _row("class", "Fury"), _row("subclass", "Berserker")) == [
            ("class", "Fury"), ("subclass", "Berserker"),
        ]
        rage.data = {"origin": "Fury (optional feature)"}
        assert _follow(rage, _row("class", "Fury")) == [("class", "Fury")]

    def test_an_entry_is_not_linked_to_itself_or_to_nothing(self):
        assert _follow(_row("feat", "Tough", prerequisite="Tough, Level 4, ")) == []
        assert _follow(_row("feat", "Odd", prerequisite=None)) == []
        assert _follow(_row("feat", "Odd", prerequisite=[3, None])) == []


class TestWhichEntryIsMeant:
    def _origins(self, source, *rows):
        index = LinkIndex([source, *rows], ["srd", "extra"])
        return [row.origin for row in index.follow(source, REFS[source.content_type])]

    def test_its_own_pack_then_the_first_linked(self):
        both = [_row("class", "Bard", origin="extra"), _row("class", "Bard", origin="srd")]
        third = _row("spell", "Hum", origin="third", classes="Bard")
        assert self._origins(third, *both) == ["srd"]
        extra = _row("spell", "Hum", origin="extra", classes="Bard")
        assert self._origins(extra, *both) == ["extra"]

    def test_a_house_version_is_linked_beside_the_packs(self):
        spell = _row("spell", "Hum", classes="Bard")
        house = _row("class", "Bard", origin="ruleset:1", ruleset=True)
        assert self._origins(spell, _row("class", "Bard"), house) == ["srd", "ruleset:1"]

    def test_a_name_two_entries_of_a_pack_share_links_to_neither(self):
        feat = _row("feat", "Keen", prerequisite="Darkvision")
        shared = [_row("feature", "Darkvision", entry_id=f"dark-{n}") for n in (1, 2)]
        assert self._origins(feat, *shared) == []

    def test_another_sheets_content_is_left_alone(self):
        spell = _row("spell", "Hum", classes="Bard")
        assert self._origins(spell, _row("class", "Bard", schema_id="other")) == []

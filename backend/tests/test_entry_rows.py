"""A content_list's rows as the sheet reads them.

A `<g-repeat>` over a content_list, a per-entry field's `visible_if`,
`disabled_if` and `default_from`, and the list's `row_computed` values all read
one row - the entry with the character's per-entry values on top - as `row`.
The screen works them out; the server checks their formulas at install, and
refuses a per-row form that reads a value only the screen has.
"""
import copy

import pytest

from backend.services.characters.expressions import each_row_reads, evaluate, parse
from backend.services.characters.layout_html import parse_layout_html
from backend.services.characters.schema import (
    MAX_ROW_COMPUTED,
    SchemaError,
    validate_schema,
)

BASE = {
    "id": "entry-rows",
    "name": "Entry Rows",
    "content_types": {
        "item": {
            "identity_field": "name",
            "fields": {
                "name": {"type": "text"},
                "attunement": {"type": "checkbox"},
                "attack_bonus": {"type": "number"},
            },
        }
    },
    "fields": {
        "proficiency": {"type": "number", "default": 2},
        "magic_items": {
            "type": "content_list",
            "content_type": "item",
            "per_entry_fields": {
                "attuned": {"type": "checkbox"},
                "equipped": {"type": "checkbox"},
                "charges": {"type": "number"},
            },
        },
        "kit": {
            "type": "content_ref",
            "content_type": "item",
            "per_entry_fields": {"worn": {"type": "checkbox"}},
        },
    },
    "computed": {"attuned_count": "count_refs(magic_items, 'attuned')"},
}


def _schema(**changes):
    """BASE with `magic_items` (or another field) changed as given."""
    document = copy.deepcopy(BASE)
    for key, value in changes.items():
        if key == "computed":
            document["computed"].update(value)
        elif key == "per":
            document["fields"]["magic_items"]["per_entry_fields"].update(value)
        else:
            document["fields"]["magic_items"][key] = value
    return document


class TestPerEntryConditions:
    def test_conditions_and_default_from_read_the_row_beside_the_sheet(self):
        validate_schema(
            _schema(
                per={
                    "attuned": {
                        "type": "checkbox",
                        "visible_if": "row.attunement",
                        "disabled_if": "not row.attuned && attuned_count >= 3",
                    },
                    "charges": {"type": "number", "default_from": "row.attack_bonus + proficiency"},
                }
            )
        )

    @pytest.mark.parametrize("key", ["visible_if", "disabled_if", "default_from"])
    def test_an_unknown_name_is_refused(self, key):
        document = _schema(per={"attuned": {"type": "checkbox", key: "row.attunement && nope"}})
        with pytest.raises(SchemaError, match=f"per-entry field 'attuned' {key}.*nope"):
            validate_schema(document)

    @pytest.mark.parametrize("key", ["visible_if", "disabled_if", "default_from"])
    def test_one_that_does_not_parse_is_refused(self, key):
        document = _schema(per={"attuned": {"type": "checkbox", key: "row.attunement &&"}})
        with pytest.raises(SchemaError, match="not a valid expression"):
            validate_schema(document)

    @pytest.mark.parametrize("value", ["", "   ", 3, None])
    def test_an_empty_one_is_refused(self, value):
        document = _schema(per={"attuned": {"type": "checkbox", "visible_if": value}})
        with pytest.raises(SchemaError, match="non-empty expression"):
            validate_schema(document)

    def test_a_content_ref_never_draws_them_so_takes_none(self):
        document = copy.deepcopy(BASE)
        document["fields"]["kit"]["per_entry_fields"]["worn"]["visible_if"] = "row.attunement"
        with pytest.raises(SchemaError, match="only a content_list's per-entry fields"):
            validate_schema(document)

    def test_a_stored_sheet_written_before_they_meant_anything_still_loads(self):
        # These keys were accepted and ignored before; such a sheet must not
        # come back empty.
        document = copy.deepcopy(BASE)
        document["fields"]["kit"]["per_entry_fields"]["worn"]["visible_if"] = "attunement"
        document["fields"]["magic_items"]["per_entry_fields"]["attuned"]["default_from"] = 3
        document["fields"]["magic_items"]["row_computed"] = "junk"
        validate_schema(document, stored=True)
        with pytest.raises(SchemaError):
            validate_schema(document)


class TestRowComputed:
    def test_values_read_the_row_the_sheet_and_each_other(self):
        validate_schema(
            _schema(
                row_computed={
                    "needs_attunement": "row.attunement && not row.attuned",
                    "to_hit": {"formula": "proficiency + row.attack_bonus"},
                    "shown": "row.needs_attunement || row.to_hit > 2",
                },
                per={"attuned": {"type": "checkbox", "visible_if": "row.needs_attunement"}},
            )
        )

    def test_only_a_content_list_has_them(self):
        document = copy.deepcopy(BASE)
        document["fields"]["kit"]["row_computed"] = {"to_hit": "row.attack_bonus"}
        with pytest.raises(SchemaError, match="only a content_list"):
            validate_schema(document)

    @pytest.mark.parametrize("value", [{}, [], "row.attack_bonus"])
    def test_must_be_a_non_empty_object(self, value):
        with pytest.raises(SchemaError, match="non-empty object"):
            validate_schema(_schema(row_computed=value))

    def test_has_a_cap(self):
        many = {f"value{i}": "1" for i in range(MAX_ROW_COMPUTED + 1)}
        with pytest.raises(SchemaError, match="more than"):
            validate_schema(_schema(row_computed=many))

    @pytest.mark.parametrize("name", ["_ref", "_inline", "1st", "to-hit", "to hit", ""])
    def test_a_name_must_be_a_plain_identifier(self, name):
        with pytest.raises(SchemaError, match="must start with a letter"):
            validate_schema(_schema(row_computed={name: "1"}))

    def test_a_name_may_not_be_a_per_entry_fields(self):
        with pytest.raises(SchemaError, match="name of a per-entry field"):
            validate_schema(_schema(row_computed={"attuned": "1"}))

    @pytest.mark.parametrize("name", ["attack_bonus", "attunement", "name"])
    def test_a_name_may_not_hide_one_of_the_entrys_own(self, name):
        with pytest.raises(SchemaError, match="entry's own properties"):
            validate_schema(_schema(row_computed={name: "1"}))

    @pytest.mark.parametrize("formula", ["", {"formula": ""}, {"label": "x"}, 4])
    def test_a_formula_must_be_given(self, formula):
        with pytest.raises(SchemaError, match="non-empty expression"):
            validate_schema(_schema(row_computed={"to_hit": formula}))

    @pytest.mark.parametrize(
        "formulas",
        [
            {"a": "row.b", "b": "1"},
            {"a": "row.a + 1"},
            {"a": "1", "b": "count_each(magic_items, true) + row.c", "c": "2"},
        ],
    )
    def test_a_value_reads_only_the_ones_before_it(self, formulas):
        with pytest.raises(SchemaError, match="declared before it"):
            validate_schema(_schema(row_computed=formulas))

    def test_a_nested_forms_row_is_not_the_lists(self):
        validate_schema(
            _schema(row_computed={"a": "count_each(magic_items, row.equipped)", "b": "row.a"})
        )

    def test_a_formula_naming_nothing_known_is_refused(self):
        with pytest.raises(SchemaError, match="row_computed 'to_hit'.*unknown name: nope"):
            validate_schema(_schema(row_computed={"to_hit": "row.attack_bonus + nope"}))


class TestPerRowFormsCannotReadThem:
    """`row_computed` values are worked out on screen only: a per-row form, here
    or there, would read nothing, so one that asks for them is refused."""

    ROW = {"to_hit": "proficiency + row.attack_bonus"}

    @pytest.mark.parametrize(
        "where, formula",
        [
            ("computed", "sum_each(magic_items, row.to_hit)"),
            ("computed", "count_each(magic_items, row.to_hit > 3)"),
            ("computed", "min_each(magic_items, row.to_hit, row.equipped, 0)"),
            ("validator", "max_each(magic_items, row.to_hit) < 10"),
            ("row_computed", "count_each(magic_items, row.to_hit > 3)"),
        ],
    )
    def test_a_form_over_the_list_reading_one_is_refused(self, where, formula):
        document = _schema(row_computed=dict(self.ROW))
        if where == "computed":
            document["computed"]["best"] = formula
        elif where == "validator":
            document["validators"] = [{"rule": formula, "message": "Too high"}]
        else:
            document["fields"]["magic_items"]["row_computed"]["best"] = formula
        with pytest.raises(SchemaError, match=r"reads to_hit from 'magic_items'"):
            validate_schema(document)

    def test_a_layout_formula_is_looked_at_too(self):
        document = _schema(row_computed=dict(self.ROW))
        document["layout_html"] = (
            '<g-if test="count_each(magic_items, row.to_hit &gt; 3)"><p>Armed</p></g-if>'
        )
        with pytest.raises(SchemaError, match=r"reads to_hit from 'magic_items'"):
            validate_schema(document)

    @pytest.mark.parametrize(
        "formula",
        [
            "sum_refs(magic_items, 'to_hit')",
            "count_refs(magic_items, 'to_hit', 3)",
            "ref(magic_items, 'to_hit')",
            "sum_qty(magic_items, 'to_hit')",
            "sum_qty(magic_items, 'charges', 'to_hit')",
            "at(magic_items, 0, 'to_hit')",
        ],
    )
    def test_a_catalog_function_naming_one_is_refused(self, formula):
        document = _schema(row_computed=dict(self.ROW))
        document["computed"]["best"] = formula
        with pytest.raises(SchemaError, match=r"reads to_hit from 'magic_items'"):
            validate_schema(document)

    def test_prose_that_quotes_a_formula_is_not_one(self):
        document = _schema(row_computed=dict(self.ROW))
        document["fields"]["magic_items"]["label"] = "sum_each(magic_items, row.to_hit)"
        document["validators"] = [
            {"rule": "proficiency > 0", "message": "count_each(magic_items, row.to_hit)"}
        ]
        validate_schema(document)

    def test_a_stored_sheet_is_not_checked_again(self):
        document = _schema(row_computed=dict(self.ROW))
        document["computed"]["best"] = "sum_each(magic_items, row.to_hit)"
        validate_schema(document, stored=True)

    def test_the_rows_stored_values_are_fine(self):
        document = _schema(row_computed=dict(self.ROW))
        document["computed"]["armed"] = "count_each(magic_items, row.equipped && row.attack_bonus)"
        document["layout_html"] = (
            '<g-repeat over="magic_items" where="row.to_hit &gt; 3">'
            '<g-value formula="signed(row.to_hit)" /></g-repeat>'
        )
        validate_schema(document)

    def test_a_form_over_another_list_is_fine(self):
        document = _schema(row_computed=dict(self.ROW))
        document["fields"]["gear"] = {
            "type": "list",
            "columns": [{"key": "to_hit", "type": "number"}],
        }
        document["computed"]["best"] = "max_each(gear, row.to_hit)"
        validate_schema(document)


class TestEachRowReads:
    LISTS = {"magic_items": {"to_hit"}}

    @pytest.mark.parametrize(
        "source, found",
        [
            ("sum_each(magic_items, row.to_hit)", ("magic_items", "to_hit")),
            ("sum_each(magic_items, 1, row.to_hit)", ("magic_items", "to_hit")),
            # A nested form's `row` is its own row.
            ("count_each(gear, count_each(magic_items, row.to_hit) > 0)", ("magic_items", "to_hit")),
            ("count_each(magic_items, count_each(gear, row.to_hit) > 0)", None),
            # Outside any form `row` is the caller's - a <g-repeat>'s row.
            ("row.to_hit + 1", None),
            ("sum_each(magic_items, row.attack_bonus)", None),
            ("sum_each(row.items, row.to_hit)", None),
            ("sum_refs(magic_items, 'to_hit')", ("magic_items", "to_hit")),
            ("sum_refs(magic_items, 'attack_bonus')", None),
            ("sum_refs(gear, 'to_hit')", None),
            ("sum_refs(row.items, 'to_hit')", None),
            ("ref(magic_items, name)", None),
            # max_each's fallback is read outside the rows.
            ("max_each(gear, 1, true, sum_each(magic_items, row.to_hit))", ("magic_items", "to_hit")),
        ],
    )
    def test_finds_the_read(self, source, found):
        assert each_row_reads(parse(source), self.LISTS) == found


class TestRowIdInPerRowForms:
    def test_a_picked_entry_reads_its_id_as_row_ref(self):
        context = {
            "spells": [{"_ref": "shield"}, {"_ref": "fireball"}, {"_inline": True, "name": "Mine"}],
            "_entries": {"shield": {"name": "Shield"}, "fireball": {"name": "Fireball"}},
        }
        assert evaluate("count_each(spells, row._ref == 'shield')", context) == 1
        # A freeform entry has no id to read.
        assert evaluate("count_each(spells, row._ref == '')", context) == 0
        # ref() still reads the entry alone.
        assert evaluate("ref(spells, '_ref')", context) == ""


class TestLayoutAttributes:
    def test_a_repeat_may_pick_its_rows_and_a_value_show_a_formula(self):
        ast = parse_layout_html(
            '<g-repeat over="magic_items" where="row.equipped &amp;&amp; row.attack_bonus">'
            '<g-value formula="signed(proficiency + row.attack_bonus)" /></g-repeat>'
        )
        assert ast[0]["attrs"]["where"] == "row.equipped && row.attack_bonus"
        assert ast[0]["children"][0]["attrs"]["formula"] == "signed(proficiency + row.attack_bonus)"

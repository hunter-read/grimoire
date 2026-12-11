"""`<g-field stepper>`: a number field's own −/+ buttons (issue #1081)."""
import pytest

from backend.services.characters import schema as svc
from backend.services.characters.layout_html import parse_layout_html


def _document(html: str, *, mobile: bool = False) -> dict:
    return {
        "id": "stepper-demo",
        "name": "Stepper Demo",
        "fields": {
            "hp": {"type": "number", "min": 0, "default": 10},
            "notes": {"type": "text"},
            "gear": {
                "type": "list",
                "columns": [{"key": "item"}, {"key": "qty", "type": "number"}],
            },
            "spells": {
                "type": "content_list",
                "content_type": "spell",
                "per_entry_fields": {
                    "uses": {"type": "number"},
                    "prepared": {"type": "checkbox"},
                },
            },
        },
        "content_types": {"spell": {"fields": {"name": {"type": "text"}}}},
        ("mobile_layout_html" if mobile else "layout_html"): html,
    }


@pytest.mark.parametrize("attr, value", [("stepper", ""), ('stepper="reset"', "reset")])
def test_a_stepper_parses_on_a_field(attr, value):
    ast = parse_layout_html(f'<g-field name="hp" {attr} />')
    assert ast[0]["attrs"] == {"name": "hp", "stepper": value}


@pytest.mark.parametrize("attr", ["stepper", 'stepper="reset"', 'stepper=""'])
def test_a_number_field_takes_a_stepper(attr):
    document = svc.validate_schema(_document(f'<g-field name="hp" {attr} />'))
    assert "stepper" in document["layout_ast"][0]["attrs"]


def test_a_stepper_on_a_text_field_is_refused():
    with pytest.raises(svc.SchemaError, match=r"<g-field name='notes' stepper> needs a number"):
        svc.validate_schema(_document('<g-field name="notes" stepper />'))


@pytest.mark.parametrize("value", ["yes", "5", "Reset"])
def test_a_stepper_takes_no_value_or_reset(value):
    with pytest.raises(svc.SchemaError, match="it takes no value, or 'reset'"):
        svc.validate_schema(_document(f'<g-field name="hp" stepper="{value}" />'))


def test_a_phone_layout_is_checked_too():
    with pytest.raises(svc.SchemaError, match="mobile_layout_html: <g-field name='notes'"):
        svc.validate_schema(_document('<g-field name="notes" stepper />', mobile=True))


def test_a_number_column_in_a_repeat_takes_a_stepper():
    html = '<g-repeat over="gear"><g-field name="qty" stepper="reset" /></g-repeat>'
    assert svc.validate_schema(_document(html))


def test_a_text_column_in_a_repeat_is_refused():
    html = '<g-repeat over="gear"><g-field name="item" stepper /></g-repeat>'
    with pytest.raises(svc.SchemaError, match="'item' stepper> needs a number"):
        svc.validate_schema(_document(html))


def test_a_per_entry_number_takes_a_stepper_and_a_checkbox_does_not():
    good = '<g-repeat over="spells"><g-field name="uses" stepper /></g-repeat>'
    assert svc.validate_schema(_document(good))
    bad = '<g-repeat over="spells"><g-field name="prepared" stepper /></g-repeat>'
    with pytest.raises(svc.SchemaError, match="'prepared' stepper> needs a number"):
        svc.validate_schema(_document(bad))


def test_a_field_on_the_character_is_still_found_inside_a_repeat():
    html = '<g-repeat over="gear"><g-field name="notes" stepper /></g-repeat>'
    with pytest.raises(svc.SchemaError, match="'notes' stepper> needs a number"):
        svc.validate_schema(_document(html))


def test_a_nested_repeat_reads_only_its_own_row():
    # The renderer draws `item` inside the spells repeat as the character's
    # field, not the outer gear row's text column: that is what is checked.
    doc = _document(
        '<g-repeat over="gear"><g-repeat over="spells">'
        '<g-field name="item" stepper /></g-repeat></g-repeat>'
    )
    doc["fields"]["item"] = {"type": "number"}
    assert svc.validate_schema(doc)


def test_an_outer_row_column_is_not_read_inside_an_inner_repeat():
    html = (
        '<g-repeat over="spells"><g-repeat over="gear">'
        '<g-field name="prepared" stepper /></g-repeat></g-repeat>'
    )
    # `prepared` is the outer entry's checkbox; inside gear it names nothing.
    assert svc.validate_schema(_document(html))


def test_a_column_name_outside_its_repeat_is_not_a_column():
    # Outside the repeat, `qty` names nothing; the renderer draws nothing for it.
    assert svc.validate_schema(_document('<g-field name="qty" stepper />'))


def test_a_field_without_a_stepper_is_untouched():
    assert svc.validate_schema(_document('<g-field name="notes" />'))

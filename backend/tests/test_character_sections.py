"""A character sheet as plain typed sections (services/characters/sections.py)."""
from backend.services.characters.sections import MAX_SHORT_TEXT, sheet_sections

DOCUMENT = {
    "fields": {
        "level": {"type": "number", "label": "Level"},
        "speed": {"type": "number", "default": 30},
        "class": {"type": "text"},
        "rank": {"type": "select", "options": [{"value": "v", "label": "Veteran"}, "Novice"]},
        "brave": {"type": "checkbox"},
        "patron": {"type": "content_ref"},
        "notes": {"type": "textarea", "label": "Backstory"},
        "skills": {"type": "multiselect", "options": [{"value": "c", "label": "Climb"}, "Hide"]},
        "spells": {"type": "content_list"},
        "gear": {
            "type": "list",
            "columns": [
                {"key": "name", "type": "text", "label": "Item"},
                {"key": "kind", "type": "select", "options": [{"value": "w", "label": "Weapon"}]},
                {"key": "pic", "type": "image"},
            ],
        },
        "portrait2": {"type": "image"},
        "hidden": {"type": "text"},
    },
    "computed": {"ac": {"label": "Armour", "formula": "10"}, "title": {"formula": "'x'"}},
    "layout": [
        {"title": "Core", "fields": ["level", "speed", "ac", "class", "rank", "brave", "patron", "title"]},
        {"title": "Story", "fields": ["notes", {"field": "skills"}, "spells", "gear", "portrait2"]},
    ],
}

DATA = {
    "level": "4",
    "class": "Ranger",
    "rank": "v",
    "brave": True,
    "patron": {"_ref": "e1"},
    "notes": "Raised by wolves.",
    "skills": ["c", "Hide"],
    "spells": [{"_ref": "e2"}, {"_inline": True, "name": "Homebrew Bolt"}, None],
    "gear": [{"name": "Bow", "kind": "w"}, "not a row", {"name": "Rope"}],
    "hidden": "secret working value",
}

ENTRIES = {"e1": {"name": "The Archfey"}, "e2": {"name": "Fire Bolt"}}


def _by_title(sections):
    return [(s["title"], s["type"]) for s in sections]


def test_follows_the_layout():
    sections = sheet_sections(DOCUMENT, DATA, {"ac": 15, "title": "Warden"}, ENTRIES)
    assert _by_title(sections) == [
        ("Core", "stats"),
        ("Core", "list"),
        ("Backstory", "text"),
        ("Skills", "list"),
        ("Spells", "list"),
        ("Gear", "table"),
    ]
    stats, lines, story, skills, spells, gear = sections
    assert stats["fields"] == [
        {"id": "level", "name": "Level", "value": 4},
        {"id": "speed", "name": "Speed", "value": 30},
        {"id": "ac", "name": "Armour", "value": 15},
    ]
    assert [i["text"] for i in lines["items"]] == [
        "Class: Ranger",
        "Rank: Veteran",
        "Brave",
        "Patron: The Archfey",
        "Title: Warden",
    ]
    assert lines["items"][2]["checked"] is True
    assert story["value"] == "Raised by wolves."
    assert [i["text"] for i in skills["items"]] == ["Climb", "Hide"]
    assert [i["text"] for i in spells["items"]] == ["Fire Bolt", "Homebrew Bolt"]
    assert gear["columns"] == [{"id": "name", "name": "Item"}, {"id": "kind", "name": "Kind"}]
    assert [r["cells"] for r in gear["rows"]] == [
        {"name": "Bow", "kind": "Weapon"},
        {"name": "Rope", "kind": ""},
    ]


def test_ids_are_unique_and_short():
    sections = sheet_sections(DOCUMENT, DATA, {"ac": 15}, ENTRIES)
    ids = [s["id"] for s in sections]
    assert len(ids) == len(set(ids)) and all(len(i) <= 100 for i in ids)


def test_fields_the_layout_leaves_out_stay_out():
    sections = sheet_sections(DOCUMENT, DATA, {}, ENTRIES)
    assert "secret working value" not in str(sections)


def test_empty_values_are_skipped():
    sections = sheet_sections(DOCUMENT, {}, {}, {})
    # Speed has a default; a checkbox always shows, ticked or not.
    assert _by_title(sections) == [("Core", "stats"), ("Core", "list")]
    assert sections[1]["items"] == [{"id": "brave", "text": "Brave", "checked": False}]


def test_no_layout_gives_one_section_in_order():
    document = {"fields": {"hp": {"type": "number"}, "name": {"type": "text"}, "odd": "x"}}
    sections = sheet_sections(document, {"hp": 7, "name": "Mira"})
    assert _by_title(sections) == [("Sheet", "stats"), ("Sheet", "list")]
    assert sections[1]["items"][0]["text"] == "Name: Mira"


def test_long_text_is_cut():
    document = {"fields": {"bio": {"type": "text"}}}
    (section,) = sheet_sections(document, {"bio": "x" * 5000})
    assert len(section["items"][0]["text"]) == MAX_SHORT_TEXT


def test_values_of_other_shapes():
    document = {
        "fields": {
            "a": {"type": "number"},
            "b": {"type": "text"},
            "c": {"type": "text"},
            "d": {"type": "number"},
        }
    }
    data = {"a": True, "b": ["x", None, "y"], "c": {"name": "Named"}, "d": "1.5"}
    (stats, lines) = sheet_sections(document, data)
    assert stats["fields"] == [{"id": "d", "name": "D", "value": 1.5}]
    assert [i["text"] for i in lines["items"]] == ["B: x, y", "C: Named"]


def test_nothing_at_all():
    assert sheet_sections({}, {}) == []
    assert sheet_sections(None, None) == []  # type: ignore[arg-type]


def test_numbers_json_cannot_carry_are_left_out():
    document = {"fields": {"a": {"type": "number"}, "b": {"type": "number"}, "c": {"type": "number"}}}
    sections = sheet_sections(document, {"a": "nan", "b": "1e999", "c": float("inf")})
    assert sections == []


def test_column_ids_stay_apart():
    document = {
        "fields": {
            "attacks": {
                "type": "list",
                "columns": [{"key": "to hit", "type": "text"}, {"key": "to-hit", "type": "text"}],
            }
        }
    }
    (table,) = sheet_sections(document, {"attacks": [{"to hit": "+5", "to-hit": "+7"}]})
    first, second = (c["id"] for c in table["columns"])
    assert first != second
    assert table["rows"][0]["cells"] == {first: "+5", second: "+7"}

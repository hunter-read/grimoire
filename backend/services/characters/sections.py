"""A character sheet as plain, typed sections, for sending it somewhere else.

Grimoire's sheets are defined by their schema and know nothing about any game
system, so a service that has never heard of the schema still needs something
it can show. This turns a sheet into four kinds of section anything can draw:

``stats``  numbers: ``{"fields": [{"id", "name", "value"}]}``
``list``   short lines: ``{"items": [{"id", "text", "checked"?}]}``
``text``   a long text: ``{"value": "..."}``
``table``  rows of a list field: ``{"columns": [{"id", "name"}], "rows": [{"id", "cells"}]}``

Every section also has ``id``, ``title`` and ``type``. They follow the sheet's
own layout: each layout section gives its numbers as a stats section, its short
values as a list, and each long text, multi-choice and list field as a section
of its own. Sizes stay within limits common to sheet editors, so one huge text
field cannot make the whole sheet unsendable.
"""
import math
import re
from typing import Any, Optional

MAX_SECTIONS = 100
MAX_FIELDS = 200
MAX_ROWS = 1000
MAX_COLUMNS = 50
MAX_TITLE = 200
MAX_SHORT_TEXT = 1000
MAX_LONG_TEXT = 100_000
MAX_ID = 100

_ID_CHARS = re.compile(r"[^A-Za-z0-9_-]+")


def _id(*parts: str) -> str:
    text = "-".join(_ID_CHARS.sub("-", p).strip("-") for p in parts if p) or "x"
    return text[:MAX_ID]


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _label(name: str, definition: Any) -> str:
    if isinstance(definition, dict):
        label = definition.get("label")
        if isinstance(label, str) and label.strip():
            return _cut(label.strip(), MAX_TITLE)
    return _cut(name.replace("_", " ").strip().capitalize() or name, MAX_TITLE)


def _option_label(definition: dict, value: Any) -> str:
    for option in definition.get("options") or []:
        if isinstance(option, dict) and option.get("value") == value:
            label = option.get("label")
            return str(label) if label is not None else str(value)
    return str(value)


def _entry_name(item: Any, entries: dict[str, Any]) -> str:
    """A referenced catalogue entry's name, inline or resolved."""
    if isinstance(item, dict):
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
        ref = item.get("_ref")
        entry = entries.get(ref) if isinstance(ref, str) else None
        if isinstance(entry, dict) and isinstance(entry.get("name"), str):
            return entry["name"]
        return str(ref or "")
    return "" if item is None else str(item)


def _number(value: Any) -> Optional[float]:
    """``value`` as a finite number, or None. NaN and infinity are not numbers
    a sheet can show, and JSON cannot carry them."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        try:
            number = float(value)
        except ValueError:
            return None
        if not math.isfinite(number):
            return None
        return int(number) if number.is_integer() else number
    return None


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (list, tuple)):
        return ", ".join(_text(v) for v in value if v not in (None, ""))
    if isinstance(value, dict):
        return _text(value.get("name") or value.get("value") or "")
    return str(value)


class _Builder:
    def __init__(self, document: dict, data: dict, computed: dict, entries: dict) -> None:
        self.fields: dict[str, Any] = document.get("fields") or {}
        self.computed_defs: dict[str, Any] = document.get("computed") or {}
        self.data = data
        self.computed = computed
        self.entries = entries
        self.sections: list[dict[str, Any]] = []

    def add(self, section: dict[str, Any]) -> None:
        if len(self.sections) < MAX_SECTIONS:
            section["id"] = _id("s", str(len(self.sections) + 1), section["id"])
            self.sections.append(section)

    def layout_section(self, title: str, names: list[str]) -> None:
        stats: list[dict[str, Any]] = []
        lines: list[dict[str, Any]] = []
        own: list[dict[str, Any]] = []
        for name in names:
            if name in self.fields:
                self.field(name, self.fields[name], stats, lines, own)
            elif name in self.computed or name in self.computed_defs:
                self.computed_value(name, stats, lines)
        base = _id(title)
        if stats:
            self.add({"id": f"{base}-stats", "title": title, "type": "stats",
                      "fields": stats[:MAX_FIELDS]})
        if lines:
            self.add({"id": f"{base}-list", "title": title, "type": "list",
                      "items": lines[:MAX_ROWS]})
        for section in own:
            self.add(section)

    def computed_value(self, name: str, stats: list, lines: list) -> None:
        value = self.computed.get(name)
        label = _label(name, self.computed_defs.get(name))
        number = _number(value)
        if number is not None:
            stats.append({"id": _id(name), "name": label, "value": number})
        elif value not in (None, ""):
            lines.append({"id": _id(name), "text": _cut(f"{label}: {_text(value)}", MAX_SHORT_TEXT)})

    def field(self, name: str, definition: Any, stats: list, lines: list, own: list) -> None:
        if not isinstance(definition, dict):
            return
        kind = definition.get("type", "text")
        value = self.data.get(name)
        label = _label(name, definition)
        if kind == "image":
            return
        if kind == "number":
            number = _number(value if value is not None else definition.get("default"))
            if number is not None:
                stats.append({"id": _id(name), "name": label, "value": number})
        elif kind == "checkbox":
            lines.append({"id": _id(name), "text": label, "checked": bool(value)})
        elif kind == "select":
            if value not in (None, ""):
                text = f"{label}: {_option_label(definition, value)}"
                lines.append({"id": _id(name), "text": _cut(text, MAX_SHORT_TEXT)})
        elif kind == "content_ref":
            entry = _entry_name(value, self.entries)
            if entry:
                lines.append({"id": _id(name), "text": _cut(f"{label}: {entry}", MAX_SHORT_TEXT)})
        elif kind == "textarea":
            text = _text(value)
            if text.strip():
                own.append({"id": _id(name), "title": label, "type": "text",
                            "value": _cut(text, MAX_LONG_TEXT)})
        elif kind in ("multiselect", "content_list"):
            items = value if isinstance(value, list) else []
            texts = [
                _option_label(definition, v) if kind == "multiselect" else _entry_name(v, self.entries)
                for v in items
            ]
            rows = [
                {"id": _id(name, str(i)), "text": _cut(t, MAX_SHORT_TEXT)}
                for i, t in enumerate(texts)
                if t
            ]
            if rows:
                own.append({"id": _id(name), "title": label, "type": "list", "items": rows[:MAX_ROWS]})
        elif kind == "list":
            own.extend(self.table(name, label, definition, value))
        else:
            text = _text(value)
            if text.strip():
                lines.append({"id": _id(name), "text": _cut(f"{label}: {text}", MAX_SHORT_TEXT)})

    def table(self, name: str, label: str, definition: dict, value: Any) -> list[dict]:
        rows_in = value if isinstance(value, list) else []
        columns = [
            c for c in (definition.get("columns") or [])
            if isinstance(c, dict) and isinstance(c.get("key"), str) and c.get("type") != "image"
        ][:MAX_COLUMNS]
        if not rows_in or not columns:
            return []
        # Keys that differ only in punctuation ("to hit", "to-hit") would share
        # an id, and one column's cells would overwrite the other's.
        ids: list[str] = []
        for column in columns:
            base = _id(column["key"])
            candidate, n = base, 2
            while candidate in ids:
                candidate, n = _id(base, str(n)), n + 1
            ids.append(candidate)
        rows = []
        for index, row in enumerate(rows_in[:MAX_ROWS]):
            if not isinstance(row, dict):
                continue
            cells = {}
            for column, column_id in zip(columns, ids):
                cell = row.get(column["key"])
                if column.get("type") == "select":
                    text = _option_label(column, cell) if cell not in (None, "") else ""
                elif column.get("type") in ("content_ref",):
                    text = _entry_name(cell, self.entries)
                else:
                    text = _text(cell)
                cells[column_id] = _cut(text, MAX_SHORT_TEXT)
            rows.append({"id": _id(name, str(index)), "cells": cells})
        return [{
            "id": _id(name),
            "title": label,
            "type": "table",
            "columns": [
                {"id": column_id, "name": _label(c["key"], c)} for c, column_id in zip(columns, ids)
            ],
            "rows": rows,
        }]


def _layout_names(section: dict) -> list[str]:
    rows = section.get("fields", section.get("rows", []))
    names = []
    for entry in rows if isinstance(rows, list) else []:
        name = entry if isinstance(entry, str) else (entry or {}).get("field")
        if isinstance(name, str) and name:
            names.append(name)
    return names


def sheet_sections(
    document: dict, data: dict, computed: Optional[dict] = None, entries: Optional[dict] = None
) -> list[dict[str, Any]]:
    """``data`` on the sheet ``document`` describes, as typed sections.

    ``computed`` are the sheet's derived values and ``entries`` the catalogue
    entries its references point at, as the character detail endpoint has them.
    A sheet laid out only in HTML, or with no layout, comes out as one section
    in the order its fields are defined; a sheet with a layout gives only the
    fields its layout shows.
    """
    builder = _Builder(document or {}, data or {}, computed or {}, entries or {})
    layout = (document or {}).get("layout")
    placed: set[str] = set()
    if isinstance(layout, list) and layout:
        for index, section in enumerate(layout):
            if not isinstance(section, dict):
                continue
            names = _layout_names(section)
            placed.update(names)
            title = _cut(str(section.get("title") or f"Section {index + 1}"), MAX_TITLE)
            builder.layout_section(title, names)
    if not placed:
        # No layout to follow: everything, in the order it is defined. A sheet
        # with a layout leaves its unplaced fields out, as the sheet itself
        # does - they are its working values, not something to show.
        builder.layout_section("Sheet", [*builder.fields, *builder.computed_defs])
    return builder.sections

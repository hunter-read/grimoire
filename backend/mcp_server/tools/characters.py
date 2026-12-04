"""Character tools: the sheets the user can read in the app.

That is the user's own characters and, in a campaign they are at the table for,
everyone's. The character handlers check it, so the tools add no rule of theirs.

A sheet is whatever fields its schema declares, so ``get_character`` is written
from the schema: each value under the label the sheet gives it, references by
the name of what they point at.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from ... import api_keys
from ...services import characters as svc
from ._base import ID_MAX_LENGTH, Tool, ToolContext, fenced, inline

LIST_LIMIT = 100
# Each of a sheet's two blocks of values: room for the largest community sheet
# (Traveller, with some thousand calculated values).
VALUES_LIMIT = 40_000
# One field, so a long backstory doesn't push the rest of the sheet out, and one
# cell of a list's row or a reference's notes, so it doesn't push out the others.
TEXT_LIMIT = 10_000
CELL_LIMIT = 1_000


class ListCharactersArgs(BaseModel):
    campaign_id: Optional[str] = Field(
        None,
        max_length=ID_MAX_LENGTH,
        description="Only this campaign's characters. The id is from list_campaigns.",
    )


def _sheet_name(c: dict[str, Any]) -> str:
    return inline(c["schema_name"] or c["schema_ref"])


def _name(c: dict[str, Any]) -> str:
    return inline(c["name"]) or "Unnamed character"


def list_characters(args: ListCharactersArgs, ctx: ToolContext) -> str:
    from ...routers.characters.core import list_characters as handler

    rows = handler(
        schema_ref=None, campaign_id=args.campaign_id, current_user=ctx.user, db=ctx.db
    )["characters"]
    if not rows:
        return "There are no characters the user can see" + (
            " in that campaign." if args.campaign_id else "."
        )
    lines = [f"Characters ({len(rows)}):"]
    for c in rows[:LIST_LIMIT]:
        bits = [
            f"sheet: {_sheet_name(c)}",
            f"campaign: {inline(c['campaign_name'])}" if c["campaign_name"] else "no campaign",
            "the user's own" if c["owned"] else f"player: {inline(c['owner_name'])}",
        ]
        if c["status"] != "active":
            bits.append(c["status"])
        lines.append(f"- {_name(c)} ({'; '.join(bits)}) [character_id: {c['id']}]")
    if len(rows) > LIST_LIMIT:
        lines.append(f"[{len(rows) - LIST_LIMIT} more not listed - filter by campaign_id]")
    return "\n".join(lines)


class CharacterArgs(BaseModel):
    character_id: str = Field(
        max_length=ID_MAX_LENGTH, description="The character's id, from list_characters."
    )


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def _label(name: str, definition: Any) -> str:
    label = definition.get("label") if isinstance(definition, dict) else None
    return _one_line(label or name)


def _dict(value: Any) -> dict[str, Any]:
    """``value`` if it is an object, else an empty one: stored data can predate
    its sheet, and a schema's unused keys aren't checked."""
    return value if isinstance(value, dict) else {}


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else f"{text[:limit].rstrip()} [... cut at {limit} characters]"


def _one_line(text: Any) -> str:
    return " ".join(str(text).split())


class _Sheet:
    """Writes a sheet's values as text, reading its schema for what they mean."""

    def __init__(self, document: dict[str, Any], entries: dict[str, Any]) -> None:
        self.content_types = _dict(document.get("content_types"))
        self.entries = entries

    def value(self, value: Any, definition: Any) -> str:
        """A field's value: on one line, or on indented lines of its own."""
        definition = _dict(definition)
        if isinstance(value, list) and any(isinstance(item, dict) for item in value):
            items = (self._item(item, definition) for item in value if not _is_empty(item))
            return _cut("".join(f"\n  - {item}" for item in items if item), TEXT_LIMIT)
        if isinstance(value, (list, dict)):
            return _cut(self._item(value, definition), TEXT_LIMIT)
        text = _cut(self._scalar(value, definition), TEXT_LIMIT)
        lines = text.splitlines()
        return text if len(lines) < 2 else "".join(f"\n  {line}" for line in lines)

    def _scalar(self, value: Any, definition: dict[str, Any]) -> str:
        if isinstance(value, bool):
            return "yes" if value else "no"
        if definition.get("type") in ("select", "multiselect"):
            for option in definition.get("options") or []:
                if isinstance(option, dict) and option.get("value") == value:
                    return str(option.get("label") or value)
        return str(value)

    def _item(self, item: Any, definition: dict[str, Any]) -> str:
        """One row of a list, one reference, or one choice, on a single line."""
        if isinstance(item, list):
            return ", ".join(self._item(part, definition) for part in item if not _is_empty(part))
        if not isinstance(item, dict):
            return _one_line(self._scalar(item, definition))
        if "_ref" in item or item.get("_inline"):
            return self._reference(item, definition)
        columns = definition.get("columns") if definition.get("type") == "list" else None
        return self._properties(item, {column.get("key"): column for column in columns or []})

    def _reference(self, item: dict[str, Any], definition: dict[str, Any]) -> str:
        """A catalog entry by name, with the summary the app shows beside it."""
        content_type = _dict(self.content_types.get(str(definition.get("content_type"))))
        if item.get("_inline"):
            # Typed by the player rather than picked, so all there is to it is here.
            name = item.get("name")
            own = {k: v for k, v in item.items() if k not in ("name", "_inline", "_per")}
            about = self._properties(own, _dict(content_type.get("fields")))
        else:
            entry = _dict(self.entries.get(str(item["_ref"])))
            identity = content_type.get("identity_field") or "name"
            name = entry.get(identity) or item["_ref"]
            about = self._summary(entry, content_type, identity) if entry else ""
        per = self._properties(_dict(item.get("_per")), _dict(definition.get("per_entry_fields")))
        detail = "; ".join(note for note in (about, per) if note)
        return _one_line(name or "unnamed") + (f" ({detail})" if detail else "")

    def _summary(self, entry: dict[str, Any], content_type: dict[str, Any], identity: str) -> str:
        """The content type's ``compact_display``, without the name it may repeat."""
        fields = _dict(content_type.get("fields"))

        def fill(token: re.Match[str]) -> str:
            value = entry.get(token[1])
            if token[1] == identity or _is_empty(value) or value is False:
                return ""
            return self._item(value, _dict(fields.get(token[1])))

        text = re.sub(r"\{(\w+)\}", fill, content_type.get("compact_display") or "")
        return _cut(_one_line(text).strip(" —–-·,;:|"), CELL_LIMIT)

    def _properties(self, values: dict[str, Any], definitions: dict[str, Any]) -> str:
        return "; ".join(
            f"{_label(key, definitions.get(key))}: "
            + _cut(self._item(value, _dict(definitions.get(key))), CELL_LIMIT)
            for key, value in values.items()
            if not _is_empty(value)
        )


def _block(values: dict[str, str], definitions: dict[str, Any]) -> str:
    """``Label: value`` lines, fenced; a label two values share also gets their names.

    Whole values are left out past ``VALUES_LIMIT``, and the note after says how many.
    """
    labels = {name: _label(name, definitions.get(name)) for name in values}
    uses = Counter(labels.values())
    lines: list[str] = []
    room = VALUES_LIMIT
    for name, text in values.items():
        line = f"{labels[name]}{f' [{name}]' if uses[labels[name]] > 1 else ''}: {text}"
        room -= len(line) + 1
        if room < 0:
            break
        lines.append(line)
    left_out = len(values) - len(lines)
    return fenced("\n".join(lines)) + (
        f"\n[{left_out} more values don't fit here - the user can see them in the app]"
        if left_out
        else ""
    )


def _sheet_sections(c: dict[str, Any], document: dict[str, Any]) -> list[str]:
    data, entries = c["data"], c["entries"]
    fields, computed = document["fields"], document.get("computed") or {}
    sheet = _Sheet(document, entries)
    visible = svc.visible_fields(document, data, entries)
    overrides = svc.computed_overrides(document, data)

    shown = {
        name: sheet.value(value, fields[name])
        for name, value in svc.field_values(document, data, entries).items()
        if visible.get(name, True) and fields[name].get("type") != "image" and not _is_empty(value)
    }
    worked_out = {
        name: sheet.value(value, computed.get(name))
        + (" (set by hand, not calculated)" if name in overrides else "")
        for name, value in c["computed"].items()
        if not _is_empty(value)
    }
    lines: list[str] = []
    if shown:
        lines += ["", "The sheet's fields (one not listed is blank or unticked):"]
        lines.append(_block(shown, fields))
    if worked_out:
        lines += ["", "What the sheet calculates from them:"]
        lines.append(_block(worked_out, computed))
    if c["validators"]:
        lines += ["", "Warnings the sheet shows:"]
        lines += [f"- {inline(v['message'] or v['rule'])}" for v in c["validators"]]
    return lines


def describe_character(ctx: ToolContext, character_id: str) -> str:
    """A character's sheet. Shared with the resource."""
    from ...routers.characters.core import get_character as handler
    from ...routers.characters.core import get_schema

    c = handler(character_id=character_id, current_user=ctx.user, db=ctx.db)
    lines = [f"# {_name(c)}", f"character_id: {c['id']}"]
    lines.append(f"Player: {inline(c['owner_name'])}" + (" (the user)" if c["owned"] else ""))
    if c["campaign_name"]:
        lines.append(f"Campaign: {inline(c['campaign_name'])} [campaign_id: {c['campaign_id']}]")
    lines.append(f"Sheet: {_sheet_name(c)}" + (f" ({inline(c['system'])})" if c["system"] else ""))
    if c["status"] != "active":
        lines.append(f"Status: {c['status']}")

    try:
        document = get_schema(schema_id=c["schema_ref"], current_user=ctx.user, db=ctx.db)["document"]
    except HTTPException:
        document = {}
    if document.get("fields"):
        return "\n".join(lines + _sheet_sections(c, document))

    # No readable copy of the sheet for this user: what is stored, as it is stored.
    stored = {k: v for k, v in c["data"].items() if not k.startswith("_") and not _is_empty(v)}
    why = "doesn't have this sheet installed" if c["schema_missing"] else "has a broken copy of this sheet"
    lines += [
        "",
        f"The user {why}, so only the stored values are known:",
        fenced(json.dumps(stored, ensure_ascii=False, indent=1), VALUES_LIMIT),
    ]
    return "\n".join(lines)


def get_character(args: CharacterArgs, ctx: ToolContext) -> str:
    return describe_character(ctx, args.character_id)


TOOLS = (
    Tool(
        name="list_characters",
        title="List characters",
        description=(
            "The user's own characters and those of everyone in their campaigns, with "
            "each one's player, campaign and character sheet. Pass a campaign_id for "
            "one party."
        ),
        arguments=ListCharactersArgs,
        permission="characters",
        level=api_keys.LEVEL_READ,
        run=list_characters,
    ),
    Tool(
        name="get_character",
        title="Read a character sheet",
        description=(
            "One character's sheet: everything filled in, the values the sheet "
            "calculates, and any warnings it shows. Use it to answer questions about a "
            "character, check one against the rules in the user's books, or find plot "
            "hooks in a background."
        ),
        arguments=CharacterArgs,
        permission="characters",
        level=api_keys.LEVEL_READ,
        run=get_character,
    ),
)

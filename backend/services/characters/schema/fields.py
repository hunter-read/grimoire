"""Validation of a schema's definitions: fields, columns, computed values, rules.

A field's own shape (its type, options, bounds and a list's columns), the
``default_from`` formulas on a list's columns, the ``computed`` formulas, the
``validators``, the JSON ``layout``, and the content types a sheet or a content
pack declares.
"""
from typing import Any

from ..expressions import EVALUATION_ERRORS, parse, referenced_names
from .base import (
    COLUMN_TYPES,
    FIELD_TYPES,
    MAX_COLUMNS,
    MAX_FIELDS,
    SchemaError,
    _CONTENT_TYPES_FIELDS,
    _DISPLAY_TOKENS,
    _NAME_RE,
    _OPTION_TYPES,
    _reject_images,
    _require_dict,
    _validate_condition,
)


def _validate_options(what: str, definition: dict) -> None:
    options = definition.get("options")
    if not isinstance(options, list) or not options:
        raise SchemaError(f"{what} is a {definition['type']} and needs a non-empty 'options' list")
    for option in options:
        if isinstance(option, dict):
            if "value" not in option:
                raise SchemaError(f"{what} has an option with no 'value'")
        elif not isinstance(option, (str, int, float)):
            raise SchemaError(f"{what} has an option that is not a value or object")


def _validate_bounds(what: str, definition: dict) -> None:
    for bound in ("min", "max"):
        if bound in definition and not isinstance(definition[bound], (int, float)):
            raise SchemaError(f"{what} has a non-numeric {bound!r}")
    low, high = definition.get("min"), definition.get("max")
    if isinstance(low, (int, float)) and isinstance(high, (int, float)) and low > high:
        raise SchemaError(f"{what} has min greater than max")


def _validate_column(field_name: str, index: int, column: Any) -> None:
    column = _require_dict(column, f"Field {field_name!r} column {index}")

    key = column.get("key")
    if not isinstance(key, str) or not _NAME_RE.match(key):
        raise SchemaError(
            f"Field {field_name!r} column {index} needs a 'key' that is a valid "
            "identifier (letters, digits, underscores)"
        )

    what = f"Field {field_name!r} column {key!r}"
    column_type = column.get("type", "text")
    if not isinstance(column_type, str) or column_type not in COLUMN_TYPES:
        allowed = ", ".join(sorted(COLUMN_TYPES))
        raise SchemaError(
            f"{what} has unknown type {column_type!r} (expected one of: {allowed})"
        )
    if column_type in _OPTION_TYPES:
        _validate_options(what, {**column, "type": column_type})
    if column_type == "number":
        _validate_bounds(what, column)
    if "entry_note" in column:
        raise SchemaError(
            f"{what} has an entry_note, but only a content_ref or content_list "
            "picks from the catalog"
        )
    # Shown to the player but not typed into: a record the sheet writes itself
    # (an action's `append`), which an edit by hand would put out of step. A
    # view setting only - the server still takes what is written there.
    if "readonly" in column and not isinstance(column["readonly"], bool):
        raise SchemaError(f"{what} readonly must be true or false")

    if "default_from" in column:
        # The names it reads are checked in `validate_schema`, which knows the
        # sheet's fields; here only its shape.
        formula = column["default_from"]
        if not isinstance(formula, str) or not formula.strip():
            raise SchemaError(f"{what} default_from must be a non-empty expression")
        if column_type == "checkbox":
            # An unticked box is stored as false, so there is no empty cell to
            # tell "not set yet" from "set to no".
            raise SchemaError(
                f"{what} is a checkbox and cannot have a default_from: an "
                "unticked box is a value the player chose"
            )


def _derived_columns(definition: Any) -> list[dict]:
    """A list field's columns that work out their value with `default_from`."""
    if not isinstance(definition, dict) or definition.get("type") != "list":
        return []
    return [
        column
        for column in definition.get("columns") or []
        if isinstance(column, dict) and column.get("default_from")
    ]


def _validate_field(name: str, definition: Any) -> None:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise SchemaError(
            f"Field name {name!r} must start with a letter and contain only "
            "letters, digits, and underscores"
        )
    _validate_definition(f"Field {name!r}", name, definition, allow_image=True)


def _validate_definition(
    what: str, name: str, definition: Any, *, allow_image: bool = False
) -> None:
    """Validate a field definition, given a caller-chosen description of it.

    Split from `_validate_field` so a nested definition — a `per_entry_fields`
    entry — is checked the same way without having to pass a synthetic name
    through the identifier rule.

    ``allow_image`` is only set for a character's own top-level fields. An image
    is a file stored against one character, so a catalog entry's property or a
    per-entry note has nowhere for its bytes to live.
    """
    definition = _require_dict(definition, what)

    field_type = definition.get("type", "text")
    if not isinstance(field_type, str) or field_type not in FIELD_TYPES:
        allowed = ", ".join(sorted(FIELD_TYPES))
        raise SchemaError(
            f"{what} has unknown type {field_type!r} (expected one of: {allowed})"
        )

    if field_type == "image":
        if not allow_image:
            raise SchemaError(
                f"{what} is an image, which only a character's own fields can be"
            )
        # The value is a file the player uploads; there is nothing a default
        # could name.
        for key in ("default", "default_from"):
            if key in definition:
                raise SchemaError(f"{what} is an image and cannot have a {key!r}")

    if field_type in _OPTION_TYPES:
        _validate_options(what, definition)
    if field_type == "number":
        _validate_bounds(what, definition)

    # A note shown beside each entry in the catalog browser - a weapon's
    # mastery, a spell's school. Its names are checked in `validate_schema`,
    # which knows the sheet's; here only that there is a catalog to note.
    if "entry_note" in definition:
        if field_type not in _CONTENT_TYPES_FIELDS:
            raise SchemaError(
                f"{what} has an entry_note, but only a content_ref or content_list "
                "picks from the catalog"
            )
        note = definition["entry_note"]
        if not isinstance(note, str) or not note.strip():
            raise SchemaError(f"{what} entry_note must be a non-empty expression")

    if field_type in _CONTENT_TYPES_FIELDS:
        content_type = definition.get("content_type")
        if not isinstance(content_type, str) or not content_type.strip():
            raise SchemaError(
                f"{what} is a {field_type} and needs a 'content_type' naming the "
                "catalog it picks from"
            )
        # Per-entry fields are the character's own notes on a referenced entry —
        # prepared, equipped, uses remaining. They are ordinary field
        # definitions, validated as such.
        per_entry = definition.get("per_entry_fields") or {}
        if not isinstance(per_entry, dict):
            raise SchemaError(f"{what} has a non-object 'per_entry_fields'")
        for per_name, per_definition in per_entry.items():
            if not _NAME_RE.match(str(per_name)):
                raise SchemaError(
                    f"{what} per-entry field {per_name!r} is not a valid identifier"
                )
            _validate_definition(
                f"{what} per-entry field {per_name!r}", per_name, per_definition
            )

    if field_type == "list":
        columns = definition.get("columns")
        if not isinstance(columns, list) or not columns:
            raise SchemaError(f"{what} is a list and needs a non-empty 'columns' list")
        if len(columns) > MAX_COLUMNS:
            raise SchemaError(f"{what} has more than {MAX_COLUMNS} columns")
        seen: set = set()
        for index, column in enumerate(columns):
            _validate_column(name, index, column)
            key = column["key"]
            if key in seen:
                raise SchemaError(f"{what} has two columns keyed {key!r}")
            seen.add(key)


def _validate_computed(name: str, definition: Any) -> tuple:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise SchemaError(f"Computed name {name!r} is not a valid identifier")

    formula = definition.get("formula") if isinstance(definition, dict) else definition
    if not isinstance(formula, str) or not formula.strip():
        raise SchemaError(f"Computed {name!r} needs a non-empty 'formula'")

    try:
        return parse(formula)
    except EVALUATION_ERRORS as exc:
        raise SchemaError(f"Computed {name!r} has an invalid formula: {exc}") from exc


def _validate_validator(
    index: int, validator: Any, known: set[str], images: frozenset = frozenset()
) -> None:
    validator = _require_dict(validator, f"Validator {index}")

    rule = validator.get("rule")
    if not isinstance(rule, str) or not rule.strip():
        raise SchemaError(f"Validator {index} needs a non-empty 'rule'")
    _validate_condition(rule, f"Validator {index} rule", known, images)

    message = validator.get("message")
    if not isinstance(message, str) or not message.strip():
        raise SchemaError(
            f"Validator {index} needs a 'message' — a rule that fires without "
            "saying why is not actionable"
        )

    severity = validator.get("severity", "warning")
    if severity not in ("warning", "error"):
        raise SchemaError(
            f"Validator {index} has severity {severity!r} (expected 'warning' or 'error')"
        )


def _validate_column_formulas(
    field_name: str, definition: Any, fields: dict, computed: dict, images: frozenset
) -> None:
    """Check the `default_from` formulas on a list field's columns.

    A column's formula is worked out once per row, against the sheet's fields
    with that row's columns laid over them, the way a `<g-repeat>` sees them. A
    column shadows a field of the same name - an image field included, so a
    column called `portrait` reads the row's cell, not the picture.

    It may not read another derived column, or itself: each row is worked out
    in one pass, so that cell would read as empty.
    """
    derived = _derived_columns(definition)
    if not derived:
        return
    column_keys = {column["key"] for column in definition["columns"] if isinstance(column, dict)}
    derived_keys = {column["key"] for column in derived}
    known = (set(fields) | column_keys) - derived_keys
    for column in derived:
        what = f"Field {field_name!r} column {column['key']!r} default_from"
        try:
            ast = parse(column["default_from"])
        except EVALUATION_ERRORS as exc:
            raise SchemaError(f"{what} is not a valid expression: {exc}") from exc
        names = referenced_names(ast)
        clash = names & derived_keys
        if clash:
            raise SchemaError(
                f"{what} reads {', '.join(repr(name) for name in sorted(clash))}, "
                "which works out its own value with default_from - a column's "
                "formula can read plain columns only"
            )
        unknown = names - known
        if unknown:
            message = (
                f"{what} references unknown "
                f"{'names' if len(unknown) > 1 else 'name'}: {', '.join(sorted(unknown))}"
            )
            if unknown & set(computed):
                message += (
                    " - default_from can read fields but not computed values, "
                    "which are worked out after it"
                )
            raise SchemaError(message)
        _reject_images(names, set(images) - column_keys, what)


def _validate_layout(layout: Any, known: set[str], images: frozenset = frozenset()) -> None:
    """Check the JSON layout tree names only fields that exist."""
    if not isinstance(layout, list):
        raise SchemaError("'layout' must be a list of sections")

    for index, section in enumerate(layout):
        section = _require_dict(section, f"Layout section {index}")
        _validate_condition(
            section.get("visible_if"), f"Layout section {index} visible_if", known, images
        )
        rows = section.get("fields", section.get("rows", []))
        if not isinstance(rows, list):
            raise SchemaError(f"Layout section {index} has a non-list 'fields'")
        for entry in rows:
            name = entry if isinstance(entry, str) else (entry or {}).get("field")
            if isinstance(name, str) and name and name not in known:
                raise SchemaError(f"Layout references unknown field {name!r}")


MAX_CONTENT_TYPES = 50


def _check_text_format(what: str, definition: Any) -> None:
    """Check a field's `format`, and its columns' and per-entry fields' too."""
    if not isinstance(definition, dict):
        return
    field_type = definition.get("type", "text")
    if "format" in definition:
        if field_type != "textarea":
            raise SchemaError(f"{what} has a 'format', which only a textarea can have")
        if definition["format"] != "markdown":
            raise SchemaError(f"{what} 'format' must be 'markdown'")
    if field_type in _CONTENT_TYPES_FIELDS:
        for name, nested in (definition.get("per_entry_fields") or {}).items():
            _check_text_format(f"{what} per-entry field {name!r}", nested)
    if field_type == "list":
        for column in definition["columns"]:
            _check_text_format(f"{what} column {column['key']!r}", column)


def _check_text_formats(fields: dict, content_types: dict) -> None:
    """Check the `format` of every field of a sheet and of its content types.

    Not run on a stored sheet: the key was accepted, and ignored, before it
    meant anything, and an unknown format still draws as plain text. A pack is
    read from its files each time, so its own types are always checked.
    """
    for name, definition in fields.items():
        _check_text_format(f"Field {name!r}", definition)
    for type_name, content_type in content_types.items():
        for name, definition in content_type["fields"].items():
            _check_text_format(f"Content type {type_name!r} field {name!r}", definition)


def _validate_content_type(name: str, definition: Any) -> None:
    """Check one `content_types` entry.

    A content type is a field schema applied to catalog entries rather than to a
    character, so its `fields` are validated exactly as a sheet's are — one
    renderer draws both, and one validator checks both.
    """
    if not isinstance(name, str) or not _NAME_RE.match(name):
        raise SchemaError(f"Content type {name!r} is not a valid identifier")
    definition = _require_dict(definition, f"Content type {name!r}")
    what = f"Content type {name!r}"

    fields = _require_dict(definition.get("fields", {}), f"{what} 'fields'")
    if not fields:
        raise SchemaError(f"{what} needs at least one field")
    if len(fields) > MAX_FIELDS:
        raise SchemaError(f"{what} has more than {MAX_FIELDS} fields")
    for field_name, field_definition in fields.items():
        if not _NAME_RE.match(str(field_name)):
            raise SchemaError(f"{what} field {field_name!r} is not a valid identifier")
        _validate_definition(f"{what} field {field_name!r}", field_name, field_definition)

    # The entry's "name" — what a reference shows and what the catalog sorts by.
    identity = definition.get("identity_field", "name")
    if not isinstance(identity, str) or identity not in fields:
        raise SchemaError(
            f"{what} identity_field {identity!r} is not one of its fields"
        )

    # Each of these names fields that must exist, so a typo is caught here
    # rather than producing an empty filter sidebar nobody can explain.
    for key in ("sort_default", "search_fields", "filter_fields"):
        names = definition.get(key)
        if names is None:
            continue
        if not isinstance(names, list):
            raise SchemaError(f"{what} {key!r} must be a list of field names")
        unknown = [n for n in names if not isinstance(n, str) or n not in fields]
        if unknown:
            raise SchemaError(
                f"{what} {key!r} names unknown "
                f"{'fields' if len(unknown) > 1 else 'field'}: {', '.join(map(str, unknown))}"
            )

    # `{"origin": "class"}`: the origin filter narrows within a chosen class.
    # One level only, so a chain or a cycle is refused rather than half-honoured.
    dependencies = definition.get("filter_depends", {})
    if not isinstance(dependencies, dict):
        raise SchemaError(f"{what} 'filter_depends' must be a mapping")
    filter_fields = definition.get("filter_fields") or []
    for child, parent in dependencies.items():
        if (
            not isinstance(child, str)
            or not isinstance(parent, str)
            or child == parent
            or child not in filter_fields
            or parent not in filter_fields
        ):
            raise SchemaError(f"{what} 'filter_depends' must map distinct filter fields")
        if parent in dependencies:
            raise SchemaError(f"{what} 'filter_depends' cannot contain chains or cycles")

    display = definition.get("compact_display")
    if display is not None:
        if not isinstance(display, str):
            raise SchemaError(f"{what} compact_display must be a string")
        unknown = [token for token in _DISPLAY_TOKENS.findall(display) if token not in fields]
        if unknown:
            raise SchemaError(
                f"{what} compact_display references unknown "
                f"{'fields' if len(unknown) > 1 else 'field'}: {', '.join(unknown)}"
            )


def validate_content_types(value: Any, *, what: str = "'content_types'") -> dict:
    """Check a table of content types outside a sheet, and return it.

    A content pack may declare types of its own in its ``_meta.json`` - the
    reference material no sheet picks from, like conditions or monsters. They
    are the same objects a sheet's ``content_types`` holds, so they pass the
    same check: one renderer draws both.
    """
    content_types = _require_dict(value, what)
    if len(content_types) > MAX_CONTENT_TYPES:
        raise SchemaError(f"{what} has more than {MAX_CONTENT_TYPES} content types")
    for type_name, type_definition in content_types.items():
        _validate_content_type(str(type_name), type_definition)
    _check_text_formats({}, content_types)
    return content_types

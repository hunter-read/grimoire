"""Validation of the rules on a content list's entries.

The formulas that read a content_list's row as ``row`` (per-entry fields'
``visible_if``, ``disabled_if`` and ``default_from``, and the list's
``row_computed`` values), the refusal of formulas that read ``row_computed``
values as stored, and a content field's ``on_pick`` rules.
"""
import re
from typing import Any

from ..expressions import EVALUATION_ERRORS, each_row_reads, parse, row_reads
from .base import SchemaError, _CONTENT_TYPES_FIELDS, _validate_condition


#: A per-entry field's formulas, each read with the entry as `row`: whether it
#: is drawn on a row, whether it is read-only there, and its starting value
#: when the entry is added.
_PER_ENTRY_FORMULAS: tuple[str, ...] = ("visible_if", "disabled_if", "default_from")
#: The name those formulas, and a list's `row_computed`, read the row by.
ENTRY_ROW_NAME = "row"
#: The most values a content_list may work out for each of its rows.
MAX_ROW_COMPUTED = 40
#: What a `row_computed` value may be called: an identifier with no leading
#: underscore, which is how a row's own bookkeeping (`_ref`, `_inline`) is named.
_ROW_COMPUTED_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


def _row_computed_formula(definition: Any) -> Any:
    """A `row_computed` value's formula, written bare or as `{"formula": ...}`."""
    return definition.get("formula") if isinstance(definition, dict) else definition


def _validate_row_computed_shape(what: str, field_type: Any, definition: dict) -> None:
    """A content_list's `row_computed`: name -> formula, worked out on screen.

    Each is worked out for every row, in order, with the row as `row`, and read
    by the layout and the per-entry fields as `row.<name>`. Here only the shape;
    `_check_entry_rows` checks the names against the sheet and the entry.
    """
    if field_type != "content_list":
        raise SchemaError(f"{what} has 'row_computed', which only a content_list can have")
    formulas = definition["row_computed"]
    if not isinstance(formulas, dict) or not formulas:
        raise SchemaError(f"{what} 'row_computed' must be a non-empty object")
    if len(formulas) > MAX_ROW_COMPUTED:
        raise SchemaError(f"{what} has more than {MAX_ROW_COMPUTED} 'row_computed' values")
    per_entry = definition.get("per_entry_fields") or {}
    for row_name, formula in formulas.items():
        label = f"{what} row_computed {row_name!r}"
        if not isinstance(row_name, str) or not _ROW_COMPUTED_NAME_RE.match(row_name):
            raise SchemaError(
                f"{label} must start with a letter and contain only letters, digits "
                "and underscores"
            )
        if row_name in per_entry:
            raise SchemaError(f"{label} has the name of a per-entry field")
        source = _row_computed_formula(formula)
        if not isinstance(source, str) or not source.strip():
            raise SchemaError(f"{label} must be a non-empty expression")


def _check_entry_rows(
    fields: dict, content_types: dict, known: set[str], images: frozenset
) -> None:
    """Check the formulas that read a content_list's row as `row`.

    A per-entry field's `visible_if`, `disabled_if` and `default_from`, and the
    list's `row_computed` values, read the row (the entry with the character's
    per-entry values on top) beside the sheet's own names. A `row_computed`
    name may not hide one of the entry's own properties, or `name`, which every
    entry has: `row.<name>` would read one where the author meant the other.
    Nor may a value read itself or one declared after it, which is not worked
    out yet when it is.

    Not run on a stored document: these keys were accepted, and ignored,
    before they meant anything, and a sheet that saved then must not come
    back empty now.
    """
    names = known | {ENTRY_ROW_NAME}
    for field_name, definition in fields.items():
        if not isinstance(definition, dict):
            continue
        field_type = definition.get("type")
        what = f"Field {field_name!r}"
        if "row_computed" in definition:
            _validate_row_computed_shape(what, field_type, definition)
        if field_type not in _CONTENT_TYPES_FIELDS:
            continue
        for per_name, per_definition in (definition.get("per_entry_fields") or {}).items():
            if not isinstance(per_definition, dict):
                continue
            for key in _PER_ENTRY_FORMULAS:
                if key not in per_definition:
                    continue
                label = f"{what} per-entry field {per_name!r} {key}"
                if field_type != "content_list":
                    raise SchemaError(
                        f"{label}: only a content_list's per-entry fields can have one"
                    )
                formula = per_definition[key]
                if not isinstance(formula, str) or not formula.strip():
                    raise SchemaError(f"{label} must be a non-empty expression")
                _validate_condition(formula, label, names, images)
        formulas = definition.get("row_computed")
        if not isinstance(formulas, dict):
            continue
        content_type = content_types.get(definition.get("content_type")) or {}
        own = set((content_type.get("fields") or {}) if isinstance(content_type, dict) else {})
        own.add("name")
        order = list(formulas)
        for index, (row_name, formula) in enumerate(formulas.items()):
            label = f"{what} row_computed {row_name!r}"
            if row_name in own:
                raise SchemaError(f"{label} has the name of one of the entry's own properties")
            source = _row_computed_formula(formula)
            _validate_condition(source, label, names, images)
            ahead = set(order[index:]) & row_reads(parse(source))
            if ahead:
                raise SchemaError(
                    f"{label} reads {', '.join(f'row.{n}' for n in sorted(ahead))}, which "
                    "is worked out at the same time or later - a value reads only the "
                    "ones declared before it"
                )


#: A string that may be a formula reading a list's rows: worth parsing.
_READS_ROWS_RE = re.compile(r"\b(?:\w+_each|ref|sum_refs|count_refs|sum_qty|at)\s*\(")
#: Keys whose text is prose for people, never a formula.
_PROSE_KEYS: frozenset = frozenset(
    {"label", "description", "help", "placeholder", "message", "confirm", "title", "text"}
)


def _refuse_each_reading_row_computed(document: Any, fields: dict) -> None:
    """Refuse a formula that reads a content_list's `row_computed` values as stored.

    Those are worked out on screen, for the layout and the per-entry fields;
    `sum_each(magic_items, row.bonus)` or `sum_refs(magic_items, 'bonus')`
    would read nothing there, and nothing on the server either. Every formula
    in the document is looked at - they sit in a dozen places, and the
    layout's - so any string outside prose keys that names a per-row form or a
    catalog function and parses is checked; one that does not parse is someone
    else's to report, or is not a formula at all.
    """
    names_by_list = {
        field_name: set(definition["row_computed"])
        for field_name, definition in fields.items()
        if isinstance(definition, dict) and isinstance(definition.get("row_computed"), dict)
    }
    if not names_by_list:
        return
    stack: list[Any] = [document]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            stack.extend(value for key, value in current.items() if key not in _PROSE_KEYS)
        elif isinstance(current, list):
            stack.extend(current)
        elif isinstance(current, str) and _READS_ROWS_RE.search(current):
            try:
                ast = parse(current)
            except EVALUATION_ERRORS:
                continue
            found = each_row_reads(ast, names_by_list)
            if found:
                list_name, row_name = found
                raise SchemaError(
                    f"The formula {current!r} reads {row_name} from {list_name!r} as "
                    "stored, but row_computed values are worked out only on screen, for "
                    "the layout and the per-entry fields: write the formula out in full "
                    "there"
                )


#: Rules one pick may carry. A pick is one player action, so this is generous.
MAX_ON_PICK_RULES = 20
#: The most a `choose` rule may ask for in one go.
MAX_CHOOSE_COUNT = 20
#: Where each `on_pick` verb may write. `grant` adds to a multiselect or a
#: content list; `choose` asks the player to pick from options, so it needs a
#: target with options to check the picks against.
_GRANT_TARGETS: frozenset = frozenset({"multiselect", "content_list"})
_CHOOSE_TARGETS: frozenset = frozenset({"multiselect"})


def _validate_on_pick(
    field_name: str,
    definition: dict,
    fields: dict,
    content_types: dict,
    prompts: frozenset | set = frozenset(),
) -> None:
    """Check a content_ref's `on_pick` rules.

    `on_pick` is what makes a choice *do* something: picking a background
    grants its skills and origin feat, picking a class asks for its skill
    choices. The rules are data - a target field and the picked entry's
    property to read - so they are checked here the way formulas are: a typo in
    a property name would otherwise grant nothing, with no sign of why.
    """
    what = f"Field {field_name!r} on_pick"
    if definition.get("type") != "content_ref":
        raise SchemaError(f"{what} only applies to a content_ref field")
    rules = definition["on_pick"]
    if not isinstance(rules, list):
        raise SchemaError(f"{what} must be a list of rules")
    if len(rules) > MAX_ON_PICK_RULES:
        raise SchemaError(f"{what} has more than {MAX_ON_PICK_RULES} rules")

    picked = content_types.get(definition.get("content_type")) or {}
    properties = set((picked.get("fields") or {}))

    def _property(rule: dict, key: str, index: int, required: bool = True) -> None:
        value = rule.get(key)
        if value is None and not required:
            return
        if not isinstance(value, str) or not value:
            raise SchemaError(f"{what} rule {index} needs a {key!r} property name")
        if value not in properties:
            raise SchemaError(
                f"{what} rule {index} reads {value!r}, which the "
                f"{definition.get('content_type')!r} content type does not declare"
            )

    for index, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise SchemaError(f"{what} rule {index} must be an object")
        verbs = [verb for verb in ("grant", "choose", "prompt") if verb in rule]
        if len(verbs) != 1:
            raise SchemaError(
                f"{what} rule {index} needs exactly one of 'grant', 'choose' or 'prompt'"
            )
        verb = verbs[0]
        target = rule[verb]
        if verb == "prompt":
            # Opens one of the sheet's prompts, reading the picked entry as `row`.
            if not isinstance(target, str) or target not in prompts:
                raise SchemaError(f"{what} rule {index} opens unknown prompt {target!r}")
            continue
        if not isinstance(target, str) or target not in fields:
            raise SchemaError(f"{what} rule {index} targets unknown field {target!r}")
        if target == field_name:
            raise SchemaError(f"{what} rule {index} cannot target its own field")
        target_type = (fields[target] or {}).get("type", "text")

        if verb == "grant":
            if target_type not in _GRANT_TARGETS:
                raise SchemaError(
                    f"{what} rule {index} grants into {target!r}, a {target_type}; "
                    "it must be a multiselect or a content_list"
                )
            if target_type == "multiselect":
                _property(rule, "from", index)
            elif "from" in rule:
                # Several entries at once - a species' traits. `from` lists
                # entry ids; `names`, a list in the same order, is what each
                # falls back to when the catalog has no such id.
                _property(rule, "from", index)
                _property(rule, "names", index, required=False)
            else:
                # A content list is granted a reference by id, falling back to
                # a named entry when the catalog has no such id.
                _property(rule, "ref", index, required="name" not in rule)
                _property(rule, "name", index, required="ref" not in rule)
            carry = rule.get("carry")
            if carry is not None:
                # Values copied from the picked entry onto a granted freeform
                # entry - the species' name as each trait's source.
                target_fields = set(
                    (content_types.get((fields[target] or {}).get("content_type")) or {})
                    .get("fields") or {}
                )
                if target_type != "content_list" or not isinstance(carry, dict):
                    raise SchemaError(f"{what} rule {index} carry needs a content_list target")
                for to_key, from_key in carry.items():
                    if to_key not in target_fields:
                        raise SchemaError(
                            f"{what} rule {index} carries into {to_key!r}, which the "
                            "target's content type does not declare"
                        )
                    if from_key not in properties:
                        raise SchemaError(
                            f"{what} rule {index} carries {from_key!r}, which the "
                            f"{definition.get('content_type')!r} content type does not declare"
                        )
            continue

        if target_type not in _CHOOSE_TARGETS:
            raise SchemaError(
                f"{what} rule {index} asks for a choice into {target!r}, a "
                f"{target_type}; it must be a multiselect"
            )
        _property(rule, "from", index)
        count = rule.get("count", 1)
        if isinstance(count, str):
            _property(rule, "count", index)
        elif isinstance(count, bool) or not isinstance(count, int) or not (
            1 <= count <= MAX_CHOOSE_COUNT
        ):
            raise SchemaError(
                f"{what} rule {index} count must be 1-{MAX_CHOOSE_COUNT} or a property name"
            )
        label = rule.get("label")
        if label is not None and (not isinstance(label, str) or len(label) > 200):
            raise SchemaError(f"{what} rule {index} label must be text under 200 characters")

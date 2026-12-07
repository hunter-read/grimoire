"""Evaluation of a character against its schema.

Coercing a submitted value to its field's type, and turning a character's
stored values into the context its formulas read, its computed values, its
validator results and which of its fields are visible.

Evaluation is forgiving: a sheet is edited in place and is routinely
half-filled, so a missing value reads as 0 rather than an error.
"""
import math
from typing import Any, Optional

from ..expressions import (
    EVALUATION_ERRORS,
    each_work_budget,
    each_work_refusals,
    evaluate,
    parse,
)
from .base import IMAGE_VALUE_RE, MAX_COMPUTE_PASSES, MAX_ROWS
from .fields import _derived_columns


#: Distinguishes "this rule could not be evaluated" from "this rule returned a
#: falsey value", which must not be reported the same way.
_UNEVALUATED = object()


def coerce_value(
    definition: dict, value: Any, content_types: Optional[dict] = None
) -> Any:
    """Coerce a submitted value to its field's type.

    Out-of-range numbers are clamped rather than rejected: the bound is there to
    guide, and refusing to save a character because a temporary buff put a score
    at 21 would lose the player's work.

    ``content_types`` is the sheet's content type table. A freeform catalog entry
    keeps the properties its content type declares - a custom trait's
    description, a custom item's weight - which the field's own definition does
    not know about.
    """
    field_type = (definition or {}).get("type", "text")

    if field_type == "checkbox":
        if isinstance(value, str):
            return value.strip().lower() in ("true", "1", "yes", "on")
        return bool(value)

    if field_type == "number":
        if value in (None, ""):
            return None
        try:
            number: Any = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(number):
            # "1e999" parses as inf, which no formula can do sums with and
            # JSON cannot carry. Treat it like any other unreadable number.
            return None
        if float(number).is_integer():
            number = int(number)
        low, high = definition.get("min"), definition.get("max")
        if isinstance(low, (int, float)):
            number = max(low, number)
        if isinstance(high, (int, float)):
            number = min(high, number)
        return number

    if field_type == "select":
        # An unrecognised choice falls back to empty rather than persisting a
        # value the sheet cannot display.
        return value if _is_option(value, _allowed_options(definition)) else ""

    if field_type == "multiselect":
        if not isinstance(value, list):
            return []
        allowed = _allowed_options(definition)
        # Order is the author's, not the order they were clicked in, so a sheet
        # reads the same each time it is opened. Duplicates collapse.
        chosen = {item for item in value if _is_option(item, allowed)}
        return [option for option in _option_values(definition) if _is_option(option, chosen)]

    if field_type == "list":
        return _coerce_rows(definition, value)

    if field_type == "content_ref":
        return _coerce_ref(definition, value, content_types)

    if field_type == "content_list":
        if not isinstance(value, list):
            return []
        refs = [_coerce_ref(definition, item, content_types) for item in value[:MAX_ROWS]]
        return [ref for ref in refs if ref]

    if field_type == "image":
        # Only ever a name this server wrote; anything else - a path, a URL -
        # reads as no image rather than something to go looking for.
        return value if isinstance(value, str) and IMAGE_VALUE_RE.match(value) else ""

    return "" if value is None else str(value)


#: Keys a stored reference carries. `_ref` is the catalog entry's id, `_source`
#: the pack it came from (two packs may each define "fireball"), `_per` the
#: character's own notes on it, and `_inline` marks a freeform entry that exists
#: only on this character.
_REF_KEYS = ("_ref", "_source", "_per", "_inline")


def _coerce_ref(definition: dict, value: Any, content_types: Optional[dict] = None) -> Any:
    """Coerce one catalog reference.

    A reference is stored, never a copy of the entry: an erratum or a ruleset
    edit then reaches every character built on it. The exception is an `_inline`
    entry — something the player typed rather than picked — which has nothing to
    reference and so carries its own values.
    """
    if not isinstance(value, dict):
        # A bare string is read as an entry id, which is what a simple schema
        # or a hand-written import is likely to contain.
        if isinstance(value, str) and value.strip():
            return {"_ref": value.strip()}
        return None

    if value.get("_inline"):
        # Freeform: keep a display name, the properties its content type
        # declares - the same form the sheet offers for it - and the declared
        # per-entry fields, and drop anything else, exactly as a list row is
        # rebuilt from its columns.
        inline: dict[str, Any] = {"_inline": True}
        name = value.get("name")
        inline["name"] = "" if name is None else str(name)
        type_definition = (content_types or {}).get(definition.get("content_type"))
        properties = (type_definition or {}).get("fields") or {}
        for key, declared in properties.items():
            if key != "name" and key in value and isinstance(declared, dict):
                inline[key] = coerce_value(declared, value[key])
        inline.update(_coerce_per_entry(definition, value.get("_per")))
        per = inline.pop("_per", None)
        if per:
            inline["_per"] = per
        return inline

    entry_id = value.get("_ref")
    if not isinstance(entry_id, str) or not entry_id.strip():
        return None

    ref: dict[str, Any] = {"_ref": entry_id.strip()}
    source = value.get("_source")
    if isinstance(source, str) and source.strip():
        ref["_source"] = source.strip()
    per = _coerce_per_entry(definition, value.get("_per")).get("_per")
    if per:
        ref["_per"] = per
    return ref


def _coerce_per_entry(definition: dict, value: Any) -> dict:
    """Coerce a reference's per-entry fields against their declarations.

    These are the character's own notes on a catalog entry — prepared, equipped,
    uses remaining — so they are coerced like any other field, and a key the
    schema does not declare is dropped.
    """
    declared = definition.get("per_entry_fields") or {}
    if not isinstance(value, dict) or not isinstance(declared, dict) or not declared:
        return {}
    per = {
        key: coerce_value(declared[key], item)
        for key, item in value.items()
        if key in declared
    }
    return {"_per": per} if per else {}


def _option_values(definition: dict) -> list:
    return [
        option["value"] if isinstance(option, dict) else option
        for option in definition.get("options", [])
    ]


def _allowed_options(definition: dict) -> set:
    # An option written as a list or object can never be chosen: it has no
    # value to compare with, and would stop the set being built at all.
    return {value for value in _option_values(definition) if _hashable(value)}


def _hashable(value: Any) -> bool:
    try:
        hash(value)
    except TypeError:
        return False
    return True


def _is_option(value: Any, allowed: set) -> bool:
    """Whether ``value`` is one of ``allowed``. A list or object never is - a
    ``default_from`` formula can work one out, and a client can send one."""
    return _hashable(value) and value in allowed


def _coerce_rows(definition: dict, value: Any) -> list:
    """Coerce a list field's rows, column by column.

    Every row is rebuilt from the declared columns, so a key the schema does not
    define is dropped rather than stored — the same rule the top-level fields
    follow, and for the same reason: a client must not be able to write
    arbitrary JSON into the row.
    """
    if not isinstance(value, list):
        return []

    columns = definition.get("columns") or []
    rows = []
    for row in value[:MAX_ROWS]:
        if not isinstance(row, dict):
            continue
        clean = {}
        for column in columns:
            key = column.get("key")
            if not key:
                continue
            if key in row:
                clean[key] = coerce_value(column, row[key])
            elif "default" in column and not column.get("default_from"):
                # A derived column's `default` is only the formula's fallback;
                # stored, it would be a value the formula never overrides.
                clean[key] = coerce_value(column, column["default"])
            else:
                clean[key] = coerce_value(column, None)
        rows.append(clean)
    return rows


#: What a field reads as when the character has no value for it. A list is an
#: empty list rather than 0 so `len(equipment)` is 0 on a new sheet instead of
#: counting a zero.
_EMPTY_BY_TYPE: dict[str, Any] = {
    "text": "",
    "textarea": "",
    "select": "",
    "checkbox": False,
    "multiselect": [],
    "list": [],
    "image": "",
}


def image_fields(document: Any) -> set[str]:
    """The names of a schema's `image` fields."""
    fields = (document or {}).get("fields") if isinstance(document, dict) else None
    if not isinstance(fields, dict):
        return set()
    return {
        name
        for name, definition in fields.items()
        if isinstance(definition, dict) and definition.get("type") == "image"
    }


# Every formula a sheet computation runs shares one per-row budget (see
# MAX_EACH_WORK in expressions/each.py), so each entry point below opens it and the
# ones they call join it.
@each_work_budget()
def _build_context(document: dict, data: dict, entries: Optional[dict] = None) -> dict:
    """The value of every field, for evaluating formulas and conditions against.

    ``entries`` maps a catalog entry id to the entry itself. It rides in the
    context under ``_entries`` so `ref()` and friends can read a referenced
    entry's own properties; without it `ref()` reads as empty, which is what a
    sheet shows before its catalog has loaded.

    A field with a ``default_from`` formula and no stored value takes the
    formula's result. Presence in ``data`` is what marks a field as the
    player's: once they set it, their value is used and the formula stops
    applying, so deriving a value never takes the choice away.
    """
    fields = document.get("fields") or {}
    context: dict[str, Any] = {}
    deferred: dict[str, dict] = {}
    for field_name, definition in fields.items():
        if field_name in data:
            context[field_name] = data[field_name]
            continue
        if isinstance(definition, dict) and definition.get("default_from"):
            # Held back: the formula may read another field, so it cannot be
            # evaluated until every plain value is in the context.
            deferred[field_name] = definition
            continue
        if isinstance(definition, dict) and "default" in definition:
            context[field_name] = definition["default"]
        else:
            field_type = (definition or {}).get("type", "text")
            context[field_name] = _EMPTY_BY_TYPE.get(field_type, 0)

    # Anything stored that the schema no longer declares still resolves, so a
    # formula referring to a since-renamed field keeps working until it is fixed.
    for key, value in data.items():
        context.setdefault(key, value)
    if entries:
        context["_entries"] = entries

    for field_name, definition in deferred.items():
        field_type = definition.get("type", "text")
        empty = _EMPTY_BY_TYPE.get(field_type, 0)
        # Seeded empty first so a `default_from` naming another deferred field
        # reads a defined value rather than tripping the evaluator.
        context.setdefault(field_name, empty)
    for field_name, definition in deferred.items():
        derived = evaluate(definition["default_from"], context, default=None)
        if derived is None or derived == "":
            field_type = definition.get("type", "text")
            derived = definition.get("default", _EMPTY_BY_TYPE.get(field_type, 0))
        context[field_name] = coerce_value(definition, derived)

    for field_name, definition in fields.items():
        derived_columns = _derived_columns(definition)
        rows = context.get(field_name)
        if derived_columns and isinstance(rows, list):
            context[field_name] = _derive_rows(derived_columns, rows, context)
    return context


def _derive_rows(columns: list[dict], rows: list, context: dict) -> list:
    """Copies of a list's rows with their empty `default_from` cells worked out.

    A cell is the player's once it holds anything: rows are stored with every
    column, a blank one as ``None`` or ``""``, so an empty cell is what "not
    set" means here and a typed ``0`` is a real value. The copies only ever go
    into the context - the stored rows are left as they are, or the derived
    value would freeze the first time the row was saved.
    """
    asts = {column["key"]: _parse_or_none(column["default_from"]) for column in columns}
    derived_rows: list = []
    for row in rows:
        if not isinstance(row, dict):
            derived_rows.append(row)
            continue
        scope = {**context, **row}
        filled = dict(row)
        for column in columns:
            key = column["key"]
            if row.get(key) not in (None, ""):
                continue
            ast = asts[key]
            value = evaluate(ast, scope, default=None) if ast is not None else None
            if value is None or value == "":
                value = column.get("default")
            filled[key] = coerce_value(column, value)
        derived_rows.append(filled)
    return derived_rows


def _parse_or_none(source: Any) -> Optional[tuple]:
    """A formula's AST, or None for one that does not parse."""
    try:
        return parse(source)
    except EVALUATION_ERRORS:
        return None


#: Where a character's overrides of computed values are stored in its data.
OVERRIDES_KEY = "_overrides"


def computed_overrides(document: dict, data: dict) -> dict:
    """The player's overrides of computed values, limited to names that exist.

    An override of a computed value the schema has since dropped is ignored
    rather than resurrected as a name, so a stale one cannot shadow a field.
    """
    computed = document.get("computed") or {}
    stored = (data or {}).get(OVERRIDES_KEY)
    if not isinstance(stored, dict) or not isinstance(computed, dict):
        return {}
    return {name: value for name, value in stored.items() if name in computed}


@each_work_budget()
def compute_values(document: dict, data: dict, entries: Optional[dict] = None) -> dict:
    """Evaluate a schema's computed values against a character's data.

    Computed values may depend on one another, and a schema author should not
    have to declare them in dependency order. Rather than topologically sorting,
    this runs repeated passes until the results stop changing — simpler, and it
    degrades gracefully on a cyclic schema instead of failing to load one.

    The player can override any computed value: `data["_overrides"]` maps a
    computed name to the value they set. An overridden value is used as-is and
    its formula never runs, and it is in the context from the first pass, so
    everything that depends on it follows — override proficiency and the save
    DC built on it changes too. A sheet's formulas are a starting point, never
    the last word.
    """
    computed = document.get("computed") or {}
    if not isinstance(computed, dict) or not computed:
        return {}

    context = _build_context(document, data, entries)
    overrides = computed_overrides(document, data)

    results: dict[str, Any] = dict(overrides)
    context.update(overrides)
    # One budget for every pass, so a schema that never settles costs no more
    # than one that does. A formula the budget refuses on a later pass keeps
    # the value an earlier pass worked out rather than falling to its default.
    with each_work_budget(fresh=True):
        for _ in range(MAX_COMPUTE_PASSES):
            changed = False
            for computed_name, definition in computed.items():
                if computed_name in overrides:
                    continue
                formula = (
                    definition.get("formula") if isinstance(definition, dict) else definition
                )
                refused = each_work_refusals()
                value = evaluate(formula, context)
                if each_work_refusals() > refused and computed_name in results:
                    continue
                if results.get(computed_name) != value:
                    results[computed_name] = value
                    context[computed_name] = value
                    changed = True
            if not changed:
                break

    return results


@each_work_budget()
def run_validators(document: dict, data: dict, entries: Optional[dict] = None) -> list[dict]:
    """Evaluate a schema's validators against a character.

    Returns the ones that *fired* — a rule states what should be true, so a
    result of false is the problem worth reporting.

    A validator whose expression cannot be evaluated is skipped rather than
    reported: schema validation already rejected unparseable rules at install,
    so reaching here means a stored document drifted, and inventing a warning
    the author never wrote would be worse than staying quiet.

    So is one attached to a field whose own `visible_if` is false (issue #765):
    the sheet does not show that field, so a warning about it has nothing to
    act on. The sheet also holds back those inside a hidden section or tab, but
    which layout draws the sheet depends on the screen, so that part stays
    with the client.
    """
    validators = document.get("validators") or []
    if not isinstance(validators, list) or not validators:
        return []

    context = _build_context(document, data, entries)
    context.update(compute_values(document, data, entries))
    fields = document.get("fields") or {}

    fired = []
    for validator in validators:
        if not isinstance(validator, dict):
            continue
        rule = validator.get("rule")
        if not isinstance(rule, str):
            continue
        field = validator.get("field")
        definition = (
            fields.get(field) if isinstance(field, str) and isinstance(fields, dict) else None
        )
        condition = definition.get("visible_if") if isinstance(definition, dict) else None
        if condition and not evaluate(condition, context, default=True):
            continue
        # A rule that cannot be evaluated yields the sentinel rather than a
        # falsey 0, so "broken" is distinguishable from "failed".
        outcome = evaluate(rule, context, default=_UNEVALUATED)
        if outcome is _UNEVALUATED or outcome:
            continue
        fired.append(
            {
                "rule": rule,
                "message": validator.get("message", ""),
                "severity": validator.get("severity", "warning"),
                "field": validator.get("field"),
            }
        )
    return fired


@each_work_budget()
def field_values(document: dict, data: dict, entries: Optional[dict] = None) -> dict[str, Any]:
    """What each filled-in field reads as on the sheet, keyed by field name.

    The player's own value, else the one the sheet works out for it
    (``default_from``) or starts it with - the stored data alone has neither.
    A field with none of those is blank on the sheet and left out: what a
    formula reads for it (0, mostly) is a placeholder, not a value.
    """
    context = _build_context(document, data, entries)
    return {
        name: context.get(name)
        for name, definition in (document.get("fields") or {}).items()
        if name in data or "default" in definition or definition.get("default_from")
    }


@each_work_budget()
def visible_fields(document: dict, data: dict, entries: Optional[dict] = None) -> dict[str, bool]:
    """Which fields a `visible_if` currently shows, keyed by field name.

    Only fields that declare one appear here; anything absent is always shown.
    The client evaluates this too, so the sheet reacts as you type — this is for
    callers that need the answer server-side.
    """
    fields = document.get("fields") or {}
    context = _build_context(document, data, entries)
    context.update(compute_values(document, data, entries))

    return {
        name: bool(evaluate(definition["visible_if"], context, default=True))
        for name, definition in fields.items()
        if isinstance(definition, dict) and definition.get("visible_if")
    }

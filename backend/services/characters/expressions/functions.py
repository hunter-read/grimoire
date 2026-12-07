"""The closed table of functions a formula may call.

Plain functions (``floor``, ``min``, ``concat``...), the list functions that
read a column out of a ``list`` field's rows, and the catalog functions that
read a picked entry's own properties. The per-row forms (``sum_each`` and the
rest) are not here: their arguments are evaluated per row, so they live in
``each`` and ``evaluator``.

Mirrors ``frontend/src/components/characters/expressions/functions.ts``. The
two engines must agree, so a change here almost always needs the same change
there.
"""
import math
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any, Callable, Union

from .values import _bounded, _equal, _to_number, _to_text, _truthy

#: round()'s digits argument is clamped to this, so it cannot ask for 10**huge.
_MAX_ROUND_DIGITS = 15


# --- functions -----------------------------------------------------------
# A closed table. A schema can call these and nothing else: no attribute access,
# no indexing into Python objects, no way to reach a builtin.


def _fn_floor(value: Any) -> int:
    return math.floor(_to_number(value))


def _fn_ceil(value: Any) -> int:
    return math.ceil(_to_number(value))


def _fn_round(value: Any, digits: Any = 0) -> Union[int, float]:
    """Round half away from zero: ``round(2.5)`` is 3, ``round(-2.5)`` is -3.

    Python's own ``round`` goes half to even, which gives 2 for 2.5 - a bug, to
    anyone reading a character sheet. The number's shortest decimal spelling is
    what gets rounded, so ``round(1.005, 2)`` is 1.01 as written rather than
    1.0 from the float just below it; the browser rounds the same digits.
    """
    places = max(-_MAX_ROUND_DIGITS, min(_MAX_ROUND_DIGITS, int(_to_number(digits))))
    # Bounded first, so the Decimal below always fits in its precision.
    number = _bounded(_to_number(value))
    if isinstance(number, int) and places >= 0:
        return number
    exact = Decimal(repr(number)) if isinstance(number, float) else Decimal(number)
    with localcontext() as context:
        context.prec = 64
        rounded = exact.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    # `+ 0` turns a rounded -0 into 0.
    return int(rounded) if places <= 0 else float(rounded) + 0.0


def _fn_abs(value: Any) -> Union[int, float]:
    return abs(_to_number(value))


def _flatten(values: tuple) -> list:
    """Accept min(a, b, c) and min(list) alike.

    `column(equipment, 'qty')` yields a list, and writing `max(column(...))`
    should give the largest quantity rather than the number of rows — which is
    what happened when a list arrived as a single argument and coerced to its
    length.
    """
    flat: list = []
    for value in values:
        flat.extend(value) if isinstance(value, list) else flat.append(value)
    return flat


def _fn_min(*values: Any) -> Union[int, float]:
    return min((_to_number(v) for v in _flatten(values)), default=0)


def _fn_max(*values: Any) -> Union[int, float]:
    return max((_to_number(v) for v in _flatten(values)), default=0)


def _fn_sum(*values: Any) -> Union[int, float]:
    total: Union[int, float] = 0
    for value in values:
        # sum(list) and sum(a, b, c) are both natural to write, so accept both.
        if isinstance(value, list):
            total += sum(_to_number(v) for v in value)
        else:
            total += _to_number(value)
    return total


def _fn_len(value: Any) -> int:
    if isinstance(value, (list, dict, str)):
        return len(value)
    return 0


def _fn_if(condition: Any, when_true: Any, when_false: Any) -> Any:
    return when_true if _truthy(condition) else when_false


def _fn_clamp(value: Any, low: Any, high: Any) -> Union[int, float]:
    return max(_to_number(low), min(_to_number(high), _to_number(value)))


def _fn_signed(value: Any) -> str:
    """Format a modifier the way a character sheet prints one: +3, -1, +0."""
    number = _to_number(value)
    return _to_text(number) if number < 0 else f"+{_to_text(number)}"


#: A joined string is capped, so a formula cannot build something enormous out
#: of a long list field.
MAX_CONCAT_LENGTH = 1000


def _fn_concat(*values: Any) -> str:
    """Join values as text — `concat(level, 'd', ref(klass, 'hit_die'))` is "5d8".

    `+` stays arithmetic, so a sheet adding two text-typed numbers still gets a
    sum; building a string is this function's job and nothing else's. Each value
    is spelled by ``_to_text``: a whole number without a trailing `.0`, `true`
    in lower case. An empty value prints as nothing.
    """
    parts = [_to_text(value) for value in values if value is not None and value is not False]
    return "".join(parts)[:MAX_CONCAT_LENGTH]


# --- list functions ------------------------------------------------------
# A `list` field is a list of row dicts, so these read a column out of every
# row. The column name arrives as a *string* — `count_where(equipment,
# 'equipped', true)` — rather than as a bare name, because a bare name would
# resolve against the character before the function ever saw it.


def _rows(value: Any) -> list:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _fn_count_where(rows: Any, column: Any, expected: Any = True) -> int:
    """How many rows have `column` equal to `expected` (default: truthy)."""
    key = _to_text(column)
    return sum(1 for row in _rows(rows) if _equal(row.get(key), expected))


def _fn_sum_where(rows: Any, column: Any, where: Any = None, expected: Any = True) -> Any:
    """Total of `column` across rows, optionally only those matching `where`."""
    key = _to_text(column)
    filter_key = None if where is None else _to_text(where)
    total: Union[int, float] = 0
    for row in _rows(rows):
        if filter_key is not None and not _equal(row.get(filter_key), expected):
            continue
        total += _to_number(row.get(key))
    return total


def _fn_any_where(rows: Any, column: Any, expected: Any = True) -> bool:
    key = _to_text(column)
    return any(_equal(row.get(key), expected) for row in _rows(rows))


def _fn_column(rows: Any, column: Any) -> list:
    """Every value of one column, for passing to sum()/min()/max()."""
    key = _to_text(column)
    return [row.get(key) for row in _rows(rows)]


def _fn_contains(haystack: Any, needle: Any) -> bool:
    """Whether a multiselect (or any list) holds a value, or text contains it."""
    if isinstance(haystack, list):
        return any(_equal(item, needle) for item in haystack)
    if isinstance(haystack, str):
        return _to_text(needle).strip().lower() in haystack.lower()
    return False


# --- catalog functions ---------------------------------------------------
# A `content_ref`/`content_list` value is a reference — {_ref, _source, _per} —
# not a copy of the entry. To read an entry's own properties a formula needs the
# resolved entry, which `compute_values` puts in the context under `_entries`
# keyed by entry id. Without it these fall back to the reference's own data, so
# a formula still evaluates (to 0/empty) rather than failing.


def _resolved(value: Any, entries: Any, with_ref: bool = False) -> list[dict]:
    """Every entry a reference or list of references points at.

    `with_ref` keeps a picked entry's id on its row as `_ref`, for the forms
    that read one row at a time: `count_each(spells, row._ref == 'shield')`.
    """
    items = value if isinstance(value, list) else [value]
    table = entries if isinstance(entries, dict) else {}
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("_inline"):
            # A freeform entry's per-entry notes count as much as a picked
            # one's - a custom item's quantity, a homebrew spell marked prepared.
            out.append({**item, **(item.get("_per") or {})})
            continue
        entry = table.get(_to_text(item.get("_ref")))
        if isinstance(entry, dict):
            # The character's own per-entry notes win over the catalog's, so
            # `ref(spells, 'prepared')` reads what the player set.
            row = {**entry, **(item.get("_per") or {})}
            if with_ref:
                row["_ref"] = _to_text(item.get("_ref"))
            out.append(row)
    return out


def _fn_ref(value: Any, prop: Any, entries: Any = None) -> Any:
    """One property of a single reference — `ref(klass, 'hit_die')`.

    Missing reads as ``""`` rather than 0, for both an unpicked reference and a
    property the entry does not carry. Empty string coerces to 0 in arithmetic,
    so `ref(klass, 'hit_die') + 1` is unaffected — but `ref(klass, 'x') != ''`
    now answers correctly, where a 0 default made every empty reference look
    like a non-empty string.
    """
    found = _resolved(value, entries)
    if not found:
        return ""
    value_found = found[0].get(_to_text(prop), "")
    return "" if value_found is None else value_found


def _fn_sum_refs(value: Any, prop: Any, entries: Any = None) -> Union[int, float]:
    """Total one property across every referenced entry."""
    return sum(_to_number(entry.get(_to_text(prop))) for entry in _resolved(value, entries))


def _fn_has_ref(value: Any, entry_id: Any) -> bool:
    """Whether a list holds a reference to one entry id."""
    items = value if isinstance(value, list) else [value]
    wanted = _to_text(entry_id).strip().lower()
    return any(
        isinstance(item, dict) and _to_text(item.get("_ref", "")).strip().lower() == wanted
        for item in items
    )


def _fn_sum_qty(value: Any, column: Any, qty: Any = "qty", entries: Any = None) -> Any:
    """Total of a column times each row's quantity - carried weight, cargo mass.

    Reads a `list` field's rows, or the entries a `content_list` picks (with the
    character's per-entry quantity on top). A row whose quantity is blank counts
    once, since an item listed without a count is one item; a quantity of 0
    counts as none.
    """
    key, qty_key = _to_text(column), _to_text(qty)
    rows = value if isinstance(value, list) else []
    if any(isinstance(row, dict) and ("_ref" in row or row.get("_inline")) for row in rows):
        rows = _resolved(rows, entries)
    total: Union[int, float] = 0
    for row in _rows(rows):
        count = row.get(qty_key)
        multiplier = 1 if count is None or _to_text(count).strip() == "" else _to_number(count)
        total += _to_number(row.get(key)) * multiplier
    return total


def _fn_count_refs(value: Any, prop: Any = None, expected: Any = True,
                   entries: Any = None) -> int:
    """How many references there are, or how many match a property."""
    if prop is None:
        items = value if isinstance(value, list) else []
        return sum(1 for item in items if isinstance(item, dict))
    key = _to_text(prop)
    return sum(
        1 for entry in _resolved(value, entries) if _equal(entry.get(key), expected)
    )


def _fn_at(value: Any, index: Any, prop: Any = None, entries: Any = None) -> Any:
    """One item of a list by position — `at(classes, 0)`, `at(levels, -1, 'die')`.

    Counts from 0; a negative index counts from the end. With a third argument
    it reads that property: a `list` row's column, or a picked entry's own
    property with the character's per-entry notes on top, as `ref` reads it.
    Without one it returns the item itself, so `ref(at(classes, 0), 'hit_die')`
    works too. Out of range, a non-list or a missing property reads as ``""``,
    like `ref`, which is 0 in arithmetic.
    """
    if not isinstance(value, list):
        return ""
    position = math.floor(_to_number(index))
    if not -len(value) <= position < len(value):  # past either end
        return ""
    item = value[position]
    if prop is None:
        return "" if item is None else item
    if not isinstance(item, dict):
        return ""
    if "_ref" in item or item.get("_inline"):
        found = _resolved(item, entries)
        if not found:
            return ""
        item = found[0]
    found_value = item.get(_to_text(prop), "")
    return "" if found_value is None else found_value


FUNCTIONS: dict[str, Callable[..., Any]] = {
    "floor": _fn_floor,
    "ceil": _fn_ceil,
    "round": _fn_round,
    "abs": _fn_abs,
    "min": _fn_min,
    "max": _fn_max,
    "sum": _fn_sum,
    "len": _fn_len,
    "if": _fn_if,
    "clamp": _fn_clamp,
    "signed": _fn_signed,
    "concat": _fn_concat,
    "count_where": _fn_count_where,
    "sum_where": _fn_sum_where,
    "any_where": _fn_any_where,
    "column": _fn_column,
    "contains": _fn_contains,
    "ref": _fn_ref,
    "sum_refs": _fn_sum_refs,
    "has_ref": _fn_has_ref,
    "count_refs": _fn_count_refs,
    "sum_qty": _fn_sum_qty,
    "at": _fn_at,
}

#: Functions that read resolved catalog entries. `_eval_node` passes the table
#: to these as a keyword, so a schema author never writes it and the function's
#: own parameter defaults still apply.
_ENTRY_AWARE: frozenset = frozenset({"ref", "sum_refs", "count_refs", "sum_qty", "at"})

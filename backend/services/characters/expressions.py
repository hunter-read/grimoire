"""A small, safe formula language for computed fields and validators.

Schemas come from strangers — a community catalogue, a pasted document — so a
formula is **parsed, never executed**. There is no ``eval``, no ``exec``, no
``compile``, and no access to Python objects from inside an expression. What
runs is a hand-written recursive-descent parser producing an AST, and a walker
that understands exactly the node types below and nothing else.

The language is deliberately small:

    arithmetic     + - * / %  and unary -
    comparison     == != < <= > >=
    logic          and or not
    conditional    cond ? a : b
    calls          floor(x), min(a, b), ... — from a closed table
    literals       numbers, 'strings', true, false, null
    names          other fields on the same character

Anything else is a parse error, which surfaces as a schema validation failure at
install time rather than a broken sheet at render time.

Division by zero yields 0 rather than raising. A character sheet mid-edit is
routinely in a nonsense state — a level of 0, an empty score box — and a sheet
that renders "0" while you fill it in is far more useful than one that refuses
to draw. The same reasoning covers unknown names, which read as 0/empty.

Formulas are also bounded, because one runs on every sheet render and a schema
can chain up to ``MAX_COMPUTED`` of them: nesting is capped at
:data:`MAX_EXPRESSION_DEPTH`, a number literal at :data:`MAX_NUMBER_LENGTH`
characters, and any number a step produces at :data:`MAX_MAGNITUDE`. Past a
bound the formula yields its default, like any other formula that cannot be
worked out - so a self-squaring chain stops at the first step that overflows
rather than growing a million-digit integer.
"""
import math
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator, Optional, Union

__all__ = [
    "EVALUATION_ERRORS",
    "ExpressionError",
    "each_work_budget",
    "each_work_refusals",
    "evaluate",
    "parse",
    "referenced_names",
    "FUNCTIONS",
]


class ExpressionError(ValueError):
    """An expression could not be parsed, or used something not in the language."""


#: How deeply parentheses, calls, conditionals and unary operators may nest.
#: Each level costs about nine Python frames, so this stays far inside the
#: interpreter's recursion limit (about 3,000 parentheses used to exhaust it).
MAX_EXPRESSION_DEPTH = 64

#: The longest expression parsed, in characters. The longest in the community
#: sheets is about 4,000; a formula on a list column runs once per row, so this
#: keeps one sheet's cost bounded.
MAX_EXPRESSION_LENGTH = 20_000

#: The longest number literal accepted, in characters. Far beyond any real
#: sheet; Python refuses to parse an int of more than 4,300 digits at all.
MAX_NUMBER_LENGTH = 32

#: The largest magnitude any step may produce. A sheet's numbers are scores,
#: weights and coin counts; this keeps every result exact in a float and in
#: JSON, and every operation on it cheap.
MAX_MAGNITUDE = 10**15

#: round()'s digits argument is clamped to this, so it cannot ask for 10**huge.
_MAX_ROUND_DIGITS = 15


# --- tokeniser -----------------------------------------------------------

_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<number>\d+\.\d+|\d+)
  | (?P<string>'[^']*'|"[^"]*")
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op><=|>=|==|!=|&&|\|\||[-+*/%<>(),?:.])
    """,
    re.VERBOSE,
)

# Word operators are tokenised as names, then promoted here. Keeping them out of
# the regex means `android` does not tokenise as `and` + `roid`.
_WORD_OPS = {"and": "&&", "or": "||", "not": "not"}
_KEYWORDS = {"true": True, "false": False, "null": None}


def _tokenise(source: str) -> list[tuple[str, Any]]:
    tokens: list[tuple[str, Any]] = []
    pos = 0
    length = len(source)
    while pos < length:
        match = _TOKEN_RE.match(source, pos)
        if not match:
            raise ExpressionError(f"Unexpected character {source[pos]!r} at {pos}")
        pos = match.end()
        kind = match.lastgroup
        text = match.group()
        if kind == "ws":
            continue
        if kind == "number":
            if len(text) > MAX_NUMBER_LENGTH:
                raise ExpressionError(f"Number at {match.start()} is too long")
            tokens.append(("num", float(text) if "." in text else int(text)))
        elif kind == "string":
            tokens.append(("str", text[1:-1]))
        elif kind == "name":
            lowered = text.lower()
            if lowered in _WORD_OPS:
                tokens.append(("op", _WORD_OPS[lowered]))
            elif lowered in _KEYWORDS:
                tokens.append(("lit", _KEYWORDS[lowered]))
            else:
                tokens.append(("name", text))
        else:
            tokens.append(("op", text))
    tokens.append(("end", None))
    return tokens


# --- functions -----------------------------------------------------------
# A closed table. A schema can call these and nothing else: no attribute access,
# no indexing into Python objects, no way to reach a builtin.


def _to_number(value: Any) -> Union[int, float]:
    """Coerce a field value to a number, treating nonsense as 0.

    Sheets are edited in place, so a field is often empty or half-typed. Every
    such state reads as 0 rather than raising, for the reason in the module
    docstring.
    """
    if value is True or value is False:
        return int(value)
    if isinstance(value, float):
        # inf and nan are not numbers a sheet can show or do sums with.
        return value if math.isfinite(value) else 0
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            number = float(text) if "." in text else int(text)
        except ValueError:
            return 0
        return number if math.isfinite(number) else 0
    if isinstance(value, (list, dict)):
        return len(value)
    return 0


def _fn_floor(value: Any) -> int:
    return math.floor(_to_number(value))


def _fn_ceil(value: Any) -> int:
    return math.ceil(_to_number(value))


def _fn_round(value: Any, digits: Any = 0) -> Union[int, float]:
    places = max(-_MAX_ROUND_DIGITS, min(_MAX_ROUND_DIGITS, int(_to_number(digits))))
    result = round(_to_number(value), places)
    return int(result) if places == 0 else result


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
    return f"+{number}" if number >= 0 else str(number)


#: A joined string is capped, so a formula cannot build something enormous out
#: of a long list field.
MAX_CONCAT_LENGTH = 1000


def _fn_concat(*values: Any) -> str:
    """Join values as text — `concat(level, 'd', ref(klass, 'hit_die'))` is "5d8".

    `+` stays arithmetic, so a sheet adding two text-typed numbers still gets a
    sum; building a string is this function's job and nothing else's. A whole
    number prints without a trailing `.0`, and an empty value prints as nothing.
    """
    parts = []
    for value in values:
        if value is None or value is False:
            continue
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        parts.append(str(value))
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
    key = str(column)
    return sum(1 for row in _rows(rows) if _equal(row.get(key), expected))


def _fn_sum_where(rows: Any, column: Any, where: Any = None, expected: Any = True) -> Any:
    """Total of `column` across rows, optionally only those matching `where`."""
    key = str(column)
    filter_key = None if where is None else str(where)
    total: Union[int, float] = 0
    for row in _rows(rows):
        if filter_key is not None and not _equal(row.get(filter_key), expected):
            continue
        total += _to_number(row.get(key))
    return total


def _fn_any_where(rows: Any, column: Any, expected: Any = True) -> bool:
    key = str(column)
    return any(_equal(row.get(key), expected) for row in _rows(rows))


def _fn_column(rows: Any, column: Any) -> list:
    """Every value of one column, for passing to sum()/min()/max()."""
    key = str(column)
    return [row.get(key) for row in _rows(rows)]


def _fn_contains(haystack: Any, needle: Any) -> bool:
    """Whether a multiselect (or any list) holds a value, or text contains it."""
    if isinstance(haystack, list):
        return any(_equal(item, needle) for item in haystack)
    if isinstance(haystack, str):
        return str(needle).strip().lower() in haystack.lower()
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
        entry = table.get(str(item.get("_ref")))
        if isinstance(entry, dict):
            # The character's own per-entry notes win over the catalog's, so
            # `ref(spells, 'prepared')` reads what the player set.
            row = {**entry, **(item.get("_per") or {})}
            if with_ref:
                row["_ref"] = str(item.get("_ref"))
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
    value_found = found[0].get(str(prop), "")
    return "" if value_found is None else value_found


def _fn_sum_refs(value: Any, prop: Any, entries: Any = None) -> Union[int, float]:
    """Total one property across every referenced entry."""
    return sum(_to_number(entry.get(str(prop))) for entry in _resolved(value, entries))


def _fn_has_ref(value: Any, entry_id: Any) -> bool:
    """Whether a list holds a reference to one entry id."""
    items = value if isinstance(value, list) else [value]
    wanted = str(entry_id).strip().lower()
    return any(
        isinstance(item, dict) and str(item.get("_ref", "")).strip().lower() == wanted
        for item in items
    )


def _fn_sum_qty(value: Any, column: Any, qty: Any = "qty", entries: Any = None) -> Any:
    """Total of a column times each row's quantity - carried weight, cargo mass.

    Reads a `list` field's rows, or the entries a `content_list` picks (with the
    character's per-entry quantity on top). A row whose quantity is blank counts
    once, since an item listed without a count is one item; a quantity of 0
    counts as none.
    """
    key, qty_key = str(column), str(qty)
    rows = value if isinstance(value, list) else []
    if any(isinstance(row, dict) and ("_ref" in row or row.get("_inline")) for row in rows):
        rows = _resolved(rows, entries)
    total: Union[int, float] = 0
    for row in _rows(rows):
        count = row.get(qty_key)
        multiplier = 1 if count is None or str(count).strip() == "" else _to_number(count)
        total += _to_number(row.get(key)) * multiplier
    return total


def _fn_count_refs(value: Any, prop: Any = None, expected: Any = True,
                   entries: Any = None) -> int:
    """How many references there are, or how many match a property."""
    if prop is None:
        items = value if isinstance(value, list) else []
        return sum(1 for item in items if isinstance(item, dict))
    key = str(prop)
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
    found_value = item.get(str(prop), "")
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


# --- per-row forms -------------------------------------------------------
# `sum_each(equipment, row.ac_bonus, row.equipped)` works a formula out once
# per row of a list - a `list` field's rows, or the entries a `content_list`
# picks with the character's per-entry values on top - and folds the results.
# Unlike every function above, the second and later arguments are not
# evaluated up front: they are evaluated per row, with `row` naming that row
# and every other name still reading the character, so a row formula can mix
# the two (`row.ac_base + min(dexterity_mod, row.dex_cap)`). They are formulas
# rather than quoted strings so validation still sees the field names they
# read.

#: The name a per-row formula reads its row through. Inside these forms it
#: shadows a field of the same name.
ROW_NAME = "row"

#: Rows a single form will visit; past it the remaining rows are ignored. A
#: list field is far shorter in practice, and nested forms multiply.
MAX_EACH_ROWS = 1000

#: Work the per-row forms may do in one sheet computation, shared by every
#: form in it - every computed value (across all of `compute_values`' passes),
#: condition and rule. A row
#: costs the size of the formulas run on it, and inside a form reading a value
#: costs its size (a list's length, a string's length / 100), whether a name
#: reads it or a call is handed it. Without one budget across the sheet, nested
#: forms multiply - six deep over a ten-row list is a million rows - a row
#: formula that rescans the list squares it, and a schema of many short
#: formulas multiplies either. Past it the formula yields its default like any
#: other bound.
MAX_EACH_WORK = 1_000_000

_EACH_FORMS: frozenset = frozenset({"sum_each", "max_each", "min_each", "count_each"})


class _EachWork:
    """The per-row budget in progress, and the rows of the forms open in it.

    ``row`` reads the innermost open form's current row from here rather than
    from a copy of the context, so a form costs nothing to start however many
    fields the sheet has. A ContextVar holds it rather than a context key, so it
    cannot collide with a field.
    """

    __slots__ = ("left", "refused", "rows")

    def __init__(self) -> None:
        self.left = MAX_EACH_WORK
        self.refused = 0
        self.rows: list[Any] = []

    def spend(self, amount: int) -> None:
        """Take ``amount`` from the budget, refusing once it runs out."""
        self.left -= amount
        if self.left < 0:
            self.refused += 1
            raise ExpressionError("Per-row forms did too much work")


_each_work: ContextVar[Optional[_EachWork]] = ContextVar("_each_work", default=None)


@contextmanager
def each_work_budget(fresh: bool = False) -> Iterator[None]:
    """Share one per-row budget across everything evaluated inside.

    A sheet computation wraps itself in this so all its formulas draw on the
    same budget; `evaluate` does too, so a formula on its own still has one.
    Nested uses join the budget already open, unless ``fresh`` asks for a new
    one - `compute_values` does, so the validators evaluated after it still
    have a budget of their own.
    """
    if not fresh and _each_work.get() is not None:
        yield
        return
    token = _each_work.set(_EachWork())
    try:
        yield
    finally:
        _each_work.reset(token)


def each_work_refusals() -> int:
    """How many times the open per-row budget has refused work; 0 outside one."""
    work = _each_work.get()
    return work.refused if work is not None else 0


def _value_cost(value: Any) -> int:
    """What reading ``value`` inside a per-row form costs."""
    if isinstance(value, (list, dict)):
        return len(value)
    if isinstance(value, str):
        return len(value) // 100
    return 0


def _size(node: Any) -> int:
    """How many AST nodes ``node`` holds - what one row of it costs."""
    count = 0
    stack: list[Any] = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            stack.extend(current)
        elif isinstance(current, tuple):
            count += 1
            stack.extend(current[1:])
    return count


def _each_rows(value: Any, entries: Any) -> list[dict]:
    """The rows a per-row form visits: list rows, or resolved catalog entries."""
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    # Cut before filtering or resolving: a schema's own `default` for a list is
    # not held to the row cap, and a nested form would walk all of it each time.
    value = value[:MAX_EACH_ROWS]
    if any(isinstance(item, dict) and ("_ref" in item or item.get("_inline")) for item in value):
        return _resolved(value, entries, with_ref=True)
    return _rows(value)


def _eval_each(name: str, args: list, context: dict) -> Any:
    """Evaluate one of `_EACH_FORMS`; its arguments arrive unevaluated."""
    work = _each_work.get()
    if work is None:
        # Reached without `evaluate` setting up a budget: start one here.
        with each_work_budget():
            return _eval_each(name, args, context)
    if not args:
        return 0
    rows = _each_rows(_eval_node(args[0], context), context.get("_entries"))
    if name == "count_each":
        formula, where, rest = None, (args[1] if len(args) > 1 else None), args[2:]
    else:
        if len(args) < 2:
            return 0
        formula, where, rest = args[1], (args[2] if len(args) > 2 else None), args[3:]
    # Only max_each/min_each take one more argument: what an empty list
    # yields. Anything else past the documented arity reads as 0, like a
    # function called wrongly.
    if len(rest) > (1 if name in ("max_each", "min_each") else 0):
        return 0

    results: list = []
    if rows:
        per_row = 1 + (_size(where) if where is not None else 0) + _size(formula)
        work.rows.append(None)
        try:
            for row in rows:
                work.spend(per_row)
                work.rows[-1] = row
                if where is not None and not _truthy(_eval_node(where, context)):
                    continue
                results.append(1 if formula is None else _to_number(_eval_node(formula, context)))
        finally:
            work.rows.pop()

    if name in ("sum_each", "count_each"):
        return sum(results)
    if not results:
        return _eval_node(rest[0], context) if rest else 0
    return max(results) if name == "max_each" else min(results)


def _truthy(value: Any) -> bool:
    """Truthiness, with the sheet-shaped exception that "0" is false."""
    if isinstance(value, str):
        text = value.strip()
        return bool(text) and text not in ("0", "false", "False")
    if isinstance(value, (list, dict)):
        return bool(value)
    return bool(_to_number(value)) if isinstance(value, (int, float, bool)) else bool(value)


# --- parser --------------------------------------------------------------
# Precedence climbing, loosest binding first. Each level returns an AST node:
# a tuple whose first element names the node type.

_COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}


class _Parser:
    def __init__(self, tokens: list[tuple[str, Any]]):
        self.tokens = tokens
        self.pos = 0
        self.depth = 0

    def descend(self) -> None:
        """Count one level of nesting, refusing past MAX_EXPRESSION_DEPTH."""
        self.depth += 1
        if self.depth > MAX_EXPRESSION_DEPTH:
            raise ExpressionError(
                f"Expression is nested more than {MAX_EXPRESSION_DEPTH} levels deep"
            )

    def peek(self) -> tuple[str, Any]:
        return self.tokens[self.pos]

    def take(self) -> tuple[str, Any]:
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def expect_op(self, op: str) -> None:
        kind, value = self.take()
        if kind != "op" or value != op:
            raise ExpressionError(f"Expected {op!r}, found {value!r}")

    def at_op(self, *ops: str) -> bool:
        kind, value = self.peek()
        return kind == "op" and value in ops

    # conditional  →  or  [ '?' expr ':' expr ]
    def parse_expression(self) -> tuple:
        # Every nested sub-expression (parentheses, call arguments, conditional
        # branches) comes back through here, so this is where depth is counted.
        self.descend()
        try:
            condition = self.parse_or()
            if self.at_op("?"):
                self.take()
                when_true = self.parse_expression()
                self.expect_op(":")
                when_false = self.parse_expression()
                return ("cond", condition, when_true, when_false)
            return condition
        finally:
            self.depth -= 1

    def parse_or(self) -> tuple:
        node = self.parse_and()
        while self.at_op("||"):
            self.take()
            node = ("or", node, self.parse_and())
        return node

    def parse_and(self) -> tuple:
        node = self.parse_not()
        while self.at_op("&&"):
            self.take()
            node = ("and", node, self.parse_not())
        return node

    def parse_not(self) -> tuple:
        if self.at_op("not"):
            self.take()
            self.descend()
            try:
                return ("not", self.parse_not())
            finally:
                self.depth -= 1
        return self.parse_comparison()

    def parse_comparison(self) -> tuple:
        node = self.parse_additive()
        while self.at_op(*_COMPARISONS):
            _, op = self.take()
            node = ("compare", op, node, self.parse_additive())
        return node

    def parse_additive(self) -> tuple:
        node = self.parse_multiplicative()
        while self.at_op("+", "-"):
            _, op = self.take()
            node = ("binary", op, node, self.parse_multiplicative())
        return node

    def parse_multiplicative(self) -> tuple:
        node = self.parse_unary()
        while self.at_op("*", "/", "%"):
            _, op = self.take()
            node = ("binary", op, node, self.parse_unary())
        return node

    def parse_unary(self) -> tuple:
        if self.at_op("-", "+"):
            _, op = self.take()
            self.descend()
            try:
                operand = self.parse_unary()
            finally:
                self.depth -= 1
            return ("neg", operand) if op == "-" else operand
        return self.parse_primary()

    def parse_primary(self) -> tuple:
        kind, value = self.take()

        if kind == "num" or kind == "str" or kind == "lit":
            return ("const", value)

        if kind == "op" and value == "(":
            node = self.parse_expression()
            self.expect_op(")")
            return node

        if kind == "name":
            if self.at_op("("):
                self.take()
                args = []
                if not self.at_op(")"):
                    args.append(self.parse_expression())
                    while self.at_op(","):
                        self.take()
                        args.append(self.parse_expression())
                self.expect_op(")")
                name = value.lower()
                if name not in FUNCTIONS and name not in _EACH_FORMS:
                    raise ExpressionError(f"Unknown function {value!r}")
                return ("call", name, args)
            # A dotted path reads one key out of a nested field value. It is a
            # path, not attribute access — the walker only ever indexes dicts.
            path = [value]
            while self.at_op("."):
                self.take()
                next_kind, next_value = self.take()
                if next_kind != "name":
                    raise ExpressionError("Expected a name after '.'")
                path.append(next_value)
            return ("name", path)

        raise ExpressionError(f"Unexpected {value!r} in expression")


def parse(source: str) -> tuple:
    """Parse an expression to an AST, raising ExpressionError if it is not valid."""
    if not isinstance(source, str) or not source.strip():
        raise ExpressionError("Expression is empty")
    if len(source) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(f"Expression is longer than {MAX_EXPRESSION_LENGTH} characters")
    parser = _Parser(_tokenise(source))
    node = parser.parse_expression()
    kind, value = parser.peek()
    if kind != "end":
        raise ExpressionError(f"Unexpected trailing {value!r}")
    return node


# --- evaluation ----------------------------------------------------------


def _lookup(path: list[str], context: dict) -> Any:
    """Read a dotted path out of the context, missing keys reading as 0.

    Inside a per-row form `row` is that form's current row, and every read
    there is paid for by its size.
    """
    current: Any = context
    work = _each_work.get()
    if work is not None and work.rows:
        if path[0] == ROW_NAME:
            current = {ROW_NAME: work.rows[-1]}
        value = _lookup_in(path, current)
        work.spend(_value_cost(value))
        return value
    return _lookup_in(path, current)


def _lookup_in(path: list[str], current: Any) -> Any:
    for key in path:
        if isinstance(current, dict):
            current = current.get(key)
        else:
            return 0
        if current is None:
            return 0
    return current


def _compare(op: str, left: Any, right: Any) -> bool:
    # Equality compares values as written so `race == 'elf'` works; the ordering
    # operators are numeric, because that is the only thing a sheet orders.
    if op == "==":
        return _equal(left, right)
    if op == "!=":
        return not _equal(left, right)
    a, b = _to_number(left), _to_number(right)
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    return a >= b


def _equal(left: Any, right: Any) -> bool:
    if isinstance(left, (list, dict)) or isinstance(right, (list, dict)):
        # A list or a reference is never equal to text: spelling one out to
        # compare would cost its whole size, and the two evaluators spell it
        # differently. Two of them compare by length, as numbers do.
        if isinstance(left, str) or isinstance(right, str):
            return False
    if isinstance(left, str) or isinstance(right, str):
        # One side being text means a text comparison was intended; compare
        # case-insensitively so `race == 'Elf'` matches a stored "elf".
        return str(left).strip().lower() == str(right).strip().lower()
    return _to_number(left) == _to_number(right)


def _bounded(value: Any) -> Any:
    """``value``, unless it is a number past MAX_MAGNITUDE or not finite."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return value
    if isinstance(value, float) and not math.isfinite(value):
        raise ExpressionError("Result is not a finite number")
    if abs(value) > MAX_MAGNITUDE:
        raise ExpressionError("Result is too large")
    return value


def _eval_node(node: tuple, context: dict) -> Any:
    kind = node[0]

    if kind == "const":
        return node[1]
    if kind == "name":
        return _lookup(node[1], context)
    if kind == "neg":
        return _bounded(-_to_number(_eval_node(node[1], context)))
    if kind == "not":
        return not _truthy(_eval_node(node[1], context))
    if kind == "and":
        return _truthy(_eval_node(node[1], context)) and _truthy(
            _eval_node(node[2], context)
        )
    if kind == "or":
        return _truthy(_eval_node(node[1], context)) or _truthy(
            _eval_node(node[2], context)
        )
    if kind == "cond":
        branch = node[2] if _truthy(_eval_node(node[1], context)) else node[3]
        return _eval_node(branch, context)
    if kind == "compare":
        return _compare(
            node[1], _eval_node(node[2], context), _eval_node(node[3], context)
        )
    if kind == "call":
        name = node[1]
        if name in _EACH_FORMS:
            return _bounded(_eval_each(name, node[2], context))
        args = [_eval_node(arg, context) for arg in node[2]]
        work = _each_work.get()
        if work is not None and work.rows:
            # Inside a per-row form a call runs once per row, so what it reads
            # is paid for on every one of them.
            work.spend(1 + sum(_value_cost(arg) for arg in args))
        # The catalog functions need the resolved entries to read an entry's own
        # properties. Threading that through as a visible argument would make
        # every formula carry `_entries`, so it is supplied here instead: an
        # author writes `ref(klass, 'hit_die')` and the table arrives behind it.
        kwargs = {}
        if name in _ENTRY_AWARE:
            # By keyword, not by position: padding the skipped parameters with
            # None would override each function's own defaults, which is how
            # `count_refs(spells, 'prepared')` came to count entries whose
            # `prepared` was None rather than True.
            kwargs["entries"] = context.get("_entries")
        try:
            return _bounded(FUNCTIONS[name](*args, **kwargs))
        except ExpressionError:
            raise
        except (TypeError, ValueError):
            # Wrong arity or an argument the function cannot use. A sheet being
            # edited hits this constantly, so it reads as 0 like everything else.
            return 0

    if kind == "binary":
        op = node[1]
        # Operands are bounded too: a field value can arrive larger than any
        # formula could produce, and dividing two such ints overflows a float.
        left = _bounded(_to_number(_eval_node(node[2], context)))
        right = _bounded(_to_number(_eval_node(node[3], context)))
        if op == "+":
            return _bounded(left + right)
        if op == "-":
            return _bounded(left - right)
        if op == "*":
            return _bounded(left * right)
        # Division by zero is routine on a half-filled sheet: see the module
        # docstring. Integer division stays integral so modifiers print cleanly.
        if op == "/":
            if right == 0:
                return 0
            result = left / right
            return _bounded(int(result) if float(result).is_integer() else result)
        if op == "%":
            return 0 if right == 0 else left % right

    raise ExpressionError(f"Unsupported expression node {kind!r}")


#: Everything ``evaluate`` turns into the default value; schema validation
#: catches the same set around ``parse``.
EVALUATION_ERRORS = (
    ExpressionError,
    RecursionError,
    OverflowError,
    ValueError,
    ZeroDivisionError,
)


def evaluate(source: Any, context: dict, default: Any = 0) -> Any:
    """Evaluate an expression against a context of field values.

    Returns ``default`` if the expression cannot be parsed or worked out.
    Callers that need to surface a bad formula (schema validation) should call
    ``parse`` directly.
    """
    try:
        with each_work_budget():
            node = source if isinstance(source, tuple) else parse(source)
            return _eval_node(node, context)
    except EVALUATION_ERRORS:
        # ExpressionError covers the bounds above. The rest should be
        # unreachable now, but a formula is stranger-supplied and runs on every
        # sheet render: whatever goes wrong, the sheet still draws.
        return default


def referenced_names(node: tuple) -> set[str]:
    """Every top-level field name an AST reads, for dependency ordering.

    Inside a per-row form's row formulas `row` names the row, not a field, so
    it is left out there.
    """
    found: set[str] = set()
    stack: list[tuple[Any, bool]] = [(node, False)]
    while stack:
        current, in_row = stack.pop()
        if not isinstance(current, tuple):
            if isinstance(current, list):
                stack.extend((item, in_row) for item in current)
            continue
        if current[0] == "name":
            if not (in_row and current[1][0] == ROW_NAME):
                found.add(current[1][0])
            continue
        if current[0] == "call" and current[1] in _EACH_FORMS and current[2]:
            args = current[2]
            # The list is read in the surrounding scope; the rest per row.
            # max_each/min_each's empty-list fallback is outer too.
            outer = [args[0]]
            inner = list(args[1:])
            if current[1] in ("max_each", "min_each") and len(args) > 3:
                outer.append(args[3])
                inner = list(args[1:3]) + list(args[4:])
            stack.extend((item, in_row) for item in outer)
            stack.extend((item, True) for item in inner)
            continue
        stack.extend((item, in_row) for item in current[1:])
    return found


#: Catalog functions that read a named property of each entry, and where the
#: property names sit among their arguments.
_PROPERTY_ARGS: dict[str, tuple[int, ...]] = {
    "ref": (1,), "sum_refs": (1,), "count_refs": (1,), "sum_qty": (1, 2), "at": (2,),
}


def row_reads(node: tuple) -> set[str]:
    """Every `row.<name>` an AST reads outside a per-row form, by name."""
    found: set[str] = set()
    stack: list[Any] = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            stack.extend(current)
            continue
        if not isinstance(current, tuple):
            continue
        if current[0] == "name":
            path = current[1]
            if len(path) > 1 and path[0] == ROW_NAME:
                found.add(path[1])
            continue
        if current[0] == "call" and current[1] in _EACH_FORMS and current[2]:
            # The rows' own `row` is another row; only the list and the
            # max_each/min_each fallback read the outer one.
            args = current[2]
            stack.append(args[0])
            if current[1] in ("max_each", "min_each") and len(args) > 3:
                stack.append(args[3])
            continue
        stack.extend(current[1:])
    return found


def each_row_reads(node: tuple, names_by_list: dict[str, set[str]]) -> Optional[tuple[str, str]]:
    """The first value a formula reads off a list's stored rows that only the screen has.

    `names_by_list` maps a list field to the row names it does not store - a
    content_list's `row_computed` values, worked out by the sheet on screen and
    never by a formula here. Returns `(list, name)` for the first such read, or
    None: `row.<name>` inside a per-row form over that list (named directly, as
    its first argument), or the name quoted as the property of a catalog
    function over it - `sum_refs(list, 'name')`. A nested form's `row` is its
    own row, and `row` outside any form is left alone: there it is whatever
    row the caller laid in the context.
    """
    stack: list[tuple[Any, Optional[str]]] = [(node, None)]
    while stack:
        current, row_list = stack.pop()
        if not isinstance(current, tuple):
            if isinstance(current, list):
                stack.extend((item, row_list) for item in current)
            continue
        if current[0] == "name":
            path = current[1]
            if (
                row_list is not None
                and len(path) > 1
                and path[0] == ROW_NAME
                and path[1] in names_by_list.get(row_list, ())
            ):
                return row_list, path[1]
            continue
        if current[0] == "call" and current[1] in _PROPERTY_ARGS and current[2]:
            args = current[2]
            over = args[0]
            if isinstance(over, tuple) and over[0] == "name" and len(over[1]) == 1:
                stored_only = names_by_list.get(over[1][0], set())
                for position in _PROPERTY_ARGS[current[1]]:
                    prop = args[position] if len(args) > position else None
                    if (
                        isinstance(prop, tuple)
                        and prop[0] == "const"
                        and prop[1] in stored_only
                    ):
                        return over[1][0], str(prop[1])
        if current[0] == "call" and current[1] in _EACH_FORMS and current[2]:
            args = current[2]
            over = args[0]
            inner_list = (
                over[1][0]
                if isinstance(over, tuple) and over[0] == "name" and len(over[1]) == 1
                else None
            )
            outer = [args[0]]
            inner = list(args[1:])
            if current[1] in ("max_each", "min_each") and len(args) > 3:
                outer.append(args[3])
                inner = list(args[1:3]) + list(args[4:])
            stack.extend((item, row_list) for item in outer)
            stack.extend((item, inner_list) for item in inner)
            continue
        stack.extend((item, row_list) for item in current[1:])
    return None

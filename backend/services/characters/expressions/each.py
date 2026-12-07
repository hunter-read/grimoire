"""The per-row forms' limits and the work budget they share.

``sum_each``, ``max_each``, ``min_each`` and ``count_each`` run a formula once
per row of a list. This module holds what they are bounded by - the row cap and
the per-sheet work budget - and the rows they visit; evaluating one lives in
``evaluator._eval_each``, beside the walker it recurses into.

Mirrors ``frontend/src/components/characters/expressions/each.ts``. The two
engines must agree, so a change here almost always needs the same change there.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator, Optional

from .functions import _resolved, _rows
from .values import ExpressionError


# --- per-row forms -------------------------------------------------------
# `sum_each(equipment, row.ac_bonus, row.equipped)` works a formula out once
# per row of a list - a `list` field's rows, or the entries a `content_list`
# picks with the character's per-entry values on top - and folds the results.
# Unlike every function in ``FUNCTIONS``, the second and later arguments are not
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

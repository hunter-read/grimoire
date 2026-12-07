"""Walking a parsed formula against a character's field values.

The walker understands exactly the AST node types ``parser`` produces and
nothing else. Division by zero and unknown names read as 0 for the reason in
the package docstring; a formula that cannot be worked out at all yields the
caller's default.

Mirrors ``frontend/src/components/characters/expressions/evaluator.ts``. The two
engines must agree, so a change here almost always needs the same change there.
"""
from typing import Any

from .each import (
    ROW_NAME,
    _EACH_FORMS,
    _each_rows,
    _each_work,
    _size,
    _value_cost,
    each_work_budget,
)
from .functions import _ENTRY_AWARE, FUNCTIONS
from .parser import parse
from .values import ExpressionError, _bounded, _equal, _to_number, _truthy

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
        # Division by zero is routine on a half-filled sheet: see the package
        # docstring. Integer division stays integral so modifiers print cleanly.
        if op == "/":
            if right == 0:
                return 0
            result = left / right
            return _bounded(int(result) if float(result).is_integer() else result)
        # Floored: the remainder takes the divisor's sign, so `x % 2` stays 0
        # or 1 for a negative x. The browser copies this; `+ 0` turns a -0.0
        # remainder into 0, which is how the browser prints it.
        if op == "%":
            return 0 if right == 0 else left % right + 0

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

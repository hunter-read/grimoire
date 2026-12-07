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

The engine is split by concern, along the same seams as its twin in the
browser, ``frontend/src/components/characters/expressions/`` (which recomputes
values as the player types). Module for module:

* ``values`` - ``ExpressionError``, the magnitude bound, and how values coerce
  (``_to_number``, ``_truthy``, ``_equal``)
* ``functions`` - the closed ``FUNCTIONS`` table: plain, list and catalog
  functions
* ``each`` - the per-row forms' row cap and shared work budget
* ``parser`` - the tokeniser and parser, and the bounds on what they accept
* ``evaluator`` - the AST walker, ``evaluate`` and ``EVALUATION_ERRORS``
* ``analysis`` - what a formula reads, for schema validation (server only)

Keep the two engines in step: a change in one almost always needs the same
change in the other. Every name the single ``expressions`` module used to hold
is re-exported here, so ``from backend.services.characters.expressions import
X`` keeps working; patch a name in the submodule that defines it.
"""
from .analysis import _PROPERTY_ARGS, each_row_reads, referenced_names, row_reads  # noqa: F401
from .each import (  # noqa: F401
    _EACH_FORMS,
    MAX_EACH_ROWS,
    MAX_EACH_WORK,
    ROW_NAME,
    _each_rows,
    _each_work,
    _EachWork,
    _size,
    _value_cost,
    each_work_budget,
    each_work_refusals,
)
from .evaluator import (  # noqa: F401
    EVALUATION_ERRORS,
    _compare,
    _eval_each,
    _eval_node,
    _lookup,
    _lookup_in,
    evaluate,
)
from .functions import (  # noqa: F401
    _ENTRY_AWARE,
    _MAX_ROUND_DIGITS,
    FUNCTIONS,
    MAX_CONCAT_LENGTH,
    _flatten,
    _fn_abs,
    _fn_any_where,
    _fn_at,
    _fn_ceil,
    _fn_clamp,
    _fn_column,
    _fn_concat,
    _fn_contains,
    _fn_count_refs,
    _fn_count_where,
    _fn_floor,
    _fn_has_ref,
    _fn_if,
    _fn_len,
    _fn_max,
    _fn_min,
    _fn_ref,
    _fn_round,
    _fn_signed,
    _fn_sum,
    _fn_sum_qty,
    _fn_sum_refs,
    _fn_sum_where,
    _resolved,
    _rows,
)
from .parser import (  # noqa: F401
    _COMPARISONS,
    _KEYWORDS,
    _TOKEN_RE,
    _WORD_OPS,
    MAX_EXPRESSION_DEPTH,
    MAX_EXPRESSION_LENGTH,
    MAX_NUMBER_LENGTH,
    _Parser,
    _tokenise,
    parse,
)
from .values import (  # noqa: F401
    MAX_MAGNITUDE,
    ExpressionError,
    _bounded,
    _equal,
    _to_number,
    _truthy,
)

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

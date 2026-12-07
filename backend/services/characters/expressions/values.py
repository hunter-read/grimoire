"""How the formula language reads values, and the error and bound it shares.

Part of the sheet formula engine: the language itself, and why a nonsense value
reads as 0 rather than raising, are described in the package docstring
(``expressions/__init__.py``). Every other module here builds on this one.

Mirrors ``frontend/src/components/characters/expressions/values.ts``. The two
engines must agree, so a change here almost always needs the same change there.
"""
import math
from typing import Any, Union


class ExpressionError(ValueError):
    """An expression could not be parsed, or used something not in the language."""


#: The largest magnitude any step may produce. A sheet's numbers are scores,
#: weights and coin counts; this keeps every result exact in a float and in
#: JSON, and every operation on it cheap.
MAX_MAGNITUDE = 10**15


def _to_number(value: Any) -> Union[int, float]:
    """Coerce a field value to a number, treating nonsense as 0.

    Sheets are edited in place, so a field is often empty or half-typed. Every
    such state reads as 0 rather than raising, for the reason in the package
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


def _truthy(value: Any) -> bool:
    """Truthiness, with the sheet-shaped exception that "0" is false."""
    if isinstance(value, str):
        text = value.strip()
        return bool(text) and text not in ("0", "false", "False")
    if isinstance(value, (list, dict)):
        return bool(value)
    return bool(_to_number(value)) if isinstance(value, (int, float, bool)) else bool(value)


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

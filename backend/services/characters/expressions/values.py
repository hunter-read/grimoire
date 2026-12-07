"""How the formula language reads values, and the error and bound it shares.

Part of the sheet formula engine: the language itself, and why a nonsense value
reads as 0 rather than raising, are described in the package docstring
(``expressions/__init__.py``). Every other module here builds on this one.

Mirrors ``frontend/src/components/characters/expressions/values.ts``. The two
engines must agree, so a change here almost always needs the same change there.
"""
import math
import re
from decimal import Decimal
from typing import Any, Union


class ExpressionError(ValueError):
    """An expression could not be parsed, or used something not in the language."""


#: The largest magnitude any step may produce. A sheet's numbers are scores,
#: weights and coin counts; this keeps every result exact in a float and in
#: JSON, and every operation on it cheap.
MAX_MAGNITUDE = 10**15

#: The longest number accepted, in characters: a literal in a formula, or text
#: read as a number. Far beyond any real sheet; Python refuses to parse an int
#: of more than 4,300 digits at all.
MAX_NUMBER_LENGTH = 32

#: The one spelling text may take to read as a number: a plain decimal with an
#: optional sign and fraction - `12`, `-3`, `+4`, `2.5`, `.5`, `5.`. No
#: exponents, hex or `_` separators: Python's `int()` and the browser's
#: `Number()` each accept some of those and refuse others, and the two engines
#: must read the same text as the same number.
_NUMBER_TEXT = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)")


def _to_number(value: Any) -> Union[int, float]:
    """Coerce a field value to a number, treating nonsense as 0.

    Sheets are edited in place, so a field is often empty or half-typed. Every
    such state reads as 0 rather than raising, for the reason in the package
    docstring. Text reads as a number only when it is a plain decimal
    (``_NUMBER_TEXT``).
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
        if len(text) > MAX_NUMBER_LENGTH or not _NUMBER_TEXT.fullmatch(text):
            return 0
        return float(text) if "." in text else int(text)
    if isinstance(value, (list, dict)):
        return len(value)
    return 0


def _number_text(number: float) -> str:
    """A float spelled as the browser's ``String(number)`` spells it.

    A whole number has no ``.0`` (``3.0`` is ``3``), and the switch to an
    exponent falls where JavaScript puts it - below 1e-6 and from 1e21 - rather
    than where Python's ``repr`` does. Both start from the same shortest
    round-tripping digits, so only the layout needs copying.
    """
    if math.isnan(number):
        return "NaN"
    if math.isinf(number):
        return "Infinity" if number > 0 else "-Infinity"
    if number.is_integer() and abs(number) < 1e21:
        return str(int(number))  # also turns -0.0 into "0", as JS does
    _, digit_tuple, exponent = Decimal(repr(abs(number))).normalize().as_tuple()
    assert isinstance(exponent, int)  # finite, checked above
    digits = "".join(str(digit) for digit in digit_tuple)
    count = len(digits)
    point = exponent + count  # where the decimal point falls in `digits`
    if count <= point <= 21:
        text = digits + "0" * (point - count)
    elif 0 < point <= 21:
        text = f"{digits[:point]}.{digits[point:]}"
    elif -6 < point <= 0:
        text = "0." + "0" * -point + digits
    else:
        mantissa = digits if count == 1 else f"{digits[0]}.{digits[1:]}"
        power = point - 1
        text = f"{mantissa}e{'+' if power >= 0 else '-'}{abs(power)}"
    return "-" + text if number < 0 else text


def _to_text(value: Any) -> str:
    """A value as text, spelled the same way by both engines.

    Used wherever a value turns into text: ``concat``, ``signed``, comparing
    with text, and a column or property name. A number prints as the browser
    prints it (``3.0`` is ``3``), booleans in lower case, a missing value as
    nothing, a list as its items joined with ", ", and a reference (a dict) as
    nothing, since it has no text of its own.
    """
    if value is None:
        return ""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, float):
        return _number_text(value)
    if isinstance(value, (int, str)):
        return str(value)
    if isinstance(value, list):
        return ", ".join(_to_text(item) for item in value)
    return ""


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
        return _to_text(left).strip().lower() == _to_text(right).strip().lower()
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

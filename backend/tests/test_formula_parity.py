"""The server's formula engine against the table both engines share.

The browser recomputes a sheet's formulas as you type and the server recomputes
them before storing, so the two must give the same answer for every formula.
``fixtures/formula_parity.json`` is the one list of formulas and expected values;
``frontend/src/components/characters/expressions.parity.test.ts`` runs the same
list through the browser's engine.
"""
import json
from pathlib import Path

import pytest

from backend.services import characters as svc

_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "formula_parity.json").read_text(encoding="utf-8")
)["cases"]


@pytest.mark.parametrize(
    "case", _CASES, ids=[f"{i}:{case['formula'][:40]}" for i, case in enumerate(_CASES)]
)
def test_formula_matches_the_shared_table(case):
    result = svc.evaluate(case["formula"], case["context"], default=None)
    expected = case["expected"]
    assert result == expected
    # `True == 1` in Python, but a sheet shows the two differently.
    assert isinstance(result, bool) == isinstance(expected, bool)
    assert isinstance(result, str) == isinstance(expected, str)

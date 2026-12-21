"""A formula's text is parsed once and its AST reused across passes and renders."""
from unittest import mock

import pytest

from backend.services import characters as svc
from backend.services.characters.expressions import parser


@pytest.fixture
def fresh_cache(monkeypatch):
    cache = parser._ParseCache(parser.PARSE_CACHE_ENTRIES, parser.PARSE_CACHE_CHARACTERS)
    monkeypatch.setattr(parser, "_parse_cache", cache)
    return cache


@pytest.fixture
def parse_calls(fresh_cache):
    with mock.patch.object(parser, "_parse_text", wraps=parser._parse_text) as spy:
        yield spy


def _parsed_texts(spy):
    return [call.args[0] for call in spy.call_args_list]


class TestParseCache:
    def test_computed_values_parse_each_formula_once_across_passes(self, parse_calls):
        # Declared in reverse dependency order, so it takes several passes.
        document = {
            "fields": {"strength": {"type": "number"}},
            "computed": {
                "c": "b + 1",
                "b": "a + 1",
                "a": "floor((strength - 10) / 2)",
            },
        }
        first = svc.compute_values(document, {"strength": 16})
        assert first == {"a": 3, "b": 4, "c": 5}
        assert sorted(_parsed_texts(parse_calls)) == sorted(document["computed"].values())

        # A second render of the same sheet parses nothing.
        assert svc.compute_values(document, {"strength": 8}) == {"a": -1, "b": 0, "c": 1}
        assert parse_calls.call_count == 3

    def test_evaluate_reuses_the_same_ast(self, parse_calls):
        assert svc.evaluate("x * 2", {"x": 2}) == 4
        assert svc.evaluate("x * 2", {"x": 5}) == 10
        assert parse_calls.call_count == 1
        assert svc.parse("x * 2") is svc.parse("x * 2")

    def test_evaluation_does_not_change_the_cached_ast(self, fresh_cache):
        formula = "sum_each(items, row.weight * row.qty) + max(a, b)"
        before = repr(svc.parse(formula))
        context = {"items": [{"weight": 2, "qty": 3}], "a": 1, "b": 4}
        assert svc.evaluate(formula, context) == 10
        assert repr(svc.parse(formula)) == before

    def test_a_formula_that_does_not_parse_raises_every_time(self, parse_calls):
        for _ in range(3):
            with pytest.raises(svc.ExpressionError, match=r"Expected '\)'"):
                svc.parse("floor(1")
        assert parse_calls.call_count == 1
        assert svc.evaluate("floor(1", {}, default="d") == "d"
        assert parse_calls.call_count == 1

    def test_the_error_is_a_fresh_one_with_the_same_message(self, fresh_cache):
        with pytest.raises(svc.ExpressionError) as first:
            svc.parse("1 +")
        with pytest.raises(svc.ExpressionError) as second:
            svc.parse("1 +")
        assert first.value is not second.value
        assert str(first.value) == str(second.value)

    def test_empty_and_overlong_text_is_refused_before_the_cache(self, fresh_cache):
        with pytest.raises(svc.ExpressionError, match="empty"):
            svc.parse("   ")
        with pytest.raises(svc.ExpressionError, match="empty"):
            svc.parse(None)  # type: ignore[arg-type]
        with pytest.raises(svc.ExpressionError, match="longer than"):
            svc.parse("1" * (parser.MAX_EXPRESSION_LENGTH + 1))
        assert len(fresh_cache) == 0

    def test_errors_other_than_expression_errors_are_not_kept(self, fresh_cache):
        with mock.patch.object(parser, "_parse_text", side_effect=RecursionError):
            with pytest.raises(RecursionError):
                svc.parse("1 + 1")
        assert len(fresh_cache) == 0
        assert svc.parse("1 + 1") == ("binary", "+", ("const", 1), ("const", 1))


class TestCacheBounds:
    def test_entry_count_is_bounded(self, monkeypatch, parse_calls):
        monkeypatch.setattr(parser, "_parse_cache", parser._ParseCache(3, 10_000))
        for n in range(10):
            svc.parse(f"{n} + 1")
        assert len(parser._parse_cache) == 3
        # The oldest were dropped and parse again; the newest are still kept.
        svc.parse("9 + 1")
        assert parse_calls.call_count == 10
        svc.parse("0 + 1")
        assert parse_calls.call_count == 11

    def test_recently_used_entries_are_kept(self, monkeypatch, parse_calls):
        monkeypatch.setattr(parser, "_parse_cache", parser._ParseCache(2, 10_000))
        svc.parse("a")
        svc.parse("b")
        svc.parse("a")  # now the most recent
        svc.parse("c")  # drops b
        assert parse_calls.call_count == 3
        svc.parse("a")
        assert parse_calls.call_count == 3
        svc.parse("b")
        assert parse_calls.call_count == 4

    def test_character_budget_is_bounded(self, monkeypatch):
        cache = parser._ParseCache(100, 20)
        monkeypatch.setattr(parser, "_parse_cache", cache)
        for name in ("alpha", "bravo", "charlie", "delta", "echo"):
            svc.parse(name)
        assert cache.characters <= 20
        assert len(cache) == 3  # charlie, delta, echo

    def test_one_formula_over_the_budget_is_still_kept(self):
        cache = parser._ParseCache(10, 5)
        cache.put("long_name", ("name", ["long_name"]))
        assert len(cache) == 1
        cache.put("long_name", ("name", ["long_name"]))
        assert cache.characters == len("long_name")

    def test_clear(self):
        cache = parser._ParseCache(10, 100)
        cache.put("a", ("name", ["a"]))
        cache.clear()
        assert len(cache) == 0
        assert cache.characters == 0
        assert cache.get("a") is None

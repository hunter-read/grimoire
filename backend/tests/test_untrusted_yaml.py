"""The bounded YAML loader used for pasted, uploaded and downloaded YAML."""
import io
import json
import time

import pytest
import yaml

from backend.services import untrusted_yaml
from backend.services.characters import documents
from backend.services.characters.documents import DocumentError, parse_document


class TestSafeLoad:
    def test_reads_ordinary_yaml(self):
        text = "name: Sheet\nfields:\n  hp: {type: number, default: 3}\nlist: [1, two]\n"
        assert untrusted_yaml.safe_load(text) == {
            "name": "Sheet",
            "fields": {"hp": {"type": "number", "default": 3}},
            "list": [1, "two"],
        }

    def test_reads_a_stream(self):
        assert untrusted_yaml.safe_load(io.StringIO("a: 1\n")) == {"a": 1}

    def test_an_anchor_without_an_alias_is_fine(self):
        assert untrusted_yaml.safe_load("a: &x 1\nb: 2\n") == {"a": 1, "b": 2}

    def test_refuses_an_alias(self):
        with pytest.raises(untrusted_yaml.UntrustedYAMLError, match="aliases"):
            untrusted_yaml.safe_load("a: &x [1, 2]\nb: *x\n")

    def test_refuses_a_merge_key_alias(self):
        with pytest.raises(yaml.YAMLError):
            untrusted_yaml.safe_load("base: &b {x: 1}\nchild:\n  <<: *b\n")

    def test_refuses_runaway_nesting_without_exhausting_the_stack(self):
        with pytest.raises(untrusted_yaml.UntrustedYAMLError, match="nested"):
            untrusted_yaml.safe_load("[" * 30000 + "]" * 30000)

    def test_nesting_up_to_the_limit_is_fine(self):
        depth = untrusted_yaml.MAX_DEPTH - 1
        parsed = untrusted_yaml.safe_load("[" * depth + "]" * depth)
        assert untrusted_yaml.too_deep(parsed) is False

    def test_errors_are_yaml_errors(self):
        assert issubclass(untrusted_yaml.UntrustedYAMLError, yaml.YAMLError)

    def test_dates_and_times_stay_the_text_they_were_written_as(self):
        text = (
            "version: 2026-01-01\n"
            "at: 2026-01-01T10:00:00Z\n"
            "spaced: 2026-01-01 10:00:00\n"
            "tagged: !!timestamp 2026-02-03\n"
            "2026-04-05: a date key\n"
            "list: [2026-06-07]\n"
        )
        assert untrusted_yaml.safe_load(text) == {
            "version": "2026-01-01",
            "at": "2026-01-01T10:00:00Z",
            "spaced": "2026-01-01 10:00:00",
            "tagged": "2026-02-03",
            "2026-04-05": "a date key",
            "list": ["2026-06-07"],
        }

    def test_keys_stay_the_text_they_were_written_as(self):
        text = (
            "on: a\nyes: b\n1: c\n1.5: d\n~: e\nnull: f\n2026-13-45: g\n"
            "nested: {2: h, true: i}\n"
            "merged:\n  <<: {3: j}\n  k: 4\n"
        )
        assert untrusted_yaml.safe_load(text) == {
            "on": "a", "yes": "b", "1": "c", "1.5": "d", "~": "e", "null": "f",
            "2026-13-45": "g", "nested": {"2": "h", "true": "i"}, "merged": {"3": "j", "k": 4},
        }

    def test_a_key_written_twice_keeps_its_last_value(self):
        assert untrusted_yaml.safe_load("1: a\n'1': b\nx: c\nx: d\n") == {"1": "b", "x": "d"}

    @pytest.mark.parametrize(
        "text,message",
        [
            ("x: !!binary aGVsbG8=\n", "binary"),
            ("x: !!set {a, b}\n", "set"),
            ("x: !!timestamp hello\n", "not a date"),
            ("x: !!timestamp [1]\n", "scalar"),
            ("[1]: x\n", "plain text"),
            ("{a: 1}: x\n", "plain text"),
        ],
        ids=["binary", "set", "timestamp-not-a-date", "timestamp-on-a-list", "list-key", "map-key"],
    )
    def test_values_json_cannot_hold_are_refused(self, text, message):
        with pytest.raises(yaml.YAMLError, match=message):
            untrusted_yaml.safe_load(text)

    @pytest.mark.parametrize(
        "text",
        ["n: 0x" + "f" * 4000, "n: 0b" + "1" * 20000, "n: 0" + "7" * 5000],
        ids=["hex", "binary", "octal"],
    )
    def test_a_number_too_long_to_write_out_is_refused(self, text):
        with pytest.raises(yaml.YAMLError, match="too long"):
            untrusted_yaml.safe_load(text)

    @pytest.mark.parametrize(
        "text", ["n: .inf", "n: -.Inf", "n: .NaN", "n: 1.0e+999", "n: !!float .inf", "[1.5, .nan]"],
        ids=["inf", "minus-inf", "nan", "overflow", "tagged", "in-a-list"],
    )
    def test_a_number_that_is_not_finite_is_refused(self, text):
        with pytest.raises(yaml.YAMLError, match="finite"):
            untrusted_yaml.safe_load(text)

    def test_finite_floats_are_read(self):
        assert untrusted_yaml.safe_load("a: 1.5\nb: -2.0e+3\nc: 1.0e+308\n") == {
            "a": 1.5, "b": -2000.0, "c": 1e308,
        }

    def test_long_numbers_under_the_cap_are_read(self):
        assert untrusted_yaml.safe_load("n: 0x" + "f" * 1000) == {"n": 16 ** 1000 - 1}
        assert untrusted_yaml.safe_load("n: " + "9" * 300) == {"n": int("9" * 300)}

    def test_a_long_base_60_number_is_refused_quickly(self):
        start = time.monotonic()
        with pytest.raises(yaml.YAMLError):
            untrusted_yaml.safe_load("a: 1" + ":1" * 5000)
        assert time.monotonic() - start < 0.5


class TestTooDeep:
    def test_scalars_and_shallow_values(self):
        assert untrusted_yaml.too_deep(5) is False
        assert untrusted_yaml.too_deep({"a": [{"b": 1}]}, limit=3) is False

    def test_deep_values(self):
        assert untrusted_yaml.too_deep({"a": [{"b": []}]}, limit=3) is True
        assert untrusted_yaml.too_deep(json.loads("[" * 500 + "]" * 500)) is True


class TestParseDocument:
    def test_deep_json_within_the_recursion_limit_is_refused(self):
        with pytest.raises(DocumentError, match="nested"):
            parse_document('{"a": ' + "[" * 500 + "]" * 500 + "}")

    def test_json_too_deep_to_parse_is_refused(self):
        with pytest.raises(DocumentError, match="nested"):
            parse_document("[" * 30000)

    def test_a_yaml_parser_recursion_error_is_refused(self, monkeypatch):
        def boom(_text):
            raise RecursionError

        monkeypatch.setattr(untrusted_yaml, "safe_load", boom)
        with pytest.raises(DocumentError, match="nested"):
            parse_document("a: [unclosed")

    def test_a_parsed_document_over_the_stored_cap_is_refused(self, monkeypatch):
        assert documents.MAX_PARSED_BYTES == 4 * documents.MAX_DOCUMENT_BYTES
        monkeypatch.setattr(documents, "MAX_PARSED_BYTES", 20)
        with pytest.raises(DocumentError, match="too large"):
            parse_document("name: a fairly long sheet name\n")

    def test_a_number_too_long_to_store_is_refused(self):
        with pytest.raises(DocumentError, match="too long"):
            parse_document("id: x\nname: 0x" + "f" * 4000)

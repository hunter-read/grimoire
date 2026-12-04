"""Text areas written in Markdown: the `format` flag, and searching their words."""
import json
from types import SimpleNamespace

import pytest

from backend.config import SessionLocal
from backend.services.characters import packs
from backend.services.characters.catalog_query import matches_text, search_pack_entry_ids
from backend.services.characters.schema import (
    SchemaError,
    validate_content_types,
    validate_schema,
)

MARKDOWN = {"type": "textarea", "format": "markdown"}


def _content_type(definition, **extra):
    return {"fields": {"name": {"type": "text"}, "body": definition}, **extra}


def _sheet(**extra):
    return {"id": "demo", "name": "Demo", "fields": {"notes": MARKDOWN}, **extra}


class TestFormat:
    def test_markdown_is_accepted_wherever_a_text_area_is(self):
        fields = {
            "notes": MARKDOWN,
            "rows": {"type": "list", "columns": [{"key": "text", **MARKDOWN}]},
            "spells": {
                "type": "content_list",
                "content_type": "spell",
                "per_entry_fields": {"notes": MARKDOWN},
            },
        }
        validate_schema(_sheet(fields=fields, content_types={"spell": _content_type(MARKDOWN)}))

    @pytest.mark.parametrize(
        ("definition", "message"),
        [
            ({"type": "textarea", "format": "markdwon"}, "must be 'markdown'"),
            ({"type": "textarea", "format": ["markdown"]}, "must be 'markdown'"),
            ({"type": "text", "format": "markdown"}, "only a textarea"),
            ({"format": "markdown"}, "only a textarea"),
        ],
    )
    def test_anything_else_is_refused_at_install(self, definition, message):
        with pytest.raises(SchemaError, match=message):
            validate_schema(_sheet(fields={"notes": definition}))
        with pytest.raises(SchemaError, match=message):
            validate_schema(_sheet(content_types={"spell": _content_type(definition)}))
        with pytest.raises(SchemaError, match=message):
            validate_content_types({"spell": _content_type(definition)})
        column = {"key": "text", **definition}
        with pytest.raises(SchemaError, match=message):
            validate_schema(_sheet(fields={"rows": {"type": "list", "columns": [column]}}))

    def test_an_installed_sheet_still_opens(self):
        document = _sheet(fields={"notes": {"type": "textarea", "format": "html"}})
        assert validate_schema(document, stored=True)["fields"] == document["fields"]

    def test_a_stray_per_entry_key_is_still_ignored(self):
        validate_content_types({"spell": _content_type({**MARKDOWN, "per_entry_fields": ["x"]})})


class TestSearch:
    BODY = (
        "| d6 | **Ghost** Strike |\n|---|---|\n| 1 | _wails_ and (moans) |\n\n"
        '[Rules, p. 87](/library/book/wiki_(x)?page=89 "Manual") ![Map](/img/dungeon.png)'
    )

    def _matches(self, query, definition=MARKDOWN, **extra):
        entry = SimpleNamespace(name="Ghost", data={"name": "Ghost", "body": self.BODY})
        return matches_text(entry, query, _content_type(definition, **extra))

    @pytest.mark.parametrize("extra", [{}, {"search_fields": ["body"]}])
    def test_a_ruleset_entry_is_found_by_its_words(self, extra):
        for word in ("ghost strike", "wails", "moans", "rules 87", "map"):
            assert self._matches(word, **extra), word
        for word in ("library", "manual", "dungeon"):
            assert not self._matches(word, **extra), word

    def test_plain_text_keeps_every_word(self):
        assert self._matches("library", definition={"type": "textarea"})

    def test_a_pack_entry_is_indexed_by_its_words(self):
        data = {"name": "Ghost", "body": self.BODY, "level": 3, "tags": ["undead", 2]}
        text = packs._entry_text(data, _content_type(MARKDOWN))
        assert "Rules, p. 87" in text and "undead" in text
        assert "library" not in text and "dungeon" not in text

    def test_a_pack_is_searched_by_its_words(self, tmp_path):
        meta = {
            "pack_id": "markdown-pack",
            "schema_id": "markdown-sheet",
            "content_types": {"monster": _content_type(MARKDOWN)},
        }
        (tmp_path / "_meta.json").write_text(json.dumps(meta))
        entry = {"_id": "ghost", "name": "Ghost", "body": self.BODY}
        (tmp_path / "monster.json").write_text(json.dumps([entry]))
        db = SessionLocal()
        try:
            pack = packs.load_pack(db, str(tmp_path))
            packs.reindex_entry_search(db, pack, None)
            for word in ("strike", "wails", "moans", "rules 87"):
                assert len(search_pack_entry_ids(db, [pack.id], word)) == 1, word
            for word in ("library", "dungeon"):
                assert search_pack_entry_ids(db, [pack.id], word) == [], word
        finally:
            db.rollback()
            db.close()

    @pytest.mark.parametrize(
        "body",
        [
            "[Rules](<my library> 'Title')",
            "[Rules](/library 'Title words')",
            "[Rules][r]\n\n[r]: /library/book/1",
            '[Rules][r]\n\n  [r]: </library/a b> "Title"\n',
        ],
    )
    def test_every_kind_of_link_loses_its_address(self, body):
        text = packs._entry_text({"body": body}, _content_type(MARKDOWN))
        assert "Rules" in text and "library" not in text and "Title" not in text

    def test_a_note_that_is_not_a_link_definition_is_kept(self):
        text = packs._entry_text({"body": "[Note]: only at night"}, _content_type(MARKDOWN))
        assert "only at night" in text

    def test_brackets_that_are_not_a_link_are_kept(self):
        data = {"body": "[Fire](see the table below)"}
        assert "below" in packs._entry_text(data, _content_type(MARKDOWN))

"""LIKE patterns built from user text match it literally."""
import pytest
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, insert, select

from backend.services.sql_like import (
    LIKE_ESCAPE,
    contains,
    escape_like,
    icontains,
    iequals,
    ilike,
    starts_with,
)

_ROWS = ["100%", "100 points", "a_b", "axb", "back\\slash", "backXslash", "Folder/Sub", "folder/sub"]


_META = MetaData()
_TABLE = Table("rows", _META, Column("id", Integer, primary_key=True), Column("text", String))
COLUMN = _TABLE.c.text


@pytest.fixture
def matching():
    """Run a WHERE clause on COLUMN against the sample rows, sorted."""
    engine = create_engine("sqlite://")
    _META.create_all(engine)
    with engine.begin() as conn:
        conn.execute(insert(_TABLE), [{"text": text} for text in _ROWS])
    with engine.connect() as conn:
        yield lambda clause: sorted(r[0] for r in conn.execute(select(COLUMN).where(clause)))


class TestPatterns:
    def test_escape_like(self):
        assert escape_like("50%_off\\") == "50\\%\\_off\\\\"
        assert escape_like("plain") == "plain"

    def test_contains(self):
        assert contains("a_b") == "%a\\_b%"

    def test_starts_with(self):
        assert starts_with("100%") == "100\\%%"
        assert starts_with("") == "%"

    def test_escape_character(self):
        assert LIKE_ESCAPE == "\\"


class TestAgainstTheDatabase:
    def test_wildcards_match_only_themselves(self, matching):
        assert matching(icontains(COLUMN, "_")) == ["a_b"]
        assert matching(icontains(COLUMN, "%")) == ["100%"]
        assert matching(icontains(COLUMN, "\\")) == ["back\\slash"]

    def test_iequals_has_no_wildcards(self, matching):
        assert matching(iequals(COLUMN, "A_B")) == ["a_b"]

    def test_prefix(self, matching):
        assert matching(COLUMN.like(starts_with("100%"), escape=LIKE_ESCAPE)) == ["100%"]
        assert matching(ilike(COLUMN, starts_with("folder/"))) == ["Folder/Sub", "folder/sub"]
        assert matching(ilike(COLUMN, contains("x"))) == ["axb", "backXslash"]

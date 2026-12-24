"""Migration 0096: the links after a code fence that \\r\\n line endings hid."""
import pytest
from alembic import command

from backend.tests.test_migration_0087 import _db, _link, _page, _run, _sql

pytestmark = pytest.mark.sqlite_only

_SESSIONS = "8a3f6c1e9d57"  # 0095
_LINKS = "4e7b2d9c6a15"  # 0096


def _links(path):
    return {tuple(r) for r in _sql(path, "SELECT source_page_id, target_page_id FROM wiki_page_links")}


def test_a_link_after_a_crlf_fence_is_recorded():
    path = _db("m0096a.db")
    _page(path, "Target")
    _page(path, "Other")
    _page(path, "Fenced", "```\r\n[[Other]]\r\n```\r\nSee [[Target]] and [[Nowhere]].\r\n")
    _page(path, "ById", "~~~\r\nx\r\n~~~\r\n[[Shown|id:Target]] ![[picture.png]] [[ById]]\r\n")
    _page(path, "Plain", "[[Target]]")
    _run(path, command.upgrade, _SESSIONS)
    assert _links(path) == set()
    _run(path, command.upgrade, "head")
    links = _links(path)
    # Not the one inside the fence, nor one naming no page; a page without a fence
    # never lost any.
    assert {link for link in links if link[0] != "ById"} == {("Fenced", "Target")}
    assert ("ById", "ById") not in links


def test_a_link_already_recorded_is_not_added_twice():
    path = _db("m0096b.db", _SESSIONS)
    _page(path, "Target")
    _page(path, "Fenced", "```\nx\n```\n[[Target]]\n")
    _link(path, "Fenced", "Target")
    _run(path, command.upgrade, _LINKS)
    _run(path, command.downgrade, _SESSIONS)
    _run(path, command.upgrade, _LINKS)
    assert len(_sql(path, "SELECT id FROM wiki_page_links")) == 1


def test_a_wiki_with_no_fence_is_left_alone():
    path = _db("m0096c.db", _SESSIONS)
    _page(path, "Target")
    _page(path, "Plain", "[[Target]]")
    _run(path, command.upgrade, _LINKS)
    assert _links(path) == set()

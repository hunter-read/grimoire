"""Migrations 0087 and 0088: wiki bodies get \\n line endings, then the stub pass runs again.

0087 turns each \\r\\n, and each lone \\r, in a stored page, version, trashed
page or template body into \\n, leaving every other row alone. 0088 runs 0084's
GM-only stub pass again, for databases whose 0084 counted a link on a GM-only
page as one in the open.
"""
import os
import tempfile

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from backend.models.db import _alembic_config

pytestmark = pytest.mark.sqlite_only

_BEFORE = "8d4f2a6c1e93"  # 0086
_NEWLINES = "42b966b62e14"  # 0087
_STUBS = "b0ea25d3840d"  # 0088


def _run(path, action, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        action(_alembic_config(conn), revision)
    engine.dispose()


def _sql(path, sql, **params):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.fetchall() if result.returns_rows else None
    finally:
        engine.dispose()


def _db(name, revision=_BEFORE):
    path = os.path.join(tempfile.mkdtemp(), name)
    _run(path, command.upgrade, revision)
    _sql(path, "INSERT INTO users (id, username) VALUES ('gm', 'gm'), ('pl', 'pl')")
    _sql(
        path,
        "INSERT INTO campaigns (id, name, owner_id, is_gm_campaign) VALUES ('c', 'C', 'gm', 1)",
    )
    return path


def _page(path, page_id, body="", *, visibility="group", by="gm"):
    _sql(
        path,
        "INSERT INTO wiki_pages (id, campaign_id, title, slug, body, visibility, page_type, "
        "created_by_id) VALUES (:id, 'c', :id, :slug, :body, :vis, 'note', :by)",
        id=page_id, slug=page_id.lower(), body=body, vis=visibility, by=by,
    )


def _link(path, source, target):
    _sql(
        path,
        "INSERT INTO wiki_page_links (id, campaign_id, source_page_id, target_page_id) "
        "VALUES (:id, 'c', :s, :t)",
        id=f"{source}-{target}", s=source, t=target,
    )


def _bodies(path, table):
    return dict(_sql(path, f"SELECT id, body FROM {table}"))


def test_every_wiki_body_gets_newline_endings():
    path = _db("m0087a.db")
    _page(path, "Crlf", "a\r\nb\r\n")
    _page(path, "Mac", "a\rb")
    _page(path, "Lf", "a\nb")
    _page(path, "Empty", None)
    _sql(
        path,
        "INSERT INTO wiki_page_revisions (id, campaign_id, page_id, title, body) "
        "VALUES ('r', 'c', 'Crlf', 'Crlf', :b)",
        b="x\r\ny",
    )
    _sql(
        path,
        "INSERT INTO wiki_trashed_pages (id, campaign_id, title, body) VALUES ('t', 'c', 'T', :b)",
        b="x\r\ny",
    )
    _sql(
        path,
        "INSERT INTO wiki_templates (id, campaign_id, name, body) VALUES ('w', 'c', 'W', :b)",
        b="---\r\ntitle: W\r\n---\r\nz",
    )
    _run(path, command.upgrade, _NEWLINES)
    assert _bodies(path, "wiki_pages") == {"Crlf": "a\nb\n", "Mac": "a\nb", "Lf": "a\nb", "Empty": None}
    assert _bodies(path, "wiki_page_revisions") == {"r": "x\ny"}
    assert _bodies(path, "wiki_trashed_pages") == {"t": "x\ny"}
    assert _bodies(path, "wiki_templates") == {"w": "---\ntitle: W\n---\nz"}
    # A downgrade leaves the bodies as they are, and a second run finds nothing.
    _run(path, command.downgrade, _BEFORE)
    _run(path, command.upgrade, _NEWLINES)
    assert _bodies(path, "wiki_pages")["Crlf"] == "a\nb\n"


def test_the_stub_pass_runs_again_after_the_newlines():
    # As left by an earlier 0084, which counted the GM-only page's link as open.
    path = _db("m0088a.db", _NEWLINES)
    _page(path, "Lore", "open\r\n||the heir is [[Steward]]||")
    _page(path, "Notes", "plain [[Steward]]", visibility="gm")
    _page(path, "Steward")
    _page(path, "Open", "see [[Seen]]")
    _page(path, "Seen")
    _link(path, "Lore", "Steward")
    _link(path, "Notes", "Steward")
    _link(path, "Open", "Seen")
    _run(path, command.upgrade, _STUBS)
    vis = dict(_sql(path, "SELECT id, visibility FROM wiki_pages"))
    assert vis["Steward"] == "gm"
    assert vis["Seen"] == "group"
    authors = dict(_sql(path, "SELECT id, created_by_id FROM wiki_pages"))
    assert authors["Steward"] == "gm"
    _run(path, command.downgrade, _NEWLINES)
    assert dict(_sql(path, "SELECT id, visibility FROM wiki_pages")) == vis


def test_the_second_pass_takes_only_what_the_first_missed():
    path = _db("m0088b.db", _NEWLINES)
    # 0084 hid it, and the GM made it readable again: no GM-only page links it.
    _page(path, "Lore", "open ||[[Reopened]] and [[Theirs]] and [[Stale]]||")
    _page(path, "Reopened")
    _link(path, "Lore", "Reopened")
    # A player's empty page is left theirs, GM-only page or not.
    _page(path, "Notes", "plain [[Theirs]] [[Stale]]", visibility="gm")
    _page(path, "Theirs", by="pl")
    _link(path, "Lore", "Theirs")
    _link(path, "Notes", "Theirs")
    # Linked in the open on a shared page whose link rows predate 0087.
    _page(path, "Recap", "We met [[Stale]].")
    _page(path, "Stale")
    _link(path, "Lore", "Stale")
    _link(path, "Notes", "Stale")
    # Named only on a GM-only page, with no secret anywhere.
    _page(path, "Loot")
    _link(path, "Notes", "Loot")
    _run(path, command.upgrade, _STUBS)
    vis = dict(_sql(path, "SELECT id, visibility FROM wiki_pages"))
    authors = dict(_sql(path, "SELECT id, created_by_id FROM wiki_pages"))
    assert vis["Reopened"] == "group"
    assert (vis["Theirs"], authors["Theirs"]) == ("group", "pl")
    assert vis["Stale"] == "group"
    assert vis["Loot"] == "group"


def test_many_bodies_are_rewritten_a_batch_at_a_time():
    path = _db("m0087b.db")
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO wiki_pages (id, campaign_id, title, slug, body, visibility, "
                "page_type, created_by_id) VALUES (:id, 'c', :id, :id, :body, 'gm', 'note', 'gm')"
            ),
            [{"id": f"p{i}", "body": f"line {i}\r\nnext"} for i in range(1234)],
        )
    engine.dispose()
    _run(path, command.upgrade, _NEWLINES)
    bodies = _bodies(path, "wiki_pages")
    assert len(bodies) == 1234
    assert all(body == f"line {page_id[1:]}\nnext" for page_id, body in bodies.items())

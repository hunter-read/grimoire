"""Migration 0084: stub pages that only GM secrets and GM pins point at become GM-only."""
import os
import tempfile
import time

import pytest
from alembic import command
from sqlalchemy import create_engine, text

from backend.migrations._frozen import wiki_secret_links as frozen
from backend.models.db import _alembic_config
from backend.routers.campaigns._helpers import strip_gm_secrets
from backend.routers.campaigns._wiki_helpers import links_to
from backend.models import WikiPage

pytestmark = pytest.mark.sqlite_only

_BEFORE = "3c7e9a1d5b62"  # 0083
_REVISION = "3c7a9e1f5b28"  # 0084


def _run(path, revision):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        command.upgrade(_alembic_config(conn), revision)
    engine.dispose()


def _sql(path, sql, **params):
    engine = create_engine(f"sqlite:///{path}")
    try:
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.fetchall() if result.returns_rows else None
    finally:
        engine.dispose()


def _db(name):
    path = os.path.join(tempfile.mkdtemp(), name)
    _run(path, _BEFORE)
    _sql(path, "INSERT INTO users (id, username) VALUES ('gm', 'gm'), ('pl', 'pl')")
    _sql(
        path,
        "INSERT INTO campaigns (id, name, owner_id, is_gm_campaign) "
        "VALUES ('c', 'C', 'gm', 1), ('solo', 'Solo', 'gm', 0)",
    )
    return path


def _page(path, page_id, body="", *, by="gm", visibility="group", campaign="c", **extra):
    cols = {
        "id": page_id, "campaign_id": campaign, "title": page_id, "slug": page_id.lower(),
        "body": body, "visibility": visibility, "page_type": "note", "created_by_id": by,
        **extra,
    }
    names = ", ".join(cols)
    _sql(path, f"INSERT INTO wiki_pages ({names}) VALUES ({', '.join(':' + k for k in cols)})", **cols)


def _link(path, source, target, campaign="c"):
    _sql(
        path,
        "INSERT INTO wiki_page_links (id, campaign_id, source_page_id, target_page_id) "
        "VALUES (:id, :c, :s, :t)",
        id=f"{source}-{target}", c=campaign, s=source, t=target,
    )


def _visibility(path):
    return dict(_sql(path, "SELECT id, visibility FROM wiki_pages"))


def _authors(path):
    return dict(_sql(path, "SELECT id, created_by_id FROM wiki_pages"))


def _pin(path, pin_id, map_page, target, visibility):
    _sql(
        path,
        "INSERT INTO wiki_map_pins (id, page_id, x, y, target_page_id, visibility) "
        "VALUES (:id, :map, 0.5, 0.5, :target, :visibility)",
        id=pin_id, map=map_page, target=target, visibility=visibility,
    )


def test_a_stub_only_a_secret_links_becomes_the_gms():
    path = _db("m0084a.db")
    _page(path, "Lore", "open ||the traitor is [[Vex]] in [[Lair]]||")
    _page(path, "Vex")
    # Re-created by a player's save, in their name.
    _page(path, "Lair", by="pl")
    _link(path, "Lore", "Vex")
    _link(path, "Lore", "Lair")
    _run(path, _REVISION)
    assert _visibility(path)["Vex"] == "gm" and _visibility(path)["Lair"] == "gm"
    assert _authors(path)["Lair"] == "gm"


def test_a_stub_only_a_gm_pin_points_at_becomes_gm_only():
    path = _db("m0084p.db")
    _page(path, "Map", page_type="map")
    _page(path, "Hidden lair")
    _page(path, "Town")
    _pin(path, "p1", "Map", "Hidden lair", "gm")
    _pin(path, "p2", "Map", "Town", "gm")
    _pin(path, "p3", "Map", "Town", "page")
    _link(path, "Map", "Town")
    _run(path, _REVISION)
    assert _visibility(path)["Hidden lair"] == "gm"
    assert _visibility(path)["Town"] == "group"


def test_a_shared_stub_stays_as_it_is():
    path = _db("m0084s.db")
    _page(path, "Lore", "open ||[[Vex]]||")
    _page(path, "Vex", visibility="members")
    _sql(path, "INSERT INTO wiki_page_shares (id, page_id, user_id) VALUES ('s', 'Vex', 'pl')")
    _link(path, "Lore", "Vex")
    _run(path, _REVISION)
    assert _visibility(path)["Vex"] == "members"
    assert _sql(path, "SELECT COUNT(*) FROM wiki_page_shares")[0][0] == 1


def test_pages_linked_in_the_open_or_set_up_stay():
    path = _db("m0084b.db")
    _page(path, "Lore", "see [[Open]] ||and [[Open]] [[Mixed]] [[Written]]||")
    _page(path, "Other", "also [[Mixed]] ||x||")
    _page(path, "Open")
    _page(path, "Mixed")
    _page(path, "Written", "some text")
    _page(path, "Iconed", icon="skull")
    _page(path, "Parent")
    _page(path, "Child", parent_id="Parent")
    _page(path, "Pinned")
    _page(path, "Unlinked")
    _pin(path, "pin", "Lore", "Pinned", "page")
    for target in ("Open", "Mixed", "Written", "Iconed", "Parent", "Pinned"):
        _link(path, "Lore", target)
    _link(path, "Other", "Mixed")
    _run(path, _REVISION)
    vis = _visibility(path)
    for page in ("Open", "Mixed", "Written", "Iconed", "Parent", "Pinned", "Unlinked"):
        assert vis[page] == "group", page


def test_a_pinned_link_counts_by_id_and_a_personal_campaign_is_left():
    path = _db("m0084c.db")
    _page(path, "Lore", "open [[Old name:id-Renamed]] ||[[Hidden]]||")
    _page(path, "Renamed")
    _page(path, "Hidden")
    _link(path, "Lore", "Renamed")
    _link(path, "Lore", "Hidden")
    _page(path, "Mine", "||[[Solo stub]]||", campaign="solo", visibility="group")
    _page(path, "Solo stub", campaign="solo")
    _link(path, "Mine", "Solo stub", campaign="solo")
    _run(path, _REVISION)
    vis = _visibility(path)
    assert vis["Renamed"] == "group"
    assert vis["Hidden"] == "gm"
    assert vis["Solo stub"] == "group"
    # A second run changes nothing.
    _run(path, "head")
    assert _visibility(path) == vis


def test_many_stubs_on_one_page_are_quick():
    path = _db("m0084q.db")
    n = 8000
    _page(path, "Hub", "||" + " ".join(f"[[S{i}]]" for i in range(n)) + "||")
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO wiki_pages (id, campaign_id, title, slug, body, visibility, "
                "page_type, created_by_id) VALUES (:id, 'c', :id, :slug, '', 'group', 'note', 'gm')"
            ),
            [{"id": f"S{i}", "slug": f"s{i}"} for i in range(n)],
        )
        conn.execute(
            text(
                "INSERT INTO wiki_page_links (id, campaign_id, source_page_id, target_page_id) "
                "VALUES (:id, 'c', 'Hub', :t)"
            ),
            [{"id": f"l{i}", "t": f"S{i}"} for i in range(n)],
        )
    engine.dispose()
    start = time.perf_counter()
    _run(path, _REVISION)
    assert time.perf_counter() - start < 15
    assert set(_visibility(path).values()) == {"group", "gm"}
    assert _visibility(path)["S7999"] == "gm"


@pytest.mark.parametrize(
    "body",
    [
        "plain [[Target]] text",
        "||[[Target]]|| only",
        "```\n[[Target]]\n```",
        "a ||s|| [[target]] ||t||",
        "[[Target:#Heading]] ||x||",
        "[[book:1]] ||[[Target]]||",
        "```\n||\n```\n[[Target]]\n||",
        "[[Other:id-tid]]",
        "[[Target|label]] ||y||",
    ],
)
def test_the_frozen_rules_read_links_as_the_app_does(body):
    page = WikiPage(id="tid", slug="target", title="Target")
    assert frozen.strip_gm_secrets(body) == strip_gm_secrets(body)
    assert frozen.links_openly_to(body, "tid", "target") == links_to(strip_gm_secrets(body), page)


def test_a_link_on_a_gm_only_page_is_not_one_in_the_open():
    path = _db("m0084g.db")
    _page(path, "Lore", "open ||the heir is [[Steward]]||")
    _page(path, "Notes", "plain [[Steward]]", visibility="gm")
    _page(path, "Steward")
    _page(path, "Control", "plain [[Seen]]", visibility="members")
    _page(path, "Seen")
    # Made for the players to fill, and named only in the GM's own prep: no
    # secret names it, so it stays theirs.
    _page(path, "Prep", "players stock [[Loot]]", visibility="gm")
    _page(path, "Loot")
    _link(path, "Lore", "Steward")
    _link(path, "Notes", "Steward")
    _link(path, "Lore", "Seen")
    _link(path, "Control", "Seen")
    _link(path, "Prep", "Loot")
    _run(path, _REVISION)
    vis = _visibility(path)
    assert vis["Steward"] == "gm"
    assert vis["Seen"] == "group"
    assert vis["Loot"] == "group"


def test_an_empty_page_a_player_titled_goes_with_the_secret():
    # Nothing tells it from a stub a player's save re-created; its title is
    # all it holds, and the GM's secret names it.
    path = _db("m0084t.db")
    _page(path, "Lore", "open ||[[Their page]]||")
    _page(path, "Their page", by="pl", visibility="group")
    _link(path, "Lore", "Their page")
    _run(path, _REVISION)
    assert _visibility(path)["Their page"] == "gm"
    assert _authors(path)["Their page"] == "gm"

"""A collection's totals take in its nested systems (issue #1079).

A container's own ``book_count`` covers only its own shelf, so sorting the
library by book or page count put every collection below one-book systems.
``collection_book_count`` / ``collection_page_count`` add what is nested in it,
as the caller sees it, and the sort ranks by them.
"""
import uuid

import pytest

from backend.config import SessionLocal
from backend.models import BookSystemLink
from backend.routers.systems._totals import (
    descendants,
    direct_child_counts,
    link_counts,
    subtree_totals,
)
from backend.tests.conftest import make_book, make_game_system


def _row(rows, system_id):
    return next(r for r in rows if r["id"] == system_id)


@pytest.fixture(scope="module")
def tree():
    """Family > (Edition container > two editions, plain member); a hidden branch.

    Outer "Totals Family" (family)
      shelf: 1 book, 10 pages
      Totals Game (parent container, no books)
        Totals Game 1e: 2 books, 100 pages
        Totals Game 2e: 1 book, 50 pages
      Totals Member: 1 book, 5 pages
      Totals Secret (gm only): 4 books, 400 pages
      Totals Vault (gm-only parent container)
        Totals Vault Child: 3 books, 30 pages
    """
    family = make_game_system(name="Totals Family", slug="totals-family", container_kind="family")
    make_book(family.id, page_count=10)
    game = make_game_system(
        name="Totals Game", slug="totals-game", container_kind="parent", parent_id=family.id
    )
    first = make_game_system(name="Totals Game 1e", slug="totals-game-1e", parent_id=game.id)
    make_book(first.id, page_count=60)
    make_book(first.id, page_count=40)
    second = make_game_system(name="Totals Game 2e", slug="totals-game-2e", parent_id=game.id)
    make_book(second.id, page_count=50)
    member = make_game_system(name="Totals Member", slug="totals-member", parent_id=family.id)
    make_book(member.id, page_count=5)
    secret = make_game_system(
        name="Totals Secret", slug="totals-secret", parent_id=family.id, access_level="gm"
    )
    for _ in range(4):
        make_book(secret.id, page_count=100)
    vault = make_game_system(
        name="Totals Vault",
        slug="totals-vault",
        container_kind="parent",
        parent_id=family.id,
        access_level="gm",
    )
    vault_child = make_game_system(
        name="Totals Vault Child", slug="totals-vault-child", parent_id=vault.id
    )
    for _ in range(3):
        make_book(vault_child.id, page_count=10)
    return {
        "family": family,
        "game": game,
        "first": first,
        "member": member,
        "vault_child": vault_child,
    }


class TestListTotals:
    def test_container_totals_take_in_every_nested_system(self, client, admin_headers, tree):
        rows = client.get("/api/systems", headers=admin_headers).json()
        family = _row(rows, tree["family"].id)
        assert (family["book_count"], family["total_page_count"]) == (1, 10)
        # 1 + 3 (Game) + 1 (Member) + 4 (Secret) + 3 (Vault Child)
        assert family["collection_book_count"] == 12
        assert family["collection_page_count"] == 10 + 150 + 5 + 400 + 30

    def test_nested_container_totals(self, client, admin_headers, tree):
        rows = client.get("/api/systems?include_children=true", headers=admin_headers).json()
        game = _row(rows, tree["game"].id)
        assert game["book_count"] == 0
        assert (game["collection_book_count"], game["collection_page_count"]) == (3, 150)

    def test_plain_system_totals_are_its_own(self, client, admin_headers, tree):
        rows = client.get("/api/systems?include_children=true", headers=admin_headers).json()
        first = _row(rows, tree["first"].id)
        assert (first["collection_book_count"], first["collection_page_count"]) == (2, 100)

    def test_hidden_systems_are_not_counted(self, client, player_headers, tree):
        rows = client.get("/api/systems", headers=player_headers).json()
        family = _row(rows, tree["family"].id)
        # Secret is hidden, and so is Vault - which cuts its child off from the
        # family: the player finds that child at the top level instead.
        assert family["collection_book_count"] == 1 + 3 + 1
        assert family["collection_page_count"] == 10 + 150 + 5
        child = _row(rows, tree["vault_child"].id)
        assert child["parent_id"] is None
        assert child["collection_book_count"] == 3

    def test_sort_by_book_count_ranks_a_collection_by_what_it_holds(
        self, client, admin_headers, tree
    ):
        big = make_game_system(name="Totals Big Plain", slug="totals-big-plain")
        for _ in range(5):
            make_book(big.id, page_count=1)
        rows = client.get(
            "/api/systems?sort=book_count&order=desc", headers=admin_headers
        ).json()
        ids = [r["id"] for r in rows]
        # 12 books in the family beat 5 on the plain system.
        assert ids.index(tree["family"].id) < ids.index(big.id)
        counts = [r["collection_book_count"] for r in rows]
        assert counts == sorted(counts, reverse=True)

    def test_sort_by_page_count_uses_collection_pages(self, client, admin_headers, tree):
        rows = client.get(
            "/api/systems?sort=page_count&order=asc", headers=admin_headers
        ).json()
        pages = [r["collection_page_count"] for r in rows]
        assert pages == sorted(pages)


class TestDetailTotals:
    def test_container_summary_takes_in_its_children(self, client, admin_headers, tree):
        body = client.get(f"/api/systems/{tree['family'].id}", headers=admin_headers).json()
        assert body["book_count"] == 1
        assert body["collection_book_count"] == 12
        assert body["collection_page_count"] == 595

    def test_summary_only_detail_matches(self, client, admin_headers, tree):
        body = client.get(
            f"/api/systems/{tree['family'].id}?include_books=false", headers=admin_headers
        ).json()
        assert (body["collection_book_count"], body["collection_page_count"]) == (12, 595)

    def test_nested_container_child_row_counts_its_own_children(
        self, client, admin_headers, tree
    ):
        body = client.get(f"/api/systems/{tree['family'].id}", headers=admin_headers).json()
        game = _row(body["children"], tree["game"].id)
        assert game["book_count"] == 0
        assert (game["collection_book_count"], game["collection_page_count"]) == (3, 150)
        # The card reads "2 systems", not "0 systems".
        assert game["child_count"] == 2
        member = _row(body["children"], tree["member"].id)
        assert (member["collection_book_count"], member["child_count"]) == (1, 0)

    def test_player_detail_leaves_hidden_systems_out(self, client, player_headers, tree):
        body = client.get(f"/api/systems/{tree['family'].id}", headers=player_headers).json()
        assert body["collection_book_count"] == 5
        assert {c["id"] for c in body["children"]} == {tree["game"].id, tree["member"].id}

    def test_ordinary_system_detail_totals_are_its_own(self, client, admin_headers, tree):
        body = client.get(f"/api/systems/{tree['first'].id}", headers=admin_headers).json()
        assert (body["collection_book_count"], body["collection_page_count"]) == (2, 100)


def _link(book_id, system_id):
    db = SessionLocal()
    db.add(BookSystemLink(book_id=book_id, game_system_id=system_id))
    db.commit()
    db.close()


def _explicit_off_player(client, admin_headers):
    username = f"totals-{uuid.uuid4().hex[:8]}"
    password = "collection-totals-passphrase"
    resp = client.post(
        "/api/users",
        json={
            "username": username,
            "password": password,
            "role": "player",
            "allow_explicit": False,
        },
        headers=admin_headers,
    )
    assert resp.status_code in (200, 201), resp.text
    login = client.post("/api/auth/login", json={"username": username, "password": password})
    return {"Authorization": f"Bearer {login.json()['token']}"}


class TestLinkedBooksCountOnce:
    @pytest.fixture(scope="class")
    def linked(self):
        """A shared-shelf book linked onto both editions, and one from outside on both."""
        cont = make_game_system(name="Links Cont", slug="links-cont", container_kind="parent")
        a = make_game_system(name="Links A", slug="links-a", parent_id=cont.id)
        b = make_game_system(name="Links B", slug="links-b", parent_id=cont.id)
        shared = make_book(cont.id, page_count=100)
        make_book(a.id, page_count=10)
        _link(shared.id, a.id)
        _link(shared.id, b.id)
        outside = make_game_system(name="Links Outside", slug="links-outside")
        stranger = make_book(outside.id, page_count=7)
        _link(stranger.id, a.id)
        _link(stranger.id, b.id)
        return {"cont": cont, "a": a, "b": b}

    def test_list_counts_each_book_once(self, client, admin_headers, linked):
        rows = client.get("/api/systems?include_children=true", headers=admin_headers).json()
        cont = _row(rows, linked["cont"].id)
        # shared + A's own + stranger, each once.
        assert (cont["collection_book_count"], cont["collection_page_count"]) == (3, 117)
        a = _row(rows, linked["a"].id)
        # Its shelf: its own book and both linked ones, as before.
        assert a["book_count"] == 3
        assert (a["collection_book_count"], a["collection_page_count"]) == (3, 117)

    def test_detail_counts_each_book_once(self, client, admin_headers, linked):
        for query in ("", "?include_books=false"):
            body = client.get(
                f"/api/systems/{linked['cont'].id}{query}", headers=admin_headers
            ).json()
            assert (body["collection_book_count"], body["collection_page_count"]) == (3, 117)
            assert _row(body["children"], linked["b"].id)["collection_book_count"] == 2


class TestNarrowedTotals:
    def test_explicit_systems_are_left_out(self, client, admin_headers):
        cont = make_game_system(name="Lewd Cont", slug="lewd-cont", container_kind="family")
        tame = make_game_system(name="Lewd Tame", slug="lewd-tame", parent_id=cont.id)
        make_book(tame.id, page_count=10)
        lewd = make_game_system(
            name="Lewd Lewd", slug="lewd-lewd", parent_id=cont.id, is_explicit=True
        )
        make_book(lewd.id, page_count=20)
        inner = make_game_system(
            name="Lewd Inner",
            slug="lewd-inner",
            parent_id=cont.id,
            container_kind="parent",
            is_explicit=True,
        )
        inner_child = make_game_system(name="Lewd Inner 1e", slug="lewd-inner-1e", parent_id=inner.id)
        make_book(inner_child.id, page_count=40)
        headers = _explicit_off_player(client, admin_headers)

        row = _row(client.get("/api/systems", headers=headers).json(), cont.id)
        assert (row["collection_book_count"], row["collection_page_count"]) == (1, 10)
        assert row["child_count"] == 1
        body = client.get(f"/api/systems/{cont.id}", headers=headers).json()
        assert (body["collection_book_count"], body["collection_page_count"]) == (1, 10)
        assert [c["id"] for c in body["children"]] == [tame.id]
        # Everything, for a reader who sees it all.
        row = _row(client.get("/api/systems", headers=admin_headers).json(), cont.id)
        assert row["collection_book_count"] == 3
        assert row["child_count"] == 3

    def test_restricted_books_in_a_visible_edition_are_left_out(
        self, client, admin_headers, player_headers
    ):
        cont = make_game_system(name="Gated Cont", slug="gated-cont", container_kind="parent")
        ed = make_game_system(name="Gated 1e", slug="gated-1e", parent_id=cont.id)
        make_book(ed.id, page_count=10)
        make_book(ed.id, page_count=90, access_level="gm")
        row = _row(client.get("/api/systems", headers=player_headers).json(), cont.id)
        assert (row["collection_book_count"], row["collection_page_count"]) == (1, 10)
        row = _row(client.get("/api/systems", headers=admin_headers).json(), cont.id)
        assert (row["collection_book_count"], row["collection_page_count"]) == (2, 100)

    def test_parent_id_rows_carry_their_totals(self, client, admin_headers, tree):
        rows = client.get(
            f"/api/systems?parent_id={tree['family'].id}&sort=book_count&order=desc",
            headers=admin_headers,
        ).json()
        # Secret (4) leads, then Game and Vault (3 each), then Member (1).
        assert rows[0]["name"] == "Totals Secret"
        assert rows[-1]["id"] == tree["member"].id
        assert _row(rows, tree["game"].id)["collection_book_count"] == 3

    def test_book_filters_do_not_narrow_a_container_total(self, client, admin_headers, tree):
        body = client.get(
            f"/api/systems/{tree['family'].id}?category=nothing-here", headers=admin_headers
        ).json()
        assert body["book_count"] == 0
        assert body["collection_book_count"] == 12


class TestTotalsHelpers:
    def test_subtree_totals_sum_up_the_chain(self):
        parents = {"a": None, "b": "a", "c": "b"}
        own = {"a": (1, 10), "c": (2, 20)}
        assert subtree_totals(own, parents) == {"a": (3, 30), "b": (2, 20), "c": (2, 20)}

    def test_subtree_totals_stop_at_a_parent_left_out(self):
        parents = {"a": None, "c": "b"}
        assert subtree_totals({"c": (2, 20)}, parents) == {"a": (0, 0), "c": (2, 20)}

    def test_subtree_totals_survive_a_cycle(self):
        parents = {"a": "b", "b": "a"}
        assert subtree_totals({"a": (1, 1)}, parents) == {"a": (1, 1), "b": (1, 1)}

    def test_direct_child_counts(self):
        parents = {"a": None, "b": "a", "c": "a", "d": "b", "e": "gone"}
        assert direct_child_counts(parents) == {"a": 2, "b": 1}

    def test_descendants_at_any_depth(self):
        parents = {"a": None, "b": "a", "c": "b", "d": None}
        assert descendants(["a"], parents) == {"b", "c"}
        assert descendants(["d"], parents) == set()

    def test_links_count_once_and_not_beside_their_home(self):
        parents = {"c": None, "a": "c", "b": "c"}
        own = {"c": (1, 100), "a": (1, 10)}
        links = [("shared", "a", "c", 100), ("shared", "b", "c", 100), ("x", "a", None, 7)]
        totals = subtree_totals(own, parents, links)
        assert totals["c"] == (3, 117)
        assert totals["a"] == (3, 117)
        assert totals["b"] == (1, 100)

    def test_link_counts_per_shelf(self):
        links = [("x", "a", None, 7), ("y", "a", "b", 3), ("x", "b", None, 7)]
        assert link_counts(links) == {"a": (2, 10), "b": (1, 7)}

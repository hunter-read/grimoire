"""``POST /api/systems/bulk/read``: whole system rows for bulk edit.

The Library lists only the start of each description, and bulk edit used to
seed its form from those rows, so saving wrote the cut text over the whole.
The editor now reads the selection whole first; these pin that the read gives
whole descriptions and shows nobody a system the listing would not.
"""
from backend.tests.conftest import make_game_system


def _read(client, headers, ids):
    return client.post("/api/systems/bulk/read", json={"ids": ids}, headers=headers)


class TestBulkReadSystems:
    def test_gives_whole_descriptions_the_listing_cuts(self, client, admin_headers):
        long = "A long description. " * 80
        system = make_game_system(description=long)
        listed = client.get("/api/systems?description_chars=400", headers=admin_headers).json()
        assert next(s for s in listed if s["id"] == system.id)["description"].endswith("…")

        resp = _read(client, admin_headers, [system.id])
        assert resp.status_code == 200, resp.text
        [row] = resp.json()
        assert row["description"] == long
        # The whole row is the listing's own, uncut.
        whole = client.get("/api/systems?include_children=true", headers=admin_headers).json()
        assert row == next(s for s in whole if s["id"] == system.id)

    def test_reads_only_the_asked_for_systems(self, client, admin_headers):
        a, b = make_game_system(), make_game_system()
        make_game_system()
        ids = {row["id"] for row in _read(client, admin_headers, [a.id, b.id]).json()}
        assert ids == {a.id, b.id}

    def test_leaves_out_a_system_hidden_from_the_caller(self, client, gm_headers):
        hidden = make_game_system(access_level="admin")
        seen = make_game_system()
        resp = _read(client, gm_headers, [hidden.id, seen.id])
        assert resp.status_code == 200, resp.text
        assert [row["id"] for row in resp.json()] == [seen.id]

    def test_includes_a_system_nested_in_a_container(self, client, admin_headers):
        container = make_game_system(container_kind="parent")
        child = make_game_system(parent_id=container.id, description="Inside")
        [row] = _read(client, admin_headers, [child.id]).json()
        assert row["description"] == "Inside"

    def test_unknown_ids_and_an_empty_list_read_nothing(self, client, admin_headers):
        assert _read(client, admin_headers, ["no-such-system"]).json() == []
        assert _read(client, admin_headers, []).json() == []

    def test_players_cannot_use_it(self, client, player_headers):
        system = make_game_system()
        assert _read(client, player_headers, [system.id]).status_code == 403

    def test_leaves_out_an_explicit_system_for_a_user_who_hides_them(
        self, client, admin_headers, gm_headers
    ):
        explicit = make_game_system(is_explicit=True)
        me = client.get("/api/auth/me", headers=gm_headers).json()
        client.patch(f"/api/users/{me['id']}", json={"allow_explicit": False}, headers=admin_headers)
        try:
            assert _read(client, gm_headers, [explicit.id]).json() == []
        finally:
            client.patch(
                f"/api/users/{me['id']}", json={"allow_explicit": True}, headers=admin_headers
            )

    def test_reads_a_child_of_a_container_hidden_from_the_caller_as_the_listing_does(
        self, client, gm_headers
    ):
        # The listing shows such a child at the top level; the read agrees.
        container = make_game_system(container_kind="parent", access_level="admin")
        child = make_game_system(parent_id=container.id)
        listed = {
            s["id"]
            for s in client.get("/api/systems?include_children=true", headers=gm_headers).json()
        }
        read = {row["id"] for row in _read(client, gm_headers, [container.id, child.id]).json()}
        assert read == listed & {container.id, child.id} == {child.id}

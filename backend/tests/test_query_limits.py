"""An over-long query parameter is a 422 on every route, not a database error."""
import pytest

from backend.query_limits import MAX_QUERY_VALUE_LENGTH, too_long

from .conftest import make_game_system

LONG = "A" * (MAX_QUERY_VALUE_LENGTH + 1)


@pytest.mark.parametrize(
    "path",
    [
        "/api/maps",
        "/api/maps/groups",
        "/api/tokens",
        "/api/audio",
        "/api/models",
        "/api/campaigns/resources/search",
    ],
)
def test_an_over_long_search_is_a_422(client, player_headers, path):
    resp = client.get(path, params={"q": LONG}, headers=player_headers)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"][0]["loc"] == ["query", "q"]


def test_an_over_long_product_code_is_a_422(client, player_headers):
    system = make_game_system()
    resp = client.get(
        f"/api/systems/{system.id}/books",
        params={"product_code": LONG},
        headers=player_headers,
    )
    assert resp.status_code == 422


def test_a_value_at_the_limit_reaches_the_route(client, player_headers):
    resp = client.get(
        "/api/maps", params={"q": "A" * MAX_QUERY_VALUE_LENGTH}, headers=player_headers
    )
    assert resp.status_code == 200


def test_many_short_values_are_fine():
    query = "&".join(f"tag={i}" for i in range(5000)).encode()
    assert len(query) > MAX_QUERY_VALUE_LENGTH
    assert too_long(query) is None


def test_percent_encoded_characters_count_once():
    assert too_long(("q=" + "%C3%A9" * MAX_QUERY_VALUE_LENGTH).encode()) is None
    assert too_long(("q=" + "%C3%A9" * (MAX_QUERY_VALUE_LENGTH + 1)).encode()) == "q"

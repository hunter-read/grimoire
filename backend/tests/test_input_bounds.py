"""Requests that used to be stored and then fail every read, or fail with a 500,
get a 4xx instead - and the data they would have broken stays readable."""
import uuid

import pytest
from fastapi import HTTPException

from backend.routers._tag_input import MAX_TAGS_PER_ITEM
from backend.routers.duplicates._schemas import MAX_DISMISS_MEMBERS
from backend.services import characters as svc
from backend.services.campaigns.token_recipes import MAX_RECIPE_LENGTH, parse_recipe

from .conftest import make_book, make_game_system


def _nested(depth):
    value = "x"
    for _ in range(depth):
        value = {"a": value}
    return value


class TestSavedFilters:
    def test_a_deeply_nested_state_is_refused(self, client, player_headers):
        resp = client.post(
            "/api/saved-filters",
            json={"scope": "books", "name": f"deep-{uuid.uuid4().hex[:6]}", "state": _nested(300)},
            headers=player_headers,
        )
        assert resp.status_code == 422
        assert client.get("/api/saved-filters", headers=player_headers).status_code == 200

    def test_an_ordinary_state_is_kept(self, client, player_headers):
        resp = client.post(
            "/api/saved-filters",
            json={
                "scope": "books",
                "name": f"plain-{uuid.uuid4().hex[:6]}",
                "state": {"sort": "year", "filters": {"tags": ["a", "b"]}},
            },
            headers=player_headers,
        )
        assert resp.status_code == 200, resp.text
        client.delete(f"/api/saved-filters/{resp.json()['id']}", headers=player_headers)

    def test_an_update_is_held_to_the_same_bounds(self, client, player_headers):
        made = client.post(
            "/api/saved-filters",
            json={"scope": "books", "name": f"upd-{uuid.uuid4().hex[:6]}", "state": {}},
            headers=player_headers,
        ).json()
        resp = client.patch(
            f"/api/saved-filters/{made['id']}", json={"state": _nested(300)}, headers=player_headers
        )
        assert resp.status_code == 422
        resp = client.patch(
            f"/api/saved-filters/{made['id']}",
            json={"state": {"blob": "x" * 70_000}},
            headers=player_headers,
        )
        assert resp.status_code == 422
        client.delete(f"/api/saved-filters/{made['id']}", headers=player_headers)


class TestDocuments:
    def test_a_sheet_sent_parsed_is_held_to_the_paste_limits(self, client, player_headers):
        document = {"id": "deep-sheet", "name": "Deep", "fields": {}, "extra": _nested(300)}
        resp = client.post(
            "/api/characters/schemas", json={"document": document}, headers=player_headers
        )
        assert resp.status_code == 400
        assert "nested" in resp.json()["detail"]
        listed = client.get("/api/characters/schemas", headers=player_headers)
        assert listed.status_code == 200

    def test_check_document(self):
        with pytest.raises(svc.DocumentError):
            svc.check_document({"a": _nested(300)}, what="ruleset")
        with pytest.raises(svc.DocumentError):
            svc.check_document({"a": "x" * (svc.documents.MAX_PARSED_BYTES + 1)})
        assert svc.check_document({"entries": {}}) == {"entries": {}}

    @pytest.mark.parametrize("text", ["id: s\nname: S\nfields:\n  1: {type: text}\n"])
    def test_a_field_named_by_a_number_is_refused(self, client, player_headers, text):
        resp = client.post("/api/characters/schemas", json={"text": text}, headers=player_headers)
        assert resp.status_code == 400, resp.text

    def test_a_content_type_named_by_a_number_is_refused(self, client, player_headers):
        text = "id: s2\nname: S2\nfields: {}\ncontent_types:\n  7: {fields: {}}\n"
        resp = client.post("/api/characters/schemas", json={"text": text}, headers=player_headers)
        assert resp.status_code == 400, resp.text

    @pytest.mark.parametrize(
        "text",
        ["id: x\nname: 0x" + "f" * 4000, "id: x\nname: S\nweight: .inf\n"],
        ids=["long-hex-number", "infinite-number"],
    )
    def test_a_number_that_cannot_be_stored_is_refused(self, client, player_headers, text):
        resp = client.post("/api/characters/schemas", json={"text": text}, headers=player_headers)
        assert resp.status_code == 400, resp.text

    @pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
    def test_a_pasted_json_number_that_is_not_finite_is_refused(
        self, client, player_headers, number
    ):
        text = '{"id": "x", "name": "S", "fields": {}, "weight": ' + number + "}"
        resp = client.post("/api/characters/schemas", json={"text": text}, headers=player_headers)
        assert resp.status_code == 400, resp.text
        assert "can't be stored" in resp.json()["detail"]

    def test_a_document_body_with_a_number_that_is_not_finite_is_refused(
        self, client, admin_headers
    ):
        body = '{"document": {"id": "nf", "name": "S", "fields": {}, "weight": Infinity}}'
        resp = client.post(
            "/api/characters/schemas",
            content=body,
            headers={**admin_headers, "Content-Type": "application/json"},
        )
        assert resp.status_code == 400, resp.text

    def test_check_document_refuses_a_number_that_is_not_finite(self):
        for value in (float("inf"), float("-inf"), float("nan")):
            with pytest.raises(svc.DocumentError, match="can't be stored"):
                svc.check_document({"a": [value]})


    def test_a_sheet_carried_by_an_imported_character_is_held_to_them(
        self, client, player_headers
    ):
        sheet_id = f"deep-import-{uuid.uuid4().hex[:6]}"
        payload = {
            "schema_id": sheet_id,
            "schema": {"id": sheet_id, "name": "Deep", "fields": {}, "extra": _nested(300)},
            "name": "Deep",
            "data": {},
        }
        resp = client.post(
            "/api/characters/import", json={"payload": payload}, headers=player_headers
        )
        assert resp.status_code == 400
        assert "nested" in resp.json()["detail"]


class TestFilterTerms:
    @pytest.mark.parametrize("term", ["system:a ", "tag:a "])
    def test_many_field_filters_are_not_an_error(self, client, player_headers, term):
        system = make_game_system()
        resp = client.get(
            f"/api/systems/{system.id}/books", params={"q": term * 600}, headers=player_headers
        )
        assert resp.status_code == 200, resp.text

    def test_many_tag_filters_on_a_gallery(self, client, player_headers):
        resp = client.get("/api/maps", params={"q": "tag:a " * 1200}, headers=player_headers)
        assert resp.status_code == 200, resp.text

    def test_parse_query_keeps_the_first_filters(self):
        from backend.services.search_query import MAX_FILTER_TERMS, parse_query

        parsed = parse_query("tag:a " * (MAX_FILTER_TERMS + 10) + "system:b")
        assert sum(len(v) for v in parsed.filters.values()) == MAX_FILTER_TERMS
        assert parsed.free_terms == []


class TestEmptyIds:
    def test_a_character_with_an_empty_campaign_is_in_none(self, client, player_headers):
        sheet = {"id": f"empty-camp-{uuid.uuid4().hex[:6]}", "name": "E", "fields": {}}
        assert client.post(
            "/api/characters/schemas", json={"document": sheet}, headers=player_headers
        ).status_code in (200, 201)
        resp = client.post(
            "/api/characters",
            json={"schema_ref": sheet["id"], "name": "Nobody", "campaign_id": ""},
            headers=player_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        assert resp.json()["campaign_id"] is None
        client.delete(f"/api/characters/{resp.json()['id']}", headers=player_headers)
        client.delete(f"/api/characters/schemas/{sheet['id']}", headers=player_headers)

    def test_a_genre_with_an_empty_parent_is_top_level(self, client, admin_headers):
        resp = client.post(
            "/api/genres",
            json={"name": f"Genre {uuid.uuid4().hex[:6]}", "parent_id": ""},
            headers=admin_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        assert resp.json()["parent_id"] is None
        client.delete(f"/api/genres/{resp.json()['id']}", headers=admin_headers)


class TestTokenRecipe:
    def test_a_deeply_nested_recipe_is_a_400(self):
        with pytest.raises(HTTPException) as caught:
            parse_recipe("[" * 100_000 + "]" * 100_000)
        assert caught.value.status_code == 400

    def test_an_over_long_recipe_is_a_400(self):
        recipe = '{"source": {"type": "upload"}}'
        assert parse_recipe(recipe).source.type == "upload"
        # Valid JSON, padded past the cap: refused for its length alone.
        with pytest.raises(HTTPException) as caught:
            parse_recipe(recipe + " " * MAX_RECIPE_LENGTH)
        assert caught.value.status_code == 400
        assert "too large" in caught.value.detail


class TestLists:
    def test_too_many_tags_on_one_item(self, client, gm_headers):
        system = make_game_system()
        book = make_book(system.id)
        tags = [f"t{i}" for i in range(MAX_TAGS_PER_ITEM + 1)]
        resp = client.patch(f"/api/books/{book.id}", json={"tags": tags}, headers=gm_headers)
        assert resp.status_code == 422
        resp = client.patch(f"/api/systems/{system.id}", json={"tags": tags}, headers=gm_headers)
        assert resp.status_code == 422
        resp = client.patch(
            f"/api/books/{book.id}", json={"tags": tags[:MAX_TAGS_PER_ITEM]}, headers=gm_headers
        )
        assert resp.status_code == 200, resp.text

    def test_too_many_tags_on_a_map_or_a_folder(self, client, gm_headers):
        tags = [f"t{i}" for i in range(MAX_TAGS_PER_ITEM + 1)]
        resp = client.post(
            "/api/maps/bulk/tags", json={"ids": ["x"], "tags": tags}, headers=gm_headers
        )
        assert resp.status_code == 422
        resp = client.patch(
            "/api/map-folders", json={"path": "x", "tags": tags}, headers=gm_headers
        )
        assert resp.status_code == 422

    def test_too_many_resources_in_one_bulk_add(self, client, gm_headers):
        from backend.services.bulk_service import MAX_BULK_ITEMS

        items = [{"resource_type": "map", "resource_id": str(i)} for i in range(MAX_BULK_ITEMS + 1)]
        resp = client.post(
            "/api/campaigns/any-campaign/resources/bulk",
            json={"resources": items},
            headers=gm_headers,
        )
        assert resp.status_code == 422

    def test_too_many_items_in_one_dismissal(self, client, admin_headers):
        ids = [str(uuid.uuid4()) for _ in range(MAX_DISMISS_MEMBERS + 1)]
        resp = client.post(
            "/api/duplicates/dismiss",
            json={"resource_type": "book", "member_ids": ids},
            headers=admin_headers,
        )
        assert resp.status_code == 422

"""Gallery items read from book folders answer to their shelf (issue #1008).

A map read from ``books/<System>/Maps/`` is a book on the shelf and a map in the
gallery; the shelf's restrictions must hold in the gallery too, every surface
that lists or serves it must ask, and the gallery files it under its whole
book-folder path rather than merging it with ``maps/``.
"""
import json
import uuid
from unittest.mock import patch

import pytest

from backend.config import SessionLocal
from backend.models import AppSetting, Favorite, FolderAccessRule
from backend.models.access import CATEGORY_DEFAULTS_KEY
from backend.services.browse.paths import gallery_folder, media_relative_folder
from .conftest import make_audio, make_book, make_game_system, make_map, make_token


def uid() -> str:
    return uuid.uuid4().hex[:8]


def _shelf_map(system, *, category="map", with_book=True, book_level=None, folder="Maps"):
    """A map read from ``books/<system>/<folder>/``, optionally beside its book row."""
    name = f"shelf-{uid()}.png"
    rel = f"books/{system.name}/{folder}/{name}"
    path = f"/tmp/lib-{uid()}/{rel}"
    if with_book:
        make_book(
            system_id=system.id,
            filename=name,
            filepath=path,
            relative_path=rel,
            category=category,
            access_level=book_level,
        )
    return make_map(
        filename=name,
        filepath=path,
        relative_path=rel,
        source_system_id=system.id,
        source_category=category,
    )


def _listed(client, headers, name, kind="maps"):
    resp = client.get(f"/api/{kind}", params={"q": name}, headers=headers)
    assert resp.status_code == 200, resp.text
    return [m["id"] for m in resp.json()[kind]]


@pytest.fixture
def restricted_category():
    """A category only admins may see, set for the length of one test."""
    slug = f"secret-{uid()}"
    db = SessionLocal()
    row = db.query(AppSetting).filter_by(key=CATEGORY_DEFAULTS_KEY).first()
    before = row.value if row else None
    current = json.loads(before) if before else {}
    current[slug] = "admin"
    if row:
        row.value = json.dumps(current)
    else:
        db.add(AppSetting(key=CATEGORY_DEFAULTS_KEY, value=json.dumps(current)))
    db.commit()
    db.close()
    yield slug
    db = SessionLocal()
    row = db.query(AppSetting).filter_by(key=CATEGORY_DEFAULTS_KEY).first()
    if before is None:
        db.delete(row)
    else:
        row.value = before
    db.commit()
    db.close()


class TestGalleryFolder:
    def test_own_folder_drops_the_collection(self):
        assert gallery_folder("maps/Swamps/Bog/fen.jpg") == "Swamps/Bog"
        assert gallery_folder("Maps/fen.jpg") == ""

    def test_book_folder_keeps_its_whole_path(self):
        assert gallery_folder("books/D&D 5e/Maps/cave.png") == "books/D&D 5e/Maps"
        assert gallery_folder("Armoury\\40k\\Maps\\a.png") == "Armoury/40k/Maps"
        assert media_relative_folder("books/X/Maps/") == "books/X/Maps"


class TestRestrictedShelf:
    def test_a_gm_only_system_hides_its_maps_from_players(
        self, client, admin_headers, gm_headers, player_headers
    ):
        system = make_game_system(name=f"Strahd {uid()}", access_level="gm")
        m = _shelf_map(system)
        assert _listed(client, player_headers, m.filename) == []
        assert client.get(f"/api/maps/{m.id}", headers=player_headers).status_code == 404
        assert client.get(f"/api/maps/{m.id}/file", headers=player_headers).status_code == 404
        assert _listed(client, gm_headers, m.filename) == [m.id]
        assert client.get(f"/api/maps/{m.id}", headers=gm_headers).status_code == 200
        assert _listed(client, admin_headers, m.filename) == [m.id]

    def test_a_book_opened_to_everyone_opens_its_map_too(self, client, player_headers):
        system = make_game_system(name=f"Strahd {uid()}", access_level="gm")
        m = _shelf_map(system, book_level="")
        assert _listed(client, player_headers, m.filename) == [m.id]
        assert client.get(f"/api/maps/{m.id}", headers=player_headers).status_code == 200

    def test_a_book_restricted_alone_hides_its_map(self, client, player_headers):
        system = make_game_system(name=f"Open {uid()}")
        m = _shelf_map(system, book_level="gm")
        assert _listed(client, player_headers, m.filename) == []

    def test_a_track_with_no_book_answers_to_the_category(
        self, client, admin_headers, player_headers, restricted_category
    ):
        system = make_game_system(name=f"Open {uid()}")
        name = f"theme-{uid()}.mp3"
        track = make_audio(
            filename=name,
            relative_path=f"books/{system.name}/Soundtrack/{name}",
            source_system_id=system.id,
            source_category=restricted_category,
        )
        assert _listed(client, player_headers, name, "audio") == []
        assert client.get(f"/api/audio/{track.id}", headers=player_headers).status_code == 404
        assert _listed(client, admin_headers, name, "audio") == [track.id]

    def test_a_folder_rule_covers_the_gallery_rows_beneath_it(
        self, client, admin_headers, player_headers
    ):
        system = make_game_system(name=f"Open {uid()}")
        name = f"orc-{uid()}.png"
        rel = f"books/{system.name}/Tokens/{name}"
        token = make_token(
            filename=name,
            relative_path=rel,
            source_system_id=system.id,
            source_category="tokens",
        )
        db = SessionLocal()
        db.add(FolderAccessRule(path=f"books/{system.name}/Tokens", level="gm"))
        db.commit()
        db.close()
        try:
            assert _listed(client, player_headers, name, "tokens") == []
            assert _listed(client, admin_headers, name, "tokens") == [token.id]
        finally:
            db = SessionLocal()
            db.query(FolderAccessRule).filter_by(path=f"books/{system.name}/Tokens").delete()
            db.commit()
            db.close()

    def test_the_collections_own_files_are_unaffected(self, client, player_headers):
        name = f"own-{uid()}.png"
        m = make_map(filename=name, relative_path=f"maps/Own/{name}")
        assert _listed(client, player_headers, name) == [m.id]


class TestBookMovedAway:
    """A shelf map whose book has moved to another path keeps the book's restriction."""

    def _move_book(self, m):
        """Repoint the book, and flag the map's file gone, as a rescan leaves them."""
        from backend.models import Book, GenericMap

        db = SessionLocal()
        book = db.query(Book).filter_by(filepath=m.filepath).one()
        book.filepath = m.filepath.replace("/Maps/", "/Adventures/")
        book.relative_path = m.relative_path.replace("/Maps/", "/Adventures/")
        book.category = "adventure"
        db.get(GenericMap, m.id).is_missing = True
        db.commit()
        db.close()

    def test_a_player_still_cannot_see_it(self, client, admin_headers, player_headers):
        system = make_game_system(name=f"Open {uid()}")
        m = _shelf_map(system, book_level="gm")
        self._move_book(m)
        assert _listed(client, player_headers, m.filename) == []
        for suffix in ("", "/file", "/thumbnail"):
            resp = client.get(f"/api/maps/{m.id}{suffix}", headers=player_headers)
            assert resp.status_code == 404, (suffix, resp.status_code)
        stem = m.filename.rsplit(".", 1)[0]
        resp = client.get("/api/search", params={"q": stem}, headers=player_headers)
        assert m.id not in [x["id"] for x in resp.json()["maps"]]
        assert _listed(client, admin_headers, m.filename) == [m.id]

    def test_a_track_never_held_by_a_book_still_shows(self, client, player_headers):
        system = make_game_system(name=f"Open {uid()}")
        name = f"theme-{uid()}.mp3"
        track = make_audio(
            filename=name,
            relative_path=f"books/{system.name}/Soundtrack/{name}",
            source_system_id=system.id,
            source_category="audio",
        )
        assert _listed(client, player_headers, name, "audio") == [track.id]

    def test_a_missing_track_still_answers_to_its_shelf(self, client, gm_headers, player_headers):
        """A track is never a book, so a file that went missing for a moment (an
        unmounted share, a request that found it absent) hides it from no one."""
        system = make_game_system(name=f"Open {uid()}")
        name = f"theme-{uid()}.mp3"
        track = make_audio(
            filename=name,
            relative_path=f"books/{system.name}/Soundtrack/{name}",
            source_system_id=system.id,
            source_category="audio",
            is_missing=True,
        )
        assert _listed(client, player_headers, name, "audio") == [track.id]
        assert client.get(f"/api/audio/{track.id}", headers=gm_headers).status_code == 200

    def test_a_missing_video_map_still_answers_to_its_shelf(self, client, player_headers):
        system = make_game_system(name=f"Open {uid()}")
        name = f"loop-{uid()}.webm"
        rel = f"books/{system.name}/Maps/{name}"
        m = make_map(
            filename=name,
            filepath=f"/tmp/lib-{uid()}/{rel}",
            relative_path=rel,
            source_system_id=system.id,
            source_category="map",
            is_missing=True,
        )
        assert _listed(client, player_headers, name) == [m.id]
        assert client.get(f"/api/maps/{m.id}", headers=player_headers).status_code == 200

    def test_campaign_links_of_it_are_gm_only(self):
        from backend.models.access import LEVEL_ADMIN
        from backend.services.media import book_folders

        m = _shelf_map(make_game_system(name=f"Open {uid()}"), book_level="gm")
        self._move_book(m)
        db = SessionLocal()
        try:
            assert book_folders.required_level_id(db, "map", m.id) == LEVEL_ADMIN
        finally:
            db.close()


class TestFolders:
    def test_groups_name_a_shelf_folder_by_its_whole_path(self, client, admin_headers):
        system = make_game_system(name=f"Groups {uid()}")
        m = _shelf_map(system, folder="Battle Maps")
        resp = client.get("/api/maps/groups", params={"q": m.filename}, headers=admin_headers)
        assert resp.json()["groups"] == [{"path": f"books/{system.name}/Battle Maps", "count": 1}]
        folder = client.get(
            "/api/maps",
            params={"folder": f"books/{system.name}/Battle Maps"},
            headers=admin_headers,
        ).json()
        assert [x["id"] for x in folder["maps"]] == [m.id]

    def test_detail_names_the_folder_and_the_system(self, client, admin_headers):
        system = make_game_system(name=f"Detail {uid()}")
        m = _shelf_map(system)
        body = client.get(f"/api/maps/{m.id}", headers=admin_headers).json()
        assert body["folder_path"] == f"books/{system.name}/Maps"
        assert body["source_system_id"] == system.id

    def test_folder_tags_on_a_shelf_folder_reach_its_maps(self, client, admin_headers):
        system = make_game_system(name=f"Tags {uid()}")
        m = _shelf_map(system)
        tag = f"cavern{uid()}"
        resp = client.patch(
            "/api/map-folders",
            json={"path": f"books/{system.name}/Maps", "tags": [tag]},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        found = client.get(
            "/api/maps", params={"tags": json.dumps([tag])}, headers=admin_headers
        ).json()
        assert [x["id"] for x in found["maps"]] == [m.id]


class TestOtherSurfaces:
    def test_campaign_links_are_clamped_and_hidden(self, client, gm_headers):
        system = make_game_system(name=f"Camp {uid()}", access_level="admin")
        m = _shelf_map(system)
        campaign = client.post(
            "/api/campaigns", json={"name": f"C {uid()}"}, headers=gm_headers
        ).json()
        # The GM cannot see an admin-only shelf, so cannot link from it either.
        resp = client.post(
            f"/api/campaigns/{campaign['id']}/resources",
            json={"resource_type": "map", "resource_id": m.id, "visibility": "public"},
            headers=gm_headers,
        )
        assert resp.status_code in (403, 404), resp.text

    def test_a_gm_level_shelf_map_links_gm_only(self, client, gm_headers):
        system = make_game_system(name=f"Camp {uid()}", access_level="gm")
        m = _shelf_map(system)
        campaign = client.post(
            "/api/campaigns", json={"name": f"C {uid()}"}, headers=gm_headers
        ).json()
        resp = client.post(
            f"/api/campaigns/{campaign['id']}/resources",
            json={"resource_type": "map", "resource_id": m.id, "visibility": "public"},
            headers=gm_headers,
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["visibility"] == "gm"

    def test_favourites_drop_a_restricted_shelf_map(self, client, player_headers, player_id):
        system = make_game_system(name=f"Fav {uid()}", access_level="gm")
        m = _shelf_map(system)
        db = SessionLocal()
        db.add(Favorite(user_id=player_id, item_type="map", item_id=m.id))
        db.commit()
        db.close()
        body = client.get("/api/favorites", headers=player_headers).json()
        assert m.id not in json.dumps(body["items"])

    def test_stats_count_only_visible_shelf_maps(self, client, admin_headers, player_headers):
        before_player = client.get("/api/stats", headers=player_headers).json()["maps"]
        before_admin = client.get("/api/stats", headers=admin_headers).json()["maps"]
        _shelf_map(make_game_system(name=f"Stats {uid()}", access_level="gm"))
        assert client.get("/api/stats", headers=player_headers).json()["maps"] == before_player
        assert client.get("/api/stats", headers=admin_headers).json()["maps"] == before_admin + 1


class TestSetting:
    def test_round_trip(self, client, admin_headers):
        try:
            resp = client.patch(
                "/api/settings",
                json={"book_folder_media_in_galleries": True},
                headers=admin_headers,
            )
            assert resp.status_code == 200, resp.text
            body = client.get("/api/settings", headers=admin_headers).json()
            assert body["book_folder_media_in_galleries"] is True
            assert body["book_folder_media_in_galleries_env_locked"] is False
        finally:
            client.patch(
                "/api/settings",
                json={"book_folder_media_in_galleries": False},
                headers=admin_headers,
            )

    def test_env_pin_locks_it(self, client, admin_headers):
        with patch("backend.config.BOOK_FOLDER_MEDIA_IN_GALLERIES_ENV", True):
            body = client.get("/api/settings", headers=admin_headers).json()
            assert body["book_folder_media_in_galleries"] is True
            assert body["book_folder_media_in_galleries_env_locked"] is True
            resp = client.patch(
                "/api/settings",
                json={"book_folder_media_in_galleries": False},
                headers=admin_headers,
            )
            assert resp.status_code == 400


class TestEverySurfaceAsks:
    """Surfaces beyond the galleries that list, count, serve or edit gallery rows."""

    def test_search_hides_a_restricted_shelf_map(self, client, admin_headers, player_headers):
        m = _shelf_map(make_game_system(name=f"Search {uid()}", access_level="gm"))
        stem = m.filename.rsplit(".", 1)[0]

        def found(headers):
            resp = client.get("/api/search", params={"q": stem}, headers=headers)
            assert resp.status_code == 200, resp.text
            return [x["id"] for x in resp.json()["maps"]]

        assert found(player_headers) == []
        assert found(admin_headers) == [m.id]

    def test_search_folder_matches_hide_it_too(self, client, admin_headers, player_headers):
        system = make_game_system(name=f"Vault {uid()}", access_level="gm")
        m = _shelf_map(system, folder="Vaultmaps")
        folder = f"books/{system.name}/Vaultmaps"
        client.patch(
            "/api/map-folders", json={"path": folder, "tags": []}, headers=admin_headers
        )
        db = SessionLocal()
        from backend.models import MapFolder

        db.add(MapFolder(path=f"{folder}-{uid()}", tags=[]))
        db.commit()
        db.close()
        resp = client.get("/api/search", params={"q": "Vaultmaps"}, headers=player_headers)
        assert m.id not in [x["id"] for x in resp.json()["maps"]]

    def test_tag_archives_skip_a_restricted_shelf_map(self, admin_headers):
        from backend.models import User
        from backend.routers.downloads._helpers import _tag_items_by_type

        m = _shelf_map(make_game_system(name=f"Zip {uid()}", access_level="gm"))
        refs = [{"resource_type": "map", "resource_id": m.id}]
        db = SessionLocal()
        try:
            player = User(id="p", username="p", role="player")
            admin = User(id="a", username="a", role="admin")
            assert _tag_items_by_type(db, refs, True, player) == {}
            assert [r.id for r in _tag_items_by_type(db, refs, True, admin)["map"]] == [m.id]
        finally:
            db.close()

    def test_the_campaign_picker_hides_it(self, client, admin_headers, gm_headers):
        m = _shelf_map(make_game_system(name=f"Pick {uid()}", access_level="admin"))

        def ids(headers):
            resp = client.get(
                "/api/campaigns/resources/search",
                params={"resource_type": "map", "q": m.filename},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            return [r["resource_id"] for r in resp.json()]

        assert ids(gm_headers) == []
        assert ids(admin_headers) == [m.id]

    def test_a_gm_cannot_edit_what_they_cannot_see(self, client, admin_headers, gm_headers):
        m = _shelf_map(make_game_system(name=f"Edit {uid()}", access_level="admin"))
        resp = client.patch(f"/api/maps/{m.id}", json={"description": "x"}, headers=gm_headers)
        assert resp.status_code == 404
        resp = client.post(
            "/api/maps/bulk/tags", json={"ids": [m.id], "tags": ["x"]}, headers=gm_headers
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["updated"] == []
        resp = client.patch(f"/api/maps/{m.id}", json={"description": "x"}, headers=admin_headers)
        assert resp.status_code == 200

    def test_tag_counts_leave_out_a_restricted_shelf_map(
        self, client, admin_headers, player_headers
    ):
        tag = f"shelfmap{uid()}"
        system = make_game_system(name=f"Count {uid()}", access_level="gm")
        m = _shelf_map(system)
        db = SessionLocal()
        from backend.services import tag_service

        tag_service.set_resource_tags(db, "map", m.id, [tag])
        db.commit()
        db.close()

        def counts(headers):
            rows = client.get("/api/tags", headers=headers).json()["tags"]
            return {t["internal"]: t["count"] for t in rows}

        assert tag not in counts(player_headers)
        assert counts(admin_headers)[tag] == 1


class TestExplicitShelf:
    @pytest.fixture
    def no_explicit(self, player_id):
        from backend.models import User

        db = SessionLocal()
        user = db.get(User, player_id)
        before = user.allow_explicit
        user.allow_explicit = False
        db.commit()
        db.close()
        yield
        db = SessionLocal()
        db.get(User, player_id).allow_explicit = before
        db.commit()
        db.close()

    def test_an_explicit_shelf_hides_its_media(self, client, player_headers, no_explicit):
        system = make_game_system(name=f"Nsfw {uid()}", is_explicit=True)
        name = f"theme-{uid()}.mp3"
        track = make_audio(
            filename=name,
            relative_path=f"books/{system.name}/Music/{name}",
            source_system_id=system.id,
            source_category="music",
        )
        assert _listed(client, player_headers, name, "audio") == []
        assert client.get(f"/api/audio/{track.id}/file", headers=player_headers).status_code == 403

    def test_it_shows_to_who_allows_it(self, client, player_headers):
        system = make_game_system(name=f"Nsfw {uid()}", is_explicit=True)
        m = _shelf_map(system)
        assert _listed(client, player_headers, m.filename) == [m.id]


class TestOwnFolderNamedLikeAShelf:
    def test_keeps_its_collection_in_front(self, client, admin_headers):
        name = f"hall-{uid()}.png"
        top = f"Armory{uid()}"
        m = make_map(filename=name, relative_path=f"maps/Armory/{top}/{name}")
        groups = client.get("/api/maps/groups", params={"q": name}, headers=admin_headers).json()
        assert groups["groups"] == [{"path": f"maps/Armory/{top}", "count": 1}]
        body = client.get(f"/api/maps/{m.id}", headers=admin_headers).json()
        assert body["folder_path"] == f"maps/Armory/{top}"
        folder = client.get(
            "/api/maps", params={"folder": f"maps/Armory/{top}"}, headers=admin_headers
        ).json()
        assert [x["id"] for x in folder["maps"]] == [m.id]

    def test_naming(self):
        from backend.services.browse.paths import media_starts, own_gallery_key

        assert gallery_folder("Maps/Armory/Keep/a.png") == "maps/Armory/Keep"
        assert gallery_folder("maps/Maps/a.png") == "maps/Maps"
        assert gallery_folder("maps/Armoryish/a.png") == "Armoryish"
        assert own_gallery_key("tokens", "Books") == "tokens/Books"
        assert media_starts(["Maps/"], "maps/Armory/Keep") == ["Maps/Armory/Keep/"]
        assert media_starts(["maps/"], "books/X/Maps") == ["books/X/Maps/"]
        assert media_starts(["maps/"], "Swamps") == ["maps/Swamps/"]

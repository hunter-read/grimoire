"""Tests for game system endpoints."""
import uuid
import pytest
from backend.config import SessionLocal
from backend.models import GameSystem
from backend.tests.conftest import make_book, make_game_system


@pytest.fixture(scope="module")
def system(admin_headers):
    return make_game_system(
        name="Dungeons & Dragons 5e",
        slug="dnd-5e",
        publishers=[{"name": "Wizards of the Coast", "url": ""}],
        description="The world's most popular TTRPG.",
        genre="fantasy",
        tags=["fantasy", "dungeon-crawl"],
    )


class TestListSystems:
    def test_returns_list(self, client, admin_headers, system):
        resp = client.get("/api/systems", headers=admin_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_contains_created_system(self, client, admin_headers, system):
        resp = client.get("/api/systems", headers=admin_headers)
        ids = [s["id"] for s in resp.json()]
        assert system.id in ids

    def test_player_can_list_systems(self, client, player_headers, system):
        resp = client.get("/api/systems", headers=player_headers)
        assert resp.status_code == 200

    def test_description_chars_cuts_descriptions(self, client, admin_headers, system):
        long = make_game_system(description="word " * 100)

        def descriptions(query: str) -> dict:
            resp = client.get(f"/api/systems{query}", headers=admin_headers)
            assert resp.status_code == 200
            return {s["id"]: s["description"] for s in resp.json()}

        whole = descriptions("")
        assert whole[long.id] == "word " * 100
        cut = descriptions("?description_chars=12")
        # Trailing space dropped before the ellipsis; a short one is untouched.
        assert cut[long.id] == "word word wo…"
        assert cut[system.id] == "The world's most popular TTRPG."[:12].rstrip() + "…"
        assert descriptions("?description_chars=200")[system.id] == "The world's most popular TTRPG."
        none = descriptions("?description_chars=0")
        assert none[long.id] == "" and none[system.id] == ""

    def test_description_chars_rejects_a_negative(self, client, admin_headers):
        resp = client.get("/api/systems?description_chars=-1", headers=admin_headers)
        assert resp.status_code == 422

    def test_auto_cover_and_counts_come_from_one_shelf(self, client, admin_headers):
        shelf = make_game_system()
        make_book(shelf.id, title="Zebra", category="adventures", has_thumbnail=True, page_count=10)
        core = make_book(shelf.id, title="Yak", has_thumbnail=True, page_count=5)
        make_book(shelf.id, title="Aardvark", page_count=1)
        bare = make_game_system()
        make_book(bare.id, title="No thumbnail")

        rows = {s["id"]: s for s in client.get("/api/systems", headers=admin_headers).json()}
        assert rows[shelf.id]["cover_book_id"] == core.id
        assert (rows[shelf.id]["book_count"], rows[shelf.id]["total_page_count"]) == (3, 16)
        assert rows[bare.id]["cover_book_id"] is None
        assert rows[bare.id]["book_count"] == 1

    def test_response_shape(self, client, admin_headers, system):
        resp = client.get("/api/systems", headers=admin_headers)
        s = next(s for s in resp.json() if s["id"] == system.id)
        assert s["name"] == "Dungeons & Dragons 5e"
        assert s["slug"] == "dnd-5e"
        assert "book_count" in s
        assert "tags" in s
        assert "is_explicit" in s
        assert s["is_explicit"] is False

    def test_unauthenticated_denied(self, client):
        resp = client.get("/api/systems")
        assert resp.status_code == 401


class TestGetSystem:
    def test_get_existing_system(self, client, admin_headers, system):
        resp = client.get(f"/api/systems/{system.id}", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == system.id
        assert body["name"] == "Dungeons & Dragons 5e"
        assert "is_explicit" in body
        assert body["is_explicit"] is False

    def test_get_system_includes_books(self, client, admin_headers, system):
        resp = client.get(f"/api/systems/{system.id}", headers=admin_headers)
        assert "books" in resp.json()

    def test_system_books_include_index_failed(self, client, admin_headers, system):
        from backend.tests.conftest import make_book
        make_book(system_id=system.id)
        resp = client.get(f"/api/systems/{system.id}", headers=admin_headers)
        books = resp.json()["books"]
        if books:
            assert all("index_failed" in b for b in books)

    def test_system_books_include_mime_type(self, client, admin_headers, system):
        # The per-book actions menu gates its re-scan / re-OCR items on
        # mime_type being a PDF, so this field must be present in the payload.
        from backend.tests.conftest import make_book
        book = make_book(system_id=system.id)
        resp = client.get(f"/api/systems/{system.id}", headers=admin_headers)
        books = {b["id"]: b for b in resp.json()["books"]}
        assert "mime_type" in books[book.id]
        assert books[book.id]["mime_type"] == "application/pdf"

    def test_system_books_include_is_missing(self, client, admin_headers, system):
        from backend.tests.conftest import make_book
        make_book(system_id=system.id)
        resp = client.get(f"/api/systems/{system.id}", headers=admin_headers)
        books = resp.json()["books"]
        if books:
            assert all("is_missing" in b for b in books)
            assert all(isinstance(b["is_missing"], bool) for b in books)

    def test_system_books_include_relative_path(self, client, admin_headers, system):
        from backend.tests.conftest import make_book
        make_book(
            system_id=system.id,
            relative_path="books/Dungeons and Dragons 5e/adventures/Curse of Strahd/cos.pdf",
        )
        resp = client.get(f"/api/systems/{system.id}", headers=admin_headers)
        books = resp.json()["books"]
        assert all("relative_path" in b for b in books)

    def test_system_books_relative_path_value(self, client, admin_headers, system):
        from backend.tests.conftest import make_book
        rp = "books/Dungeons and Dragons 5e/adventures/Lost Mine/lmop.pdf"
        book = make_book(system_id=system.id, relative_path=rp)
        resp = client.get(f"/api/systems/{system.id}", headers=admin_headers)
        books = {b["id"]: b for b in resp.json()["books"]}
        assert books[book.id]["relative_path"] == rp

    def test_get_nonexistent_system(self, client, admin_headers):
        resp = client.get("/api/systems/does-not-exist", headers=admin_headers)
        assert resp.status_code == 404


class TestMissingBookCount:
    @pytest.mark.parametrize("params", [{}, {"include_books": False}])
    def test_says_how_many_books_have_no_file(self, client, admin_headers, params):
        gone = make_game_system()
        for missing in (True, True, False):
            make_book(gone.id, is_missing=missing)
        body = client.get(f"/api/systems/{gone.id}", params=params, headers=admin_headers).json()
        assert (body["book_count"], body["missing_book_count"]) == (3, 2)


class TestBookFolders:
    """Tests for GET/PATCH /api/systems/{id}/book-folders."""

    @pytest.fixture(scope="class")
    @classmethod
    def folder_system(cls):
        return make_game_system(name=f"FolderSys-{uuid.uuid4().hex[:6]}")

    def test_list_book_folders_empty(self, client, admin_headers, folder_system):
        resp = client.get(f"/api/systems/{folder_system.id}/book-folders", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.json()["folders"] == []

    def test_create_book_folder(self, client, admin_headers, folder_system):
        path = f"{folder_system.id}/adventures/Abomination Vaults"
        resp = client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": path, "tags": ["pathfinder", "horror"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["path"] == path
        assert body["tags"] == ["pathfinder", "horror"]

    def test_list_book_folders_returns_created(self, client, admin_headers, folder_system):
        path = f"{folder_system.id}/adventures/Some AP"
        client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": path, "tags": ["adventure"]},
            headers=admin_headers,
        )
        resp = client.get(f"/api/systems/{folder_system.id}/book-folders", headers=admin_headers)
        paths = [f["path"] for f in resp.json()["folders"]]
        assert path in paths

    def test_update_existing_book_folder_tags(self, client, admin_headers, folder_system):
        path = f"{folder_system.id}/adventures/Editable AP"
        client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": path, "tags": ["old-tag"]},
            headers=admin_headers,
        )
        client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": path, "tags": ["new-tag"]},
            headers=admin_headers,
        )
        resp = client.get(f"/api/systems/{folder_system.id}/book-folders", headers=admin_headers)
        entry = next(f for f in resp.json()["folders"] if f["path"] == path)
        assert entry["tags"] == ["new-tag"]

    def test_player_can_list_book_folders(self, client, player_headers, folder_system):
        resp = client.get(f"/api/systems/{folder_system.id}/book-folders", headers=player_headers)
        assert resp.status_code == 200

    def test_player_cannot_patch_book_folders(self, client, player_headers, folder_system):
        resp = client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": f"{folder_system.id}/adventures/blocked", "tags": []},
            headers=player_headers,
        )
        assert resp.status_code == 403

    def test_gm_can_patch_book_folders(self, client, gm_headers, folder_system):
        resp = client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": f"{folder_system.id}/adventures/gm-folder", "tags": ["gm"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200

    def test_book_folder_tags_lowercased(self, client, admin_headers, folder_system):
        path = f"{folder_system.id}/adventures/case-folder"
        resp = client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": path, "tags": ["Draw Steel", "PATHFINDER"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["tags"] == ["draw steel", "pathfinder"]

    def test_book_folder_tags_deduplicated(self, client, admin_headers, folder_system):
        path = f"{folder_system.id}/adventures/dedup-folder"
        resp = client.patch(
            f"/api/systems/{folder_system.id}/book-folders",
            json={"path": path, "tags": ["draw steel", "Draw Steel"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["tags"] == ["draw steel"]

    def test_book_folders_nonexistent_system_returns_404(self, client, admin_headers):
        resp = client.get("/api/systems/no-such-id/book-folders", headers=admin_headers)
        assert resp.status_code == 404


class TestUpdateSystem:
    def test_gm_can_update_metadata(self, client, gm_headers, system):
        resp = client.patch(
            f"/api/systems/{system.id}",
            json={
                "description": "Updated description",
                "publishers": [{"name": "WotC", "url": ""}],
            },
            headers=gm_headers,
        )
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_admin_can_update_metadata(self, client, admin_headers, system):
        resp = client.patch(
            f"/api/systems/{system.id}",
            json={
                "genre": "high-fantasy",
                "tags": ["fantasy", "osr"],
            },
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_system_tags_keep_display_casing_on_update(self, client, admin_headers, system):
        # Shared tags preserve the entered casing (display value); only the
        # internal match key is lowercased, so "GM Screen" stays "GM Screen".
        # Unique tag names avoid reusing a display value set by another test —
        # get_or_create_tag never rewrites an existing tag's display, so a name
        # another test created first would decide this assertion.
        uid = uuid.uuid4().hex[:6]
        resp = client.patch(
            f"/api/systems/{system.id}",
            json={"tags": [f"Draw Steel{uid}", f"FANTASY{uid}"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/systems/{system.id}", headers=admin_headers).json()
        assert detail["tags"] == [f"Draw Steel{uid}", f"FANTASY{uid}"]

    def test_system_tags_deduplicated_after_lowercase(self, client, admin_headers, system):
        uid = uuid.uuid4().hex[:6]
        resp = client.patch(
            f"/api/systems/{system.id}",
            json={"tags": [f"draw steel{uid}", f"Draw Steel{uid}"]},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/systems/{system.id}", headers=admin_headers).json()
        # Case-variants collapse to one tag, keeping the first-entered display.
        assert detail["tags"] == [f"draw steel{uid}"]

    def test_player_cannot_update(self, client, player_headers, system):
        resp = client.patch(
            f"/api/systems/{system.id}",
            json={
                "description": "Player tries to edit",
            },
            headers=player_headers,
        )
        assert resp.status_code == 403

    def test_update_nonexistent_system(self, client, admin_headers):
        resp = client.patch(
            "/api/systems/not-a-real-id",
            json={
                "description": "ghost update",
            },
            headers=admin_headers,
        )
        assert resp.status_code == 404

    def test_gm_can_mark_system_explicit(self, client, gm_headers, system):
        resp = client.patch(
            f"/api/systems/{system.id}", json={"is_explicit": True}, headers=gm_headers
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/systems/{system.id}", headers=gm_headers).json()
        assert detail["is_explicit"] is True
        # clean up
        client.patch(f"/api/systems/{system.id}", json={"is_explicit": False}, headers=gm_headers)

    def test_explicit_flag_persists_after_update(self, client, admin_headers, system):
        client.patch(f"/api/systems/{system.id}", json={"is_explicit": True}, headers=admin_headers)
        detail = client.get(f"/api/systems/{system.id}", headers=admin_headers).json()
        assert detail["is_explicit"] is True
        client.patch(
            f"/api/systems/{system.id}", json={"is_explicit": False}, headers=admin_headers
        )


class TestExplicitFiltering:
    @pytest.fixture(scope="class")
    @classmethod
    def explicit_system(cls):
        uid = uuid.uuid4().hex[:8]
        return make_game_system(
            name=f"Explicit System {uid}", slug=f"explicit-system-{uid}", is_explicit=True
        )

    @pytest.fixture(scope="class")
    @classmethod
    def no_explicit_headers(cls, client, admin_headers):
        """Create a player with allow_explicit=False via the users API."""
        uid = uuid.uuid4().hex[:8]
        resp = client.post(
            "/api/users",
            json={
                "username": f"nsfwplayer{uid}",
                "password": "nsfwpass123-long",
                "role": "player",
            },
            headers=admin_headers,
        )
        assert resp.status_code == 201
        user_id = resp.json()["id"]
        client.patch(f"/api/users/{user_id}", json={"allow_explicit": False}, headers=admin_headers)
        username = resp.json()["username"]
        login = client.post(
            "/api/auth/login", json={"username": username, "password": "nsfwpass123-long"}
        )
        return {"Authorization": f"Bearer {login.json()['token']}"}

    def test_explicit_system_visible_to_admin(self, client, admin_headers, explicit_system):
        resp = client.get("/api/systems", headers=admin_headers)
        ids = [s["id"] for s in resp.json()]
        assert explicit_system.id in ids

    def test_explicit_system_visible_to_allow_explicit_user(
        self, client, player_headers, explicit_system
    ):
        resp = client.get("/api/systems", headers=player_headers)
        ids = [s["id"] for s in resp.json()]
        assert explicit_system.id in ids

    def test_explicit_system_hidden_from_no_explicit_user(
        self, client, no_explicit_headers, explicit_system
    ):
        resp = client.get("/api/systems", headers=no_explicit_headers)
        ids = [s["id"] for s in resp.json()]
        assert explicit_system.id not in ids

    def test_get_explicit_system_blocked_for_no_explicit_user(
        self, client, no_explicit_headers, explicit_system
    ):
        resp = client.get(f"/api/systems/{explicit_system.id}", headers=no_explicit_headers)
        assert resp.status_code == 404

    def test_get_explicit_system_allowed_for_allow_explicit_user(
        self, client, player_headers, explicit_system
    ):
        resp = client.get(f"/api/systems/{explicit_system.id}", headers=player_headers)
        assert resp.status_code == 200

    def test_is_explicit_true_in_response(self, client, admin_headers, explicit_system):
        resp = client.get("/api/systems", headers=admin_headers)
        s = next(s for s in resp.json() if s["id"] == explicit_system.id)
        assert s["is_explicit"] is True

    def test_is_explicit_false_for_normal_system(self, client, admin_headers):
        normal = make_game_system(name="Normal System", slug="normal-system")
        resp = client.get("/api/systems", headers=admin_headers)
        s = next(s for s in resp.json() if s["id"] == normal.id)
        assert s["is_explicit"] is False


class TestBookFolderPathValidation:
    """PATCH/DELETE reject paths that don't belong to the system (issue #357).

    ``list_book_folders`` filters on ``{system_id}/``, so a PATCH with a path
    outside that prefix used to 200 and create a row the matching GET could
    never return.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def sys_a(cls):
        return make_game_system(name=f"PathSysA-{uuid.uuid4().hex[:6]}")

    def test_patch_rejects_path_without_system_prefix(self, client, admin_headers, sys_a):
        resp = client.patch(
            f"/api/systems/{sys_a.id}/book-folders",
            json={"path": "adventures/Orphan", "tags": ["x"]},
            headers=admin_headers,
        )
        assert resp.status_code == 400

    def test_patch_rejects_path_of_another_system(self, client, admin_headers, sys_a):
        other = make_game_system(name=f"PathSysB-{uuid.uuid4().hex[:6]}")
        resp = client.patch(
            f"/api/systems/{sys_a.id}/book-folders",
            json={"path": f"{other.id}/adventures/Nope", "tags": ["x"]},
            headers=admin_headers,
        )
        assert resp.status_code == 400

    def test_patch_rejects_path_without_subfolder(self, client, admin_headers, sys_a):
        # "{system_id}/{category}" addresses the category dir, not a folder.
        resp = client.patch(
            f"/api/systems/{sys_a.id}/book-folders",
            json={"path": f"{sys_a.id}/adventures", "tags": ["x"]},
            headers=admin_headers,
        )
        assert resp.status_code == 400

    def test_patch_on_unknown_system_404s(self, client, admin_headers):
        resp = client.patch(
            "/api/systems/does-not-exist/book-folders",
            json={"path": "does-not-exist/adventures/X", "tags": []},
            headers=admin_headers,
        )
        assert resp.status_code == 404

    def test_rejected_patch_creates_no_row(self, client, admin_headers, sys_a):
        client.patch(
            f"/api/systems/{sys_a.id}/book-folders",
            json={"path": "adventures/Ghost", "tags": ["x"]},
            headers=admin_headers,
        )
        resp = client.get(f"/api/systems/{sys_a.id}/book-folders", headers=admin_headers)
        assert all("Ghost" not in f["path"] for f in resp.json()["folders"])


class TestDeleteBookFolder:
    """DELETE /api/systems/{id}/book-folders (issue #357)."""

    @pytest.fixture(scope="class")
    @classmethod
    def del_system(cls):
        return make_game_system(name=f"DelSys-{uuid.uuid4().hex[:6]}")

    def test_delete_removes_folder(self, client, admin_headers, del_system):
        path = f"{del_system.id}/adventures/Doomed"
        client.patch(
            f"/api/systems/{del_system.id}/book-folders",
            json={"path": path, "tags": ["temp"]},
            headers=admin_headers,
        )
        resp = client.delete(
            f"/api/systems/{del_system.id}/book-folders",
            params={"path": path},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        listed = client.get(
            f"/api/systems/{del_system.id}/book-folders", headers=admin_headers
        )
        assert path not in [f["path"] for f in listed.json()["folders"]]

    def test_delete_unknown_folder_404s(self, client, admin_headers, del_system):
        resp = client.delete(
            f"/api/systems/{del_system.id}/book-folders",
            params={"path": f"{del_system.id}/adventures/NeverExisted"},
            headers=admin_headers,
        )
        assert resp.status_code == 404

    def test_delete_rejects_foreign_path(self, client, admin_headers, del_system):
        resp = client.delete(
            f"/api/systems/{del_system.id}/book-folders",
            params={"path": "somewhere/else/entirely"},
            headers=admin_headers,
        )
        assert resp.status_code == 400

    def test_player_cannot_delete(self, client, player_headers, del_system):
        resp = client.delete(
            f"/api/systems/{del_system.id}/book-folders",
            params={"path": f"{del_system.id}/adventures/Doomed"},
            headers=player_headers,
        )
        assert resp.status_code == 403


class TestCategoryDepthField:
    """`category_depth` tells the client how deep the category dir sits (#357)."""

    def test_top_level_system_is_two(self, client, admin_headers):
        s = make_game_system(name=f"DepthTop-{uuid.uuid4().hex[:6]}")
        resp = client.get(f"/api/systems/{s.id}", headers=admin_headers)
        assert resp.json()["category_depth"] == 2

    def test_container_child_is_three(self, client, admin_headers):
        container = make_game_system(
            name=f"DepthContainer-{uuid.uuid4().hex[:6]}", container_kind="family"
        )
        child = make_game_system(
            name=f"DepthChild-{uuid.uuid4().hex[:6]}", parent_id=container.id
        )
        resp = client.get(f"/api/systems/{child.id}", headers=admin_headers)
        assert resp.json()["category_depth"] == 3

    def test_nested_container_child_is_four(self, client, admin_headers):
        # Containers may nest (issue #301), so depth is not a parent_id flag.
        outer = make_game_system(
            name=f"DepthOuter-{uuid.uuid4().hex[:6]}", container_kind="family"
        )
        inner = make_game_system(
            name=f"DepthInner-{uuid.uuid4().hex[:6]}",
            container_kind="parent",
            parent_id=outer.id,
        )
        child = make_game_system(
            name=f"DepthDeep-{uuid.uuid4().hex[:6]}", parent_id=inner.id
        )
        resp = client.get(f"/api/systems/{child.id}", headers=admin_headers)
        assert resp.json()["category_depth"] == 4


class TestCoverBook:
    """A system's cover can be any book the editor can see."""

    def test_it_has_to_be_one(self, client, admin_headers, gm_headers):
        system = make_game_system()
        book = make_book(system.id)
        hidden = make_book(system.id, access_level="admin")
        url = f"/api/systems/{system.id}"

        def choose(book_id, headers=gm_headers):
            return client.patch(url, json={"cover_book_id": book_id}, headers=headers).status_code

        assert choose("x" * 5000) == 400
        assert choose(hidden.id) == 400
        assert choose(hidden.id, admin_headers) == 200
        # What it has already may be sent back, by somebody who can't see it too.
        assert choose(hidden.id) == 200
        assert choose(book.id) == 200
        assert choose(None) == 200

    def test_in_bulk_only_that_system_is_left_alone(self, client, gm_headers):
        one, other = make_game_system(), make_game_system()
        book = make_book(one.id)
        resp = client.post(
            "/api/systems/bulk",
            json={"items": [
                {"id": one.id, "cover_book_id": book.id},
                {"id": other.id, "name": f"{other.name} II", "cover_book_id": "gone"},
            ]},
            headers=gm_headers,
        ).json()
        assert resp["updated"] == [one.id]
        assert resp["errors"] == [{"id": other.id, "detail": "Cover book not found"}]
        db = SessionLocal()
        try:
            left = db.get(GameSystem, other.id)
            assert (left.name, bool(left.name_is_custom)) == (other.name, False)
        finally:
            db.close()

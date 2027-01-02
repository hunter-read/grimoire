"""Tests for the archive download endpoint (/api/downloads/archive) and
the _safe_arcname helper that sanitises in-archive paths for cross-platform
extraction on Windows, macOS, and Linux.

Strategy
--------
* Real files are written to a temp directory so the streaming ZIP/tar
  generators can actually read them (the endpoint checks os.path.isfile).
* DB rows use relative_path values that follow the convention the router
  expects:  "books/<category>/<filename>",  "maps/<folder>/<filename>",
  "tokens/<folder>/<filename>".
* We verify: correct Content-Disposition filename, correct Content-Type,
  and that every expected file is present inside the returned archive.
* Auth checks confirm players can download and unauthenticated requests
  are rejected.
"""
import io
import os
import tarfile
import tempfile
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from backend.tests.conftest import make_game_system, make_book, make_map, make_token
from backend.routers.downloads import _safe_arcname

# ---------------------------------------------------------------------------
# Shared temp directory for real files — written once for the module
# ---------------------------------------------------------------------------

_TMP = tempfile.mkdtemp(prefix="grimoire_dl_test_")


def _real_file(name: str, content: bytes = b"dummy") -> str:
    path = os.path.join(_TMP, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    return path


# ---------------------------------------------------------------------------
# Patch _LIBRARY_ROOT so _safe_filepath accepts files under _TMP
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module", autouse=True)
def _patch_library_root():
    import backend.routers.downloads as dl_mod
    with patch.object(dl_mod, "_LIBRARY_ROOT", Path(_TMP).resolve()):
        yield


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def system():
    return make_game_system(name=f"TestSystem-{uuid.uuid4().hex[:6]}")


@pytest.fixture(scope="module")
def core_book(system):
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"core_book_{uid}.pdf", b"%PDF-1.4 core")
    return make_book(
        system_id=system.id,
        title=f"Core Book {uid}",
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"books/core/{os.path.basename(path)}",
        category="core",
    )


@pytest.fixture(scope="module")
def supplement_book(system):
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"supplement_{uid}.pdf", b"%PDF-1.4 supplement")
    return make_book(
        system_id=system.id,
        title=f"Supplement {uid}",
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"books/supplement/{os.path.basename(path)}",
        category="supplement",
    )


@pytest.fixture(scope="module")
def map_entry():
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"dungeon_{uid}.png", b"\x89PNG\r\n")
    return make_map(
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"maps/dungeons/{os.path.basename(path)}",
    )


@pytest.fixture(scope="module")
def map_subfolder_entry():
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"boss_{uid}.png", b"\x89PNG\r\n")
    return make_map(
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"maps/dungeons/boss_room/{os.path.basename(path)}",
    )


@pytest.fixture(scope="module")
def token_entry():
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"goblin_{uid}.png", b"\x89PNG\r\n")
    return make_token(
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"tokens/monsters/{os.path.basename(path)}",
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _zip_names(content: bytes) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        return set(zf.namelist())


def _tar_names(content: bytes, mode: str = "r:*") -> set[str]:
    with tarfile.open(fileobj=io.BytesIO(content), mode=mode) as tf:
        return {m.name for m in tf.getmembers()}


def _get_archive(client, headers, params: dict) -> bytes:
    resp = client.get("/api/downloads/archive", headers=headers, params=params)
    assert resp.status_code == 200, resp.text
    return resp.content


# ---------------------------------------------------------------------------
# _safe_arcname unit tests
# ---------------------------------------------------------------------------


class TestSafeArcname:
    # --- Basic pass-through ---

    def test_simple_filename_unchanged(self):
        assert _safe_arcname("dungeon.png") == "dungeon.png"

    def test_simple_path_unchanged(self):
        assert _safe_arcname("core/rulebook.pdf") == "core/rulebook.pdf"

    def test_nested_path_unchanged(self):
        assert _safe_arcname("maps/dungeons/boss_room/map.png") == "maps/dungeons/boss_room/map.png"

    # --- Windows-illegal characters replaced ---

    def test_colon_replaced(self):
        assert ":" not in _safe_arcname("Book: Special Edition.pdf")

    def test_asterisk_replaced(self):
        assert "*" not in _safe_arcname("map*.png")

    def test_question_mark_replaced(self):
        assert "?" not in _safe_arcname("what?.pdf")

    def test_double_quote_replaced(self):
        assert '"' not in _safe_arcname('he said "hello".txt')

    def test_less_than_replaced(self):
        assert "<" not in _safe_arcname("a<b.pdf")

    def test_greater_than_replaced(self):
        assert ">" not in _safe_arcname("a>b.pdf")

    def test_pipe_replaced(self):
        assert "|" not in _safe_arcname("left|right.pdf")

    def test_backslash_converted_to_forward_slash(self):
        # Backslash is a path separator on Windows — normalise to '/'
        result = _safe_arcname("core\\rulebook.pdf")
        assert "\\" not in result
        assert result == "core/rulebook.pdf"

    def test_all_windows_illegal_chars_replaced(self):
        bad = 'fi:le*na?me"wi<th>il|legal.pdf'
        result = _safe_arcname(bad)
        for ch in ':*?"<>|\\':
            assert ch not in result

    # --- Leading slash stripped (zip-slip prevention) ---

    def test_leading_slash_stripped(self):
        result = _safe_arcname("/etc/passwd")
        assert not result.startswith("/")
        assert result == "etc/passwd"

    def test_double_leading_slash_stripped(self):
        result = _safe_arcname("//etc/passwd")
        assert not result.startswith("/")

    # --- Dots and spaces stripped from component edges ---

    def test_leading_dot_stripped_from_component(self):
        # "." alone would become "_" rather than an empty string
        result = _safe_arcname(".hidden/file.pdf")
        assert not result.startswith(".")

    def test_trailing_dot_stripped_from_component(self):
        result = _safe_arcname("folder./file.pdf")
        parts = result.split("/")
        assert not parts[0].endswith(".")

    def test_trailing_space_stripped_from_component(self):
        result = _safe_arcname("folder /file.pdf")
        parts = result.split("/")
        assert not parts[0].endswith(" ")

    # --- Empty / degenerate inputs ---

    def test_empty_string_returns_placeholder(self):
        result = _safe_arcname("")
        assert result == "_"

    def test_only_slashes_returns_placeholder(self):
        result = _safe_arcname("///")
        assert result == "_"

    def test_component_that_becomes_empty_after_strip_is_replaced(self):
        # A component of only dots and spaces should become "_"
        result = _safe_arcname("good/... /also_good.pdf")
        parts = result.split("/")
        assert all(p for p in parts), "No empty component should survive"

    # --- Long filenames clamped ---

    def test_component_clamped_to_255_bytes(self):
        long_name = "a" * 300 + ".pdf"
        result = _safe_arcname(long_name)
        assert len(result.encode("utf-8")) <= 255

    def test_multibyte_component_clamped_correctly(self):
        # Each Japanese char is 3 bytes in UTF-8; 90 chars = 270 bytes > 255
        long_name = "あ" * 90 + ".pdf"
        result = _safe_arcname(long_name)
        assert len(result.encode("utf-8")) <= 255

    # --- Real-world TTRPG filenames ---

    def test_dnd_core_book(self):
        result = _safe_arcname("Player's Handbook (5e).pdf")
        assert result == "Player's Handbook (5e).pdf"

    def test_book_with_colon_subtitle(self):
        result = _safe_arcname("Xanathar's Guide: Everything.pdf")
        assert ":" not in result
        assert "Xanathar" in result

    def test_map_with_nested_subfolders(self):
        result = _safe_arcname("dungeons/boss_room/final_boss.png")
        assert result == "dungeons/boss_room/final_boss.png"


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------


class TestDownloadAuth:
    def test_unauthenticated_rejected(self, client, system, core_book):
        resp = client.get(
            "/api/downloads/archive",
            params={"type": "system", "id": system.id},
        )
        assert resp.status_code == 401

    def test_player_can_download(self, client, player_headers, system, core_book):
        resp = client.get(
            "/api/downloads/archive",
            headers=player_headers,
            params={"type": "system", "id": system.id},
        )
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Bad requests
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def adventure_system():
    return make_game_system(name=f"AdventureSystem-{uuid.uuid4().hex[:6]}")


@pytest.fixture(scope="module")
def subfolder_book_in_folder(adventure_system):
    """A book at books/{System}/adventures/Curse of Strahd/cos.pdf."""
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"cos_{uid}.pdf", b"%PDF-1.4 strahd")
    return make_book(
        system_id=adventure_system.id,
        title=f"Curse of Strahd {uid}",
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"books/AdventureSystem/adventures/Curse of Strahd/{os.path.basename(path)}",
        category="adventure",
    )


@pytest.fixture(scope="module")
def subfolder_book_other_folder(adventure_system):
    """A book in a different subfolder of the same system — should not appear in Strahd download."""
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"lmop_{uid}.pdf", b"%PDF-1.4 lmop")
    return make_book(
        system_id=adventure_system.id,
        title=f"Lost Mine {uid}",
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"books/AdventureSystem/adventures/Lost Mine/{os.path.basename(path)}",
        category="adventure",
    )


@pytest.fixture(scope="module")
def core_subfolder_book(adventure_system):
    """A book in core/monsters subfolder — tests that book_folder works across categories."""
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"bestiary_{uid}.pdf", b"%PDF-1.4 bestiary")
    return make_book(
        system_id=adventure_system.id,
        title=f"Bestiary {uid}",
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"books/AdventureSystem/core/monsters/{os.path.basename(path)}",
        category="core",
    )


@pytest.fixture(scope="module")
def deep_nested_book(adventure_system):
    """A book nested 2 levels deep: core/monsters/spelljammer/book.pdf (issue #189)."""
    uid = uuid.uuid4().hex[:6]
    path = _real_file(f"spelljammer_{uid}.pdf", b"%PDF-1.4 spelljammer")
    return make_book(
        system_id=adventure_system.id,
        title=f"Spelljammer Monsters {uid}",
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"books/AdventureSystem/core/monsters/spelljammer/{os.path.basename(path)}",
        category="core",
    )


class TestDownloadValidation:
    def test_unknown_type_returns_400(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "banana"},
        )
        assert resp.status_code == 400

    def test_system_missing_id_returns_400(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system"},
        )
        assert resp.status_code == 400

    def test_system_category_missing_category_returns_400(self, client, admin_headers, system):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system_category", "id": system.id},
        )
        assert resp.status_code == 400

    def test_map_folder_missing_folder_returns_400(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "map_folder"},
        )
        assert resp.status_code == 400

    def test_token_folder_missing_folder_returns_400(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "token_folder"},
        )
        assert resp.status_code == 400

    def test_book_folder_missing_id_returns_400(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "book_folder", "folder": "Curse of Strahd"},
        )
        assert resp.status_code == 400

    def test_book_folder_missing_folder_returns_400(self, client, admin_headers, system):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "book_folder", "id": system.id},
        )
        assert resp.status_code == 400

    def test_nonexistent_system_returns_404(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": "no-such-system"},
        )
        assert resp.status_code == 404

    def test_unknown_fmt_returns_400(self, client, admin_headers, system):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": system.id, "fmt": "rar"},
        )
        assert resp.status_code == 400

    def test_empty_scope_returns_404(self, client, admin_headers):
        """A system with no books at all should return 404."""
        empty_sys = make_game_system(name=f"EmptySys-{uuid.uuid4().hex[:6]}")
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": empty_sys.id},
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# ZIP — system scope
# ---------------------------------------------------------------------------


class TestDownloadSystemZip:
    def test_content_type_is_zip(self, client, admin_headers, system, core_book):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": system.id},
        )
        assert resp.status_code == 200
        assert "zip" in resp.headers["content-type"]

    def test_content_disposition_has_attachment(self, client, admin_headers, system, core_book):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": system.id},
        )
        cd = resp.headers["content-disposition"]
        assert "attachment" in cd
        assert ".zip" in cd

    def test_zip_contains_core_book(self, client, admin_headers, system, core_book):
        content = _get_archive(
            client, admin_headers, {"type": "system", "id": system.id}
        )
        names = _zip_names(content)
        assert any(core_book.filename in n for n in names)

    def test_zip_contains_supplement_book(self, client, admin_headers, system, supplement_book):
        content = _get_archive(
            client, admin_headers, {"type": "system", "id": system.id}
        )
        names = _zip_names(content)
        assert any(supplement_book.filename in n for n in names)

    def test_books_grouped_by_category_folder(self, client, admin_headers, system, core_book, supplement_book):
        content = _get_archive(
            client, admin_headers, {"type": "system", "id": system.id}
        )
        names = _zip_names(content)
        assert any(n.startswith("core/") for n in names)
        assert any(n.startswith("supplement/") for n in names)


# ---------------------------------------------------------------------------
# ZIP — system_category scope
# ---------------------------------------------------------------------------


class TestDownloadSystemCategoryZip:
    def test_only_core_books_in_archive(self, client, admin_headers, system, core_book, supplement_book):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "system_category", "id": system.id, "category": "core"},
        )
        names = _zip_names(content)
        assert core_book.filename in names
        assert supplement_book.filename not in names

    def test_content_disposition_includes_category(self, client, admin_headers, system, core_book):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system_category", "id": system.id, "category": "core"},
        )
        cd = resp.headers["content-disposition"]
        assert "core" in cd

    def test_nonexistent_category_returns_404(self, client, admin_headers, system):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system_category", "id": system.id, "category": "no-such-cat"},
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# ZIP — archive files bundled alongside books (issue #94)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def archive_book(system):
    """A .zip archive registered as a book in a 'utilities' category."""
    uid = uuid.uuid4().hex[:6]
    # A real zip payload so it can actually be streamed into the outer archive.
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("readme.txt", "comp/con bundle")
    path = _real_file(f"lancer_bundle_{uid}.zip", inner.getvalue())
    return make_book(
        system_id=system.id,
        title=f"LANCER Bundle {uid}",
        filename=os.path.basename(path),
        filepath=path,
        relative_path=f"books/utilities/{os.path.basename(path)}",
        category="utilities",
        mime_type="application/zip",
    )


class TestDownloadArchiveBooksBundled:
    def test_zip_contains_archive_book(self, client, admin_headers, system, archive_book):
        content = _get_archive(client, admin_headers, {"type": "system", "id": system.id})
        names = _zip_names(content)
        assert any(archive_book.filename in n for n in names)

    def test_archive_entry_is_stored_not_deflated(
        self, client, admin_headers, system, archive_book
    ):
        content = _get_archive(client, admin_headers, {"type": "system", "id": system.id})
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            info = next(i for i in zf.infolist() if archive_book.filename in i.filename)
        assert info.compress_type == zipfile.ZIP_STORED

    def test_tar_contains_archive_book(self, client, admin_headers, system, archive_book):
        content = _get_archive(
            client, admin_headers, {"type": "system", "id": system.id, "fmt": "tar"}
        )
        names = _tar_names(content)
        assert any(archive_book.filename in n for n in names)


# ---------------------------------------------------------------------------
# ZIP — map_folder scope
# ---------------------------------------------------------------------------


class TestDownloadMapFolderZip:
    def test_contains_map_file(self, client, admin_headers, map_entry):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "map_folder", "folder": "dungeons"},
        )
        names = _zip_names(content)
        assert any(map_entry.filename in n for n in names)

    def test_subfolder_map_included_in_parent_folder_download(
        self, client, admin_headers, map_subfolder_entry
    ):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "map_folder", "folder": "dungeons"},
        )
        names = _zip_names(content)
        assert any(map_subfolder_entry.filename in n for n in names)

    def test_subfolder_download_excludes_parent_only_maps(
        self, client, admin_headers, map_entry, map_subfolder_entry
    ):
        """Downloading dungeons/boss_room should NOT include the top-level dungeon map."""
        content = _get_archive(
            client,
            admin_headers,
            {"type": "map_folder", "folder": "dungeons/boss_room"},
        )
        names = _zip_names(content)
        assert any(map_subfolder_entry.filename in n for n in names)
        assert map_entry.filename not in names

    def test_content_type_is_zip(self, client, admin_headers, map_entry):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "map_folder", "folder": "dungeons"},
        )
        assert "zip" in resp.headers["content-type"]

    def test_nonexistent_folder_returns_404(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "map_folder", "folder": "does_not_exist"},
        )
        assert resp.status_code == 404

    def test_capitalized_maps_prefix_matched(self):
        """A map indexed under a capitalized "Maps/" collection folder (issue #227)
        is still selected by its folder download."""
        from backend.config import SessionLocal
        from backend.routers.downloads._helpers import _files_for_map_folder

        uid = uuid.uuid4().hex[:6]
        path = _real_file(f"caproom_{uid}.png", b"\x89PNG\r\n")
        make_map(
            filename=os.path.basename(path),
            filepath=path,
            relative_path=f"Maps/Dungeons/{os.path.basename(path)}",
        )
        db = SessionLocal()
        try:
            files, _ = _files_for_map_folder(db, "Dungeons")
        finally:
            db.close()
        assert any(os.path.basename(path) == os.path.basename(fp) for fp, _ in files)


# ---------------------------------------------------------------------------
# ZIP — token_folder scope
# ---------------------------------------------------------------------------


class TestDownloadTokenFolderZip:
    def test_contains_token_file(self, client, admin_headers, token_entry):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "token_folder", "folder": "monsters"},
        )
        names = _zip_names(content)
        assert any(token_entry.filename in n for n in names)

    def test_content_type_is_zip(self, client, admin_headers, token_entry):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "token_folder", "folder": "monsters"},
        )
        assert "zip" in resp.headers["content-type"]

    def test_nonexistent_folder_returns_404(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "token_folder", "folder": "no_such_folder"},
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# ZIP — book_folder scope
# ---------------------------------------------------------------------------


class TestDownloadBookFolderZip:
    def test_contains_book_in_subfolder(
        self, client, admin_headers, adventure_system, subfolder_book_in_folder
    ):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "book_folder", "id": adventure_system.id, "folder": "Curse of Strahd"},
        )
        names = _zip_names(content)
        assert any(subfolder_book_in_folder.filename in n for n in names)

    def test_excludes_book_from_different_subfolder(
        self, client, admin_headers, adventure_system,
        subfolder_book_in_folder, subfolder_book_other_folder
    ):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "book_folder", "id": adventure_system.id, "folder": "Curse of Strahd"},
        )
        names = _zip_names(content)
        assert subfolder_book_other_folder.filename not in names

    def test_works_for_non_adventure_category(
        self, client, admin_headers, adventure_system, core_subfolder_book
    ):
        """book_folder works for any category, not just adventures."""
        content = _get_archive(
            client,
            admin_headers,
            {"type": "book_folder", "id": adventure_system.id, "folder": "monsters"},
        )
        names = _zip_names(content)
        assert any(core_subfolder_book.filename in n for n in names)

    def test_content_type_is_zip(
        self, client, admin_headers, adventure_system, subfolder_book_in_folder
    ):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "book_folder", "id": adventure_system.id, "folder": "Curse of Strahd"},
        )
        assert resp.status_code == 200
        assert "zip" in resp.headers["content-type"]

    def test_content_disposition_includes_folder_name(
        self, client, admin_headers, adventure_system, subfolder_book_in_folder
    ):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "book_folder", "id": adventure_system.id, "folder": "Curse of Strahd"},
        )
        cd = resp.headers["content-disposition"]
        assert "Curse_of_Strahd" in cd

    def test_nonexistent_folder_returns_404(
        self, client, admin_headers, adventure_system
    ):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "book_folder", "id": adventure_system.id, "folder": "no-such-folder"},
        )
        assert resp.status_code == 404

    def test_nonexistent_system_returns_404(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "book_folder", "id": "no-such-system", "folder": "anything"},
        )
        assert resp.status_code == 404

    def test_nested_folder_path_scopes_to_deep_folder(
        self, client, admin_headers, adventure_system, deep_nested_book, core_subfolder_book
    ):
        """A '/'-joined nested folder path matches books 2+ levels deep (issue #189)."""
        content = _get_archive(
            client,
            admin_headers,
            {
                "type": "book_folder",
                "id": adventure_system.id,
                "folder": "monsters/spelljammer",
            },
        )
        names = _zip_names(content)
        assert any(deep_nested_book.filename in n for n in names)
        # The shallower monsters/ sibling must not be pulled in.
        assert core_subfolder_book.filename not in names

    def test_parent_folder_includes_nested_descendants(
        self, client, admin_headers, adventure_system, deep_nested_book, core_subfolder_book
    ):
        """Downloading a parent folder includes books nested beneath it, and their
        archive paths preserve the sub-hierarchy below the requested folder."""
        content = _get_archive(
            client,
            admin_headers,
            {"type": "book_folder", "id": adventure_system.id, "folder": "monsters"},
        )
        names = _zip_names(content)
        assert any(core_subfolder_book.filename in n for n in names)
        # Nested descendant is present and keeps its "spelljammer/" prefix.
        assert any(
            n.endswith(f"spelljammer/{deep_nested_book.filename}") for n in names
        )


# ---------------------------------------------------------------------------
# Format variants — tar, tar.gz, tar.bz2
# ---------------------------------------------------------------------------


class TestDownloadFormats:
    @pytest.mark.parametrize("fmt,mime", [
        ("zip",     "zip"),
        ("tar",     "tar"),
        ("tar.gz",  "gzip"),
        ("tar.bz2", "bzip2"),
    ])
    def test_content_type_per_format(self, client, admin_headers, system, core_book, fmt, mime):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": system.id, "fmt": fmt},
        )
        assert resp.status_code == 200
        assert mime in resp.headers["content-type"]

    @pytest.mark.parametrize("fmt,ext", [
        ("zip",     ".zip"),
        ("tar",     ".tar"),
        ("tar.gz",  ".tar.gz"),
        ("tar.bz2", ".tar.bz2"),
    ])
    def test_content_disposition_extension_per_format(
        self, client, admin_headers, system, core_book, fmt, ext
    ):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": system.id, "fmt": fmt},
        )
        assert ext in resp.headers["content-disposition"]

    def test_tar_contains_expected_file(self, client, admin_headers, system, core_book):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "system", "id": system.id, "fmt": "tar"},
        )
        names = _tar_names(content, mode="r:")
        assert any(core_book.filename in n for n in names)

    def test_tar_gz_contains_expected_file(self, client, admin_headers, system, core_book):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "system", "id": system.id, "fmt": "tar.gz"},
        )
        names = _tar_names(content, mode="r:gz")
        assert any(core_book.filename in n for n in names)

    def test_tar_bz2_contains_expected_file(self, client, admin_headers, system, core_book):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "system", "id": system.id, "fmt": "tar.bz2"},
        )
        names = _tar_names(content, mode="r:bz2")
        assert any(core_book.filename in n for n in names)

    def test_zip_default_when_fmt_omitted(self, client, admin_headers, system, core_book):
        """Omitting fmt should default to ZIP."""
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": system.id},
        )
        assert resp.status_code == 200
        assert "zip" in resp.headers["content-type"]
        # Verify it's actually a valid ZIP
        _zip_names(resp.content)  # would raise if not a zip


# ---------------------------------------------------------------------------
# Explicit content filtering
# ---------------------------------------------------------------------------


class TestDownloadExplicitFilter:
    @pytest.fixture(scope="class")
    @classmethod
    def explicit_system(cls):
        return make_game_system(
            name=f"ExplicitSys-{uuid.uuid4().hex[:6]}",
            is_explicit=True,
        )

    @pytest.fixture(scope="class")
    @classmethod
    def explicit_book(cls, explicit_system):
        uid = uuid.uuid4().hex[:6]
        path = _real_file(f"explicit_{uid}.pdf", b"%PDF-1.4 explicit")
        return make_book(
            system_id=explicit_system.id,
            filename=os.path.basename(path),
            filepath=path,
            relative_path=f"books/core/{os.path.basename(path)}",
            category="core",
            is_explicit=True,
        )

    def test_admin_can_download_explicit_system(
        self, client, admin_headers, explicit_system, explicit_book
    ):
        # admin has allow_explicit=True by default
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "system", "id": explicit_system.id},
        )
        assert resp.status_code == 200

    def test_explicit_token_excluded_for_no_explicit_user(
        self, client, admin_headers
    ):
        """Create a user with allow_explicit=False and verify explicit tokens are absent."""
        from backend.config import SessionLocal
        from backend.models import User
        from backend.auth import hash_password

        uid = uuid.uuid4().hex[:6]
        db = SessionLocal()
        try:
            u = User(
                username=f"noexplicit_{uid}",
                hashed_password=hash_password("pass1234"),
                role="player",
                allow_explicit=False,
            )
            db.add(u)
            db.commit()
        finally:
            db.close()

        login = client.post(
            "/api/auth/login",
            json={"username": f"noexplicit_{uid}", "password": "pass1234"},
        )
        assert login.status_code == 200
        token = login.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Create an explicit token
        tok_uid = uuid.uuid4().hex[:6]
        path = _real_file(f"explicit_tok_{tok_uid}.png", b"\x89PNG")
        make_token(
            filename=os.path.basename(path),
            filepath=path,
            relative_path=f"tokens/nsfw/{os.path.basename(path)}",
            is_explicit=True,
        )

        # A non-explicit user asking for this folder should get 404
        # (no visible files after filtering)
        resp = client.get(
            "/api/downloads/archive",
            headers=headers,
            params={"type": "token_folder", "folder": "nsfw"},
        )
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# type=library_folder — an arbitrary folder taken straight off disk
# ---------------------------------------------------------------------------


@pytest.fixture
def lib_root(tmp_path):
    """A throwaway library root, with both path guards pointed at it.

    ``safe_join`` resolves the caller's folder against ``LIBRARY_PATH`` while
    ``_safe_filepath`` checks each file against the router's ``_LIBRARY_ROOT``;
    the two are separate constants, so both are patched here.
    """
    import backend.routers.downloads as dl_mod
    from backend.services.library_fs import paths as fs_paths

    root = tmp_path / "library"
    (root / "books" / "DnD" / "core" / "deep").mkdir(parents=True)
    (root / "books" / "DnD" / "core" / "rulebook.pdf").write_bytes(b"%PDF-core")
    (root / "books" / "DnD" / "core" / "notes.txt").write_bytes(b"loose, unindexed")
    (root / "books" / "DnD" / "core" / "deep" / "appendix.pdf").write_bytes(b"%PDF-deep")
    (root / "books" / "DnD" / "core" / ".hidden").write_bytes(b"dotfile")
    (root / "books" / "DnD" / "adventures").mkdir()
    (root / "books" / "DnD" / "adventures" / "module.pdf").write_bytes(b"%PDF-mod")

    with patch.object(dl_mod, "_LIBRARY_ROOT", root.resolve()), \
         patch.object(fs_paths, "LIBRARY_PATH", str(root)):
        yield root


class TestLibraryFolderArchive:
    def test_includes_every_file_under_the_folder(self, client, admin_headers, lib_root):
        names = _zip_names(
            _get_archive(
                client,
                admin_headers,
                {"type": "library_folder", "folder": "books/DnD/core"},
            )
        )
        # The loose .txt is the point: it has no DB row, and a record-driven
        # archive would silently drop it.
        assert names == {"rulebook.pdf", "notes.txt", "deep/appendix.pdf"}

    def test_arcnames_are_relative_to_the_requested_folder(
        self, client, admin_headers, lib_root
    ):
        names = _zip_names(
            _get_archive(
                client,
                admin_headers,
                {"type": "library_folder", "folder": "books/DnD"},
            )
        )
        assert names == {
            "core/rulebook.pdf",
            "core/notes.txt",
            "core/deep/appendix.pdf",
            "adventures/module.pdf",
        }

    def test_dotfiles_are_skipped(self, client, admin_headers, lib_root):
        names = _zip_names(
            _get_archive(
                client,
                admin_headers,
                {"type": "library_folder", "folder": "books/DnD/core"},
            )
        )
        assert ".hidden" not in names

    def test_archive_is_named_for_the_folder(self, client, admin_headers, lib_root):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder", "folder": "books/DnD/core"},
        )
        assert resp.status_code == 200
        assert 'filename="core.zip"' in resp.headers["content-disposition"]

    def test_honours_the_format_picker(self, client, admin_headers, lib_root):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "library_folder", "folder": "books/DnD/core", "fmt": "tar.gz"},
        )
        assert _tar_names(content) == {"rulebook.pdf", "notes.txt", "deep/appendix.pdf"}

    def test_file_contents_survive_the_round_trip(self, client, admin_headers, lib_root):
        content = _get_archive(
            client,
            admin_headers,
            {"type": "library_folder", "folder": "books/DnD/core"},
        )
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            assert zf.read("deep/appendix.pdf") == b"%PDF-deep"

    def test_missing_folder_param_returns_400(self, client, admin_headers, lib_root):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder"},
        )
        assert resp.status_code == 400

    def test_nonexistent_folder_returns_404(self, client, admin_headers, lib_root):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder", "folder": "books/Nope"},
        )
        assert resp.status_code == 404

    def test_traversal_outside_the_library_is_refused(self, client, admin_headers, lib_root):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder", "folder": "../../etc"},
        )
        assert resp.status_code == 403

    def test_absolute_path_is_refused(self, client, admin_headers, lib_root):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder", "folder": "/etc"},
        )
        assert resp.status_code == 403

    def test_a_file_is_not_a_folder(self, client, admin_headers, lib_root):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder", "folder": "books/DnD/core/rulebook.pdf"},
        )
        assert resp.status_code == 400

    def test_empty_folder_returns_404(self, client, admin_headers, lib_root):
        (lib_root / "books" / "Empty").mkdir()
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "library_folder", "folder": "books/Empty"},
        )
        assert resp.status_code == 404

    def test_players_are_refused(self, client, player_headers, lib_root):
        # This scope bypasses per-book visibility because it never resolves a
        # book row, so it is admin-only — the same audience as the file manager.
        resp = client.get(
            "/api/downloads/archive",
            headers=player_headers,
            params={"type": "library_folder", "folder": "books/DnD/core"},
        )
        assert resp.status_code == 403

    def test_unauthenticated_rejected(self, client, lib_root):
        resp = client.get(
            "/api/downloads/archive",
            params={"type": "library_folder", "folder": "books/DnD/core"},
        )
        assert resp.status_code in (401, 403)

    def test_too_many_files_is_refused(self, client, admin_headers, lib_root):
        from backend.routers.downloads import _helpers

        big = lib_root / "books" / "Big"
        big.mkdir()
        for i in range(5):
            (big / f"f{i}.pdf").write_bytes(b"x")

        with patch.object(_helpers, "_MAX_FOLDER_FILES", 2):
            resp = client.get(
                "/api/downloads/archive",
                headers=admin_headers,
                params={"type": "library_folder", "folder": "books/Big"},
            )
        assert resp.status_code == 413

    def test_too_many_bytes_is_refused(self, client, admin_headers, lib_root):
        from backend.routers.downloads import _helpers

        with patch.object(_helpers, "_MAX_ARCHIVE_BYTES", 1):
            resp = client.get(
                "/api/downloads/archive",
                headers=admin_headers,
                params={"type": "library_folder", "folder": "books/DnD/core"},
            )
        assert resp.status_code == 413


# ---------------------------------------------------------------------------
# type=tag / tag_type / tag_folder — the tag browser's three levels (issue #401)
# ---------------------------------------------------------------------------


@pytest.fixture
def tagged_set():
    """A tag spanning several collections, plus a tagged map folder.

    Mirrors what the tag browser shows: directly tagged items of mixed types,
    and a folder group whose contents are pulled in whether or not each item
    carries the tag itself.
    """
    from backend.config import SessionLocal
    from backend.models import MapFolder
    from backend.services import tag_service
    from backend.tests.conftest import make_audio

    uid = uuid.uuid4().hex[:6]
    tag = f"Fireball {uid}"

    system = make_game_system(name=f"TagSys-{uid}")
    bpath = _real_file(f"tagged_book_{uid}.pdf", b"%PDF-tagged")
    book = make_book(
        system_id=system.id,
        title=f"Tagged Book {uid}",
        filename=os.path.basename(bpath),
        filepath=bpath,
        relative_path=f"books/core/{os.path.basename(bpath)}",
        category="core",
    )
    mpath = _real_file(f"tagged_map_{uid}.png", b"\x89PNG-tagged")
    mp = make_map(
        filename=os.path.basename(mpath),
        filepath=mpath,
        relative_path=f"maps/spells/{os.path.basename(mpath)}",
    )
    apath = _real_file(f"tagged_audio_{uid}.mp3", b"ID3-tagged")
    audio = make_audio(
        filename=os.path.basename(apath),
        filepath=apath,
        relative_path=f"audio/spells/{os.path.basename(apath)}",
    )
    # In the tagged folder but not itself tagged — it must still be archived.
    fpath = _real_file(f"folder_only_{uid}.png", b"\x89PNG-folder")
    folder_map = make_map(
        filename=os.path.basename(fpath),
        filepath=fpath,
        relative_path=f"maps/spellbook_{uid}/{os.path.basename(fpath)}",
    )

    db = SessionLocal()
    try:
        for rtype, rid in (
            ("book", book.id),
            ("map", mp.id),
            ("audio", audio.id),
            ("system", system.id),  # a tagged system: skipped by design
        ):
            tag_service.add_resource_tags(db, rtype, rid, [tag])
        db.add(MapFolder(path=f"spellbook_{uid}", tags=[tag]))
        db.commit()
    finally:
        db.close()

    return {
        "tag": tag_service.normalize_internal(tag),
        "uid": uid,
        "system": system,
        "book": book,
        "map": mp,
        "audio": audio,
        "folder_map": folder_map,
        "folder_path": f"spellbook_{uid}",
    }


class TestTagArchive:
    def test_groups_every_type_under_its_own_folder(self, client, admin_headers, tagged_set):
        """One top-level folder per resource type, as the browser groups them."""
        names = _zip_names(
            _get_archive(client, admin_headers, {"type": "tag", "tag": tagged_set["tag"]})
        )
        assert f"books/{tagged_set['book'].filename}" in names
        assert f"maps/{tagged_set['map'].filename}" in names
        assert f"audio/{tagged_set['audio'].filename}" in names

    def test_includes_items_from_a_tagged_folder(self, client, admin_headers, tagged_set):
        """A folder tag pulls in its contents, tagged individually or not."""
        names = _zip_names(
            _get_archive(client, admin_headers, {"type": "tag", "tag": tagged_set["tag"]})
        )
        assert f"maps/{tagged_set['folder_map'].filename}" in names

    def test_tagged_system_is_not_expanded(self, client, admin_headers, tagged_set):
        """A tagged system is a shelf, not a file; its books stay out (issue #401).

        The system here holds the tagged book, so the archive must contain that
        one book because it is tagged — not because the system is.
        """
        from backend.config import SessionLocal

        uid = tagged_set["uid"]
        extra = _real_file(f"untagged_in_system_{uid}.pdf", b"%PDF-untagged")
        make_book(
            system_id=tagged_set["system"].id,
            title=f"Untagged {uid}",
            filename=os.path.basename(extra),
            filepath=extra,
            relative_path=f"books/core/{os.path.basename(extra)}",
            category="core",
        )
        db = SessionLocal()
        db.close()

        names = _zip_names(
            _get_archive(client, admin_headers, {"type": "tag", "tag": tagged_set["tag"]})
        )
        assert not any(os.path.basename(extra) in n for n in names)

    def test_unknown_tag_returns_404(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "tag", "tag": "no-such-tag-anywhere"},
        )
        assert resp.status_code == 404

    def test_a_tag_on_nothing_they_can_see_reads_as_one_nobody_uses(
        self, client, player_headers
    ):
        from backend.config import SessionLocal
        from backend.models import BookFolder

        uid = uuid.uuid4().hex[:8]
        hidden = make_book(make_game_system().id, access_level="admin", tags=[f"Hidden{uid}"])
        system = make_game_system(access_level="admin")
        db = SessionLocal()
        try:
            folder = f"{system.id}/core/Secret"
            db.add(BookFolder(path=folder, tags=[f"hidden{uid}"]))
            db.commit()
        finally:
            db.close()
        assert hidden.id
        answers = set()
        for tag in (f"hidden{uid}", f"unused{uid}"):
            for scope in (
                {"type": "tag"},
                {"type": "tag_type", "resource_type": "book"},
                {"type": "tag_folder", "resource_type": "book", "folder": folder},
            ):
                resp = client.get(
                    "/api/downloads/archive",
                    headers=player_headers,
                    params={"tag": tag, **scope},
                )
                answers.add((resp.status_code, resp.text))
        assert len(answers) == 1, answers
        assert answers.pop()[0] == 404

    def test_missing_tag_returns_400(self, client, admin_headers):
        resp = client.get(
            "/api/downloads/archive", headers=admin_headers, params={"type": "tag"}
        )
        assert resp.status_code == 400

    def test_player_can_download_a_tag(self, client, player_headers, tagged_set):
        resp = client.get(
            "/api/downloads/archive",
            headers=player_headers,
            params={"type": "tag", "tag": tagged_set["tag"]},
        )
        assert resp.status_code == 200


class TestTagTypeArchive:
    def test_contains_only_the_requested_type(self, client, admin_headers, tagged_set):
        names = _zip_names(
            _get_archive(
                client,
                admin_headers,
                {"type": "tag_type", "tag": tagged_set["tag"], "resource_type": "map"},
            )
        )
        assert tagged_set["map"].filename in names
        assert tagged_set["book"].filename not in names

    def test_single_type_archive_is_not_nested(self, client, admin_headers, tagged_set):
        """The archive is already that type, so it needs no per-type folder."""
        names = _zip_names(
            _get_archive(
                client,
                admin_headers,
                {"type": "tag_type", "tag": tagged_set["tag"], "resource_type": "book"},
            )
        )
        assert names == {tagged_set["book"].filename}

    def test_missing_resource_type_returns_400(self, client, admin_headers, tagged_set):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={"type": "tag_type", "tag": tagged_set["tag"]},
        )
        assert resp.status_code == 400

    def test_system_is_not_a_downloadable_tag_type(self, client, admin_headers, tagged_set):
        """`system` is deliberately absent from the tag archive types."""
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={
                "type": "tag_type",
                "tag": tagged_set["tag"],
                "resource_type": "system",
            },
        )
        assert resp.status_code == 400


class TestTagFolderArchive:
    def test_contains_the_folders_items(self, client, admin_headers, tagged_set):
        names = _zip_names(
            _get_archive(
                client,
                admin_headers,
                {
                    "type": "tag_folder",
                    "tag": tagged_set["tag"],
                    "resource_type": "map",
                    "folder": tagged_set["folder_path"],
                },
            )
        )
        assert names == {tagged_set["folder_map"].filename}

    def test_unknown_folder_returns_404(self, client, admin_headers, tagged_set):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={
                "type": "tag_folder",
                "tag": tagged_set["tag"],
                "resource_type": "map",
                "folder": "not-a-tagged-folder",
            },
        )
        assert resp.status_code == 404

    def test_missing_folder_returns_400(self, client, admin_headers, tagged_set):
        resp = client.get(
            "/api/downloads/archive",
            headers=admin_headers,
            params={
                "type": "tag_folder",
                "tag": tagged_set["tag"],
                "resource_type": "map",
            },
        )
        assert resp.status_code == 400


class TestTagArchiveAccessControl:
    """A tag archive must not become a way around per-book access levels.

    The tags *browser* enriches items for display without consulting access
    grants, so the archive builders deliberately re-resolve the rows and run
    them through ``visible_books`` rather than trusting that list (issue #258).
    """

    def test_restricted_book_is_excluded_for_a_player(self, client, player_headers):
        from backend.config import SessionLocal
        from backend.models import Book
        from backend.services import tag_service

        uid = uuid.uuid4().hex[:6]
        tag = f"Restricted {uid}"
        system = make_game_system(name=f"AclSys-{uid}")
        open_path = _real_file(f"acl_open_{uid}.pdf", b"%PDF-open")
        open_book = make_book(
            system_id=system.id,
            title=f"Open {uid}",
            filename=os.path.basename(open_path),
            filepath=open_path,
            relative_path=f"books/core/{os.path.basename(open_path)}",
            category="core",
        )
        secret_path = _real_file(f"acl_secret_{uid}.pdf", b"%PDF-secret")
        secret_book = make_book(
            system_id=system.id,
            title=f"Secret {uid}",
            filename=os.path.basename(secret_path),
            filepath=secret_path,
            relative_path=f"books/core/{os.path.basename(secret_path)}",
            category="core",
        )

        db = SessionLocal()
        try:
            db.query(Book).filter(Book.id == secret_book.id).update(
                {"access_level": "admin"}
            )
            for rid in (open_book.id, secret_book.id):
                tag_service.add_resource_tags(db, "book", rid, [tag])
            db.commit()
        finally:
            db.close()

        key = tag_service.normalize_internal(tag)
        names = _zip_names(
            _get_archive(client, player_headers, {"type": "tag", "tag": key})
        )
        assert f"books/{open_book.filename}" in names
        assert secret_book.filename not in " ".join(names), (
            "an admin-only book must not ride out inside a tag archive"
        )


# ---------------------------------------------------------------------------
# Archives stream as they are written, and every scope has a size limit
# ---------------------------------------------------------------------------


_BIG = 8 * 1024 * 1024


@pytest.fixture
def big_files(tmp_path):
    files = []
    for i in range(3):
        path = tmp_path / f"big_{i}.pdf"
        with open(path, "wb") as f:
            f.truncate(_BIG)
        files.append((str(path), path.name))
    return files


class TestArchiveStreaming:
    @pytest.mark.parametrize("fmt", ["zip", "tar", "tar.gz"])
    def test_memory_stays_below_one_file(self, big_files, fmt):
        import tracemalloc

        from backend.routers.downloads import _helpers

        body = (
            _helpers._stream_zip(big_files)
            if fmt == "zip"
            else _helpers._stream_tar(big_files, "w|gz" if fmt == "tar.gz" else "w|")
        )
        tracemalloc.start()
        try:
            first = next(body)
            after_first, _ = tracemalloc.get_traced_memory()
            sent = len(first) + sum(len(chunk) for chunk in body)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()

        # Building the archive up front held all three files (24 MB) by the
        # first chunk; streamed, it never holds even one.
        assert after_first < _BIG
        assert peak < _BIG
        assert sent > 0

    def test_streamed_zip_is_complete(self, big_files):
        from backend.routers.downloads import _helpers

        data = b"".join(_helpers._stream_zip(big_files))
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            assert zf.testzip() is None
            assert {i.filename: i.file_size for i in zf.infolist()} == {
                name: _BIG for _, name in big_files
            }

    def test_writer_stops_when_the_reader_goes(self, big_files):
        import threading
        import time

        from backend.routers.downloads import _helpers

        body = _helpers._stream_tar(big_files, "w|")
        next(body)
        body.close()

        deadline = time.monotonic() + 5
        while any(t.name == "archive-writer" for t in threading.enumerate()):
            assert time.monotonic() < deadline, "archive writer kept running"
            time.sleep(0.05)

    def test_writer_error_reaches_the_reader(self, tmp_path):
        from backend.routers.downloads import _helpers

        body = _helpers._stream_zip([(str(tmp_path / "missing.pdf"), "missing.pdf")])
        with pytest.raises(FileNotFoundError):
            b"".join(body)


class TestArchiveSizeLimit:
    def test_system_over_the_limit_is_refused(
        self, client, player_headers, system, core_book
    ):
        from backend.routers.downloads import _helpers

        with patch.object(_helpers, "_MAX_ARCHIVE_BYTES", 1):
            resp = client.get(
                "/api/downloads/archive",
                headers=player_headers,
                params={"type": "system", "id": system.id},
            )
        assert resp.status_code == 413
        assert "too large" in resp.json()["detail"]

    def test_media_folder_over_the_limit_is_refused(
        self, client, player_headers, map_entry
    ):
        from backend.routers.downloads import _helpers

        with patch.object(_helpers, "_MAX_ARCHIVE_BYTES", 1):
            resp = client.get(
                "/api/downloads/archive",
                headers=player_headers,
                params={"type": "map_folder", "folder": "dungeons"},
            )
        assert resp.status_code == 413

    def test_unreadable_file_does_not_count(self, tmp_path):
        from backend.routers.downloads import _helpers

        # A file that vanished since the query is skipped, not a crash; the
        # writer reports it if it is still missing when its turn comes.
        _helpers._check_archive_size([(str(tmp_path / "gone.pdf"), "gone.pdf")])

    def test_under_the_limit_downloads(self, client, player_headers, system, core_book):
        resp = client.get(
            "/api/downloads/archive",
            headers=player_headers,
            params={"type": "system", "id": system.id},
        )
        assert resp.status_code == 200

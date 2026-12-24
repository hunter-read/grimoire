"""Tests for settings API and maintenance/cleanup endpoint."""
import uuid
from typing import Optional
from unittest.mock import patch

import pytest

from backend.tests.conftest import (
    live_scan_status,
    make_audio,
    make_book,
    make_campaign,
    make_game_system,
    make_map,
    make_token,
)
from backend.config import SessionLocal
from backend.models import AppSetting, Bookmark, GameSystem

# What cleanup removes is tested here with the unmounted-library guard out of the
# way; the guard itself is covered in test_cleanup_guard.py.
pytestmark = pytest.mark.usefixtures("library_mounted")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _set_setting(key: str, value: str) -> None:
    db = SessionLocal()
    row = db.query(AppSetting).filter_by(key=key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))
    db.commit()
    db.close()


def _get_setting(key: str) -> Optional[str]:
    db = SessionLocal()
    row = db.query(AppSetting).filter_by(key=key).first()
    db.close()
    return row.value if row else None


# ---------------------------------------------------------------------------
# GET /api/settings — authentication
# ---------------------------------------------------------------------------


class TestGetSettingsAuth:
    def test_unauthenticated_rejected(self, client):
        assert client.get("/api/settings").status_code == 401

    def test_player_forbidden(self, client, player_headers):
        assert client.get("/api/settings", headers=player_headers).status_code == 403

    def test_gm_forbidden(self, client, gm_headers):
        assert client.get("/api/settings", headers=gm_headers).status_code == 403

    def test_admin_allowed(self, client, admin_headers):
        assert client.get("/api/settings", headers=admin_headers).status_code == 200


# ---------------------------------------------------------------------------
# GET /api/settings — response shape
# ---------------------------------------------------------------------------


class TestGetSettingsShape:
    def test_rescan_schedule_fields_present(self, client, admin_headers):
        data = client.get("/api/settings", headers=admin_headers).json()
        assert "rescan_schedule_enabled" in data
        assert "rescan_schedule_interval" in data
        assert "rescan_schedule_hour" in data
        assert "rescan_schedule_minute" in data
        assert "rescan_schedule_weekday" in data

    def test_cleanup_on_rescan_field_present(self, client, admin_headers):
        data = client.get("/api/settings", headers=admin_headers).json()
        assert "cleanup_on_rescan" in data

    def test_cleanup_on_rescan_is_bool(self, client, admin_headers):
        data = client.get("/api/settings", headers=admin_headers).json()
        assert isinstance(data["cleanup_on_rescan"], bool)

    def test_cleanup_on_rescan_defaults_false(self, client, admin_headers):
        data = client.get("/api/settings", headers=admin_headers).json()
        assert data["cleanup_on_rescan"] is False


# ---------------------------------------------------------------------------
# PATCH /api/settings — cleanup_on_rescan
# ---------------------------------------------------------------------------


class TestPatchCleanupOnRescan:
    def test_enable_cleanup_on_rescan(self, client, admin_headers):
        resp = client.patch(
            "/api/settings",
            json={"cleanup_on_rescan": True},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["cleanup_on_rescan"] is True

    def test_disable_cleanup_on_rescan(self, client, admin_headers):
        client.patch(
            "/api/settings",
            json={"cleanup_on_rescan": True},
            headers=admin_headers,
        )
        resp = client.patch(
            "/api/settings",
            json={"cleanup_on_rescan": False},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["cleanup_on_rescan"] is False

    def test_persisted_to_db(self, client, admin_headers):
        client.patch(
            "/api/settings",
            json={"cleanup_on_rescan": True},
            headers=admin_headers,
        )
        assert _get_setting("cleanup_on_rescan") == "true"
        client.patch(
            "/api/settings",
            json={"cleanup_on_rescan": False},
            headers=admin_headers,
        )
        assert _get_setting("cleanup_on_rescan") == "false"

    def test_other_fields_unaffected(self, client, admin_headers):
        before = client.get("/api/settings", headers=admin_headers).json()
        client.patch(
            "/api/settings",
            json={"cleanup_on_rescan": True},
            headers=admin_headers,
        )
        after = client.get("/api/settings", headers=admin_headers).json()
        for key in ("rescan_schedule_interval", "rescan_schedule_hour", "rescan_schedule_minute"):
            assert before[key] == after[key]

    def test_unauthenticated_rejected(self, client):
        assert (
            client.patch("/api/settings", json={"cleanup_on_rescan": True}).status_code == 401
        )


# ---------------------------------------------------------------------------
# Scheduler applies cleanup_fn when cleanup_on_rescan is enabled
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("schedules_here")
class TestSchedulerApplyCleanup:
    def test_cleanup_fn_passed_when_enabled(self, client, admin_headers):
        with patch("backend.scheduler.start") as mock_start:
            client.patch(
                "/api/settings",
                json={
                    "rescan_schedule_enabled": True,
                    "rescan_schedule_interval": "daily",
                    "cleanup_on_rescan": True,
                },
                headers=admin_headers,
            )
            assert mock_start.called
            _, _, cleanup_fn = (
                mock_start.call_args.args[0],
                mock_start.call_args.args[4],
                mock_start.call_args.args[5]
                if len(mock_start.call_args.args) > 5
                else mock_start.call_args.kwargs.get("cleanup_fn"),
            )
            assert cleanup_fn is not None

    def test_cleanup_fn_none_when_disabled(self, client, admin_headers):
        with patch("backend.scheduler.start") as mock_start:
            client.patch(
                "/api/settings",
                json={
                    "rescan_schedule_enabled": True,
                    "rescan_schedule_interval": "daily",
                    "cleanup_on_rescan": False,
                },
                headers=admin_headers,
            )
            assert mock_start.called
            call_args = mock_start.call_args
            cleanup_fn = (
                call_args.args[5]
                if len(call_args.args) > 5
                else call_args.kwargs.get("cleanup_fn")
            )
            assert cleanup_fn is None


# ---------------------------------------------------------------------------
# POST /api/maintenance/cleanup-missing — authentication
# ---------------------------------------------------------------------------


class TestCleanupMissingAuth:
    def test_unauthenticated_rejected(self, client):
        assert client.post("/api/maintenance/cleanup-missing").status_code == 401

    def test_player_forbidden(self, client, player_headers):
        assert (
            client.post("/api/maintenance/cleanup-missing", headers=player_headers).status_code
            == 403
        )

    def test_gm_forbidden(self, client, gm_headers):
        assert (
            client.post("/api/maintenance/cleanup-missing", headers=gm_headers).status_code == 403
        )

    def test_admin_allowed(self, client, admin_headers):
        assert (
            client.post("/api/maintenance/cleanup-missing", headers=admin_headers).status_code
            == 200
        )


# ---------------------------------------------------------------------------
# POST /api/maintenance/cleanup-missing — response shape
# ---------------------------------------------------------------------------


class TestCleanupMissingShape:
    def test_removed_key_present(self, client, admin_headers):
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert "removed" in data

    def test_removed_has_books_maps_tokens(self, client, admin_headers):
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert "books" in data["removed"]
        assert "maps" in data["removed"]
        assert "tokens" in data["removed"]
        assert "audio" in data["removed"]
        assert "systems" in data["removed"]

    def test_removed_counts_are_ints(self, client, admin_headers):
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert isinstance(data["removed"]["books"], int)
        assert isinstance(data["removed"]["maps"], int)
        assert isinstance(data["removed"]["tokens"], int)
        assert isinstance(data["removed"]["audio"], int)
        assert isinstance(data["removed"]["systems"], int)


# ---------------------------------------------------------------------------
# POST /api/maintenance/cleanup-missing — removes missing records
# ---------------------------------------------------------------------------


class TestCleanupMissingBehavior:
    def test_removes_book_with_missing_file(self, client, admin_headers):
        sys = make_game_system()
        book = make_book(
            system_id=sys.id,
            filepath="/tmp/nonexistent-book-" + uuid.uuid4().hex + ".pdf",
        )
        book_id = book.id
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert data["removed"]["books"] >= 1
        resp = client.get(f"/api/books/{book_id}", headers=admin_headers)
        assert resp.status_code == 404

    def test_keeps_book_with_existing_file(self, client, admin_headers, tmp_path):
        pdf = tmp_path / "real.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        sys = make_game_system()
        book = make_book(system_id=sys.id, filepath=str(pdf))
        book_id = book.id
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)
        resp = client.get(f"/api/books/{book_id}", headers=admin_headers)
        assert resp.status_code == 200

    def test_removes_map_with_missing_file(self, client, admin_headers):
        m = make_map(filepath="/tmp/nonexistent-map-" + uuid.uuid4().hex + ".png")
        map_id = m.id
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert data["removed"]["maps"] >= 1
        resp = client.get(f"/api/maps/{map_id}", headers=admin_headers)
        assert resp.status_code == 404

    def test_removes_token_with_missing_file(self, client, admin_headers):
        t = make_token(filepath="/tmp/nonexistent-token-" + uuid.uuid4().hex + ".png")
        token_id = t.id
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert data["removed"]["tokens"] >= 1
        resp = client.get(f"/api/tokens/{token_id}", headers=admin_headers)
        assert resp.status_code == 404

    def test_removes_audio_with_missing_file(self, client, admin_headers):
        a = make_audio(filepath="/tmp/nonexistent-audio-" + uuid.uuid4().hex + ".mp3")
        audio_id = a.id
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert data["removed"]["audio"] >= 1
        resp = client.get(f"/api/audio/{audio_id}", headers=admin_headers)
        assert resp.status_code == 404

    def test_keeps_audio_with_existing_file(self, client, admin_headers, tmp_path):
        mp3 = tmp_path / "real.mp3"
        mp3.write_bytes(b"ID3")
        a = make_audio(filepath=str(mp3))
        audio_id = a.id
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)
        resp = client.get(f"/api/audio/{audio_id}", headers=admin_headers)
        assert resp.status_code == 200

    def test_nothing_removed_when_all_present(self, client, admin_headers, tmp_path):
        pdf = tmp_path / "exists.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        sys = make_game_system()
        make_book(system_id=sys.id, filepath=str(pdf))
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert data["removed"]["books"] == 0
        assert data["removed"]["maps"] == 0
        assert data["removed"]["tokens"] == 0
        assert data["removed"]["audio"] == 0

    def test_removes_bookmarks_with_missing_book(self, client, admin_headers, admin_id):
        sys = make_game_system()
        book = make_book(
            system_id=sys.id,
            filepath="/tmp/nonexistent-bm-book-" + uuid.uuid4().hex + ".pdf",
        )
        db = SessionLocal()
        bm = Bookmark(user_id=admin_id, book_id=book.id, page_number=1, label="test")
        db.add(bm)
        db.commit()
        bm_id = bm.id
        db.close()

        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(Bookmark).filter_by(id=bm_id).first() is None
        db.close()

    def test_returns_409_when_scan_running(self, client, admin_headers):
        with patch(
            "backend.services.library_scan.runner.get_status",
            return_value=live_scan_status(),
        ):
            resp = client.post("/api/maintenance/cleanup-missing", headers=admin_headers)
        assert resp.status_code == 409

    def test_proceeds_when_scan_not_running(self, client, admin_headers):
        with patch(
            "backend.services.library_scan.runner.get_status",
            return_value={"running": False},
        ):
            resp = client.post("/api/maintenance/cleanup-missing", headers=admin_headers)
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# POST /api/maintenance/cleanup-missing — prunes orphaned game systems
# ---------------------------------------------------------------------------


class TestCleanupOrphanedSystems:
    def test_removes_system_left_with_no_books(self, client, admin_headers):
        # A system whose only book's file is gone: the book is removed, then the
        # now-empty system is pruned so it stops showing in the campaign picker.
        sys = make_game_system()
        sys_id = sys.id
        make_book(
            system_id=sys_id,
            filepath="/tmp/orphan-sys-book-" + uuid.uuid4().hex + ".pdf",
        )
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()
        assert data["removed"]["systems"] >= 1

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=sys_id).first() is None
        db.close()

    def test_keeps_system_with_remaining_book(self, client, admin_headers, tmp_path):
        pdf = tmp_path / "keep.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        sys = make_game_system()
        sys_id = sys.id
        make_book(system_id=sys_id, filepath=str(pdf))
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=sys_id).first() is not None
        db.close()

    def test_keeps_empty_system_referenced_by_campaign(
        self, client, admin_headers, admin_id
    ):
        # An empty system still linked to a campaign is kept so the campaign's
        # system_id foreign key doesn't dangle.
        sys = make_game_system()
        sys_id = sys.id
        make_campaign(owner_id=admin_id, system_id=sys_id)
        data = client.post("/api/maintenance/cleanup-missing", headers=admin_headers).json()

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=sys_id).first() is not None
        db.close()
        # It was skipped, not counted as removed.
        assert isinstance(data["removed"]["systems"], int)

    def test_book_backed_system_not_pruned_leaves_it_visible(
        self, client, admin_headers, tmp_path
    ):
        # Regression guard: a healthy system with a present book stays listed.
        pdf = tmp_path / "present.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        sys = make_game_system()
        sys_id = sys.id
        make_book(system_id=sys_id, filepath=str(pdf))
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)
        listed = client.get("/api/systems", headers=admin_headers).json()
        assert any(s["id"] == sys_id for s in listed)


# ---------------------------------------------------------------------------
# POST /api/maintenance/cleanup-missing — system containers (issue #309)
# ---------------------------------------------------------------------------


class TestCleanupSystemContainers:
    """A container holds no books itself, so the plain "no books" orphan test
    used to prune it — cascading through ``children`` and deleting the editions
    and their books along with it."""

    def _tree(self, tmp_path, kind="parent"):
        """A container with two book-backed edition children. Returns ids."""
        uid = uuid.uuid4().hex
        first_pdf = tmp_path / f"edition-a-{uid}.pdf"
        second_pdf = tmp_path / f"edition-b-{uid}.pdf"
        first_pdf.write_bytes(b"%PDF-1.4")
        second_pdf.write_bytes(b"%PDF-1.4")
        container = make_game_system(container_kind=kind)
        first = make_game_system(parent_id=container.id)
        second = make_game_system(parent_id=container.id)
        make_book(system_id=first.id, filepath=str(first_pdf))
        make_book(system_id=second.id, filepath=str(second_pdf))
        return container.id, first.id, second.id

    def test_keeps_parent_container_with_book_backed_editions(
        self, client, admin_headers, tmp_path
    ):
        container_id, first_id, second_id = self._tree(tmp_path)
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=container_id).first() is not None
        assert db.query(GameSystem).filter_by(id=first_id).first() is not None
        assert db.query(GameSystem).filter_by(id=second_id).first() is not None
        db.close()

    def test_keeps_one_page_container_with_surviving_children(
        self, client, admin_headers, tmp_path
    ):
        container_id, first_id, _ = self._tree(tmp_path, kind="one-page")
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=container_id).first() is not None
        assert db.query(GameSystem).filter_by(id=first_id).first() is not None
        db.close()

    # Protection keys off surviving children, not container_kind, so the newer
    # kinds are covered by construction (issue #301) — pinned here so a future
    # kind-specific shortcut in the pruner can't quietly regress them.
    def _assert_tree_survives(self, client, admin_headers, tmp_path, kind):
        container_id, first_id, second_id = self._tree(tmp_path, kind=kind)
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=container_id).first() is not None
        assert db.query(GameSystem).filter_by(id=first_id).first() is not None
        assert db.query(GameSystem).filter_by(id=second_id).first() is not None
        db.close()

    def test_keeps_family_container_with_surviving_children(
        self, client, admin_headers, tmp_path
    ):
        self._assert_tree_survives(client, admin_headers, tmp_path, "family")

    def test_keeps_publisher_container_with_surviving_children(
        self, client, admin_headers, tmp_path
    ):
        self._assert_tree_survives(client, admin_headers, tmp_path, "publisher")

    def test_keeps_a_nested_container_tree(self, client, admin_headers, tmp_path):
        """A family holding a parent-system container (issue #301).

        Neither shelf owns a book, so both depend on the deepest-first walk
        seeing a surviving descendant two levels down.
        """
        uid = uuid.uuid4().hex
        pdf = tmp_path / f"nested-{uid}.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        family = make_game_system(container_kind="family")
        inner = make_game_system(container_kind="parent", parent_id=family.id)
        edition = make_game_system(parent_id=inner.id)
        make_book(system_id=edition.id, filepath=str(pdf))
        family_id, inner_id, edition_id = family.id, inner.id, edition.id

        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=family_id).first() is not None
        assert db.query(GameSystem).filter_by(id=inner_id).first() is not None
        assert db.query(GameSystem).filter_by(id=edition_id).first() is not None
        db.close()

    def test_prunes_a_nested_container_tree_once_fully_empty(
        self, client, admin_headers, tmp_path
    ):
        """The flip side: nothing survives, so the whole tree goes in one pass."""
        missing = tmp_path / "gone.pdf"  # never created
        family = make_game_system(container_kind="family")
        inner = make_game_system(container_kind="parent", parent_id=family.id)
        edition = make_game_system(parent_id=inner.id)
        make_book(system_id=edition.id, filepath=str(missing))
        family_id, inner_id, edition_id = family.id, inner.id, edition.id

        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=edition_id).first() is None
        assert db.query(GameSystem).filter_by(id=inner_id).first() is None
        assert db.query(GameSystem).filter_by(id=family_id).first() is None
        db.close()

    def test_keeps_editions_books_intact(self, client, admin_headers, tmp_path):
        # The cascade was the damaging part: books under the editions survive.
        _, first_id, _ = self._tree(tmp_path)
        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        from backend.models import Book

        assert db.query(Book).filter_by(game_system_id=first_id).count() == 1
        db.close()

    def test_keeps_container_when_one_edition_is_emptied(
        self, client, admin_headers, tmp_path
    ):
        # One edition's files vanish, the other's remain: the emptied edition is
        # pruned but the container and its surviving sibling stay.
        pdf = tmp_path / "kept.pdf"
        pdf.write_bytes(b"%PDF-1.4")
        container = make_game_system(container_kind="parent")
        kept = make_game_system(parent_id=container.id)
        gone = make_game_system(parent_id=container.id)
        make_book(system_id=kept.id, filepath=str(pdf))
        make_book(
            system_id=gone.id,
            filepath="/tmp/nonexistent-edition-" + uuid.uuid4().hex + ".pdf",
        )
        container_id, kept_id, gone_id = container.id, kept.id, gone.id

        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=container_id).first() is not None
        assert db.query(GameSystem).filter_by(id=kept_id).first() is not None
        assert db.query(GameSystem).filter_by(id=gone_id).first() is None
        db.close()

    def test_prunes_container_when_all_editions_are_emptied(
        self, client, admin_headers
    ):
        # Deepest-first ordering means the container is collected in the same
        # pass once its last child goes.
        container = make_game_system(container_kind="parent")
        child = make_game_system(parent_id=container.id)
        make_book(
            system_id=child.id,
            filepath="/tmp/nonexistent-all-gone-" + uuid.uuid4().hex + ".pdf",
        )
        container_id, child_id = container.id, child.id

        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=child_id).first() is None
        assert db.query(GameSystem).filter_by(id=container_id).first() is None
        db.close()

    def test_keeps_container_whose_edition_is_campaign_referenced(
        self, client, admin_headers, admin_id
    ):
        # The child survives on a campaign reference, so the container must too.
        container = make_game_system(container_kind="parent")
        child = make_game_system(parent_id=container.id)
        make_campaign(owner_id=admin_id, system_id=child.id)
        container_id, child_id = container.id, child.id

        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=child_id).first() is not None
        assert db.query(GameSystem).filter_by(id=container_id).first() is not None
        db.close()

    def test_prunes_childless_empty_container(self, client, admin_headers):
        # A container with nothing under it is a genuine orphan.
        container = make_game_system(container_kind="parent")
        container_id = container.id

        client.post("/api/maintenance/cleanup-missing", headers=admin_headers)

        db = SessionLocal()
        assert db.query(GameSystem).filter_by(id=container_id).first() is None
        db.close()

    def test_survives_parent_id_cycle(self, client, admin_headers):
        # A corrupt parent_id cycle must not hang the depth walk.
        a = make_game_system(container_kind="parent")
        b = make_game_system(parent_id=a.id)
        db = SessionLocal()
        db.query(GameSystem).filter_by(id=a.id).update({"parent_id": b.id})
        db.commit()
        db.close()

        resp = client.post("/api/maintenance/cleanup-missing", headers=admin_headers)
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# run_cleanup_sync — scheduler callable
# ---------------------------------------------------------------------------


class TestRunCleanupSync:
    def test_callable_without_http_context(self):
        from backend.services.library_cleanup import run_cleanup_sync

        run_cleanup_sync()  # must not raise

    def test_removes_missing_records(self, tmp_path):
        from backend.services.library_cleanup import run_cleanup_sync

        sys = make_game_system()
        missing_book = make_book(
            system_id=sys.id,
            filepath="/tmp/sync-missing-" + uuid.uuid4().hex + ".pdf",
        )
        book_id = missing_book.id

        run_cleanup_sync()

        db = SessionLocal()
        from backend.models import Book

        assert db.query(Book).filter_by(id=book_id).first() is None
        db.close()


# ---------------------------------------------------------------------------
# PATCH /api/settings — broad field coverage + UI settings + API key
# ---------------------------------------------------------------------------


class TestSettingsBroadPatch:
    def test_patch_many_fields_persists_and_clamps(self, client, admin_headers):
        changes = {
            "rescan_schedule_enabled": True,
            "rescan_schedule_interval": "weekly",
            "rescan_schedule_hour": 99,  # clamped to 23
            "rescan_schedule_minute": 200,  # clamped to 59
            "rescan_schedule_weekday": 9,  # clamped to 6
            "hide_maps": True,
            "hide_tokens": True,
            "hide_audio": True,
            "hide_campaigns": True,
            "show_stat_systems": False,
            "show_stat_books": True,
            "show_stat_audio": True,
            "campaign_uploads_disabled": True,
            "campaign_upload_max_file_mb": -5,  # clamped to 0
            "campaign_upload_max_total_mb": 50,
            "custom_login_message_enabled": True,
            "custom_login_message": "Welcome adventurers",
        }
        # These are app-wide (uploads off, maps and campaigns hidden), so put
        # them back afterwards: any test that runs later would otherwise inherit
        # them, which under pytest-xdist means whichever file shares a worker.
        # Some (campaign uploads) are reported only by /ui.
        before = {
            **client.get("/api/settings/ui", headers=admin_headers).json(),
            **client.get("/api/settings", headers=admin_headers).json(),
        }
        resp = client.patch("/api/settings", json=changes, headers=admin_headers)
        try:
            assert resp.status_code == 200
            body = resp.json()
            assert body["rescan_schedule_hour"] == 23
            assert body["rescan_schedule_minute"] == 59
            assert body["rescan_schedule_weekday"] == 6
            assert body["hide_audio"] is True
            assert body["show_stat_audio"] is True
            # Campaign upload limits surface on the /ui endpoint (clamped to >= 0).
            ui = client.get("/api/settings/ui", headers=admin_headers).json()
            assert ui["campaign_upload_max_file_mb"] == 0
            assert ui["campaign_upload_max_total_mb"] == 50
            # The audio stat toggle also reaches the UI-settings endpoint that the
            # sidebar reads. Default is off; we just set it on.
            assert ui["show_stat_audio"] is True
        finally:
            client.patch(
                "/api/settings",
                json={k: before[k] for k in changes if k in before},
                headers=admin_headers,
            )

    def test_invalid_interval_rejected(self, client, admin_headers):
        resp = client.patch(
            "/api/settings",
            json={"rescan_schedule_interval": "fortnightly"},
            headers=admin_headers,
        )
        assert resp.status_code == 400

    def test_player_cannot_patch(self, client, player_headers):
        resp = client.patch(
            "/api/settings", json={"hide_audio": True}, headers=player_headers
        )
        assert resp.status_code == 403


class TestUiSettings:
    def test_ui_settings_shape(self, client, admin_headers):
        client.patch("/api/settings", json={"hide_audio": True}, headers=admin_headers)
        body = client.get("/api/settings/ui", headers=admin_headers).json()
        for key in (
            "hide_maps",
            "hide_tokens",
            "hide_audio",
            "hide_campaigns",
            "hide_armies",
            "hide_leagues",
            "campaign_upload_max_file_mb",
            "guest_access_enabled",
        ):
            assert key in body
        assert body["hide_audio"] is True

    def test_the_settings_page_shows_the_upload_rules_in_force(self, client, admin_headers):
        rules = {
            "campaign_uploads_disabled": True,
            "campaign_upload_max_file_mb": 7,
            "campaign_upload_max_total_mb": 70,
        }
        try:
            saved = client.patch("/api/settings", json=rules, headers=admin_headers).json()
            shown = client.get("/api/settings", headers=admin_headers).json()
            ui = client.get("/api/settings/ui", headers=admin_headers).json()
            for body in (saved, shown, ui):
                assert {key: body[key] for key in rules} == rules
        finally:
            client.patch(
                "/api/settings",
                json={
                    "campaign_uploads_disabled": False,
                    "campaign_upload_max_file_mb": 0,
                    "campaign_upload_max_total_mb": 0,
                },
                headers=admin_headers,
            )

    def test_library_and_armory_can_each_be_hidden(self, client, admin_headers):
        body = client.get("/api/settings/ui", headers=admin_headers).json()
        assert (body["hide_library"], body["hide_armory"]) == (False, False)
        try:
            resp = client.patch("/api/settings", json={"hide_library": True}, headers=admin_headers)
            assert resp.status_code == 200
            assert resp.json()["hide_library"] is True
            body = client.get("/api/settings/ui", headers=admin_headers).json()
            assert (body["hide_library"], body["hide_armory"]) == (True, False)
        finally:
            client.patch("/api/settings", json={"hide_library": False}, headers=admin_headers)

    def test_ui_settings_available_to_player(self, client, player_headers):
        assert client.get("/api/settings/ui", headers=player_headers).status_code == 200

    def test_ui_settings_requires_auth(self, client):
        assert client.get("/api/settings/ui").status_code == 401


class TestLegacyStatsApiKeyRemoved:
    """The single plaintext stats key gave way to /api/api-keys (issue #489)."""

    def test_settings_no_longer_expose_a_key(self, client, admin_headers):
        body = client.get("/api/settings", headers=admin_headers).json()
        assert "stats_api_key" not in body

    def test_patch_cannot_set_a_key(self, client, admin_headers):
        resp = client.patch(
            "/api/settings", json={"stats_api_key": "chosen"}, headers=admin_headers
        )
        assert resp.status_code == 200
        assert "stats_api_key" not in resp.json()
        assert client.get("/api/stats", headers={"X-API-Key": "chosen"}).status_code == 401

    def test_old_endpoints_are_gone(self, client, admin_headers):
        gen = client.post("/api/settings/api-key/generate", headers=admin_headers)
        assert gen.status_code in (404, 405)
        rev = client.delete("/api/settings/api-key", headers=admin_headers)
        assert rev.status_code in (404, 405)


# ---------------------------------------------------------------------------
# disable_folder_category_inference (issue #190)
# ---------------------------------------------------------------------------


class TestDisableFolderCategoryInference:
    def test_default_false(self, client, admin_headers):
        data = client.get("/api/settings", headers=admin_headers).json()
        assert data["disable_folder_category_inference"] is False
        assert data["disable_folder_category_inference_env_locked"] is False

    def test_patch_enables_and_persists(self, client, admin_headers):
        resp = client.patch(
            "/api/settings",
            json={"disable_folder_category_inference": True},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["disable_folder_category_inference"] is True
        assert _get_setting("disable_folder_category_inference") == "true"
        # Reset so we don't bleed state into other tests.
        client.patch(
            "/api/settings",
            json={"disable_folder_category_inference": False},
            headers=admin_headers,
        )

    def test_env_lock_blocks_patch_and_reports_locked(self, client, admin_headers, monkeypatch):
        import backend.services.app_settings as helpers

        monkeypatch.setattr(helpers, "DISABLE_FOLDER_CATEGORY_INFERENCE_ENV", True)

        resp = client.patch(
            "/api/settings",
            json={"disable_folder_category_inference": False},
            headers=admin_headers,
        )
        assert resp.status_code == 400
        assert "DISABLE_FOLDER_CATEGORY_INFERENCE" in resp.json()["detail"]

        body = client.get("/api/settings", headers=admin_headers).json()
        assert body["disable_folder_category_inference_env_locked"] is True
        assert body["disable_folder_category_inference"] is True

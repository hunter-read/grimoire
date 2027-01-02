"""Tests for map and map folder endpoints."""
import hashlib
import uuid

import pytest
from backend.tests.conftest import make_map
from backend.config import SessionLocal
from backend.models import MapFolder
from backend.indexer import slugify


@pytest.fixture(scope="module")
def map_entry():
    return make_map(tags=["dungeon", "encounter"])


class TestListMaps:
    def test_returns_list(self, client, admin_headers, map_entry):
        resp = client.get("/api/maps", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert "maps" in body
        assert "total" in body

    def test_contains_created_map(self, client, admin_headers, map_entry):
        resp = client.get("/api/maps", headers=admin_headers)
        ids = [m["id"] for m in resp.json()["maps"]]
        assert map_entry.id in ids

    def test_list_includes_the_grid_size(self, client, admin_headers):
        gridded = make_map(grid_size="22x34")
        rows = client.get("/api/maps", params={"limit": 500}, headers=admin_headers).json()
        rows = rows["maps"] if isinstance(rows, dict) else rows
        assert next(r for r in rows if r["id"] == gridded.id)["grid_size"] == "22x34"

    def test_list_includes_is_missing_field(self, client, admin_headers, map_entry):
        resp = client.get("/api/maps", headers=admin_headers)
        assert resp.status_code == 200
        maps = resp.json()["maps"]
        assert len(maps) > 0
        assert all("is_missing" in m for m in maps)
        assert all(isinstance(m["is_missing"], bool) for m in maps)

    def test_player_can_list_maps(self, client, player_headers, map_entry):
        resp = client.get("/api/maps", headers=player_headers)
        assert resp.status_code == 200

    def test_unauthenticated_denied(self, client):
        resp = client.get("/api/maps")
        assert resp.status_code == 401

    def test_pagination(self, client, admin_headers, map_entry):
        resp = client.get("/api/maps?limit=1&offset=0", headers=admin_headers)
        assert resp.status_code == 200
        assert len(resp.json()["maps"]) <= 1


class TestListMapsOrdering:
    """The gallery groups by folder, so a page must be a contiguous run of
    folders in display order — not a filename-ordered scatter across the whole
    tree, which made every later page insert rows above what the user was
    already looking at."""

    @pytest.fixture(scope="class")
    @classmethod
    def scattered(cls):
        # Filenames deliberately sort in the opposite order to their folders, so
        # ordering by filename and by path give visibly different pages.
        return [
            make_map(filename="z.png", relative_path="DnD/Alleys/z.png"),
            make_map(filename="a.png", relative_path="DnD/Zones/a.png"),
            make_map(filename="y.png", relative_path="DnD/Alleys/y.png"),
            make_map(filename="b.png", relative_path="DnD/Zones/b.png"),
        ]

    def _paths(self, client, headers, query=""):
        resp = client.get(f"/api/maps{query}", headers=headers)
        assert resp.status_code == 200
        return [m["relative_path"] for m in resp.json()["maps"]]

    def _ids(self, client, headers, query=""):
        # Paging is checked by id: other tests may leave several maps at one
        # path, which would look like an overlap when compared by path.
        resp = client.get(f"/api/maps{query}", headers=headers)
        assert resp.status_code == 200
        return [m["id"] for m in resp.json()["maps"]]

    def test_orders_by_path(self, client, admin_headers, scattered):
        paths = [p for p in self._paths(client, admin_headers) if p.startswith("DnD/")]
        assert paths == sorted(paths)

    def test_first_page_holds_one_folder_not_a_scatter(self, client, admin_headers, scattered):
        # The point of the path ordering: the first two rows of this set are both
        # Alleys, so the Zones rows arriving later append below rather than
        # interleaving into a folder already on screen.
        paths = [p for p in self._paths(client, admin_headers) if p.startswith("DnD/")]
        assert paths[:2] == ["DnD/Alleys/y.png", "DnD/Alleys/z.png"]

    def test_orders_by_filename_when_asked(self, client, admin_headers, scattered):
        # Ungrouped, the gallery sorts by filename, so it pages that way too —
        # otherwise later pages insert cards throughout the alphabet, among the
        # ones already on screen.
        resp = client.get("/api/maps?sort=name", headers=admin_headers)
        assert resp.status_code == 200
        rows = [m for m in resp.json()["maps"] if m["relative_path"].startswith("DnD/")]
        names = [m["filename"] for m in rows]
        assert names == sorted(names)
        # a.png lives in Zones, which sorts last by path — so this is visibly
        # not the path ordering.
        assert rows[0]["relative_path"] == "DnD/Zones/a.png"

    def test_filename_paging_does_not_overlap_or_drop_rows(self, client, admin_headers, scattered):
        first = self._ids(client, admin_headers, "?sort=name&limit=2&offset=0")
        second = self._ids(client, admin_headers, "?sort=name&limit=2&offset=2")
        assert len(set(first) & set(second)) == 0
        combined = self._ids(client, admin_headers, "?sort=name&limit=4&offset=0")
        assert first + second == combined

    def test_rejects_an_unknown_sort(self, client, admin_headers):
        resp = client.get("/api/maps?sort=bogus", headers=admin_headers)
        assert resp.status_code == 422

    def test_pages_do_not_overlap_or_drop_rows(self, client, admin_headers, scattered):
        first = self._ids(client, admin_headers, "?limit=2&offset=0")
        second = self._ids(client, admin_headers, "?limit=2&offset=2")
        assert len(set(first) & set(second)) == 0
        combined = self._ids(client, admin_headers, "?limit=4&offset=0")
        assert first + second == combined


class TestListMapsByFolder:
    @pytest.fixture(scope="class")
    @classmethod
    def folder_maps(cls):
        # relative_path = <GameSystem>/<Category>/.../<file>; folder is parts[1:-1]
        a1 = make_map(filename="a1.png", relative_path="DnD/Dungeons/a1.png")
        a2 = make_map(filename="a2.png", relative_path="DnD/Dungeons/a2.png")
        b1 = make_map(filename="b1.png", relative_path="DnD/Cities/b1.png")
        return {"a1": a1, "a2": a2, "b1": b1}

    def test_filters_to_matching_folder(self, client, admin_headers, folder_maps):
        resp = client.get("/api/maps?folder=Dungeons", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        ids = {m["id"] for m in body["maps"]}
        assert folder_maps["a1"].id in ids
        assert folder_maps["a2"].id in ids
        assert folder_maps["b1"].id not in ids
        assert body["total"] == len(body["maps"])

    def test_other_folder_excluded(self, client, admin_headers, folder_maps):
        resp = client.get("/api/maps?folder=Cities", headers=admin_headers)
        ids = {m["id"] for m in resp.json()["maps"]}
        assert ids == {folder_maps["b1"].id}

    def test_empty_folder_matches_top_level(self, client, admin_headers, map_entry):
        # map_entry has a bare relative_path, so its folder is "".
        resp = client.get("/api/maps?folder=", headers=admin_headers)
        assert resp.status_code == 200
        ids = {m["id"] for m in resp.json()["maps"]}
        assert map_entry.id in ids

    def test_unknown_folder_returns_empty(self, client, admin_headers, folder_maps):
        resp = client.get("/api/maps?folder=Nope", headers=admin_headers)
        assert resp.json()["maps"] == []
        assert resp.json()["total"] == 0


class TestListMapsByFolderEdgeCases:
    """The folder filter narrows on a path prefix in SQL before checking exactly.

    The prefix is a deliberate superset, so these pin the cases where it admits
    rows the exact check must then reject — a regression here would silently show
    maps from the wrong folder.
    """

    @pytest.fixture(scope="class")
    @classmethod
    def tricky(cls):
        return {
            # Exact match.
            "town": make_map(filename="t.png", relative_path="DnD/Town/t.png"),
            # A descendant: its folder is "Town/Inn", not "Town".
            "inn": make_map(filename="i.png", relative_path="DnD/Town/Inn/i.png"),
            # Shares a name prefix with "Town" but is a different folder.
            "township": make_map(filename="s.png", relative_path="DnD/Township/s.png"),
            # LIKE metacharacters that must be treated literally.
            "pct": make_map(filename="p.png", relative_path="DnD/100%_Maps/p.png"),
            "under": make_map(filename="u.png", relative_path="DnD/a_b/u.png"),
            "other": make_map(filename="o.png", relative_path="DnD/a1b/o.png"),
        }

    def test_descendant_folder_not_returned_for_parent(self, client, admin_headers, tricky):
        ids = {m["id"] for m in client.get("/api/maps?folder=Town", headers=admin_headers).json()["maps"]}
        assert ids == {tricky["town"].id}

    def test_name_prefix_sibling_not_returned(self, client, admin_headers, tricky):
        ids = {m["id"] for m in client.get("/api/maps?folder=Township", headers=admin_headers).json()["maps"]}
        assert ids == {tricky["township"].id}

    def test_nested_folder_matches_exactly(self, client, admin_headers, tricky):
        ids = {m["id"] for m in client.get("/api/maps?folder=Town/Inn", headers=admin_headers).json()["maps"]}
        assert ids == {tricky["inn"].id}

    def test_percent_in_folder_name_is_literal(self, client, admin_headers, tricky):
        ids = {m["id"] for m in client.get("/api/maps?folder=100%25_Maps", headers=admin_headers).json()["maps"]}
        assert ids == {tricky["pct"].id}

    def test_underscore_in_folder_name_is_literal(self, client, admin_headers, tricky):
        """"a_b" must not match "a1b" — the underscore is a LIKE single-char wildcard."""
        ids = {m["id"] for m in client.get("/api/maps?folder=a_b", headers=admin_headers).json()["maps"]}
        assert ids == {tricky["under"].id}


class TestGetMap:
    def test_get_existing_map(self, client, admin_headers, map_entry):
        resp = client.get(f"/api/maps/{map_entry.id}", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == map_entry.id

    def test_get_map_includes_is_missing(self, client, admin_headers, map_entry):
        resp = client.get(f"/api/maps/{map_entry.id}", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert "is_missing" in body
        assert isinstance(body["is_missing"], bool)
        assert body["is_missing"] is False

    def test_get_nonexistent_map(self, client, admin_headers):
        resp = client.get("/api/maps/does-not-exist", headers=admin_headers)
        assert resp.status_code == 404

    def test_raster_map_reports_not_pdf(self, client, admin_headers, map_entry):
        resp = client.get(f"/api/maps/{map_entry.id}", headers=admin_headers)
        body = resp.json()
        assert body["is_pdf"] is False
        assert body["page_count"] is None

    def test_pdf_map_reports_page_count(self, client, admin_headers, tmp_path):
        f = tmp_path / "dungeon.pdf"
        _write_pdf(f, pages=4)
        m = make_map(filename="dungeon.pdf", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["is_pdf"] is True
        assert body["page_count"] == 4
        # PDF point dimensions/DPI aren't surfaced as raster info.
        assert body["pixel_width"] is None
        assert body["dpi"] is None


class TestUpdateMap:
    def test_gm_can_update_map(self, client, gm_headers, map_entry):
        resp = client.patch(
            f"/api/maps/{map_entry.id}",
            json={
                "description": "A dark dungeon map",
                "tags": ["dungeon", "dark"],
                "map_type": "dungeon",
            },
            headers=gm_headers,
        )
        assert resp.status_code == 200
        # Not an exact-dict compare: the response also carries an advisory
        # `grid_warning` for the grid override (issue #125), null here.
        assert resp.json()["status"] == "ok"

    def test_tags_keep_display_casing_on_map_update(self, client, gm_headers):
        # Shared tags preserve the entered casing (display value); matching is
        # case-insensitive under the hood. Returned tags are sorted by display.
        # Unique tag names avoid reusing a display value set by another test.
        uid = uuid.uuid4().hex[:6]
        m = make_map()
        resp = client.patch(
            f"/api/maps/{m.id}",
            json={"tags": [f"Alpha{uid}", f"BRAVO{uid}", f"charlie{uid}"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/maps/{m.id}", headers=gm_headers).json()
        assert detail["tags"] == [f"Alpha{uid}", f"BRAVO{uid}", f"charlie{uid}"]

    def test_duplicate_tags_deduplicated_on_map_update(self, client, gm_headers):
        # Unique tag name for the same reason as the test above: an existing
        # tag keeps its own display value, so a name another test created first
        # would decide the assertion rather than this test's own input.
        uid = uuid.uuid4().hex[:6]
        m = make_map()
        resp = client.patch(
            f"/api/maps/{m.id}",
            json={
                "tags": [f"draw steel{uid}", f"Draw Steel{uid}", f"DRAW STEEL{uid}"],
            },
            headers=gm_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/maps/{m.id}", headers=gm_headers).json()
        # Case-variants collapse to one tag, keeping the first-entered display.
        assert detail["tags"] == [f"draw steel{uid}"]

    def test_player_cannot_update_map(self, client, player_headers, map_entry):
        resp = client.patch(
            f"/api/maps/{map_entry.id}",
            json={
                "description": "Player edit attempt",
            },
            headers=player_headers,
        )
        assert resp.status_code == 403


class TestMapFolders:
    @pytest.fixture(scope="class")
    @classmethod
    def folder(cls):
        db = SessionLocal()
        try:
            f = MapFolder(path="maps/dungeons", tags=["dungeon"])
            db.add(f)
            db.commit()
            db.refresh(f)
            return {"id": f.id, "path": f.path}
        finally:
            db.close()

    def test_list_map_folders(self, client, admin_headers, folder):
        resp = client.get("/api/map-folders", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert "folders" in body
        assert isinstance(body["folders"], list)

    def test_contains_created_folder(self, client, admin_headers, folder):
        resp = client.get("/api/map-folders", headers=admin_headers)
        paths = [f["path"] for f in resp.json()["folders"]]
        assert "maps/dungeons" in paths

    def test_gm_can_update_folder_tags(self, client, gm_headers, folder):
        resp = client.patch(
            "/api/map-folders",
            json={
                "path": "maps/dungeons",
                "tags": ["dungeon", "underground"],
            },
            headers=gm_headers,
        )
        assert resp.status_code == 200

    def test_folder_tags_are_lowercased(self, client, gm_headers):
        # The folder PATCH echoes back the stored *internal* keys, which are
        # lowercased — unlike GET /map-folders, which returns display tags (see
        # FolderTagsOut). The unique suffix keeps the assertion independent of
        # tags other tests happen to have created.
        uid = uuid.uuid4().hex[:6]
        make_map(relative_path=f"maps/case-test/{uid}.png")
        resp = client.patch(
            "/api/map-folders",
            json={"path": "case-test", "tags": [f"Draw Steel{uid}", f"DUNGEON{uid}"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["tags"] == [f"draw steel{uid}", f"dungeon{uid}"]

    def test_folder_tags_deduplicated_after_lowercase(self, client, gm_headers):
        uid = uuid.uuid4().hex[:6]
        make_map(relative_path=f"maps/dedup-test/{uid}.png")
        resp = client.patch(
            "/api/map-folders",
            json={
                "path": "dedup-test",
                "tags": [f"draw steel{uid}", f"Draw Steel{uid}"],
            },
            headers=gm_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["tags"] == [f"draw steel{uid}"]

    def test_player_cannot_update_folder_tags(self, client, player_headers):
        resp = client.patch(
            "/api/map-folders",
            json={
                "path": "maps/test",
                "tags": ["test"],
            },
            headers=player_headers,
        )
        assert resp.status_code == 403


class TestServeMapFile:
    def test_serves_existing_file(self, client, admin_headers, tmp_path):
        f = tmp_path / "battle.png"
        f.write_bytes(b"fake-png-bytes")
        m = make_map(filename="battle.png", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/png"
        assert resp.content == b"fake-png-bytes"

    def test_pdf_map_served_as_pdf(self, client, admin_headers, tmp_path):
        f = tmp_path / "atlas.pdf"
        f.write_bytes(b"%PDF-1.4")
        m = make_map(filename="atlas.pdf", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/pdf"

    def test_pdf_map_can_be_framed_by_the_viewer(self, client, admin_headers, tmp_path):
        """The viewer's PDF mode frames this route, so it must arrive inline and framable."""
        f = tmp_path / "atlas.pdf"
        f.write_bytes(b"%PDF-1.4")
        m = make_map(filename="atlas.pdf", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-disposition"].startswith("inline")
        assert "frame-ancestors 'self'" in resp.headers["content-security-policy"]
        assert resp.headers["x-frame-options"] == "SAMEORIGIN"

    def test_image_map_still_downloads_and_refuses_framing(self, client, admin_headers, tmp_path):
        f = tmp_path / "battle.png"
        f.write_bytes(b"fake-png-bytes")
        m = make_map(filename="battle.png", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/file", headers=admin_headers)
        assert resp.headers["content-disposition"].startswith("attachment")
        assert "frame-ancestors 'none'" in resp.headers["content-security-policy"]
        assert resp.headers["x-frame-options"] == "DENY"

    def test_missing_map_returns_404(self, client, admin_headers):
        resp = client.get("/api/maps/does-not-exist/file", headers=admin_headers)
        assert resp.status_code == 404

    def test_file_absent_from_disk_marks_missing(self, client, admin_headers, tmp_path):
        gone = tmp_path / "gone.png"
        m = make_map(filename="gone.png", filepath=str(gone))
        resp = client.get(f"/api/maps/{m.id}/file", headers=admin_headers)
        assert resp.status_code == 404
        db = SessionLocal()
        try:
            from backend.models import GenericMap

            assert db.query(GenericMap).filter_by(id=m.id).first().is_missing
        finally:
            db.close()


def _write_pdf(path, pages=1):
    """Create a real multi-page PDF on disk so PyMuPDF can render it."""
    import pymupdf

    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 72), f"Map page {i + 1}")
    doc.save(str(path))
    doc.close()


_SVG_MAP = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"/>'


class TestServeMapPage:
    def test_image_map_page1_returns_file(self, client, admin_headers, tmp_path):
        f = tmp_path / "battle.png"
        f.write_bytes(b"fake-png-bytes")
        m = make_map(filename="battle.png", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/page/1", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/png"
        assert resp.content == b"fake-png-bytes"

    def test_svg_map_page_is_served_as_an_inert_document(self, client, admin_headers, tmp_path):
        f = tmp_path / "plan.svg"
        f.write_bytes(_SVG_MAP)
        m = make_map(filename="plan.svg", filepath=str(f))
        for url in (f"/api/maps/{m.id}/page/1", f"/api/maps/{m.id}/file"):
            resp = client.get(url, headers=admin_headers)
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("image/svg+xml")
            csp = resp.headers["content-security-policy"]
            assert "sandbox" in csp
            assert "default-src 'none'" in csp

    def test_raster_map_page_keeps_the_app_policy(self, client, admin_headers, tmp_path):
        f = tmp_path / "battle.png"
        f.write_bytes(b"fake-png-bytes")
        m = make_map(filename="battle.png", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/page/1", headers=admin_headers)
        assert "sandbox" not in resp.headers["content-security-policy"]

    def test_image_map_page_beyond_1_is_400(self, client, admin_headers, tmp_path):
        f = tmp_path / "battle.png"
        f.write_bytes(b"fake-png-bytes")
        m = make_map(filename="battle.png", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/page/2", headers=admin_headers)
        assert resp.status_code == 400

    def test_pdf_map_page_rendered_as_webp(self, client, admin_headers, tmp_path):
        f = tmp_path / "atlas.pdf"
        _write_pdf(f, pages=3)
        m = make_map(filename="atlas.pdf", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/page/2", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"
        assert resp.content[:4] == b"RIFF"  # WebP container magic

    def test_pdf_map_page_out_of_range_is_400(self, client, admin_headers, tmp_path):
        f = tmp_path / "atlas.pdf"
        _write_pdf(f, pages=1)
        m = make_map(filename="atlas.pdf", filepath=str(f))
        resp = client.get(f"/api/maps/{m.id}/page/5", headers=admin_headers)
        assert resp.status_code == 400

    def test_missing_map_returns_404(self, client, admin_headers):
        resp = client.get("/api/maps/nope/page/1", headers=admin_headers)
        assert resp.status_code == 404

    def test_file_absent_from_disk_marks_missing(self, client, admin_headers, tmp_path):
        gone = tmp_path / "gone.pdf"
        m = make_map(filename="gone.pdf", filepath=str(gone))
        resp = client.get(f"/api/maps/{m.id}/page/1", headers=admin_headers)
        assert resp.status_code == 404
        db = SessionLocal()
        try:
            from backend.models import GenericMap

            assert db.query(GenericMap).filter_by(id=m.id).first().is_missing
        finally:
            db.close()


class TestServeMapThumbnail:
    def test_returns_thumbnail_when_present(self, client, admin_headers, tmp_path, monkeypatch):
        from backend.routers.maps import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "maps").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        m = make_map(filename="cave-map.png", filepath=str(tmp_path / "cave-map.png"))
        slug = slugify("cave map")
        fhash = hashlib.md5(m.filepath.encode()).hexdigest()[:8]
        (thumb_root / "maps" / f"{slug}_{fhash}.webp").write_bytes(b"webp")

        resp = client.get(f"/api/maps/{m.id}/thumbnail", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"

    def test_serves_a_thumbnail_written_under_an_older_filename(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        """See the matching token test: a rename restyles the name, not the hash."""
        from backend.routers.maps import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "maps").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        m = make_map(filename="new-swamp.png", filepath=str(tmp_path / "new-swamp.png"))
        fhash = hashlib.md5(m.filepath.encode()).hexdigest()[:8]
        (thumb_root / "maps" / f"old-swamp_{fhash}.webp").write_bytes(b"webp")

        resp = client.get(f"/api/maps/{m.id}/thumbnail", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"

    def test_a_vanished_thumbnail_clears_the_flag_for_the_next_scan(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        """See the matching token test: the flag is what the scanner consults."""
        from backend.routers.maps import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "maps").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        m = make_map(
            filename="gone.png", filepath=str(tmp_path / "gone.png"), has_thumbnail=True
        )
        assert (
            client.get(f"/api/maps/{m.id}/thumbnail", headers=admin_headers).status_code == 404
        )

        from backend.models import GenericMap

        db = SessionLocal()
        refreshed = db.query(GenericMap).filter(GenericMap.id == m.id).first()
        flag = refreshed.has_thumbnail
        db.close()
        assert flag is False, "the next scan must see this row as un-thumbnailed"

    def test_missing_thumbnail_returns_404(self, client, admin_headers, tmp_path, monkeypatch):
        from backend.routers.maps import core

        monkeypatch.setattr(core, "THUMB_DIR", str(tmp_path / "empty"))
        m = make_map(filename="no-thumb.png")
        resp = client.get(f"/api/maps/{m.id}/thumbnail", headers=admin_headers)
        assert resp.status_code == 404

    def test_unknown_map_returns_404(self, client, admin_headers):
        resp = client.get("/api/maps/nope/thumbnail", headers=admin_headers)
        assert resp.status_code == 404

    def test_thumbnail_is_cacheable_and_revalidates(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        """A gallery of thousands of maps must not refetch every thumbnail per visit."""
        from backend.routers.maps import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "maps").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        m = make_map(filename="etag-map.png", filepath=str(tmp_path / "etag-map.png"))
        fhash = hashlib.md5(m.filepath.encode()).hexdigest()[:8]
        (thumb_root / "maps" / f"{slugify('etag map')}_{fhash}.webp").write_bytes(b"webp")

        first = client.get(f"/api/maps/{m.id}/thumbnail", headers=admin_headers)
        assert first.status_code == 200
        cache_control = first.headers["cache-control"]
        # Private: thumbnails are access-controlled, so a shared proxy must never
        # serve one user's to another. Not "immutable": this URL is not
        # content-addressed, so the browser has to revalidate (cheaply, via the
        # ETag) or a replaced image would never appear.
        assert "private" in cache_control
        assert "immutable" not in cache_control
        etag = first.headers["etag"]

        again = client.get(
            f"/api/maps/{m.id}/thumbnail",
            headers={**admin_headers, "If-None-Match": etag},
        )
        assert again.status_code == 304

        stale = client.get(
            f"/api/maps/{m.id}/thumbnail",
            headers={**admin_headers, "If-None-Match": '"outdated"'},
        )
        assert stale.status_code == 200

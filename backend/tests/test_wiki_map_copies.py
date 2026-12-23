"""A campaign keeps its map pages when the map leaves the library (issue #578).

Moves and renames keep a map's id, so a map page follows a map moved in the app
or outside it. A delete through the app copies the map into each campaign that
uses it first, as far as the campaign upload settings allow, and repoints its
map pages and ``[[map:id]]`` embeds at the copy. Whatever can't be copied - too
large, uploads off, a file already gone - is left as the placeholder a missing
map shows, pins intact.
"""
import io
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest
from PIL import Image

from backend.config import LIBRARY_PATH, SessionLocal
from backend.models import CampaignFile, CampaignResource, GenericMap, WikiPage
from backend.services import library_fs as fs
from backend.services.app_settings import set_raw
from backend.services.library_fs.deletes import delete_record, unindex_path
from backend.services.library_fs.rehome import rehome_references
from backend.tests.conftest import make_map
from backend.tests.test_wiki_map_pages import _get, _link_map, _map_page, _page, _pin


def uid():
    return uuid.uuid4().hex[:8]


def png_bytes(size=(8, 6)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (40, 90, 160)).save(buf, "PNG")
    return buf.getvalue()


@pytest.fixture()
def map_dir():
    """A folder of this test's own maps inside the library, removed afterwards."""
    rel = f"maps/MapPages-{uid()}"
    path = Path(LIBRARY_PATH) / rel
    path.mkdir(parents=True, exist_ok=True)
    yield rel, path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture()
def settings():
    """Set campaign upload settings for one test, restoring the defaults after."""
    touched = []

    def apply(**values):
        db = SessionLocal()
        for key, value in values.items():
            set_raw(db, key, str(value))
            touched.append(key)
        db.commit()
        db.close()

    yield apply
    db = SessionLocal()
    for key in touched:
        set_raw(db, key, "false" if key == "campaign_uploads_disabled" else "0")
    db.commit()
    db.close()


def _library_map(map_dir, name="coast.png", data=None):
    rel, path = map_dir
    target = path / name
    target.write_bytes(data if data is not None else png_bytes())
    return make_map(filepath=str(target), filename=name, relative_path=f"{rel}/{name}")


def _campaign(client, gm_headers):
    return client.post(
        "/api/campaigns", json={"name": f"Copies {uid()}", "is_gm_campaign": True},
        headers=gm_headers,
    ).json()["id"]


def _link(client, gm_headers, cid, m, visibility="public"):
    resp = client.post(
        f"/api/campaigns/{cid}/resources",
        json={"resource_type": "map", "resource_id": m.id, "visibility": visibility},
        headers=gm_headers,
    )
    assert resp.status_code in (200, 201), resp.text


def _delete_map(map_id, delete_file=True):
    db = SessionLocal()
    record = db.query(GenericMap).filter_by(id=map_id).one()
    delete_record(db, GenericMap, record, delete_file=delete_file)
    db.close()


def _resources(cid):
    db = SessionLocal()
    rows = [
        (r.resource_type, r.resource_id, r.visibility)
        for r in db.query(CampaignResource).filter_by(campaign_id=cid).all()
    ]
    db.close()
    return rows


class TestDeleteKeepsACopy:
    def test_map_page_moves_to_the_campaign_copy(self, client, gm_headers, map_dir):
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m, visibility="private")
        page = _map_page(client, gm_headers, cid, m.id)
        _pin(client, gm_headers, cid, page["id"], label="Port")

        _delete_map(m.id)

        got = _get(client, gm_headers, cid, page["id"])
        assert got["map"]["source"] == "file"
        assert got["map"]["name"] == "coast.png"
        assert [p["label"] for p in got["pins"]] == ["Port"]
        # The map's link is now a file link, as visible as the map was.
        assert _resources(cid) == [("file", got["map"]["id"], "private")]
        served = client.get(f"/api/campaigns/{cid}/files/{got['map']['id']}", headers=gm_headers)
        assert served.status_code == 200 and served.content == png_bytes()

    def test_embeds_become_images(self, client, gm_headers, map_dir):
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        other = make_map()
        note = _page(
            client, gm_headers, cid, title="Travel",
            body=f"Route: [[map:{m.id}|the coast]] and [[map:{other.id}]].",
        )
        _delete_map(m.id)
        body = _get(client, gm_headers, cid, note["id"])["body"]
        db = SessionLocal()
        copy = db.query(CampaignFile).filter_by(campaign_id=cid).one()
        db.close()
        assert body == f"Route: [[image:{copy.id}|the coast]] and [[map:{other.id}]]."
        # Never linked as a resource, so the copy is listed as the GM's.
        assert _resources(cid) == [("file", copy.id, "gm")]
        assert copy.map_copy == "unlinked"

    def test_every_campaign_gets_its_own_copy(self, client, gm_headers, map_dir):
        first, second = _campaign(client, gm_headers), _campaign(client, gm_headers)
        m = _library_map(map_dir)
        pages = []
        for cid in (first, second):
            _link(client, gm_headers, cid, m)
            pages.append((cid, _map_page(client, gm_headers, cid, m.id)["id"]))
        _delete_map(m.id)
        copies = {_get(client, gm_headers, cid, pid)["map"]["id"] for cid, pid in pages}
        assert len(copies) == 2

    def test_too_large_for_the_campaign_leaves_a_placeholder(
        self, client, gm_headers, map_dir, settings
    ):
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir, data=png_bytes() + b"\0" * (1024 * 1024))
        _link(client, gm_headers, cid, m)
        page = _map_page(client, gm_headers, cid, m.id)
        _pin(client, gm_headers, cid, page["id"], label="Kept")
        settings(campaign_upload_max_file_mb=1)

        assert [c.outcome for c in _plan(m.id)] == ["too_large"]
        _delete_map(m.id)

        got = _get(client, gm_headers, cid, page["id"])
        assert got["map"]["source"] == "missing"
        assert [p["label"] for p in got["pins"]] == ["Kept"]

    def test_the_campaign_total_counts_every_copy(self, client, gm_headers, map_dir, settings):
        cid = _campaign(client, gm_headers)
        big = png_bytes() + b"\0" * (700 * 1024)
        maps = [_library_map(map_dir, f"m{i}.png", big) for i in range(2)]
        for m in maps:
            _link(client, gm_headers, cid, m)
        settings(campaign_upload_max_total_mb=1)
        db = SessionLocal()
        records = db.query(GenericMap).filter(GenericMap.id.in_([m.id for m in maps])).all()
        from backend.services.campaigns.map_copies import plan_map_copies

        outcomes = sorted(c.outcome for c in plan_map_copies(db, records))
        db.close()
        assert outcomes == ["copy", "too_large"]

    def test_uploads_off_leaves_a_placeholder(self, client, gm_headers, map_dir, settings):
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m)
        page = _map_page(client, gm_headers, cid, m.id)
        settings(campaign_uploads_disabled="true")
        _delete_map(m.id)
        assert _get(client, gm_headers, cid, page["id"])["map"]["source"] == "missing"

    def test_a_file_already_gone_leaves_a_placeholder(self, client, gm_headers, map_dir):
        # The cleanup sweep's case: deleted outside the app, noticed later.
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m)
        page = _map_page(client, gm_headers, cid, m.id)
        os.remove(m.filepath)
        _delete_map(m.id, delete_file=False)
        got = _get(client, gm_headers, cid, page["id"])
        assert got["map"]["source"] == "missing"
        assert _resources(cid) == []

    def test_delete_from_the_file_manager(self, client, admin_headers, gm_headers, map_dir):
        rel, _path = map_dir
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m)
        page = _map_page(client, gm_headers, cid, m.id)

        preview = client.get(
            "/api/files/campaign-map-copies", params={"path": rel}, headers=admin_headers
        )
        assert preview.status_code == 200
        assert [(c["campaign_id"], c["outcome"]) for c in preview.json()["campaigns"]] == [
            (cid, "copy")
        ]

        resp = client.post(
            "/api/files/delete",
            json={"path": f"{rel}/coast.png", "delete_files": True},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert not os.path.exists(m.filepath)
        assert _get(client, gm_headers, cid, page["id"])["map"]["source"] == "file"

    def test_a_soft_remove_keeps_a_copy_too(self, client, gm_headers, map_dir):
        # The file stays, but a rescan would bring it back under a new id.
        rel, _path = map_dir
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m)
        page = _map_page(client, gm_headers, cid, m.id)
        db = SessionLocal()
        unindex_path(db, f"{rel}/coast.png")
        db.close()
        assert _get(client, gm_headers, cid, page["id"])["map"]["source"] == "file"

    def test_a_failed_delete_leaves_no_copy_behind(self, client, gm_headers, map_dir, monkeypatch):
        rel, _path = map_dir
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m)
        page = _map_page(client, gm_headers, cid, m.id)

        def refuse(self, *a, **k):
            raise PermissionError(13, "Permission denied")

        from backend.services.campaigns.map_copies import FILES_DIR

        before = set(os.listdir(FILES_DIR)) if os.path.isdir(FILES_DIR) else set()
        monkeypatch.setattr(os, "rename", refuse)
        db = SessionLocal()
        with pytest.raises(fs.LibraryFSError):
            fs.delete_path(db, f"{rel}/coast.png")
        db.close()
        monkeypatch.undo()

        assert _get(client, gm_headers, cid, page["id"])["map"]["source"] == "library"
        db = SessionLocal()
        assert db.query(CampaignFile).filter_by(campaign_id=cid).count() == 0
        db.close()
        assert set(os.listdir(FILES_DIR)) == before

    def test_unused_maps_copy_nothing(self, map_dir):
        m = _library_map(map_dir)
        assert _plan(m.id) == []


def _plan(map_id):
    from backend.services.campaigns.map_copies import plan_map_copies

    db = SessionLocal()
    try:
        return plan_map_copies(db, [db.query(GenericMap).filter_by(id=map_id).one()])
    finally:
        db.close()


class TestMovesKeepTheMap:
    def test_moved_in_the_app(self, client, gm_headers, map_dir):
        rel, path = map_dir
        (path / "indoor").mkdir()
        cid = _campaign(client, gm_headers)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m)
        page = _map_page(client, gm_headers, cid, m.id)
        db = SessionLocal()
        fs.move_paths(db, [f"{rel}/coast.png"], f"{rel}/indoor")
        db.close()
        got = _get(client, gm_headers, cid, page["id"])
        assert got["map"]["source"] == "library" and got["map"]["id"] == m.id

    def test_moved_outside_the_app(self, client, gm_headers):
        from backend.indexer import scan_library

        tmp = tempfile.mkdtemp()
        try:
            lib = Path(tmp) / "library"
            (lib / "maps" / "Region").mkdir(parents=True)
            (lib / "maps" / "Region" / "coast.png").write_bytes(png_bytes((9, 7)))

            def scan():
                db = SessionLocal()
                try:
                    scan_library(str(lib), tmp, db)
                finally:
                    db.close()

            scan()
            db = SessionLocal()
            record = db.query(GenericMap).filter(GenericMap.filepath.like(f"{tmp}%")).one()
            map_id = record.id
            db.close()

            cid = _campaign(client, gm_headers)
            _link(client, gm_headers, cid, record)
            page = _map_page(client, gm_headers, cid, map_id)

            (lib / "maps" / "Elsewhere").mkdir()
            shutil.move(
                str(lib / "maps" / "Region" / "coast.png"),
                str(lib / "maps" / "Elsewhere" / "shore.png"),
            )
            scan()

            db = SessionLocal()
            moved = db.query(GenericMap).filter_by(id=map_id).one()
            assert moved.filepath.endswith("Elsewhere/shore.png")
            db.close()
            got = _get(client, gm_headers, cid, page["id"])
            assert got["map"]["source"] == "library" and got["map"]["id"] == map_id
        finally:
            db = SessionLocal()
            for row in db.query(GenericMap).filter(GenericMap.filepath.like(f"{tmp}%")).all():
                db.delete(row)
            db.commit()
            db.close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_merged_duplicates_keep_the_survivor(self, client, gm_headers):
        cid = _campaign(client, gm_headers)
        keep, dupe = make_map(), make_map()
        _link_map_record(client, gm_headers, cid, dupe)
        page = _map_page(client, gm_headers, cid, dupe.id)
        db = SessionLocal()
        report = rehome_references(db, GenericMap, dupe.id, keep.id)
        db.commit()
        assert db.query(WikiPage).filter_by(id=page["id"]).one().map_id == keep.id
        db.close()
        assert report["notes"]["moved"] >= 1


def _link_map_record(client, gm_headers, cid, m):
    resp = client.post(
        f"/api/campaigns/{cid}/resources",
        json={"resource_type": "map", "resource_id": m.id, "visibility": "public"},
        headers=gm_headers,
    )
    assert resp.status_code in (200, 201), resp.text


def _with_player(client, gm_headers, player_headers, player_id):
    cid = _campaign(client, gm_headers)
    client.post(f"/api/campaigns/{cid}/invite", json={"user_id": player_id}, headers=gm_headers)
    client.patch(
        f"/api/campaigns/{cid}/members/{player_id}",
        json={"status": "accepted"},
        headers=player_headers,
    )
    return cid


@pytest.fixture()
def guests_on(client, admin_headers):
    client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
    yield
    client.patch("/api/settings", json={"guest_access_enabled": False}, headers=admin_headers)


def _guest(client, gm_headers, cid):
    created = client.post(
        f"/api/campaigns/{cid}/guests", json={"nickname": "Guest"}, headers=gm_headers
    )
    assert created.status_code == 201, created.text
    login = client.post("/api/auth/guest-login", json={"code": created.json()["guest_code"]})
    assert login.status_code == 200, login.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {login.json()['token']}"}


def _delete_through_the_file_manager(client, admin_headers, map_dir, name="coast.png"):
    rel, _path = map_dir
    resp = client.post(
        "/api/files/delete",
        json={"path": f"{rel}/{name}", "delete_files": True},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text


def _copy_of(cid):
    db = SessionLocal()
    try:
        return db.query(CampaignFile).filter_by(campaign_id=cid).one()
    finally:
        db.close()


class TestWhoReadsTheCopy:
    """The copy is read by the people who could see the map in the campaign."""

    def test_an_embed_in_a_group_note_still_shows_after_the_delete(
        self, client, admin_headers, gm_headers, player_headers, player_id, map_dir
    ):
        cid = _with_player(client, gm_headers, player_headers, player_id)
        m = _library_map(map_dir)
        note = _page(
            client, player_headers, cid, title="Travel", visibility="group",
            body=f"Route: [[map:{m.id}|the coast]]",
        )

        _delete_through_the_file_manager(client, admin_headers, map_dir)

        copy = _copy_of(cid)
        for headers in (player_headers, gm_headers):
            assert _get(client, headers, cid, note["id"])["body"] == (
                f"Route: [[image:{copy.id}|the coast]]"
            )
            served = client.get(f"/api/campaigns/{cid}/files/{copy.id}", headers=headers)
            assert served.status_code == 200 and served.content == png_bytes()

    def test_an_embed_only_the_gm_can_see_shares_nothing(
        self, client, admin_headers, gm_headers, player_headers, player_id, map_dir
    ):
        cid = _with_player(client, gm_headers, player_headers, player_id)
        m = _library_map(map_dir)
        _page(
            client, gm_headers, cid, title="Plans", visibility="group",
            body=f"Open text. ||The lair: [[map:{m.id}]]||",
        )
        _page(
            client, gm_headers, cid, title="Prep", visibility="gm",
            body=f"[[map:{m.id}]]",
        )

        _delete_through_the_file_manager(client, admin_headers, map_dir)

        url = f"/api/campaigns/{cid}/files/{_copy_of(cid).id}"
        assert client.get(url, headers=gm_headers).status_code == 200
        assert client.get(url, headers=player_headers).status_code == 403

    def test_a_gm_only_map_on_a_public_map_page_stays_the_gms(
        self, client, admin_headers, gm_headers, player_headers, player_id, map_dir, guests_on
    ):
        cid = _with_player(client, gm_headers, player_headers, player_id)
        guest_headers = _guest(client, gm_headers, cid)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m, visibility="gm")
        page = _map_page(client, gm_headers, cid, m.id, visibility="group")
        # Also embedded in a public note: the link still decides.
        _page(client, gm_headers, cid, title="Coast", visibility="group", body=f"[[map:{m.id}]]")

        hidden = {
            "source": "hidden",
            "id": None,
            "name": None,
            "has_thumbnail": False,
            "version": None,
        }
        for headers in (player_headers, guest_headers):
            assert _get(client, headers, cid, page["id"])["map"] == hidden
        assert client.get(f"/api/maps/{m.id}/page/1", headers=guest_headers).status_code == 403
        assert _get(client, gm_headers, cid, page["id"])["map"]["source"] == "library"

        _delete_through_the_file_manager(client, admin_headers, map_dir)

        copy = _copy_of(cid)
        assert copy.map_copy == "linked"
        url = f"/api/campaigns/{cid}/files/{copy.id}"
        for headers in (player_headers, guest_headers):
            assert _get(client, headers, cid, page["id"])["map"] == hidden
            assert client.get(url, headers=headers).status_code == 403
        got = _get(client, gm_headers, cid, page["id"])["map"]
        assert (got["source"], got["id"]) == ("file", copy.id)
        assert client.get(url, headers=gm_headers).status_code == 200

    def test_a_player_export_leaves_out_a_map_they_cannot_see(
        self, client, gm_headers, player_headers, player_id, map_dir
    ):
        cid = _with_player(client, gm_headers, player_headers, player_id)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m, visibility="gm")
        _map_page(client, gm_headers, cid, m.id, title="Coast", visibility="group")

        def exported(headers):
            resp = client.get(
                f"/api/campaigns/{cid}/wiki/export", params={"format": "json"}, headers=headers
            )
            assert resp.status_code == 200
            return next(p for p in resp.json()["pages"] if p["title"] == "Coast")

        assert exported(gm_headers)["map_id"] == m.id
        assert exported(player_headers)["map_id"] is None
        md = client.get(
            f"/api/campaigns/{cid}/wiki/export", params={"format": "md"}, headers=player_headers
        )
        assert m.id.encode() not in md.content

    def test_a_shared_map_on_a_map_page_is_shown_before_and_after(
        self, client, admin_headers, gm_headers, player_headers, player_id, map_dir, guests_on
    ):
        cid = _with_player(client, gm_headers, player_headers, player_id)
        guest_headers = _guest(client, gm_headers, cid)
        m = _library_map(map_dir)
        _link(client, gm_headers, cid, m, visibility="public")
        page = _map_page(client, gm_headers, cid, m.id, visibility="group")
        assert _get(client, guest_headers, cid, page["id"])["map"]["name"] == "coast.png"

        _delete_through_the_file_manager(client, admin_headers, map_dir)

        got = _get(client, guest_headers, cid, page["id"])["map"]
        assert (got["source"], got["name"]) == ("file", "coast.png")
        served = client.get(f"/api/campaigns/{cid}/files/{got['id']}", headers=guest_headers)
        assert served.status_code == 200

    def test_an_unlinked_map_page_map_is_hidden_from_a_guest_only(
        self, client, gm_headers, player_headers, player_id, guests_on
    ):
        from backend.models import CampaignResource as Res

        cid = _with_player(client, gm_headers, player_headers, player_id)
        guest_headers = _guest(client, gm_headers, cid)
        m = make_map(filename=f"coast-{uid()}.png")
        _link(client, gm_headers, cid, m, visibility="public")
        page = _map_page(client, gm_headers, cid, m.id, visibility="group")
        db = SessionLocal()
        db.query(Res).filter_by(campaign_id=cid, resource_type="map", resource_id=m.id).delete()
        db.commit()
        db.close()

        assert _get(client, player_headers, cid, page["id"])["map"]["source"] == "library"
        assert _get(client, guest_headers, cid, page["id"])["map"]["source"] == "hidden"


# Re-exported for the page tests, which share this module's PNG.
__all__ = ["png_bytes", "_link_map"]

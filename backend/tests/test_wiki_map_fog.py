"""Fog over a map page: what its players can learn of a map, and what they can't (issue #138)."""
import io
import json
import math
import uuid
import zipfile

import pytest
from PIL import Image
from sqlalchemy import event

from backend.config import SessionLocal
from backend.models import CampaignResource, WikiMapFog, WikiPage
from backend.routers.campaigns.wiki_fog import _fog_row
from backend.services.campaigns import map_fog
from backend.services.campaigns.map_fog import Grid, clean_cells
from backend.tests._tables import make_table
from backend.tests.conftest import make_map

RED, BLUE = (210, 30, 30), (30, 30, 210)


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


def _picture(size=(400, 200)):
    """Red on the left, blue on the right."""
    img = Image.new("RGB", size, RED)
    img.paste(BLUE, (size[0] // 2, 0, size[0], size[1]))
    return img


class MapPage:
    """A public map page of ``table``'s, its map linked for everyone."""

    def __init__(self, table, tmp_path, visibility="public"):
        self.table = table
        path = tmp_path / f"{uuid.uuid4().hex}.png"
        _picture().save(path)
        self.map = make_map(filename="Lost Mine.png", filepath=str(path))
        table.call(
            "POST", "/resources", table.owner, 201,
            resource_type="map", resource_id=self.map.id, visibility=visibility,
        )
        self.id = table.page(table.owner, page_type="map", map_id=self.map.id)["id"]
        self.url = f"/wiki/{self.id}"

    def fog(self, who=None, expect=200, **data):
        data = data or {"enabled": True}
        return self.table.call("PUT", f"{self.url}/fog", who or self.table.owner, expect, **data)

    def paint(self, who=None, expect=200, **data):
        return self.table.call(
            "POST", f"{self.url}/fog/cells", who or self.table.owner, expect, **data
        )

    def pin(self, who, x, expect=201, **data):
        return self.table.call("POST", f"{self.url}/pins", who, expect, x=x, y=0.5, **data)

    def read(self, who):
        return self.table.get(self.url, who)

    def fetch(self, who, **headers):
        return self.table.client.get(
            self.table.url(f"{self.url}/map"), headers={**who.headers, **headers}
        )

    def picture(self, who):
        resp = self.fetch(who)
        assert resp.status_code == 200, resp.text
        return Image.open(io.BytesIO(resp.content)).convert("RGB")


@pytest.fixture
def page(table, tmp_path):
    return MapPage(table, tmp_path)


@pytest.fixture
def halved(page):
    """Two square cells across the page's 2:1 map, the left one revealed."""
    page.fog(shape="square", size=0.5, offset_x=0.25, offset_y=0.25)
    page.paint(reveal=[[0, 0]])
    return page


def _near(pixel, colour):
    return math.dist(pixel, colour) < 40


class TestWhatPlayersSee:
    def test_the_picture_has_only_what_is_revealed(self, halved):
        img = halved.picture(halved.table.player)
        assert img.size == (400, 200)
        assert _near(img.getpixel((100, 100)), RED)
        hidden = {img.getpixel((x, y)) for x in range(215, 400, 5) for y in range(0, 200, 5)}
        assert all(_near(pixel, map_fog._COVER) for pixel in hidden)

    def test_the_page_names_no_map(self, halved):
        table = halved.table
        seen = halved.read(table.player)
        assert seen["map"]["source"] == "fogged"
        assert seen["fog"] is None
        told = json.dumps(seen)
        assert halved.map.id not in told and "Lost Mine" not in told
        for gm in (table.owner, table.cogm):
            assert halved.read(gm)["map"]["id"] == halved.map.id
            assert halved.read(gm)["fog"]["revealed"] == [[0, 0]]

    def test_the_version_follows_the_picture(self, halved):
        player = halved.table.player
        before = halved.read(player)["map"]["version"]
        assert halved.read(player)["map"]["version"] == before
        halved.paint(reveal=[[1, 0]])
        assert halved.read(player)["map"]["version"] != before
        assert _near(halved.picture(player).getpixel((300, 100)), BLUE)
        halved.paint(hide=[[1, 0]])
        assert halved.read(player)["map"]["version"] == before

    def test_an_unchanged_picture_is_not_sent_again(self, halved):
        player = halved.table.player
        tag = halved.fetch(player).headers["etag"]
        assert halved.fetch(player, **{"If-None-Match": tag}).status_code == 304

    def test_pins_wait_for_their_spot(self, halved):
        table = halved.table
        keep = table.page(table.owner, title="The Keep")["id"]
        near = halved.pin(table.owner, 0.25, label="Camp")["id"]
        far = halved.pin(table.owner, 0.75, label="Keep", target_page_id=keep)["id"]
        assert [p["id"] for p in halved.read(table.player)["pins"]] == [near]
        assert len(halved.read(table.cogm)["pins"]) == 2
        # Nor does the page it opens say it is on the map.
        assert table.get(f"/wiki/{keep}", table.player)["backlinks"] == []
        table.call("PATCH", f"{halved.url}/pins/{far}", table.player, 404, label="Mine")
        table.call("DELETE", f"{halved.url}/pins/{far}", table.player, 404)

        halved.paint(reveal=[[1, 0]])
        assert len(halved.read(table.player)["pins"]) == 2
        links = table.get(f"/wiki/{keep}", table.player)["backlinks"]
        assert [(b["id"], b["via_pin"]) for b in links] == [(halved.id, True)]

    def test_players_pin_only_what_they_can_see(self, halved):
        player = halved.table.player
        halved.pin(player, 0.75, 400)
        mine = halved.pin(player, 0.25)["id"]
        url = f"{halved.url}/pins/{mine}"
        halved.table.call("PATCH", url, player, 400, x=0.75)
        halved.table.call("PATCH", url, player, 200, x=0.3)

    def test_exports_leave_out_what_is_hidden(self, halved):
        table = halved.table
        halved.pin(table.owner, 0.75, label="Secret door")
        for kind in ("json", "md", "mdfile"):
            for who, knows in ((table.player, False), (table.cogm, True)):
                raw = table.client.get(
                    table.url(f"/wiki/export?format={kind}"), headers=who.headers
                ).content
                if kind == "md":
                    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                        raw = b"".join(zf.read(name) for name in zf.namelist())
                assert (b"Secret door" in raw) is knows
                if kind != "mdfile":
                    assert (halved.map.id.encode() in raw) is knows
                    assert (b"revealed" in raw) is knows

    def test_a_map_whose_file_is_gone_hides_everything(self, halved):
        halved.pin(halved.table.owner, 0.25)
        import os

        os.remove(halved.map.filepath)
        assert halved.read(halved.table.player)["pins"] == []
        assert halved.fetch(halved.table.player).status_code == 404

    def test_turned_off_the_whole_map_shows(self, halved):
        halved.fog(enabled=False)
        player = halved.table.player
        assert halved.read(player)["map"]["id"] == halved.map.id
        assert halved.fetch(player).status_code == 404
        # And on again, it is as it was.
        assert halved.fog(enabled=True)["revealed"] == [[0, 0]]
        assert halved.read(player)["map"]["source"] == "fogged"

    def test_a_gm_only_map_is_shown_as_far_as_it_is_revealed(self, table, tmp_path):
        page = MapPage(table, tmp_path, visibility="gm")
        assert page.read(table.player)["map"]["source"] == "hidden"
        assert page.fog()["open_resource_id"] is None
        assert page.read(table.player)["map"]["source"] == "fogged"

    def test_somebody_outside_gets_nothing(self, halved, player_headers):
        url = halved.table.url(f"{halved.url}/map")
        assert halved.table.client.get(url, headers=player_headers).status_code == 404


class TestCampaignImages:
    """A page showing one of the campaign's own images rather than a library map."""

    @pytest.fixture
    def image_page(self, table, page):
        photo = io.BytesIO()
        exif = Image.Exif()
        exif[0x0112] = 6  # Turned a quarter clockwise by whatever shows it.
        _picture().save(photo, format="JPEG", quality=95, exif=exif)
        sent = table.client.post(
            table.url("/images"),
            files={"file": ("cave.jpg", photo.getvalue(), "image/jpeg")},
            headers=table.owner.headers,
        )
        assert sent.status_code < 300, sent.text
        page.file_id = sent.json()["resource_id"]
        table.call("PATCH", page.url, table.owner, map_file_id=page.file_id)
        return page

    def test_the_file_itself_is_closed_to_players(self, image_page):
        table = image_page.table

        def status(who):
            url = table.url(f"/files/{image_page.file_id}")
            return table.client.get(url, headers=who.headers).status_code

        assert status(table.player) == 200
        image_page.fog()
        assert status(table.player) == 403
        assert status(table.cogm) == 200
        image_page.fog(enabled=False)
        assert status(table.player) == 200

    def test_a_turned_photo_is_covered_the_way_it_is_shown(self, image_page):
        # Upright it is 200 x 400, so four cells down: red above, blue below.
        image_page.fog(shape="square", size=0.5, offset_x=0.25, offset_y=0.25)
        image_page.paint(reveal=[[0, 3]])
        img = image_page.picture(image_page.table.player)
        assert img.size == (200, 400)
        assert _near(img.getpixel((50, 350)), BLUE)
        assert _near(img.getpixel((150, 350)), map_fog._COVER)
        image_page.pin(image_page.table.owner, 0.25)
        assert image_page.read(image_page.table.player)["pins"] == []


class TestWorkingTheFog:
    def test_it_is_the_gms(self, page):
        table = page.table
        page.fog(table.player, 403)
        page.fog(table.cogm, shape="hex_flat")
        page.paint(table.player, 403, reveal=[[0, 0]])
        assert page.paint(table.cogm, reveal=[[2, 1]])["revealed"] == [[2, 1]]

    def test_only_a_map_page_has_any(self, table):
        note = table.page(table.owner)["id"]
        table.call("PUT", f"/wiki/{note}/fog", table.owner, 400, enabled=True)
        table.call("PUT", "/wiki/nope/fog", table.owner, 404, enabled=True)

    def test_painting_needs_fog_to_paint_in(self, page):
        page.paint(reveal=[[0, 0]], expect=409)

    def test_a_new_grid_hides_everything_again(self, halved):
        assert halved.fog(size=0.5)["revealed"] == [[0, 0]]  # no change
        assert halved.fog(size=0.25)["revealed"] == []

    def test_a_stroke_on_a_grid_since_changed_is_refused(self, halved):
        fog = halved.read(halved.table.owner)["fog"]
        grid = {k: fog[k] for k in ("shape", "size", "offset_x", "offset_y")}
        halved.paint(reveal=[[1, 0]], grid=grid)
        halved.fog(size=0.1)
        halved.paint(expect=409, reveal=[[1, 0]], grid=grid)
        assert halved.read(halved.table.owner)["fog"]["revealed"] == []

    def test_two_gms_turning_it_on_at_once(self, page):
        db, other = SessionLocal(), SessionLocal()
        try:

            @event.listens_for(db, "before_flush", once=True)
            def _first(*_):
                other.add(WikiMapFog(page_id=page.id, shape="square", revealed=[]))
                other.commit()

            assert _fog_row(db, page.id).shape == "square"
        finally:
            db.close()
            other.close()

    def test_strokes_add_up(self, halved):
        halved.paint(halved.table.cogm, reveal=[[1, 0], [1, 0]])
        assert halved.paint(hide=[[0, 0], [7, 7]])["revealed"] == [[1, 0]]

    @pytest.mark.parametrize(
        "bad", [{"shape": "circle"}, {"size": 0}, {"size": 0.001}, {"size": 2}, {"offset_x": 5}]
    )
    def test_a_grid_that_makes_no_sense_is_refused(self, page, bad):
        page.fog(expect=422, **bad)

    def test_too_many_cells_are_refused(self, halved, monkeypatch):
        monkeypatch.setattr("backend.routers.campaigns.wiki_fog.MAX_CELLS", 2)
        halved.paint(reveal=[[1, 0], [2, 0]], expect=400)
        halved.paint(reveal=[[9999, 0]], expect=422)

    def test_a_player_cannot_swap_the_map_under_it(self, halved, tmp_path):
        table = halved.table
        other = MapPage(table, tmp_path).map.id
        table.call("PATCH", halved.url, table.player, 403, map_id=other)
        table.call("PATCH", halved.url, table.player, 403, map_id="")
        table.call("PATCH", halved.url, table.player, 200, body="We went *west*")
        table.call("PATCH", halved.url, table.cogm, 200, map_id=other)
        assert halved.read(table.owner)["fog"]["revealed"] == [[0, 0]]

    def test_a_personal_campaign_has_nobody_to_hide_from(self, table, tmp_path):
        page = MapPage(table, tmp_path)
        db = SessionLocal()
        from backend.models import Campaign

        db.query(Campaign).filter_by(id=table.id).update({"is_gm_campaign": False})
        db.commit()
        db.close()
        page.fog(expect=400)

    def test_it_says_where_the_whole_map_is_still_open(self, page):
        table = page.table
        db = SessionLocal()
        row = db.query(CampaignResource).filter_by(resource_id=page.map.id).one().id
        db.close()
        assert page.fog()["open_resource_id"] == row
        table.call("PATCH", f"/resources/{row}", table.owner, visibility="gm")
        assert page.fog()["open_resource_id"] is None

    def test_revealing_is_not_an_edit(self, halved):
        before = halved.read(halved.table.owner)["updated_at"]
        halved.paint(reveal=[[1, 0]])
        assert halved.read(halved.table.owner)["updated_at"] == before

    def test_players_are_told_at_once(self, halved, monkeypatch):
        sent = []
        monkeypatch.setattr("backend.events.capture.publish", sent.append)
        halved.paint(reveal=[[1, 0]])
        told = [e for e in sent if e.data.get("id") == halved.id]
        assert [e.type for e in told] == ["note.updated"]
        assert halved.table.player.id in told[0].users


class TestKept:
    def test_through_the_trash(self, halved):
        table = halved.table
        table.call("DELETE", halved.url, table.owner, 204)
        db = SessionLocal()
        assert db.query(WikiMapFog).filter_by(page_id=halved.id).count() == 0
        db.close()
        table.call("POST", f"/wiki/trash/{halved.id}/restore", table.owner)
        assert halved.read(table.owner)["fog"]["revealed"] == [[0, 0]]
        assert halved.read(table.player)["map"]["source"] == "fogged"

    @pytest.mark.parametrize("kind,name", [("json", "wiki.json"), ("md", "wiki.zip")])
    def test_through_an_export(self, halved, kind, name):
        table = halved.table
        data = table.client.get(
            table.url(f"/wiki/export?format={kind}"), headers=table.owner.headers
        ).content
        sent = table.client.post(
            table.url("/wiki/import"),
            files={"file": (name, data)},
            headers=table.owner.headers,
        )
        assert sent.status_code < 300, sent.text
        db = SessionLocal()
        copy = (
            db.query(WikiPage)
            .filter(WikiPage.campaign_id == table.id, WikiPage.id != halved.id)
            .filter_by(page_type="map")
            .one()
        )
        fog = copy.map_fog
        assert (fog.enabled, fog.shape, fog.size) == (True, "square", 0.5)
        assert clean_cells(fog.revealed) == [(0, 0)]
        db.close()


class TestGrid:
    @pytest.mark.parametrize("shape", map_fog.SHAPES)
    def test_a_cell_holds_its_own_middle_and_corners_meet(self, shape):
        grid = Grid(shape, 0.07, 0.013, -0.02)
        corners = {}
        for column in range(-3, 9):
            for row in range(-3, 9):
                cell = (column, row)
                x, y = grid.centre(cell)
                assert grid.cell_at(x, y) == cell
                for cx, cy in grid.corners(cell):
                    # Just inside its own corner is still this cell.
                    inside = (cx + (x - cx) * 0.02, cy + (y - cy) * 0.02)
                    assert grid.cell_at(*inside) == cell
                    corners.setdefault((round(cx, 6), round(cy, 6)), []).append(cell)
        # Away from the edges every corner is shared: no gaps between cells.
        most = 4 if shape == "square" else 3
        assert max(len(cells) for cells in corners.values()) == most

    def test_cells_that_are_not_cells_are_dropped(self):
        raw = [[1, 2], [1, 2], [True, 0], ["1", 2], [1], [1.0, 2], [10**9, 0], None, "ab"]
        assert clean_cells(raw) == [(1, 2)]
        assert clean_cells("nonsense") == clean_cells(None) == []

    def test_a_file_that_is_no_picture(self, tmp_path):
        path = tmp_path / "broken.png"
        path.write_bytes(b"not a picture")
        assert map_fog.aspect(str(path), True) is None
        with pytest.raises(map_fog.FogError):
            map_fog.fogged_picture(str(path), Grid("hex", 0.1, 0, 0), [], upright=True)

    def test_a_picture_too_large_to_draw(self, tmp_path, monkeypatch):
        path = tmp_path / "huge.png"
        _picture().save(path)
        monkeypatch.setattr(map_fog, "_MAX_PIXELS", 100)
        with pytest.raises(map_fog.FogError, match="too large"):
            map_fog.fogged_picture(str(path), Grid("hex", 0.1, 0, 0), [], upright=True)


class TestImportedFog:
    def test_what_cannot_be_read_hides_the_whole_map(self):
        from backend.routers.campaigns._wiki_map_io import clean_import_fog

        nothing = {"enabled": True, "revealed": []}
        assert clean_import_fog(None) is None and clean_import_fog("") is None
        for bad in ("{", "[" * 100_000, 7, {}, {"shape": "hex"}, {"shape": "blob", "size": 0.1}):
            assert clean_import_fog(bad) == nothing
        kept = clean_import_fog({"shape": "hex", "size": 0.1, "revealed": [[1, 1], "x"]})
        assert kept["revealed"] == [[1, 1]] and kept["enabled"]

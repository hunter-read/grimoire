"""Share links to a character's portrait and to campaign tokens (issue #1158).

What these add to the library types: the link follows the current picture, a
portrait is served framed, and access runs through the character or campaign.
"""
import io
import os
import uuid

import pytest
from PIL import Image

from backend.config import CHARACTER_PORTRAIT_DIR, SessionLocal
from backend.models import Campaign, CampaignMember, Character
from backend.services.share_links import RESOURCE_TYPES, content, pictures
from backend.tests.share_link_helpers import create, set_role_default, token_of

pytest_plugins = ["backend.tests.share_link_helpers"]

RED, GREEN, BLUE = (200, 0, 0), (0, 200, 0), (0, 0, 200)


def _image(size=(100, 300), bands=(RED, GREEN, BLUE), fmt="PNG", **save) -> bytes:
    """A picture in equal horizontal bands, so a crop shows where it was taken."""
    img = Image.new("RGB", size)
    height = size[1] // len(bands)
    for i, colour in enumerate(bands):
        img.paste(colour, (0, i * height, size[0], (i + 1) * height))
    out = io.BytesIO()
    img.save(out, format=fmt, **save)
    return out.getvalue()


def _update(model, row_id, **fields):
    db = SessionLocal()
    db.query(model).filter_by(id=row_id).update(fields)
    db.commit()
    db.close()


def _make_character(user_id, campaign_id=None, name="Vex Ashwood"):
    db = SessionLocal()
    row = Character(user_id=user_id, schema_ref="none", name=name, campaign_id=campaign_id)
    db.add(row)
    db.commit()
    character_id = row.id
    db.close()
    return character_id


def _set_portrait(client, headers, character_id, data=None, mime="image/png"):
    r = client.post(
        f"/api/characters/{character_id}/portrait",
        files={"file": ("p", data if data is not None else _image(), mime)},
        headers=headers,
    )
    assert r.status_code == 200, r.text


def _fetch(client, link, suffix=""):
    return client.get(f"/api/share/{token_of(link)}{suffix}")


def _served(client, link) -> Image.Image:
    r = _fetch(client, link)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png"
    return Image.open(io.BytesIO(r.content)).convert("RGB")


@pytest.fixture
def portrait(client, gm_headers, gm_id):
    """A GM's own character with a portrait: a tall picture in three bands."""
    character_id = _make_character(gm_id)
    _set_portrait(client, gm_headers, character_id)
    return character_id


@pytest.fixture
def group(client, gm_headers, gm_id, player_headers, player_id):
    """A GM's campaign a player has joined: ``(campaign id, member id)``."""
    campaign = client.post(
        "/api/campaigns",
        json={"name": f"Barovia {uuid.uuid4().hex[:6]}", "is_gm_campaign": True},
        headers=gm_headers,
    ).json()
    db = SessionLocal()
    member = CampaignMember(
        campaign_id=campaign["id"],
        user_id=player_id,
        status="accepted",
        character_name="Ireena Kolyana",
    )
    db.add(member)
    db.commit()
    member_id = member.id
    db.close()
    return campaign["id"], member_id


def _set_token(client, headers, path, data=None, mime="image/png"):
    r = client.post(
        f"/api/campaigns/{path}/token",
        files={"file": ("t", data if data is not None else _image((64, 64)), mime)},
        headers=headers,
    )
    assert r.status_code == 200, r.text


class TestPortrait:
    def test_creates_a_link_and_describes_it(self, client, gm_headers, portrait):
        link = create(client, gm_headers, "portrait", portrait).json()
        assert link["state"] == "active"
        assert link["resource_name"] == "Vex Ashwood"
        assert link["file_url"].endswith("/vex-ashwood-portrait.png")
        meta = _fetch(client, link, "/meta").json()
        assert meta["media_kind"] == "image"
        assert meta["media_type"] == "image/png"
        assert meta["file_size"] is None

    def test_without_saved_framing_serves_the_centre_square(self, client, gm_headers, portrait):
        img = _served(client, create(client, gm_headers, "portrait", portrait).json())
        assert img.size == (100, 100)
        assert img.getpixel((50, 5)) == img.getpixel((50, 95)) == GREEN

    def test_serves_the_saved_framing_and_follows_it(self, client, gm_headers, portrait):
        link = create(client, gm_headers, "portrait", portrait).json()
        _update(Character, portrait, portrait_crop={"x": 50, "y": 0, "zoom": 2})
        img = _served(client, link)
        assert img.size == (50, 50)
        assert img.getpixel((25, 45)) == RED
        _update(Character, portrait, portrait_crop={"x": 50, "y": 100, "zoom": 1})
        assert _served(client, link).getpixel((50, 50)) == BLUE

    def test_a_replaced_portrait_is_served_by_the_same_link(self, client, gm_headers, portrait):
        link = create(client, gm_headers, "portrait", portrait).json()
        assert _served(client, link).getpixel((50, 50)) == GREEN
        _set_portrait(
            client, gm_headers, portrait, _image((80, 80), (BLUE,), "JPEG", quality=95), "image/jpeg"
        )
        red, green, blue = _served(client, link).getpixel((40, 40))
        assert blue > 150 and red < 30 and green < 30

    def test_removing_the_portrait_stops_the_link_until_there_is_one(
        self, client, gm_headers, portrait
    ):
        link = create(client, gm_headers, "portrait", portrait).json()
        client.delete(f"/api/characters/{portrait}/portrait", headers=gm_headers)
        assert _fetch(client, link).status_code == 404
        assert _fetch(client, link, "/meta").json() == {"detail": "Not found"}
        listed = client.get("/api/share-links", headers=gm_headers).json()
        assert next(x for x in listed if x["id"] == link["id"])["state"] == "unavailable"
        _set_portrait(client, gm_headers, portrait)
        assert _fetch(client, link).status_code == 200

    def test_deleting_the_character_stops_the_link(self, client, gm_headers, portrait):
        link = create(client, gm_headers, "portrait", portrait).json()
        client.delete(f"/api/characters/{portrait}", headers=gm_headers)
        r = _fetch(client, link)
        assert r.status_code == 404
        assert r.json() == {"detail": "Not found"}

    def test_a_large_portrait_is_shrunk(self, client, gm_headers, portrait):
        _set_portrait(client, gm_headers, portrait, _image((1200, 900)))
        img = _served(client, create(client, gm_headers, "portrait", portrait).json())
        assert img.size == (pictures.PORTRAIT_SIZE, pictures.PORTRAIT_SIZE)

    def test_a_photos_rotation_is_applied_and_its_metadata_dropped(
        self, client, gm_headers, portrait
    ):
        exif = Image.Exif()
        exif[0x0112] = 6  # shown turned a quarter clockwise
        exif[0x010E] = "taken at home"
        photo = _image((300, 100), (RED, BLUE), "JPEG", exif=exif, quality=95)
        _set_portrait(client, gm_headers, portrait, photo, "image/jpeg")
        link = create(client, gm_headers, "portrait", portrait).json()
        # Turned, the red top edge is on the right.
        img = _served(client, link)
        assert img.getpixel((90, 50))[0] > 150 and img.getpixel((10, 50))[2] > 150
        raw = _fetch(client, link).content
        assert b"taken at home" not in raw
        assert not Image.open(io.BytesIO(raw)).getexif()

    def test_transparency_is_kept(self, client, gm_headers, portrait):
        out = io.BytesIO()
        Image.new("RGBA", (40, 40), (10, 20, 30, 0)).save(out, format="PNG")
        _set_portrait(client, gm_headers, portrait, out.getvalue())
        raw = _fetch(client, create(client, gm_headers, "portrait", portrait).json()).content
        assert Image.open(io.BytesIO(raw)).getpixel((5, 5))[3] == 0

    def test_no_portrait_to_share(self, client, gm_headers, gm_id):
        assert create(client, gm_headers, "portrait", _make_character(gm_id)).status_code == 404

    def test_an_oversized_portrait_is_refused(self, client, gm_headers, portrait, monkeypatch):
        monkeypatch.setattr(pictures, "COVER_MAX_SOURCE_PIXELS", 99)
        r = create(client, gm_headers, "portrait", portrait)
        assert r.status_code == 400
        assert "too large" in r.json()["detail"]

    def test_a_portrait_that_no_longer_decodes_is_404(self, client, gm_headers, portrait):
        link = create(client, gm_headers, "portrait", portrait).json()
        with open(os.path.join(CHARACTER_PORTRAIT_DIR, f"{portrait}.png"), "wb") as handle:
            handle.write(b"not a picture")
        assert _fetch(client, link).status_code == 404

    def test_a_portrait_lost_between_the_check_and_the_render(self):
        gone = pictures.SharedPicture("x", pictures.PORTRAIT, "X", "/nowhere/x.png")
        with pytest.raises(pictures.PictureError):
            pictures.picture_png(gone)


class TestPortraitAccess:
    def test_someone_elses_character_reads_as_missing(self, client, gm_headers, player_id):
        character_id = _make_character(player_id)
        refused = create(client, gm_headers, "portrait", character_id)
        assert refused.status_code == 404
        assert refused.json() == create(client, gm_headers, "portrait", "nope").json()

    def test_a_gm_shares_a_party_members_portrait_while_it_is_in_the_campaign(
        self, client, gm_headers, player_headers, player_id, group
    ):
        campaign_id, _member = group
        character_id = _make_character(player_id, campaign_id)
        _set_portrait(client, player_headers, character_id)
        link = create(client, gm_headers, "portrait", character_id).json()
        assert _fetch(client, link).status_code == 200
        _update(Character, character_id, campaign_id=None)
        assert _fetch(client, link).status_code == 404
        _update(Character, character_id, campaign_id=campaign_id)
        assert _fetch(client, link).status_code == 200


class TestCampaignTokens:
    def test_a_members_token(self, client, gm_headers, player_headers, group):
        campaign_id, member_id = group
        _set_token(client, player_headers, f"{campaign_id}/members/{member_id}")
        link = create(client, gm_headers, "member_token", member_id).json()
        assert link["resource_name"] == "Ireena Kolyana"
        assert link["file_url"].endswith("/ireena-kolyana-token.png")
        r = _fetch(client, link)
        assert _served(client, link).size == (64, 64)
        assert r.headers["access-control-allow-origin"] == "*"
        assert _fetch(client, link, "/meta").json()["file_size"] is None

    def test_a_token_without_a_character_name_does_not_name_the_player(
        self, client, gm_headers, player_headers, group
    ):
        campaign_id, member_id = group
        _update(CampaignMember, member_id, character_name=None)
        _set_token(client, player_headers, f"{campaign_id}/members/{member_id}")
        link = create(client, gm_headers, "member_token", member_id).json()
        assert link["resource_name"] == "Token"
        assert link["file_url"].endswith("/token.png")

    def test_a_replaced_token_and_a_removed_one(self, client, gm_headers, group):
        campaign_id, member_id = group
        path = f"{campaign_id}/members/{member_id}"
        _set_token(client, gm_headers, path)
        link = create(client, gm_headers, "member_token", member_id).json()
        _set_token(client, gm_headers, path, _image((32, 48), (BLUE,), "WEBP"), "image/webp")
        # Still the PNG its URL says it is, and all of it.
        img = _served(client, link)
        assert img.size == (32, 48)
        assert img.getpixel((16, 24))[2] > 150
        meta = _fetch(client, link, "/meta").json()
        assert (meta["media_type"], meta["file_size"]) == ("image/png", None)
        client.delete(f"/api/campaigns/{path}/token", headers=gm_headers)
        assert _fetch(client, link).status_code == 404

    def test_a_converted_token_is_shrunk_and_loses_its_metadata(self, client, gm_headers, group):
        campaign_id, member_id = group
        exif = Image.Exif()
        exif[0x010E] = "taken at home"
        photo = _image((2048, 1024), (RED,), "JPEG", exif=exif)
        _set_token(client, gm_headers, f"{campaign_id}/members/{member_id}", photo, "image/jpeg")
        link = create(client, gm_headers, "member_token", member_id).json()
        assert link["file_url"].endswith("-token.png")
        assert _served(client, link).size == (pictures.TOKEN_SIZE, pictures.TOKEN_SIZE // 2)
        assert b"taken at home" not in _fetch(client, link).content

    def test_a_png_is_made_afresh_too(self, client, gm_headers, group):
        """As is whatever was sent as one: the type is the sender's word."""
        from PIL import PngImagePlugin

        campaign_id, member_id = group
        notes = PngImagePlugin.PngInfo()
        notes.add_text("Comment", "taken at home")
        exif = Image.Exif()
        exif[0x010E] = "taken at home"
        link = None
        for data in (
            _image((64, 64), pnginfo=notes),
            _image((64, 64), (RED,), "JPEG", exif=exif),
        ):
            assert b"taken at home" in data
            _set_token(client, gm_headers, f"{campaign_id}/members/{member_id}", data)
            link = link or create(client, gm_headers, "member_token", member_id).json()
            shared = _fetch(client, link).content
            assert shared.startswith(b"\x89PNG\r\n\x1a\n")
            assert b"taken at home" not in shared

    def test_a_16_bit_grey_keeps_its_shade(self, client, gm_headers, group):
        campaign_id, member_id = group
        out = io.BytesIO()
        Image.new("I;16", (32, 32), 40000).save(out, format="PNG")
        _set_token(client, gm_headers, f"{campaign_id}/members/{member_id}", out.getvalue())
        link = create(client, gm_headers, "member_token", member_id).json()
        shade = _served(client, link).convert("RGB").getpixel((16, 16))
        assert shade == (156, 156, 156)

    def test_a_token_that_is_no_picture_cannot_be_shared(self, client, gm_headers, group):
        campaign_id, member_id = group
        _set_token(client, gm_headers, f"{campaign_id}/members/{member_id}")
        db = SessionLocal()
        path = pictures.load(db, "member_token", member_id).filepath
        db.close()
        with open(path, "wb") as handle:
            handle.write(b"not a picture")
        assert create(client, gm_headers, "member_token", member_id).status_code == 400

    def test_the_creator_leaving_the_campaign_stops_the_link(
        self, client, player_headers, group
    ):
        campaign_id, member_id = group
        _set_token(client, player_headers, f"{campaign_id}/members/{member_id}")
        set_role_default("player", True)
        link = create(client, player_headers, "member_token", member_id).json()
        assert _fetch(client, link).status_code == 200
        _update(CampaignMember, member_id, status="invited")
        assert _fetch(client, link).status_code == 404

    def test_an_owners_token(self, client, gm_headers, player_headers, player_id):
        campaign = client.post(
            "/api/campaigns",
            json={"name": "Solo Strahd", "is_gm_campaign": False},
            headers=player_headers,
        ).json()
        _set_token(client, player_headers, f"{campaign['id']}/owner")
        set_role_default("player", True)
        link = create(client, player_headers, "owner_token", campaign["id"]).json()
        assert link["resource_name"] == "Solo Strahd"
        assert _fetch(client, link).status_code == 200
        # A GM who is not in the campaign cannot share it.
        assert create(client, gm_headers, "owner_token", campaign["id"]).status_code == 403
        _update(Campaign, campaign["id"], owner_token_path=None)
        assert _fetch(client, link).status_code == 404

    @pytest.mark.parametrize("kind", ["portrait", "member_token", "owner_token"])
    def test_unknown_ids_are_404(self, client, gm_headers, kind):
        assert create(client, gm_headers, kind, "nope").status_code == 404

    def test_a_token_whose_file_is_gone_has_no_size(self):
        gone = pictures.SharedPicture("x", pictures.MEMBER_TOKEN, "X", "/nowhere/x.png")
        assert gone.file_size is None


class TestApiKeys:
    @pytest.mark.parametrize(
        ("kind", "area", "other"),
        [
            ("portrait", "characters", "campaigns"),
            ("member_token", "campaigns", "characters"),
            ("owner_token", "campaigns", "tokens"),
        ],
    )
    def test_a_key_needs_read_on_the_pictures_area(
        self, client, admin_headers, admin_id, kind, area, other
    ):
        campaign = client.post(
            "/api/campaigns", json={"name": "Keyed", "is_gm_campaign": False}, headers=admin_headers
        ).json()
        if kind == "portrait":
            target = _make_character(admin_id)
            _set_portrait(client, admin_headers, target)
        elif kind == "owner_token":
            target = campaign["id"]
            _set_token(client, admin_headers, f"{target}/owner")
        else:
            db = SessionLocal()
            member = CampaignMember(
                campaign_id=campaign["id"], user_id=admin_id, status="accepted"
            )
            db.add(member)
            db.commit()
            target = member.id
            db.close()
            _set_token(client, admin_headers, f"{campaign['id']}/members/{target}")

        def key(permission):
            r = client.post(
                "/api/api-keys",
                json={"name": "k", "permissions": {"share-links": "write", permission: "read"}},
                headers=admin_headers,
            )
            assert r.status_code == 201, r.text
            return {"X-API-Key": r.json()["key"]}

        refused = create(client, key(other), kind, target)
        assert refused.status_code == 403
        assert f"'{area}'" in refused.json()["detail"]
        assert create(client, key(area), kind, target).status_code == 200


class TestFraming:
    def test_anything_malformed_is_centred(self):
        assert pictures.framing(None) == (50, 50, 1)
        assert pictures.framing({"x": "left", "y": float("nan"), "zoom": True}) == (50, 50, 1)

    def test_out_of_range_values_are_clamped(self):
        assert pictures.framing({"x": -5, "y": 400, "zoom": 99}) == (0, 100, 4)

    def test_the_box_matches_the_browsers(self):
        # In a 100 px frame the browser shifts a 200x100 picture by 25 (25% of the
        # 100 px that overflow). Doubled about the point 25% across, the frame
        # then shows 50 px starting 12.5 further in: 37.5.
        assert pictures.crop_box(200, 100, (25, 75, 2)) == (38, 38, 88, 88)
        assert pictures.crop_box(1, 1, (50, 50, 4)) == (0, 0, 1, 1)

    def test_every_type_has_an_api_key_area(self):
        assert set(content.AREAS) == set(RESOURCE_TYPES)

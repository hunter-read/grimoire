"""Connector add-ons: the manifest, templates, files and addresses, without HTTP."""
import io
import json
import ipaddress
import os
import socket

import pytest
from PIL import Image
from pydantic import ValidationError

from backend import config
from backend.addons.connector_manifest import AcceptSpec, placeholders
from backend.addons.manifest import AddonManifest
from backend.services.connectors import addresses, templates
from backend.services.connectors.content import FilePart, fit, image_format
from backend.services.connectors.errors import ConnectorError


def _manifest(**connector) -> dict:
    base = {
        "auth": {"header": "X-API-Key"},
        "test": {"path": "/api/me"},
        "targets": {"room": {"label": "Room", "path": "/api/rooms", "list": "$.rooms[*]"}},
        "sends": {
            "token": {
                "targets": {"room": "optional"},
                "steps": [
                    {
                        "path": "/api/upload",
                        "multipart": {"file": "{files.image}", "name": "{item.name}"},
                        "save": {"id": "$.id"},
                    }
                ],
                "remember": "{saved.id}",
            }
        },
    }
    base.update(connector)
    return {"id": "vtt", "name": "VTT", "version": "1.0.0", "kind": "connector", "connector": base}


def _load(data: dict) -> AddonManifest:
    return AddonManifest.model_validate(data)


class TestManifest:
    def test_valid_connector_loads(self):
        m = _load(_manifest())
        assert m.is_connector and m.target == "connector"
        assert m.connector.sends["token"].steps[0].save == {"id": "$.id"}

    def test_a_connector_may_not_have_a_script(self):
        data = _manifest()
        data["script"] = {"entry": "run.py"}
        with pytest.raises(ValidationError, match="cannot have a script"):
            _load(data)

    def test_needs_its_block(self):
        data = _manifest()
        del data["connector"]
        with pytest.raises(ValidationError, match="needs a 'connector' block"):
            _load(data)

    def test_only_a_connector_has_the_block(self):
        data = _manifest()
        data["kind"] = "scraper"
        with pytest.raises(ValidationError):
            _load(data)

    def test_unknown_kind_of_content(self):
        data = _manifest()
        data["connector"]["sends"]["spell"] = data["connector"]["sends"].pop("token")
        with pytest.raises(ValidationError, match="cannot send 'spell'"):
            _load(data)

    @pytest.mark.parametrize(
        "template,message",
        [
            ("{nope.x}", "unknown placeholder"),
            ("{item.secret}", "no field 'item.secret'"),
            ("{targets.world}", "target 'world' it does not list"),
            ("{options.size}", "option 'size' it does not declare"),
            ("{saved.other}", "'saved.other' no step saves"),
            ("{remote.name}", "only 'remote.id'"),
        ],
    )
    def test_placeholders_are_checked(self, template, message):
        data = _manifest()
        data["connector"]["sends"]["token"]["steps"][0]["multipart"]["name"] = template
        with pytest.raises(ValidationError, match=message):
            _load(data)

    def test_a_file_cannot_go_in_json(self):
        data = _manifest()
        step = data["connector"]["sends"]["token"]["steps"][0]
        del step["multipart"]
        step["json"] = {"file": "{files.image}"}
        with pytest.raises(ValidationError, match="only be sent as a multipart field"):
            _load(data)

    def test_a_file_must_be_the_whole_field(self):
        data = _manifest()
        data["connector"]["sends"]["token"]["steps"][0]["multipart"]["file"] = "x{files.image}"
        with pytest.raises(ValidationError, match="must be just the file"):
            _load(data)

    @pytest.mark.parametrize("path", ["api/x", "//evil.example/x", "/x?y=1", "/x#y", "/a\\b"])
    def test_paths_stay_on_the_address(self, path):
        data = _manifest()
        data["connector"]["sends"]["token"]["steps"][0]["path"] = path
        with pytest.raises(ValidationError, match="single '/'"):
            _load(data)

    @pytest.mark.parametrize("header", ["Host", "Cookie", "content-type", "X Key", ""])
    def test_header_must_be_a_plain_one(self, header):
        with pytest.raises(ValidationError, match="auth.header"):
            _load(_manifest(auth={"header": header}))

    def test_fixed_address_is_https(self):
        with pytest.raises(ValidationError, match="https"):
            _load(_manifest(address={"fixed": "http://api.example.com"}))

    def test_update_needs_remember(self):
        data = _manifest()
        send = data["connector"]["sends"]["token"]
        send["update"] = [{"method": "PUT", "path": "/api/x/{remote.id}", "json": {}}]
        del send["remember"]
        with pytest.raises(ValidationError, match="'update' steps need 'remember'"):
            _load(data)

    def test_get_has_no_body(self):
        data = _manifest()
        step = data["connector"]["sends"]["token"]["steps"][0]
        step["method"] = "GET"
        with pytest.raises(ValidationError, match="has no body"):
            _load(data)

    def test_select_option_needs_choices(self):
        data = _manifest()
        data["connector"]["sends"]["token"]["options"] = {"size": {"label": "S", "type": "select"}}
        with pytest.raises(ValidationError, match="needs 'choices'"):
            _load(data)

    def test_convert_must_be_a_format_it_takes(self):
        with pytest.raises(ValidationError, match="must be one of its formats"):
            AcceptSpec(formats=["png"], convert="webp")

    def test_bad_key_pattern(self):
        with pytest.raises(ValidationError, match="does not compile"):
            _load(_manifest(auth={"header": "X-API-Key", "pattern": "("}))

    def test_unknown_target_in_send(self):
        data = _manifest()
        data["connector"]["sends"]["token"]["targets"] = {"world": "required"}
        with pytest.raises(ValidationError, match="unknown target 'world'"):
            _load(data)

    def test_when_must_name_a_value(self):
        data = _manifest()
        data["connector"]["sends"]["token"]["steps"][0]["when"] = "targets"
        with pytest.raises(ValidationError, match="must name a value"):
            _load(data)

    def test_placeholders_listing(self):
        assert placeholders({"a": ["{item.name}", {"{targets.room}": 1}]}) == [
            "item.name",
            "targets.room",
        ]


class TestTemplates:
    find = staticmethod(
        templates.lookup_in(
            {"item": {"name": "Cave", "n": 3, "list": [1, 2], "flag": True}, "targets": {"x": "a/b"}}
        )
    )

    def test_whole_placeholder_keeps_its_type(self):
        assert templates.render("{item.list}", self.find) == [1, 2]
        assert templates.render("{item.n}", self.find) == 3
        assert templates.render("{item.missing}", self.find) is None

    def test_mixed_text(self):
        assert templates.render("Map: {item.name} ({item.n})", self.find) == "Map: Cave (3)"
        assert templates.render_text("{item.flag}/{item.list}", self.find) == "true/[1,2]"

    def test_nested(self):
        out = templates.render({"a": ["{item.name}", {"b": "{item.n}"}], "c": None}, self.find)
        assert out == {"a": ["Cave", {"b": 3}], "c": None}

    def test_path_values_are_one_segment(self):
        assert templates.render_path("/x/{targets.x}/y", self.find) == "/x/a%2Fb/y"

    @pytest.mark.parametrize("value", ["", ".", ".."])
    def test_path_refuses_empty_and_dots(self, value):
        find = templates.lookup_in({"targets": {"x": value}})
        with pytest.raises(ConnectorError, match="pick one first"):
            templates.render_path("/x/{targets.x}", find)

    def test_file_cannot_be_text(self):
        part = FilePart(filename="a.png", mime="image/png", format="png", data=b"x")
        with pytest.raises(ConnectorError):
            templates.as_text(part)


def _png(size=(64, 64), mode="RGBA") -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, (200, 10, 10, 255) if mode == "RGBA" else (200, 10, 10)).save(out, "PNG")
    return out.getvalue()


def _noisy_png(size) -> bytes:
    img = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


class TestFit:
    def test_accepted_file_is_unchanged(self):
        part = FilePart(filename="t.png", mime="image/png", format="png", data=_png())
        assert fit(part, AcceptSpec(formats=["png"]), "VTT") is part

    def test_no_accept_means_anything(self):
        part = FilePart(filename="t.bmp", mime="image/bmp", format="bmp", data=b"x")
        assert fit(part, None, "VTT") is part

    def test_converts_an_image_it_does_not_take(self):
        part = FilePart(filename="t.png", mime="image/png", format="png", data=_png())
        out = fit(part, AcceptSpec(formats=["webp"], convert="webp"), "VTT")
        assert out.format == "webp" and out.filename == "t.webp"
        assert image_format(out.data) == "webp"

    def test_converts_to_jpeg_from_alpha(self):
        part = FilePart(filename="t.png", mime="image/png", format="png", data=_png())
        out = fit(part, AcceptSpec(formats=["jpeg"], convert="jpeg"), "VTT")
        assert out.filename == "t.jpg" and image_format(out.data) == "jpeg"

    def test_scales_down_to_fit(self):
        data = _noisy_png((900, 900))
        part = FilePart(filename="big.png", mime="image/png", format="png", data=data)
        out = fit(part, AcceptSpec(formats=["png", "webp"], max_mb=0.2, convert="webp"), "VTT")
        assert out.size() <= 0.2 * 1024 * 1024

    def test_refuses_a_format_without_convert(self):
        part = FilePart(filename="song.flac", mime="audio/flac", format="flac", data=b"x")
        with pytest.raises(ConnectorError, match="takes MP3, OGG or WAV files, and song.flac is FLAC"):
            fit(part, AcceptSpec(formats=["mp3", "ogg", "wav"]), "VTT")

    def test_refuses_too_large(self):
        part = FilePart(filename="song.mp3", mime="audio/mpeg", format="mp3", data=b"x" * 3_000_000)
        with pytest.raises(ConnectorError, match="over the 1 MB"):
            fit(part, AcceptSpec(formats=["mp3"], max_mb=1), "VTT")

    def test_unreadable_picture(self):
        part = FilePart(filename="t.png", mime="image/png", format="png", data=b"not a png")
        with pytest.raises(ConnectorError, match="not a picture Grimoire can convert"):
            fit(part, AcceptSpec(formats=["webp"], convert="webp"), "VTT")

    def test_file_part_on_disk(self, tmp_path):
        path = tmp_path / "a.bin"
        path.write_bytes(b"abc")
        part = FilePart(filename="a.bin", mime="x/y", format="bin", path=str(path))
        assert part.size() == 3 and part.read() == b"abc"


class TestAddresses:
    @pytest.mark.parametrize(
        "given,expected",
        [
            ("https://VTT.Example.com/", "https://vtt.example.com"),
            ("http://cozyvtt-backend:4000", "http://cozyvtt-backend:4000"),
            (" https://host/sub/path/ ", "https://host/sub/path"),
            ("https://[::1]:8443", "https://[::1]:8443"),
        ],
    )
    def test_normalize(self, given, expected):
        assert addresses.normalize(given) == expected

    @pytest.mark.parametrize(
        "given,message",
        [
            ("", "Enter the service"),
            ("ftp://host", "http:// or https://"),
            ("https://user:pw@host", "not in the address"),
            ("https://host/?a=1", "query"),
            ("https://host:99999", "not a valid URL"),
        ],
    )
    def test_normalize_refuses(self, given, message):
        with pytest.raises(ConnectorError, match=message):
            addresses.normalize(given)

    def test_user_address_must_be_https(self):
        with pytest.raises(ConnectorError, match="must use https"):
            addresses.assert_public("http://vtt.example.com")

    def test_user_address_must_be_public(self, monkeypatch):
        monkeypatch.setattr(addresses, "resolve", lambda h, p: [ipaddress.ip_address("10.0.0.5")])
        with pytest.raises(ConnectorError, match="private network"):
            addresses.assert_public("https://vtt.example.com")

    def test_public_user_address_passes(self, monkeypatch):
        monkeypatch.setattr(addresses, "resolve", lambda h, p: [ipaddress.ip_address("93.184.216.34")])
        addresses.assert_public("https://vtt.example.com")

    def test_unresolvable_address(self, monkeypatch):
        def fail(h, p):
            raise socket.gaierror("nope")

        monkeypatch.setattr(addresses, "resolve", fail)
        with pytest.raises(ConnectorError, match="Could not find"):
            addresses.assert_public("https://nowhere.invalid")

    def test_pinned_addresses(self, monkeypatch):
        monkeypatch.setattr(
            config,
            "CONNECTOR_ADDRESSES",
            '{"vtt": "http://cozy:4000/", "bad": "ftp://x", "other": "https://o"}',
        )
        assert addresses._pinned() == {
            "vtt": ("http://cozy:4000", None),
            "other": ("https://o", None),
        }

    def test_pinned_addresses_with_a_public_one(self, monkeypatch):
        monkeypatch.setattr(
            config,
            "CONNECTOR_ADDRESSES",
            json.dumps(
                {
                    "vtt": {"address": "http://cozy:4000", "public_address": "https://vtt.example.com/"},
                    "plain": {"address": "http://cozy:5000"},
                    "bad": {"public_address": "https://x"},
                }
            ),
        )
        assert addresses._pinned() == {
            "vtt": ("http://cozy:4000", "https://vtt.example.com"),
            "plain": ("http://cozy:5000", None),
        }

    def test_fixed_service_has_no_separate_public_address(self):
        manifest = _load(_manifest(address={"fixed": "https://api.example.com"}))
        assert addresses.instance_public_address(None, manifest) == (None, True)  # type: ignore[arg-type]

    @pytest.mark.parametrize("raw", ["not json", "[1, 2]"])
    def test_pinned_addresses_ignore_bad_values(self, monkeypatch, raw):
        monkeypatch.setattr(config, "CONNECTOR_ADDRESSES", raw)
        assert addresses._pinned() == {}

"""Connector add-ons end to end: saving a key, listing targets, sending each kind.

The other service is a fake answering through ``httpx.MockTransport``, shaped
like CozyVTT, so every request Grimoire makes can be checked: where it went,
what it carried, and that the key travelled only in its header.
"""
import ipaddress
import json
import uuid

import httpx
import pytest
import yaml
from PIL import Image

from backend import token_vault
from backend.addons import registry
from backend.config import SessionLocal
from backend.models import ConnectorConnection, ConnectorSend
from backend.services.connectors import addresses, client as connector_client, connections, engine
from backend.tests.conftest import make_audio, make_map, make_token

KEY = "cozy_" + "A" * 30
OTHER_KEY = "cozy_" + "B" * 30
INSTANCE = "http://cozy.internal:4000"

UPLOAD = "/api/assets/upload"

COZY = {
    "id": "cozy",
    "name": "Cozy",
    "version": "1.0.0",
    "kind": "connector",
    "connector": {
        "address": {"label": "Cozy address"},
        "auth": {"header": "X-API-Key", "pattern": "cozy_[A-Za-z0-9_-]{20,}", "help_url": "/profile"},
        "test": {"path": "/api/campaigns", "account": "$.account"},
        "error_message": "$.message",
        "targets": {
            "campaign": {
                "label": "Campaign",
                "path": "/api/campaigns",
                "list": "$.campaigns[*]",
                "detail": "@.userRole",
            },
            "gm_campaign": {
                "label": "Campaign",
                "path": "/api/campaigns",
                "list": "$.campaigns[?(@.userRole == 'GM')]",
            },
        },
        "sends": {
            "map": {
                "targets": {"gm_campaign": "required"},
                "options": {
                    "grid_size": {"label": "Grid", "type": "number", "default": 70, "min": 10, "max": 500},
                    "object_walls": {"label": "Objects", "type": "boolean", "default": True},
                },
                "steps": [
                    {
                        "path": "/api/campaigns/{targets.gm_campaign}/maps/import-uvtt",
                        "multipart": {
                            "file": "{files.uvtt}",
                            "name": "{item.name}",
                            "gridSize": "{options.grid_size}",
                            "includeObjectWalls": "{options.object_walls}",
                        },
                        "save": {"map_id": "$.map.id"},
                    }
                ],
                "link": "{address}/campaigns/{targets.gm_campaign}",
            },
            "token": {
                "targets": {"campaign": "optional"},
                "accept": {"image": {"formats": ["webp"], "max_mb": 5, "convert": "webp"}},
                "steps": [
                    {
                        "path": UPLOAD,
                        "when": "targets.campaign",
                        "multipart": {
                            "file": "{files.image}",
                            "type": "TOKEN",
                            "scope": "CAMPAIGN",
                            "campaignId": "{targets.campaign}",
                        },
                    },
                    {
                        "path": UPLOAD,
                        "unless": "targets.campaign",
                        "multipart": {"file": "{files.image}", "type": "TOKEN", "scope": "USER"},
                    },
                ],
            },
            "audio": {
                "accept": {"audio": {"formats": ["mp3", "ogg", "wav"], "max_mb": 20}},
                "steps": [
                    {
                        "path": UPLOAD,
                        "multipart": {"file": "{files.audio}", "type": "AUDIO", "name": "{item.name}"},
                    }
                ],
            },
            "handout": {
                "targets": {"gm_campaign": "required"},
                "steps": [
                    {
                        "path": "/api/assets/documents",
                        "json": {"name": "{item.name}", "content": "{item.markdown}"},
                        "save": {"asset_id": "$.asset.id"},
                    },
                    {
                        "path": "/api/campaigns/{targets.gm_campaign}/documents",
                        "json": {"assetId": "{saved.asset_id}"},
                    },
                ],
                "remember": "{saved.asset_id}",
                "update": [
                    {
                        "method": "PUT",
                        "path": "/api/assets/documents/{remote.id}/content",
                        "json": {"content": "{item.markdown}"},
                    }
                ],
            },
            "character": {
                "targets": {"campaign": "optional"},
                "accept": {"token": {"formats": ["png", "webp"], "max_mb": 5, "convert": "webp"}},
                "steps": [
                    {
                        "path": UPLOAD,
                        "when": "files.token",
                        "multipart": {"file": "{files.token}", "type": "TOKEN"},
                        "save": {"token_id": "$.asset.id"},
                    },
                    {
                        "path": "/api/characters",
                        "json": {
                            "name": "{item.name}",
                            "campaignId": "{targets.campaign}",
                            "tokenImageUrl": "{saved.token_id}",
                            "data": {"sections": "{item.sections}"},
                        },
                        "save": {"character_id": "$.character.id"},
                    },
                ],
                "remember": "{saved.character_id}",
                "update": [
                    {
                        "method": "PUT",
                        "path": "/api/characters/{remote.id}",
                        "json": {"name": "{item.name}", "data": {"sections": "{item.sections}"}},
                    }
                ],
            },
        },
    },
}

CAMPAIGNS = {
    "account": "cozy-user",
    "campaigns": [
        {"id": "c-gm", "name": "Dragon Heist", "userRole": "GM"},
        {"id": "c-pl", "name": "Curse", "userRole": "PLAYER"},
    ],
}


class FakeCozy:
    """Answers like CozyVTT. ``routes`` maps (method, path) to a response maker."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.bodies: list[bytes] = []
        self.routes = {
            ("GET", "/api/campaigns"): lambda r: httpx.Response(200, json=CAMPAIGNS),
            ("POST", UPLOAD): lambda r: httpx.Response(201, json={"asset": {"id": f"a-{uuid.uuid4().hex[:6]}"}}),
            ("POST", "/api/campaigns/c-gm/maps/import-uvtt"): lambda r: httpx.Response(
                201, json={"map": {"id": "m-1"}}
            ),
            ("POST", "/api/assets/documents"): lambda r: httpx.Response(201, json={"asset": {"id": "doc-1"}}),
            ("POST", "/api/campaigns/c-gm/documents"): lambda r: httpx.Response(201, json={}),
            ("PUT", "/api/assets/documents/doc-1/content"): lambda r: httpx.Response(200, json={}),
            ("POST", "/api/characters"): lambda r: httpx.Response(201, json={"character": {"id": "ch-1"}}),
            ("PUT", "/api/characters/ch-1"): lambda r: httpx.Response(200, json={}),
        }

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = request.read()
        self.requests.append(request)
        self.bodies.append(body)
        make = self.routes.get((request.method, request.url.path))
        if make is None:
            return httpx.Response(404, json={"message": "Not here"})
        return make(request)

    def last(self, method: str, path: str) -> tuple[httpx.Request, bytes]:
        for request, body in zip(reversed(self.requests), reversed(self.bodies)):
            if request.method == method and request.url.path == path:
                return request, body
        raise AssertionError(f"no {method} {path} in {[r.url.path for r in self.requests]}")


@pytest.fixture
def cozy(tmp_path, monkeypatch):
    """The connector installed, its server address set, and the fake service."""
    directory = tmp_path / "add-ons"
    (directory / "cozy").mkdir(parents=True)
    (directory / "cozy" / "cozy.yml").write_text(yaml.safe_dump(COZY))
    monkeypatch.setattr(registry, "ADDONS_DIR", str(directory))
    fake = FakeCozy()

    def opener(endpoint):
        return httpx.Client(transport=httpx.MockTransport(fake.handle), follow_redirects=False)

    monkeypatch.setattr(connections, "open_client", opener)
    monkeypatch.setattr(engine, "open_client", opener)
    db = SessionLocal()
    registry.update_state_for(db, "cozy", instance_address=INSTANCE)
    db.commit()
    db.close()
    yield fake
    db = SessionLocal()
    db.query(ConnectorConnection).delete()
    db.query(ConnectorSend).delete()
    registry.drop_state_for(db, "cozy")
    db.commit()
    db.close()


def _connect(client, headers, key=KEY, address=None, label=None):
    body = {"key": key, "address": address}
    if label is not None:
        body["label"] = label
    return client.post("/api/connectors/cozy/connections", json=body, headers=headers)


def _first(info):
    """The first of a connector's connections: the server's own, when there is one."""
    return info["connections"][0]


def _own(info, address):
    return next(c for c in info["connections"] if c["address"] == address)


@pytest.fixture
def connected(client, admin_headers, cozy):
    resp = _connect(client, admin_headers)
    assert resp.status_code == 200, resp.text
    cozy.requests.clear()
    cozy.bodies.clear()
    return cozy


def _png(path, size=(64, 64)):
    Image.new("RGBA", size, (10, 200, 10, 255)).save(path, "PNG")
    return str(path)


class TestConnections:
    def test_lists_connector_without_a_connection(self, client, player_headers, cozy):
        resp = client.get("/api/connectors", headers=player_headers)
        assert resp.status_code == 200
        (info,) = resp.json()["connectors"]
        assert info["id"] == "cozy" and info["connections"] == []
        assert info["instance_address"] == INSTANCE
        assert info["key_help_url"] == f"{INSTANCE}/profile"
        assert set(info["sends"]) == {"map", "token", "audio", "handout", "character"}
        assert info["sends"]["map"]["targets"]["gm_campaign"] == {"label": "Campaign", "required": True}
        assert info["sends"]["map"]["options"]["grid_size"]["default"] == 70
        # Only an admin learns whether the address is pinned.
        assert info.get("instance_address_pinned") is None

    def test_save_checks_the_key_and_seals_it(self, client, admin_headers, cozy):
        resp = _connect(client, admin_headers)
        assert resp.status_code == 200, resp.text
        assert KEY not in resp.text
        conn = _first(resp.json())
        assert conn["key_hint"] == KEY[-4:]
        assert conn["uses_instance"] is True and conn["address"] == INSTANCE
        assert conn["account"] == "cozy-user"
        request, _ = cozy.last("GET", "/api/campaigns")
        assert request.headers["X-API-Key"] == KEY
        assert str(request.url).startswith(INSTANCE)
        db = SessionLocal()
        row = db.query(ConnectorConnection).one()
        db.close()
        assert KEY not in row.credential_sealed
        assert token_vault.unseal_secret(row.credential_sealed) == KEY

    def test_key_never_listed(self, client, admin_headers, connected):
        assert KEY not in client.get("/api/connectors", headers=admin_headers).text

    def test_refused_key_is_not_saved(self, client, admin_headers, cozy):
        cozy.routes[("GET", "/api/campaigns")] = lambda r: httpx.Response(401, json={"message": "no"})
        resp = _connect(client, admin_headers)
        assert resp.status_code == 502
        assert "refused the key" in resp.json()["detail"]
        db = SessionLocal()
        assert db.query(ConnectorConnection).count() == 0
        db.close()

    @pytest.mark.parametrize("key", ["", "not-a-cozy-key", "cozy_short", "cozy_" + "A" * 20 + " x"])
    def test_key_must_look_like_one(self, client, admin_headers, cozy, key):
        resp = _connect(client, admin_headers, key=key)
        assert resp.status_code in (400, 422)
        assert cozy.requests == []

    def test_saving_again_replaces_the_key(self, client, admin_headers, connected):
        assert _connect(client, admin_headers, key=OTHER_KEY).status_code == 200
        db = SessionLocal()
        rows = db.query(ConnectorConnection).all()
        db.close()
        assert len(rows) == 1 and token_vault.unseal_secret(rows[0].credential_sealed) == OTHER_KEY

    def test_own_address_must_be_public(self, client, admin_headers, cozy, monkeypatch):
        monkeypatch.setattr(addresses, "resolve", lambda h, p: [ipaddress.ip_address("192.168.1.9")])
        resp = _connect(client, admin_headers, address="https://vtt.home.example")
        assert resp.status_code == 400 and "private network" in resp.json()["detail"]
        assert cozy.requests == []

    def test_own_address_must_be_https(self, client, admin_headers, cozy):
        resp = _connect(client, admin_headers, address="http://vtt.example.com")
        assert resp.status_code == 400 and "https" in resp.json()["detail"]

    def test_own_public_address(self, client, player_headers, cozy, monkeypatch):
        monkeypatch.setattr(addresses, "resolve", lambda h, p: [ipaddress.ip_address("93.184.216.34")])
        resp = _connect(client, player_headers, address="https://vtt.example.com/")
        assert resp.status_code == 200, resp.text
        conn = _first(resp.json())
        assert conn["address"] == "https://vtt.example.com" and conn["uses_instance"] is False
        assert str(cozy.last("GET", "/api/campaigns")[0].url).startswith("https://vtt.example.com/")

    def test_instance_address_typed_in_counts_as_instance(self, client, admin_headers, cozy):
        resp = _connect(client, admin_headers, address=INSTANCE + "/")
        assert _first(resp.json())["uses_instance"] is True

    def test_own_addresses_can_be_turned_off(self, client, admin_headers, player_headers, cozy):
        resp = client.patch(
            "/api/connectors/cozy/settings", json={"allow_user_addresses": False}, headers=admin_headers
        )
        assert resp.status_code == 200 and resp.json()["user_addresses"] is False
        resp = _connect(client, player_headers, address="https://vtt.example.com")
        assert resp.status_code == 400 and "only connects to its own" in resp.json()["detail"]

    def test_no_address_anywhere(self, client, admin_headers, cozy):
        client.patch("/api/connectors/cozy/settings", json={"instance_address": ""}, headers=admin_headers)
        resp = _connect(client, admin_headers)
        assert resp.status_code == 400 and "Enter the address" in resp.json()["detail"]

    def test_changed_instance_address_strands_the_key(self, client, admin_headers, connected):
        resp = client.patch(
            "/api/connectors/cozy/settings",
            json={"instance_address": "http://elsewhere:4000"},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert _first(resp.json())["problem"] == "address_changed"
        assert resp.json()["instance_address_pinned"] is False
        token = make_token(filepath=_png_tmp())
        sent = client.post(f"/api/tokens/{token.id}/send/cozy", json={}, headers=admin_headers)
        assert sent.status_code == 400 and "Save your key again" in sent.json()["detail"]
        assert connected.requests == []

    def test_pinned_address_cannot_change(self, client, admin_headers, cozy, monkeypatch):
        from backend import config

        monkeypatch.setattr(config, "CONNECTOR_ADDRESSES", json.dumps({"cozy": "http://pinned:1"}))
        resp = client.patch(
            "/api/connectors/cozy/settings", json={"instance_address": "http://x:2"}, headers=admin_headers
        )
        assert resp.status_code == 400 and "server's configuration" in resp.json()["detail"]

    def test_public_address_carries_the_links(self, client, admin_headers, player_headers, connected, tmp_path):
        resp = client.patch(
            "/api/connectors/cozy/settings",
            json={"instance_public_address": "https://vtt.example.com/"},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        info = resp.json()
        # Saving it strands no key: requests still go to the internal address.
        assert _first(info)["problem"] is None
        assert info["instance_public_address"] == "https://vtt.example.com"
        assert info["instance_public_address_pinned"] is False
        assert info["key_help_url"] == "https://vtt.example.com/profile"
        listed = client.get("/api/connectors", headers=player_headers).json()["connectors"][0]
        assert listed["instance_public_address"] == "https://vtt.example.com"
        assert listed["key_help_url"] == "https://vtt.example.com/profile"
        assert listed.get("instance_public_address_pinned") is None

        m = make_map(filename="cave.png", filepath=_png(tmp_path / "cave.png", (140, 140)))
        sent = client.post(
            f"/api/maps/{m.id}/send/cozy",
            json={"targets": {"gm_campaign": "c-gm"}},
            headers=admin_headers,
        )
        assert sent.status_code == 200, sent.text
        assert sent.json()["link"] == "https://vtt.example.com/campaigns/c-gm"
        request, _ = connected.last("POST", "/api/campaigns/c-gm/maps/import-uvtt")
        assert str(request.url).startswith(INSTANCE)

        cleared = client.patch(
            "/api/connectors/cozy/settings", json={"instance_public_address": ""}, headers=admin_headers
        )
        assert cleared.json()["instance_public_address"] is None
        assert cleared.json()["key_help_url"] == f"{INSTANCE}/profile"

    def test_public_address_is_not_for_own_addresses(self, client, admin_headers, player_headers, cozy, monkeypatch):
        client.patch(
            "/api/connectors/cozy/settings",
            json={"instance_public_address": "https://vtt.example.com"},
            headers=admin_headers,
        )
        monkeypatch.setattr(addresses, "resolve", lambda h, p: [ipaddress.ip_address("93.184.216.34")])
        resp = _connect(client, player_headers, address="https://mine.example.org")
        own = _own(resp.json(), "https://mine.example.org")
        assert own["key_help_url"] == "https://mine.example.org/profile"
        assert own["open_address"] == "https://mine.example.org"
        # The server's own page still opens at its public address.
        assert resp.json()["key_help_url"] == "https://vtt.example.com/profile"
        assert resp.json()["key_help_path"] == "/profile"
        token = make_token(filepath=_png_tmp())
        sent = client.post(f"/api/tokens/{token.id}/send/cozy", json={}, headers=player_headers)
        assert sent.status_code == 200, sent.text

    def test_public_address_must_be_an_address(self, client, admin_headers, cozy):
        resp = client.patch(
            "/api/connectors/cozy/settings",
            json={"instance_public_address": "vtt.example.com"},
            headers=admin_headers,
        )
        assert resp.status_code == 400 and "http" in resp.json()["detail"]

    def test_pinned_public_address(self, client, admin_headers, cozy, monkeypatch):
        from backend import config

        monkeypatch.setattr(
            config,
            "CONNECTOR_ADDRESSES",
            json.dumps({"cozy": {"address": INSTANCE, "public_address": "https://vtt.example.com"}}),
        )
        info = client.get("/api/connectors", headers=admin_headers).json()["connectors"][0]
        assert info["instance_address_pinned"] is True
        assert info["instance_public_address"] == "https://vtt.example.com"
        assert info["instance_public_address_pinned"] is True
        resp = client.patch(
            "/api/connectors/cozy/settings",
            json={"instance_public_address": "https://other.example.com"},
            headers=admin_headers,
        )
        assert resp.status_code == 400 and "server's configuration" in resp.json()["detail"]
        # Sending the value it already has is not a change.
        same = client.patch(
            "/api/connectors/cozy/settings",
            json={"instance_address": INSTANCE, "instance_public_address": "https://vtt.example.com"},
            headers=admin_headers,
        )
        assert same.status_code == 200, same.text

    def test_settings_are_admin_only(self, client, player_headers, cozy):
        resp = client.patch(
            "/api/connectors/cozy/settings", json={"instance_address": "http://x"}, headers=player_headers
        )
        assert resp.status_code == 403

    def test_an_api_key_cannot_save_a_key(self, client, admin_headers, cozy):
        made = client.post(
            "/api/api-keys",
            json={"name": f"k-{uuid.uuid4().hex[:6]}", "permissions": {"*": "write"}},
            headers=admin_headers,
        )
        assert made.status_code == 201, made.text
        resp = _connect(client, {"X-API-Key": made.json()["key"]})
        assert resp.status_code == 403

    def test_test_and_delete(self, client, admin_headers, connected):
        info = client.get("/api/connectors", headers=admin_headers).json()["connectors"][0]
        base = f"/api/connectors/cozy/connections/{_first(info)['id']}"
        resp = client.post(f"{base}/test", headers=admin_headers)
        assert resp.status_code == 200 and _first(resp.json())["checked_at"]
        assert client.delete(base, headers=admin_headers).status_code == 204
        assert client.delete(base, headers=admin_headers).status_code == 404
        resp = client.post(f"{base}/test", headers=admin_headers)
        assert resp.status_code == 404
        token = make_token(filepath=_png_tmp())
        sent = client.post(f"/api/tokens/{token.id}/send/cozy", json={}, headers=admin_headers)
        assert sent.status_code == 400 and "Connect your Cozy account" in sent.json()["detail"]

    def test_unknown_connector(self, client, admin_headers, cozy):
        resp = client.post("/api/connectors/nope/connections", json={"key": KEY}, headers=admin_headers)
        assert resp.status_code == 404

    def test_disabled_connector_is_hidden(self, client, admin_headers, cozy):
        db = SessionLocal()
        registry.update_state_for(db, "cozy", enabled=False)
        db.commit()
        db.close()
        assert client.get("/api/connectors", headers=admin_headers).json()["connectors"] == []
        assert _connect(client, admin_headers).status_code == 400

    def test_unreadable_key_reads_as_problem(self, client, admin_headers, connected):
        db = SessionLocal()
        db.query(ConnectorConnection).update({"credential_sealed": "garbage"})
        db.commit()
        db.close()
        (info,) = client.get("/api/connectors", headers=admin_headers).json()["connectors"]
        assert _first(info)["problem"] == "key_unreadable"

    def test_uninstall_forgets_keys(self, client, admin_headers, connected):
        from backend.addons import install

        db = SessionLocal()
        install.uninstall(db, "cozy")
        assert db.query(ConnectorConnection).count() == 0
        db.close()


class TestTargets:
    def test_lists_campaigns(self, client, admin_headers, connected):
        resp = client.get("/api/connectors/cozy/targets/campaign", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.json()["items"] == [
            {"id": "c-gm", "name": "Dragon Heist", "detail": "GM"},
            {"id": "c-pl", "name": "Curse", "detail": "PLAYER"},
        ]

    def test_filters_to_gm_campaigns(self, client, admin_headers, connected):
        items = client.get("/api/connectors/cozy/targets/gm_campaign", headers=admin_headers).json()["items"]
        assert [i["id"] for i in items] == ["c-gm"]

    def test_unknown_target(self, client, admin_headers, connected):
        assert client.get("/api/connectors/cozy/targets/world", headers=admin_headers).status_code == 404


_TMP = []


def _png_tmp(size=(64, 64)):
    import tempfile

    handle = tempfile.NamedTemporaryFile(suffix=".png", delete=False)
    handle.close()
    _TMP.append(handle.name)
    return _png(handle.name, size)


class TestSendMedia:
    def test_map_goes_as_uvtt(self, client, admin_headers, connected, tmp_path):
        m = make_map(filename="cave.png", filepath=_png(tmp_path / "cave.png", (700, 700)))
        resp = client.post(
            f"/api/maps/{m.id}/send/cozy",
            json={"targets": {"gm_campaign": "c-gm"}, "options": {"grid_size": 100}},
            headers=admin_headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"updated": False, "remote_id": None, "link": f"{INSTANCE}/campaigns/c-gm"}
        request, body = connected.last("POST", "/api/campaigns/c-gm/maps/import-uvtt")
        assert request.headers["X-API-Key"] == KEY
        assert b'name="gridSize"\r\n\r\n100' in body
        assert b'name="includeObjectWalls"\r\n\r\ntrue' in body
        assert b'name="name"\r\n\r\ncave' in body
        assert b'filename="cave.uvtt"' in body and b'"pixels_per_grid"' in body

    def test_map_needs_its_campaign(self, client, admin_headers, connected, tmp_path):
        m = make_map(filepath=_png(tmp_path / "a.png"))
        resp = client.post(f"/api/maps/{m.id}/send/cozy", json={}, headers=admin_headers)
        assert resp.status_code == 400 and "Pick a campaign" in resp.json()["detail"]

    @pytest.mark.parametrize(
        "options,message",
        [
            ({"grid_size": 5}, "out of range"),
            ({"grid_size": "big"}, "must be a number"),
            ({"object_walls": "yes"}, "on or off"),
            ({"colour": 1}, "Unknown option"),
        ],
    )
    def test_map_options_are_checked(self, client, admin_headers, connected, tmp_path, options, message):
        m = make_map(filepath=_png(tmp_path / "a.png"))
        resp = client.post(
            f"/api/maps/{m.id}/send/cozy",
            json={"targets": {"gm_campaign": "c-gm"}, "options": options},
            headers=admin_headers,
        )
        assert resp.status_code == 400 and message in resp.json()["detail"]

    @pytest.mark.parametrize("number", ["NaN", "1e999", "-Infinity"])
    def test_an_option_that_is_no_number_is_refused(
        self, client, admin_headers, connected, tmp_path, number
    ):
        m = make_map(filepath=_png(tmp_path / "a.png"))
        resp = client.post(
            f"/api/maps/{m.id}/send/cozy",
            content='{"targets": {"gm_campaign": "c-gm"}, "options": {"grid_size": %s}}' % number,
            headers={**admin_headers, "Content-Type": "application/json"},
        )
        assert resp.status_code == 400 and "must be a number" in resp.json()["detail"]

    def test_pdf_map_is_refused(self, client, admin_headers, connected, tmp_path):
        path = tmp_path / "atlas.pdf"
        path.write_bytes(b"%PDF-1.4")
        m = make_map(filename="atlas.pdf", filepath=str(path))
        resp = client.post(
            f"/api/maps/{m.id}/send/cozy", json={"targets": {"gm_campaign": "c-gm"}}, headers=admin_headers
        )
        assert resp.status_code == 400

    def test_token_to_own_library_is_converted(self, client, admin_headers, connected, tmp_path):
        t = make_token(filename="orc.png", filepath=_png(tmp_path / "orc.png"))
        resp = client.post(f"/api/tokens/{t.id}/send/cozy", json={}, headers=admin_headers)
        assert resp.status_code == 200, resp.text
        _, body = connected.last("POST", UPLOAD)
        assert b'name="scope"\r\n\r\nUSER' in body
        assert b'filename="orc.webp"' in body and b"campaignId" not in body

    def test_token_to_a_campaign(self, client, admin_headers, connected, tmp_path):
        t = make_token(filepath=_png(tmp_path / "orc.png"))
        resp = client.post(
            f"/api/tokens/{t.id}/send/cozy", json={"targets": {"campaign": "c-pl"}}, headers=admin_headers
        )
        assert resp.status_code == 200
        _, body = connected.last("POST", UPLOAD)
        assert b'name="scope"\r\n\r\nCAMPAIGN' in body and b"c-pl" in body

    def test_unknown_target_is_refused(self, client, admin_headers, connected, tmp_path):
        t = make_token(filepath=_png(tmp_path / "orc.png"))
        resp = client.post(
            f"/api/tokens/{t.id}/send/cozy", json={"targets": {"world": "x"}}, headers=admin_headers
        )
        assert resp.status_code == 400 and "Unknown target" in resp.json()["detail"]

    def test_audio_in_a_format_it_takes(self, client, admin_headers, connected, tmp_path):
        path = tmp_path / "rain.mp3"
        path.write_bytes(b"ID3" + b"\x00" * 64)
        a = make_audio(filename="rain.mp3", filepath=str(path), title="Rain")
        resp = client.post(f"/api/audio/{a.id}/send/cozy", json={}, headers=admin_headers)
        assert resp.status_code == 200, resp.text
        _, body = connected.last("POST", UPLOAD)
        assert b'name="name"\r\n\r\nRain' in body and b'filename="rain.mp3"' in body

    def test_audio_in_another_format_is_refused(self, client, admin_headers, connected, tmp_path):
        path = tmp_path / "rain.flac"
        path.write_bytes(b"fLaC")
        a = make_audio(filename="rain.flac", filepath=str(path))
        resp = client.post(f"/api/audio/{a.id}/send/cozy", json={}, headers=admin_headers)
        assert resp.status_code == 400 and "MP3, OGG or WAV" in resp.json()["detail"]
        assert connected.requests == []

    def test_missing_file(self, client, admin_headers, connected):
        a = make_audio(filepath="/nonexistent/x.mp3")
        assert client.post(f"/api/audio/{a.id}/send/cozy", json={}, headers=admin_headers).status_code == 404

    def test_not_connected(self, client, player_headers, cozy, tmp_path):
        t = make_token(filepath=_png(tmp_path / "orc.png"))
        resp = client.post(f"/api/tokens/{t.id}/send/cozy", json={}, headers=player_headers)
        assert resp.status_code == 400 and "Connect your Cozy account" in resp.json()["detail"]

    def test_connector_without_that_kind(self, client, admin_headers, connected, tmp_path):
        data = json.loads(json.dumps(COZY))
        del data["connector"]["sends"]["token"]
        (registry.addon_dir("cozy") + "/cozy.yml") and open(
            registry.addon_dir("cozy") + "/cozy.yml", "w"
        ).write(yaml.safe_dump(data))
        t = make_token(filepath=_png(tmp_path / "orc.png"))
        resp = client.post(f"/api/tokens/{t.id}/send/cozy", json={}, headers=admin_headers)
        assert resp.status_code == 400 and "does not take tokens" in resp.json()["detail"]


class TestRemoteFailures:
    @pytest.fixture
    def token(self, tmp_path):
        return make_token(filepath=_png(tmp_path / "orc.png"))

    def _send(self, client, headers, token):
        return client.post(f"/api/tokens/{token.id}/send/cozy", json={}, headers=headers)

    def test_refused_key(self, client, admin_headers, connected, token):
        connected.routes[("POST", UPLOAD)] = lambda r: httpx.Response(401, json={"message": "bad"})
        resp = self._send(client, admin_headers, token)
        # Never a 401 of Grimoire's own, which would read as being signed out.
        assert resp.status_code == 502 and "refused the key" in resp.json()["detail"]

    def test_their_message_is_shown(self, client, admin_headers, connected, token):
        connected.routes[("POST", UPLOAD)] = lambda r: httpx.Response(
            403, json={"message": "This API key needs write access to assets (it has read)"}
        )
        resp = self._send(client, admin_headers, token)
        assert resp.status_code == 502
        assert resp.json()["detail"] == "This API key needs write access to assets (it has read)"

    def test_busy(self, client, admin_headers, connected, token):
        connected.routes[("POST", UPLOAD)] = lambda r: httpx.Response(429, headers={"Retry-After": "30"})
        resp = self._send(client, admin_headers, token)
        assert resp.status_code == 503 and resp.headers["retry-after"] == "30"

    def test_redirect_is_not_followed(self, client, admin_headers, connected, token):
        connected.routes[("POST", UPLOAD)] = lambda r: httpx.Response(
            302, headers={"Location": "https://evil.example/steal"}
        )
        resp = self._send(client, admin_headers, token)
        assert resp.status_code == 502 and "redirected" in resp.json()["detail"]
        assert all(r.url.host != "evil.example" for r in connected.requests)

    @pytest.mark.parametrize("status,phrase", [(404, "Not here"), (413, "too large"), (500, "had a problem"), (418, "418")])
    def test_other_failures(self, client, admin_headers, connected, token, status, phrase):
        connected.routes[("POST", UPLOAD)] = (
            (lambda r: httpx.Response(status, json={"message": "Not here"}))
            if status == 404
            else (lambda r: httpx.Response(status, text="nope"))
        )
        resp = self._send(client, admin_headers, token)
        assert phrase in resp.json()["detail"]

    def test_unreachable(self, client, admin_headers, connected, token):
        def boom(request):
            raise httpx.ConnectError("down", request=request)

        connected.routes[("POST", UPLOAD)] = boom
        resp = self._send(client, admin_headers, token)
        assert resp.status_code == 502 and "Could not reach Cozy" in resp.json()["detail"]

    def test_timeout(self, client, admin_headers, connected, token):
        def slow(request):
            raise httpx.ReadTimeout("slow", request=request)

        connected.routes[("POST", UPLOAD)] = slow
        assert self._send(client, admin_headers, token).status_code == 504


@pytest.fixture
def campaign(client, gm_headers):
    resp = client.post("/api/campaigns", json={"name": f"Wiki-{uuid.uuid4().hex[:6]}"}, headers=gm_headers)
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["id"]


class TestSendHandout:
    def test_secrets_never_go(self, client, gm_headers, cozy, campaign):
        assert _connect(client, gm_headers).status_code == 200
        page = client.post(
            f"/api/campaigns/{campaign}/wiki",
            json={"title": "Letter", "body": "Dear hero. ||The writer is the villain.|| Come soon."},
            headers=gm_headers,
        ).json()
        url = f"/api/campaigns/{campaign}/wiki/{page['id']}/send/cozy"
        resp = client.post(url, json={"targets": {"gm_campaign": "c-gm"}}, headers=gm_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["remote_id"] == "doc-1" and resp.json()["updated"] is False
        _, body = cozy.last("POST", "/api/assets/documents")
        sent = json.loads(body)
        assert sent["name"] == "Letter" and "villain" not in sent["content"]
        _, linked = cozy.last("POST", "/api/campaigns/c-gm/documents")
        assert json.loads(linked) == {"assetId": "doc-1"}

        # Sending again updates the handout in place.
        again = client.post(url, json={"targets": {"gm_campaign": "c-gm"}}, headers=gm_headers)
        assert again.json()["updated"] is True
        cozy.last("PUT", "/api/assets/documents/doc-1/content")

        sent_list = client.get(
            "/api/connectors/sent", params={"kind": "handout", "item_id": page["id"]}, headers=gm_headers
        ).json()["sends"]
        assert sent_list == [
            {
                "connector_id": "cozy",
                "address": INSTANCE,
                "targets": {"gm_campaign": "c-gm"},
                "sent_at": sent_list[0]["sent_at"],
                "updates": True,
            }
        ]

    def test_page_must_be_readable(self, client, gm_headers, player_headers, cozy, campaign):
        page = client.post(
            f"/api/campaigns/{campaign}/wiki", json={"title": "GM", "body": "x"}, headers=gm_headers
        ).json()
        resp = client.post(
            f"/api/campaigns/{campaign}/wiki/{page['id']}/send/cozy",
            json={"targets": {"gm_campaign": "c-gm"}},
            headers=player_headers,
        )
        assert resp.status_code == 403

    def test_missing_page(self, client, gm_headers, cozy, campaign):
        resp = client.post(f"/api/campaigns/{campaign}/wiki/nope/send/cozy", json={}, headers=gm_headers)
        assert resp.status_code == 404


SHEET = {
    "id": "send-rpg",
    "name": "Send RPG",
    "version": "1.0.0",
    "fields": {
        "level": {"type": "number", "default": 1},
        "class": {"type": "text"},
        "notes": {"type": "textarea"},
    },
    "layout": [{"title": "Basics", "fields": ["level", "class", "notes"]}],
}


@pytest.fixture
def character(client, admin_headers):
    resp = client.post("/api/characters/schemas", json={"document": SHEET}, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    made = client.post(
        "/api/characters",
        json={"schema_ref": "send-rpg", "name": "Mira", "data": {"level": 3, "class": "Ranger", "notes": "Quiet."}},
        headers=admin_headers,
    )
    assert made.status_code in (200, 201), made.text
    yield made.json()["id"]
    client.delete(f"/api/characters/{made.json()['id']}", headers=admin_headers)
    client.delete("/api/characters/schemas/send-rpg", headers=admin_headers)


class TestSendCharacter:
    def test_sheet_goes_as_sections_then_updates(self, client, admin_headers, cozy, character):
        assert _connect(client, admin_headers).status_code == 200
        url = f"/api/characters/{character}/send/cozy"
        resp = client.post(url, json={}, headers=admin_headers)
        assert resp.status_code == 200, resp.text
        assert resp.json()["remote_id"] == "ch-1"
        _, body = cozy.last("POST", "/api/characters")
        sent = json.loads(body)
        assert sent["name"] == "Mira" and sent["campaignId"] is None and sent["tokenImageUrl"] is None
        types = [s["type"] for s in sent["data"]["sections"]]
        assert types == ["stats", "list", "text"]
        assert sent["data"]["sections"][0]["fields"][0]["value"] == 3

        again = client.post(url, json={}, headers=admin_headers)
        assert again.json()["updated"] is True
        cozy.last("PUT", "/api/characters/ch-1")

    def test_gone_copy_is_made_again(self, client, admin_headers, cozy, character):
        _connect(client, admin_headers)
        url = f"/api/characters/{character}/send/cozy"
        client.post(url, json={}, headers=admin_headers)
        cozy.routes[("PUT", "/api/characters/ch-1")] = lambda r: httpx.Response(404, json={"message": "gone"})
        cozy.requests.clear()
        resp = client.post(url, json={}, headers=admin_headers)
        assert resp.status_code == 200 and resp.json()["updated"] is False
        assert [r.method for r in cozy.requests] == ["PUT", "POST"]

    def test_portrait_goes_as_token(self, client, admin_headers, cozy, character, tmp_path):
        _connect(client, admin_headers)
        with open(_png(tmp_path / "p.png"), "rb") as fh:
            up = client.post(
                f"/api/characters/{character}/portrait",
                files={"file": ("p.png", fh, "image/png")},
                headers=admin_headers,
            )
        assert up.status_code in (200, 201), up.text
        resp = client.post(f"/api/characters/{character}/send/cozy", json={}, headers=admin_headers)
        assert resp.status_code == 200, resp.text
        _, upload = cozy.last("POST", UPLOAD)
        assert b'name="type"\r\n\r\nTOKEN' in upload
        sent = json.loads(cozy.last("POST", "/api/characters")[1])
        assert sent["tokenImageUrl"].startswith("a-")


def test_client_never_follows_redirects():
    endpoint = connector_client.Endpoint(
        service="S", address="https://x", header="X", prefix="", key="k", public_only=True
    )
    with connector_client.open_client(endpoint) as c:
        assert c.follow_redirects is False


def test_guest_cannot_send(client, gm_headers, admin_headers, cozy, tmp_path):
    client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
    campaign = client.post(
        "/api/campaigns", json={"name": "Guests", "is_gm_campaign": True}, headers=gm_headers
    ).json()["id"]
    made = client.post(f"/api/campaigns/{campaign}/guests", json={"nickname": "G"}, headers=gm_headers)
    assert made.status_code == 201, made.text
    login = client.post("/api/auth/guest-login", json={"code": made.json()["guest_code"]})
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.get("/api/connectors", headers=headers).status_code == 403
    t = make_token(filepath=_png(tmp_path / "orc.png"))
    assert client.post(f"/api/tokens/{t.id}/send/cozy", json={}, headers=headers).status_code == 403
    client.patch("/api/settings", json={"guest_access_enabled": False}, headers=admin_headers)


def _uvtt(path, size=(100, 100)):
    import base64
    import io as _io

    buf = _io.BytesIO()
    Image.new("RGB", size, (1, 2, 3)).save(buf, "PNG")
    doc = {
        "format": 0.3,
        "resolution": {"map_origin": {"x": 0, "y": 0}, "map_size": {"x": 2, "y": 2}, "pixels_per_grid": 50},
        "line_of_sight": [[{"x": 0, "y": 0}, {"x": 2, "y": 0}]],
        "portals": [],
        "lights": [],
        "image": base64.b64encode(buf.getvalue()).decode(),
    }
    path.write_text(json.dumps(doc))
    return str(path)


class TestSelectOptions:
    def test_a_structure_is_not_a_choice(self, client, admin_headers, cozy, tmp_path):
        data = json.loads(json.dumps(COZY))
        data["connector"]["sends"]["token"]["options"] = {
            "layer": {"label": "Layer", "type": "select", "default": "a", "choices": [{"value": "a", "label": "A"}]}
        }
        with open(registry.addon_dir("cozy") + "/cozy.yml", "w") as fh:
            fh.write(yaml.safe_dump(data))
        _connect(client, admin_headers)
        t = make_token(filepath=_png(tmp_path / "orc.png"))
        for bad in ([1], {"a": 1}, "b"):
            resp = client.post(
                f"/api/tokens/{t.id}/send/cozy", json={"options": {"layer": bad}}, headers=admin_headers
            )
            assert resp.status_code == 400 and "not one of its choices" in resp.json()["detail"]


def test_key_check_writes_a_missing_value_as_empty(client, admin_headers, cozy):
    data = json.loads(json.dumps(COZY))
    data["connector"]["test"]["query"] = {"who": "{options.nobody}"}
    with open(registry.addon_dir("cozy") + "/cozy.yml", "w") as fh:
        fh.write(yaml.safe_dump(data))
    assert _connect(client, admin_headers).status_code == 200
    request, _ = cozy.last("GET", "/api/campaigns")
    assert request.url.params.get("who") == ""


class TestMapSources:
    """Which file a map send uses, and its picture."""

    @pytest.fixture
    def picture_send(self, cozy):
        # A connector that sends a map's picture rather than its .uvtt.
        data = json.loads(json.dumps(COZY))
        data["connector"]["sends"]["map"]["steps"][0]["multipart"]["file"] = "{files.image}"
        with open(registry.addon_dir("cozy") + "/cozy.yml", "w") as fh:
            fh.write(yaml.safe_dump(data))
        return cozy

    def _send(self, client, headers, map_id):
        return client.post(
            f"/api/maps/{map_id}/send/cozy", json={"targets": {"gm_campaign": "c-gm"}}, headers=headers
        )

    def test_a_linked_uvtt_sends_its_geometry(self, client, admin_headers, connected, tmp_path):
        parent = make_map(filename="keep.png", filepath=_png(tmp_path / "keep.png", (100, 100)))
        make_map(
            filename="keep.uvtt",
            filepath=_uvtt(tmp_path / "keep.uvtt"),
            variant_parent_id=parent.id,
            variant_kind="universal-vtt",
        )
        assert self._send(client, admin_headers, parent.id).status_code == 200
        _, body = connected.last("POST", "/api/campaigns/c-gm/maps/import-uvtt")
        assert b'filename="keep.uvtt"' in body
        # The linked file's wall, not an empty export of the picture.
        assert b'"line_of_sight": [[{"x": 0' in body or b'"line_of_sight":[[{"x":0' in body

    def test_another_variant_keeps_its_own_picture(self, client, admin_headers, picture_send, tmp_path):
        _connect(client, admin_headers)
        day = make_map(filename="day.png", filepath=_png(tmp_path / "day.png", (100, 100)))
        make_map(
            filename="day.uvtt",
            filepath=_uvtt(tmp_path / "day.uvtt"),
            variant_parent_id=day.id,
            variant_kind="universal-vtt",
        )
        night = make_map(
            filename="night.png",
            filepath=_png(tmp_path / "night.png", (100, 100)),
            variant_parent_id=day.id,
            variant_kind="night",
        )
        assert self._send(client, admin_headers, night.id).status_code == 200
        _, body = picture_send.last("POST", "/api/campaigns/c-gm/maps/import-uvtt")
        assert b'filename="night.png"' in body

    def test_a_picture_send(self, client, admin_headers, picture_send, tmp_path):
        _connect(client, admin_headers)
        m = make_map(filename="cave.png", filepath=_png(tmp_path / "cave.png"))
        assert self._send(client, admin_headers, m.id).status_code == 200
        _, body = picture_send.last("POST", "/api/campaigns/c-gm/maps/import-uvtt")
        assert b'filename="cave.png"' in body and b"image/png" in body

    def test_a_uvtt_maps_picture(self, client, admin_headers, picture_send, tmp_path):
        _connect(client, admin_headers)
        m = make_map(filename="hall.uvtt", filepath=_uvtt(tmp_path / "hall.uvtt"))
        assert self._send(client, admin_headers, m.id).status_code == 200
        _, body = picture_send.last("POST", "/api/campaigns/c-gm/maps/import-uvtt")
        assert b'filename="hall.png"' in body

    def test_an_unreadable_picture(self, client, admin_headers, picture_send, tmp_path):
        _connect(client, admin_headers)
        path = tmp_path / "broken.png"
        path.write_bytes(b"not a picture")
        m = make_map(filename="broken.png", filepath=str(path))
        resp = self._send(client, admin_headers, m.id)
        assert resp.status_code == 400 and "be read" in resp.json()["detail"]

    def test_an_unreadable_uvtt(self, client, admin_headers, connected, tmp_path):
        path = tmp_path / "bad.uvtt"
        path.write_text(json.dumps({"format": 0.3, "resolution": {"pixels_per_grid": 50}, "image": "!!"}))
        m = make_map(filename="bad.uvtt", filepath=str(path))
        resp = self._send(client, admin_headers, m.id)
        assert resp.status_code == 400



def _rewrite(mutate):
    data = json.loads(json.dumps(COZY))
    mutate(data["connector"])
    with open(registry.addon_dir("cozy") + "/cozy.yml", "w") as fh:
        fh.write(yaml.safe_dump(data))


class TestSecondRound:
    def test_select_without_default_sends_its_first_choice(self, client, admin_headers, cozy, tmp_path):
        def mutate(c):
            send = c["sends"]["token"]
            send["options"] = {
                "layer": {"label": "Layer", "type": "select", "choices": [{"value": "map", "label": "Map"}]}
            }
            send["steps"][1]["multipart"]["layer"] = "{options.layer}"

        _rewrite(mutate)
        _connect(client, admin_headers)
        t = make_token(filepath=_png(tmp_path / "orc.png"))
        assert client.post(f"/api/tokens/{t.id}/send/cozy", json={}, headers=admin_headers).status_code == 200
        _, body = cozy.last("POST", UPLOAD)
        assert b'name="layer"\r\n\r\nmap' in body

    def test_a_later_404_does_not_make_a_duplicate(self, client, admin_headers, cozy, tmp_path):
        def mutate(c):
            c["sends"]["handout"]["update"].append(
                {"method": "POST", "path": "/api/missing/{remote.id}", "json": {}}
            )

        _rewrite(mutate)
        gm = admin_headers
        _connect(client, gm)
        campaign = client.post("/api/campaigns", json={"name": "Dup"}, headers=gm).json()["id"]
        page = client.post(
            f"/api/campaigns/{campaign}/wiki", json={"title": "Note", "body": "x"}, headers=gm
        ).json()
        url = f"/api/campaigns/{campaign}/wiki/{page['id']}/send/cozy"
        body = {"targets": {"gm_campaign": "c-gm"}}
        assert client.post(url, json=body, headers=gm).status_code == 200
        cozy.requests.clear()
        resp = client.post(url, json=body, headers=gm)
        assert resp.status_code == 502
        # The first update step ran; the 404 after it made no new copy.
        assert [r.url.path for r in cozy.requests] == [
            "/api/assets/documents/doc-1/content",
            "/api/missing/doc-1",
        ]

    def test_remember_without_update_does_not_claim_to_update(self, client, admin_headers, cozy, tmp_path):
        def mutate(c):
            del c["sends"]["character"]["update"]

        _rewrite(mutate)
        _connect(client, admin_headers)
        resp = client.post("/api/characters/schemas", json={"document": SHEET}, headers=admin_headers)
        assert resp.status_code == 200
        made = client.post(
            "/api/characters", json={"schema_ref": "send-rpg", "name": "Kit"}, headers=admin_headers
        ).json()
        try:
            assert client.post(f"/api/characters/{made['id']}/send/cozy", json={}, headers=admin_headers).status_code == 200
            sends = client.get(
                "/api/connectors/sent", params={"kind": "character", "item_id": made["id"]}, headers=admin_headers
            ).json()["sends"]
            assert sends[0]["updates"] is False
        finally:
            client.delete(f"/api/characters/{made['id']}", headers=admin_headers)
            client.delete("/api/characters/schemas/send-rpg", headers=admin_headers)

    def test_an_empty_form_is_not_sent(self, client, admin_headers, cozy, tmp_path):
        def mutate(c):
            step = c["sends"]["character"]["steps"][0]
            step.pop("when")
            step["multipart"] = {"file": "{files.token}"}

        _rewrite(mutate)
        _connect(client, admin_headers)
        resp = client.post("/api/characters/schemas", json={"document": SHEET}, headers=admin_headers)
        made = client.post(
            "/api/characters", json={"schema_ref": "send-rpg", "name": "Kit"}, headers=admin_headers
        ).json()
        try:
            cozy.requests.clear()
            resp = client.post(f"/api/characters/{made['id']}/send/cozy", json={}, headers=admin_headers)
            assert resp.status_code == 502 and "needs a 'when'" in resp.json()["detail"]
            assert cozy.requests == []
        finally:
            client.delete(f"/api/characters/{made['id']}", headers=admin_headers)
            client.delete("/api/characters/schemas/send-rpg", headers=admin_headers)

    def test_a_picture_only_send_never_measures_the_grid(self, client, admin_headers, cozy, tmp_path, monkeypatch):
        from backend.routers.maps import connector_send

        def mutate(c):
            c["sends"]["map"]["steps"][0]["multipart"] = {"file": "{files.image}", "name": "{item.name}"}

        _rewrite(mutate)
        _connect(client, admin_headers)

        def boom(*a, **k):
            raise AssertionError("measured the grid")

        monkeypatch.setattr(connector_send, "export_grid", boom)
        m = make_map(filename="big.png", filepath=_png(tmp_path / "big.png"))
        resp = client.post(
            f"/api/maps/{m.id}/send/cozy", json={"targets": {"gm_campaign": "c-gm"}}, headers=admin_headers
        )
        assert resp.status_code == 200, resp.text


OWN = "https://mira.example.org"
OTHER_OWN = "https://second.example.org"


@pytest.fixture
def public_dns(monkeypatch):
    """Every own address resolves somewhere public."""
    monkeypatch.setattr(addresses, "resolve", lambda h, p: [ipaddress.ip_address("93.184.216.34")])


class TestSeveralServers:
    """A person may hold a key for the server's own address and for servers of their own."""

    def _both(self, client, headers):
        assert _connect(client, headers).status_code == 200
        resp = _connect(client, headers, key=OTHER_KEY, address=OWN + "/", label="  Mira's\ttable ")
        assert resp.status_code == 200, resp.text
        return resp.json()

    def test_the_servers_own_and_one_of_yours(self, client, player_headers, cozy, public_dns):
        info = self._both(client, player_headers)
        server, own = info["connections"]
        assert server["uses_instance"] is True and server["address"] == INSTANCE and server["label"] == ""
        assert own["uses_instance"] is False and own["address"] == OWN
        assert own["label"] == "Mira's table"
        assert own["key_hint"] == OTHER_KEY[-4:]

    def test_each_key_goes_to_its_own_server(self, client, player_headers, cozy, public_dns):
        info = self._both(client, player_headers)
        server, own = info["connections"]
        cozy.requests.clear()
        client.get(
            f"/api/connectors/cozy/targets/campaign?connection_id={own['id']}", headers=player_headers
        )
        (request,) = cozy.requests
        assert str(request.url).startswith(OWN) and request.headers["X-API-Key"] == OTHER_KEY

        token = make_token(filepath=_png_tmp())
        sent = client.post(
            f"/api/tokens/{token.id}/send/cozy", json={"connection_id": own["id"]}, headers=player_headers
        )
        assert sent.status_code == 200, sent.text
        request, _ = cozy.last("POST", UPLOAD)
        assert str(request.url).startswith(OWN) and request.headers["X-API-Key"] == OTHER_KEY

        # Without one named, the server's own.
        again = client.post(f"/api/tokens/{token.id}/send/cozy", json={}, headers=player_headers)
        assert again.status_code == 200
        request, _ = cozy.last("POST", UPLOAD)
        assert str(request.url).startswith(INSTANCE) and request.headers["X-API-Key"] == KEY

        sends = client.get(
            f"/api/connectors/sent?kind=token&item_id={token.id}", headers=player_headers
        ).json()["sends"]
        assert {s["address"] for s in sends} == {INSTANCE, OWN}

    def test_two_of_your_own_need_one_named(self, client, player_headers, cozy, public_dns):
        assert _connect(client, player_headers, address=OWN).status_code == 200
        assert _connect(client, player_headers, key=OTHER_KEY, address=OTHER_OWN).status_code == 200
        token = make_token(filepath=_png_tmp())
        sent = client.post(f"/api/tokens/{token.id}/send/cozy", json={}, headers=player_headers)
        assert sent.status_code == 400 and "more than one" in sent.json()["detail"]

    def test_your_only_one_needs_no_name(self, client, player_headers, cozy, public_dns):
        assert _connect(client, player_headers, address=OWN).status_code == 200
        token = make_token(filepath=_png_tmp())
        sent = client.post(f"/api/tokens/{token.id}/send/cozy", json={}, headers=player_headers)
        assert sent.status_code == 200, sent.text
        assert str(cozy.last("POST", UPLOAD)[0].url).startswith(OWN)

    def test_someone_elses_connection_is_not_found(
        self, client, player_headers, admin_headers, cozy, public_dns
    ):
        mine = _first(_connect(client, admin_headers).json())
        token = make_token(filepath=_png_tmp())
        sent = client.post(
            f"/api/tokens/{token.id}/send/cozy", json={"connection_id": mine["id"]}, headers=player_headers
        )
        assert sent.status_code == 404
        path = f"/api/connectors/cozy/connections/{mine['id']}"
        assert client.delete(path, headers=player_headers).status_code == 404
        assert client.patch(path, json={"label": "x"}, headers=player_headers).status_code == 404
        assert client.post(f"{path}/test", headers=player_headers).status_code == 404

    def test_saving_an_address_again_replaces_its_key(self, client, player_headers, cozy, public_dns):
        _connect(client, player_headers, address=OWN, label="Mira")
        info = _connect(client, player_headers, key=OTHER_KEY, address=OWN).json()
        (own,) = info["connections"]
        # The name stays when a new key comes without one.
        assert own["label"] == "Mira" and own["key_hint"] == OTHER_KEY[-4:]

    def test_rename_and_replace_a_key(self, client, player_headers, cozy, public_dns):
        own = _first(_connect(client, player_headers, address=OWN).json())
        path = f"/api/connectors/cozy/connections/{own['id']}"
        renamed = client.patch(path, json={"label": "Friday group"}, headers=player_headers)
        assert renamed.status_code == 200 and _first(renamed.json())["label"] == "Friday group"
        cozy.requests.clear()
        replaced = client.patch(path, json={"key": OTHER_KEY}, headers=player_headers)
        assert replaced.status_code == 200
        (request,) = cozy.requests
        assert str(request.url).startswith(OWN) and request.headers["X-API-Key"] == OTHER_KEY
        (still,) = replaced.json()["connections"]
        assert still["id"] == own["id"] and still["label"] == "Friday group"

    def test_the_servers_own_keeps_no_name(self, client, player_headers, cozy):
        server = _first(_connect(client, player_headers).json())
        path = f"/api/connectors/cozy/connections/{server['id']}"
        resp = client.patch(path, json={"label": "Mine"}, headers=player_headers)
        assert resp.status_code == 200 and _first(resp.json())["label"] == ""

    def test_changing_a_key_needs_a_session(self, client, admin_headers, cozy):
        server = _first(_connect(client, admin_headers).json())
        made = client.post(
            "/api/api-keys",
            json={"name": f"k-{uuid.uuid4().hex[:6]}", "permissions": {"*": "write"}},
            headers=admin_headers,
        )
        resp = client.patch(
            f"/api/connectors/cozy/connections/{server['id']}",
            json={"key": OTHER_KEY},
            headers={"X-API-Key": made.json()["key"]},
        )
        assert resp.status_code == 403

    def test_a_moved_server_address_updates_the_same_key(self, client, admin_headers, player_headers, cozy):
        before = _first(_connect(client, player_headers).json())
        client.patch(
            "/api/connectors/cozy/settings", json={"instance_address": "http://moved:4000"}, headers=admin_headers
        )
        after = _connect(client, player_headers).json()
        (server,) = after["connections"]
        assert server["id"] == before["id"] and server["address"] == "http://moved:4000"
        assert server["problem"] is None

    def test_your_own_at_the_servers_new_address_merges(self, client, admin_headers, player_headers, cozy, public_dns):
        _connect(client, player_headers)
        _connect(client, player_headers, address=OWN)
        client.patch(
            "/api/connectors/cozy/settings", json={"instance_address": OWN}, headers=admin_headers
        )
        (server,) = _connect(client, player_headers, key=OTHER_KEY).json()["connections"]
        assert server["uses_instance"] is True and server["address"] == OWN

    def test_the_servers_public_address_counts_as_its_own(self, client, admin_headers, player_headers, cozy):
        client.patch(
            "/api/connectors/cozy/settings",
            json={"instance_public_address": "https://vtt.example.com"},
            headers=admin_headers,
        )
        (server,) = _connect(client, player_headers, address="https://vtt.example.com/").json()["connections"]
        assert server["uses_instance"] is True and server["address"] == INSTANCE
        assert server["open_address"] == "https://vtt.example.com"

    def test_there_is_a_limit_on_your_own(self, client, player_headers, cozy, public_dns, monkeypatch):
        monkeypatch.setattr(connections, "MAX_OWN_CONNECTIONS", 1)
        assert _connect(client, player_headers, address=OWN).status_code == 200
        resp = _connect(client, player_headers, address=OTHER_OWN)
        assert resp.status_code == 400 and "Remove one first" in resp.json()["detail"]
        # Replacing the key of one you have is not another.
        assert _connect(client, player_headers, key=OTHER_KEY, address=OWN).status_code == 200
        # Nor is the server's own.
        assert _connect(client, player_headers).status_code == 200

    def test_removing_one_leaves_the_other(self, client, player_headers, cozy, public_dns):
        info = self._both(client, player_headers)
        server, own = info["connections"]
        assert client.delete(f"/api/connectors/cozy/connections/{own['id']}", headers=player_headers).status_code == 204
        (left,) = client.get("/api/connectors", headers=player_headers).json()["connectors"][0]["connections"]
        assert left["id"] == server["id"]

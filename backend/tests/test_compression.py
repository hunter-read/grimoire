"""What ``CompressionMiddleware`` compresses, and everything it must leave alone."""
import gzip
import re

import pytest
from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

from backend import compression
from backend.compression import CompressionMiddleware, accepts_gzip, add_compression, may_compress
from backend.main import app as grimoire

from .conftest import make_game_system

BIG = b'{"text": "' + b"dragon hoard " * 2000 + b'"}'
GZIP = {"Accept-Encoding": "gzip"}
PLAIN = {"Accept-Encoding": "identity"}


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    folder = tmp_path_factory.mktemp("assets")
    (folder / "app.js").write_bytes(b"const dragon = 1;\n" * 20_000)
    (folder / "art.svg").write_bytes(b"<svg>" + b"<g/>" * 1000 + b"</svg>")
    (folder / "photo.webp").write_bytes(b"\0" * 5000)
    return folder


@pytest.fixture(scope="module")
def small(files):
    """An app with one route per kind of response, behind the middleware."""
    app = FastAPI()
    app.add_middleware(CompressionMiddleware)

    def body(media_type: str, **headers: str):
        return lambda: Response(BIG, media_type=media_type, headers=headers)

    app.get("/api/systems")(body("application/json", ETag='"abc"'))
    app.get("/api/auth/me")(body("application/json"))
    app.get("/api/books/html")(body("text/html"))
    app.get("/api/books/pdf")(body("application/pdf"))
    app.get("/api/audio/track")(body("audio/mpeg"))
    app.get("/api/books/encoded")(body("application/json", **{"Content-Encoding": "br"}))
    app.get("/api/books/download")(
        body("application/json", **{"Content-Disposition": 'attachment; filename="a.json"'})
    )
    app.get("/mcp")(body("application/json"))
    app.get("/api/books/failed")(lambda: Response(BIG, 500, media_type="application/json"))
    app.get("/api/books/tiny")(lambda: Response(b"{}", media_type="application/json"))
    app.get("/api/books/same")(lambda: Response(status_code=304, headers={"ETag": '"abc"'}))
    app.get("/api/books/stream")(
        lambda: StreamingResponse(iter([BIG, BIG]), media_type="application/json")
    )
    app.get("/api/systems/cover")(lambda: FileResponse(files / "art.svg"))
    app.mount("/assets", StaticFiles(directory=files))
    return TestClient(app)


def raw(client, path, headers, method="GET"):
    """The response and its body as sent, before the client unpacks it."""
    with client.stream(method, path, headers=headers) as resp:
        return resp, b"".join(resp.iter_raw())


class TestCompressed:
    def test_a_large_list(self, small):
        resp, body = raw(small, "/api/systems", GZIP)
        assert resp.headers["content-encoding"] == "gzip"
        assert resp.headers["vary"] == "Accept-Encoding"
        assert int(resp.headers["content-length"]) == len(body) < len(BIG) / 10
        assert gzip.decompress(body) == BIG
        # The bytes are no longer the ones the tag was made for.
        assert resp.headers["etag"] == 'W/"abc"'

    def test_a_client_that_takes_no_gzip(self, small):
        resp, body = raw(small, "/api/systems", PLAIN)
        assert "content-encoding" not in resp.headers
        assert body == BIG
        assert resp.headers["etag"] == '"abc"'
        # Said here too, or a cache could hand this one to everyone.
        assert resp.headers["vary"] == "Accept-Encoding"

    def test_a_body_big_enough_for_a_thread(self, small, monkeypatch):
        monkeypatch.setattr(compression, "_THREAD_SIZE", 10)
        assert gzip.decompress(raw(small, "/api/systems", GZIP)[1]) == BIG

    @pytest.mark.parametrize("path", ["/assets/app.js", "/assets/art.svg", "/api/systems/cover"])
    def test_a_file(self, small, files, path):
        resp, body = raw(small, path, GZIP)
        assert resp.headers["content-encoding"] == "gzip"
        assert "accept-ranges" not in resp.headers
        # Only a body sent in one part has a length known before it is packed.
        assert resp.headers.get("content-length") == (None if path.endswith(".js") else str(len(body)))
        name = "app.js" if path.endswith(".js") else "art.svg"
        assert gzip.decompress(body) == (files / name).read_bytes()

    def test_a_file_already_held_is_still_a_304(self, small):
        first = small.get("/assets/app.js", headers=GZIP)
        assert first.headers["etag"].startswith("W/")
        again = small.get(
            "/assets/app.js", headers={**GZIP, "If-None-Match": first.headers["etag"]}
        )
        assert again.status_code == 304
        assert again.headers["vary"] == "Accept-Encoding"
        # The compressed copy is not relabelled with the original's strong tag.
        assert again.headers["etag"] == first.headers["etag"]

    @pytest.mark.parametrize(
        ("held", "answer"), [('"zzz", W/{}', "W/{}"), ("W/{}", "W/{}"), ("{}", "{}")]
    )
    def test_a_304_names_the_copy_the_client_holds(self, small, held, answer):
        tag = small.get("/assets/app.js", headers=PLAIN).headers["etag"]
        headers = {**GZIP, "If-None-Match": held.format(tag)}
        resp = small.get("/assets/app.js", headers=headers)
        assert resp.status_code == 304 and resp.headers["etag"] == answer.format(tag)


class TestLeftAlone:
    @pytest.mark.parametrize(
        "path",
        [
            "/api/auth/me",
            "/api/books/html",
            "/api/books/pdf",
            "/api/audio/track",
            "/api/books/download",
            "/api/books/failed",
            "/mcp",
        ],
    )
    def test_by_place_or_kind(self, small, path):
        resp, body = raw(small, path, GZIP)
        assert "content-encoding" not in resp.headers
        assert body == BIG

    def test_what_is_already_encoded(self, small):
        resp, body = raw(small, "/api/books/encoded", GZIP)
        assert resp.headers["content-encoding"] == "br" and body == BIG

    def test_a_streaming_response(self, small):
        resp, body = raw(small, "/api/books/stream", GZIP)
        assert "content-encoding" not in resp.headers and body == BIG + BIG

    def test_a_small_response(self, small):
        assert "content-encoding" not in raw(small, "/api/books/tiny", GZIP)[0].headers

    def test_an_image(self, small):
        assert "content-encoding" not in raw(small, "/assets/photo.webp", GZIP)[0].headers

    def test_a_304_keeps_its_tag(self, small):
        resp, _ = raw(small, "/api/books/same", GZIP)
        assert resp.status_code == 304 and resp.headers["etag"] == '"abc"'

    def test_a_range_is_of_the_original_bytes(self, small, files):
        resp, body = raw(small, "/assets/app.js", {**GZIP, "Range": "bytes=100-2199"})
        assert resp.status_code == 206
        assert "content-encoding" not in resp.headers
        assert body == (files / "app.js").read_bytes()[100:2200]

    def test_a_head_has_the_originals_length(self, small, files):
        resp, body = raw(small, "/assets/app.js", GZIP, method="HEAD")
        assert body == b"" and "content-encoding" not in resp.headers
        assert int(resp.headers["content-length"]) == (files / "app.js").stat().st_size


async def _sent(messages, path="/api/books/x"):
    """What reaches the server from an app sending ``messages``, and when.

    Each entry is a message with how many the app had sent by then.
    """
    out, done = [], 0

    async def app(scope, receive, send):
        nonlocal done
        for message in messages:
            done += 1
            await send(message)

    async def send(message):
        out.append((done, message))

    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [(b"accept-encoding", b"gzip")],
    }
    await CompressionMiddleware(app)(scope, None, send)
    return out


def _start(*headers):
    return {
        "type": "http.response.start",
        "status": 200,
        "headers": [(b"content-type", b"application/json"), *headers],
    }


class TestStreams:
    @pytest.mark.anyio
    async def test_a_stream_arrives_as_it_is_written(self):
        messages = [
            _start(),
            {"type": "http.response.body", "body": BIG, "more_body": True},
            {"type": "http.response.body", "body": BIG, "more_body": False},
        ]
        assert await _sent(messages) == [(1, messages[0]), (2, messages[1]), (3, messages[2])]

    @pytest.mark.anyio
    async def test_a_file_handed_to_the_server_is_not_touched(self):
        messages = [
            _start((b"content-length", b"5000")),
            {"type": "http.response.pathsend", "path": "/tmp/x.json"},
        ]
        sent = [m for _, m in await _sent(messages)]
        assert sent == messages
        assert b"content-encoding" not in dict(sent[0]["headers"])

    @pytest.fixture
    def anyio_backend(self):
        return "asyncio"


class TestAcceptEncoding:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("gzip", True),
            ("br, GZIP;q=0.5", True),
            ("deflate,gzip , br", True),
            ("gzip;q=0", False),
            ("gzip;q=0.000, br", False),
            ("gzip;q=1.2.3", False),
            ("br", False),
            # Allows gzip without naming it; no browser sends this, so it is not read.
            ("*", False),
            ("notgzip", False),
            ("", False),
        ],
    )
    def test_gzip(self, value, expected):
        assert accepts_gzip(value) is expected


class TestWhere:
    @pytest.mark.parametrize(
        "path", ["/api/systems", "/api/books/1", "/assets/a.js", "/", "/library/system/1"]
    )
    def test_allowed(self, path):
        assert may_compress(path)

    @pytest.mark.parametrize(
        "path",
        [
            "/api",
            "/api/",
            "/api/auth/login",
            "/api/users/me/opds",
            "/api/settings",
            "/api/api-keys",
            "/api/campaigns/1/guests",
            "/api/leagues/1/guests",
            "/api/share-links",
            "/api/share/abc/meta",
            "/api/systemsx",
            "/api/an-area-added-later",
            "/mcp",
            "/mcp/x",
            "/opds/abc",
            "/token",
            "//api/auth/me",
            "/API/auth/me",
        ],
    )
    def test_not_allowed(self, path):
        assert not may_compress(path)

    def test_every_area_is_a_real_one(self):
        """A name left behind would let a later area of that name in unreviewed."""
        paths = grimoire.openapi()["paths"]
        real = {path.split("/")[2] for path in paths if path.startswith("/api/")}
        assert compression._API_AREAS <= real

    def test_outside_the_api_only_the_frontend_is_let_in(self):
        """A route added at the root must be reserved, or it is taken for a file."""
        paths = {route.path for route in grimoire.routes if hasattr(route, "path")}
        assert {p for p in paths if not p.startswith("/api/") and may_compress(p)} <= {
            "/assets",
            "/{full_path:path}",
        }

    def test_no_compressed_area_returns_a_secret(self):
        """An area here whose response model gains a secret must leave the list."""
        spec = grimoire.openapi()
        schemas = spec["components"]["schemas"]
        secret = re.compile(
            r"(^|_)(token|secret|password|passcode|api_key|guest_code|feed_url|webcal_url)$"
        )

        def fields(node, seen):
            if isinstance(node, list):
                return set().union(*(fields(n, seen) for n in node))
            if not isinstance(node, dict):
                return set()
            if ref := node.get("$ref"):
                name = ref.rsplit("/", 1)[1]
                return set() if name in seen else fields(schemas[name], seen | {name})
            found = set(node.get("properties", {}))
            return found.union(*(fields(v, seen) for v in node.values()))

        checked, leaks = 0, []
        for path, methods in spec["paths"].items():
            if not may_compress(path):
                continue
            for method, operation in methods.items():
                for status, answer in operation.get("responses", {}).items():
                    if not status.startswith("2"):
                        continue
                    checked += 1
                    # A book's or map's version, not a credential.
                    names = fields(answer.get("content", {}), frozenset()) - {"content_token"}
                    leaks += [f"{method} {path}: {n}" for n in names if secret.search(n)]
        assert checked > 50
        assert leaks == []


class TestInGrimoire:
    def test_the_systems_list(self, client, admin_headers):
        for _ in range(3):
            make_game_system(description="A long description of a game. " * 40)
        resp, body = raw(client, "/api/systems", {**admin_headers, **GZIP})
        assert resp.headers["content-encoding"] == "gzip"
        assert "Accept-Encoding" in resp.headers["vary"]
        plain, plain_body = raw(client, "/api/systems", {**admin_headers, **PLAIN})
        assert "content-encoding" not in plain.headers
        assert gzip.decompress(body) == plain_body

    @pytest.mark.parametrize("path", ["/api/auth/me", "/api/users", "/api/settings"])
    def test_accounts_and_settings_are_not(self, client, admin_headers, monkeypatch, path):
        monkeypatch.setattr(compression, "MINIMUM_SIZE", 1)
        resp, _ = raw(client, path, {**admin_headers, **GZIP})
        assert resp.status_code == 200
        assert "content-encoding" not in resp.headers

    @pytest.mark.parametrize("enabled", [True, False])
    def test_the_setting(self, enabled):
        app = FastAPI()
        add_compression(app, enabled)
        assert [m.cls for m in app.user_middleware] == [CompressionMiddleware] * enabled

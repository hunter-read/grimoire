"""Malformed requests answer with a 4xx, never a server error.

Each of these reached a 500 from a request anyone can send, signed in or not:
a value the 422 handler could not echo back (NaN, a value nested thousands
deep), text that is not valid Unicode, and a NUL in a path.
"""
import json

import pytest

from backend.unicode_guard import has_lone_surrogate, strip_nul

JSON = {"Content-Type": "application/json"}
DEEP = '{"a":' * 5000 + "1" + "}" * 5000


@pytest.mark.parametrize(
    "url,body",
    [
        ("/api/auth/login", '{"username": NaN, "password": "x"}'),
        ("/api/auth/login", '{"username": "x", "password": Infinity}'),
        ("/api/auth/login", '{"username": "\\ud800", "password": "x"}'),
        ("/api/auth/login", '{"username": "x", "password": "a\\udfffb"}'),
        ("/api/auth/login", '{"username": "x", "password": "x", "\\ud800": 1}'),
    ],
    ids=["nan", "infinity", "surrogate-username", "surrogate-password", "surrogate-key"],
)
def test_a_malformed_body_is_a_422(client, url, body):
    resp = client.post(url, content=body, headers=JSON)
    assert resp.status_code == 422, resp.text
    assert all("loc" in error and "msg" in error for error in resp.json()["detail"])


@pytest.mark.parametrize(
    "url,body",
    [
        ("/api/auth/login", '{"username": ' + DEEP + ', "password": "x"}'),
        ("/api/share/no-such-token/unlock", '{"password": ' + DEEP + "}"),
    ],
    ids=["login", "share-unlock"],
)
def test_a_deeply_nested_body_is_a_client_error(client, url, body):
    # Refused by the JSON parser (400) or by validation (422), by Python version.
    resp = client.post(url, content=body, headers=JSON)
    assert resp.status_code in (400, 422)


def test_a_deeply_nested_value_is_not_echoed():
    # The 422 handler's own fallback, for a parser that reads the nesting.
    import asyncio

    from fastapi.exceptions import RequestValidationError

    from backend.validation_errors import request_validation_handler

    deep: dict = {}
    node = deep
    for _ in range(5000):
        node["a"] = {}
        node = node["a"]
    error = {"type": "string_type", "loc": ["body", "username"], "msg": "bad", "input": deep}
    nan = {"type": "string_type", "loc": ["body", "password"], "msg": "bad", "input": float("nan")}
    resp = asyncio.run(request_validation_handler(None, RequestValidationError([error, nan])))  # type: ignore[arg-type]
    assert resp.status_code == 422
    detail = json.loads(bytes(resp.body))["detail"]
    assert [e["loc"] for e in detail] == [["body", "username"], ["body", "password"]]
    assert all("input" not in e for e in detail)


def test_a_value_that_can_be_written_is_still_echoed(client):
    resp = client.post("/api/auth/login", content='{"username": 5, "password": "x"}', headers=JSON)
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["input"] == 5


@pytest.mark.parametrize(
    "body",
    [
        b'{"username": "\xed\xa0\xbd", "password": "x"}',
        b'{"username": "x", "password": "a\xed\xbf\xbfb"}',
        b'{"username": "x", "password": "x", "\xed\xa0\x80": 1}',
    ],
    ids=["username", "password", "key"],
)
def test_a_surrogate_in_raw_bytes_is_a_422(client, body):
    # The bytes UTF-8 would use for a surrogate, which json.loads lets through.
    resp = client.post("/api/auth/login", content=body, headers=JSON)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"][0]["type"] == "unicode_error"


def test_a_surrogate_in_raw_bytes_is_a_422_on_a_signed_in_route(client, admin_headers):
    body = b'{"username": "u\xed\xa0\xbd", "password": "a-long-passphrase-1", "role": "player"}'
    resp = client.post("/api/users", content=body, headers={**JSON, **admin_headers})
    assert resp.status_code == 422, resp.text


def test_text_past_ascii_is_left_alone(client):
    body = '{"username": "Zoë 😀", "password": "not-the-password"}'.encode()
    resp = client.post("/api/auth/login", content=body, headers=JSON)
    assert resp.status_code == 401, resp.text


def test_a_surrogate_pair_is_ordinary_text(client):
    # An emoji written as an escaped pair is valid Unicode: the sign-in just fails.
    body = '{"username": "\\ud83d\\ude00", "password": "not-the-password"}'
    resp = client.post("/api/auth/login", content=body, headers=JSON)
    assert resp.status_code == 401, resp.text


@pytest.mark.parametrize("path", ["/a%00b", "/api/opds/a%00b/"])
def test_a_nul_in_a_path_is_not_found(client, path):
    resp = client.get(path)
    assert 400 <= resp.status_code < 500, resp.text


class TestHasLoneSurrogate:
    def test_finds_one_anywhere(self):
        assert has_lone_surrogate(b'{"a": ["x", {"b": "\\ud800"}]}')
        assert has_lone_surrogate(b'{"\\udc00": 1}')

    def test_passes_valid_text_and_non_json(self):
        assert not has_lone_surrogate(b'{"a": "plain"}')
        assert not has_lone_surrogate(b'{"a": "\\ud83d\\ude00"}')
        # An escaped backslash: the text is the six characters \ud800.
        assert not has_lone_surrogate(json.dumps({"a": "\\ud800"}).encode())
        assert not has_lone_surrogate(b'{"a": "\\ud800"')

    def test_finds_one_written_as_raw_bytes(self):
        assert has_lone_surrogate(b'{"a": "\xed\xa0\xbd"}')
        utf16 = '{"a": "'.encode("utf-16-le") + b"\x00\xd8" + '"}'.encode("utf-16-le")
        assert has_lone_surrogate(utf16)

    def test_finds_a_pair_written_as_two_raw_halves(self):
        # CESU-8: each half of an emoji's surrogate pair encoded on its own.
        # json.loads keeps them as two lone surrogates, which still can't be
        # written as UTF-8.
        assert has_lone_surrogate(b'{"a": "\xed\xa0\xbd\xed\xb8\x80"}')

    def test_reads_past_a_byte_order_mark(self):
        assert not has_lone_surrogate(b'\xef\xbb\xbf{"a": "\xc3\xa9"}')
        assert has_lone_surrogate(b'\xef\xbb\xbf{"a": "\xed\xa0\xbd"}')

    def test_passes_other_bytes_past_ascii(self):
        assert not has_lone_surrogate('{"a": "é 😀"}'.encode())
        assert not has_lone_surrogate('{"a": "é 😀"}'.encode("utf-16"))
        # Not UTF-8 at all: left for FastAPI to refuse as unreadable.
        assert not has_lone_surrogate(b'{"a": "\xff"}')


class TestStripNul:
    def test_drops_one_anywhere(self):
        body = b'{"a\\u0000": ["x\\u0000y", {"b": "\\u0000"}], "n": 1.5, "t": true, "z": null}'
        assert json.loads(strip_nul(body)) == {
            "a": ["xy", {"b": ""}], "n": 1.5, "t": True, "z": None,
        }

    def test_leaves_other_bodies_as_they_were(self):
        for body in (
            b'{"a": "plain"}',
            b'{"a": "\\u0000"',  # not JSON
        ):
            assert strip_nul(body) is body
        # An escaped backslash: the text is the six characters \u0000.
        escaped = json.dumps({"a": "\\u0000"}).encode()
        assert json.loads(strip_nul(escaped)) == {"a": "\\u0000"}


def test_form_data_is_passed_on_unread(client):
    # Form data is never JSON-parsed, so it is not refused here.
    resp = client.post("/api/auth/login", data={"username": "x", "password": "x"})
    assert resp.status_code == 422
    assert resp.json()["detail"][0]["type"] != "unicode_error"


def _run(messages, monkeypatch=None, limit=None):
    """Drive the middleware over ``messages``: (what the app read, what was sent)."""
    import asyncio

    from backend import unicode_guard

    if limit is not None:
        monkeypatch.setattr(unicode_guard, "MAX_CHECKED_BYTES", limit)
    queue = list(messages)
    read: list = []
    sent: list = []

    async def app(scope, receive, send):
        while True:
            message = await receive()
            read.append(message)
            if message["type"] != "http.request" or not message.get("more_body"):
                break

    async def receive():
        return queue.pop(0)

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "POST", "headers": [(b"content-type", b"application/json")]}
    asyncio.run(unicode_guard.JsonTextMiddleware(app)(scope, receive, send))
    return read, sent


def test_a_body_in_parts_is_checked_whole():
    read, sent = _run(
        [
            {"type": "http.request", "body": b'{"a": "\\ud8', "more_body": True},
            {"type": "http.request", "body": b'00"}', "more_body": False},
        ]
    )
    assert read == [] and sent[0]["status"] == 422


def test_a_body_in_parts_has_its_nuls_dropped():
    read, sent = _run(
        [
            {"type": "http.request", "body": b'{"a": "x\\u00', "more_body": True},
            {"type": "http.request", "body": b'00y"}', "more_body": False},
        ]
    )
    assert sent == []
    assert [json.loads(m["body"]) for m in read] == [{"a": "xy"}]


def test_a_body_too_large_to_check_is_passed_on_whole(monkeypatch):
    parts = [
        {"type": "http.request", "body": b'{"a": "\\ud800",', "more_body": True},
        {"type": "http.request", "body": b' "b": 1', "more_body": True},
        {"type": "http.request", "body": b"}", "more_body": False},
    ]
    read, sent = _run(parts, monkeypatch, limit=8)
    assert read == parts and sent == []


def test_a_client_that_goes_away_is_passed_on():
    parts = [
        {"type": "http.request", "body": b'{"a": "\\ud800"', "more_body": True},
        {"type": "http.disconnect"},
    ]
    read, sent = _run(parts)
    assert read == parts and sent == []


# --- Values a handler could not use -----------------------------------------


@pytest.fixture
def library_dir():
    """A fresh folder under books/, removed afterwards."""
    import os
    import shutil
    import uuid

    from backend.config import LIBRARY_PATH

    rel = f"books/BadInput-{uuid.uuid4().hex[:8]}/core"
    os.makedirs(os.path.join(LIBRARY_PATH, rel))
    yield rel
    shutil.rmtree(os.path.join(LIBRARY_PATH, rel.split("/core")[0]), ignore_errors=True)


def test_a_sheet_with_an_impossible_date_is_a_400(client, admin_headers):
    resp = client.post(
        "/api/characters/schemas", json={"text": "when: 2026-13-45"}, headers=admin_headers
    )
    assert resp.status_code == 400, resp.text


#: A sheet that validates, to which each case below adds one line of YAML.
_DATED_SHEET = "id: dated-sheet\nname: Dated\nfields:\n  hp: {type: number, label: HP}\n"


@pytest.mark.parametrize(
    "line",
    [
        "version: 2026-01-01\n",
        "meta:\n  2026-01-01: x\n",
        "updated: 2026-01-01T10:00:00Z\n",
        "on: x\n",
        "1: x\n",
    ],
    ids=["date-value", "date-key", "datetime-value", "on-key", "number-key"],
)
def test_a_sheet_with_an_unquoted_date_or_key_is_saved_as_text(
    client, player_headers, line
):
    resp = client.post(
        "/api/characters/schemas", json={"text": _DATED_SHEET + line}, headers=player_headers
    )
    try:
        assert resp.status_code == 200, resp.text
        if line.startswith("version"):
            assert resp.json()["version"] == "2026-01-01"
        if line in ("on: x\n", "1: x\n"):
            assert resp.json()["document"][line.split(":")[0]] == "x"
    finally:
        client.delete("/api/characters/schemas/dated-sheet", headers=player_headers)


@pytest.mark.parametrize(
    "line,message",
    [
        ("blob: !!binary aGVsbG8=\n", "not supported"),
        ("tags: !!set {a, b}\n", "not supported"),
        ("[a, b]: x\n", "plain text"),
    ],
    ids=["binary", "set", "list-key"],
)
def test_a_sheet_with_binary_data_a_set_or_a_list_key_is_a_400(
    client, player_headers, line, message
):
    resp = client.post(
        "/api/characters/schemas", json={"text": _DATED_SHEET + line}, headers=player_headers
    )
    assert resp.status_code == 400, resp.text
    assert message in resp.json()["detail"]
    # Refused before anything was stored.
    got = client.get("/api/characters/schemas/dated-sheet", headers=player_headers)
    assert got.status_code == 404, got.text


def test_an_empty_system_id_links_no_system(client, gm_headers):
    campaign = client.post("/api/campaigns", json={"name": "x", "system_id": ""}, headers=gm_headers)
    assert campaign.status_code == 201, campaign.text
    assert campaign.json()["system_id"] is None
    league = client.post("/api/leagues", json={"name": "x", "game_system_id": ""}, headers=gm_headers)
    assert league.status_code == 201, league.text
    assert league.json()["game_system_id"] is None
    resp = client.patch(
        f"/api/leagues/{league.json()['id']}", json={"game_system_id": ""}, headers=gm_headers
    )
    assert resp.status_code == 200, resp.text
    army = client.post(
        "/api/armies", json={"name": "x", "game_system_id": "", "faction_id": "", "units": []},
        headers=gm_headers,
    )
    assert army.status_code == 201, army.text


@pytest.mark.parametrize("url", ["/api/campaigns", "/api/leagues", "/api/armies"])
def test_a_blank_name_is_refused(client, gm_headers, url):
    resp = client.post(url, json={"name": "   ", "units": []}, headers=gm_headers)
    assert resp.status_code == 422, resp.text


@pytest.mark.parametrize("url", ["/api/campaigns", "/api/leagues", "/api/armies"])
def test_a_name_of_nothing_but_a_nul_is_refused(client, gm_headers, url):
    # PostgreSQL cannot store a NUL and dropped it after the blank check had passed.
    resp = client.post(url, json={"name": "\x00", "units": []}, headers=gm_headers)
    assert resp.status_code == 422, resp.text


def test_a_nul_is_dropped_before_validation(client, gm_headers):
    resp = client.post("/api/leagues", json={"name": "Spring\x00 Cup\x00"}, headers=gm_headers)
    assert resp.status_code == 201, resp.text
    assert resp.json()["name"] == "Spring Cup"


def test_tags_differing_by_a_nul_are_one_tag(client, gm_headers):
    from backend.tests.conftest import make_book, make_game_system

    book = make_book(system_id=make_game_system().id, title="Nul Tags")
    resp = client.patch(
        f"/api/books/{book.id}", json={"tags": ["abc", "ab\x00c"]}, headers=gm_headers
    )
    assert resp.status_code == 200, resp.text
    tags = client.get(f"/api/books/{book.id}", headers=gm_headers).json()["tags"]
    assert [t["name"] if isinstance(t, dict) else t for t in tags] == ["abc"]


def test_a_name_is_trimmed(client, gm_headers):
    resp = client.post("/api/leagues", json={"name": "  Spring Cup  "}, headers=gm_headers)
    assert resp.json()["name"] == "Spring Cup"
    resp = client.patch(f"/api/leagues/{resp.json()['id']}", json={"name": "  "}, headers=gm_headers)
    assert resp.status_code == 422


def test_a_list_field_sent_as_a_number_is_a_422(client, admin_headers):
    from .conftest import make_book, make_game_system

    system = make_game_system()
    book = make_book(system.id)
    cases = [
        ("patch", f"/api/books/{book.id}", {"genres": 1}),
        ("patch", f"/api/books/{book.id}", {"tags": "one"}),
        ("patch", f"/api/systems/{system.id}", {"tags": 1}),
        ("patch", f"/api/systems/{system.id}", {"genres": 1}),
        ("patch", f"/api/systems/{system.id}", {"dice_materials": 1}),
        ("post", "/api/systems/bulk", {"items": [{"id": system.id, "genres": 1}]}),
        ("post", "/api/books/bulk/tags", {"ids": [book.id], "tags": 1}),
    ]
    for method, url, body in cases:
        resp = getattr(client, method)(url, json=body, headers=admin_headers)
        assert resp.status_code == 422, (url, body, resp.text)


@pytest.mark.parametrize(
    "url", ["/api/genres", "/api/system-families", "/api/parent-systems", "/api/licenses", "/api/dice-materials"]
)
def test_a_lookup_name_past_the_column_is_a_422(client, admin_headers, url):
    resp = client.post(url, json={"name": "g" * 70000}, headers=admin_headers)
    assert resp.status_code == 422, resp.text


@pytest.mark.parametrize("level", [{"a": 1}, ["gm"], 5])
def test_a_category_level_that_is_not_a_level_is_a_400(client, admin_headers, level):
    resp = client.patch(
        "/api/settings", json={"restricted_categories": {"adventure": level}}, headers=admin_headers
    )
    assert resp.status_code == 400, resp.text


def test_an_upload_name_past_the_limit_is_a_400(client, admin_headers, library_dir):
    resp = client.post(
        "/api/files/upload",
        headers=admin_headers,
        data={"destination": library_dir},
        files={"file": ("x" * 600 + ".pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert resp.status_code == 400, resp.text


@pytest.mark.parametrize(
    "name,status", [("é" * 200, 400), ("é" * 127, 200)], ids=["400-bytes", "254-bytes"]
)
def test_a_folder_name_past_255_bytes_is_a_400(client, admin_headers, library_dir, name, status):
    """Within the 255 characters the request allows, but 400 bytes as UTF-8."""
    resp = client.post(
        "/api/files/folder", json={"parent": library_dir, "name": name}, headers=admin_headers
    )
    assert resp.status_code == status, resp.text
    if status == 400:
        assert "bytes" in resp.json()["detail"]


def test_a_folder_whose_whole_path_is_too_long_is_a_400(client, admin_headers, library_dir):
    """Each name fits, but the path as a whole is past what the system can look up."""
    import os

    from backend.config import LIBRARY_PATH

    try:
        path_max = os.pathconf(LIBRARY_PATH, "PC_PATH_MAX")
    except (OSError, ValueError):
        path_max = 4096
    segment = "n" * 250
    parent = library_dir
    # Nest folders until one more name would carry the path past the limit.
    while len(os.fsencode(os.path.join(LIBRARY_PATH, parent, segment))) < path_max:
        parent = f"{parent}/{segment}"
        os.mkdir(os.path.join(LIBRARY_PATH, parent))
    resp = client.post(
        "/api/files/folder", json={"parent": parent, "name": segment}, headers=admin_headers
    )
    assert resp.status_code == 400, resp.text
    assert "too long" in resp.json()["detail"]


@pytest.mark.parametrize(
    "name,status", [("é" * 200, 400), ("é" * 127, 200)], ids=["400-bytes", "254-bytes"]
)
def test_a_rename_past_255_bytes_is_a_400(client, admin_headers, library_dir, name, status):
    """Within the 255 characters the request allows, but 400 bytes as UTF-8."""
    resp = client.post(
        "/api/files/rename", json={"path": library_dir, "new_name": name}, headers=admin_headers
    )
    assert resp.status_code == status, resp.text
    if status == 400:
        assert "bytes" in resp.json()["detail"]


def test_a_folder_under_a_parent_with_trailing_space_is_made_in_that_parent(
    client, admin_headers, library_dir
):
    """The parent is read trimmed, so the folder goes where the guard looked."""
    import os

    from backend.config import LIBRARY_PATH

    resp = client.post(
        "/api/files/folder",
        json={"parent": library_dir + " ", "name": "x"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert os.path.isdir(os.path.join(LIBRARY_PATH, library_dir, "x"))


def _write(rel, data=b"%PDF-1.4"):
    import os

    from backend.config import LIBRARY_PATH

    path = os.path.join(LIBRARY_PATH, rel)
    with open(path, "wb") as f:
        f.write(data)
    return path


def test_a_rename_whose_sidecar_name_is_too_long_is_a_400(client, admin_headers, library_dir):
    """The book's new name fits in 255 bytes; its cover's would not."""
    import os

    book = _write(f"{library_dir}/a.pdf")
    cover = _write(f"{library_dir}/a.cover.jpg", b"jpeg")
    resp = client.post(
        "/api/files/rename",
        json={"path": f"{library_dir}/a.pdf", "new_name": "x" * 251 + ".pdf"},
        headers=admin_headers,
    )
    assert resp.status_code == 400, resp.text
    assert "bytes" in resp.json()["detail"]
    # Nothing moved.
    assert os.path.exists(book) and os.path.exists(cover)


def test_a_move_whose_suffixed_sidecar_name_is_too_long_is_skipped(
    client, admin_headers, library_dir
):
    """A clash gives the book "<name> (2).pdf", which fits; its cover's would not."""
    import os

    name = "y" * 245  # its cover is 255 bytes, "<name> (2).pdf" 253 and its cover 259
    os.makedirs(os.path.join(os.path.dirname(_write(f"{library_dir}/keep")), "dest"))
    book = _write(f"{library_dir}/{name}.pdf")
    cover = _write(f"{library_dir}/{name}.cover.jpg", b"jpeg")
    _write(f"{library_dir}/dest/{name}.pdf")
    resp = client.post(
        "/api/files/move",
        json={
            "sources": [f"{library_dir}/{name}.pdf"],
            "destination": f"{library_dir}/dest",
            "on_conflict": "rename",
        },
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["moved"] == []
    assert "bytes" in body["skipped"][0]["reason"]
    assert os.path.exists(book) and os.path.exists(cover)


def test_carrying_a_sidecar_to_a_name_too_long_leaves_it_in_place(tmp_path):
    from backend.services.library_fs.moves import _carry_sidecars

    src = tmp_path / "a.pdf"
    cover = tmp_path / "a.cover.jpg"
    cover.write_bytes(b"jpeg")
    # As after the book's own move: only the sidecar is left at the old name.
    assert _carry_sidecars(src, tmp_path / ("z" * 251 + ".pdf"), is_dir=False) == []
    assert cover.exists()


def _deep_folder(library_dir, room):
    """A folder nested until only ``room`` bytes of path are left below it."""
    import os

    from backend.config import LIBRARY_PATH

    try:
        path_max = os.pathconf(LIBRARY_PATH, "PC_PATH_MAX")
    except (OSError, ValueError):
        path_max = 4096
    parent = library_dir
    segment = "n" * 200
    while len(os.fsencode(os.path.join(LIBRARY_PATH, parent, segment))) < path_max - room:
        parent = f"{parent}/{segment}"
        os.mkdir(os.path.join(LIBRARY_PATH, parent))
    return parent, path_max


def test_a_rename_whose_whole_path_is_too_long_is_a_400(client, admin_headers, library_dir):
    import os

    from backend.config import LIBRARY_PATH

    parent, path_max = _deep_folder(library_dir, 60)
    _write(f"{parent}/a.pdf")
    room = path_max - len(os.fsencode(os.path.join(LIBRARY_PATH, parent))) - 1
    resp = client.post(
        "/api/files/rename",
        json={"path": f"{parent}/a.pdf", "new_name": "w" * (room + 10) + ".pdf"},
        headers=admin_headers,
    )
    assert resp.status_code == 400, resp.text
    assert "too long" in resp.json()["detail"]


@pytest.mark.parametrize("on_conflict", ["skip", "rename", "replace"])
def test_an_upload_whose_whole_path_is_too_long_is_a_400(
    client, admin_headers, library_dir, on_conflict
):
    """The name fits in 255 bytes; the path to it does not."""
    import os

    from backend.config import LIBRARY_PATH

    parent, path_max = _deep_folder(library_dir, 60)
    room = path_max - len(os.fsencode(os.path.join(LIBRARY_PATH, parent))) - 1
    resp = client.post(
        "/api/files/upload",
        headers=admin_headers,
        data={"destination": parent, "on_conflict": on_conflict},
        files={"file": ("u" * (room + 10) + ".pdf", b"%PDF-1.4", "application/pdf")},
    )
    assert resp.status_code == 400, resp.text
    assert "too long" in resp.json()["detail"]


def test_a_rename_onto_a_link_to_itself_is_a_conflict(client, admin_headers, library_dir):
    """The guard can't follow the link, but its name is taken all the same."""
    import os

    from backend.config import LIBRARY_PATH

    _write(f"{library_dir}/a.pdf")
    loop = os.path.join(LIBRARY_PATH, library_dir, "loop.pdf")
    os.symlink(loop, loop)
    resp = client.post(
        "/api/files/rename",
        json={"path": f"{library_dir}/a.pdf", "new_name": "loop.pdf"},
        headers=admin_headers,
    )
    assert resp.status_code == 409, resp.text
    assert "already exists" in resp.json()["detail"]


def test_a_parent_with_backslashes_and_a_trailing_space(client, admin_headers, library_dir):
    import os

    from backend.config import LIBRARY_PATH

    resp = client.post(
        "/api/files/folder",
        json={"parent": library_dir.replace("/", "\\") + " ", "name": "x"},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    assert os.path.isdir(os.path.join(LIBRARY_PATH, library_dir, "x"))


def test_a_failed_rename_names_no_absolute_path(client, admin_headers, library_dir, monkeypatch):
    from backend.config import LIBRARY_PATH
    from backend.services.library_fs import moves

    def fail(src, dest):
        raise OSError(5, "Input/output error", str(src), None, str(dest))

    monkeypatch.setattr(moves.os, "replace", fail)
    resp = client.post(
        "/api/files/rename", json={"path": library_dir, "new_name": "renamed"}, headers=admin_headers
    )
    assert resp.status_code == 500, resp.text
    detail = resp.json()["detail"]
    assert detail == "Could not rename: Input/output error"
    assert LIBRARY_PATH not in detail


def test_os_reason_falls_back_to_the_error_type():
    from backend.services.library_fs.paths import os_reason

    assert os_reason(OSError(2, "No such file or directory", "/abs/x")) == (
        "No such file or directory"
    )
    assert os_reason(OSError("/abs/x")) == "OSError"


def test_an_upload_name_at_the_limit_is_kept(client, admin_headers, library_dir):
    name = "x" * 251 + ".pdf"  # 255 bytes: no room for the temporary ".part" name
    resp = client.post(
        "/api/files/upload",
        headers=admin_headers,
        data={"destination": library_dir},
        files={"file": (name, b"%PDF-1.4", "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["name"] == name


def test_a_malformed_uvtt_reads_as_unreadable(tmp_path):
    import base64
    import struct
    import zlib

    from backend.services.media import maps

    deep = tmp_path / "deep.uvtt"
    deep.write_text("[" * 50000 + "]" * 50000)
    with pytest.raises(ValueError):
        maps.load_vtt(str(deep))

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    # A PNG header claiming 60000 x 60000 pixels, with no real image behind it.
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0))
        + chunk(b"IEND", b"")
    )
    bomb = tmp_path / "bomb.uvtt"
    bomb.write_text(json.dumps({"format": 0.3, "image": base64.b64encode(png).decode()}))
    assert maps.vtt_image_size(str(bomb)) == (None, None)


class TestTextParsedFromAField:
    """JSON or YAML a handler parses itself is held to the body's rule.

    The middleware only reads the request body, so a sheet sent as text, or an
    uploaded file, carried a lone surrogate past it - into the database, where
    every later read of it failed.
    """

    SHEET = "surrogate-check-sheet"

    def _sheet(self, label: str) -> str:
        return json.dumps(
            {"id": self.SHEET, "name": "Checked", "fields": {"hp": {"type": "number", "label": "HP"}}}
        ).replace('"HP"', label)

    @pytest.mark.parametrize(
        "text",
        [
            # JSON spelling the escape inside the text field.
            None,
            # YAML's double-quoted escape.
            f'id: {SHEET}\nname: "\\ud800"\nfields:\n  hp: {{type: number, label: HP}}\n',
        ],
        ids=["json", "yaml"],
    )
    def test_a_sheet_holding_one_is_refused_and_the_stored_one_still_reads(
        self, client, player_headers, text
    ):
        good = client.post(
            "/api/characters/schemas", json={"text": self._sheet('"HP"')}, headers=player_headers
        )
        assert good.status_code == 200, good.text
        try:
            bad = text if text is not None else self._sheet('"\\ud800"')
            resp = client.post("/api/characters/schemas", json={"text": bad}, headers=player_headers)
            assert resp.status_code == 400, resp.text
            assert resp.json()["detail"] == "That sheet holds text that is not valid Unicode"
            got = client.get(f"/api/characters/schemas/{self.SHEET}", headers=player_headers)
            assert got.status_code == 200, got.text
            assert "Checked" in got.text
        finally:
            client.delete(f"/api/characters/schemas/{self.SHEET}", headers=player_headers)

    def test_a_wiki_import_holding_one_is_refused(self, client, gm_headers):
        c = client.post(
            "/api/campaigns", json={"name": "Surrogate import", "is_gm_campaign": True},
            headers=gm_headers,
        ).json()
        data = b'{"grimoire_wiki_version": 1, "pages": [{"title": "\\ud800", "body": "x"}]}'
        resp = client.post(
            f"/api/campaigns/{c['id']}/wiki/import",
            files={"file": ("w.json", data, "application/json")},
            headers=gm_headers,
        )
        assert resp.status_code == 400, resp.text
        assert resp.json()["detail"] == "That file holds text that is not valid Unicode"
        assert client.get(f"/api/campaigns/{c['id']}/wiki", headers=gm_headers).json() == []
        client.delete(f"/api/campaigns/{c['id']}", headers=gm_headers)

    def test_a_character_import_file_holding_one_is_refused(self):
        from fastapi import HTTPException

        from backend.routers.characters.importers import _parse

        with pytest.raises(HTTPException) as caught:
            _parse('{"name": "\\udfff"}')
        assert caught.value.status_code == 400
        assert _parse('{"name": "\\ud83d\\ude00"}') == {"name": "\U0001f600"}


def test_holds_lone_surrogate_walks_every_container():
    from backend.unicode_guard import holds_lone_surrogate

    assert holds_lone_surrogate({"a": [("x", {"b": "\ud800"})]})
    assert holds_lone_surrogate({"\udc00": 1})
    assert not holds_lone_surrogate({"a": ["plain", 1, None, ("\U0001f600",)]})

"""What one connector action may take up: its time, its user's share of the
workers, and an address or answer that is not fit to use."""
import socketserver
import threading
import time

import httpx
import pytest

from backend.config import SessionLocal
from backend.models import ConnectorConnection
from backend.services.connectors import client as connector_client
from backend.services.connectors.client import Endpoint, open_client, send
from backend.services.connectors.errors import ConnectorError

from .test_connectors_api import INSTANCE, _connect, cozy  # noqa: F401 - a fixture


@pytest.fixture
def dribbler():
    """A server that answers a byte at a time, and never finishes."""
    stop = threading.Event()

    class Handler(socketserver.BaseRequestHandler):
        def handle(self):
            self.request.recv(65536)
            try:
                self.request.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n")
                if self.server.ends_with_connection:
                    self.request.sendall(b"Connection: close\r\n\r\n{}")
                else:
                    self.request.sendall(b"Content-Length: 100000\r\n\r\n")
                while not stop.wait(0.05):
                    self.request.sendall(b" ")
            except OSError:
                pass

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True
        allow_reuse_address = True
        ends_with_connection = False

    server = Server(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    stop.set()
    server.shutdown()
    server.server_close()


def _endpoint(server=None, **fields) -> Endpoint:
    address = f"http://127.0.0.1:{server.server_address[1]}" if server else "http://127.0.0.1:9"
    values = {"service": "Cozy", "address": address, "header": "X-Key", "prefix": "", "key": "k",
              "public_only": False, **fields}
    return Endpoint(**values)


@pytest.mark.parametrize("ends_with_connection", [False, True])
def test_a_server_that_dribbles_is_given_up_on(dribbler, monkeypatch, ends_with_connection):
    """Each byte restarts the read timeout, so only a limit on the whole ends it. An
    answer that ends with its connection must not pass for a complete one."""
    dribbler.ends_with_connection = ends_with_connection
    monkeypatch.setattr(connector_client, "TOTAL_TIMEOUT", 0.6)
    # Where nothing bounds the whole, this ends the wait instead of the test hanging.
    monkeypatch.setattr(connector_client, "MAX_RESPONSE_BYTES", 100)
    endpoint = _endpoint(dribbler)
    began = time.monotonic()
    with pytest.raises(ConnectorError) as exc, open_client(endpoint) as client:
        send(client, endpoint, "GET", "/api/me")
    assert exc.value.status == 504
    assert time.monotonic() - began < 3


def test_an_action_out_of_time_sends_nothing_more(dribbler, monkeypatch):
    monkeypatch.setattr(connector_client, "TOTAL_TIMEOUT", 0.05)
    endpoint = _endpoint(dribbler)
    with open_client(endpoint) as client:
        assert client.deadline._timer.join(2) is None
        with pytest.raises(ConnectorError) as exc:
            send(client, endpoint, "GET", "/api/me")
    assert exc.value.status == 504


def test_a_connection_opened_as_time_runs_out_is_closed(dribbler):
    deadline = connector_client._Deadline(60)
    deadline._expire()
    endpoint = _endpoint(dribbler)
    with httpx.Client() as client, pytest.raises(httpx.HTTPError):
        client.get(endpoint.address, extensions={"trace": deadline.trace})


def test_a_user_has_a_few_actions_waiting_at_most():
    mine, theirs = _endpoint(user_id="one"), _endpoint(user_id="two")
    held = [open_client(mine) for _ in range(connector_client.MAX_CONCURRENT)]
    for client in held:
        client.__enter__()
    try:
        with pytest.raises(ConnectorError) as exc, open_client(mine):
            pass
        assert exc.value.status == 429 and exc.value.retry_after
        with open_client(theirs):
            pass
        held.pop().__exit__(None, None, None)
        with open_client(mine):
            pass
    finally:
        for client in held:
            client.__exit__(None, None, None)
    assert not connector_client._waiting


def test_an_action_that_cannot_start_gives_its_turn_back(monkeypatch):
    client = open_client(_endpoint(user_id="one"))

    def no_thread():
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(client.deadline, "start", no_thread)
    with pytest.raises(RuntimeError), client:
        pass
    assert not connector_client._waiting


# What httpx refuses to send to: a control character, a host no name can have, and a
# punycode host that decodes to nothing.
UNSENDABLE = ["https://example.com/\u007f", "https://\U0001f600.example", "https://xn--zz.example"]


@pytest.mark.parametrize("address", UNSENDABLE)
def test_an_address_nothing_can_be_sent_to_is_refused(client, admin_headers, cozy, address):  # noqa: F811
    assert _connect(client, admin_headers, address=address).status_code == 400
    for field in ("instance_address", "instance_public_address"):
        resp = client.patch(
            "/api/connectors/cozy/settings", json={field: address}, headers=admin_headers
        )
        assert resp.status_code == 400, (field, resp.text)


@pytest.mark.parametrize("address", UNSENDABLE)
def test_an_address_already_saved_is_an_error_to_read(address):
    endpoint = _endpoint(address=address)
    with open_client(endpoint) as client, pytest.raises(ConnectorError) as exc:
        send(client, endpoint, "GET", "/api/me")
    assert exc.value.status in (400, 502)


def test_what_a_service_answers_is_kept_without_control_characters(
    client, admin_headers, cozy  # noqa: F811
):
    cozy.routes[("GET", "/api/campaigns")] = lambda r: httpx.Response(
        200, content=b'{"account": "a\\u0000b\\nc\\ud800", "campaigns": []}'
    )
    resp = _connect(client, admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["connections"][0]["account"] == "a b c"
    db = SessionLocal()
    try:
        assert db.query(ConnectorConnection).one().account == "a b c"
        assert db.query(ConnectorConnection).one().address in (None, "", INSTANCE)
    finally:
        db.close()


def test_an_answer_nested_past_reading_is_not_an_error(client, admin_headers, cozy):  # noqa: F811
    cozy.routes[("GET", "/api/campaigns")] = lambda r: httpx.Response(200, content=b"[" * 100_000)
    assert _connect(client, admin_headers).status_code == 200


def test_targets_are_listed_without_what_cannot_be_sent(client, admin_headers, cozy):  # noqa: F811
    assert _connect(client, admin_headers).status_code == 200
    cozy.routes[("GET", "/api/campaigns")] = lambda r: httpx.Response(
        200,
        content=b'{"campaigns": [{"id": "ok", "name": "A\\ud800B", "userRole": "GM\\u0000"},'
        b' {"id": "x\\udfff", "name": "Bad"}]}',
    )
    resp = client.get("/api/connectors/cozy/targets/campaign", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == [{"id": "ok", "name": "A B", "detail": "GM"}]


def _handout(client, headers):
    campaign = client.post(
        "/api/campaigns", json={"name": "Lost copy", "is_gm_campaign": True}, headers=headers
    ).json()["id"]
    page = client.post(
        f"/api/campaigns/{campaign}/wiki", json={"title": "Note", "body": "Text"}, headers=headers
    ).json()["id"]
    return f"/api/campaigns/{campaign}/wiki/{page}"


def test_making_a_lost_copy_again_shares_the_time_limit(
    client, admin_headers, cozy, monkeypatch  # noqa: F811
):
    """The update that finds no copy and the send that replaces it are one action."""
    from backend.services.connectors import engine

    opened = []
    real = engine.open_client
    monkeypatch.setattr(engine, "open_client", lambda e: opened.append(e) or real(e))
    assert _connect(client, admin_headers).status_code == 200
    page = _handout(client, admin_headers)
    body = {"targets": {"gm_campaign": "c-gm"}, "options": {}}
    first = client.post(f"{page}/send/cozy", json=body, headers=admin_headers)
    assert first.status_code == 200, first.text
    cozy.routes[("PUT", "/api/assets/documents/doc-1/content")] = lambda r: httpx.Response(404)
    opened.clear()
    again = client.post(f"{page}/send/cozy", json=body, headers=admin_headers)
    assert again.status_code == 200, again.text
    assert len(opened) == 1


def test_a_body_json_cannot_hold_is_refused():
    """A number saved from an earlier answer can be NaN, which Python's JSON reads."""
    endpoint = _endpoint()
    with open_client(endpoint) as client:
        with pytest.raises(ConnectorError) as refused:
            send(client, endpoint, "POST", "/maps", json_body={"size": float("nan")})
    assert refused.value.status == 400

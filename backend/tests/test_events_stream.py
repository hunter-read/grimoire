"""``GET /api/events``, and getting an event from where it happened to there.

The stream is driven directly for the most part: the test client collects a
whole response before returning it, and this one does not end. One test runs a
real server, for what only that can show.
"""
import asyncio
import datetime
import importlib
import json
import os
import socket
import threading
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend import events
from backend.auth import CurrentUser, decode_token
from backend.clock import utcnow_naive
from backend.config import SessionLocal, _memory_handler, logger
from backend.events import logs, origin, publisher as publisher_module, relay
from backend.events.hub import Event, Hub
from backend.events.publisher import Publisher
from backend.models import AuthSession
from backend.routers.events import core
from backend.services.jobs import Job
from backend.tests._tables import make_table

# By name: the package exports its hub under the module's own name.
hub_module = importlib.import_module("backend.events.hub")


@pytest.fixture(autouse=True)
def _open_hub():
    """A stopped server elsewhere in the suite must not leave the hub closed."""
    events.hub.reopen()
    yield
    events.hub.reopen()
    assert not events.hub.has_streams()


@pytest.fixture
def account(client, admin_headers):
    """A player signed in once, as the stream's user."""
    name = f"live-{uuid.uuid4().hex[:8]}"
    created = client.post(
        "/api/users",
        json={"username": name, "password": "livepass12345", "role": "player"},
        headers=admin_headers,
    )
    token = client.post(
        "/api/auth/login", json={"username": name, "password": "livepass12345"}
    ).json()["token"]
    user = CurrentUser(
        id=created.json()["id"], username=name, role="player", session_id=decode_token(token)["sid"]
    )
    user.token = token
    return user


@pytest.fixture
def admin_user(admin_id, admin_token):
    return CurrentUser(
        id=admin_id, username="admin", role="admin", session_id=decode_token(admin_token)["sid"]
    )


async def _read(response) -> dict:
    message = await asyncio.wait_for(anext(response.body_iterator), 5)
    assert message.startswith("data: ") and message.endswith("\n\n")
    return json.loads(message[len("data: "):])


async def _open(user):
    response = await core.stream_events(user)
    assert (await _read(response))["type"] == "hello"
    return response


async def _ended(response) -> bool:
    try:
        await asyncio.wait_for(anext(response.body_iterator), 5)
    except StopAsyncIteration:
        return True
    return False


class TestStream:
    def test_needs_a_session(self, client):
        client.cookies.clear()
        assert client.get("/api/events").status_code == 401

    def test_an_api_key_is_refused(self, client, admin_headers):
        key = client.post(
            "/api/api-keys", json={"name": "k", "permissions": {"*": "write"}}, headers=admin_headers
        ).json()["key"]
        assert client.get("/api/events", headers={"X-API-Key": key}).status_code == 403

    def test_headers_keep_a_proxy_from_holding_it_back(self, account):
        async def flow():
            response = await _open(account)
            await response.body_iterator.aclose()
            return response

        response = asyncio.run(flow())
        assert response.media_type == "text/event-stream"
        assert response.headers["x-accel-buffering"] == "no"
        assert "no-transform" in response.headers["cache-control"]

    def test_only_events_for_this_user_arrive(self, account):
        async def flow():
            response = await _open(account)
            events.publish(Event("note.updated", {"id": "secret"}, users=frozenset({"someone"})))
            events.publish(Event("scan.status", {"status": {}}, roles=frozenset({"admin"})))
            events.publish(Event("note.updated", {"id": "mine"}, users=frozenset({account.id})))
            seen = await _read(response)
            await response.body_iterator.aclose()
            return seen

        assert asyncio.run(flow()) == {"type": "note.updated", "id": "mine"}

    def test_an_admin_starts_with_the_scan_statuses(self, admin_user):
        async def flow():
            response = await _open(admin_user)
            seen = [await _read(response), await _read(response)]
            await response.body_iterator.aclose()
            return seen

        scan, dupes = asyncio.run(flow())
        assert scan["type"] == "scan.status" and scan["status"]["running"] is False
        assert dupes["type"] == "duplicates.status" and "groups_found" in dupes["status"]

    def test_silence_is_broken_by_pings(self, account, monkeypatch):
        monkeypatch.setattr(core, "PING_SECONDS", 0.01)

        async def flow():
            response = await _open(account)
            seen = await _read(response)
            await response.body_iterator.aclose()
            return seen

        assert asyncio.run(flow()) == {"type": "ping"}

    def test_signing_out_ends_it(self, account):
        async def flow():
            response = await _open(account)
            db = SessionLocal()
            try:
                db.get(AuthSession, account.session_id).revoked_at = utcnow_naive()
                await asyncio.to_thread(db.commit)
            finally:
                db.close()
            return await _ended(response)

        assert asyncio.run(flow())

    def test_turning_guest_access_off_ends_a_guests(self, client, admin_headers):
        def switch(on):
            resp = client.patch(
                "/api/settings", json={"guest_access_enabled": on}, headers=admin_headers
            )
            assert resp.status_code == 200, resp.text

        switch(True)
        table = make_table(client, admin_headers)
        made = table.call("POST", "/guests", table.owner, 201, nickname="Gus")
        signed_in = client.post("/api/auth/guest-login", json={"code": made["guest_code"]})
        assert signed_in.status_code == 200, signed_in.text
        token = decode_token(signed_in.json()["token"])
        guest = CurrentUser(
            id=token["sub"], username=token["username"], role="guest", session_id=token["sid"]
        )

        async def flow():
            response = await _open(guest)
            await asyncio.to_thread(switch, True)
            events.publish(Event("note.updated", {"id": "n"}, users=frozenset({guest.id})))
            assert (await _read(response))["type"] == "note.updated"
            await asyncio.to_thread(switch, False)
            return await _ended(response)

        try:
            assert asyncio.run(flow())
            with pytest.raises(HTTPException) as refused:
                asyncio.run(core.stream_events(guest))
            assert refused.value.status_code == 401
        finally:
            switch(True)

    def test_an_expired_session_ends_it_at_the_next_check(self, account, monkeypatch):
        monkeypatch.setattr(core, "PING_SECONDS", 0.01)
        monkeypatch.setattr(core, "RECHECK_SECONDS", 0.0)

        async def flow():
            response = await _open(account)
            db = SessionLocal()
            try:
                row = db.get(AuthSession, account.session_id)
                row.expires_at = utcnow_naive() - datetime.timedelta(minutes=1)
                db.commit()
            finally:
                db.close()
            for _ in range(5):
                if await _ended(response):
                    return True
            return False

        assert asyncio.run(flow())

    def test_a_check_that_passes_says_nothing(self, account):
        async def flow():
            response = await _open(account)
            events.publish(Event("account.changed", users=frozenset({account.id})))
            events.publish(Event("library.updated", roles=frozenset({"player"})))
            seen = await _read(response)
            await response.body_iterator.aclose()
            return seen

        assert asyncio.run(flow()) == {"type": "library.updated"}

    def test_a_check_puts_an_admins_scan_statuses_right(self, admin_user):
        async def flow():
            response = await _open(admin_user)
            for _ in range(2):
                await _read(response)
            events.publish(Event("account.changed", users=frozenset({admin_user.id})))
            seen = [(await _read(response))["type"] for _ in range(2)]
            await response.body_iterator.aclose()
            return seen

        assert asyncio.run(flow()) == ["scan.status", "duplicates.status"]

    def test_a_token_without_a_session_gets_no_longer_than_its_lifetime(
        self, account, monkeypatch
    ):
        monkeypatch.setattr(core.config, "ACCESS_TOKEN_EXPIRE_MINUTES", 0)
        account.session_id = None

        async def flow():
            response = await _open(account)
            events.publish(Event("account.changed", users=frozenset({account.id})))
            return await _ended(response)

        assert asyncio.run(flow())

    @pytest.mark.parametrize("gone", ["account", "session"])
    def test_a_dead_session_is_refused(self, account, gone):
        if gone == "account":
            account.id = "nobody"
        else:
            account.session_id = "ended"
        with pytest.raises(HTTPException) as refused:
            asyncio.run(core.stream_events(account))
        assert refused.value.status_code == 401

    def test_too_many_streams_are_refused(self, account, monkeypatch):
        monkeypatch.setattr(hub_module, "MAX_PER_USER", 1)

        async def flow():
            response = await _open(account)
            try:
                await core.stream_events(account)
            finally:
                await response.body_iterator.aclose()

        with pytest.raises(HTTPException) as refused:
            asyncio.run(flow())
        assert refused.value.status_code == 429


class TestHub:
    def test_a_page_that_stops_reading_is_told_to_ask_again(self):
        hub = Hub()

        async def flow():
            sub = hub.subscribe("u", "player")
            for n in range(hub_module.MAX_QUEUED + 1):
                hub.deliver(Event("note.updated", {"id": str(n)}, users=frozenset({"u"})))
            return [(await sub.next(1)).type for _ in range(2)]

        assert asyncio.run(flow()) == ["account.changed", "resync"]

    def test_a_close_survives_a_backlog(self):
        hub = Hub()

        async def flow():
            sub = hub.subscribe("u", "player")
            for _ in range(hub_module.MAX_QUEUED - 1):
                hub.deliver(Event("ping", users=frozenset({"u"})))
            hub.close()
            hub.deliver(Event("ping", users=frozenset({"u"})))
            return await sub.next(1)

        assert asyncio.run(flow()) is None

    def test_a_stream_opened_while_closing_ends(self):
        hub = Hub()
        hub.close()

        async def flow():
            return await hub.subscribe("u", "player").next(1)

        assert asyncio.run(flow()) is None

    def test_a_stream_whose_loop_is_gone_is_harmless(self):
        hub = Hub()

        async def flow():
            hub.subscribe("u", "player")

        asyncio.run(flow())
        hub.deliver(Event("ping", users=frozenset({"u"})))

    def test_an_event_crosses_workers_whole(self):
        event = Event("x", {"id": "1"}, users=frozenset({"a", "b"}), roles=frozenset({"admin"}))
        assert Event.from_wire(json.loads(json.dumps(event.to_wire()))) == event


@pytest.fixture
def listened():
    """The app's publisher with a listener on it, and what it heard."""
    heard = []
    events.add_listener(heard.append)
    yield heard
    events.remove_listener(heard.append)


class TestPublisher:
    def test_a_listener_hears_events_and_a_broken_one_costs_nothing(self):
        publisher, heard = Publisher(), []

        def broken(_event):
            raise RuntimeError("no")

        publisher.add_listener(broken)
        publisher.add_listener(heard.append)
        publisher.publish(Event("x"))
        assert publisher.flush()
        publisher.remove_listener(broken)
        publisher.publish(Event("y"))
        assert publisher.flush()
        assert [event.type for event in heard] == ["x", "y"]

    def test_a_burst_of_changes_is_one_event_with_the_last_state(self, monkeypatch):
        monkeypatch.setattr(publisher_module, "MIN_INTERVAL", 0.2)
        publisher, heard, state = Publisher(), [], {"n": 0}
        publisher.add_listener(heard.append)
        publisher.register_source("s", lambda: Event("s", dict(state)))
        for n in range(1, 101):
            state["n"] = n
            publisher.touch("s")
        assert publisher.flush()
        assert len(heard) <= 3
        assert heard[-1].data == {"n": 100}

    def test_a_source_that_fails_is_skipped(self):
        publisher, heard = Publisher(), []
        publisher.add_listener(heard.append)
        publisher.register_source("bad", lambda: 1 / 0)
        publisher.touch("bad")
        publisher.touch("never registered")
        assert publisher.flush()
        assert heard == []

    def test_nothing_starts_while_nobody_listens(self):
        publisher = Publisher()
        publisher.register_source("s", lambda: Event("s"))
        publisher.touch("s")
        publisher.publish(Event("x"))
        assert publisher._thread is None

    def test_the_tab_that_made_a_change_is_named(self, listened):
        seen = []

        async def app(_scope, _receive, _send):
            seen.append(origin.current_origin())
            events.publish(Event("x"))

        async def send(headers):
            scope = {"type": "http", "headers": headers}
            await origin.OriginMiddleware(app)(scope, None, None)

        asyncio.run(send([(b"x-client-id", b"tab-12345678")]))
        asyncio.run(send([(b"x-client-id", b"<script>")]))
        asyncio.run(send([]))
        assert seen == ["tab-12345678", None, None]
        assert publisher_module.publisher.flush()
        named = [event.data.get("origin") for event in listened if event.type == "x"]
        assert named == ["tab-12345678", None, None]


class TestJobs:
    @pytest.fixture
    def job(self):
        name = f"live_{uuid.uuid4().hex[:8]}"
        job = Job(name, {"running": False, "done": 0}, event=f"{name}.status")
        yield job
        for path in (job.lock_path(), job.stop_file()):
            if os.path.exists(path):
                os.remove(path)

    def test_progress_is_sent_with_the_status_in_it(self, job, listened):
        job.update({"running": True, "done": 3})
        assert publisher_module.publisher.flush()
        event = [e for e in listened if e.type == job.event][-1]
        assert event.data["status"]["done"] == 3
        assert event.reaches("x", "admin") and not event.reaches("x", "gm")

    def test_the_last_word_is_not_running_while_the_lock_is_still_held(
        self, job, listened, monkeypatch
    ):
        monkeypatch.setattr(events, "multiple_workers", lambda: True)
        with job.run_lock():
            job.update({"running": True})
            job.update({"running": False})
            assert publisher_module.publisher.flush()
            assert job.status_anywhere()["running"] is False
        assert [e for e in listened if e.type == job.event][-1].data["status"]["running"] is False

    def test_a_job_on_another_worker_shows(self, job, monkeypatch):
        monkeypatch.setattr(events, "multiple_workers", lambda: True)
        assert job.status_anywhere()["running"] is False
        monkeypatch.setattr(job, "lock_held", lambda: True)
        assert job.status_anywhere()["running"] is True

        theirs = Event(job.event, {"status": {"running": True, "done": 7}})
        monkeypatch.setattr(events.hub, "remote_status", lambda _name: (1.0, theirs))
        assert job.status_anywhere()["done"] == 7
        # Finished there, which its last word tells; this worker knows nothing of it.
        ended = Event(job.event, {"status": {"running": False, "done": 9}})
        monkeypatch.setattr(events.hub, "remote_status", lambda _name: (999.0, ended))
        job._changed_at = time.monotonic() - 2000
        assert job.status_anywhere()["done"] == 9
        job._changed_at = time.monotonic()  # One has run here since.
        assert job.status_anywhere().get("done") != 9
        # Not heard from since: whatever ran there is gone.
        monkeypatch.setattr(events.hub, "remote_status", lambda _name: (999.0, theirs))
        assert job.status_anywhere()["running"] is False

    def test_a_finished_scan_that_found_something_is_told_to_everyone_but_guests(
        self, listened, monkeypatch
    ):
        from backend.services.library_scan import runner

        monkeypatch.setattr(runner, "get_status", lambda: {"new_books": 0})
        runner._announce_library_change({"missing_books": 0})
        monkeypatch.setattr(runner, "get_status", lambda: {"new_books": 2})
        runner._announce_library_change({})
        assert publisher_module.publisher.flush()
        (event,) = [e for e in listened if e.type == "library.updated"]
        assert event.reaches("x", "player") and not event.reaches("x", "guest")

    @pytest.mark.parametrize("walked", [{"missing_maps": 1}, {"removed_systems": 1}])
    def test_a_scan_that_only_found_things_gone_is_told_too(self, listened, monkeypatch, walked):
        from backend.services.library_scan import runner

        monkeypatch.setattr(runner, "get_status", lambda: {"new_books": 0})
        runner._announce_library_change(walked)
        assert publisher_module.publisher.flush()
        assert [e.type for e in listened].count("library.updated") == 1

    def test_new_log_lines_are_told_to_admins(self, listened):
        events.watch_logs()
        logger.info("Something to read")
        assert publisher_module.publisher.flush()
        assert logs.LOGS_CHANGED in {event.type for event in listened}
        assert _memory_handler.on_entry is not None


class _FakePubSub:
    def __init__(self, messages):
        self.messages, self.channel, self.closed = messages, None, False

    def subscribe(self, channel):
        self.channel = channel

    def get_message(self, timeout):
        return self.messages.pop(0) if self.messages else None

    def close(self):
        self.closed = True


def _from_another_worker(monkeypatch, *sent) -> bytes:
    with monkeypatch.context() as patch:
        patch.setattr(relay, "NODE", "another")
        return relay._encode(list(sent))


class TestRelay:
    @pytest.fixture
    def delivered(self, monkeypatch):
        seen = []
        monkeypatch.setattr(
            relay.hub, "deliver", lambda event, remote=False: seen.append((event.type, remote))
        )
        return seen

    @pytest.fixture
    def folder(self, tmp_path, monkeypatch):
        monkeypatch.setattr(relay, "_relay_dir", lambda: str(tmp_path))
        monkeypatch.setattr(relay, "FILE_POLL_SECONDS", 0)
        return tmp_path

    def test_a_lone_worker_relays_nothing(self):
        assert relay.multiple_workers() is False
        assert relay.Relay().needed() is False
        relay.Relay().listen()

    def test_files_carry_events_between_workers(self, folder, delivered, monkeypatch):
        old = _from_another_worker(monkeypatch, Event("before"))
        (folder / "another-1.jsonl").write_bytes(old + b"\n")
        reader = relay.FileReader()
        line = _from_another_worker(monkeypatch, Event("after"), Event("too"))
        with open(folder / "another-1.jsonl", "ab") as handle:
            handle.write(line + b"\n" + line[:20])
            handle.flush()
            reader.read()
            assert delivered == [("after", True), ("too", True)]
            handle.write(line[20:] + b"\n")
        (folder / "third-1.jsonl").write_bytes(b"not json\n" + line + b"\n")
        reader.read()
        assert len(delivered) == 6
        # Cleared from the temp directory and begun again.
        (folder / "another-1.jsonl").write_bytes(line + b"\n")
        reader.read()
        assert len(delivered) == 8
        (folder / "another-1.jsonl").unlink()
        reader.read()
        reader.close()
        assert len(delivered) == 8

    def test_a_worker_does_not_hear_itself(self, folder, delivered):
        reader = relay.FileReader()
        relay.FileWriter().write(relay._encode([Event("mine")]))
        reader.read()
        relay._deliver(relay._encode([Event("mine")]))
        assert delivered == []

    def test_files_do_not_grow_forever(self, folder, monkeypatch):
        stale = folder / "stopped-1.jsonl"
        stale.write_bytes(b"x\n")
        os.utime(stale, (1, 1))
        monkeypatch.setattr(relay, "_MAX_FILE_BYTES", 10)
        writer = relay.FileWriter()
        for _ in range(6):
            writer.write(b"0123456789")
        left = sorted(path.name for path in folder.iterdir())
        assert left == [f"{relay.NODE}-6.jsonl"] or len(left) <= 2
        assert "stopped-1.jsonl" not in left

    def test_valkey_carries_events_between_workers(self, delivered, monkeypatch):
        message = _from_another_worker(monkeypatch, Event("x"))
        pubsub = _FakePubSub([{"type": "subscribe"}, {"type": "message", "data": message}])

        class Client:
            connection_pool = SimpleNamespace(connection_kwargs={"db": 3})

            def pubsub(self, **_kwargs):
                return pubsub

        reader = relay.ValkeyReader(Client())
        reader.read()
        reader.read()
        reader.close()
        assert pubsub.channel == f"{relay.CHANNEL}:3" and pubsub.closed
        assert delivered == [("x", True)]

    def test_sending_uses_valkey_and_never_raises(self, monkeypatch, caplog):
        sent = []

        class Client:
            fail = False

            def publish(self, channel, message):
                if self.fail:
                    raise ConnectionError("gone")
                sent.append(channel)

        client, sender = Client(), relay.Relay()
        monkeypatch.setattr(relay, "valkey_client", lambda: client)
        assert sender.needed()
        sender.send([Event("x")])
        assert sent == [f"{relay.CHANNEL}:0"]
        Client.fail = True
        sender.send([Event("x")])
        sender.send([Event("x")])
        assert caplog.text.count("Couldn't pass live updates") == 1

    def test_the_reader_runs_only_while_a_stream_is_open(self, folder, monkeypatch):
        monkeypatch.setattr(relay, "multiple_workers", lambda: True)
        monkeypatch.setattr(relay, "FILE_POLL_SECONDS", 0.01)
        hub = Hub()
        monkeypatch.setattr(relay, "hub", hub)
        listener = relay.Relay()

        async def flow():
            sub = hub.subscribe("u", "player")
            await asyncio.to_thread(listener.listen)
            listener.listen()
            line = _from_another_worker(monkeypatch, Event("x", users=frozenset({"u"})))
            (folder / "another-1.jsonl").write_bytes(line + b"\n")
            event = await sub.next(5)
            thread = listener._thread
            hub.unsubscribe(sub)
            await asyncio.to_thread(thread.join, 5)
            return event, thread

        event, thread = asyncio.run(flow())
        assert event.type == "x"
        assert not thread.is_alive() and listener._thread is None

    def test_a_lost_connection_has_pages_ask_again(self, monkeypatch):
        monkeypatch.setattr(relay, "multiple_workers", lambda: True)
        monkeypatch.setattr(relay, "_RETRY_SECONDS", 0.01)
        hub = Hub()
        monkeypatch.setattr(relay, "hub", hub)
        listener = relay.Relay()
        opened = []

        class Reader:
            def read(self):
                if len(opened) == 1:
                    raise ConnectionError("gone")
                time.sleep(0.01)

            def close(self):
                raise ConnectionError("still gone")

        monkeypatch.setattr(listener, "_open", lambda: opened.append(1) or Reader())

        async def flow():
            sub = hub.subscribe("u", "player")
            await asyncio.to_thread(listener.listen)
            seen = [(await sub.next(5)).type for _ in range(2)]
            thread = listener._thread
            hub.unsubscribe(sub)
            await asyncio.to_thread(thread.join, 5)
            return seen

        assert asyncio.run(flow()) == ["account.changed", "resync"]

    def test_the_shared_folder_belongs_to_this_user(self):
        folder = relay._relay_dir()
        assert os.path.isdir(folder)
        assert os.stat(os.path.dirname(folder)).st_mode & 0o077 == 0


def test_a_real_server_streams_and_still_stops(client, account):
    """Over a socket: the headers survive the middleware, and an open page
    does not keep the server from stopping."""
    import httpx
    import uvicorn

    from backend.main import app

    assert events.close_streams_on_shutdown() is True
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)

    received = []
    headers = {"Cookie": f"grimoire_session={account.token}", "Accept-Encoding": "gzip"}
    url = f"http://127.0.0.1:{port}/api/events"
    with httpx.stream("GET", url, headers=headers, timeout=10) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert "content-encoding" not in response.headers
        lines = (line for line in response.iter_lines() if line)
        received.append(next(lines))
        events.publish(Event("library.updated", roles=frozenset({"player"})))
        received.append(next(lines))
        server.should_exit = True
        # The server ends the stream itself, rather than waiting for the page.
        assert list(lines) == []
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert received == ['data: {"type":"hello"}', 'data: {"type":"library.updated"}']

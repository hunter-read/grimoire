"""A declarative add-on definition's own requests go only to public addresses;
index and catalogue sources may be local mirrors.

No test here touches the network or real DNS: requests are answered by a
MockTransport (or a fake httpcore backend) and ``socket.getaddrinfo`` answers
from a table.
"""
import ipaddress
import socket

import httpcore
import httpx
import pytest

from backend.addons import fetch, hosts, install, service
from backend.addons.constants import SETTING_INDEX_CACHE
from backend.addons.fetch import AddonFetchError, DownloadError
from backend.addons.manifest import AddonManifest
from backend.config import SessionLocal
from backend.models import AppSetting
from backend.tests.http_fakes import serve

PUBLIC = "93.184.215.14"
PUBLIC_V6 = "2606:4700::1111"

RESOLVES = {
    "api.example.com": [PUBLIC],
    "dual.example.com": [PUBLIC, PUBLIC_V6],
    "v6.example.com": [PUBLIC_V6],
    "intranet.example.com": ["10.0.0.5"],
    "mixed.example.com": [PUBLIC, "192.168.1.20"],
    "printer.example.com": ["169.254.1.1"],
    "mapped.example.com": ["::ffff:127.0.0.1"],
    "zoned.example.com": ["fe80::1%en0"],
    "xn--fa-hia.example.com": [PUBLIC],
    "a.example.com": [PUBLIC],
    "b.example.com": [PUBLIC],
    "two.example.com": [PUBLIC, "93.184.215.15"],
}


@pytest.fixture(autouse=True)
def cache_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch, "ADDON_CACHE_DIR", str(tmp_path / "cache"))


@pytest.fixture(autouse=True)
def no_proxies(monkeypatch):
    """No proxy unless a test sets one, whatever the machine running the tests uses."""
    monkeypatch.setattr(fetch, "get_environment_proxies", lambda: {})


def _addrinfo(addresses, port):
    out = []
    for address in addresses:
        if ":" in address:
            out.append((socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port, 0, 0)))
        else:
            out.append((socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port)))
    return out


@pytest.fixture
def dns(monkeypatch):
    """Resolve names from RESOLVES; anything else does not resolve."""
    looked_up = []

    def getaddrinfo(host, port, *args, **kwargs):
        looked_up.append(host)
        if host not in RESOLVES:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return _addrinfo(RESOLVES[host], port)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return looked_up


class _Network:
    """What reached the wire: each request, and the proxy it went through."""

    def __init__(self, handler=None):
        self.sent = []
        self.handler = handler or (lambda request: httpx.Response(200, json={"ok": True}))

    def transport(self, proxy=None):
        def handle(request):
            self.sent.append((proxy, request))
            return self.handler(request)

        return httpx.MockTransport(handle)

    @property
    def urls(self):
        return [str(request.url) for _proxy, request in self.sent]


@pytest.fixture
def network(monkeypatch):
    net = _Network()
    monkeypatch.setattr(fetch, "_network_transport", net.transport)
    return net


def _get(url):
    return fetch.fetch_document(url, cache_ttl=0, public_only=True)


class TestIsPublicAddress:
    @pytest.mark.parametrize(
        "address",
        [
            "127.0.0.1",
            "10.1.2.3",
            "172.16.0.1",
            "192.168.1.1",
            "169.254.1.1",
            "100.64.0.1",
            "0.0.0.0",
            "224.0.0.1",
            "240.0.0.1",
            "255.255.255.255",
            "::1",
            "::",
            "fe80::1",
            "fc00::1",
            "ff02::1",
            "::ffff:127.0.0.1",
            "::ffff:10.0.0.1",
            "64:ff9b::7f00:1",  # NAT64 of 127.0.0.1
            "64:ff9b::a00:1",  # NAT64 of 10.0.0.1
            "64:ff9b::a9fe:101",  # NAT64 of 169.254.1.1
            "fec0::1",  # IPv6 site-local
        ],
    )
    def test_not_public(self, address):
        assert hosts.is_public_address(ipaddress.ip_address(address)) is False

    @pytest.mark.parametrize(
        "address", [PUBLIC, "8.8.8.8", PUBLIC_V6, "::ffff:8.8.8.8", "64:ff9b::808:808"]
    )
    def test_public(self, address):
        assert hosts.is_public_address(ipaddress.ip_address(address)) is True


class TestResolve:
    def test_ip_literals_are_not_looked_up(self, dns):
        assert hosts.resolve("127.0.0.1", 80) == [ipaddress.ip_address("127.0.0.1")]
        assert hosts.resolve("[::1]", 80) == [ipaddress.ip_address("::1")]
        assert dns == []

    def test_every_address_of_a_name(self, dns):
        found = hosts.resolve("dual.example.com", 443)
        assert [str(a) for a in found] == [PUBLIC, PUBLIC_V6]
        assert hosts.first_non_public(found) is None
        assert hosts.first_non_public(hosts.resolve("mixed.example.com", 443)) == "192.168.1.20"
        mapped = hosts.resolve("mapped.example.com", 443)
        # Which spelling an address like this gets depends on the Python version.
        refused = ipaddress.ip_address(hosts.first_non_public(mapped))
        assert refused == ipaddress.ip_address("::ffff:127.0.0.1")
        assert [str(a) for a in hosts.resolve("zoned.example.com", 443)] == ["fe80::1"]

    def test_a_name_that_does_not_resolve_raises(self, dns):
        with pytest.raises(socket.gaierror):
            hosts.resolve("nowhere.example.com", 443)

    def test_a_name_with_no_addresses_raises(self, monkeypatch):
        monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [])
        with pytest.raises(socket.gaierror):
            hosts.resolve("empty.example.com", 443)


class TestDefinitionFetches:
    @pytest.mark.parametrize(
        "url, host",
        [
            ("http://127.0.0.1/d.json", "127.0.0.1"),
            ("http://10.0.0.8:8080/d.json", "10.0.0.8"),
            ("http://169.254.1.1/d.json", "169.254.1.1"),
            ("http://[::1]:9481/d.json", "::1"),
            ("https://intranet.example.com/d.json", "intranet.example.com"),
            ("https://printer.example.com/d.json", "printer.example.com"),
            ("https://mixed.example.com/d.json", "mixed.example.com"),
        ],
    )
    def test_non_public_hosts_are_refused(self, dns, network, url, host):
        with pytest.raises(AddonFetchError, match=f"source address {host} is not a public address"):
            _get(url)
        assert network.sent == []

    def test_a_public_name_is_sent_to_the_address_checked(self, dns, network):
        assert _get("https://api.example.com/d.json?q=1") == {"ok": True}
        [(proxy, request)] = network.sent
        assert proxy is None
        assert str(request.url) == f"https://{PUBLIC}/d.json?q=1"
        # The name stays in the Host header and in TLS (SNI and the certificate check).
        assert request.headers["Host"] == "api.example.com"
        assert request.extensions["sni_hostname"] == "api.example.com"
        assert dns == ["api.example.com"]

    def test_plain_http_has_no_sni(self, dns, network):
        _get("http://api.example.com:8080/d.json")
        [(_proxy, request)] = network.sent
        assert str(request.url) == f"http://{PUBLIC}:8080/d.json"
        assert request.headers["Host"] == "api.example.com:8080"
        assert "sni_hostname" not in request.extensions

    def test_an_ipv6_address_is_bracketed(self, dns, network):
        _get("https://v6.example.com:8443/d.json")
        assert network.urls == [f"https://[{PUBLIC_V6}]:8443/d.json"]

    def test_a_public_ip_literal_is_sent_as_is(self, dns, network):
        _get(f"https://{PUBLIC}/d.json")
        [(_proxy, request)] = network.sent
        assert str(request.url) == f"https://{PUBLIC}/d.json"
        assert "sni_hostname" not in request.extensions
        assert dns == []

    def test_the_name_is_looked_up_once_per_request(self, network, monkeypatch):
        # A name whose answer changes between lookups: public, then private.
        answers = [[PUBLIC], ["127.0.0.1"]]
        looked_up = []

        def getaddrinfo(host, port, *args, **kwargs):
            looked_up.append(host)
            return _addrinfo(answers[min(len(looked_up) - 1, 1)], port)

        monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
        assert _get("https://flip.example.com/d.json") == {"ok": True}
        assert looked_up == ["flip.example.com"]
        assert network.urls == [f"https://{PUBLIC}/d.json"]

    def test_an_international_name_is_checked_in_the_form_connected_to(self, dns, network):
        _get("https://faß.example.com/d.json")
        assert dns == ["xn--fa-hia.example.com"]
        [(_proxy, request)] = network.sent
        assert request.extensions["sni_hostname"] == "xn--fa-hia.example.com"

    def test_a_redirect_to_a_private_host_is_refused(self, dns, network):
        def handler(request):
            if request.headers["Host"] == "api.example.com":
                return httpx.Response(302, headers={"Location": "http://169.254.1.1/d.json"})
            return httpx.Response(200, json={"ok": True})

        network.handler = handler
        with pytest.raises(AddonFetchError, match="169.254.1.1 is not a public address"):
            _get("https://api.example.com/d.json")
        assert network.urls == [f"https://{PUBLIC}/d.json"]

    def test_a_redirect_to_a_name_with_a_private_address_is_refused(self, dns, network):
        network.handler = lambda request: httpx.Response(
            301, headers={"Location": "https://mixed.example.com/d.json"}
        )
        with pytest.raises(AddonFetchError, match="mixed.example.com is not a public address"):
            _get("https://api.example.com/d.json")
        assert len(network.sent) == 1

    def test_a_relative_redirect_stays_on_the_name(self, dns, network):
        def handler(request):
            if request.url.path == "/old.json":
                return httpx.Response(302, headers={"Location": "/new.json"})
            return httpx.Response(200, json={"ok": True})

        network.handler = handler
        assert _get("https://api.example.com/old.json") == {"ok": True}
        first, second = (request for _proxy, request in network.sent)
        assert str(second.url) == f"https://{PUBLIC}/new.json"
        assert second.headers["Host"] == "api.example.com"
        assert second.extensions["sni_hostname"] == "api.example.com"
        assert dns == ["api.example.com", "api.example.com"]

    def test_a_name_that_does_not_resolve_cannot_be_reached(self, dns, network):
        with pytest.raises(AddonFetchError, match="could not reach source: could not resolve"):
            _get("https://nowhere.example.com/d.json")
        assert network.sent == []

    def test_the_download_error_words_it_for_a_file(self, dns, network):
        with pytest.raises(DownloadError) as caught:
            fetch.download("http://127.0.0.1/x", public_only=True)
        assert caught.value.reason == "not_public"
        assert caught.value.describe("file") == "The file address 127.0.0.1 is not a public address"

    def test_a_scraper_source_and_detail_are_public_only(self, dns, network):
        manifest = AddonManifest(
            id="demo",
            name="Demo",
            version="1.0.0",
            kind="scraper",
            source={"url": "http://10.0.0.1/search?q={query}", "format": "json"},
            search={"fields": [{"field": "name"}], "identity": {"from": "id"}},
            detail={"url": "http://192.168.0.2/item/{identity}"},
            map={"license": {"from": "license"}},
        )
        with pytest.raises(AddonFetchError, match="10.0.0.1 is not a public address"):
            service._document(manifest, "blades")
        with pytest.raises(AddonFetchError, match="192.168.0.2 is not a public address"):
            service._detail_record(manifest, "42")
        assert network.sent == []


class TestTls:
    """httpcore connects to the checked address and does TLS for the name."""

    def test_connects_to_the_address_with_the_name_for_tls(self, dns, monkeypatch):
        seen = {}

        class Stream(httpcore.NetworkStream):
            def start_tls(self, ssl_context, server_hostname=None, timeout=None):
                seen["server_hostname"] = server_hostname
                raise httpcore.ConnectError("stop here")

            def close(self):
                pass

        class Backend(httpcore.NetworkBackend):
            def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
                seen["host"], seen["port"] = host, port
                return Stream()

        def transport(proxy=None):
            real = httpx.HTTPTransport()
            real._pool._network_backend = Backend()
            return real

        monkeypatch.setattr(fetch, "_network_transport", transport)
        with pytest.raises(AddonFetchError, match="could not reach source"):
            _get("https://api.example.com/d.json")
        assert seen == {"host": PUBLIC, "port": 443, "server_hostname": "api.example.com"}

    def test_a_second_name_on_the_same_address_gets_its_own_tls_check(self, dns, monkeypatch):
        """A redirect from one name to another on the same address opens a new
        connection, checked for the new name, rather than reusing the first."""
        calls = []
        responses = {
            "a.example.com": (
                b"HTTP/1.1 302 Found\r\nLocation: https://b.example.com/d.json\r\n"
                b"Content-Length: 0\r\n\r\n"
            ),
            "b.example.com": (
                b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                b"Content-Length: 11\r\n\r\n{\"ok\":true}"
            ),
        }

        class Stream(httpcore.NetworkStream):
            def __init__(self):
                self.pending = b""

            def start_tls(self, ssl_context, server_hostname=None, timeout=None):
                calls.append(("tls", server_hostname))
                self.pending = responses[server_hostname]
                return self

            def write(self, buffer, timeout=None):
                pass

            def read(self, max_bytes, timeout=None):
                data, self.pending = self.pending[:max_bytes], self.pending[max_bytes:]
                return data

            def close(self):
                pass

            def get_extra_info(self, info):
                return None

        class Backend(httpcore.NetworkBackend):
            def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
                calls.append(("connect", host, port))
                return Stream()

        def transport(proxy=None):
            real = httpx.HTTPTransport()
            real._pool._network_backend = Backend()
            return real

        monkeypatch.setattr(fetch, "_network_transport", transport)
        assert _get("https://a.example.com/d.json") == {"ok": True}
        assert calls == [
            ("connect", PUBLIC, 443),
            ("tls", "a.example.com"),
            ("connect", PUBLIC, 443),
            ("tls", "b.example.com"),
        ]


class TestTransport:
    def test_the_next_address_is_tried_when_one_refuses(self, dns, network):
        def handler(request):
            if request.url.host == PUBLIC:
                raise httpx.ConnectError("refused", request=request)
            return httpx.Response(200, json={"ok": True})

        network.handler = handler
        assert _get("https://two.example.com/d.json") == {"ok": True}
        assert network.urls == [f"https://{PUBLIC}/d.json", "https://93.184.215.15/d.json"]
        assert dns == ["two.example.com"]

    def test_when_every_address_refuses_the_last_failure_is_reported(self, dns, network):
        def handler(request):
            raise httpx.ConnectTimeout("timed out", request=request)

        network.handler = handler
        with pytest.raises(AddonFetchError, match="timed out"):
            _get("https://two.example.com/d.json")
        assert len(network.sent) == 2

    def test_each_name_has_its_own_inner_transport_and_close_closes_them(self, dns):
        made = []

        class Inner(httpx.BaseTransport):
            def __init__(self):
                self.closed = False
                made.append(self)

            def handle_request(self, request):
                return httpx.Response(200)

            def close(self):
                self.closed = True

        transport = hosts.PublicOnlyTransport(Inner)
        for url in (
            "https://a.example.com/1",
            "https://a.example.com/2",
            "https://b.example.com/1",
            "http://a.example.com/1",
        ):
            transport.handle_request(httpx.Request("GET", url))
        assert len(made) == 3
        transport.close()
        assert all(inner.closed for inner in made)


    def test_a_refused_host_builds_no_inner_transport(self, dns):
        made = []

        def factory():
            made.append(1)
            return httpx.MockTransport(lambda request: httpx.Response(200))

        transport = hosts.PublicOnlyTransport(factory)
        for url in ("http://10.0.0.1/d.json", "https://intranet.example.com/d.json"):
            with pytest.raises(hosts.NotPublicError):
                transport.handle_request(httpx.Request("GET", url))
        with pytest.raises(httpx.ConnectError):
            transport.handle_request(httpx.Request("GET", "https://nowhere.example.com/"))
        assert made == []


class TestResponseCache:
    """A document cached by an unchecked fetch is never served to a checked one."""

    URL = "http://127.0.0.1:8000/d.json"

    def test_a_mirror_download_is_not_served_to_a_definition_fetch(self, dns, network):
        # As a catalogue download from a local mirror leaves it.
        fetch.write_cache(self.URL, {"from": "mirror"})
        assert fetch.fetch_document(self.URL, cache_ttl=3600) == {"from": "mirror"}
        with pytest.raises(AddonFetchError, match="not a public address"):
            fetch.fetch_document(self.URL, cache_ttl=3600, public_only=True)
        assert network.sent == []

    def test_a_checked_fetch_is_cached_for_checked_fetches(self, dns, network):
        url = "https://api.example.com/d.json"
        assert fetch.fetch_document(url, cache_ttl=3600, public_only=True) == {"ok": True}
        assert fetch.fetch_document(url, cache_ttl=3600, public_only=True) == {"ok": True}
        assert len(network.sent) == 1
        assert fetch.read_cache(url, 3600) is None
        fetch.clear_cache(url)
        assert fetch.read_cache(url, 3600, public_only=True) is None


class TestThroughAProxy:
    PROXIES = {"https://": "http://proxy.example.com:3128", "all://*.internal.test": None}

    @pytest.fixture
    def proxied(self, monkeypatch):
        monkeypatch.setattr(fetch, "get_environment_proxies", lambda: dict(self.PROXIES))

    def test_the_proxy_resolves_names(self, proxied, dns, network):
        assert _get("https://only-the-proxy-knows.example.com/d.json") == {"ok": True}
        [(proxy, request)] = network.sent
        assert proxy == "http://proxy.example.com:3128"
        assert str(request.url) == "https://only-the-proxy-knows.example.com/d.json"
        assert dns == []

    def test_an_ip_literal_is_still_checked(self, proxied, dns, network):
        with pytest.raises(AddonFetchError, match="10.0.0.1 is not a public address"):
            _get("https://10.0.0.1/d.json")
        assert network.sent == []

    def test_a_request_no_proxy_applies_to_is_checked_directly(self, proxied, dns, network):
        # Only https:// goes through the proxy here.
        _get("http://api.example.com/d.json")
        with pytest.raises(AddonFetchError, match="not a public address"):
            _get("http://intranet.example.com/d.json")
        assert [proxy for proxy, _request in network.sent] == [None]
        assert dns == ["api.example.com", "intranet.example.com"]

    def test_no_proxy_entries_go_direct(self, proxied, dns, network, monkeypatch):
        monkeypatch.setitem(RESOLVES, "files.internal.test", [PUBLIC])
        _get("https://files.internal.test/d.json")
        assert dns == ["files.internal.test"]
        assert network.sent[0][0] is None
        assert network.urls == [f"https://{PUBLIC}/d.json"]


class TestIndexSources:
    """The admin's index and the files it lists may be on a local mirror."""

    @pytest.fixture
    def requests(self, monkeypatch):
        seen = []

        def handler(request):
            seen.append(str(request.url))
            return httpx.Response(200, json={"generated": "2026-12-21", "addons": []})

        serve(monkeypatch, handler)
        return seen

    def test_fetch_without_public_only_reaches_a_local_host(self, dns, requests):
        assert fetch.fetch_json("http://127.0.0.1:8000/index.json")["addons"] == []
        assert requests == ["http://127.0.0.1:8000/index.json"]
        assert dns == []

    def test_index_refresh_from_a_local_mirror(self, dns, requests):
        db = SessionLocal()
        try:
            result = install.refresh_index(db, url="http://192.168.1.50:8000/index.json")
        finally:
            db.query(AppSetting).filter_by(key=SETTING_INDEX_CACHE).delete()
            db.commit()
            db.close()
        assert requests == ["http://192.168.1.50:8000/index.json"]
        assert not result.get("errors")

    def test_add_on_files_from_a_local_mirror(self, dns, requests):
        install._fetch_text("http://localhost:8000/scrapers/demo/demo.yml")
        assert requests == ["http://localhost:8000/scrapers/demo/demo.yml"]

"""Whether a host an add-on asks for is on the public internet.

A declarative add-on definition's own data requests (a scraper's source and
``detail`` URLs, an importer's ``fetch`` URL) go only to public addresses. The
index and the catalogues an admin points Grimoire at may be local mirrors, so
those requests do not use this. ``PublicOnlyTransport`` is how the requests
that do are sent.
"""
import ipaddress
import socket
from typing import Callable, Optional, Union

import httpx

IPAddress = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

#: NAT64's well-known prefix: the last 32 bits are an IPv4 address.
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


def _embedded_ipv4(address: IPAddress) -> IPAddress:
    """The IPv4 address an IPv6 one carries (IPv4-mapped or NAT64), else itself."""
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return address.ipv4_mapped
        if address in _NAT64:
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address


def is_public_address(address: IPAddress) -> bool:
    """Whether ``address`` is a public unicast address.

    An IPv4 address written as IPv6 (``::ffff:10.0.0.1``, or NAT64's
    ``64:ff9b::a00:1``) is judged as the IPv4 address it carries.
    """
    address = _embedded_ipv4(address)
    return address.is_global and not (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        # Deprecated IPv6 site-local (fec0::/10), still routed on some networks.
        or (isinstance(address, ipaddress.IPv6Address) and address.is_site_local)
    )


def ip_literal(host: str) -> Optional[IPAddress]:
    """``host`` as an IP address when it is written as one (IPv6 with or
    without brackets), else None."""
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


def resolve(host: str, port: int) -> list[IPAddress]:
    """Every address ``host`` has, looked up once.

    An IP literal is its own answer. ``host`` should be the ASCII (IDNA) form
    the connection will use. Raises ``socket.gaierror`` when a name does not
    resolve.
    """
    literal = ip_literal(host)
    if literal is not None:
        return [literal]
    found: list[IPAddress] = []
    for _family, _type, _proto, _canon, sockaddr in socket.getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    ):
        # An IPv6 sockaddr may carry a zone ("fe80::1%en0"); the address is
        # the part before it.
        found.append(ipaddress.ip_address(str(sockaddr[0]).split("%", 1)[0]))
    if not found:
        raise socket.gaierror(f"{host} has no addresses")
    return found


def first_non_public(addresses: list[IPAddress]) -> Optional[str]:
    """The first of ``addresses`` that is not public, or None if all are."""
    for address in addresses:
        if not is_public_address(address):
            return str(address)
    return None


class NotPublicError(Exception):
    """A request's host is, or resolves to, a non-public address."""

    def __init__(self, host: str, address: str) -> None:
        super().__init__(f"{host} resolves to {address}, which is not a public address")
        self.host = host
        self.address = address


def _default_port(url: httpx.URL) -> int:
    return url.port or (443 if url.scheme == "https" else 80)


def _pinned(request: httpx.Request, address: IPAddress, extensions: dict) -> httpx.Request:
    """``request`` sent to ``address``, still carrying its ``Host`` header."""
    return httpx.Request(
        request.method,
        request.url.copy_with(host=str(address)),
        headers=request.headers,
        stream=request.stream,
        extensions=extensions,
    )


class PublicOnlyTransport(httpx.BaseTransport):
    """Sends a request only to a public address.

    Without a proxy, the host is looked up once, every address it has is
    checked, and the request is sent to those addresses by IP, in order, until
    one accepts the connection - so the address checked is the address
    connected to. The ``Host`` header keeps the name, and for HTTPS so does TLS
    (SNI and certificate checking), through httpcore's ``sni_hostname``.

    httpcore pools connections by the URL's scheme, host and port, which here
    is an IP address, and checks the certificate only when it opens one. So
    each name gets its own inner transport, made by ``factory``: a connection
    opened and checked for one name is never reused for another name on the
    same address.

    Through a proxy (``proxied``), the proxy looks the name up, so only a host
    written as an IP literal is checked here, and one inner transport serves
    every request (the proxy's tunnels are pooled by name already).

    httpx hands each redirect hop to the transport afresh, so every hop is
    checked.

    Like the client it is mounted in (``fetch.open_client`` makes one per
    download), an instance is used from one thread: the per-name transports
    are created without a lock.
    """

    def __init__(
        self, factory: Callable[[], httpx.BaseTransport], *, proxied: bool = False
    ) -> None:
        self.factory = factory
        self.proxied = proxied
        self._inner: dict[tuple[str, str, int], httpx.BaseTransport] = {}

    def _transport_for(self, url: httpx.URL, host: str) -> httpx.BaseTransport:
        key = ("", "", 0) if self.proxied else (url.scheme, host, _default_port(url))
        inner = self._inner.get(key)
        if inner is None:
            inner = self._inner[key] = self.factory()
        return inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # raw_host is the IDNA form the connection uses, not the Unicode
        # display form, so the name checked is the name a resolver would see.
        host = request.url.raw_host.decode("ascii")
        if self.proxied:
            literal = ip_literal(host)
            if literal is not None and not is_public_address(literal):
                raise NotPublicError(host, str(literal))
            return self._transport_for(request.url, host).handle_request(request)

        try:
            addresses = resolve(host, _default_port(request.url))
        except (socket.gaierror, UnicodeError) as exc:
            raise httpx.ConnectError(f"could not resolve {host}", request=request) from exc
        bad = first_non_public(addresses)
        if bad is not None:
            raise NotPublicError(host, bad)
        # Made only once the host has passed, so a refused one builds nothing.
        inner = self._transport_for(request.url, host)
        if ip_literal(host) is not None:
            return inner.handle_request(request)

        extensions = dict(request.extensions)
        if request.url.scheme == "https":
            extensions["sni_hostname"] = host
        # Nothing has been sent when a connect fails, so the name's next
        # address is tried, as a plain connect would; the last one's failure
        # is the answer.
        for address in addresses[:-1]:
            try:
                return inner.handle_request(_pinned(request, address, extensions))
            except (httpx.ConnectError, httpx.ConnectTimeout):
                continue
        return inner.handle_request(_pinned(request, addresses[-1], extensions))

    def close(self) -> None:
        for inner in self._inner.values():
            inner.close()
        self._inner.clear()

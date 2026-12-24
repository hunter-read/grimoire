"""Where a connector's service lives, and who may point Grimoire at it.

Three kinds of address:

* **fixed** - the connector names one public service (a chat platform's API).
* **instance** - an admin set one address for the whole server, in Settings or
  with ``CONNECTOR_ADDRESSES``. It may be on the local network or a Docker
  network: only an admin can choose it. Such an address is often one only
  Grimoire can reach, so the admin may also give the address people open in
  their browser: links to what was sent, and to where a key is made, use it.
* **user** - a user entered their own. It must be https and public, so nobody
  can use Grimoire to reach machines on its own network. The address is
  checked when it is saved, and every request to it goes through
  ``PublicOnlyTransport``, which connects only to the public address it checked.
"""
import json
import logging
import socket
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

import httpx
from sqlalchemy.orm import Session

from ... import config
from ...addons import registry
from ...addons.hosts import first_non_public, resolve
from ...addons.manifest import AddonManifest
from .errors import ConnectorError

logger = logging.getLogger("grimoire.connectors")

MAX_ADDRESS_LENGTH = 500


def normalize(address: str) -> str:
    """``address`` as stored: scheme and host lower-cased, no trailing slash.

    Raises ``ConnectorError`` unless it is a plain http(s) address with a host
    and no credentials, query or fragment.
    """
    text = (address or "").strip()
    if not text or len(text) > MAX_ADDRESS_LENGTH:
        raise ConnectorError("Enter the service's address, such as https://vtt.example.com")
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise ConnectorError("That address is not a valid URL") from None
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ConnectorError("The address must start with http:// or https://")
    if parts.username or parts.password:
        raise ConnectorError("Put the key in its own field, not in the address")
    if parts.query or parts.fragment:
        raise ConnectorError("The address cannot have a query (?) or fragment (#)")
    host = parts.hostname.lower()
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    path = parts.path.rstrip("/")
    normalized = urlunsplit((parts.scheme.lower(), netloc, path, "", ""))
    try:
        # What will send to it reads some addresses more strictly: an unprintable
        # character, or a host no domain name can be written as.
        # ``host`` decodes a punycode name, as sending does.
        url = httpx.URL(normalized)
        if not (url.raw_host and url.host):
            raise ConnectorError("That address is not a valid URL")
    except (httpx.InvalidURL, UnicodeError):
        raise ConnectorError("That address is not a valid URL") from None
    return normalized


def assert_public(address: str) -> None:
    """Refuse an address a user may not use: plain http, or a non-public host.

    Resolving here gives a clear message when the address is saved; the
    transport checks again on every request, so a name that later resolves
    somewhere private is still refused.
    """
    parts = urlsplit(address)
    if parts.scheme != "https":
        raise ConnectorError(
            "Your own address must use https://, so the key is never sent in the clear"
        )
    host = parts.hostname or ""
    try:
        addresses = resolve(host.encode("idna").decode("ascii"), parts.port or 443)
    except (socket.gaierror, UnicodeError):
        raise ConnectorError(f"Could not find {host}. Check the address.") from None
    if first_non_public(addresses) is not None:
        raise ConnectorError(
            "That address is on a private network. Only an admin can set an address "
            "like that, as the server's own address for this service."
        )


def _pinned() -> dict[str, tuple[str, Optional[str]]]:
    """``CONNECTOR_ADDRESSES``, parsed: connector id to (address, public address).

    An entry is an address, or ``{"address": ..., "public_address": ...}``.
    Bad entries are logged and skipped.
    """
    raw = (config.CONNECTOR_ADDRESSES or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning("CONNECTOR_ADDRESSES is not valid JSON; ignoring it")
        return {}
    if not isinstance(data, dict):
        logger.warning("CONNECTOR_ADDRESSES must be a JSON object; ignoring it")
        return {}
    out: dict[str, tuple[str, Optional[str]]] = {}
    for connector_id, entry in data.items():
        try:
            if isinstance(entry, dict):
                public = entry.get("public_address")
                out[str(connector_id)] = (
                    normalize(str(entry.get("address") or "")),
                    normalize(str(public)) if public else None,
                )
            else:
                out[str(connector_id)] = (normalize(str(entry)), None)
        except ConnectorError as exc:
            logger.warning("Ignoring CONNECTOR_ADDRESSES entry for %s: %s", connector_id, exc)
    return out


def fixed_address(manifest: AddonManifest) -> Optional[str]:
    spec = manifest.connector
    if spec is None or spec.address.fixed is None:
        return None
    return normalize(spec.address.fixed)


def instance_address(db: Session, manifest: AddonManifest) -> tuple[Optional[str], bool]:
    """The server's own address for this connector, and whether it is pinned."""
    fixed = fixed_address(manifest)
    if fixed is not None:
        return fixed, True
    pinned = _pinned().get(manifest.id)
    if pinned:
        return pinned[0], True
    stored = registry.get_state_for(db, manifest.id).get("instance_address") or None
    return stored, False


def instance_public_address(db: Session, manifest: AddonManifest) -> tuple[Optional[str], bool]:
    """Where people open the server's own service in a browser, if an admin
    said, and whether ``CONNECTOR_ADDRESSES`` sets it. Never requested."""
    if fixed_address(manifest) is not None:
        return None, True
    pinned = _pinned().get(manifest.id)
    if pinned and pinned[1]:
        return pinned[1], True
    stored = registry.get_state_for(db, manifest.id).get("instance_public_address") or None
    return stored, False


def link_address(
    db: Session, manifest: AddonManifest, address: str, uses_instance: bool
) -> str:
    """The address links are built on for a connection to ``address``: the
    public one an admin gave for the server's own address, else ``address``."""
    if uses_instance:
        public, _ = instance_public_address(db, manifest)
        if public:
            return public
    return address


def user_addresses_allowed(db: Session, manifest: AddonManifest) -> bool:
    """Whether users may enter their own address. On unless an admin turned it off."""
    if fixed_address(manifest) is not None:
        return False
    return bool(registry.get_state_for(db, manifest.id).get("allow_user_addresses", True))


def set_instance_settings(
    db: Session,
    manifest: AddonManifest,
    *,
    address: Optional[str],
    allow_user_addresses: Optional[bool],
    public_address: Optional[str] = None,
) -> None:
    """Save the admin's settings for a connector. Does not commit.

    ``address`` and ``public_address``: None leaves it as it is and "" clears
    it. A pinned or fixed address cannot be changed here.
    """
    changes: dict[str, object] = {}
    if address is not None:
        current, locked = instance_address(db, manifest)
        new = normalize(address) if address.strip() else ""
        if locked and new != (current or ""):
            raise ConnectorError(
                "This address is set by the server's configuration and cannot be changed here"
            )
        if not locked:
            changes["instance_address"] = new
    if public_address is not None:
        current_public, public_locked = instance_public_address(db, manifest)
        new_public = normalize(public_address) if public_address.strip() else ""
        if public_locked and new_public != (current_public or ""):
            raise ConnectorError(
                "This address is set by the server's configuration and cannot be changed here"
            )
        if not public_locked:
            changes["instance_public_address"] = new_public
    if allow_user_addresses is not None:
        if fixed_address(manifest) is not None and allow_user_addresses:
            raise ConnectorError("This service has one fixed address")
        changes["allow_user_addresses"] = bool(allow_user_addresses)
    if changes:
        registry.update_state_for(db, manifest.id, **changes)

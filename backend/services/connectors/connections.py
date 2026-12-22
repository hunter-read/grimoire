"""A user's connection to a connector's service: their key, sealed, and its address.

The key is sealed under SECRET_KEY (``token_vault.seal_secret``) the moment it
is saved and only unsealed to sign a request. Nothing returns it - not the API,
not an export, not the user's own settings page, which shows its last few
characters. A changed SECRET_KEY leaves it unreadable, which reads as "not
connected", as it does for every other sealed secret.

A key is tied to the address it was saved for. If an admin changes the server's
own address for the service, a key saved for the old one is not sent to the new
one until its owner saves it again: the admin should not be able to redirect
everyone's keys by editing one setting.
"""
import datetime
import logging
import re
from typing import Any, Optional

from sqlalchemy.orm import Session

from ... import token_vault
from ...addons import registry
from ...addons.manifest import AddonManifest
from ...config import release_connection
from ...models import ConnectorConnection
from ...addons.jsonpath import values
from ...models.base import _utcnow, utc_iso
from . import addresses
from .client import Endpoint, open_client, send
from .errors import ConnectorError
from .templates import lookup_in, render, render_path, render_text

logger = logging.getLogger("grimoire.connectors")

MAX_KEY_LENGTH = 1000
_KEY_CHARS = re.compile(r"^[\x21-\x7e]+$")
HINT_LENGTH = 4


def load(connector_id: str) -> AddonManifest:
    """An installed connector's manifest. 404 when there is no such connector."""
    try:
        manifest = registry.load_manifest(connector_id)
    except registry.AddonError:
        raise ConnectorError("No such connector is installed", status=404) from None
    if not manifest.is_connector or manifest.connector is None:
        raise ConnectorError("No such connector is installed", status=404)
    return manifest


def load_usable(db: Session, connector_id: str) -> AddonManifest:
    """A connector that is installed and enabled."""
    manifest = load(connector_id)
    if not registry.is_enabled(db, connector_id):
        raise ConnectorError(f"{manifest.name} is turned off on this server", status=400)
    return manifest


def installed(db: Session) -> list[AddonManifest]:
    """Every installed, enabled connector, by name."""
    found = [
        m
        for addon_id, m in registry.load_all().items()
        if m.is_connector and m.connector is not None and registry.is_enabled(db, addon_id)
    ]
    return sorted(found, key=lambda m: m.name.lower())


def connection_for(db: Session, user_id: str, connector_id: str) -> Optional[ConnectorConnection]:
    return (
        db.query(ConnectorConnection)
        .filter_by(user_id=user_id, connector_id=connector_id)
        .first()
    )


def _clean_key(manifest: AddonManifest, key: str) -> str:
    assert manifest.connector is not None
    key = (key or "").strip()
    label = manifest.connector.auth.label or "key"
    if not key:
        raise ConnectorError(f"Paste your {manifest.name} {label}")
    if len(key) > MAX_KEY_LENGTH or not _KEY_CHARS.match(key):
        raise ConnectorError(f"That does not look like a {manifest.name} {label}")
    pattern = manifest.connector.auth.pattern
    if pattern and not re.fullmatch(pattern, key):
        raise ConnectorError(f"That does not look like a {manifest.name} {label}")
    return key


def _choose_address(
    db: Session, manifest: AddonManifest, address: Optional[str]
) -> tuple[str, bool, bool]:
    """(address, uses_instance, public_only) for a connection being saved."""
    fixed = addresses.fixed_address(manifest)
    if fixed is not None:
        return fixed, False, True
    instance, _ = addresses.instance_address(db, manifest)
    if address is None or not address.strip():
        if not instance:
            raise ConnectorError(f"Enter the address of your {manifest.name}")
        return instance, True, False
    chosen = addresses.normalize(address)
    if instance and chosen == instance:
        return instance, True, False
    if not addresses.user_addresses_allowed(db, manifest):
        raise ConnectorError(
            f"This server only connects to its own {manifest.name}"
            + (f" at {instance}" if instance else "")
        )
    addresses.assert_public(chosen)
    return chosen, False, True


def _endpoint(
    manifest: AddonManifest,
    address: str,
    key: str,
    public_only: bool,
    public_address: Optional[str] = None,
) -> Endpoint:
    spec = manifest.connector
    assert spec is not None
    return Endpoint(
        service=manifest.name,
        address=address,
        header=spec.auth.header,
        prefix=spec.auth.prefix,
        key=key,
        public_only=public_only,
        error_message=spec.error_message,
        public_address=public_address if public_address != address else None,
    )


def check(manifest: AddonManifest, endpoint: Endpoint) -> Optional[str]:
    """Run the connector's test request. Returns the account it names, if any."""
    spec = manifest.connector
    assert spec is not None
    find = lookup_in({"address": endpoint.address})
    with open_client(endpoint) as client:
        answer = send(
            client,
            endpoint,
            spec.test.method,
            render_path(spec.test.path, find),
            query={k: render_text(v, find) for k, v in spec.test.query.items()},
            json_body=render(spec.test.json_, find),
        )
    if spec.test.account and answer.body is not None:
        for value in values(answer.body, spec.test.account):
            if isinstance(value, (str, int, float)) and str(value).strip():
                return str(value).strip()[:200]
    return None


def save(
    db: Session, user_id: str, manifest: AddonManifest, *, address: Optional[str], key: str
) -> ConnectorConnection:
    """Check ``key`` against the service, then keep it sealed. Commits.

    Nothing is saved unless the service accepts the key, so a typo or a key
    for another server is caught now rather than at the first send.
    """
    key = _clean_key(manifest, key)
    chosen, uses_instance, public_only = _choose_address(db, manifest, address)
    # The service may take a while to answer; don't hold a pooled connection.
    release_connection(db)
    account = check(manifest, _endpoint(manifest, chosen, key, public_only))

    row = connection_for(db, user_id, manifest.id)
    if row is None:
        row = ConnectorConnection(user_id=user_id, connector_id=manifest.id)
        db.add(row)
    row.address = chosen
    row.uses_instance = uses_instance
    row.credential_sealed = token_vault.seal_secret(key)
    row.credential_hint = key[-HINT_LENGTH:] if len(key) >= 3 * HINT_LENGTH else ""
    row.account = account
    row.updated_at = _utcnow()
    row.checked_at = _utcnow()
    db.commit()
    return row


def remove(db: Session, user_id: str, connector_id: str) -> bool:
    """Forget a user's key for a connector. Commits. True if there was one."""
    row = connection_for(db, user_id, connector_id)
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True


def _problem(db: Session, manifest: AddonManifest, row: ConnectorConnection) -> Optional[str]:
    """Why a saved connection cannot be used now, or None if it can."""
    fixed = addresses.fixed_address(manifest)
    if fixed is not None:
        if row.address != fixed:
            return "address_changed"
    elif row.uses_instance:
        instance, _ = addresses.instance_address(db, manifest)
        if row.address != instance:
            return "address_changed"
    elif not addresses.user_addresses_allowed(db, manifest):
        return "own_address_off"
    if token_vault.unseal_secret(row.credential_sealed) is None:
        return "key_unreadable"
    return None


_PROBLEMS = {
    "address_changed": "The server's address for {name} changed. Save your key again.",
    "own_address_off": "This server no longer connects to your own {name}. "
    "Save your key for the server's {name} instead.",
    "key_unreadable": "Your {name} key can no longer be read. Save it again.",
}


def endpoint_for(db: Session, user_id: str, manifest: AddonManifest) -> Endpoint:
    """Where and how to send for this user, or a ``ConnectorError`` saying why not."""
    row = connection_for(db, user_id, manifest.id)
    if row is None:
        raise ConnectorError(f"Connect your {manifest.name} account first, in Settings")
    problem = _problem(db, manifest, row)
    if problem is not None:
        if problem == "key_unreadable":
            logger.warning(
                "A %s key could not be unsealed (SECRET_KEY changed?); treating it as unset",
                manifest.id,
            )
        raise ConnectorError(_PROBLEMS[problem].format(name=manifest.name))
    key = token_vault.unseal_secret(row.credential_sealed)
    assert key is not None
    public = addresses.link_address(db, manifest, row.address, bool(row.uses_instance))
    return _endpoint(manifest, row.address, key, not row.uses_instance, public)


def touch(db: Session, user_id: str, connector_id: str) -> None:
    """Record that a connection just worked. Does not commit."""
    row = connection_for(db, user_id, connector_id)
    if row is not None:
        row.checked_at = _utcnow()


def _iso(value: Optional[datetime.datetime]) -> Optional[str]:
    return utc_iso(value) if value else None


def describe(db: Session, user_id: str, manifest: AddonManifest, *, is_admin: bool) -> dict[str, Any]:
    """One connector as its user sees it. Never includes the key."""
    spec = manifest.connector
    assert spec is not None
    instance, pinned = addresses.instance_address(db, manifest)
    public, public_pinned = addresses.instance_public_address(db, manifest)
    row = connection_for(db, user_id, manifest.id)
    connection = None
    if row is not None:
        connection = {
            "address": row.address,
            "uses_instance": bool(row.uses_instance),
            "key_hint": row.credential_hint or "",
            "account": row.account,
            "checked_at": _iso(row.checked_at),
            "updated_at": _iso(row.updated_at),
            "problem": _problem(db, manifest, row),
        }
    help_url = spec.auth.help_url
    if help_url.startswith("/"):
        # The page a person opens: the public address, never a Docker one.
        if row is not None:
            base: Optional[str] = addresses.link_address(
                db, manifest, row.address, bool(row.uses_instance)
            )
        else:
            base = (public or instance) if instance else None
        help_url = f"{base}{help_url}" if base else ""
    described: dict[str, Any] = {
        "id": manifest.id,
        "name": manifest.name,
        "description": manifest.description,
        "homepage": manifest.homepage,
        "address_label": spec.address.label,
        "address_placeholder": spec.address.placeholder,
        "fixed_address": addresses.fixed_address(manifest) is not None,
        "instance_address": instance,
        "instance_public_address": public if instance else None,
        "user_addresses": addresses.user_addresses_allowed(db, manifest),
        "key_label": spec.auth.label,
        "key_help": spec.auth.help,
        "key_help_url": help_url,
        "sends": {
            kind: {
                "label": send_spec.label,
                "targets": {
                    name: {
                        "label": spec.targets[name].label,
                        "required": need == "required",
                    }
                    for name, need in send_spec.targets.items()
                },
                "options": {
                    name: option.model_dump()
                    for name, option in send_spec.options.items()
                },
            }
            for kind, send_spec in spec.sends.items()
        },
        "connection": connection,
    }
    if is_admin:
        described["instance_address_pinned"] = pinned
        described["instance_public_address_pinned"] = public_pinned
        # Admins see what is saved even before the internal address is set.
        described["instance_public_address"] = public
    return described

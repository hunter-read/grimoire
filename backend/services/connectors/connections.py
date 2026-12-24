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
from .client import Endpoint, open_client, send, without_controls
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


#: How many servers of one service a user may add of their own.
MAX_OWN_CONNECTIONS = 20
MAX_LABEL_LENGTH = 100


def connections_for(db: Session, user_id: str, connector_id: str) -> list[ConnectorConnection]:
    """A user's connections for one connector: the server's own first, then
    their own by name and address."""
    rows = (
        db.query(ConnectorConnection)
        .filter_by(user_id=user_id, connector_id=connector_id)
        .all()
    )
    return sorted(
        rows, key=lambda r: (not r.uses_instance, (r.label or "").lower(), r.address)
    )


def connection_by_id(
    db: Session, user_id: str, connector_id: str, connection_id: str
) -> ConnectorConnection:
    """One of the user's connections. 404 when it is not theirs, or gone."""
    row = (
        db.query(ConnectorConnection)
        .filter_by(id=connection_id, user_id=user_id, connector_id=connector_id)
        .first()
    )
    if row is None:
        raise ConnectorError("That connection is not saved any more", status=404)
    return row


def _clean_label(label: Optional[str]) -> str:
    return without_controls(label or "")[:MAX_LABEL_LENGTH]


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
    public, _ = addresses.instance_public_address(db, manifest)
    # The server's own, typed in: by its address, or the one people open it at.
    if instance and chosen in (instance, public):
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
    connection_id: Optional[str] = None,
    *,
    user_id: str,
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
        connection_id=connection_id,
        user_id=user_id,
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
            if isinstance(value, (str, int, float)) and (name := without_controls(str(value))):
                return name[:200]
    return None


def _row_for(
    db: Session, user_id: str, connector_id: str, address: str, uses_instance: bool
) -> Optional[ConnectorConnection]:
    """The row a key saved for ``address`` goes in, if there is one already.

    The server's own connection is one row whatever its address, so saving
    again after an admin moved it updates that row. A key saved for the
    server's own address that was one of the user's moves into it.
    """
    rows = connections_for(db, user_id, connector_id)
    same = next((r for r in rows if r.address == address), None)
    if not uses_instance:
        return same
    current = next((r for r in rows if r.uses_instance), None)
    if current is not None and same is not None and same is not current:
        db.delete(same)
        db.flush()
    return current or same


def save(
    db: Session,
    user_id: str,
    manifest: AddonManifest,
    *,
    address: Optional[str],
    key: str,
    label: Optional[str] = None,
) -> ConnectorConnection:
    """Check ``key`` against the service, then keep it sealed. Commits.

    ``address`` None or empty is the server's own. A key for an address the
    user already saved one for replaces it. Nothing is saved unless the
    service accepts the key, so a typo or a key for another server is caught
    now rather than at the first send.
    """
    key = _clean_key(manifest, key)
    chosen, uses_instance, public_only = _choose_address(db, manifest, address)
    if not uses_instance and _row_for(db, user_id, manifest.id, chosen, False) is None:
        own = [r for r in connections_for(db, user_id, manifest.id) if not r.uses_instance]
        if len(own) >= MAX_OWN_CONNECTIONS:
            raise ConnectorError(
                f"You have {MAX_OWN_CONNECTIONS} {manifest.name} servers saved already. "
                "Remove one first."
            )
    # The service may take a while to answer; don't hold a pooled connection.
    release_connection(db)
    public = addresses.link_address(db, manifest, chosen, uses_instance)
    account = check(manifest, _endpoint(manifest, chosen, key, public_only, public, user_id=user_id))

    row = _row_for(db, user_id, manifest.id, chosen, uses_instance)
    if row is None:
        row = ConnectorConnection(user_id=user_id, connector_id=manifest.id)
        db.add(row)
    row.address = chosen
    row.uses_instance = uses_instance
    if uses_instance:
        row.label = ""
    elif label is not None:
        row.label = _clean_label(label)
    row.credential_sealed = token_vault.seal_secret(key)
    row.credential_hint = key[-HINT_LENGTH:] if len(key) >= 3 * HINT_LENGTH else ""
    row.account = account
    row.updated_at = _utcnow()
    row.checked_at = _utcnow()
    db.commit()
    return row


def update(
    db: Session,
    user_id: str,
    manifest: AddonManifest,
    connection_id: str,
    *,
    key: Optional[str] = None,
    label: Optional[str] = None,
) -> ConnectorConnection:
    """Rename one of the user's connections, or replace its key. Commits.

    A new key is checked as on saving, for the same server: the server's own
    goes to wherever it is now.
    """
    row = connection_by_id(db, user_id, manifest.id, connection_id)
    if key is not None and key.strip():
        address = None if row.uses_instance else row.address
        return save(db, user_id, manifest, address=address, key=key, label=label)
    if label is not None and not row.uses_instance:
        row.label = _clean_label(label)
        row.updated_at = _utcnow()
        db.commit()
    return row


def remove(db: Session, user_id: str, connector_id: str, connection_id: str) -> bool:
    """Forget one of a user's keys for a connector. Commits. True if there was one."""
    row = (
        db.query(ConnectorConnection)
        .filter_by(id=connection_id, user_id=user_id, connector_id=connector_id)
        .first()
    )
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


def _pick(
    db: Session, user_id: str, manifest: AddonManifest, connection_id: Optional[str]
) -> ConnectorConnection:
    """The connection a request uses: the one named, else the server's own,
    else the user's only one."""
    if connection_id:
        return connection_by_id(db, user_id, manifest.id, connection_id)
    rows = connections_for(db, user_id, manifest.id)
    if not rows:
        raise ConnectorError(f"Connect your {manifest.name} account first, in Settings")
    instance = next((r for r in rows if r.uses_instance), None)
    if instance is not None:
        return instance
    if len(rows) == 1:
        return rows[0]
    raise ConnectorError(
        f"You have more than one {manifest.name} connected. Say which one to use."
    )


def endpoint_for(
    db: Session, user_id: str, manifest: AddonManifest, connection_id: Optional[str] = None
) -> Endpoint:
    """Where and how to send for this user, or a ``ConnectorError`` saying why not.

    ``connection_id`` names which of the user's connections to use; without
    it, the server's own, or their only one.
    """
    row = _pick(db, user_id, manifest, connection_id)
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
    return _endpoint(
        manifest, row.address, key, not row.uses_instance, public, row.id, user_id=user_id
    )


def touch(db: Session, connection_id: Optional[str]) -> None:
    """Record that a connection just worked. Does not commit."""
    if not connection_id:
        return
    row = db.get(ConnectorConnection, connection_id)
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
    help_url = spec.auth.help_url
    relative = help_url.startswith("/")

    def help_for(base: Optional[str]) -> str:
        if not relative:
            return help_url
        return f"{base}{help_url}" if base else ""

    listed = []
    for row in connections_for(db, user_id, manifest.id):
        # The page a person opens: the public address, never a Docker one.
        base = addresses.link_address(db, manifest, row.address, bool(row.uses_instance))
        listed.append(
            {
                "id": row.id,
                "label": row.label or "",
                "address": row.address,
                "open_address": base,
                "uses_instance": bool(row.uses_instance),
                "key_hint": row.credential_hint or "",
                "account": row.account,
                "checked_at": _iso(row.checked_at),
                "updated_at": _iso(row.updated_at),
                "problem": _problem(db, manifest, row),
                "key_help_url": help_for(base),
            }
        )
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
        # Where to make a key for the server's own address; for one of the
        # user's own, ``key_help_path`` joined onto it.
        "key_help_url": help_for((public or instance) if instance else None),
        "key_help_path": help_url if relative else "",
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
        "connections": listed,
    }
    if is_admin:
        described["instance_address_pinned"] = pinned
        described["instance_public_address_pinned"] = public_pinned
        # Admins see what is saved even before the internal address is set.
        described["instance_public_address"] = public
    return described

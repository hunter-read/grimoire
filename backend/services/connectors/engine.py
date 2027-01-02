"""Running a connector: listing what to send into, and sending.

A send runs the connector's steps for the item's kind in order. Each step's
path, query and body are templates filled in from the item, the targets the
user picked, their options, and what earlier steps saved from their responses.
When the same item was sent to the same place before and the connector keeps a
remote id, its ``update`` steps run instead, so sending again updates the copy
on the other side; if that copy is gone (a 404), the ordinary steps make a new
one.

The database connection is given back before files are built and requests
sent (``release_connection``): a large map can take a while to upload.
"""
import json
import logging
import math
from typing import Any, Optional

import httpx
from sqlalchemy.orm import Session

from ...addons.connector_manifest import CONTENT_KINDS, PLACEHOLDER, OptionSpec, SendSpec, StepSpec
from ...addons.jsonpath import values
from ...addons.manifest import AddonManifest
from ...config import release_connection
from ...models import ConnectorSend
from ...models.base import _utcnow
from . import connections
from .client import Endpoint, open_client, send as send_request, without_controls
from .content import FilePart, SendItem, fit
from .errors import ConnectorError
from .templates import lookup_in, render, render_path, render_text

logger = logging.getLogger("grimoire.connectors")

MAX_TARGET_ITEMS = 500
MAX_TARGET_ID_LENGTH = 200
MAX_OPTION_TEXT = 500
_ABSENT: tuple[Any, ...] = (None, "", [], {})


def _spec(manifest: AddonManifest) -> Any:
    spec = manifest.connector
    assert spec is not None
    return spec


def list_targets(manifest: AddonManifest, endpoint: Endpoint, target: str) -> list[dict[str, str]]:
    """The things a user may send into, such as their campaigns on the service."""
    spec = _spec(manifest)
    target_spec = spec.targets.get(target)
    if target_spec is None:
        raise ConnectorError(f"{manifest.name} has nothing called '{target}'", status=404)
    find = lookup_in({"address": endpoint.address})
    with open_client(endpoint) as client:
        answer = send_request(client, endpoint, "GET", render_path(target_spec.path, find))
    items = values(answer.body, target_spec.list) if answer.body is not None else []
    found: list[dict[str, str]] = []
    for item in items[:MAX_TARGET_ITEMS]:
        ids = values(item, target_spec.id, current=item)
        names = values(item, target_spec.name, current=item)
        # An id is sent back as it came, so one that cannot be is no use.
        if not ids or ids[0] is None or without_controls(str(ids[0])) != str(ids[0]).strip():
            continue
        entry = {"id": str(ids[0])[:MAX_TARGET_ID_LENGTH], "name": without_controls(str(names[0])) if names else ""}
        if target_spec.detail:
            details = values(item, target_spec.detail, current=item)
            if details and details[0] is not None:
                entry["detail"] = without_controls(str(details[0]))
        found.append(entry)
    return found


def _option_value(name: str, option: OptionSpec, given: Any) -> Any:
    value = option.default if given is None else given
    if value is None and option.type == "select":
        # As the send dialog shows it: the first choice.
        value = option.choices[0].value
    if value is None:
        return None
    if option.type == "boolean":
        if not isinstance(value, bool):
            raise ConnectorError(f"'{option.label}' must be on or off")
        return value
    if option.type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ConnectorError(f"'{option.label}' must be a number")
        # Neither NaN nor infinity is a number a service can be sent, and NaN is
        # never outside a range.
        if isinstance(value, float) and not math.isfinite(value):
            raise ConnectorError(f"'{option.label}' must be a number")
        if (option.min is not None and value < option.min) or (
            option.max is not None and value > option.max
        ):
            raise ConnectorError(f"'{option.label}' is out of range")
        return value
    if option.type == "select":
        if not isinstance(value, (str, int, float, bool)):
            raise ConnectorError(f"'{option.label}' is not one of its choices")
        if value not in [choice.value for choice in option.choices]:
            raise ConnectorError(f"'{option.label}' is not one of its choices")
        return value
    if not isinstance(value, str) or len(value) > MAX_OPTION_TEXT:
        raise ConnectorError(f"'{option.label}' must be text of at most {MAX_OPTION_TEXT} characters")
    return value


def _options(send_spec: SendSpec, given: dict[str, Any]) -> dict[str, Any]:
    unknown = set(given) - set(send_spec.options)
    if unknown:
        raise ConnectorError(f"Unknown option: {', '.join(sorted(unknown))}")
    return {
        name: _option_value(name, option, given.get(name))
        for name, option in send_spec.options.items()
    }


def _targets(manifest: AddonManifest, send_spec: SendSpec, given: dict[str, Any]) -> dict[str, str]:
    unknown = set(given) - set(send_spec.targets)
    if unknown:
        raise ConnectorError(f"Unknown target: {', '.join(sorted(unknown))}")
    picked: dict[str, str] = {}
    for name, need in send_spec.targets.items():
        value = given.get(name)
        if value in (None, ""):
            if need == "required":
                label = _spec(manifest).targets[name].label
                raise ConnectorError(f"Pick a {label.lower()} to send to")
            continue
        if not isinstance(value, (str, int)) or len(str(value)) > MAX_TARGET_ID_LENGTH:
            raise ConnectorError("That is not something you can send to")
        picked[name] = str(value)
    return picked


def _files_used(steps: list[StepSpec]) -> set[str]:
    used: set[str] = set()
    for step in steps:
        texts = [
            step.path,
            json.dumps(step.json_),
            json.dumps(step.multipart or {}),
            step.when or "",
            step.unless or "",
        ]
        for text in texts:
            for name in PLACEHOLDER.findall(text) + ([text] if text.startswith("files.") else []):
                if name.startswith("files."):
                    used.add(name.split(".")[1])
    return used


def _build_files(
    item: SendItem, send_spec: SendSpec, steps: list[StepSpec], service: str
) -> dict[str, FilePart]:
    files: dict[str, FilePart] = {}
    for name in sorted(_files_used(steps)):
        builder = item.files.get(name)
        part = builder() if builder is not None else None
        if part is not None:
            files[name] = fit(part, send_spec.accept.get(name), service)
    return files


def _run_steps(
    client: httpx.Client, endpoint: Endpoint, steps: list[StepSpec], context: dict[str, Any]
) -> dict[str, Any]:
    """Run ``steps``; returns what they saved. Raises on the first failure."""
    saved: dict[str, Any] = context["saved"]
    find = lookup_in(context)
    for index, step in enumerate(steps):
        if step.when is not None and find(step.when) in _ABSENT:
            continue
        if step.unless is not None and find(step.unless) not in _ABSENT:
            continue
        path = render_path(step.path, find)
        query = {k: render_text(v, find) for k, v in step.query.items()}
        fields: Optional[dict[str, str]] = None
        files: Optional[dict[str, FilePart]] = None
        body: Any = None
        if step.multipart is not None:
            fields, files = {}, {}
            for name, template in step.multipart.items():
                value = render(template, find)
                if isinstance(value, FilePart):
                    files[name] = value
                elif value is not None:
                    fields[name] = render_text(template, find)
        elif step.json_ is not None:
            body = render(step.json_, find)
        if step.multipart is not None and not fields and not files:
            raise ConnectorError(
                f"Nothing to send to {step.path}: the add-on needs a 'when' on that step",
                status=502,
            )
        try:
            answer = send_request(
                client,
                endpoint,
                step.method,
                path,
                query=query,
                json_body=body,
                fields=fields,
                files=files or None,
            )
        except ConnectorError as exc:
            exc.first_step = index == 0
            exc.names_remote = _names_remote(step)
            raise
        for name, json_path in step.save.items():
            found = values(answer.body, json_path) if answer.body is not None else []
            saved[name] = found[0] if found else None
    return saved


def _names_remote(step: StepSpec) -> bool:
    """Whether a step addresses the copy an earlier send made (``{remote.id}``)."""
    used = PLACEHOLDER.findall(json.dumps([step.path, step.query, step.json_, step.multipart]))
    return any(name.startswith("remote.") for name in used)


def _targets_key(targets: dict[str, str]) -> str:
    return json.dumps(targets, sort_keys=True, separators=(",", ":"))


def previous_send(
    db: Session, user_id: str, manifest: AddonManifest, endpoint: Endpoint, item: SendItem,
    targets: dict[str, str],
) -> Optional[ConnectorSend]:
    return (
        db.query(ConnectorSend)
        .filter_by(
            user_id=user_id,
            connector_id=manifest.id,
            content_kind=item.kind,
            item_id=item.item_id,
            address=endpoint.address,
            targets=_targets_key(targets),
        )
        .order_by(ConnectorSend.sent_at.desc())
        .first()
    )


def send(
    db: Session,
    user_id: str,
    manifest: AddonManifest,
    item: SendItem,
    *,
    targets: dict[str, Any],
    options: dict[str, Any],
    connection_id: Optional[str] = None,
) -> dict[str, Any]:
    """Send ``item`` through ``manifest``'s connector for ``user_id``. Commits.

    ``connection_id`` names which of the user's servers for it to send to;
    without it, the server's own, or their only one.

    Returns ``{"updated": bool, "remote_id": str|None, "link": str|None}``.
    """
    assert item.kind in CONTENT_KINDS
    spec = _spec(manifest)
    send_spec = spec.sends.get(item.kind)
    if send_spec is None:
        raise ConnectorError(f"{manifest.name} does not take {item.kind}s", status=400)
    endpoint = connections.endpoint_for(db, user_id, manifest, connection_id)
    picked = _targets(manifest, send_spec, targets or {})
    chosen = _options(send_spec, options or {})

    before = previous_send(db, user_id, manifest, endpoint, item, picked)
    remote_id = before.remote_id if before is not None else None
    use_update = bool(send_spec.update and remote_id)
    steps = list(send_spec.update or []) if use_update else list(send_spec.steps)

    # Nothing below reads the database until the send is recorded, and
    # building a large map's file and uploading it can take minutes: a pooled
    # connection must not wait through that (issue #701).
    release_connection(db)

    files = _build_files(item, send_spec, steps, manifest.name)

    def context() -> dict[str, Any]:
        return {
            "item": item.fields,
            "files": files,
            "targets": picked,
            "options": chosen,
            "saved": {},
            "remote": {"id": remote_id},
            "address": endpoint.address,
        }

    ctx = context()
    updated = use_update
    # One client for both tries, so that they share its time limit.
    with open_client(endpoint) as client:
        try:
            _run_steps(client, endpoint, steps, ctx)
        except ConnectorError as exc:
            # Only the first update step finding no copy means the copy is gone:
            # a 404 later on, or from a step that does not address the copy, is
            # an error like any other, and making a new copy would duplicate it.
            gone = (
                use_update
                and exc.remote_status == 404
                and getattr(exc, "first_step", False)
                and getattr(exc, "names_remote", False)
            )
            if not gone:
                raise
            # The copy an earlier send made is gone on the other side: make a new one.
            steps = list(send_spec.steps)
            files = _build_files(item, send_spec, steps, manifest.name)
            ctx = context()
            updated = False
            _run_steps(client, endpoint, steps, ctx)

    find = lookup_in(ctx)
    new_remote_id = remote_id if updated else None
    if send_spec.remember:
        remembered = without_controls(render_text(send_spec.remember, find))
        new_remote_id = remembered[:200] or new_remote_id
    # A link is opened in a browser: built on the public address, so a Docker
    # address only Grimoire can reach never ends up in one.
    link_find = lookup_in({**ctx, "address": endpoint.link_base})
    link = without_controls(render_text(send_spec.link, link_find)) if send_spec.link else None
    if link is not None and not link.startswith(("http://", "https://")):
        link = None

    if before is not None:
        before.remote_id = new_remote_id
        before.sent_at = _utcnow()
    else:
        db.add(
            ConnectorSend(
                user_id=user_id,
                connector_id=manifest.id,
                address=endpoint.address,
                content_kind=item.kind,
                item_id=item.item_id,
                targets=_targets_key(picked),
                remote_id=new_remote_id,
            )
        )
    connections.touch(db, endpoint.connection_id)
    db.commit()
    return {"updated": updated, "remote_id": new_remote_id, "link": link}

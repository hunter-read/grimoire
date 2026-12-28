"""Character and schema endpoints.

Every route is scoped to the calling user. Schemas and characters are per-user,
like themes: installing a sheet cannot affect anyone else's, so there is no
admin curation step and no approval to wait on. The one exception is a
**server-wide** sheet (``server_wide=true``), which an admin installs for every
account; anyone's own copy of the same schema id still wins over it. A guest — a player invited to a
single campaign — is exactly who most needs a character sheet, so guests are not
excluded here.

Ownership is enforced by filtering every query on ``user_id`` rather than by
fetching and then checking, so there is no path where a row belonging to someone
else is loaded at all.
"""
import logging
import os
from typing import Any, Optional

from fastapi import Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...config import CHARACTER_PORTRAIT_DIR, get_db
from ...models import Character, CharacterSchema
from ...services import characters as svc
from ...services.catalogue_sources import shows_sources
from ...services.characters import catalogue
from ...services.characters import images as char_images
from ...services.characters import importing
from ...services.characters.access import locked
from ...services.characters.user_schemas import schema_row, server_schema_row
from ...services.characters.sheet_values import (
    resolved_entries as _resolved_entries,
    validated_document as _validated_document,
)
from ...text import slugs
from . import _helpers as helpers
from .portraits import store_portrait
from ._schemas import (
    CharacterCreate,
    CharacterImport,
    CharacterUpdate,
    PortraitCrop,
    SchemaImport,
)

logger = logging.getLogger("grimoire.characters")


def _slugify(value: str) -> str:
    """A schema id derived from its name, for a document that omits one."""
    return slugs.slugify(value, chars="unicode", max_len=100, fallback="sheet")


def _serialize_schema(row: CharacterSchema, *, count: int = 0) -> dict:
    return {
        "id": row.id,
        "schema_id": row.schema_id,
        "name": row.name,
        "system": row.system or "",
        "description": row.description or "",
        "version": row.version or "",
        "source_id": row.source_id,
        "source_url": row.source_url,
        "source_version": row.source_version,
        "is_community": bool(row.source_id),
        "server_wide": row.user_id is None,
        "character_count": count,
    }


def _require_admin_for(server_wide: bool, current_user: CurrentUser) -> None:
    """A server-wide sheet reaches every account, so only an admin manages one."""
    if server_wide and current_user.role != "admin":
        raise HTTPException(
            status_code=403, detail="Only an administrator can install a sheet for everyone"
        )


def list_schemas(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Every schema this user can use: their own, then the server-wide ones.

    A server-wide sheet the user also has a copy of is listed once, as their
    copy, since that is the one their characters render with.
    """
    rows = _usable_schemas(db, current_user.id)
    counts = dict(
        db.query(Character.schema_ref, func.count(Character.id))
        .filter(Character.user_id == current_user.id)
        .group_by(Character.schema_ref)
        .all()
    )
    return {
        "schemas": [
            _serialize_schema(row, count=int(counts.get(row.schema_id, 0)))
            for row in sorted(rows.values(), key=lambda row: (row.name or "").lower())
        ]
    }


def _usable_schemas(db: Session, user_id: str) -> dict[str, CharacterSchema]:
    """schema id -> the sheet this user uses for it, own copy over server-wide."""
    rows = (
        db.query(CharacterSchema)
        .filter((CharacterSchema.user_id == user_id) | CharacterSchema.user_id.is_(None))
        .all()
    )
    usable: dict[str, CharacterSchema] = {}
    for row in sorted(rows, key=lambda row: row.user_id is not None):
        usable[row.schema_id] = row
    return usable


def get_schema(
    schema_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One schema, with the validated document needed to render its sheet."""
    row = schema_row(db, current_user.id, schema_id)
    if not row:
        raise HTTPException(status_code=404, detail="Schema not found")
    payload = _serialize_schema(row)
    payload["document"] = _validated_document(row)
    return payload


def import_schema(
    data: SchemaImport,
    server_wide: bool = Query(False, description="Install for every account (admin)"),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Install a pasted schema, replacing this user's copy if it exists.

    Validation happens here rather than at render: a schema that names an
    unknown field type or hides a script in its layout is rejected with a
    message saying so, which is far better than a sheet that draws nothing
    later.

    The sheet arrives either already parsed (``document``) or as text, which is
    read as JSON and then as YAML. A custom sheet's HTML and CSS may come as
    their own fields rather than escaped into the document, matching how the
    community repo keeps them in sibling files.
    """
    _require_admin_for(server_wide, current_user)
    if data.text.strip():
        try:
            document = svc.parse_document(data.text, what="sheet")
        except svc.DocumentError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        try:
            document = svc.check_document(dict(data.document or {}), what="sheet")
        except svc.DocumentError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not document:
        raise HTTPException(status_code=400, detail="There is no sheet here")

    # Naming a sibling file is a repository convention; what gets stored is one
    # self-contained document, so drop the pointers and keep the content.
    for pointer in catalogue.SIDECAR_POINTERS:
        document.pop(pointer, None)
    # Pasted alongside the sheet, these win over anything inlined in it: they
    # are the more specific thing the user just provided. The phone layout and
    # its stylesheet follow the same rule as the desktop pair.
    for pasted, key in (
        (data.layout, "layout_html"),
        (data.styles, "styles"),
        (data.mobile_layout, "mobile_layout_html"),
        (data.mobile_styles, "mobile_styles"),
    ):
        if pasted.strip():
            document[key] = pasted

    if not document.get("id") and isinstance(document.get("name"), str):
        document["id"] = _slugify(document["name"])

    return _store_schema(
        db,
        None if server_wide else current_user.id,
        document,
        source_id=data.source_id,
        source_url=data.source_url,
        source_version=data.source_version,
    )


def _store_schema(
    db: Session,
    user_id: Optional[str],
    document: dict,
    *,
    source_id: Optional[str] = None,
    source_url: Optional[str] = None,
    source_version: Optional[str] = None,
) -> dict:
    """Validate and save a schema for one user, replacing their copy if any.

    ``user_id`` None stores the server-wide copy instead. Shared by pasting and
    by installing from the catalogue so the two cannot drift apart on
    validation or on how provenance is recorded.
    """
    try:
        validated = svc.validate_schema(document)
    except svc.SchemaError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    schema_id = validated["id"]
    row = (
        db.query(CharacterSchema).filter_by(user_id=user_id, schema_id=schema_id).first()
        if user_id is not None
        else server_schema_row(db, schema_id)
    )
    if not row:
        row = CharacterSchema(user_id=user_id, schema_id=schema_id)
        db.add(row)

    row.name = validated["name"]
    row.system = str(document.get("system") or "")[:200]
    row.description = str(document.get("description") or "")
    row.version = str(document.get("version") or "1.0.0")[:20]
    # The author's document is stored, not the normalised one: the derived
    # layout_ast/styles_css (and their mobile_ twins) are rebuilt on read, so a future parser improvement
    # reaches schemas that are already installed.
    row.document = document
    row.source_id = source_id
    row.source_url = source_url
    row.source_version = source_version

    db.commit()
    db.refresh(row)

    # A field that was an image and no longer is would keep its picture on
    # disk for good; the sheet changing is the moment to let it go. A
    # server-wide sheet renders the characters of everyone without a copy of
    # their own.
    characters = db.query(Character).filter(Character.schema_ref == schema_id)
    if user_id is not None:
        characters = characters.filter(Character.user_id == user_id)
    else:
        own = db.query(CharacterSchema.user_id).filter(
            CharacterSchema.schema_id == schema_id, CharacterSchema.user_id.isnot(None)
        )
        characters = characters.filter(Character.user_id.notin_(own))
    for character in locked(characters).all():
        char_images.prune_images(character, validated)
    db.commit()

    payload = _serialize_schema(row)
    payload["document"] = validated
    return payload


def delete_schema(
    schema_id: str,
    server_wide: bool = Query(False, description="Remove the server-wide copy (admin)"),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Uninstall a schema. Characters built on it are deliberately kept.

    Removing a sheet definition must not delete the characters someone wrote
    with it — they open read-only from stored data until the schema is
    reinstalled, which is why ``schema_ref`` is a soft reference.

    Without ``server_wide`` this removes the caller's own copy, which leaves
    them on the server-wide one if there is one. The server-wide copy is only
    ever removed by asking for it, so nobody takes a sheet away from everyone
    by tidying their own list.
    """
    _require_admin_for(server_wide, current_user)
    if server_wide:
        row = server_schema_row(db, schema_id)
    else:
        row = (
            db.query(CharacterSchema)
            .filter_by(user_id=current_user.id, schema_id=schema_id)
            .first()
        )
        if not row and server_schema_row(db, schema_id):
            raise HTTPException(
                status_code=403,
                detail="That sheet is installed for everyone; only an administrator can remove it",
            )
    if not row:
        raise HTTPException(status_code=404, detail="Schema not found")
    db.delete(row)
    db.commit()
    return {"deleted": True, "schema_id": schema_id}


# --- characters ----------------------------------------------------------


def _schema_for(db: Session, user_id: str, schema_ref: str) -> Optional[CharacterSchema]:
    """The sheet ``user_id`` renders ``schema_ref`` with: their own, else the server's."""
    return schema_row(db, user_id, schema_ref)


def _portrait_version(portrait_path: Optional[str]) -> Optional[int]:
    if not portrait_path:
        return None
    try:
        return int(os.stat(os.path.join(CHARACTER_PORTRAIT_DIR, portrait_path)).st_mtime_ns)
    except OSError:
        return None


def _portrait_crop(value: Any) -> Optional[dict]:
    """A stored crop, re-checked on the way out; anything malformed is none."""
    if not isinstance(value, dict):
        return None
    try:
        return PortraitCrop.model_validate(value).model_dump()
    except ValidationError:
        return None


def _serialize_character(
    row: Character,
    schema: Optional[CharacterSchema],
    *,
    detail: bool = False,
    db: Optional[Session] = None,
    viewer_id: Optional[str] = None,
    campaigns: Optional[dict[str, helpers.CampaignLabel]] = None,
    owners: Optional[dict[str, str]] = None,
) -> dict:
    if campaigns is None:
        campaigns = helpers.campaign_labels(db, [row.campaign_id]) if db else {}
    if owners is None:
        owners = helpers.owner_names(db, [row.user_id]) if db else {}
    campaign = campaigns.get(row.campaign_id or "")
    owned = viewer_id is None or row.user_id == viewer_id
    payload: dict[str, Any] = {
        "id": row.id,
        "name": row.name or "",
        "schema_ref": row.schema_ref,
        "schema_name": schema.name if schema else "",
        # The installed sheet's own version, so the list can sort characters by
        # sheet and see which are on an older one.
        "schema_version": (schema.version or "") if schema else "",
        "system": (schema.system or "") if schema else "",
        "schema_missing": schema is None,
        # Who plays it, so a campaign can group its characters by player.
        "user_id": row.user_id,
        "owner_name": owners.get(row.user_id, ""),
        "campaign_id": row.campaign_id,
        "campaign_name": campaign.name if campaign else None,
        # Whether the campaign has a GM other than the player - the only case
        # where letting the GM edit means anything.
        "campaign_has_gm": bool(campaign and campaign.gm_ids - {row.user_id}),
        "gm_can_edit": bool(row.gm_can_edit),
        "status": helpers.character_status(row.status),
        "portrait_path": row.portrait_path,
        # Changes whenever the image does, so the client can put it in the
        # portrait's URL: the image is cached for minutes, and the same URL
        # would keep showing the old art after a replacement.
        "portrait_version": _portrait_version(row.portrait_path),
        "portrait_crop": _portrait_crop(row.portrait_crop),
        # False when reading a party member's sheet.
        "owned": owned,
        # Whether the viewer may edit it: their own, or one whose player let
        # the campaign's GM in and the viewer is that GM.
        "editable": owned
        or helpers.gm_may_edit(row, campaign, viewer_id or ""),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }
    if detail:
        data = row.data if isinstance(row.data, dict) else {}
        payload["data"] = data
        # Computed values are derived on read, never stored: a corrected formula
        # must fix every character built on it rather than leaving stale numbers.
        # The document is validated once and reused — it is the expensive part.
        document = _validated_document(schema) if schema else None
        # References resolve to their catalog entries so a formula reading an
        # entry's own properties has something to read.
        entries = (
            _resolved_entries(db, document, data, row.user_id)
            if document is not None and db
            else {}
        )
        payload["computed"] = svc.compute_values(document, data, entries) if document else {}
        # The client evaluates validators too, so the sheet reacts as you type.
        # The server reports them as well so a caller that is not the sheet — an
        # export, a future party view — sees the same warnings.
        payload["validators"] = (
            svc.run_validators(document, data, entries) if document else []
        )
        # The entries the sheet needs, so rendering costs no extra request.
        payload["entries"] = entries
        payload["transfer_candidates"] = (
            helpers.transfer_candidates(db, row, viewer_id) if db and viewer_id else []
        )
    return payload


def list_characters(
    schema_ref: Optional[str] = None,
    campaign_id: Optional[str] = None,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Characters this user can read: their own, plus their parties' sheets."""
    query = db.query(Character).filter(helpers.readable_filter(db, current_user.id))
    if schema_ref:
        query = query.filter(Character.schema_ref == schema_ref)
    if campaign_id:
        query = query.filter(Character.campaign_id == campaign_id)
    rows = query.order_by(Character.updated_at.desc()).all()

    schemas = _usable_schemas(db, current_user.id)
    labels = helpers.campaign_labels(db, (row.campaign_id for row in rows))
    owners = helpers.owner_names(db, (row.user_id for row in rows))
    return {
        "characters": [
            _serialize_character(
                row,
                schemas.get(row.schema_ref),
                viewer_id=current_user.id,
                campaigns=labels,
                owners=owners,
            )
            for row in rows
        ]
    }


def get_character(
    character_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One character, with its values and freshly computed derived values.

    A campaign member may read a party member's sheet; only the owner edits
    it, unless they have let the campaign's GM edit it too.
    """
    row = helpers.readable_character_or_404(db, character_id, current_user.id)
    # The schema is looked up against the *reader*, who may not have the same
    # sheet installed as the owner; without it the sheet degrades to raw data.
    schema = _schema_for(db, current_user.id, row.schema_ref)
    return _serialize_character(row, schema, detail=True, db=db, viewer_id=current_user.id)


def create_character(
    data: CharacterCreate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Create a character against an installed schema."""
    schema = _schema_for(db, current_user.id, data.schema_ref)
    if not schema:
        raise HTTPException(status_code=400, detail="That schema is not installed")

    # An empty string is no campaign, as when a character is edited.
    campaign_id = data.campaign_id or None
    helpers.assert_in_campaign(db, current_user.id, campaign_id)

    document = _validated_document(schema)
    initial = _starting_data(document, _coerce_all(document, data.data or {}), data.name or "")

    row = Character(
        user_id=current_user.id,
        schema_ref=data.schema_ref,
        name=(data.name or "").strip()[:200],
        data=initial,
        campaign_id=campaign_id,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _serialize_character(row, schema, detail=True, db=db, viewer_id=current_user.id)


def _starting_data(document: dict, initial: dict, name: str) -> dict:
    """A new character's data: what was given, plus the sheet's starting values.

    A new character starts with the sheet's starting values recorded - level
    1, scores of 10 - so everything that reads its data sees them, not only a
    sheet that knows to display a default. A field whose value is derived from
    a choice (`default_from`) is left out: storing it would make it the
    player's own value, and it would stop following the choice.
    """
    for field_name, definition in (document.get("fields") or {}).items():
        if (
            isinstance(definition, dict)
            and "default" in definition
            and not definition.get("default_from")
            and field_name not in initial
        ):
            initial[field_name] = svc.coerce_value(definition, definition["default"])
    # A sheet whose `name_field` names one of its own fields starts that field
    # as the name the player gave at creation, rather than blank beside it.
    name_field = _name_field(document)
    if name_field and name_field not in initial and name.strip():
        initial[name_field] = name.strip()[:200]
    return initial


def update_character(
    character_id: str,
    data: CharacterUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update a character's name and/or field values.

    ``data`` is a partial patch: only the fields it names are touched. Saves of
    one character run one at a time, each merging into what the last one left,
    so two people editing different parts of a sheet at the same moment both
    keep their changes. Where they edit the same field, the later save wins.

    A GM the player let in edits the sheet - its name, values and portrait
    framing - but where the character is played, its status and who may edit
    it stay the player's.
    """
    row = helpers.editable_character_or_404(db, character_id, current_user.id)
    # Values are checked against the owner's copy of the sheet, not the GM's:
    # the character is built on theirs. Reading a sheet's document takes a
    # moment, so it is done before other saves are held off.
    schema = _schema_for(db, row.user_id, row.schema_ref)
    document = _validated_document(schema) if schema else {"fields": {}}
    name_field = _name_field(document)
    submitted = _coerce_all(document, data.data or {})

    row = helpers.editable_character_or_404(db, character_id, current_user.id, for_update=True)
    owner = row.user_id == current_user.id
    if not owner and (
        data.campaign_id is not None or data.status is not None or data.gm_can_edit is not None
    ):
        raise HTTPException(
            status_code=403, detail="Only the character's player can change that"
        )

    if data.name is not None:
        row.name = data.name.strip()[:200]

    if data.campaign_id is not None:
        # An empty string clears it; a real id must be a campaign they are in.
        campaign_id = data.campaign_id or None
        helpers.assert_in_campaign(db, current_user.id, campaign_id)
        if campaign_id != row.campaign_id:
            # Edit access was given to one GM; a new table's GM has to be let
            # in again.
            row.gm_can_edit = False
        row.campaign_id = campaign_id

    if data.gm_can_edit is not None:
        row.gm_can_edit = data.gm_can_edit

    if data.status is not None:
        if data.status not in helpers.CHARACTER_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Status must be one of: {', '.join(helpers.CHARACTER_STATUSES)}",
            )
        row.status = data.status

    if data.portrait_crop is not None:
        crop = data.portrait_crop.model_dump()
        # Centred and unzoomed is the default, so it is stored as no crop.
        row.portrait_crop = None if crop == PortraitCrop().model_dump() else crop

    merged: Optional[dict] = None
    if data.data is not None or data.unset:
        merged = dict(row.data if isinstance(row.data, dict) else {})
        # An image's value goes with its file, through the image routes; a
        # reset here would strand the file.
        pictures = char_images.image_fields(document)
        for name in data.unset:
            if name not in pictures:
                merged.pop(name, None)
        merged.update(submitted)

    # The character's name and its sheet's name field are one value: editing
    # either updates the other, so the list and the sheet never disagree.
    if name_field:
        sent = (data.data or {}).get(name_field)
        if isinstance(sent, str):
            row.name = sent.strip()[:200]
        elif data.name is not None:
            if merged is None:
                merged = dict(row.data if isinstance(row.data, dict) else {})
            merged[name_field] = row.name

    if merged is not None:
        # Reassign rather than mutate: SQLAlchemy does not track in-place edits
        # to a JSON column, so an in-place update would silently not persist.
        row.data = merged

    db.commit()
    db.refresh(row)
    # Rendered against the viewer's copy, the same as reading it.
    view_schema = schema if owner else _schema_for(db, current_user.id, row.schema_ref)
    return _serialize_character(row, view_schema, detail=True, db=db, viewer_id=current_user.id)


def delete_character(
    character_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete a character."""
    row = db.query(Character).filter_by(id=character_id, user_id=current_user.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Character not found")
    db.delete(row)
    db.commit()
    # After the commit, so a failed delete never loses the pictures.
    char_images.remove_character_files(character_id)
    return {"deleted": True, "id": character_id}


def _name_field(document: dict) -> Optional[str]:
    """The field a sheet keeps the character's name in, if it names one."""
    name = document.get("name_field")
    fields = document.get("fields") or {}
    return name if isinstance(name, str) and name in fields else None


def _coerce_all(document: dict, submitted: dict) -> dict:
    """Coerce every submitted value to its declared type.

    A value the schema does not declare is dropped rather than stored: it cannot
    be rendered or computed with, so keeping it would only let a client write
    arbitrary JSON into the row.
    """
    fields = document.get("fields") or {}
    content_types = document.get("content_types") or {}
    # An image field's value names a stored file, so only the image routes
    # write it: a value sent here could name a file the character never had.
    pictures = char_images.image_fields(document)
    cleaned = {
        name: svc.coerce_value(fields[name], value, content_types)
        for name, value in submitted.items()
        if name in fields and name not in pictures
    }
    if GRANTED_KEY in submitted:
        cleaned[GRANTED_KEY] = _coerce_granted(fields, submitted[GRANTED_KEY])
    if svc.OVERRIDES_KEY in submitted:
        cleaned[svc.OVERRIDES_KEY] = _coerce_overrides(document, submitted[svc.OVERRIDES_KEY])
    if PENDING_PROMPTS_KEY in submitted:
        cleaned[PENDING_PROMPTS_KEY] = _coerce_pending_prompts(
            document, submitted[PENDING_PROMPTS_KEY]
        )
    return cleaned


def _coerce_overrides(document: dict, value: Any) -> dict:
    """Clean the player's overrides of computed values.

    Any computed value may be overridden - Armour Class from a magic item the
    sheet does not model, a proficiency a feature raised - so the check is only
    that each name is something the schema computes and each value is a short
    scalar. Sent whole rather than merged: removing a name is how an override
    is reset to the formula.
    """
    computed = document.get("computed") or {}
    if not isinstance(value, dict) or not isinstance(computed, dict):
        return {}
    cleaned: dict = {}
    for name, override in value.items():
        if name not in computed:
            continue
        if isinstance(override, bool) or isinstance(override, (int, float)):
            cleaned[name] = override
        elif isinstance(override, str) and override.strip():
            cleaned[name] = override.strip()[:200]
    return cleaned


#: The one reserved key character data may carry beside its fields.
GRANTED_KEY = "_granted"
_MAX_GRANTED_VALUES = 200
PENDING_PROMPTS_KEY = "_pending_prompts"
_MAX_PENDING_PROMPTS = 20


def _coerce_pending_prompts(document: dict, value: Any) -> list:
    """Clean the list of prompts the player put off.

    Each is `{"prompt": name, "source": field, "ref": entry id}`: the sheet's
    prompt, and - when a pick opened it - the field picked and the entry, so
    reopening it reads the same entry. A prompt the sheet no longer declares
    is dropped, as is a source that is not a field.
    """
    prompts = document.get("prompts")
    fields = document.get("fields") or {}
    if not isinstance(value, list) or not isinstance(prompts, dict):
        return []
    cleaned: list = []
    for item in value[:_MAX_PENDING_PROMPTS]:
        if not isinstance(item, dict):
            continue
        name = item.get("prompt")
        if not isinstance(name, str) or name not in prompts:
            continue
        kept: dict = {"prompt": item["prompt"]}
        source = item.get("source")
        if isinstance(source, str) and source in fields:
            kept["source"] = source
            ref = item.get("ref")
            if isinstance(ref, (str, int)) and not isinstance(ref, bool) and str(ref):
                kept["ref"] = str(ref)[:200]
        if kept not in cleaned:
            cleaned.append(kept)
    return cleaned


def _coerce_granted(fields: dict, value: Any) -> dict:
    """Clean the record of what each pick granted.

    Shaped `{picking field: {target field: [value, ...]}}` — "the background
    added Insight and Religion to skill_profs". It is what lets re-picking a
    background take the old one's grants back off, rather than the sheet
    silently accumulating every background ever tried.

    Allowed through only because it is this narrow: source fields must carry
    `on_pick`, targets must be declared fields, and values are short strings.
    Anything else is dropped, so it is not a way to write arbitrary JSON.
    """
    if not isinstance(value, dict):
        return {}
    cleaned: dict = {}
    for source, targets in value.items():
        definition = fields.get(source)
        if not isinstance(definition, dict) or not definition.get("on_pick"):
            continue
        if not isinstance(targets, dict):
            continue
        kept: dict = {}
        for target, values in targets.items():
            if target not in fields or not isinstance(values, list):
                continue
            strings = [str(item)[:200] for item in values if isinstance(item, (str, int))]
            if strings:
                kept[target] = strings[:_MAX_GRANTED_VALUES]
        if kept:
            cleaned[source] = kept
    return cleaned


def export_character(
    character_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export a character as a self-contained file.

    Readable by anyone who can read the sheet, so a GM can archive a party
    member's character. Every reference is denormalised and the schema travels
    with it, which is what makes the file open on an instance that has neither.
    """
    row = helpers.readable_character_or_404(db, character_id, current_user.id)
    schema = _schema_for(db, current_user.id, row.schema_ref)
    document = _validated_document(schema) if schema else {}
    return helpers.export_character(db, row, document, schema_document=document)


def import_character(
    data: CharacterImport,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Rebuild a character from an exported file.

    The schema is installed from the file when the importer does not already
    have it — a character is unreadable without one, and asking them to find it
    separately would make sharing a two-step affair. An installed copy is
    preferred: theirs may be newer.
    """
    payload = data.payload or {}
    schema_id = payload.get("schema_id")
    if not isinstance(schema_id, str) or not schema_id.strip():
        raise HTTPException(status_code=400, detail="That file names no schema")
    submitted = payload.get("data")
    if submitted is None:
        submitted = {}
    if not isinstance(submitted, dict):
        raise HTTPException(status_code=400, detail="That file's character data is not readable")

    schema = _schema_for(db, current_user.id, schema_id)
    if not schema:
        embedded = payload.get("schema")
        if not isinstance(embedded, dict) or not embedded:
            raise HTTPException(
                status_code=400,
                detail="That schema is not installed and the file does not carry one",
            )
        try:
            embedded = svc.check_document(embedded, what="sheet")
            validated = svc.validate_schema(embedded)
        except svc.DocumentError as exc:
            raise HTTPException(
                status_code=400, detail=f"The file's schema is not valid: {exc}"
            ) from exc
        except svc.SchemaError as exc:
            raise HTTPException(
                status_code=400, detail=f"The file's schema is not valid: {exc}"
            ) from exc
        # The character is stored against ``schema_id``, so a schema that calls
        # itself something else would leave it without a sheet.
        if validated["id"] != schema_id:
            raise HTTPException(
                status_code=400, detail="The file's schema is not the one its character uses"
            )
        schema = CharacterSchema(
            user_id=current_user.id,
            schema_id=validated["id"],
            name=validated["name"],
            system=str(embedded.get("system") or "")[:200],
            description=str(embedded.get("description") or ""),
            version=str(embedded.get("version") or "1.0.0")[:20],
            document=embedded,
        )
        db.add(schema)
        db.flush()

    document = _validated_document(schema)
    if data.import_entries:
        helpers.import_embedded_entries(
            db,
            payload,
            owner_id=current_user.id,
            schema_id=schema_id,
            document=document,
        )

    row = Character(
        user_id=current_user.id,
        schema_ref=schema_id,
        name=str(payload.get("name") or "")[:200],
        data=_coerce_all(document, submitted),
        status=helpers.character_status(payload.get("status")),
    )
    db.add(row)
    db.flush()
    # The pictures travel as data URLs and go through the same checks as an
    # upload: a real image, of an allowed type, within the size cap.
    portrait = importing.decode_portrait(payload.get("portrait"))
    if portrait:
        store_portrait(row, *portrait)
        row.portrait_crop = _portrait_crop(payload.get("portrait_crop"))
    char_images.import_images(row, document, payload.get("images"))
    db.commit()
    db.refresh(row)
    return _serialize_character(row, schema, detail=True, db=db, viewer_id=current_user.id)


def browse_sheets(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The community catalogue of character sheets.

    Any account may browse and install: a sheet lives in one user's account and
    changes nothing for anyone else, so there is no admin step — the same rule
    themes follow.
    """
    # Keyed by (schema id, source URL): two catalogues may each offer a sheet
    # with the same id, and only one of them is the copy actually installed.
    # A hand-written or pasted schema has no source, so it marks every
    # catalogue copy of that id as installed — which is right, since
    # installing any of them would replace it.
    try:
        listing = catalogue.fetch_catalogue(
            db,
            installed=_installed_sheets(db, current_user.id),
            show_sources=shows_sources(current_user),
        )
        return catalogue.mark_server_installed(listing, _installed_sheets(db, None))
    except catalogue.CatalogueError as exc:
        # Downloads switched off is a policy answer, not a failure.
        if not catalogue.downloads_enabled():
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _installed_sheets(db: Session, user_id: Optional[str]) -> catalogue.Installed:
    """The user's sheets as the catalogue matches them, with their versions.

    ``user_id`` None is the server-wide sheets. The version recorded at
    download wins over the document's own: it is the catalogue's number, and
    the catalogue's number is what it is compared to.
    """
    return {
        (row.schema_id, row.source_url or ""): row.source_version or row.version or ""
        for row in db.query(
            CharacterSchema.schema_id,
            CharacterSchema.source_url,
            CharacterSchema.source_version,
            CharacterSchema.version,
        )
        .filter(
            CharacterSchema.user_id == user_id
            if user_id is not None
            else CharacterSchema.user_id.is_(None)
        )
        .all()
    }


def list_sheet_updates(
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """The installed sheets their catalogue has a newer version of.

    A hint for the Characters page rather than a page of its own, so a
    catalogue that cannot be read - or downloads switched off - answers with
    no updates instead of an error.
    """
    try:
        listing = catalogue.fetch_catalogue(db, installed=_installed_sheets(db, current_user.id))
    except catalogue.CatalogueError:
        return {"updates": []}
    updates = catalogue.find_updates(listing)
    # An admin also looks after the sheets installed for everyone.
    if current_user.role == "admin":
        catalogue.mark_server_installed(listing, _installed_sheets(db, None))
        updates += catalogue.find_updates(listing, server_wide=True)
    return {"updates": updates}


def install_sheet(
    sheet_id: str,
    server_wide: bool = Query(False, description="Install for every account (admin)"),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Install one sheet from the catalogue into this user's account, or everyone's."""
    _require_admin_for(server_wide, current_user)
    try:
        listing = catalogue.fetch_catalogue(db)
    except catalogue.CatalogueError as exc:
        status = 403 if not catalogue.downloads_enabled() else 502
        raise HTTPException(status_code=status, detail=str(exc)) from exc

    # The namespaced id identifies one source's copy exactly. A bare id is
    # accepted too, for a link written before a second source was configured,
    # and resolves to the first source offering it.
    entry = next((row for row in listing["sheets"] if row["id"] == sheet_id), None)
    if not entry:
        entry = next((row for row in listing["sheets"] if row["raw_id"] == sheet_id), None)
    if not entry:
        raise HTTPException(status_code=404, detail="That sheet is not in the catalogue")

    try:
        document = catalogue.fetch_sheet(db, entry)
    except catalogue.CatalogueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _store_schema(
        db,
        None if server_wide else current_user.id,
        document,
        # The sheet's own id, not the namespaced one: provenance should say
        # what the sheet is called, and the URL beside it says where it came
        # from.
        source_id=entry["raw_id"],
        source_url=entry.get("index_url"),
        source_version=entry.get("version"),
    )

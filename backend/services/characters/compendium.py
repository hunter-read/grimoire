"""A library system's compendium: the rules content linked to it (issue #835).

A compendium belongs to a game system. What fills it is set explicitly on the
system, never inferred: the **content packs** linked to it, plus the
**rulesets** written for the sheets those packs and the system's linked
**character sheets** serve. Nothing here names a game - which types exist and
how an entry reads come from add-ons, the same way a sheet's catalog does:

1. the reader's sheet for the pack's ``schema_id`` (their own copy, else the
   server-wide one), which is what a character's references are shaped by;
2. the content types a pack declares in its own ``_meta.json``, which is how a
   pack carries reference material - conditions, rules, monsters - that no
   sheet picks from;
3. failing both, a read-only definition inferred from the entries themselves,
   so a pack installed before anyone has its sheet still reads as something.

A ruleset entry that is an unchanged copy of a linked pack's entry (a ruleset
the SRD was imported into) is shown once, as the pack's: two identical
Fireballs side by side say nothing.

Access follows the system. A reader who cannot see the system cannot see its
compendium, and ruleset content reaches only those who may read the ruleset
(``rulesets.readable_filter``).

An entry's page also lists the entries it refers to and those that refer to it -
a class its subclasses and features, a feature its class. Nothing declares
those links: ``compendium_links`` reads them out of the entries' own fields.
"""
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional, Sequence

from fastapi import HTTPException
from sqlalchemy.orm import Session

from ...models import (
    CharacterSchema,
    ContentEntry,
    ContentPack,
    GameSystem,
    Ruleset,
    RulesetEntry,
    SystemCharacterSheet,
    SystemContentPack,
    User,
)
from .. import access_control, json_fields
from . import catalog_query as query
from . import rulesets as rs
from .catalog_query import CatalogRow
from .compendium_credits import entry_credits
from .compendium_links import LinkIndex, id_fields, references
from .user_schemas import catalog_document

__all__ = [
    "Compendium",
    "CompendiumError",
    "readable_system",
    "linked_pack_ids",
    "linked_sheet_ids",
    "set_links",
    "load",
    "content_types",
    "browse",
    "find_entry",
    "related_entries",
    "search",
    "systems_with_packs",
]

#: Results one search returns, across every content type.
MAX_SEARCH_RESULTS = 50
#: Links one system may carry. A shelf with more packs than this is a mistake.
MAX_LINKS = 50
#: Entries sampled to infer a definition for a type nobody declares.
_INFER_SAMPLE = 50
#: JSON values one browse reads per entry before it reads whole entries instead.
_MAX_PROJECTED_KEYS = 64
_RULESET_ORIGIN = "ruleset:"


class CompendiumError(ValueError):
    """A link change could not be made; the message says why."""


@dataclass
class Compendium:
    """Everything one reader's view of one system's compendium is built from."""

    system: GameSystem
    user_id: str
    #: Linked pack ids in link order, including any no longer installed.
    pack_ids: list[str]
    #: The linked packs that are installed.
    packs: list[ContentPack]
    sheet_ids: list[str]
    #: Every schema id the content may be described by, packs' first.
    schema_ids: list[str]
    #: schema id -> its content type table, sheet and pack declarations merged.
    definitions: dict[str, dict] = field(default_factory=dict)

    @property
    def pack_rows(self) -> list[str]:
        return [pack.id for pack in self.packs]


# --- the system and its links -----------------------------------------------


def readable_system(db: Session, system_id: str, user: Any) -> GameSystem:
    """The system, or 404 when it is missing or hidden from ``user``.

    The same two checks the system page makes: access level, and explicit
    content for a user who has it switched off.
    """
    system = db.query(GameSystem).filter_by(id=system_id).first()
    account = access_control.load_user(db, user)
    if not system or not access_control.can_access_system(db, account, system):
        raise HTTPException(404, "System not found")
    if system.is_explicit and not _sees_explicit(account):
        raise HTTPException(404, "System not found")
    return system


def _sees_explicit(account: Optional[User]) -> bool:
    if account is None or account.allow_explicit is None:
        return True
    return bool(account.allow_explicit)


def linked_pack_ids(db: Session, system_id: str) -> list[str]:
    return [
        row.pack_id
        for row in db.query(SystemContentPack)
        .filter_by(game_system_id=system_id)
        .order_by(SystemContentPack.created_at, SystemContentPack.pack_id)
        .all()
    ]


def linked_sheet_ids(db: Session, system_id: str) -> list[str]:
    return [
        row.schema_id
        for row in db.query(SystemCharacterSheet)
        .filter_by(game_system_id=system_id)
        .order_by(SystemCharacterSheet.created_at, SystemCharacterSheet.schema_id)
        .all()
    ]


def set_links(
    db: Session,
    system: GameSystem,
    user_id: str,
    *,
    pack_ids: Optional[Sequence[str]] = None,
    sheet_ids: Optional[Sequence[str]] = None,
) -> None:
    """Replace a system's linked packs and/or sheets. ``None`` leaves one alone.

    A new link must name something that exists: an installed pack, or a sheet
    the editor can use (their own or a server-wide one). A link already in
    place is kept even when what it names has since been uninstalled, so saving
    the form after removing the SRD does not fail on the SRD's old link - it is
    a soft reference, and reinstalling brings the compendium back.
    """
    if pack_ids is not None:
        wanted = _clean_ids(pack_ids, "content packs")
        existing = set(linked_pack_ids(db, system.id))
        installed = {
            row[0]
            for row in db.query(ContentPack.pack_id).filter(ContentPack.pack_id.in_(wanted)).all()
        }
        unknown = [pid for pid in wanted if pid not in installed and pid not in existing]
        if unknown:
            raise CompendiumError(f"Not an installed content pack: {', '.join(unknown)}")
        db.query(SystemContentPack).filter_by(game_system_id=system.id).delete(
            synchronize_session=False
        )
        for pid in wanted:
            db.add(SystemContentPack(game_system_id=system.id, pack_id=pid))

    if sheet_ids is not None:
        wanted = _clean_ids(sheet_ids, "character sheets")
        existing = set(linked_sheet_ids(db, system.id))
        usable = {
            row[0]
            for row in db.query(CharacterSchema.schema_id)
            .filter(CharacterSchema.schema_id.in_(wanted))
            .filter((CharacterSchema.user_id == user_id) | CharacterSchema.user_id.is_(None))
            .all()
        }
        unknown = [sid for sid in wanted if sid not in usable and sid not in existing]
        if unknown:
            raise CompendiumError(f"Not a character sheet you have: {', '.join(unknown)}")
        db.query(SystemCharacterSheet).filter_by(game_system_id=system.id).delete(
            synchronize_session=False
        )
        for sid in wanted:
            db.add(SystemCharacterSheet(game_system_id=system.id, schema_id=sid))
    db.flush()


def _clean_ids(values: Sequence[str], what: str) -> list[str]:
    cleaned = list(dict.fromkeys(str(value).strip() for value in values if str(value).strip()))
    if len(cleaned) > MAX_LINKS:
        raise CompendiumError(f"A system can link at most {MAX_LINKS} {what}")
    too_long = [value for value in cleaned if len(value) > 100]
    if too_long:
        raise CompendiumError(f"Not a valid id: {too_long[0][:40]}")
    return cleaned


def systems_with_packs(db: Session) -> dict[str, list[str]]:
    """system id -> its linked pack ids, for every system that has any."""
    linked: dict[str, list[str]] = {}
    for row in db.query(SystemContentPack).order_by(SystemContentPack.created_at).all():
        linked.setdefault(row.game_system_id, []).append(row.pack_id)
    return linked


# --- building one reader's compendium ---------------------------------------


def load(db: Session, system: GameSystem, user_id: str) -> Compendium:
    """Gather the packs, sheets and type definitions behind a system's compendium."""
    pack_ids = linked_pack_ids(db, system.id)
    installed = {
        pack.pack_id: pack
        for pack in db.query(ContentPack).filter(ContentPack.pack_id.in_(pack_ids)).all()
    } if pack_ids else {}
    packs = [installed[pid] for pid in pack_ids if pid in installed]
    sheet_ids = linked_sheet_ids(db, system.id)
    schema_ids = list(dict.fromkeys([pack.schema_id for pack in packs] + sheet_ids))

    definitions: dict[str, dict] = {}
    for schema_id in schema_ids:
        document = catalog_document(db, user_id, schema_id)
        definitions[schema_id] = dict((document or {}).get("content_types") or {})

    return Compendium(
        system=system,
        user_id=user_id,
        pack_ids=pack_ids,
        packs=packs,
        sheet_ids=sheet_ids,
        schema_ids=schema_ids,
        definitions=definitions,
    )


def _pack_rows(
    db: Session, comp: Compendium, content_type: Optional[str] = None,
    row_ids: Optional[Iterable[str]] = None,
    *,
    entry_id: Optional[str] = None,
    packs: Optional[Sequence[ContentPack]] = None,
) -> list[CatalogRow]:
    """Linked pack entries, whole. ``packs`` narrows to some of the linked packs."""
    packs = comp.packs if packs is None else packs
    if not packs:
        return []
    origin = {pack.id: pack.pack_id for pack in comp.packs}
    q = db.query(ContentEntry).filter(ContentEntry.pack_id.in_([pack.id for pack in packs]))
    if content_type:
        q = q.filter(ContentEntry.content_type == content_type)
    if entry_id is not None:
        q = q.filter(ContentEntry.entry_id == entry_id)
    if row_ids is not None:
        wanted = list(row_ids)
        if not wanted:
            return []
        q = q.filter(ContentEntry.id.in_(wanted))
    return [
        CatalogRow(
            id=row.id,
            entry_id=row.entry_id,
            source=row.source,
            name=row.name,
            data=row.data if isinstance(row.data, dict) else {},
            content_type=row.content_type,
            schema_id=row.schema_id,
            origin=origin.get(row.pack_id, ""),
        )
        for row in q.all()
    ]


def _ruleset_rows(
    db: Session,
    comp: Compendium,
    content_type: Optional[str] = None,
    *,
    entry_id: Optional[str] = None,
    ruleset_id: Optional[str] = None,
) -> list[CatalogRow]:
    """Readable ruleset entries for the compendium's schemas, minus pack copies."""
    if not comp.schema_ids:
        return []
    q = (
        db.query(RulesetEntry, Ruleset)
        .join(Ruleset, Ruleset.id == RulesetEntry.ruleset_id)
        .filter(RulesetEntry.schema_id.in_(comp.schema_ids))
        .filter(rs.readable_filter(db, comp.user_id))
    )
    if content_type:
        q = q.filter(RulesetEntry.content_type == content_type)
    if entry_id is not None:
        q = q.filter(RulesetEntry.entry_id == entry_id)
    if ruleset_id is not None:
        q = q.filter(Ruleset.id == ruleset_id)
    pairs = [(entry, ruleset) for entry, ruleset in q.all()]
    copies = _pack_copies(db, comp, pairs)
    return [
        CatalogRow(
            id=entry.id,
            entry_id=entry.entry_id,
            source="ruleset",
            name=entry.name,
            data=entry.data if isinstance(entry.data, dict) else {},
            content_type=entry.content_type,
            ruleset=True,
            owner_name=ruleset.name,
            row_id=entry.id,
            ruleset_id=ruleset.id,
            ruleset_name=ruleset.name,
            schema_id=entry.schema_id,
            origin=f"{_RULESET_ORIGIN}{ruleset.id}",
        )
        for entry, ruleset in pairs
        if entry.id not in copies
    ]


def _pack_copies(
    db: Session, comp: Compendium, pairs: list[tuple[RulesetEntry, Ruleset]]
) -> set[str]:
    """Ruleset entry ids that are unchanged copies of a linked pack's entry."""
    linked = {pack.pack_id: pack.id for pack in comp.packs}
    candidates = [
        entry for entry, ruleset in pairs if ruleset.source_pack_id in linked
    ]
    if not candidates:
        return set()
    originals: dict[tuple[str, str, str], Any] = {}
    for row in (
        db.query(ContentEntry)
        .filter(ContentEntry.pack_id.in_(list(linked.values())))
        .filter(ContentEntry.entry_id.in_({entry.entry_id for entry in candidates}))
        .all()
    ):
        originals[(row.pack_id, row.content_type, row.entry_id)] = row.data
    rulesets = {ruleset.id: ruleset for _entry, ruleset in pairs}
    copies = set()
    for entry in candidates:
        pack_row = linked[rulesets[entry.ruleset_id].source_pack_id or ""]
        original = originals.get((pack_row, entry.content_type, entry.entry_id))
        if original is not None and _same_data(original, entry.data):
            copies.add(entry.id)
    return copies


def _same_data(a: Any, b: Any) -> bool:
    """Equal entry data. An import fills declared defaults, so absent == empty."""
    left = a if isinstance(a, dict) else {}
    right = b if isinstance(b, dict) else {}
    for key in set(left) | set(right):
        if key.startswith("_"):
            continue
        if (left.get(key) in (None, "", [], 0, False)) and (right.get(key) in (None, "", [], 0, False)):
            continue
        if left.get(key) != right.get(key):
            return False
    return True


def _browse_pack_rows(
    db: Session, comp: Compendium, content_type: str, keys: Sequence[str]
) -> tuple[list[CatalogRow], bool]:
    """Every linked pack entry of one type, and whether each carries its whole data.

    A browse sorts, filters and counts facets over the whole type but shows one
    page of it, so the rows here carry only the values ``keys`` names - read out
    of the JSON by the database - and :func:`_whole` reads the page's entries in
    full. A key that cannot be read that way, or more of them than is sensible,
    falls back to reading every entry whole.
    """
    if not comp.packs:
        return [], True
    if not _projectable(keys):
        return _pack_rows(db, comp, content_type), True
    origin = {pack.id: pack.pack_id for pack in comp.packs}
    columns, decode = json_fields.select_keys(db, ContentEntry.data, keys)
    q = (
        db.query(
            ContentEntry.id,
            ContentEntry.pack_id,
            ContentEntry.entry_id,
            ContentEntry.source,
            ContentEntry.name,
            ContentEntry.schema_id,
            *columns,
        )
        .filter(ContentEntry.pack_id.in_(comp.pack_rows))
        .filter(ContentEntry.content_type == content_type)
    )
    return [
        CatalogRow(
            id=row[0],
            entry_id=row[2],
            source=row[3],
            name=row[4],
            data=decode(row[6:]),
            content_type=content_type,
            schema_id=row[5],
            origin=origin.get(row[1], ""),
        )
        for row in q.all()
    ], False


def _projectable(keys: Sequence[str]) -> bool:
    return len(keys) <= _MAX_PROJECTED_KEYS and all(json_fields.can_select(key) for key in keys)


def _whole(
    db: Session,
    comp: Compendium,
    content_type: str,
    rows: Sequence[CatalogRow],
    loaded: dict[str, CatalogRow],
) -> list[CatalogRow]:
    """``rows`` in the same order, each pack entry read in full.

    ``loaded`` holds the whole rows read so far, so an entry is read once.
    Ruleset rows are always whole already.
    """
    missing = [row.id for row in rows if not row.ruleset and row.id not in loaded]
    if missing:
        for full in _pack_rows(db, comp, content_type, row_ids=missing):
            loaded[full.id] = full
    return [row if row.ruleset else loaded.get(row.id, row) for row in rows]


def _entry_rows(
    db: Session, comp: Compendium, content_type: str, entry_id: str, origin: Optional[str]
) -> list[CatalogRow]:
    """The entries of one type with one id, from where ``origin`` allows."""
    packs = [pack for pack in comp.packs if not origin or pack.pack_id == origin]
    rows = _pack_rows(db, comp, content_type, entry_id=entry_id, packs=packs)
    if not origin:
        rows += _ruleset_rows(db, comp, content_type, entry_id=entry_id)
    elif origin.startswith(_RULESET_ORIGIN):
        rows += _ruleset_rows(
            db, comp, content_type, entry_id=entry_id,
            ruleset_id=origin[len(_RULESET_ORIGIN):],
        )
    return rows


# --- type definitions --------------------------------------------------------


def definition_for(comp: Compendium, schema_id: str, content_type: str) -> Optional[dict]:
    """The declared definition of a type under one schema, if anyone declares it."""
    definition = comp.definitions.get(schema_id, {}).get(content_type)
    return definition if isinstance(definition, dict) else None


def _primary_definition(
    comp: Compendium, content_type: str, rows: Sequence[CatalogRow]
) -> dict:
    """The definition a type's list is built from: the first schema declaring it.

    Two packs may describe ``spell`` differently (a 2014 and a 2024 sheet on one
    shelf). The list's filters and sort follow the first; each entry still
    renders with its own schema's definition.
    """
    return _declared_definition(comp, content_type) or _inferred_definition(content_type, rows)


def _declared_definition(comp: Compendium, content_type: str) -> Optional[dict]:
    """The first schema's declaration of a type, if any schema declares it."""
    for schema_id in comp.schema_ids:
        definition = definition_for(comp, schema_id, content_type)
        if definition:
            return definition
    return None


def _row_definition(comp: Compendium, row: CatalogRow, fallback: dict) -> dict:
    return definition_for(comp, row.schema_id, row.content_type) or fallback


def _inferred_definition(content_type: str, rows: Sequence[CatalogRow]) -> dict:
    """A read-only definition for a type no sheet or pack declares.

    Built from the keys a sample of entries carries, so the entry still shows
    every value it has. Lists are shown as text; long or multi-line strings as
    a text area.
    """
    fields: dict[str, dict] = {}
    for row in list(rows)[:_INFER_SAMPLE]:
        for key, value in (row.data or {}).items():
            if key.startswith("_") or key in fields or not isinstance(key, str):
                continue
            fields[key] = {"type": _inferred_type(value), "label": _label(key)}
    identity = "name" if "name" in fields else ""
    if not identity:
        fields = {"name": {"type": "text", "label": "Name"}, **fields}
        identity = "name"
    return {
        "label": _label(content_type),
        "label_plural": "",
        "identity_field": identity,
        "fields": fields,
        "search_fields": [],
        "filter_fields": [],
        "sort_default": [],
        "inferred": True,
    }


def _inferred_type(value: Any) -> str:
    if isinstance(value, bool):
        return "checkbox"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str) and (len(value) > 120 or "\n" in value):
        return "textarea"
    return "text"


def _label(name: str) -> str:
    words = name.replace("_", " ").replace("-", " ").strip()
    return words[:1].upper() + words[1:] if words else name


def _summary(name: str, definition: dict, count: int) -> dict:
    return {
        "name": name,
        "label": definition.get("label") or _label(name),
        "label_plural": definition.get("label_plural", ""),
        "icon": definition.get("icon", ""),
        "identity_field": definition.get("identity_field", "name"),
        "sort_default": definition.get("sort_default", []),
        "search_fields": definition.get("search_fields", []),
        "filter_fields": definition.get("filter_fields", []),
        "filter_depends": definition.get("filter_depends", {}),
        "compact_display": definition.get("compact_display", ""),
        "fields": definition.get("fields", {}),
        "entry_count": count,
    }


def _serialize(comp: Compendium, row: CatalogRow, fallback: dict) -> dict:
    definition = _row_definition(comp, row, fallback)
    payload = query.serialize_entry(row, definition)
    payload["schema_id"] = row.schema_id
    payload["origin"] = row.origin
    return payload


# --- reading it -------------------------------------------------------------


def content_types(db: Session, comp: Compendium) -> list[dict]:
    """Each content type with entries in this compendium, with its count."""
    counts: dict[str, int] = {}
    if comp.packs:
        for (name,) in (
            db.query(ContentEntry.content_type)
            .filter(ContentEntry.pack_id.in_(comp.pack_rows))
            .all()
        ):
            counts[name] = counts.get(name, 0) + 1
    ruleset_rows = _ruleset_rows(db, comp)
    for row in ruleset_rows:
        counts[row.content_type] = counts.get(row.content_type, 0) + 1

    summaries = []
    for name, count in counts.items():
        sample: list[CatalogRow] = []
        if not any(definition_for(comp, sid, name) for sid in comp.schema_ids):
            sample = _sample_rows(db, comp, name) or [
                row for row in ruleset_rows if row.content_type == name
            ]
        summaries.append(_summary(name, _primary_definition(comp, name, sample), count))
    return sorted(
        summaries, key=lambda item: str(item["label_plural"] or item["label"]).lower()
    )


def _sample_rows(db: Session, comp: Compendium, content_type: str) -> list[CatalogRow]:
    if not comp.packs:
        return []
    ids = [
        row[0]
        for row in db.query(ContentEntry.id)
        .filter(ContentEntry.pack_id.in_(comp.pack_rows))
        .filter(ContentEntry.content_type == content_type)
        .limit(_INFER_SAMPLE)
        .all()
    ]
    return _pack_rows(db, comp, content_type, row_ids=ids)


def browse(
    db: Session,
    comp: Compendium,
    content_type: str,
    *,
    search: str = "",
    sort: str = "",
    filters: Optional[dict[str, str]] = None,
    page: int = 1,
    page_size: int = query.DEFAULT_PAGE_SIZE,
) -> dict:
    """One content type: search, filter, sort, paginate - the sheet browser's rules.

    Facets, filters and the sort need every entry of the type, but only the few
    values they name: those are all that is read for each entry, and only the
    page's entries are read whole.
    """
    filters = filters or {}
    declared = _declared_definition(comp, content_type)
    # An inferred definition has no filters or sort of its own.
    shape = declared or {}
    fields = shape.get("filter_fields", []) or []
    depends = shape.get("filter_depends", {}) or {}
    sort_fields = (
        [name.strip() for name in sort.split(",") if name.strip()]
        if sort
        else shape.get("sort_default", []) or []
    )
    keys = list(dict.fromkeys([
        *fields, *depends, *depends.values(), *filters,
        *([] if search.strip() else sort_fields),
    ]))

    pack_rows, whole = _browse_pack_rows(db, comp, content_type, keys)
    rows = pack_rows + _ruleset_rows(db, comp, content_type)
    loaded: dict[str, CatalogRow] = {}
    if declared:
        definition = declared
    else:
        sample = rows[:_INFER_SAMPLE]
        definition = _inferred_definition(
            content_type, sample if whole else _whole(db, comp, content_type, sample, loaded)
        )

    facets = query.narrowed_facets(rows, fields, filters, depends)
    without_parent = query.unparented_values(rows, depends)
    if filters:
        rows = [row for row in rows if query.matches_filters(row.data or {}, filters)]

    if search.strip():
        ranked = query.search_pack_entry_ids(
            db, comp.pack_rows, search, content_type=content_type
        )
        order = {row_id: index for index, row_id in enumerate(ranked)}
        rows = [
            row
            for row in rows
            if row.id in order
            or (row.ruleset and query.matches_text(row, search, definition))
        ]
        rows.sort(key=lambda row: (order.get(row.id, len(order)), query.tie_break(row)))
    else:
        rows = query.sort_entries(rows, sort_fields)

    total = len(rows)
    size = max(1, min(page_size, query.MAX_PAGE_SIZE))
    current = max(1, page)
    window = rows[(current - 1) * size : current * size]
    if not whole:
        window = _whole(db, comp, content_type, window, loaded)
    return {
        "content_type": _summary(content_type, definition, total),
        "entries": [_serialize(comp, row, definition) for row in window],
        "total": total,
        "page": current,
        "page_size": size,
        "filters_available": facets,
        "filters_without_parent": without_parent,
    }


def find_entry(
    db: Session,
    comp: Compendium,
    content_type: str,
    entry_id: str,
    origin: Optional[str] = None,
) -> Optional[dict]:
    """One entry in full, with its credits and the definition it renders by.

    ``origin`` (a pack id, or ``ruleset:<id>``) picks between two entries with
    the same id; without it, a linked pack's entry wins, in link order.
    """
    row = _find_row(db, comp, content_type, entry_id, origin)
    if row is None:
        return None
    fallback = _primary_definition(comp, content_type, [row])
    payload = _serialize(comp, row, fallback)
    definition = _row_definition(comp, row, fallback)
    payload["type_definition"] = _summary(content_type, definition, 0)
    payload["credits"] = entry_credits(db, row)
    # By the declared types, which are loaded already: opening an entry reads no
    # other. A type nobody declares shows its ids, like every other raw value.
    payload["id_fields"] = id_fields(
        definition.get("fields") or {}, comp.definitions.get(row.schema_id, {})
    )
    return payload


def _find_row(
    db: Session, comp: Compendium, content_type: str, entry_id: str, origin: Optional[str]
) -> Optional[CatalogRow]:
    rows = _entry_rows(db, comp, content_type, entry_id, origin)
    rank = {pid: index for index, pid in enumerate(comp.pack_ids)}
    rows.sort(key=lambda row: (row.ruleset, rank.get(row.origin, len(rank))))
    return rows[0] if rows else None


def related_entries(
    db: Session,
    comp: Compendium,
    content_type: str,
    entry_id: str,
    origin: Optional[str] = None,
) -> Optional[dict]:
    """The entries one entry refers to and those that refer to it, by content type.

    ``None`` when there is no such entry; ``origin`` picks between two that share
    an id, as in :func:`find_entry`. ``fields`` gives the entry's own fields that
    name other entries and the types each may name, so a page can make a link of
    the name where it is read; one holding ids is not for reading (`id_fields`).

    The smallest group comes first, so a class opens with its subclasses rather
    than burying them under a hundred spells; of two the same size, the one it
    refers to itself. A link in both directions is listed once.

    Following a name means knowing every entry's name, so this reads those for
    the whole compendium, then only the few fields that could refer to this
    entry's type, and whole entries only for what it lists.
    """
    row = _find_row(db, comp, content_type, entry_id, origin)
    if row is None:
        return None
    ruleset_rows = _ruleset_rows(db, comp)
    index_rows = _pack_index(db, comp) + ruleset_rows
    present = list(dict.fromkeys(item.content_type for item in index_rows))
    refs = references({name: _all_fields(db, comp, name, ruleset_rows) for name in present})
    index = LinkIndex(index_rows, comp.pack_ids)

    linked = {item.id: item for item in index.follow(row, refs.get(row.content_type, []))}
    for name in sorted(present):
        relevant = [ref for ref in refs[name] if row.content_type in ref.targets]
        if not relevant:
            continue
        sources, _whole_rows = _browse_pack_rows(db, comp, name, [ref.key for ref in relevant])
        sources += [item for item in ruleset_rows if item.content_type == name]
        for source in sources:
            if source.id != row.id and any(
                target.id == row.id for target in index.follow(source, relevant)
            ):
                linked.setdefault(source.id, source)

    groups: dict[str, list[CatalogRow]] = {}
    for item in linked.values():
        groups.setdefault(item.content_type, []).append(item)
    by_size = sorted(groups.items(), key=lambda group: len(group[1]))
    return {
        "groups": [_related_group(db, comp, name, items) for name, items in by_size],
        "fields": {
            ref.key: list(ref.targets)
            for ref in refs.get(row.content_type, [])
            if not ref.by_id and (row.data or {}).get(ref.key)
        },
    }


def _related_group(
    db: Session, comp: Compendium, content_type: str, rows: Sequence[CatalogRow]
) -> dict:
    rows = _whole(db, comp, content_type, rows, {})
    definition = _primary_definition(comp, content_type, rows)
    return {
        "content_type": content_type,
        "label": definition.get("label") or _label(content_type),
        "label_plural": definition.get("label_plural", ""),
        "entries": [
            _serialize(comp, item, definition)
            for item in query.sort_entries(rows, definition.get("sort_default", []) or [])
        ],
    }


def _pack_index(db: Session, comp: Compendium) -> list[CatalogRow]:
    """Every linked pack entry by id and name alone, without its data."""
    if not comp.packs:
        return []
    origin = {pack.id: pack.pack_id for pack in comp.packs}
    return [
        CatalogRow(
            id=item.id,
            entry_id=item.entry_id,
            source=item.source,
            name=item.name,
            data={},
            content_type=item.content_type,
            schema_id=item.schema_id,
            origin=origin.get(item.pack_id, ""),
        )
        for item in db.query(
            ContentEntry.id,
            ContentEntry.pack_id,
            ContentEntry.entry_id,
            ContentEntry.source,
            ContentEntry.name,
            ContentEntry.content_type,
            ContentEntry.schema_id,
        )
        .filter(ContentEntry.pack_id.in_(comp.pack_rows))
        .order_by(ContentEntry.id)
        .all()
    ]


def _all_fields(
    db: Session, comp: Compendium, content_type: str, ruleset_rows: Sequence[CatalogRow]
) -> dict[str, Any]:
    """A type's fields under every schema that declares it, else its entries' keys.

    Every entry's keys, not the sample an inferred definition is made from: a
    field only some entries carry can still be the one that links them.
    """
    fields: dict[str, Any] = {}
    for schema_id in comp.schema_ids:
        for key, value in ((definition_for(comp, schema_id, content_type) or {})
                           .get("fields") or {}).items():
            fields.setdefault(key, value)
    if fields:
        return fields
    keys = [key for item in ruleset_rows if item.content_type == content_type for key in item.data]
    if comp.packs:
        keys += json_fields.distinct_keys(
            db,
            ContentEntry.data,
            ContentEntry.pack_id.in_(comp.pack_rows),
            ContentEntry.content_type == content_type,
        )
    return {key: {} for key in keys}


def search(
    db: Session,
    comps: Sequence[Compendium],
    text: str,
    *,
    content_type: Optional[str] = None,
    limit: int = MAX_SEARCH_RESULTS,
) -> list[dict]:
    """Entries matching a search across one or more compendiums, best first.

    Each result names every given system it appears in, so an SRD linked to two
    shelves is one result rather than two. Pack entries are ranked by the full
    text index; ruleset entries are matched on their name and searchable
    fields and follow them.
    """
    if not text.strip() or not comps:
        return []
    limit = max(1, min(limit, MAX_SEARCH_RESULTS))

    # Every pack row across the compendiums, and which systems each reaches.
    by_pack: dict[str, list[Compendium]] = {}
    for comp in comps:
        for pack in comp.packs:
            by_pack.setdefault(pack.id, []).append(comp)

    results: list[dict] = []
    ranked = query.search_pack_entry_ids(
        db, list(by_pack), text, content_type=content_type, limit=limit
    )
    if ranked:
        rows = {
            row.id: row
            for row in db.query(ContentEntry).filter(ContentEntry.id.in_(ranked)).all()
        }
        for row_id in ranked:
            row = rows.get(row_id)
            if row is None:
                continue
            owners = by_pack.get(row.pack_id, [])
            if not owners:
                continue
            first = owners[0]
            origin = next((p.pack_id for p in first.packs if p.id == row.pack_id), "")
            catalog_row = CatalogRow(
                id=row.id,
                entry_id=row.entry_id,
                source=row.source,
                name=row.name,
                data=row.data if isinstance(row.data, dict) else {},
                content_type=row.content_type,
                schema_id=row.schema_id,
                origin=origin,
            )
            results.append(_search_result(first, catalog_row, owners))

    seen = {(item["content_type"], item["entry_id"], item["origin"]) for item in results}
    for comp in comps:
        if len(results) >= limit:
            break
        for hit in _ruleset_rows(db, comp, content_type):
            key = (hit.content_type, hit.entry_id, hit.origin)
            if key in seen:
                continue
            definition = _row_definition(comp, hit, {})
            if query.matches_text(hit, text, definition):
                seen.add(key)
                owners = [
                    other for other in comps if hit.schema_id in other.schema_ids
                ]
                results.append(_search_result(comp, hit, owners or [comp]))
                if len(results) >= limit:
                    break
    return results[:limit]


def _search_result(comp: Compendium, row: CatalogRow, owners: Sequence[Compendium]) -> dict:
    definition = _row_definition(comp, row, _inferred_definition(row.content_type, [row]))
    payload = _serialize(comp, row, definition)
    payload["type_label"] = definition.get("label") or _label(row.content_type)
    payload["systems"] = [
        {"id": owner.system.id, "name": owner.system.name} for owner in owners
    ]
    return payload

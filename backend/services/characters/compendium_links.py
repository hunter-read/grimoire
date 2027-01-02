"""Which compendium entries refer to which, read out of the entries themselves.

A pack never declares a link. It already says who belongs with whom in its
ordinary fields: a class lists its ``feature_ids``, a subclass names its
``class``, a spell the ``classes`` that learn it. This works out what each field
refers to from its **name** and the content types the compendium holds, so no
pack or sheet has to change and no game is named here:

* ``<type>_id`` / ``<type>_ids`` hold entry ids of that type;
* a field called after a type (``class``, ``classes``, ``feature_names``,
  ``signature_skills``) holds names of that type's entries. A field that only
  starts with one does not count: a monster's ``condition_immunities`` are the
  conditions it does *not* get, and ``ancestry_points`` names nothing;
* ``origin``, ``traits`` and ``prerequisite(s)``, which packs use for "comes
  from", "tagged with" and "needs", may name entries of several types, and are
  matched against the few that make sense, in order.

A name has to match an entry's whole name. One that matches nothing, or several
entries of the same pack, makes no link: a missing link is better than a wrong
one, and the entry it should have named usually refers back anyway.
"""
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Optional, Sequence

from .catalog_query import CatalogRow

__all__ = ["LinkIndex", "Reference", "id_fields", "references"]

#: Content type name -> its fields, by name.
TypeFields = Mapping[str, Mapping[str, Any]]

_SEPARATORS = re.compile(r"[,;\n]")
#: The longest text read as a name, or as a list of them. An entry's name holds
#: 500 characters; anything longer is prose.
_MAX_NAME = 500
_MAX_LIST = 10_000
#: The most names one field of one entry is looked up under.
_MAX_LOOKUPS = 2_000
_ORIGIN_FIELD = "origin"
_TAG_FIELDS = ("traits",)
_PREREQUISITE_FIELDS = ("prerequisite", "prerequisites")


@dataclass(frozen=True)
class Reference:
    """One field that refers to other entries, and what it may refer to."""

    key: str
    #: The types it may name, tried in order: the first with a match is meant.
    targets: tuple[str, ...]
    by_id: bool = False
    #: Reads "Parent (Part)" as naming the parent, the part, or both.
    qualified: bool = False


def _type_names(name: str) -> set[str]:
    """A type's name and its plural: ``class`` and ``classes``."""
    names = {name, f"{name}s"}
    if name.endswith(("s", "x", "ch", "sh")):
        names.add(f"{name}es")
    if name.endswith("y"):
        names.add(f"{name[:-1]}ies")
    return names


def _named_type(key: str, types: Iterable[str]) -> Optional[tuple[str, bool]]:
    """The type a field's name refers to, and whether it holds ids."""
    # Longest first, so ``magic_item_ids`` is a magic item's, not an item's.
    by_length = sorted(types, key=lambda name: (-len(name), name))
    for name in by_length:
        names = _type_names(name)
        if key in {f"{n}{suffix}" for n in names for suffix in ("_id", "_ids")}:
            return name, True
        if key in names or key in {f"{n}{suffix}" for n in names for suffix in ("_name", "_names")}:
            return name, False
    # A qualified list, like ``signature_skills``. Only a plural one: an
    # ``armor_class`` is not a class.
    for name in by_length:
        if any(key.endswith(f"_{plural}") for plural in _type_names(name) - {name}):
            return name, False
    return None


def references(types: TypeFields) -> dict[str, list[Reference]]:
    """Each type's fields that refer to other entries, those holding ids first."""
    found: dict[str, list[Reference]] = {name: [] for name in types}
    # What is picked out by id is a part (a feature, a trait, a feat). What holds
    # parts, is named by another type's field or sits under such a type is a
    # group (a class, a subclass, an ancestry): something to come from.
    parts: set[str] = set()
    groups: set[str] = set()
    for name, fields in types.items():
        for key, definition in fields.items():
            match = _named_type(key, types)
            if match is None:
                continue
            target, by_id = match
            if by_id:
                parts.add(target)
                groups.add(name)
            elif _is_prose(definition):
                continue
            elif key == target:
                groups.update((name, target))
            found[name].append(Reference(key, (target,), by_id=by_id))
    groups -= parts

    for name, fields in types.items():
        for key, definition in fields.items():
            if _named_type(key, types) or _is_prose(definition):
                continue
            own = [name] if name not in groups else []
            if key == _ORIGIN_FIELD:
                # Last its own kind: a fighting style comes from the feature
                # called Fighting Style, but a feature of the Champion subclass
                # is not from a feature that happens to share the name.
                targets = sorted(groups) + own
            elif key in _TAG_FIELDS:
                targets = sorted(groups)
            elif key in _PREREQUISITE_FIELDS:
                targets = [name, *sorted((groups | parts) - {name})]
            else:
                continue
            if targets:
                found[name].append(
                    Reference(key, tuple(targets), qualified=key == _ORIGIN_FIELD)
                )
        found[name].sort(key=lambda ref: not ref.by_id)
    return found


def id_fields(fields: Iterable[str], types: Iterable[str]) -> list[str]:
    """The fields that hold ids of ``types``' entries: for linking, not reading."""
    names = list(types)
    matches = ((key, _named_type(key, names)) for key in fields)
    return [key for key, match in matches if match and match[1]]


def _is_prose(definition: Any) -> bool:
    return isinstance(definition, dict) and definition.get("type") == "textarea"


def _fold(name: str) -> str:
    return " ".join(name.split()).casefold()


def _items(value: Any) -> list[str]:
    """The texts a field holds, whether it holds one or a list of them."""
    texts = value if isinstance(value, list) else [value]
    return [text.strip() for text in texts if isinstance(text, str) and text.strip()]


def _parent_and_part(text: str) -> Optional[tuple[str, str]]:
    """``"Fury (Berserker)"`` as a parent and the part of it that is meant."""
    if not text.endswith(")"):
        return None
    parent, bracket, part = text[:-1].partition("(")
    parent = parent.rstrip()
    if not (bracket and parent and part) or any(c in parent + part for c in "()"):
        return None
    return parent, part


class LinkIndex:
    """A compendium's entries by id and by name, to follow references through.

    ``pack_order`` ranks the linked packs. Entries are only ever matched within
    one sheet's content, so a 2014 subclass is never put under a 2024 class that
    a system links alongside it.
    """

    def __init__(self, rows: Iterable[CatalogRow], pack_order: Sequence[str]) -> None:
        self._rank = {origin: index for index, origin in enumerate(pack_order)}
        self._by_id: dict[tuple[str, str, str], list[CatalogRow]] = {}
        self._by_name: dict[tuple[str, str, str], list[CatalogRow]] = {}
        for row in rows:
            scope = (row.schema_id, row.content_type)
            self._by_id.setdefault((*scope, row.entry_id), []).append(row)
            self._by_name.setdefault((*scope, _fold(row.name)), []).append(row)

    def follow(self, source: CatalogRow, refs: Sequence[Reference]) -> list[CatalogRow]:
        """The entries ``source`` refers to, in the order it names them."""
        found: dict[str, CatalogRow] = {}
        by_id: set[str] = set()
        for ref in refs:
            # Ids say exactly which entries are meant; the names beside them are
            # for reading, and may be shared with an unrelated entry.
            if not ref.by_id and by_id.issuperset(ref.targets):
                continue
            for row in self._resolve(source, ref):
                if ref.by_id:
                    by_id.add(row.content_type)
                if row.id != source.id:
                    found.setdefault(row.id, row)
        return list(found.values())

    def _resolve(self, source: CatalogRow, ref: Reference) -> list[CatalogRow]:
        rows: list[CatalogRow] = []
        lookups = 0
        for item in _items((source.data or {}).get(ref.key)):
            if lookups >= _MAX_LOOKUPS:
                break
            if len(item) > _MAX_LIST:
                continue
            lookups += 1
            whole = self._match(source, ref, item)
            if whole:
                rows += whole
                continue
            parts = [part.strip() for part in _SEPARATORS.split(item) if part.strip()]
            parts = parts[: _MAX_LOOKUPS - lookups]
            lookups += len(parts)
            for part in parts:
                rows += self._match(source, ref, part) or self._qualified(source, ref, part)
        return rows

    def _qualified(self, source: CatalogRow, ref: Reference, text: str) -> list[CatalogRow]:
        names = _parent_and_part(text) if ref.qualified and len(text) <= _MAX_NAME else None
        return [row for name in names or () for row in self._match(source, ref, name)]

    def _match(self, source: CatalogRow, ref: Reference, text: str) -> list[CatalogRow]:
        if len(text) > _MAX_NAME:
            return []
        table = self._by_id if ref.by_id else self._by_name
        value = text if ref.by_id else _fold(text)
        for target in ref.targets:
            rows = self._pick(source, table.get((source.schema_id, target, value), []))
            if rows:
                return rows
        return []

    def _pick(self, source: CatalogRow, rows: Sequence[CatalogRow]) -> list[CatalogRow]:
        """Which of the entries sharing an id or a name are meant.

        One pack's - its own, else the first linked - and every ruleset's house
        version beside it, as the compendium lists both. None from a pack or a
        ruleset where several entries share the name.
        """
        by_origin: dict[str, list[CatalogRow]] = {}
        for row in rows:
            by_origin.setdefault(row.origin, []).append(row)
        packs = [origin for origin, found in by_origin.items() if not found[0].ruleset]
        packs.sort(key=lambda origin: (
            origin != source.origin, self._rank.get(origin, len(self._rank))
        ))
        origins = packs[:1] + [o for o, found in by_origin.items() if found[0].ruleset]
        return [by_origin[origin][0] for origin in origins if len(by_origin[origin]) == 1]

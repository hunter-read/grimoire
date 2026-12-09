"""The slug a books folder gives its system, and moving rows onto it.

``slugify`` drops punctuation, so differently named folders can reduce to one
slug: ``Gun&Slinger`` and ``Gunslinger`` are both ``gunslinger``. Systems are
found by slug, so the two games used to share a row, their books mixed and the
row named after whichever folder the scan saw last.

:func:`system_slug` keeps them apart. A name made only of letters, digits,
spaces, ``_`` and ``-`` keeps its plain slug, so most rows never change. Any
other name adds a short hash of itself: ``gunslinger-c485dd``. It depends on the
name alone, so it is the same on every scan whatever else sits beside the
folder, and a rescan of one folder agrees with a full one.

Names that differ only in case, or in spaces, ``_`` and ``-`` (``Gun Fu`` and
``Gun-Fu``), still give one slug and so one system, as two folders with one
name do: they are the same name typed two ways.

Rows written before this have the plain, *legacy* slug. The scan moves each onto
its folder's slug the first time it meets it (:func:`adopt_legacy_row`), unless
that row belongs to another folder there (:func:`may_adopt`). A row two folders
shared goes to the one it is named after, and the other folder gets a row of
its own (:func:`hand_over`).
"""
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Callable, Optional

from sqlalchemy.orm import Session

from ._db import _db_call
from .categories import slugify, strip_container_suffix, strip_sort_prefix
from ..models import Book, GameSystem

# A name ``slugify`` loses nothing of but case and how words are separated.
_PLAIN_NAME = re.compile(r"[\w\s-]*")


def folder_system_name(raw_name: str) -> tuple[str, str]:
    """The system name a folder name gives, and the container kind its suffix declares.

    Peels off the ``(nsfw)`` suffix, the ``(parent-system)``/``(one-page)``
    container suffix, then any leading sort-order prefix (``!$%``).
    """
    name = re.sub(r"\s*\(nsfw\)\s*", "", raw_name, flags=re.IGNORECASE).strip()
    name, suffix_kind = strip_container_suffix(name)
    return strip_sort_prefix(name), suffix_kind


def system_slug(name: str) -> str:
    """The slug of the system called ``name``: plain, or with a hash when it would clash.

    Normalised to NFC first, so a name read from macOS (NFD) and from Linux
    gives one slug.
    """
    name = unicodedata.normalize("NFC", name)
    plain = slugify(name)
    if _PLAIN_NAME.fullmatch(name):
        return plain
    digest = hashlib.sha1(name.encode("utf-8"), usedforsecurity=False).hexdigest()[:6]
    return f"{plain}-{digest}" if plain else digest


@dataclass(frozen=True)
class SlugPair:
    """A folder's slug, and the legacy one an older scan gave its row."""

    slug: str
    legacy: str


def slug_pair(name: str, prefix: Optional[SlugPair] = None) -> SlugPair:
    """``name``'s slugs, namespaced under a container's (``family--5e``) when given."""
    slug, legacy = system_slug(name), slugify(name)
    if prefix is None:
        return SlugPair(slug, legacy)
    return SlugPair(f"{prefix.slug}--{slug}", f"{prefix.legacy}--{legacy}")


# The other systems at a folder's level, by legacy slug: each as ``(name,
# display name)``, the folder's own name and the name the scan gives its row.
# Listed once, and only when a row might belong to one of them.
SiblingIndex = dict[str, list[tuple[str, str]]]
Siblings = Callable[[], SiblingIndex]


def index_siblings(names: list[tuple[str, str]]) -> SiblingIndex:
    """``(name, display name)`` pairs, grouped by the legacy slug each name gives."""
    index: SiblingIndex = {}
    for name, shown in names:
        index.setdefault(slugify(name), []).append((name, shown))
    return index


def _rivals(name: str, siblings: Optional[Siblings]) -> list[tuple[str, str]]:
    """The siblings whose names differ from ``name`` but give the same legacy slug."""
    if siblings is None:
        return []
    return [(n, shown) for n, shown in siblings().get(slugify(name), []) if n != name]


def _holds_books_under(session: Session, row: GameSystem, prefix: str) -> bool:
    """Whether any of ``row``'s books has a path starting ``prefix``."""
    return (
        _db_call(
            lambda: session.query(Book.id)
            .filter(Book.game_system_id == row.id, Book.filepath.startswith(prefix, autoescape=True))
            .first(),
            f"query books of system '{row.name}'",
            session,
        )
        is not None
    )


@dataclass(frozen=True)
class Claimant:
    """The folder asking for a legacy row: its name, its row's name, where its books are."""

    name: str
    display: str
    books_under: str
    parent_id: Optional[str] = None


def may_adopt(
    session: Session, row: GameSystem, folder: Claimant, siblings: Optional[Siblings]
) -> bool:
    """Whether ``folder`` may take ``row``, found by its legacy slug.

    Never a row in another container. Yes when the row is named after the
    folder (its display name, or that with the clash suffix
    ``_unique_system_name`` adds). No when a folder beside it has the better
    claim: the one the row is named after, or one whose plain name has the slug
    as its own and so finds the row without moving it. Otherwise yes for a row
    the user renamed, or one holding books in this folder - a scan-given name
    goes stale when its container is renamed - and no for a row named after a
    folder that is gone.
    """
    if (row.parent_id or None) != folder.parent_id:
        return False
    if row.name == folder.display or row.name.startswith(f"{folder.display} ("):
        return True
    for rival, shown in _rivals(folder.name, siblings):
        if row.name == shown or system_slug(rival) == slugify(rival):
            return False
    return bool(row.name_is_custom) or _holds_books_under(session, row, folder.books_under)


def adopt_legacy_row(
    session: Session,
    pair: SlugPair,
    game_type: str,
    folder: Claimant,
    siblings: Optional[Siblings],
) -> Optional[GameSystem]:
    """The row found by ``pair.legacy``, moved onto ``pair.slug``, or None.

    Only asked when nothing has ``pair.slug`` yet and the two differ.
    """
    row = _db_call(
        lambda: session.query(GameSystem)
        .filter_by(slug=pair.legacy, game_type=game_type)
        .first(),
        f"query system '{pair.legacy}'",
        session,
    )
    if row is None or not may_adopt(session, row, folder, siblings):
        return None
    row.slug = pair.slug
    _db_call(session.flush, f"move system '{row.name}' to its folder's slug", session)
    return row


def hand_over(
    session: Session, row: GameSystem, name: str, display: str, game_type: str,
    prefix: Optional[SlugPair], siblings: Optional[Siblings],
) -> bool:
    """Give ``row`` to the folder beside this one it is named after. True if it went.

    Asked by a plain-named folder whose slug found a row named something else -
    the row an older scan let two folders share. The row moves to that folder's
    slug, which finds it there on every later scan, unless a row already has it.
    """
    if row.name == display:
        return False
    for rival, shown in _rivals(name, siblings):
        if row.name != shown:
            continue
        target = slug_pair(rival, prefix).slug
        if target == row.slug:
            return False
        taken = _db_call(
            lambda: session.query(GameSystem.id)
            .filter_by(slug=target, game_type=game_type)
            .first(),
            f"query system '{target}'",
            session,
        )
        if taken is not None:
            return False
        row.slug = target
        _db_call(session.flush, f"give system '{row.name}' to its folder", session)
        return True
    return False


def find_system(
    session: Session, pair: SlugPair, game_type: str, name: Optional[str] = None
) -> Optional[GameSystem]:
    """The system a folder's slugs find, for code that reads paths outside a scan.

    Its own slug first; then, for a top-level folder, a system with its name;
    then the legacy slug, for a row no scan has moved yet - unless that row is
    named, by the scan, after some other top-level folder.
    """
    systems = session.query(GameSystem).filter(GameSystem.game_type == game_type)
    row = systems.filter(GameSystem.slug == pair.slug).first()
    if row is None and name is not None:
        row = systems.filter(GameSystem.name == name).first()
    if row is None and pair.legacy != pair.slug:
        row = systems.filter(GameSystem.slug == pair.legacy).first()
        if row is not None and name is not None and not row.name_is_custom and row.name != name:
            return None
    return row

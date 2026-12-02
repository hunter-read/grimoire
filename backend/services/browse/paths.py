"""Folder membership as SQL, for paged browsing and tag counting (issue #221).

An item's folder is the directory part of its ``relative_path`` -
``maps/Swamps/Bog/fen.jpg`` lives in ``maps/Swamps/Bog/`` - stored and indexed
as ``folder_path`` (see ``models/browse.py``). Folder records (the
``*_folders`` tag tables, ``BookFolder``) store their path *without* the leading
part: a map folder is ``Swamps/Bog``, collection-relative, and a book folder is
``{system_id}/{category}/{subfolder…}``.

So matching a folder record to its items means putting the leading part back.
That part is the collection's top-level directory for media (``maps/``, or
``Maps/`` on a case-sensitive filesystem), and everything down to the category
directory for books (``books/{System}/{Core Rulebooks}/``). Neither is stored,
so :func:`folder_prefixes` reads the distinct values off the folder index - a
handful of index seeks, however large the collection.

A gallery can also hold files read from book folders (issue #1008):
``books/D&D 5e/Maps/cave.png`` in the Maps gallery. Their folder is *not*
shortened - it stays ``books/D&D 5e/Maps``, so it can never merge with
``maps/D&D 5e/Maps`` and the gallery can say where it lives. The ``media_*``
helpers below add those folders beside the collection's own prefixes.

With the prefixes known, "this folder and everything under it" is a range on
the indexed folder column (``>= 'maps/Swamps/'`` and ``< 'maps/Swamps0'``,
``0`` being the character after ``/``), and "directly in this folder" is an
equality. Both read the index, which is what replaces walking every row's path
in Python.
"""
from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import and_, false, func, or_
from sqlalchemy.orm import Session

# The character after "/" in code-point order. Every path under a folder
# ``X/`` sorts at or after ``X/`` and before ``X0``.
_AFTER_SLASH = chr(ord("/") + 1)


def folder_column(model: Any) -> Any:
    """The indexed folder column for ``model``'s rows."""
    return model.folder_path


def _leading(folder: str, segments: int) -> str:
    """The first ``segments`` path segments of ``folder``, with a trailing slash.

    ``""`` when the folder is shallower than that - an item sitting above where
    the prefix ends (a book directly in its system folder, say) has no prefix.
    """
    parts = folder.split("/")[:-1]  # folder always ends in "/" (or is "")
    if len(parts) < segments:
        return ""
    return "/".join(parts[:segments]) + "/"


def folder_prefixes(db: Session, model: Any, criteria: Iterable[Any], segments: int = 1) -> list[str]:
    """The distinct leading ``segments`` directories among matching rows.

    A loose index scan: take the smallest folder, record its prefix, then seek
    to the first folder past everything under that prefix, and repeat. Each step
    is one index lookup, so the cost is the number of distinct prefixes - nearly
    always one - not the number of rows.

    ``criteria`` must be equality filters on the columns ahead of the folder in
    the index (``variant_parent_id`` for media; system, variant and category for
    books), or the seeks cannot use it.
    """
    column = folder_column(model)
    base = list(criteria)
    prefixes: list[str] = []
    bound = None
    past = None
    # Bounded: a prefix is consumed every iteration, so this ends on its own;
    # the cap only stops a pathological table from turning into a long loop.
    for _ in range(1000):
        q = db.query(func.min(column)).filter(*base)
        if bound is not None:
            q = q.filter(column >= bound)
        if past is not None:
            q = q.filter(column > past)
        smallest = q.scalar()
        if smallest is None:
            break
        prefix = _leading(smallest, segments)
        if not prefix:
            # Shallower than the prefix depth: skip past this exact folder. A
            # strict comparison rather than ``smallest + "\x00"``, which
            # PostgreSQL cannot hold in text.
            past = smallest
            continue
        prefixes.append(prefix)
        bound = prefix[:-1] + _AFTER_SLASH
    return prefixes


def subtree_clause(model: Any, prefixes: Iterable[str], sub: str) -> Any:
    """Rows in folder ``sub`` (relative to a prefix) or anywhere beneath it.

    ``sub`` is a folder record's path relative to the prefix, without slashes at
    either end; ``""`` means the whole prefix.
    """
    column = folder_column(model)
    ranges = []
    for prefix in prefixes:
        start = prefix + sub.strip("/") + "/" if sub.strip("/") else prefix
        ranges.append(and_(column >= start, column < start[:-1] + _AFTER_SLASH))
    return or_(*ranges) if ranges else false()


def exact_clause(model: Any, prefixes: Iterable[str], sub: str) -> Any:
    """Rows directly in folder ``sub`` (relative to a prefix), not beneath it."""
    column = folder_column(model)
    sub = sub.strip("/")
    wanted = [prefix + sub + "/" if sub else prefix for prefix in prefixes]
    if not sub:
        # A bare filename (no directory at all) has an empty folder; it sits at
        # the root as far as every reader of the path is concerned.
        wanted.append("")
    return column.in_(wanted)


def relative_folder(folder: str, segments: int) -> str:
    """``folder`` with its first ``segments`` directories and trailing slash removed.

    The inverse of the prefixing above: ``maps/Swamps/Bog/`` at one segment is
    ``Swamps/Bog``, the form folder records and the frontend use.
    """
    parts = folder.split("/")[:-1]
    return "/".join(parts[segments:])


# The top-level folders a gallery row can be read from besides its own
# collection's, compared case-insensitively (``Books/`` on a case-sensitive
# filesystem; the armory under either spelling). Kept in step with
# ``folder_access._SECTIONS``.
BOOK_SECTIONS = frozenset({"books", "armory", "armoury"})


def is_book_section_path(path: str) -> bool:
    """Whether a library-relative path (file or folder) starts in a book section."""
    head = (path or "").replace("\\", "/").lstrip("/").split("/", 1)[0]
    return head.lower() in BOOK_SECTIONS


def media_prefixes(db: Session, model: Any, criteria: Iterable[Any]) -> list[str]:
    """A gallery's own top-level directories (``maps/``, ``Maps/``), never a book section's."""
    return [p for p in folder_prefixes(db, model, criteria, 1) if not is_book_section_path(p)]


def own_gallery_key(collection: str, rel: str) -> str:
    """The gallery name of a folder ``rel`` below a collection's own directory.

    Normally just ``rel``: ``maps/Swamps/Bog`` is ``Swamps/Bog``. But a name
    starting ``books/`` or ``armory/`` is a book shelf's (see above), so an own
    folder that happens to be called ``Books`` or ``Armory`` - a castle's
    armory map, say - keeps its collection in front: ``maps/Armory/Keep``. And
    so that prefix is never misread, an own folder named after the collection
    itself (``maps/Maps/``) keeps it too. Three kinds of name that never
    overlap: a shelf's starts with a book section, an own folder's escaped one
    with the collection, and every other own folder with neither.
    """
    rel = rel.replace("\\", "/").strip("/")
    collection = collection.lower()
    head = rel.split("/", 1)[0].lower()
    if rel and (head in BOOK_SECTIONS or head == collection):
        return f"{collection}/{rel}"
    return rel


def media_relative_folder(folder: str) -> str:
    """A gallery row's folder as the gallery names it, from its stored ``folder_path``.

    ``maps/Swamps/Bog/`` is ``Swamps/Bog``; a folder read from a book shelf
    keeps its whole path, ``books/D&D 5e/Maps/`` being ``books/D&D 5e/Maps``.
    See :func:`own_gallery_key` for an own folder named like a shelf.
    """
    if is_book_section_path(folder):
        return folder.rstrip("/")
    return own_gallery_key(folder.split("/", 1)[0], relative_folder(folder, 1))


def media_starts(prefixes: Iterable[str], sub: str) -> list[str]:
    """The stored folders a gallery-relative ``sub`` can stand for, each with its slash.

    A book shelf folder stands for itself; any other, one per own prefix (an
    escaped name - :func:`own_gallery_key` - without its collection in front).
    ``""`` (the gallery root) is the own prefixes alone.
    """
    prefixes = list(prefixes)
    sub = sub.strip("/")
    if not sub:
        return prefixes
    if is_book_section_path(sub):
        return [sub + "/"]
    head, _, rest = sub.partition("/")
    if rest and head.lower() in {p.rstrip("/").lower() for p in prefixes}:
        sub = rest
    return [prefix + sub + "/" for prefix in prefixes]


def media_exact_clause(model: Any, prefixes: Iterable[str], sub: str) -> Any:
    """:func:`exact_clause` for a gallery: book shelf folders included."""
    column = folder_column(model)
    wanted = media_starts(prefixes, sub)
    if not sub.strip("/"):
        wanted.append("")
    return column.in_(wanted)


def media_subtree_clause(model: Any, prefixes: Iterable[str], sub: str) -> Any:
    """:func:`subtree_clause` for a gallery: book shelf folders included."""
    column = folder_column(model)
    ranges = [
        and_(column >= start, column < start[:-1] + _AFTER_SLASH)
        for start in media_starts(prefixes, sub)
    ]
    return or_(*ranges) if ranges else false()


def gallery_folder(relative_path: str) -> str:
    """The gallery folder of one item, from its library-relative path.

    ``maps/Swamps/fen.jpg`` is in ``Swamps``; ``books/D&D 5e/Maps/cave.png``,
    read from a book shelf, is in ``books/D&D 5e/Maps``. The key folder tag
    records are stored under.
    """
    from ...models.browse import folder_path_of

    return media_relative_folder(folder_path_of(relative_path))

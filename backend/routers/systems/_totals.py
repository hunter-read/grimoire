"""A collection's book and page totals, its nested systems' included (issue #1079).

A container's own ``book_count`` covers only the books on its own shelf, so a
collection of six editions reads as empty and sorts below a one-book system.
``collection_book_count`` / ``collection_page_count`` add the books of every
system nested beneath it, so a sort by size ranks a collection by what it holds.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Optional

Totals = tuple[int, int]
# (book_id, shelf_id, home_id, pages) - see book_links.linked_rows.
Link = tuple[str, str, Optional[str], int]


def subtree_totals(
    own: Mapping[str, Totals],
    parents: Mapping[str, Optional[str]],
    links: Iterable[Link] = (),
) -> dict[str, Totals]:
    """Each system's ``(books, pages)`` plus those of every system nested beneath it.

    ``own`` counts each system's own books, the ones in its folder, and
    ``links`` the books linked onto shelves from elsewhere
    (``book_links.linked_rows``). A collection counts a book once: a linked
    book whose home is inside it is already counted there, and one linked onto
    two of its shelves counts once.

    ``parents`` maps each counted system to its container. A system counts
    towards the containers above it only while the chain stays inside
    ``parents``, so one hidden from the reader (left out) cuts its children off
    from the containers above it, as the reader's own browsing does: such a
    child lists at the top level for them. Guards against a cycle the schema
    does not prevent.
    """
    totals: dict[str, list[int]] = {sid: [0, 0] for sid in parents}
    for sid in parents:
        books, pages = own.get(sid, (0, 0))
        if books or pages:
            for anc in _chain(sid, parents):
                totals[anc][0] += books
                totals[anc][1] += int(pages or 0)
    counted: dict[str, set[str]] = {}
    for book_id, shelf, home, pages in links:
        homes = set(_chain(home, parents)) if home is not None else set()
        for anc in _chain(shelf, parents):
            seen = counted.setdefault(anc, set())
            if anc in homes or book_id in seen:
                continue
            seen.add(book_id)
            totals[anc][0] += 1
            totals[anc][1] += int(pages or 0)
    return {sid: (t[0], t[1]) for sid, t in totals.items()}


def _chain(sid: str, parents: Mapping[str, Optional[str]]) -> list[str]:
    """``sid`` and the containers above it, while they stay inside ``parents``."""
    chain: list[str] = []
    current: Optional[str] = sid
    while current is not None and current in parents and current not in chain:
        chain.append(current)
        current = parents[current]
    return chain


def link_counts(links: Iterable[Link]) -> dict[str, Totals]:
    """``(books, pages)`` linked onto each shelf, the links' part of its ``book_count``."""
    out: dict[str, list[int]] = {}
    for _book_id, shelf, _home, pages in links:
        row = out.setdefault(shelf, [0, 0])
        row[0] += 1
        row[1] += int(pages or 0)
    return {sid: (t[0], t[1]) for sid, t in out.items()}


def direct_child_counts(parents: Mapping[str, Optional[str]]) -> dict[str, int]:
    """How many systems in ``parents`` sit directly inside each container."""
    counts: dict[str, int] = {}
    for pid in parents.values():
        if pid is not None and pid in parents:
            counts[pid] = counts.get(pid, 0) + 1
    return counts


def descendants(roots: Iterable[str], parents: Mapping[str, Optional[str]]) -> set[str]:
    """Every system in ``parents`` nested at any depth beneath one of ``roots``."""
    kids: dict[str, list[str]] = {}
    for sid, pid in parents.items():
        if pid is not None:
            kids.setdefault(pid, []).append(sid)
    found: set[str] = set()
    stack = list(roots)
    while stack:
        for child in kids.get(stack.pop(), []):
            if child not in found:
                found.add(child)
                stack.append(child)
    return found

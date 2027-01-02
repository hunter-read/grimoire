"""Game system endpoint handlers."""
from typing import Any, Callable, Literal, Optional

from fastapi import Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import case, func
from sqlalchemy.orm import Query as OrmQuery, Session

from ...auth import CurrentUser, get_current_user, require_gm_or_admin
from ...codex import collection as codex_collection
from ...config import get_db
from ...models import Book, BookFolder, GameSystem, User
from ...services import access_control, book_links, bulk_service, tag_service, variants
from ...sql_paths import path_under
from .._bulk_schemas import BulkAddTags
from ...services.books.access import enforce_campaign_visibility, pop_access_level
from ...services.books.explicit import not_explicit_clause
from ...services.factions import factions_for_books
from ...services.reader_paths import ReaderPaths
from ...services.systems import (
    cover_from_key,
    first_cover_key,
    get_visible_system,
    load_browsable_system,
    resolve_cover_book_ids,
    visible_cover_id,
)
from ._cards import CARD_COLUMNS, serialize_system_card
from ._schemas import (
    SYSTEM_CLEARABLE,
    BookFolderUpdate,
    GameSystemBulkUpdate,
    GameSystemUpdate,
    SystemReadRequest,
)
from ._serializers import _category_depth, serialize_book, serialize_system_summary
from ._totals import descendants, direct_child_counts, link_counts, subtree_totals

# Sort keys accepted by list_systems. Value is the summary dict key to sort on.
_SYSTEM_SORT_KEYS = {"name", "book_count", "page_count", "year"}
# Sort keys accepted for a system's books (get_system).
_BOOK_SORT_KEYS = {"title", "page_count", "year"}


def _has_value(field, wanted: str) -> bool:
    """Case-insensitive membership test against a stringy/list JSON field."""
    if field is None:
        return False
    wanted = wanted.strip().lower()
    if isinstance(field, list):
        return any(str(v).strip().lower() == wanted for v in field)
    return str(field).strip().lower() == wanted


def list_systems(
    sort: str = Query("name"),
    order: str = Query("asc"),
    genre: Optional[str] = Query(None),
    family: Optional[str] = Query(None),
    parent_system: Optional[str] = Query(None),
    edition: Optional[str] = Query(None),
    license: Optional[str] = Query(None),
    explicit: Optional[bool] = Query(None),
    parent_id: Optional[str] = Query(None),
    include_children: bool = Query(False),
    game_type: Optional[str] = Query(
        None,
        pattern="^(ttrpg|wargame)$",
        description=(
            "Only role-playing systems (`ttrpg`, the library's books/) or only "
            "wargames (`wargame`, the armory). Both when omitted."
        ),
    ),
    description_chars: Optional[int] = Query(
        None,
        ge=0,
        le=10000,
        description=(
            "Cut each description to this many characters, with an ellipsis where "
            "text was dropped; `0` leaves descriptions out. A grid of cards shows "
            "a few lines of each and a picker none, and the descriptions are most "
            "of a large library's response. The whole description when omitted."
        ),
    ),
    fields: Optional[Literal["card"]] = Query(
        None,
        description=(
            "`card` returns only what a grid of cards shows, sorts and filters by, "
            "about half of each row, and is much quicker for a large library: `id`, "
            "`name`, `description`, `publishers` (names only), `tags`, `genres`, "
            "`dice_materials`, `system_family`, `parent_system`, `edition`, `year`, "
            "the four counts, `child_count`, `cover_book_id`, `has_cover`, "
            "`is_explicit`, `is_system_agnostic`, `is_one_page`, `container_kind`, "
            "`parent_id` and `parent_is_one_page`. A field that is empty, false, zero "
            "or null is left out of its row. Every field when omitted."
        ),
    ),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter_by(id=current_user.id).first()
    can_see_explicit = (
        bool(user.allow_explicit) if user and user.allow_explicit is not None else True
    )

    # Per-system book count + total page count in one grouped query. Variants
    # are excluded so the card's count matches the number of rows the detail
    # view actually renders (issues #304, #306).
    agg_q: OrmQuery[Any] = db.query(
        Book.game_system_id,
        func.count(Book.id),
        func.coalesce(func.sum(Book.page_count), 0),
        # The automatic cover comes from the same books, so it is picked in the
        # same pass over them rather than a second one.
        first_cover_key(),
    ).filter(variants.parent_filter(Book))
    if not can_see_explicit:
        agg_q = agg_q.filter(not_explicit_clause())
    # Counts must reflect what this user can open (issue #258): a card reading
    # "12 books" over a shelf showing 9 is itself a disclosure that three exist.
    agg_q = access_control.visible_books(db, agg_q, user)
    agg: dict[str, tuple[int, int]] = {}
    auto_covers: dict[str, Optional[str]] = {}
    for gsid, count, pages, cover_key in agg_q.group_by(Book.game_system_id).all():
        agg[gsid] = (count, pages)
        auto_covers[gsid] = cover_from_key(cover_key)

    card = fields == "card"
    system_q: OrmQuery[Any] = db.query(*CARD_COLUMNS) if card else db.query(GameSystem)
    if game_type:
        system_q = system_q.filter(GameSystem.game_type == game_type)
    systems = access_control.visible_systems(db, system_q, user).all()
    paths = ReaderPaths(db, current_user)
    # Books linked onto a shelf count on it too (issue #446), through the same
    # narrowing, so the card's number is what the shelf shows.
    links = book_links.linked_rows(_count_base(db, user, can_see_explicit), [s.id for s in systems])
    home_agg = agg
    agg = book_links.add_counts(home_agg, link_counts(links))
    # The systems this user can see, each to the container they see it in. A
    # container's card counts its children here and its totals take in all it
    # holds (issue #1079), so a collection sorts by what drilling into it shows.
    tree = {
        s.id: paths.shown_parent_id(s)
        for s in systems
        if can_see_explicit or not s.is_explicit
    }
    child_counts = direct_child_counts(tree)
    totals = subtree_totals(home_agg, tree, links)
    system_tags = tag_service.display_tags_for_resources(db, "system", [s.id for s in systems])
    covers = resolve_cover_book_ids(db, systems, user, firsts=auto_covers)
    # Asked for on its own: a card row has no ``parent`` to read it from.
    one_page_ids = (
        {sid for (sid,) in db.query(GameSystem.id).filter(GameSystem.is_one_page.is_(True))}
        if card
        else set()
    )
    result = []
    for s in systems:
        # Container children are browsed through their container, so they stay
        # out of the top-level listing unless explicitly asked for (issues
        # #261/#262). ``parent_id`` selects one container's children. A child
        # whose container is hidden from this user has no container for them:
        # it lists at the top level, and a hidden container lists no children.
        shown_parent = paths.shown_parent_id(s)
        if parent_id:
            if shown_parent != parent_id:
                continue
        elif shown_parent and not include_children:
            continue
        if s.is_explicit and not can_see_explicit:
            continue
        if explicit is not None and bool(s.is_explicit) != explicit:
            continue
        if genre and not _has_value(s.genres, genre):
            continue
        if family and not _has_value(s.system_family, family):
            continue
        if parent_system and not _has_value(s.parent_system, parent_system):
            continue
        if edition and not _has_value(s.edition, edition):
            continue
        if license and not _has_value(s.license, license):
            continue
        book_count, total_pages = agg.get(s.id, (0, 0))
        description = s.description
        if description_chars is not None:
            description = _excerpt(description, description_chars)
        if card:
            row = serialize_system_card(
                s,
                description,
                book_count,
                int(total_pages or 0),
                covers[s.id],
                tags=system_tags.get(s.id, []),
                child_count=child_counts.get(s.id, 0),
                parent_id=shown_parent,
                parent_is_one_page=shown_parent in one_page_ids,
                collection=totals.get(s.id),
            )
        else:
            row = serialize_system_summary(
                s,
                book_count,
                int(total_pages or 0),
                covers[s.id],
                tags=system_tags.get(s.id, []),
                child_count=child_counts.get(s.id, 0),
                paths=paths,
                collection=totals.get(s.id),
            )
            row["description"] = description
        result.append(row)

    result = _sort_systems(result, sort, order)
    # Sent as built: the response model is the whole row's, and checking a few
    # thousand rows against one costs more than the queries.
    return JSONResponse(result) if card else result


def read_systems(
    body: SystemReadRequest,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """The listing's rows for ``body.ids``, whole: descriptions are never cut.

    For bulk edit. The Library lists only the start of each description, and an
    editor seeded from those rows saved the cut text back over the full one.
    This reads the listing itself - every system, children included - and keeps
    the asked-for ids, so what a user may see, and every count on a row, is
    exactly what the Library shows them; an id they cannot see is simply not in
    the answer. In name order, whatever order the ids came in.
    """
    wanted = set(body.ids)
    if not wanted:
        return []
    rows = list_systems(
        sort="name",
        order="asc",
        genre=None,
        family=None,
        parent_system=None,
        edition=None,
        license=None,
        explicit=None,
        parent_id=None,
        include_children=True,
        game_type=None,
        description_chars=None,
        fields=None,
        current_user=current_user,
        db=db,
    )
    return [row for row in rows if row["id"] in wanted]


def _excerpt(text: Optional[str], limit: int) -> str:
    """``text`` cut to ``limit`` characters, ending in an ellipsis when it was longer."""
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "…" if limit else ""


def _count_base(db: Session, user: Any, can_see_explicit: bool) -> OrmQuery[Any]:
    """Every book ``user`` would see counted on a shelf: main versions they may open."""
    q = db.query(Book).filter(variants.parent_filter(Book))
    if not can_see_explicit:
        q = q.filter(not_explicit_clause())
    return access_control.visible_books(db, q, user)


def _sort_systems(rows: list[dict], sort: str, order: str) -> list[dict]:
    """Sort serialized system rows by the requested key (name default)."""
    key = sort if sort in _SYSTEM_SORT_KEYS else "name"
    reverse = order == "desc"
    if key == "name":
        return sorted(rows, key=lambda r: r["name"].lower(), reverse=reverse)
    # A container ranks by what it holds, its nested systems' books included.
    if key == "book_count":
        return sorted(rows, key=lambda r: r.get("collection_book_count", 0), reverse=reverse)
    if key == "page_count":
        return sorted(rows, key=lambda r: r.get("collection_page_count", 0), reverse=reverse)
    if key == "year":
        # Systems with no year sort last regardless of direction.
        return sorted(
            rows,
            key=lambda r: (r.get("year") is None, r.get("year") or 0),
            reverse=reverse,
        )
    return sorted(rows, key=lambda r: r[key], reverse=reverse)


def get_system(
    system_id: str,
    book_sort: str = Query("category"),
    book_order: str = Query("asc"),
    explicit: Optional[bool] = Query(None),
    genre: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    include_books: bool = Query(
        True,
        description=(
            "Include every book in the response. The detail view passes false and "
            "pages the shelf through `/books` and `/book-groups` instead (issue #221)."
        ),
    ),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    system = db.query(GameSystem).filter_by(id=system_id).first()
    if not system:
        raise HTTPException(404, "System not found")

    user = db.query(User).filter_by(id=current_user.id).first()
    can_see_explicit = (
        bool(user.allow_explicit) if user and user.allow_explicit is not None else True
    )

    if system.is_explicit and not can_see_explicit:
        raise HTTPException(404, "System not found")

    # A restricted system is hidden outright rather than shown empty — an empty
    # "Curse of Strahd" shelf is the same spoiler as the books inside it. 404
    # rather than 403 so it is indistinguishable from a system that never
    # existed.
    if not access_control.can_access_system(db, user, system):
        raise HTTPException(404, "System not found")

    # The system's own books and those linked onto its shelf (issue #446).
    book_q = variants.parents_only(db.query(Book).filter(book_links.on_shelf(system.id)), Book)
    if not can_see_explicit:
        book_q = book_q.filter(not_explicit_clause())
    book_q = access_control.visible_books(db, book_q, user)

    # Container folders hold systems rather than (only) books — return those
    # children so the detail view can render them as systems (issues #261/#262).
    paths = ReaderPaths(db, current_user)
    children, collection = _serialize_children(db, system, can_see_explicit, user, paths)
    system_tags = tag_service.display_tags_for_resource(db, "system", system.id)

    if not include_books:
        # Summary only: counts and the cover from SQL rather than from loading
        # every row, which is the point of asking for no books.
        count, pages, missing = book_q.with_entities(
            func.count(Book.id),
            func.coalesce(func.sum(Book.page_count), 0),
            func.count(case((Book.is_missing.is_(True), 1))),
        ).one()
        cover_book_id = visible_cover_id(db, system.cover_book_id, user)
        if not cover_book_id and not system.container_kind:
            # Its own books only: a linked book is another system's cover.
            with_thumb = book_q.filter(
                Book.game_system_id == system.id, Book.has_thumbnail == True  # noqa: E712
            )
            cover_book_id = (
                with_thumb.filter(Book.category == "core").with_entities(Book.id).limit(1).scalar()
                or with_thumb.with_entities(Book.id).limit(1).scalar()
            )
        summary = serialize_system_summary(
            system,
            book_count=int(count or 0),
            total_page_count=int(pages or 0),
            cover_book_id=cover_book_id,
            tags=system_tags,
            child_count=len(children),
            paths=paths,
            collection=collection,
        )
        summary["books"] = []
        summary["children"] = children
        summary["scope_path"] = _scope_path(db, system, paths)
        summary["missing_book_count"] = int(missing or 0)
        return summary

    books = book_q.all()
    if collection is None:
        # Holding no systems, its totals are its shelf's, before the book
        # filters below narrow it, as a container's are.
        collection = (len(books), sum(b.page_count or 0 for b in books))

    # Cover resolution ignores the sort/filter args (must be stable). Containers
    # never borrow a child's book as their cover — see resolve_cover_book_id.
    cover_book_id = visible_cover_id(db, system.cover_book_id, user)
    if not cover_book_id and not system.container_kind:
        own = [b for b in books if b.game_system_id == system.id]
        auto = next((b for b in own if b.category == "core" and b.has_thumbnail), None)
        if not auto:
            auto = next((b for b in own if b.has_thumbnail), None)
        if auto:
            cover_book_id = auto.id

    # A linked book stands under its link's category here, when it names one
    # (issue #1062), for the category filter and sort as for the shelf routes.
    link_cats = book_links.link_categories(
        db, system.id, [b.id for b in books if b.game_system_id != system.id]
    )

    def shelf_category(b: Book) -> Optional[str]:
        return link_cats.get(b.id) or b.category

    # Filter then sort the returned book list.
    if explicit is not None:
        books = [b for b in books if bool(b.is_explicit) == explicit]
    if category:
        books = [b for b in books if shelf_category(b) == category]
    if genre:
        books = [b for b in books if _has_value(b.genres, genre)]
    books = _sort_books(books, book_sort, book_order, shelf_category)

    book_tags = tag_service.display_tags_for_resources(db, "book", [b.id for b in books])
    # One grouped query for the page, matching the /books list endpoint: without
    # this every row reports no other versions and the whole version UI (badge,
    # download picker, versions editor) stays hidden.
    vcounts = variants.variant_counts(db, Book, [b.id for b in books], user)
    summary = serialize_system_summary(
        system,
        book_count=len(books),
        total_page_count=sum(b.page_count or 0 for b in books),
        cover_book_id=cover_book_id,
        tags=system_tags,
        child_count=len(children),
        paths=paths,
        collection=collection,
    )
    book_factions = factions_for_books(db, [b.id for b in books])
    homes = book_links.homes_for(db, books, system.id, current_user)
    summary["books"] = [
        serialize_book(
            b,
            tags=book_tags.get(b.id, []),
            variant_count=vcounts.get(b.id, 0),
            factions=book_factions.get(b.id, []),
            linked_from=homes.get(b.id),
            paths=paths,
        )
        for b in books
    ]
    summary["children"] = children
    summary["scope_path"] = _scope_path(db, system, paths)
    summary["missing_book_count"] = sum(1 for b in books if b.is_missing)
    return summary


def _scope_path(db: Session, system: GameSystem, paths: ReaderPaths) -> Optional[str]:
    """The system's own folder, library-relative (``books/{System}``), for rescans.

    Read off any one of its books' paths - the first ``depth`` segments - since
    the system row does not store it. ``None`` for a system with no books, or
    whose books sit shallower than its own folder. Containers hidden from the
    reader are cut from it, as from the books' paths.
    """
    depth = _category_depth(system)
    row = (
        db.query(Book.folder_path)
        .filter(Book.game_system_id == system.id, Book.folder_path.isnot(None))
        .first()
    )
    if not row or not row[0]:
        return None
    parts = row[0].rstrip("/").split("/")
    if len(parts) < depth:
        return None
    # A trailing segment so the cut never mistakes the system folder for a filename.
    return paths.cut("/".join(parts[:depth]) + "/", system.id).rstrip("/")


def _serialize_children(
    db: Session, system: GameSystem, can_see_explicit: bool, user: Any, paths: ReaderPaths
) -> tuple[list[dict], Optional[tuple[int, int]]]:
    """Serialize a container's child systems, newest-style summary rows.

    Returns an empty list for ordinary systems, so the field is always present
    and the caller never has to branch on ``container_kind``. Children, and the
    books counted for them, are only those ``user`` can see.

    Also returns the container's own ``(books, pages)`` with all it holds
    (issue #1079), counted in the same pass so a book on two of its shelves
    counts once; None when it holds no systems.
    """
    if not system.container_kind:
        return [], None
    child_q = access_control.visible_systems(
        db, db.query(GameSystem).filter(GameSystem.parent_id == system.id), user
    )
    if not can_see_explicit:
        child_q = child_q.filter(GameSystem.is_explicit != True)  # noqa: E712
    children = child_q.all()
    if not children:
        return [], None
    # A child container's card counts the systems nested in it, and its totals
    # take in their books (issue #1079), so those are counted here as well.
    parents = _nested_parents(db, system.id, children, can_see_explicit, user)
    counted = list(parents)

    agg_q: OrmQuery[Any] = db.query(
        Book.game_system_id,
        func.count(Book.id),
        func.coalesce(func.sum(Book.page_count), 0),
    ).filter(
        Book.game_system_id.in_(counted),
        variants.parent_filter(Book),
    )
    if not can_see_explicit:
        agg_q = agg_q.filter(not_explicit_clause())
    agg_q = access_control.visible_books(db, agg_q, user)
    agg = {
        gsid: (count, pages)
        for gsid, count, pages in agg_q.group_by(Book.game_system_id).all()
    }
    links = book_links.linked_rows(_count_base(db, user, can_see_explicit), counted)
    totals = subtree_totals(agg, parents, links)
    agg = book_links.add_counts(agg, link_counts(links))
    child_counts = direct_child_counts(parents)
    child_tags = tag_service.display_tags_for_resources(db, "system", [c.id for c in children])
    covers = resolve_cover_book_ids(db, children, user)
    rows = []
    for c in children:
        book_count, total_pages = agg.get(c.id, (0, 0))
        rows.append(
            serialize_system_summary(
                c,
                book_count,
                int(total_pages or 0),
                covers[c.id],
                tags=child_tags.get(c.id, []),
                child_count=child_counts.get(c.id, 0),
                paths=paths,
                collection=totals.get(c.id),
            )
        )
    return sorted(rows, key=lambda r: r["name"].lower()), totals.get(system.id)


def _nested_parents(
    db: Session, root: str, children: list[GameSystem], can_see_explicit: bool, user: Any
) -> dict[str, Optional[str]]:
    """``root``, its ``children`` and every system ``user`` can see nested beneath them.

    Each maps to its container, and ``root`` to None, so totals stop at it. A
    system the user cannot see is left out, cutting off what is nested in it,
    as it is from the list the user browses.
    """
    parents: dict[str, Optional[str]] = {root: None}
    parents.update({c.id: root for c in children})
    containers = [c.id for c in children if c.container_kind]
    if not containers:
        return parents
    tree_q = access_control.visible_systems(
        db, db.query(GameSystem.id, GameSystem.parent_id), user
    )
    if not can_see_explicit:
        tree_q = tree_q.filter(GameSystem.is_explicit != True)  # noqa: E712
    tree: dict[str, Optional[str]] = dict(tree_q.all())
    for sid in descendants(containers, tree):
        parents[sid] = tree[sid]
    return parents


def _sort_books(
    books: list[Book],
    sort: str,
    order: str,
    category_of: Optional[Callable[[Book], Optional[str]]] = None,
) -> list[Book]:
    """Sort ORM Book rows by the requested key (category+title default).

    ``category_of`` is each book's category on the shelf (``category`` unless
    a link files it elsewhere); the book's own when omitted.
    """
    reverse = order == "desc"
    key = sort if sort in _BOOK_SORT_KEYS else "category"
    if key == "title":
        return sorted(books, key=lambda b: b.title.lower(), reverse=reverse)
    if key == "page_count":
        return sorted(books, key=lambda b: b.page_count or 0, reverse=reverse)
    if key == "year":
        return sorted(
            books,
            key=lambda b: (b.year is None, b.year or 0, b.title.lower()),
            reverse=reverse,
        )
    # Default: group by category, then title (both ascending, ignoring order).
    category = category_of or (lambda b: b.category)
    return sorted(books, key=lambda b: (category(b) or "", b.title.lower()))


def _require_owned_folder_path(db: Session, system_id: str, path: str, user: Any) -> None:
    """404 unless the system exists, 400 unless ``path`` addresses a folder in it.

    A ``BookFolder.path`` is ``{system_id}/{category}/{subfolder…}``, so a path
    that isn't prefixed with this system's id belongs to a different system (or
    to no system at all) and must not be writable through this route.
    """
    get_visible_system(db, system_id, user)
    cleaned = (path or "").strip().replace("\\", "/")
    if not cleaned.startswith(f"{system_id}/") or len(cleaned.split("/")) < 3:
        raise HTTPException(
            400, "path must be '{system_id}/{category}/{subfolder...}' for this system"
        )


def _folder_kept_from(
    db: Session, resolver: tag_service.FolderResolver, path: str, user: Any
) -> bool:
    """Whether the book folder at ``path`` holds books, none of which ``user`` can see.

    Such a folder is not shown or changed for them, as the book groups leave it
    out. A folder holding no books hides nothing.
    """
    if access_control.sees_everything(user):
        return False
    scope = resolver.scope("book", path)
    if scope is None:
        return False
    _model, criteria = scope
    books = db.query(Book.id).filter(*criteria)
    if books.first() is None:
        return False
    return access_control.visible_books(db, books, user).first() is None


def list_book_folders(
    system_id: str,
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    load_browsable_system(db, system_id, current_user)
    folders = db.query(BookFolder).filter(path_under(BookFolder.path, f"{system_id}/")).all()
    resolver = tag_service.FolderResolver(db)
    return {
        "folders": [
            {"path": f.path, "tags": tag_service.folder_display_tags(db, f.tags or [])}
            for f in folders
            if not _folder_kept_from(db, resolver, f.path, current_user)
        ]
    }


def update_book_folder(
    system_id: str,
    data: BookFolderUpdate,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    # ``data.path`` alone used to pick the row, so a path belonging to another
    # system (or to none) silently created a row the matching GET — which filters
    # on ``{system_id}/`` — could never return (issue #357).
    _require_owned_folder_path(db, system_id, data.path, current_user)
    if _folder_kept_from(db, tag_service.FolderResolver(db), data.path, current_user):
        raise HTTPException(404, "Book folder not found")
    internals = tag_service.upsert_folder_tags(
        db, BookFolder, data.path, data.tags, category="book"
    )
    db.commit()
    return {"path": data.path, "tags": internals}


def delete_book_folder(
    system_id: str,
    path: str,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Remove a book folder row outright (issue #357).

    Clearing a folder's tags leaves the row behind, so a row written under a
    mistaken path could previously be emptied but never removed.
    """
    _require_owned_folder_path(db, system_id, path, current_user)
    folder = db.query(BookFolder).filter_by(path=path).first()
    if not folder or _folder_kept_from(db, tag_service.FolderResolver(db), path, current_user):
        raise HTTPException(404, "Book folder not found")
    db.delete(folder)
    db.commit()
    return {"status": "deleted"}


def update_system(
    system_id: str,
    data: GameSystemUpdate,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    system = get_visible_system(db, system_id, current_user)
    # model_dump serializes nested Pydantic models (publishers, urls,
    # character_builder_urls) to plain dicts, which SQLAlchemy stores as JSON.
    payload = bulk_service.update_payload(data, clearable=SYSTEM_CLEARABLE)
    # Removed before apply_updates' blind setattr so the admin-only rule is
    # actually enforced. A system has no "inherit" state — it is the fallback.
    has_access, access_level = pop_access_level(payload, current_user, allow_inherit=False)
    links = {system.id: system.codex_id} if "codex_id" in payload else {}
    try:
        _check_cover_book(db, system, payload, current_user)
    except bulk_service.BulkItemError as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        _apply_rename(db, system, payload)
    except bulk_service.BulkItemError as exc:
        # ``name`` is unique, so report a clash as a conflict rather than letting
        # the commit fail with an opaque 500.
        raise HTTPException(409, str(exc)) from exc
    bulk_service.apply_updates(db, "system", system, payload)
    if has_access:
        system.access_level = access_level
        _enforce_system_campaign_visibility(db, system)
    db.commit()
    codex_collection.push_link_changes(db, "system", links)
    return {"status": "ok"}


def _enforce_system_campaign_visibility(db: Session, system: GameSystem) -> None:
    """Demote campaign shares of the books a newly-restricted system covers.

    Restricting a system restricts every book in it that expresses no level of
    its own, so the same campaign rule that applies to a directly-restricted
    book has to reach those too — otherwise "restrict the whole D&D shelf" would
    leave each book still shared with the players. Books carrying an explicit
    level are skipped by ``enforce_campaign_visibility`` itself, which re-runs
    the full cascade per book rather than assuming the system's level applies.
    """
    books = db.query(Book).filter(Book.game_system_id == system.id).all()
    for book in books:
        enforce_campaign_visibility(db, book)


def _apply_rename(db: Session, system: GameSystem, payload: dict) -> None:
    """Mark a rename sticky, rejecting a name already taken by another system.

    A rename is sticky: the scanner derives default names from folder structure
    (e.g. "Dungeons & Dragons 2e") and must not clobber a user's correction
    ("Advanced Dungeons & Dragons") on the next rescan (issues #261/#262).

    Raises :class:`bulk_service.BulkItemError` on a clash so the bulk endpoint can
    report it per item while the single-item handler turns it into a 409.
    """
    new_name = payload.get("name")
    if new_name is None or new_name == system.name:
        return
    clash = (
        db.query(GameSystem)
        .filter(GameSystem.name == new_name, GameSystem.id != system.id)
        .first()
    )
    if clash:
        raise bulk_service.BulkItemError(f"A system named '{new_name}' already exists")
    system.name_is_custom = True


def _check_cover_book(db: Session, system: GameSystem, payload: dict, user: Any) -> None:
    """Refuse a new ``cover_book_id`` that names no book ``user`` can see.

    The one it has already is left alone: its book may have gone since, and an
    edit form sends back what it was given.
    """
    book_id = payload.get("cover_book_id")
    if not book_id or book_id == system.cover_book_id:
        return
    found = access_control.visible_books(
        db, db.query(Book.id).filter(Book.id == book_id), access_control.load_user(db, user)
    )
    if found.first() is None:
        raise bulk_service.BulkItemError("Cover book not found")


def bulk_update_systems(
    data: GameSystemBulkUpdate,  # type: ignore[valid-type]
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Apply per-system edits for a whole selection in one transaction (issue #270).

    A name clash, or an access-level change from a non-admin, fails only its own
    item (reported in ``errors``); the rest of the batch still applies.
    """

    def _validate(db_: Session, system: GameSystem, payload: dict) -> None:
        """The single-item rules, per item: admin-only access level, unique name."""
        try:
            has_access, level = pop_access_level(payload, current_user, allow_inherit=False)
        except HTTPException as exc:
            raise bulk_service.BulkItemError(str(exc.detail)) from exc
        # Before the rename, which changes the system: an item refused after that
        # would be saved half done with the rest of the batch.
        _check_cover_book(db_, system, payload, access_user)
        _apply_rename(db_, system, payload)
        if has_access:
            system.access_level = level
            _enforce_system_campaign_visibility(db_, system)

    access_user = access_control.load_user(db, current_user)
    items = list(data.items)  # type: ignore[attr-defined]
    links = codex_collection.links_before(db, "system", [i.id for i in items if i.codex_id is not None])
    result = bulk_service.run_bulk_update(
        db,
        "system",
        items,
        payload_for=lambda item: bulk_service.update_payload(
            item, clearable=SYSTEM_CLEARABLE, exclude={"id"}
        ),
        validate=_validate,
        # Edits reach only the systems the editor can see; the rest read as unknown ids.
        scope=lambda q: access_control.visible_systems(db, q, access_user),
        not_found_detail="System not found",
    )
    codex_collection.push_link_changes(db, "system", links)
    return result


def bulk_add_system_tags(
    data: BulkAddTags,
    current_user: CurrentUser = Depends(require_gm_or_admin),
    db: Session = Depends(get_db),
):
    """Additively tag a whole selection of systems in one transaction."""
    access_user = access_control.load_user(db, current_user)
    return bulk_service.run_bulk_add_tags(
        db,
        "system",
        data.ids,
        data.tags,
        scope=lambda q: access_control.visible_systems(db, q, access_user),
        not_found_detail="System not found",
    )

"""Import / export handlers for the campaign wiki.

Export produces one of three shapes: a `.zip` of one markdown file per page
(Obsidian-style, with light YAML frontmatter), a single `.md` file with every
page concatenated under nesting-aware headings (for reading or printing outside
Grimoire), or a single Grimoire JSON bundle. Import is the inverse of the zip and
JSON forms, and additionally understands several foreign shapes:

  * A single markdown file (or a `.zip` of markdown files / Obsidian vault).
  * A whole folder picked in the browser, which arrives as loose files each
    carrying its `webkitRelativePath`. There is no archive step in a browser
    folder pick, so the paths come alongside the files and the set is imported
    in one request - see `import_wiki` and `_parse_folder_upload`.
  * A legacy LegendKeeper per-page JSON export — either a single page JSON or a
    `.zip` of the per-page JSON files. Those store page bodies as HTML, which we
    convert to markdown on the way in.
  * A current LegendKeeper bundle export — `{"version", "resources": [...]}`,
    where each resource is a page whose body is ProseMirror document JSON and
    whose `parentId` links it to its container. We convert the ProseMirror body to
    markdown and preserve the parent/child hierarchy as nested wiki pages.

The conversion is lossy for LegendKeeper-only block types (secrets, embeds),
matching LegendKeeper's own export caveats.

Page nesting is preserved on import: a record may name a `parent_key`, and we
reparent the created page under whichever record produced that key. A zip's
folder structure is nesting too - `Places/Cities/Waterdeep.md` becomes a
Waterdeep page under Cities under Places, synthesizing a page per folder unless
a file already stands for it (`Places/Places.md` or `Places/index.md`). Explicit
`parent:` frontmatter outranks the folder, so our own flat zip export - which
puts every file at the root and names parents in frontmatter - round-trips its
tree unchanged.

Import is always non-destructive: every record becomes a new page with a unique
slug; existing pages are never overwritten. Internal links are remapped to the
slugs we actually assign so cross-references survive the round trip.

This module holds the import handler and the step that writes the parsed
records as pages. The rest lives beside it:

  * ``wiki_export`` - the export handler and its markdown helpers.
  * ``_wiki_import_sources`` - unpacking an upload (single file, zip, or folder
    pick) into records, with the size and file-count limits.
  * ``_wiki_records`` - the record shape and Grimoire's own markdown / JSON parsers.
  * ``_wiki_legendkeeper`` - the LegendKeeper HTML and ProseMirror converters.
"""

from fastapi import Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...models import WikiPage
from ...unicode_guard import holds_lone_surrogate
from ._helpers import assert_can_manage, campaign_secrets, get_campaign_or_404, save_body
from ...text.wiki_bodies import WIKI_BODY_MAX_LENGTH
from ._wiki_map_io import apply_imported_map
from ._wiki_helpers import LinkResolver, SlugAllocator
from .wiki import (
    _page_summary,
    check_session_date,
    rebuild_links,
    slugify,
)
from ...text.wikilinks import build_target, parse_target, sub_links
from ._wiki_import_sources import (
    _MAX_IMPORT_BYTES,
    _MAX_IMPORT_FILES,
    NOT_UNICODE,
    _parse_folder_upload,
    _parse_upload,
)

# Re-exported: callers and tests that predate the split import these from here.
from ._wiki_import_sources import (
    ZIP_MEMBER_UNREADABLE as ZIP_MEMBER_UNREADABLE,
    _ZIP_READ_ERRORS as _ZIP_READ_ERRORS,
)
from ._wiki_legendkeeper import _MD_LK_LINK_RE as _MD_LK_LINK_RE
from ._wiki_records import _record as _record, parse_markdown_file as parse_markdown_file
from .wiki_export import export_wiki as export_wiki


# Embeds are left untouched by link remapping.
_EMBED_PREFIXES = ("book:", "map:", "token:", "audio:")


def _remap_links(body: str, key_to_title: dict) -> str:
    """Rewrite [[target]] whose target is a foreign source_key to the page title we
    assigned it, so links survive even when titles collide and get a `-2` slug.

    Only the *title* part of the target is remapped; a `:#Heading` suffix is
    preserved. An incoming `:id-` pin is dropped: it refers to a page id from the
    source campaign, and every imported page is assigned a fresh id here, so
    keeping it would leave a permanently broken pin. The title (which we do remap)
    is the only identity that survives an import.
    """
    def repl(m):
        target, label = m.group(1).strip(), m.group(2)
        if target.lower().startswith(_EMBED_PREFIXES):
            return m.group(0)
        link = parse_target(target)
        # Match on the bare title first, then the whole raw target so exports that
        # used a source_key containing ":" still remap.
        new_title = key_to_title.get(link.title) or key_to_title.get(target)
        if not new_title:
            # Not a foreign key we know: still strip a now-meaningless id pin.
            if not link.page_id:
                return m.group(0)
            new_title = link.title
        elif new_title == target and not link.page_id:
            return m.group(0)
        new_target = build_target(new_title, None, link.heading)
        return f"[[{new_target}|{label.strip()}]]" if label else f"[[{new_target}]]"

    # Fenced code is copied through untouched: a Mermaid `A[[Node]]` is not a link.
    return sub_links(repl, body or "")


def _parent_index(records: list) -> dict:
    """Map every key a `parent_key` might name to the record that owns it.

    A record's own `source_key` is the primary key. The markdown zip export
    writes `parent: <slug>` in frontmatter while keying records by title, so a
    record is also reachable by its slugified title - without that alias, nesting
    was lost on a zip round trip. Real keys win over slug aliases, and the first
    record to claim an alias keeps it.
    """
    index: dict = {}
    for rec in records:
        index.setdefault(slugify(rec["title"] or ""), rec)
    for rec in records:
        index[rec["source_key"]] = rec
    index.pop("", None)
    return index


def _order_parents_first(records: list) -> list:
    """Return records sorted so a record's parent precedes it.

    Parent links are by `parent_key` -> some record's `source_key`. Records whose
    parent_key names no record in the set are treated as roots (the LK container
    they pointed at wasn't exported). Any cycle is broken by falling back to input
    order for the records left over.

    Each record, in input order, brings its not-yet-placed ancestors in ahead of
    it, nearest-to-the-root first. The walk up is a loop, not recursion: an
    import may hold `_MAX_IMPORT_FILES` pages, and a chain that deep ran past
    Python's recursion limit. Every record is walked over once, so the whole
    ordering is linear in the number of records.
    """
    by_key = _parent_index(records)
    ordered = []
    placed: set = set()

    for rec in records:
        # Climb from `rec` until reaching a placed record, a root, or a record
        # already on this climb (a cycle - stop there, so it goes in as found).
        chain = []
        on_chain: set = set()
        node = rec
        while node is not None and id(node) not in placed and id(node) not in on_chain:
            chain.append(node)
            on_chain.add(id(node))
            parent = by_key.get(node["parent_key"]) if node["parent_key"] else None
            node = parent if parent is not node else None
        for node in reversed(chain):
            ordered.append(node)
            placed.add(id(node))
    return ordered


def import_wiki(
    campaign_id: str,
    file: UploadFile | None = File(None),
    files: list[UploadFile] = File([]),
    paths: list[str] = Form([]),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Import wiki pages from a file, or from a whole picked folder (GMs only).

    Two shapes, one endpoint. `file` is a single upload - markdown, a Grimoire or
    LegendKeeper JSON, or a zip. `files` (with a `paths` entry per file, the
    browser's `webkitRelativePath`) is a folder pick, which arrives as loose
    files because a browser has no archive step: the whole set is imported in one
    request so nesting and cross-links resolve together, the same as for a zip.
    """
    c = get_campaign_or_404(db, campaign_id)
    assert_can_manage(c, current_user, db)

    if files and file is not None:
        raise HTTPException(400, "Send either a single file or a folder, not both")

    if files:
        if paths and len(paths) != len(files):
            raise HTTPException(400, "paths must have one entry per file")
        if len(files) > _MAX_IMPORT_FILES:
            raise HTTPException(413, f"Too many files (limit {_MAX_IMPORT_FILES})")
        uploads: list = []
        total = 0
        for i, f in enumerate(files):
            # The cap is on the whole pick, not each file: a vault is many small
            # notes, and per-file limits would let the sum run unbounded.
            raw = f.file.read(_MAX_IMPORT_BYTES + 1 - total)
            total += len(raw)
            if total > _MAX_IMPORT_BYTES:
                raise HTTPException(413, "Folder is too large")
            # Prefer the browser-reported path; fall back to the filename, which
            # is all a client that sent no paths can offer.
            uploads.append((paths[i] if paths else (f.filename or ""), raw))
        # No "empty folder" check here: a non-empty `files` always yields an
        # upload, and a pick with no markdown in it is `_parse_folder_upload`'s
        # to reject, with a message that says so.
        records, fmt = _parse_folder_upload(uploads)
    else:
        if file is None:
            raise HTTPException(400, "No file uploaded")
        data = file.file.read(_MAX_IMPORT_BYTES + 1)
        if len(data) > _MAX_IMPORT_BYTES:
            raise HTTPException(413, "File is too large")
        if not data:
            raise HTTPException(400, "Empty file")
        records, fmt = _parse_upload(file.filename, data)
    # JSON and YAML frontmatter can both spell half a surrogate pair ("\ud800"),
    # which can't be stored as UTF-8.
    if holds_lone_surrogate(records):
        raise HTTPException(400, NOT_UNICODE)
    # The same per-page cap a save through the editor has.
    for rec in records:
        if len(rec["body"] or "") > WIKI_BODY_MAX_LENGTH:
            raise HTTPException(
                422,
                f"Page {rec['title']!r} is too long to import "
                f"(limit {WIKI_BODY_MAX_LENGTH:,} characters)",
            )
        try:
            rec["session_date"] = check_session_date(rec["session_date"])
        except HTTPException as exc:
            raise HTTPException(400, f"Page {rec['title']!r}: {exc.detail}") from None

    if not records:
        raise HTTPException(400, "No pages found to import")

    # Map every foreign source_key to the final title we assign, so internal
    # links remap correctly even when an import-set title collides with itself.
    key_to_title: dict = {}
    for rec in records:
        key_to_title[rec["source_key"]] = rec["title"]

    # Create parents before children so each child can reference its parent's id.
    # Resolve through the same index the ordering used, so a frontmatter
    # `parent: <slug>` finds the record it names.
    by_key = _parent_index(records)
    key_to_id: dict = {}
    # One query for the campaign's slugs, not one per page per suffix tried:
    # an import of many same-titled pages probed its way up `-2`, `-3`, ...
    # for each one in turn.
    unique_slug = SlugAllocator(db, campaign_id)
    secrets = campaign_secrets(db, c)
    created = []
    created_records = []
    for rec in _order_parents_first(records):
        parent = by_key.get(rec["parent_key"]) if rec["parent_key"] else None
        # A page naming its own slug as its parent must not parent itself.
        parent_id = (
            key_to_id.get(parent["source_key"])
            if parent is not None and parent is not rec
            else None
        )
        page = WikiPage(
            campaign_id=campaign_id,
            title=rec["title"],
            slug=unique_slug(slugify(rec["title"])),
            # Its ||secrets|| become the importing GM's, as if they had typed them.
            body=save_body(secrets, None, _remap_links(rec["body"], key_to_title), current_user),
            visibility=rec["visibility"],
            page_type=rec["page_type"],
            session_date=rec["session_date"],
            icon=rec["icon"],
            icon_color=rec["icon_color"],
            parent_id=parent_id,
            created_by_id=current_user.id,
        )
        db.add(page)
        db.flush()
        key_to_id[rec["source_key"]] = page.id
        created.append(page)
        created_records.append((rec, page))

    # Map pages' pictures and pins, once every page they may point at exists.
    # A pin's target is a key like `parent:` is, so it resolves the same way.
    def page_id_for(key: str):
        rec = by_key.get(key)
        return key_to_id.get(rec["source_key"]) if rec is not None else None

    for rec, page in created_records:
        apply_imported_map(db, campaign_id, page, rec, page_id_for, current_user)
    db.flush()

    # Rebuild links after all pages exist so cross-references resolve to real
    # targets instead of spawning stubs.
    # One resolver for every page, rather than a query for the campaign's
    # pages per page imported.
    resolve = LinkResolver(db, campaign_id)
    for page in created:
        rebuild_links(db, c, page, current_user, resolve)

    db.commit()
    for page in created:
        db.refresh(page)
    return {
        "imported": len(created),
        "format": fmt,
        "pages": [_page_summary(p) for p in created],
    }

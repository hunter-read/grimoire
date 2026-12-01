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
"""

import io
import json
import lzma
import re
import zipfile
import zlib
from typing import Any, Optional

from fastapi import Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session
from fastapi.responses import Response

from ...http_headers import content_disposition
from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...models import WikiPage
from ...services import untrusted_yaml
from ...unicode_guard import holds_lone_surrogate
from ._helpers import (
    assert_can_manage,
    can_view,
    get_campaign_or_404,
    strip_gm_secrets,
)
from ._schemas import WIKI_BODY_MAX_LENGTH, clean_icon_color
from ._wiki_map_io import (
    apply_imported_map,
    clean_import_id,
    clean_import_pins,
    export_pins,
    pins_frontmatter,
    pins_markdown,
)
from ._wiki_helpers import PageAccess, SlugAllocator
from ._wiki_import_models import Bundle, LkPage, LkResource, validate_import
from ._wiki_maps import MAP_PAGE_TYPE, resolve_page_map
from .wiki import (
    _page_summary,
    rebuild_links,
    slugify,
)
from ...text.wikilinks import build_target, clean_title, parse_target, sub_links

BUNDLE_VERSION = 1
_MAX_IMPORT_BYTES = 25 * 1024 * 1024  # 25 MB — bounds a single in-memory read.
# A folder pick arrives as loose files, so the count needs its own ceiling:
# 25 MB of markdown is a lot of notes, but a vault can still hold more files
# than we want to open in one request.
_MAX_IMPORT_FILES = 2000

# LegendKeeper wraps page bodies in <div class='lk-tab' id='...'>...</div> and
# emits secret/special blocks as <div data-node-type=...>...</div>. Internal page
# links are <a href="<id>.html">Label</a>. (Mirrors curiousCephalopod/lk-import.)
_LK_WRAP_RE = re.compile(r"<div class=['\"]lk-tab['\"][^>]*>(.*)</div>\s*$", re.DOTALL)
_LK_SPECIAL_RE = re.compile(r"<div data-node-type[^>]*>.*?</div>", re.DOTALL)
# A markdown link to a LegendKeeper page, as markdownify renders the original
# <a href="<id>.html">: [label](<id>.html). The id may be percent/relative-pathed.
# The label holds no `[` and the target no `](`, so a match attempt stops at the
# next link instead of scanning on to the end of the page.
_MD_LK_LINK_RE = re.compile(r"\[([^\]\[]*)\]\(((?:[^)\]]|\](?!\())*?)\.html\)")

# Frontmatter keys we read/write. Anything else in a foreign file is ignored.
_FM_KEYS = (
    "title", "visibility", "parent", "icon", "icon_color", "page_type", "session_date",
    "map", "map_file", "pins",
)
_PAGE_TYPES = ("note", "session", MAP_PAGE_TYPE)
_VALID_VIS = ("gm", "group", "members")


def _safe_icon_color(value) -> str | None:
    """An imported icon tint, or None when absent/not an accepted value."""
    if not isinstance(value, str):
        return None
    try:
        return clean_icon_color(value) or None
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# Export
# --------------------------------------------------------------------------- #


def _frontmatter(
    page: WikiPage, parent_slug, pins: Optional[list] = None, show_map: bool = True
) -> str:
    """A minimal YAML frontmatter block for a markdown export of a page."""
    lines = ["---", f"title: {_yaml_scalar(page.title)}", f"visibility: {page.visibility}"]
    if parent_slug:
        lines.append(f"parent: {_yaml_scalar(parent_slug)}")
    if page.icon:
        lines.append(f"icon: {_yaml_scalar(page.icon)}")
    if page.icon_color:
        lines.append(f"icon_color: {page.icon_color}")
    if page.page_type and page.page_type != "note":
        lines.append(f"page_type: {page.page_type}")
    if page.session_date:
        lines.append(f"session_date: {page.session_date}")
    if page.page_type == MAP_PAGE_TYPE:
        if page.map_id and show_map:
            lines.append(f"map: {page.map_id}")
        if page.map_file_id and show_map:
            lines.append(f"map_file: {page.map_file_id}")
        if pins:
            lines.append(f"pins: {pins_frontmatter(pins)}")
    lines.append("---")
    return "\n".join(lines)


def _yaml_scalar(value: str) -> str:
    """Quote a scalar if it could be misread by a YAML parser."""
    s = value or ""
    if s == "" or re.search(r"[:#\[\]{}&*!|>'\"%@`]", s) or s.strip() != s:
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return s


def _tree_order(pages: list) -> list:
    """Return (page, depth) pairs in sidebar order: depth-first, children after
    their parent, siblings by sort_order then title.

    `pages` is already sorted that way among siblings, so a single pass per
    parent preserves it. A page whose parent isn't in the list (filtered out by
    visibility, for a non-owner export) is treated as a root so it can't be lost.
    """
    ids = {p.id for p in pages}
    children: dict = {}
    for p in pages:
        parent = p.parent_id if p.parent_id in ids else None
        children.setdefault(parent, []).append(p)
    out: list = []
    # Iterative walk, so a pathologically deep tree can't blow the stack.
    stack = [(p, 0) for p in reversed(children.get(None, []))]
    seen = set()
    while stack:
        page, depth = stack.pop()
        if page.id in seen:
            continue
        seen.add(page.id)
        out.append((page, depth))
        stack.extend((c, depth + 1) for c in reversed(children.get(page.id, [])))
    return out


def _shift_headings(body: str, by: int) -> str:
    """Push every ATX heading in `body` down `by` levels, capped at 6.

    Keeps a combined export's outline coherent: each page's own `#` headings sit
    below the heading we give the page itself. Fenced code blocks are skipped so
    a `# comment` inside one isn't mistaken for a heading.
    """
    if by <= 0:
        return body
    out = []
    fence = None
    for line in (body or "").splitlines():
        stripped = line.lstrip()
        marker = stripped[:3]
        if marker in ("```", "~~~"):
            if fence is None:
                fence = marker
            elif stripped.startswith(fence):
                fence = None
            out.append(line)
            continue
        m = re.match(r"^(#{1,6})(\s+.*)$", line) if fence is None else None
        out.append(f"{'#' * min(6, len(m.group(1)) + by)}{m.group(2)}" if m else line)
    return "\n".join(out)


def _combined_markdown(campaign_name: str, ordered: list, body_of, locations_of=None) -> str:
    """One markdown document holding every page, nested by heading level.

    ``locations_of`` gives a map page's pins as a markdown list, set under the
    page's own text.
    """
    parts = [f"# {campaign_name}\n"]
    for page, depth in ordered:
        # Page titles start at H2 (H1 is the campaign) and follow the tree down
        # to the H6 floor, where deeper pages simply share a level.
        level = min(6, depth + 2)
        parts.append(f"{'#' * level} {page.title}\n")
        body = (body_of(page) or "").strip()
        if body:
            parts.append(_shift_headings(body, level) + "\n")
        locations = locations_of(page) if locations_of else ""
        if locations:
            parts.append(locations + "\n")
    return "\n".join(parts)


def export_wiki(
    campaign_id: str,
    format: str = Query("md", pattern="^(md|mdfile|json)$"),
    current_user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Export a campaign's wiki as a markdown zip, a single markdown file, or a
    JSON bundle.

    Available to any campaign viewer, not just the owner: a player who is leaving
    (or moving to another platform) can take their copy of the campaign with them.
    Deliberately still works on an archived campaign — archiving is exactly when
    someone wants their notes out — since exporting reads rather than writes.

    Everyone receives only what they can already see in the app: pages that fail
    ``page_visible`` are omitted entirely, and ``||GM secrets||`` are stripped
    from a player's bodies. The page filter now applies to the campaign owner
    too — since ``gm`` visibility means "author only", a GM is no more entitled
    to export a player's self-only note than to read it (issue #232). Secrets
    remain GM-only regardless of who authored the page holding them.
    """
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    is_gm = c.owner_id == current_user.id

    pages = db.query(WikiPage).filter_by(campaign_id=campaign_id).all()
    access = PageAccess(db, c, current_user, campaign_checked=True)
    pages = [p for p in pages if access.can_view(p)]
    pages.sort(key=lambda p: (p.sort_order or 0, (p.title or "").lower()))
    by_id = {p.id: p for p in pages}
    # A page's parent slug, used to round-trip nesting through the export.
    parent_slug = {
        p.id: (by_id[p.parent_id].slug if p.parent_id in by_id else None)
        for p in pages
    }
    base = slugify(c.name) or "campaign"

    # The GM's export is verbatim; a player's has GM secrets removed, the same
    # body they'd see in the reader.
    def body_of(p) -> str:
        return (p.body or "") if is_gm else strip_gm_secrets(p.body or "")

    # Map pages' pins, as this reader may see them, with targets as slugs.
    slug_of = {p.id: p.slug for p in pages}
    pins_of = {
        p.id: export_pins(db, c, p, current_user, slug_of)
        for p in pages
        if p.page_type == MAP_PAGE_TYPE
    }
    # A map page's picture only if this reader may see it, as in the reader.
    map_hidden = {
        p.id
        for p in pages
        if p.page_type == MAP_PAGE_TYPE
        and (resolve_page_map(db, p, c, current_user) or {}).get("source") == "hidden"
    }

    if format == "json":
        bundle = {
            "grimoire_wiki_version": BUNDLE_VERSION,
            "campaign": c.name,
            "pages": [
                {
                    "title": p.title,
                    "slug": p.slug,
                    "body": body_of(p),
                    "visibility": p.visibility,
                    "page_type": p.page_type,
                    "session_date": p.session_date,
                    "icon": p.icon,
                    "icon_color": p.icon_color,
                    "parent": parent_slug[p.id],
                    **(
                        {
                            "map_id": None if p.id in map_hidden else p.map_id,
                            "map_file_id": None if p.id in map_hidden else p.map_file_id,
                            "pins": pins_of.get(p.id, []),
                        }
                        if p.page_type == MAP_PAGE_TYPE
                        else {}
                    ),
                }
                for p in pages
            ],
        }
        data = json.dumps(bundle, indent=2, ensure_ascii=False).encode("utf-8")
        return Response(
            content=data,
            media_type="application/json",
            headers={"Content-Disposition": content_disposition(f"{base}-wiki.json")},
        )

    if format == "mdfile":
        # One document, pages in sidebar order and nested by heading level. Not
        # a round-trip format (no frontmatter, so nothing to re-import from) —
        # it's for reading, printing, or pasting the whole wiki elsewhere.
        title_by_slug = {p.slug: p.title for p in pages}
        text = _combined_markdown(
            c.name,
            _tree_order(pages),
            body_of,
            lambda p: pins_markdown(pins_of.get(p.id, []), title_by_slug.get),
        )
        return Response(
            content=text.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": content_disposition(f"{base}-wiki.md")},
        )

    # format == "md": a zip of one markdown file per page.
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        used = set()
        for p in pages:
            name = p.slug or slugify(p.title)
            fname = f"{name}.md"
            n = 2
            while fname in used:
                fname = f"{name}-{n}.md"
                n += 1
            used.add(fname)
            fm = _frontmatter(
                p, parent_slug[p.id], pins_of.get(p.id), show_map=p.id not in map_hidden
            )
            zf.writestr(fname, f"{fm}\n\n{body_of(p)}\n")
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition(f"{base}-wiki.zip")},
    )


# --------------------------------------------------------------------------- #
# Format parsers — each returns a list of records:
#   {title, body, visibility, icon, icon_color, page_type, session_date,
#    source_key, parent_key}
# `source_key` is whatever foreign id/title other records link to, used to remap
# internal links to the slugs we assign on import.
# --------------------------------------------------------------------------- #


def _record(title, body, *, visibility="gm", icon=None, icon_color=None, page_type="note",
            session_date=None, source_key=None, parent_key=None, map_id=None,
            map_file_id=None, pins=None):
    if visibility not in _VALID_VIS:
        visibility = "gm"
    if page_type not in _PAGE_TYPES:
        page_type = "note"
    is_map = page_type == MAP_PAGE_TYPE
    title = (title or "").strip() or "Untitled"
    return {
        # Links in the other records name it by its source key, which keeps the
        # title as written; `_remap_links` points them at the cleaned one.
        "title": clean_title(title) or "Untitled",
        "body": body or "",
        "visibility": visibility,
        "icon": icon if isinstance(icon, str) and icon else None,
        # Imported files are untrusted: drop a tint we wouldn't accept over the
        # API rather than letting it reach the DB (and then a style attribute).
        "icon_color": _safe_icon_color(icon_color),
        "page_type": page_type,
        "session_date": session_date or None,
        "source_key": source_key if source_key is not None else title,
        # The source_key of the record this one nests under (None = top level).
        "parent_key": parent_key or None,
        # A map page's picture and pins; see _wiki_map_io.
        "map_id": clean_import_id(map_id) if is_map else None,
        "map_file_id": clean_import_id(map_file_id) if is_map else None,
        "pins": clean_import_pins(pins) if is_map else [],
    }


def _split_frontmatter(text: str) -> tuple:
    """Return (frontmatter_dict, body). Frontmatter is the simple `key: value`
    subset we emit; we don't pull a full YAML parser in for this."""
    if not text.startswith("---"):
        return {}, text
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.DOTALL)
    if not m:
        return {}, text
    fm = {}
    for line in m.group(1).splitlines():
        if ":" not in line:
            continue
        key, _, val = line.partition(":")
        key = key.strip()
        if key not in _FM_KEYS:
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        fm[key] = val
    return fm, m.group(2)


def parse_markdown_file(
    name: str, text: str, folder_key: str | None = None, folder_title: str | None = None
) -> dict:
    """A single markdown file → one record. Title: frontmatter → first `#` → filename.

    `folder_key` is the key of the folder page this file sits in (see
    `_folder_records`), used as the parent when the file's own frontmatter
    doesn't name one. Explicit `parent:` frontmatter always wins, so Grimoire's
    own flat zip export still round-trips its nesting exactly.

    `folder_title` names the folder a generic `index.md` / `_index.md` stands
    for, and is used as a last-resort title so such a page reads as "Places"
    rather than "index".
    """
    fm, body = _split_frontmatter(text)
    title = fm.get("title")
    if not title:
        heading = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        if heading:
            title = heading.group(1).strip()
    if not title and folder_title:
        title = folder_title
    if not title:
        title = re.sub(r"\.(md|markdown|txt)$", "", name, flags=re.IGNORECASE)
        # Both separators, so a hand-built Windows archive doesn't leave the
        # folder path sitting in the page title.
        title = title.replace("\\", "/").rsplit("/", 1)[-1]
    return _record(
        title,
        body,
        visibility=fm.get("visibility", "gm"),
        parent_key=fm.get("parent") or folder_key,
        icon=fm.get("icon"),
        icon_color=fm.get("icon_color"),
        page_type=fm.get("page_type", "note"),
        session_date=fm.get("session_date"),
        map_id=fm.get("map"),
        map_file_id=fm.get("map_file"),
        pins=fm.get("pins"),
    )


def parse_grimoire_bundle(obj: dict) -> list:
    bundle = validate_import(Bundle, obj, "wiki export")
    records = []
    for p in bundle.pages:
        records.append(
            _record(
                p.title,
                p.body,
                visibility=p.visibility or "gm",
                parent_key=p.parent,
                icon=p.icon,
                icon_color=p.icon_color,
                page_type=p.page_type or "note",
                session_date=p.session_date,
                source_key=p.slug or p.title,
                map_id=p.map_id,
                map_file_id=p.map_file_id,
                pins=p.pins,
            )
        )
    return records


def _looks_like_lk_page(obj: dict) -> bool:
    return isinstance(obj, dict) and "name" in obj and "documents" in obj


def lk_to_markdown(html: str, id_to_title: dict) -> str:
    """Convert a LegendKeeper HTML page body to markdown.

    `id_to_title` maps LegendKeeper page ids to titles so internal links
    (`<a href="<id>.html">`) resolve to `[[Title]]`; unknown targets fall back to
    their visible label.
    """
    from markdownify import markdownify

    content = _text_of(html)
    wrap = _LK_WRAP_RE.search(content.strip())
    if wrap:
        content = wrap.group(1)
    content = _LK_SPECIAL_RE.sub("", content)

    md = markdownify(content, heading_style="ATX", bullets="-")

    # markdownify turns <a href="<id>.html">Label</a> into [Label](<id>.html).
    # Rewrite those to [[Title]] / [[Title|Label]] now that bracket-escaping is done.
    def _link(m):
        label = m.group(1).strip()
        target_id = m.group(2).rsplit("/", 1)[-1]
        title = id_to_title.get(target_id) or label
        if not title:
            return label
        if not label or title == label:
            return f"[[{title}]]"
        return f"[[{title}|{label}]]"

    md = _MD_LK_LINK_RE.sub(_link, md)
    return re.sub(r"\n{3,}", "\n\n", md).strip()


# A ProseMirror document is a free-form tree from an untrusted file: a value of
# the wrong type is read as empty rather than trusted.
def _list_of(value) -> list:
    return value if isinstance(value, list) else []


def _dict_of(value) -> dict:
    return value if isinstance(value, dict) else {}


def _text_of(value) -> str:
    return value if isinstance(value, str) else ""


def _pm_inline(nodes, id_to_title: dict) -> str:
    """Render an array of ProseMirror inline nodes (text / mention) to markdown."""
    out = []
    for n in _list_of(nodes):
        if not isinstance(n, dict):
            continue
        ntype = n.get("type")
        if ntype == "text":
            text = _text_of(n.get("text"))
            node_marks = [m for m in _list_of(n.get("marks")) if isinstance(m, dict)]
            marks = {_text_of(m.get("type")) for m in node_marks}
            # Order matters so wrappers nest predictably: code first, then emphasis.
            if "code" in marks:
                text = f"`{text}`"
            if "strong" in marks:
                text = f"**{text}**"
            if "em" in marks:
                text = f"*{text}*"
            link = next((m for m in node_marks if m.get("type") == "link"), None)
            if link:
                href = _text_of(_dict_of(link.get("attrs")).get("href"))
                text = f"[{text}]({href})"
            out.append(text)
        elif ntype == "mention":
            # LK cross-reference to another resource — render as a [[wiki link]].
            attrs = _dict_of(n.get("attrs"))
            label = _text_of(attrs.get("text")).strip()
            target_id = _text_of(attrs.get("documentId")) or _text_of(attrs.get("id"))
            title = id_to_title.get(target_id) or label
            if title:
                out.append(f"[[{title}]]" if title == label or not label else f"[[{title}|{label}]]")
            elif label:
                out.append(label)
        elif ntype == "hardBreak":
            out.append("  \n")
    return "".join(out)


def _pm_table(node, id_to_title: dict) -> str:
    """Render a ProseMirror table node as a GitHub-flavored markdown table.

    Cell content is flattened to a single line (markdown tables can't hold block
    structure); the first row is treated as the header.
    """
    rows = []
    for row in _list_of(node.get("content")):
        if not isinstance(row, dict) or row.get("type") != "tableRow":
            continue
        cells = []
        for cell in _list_of(row.get("content")):
            if not isinstance(cell, dict):
                continue
            # Flatten each cell's block children into one inline string.
            parts = [
                _pm_inline(block.get("content"), id_to_title)
                for block in _list_of(cell.get("content"))
                if isinstance(block, dict)
            ]
            cells.append(" ".join(p for p in parts if p).replace("|", "\\|").strip())
        if cells:
            rows.append(cells)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for r in rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def _pm_block(node, id_to_title: dict, depth: int = 0) -> str:
    """Render one ProseMirror block node to markdown."""
    if not isinstance(node, dict):
        return ""
    ntype = node.get("type")
    content = _list_of(node.get("content"))
    attrs = _dict_of(node.get("attrs"))
    if ntype == "paragraph":
        return _pm_inline(content, id_to_title)
    if ntype == "heading":
        level = attrs.get("level", 1)
        if isinstance(level, bool) or not isinstance(level, int):
            level = 1
        return f"{'#' * max(1, min(6, level))} {_pm_inline(content, id_to_title)}"
    if ntype == "blockquote":
        inner = "\n".join(_pm_block(c, id_to_title, depth) for c in content)
        return "\n".join(f"> {line}" for line in inner.splitlines())
    if ntype == "codeBlock":
        lang = _text_of(attrs.get("language"))
        return f"```{lang}\n{_pm_inline(content, id_to_title)}\n```"
    if ntype in ("bulletList", "orderedList"):
        ordered = ntype == "orderedList"
        items = []
        for i, item in enumerate(content, start=1):
            marker = f"{i}." if ordered else "-"
            body = "\n".join(
                _pm_block(c, id_to_title, depth + 1)
                for c in _list_of(_dict_of(item).get("content"))
                if isinstance(c, dict)
            )
            indent = "  " * depth
            first, *rest = body.split("\n") if body else [""]
            lines = [f"{indent}{marker} {first}"]
            lines += [f"{indent}  {r}" for r in rest]
            items.append("\n".join(lines))
        return "\n".join(items)
    if ntype == "table":
        return _pm_table(node, id_to_title)
    if ntype == "horizontalRule":
        return "---"
    # Unknown block: best-effort flatten of any inline children.
    return _pm_inline(content, id_to_title)


def pm_to_markdown(doc, id_to_title: dict) -> str:
    """Convert a ProseMirror document ({"type":"doc","content":[...]}) to markdown."""
    if not isinstance(doc, dict):
        return ""
    blocks = [
        _pm_block(b, id_to_title)
        for b in _list_of(doc.get("content"))
        if isinstance(b, dict)
    ]
    md = "\n\n".join(b for b in blocks if b.strip())
    return re.sub(r"\n{3,}", "\n\n", md).strip()


def _lk_bundle_id_to_title(resources: list[LkResource]) -> dict:
    """Map a bundle resource id (and its document ids) to the resource title."""
    mapping = {}
    for r in resources:
        title = (r.name or "").strip()
        if r.id:
            mapping[r.id] = title
        for doc in r.documents:
            if doc.id:
                mapping[doc.id] = title
    return mapping


def _looks_like_lk_bundle(obj) -> bool:
    return (
        isinstance(obj, dict)
        and isinstance(obj.get("resources"), list)
        and any(_looks_like_lk_resource(r) for r in obj["resources"])
    )


def _looks_like_lk_resource(obj) -> bool:
    return isinstance(obj, dict) and "name" in obj and "documents" in obj and "id" in obj


def parse_lk_bundle(obj: dict) -> list:
    """A LegendKeeper bundle ({"resources":[...]}) → records, preserving hierarchy.

    Each resource's first document holds a ProseMirror body; `parentId` links a
    resource to its container, which we carry as the record's `parent_key`.
    """
    resources = [
        validate_import(LkResource, r, "LegendKeeper export")
        for r in obj.get("resources", [])
        if _looks_like_lk_resource(r)
    ]
    id_to_title = _lk_bundle_id_to_title(resources)
    records = []
    for r in resources:
        if r.isHidden:
            # LK-hidden resources aren't shown to players; skip rather than import.
            continue
        doc_content = r.documents[0].content if r.documents else None
        body = pm_to_markdown(doc_content, id_to_title) if isinstance(doc_content, dict) else ""
        records.append(
            _record(
                r.name,
                body,
                icon=None,
                source_key=r.id or r.name,
                parent_key=r.parentId,
            )
        )
    return records


def parse_lk_pages(objs: list) -> list:
    """LegendKeeper page JSON objects → records (flat; LK hierarchy ignored)."""
    pages = [
        validate_import(LkPage, o, "LegendKeeper export") for o in objs if _looks_like_lk_page(o)
    ]
    id_to_title = {p.id: (p.name or "").strip() for p in pages if p.id}
    records = []
    for p in pages:
        html = p.documents[0].content if p.documents else ""
        records.append(
            _record(
                p.name,
                lk_to_markdown(html, id_to_title),
                source_key=p.id or p.name,
            )
        )
    return records


# --------------------------------------------------------------------------- #
# Import
# --------------------------------------------------------------------------- #


def _records_from_json_obj(obj) -> tuple:
    """Return (records, format_label) for a parsed JSON payload."""
    if isinstance(obj, dict) and "grimoire_wiki_version" in obj:
        return parse_grimoire_bundle(obj), "grimoire-json"
    if _looks_like_lk_bundle(obj):
        return parse_lk_bundle(obj), "legendkeeper"
    if isinstance(obj, list) and obj and all(_looks_like_lk_page(o) for o in obj):
        return parse_lk_pages(obj), "legendkeeper"
    if _looks_like_lk_page(obj):
        return parse_lk_pages([obj]), "legendkeeper"
    raise HTTPException(400, "Unrecognised JSON format")


def _folder_key(path: str) -> str:
    """The source_key of the page standing for the zip folder at `path`.

    The `folder:` prefix keeps it out of the title namespace `_remap_links`
    matches [[wikilinks]] against, so a folder can share a name with a page
    without hijacking links to it.
    """
    return f"folder:{path}"


def _md_folder(filename: str) -> str:
    """The zip-relative folder holding `filename`, without a trailing slash.

    Zip entries always use `/`, but an archive built on Windows by hand can carry
    `\\` separators, so both are normalised. A leading `./` and any `..` segment
    are dropped: folder names only ever become page titles here, never paths, but
    normalising keeps a crafted archive from producing pages titled `..`.
    """
    parts = [
        seg.strip()
        for seg in filename.replace("\\", "/").split("/")[:-1]
        if seg.strip() not in ("", ".", "..")
    ]
    return "/".join(parts)


def _is_folder_index(filename: str, folder: str) -> bool:
    """Whether `filename` is the page that stands for its own folder.

    Two conventions are honoured: Obsidian's folder note (`Places/Places.md`) and
    the web's `index.md` / `_index.md` (Hugo). Such a file becomes the folder page
    itself rather than a child of a near-duplicate.
    """
    if not folder:
        return False
    base = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = re.sub(r"\.(md|markdown|txt)$", "", base, flags=re.IGNORECASE)
    return stem.lower() in ("index", "_index", folder.rsplit("/", 1)[-1].lower())


def _folder_records(folders: set, claimed: set) -> list:
    """Placeholder records for the folders that no file already stands for.

    Each is an empty page titled after its folder, parented to the record for its
    own parent folder, so `Places/Cities/Waterdeep.md` nests three deep. Every
    ancestor is included even when the archive has no file directly inside it
    (`Places/Cities/` with nothing in `Places/`), since a missing rung would
    otherwise flatten the branch. Folders in `claimed` already have a real page
    holding their key, so they're skipped - including when they turn up only as
    an ancestor of a deeper folder.
    """
    needed: set = set()
    for folder in folders:
        parts = folder.split("/")
        for i in range(1, len(parts) + 1):
            needed.add("/".join(parts[:i]))
    needed -= claimed
    return [
        _record(
            path.rsplit("/", 1)[-1],
            "",
            source_key=_folder_key(path),
            parent_key=_folder_key(path.rsplit("/", 1)[0]) if "/" in path else None,
        )
        for path in sorted(needed)
    ]


class _Foldered:
    """Collects markdown records that carry a path, deriving nesting from it.

    Shared by the two sources that know where a file sat: a zip's entry names
    and a browser folder upload's `webkitRelativePath`. Both hand paths to `add`
    in whatever order they arrive; `records` then prefixes the folder pages the
    set needs, so nesting comes out the same either way.
    """

    def __init__(self) -> None:
        self.md: list = []
        # Folders a markdown file lives in, and those a file already stands for.
        self.folders: set = set()
        self.claimed: dict = {}

    def add(self, path: str, text: str) -> dict:
        folder = _md_folder(path)
        # A folder note stands in for its own folder, so it hangs off the folder
        # above instead. First one wins if a folder has several.
        is_index = _is_folder_index(path, folder) and folder not in self.claimed
        own = folder.rsplit("/", 1)[0] if is_index and "/" in folder else folder
        if is_index and "/" not in folder:
            own = ""
        rec = parse_markdown_file(
            path,
            text,
            folder_key=_folder_key(own) if own else None,
            folder_title=folder.rsplit("/", 1)[-1] if is_index else None,
        )
        if is_index:
            self.claimed[folder] = rec
        if folder:
            self.folders.add(folder)
        self.md.append(rec)
        return rec

    def records(self) -> list:
        """The collected records, with a folder page ahead of each set needing one."""
        # A folder note answers to its folder's key, so that folder's other files
        # nest under it and no placeholder is synthesized for it.
        for folder, rec in self.claimed.items():
            rec["source_key"] = _folder_key(folder)
        return _folder_records(self.folders, set(self.claimed)) + self.md


# What opening an uploaded zip, or reading one of its members, can raise:
# RuntimeError for an encrypted member, NotImplementedError for a compression
# method zipfile lacks (Deflate64, ...), UnicodeDecodeError (a ValueError) for
# an entry name flagged UTF-8 that isn't, and the rest for a corrupt archive -
# a bad CRC, a broken compressed stream, a negative or impossible offset, or
# data that ends early.
_ZIP_READ_ERRORS = (
    zipfile.BadZipFile,
    RuntimeError,
    NotImplementedError,
    ValueError,
    OSError,
    EOFError,
    zlib.error,
    lzma.LZMAError,
)
ZIP_MEMBER_UNREADABLE = "A file in that archive is encrypted or damaged"
NOT_UNICODE = "That file holds text that is not valid Unicode"


def _records_from_zip(data: bytes) -> tuple:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except _ZIP_READ_ERRORS as exc:
        raise HTTPException(400, "File is not a valid zip archive") from exc

    foldered = _Foldered()
    lk_objs: list = []
    bundle = None
    # Only the compressed upload is capped on the way in, and a small zip can
    # inflate to gigabytes. So the same limits a folder import has apply to what
    # comes out: a file count, and a running total of decompressed bytes,
    # checked against each entry's declared size before it is inflated and
    # enforced on the bytes actually read in case the declaration lies.
    entries = 0
    remaining = _MAX_IMPORT_BYTES
    with zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            fn = info.filename
            base = fn.replace("\\", "/").rsplit("/", 1)[-1].lower()
            if base.startswith(".") or base == "index.json":
                continue
            entries += 1
            if entries > _MAX_IMPORT_FILES:
                raise HTTPException(413, f"Too many files (limit {_MAX_IMPORT_FILES})")
            if info.file_size > remaining:
                raise HTTPException(413, "Archive is too large once unpacked")
            try:
                with zf.open(info) as fh:
                    raw = fh.read(remaining + 1)
            except _ZIP_READ_ERRORS as exc:
                raise HTTPException(400, ZIP_MEMBER_UNREADABLE) from exc
            if len(raw) > remaining:
                raise HTTPException(413, "Archive is too large once unpacked")
            remaining -= len(raw)
            if base.endswith((".md", ".markdown", ".txt")):
                foldered.add(fn, raw.decode("utf-8", "replace"))
            elif base.endswith(".json"):
                try:
                    obj = _load_json(raw)
                except ValueError:
                    continue
                if isinstance(obj, dict) and "grimoire_wiki_version" in obj:
                    bundle = obj
                elif _looks_like_lk_bundle(obj):
                    return parse_lk_bundle(obj), "legendkeeper"
                elif _looks_like_lk_page(obj):
                    lk_objs.append(obj)

    if foldered.md:
        return foldered.records(), "markdown"
    if lk_objs:
        return parse_lk_pages(lk_objs), "legendkeeper"
    if bundle is not None:
        return parse_grimoire_bundle(bundle), "grimoire-json"
    raise HTTPException(400, "Zip contains no importable wiki files")


def _parse_upload(filename: Optional[str], data: bytes) -> tuple:
    name = (filename or "").lower()
    if name.endswith(".zip") or data[:2] == b"PK":
        return _records_from_zip(data)
    if name.endswith((".md", ".markdown", ".txt")):
        return [parse_markdown_file(filename or "", data.decode("utf-8", "replace"))], "markdown"
    # Default (incl. .lk, which LegendKeeper exports as a JSON bundle): JSON.
    try:
        obj = _load_json(data)
    except ValueError:
        raise HTTPException(400, "File is not valid JSON, markdown, or a zip archive")
    return _records_from_json_obj(obj)


def _load_json(raw: bytes) -> Any:
    """Parse an uploaded JSON file, or raise ValueError if it can't be read.

    JSON nested too deeply is unreadable too: past the interpreter's recursion
    limit the parser raises RecursionError rather than a decode error, and
    anything nested deeper than ``untrusted_yaml.MAX_DEPTH`` would run the page
    converters, which recurse through the document, out of stack instead.
    """
    try:
        obj = json.loads(raw.decode("utf-8", "replace"))
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if untrusted_yaml.too_deep(obj):
        raise ValueError("nested too deeply")
    return obj


def _parse_folder_upload(uploads: list) -> tuple:
    """Records for a picked folder: `[(path, bytes)]` → the same shape a zip gives.

    A browser folder pick hands us each file separately with its path in
    `webkitRelativePath`, so the archive step a zip would provide is missing but
    the paths are identical in meaning. Only markdown is taken: a folder is a
    vault, and a stray `.json` in one is far more likely to be a settings file
    (`.obsidian/app.json`) than a wiki bundle someone meant to merge in.

    The whole pick lands in one request so links and nesting resolve in a single
    pass, exactly as they do for a zip.
    """
    foldered = _Foldered()
    for path, raw in uploads:
        segments = (path or "").replace("\\", "/").split("/")
        base = segments[-1].lower()
        if not base.endswith((".md", ".markdown", ".txt")):
            continue
        # Any dot segment, not just a dotfile: a picked vault brings its whole
        # `.obsidian/` along, and its templates are markdown too.
        if any(seg.startswith(".") for seg in segments):
            continue
        foldered.add(path, raw.decode("utf-8", "replace"))
    if not foldered.md:
        raise HTTPException(400, "Folder contains no markdown files to import")
    return foldered.records(), "markdown"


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
    """Import wiki pages from a file, or from a whole picked folder (owner only).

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
            body=_remap_links(rec["body"], key_to_title),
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
    for page in created:
        rebuild_links(db, c, page, current_user)

    db.commit()
    for page in created:
        db.refresh(page)
    return {
        "imported": len(created),
        "format": fmt,
        "pages": [_page_summary(p) for p in created],
    }

"""Export handler for the campaign wiki: a markdown zip, a single markdown file,
or a Grimoire JSON bundle. See ``wiki_io`` for the formats and the import side.
"""

import datetime
import io
import json
import re
import zipfile
from typing import Optional

from fastapi import Depends, HTTPException, Query
from sqlalchemy.orm import Session
from fastapi.responses import Response

from ...http_headers import content_disposition
from ...auth import CurrentUser, get_current_user
from ...config import get_db
from ...models import WikiPage
from ._helpers import can_view, get_campaign_or_404, campaign_secrets
from ._wiki_fog import fog_columns
from ._wiki_map_io import export_pins, pins_frontmatter, pins_markdown
from ._wiki_helpers import PageAccess
from ._wiki_maps import MAP_PAGE_TYPE, resolve_page_map
from .wiki import slugify


BUNDLE_VERSION = 1


# Bytes of a page's name a file in the zip keeps, leaving room under the 255 most
# filesystems allow for "-2" and ".md". The page's title is in its frontmatter.
_MAX_STEM_BYTES = 240


def _file_stem(slug: str) -> str:
    return slug.encode("utf-8")[:_MAX_STEM_BYTES].decode("utf-8", "ignore") or "page"


def _frontmatter(
    page: WikiPage,
    parent_slug,
    pins: Optional[list] = None,
    show_map: bool = True,
    fog: Optional[dict] = None,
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
    if session_date := _exported_date(page):
        lines.append(f"session_date: {session_date}")
    if page.page_type == MAP_PAGE_TYPE:
        if page.map_id and show_map:
            lines.append(f"map: {page.map_id}")
        if page.map_file_id and show_map:
            lines.append(f"map_file: {page.map_file_id}")
        if pins:
            lines.append(f"pins: {pins_frontmatter(pins)}")
        if fog:
            lines.append(f"fog: {pins_frontmatter(fog)}")
    lines.append("---")
    return "\n".join(lines)


def _exported_date(page: WikiPage) -> Optional[str]:
    """The page's session date, if it is one: an older version stored whatever it
    was sent, which could add lines to the front matter and couldn't be imported.
    One it took in another form, such as ``20260101``, is written out in full."""
    try:
        return datetime.date.fromisoformat(page.session_date or "").isoformat()
    except ValueError:
        return None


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
    ``page_visible`` are omitted entirely, and so is every ``||secret||`` that
    isn't theirs to read. The page filter now applies to the campaign owner
    too — since ``gm`` visibility means "author only", a GM is no more entitled
    to export a player's self-only note than to read it (issue #232).
    """
    c = get_campaign_or_404(db, campaign_id)
    if not can_view(c, current_user, db):
        raise HTTPException(403, "Not a member of this campaign")
    secrets = campaign_secrets(db, c)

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

    # The same body they'd see in the reader.
    def body_of(p) -> str:
        return secrets.read(p.body, current_user.id)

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
        and (resolve_page_map(db, p, c, current_user) or {}).get("source") in ("hidden", "fogged")
    }
    # What has been revealed of each map, for the GMs.
    fog_of = {
        p.id: fog_columns(p.map_fog)
        for p in pages
        if p.page_type == MAP_PAGE_TYPE and access.runs_it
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
                    "session_date": _exported_date(p),
                    "icon": p.icon,
                    "icon_color": p.icon_color,
                    "parent": parent_slug[p.id],
                    **(
                        {
                            "map_id": None if p.id in map_hidden else p.map_id,
                            "map_file_id": None if p.id in map_hidden else p.map_file_id,
                            "pins": pins_of.get(p.id, []),
                            **({"fog": fog_of[p.id]} if fog_of.get(p.id) else {}),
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
            name = _file_stem(p.slug or slugify(p.title))
            fname = f"{name}.md"
            n = 2
            while fname in used:
                fname = f"{name}-{n}.md"
                n += 1
            used.add(fname)
            fm = _frontmatter(
                p,
                parent_slug[p.id],
                pins_of.get(p.id),
                show_map=p.id not in map_hidden,
                fog=fog_of.get(p.id),
            )
            zf.writestr(fname, f"{fm}\n\n{body_of(p)}\n")
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": content_disposition(f"{base}-wiki.zip")},
    )

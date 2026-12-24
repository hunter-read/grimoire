"""The record every wiki import format is parsed into, and the parsers for
Grimoire's own formats: a markdown file (with its frontmatter) and the JSON
bundle ``export_wiki`` writes.
"""

import re

from ._schemas import clean_icon_color
from ._wiki_map_io import clean_import_fog, clean_import_id, clean_import_pins
from ._wiki_import_models import Bundle, validate_import
from ._wiki_maps import MAP_PAGE_TYPE
from ...text.wiki_bodies import normalize_newlines
from ...text.wikilinks import MAX_TITLE_LENGTH, clean_title


# Frontmatter keys we read/write. Anything else in a foreign file is ignored.
_FM_KEYS = (
    "title", "visibility", "parent", "icon", "icon_color", "page_type", "session_date",
    "map", "map_file", "pins", "fog",
)
_PAGE_TYPES = ("note", "session", MAP_PAGE_TYPE)
_VALID_VIS = ("gm", "gms", "group", "members")


def _safe_icon_color(value) -> str | None:
    """An imported icon tint, or None when absent/not an accepted value."""
    if not isinstance(value, str):
        return None
    try:
        return clean_icon_color(value) or None
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# Format parsers — each returns a list of records:
#   {title, body, visibility, icon, icon_color, page_type, session_date,
#    source_key, parent_key}
# `source_key` is whatever foreign id/title other records link to, used to remap
# internal links to the slugs we assign on import.
# --------------------------------------------------------------------------- #


def _record(title, body, *, visibility="gm", icon=None, icon_color=None, page_type="note",
            session_date=None, source_key=None, parent_key=None, map_id=None,
            map_file_id=None, pins=None, fog=None):
    if visibility not in _VALID_VIS:
        visibility = "gm"
    if page_type not in _PAGE_TYPES:
        page_type = "note"
    is_map = page_type == MAP_PAGE_TYPE
    title = (title or "").strip() or "Untitled"
    return {
        # Links in the other records name it by its source key, which keeps the
        # title as written; `_remap_links` points them at the cleaned one, cut
        # to what a page's title can hold.
        "title": clean_title(title)[:MAX_TITLE_LENGTH].rstrip() or "Untitled",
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
        # A map page's picture, pins and fog; see _wiki_map_io.
        "map_id": clean_import_id(map_id) if is_map else None,
        "map_file_id": clean_import_id(map_file_id) if is_map else None,
        "pins": clean_import_pins(pins) if is_map else [],
        "fog": clean_import_fog(fog) if is_map else None,
    }


def _split_frontmatter(text: str) -> tuple:
    """Return (frontmatter_dict, body). Frontmatter is the simple `key: value`
    subset we emit; we don't pull a full YAML parser in for this.

    The text's line endings are made ``\\n`` first, so the body comes back that
    way too, front matter or not."""
    text = normalize_newlines(text)
    if not text.startswith("---"):
        return {}, text
    # The opening `---` line takes spaces and tabs only, not `\s`: a run of
    # newlines that `\s*` could end anywhere in would be retried from each.
    m = re.match(r"^---[ \t]*\n(.*?)\n---\s*\n?(.*)$", text, re.DOTALL)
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
        fog=fm.get("fog"),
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
                fog=p.fog,
            )
        )
    return records

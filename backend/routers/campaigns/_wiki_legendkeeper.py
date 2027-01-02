"""LegendKeeper wiki imports: legacy per-page JSON (HTML bodies) and the current
bundle export (ProseMirror bodies), both converted to markdown records.
"""

import re

from ._wiki_import_models import LkPage, LkResource, validate_import
from ._wiki_records import _record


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
# What markdownify puts a backslash in front of in ordinary text. A wiki link's
# title and label are read as they stand, so they are written without it.
_MD_ESCAPE_RE = re.compile(r"\\([*_])")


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
        label = _MD_ESCAPE_RE.sub(r"\1", m.group(1)).strip()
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

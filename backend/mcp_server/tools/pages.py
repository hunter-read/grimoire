"""Page tools: a book page's text, or the page itself as an image.

``view_page`` is where MCP differs most visibly from the REST API: a tool can
answer with an image content block, and a model that reads images sees the
page - its maps, stat blocks and tables - as a player would.
"""
from __future__ import annotations

import os
from typing import Any, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from ... import api_keys
from ._base import (
    ID_MAX_LENGTH,
    Tool,
    ToolContext,
    ToolOutput,
    fenced,
    image_block,
    inline,
    text_block,
)
from .library import load_book

MAX_PAGES_PER_READ = 10
READ_CHAR_LIMIT = 60_000
# Wide enough to read body text; a model shrinks anything much larger anyway.
VIEW_WIDTH = 1000
# The largest image file or comic page view_page sends as it is. It goes out
# whole, base64'd into one response; past this it is more than an assistant
# takes anyway.
VIEW_IMAGE_MAX_BYTES = 5 * 1024 * 1024
# The highest page number a tool takes, as for a bookmark in the REST API.
MAX_PAGE = 1_000_000


def _too_large() -> HTTPException:
    return HTTPException(
        400,
        f"This page is over {VIEW_IMAGE_MAX_BYTES // (1024 * 1024)} MB, too large to view "
        "here. Open it in Grimoire instead",
    )


class ReadPagesArgs(BaseModel):
    book_id: str = Field(max_length=ID_MAX_LENGTH, description="The book to read.")
    start_page: int = Field(ge=1, le=MAX_PAGE, description="First page to read.")
    end_page: Optional[int] = Field(
        None,
        ge=1,
        le=MAX_PAGE,
        description=f"Last page to read, at most {MAX_PAGES_PER_READ} pages after start_page. "
        "Leave out to read one page.",
    )


def read_pages(args: ReadPagesArgs, ctx: ToolContext) -> str:
    from ...routers.books.pages import get_page_text

    end = args.end_page or args.start_page
    if end < args.start_page:
        raise HTTPException(400, "end_page is before start_page")
    if end - args.start_page + 1 > MAX_PAGES_PER_READ:
        raise HTTPException(400, f"Read at most {MAX_PAGES_PER_READ} pages at a time")
    book = load_book(ctx, args.book_id)
    if book["page_count"] and args.start_page > book["page_count"]:
        raise HTTPException(400, f"{inline(book['title'])} has {book['page_count']} pages")
    end = min(end, book["page_count"] or end)

    parts = [f"{inline(book['title'])}, pages {args.start_page}-{end}:"]
    # Each page's text is cut inside its own fence, so a fence always closes.
    budget = READ_CHAR_LIMIT
    for page in range(args.start_page, end + 1):
        if budget <= 0:
            parts.append(f"\n[pages {page}-{end} not shown: over {READ_CHAR_LIMIT} characters]")
            break
        text = get_page_text(
            book_id=args.book_id, page_num=page, current_user=ctx.user, db=ctx.db
        )["text"].strip()
        parts.append(f"\n--- Page {page} ---")
        if text:
            parts.append(fenced(text, budget))
            budget -= len(text)
        else:
            parts.append("(no text on this page - it may be an image; try view_page)")
    return "\n".join(parts)


class ViewPageArgs(BaseModel):
    book_id: str = Field(max_length=ID_MAX_LENGTH, description="The book to look at.")
    page: int = Field(ge=1, le=MAX_PAGE, description="The page number.")


def _render(filepath: str, mime_type: str, page: int) -> tuple[bytes, str]:
    """One page as image bytes and their MIME type."""
    from ...indexer import comics
    from ...indexer.formats import is_comic_path, is_fitz_mime
    from ...indexer.thumbnails import archive_ext
    from ...render import pool as render_pool
    from ...render.ops import PageOutOfRange, RenderError

    if not os.path.exists(filepath):
        raise HTTPException(404, "The book's file is missing from the library")
    if is_comic_path(filepath):
        ext = archive_ext(filepath)
        found = comics.read_page(filepath, ext, page, cap=VIEW_IMAGE_MAX_BYTES)
        if found is None:
            if page <= comics.page_count(filepath, ext):
                raise _too_large()
            raise HTTPException(400, f"No page {page} in this archive")
        return found
    if mime_type.startswith("image/") and not is_fitz_mime(mime_type):
        if page != 1:
            raise HTTPException(400, "An image file has only one page")
        if os.path.getsize(filepath) > VIEW_IMAGE_MAX_BYTES:
            raise _too_large()
        with open(filepath, "rb") as fh:
            return fh.read(), mime_type
    if not is_fitz_mime(mime_type):
        raise HTTPException(400, "This book has no rendered pages; use read_pages instead")
    try:
        # Pillow's default WebP method (4), which this tool has always used:
        # an assistant is sent the image once, so smaller beats faster here.
        data = render_pool.render_page(filepath, page, VIEW_WIDTH, quality=80, method=4)
    except PageOutOfRange as e:
        raise HTTPException(400, f"This book has {e.page_count} pages") from None
    except RenderError:
        raise HTTPException(500, "This page could not be rendered") from None
    return data, "image/webp"


def view_page(args: ViewPageArgs, ctx: ToolContext) -> ToolOutput:
    from ...models import Book

    book = load_book(ctx, args.book_id)
    row: Any = ctx.db.query(Book.filepath, Book.mime_type).filter_by(id=args.book_id).first()
    data, mime_type = _render(row.filepath, row.mime_type or "", args.page)
    caption = f"{inline(book['title'])}, page {args.page}:"
    return [text_block(caption), image_block(data, mime_type)]


TOOLS = (
    Tool(
        name="read_pages",
        title="Read book pages",
        description=(
            "The text of one or more pages of a book, up to "
            f"{MAX_PAGES_PER_READ} at a time. Use it after search_library or get_book "
            "to read a rule or passage in full rather than from an excerpt."
        ),
        arguments=ReadPagesArgs,
        permission="books",
        level=api_keys.LEVEL_READ,
        run=read_pages,
    ),
    Tool(
        name="view_page",
        title="View a book page",
        description=(
            "A book page as an image, as it looks in print. Use it for maps, stat "
            "blocks, tables and art, or a page read_pages found no text on."
        ),
        arguments=ViewPageArgs,
        permission="books",
        level=api_keys.LEVEL_READ,
        run=view_page,
    ),
)

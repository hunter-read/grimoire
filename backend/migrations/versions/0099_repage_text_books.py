"""Books: text files indexed with Windows line endings are paged again

A .txt or .md file saved on Windows ends its lines with ``\\r\\n``. Pages are cut
at blank lines, which such a file seemed to have none of, so it was indexed as
one page however long it was. That is fixed for files read since, but an indexed
book is never read again, so the old ones kept their single page: slow to open,
and too long for the reader to draw as Markdown.

Text read since has no ``\\r`` left, so a page that holds one marks a book read
the old way. So does a NUL, which UTF-16 files used to get after every letter.
Those go back to the next scan, which puts new pages in place of the old ones;
until then the book reads as it did. Books whose file is missing are left alone,
as there is nothing to read.

Revision ID: 2f9a7c51e8d4
Revises: 6d1c8e40b9f7
Create Date: 2026-12-28 00:00:00.000000+00:00

"""
import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "2f9a7c51e8d4"
down_revision: Union[str, None] = "6d1c8e40b9f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")

_TEXT_MIMES = ("text/plain", "text/markdown", "application/rtf")

_books = sa.table(
    "books",
    sa.column("id", sa.String),
    sa.column("mime_type", sa.String),
    sa.column("indexed", sa.Boolean),
    sa.column("is_missing", sa.Boolean),
)
_pages = sa.table(
    "book_pages",
    sa.column("book_id", sa.String),
    sa.column("content", sa.Text),
)


def upgrade() -> None:
    bind = op.get_bind()
    if not {"books", "book_pages"} <= set(sa.inspect(bind).get_table_names()):
        return
    content = _pages.c.content
    if bind.dialect.name == "sqlite":
        # Not LIKE, which stops reading at a NUL.
        read_the_old_way = sa.or_(
            sa.func.instr(content, sa.func.char(13)) > 0,
            sa.func.instr(content, sa.func.char(0)) > 0,
        )
    else:
        # PostgreSQL text can't hold a NUL.
        read_the_old_way = sa.func.strpos(content, sa.func.chr(13)) > 0
    stale = bind.execute(
        _books.update()
        .where(
            _books.c.mime_type.in_(_TEXT_MIMES),
            _books.c.indexed.is_(sa.true()),
            _books.c.is_missing.is_not(sa.true()),
            sa.exists().where(_pages.c.book_id == _books.c.id, read_the_old_way),
        )
        .values(indexed=sa.false())
    ).rowcount
    if stale:
        logger.info(f"{stale} text book(s) will be split into pages again by the next scan")


def downgrade() -> None:
    # The books are only handed back to the indexer; there is nothing to undo.
    pass

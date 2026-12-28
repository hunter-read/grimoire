"""Books: a finished scan is no longer recorded as one that died

``scan_failed`` is set before a book's cover is made and cleared once its scan is
done, so that a file which kills the scan is skipped by the next one. Where the
cover was the last step - an image, or any book whose lost cover was made again -
nothing cleared it, and every later scan skipped the book: a cover lost since
was never made again.

A book with both its cover and its pages has nothing left that could have died,
so the flag is cleared on those. A downgrade leaves it cleared.

Revision ID: 6d1c8e40b9f7
Revises: b3d85f1a7c42
Create Date: 2026-12-28 00:00:00.000000+00:00

"""
import logging
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "6d1c8e40b9f7"
down_revision: Union[str, None] = "b3d85f1a7c42"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")

_books = sa.table(
    "books",
    sa.column("scan_failed", sa.Boolean),
    sa.column("has_thumbnail", sa.Boolean),
    sa.column("page_count", sa.Integer),
)


def upgrade() -> None:
    bind = op.get_bind()
    if "books" not in sa.inspect(bind).get_table_names():
        return
    cleared = bind.execute(
        _books.update()
        .where(
            _books.c.scan_failed.is_(sa.true()),
            _books.c.has_thumbnail.is_(sa.true()),
            _books.c.page_count > 0,
        )
        .values(scan_failed=sa.false())
    ).rowcount
    if cleared:
        logger.info(f"{cleared} scanned book(s) no longer marked as failed")


def downgrade() -> None:
    # The older version reads a cleared flag the same way.
    pass

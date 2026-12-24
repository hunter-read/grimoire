"""Books: titles read from a filename no longer hold runs of spaces

A book registered without better metadata is titled after its file, with each
``-`` and ``_`` read as a space, so "Codex - Orks.pdf" was stored with three
spaces in the middle. A scan never retitles a book it already knows, so the ones
stored that way are tidied here.

Only a title that is exactly what the scan made of its own filename is touched;
one a person typed, or that came from metadata, is left as it is. The key books
are sorted by goes with it, which a write outside the ORM does not update. Cover files
are named from a slug of the title, which reads any run of spaces as one, so
they are still found. A downgrade leaves the titles tidied.

Revision ID: b3d85f1a7c42
Revises: 4e7b2d9c6a15
Create Date: 2026-12-24 00:00:00.000000+00:00

"""
import logging
from pathlib import Path
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect, text

from backend.migrations._frozen.sort_keys import natural_key

revision: str = "b3d85f1a7c42"
down_revision: Union[str, None] = "4e7b2d9c6a15"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")


def _scanned_title(filename: str) -> str:
    """The title the scan gave a file before this revision."""
    return Path(filename).stem.replace("_", " ").replace("-", " ").strip()


def upgrade() -> None:
    bind = op.get_bind()
    if "books" not in inspect(bind).get_table_names():
        return
    tidied = []
    for book_id, title, filename in bind.execute(
        text("SELECT id, title, filename FROM books WHERE title LIKE :gap"), {"gap": "%  %"}
    ):
        if title == _scanned_title(filename or ""):
            tidy = " ".join(title.split())
            tidied.append({"id": book_id, "title": tidy, "key": natural_key(tidy)})
    if tidied:
        bind.execute(
            text("UPDATE books SET title = :title, sort_title = :key WHERE id = :id"), tidied
        )
        logger.info(f"{len(tidied)} book title(s) read from a filename tidied")


def downgrade() -> None:
    # The tidied titles suit the older version too.
    pass

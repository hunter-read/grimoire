"""book system links: a category of the link's own on the linked shelf

Adds ``category`` to ``book_system_links`` (issue #1062): the category a linked
book stands under on the shelf it is linked onto. Null, as every existing link
gets, keeps the book's own category, so nothing changes until someone picks one.

Downgrading drops the column, and with it any categories the links were given.

Revision ID: 7c3a9e1f5b62
Revises: 5b8e1d3f7a24
Create Date: 2026-12-17 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "7c3a9e1f5b62"
down_revision: Union[str, None] = "5b8e1d3f7a24"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _link_columns() -> set:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("book_system_links")}


def upgrade() -> None:
    # A plain in-place ALTER, guarded so a retried or partial run is a no-op.
    if "category" not in _link_columns():
        op.add_column(
            "book_system_links", sa.Column("category", sa.String(length=100), nullable=True)
        )


def downgrade() -> None:
    if "category" in _link_columns():
        op.drop_column("book_system_links", "category")

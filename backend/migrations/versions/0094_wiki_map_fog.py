"""wiki: fog over a map page

Adds ``wiki_map_fog`` (one row per map page given fog: its grid and the cells
players have discovered) and ``wiki_trashed_pages.fog``, which keeps the same
with a deleted page. Both start empty, so every map shows as it did.

Downgrading drops them: a map that was partly hidden is then shown whole.

Revision ID: c5e1a7d3f248
Revises: 4b8d2e6f0c17
Create Date: 2026-12-23 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "c5e1a7d3f248"
down_revision: Union[str, None] = "4b8d2e6f0c17"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_trash_column() -> Union[bool, None]:
    """Whether the trash has its column; None when there is no trash table."""
    insp = inspect(op.get_bind())
    if not insp.has_table("wiki_trashed_pages"):
        return None
    return "fog" in {c["name"] for c in insp.get_columns("wiki_trashed_pages")}


def upgrade() -> None:
    if not inspect(op.get_bind()).has_table("wiki_map_fog"):
        op.create_table(
            "wiki_map_fog",
            sa.Column("page_id", sa.String(length=36), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False),
            sa.Column("shape", sa.String(length=20), nullable=False),
            sa.Column("size", sa.Float(), nullable=False),
            sa.Column("offset_x", sa.Float(), nullable=False),
            sa.Column("offset_y", sa.Float(), nullable=False),
            sa.Column("revealed", sa.JSON(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["page_id"], ["wiki_pages.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("page_id"),
        )
    if _has_trash_column() is False:
        op.add_column("wiki_trashed_pages", sa.Column("fog", sa.JSON(), nullable=True))


def downgrade() -> None:
    if _has_trash_column():
        with op.batch_alter_table("wiki_trashed_pages") as batch:
            batch.drop_column("fog")
    if inspect(op.get_bind()).has_table("wiki_map_fog"):
        op.drop_table("wiki_map_fog")

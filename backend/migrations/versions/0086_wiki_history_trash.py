"""wiki: page history and a trash for deleted pages

Adds ``wiki_page_revisions``, a page's earlier versions, and
``wiki_trashed_pages``, deleted pages kept so they can be restored. Neither
references ``wiki_pages``: a trashed page's revisions are kept with it. Both
cascade with their campaign.

Creating tables, so there is nothing to backfill: a page's first revision is
the text it has on its next save. Idempotent.

Revision ID: 8d4f2a6c1e93
Revises: 9d4f2b7e1a36
Create Date: 2026-12-14 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "8d4f2a6c1e93"
down_revision: Union[str, None] = "9d4f2b7e1a36"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _campaign_fk() -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"], ondelete="CASCADE")


def _create_revisions() -> None:
    op.create_table(
        "wiki_page_revisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("campaign_id", sa.String(length=36), nullable=False),
        sa.Column("page_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("visibility", sa.String(length=20), nullable=True),
        sa.Column("edited_by_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        _campaign_fk(),
        sa.ForeignKeyConstraint(["edited_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


def _create_trash() -> None:
    op.create_table(
        "wiki_trashed_pages",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("campaign_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("visibility", sa.String(length=20), nullable=True),
        sa.Column("page_type", sa.String(length=20), nullable=True),
        sa.Column("session_date", sa.String(length=10), nullable=True),
        sa.Column("parent_id", sa.String(length=36), nullable=True),
        sa.Column("icon", sa.String(length=50), nullable=True),
        sa.Column("icon_color", sa.String(length=20), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=True),
        sa.Column("map_id", sa.String(length=36), nullable=True),
        sa.Column("map_file_id", sa.String(length=36), nullable=True),
        sa.Column("created_by_id", sa.String(length=36), nullable=True),
        sa.Column("page_created_at", sa.DateTime(), nullable=True),
        sa.Column("shares", sa.JSON(), nullable=True),
        sa.Column("pins", sa.JSON(), nullable=True),
        sa.Column("inbound_pins", sa.JSON(), nullable=True),
        sa.Column("deleted_by_id", sa.String(length=36), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        _campaign_fk(),
        sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
        sa.ForeignKeyConstraint(["deleted_by_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )


_INDEXES = (
    ("wiki_page_revisions", "ix_wiki_page_revisions_campaign_id", "campaign_id"),
    ("wiki_page_revisions", "ix_wiki_page_revisions_page_id", "page_id"),
    ("wiki_trashed_pages", "ix_wiki_trashed_pages_campaign_id", "campaign_id"),
)


def upgrade() -> None:
    inspector = inspect(op.get_bind())
    if not inspector.has_table("wiki_page_revisions"):
        _create_revisions()
    if not inspector.has_table("wiki_trashed_pages"):
        _create_trash()
    inspector = inspect(op.get_bind())
    for table, name, column in _INDEXES:
        if name not in {i["name"] for i in inspector.get_indexes(table)}:
            op.create_index(name, table, [column], unique=False)


def downgrade() -> None:
    inspector = inspect(op.get_bind())
    for table in ("wiki_trashed_pages", "wiki_page_revisions"):
        if inspector.has_table(table):
            op.drop_table(table)

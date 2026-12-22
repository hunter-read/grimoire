"""connectors: per-user keys for other services, and what was sent to them

Adds ``connector_connections`` (one row per user per server of a connector
add-on's service - the server's own address, or one of the user's - holding the
key sealed under SECRET_KEY and the address it was saved for) and
``connector_sends`` (what each user sent where, so sending again can update the
remote copy rather than make another). Both are new and empty; nothing existing
changes.

Downgrading drops both tables, and with them every saved key.

Revision ID: 9d4f2b7e1a83
Revises: 7c3a9e1f5b62
Create Date: 2026-12-21 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "9d4f2b7e1a83"
down_revision: Union[str, None] = "7c3a9e1f5b62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("connector_connections"):
        op.create_table(
            "connector_connections",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("connector_id", sa.String(length=64), nullable=False),
            sa.Column("address", sa.String(length=500), nullable=False),
            sa.Column("uses_instance", sa.Boolean(), nullable=False),
            sa.Column("label", sa.String(length=100), nullable=False, server_default=""),
            sa.Column("credential_sealed", sa.Text(), nullable=False),
            sa.Column("credential_hint", sa.String(length=8), nullable=False),
            sa.Column("account", sa.String(length=200), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
            sa.Column("checked_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint(
                "user_id", "connector_id", "address", name="uq_connector_connection"
            ),
        )
        op.create_index(
            "ix_connector_connections_user_id", "connector_connections", ["user_id"]
        )
    if not insp.has_table("connector_sends"):
        op.create_table(
            "connector_sends",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("connector_id", sa.String(length=64), nullable=False),
            sa.Column("address", sa.String(length=500), nullable=False),
            sa.Column("content_kind", sa.String(length=20), nullable=False),
            sa.Column("item_id", sa.String(length=64), nullable=False),
            sa.Column("targets", sa.Text(), nullable=False),
            sa.Column("remote_id", sa.String(length=200), nullable=True),
            sa.Column("sent_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_connector_sends_item",
            "connector_sends",
            ["user_id", "connector_id", "content_kind", "item_id"],
        )


def downgrade() -> None:
    insp = inspect(op.get_bind())
    if insp.has_table("connector_sends"):
        op.drop_index("ix_connector_sends_item", table_name="connector_sends")
        op.drop_table("connector_sends")
    if insp.has_table("connector_connections"):
        op.drop_index("ix_connector_connections_user_id", table_name="connector_connections")
        op.drop_table("connector_connections")

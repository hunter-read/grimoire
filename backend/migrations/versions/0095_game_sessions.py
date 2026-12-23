"""campaigns: game sessions, who signed up and who came

Adds ``game_sessions`` (an outing proposed, scheduled or played),
``game_session_people`` (each player's part in one) and
``game_session_reports`` (the wiki pages written about one). All start empty.

Downgrading drops them, and with them the campaigns' attendance records. The
report pages themselves stay in the wiki.

Revision ID: 8a3f6c1e9d57
Revises: c5e1a7d3f248
Create Date: 2026-12-23 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "8a3f6c1e9d57"
down_revision: Union[str, None] = "c5e1a7d3f248"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    insp = inspect(op.get_bind())
    if not insp.has_table("game_sessions"):
        op.create_table(
            "game_sessions",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("campaign_id", sa.String(length=36), nullable=False),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("details", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("session_date", sa.String(length=10), nullable=True),
            sa.Column("time_local", sa.String(length=5), nullable=True),
            sa.Column("timezone", sa.String(length=64), nullable=True),
            sa.Column("seats", sa.Integer(), nullable=True),
            sa.Column("gm_id", sa.String(length=36), nullable=True),
            sa.Column("created_by_id", sa.String(length=36), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["campaign_id"], ["campaigns.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["gm_id"], ["users.id"]),
            sa.ForeignKeyConstraint(["created_by_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_game_sessions_campaign_id", "game_sessions", ["campaign_id"])
    if not insp.has_table("game_session_people"):
        op.create_table(
            "game_session_people",
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("game_session_id", sa.String(length=36), nullable=False),
            sa.Column("user_id", sa.String(length=36), nullable=False),
            sa.Column("signed_up_at", sa.DateTime(), nullable=True),
            sa.Column("attended", sa.Boolean(), nullable=False),
            sa.ForeignKeyConstraint(["game_session_id"], ["game_sessions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("game_session_id", "user_id"),
        )
        op.create_index("ix_game_session_people_user_id", "game_session_people", ["user_id"])
    if not insp.has_table("game_session_reports"):
        op.create_table(
            "game_session_reports",
            sa.Column("page_id", sa.String(length=36), nullable=False),
            sa.Column("game_session_id", sa.String(length=36), nullable=False),
            sa.ForeignKeyConstraint(["game_session_id"], ["game_sessions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("page_id"),
        )
        op.create_index(
            "ix_game_session_reports_game_session_id", "game_session_reports", ["game_session_id"]
        )


def downgrade() -> None:
    insp = inspect(op.get_bind())
    for table in ("game_session_reports", "game_session_people", "game_sessions"):
        if insp.has_table(table):
            op.drop_table(table)

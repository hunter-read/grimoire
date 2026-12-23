"""campaigns: several GMs, labels, and a GM screen each

* ``campaign_members.role`` - "player" or "gm". Every existing member is a
  player: until now only the owner ran a campaign.
* ``campaigns.labels`` - what kind of game it is, as a list. Null for none.
* ``campaigns.secrets_author_id`` - whose a ``||secret||`` naming no author is
  once a campaign has changed hands. Null: none has yet.
* ``gm_screen_panels.user_id`` - whose board a panel is on. Existing panels are
  the campaign owner's, the only one who could have made them. One whose
  campaign is gone belongs to nobody and is dropped.

Idempotent. Downgrading keeps only the owner's boards, since the older schema
has one a campaign, and turns every other GM back into a player.

Revision ID: 4b8d2e6f0c17
Revises: 9d4f2b7e1a83
Create Date: 2026-12-23 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "4b8d2e6f0c17"
down_revision: Union[str, None] = "9d4f2b7e1a83"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_PANELS = "gm_screen_panels"
_PANEL_INDEX = "ix_gm_screen_panels_user_id"
_PANEL_FK = "fk_gm_screen_panels_user_id_users"


def _columns(table: str) -> set:
    inspector = inspect(op.get_bind())
    if not inspector.has_table(table):
        return set()
    return {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    members = _columns("campaign_members")
    if members and "role" not in members:
        op.add_column(
            "campaign_members",
            sa.Column("role", sa.String(length=20), nullable=False, server_default="player"),
        )
    campaigns = _columns("campaigns")
    if campaigns and "labels" not in campaigns:
        op.add_column("campaigns", sa.Column("labels", sa.JSON(), nullable=True))
    if campaigns and "secrets_author_id" not in campaigns:
        op.add_column(
            "campaigns", sa.Column("secrets_author_id", sa.String(length=36), nullable=True)
        )
    panels = _columns(_PANELS)
    if panels and "user_id" not in panels:
        op.add_column(_PANELS, sa.Column("user_id", sa.String(length=36), nullable=True))
        op.execute(
            f"UPDATE {_PANELS} SET user_id = "
            f"(SELECT owner_id FROM campaigns WHERE campaigns.id = {_PANELS}.campaign_id)"
        )
        op.execute(f"DELETE FROM {_PANELS} WHERE user_id IS NULL")
        with op.batch_alter_table(_PANELS) as batch:
            batch.alter_column("user_id", existing_type=sa.String(length=36), nullable=False)
            batch.create_foreign_key(_PANEL_FK, "users", ["user_id"], ["id"])
        op.create_index(_PANEL_INDEX, _PANELS, ["user_id"], unique=False)


def downgrade() -> None:
    if "user_id" in _columns(_PANELS):
        op.execute(
            f"DELETE FROM {_PANELS} WHERE user_id <> "
            f"(SELECT owner_id FROM campaigns WHERE campaigns.id = {_PANELS}.campaign_id)"
        )
        op.drop_index(_PANEL_INDEX, table_name=_PANELS)
        # Its foreign key goes with the column. Not dropped by name: a database made
        # from the models rather than by upgrade() has it under another one.
        with op.batch_alter_table(_PANELS) as batch:
            batch.drop_column("user_id")
    for column in ("secrets_author_id", "labels"):
        if column in _columns("campaigns"):
            with op.batch_alter_table("campaigns") as batch:
                batch.drop_column(column)
    if "role" in _columns("campaign_members"):
        with op.batch_alter_table("campaign_members") as batch:
            batch.drop_column("role")

"""Campaigns: tidy memberships and characters left by older membership rules

Two things older versions allowed are put right for existing data.

Guest accounts as members. A guest account is made for one campaign, through
its guest panel, and holds a guest membership there (``is_guest`` set). Older
versions also let a GM invite a guest account into another campaign as an
ordinary member. Those ordinary memberships go. A guest membership an admin
merged across campaigns keeps ``is_guest`` and is untouched. The guest account
itself stays, even when this leaves it in no campaign: removing an account
takes a cleanup this migration does not repeat, and an admin can delete it
from the guest list. Files uploaded for such a membership stay on disk.

Characters away from the table. A character in a campaign is read by the
table, and edited by its GM when the player allows it. Older versions left a
character in the campaign after its player left or was removed. A character
whose player neither owns its campaign nor is an accepted member of it now
leaves it, and stops being editable by that campaign's GM, as when a player
moves it out. This runs after the first step, so the characters of the
memberships it removed leave too.

Both steps find nothing to do on a second run.

Revision ID: 3c7e9a1d5b62
Revises: 8f3b1e6c2d95
Create Date: 2026-12-09 00:00:00.000000+00:00

"""
import logging
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect, text


revision: str = "3c7e9a1d5b62"
down_revision: Union[str, None] = "8f3b1e6c2d95"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

logger = logging.getLogger("grimoire.db")


def _remove_guest_accounts_ordinary_memberships(bind) -> int:
    """Delete the ordinary memberships a guest account holds."""
    result = bind.execute(
        text(
            "DELETE FROM campaign_members "
            "WHERE (is_guest IS NULL OR is_guest = :no) "
            "AND user_id IN (SELECT id FROM users WHERE is_guest = :yes OR role = 'guest')"
        ),
        {"yes": True, "no": False},
    )
    return result.rowcount or 0


def _detach_characters_away_from_table(bind) -> int:
    """Take characters out of campaigns their player is not at the table for."""
    result = bind.execute(
        text(
            "UPDATE characters SET campaign_id = NULL, gm_can_edit = :no "
            "WHERE campaign_id IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM campaigns c "
            "WHERE c.id = characters.campaign_id AND c.owner_id = characters.user_id) "
            "AND NOT EXISTS (SELECT 1 FROM campaign_members m "
            "WHERE m.campaign_id = characters.campaign_id "
            "AND m.user_id = characters.user_id AND m.status = 'accepted')"
        ),
        {"no": False},
    )
    return result.rowcount or 0


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if {"campaign_members", "users"} <= tables:
        removed = _remove_guest_accounts_ordinary_memberships(bind)
        if removed:
            logger.info(f"Removed {removed} ordinary campaign membership(s) held by guest accounts")
    if {"characters", "campaigns", "campaign_members"} <= tables:
        detached = _detach_characters_away_from_table(bind)
        if detached:
            logger.info(f"Took {detached} character(s) out of campaigns their player has left")


def downgrade() -> None:
    # The removed memberships and the old campaign links are not kept anywhere;
    # there is nothing to go back to.
    pass

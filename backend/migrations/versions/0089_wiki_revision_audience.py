"""wiki: keep whom a page was shared with on each of its versions

Adds ``wiki_page_revisions.shared_with``: the user ids a ``members`` page was
shared with when the version was saved, null at any other visibility. A version
saved while the page was shared with named members then stays with them and the
author once the page is opened up or shared with others.

Nothing is backfilled: whom a page was shared with when an existing version was
saved is not known, and its shares now may be wider, so an existing ``members``
version is left with none, which keeps it the author's. Idempotent.

Revision ID: 01c5f5c6d1c0
Revises: b0ea25d3840d
Create Date: 2026-12-16 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "01c5f5c6d1c0"
down_revision: Union[str, None] = "b0ea25d3840d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "wiki_page_revisions"
_COLUMN = "shared_with"


def _columns() -> set:
    return {c["name"] for c in inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    if _TABLE not in inspect(op.get_bind()).get_table_names() or _COLUMN in _columns():
        return
    op.add_column(_TABLE, sa.Column(_COLUMN, sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    if _TABLE not in inspect(op.get_bind()).get_table_names() or _COLUMN not in _columns():
        return
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column(_COLUMN)

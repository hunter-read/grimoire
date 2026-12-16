"""users: record which provider an OIDC link was made with

Adds ``oidc_issuer`` to users, the ``iss`` of the ID token that linked the
account. Sign-in matches an account by subject and issuer together, so a link
made with one provider does not carry over to another one configured later on
the subject alone.

Existing links have no issuer recorded. Nothing here can learn the configured
provider's issuer (it comes from its discovery document), so they are stamped
at sign-in instead: the first OIDC sign-in after this upgrade records its
issuer on every link still without one. Downgrading drops the column.

Revision ID: 5b8e1d3f7a24
Revises: 01c5f5c6d1c0
Create Date: 2026-12-16 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "5b8e1d3f7a24"
down_revision: Union[str, None] = "01c5f5c6d1c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _users_columns() -> set:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("users")}


def upgrade() -> None:
    # A plain in-place ALTER, guarded so a retried or partial run is a no-op.
    if "oidc_issuer" not in _users_columns():
        op.add_column("users", sa.Column("oidc_issuer", sa.Text(), nullable=True))


def downgrade() -> None:
    if "oidc_issuer" in _users_columns():
        op.drop_column("users", "oidc_issuer")

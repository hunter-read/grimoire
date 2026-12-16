"""Wiki: run the GM-only stub pass of 0084 again

An earlier build of 0084 counted a `[[link]]` on a GM-only page as one in the
open, so a stub the GM linked inside a secret on a shared page stayed readable
when a GM-only page linked it as well. 0084 now reads a link on a page only its
author reads as hidden; this runs the same pass again for
databases that ran the earlier build, after 0087 gave every body ``\\n`` line
endings. A database that ran the current 0084 finds nothing to do here.

The rules are in ``backend/migrations/_frozen/secret_link_stubs.py``.

Revision ID: b0ea25d3840d
Revises: 42b966b62e14
Create Date: 2026-12-16 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op

from backend.migrations._frozen.secret_link_stubs import hide_secret_stubs


revision: str = "b0ea25d3840d"
down_revision: Union[str, None] = "42b966b62e14"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    hide_secret_stubs(op.get_bind())


def downgrade() -> None:
    # Which stubs were readable before, and who made them, is not kept.
    pass

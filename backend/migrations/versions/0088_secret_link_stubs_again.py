"""Wiki: make GM-only the stubs an earlier 0084 left readable

An earlier build of 0084 counted a `[[link]]` on a GM-only page as one in the
open, so a stub the GM linked inside a secret on a shared page stayed readable
when a GM-only page linked it as well. 0084 now reads a link on a page only its
author reads as hidden; this does the same for databases that ran the earlier
build, and only for those stubs: ones a GM-only page links. It runs after 0087
gave every body ``\\n`` line endings, and reads the open links from the bodies
themselves, since the link rows were built before. Unlike 0084, it leaves alone
a stub someone other than the campaign owner wrote. Anything a GM has changed
since, such as a stub made readable again, stays as it is unless a GM-only page
links it.

The rules are in ``backend/migrations/_frozen/secret_link_stubs.py``.

Revision ID: b0ea25d3840d
Revises: 42b966b62e14
Create Date: 2026-12-16 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op

from backend.migrations._frozen.secret_link_stubs import hide_stubs_gm_pages_link


revision: str = "b0ea25d3840d"
down_revision: Union[str, None] = "42b966b62e14"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    hide_stubs_gm_pages_link(op.get_bind())


def downgrade() -> None:
    # Which stubs were readable before, and who made them, is not kept.
    pass

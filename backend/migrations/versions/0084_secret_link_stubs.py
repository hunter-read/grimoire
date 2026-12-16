"""Wiki: make GM-only the stub pages that only the GM's secrets and pins point at

A `[[link]]` the GM wrote inside a ||secret|| used to create its page with the
visibility of the page it sat in, so a public page's secret made a public stub
that named what the secret was about - as did a GM-only pin given a new title
on a public map. A player's save could also re-create such a stub, in their
name, after it was deleted. New stubs like these are now GM-only; this does the
same for the ones already made.

A page qualifies when it is still a stub - an empty note at the top level with
no icon, date or subpages, shared with nobody - in a group campaign, not
already GM-only, and at least one page or pin points at it, all of them only
from inside a secret, from a page only its author reads, or as a GM-only pin,
with at least one a secret or a GM-only pin rather than a GM-only page. It
becomes GM-only and the campaign owner's: they are the only one who ever saw
what names it. That includes an empty page a player titled: nothing tells it
from a stub a player's save re-created, and its title is all it holds.
Anything else stays as it is: a page also linked in the open, written in or
shared, is not for this to hide. The rules are in
``backend/migrations/_frozen/secret_link_stubs.py``.

A second run finds nothing to do.

Revision ID: 3c7a9e1f5b28
Revises: 3c7e9a1d5b62
Create Date: 2026-12-09 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op

from backend.migrations._frozen.secret_link_stubs import hide_secret_stubs


revision: str = "3c7a9e1f5b28"
down_revision: Union[str, None] = "3c7e9a1d5b62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    hide_secret_stubs(op.get_bind())


def downgrade() -> None:
    # Which stubs were public before, and who made them, is not kept.
    pass

"""Duplicates: record which scan's groups the review list shows

The list now reads only the last scan that ran to the end, named by the
``duplicates.complete_scan_id`` app setting, so a scan in flight or one that
failed part-way no longer shows beside it. This names the scan whose groups
are already stored. A completed scan deletes every other scan's rows, so there
is normally just one; when a scan was cut off leaving its rows behind, the
oldest rows are the complete scan's. The guess is wrong only where the list
already showed a partial scan - the first scan ever was cut off, or the last
complete one found nothing - and the next complete scan corrects it.

A second run finds the setting already there and changes nothing.

Revision ID: 9d4f2b7e1a36
Revises: 3c7a9e1f5b28
Create Date: 2026-12-14 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect, text


revision: str = "9d4f2b7e1a36"
down_revision: Union[str, None] = "3c7a9e1f5b28"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_KEY = "duplicates.complete_scan_id"


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if not {"duplicate_groups", "app_settings"} <= tables:
        return
    if bind.execute(text("SELECT 1 FROM app_settings WHERE key = :k"), {"k": _KEY}).first():
        return
    row = bind.execute(
        text("SELECT scan_id FROM duplicate_groups ORDER BY created_at, id LIMIT 1")
    ).first()
    if row is None:
        return
    bind.execute(
        text("INSERT INTO app_settings (key, value) VALUES (:k, :v)"), {"k": _KEY, "v": row[0]}
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "app_settings" in set(inspect(bind).get_table_names()):
        bind.execute(text("DELETE FROM app_settings WHERE key = :k"), {"k": _KEY})

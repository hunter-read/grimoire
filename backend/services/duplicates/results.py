"""Which scan's groups the review list shows.

A scan commits each collection's groups as it goes, so for the length of a run
the table holds two scans' rows: the last complete one and the one in flight.
The id of the last complete scan is kept in ``app_settings`` and moved, in the
same transaction that deletes the older rows, only when a run finishes. Reads
filter on it, so the list never mixes the two, and a run that stops early never
shows up at all.
"""
from typing import Optional

from sqlalchemy import false
from sqlalchemy.orm import Query, Session

from ...models import AppSetting
from ...models.duplicates import DuplicateGroup

COMPLETE_SCAN_KEY = "duplicates.complete_scan_id"


def complete_scan_id(db: Session) -> Optional[str]:
    """The id of the last scan that ran to the end, or None before the first."""
    row = db.query(AppSetting).filter_by(key=COMPLETE_SCAN_KEY).first()
    return (row.value or None) if row is not None else None


def mark_complete(db: Session, scan_id: str) -> None:
    """Make ``scan_id`` the scan the list shows. Committed by the caller."""
    row = db.query(AppSetting).filter_by(key=COMPLETE_SCAN_KEY).first()
    if row is None:
        db.add(AppSetting(key=COMPLETE_SCAN_KEY, value=scan_id))
    else:
        row.value = scan_id


def current_groups(db: Session) -> Query:
    """The groups of the last complete scan; none before the first."""
    scan_id = complete_scan_id(db)
    query = db.query(DuplicateGroup)
    if scan_id is None:
        return query.filter(false())
    return query.filter(DuplicateGroup.scan_id == scan_id)

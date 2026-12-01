"""ocr failed runs: stop re-probing a book OCR can never read

Adds ``ocr_failed_runs`` and ``ocr_failed_languages`` to books. A queued scan
whose sampled pages all fail OCR (a PDF MuPDF cannot rasterise, as opposed to a
missing language) used to stay queued for good and be sampled again on every
run. The count lets the OCR worker give up on it after a few runs in a row; the
languages let a change to ``OCR_LANGUAGES`` put it back in the queue.

Existing rows start at 0 failures and no languages: nothing was counted before.

Revision ID: 7c4e2a9f1b63
Revises: 3e9b5c7a1d82
Create Date: 2026-12-01 00:00:00.000000+00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect


revision: str = "7c4e2a9f1b63"
down_revision: Union[str, None] = "3e9b5c7a1d82"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _books_columns() -> set:
    return {c["name"] for c in inspect(op.get_bind()).get_columns("books")}


def upgrade() -> None:
    # Plain in-place ALTERs, guarded so a retried or partial run is a no-op.
    columns = _books_columns()
    if "ocr_failed_runs" not in columns:
        op.add_column(
            "books",
            sa.Column("ocr_failed_runs", sa.Integer(), nullable=True, server_default=sa.text("0")),
        )
    if "ocr_failed_languages" not in columns:
        op.add_column("books", sa.Column("ocr_failed_languages", sa.String(200), nullable=True))


def downgrade() -> None:
    columns = _books_columns()
    if "ocr_failed_languages" in columns:
        op.drop_column("books", "ocr_failed_languages")
    if "ocr_failed_runs" in columns:
        op.drop_column("books", "ocr_failed_runs")

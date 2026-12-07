"""Validation of a character schema document, and evaluation of a character.

A schema describes a sheet: what fields it has (``fields``), what values derive
from them (``computed``), and how it is drawn (``layout``, or the optional
``layout_html`` + ``styles`` pair). This package is the gate every schema passes
through on the way in, and the engine that turns a character's stored values
into a rendered set of numbers on the way out.

Validation is strict and happens at install time. A schema that names an unknown
field type, writes a formula that will not parse, or puts a ``<script>`` in its
layout is rejected with a message naming the problem — far better than a sheet
that silently draws nothing at 2am mid-session.

Evaluation is forgiving, for the opposite reason: a sheet is edited in place and
is routinely half-filled, so a missing value reads as 0 rather than an error.

Split by concern, each module importing only those listed before it:

* ``base`` — ``SchemaError``, the limits, and the formula checks every part shares
* ``fields`` — fields, list columns, computed values, validators, the JSON layout,
  and content types
* ``entries`` — a content list's per-entry formulas, ``row_computed`` and ``on_pick``
* ``actions`` — action buttons, and the write steps actions and prompts share
* ``prompts`` — prompts: their steps, pages and grants
* ``evaluation`` — value coercion and character evaluation
* ``validate`` — ``validate_schema``, tying the rest together over a whole document

``from backend.services.characters.schema import X`` keeps working for every
name below.
"""
from .base import (
    COLUMN_TYPES,
    FIELD_TYPES,
    IMAGE_VALUE_RE,
    MAX_ROWS,
    SCHEMA_VERSION,
    SchemaError,
)
from .entries import MAX_ROW_COMPUTED as MAX_ROW_COMPUTED
from .evaluation import (
    OVERRIDES_KEY,
    _build_context as _build_context,
    coerce_value,
    compute_values,
    computed_overrides,
    field_values as field_values,
    image_fields,
    run_validators,
    visible_fields,
)
from .fields import validate_content_types
from .validate import validate_schema

__all__ = [
    "SchemaError",
    "FIELD_TYPES",
    "COLUMN_TYPES",
    "validate_schema",
    "validate_content_types",
    "compute_values",
    "computed_overrides",
    "OVERRIDES_KEY",
    "coerce_value",
    "run_validators",
    "visible_fields",
    "MAX_ROWS",
    "SCHEMA_VERSION",
    "IMAGE_VALUE_RE",
    "image_fields",
]

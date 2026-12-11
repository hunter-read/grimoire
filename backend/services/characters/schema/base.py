"""What every part of schema validation shares: the error, the limits, the checks.

``SchemaError`` is what a schema that does not validate raises. The field
types, the names formulas read rows, entries and answers by, and the caps on a
sheet's size live here, as do the checks every section runs on a formula: that
it parses, names only what the sheet declares, and reads no image.
"""
import re
from typing import Any

from ..expressions import EVALUATION_ERRORS, parse, referenced_names


class SchemaError(ValueError):
    """A schema document is not valid."""


SCHEMA_VERSION = "grimoire://character-schema/v1"

#: Every field type the engine renders. Keeping the table closed means an
#: unknown type is caught at install rather than rendering as nothing.
#:
#: `list` holds repeatable rows of typed columns; a column may be any of the
#: scalar types but not another `list`, because a sheet that nests tables two
#: deep has outgrown what a sheet should be doing.
FIELD_TYPES: frozenset = frozenset(
    {
        "text", "number", "textarea", "checkbox", "select", "multiselect", "list",
        # Phase 3: references into the content catalog. `content_ref` is a
        # single pick (a class, a kit); `content_list` is many (spells known).
        # Both store the entry's id, never a copy of it, so an erratum reaches
        # every character built on it.
        "content_ref", "content_list",
        # A picture the player uploads - a coat of arms, a ship's silhouette.
        # The value is the stored file's name; the bytes live on disk beside
        # the portrait, never in the sheet's JSON.
        "image",
    }
)

#: Field types that name a content type and store references to its entries.
_CONTENT_TYPES_FIELDS: frozenset = frozenset({"content_ref", "content_list"})

#: Types a `list` column may take — the scalars, so no nesting.
COLUMN_TYPES: frozenset = frozenset(
    {"text", "number", "checkbox", "select", "textarea"}
)

#: An image field's stored value: the field's name, a random token that changes
#: with every upload (so it doubles as the cache-buster), and the extension.
#: Field names never contain a hyphen, so the name is unambiguous.
IMAGE_VALUE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*-[0-9a-f]{16}\.(?:png|jpg|webp|gif)$")

#: Types that need `options`.
_OPTION_TYPES: frozenset = frozenset({"select", "multiselect"})

MAX_COLUMNS = 20
MAX_VALIDATORS = 200
#: A list is a person's equipment, not a database table. The cap is well above
#: any real sheet and stops a hostile payload growing a row at a time.
MAX_ROWS = 500

_ID_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
#: `{name}` placeholders in a content type's compact_display template.
_DISPLAY_TOKENS = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

#: Bounds on a sheet's size. Traveller is the yardstick: a check DM for each of
#: some 130 skills against six characteristics is about a thousand computed
#: values, and the 2 MiB document cap still bounds what a payload can carry.
#: Pendragon already has over 900 fields, so both caps leave room to grow in
#: step with the document cap. Every render evaluates every computed value, up
#: to MAX_COMPUTE_PASSES times, so this is also what bounds that work.
MAX_FIELDS = 4000
MAX_COMPUTED = 6000
#: A computed value may depend on others, so evaluation is iterative. This caps
#: the passes — deeper than any real sheet, and it makes a cyclic schema
#: terminate rather than spin.
MAX_COMPUTE_PASSES = 12


def _require_dict(value: Any, what: str) -> dict:
    if not isinstance(value, dict):
        raise SchemaError(f"{what} must be an object")
    return value


#: Buttons a sheet may declare, and the steps one press may take. A rest resets
#: a few dozen counters at most; the caps only stop a hostile payload.
MAX_ACTIONS = 30
MAX_ACTION_STEPS = 50
MAX_ACTION_LABEL = 80
MAX_ACTION_CONFIRM = 300
#: Inside an `each` step, the name a formula reads the current row by.
ACTION_ROW_NAME = "row"
#: What a `set` step may write: one stored value. A list is changed row by row
#: with `each` and `append`; a content pick goes through the picker, so its
#: `on_pick` rules run; an image is an upload.
_ACTION_SET_TYPES: frozenset = frozenset({"text", "number", "textarea", "checkbox", "select"})

#: Prompts a sheet may declare: windows that ask the player a few questions -
#: hit points, an ability increase or a feat - and write the answers.
MAX_PROMPTS = 30
MAX_PROMPT_STEPS = 20
MAX_PROMPT_LABEL = 200
#: The most options a `choose`/`distribute`/`select` step may list by hand.
MAX_PROMPT_OPTIONS = 100
#: What a prompt's formulas read besides the sheet: the answers given so far,
#: the entry whose pick opened the prompt, and - inside an `entry` or
#: `entries` step's `filter`, and a `pick`'s `values` - the catalog entry
#: being considered or picked.
PROMPT_ANSWER_NAME = "answer"
PROMPT_ROW_NAME = "row"
PROMPT_ENTRY_NAME = "entry"
_PROMPT_STEP_TYPES: frozenset = frozenset(
    {"choose", "distribute", "entry", "entries", "number", "select"}
)
#: Steps that pick from the catalog.
_PROMPT_CATALOG_STEPS: frozenset = frozenset({"entry", "entries"})
_PATTERN_RE = re.compile(r"^\d{1,2}(,\d{1,2}){0,9}$")


def _validate_formula(source: Any, what: str, known: set[str], images: frozenset) -> None:
    if not isinstance(source, str) or not source.strip():
        raise SchemaError(f"{what} must be a non-empty expression")
    _validate_condition(source, what, known, images)


def _validate_label(value: Any, what: str, limit: int, required: bool = True) -> None:
    if value is None and not required:
        return
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise SchemaError(f"{what} needs a 'label' under {limit} characters")


def _reject_images(names: set[str], images: set[str], what: str) -> None:
    """Refuse an expression that reads an image field.

    An image's value is a stored file name, which no formula can do anything
    meaningful with - and a rule that quietly depended on it would change
    whenever the picture was replaced.
    """
    used = names & images
    if used:
        raise SchemaError(
            f"{what} reads the image {'fields' if len(used) > 1 else 'field'} "
            f"{', '.join(sorted(used))}; an image has no value a formula can use"
        )


def _validate_condition(
    source: Any, what: str, known: set[str], images: frozenset = frozenset()
) -> None:
    """Check a `visible_if` / validator expression parses and names real fields.

    Absent is fine — that means "always". Present but unparseable is not: a
    condition that silently fails would hide a whole block of a sheet with no
    indication why.
    """
    if source is None:
        return
    if not isinstance(source, str) or not source.strip():
        raise SchemaError(f"{what} must be a non-empty expression")
    try:
        ast = parse(source)
    except EVALUATION_ERRORS as exc:
        raise SchemaError(f"{what} is not a valid expression: {exc}") from exc

    names = referenced_names(ast)
    unknown = names - known
    if unknown:
        raise SchemaError(
            f"{what} references unknown "
            f"{'names' if len(unknown) > 1 else 'name'}: {', '.join(sorted(unknown))}"
        )
    _reject_images(names, set(images), what)

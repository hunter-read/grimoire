"""``validate_schema``: the gate every schema document passes through.

It runs the checks of the sibling modules over a whole document, derives the
HTML layouts from ``layout_html``/``styles``, and checks what only the whole
document can show: ``<g-order>`` blocks, content pickers, and entry notes.
"""
from typing import Any

from ..expressions import referenced_names
from ..layout_html import LayoutHtmlError, parse_layout_html
from ..styles import StylesError, scope_styles
from .actions import _check_action_buttons, _validate_actions, _validate_write_steps
from .base import (
    MAX_COMPUTED,
    MAX_FIELDS,
    MAX_VALIDATORS,
    PROMPT_ENTRY_NAME,
    SchemaError,
    _CONTENT_TYPES_FIELDS,
    _ID_RE,
    _reject_images,
    _require_dict,
    _validate_condition,
)
from .entries import _check_entry_rows, _refuse_each_reading_row_computed, _validate_on_pick
from .evaluation import image_fields
from .fields import (
    MAX_CONTENT_TYPES,
    _check_text_formats,
    _validate_column_formulas,
    _validate_computed,
    _validate_content_type,
    _validate_field,
    _validate_layout,
    _validate_validator,
)
from .prompts import _refuse_grants_reading_picks, _validate_prompts, _validate_start_prompt


#: The keys validate_schema works out from ``layout_html``/``styles`` and their
#: ``mobile_`` counterparts. The renderer trusts them, so the author never
#: supplies them.
DERIVED_LAYOUT_KEYS: frozenset = frozenset(
    {"layout_ast", "styles_css", "mobile_layout_ast", "mobile_styles_css"}
)


#: What a <g-order> holds: blocks, and conditions lending theirs.
_ORDER_CHILDREN: frozenset = frozenset({"g-repeat", "g-order-item", "g-if"})
#: The field types a <g-order> keeps its order in, one block key per line.
_ORDER_FIELD_TYPES: frozenset = frozenset({"text", "textarea"})


#: What `<g-field stepper>` may say: present alone, or `reset` for a reset too.
_STEPPER_VALUES: frozenset = frozenset({"", "reset"})


def _check_steppers(document: dict, fields: dict) -> None:
    """Refuse a `<g-field stepper>` on anything but a number, or with a bad value.

    Inside a `<g-repeat>` a name may be the repeated list's column, or a
    content_list's per-entry field, before it is a field on the character -
    the renderer reads it in that order, so the check does too. Only the
    innermost repeat's row counts: a nested repeat starts a fresh row, as it
    does in the renderer. A name that resolves to nothing is left to the
    renderer, which draws nothing for it.
    """

    def row_names(over: Any) -> dict:
        definition = fields.get(over) if isinstance(over, str) else None
        if not isinstance(definition, dict):
            return {}
        if definition.get("type") == "list":
            return {
                column.get("key"): column
                for column in definition.get("columns") or []
                if isinstance(column, dict)
            }
        per_entry = definition.get("per_entry_fields")
        return dict(per_entry) if isinstance(per_entry, dict) else {}

    def walk(nodes: list, label: str, scope: dict) -> None:
        for node in nodes:
            if not isinstance(node, dict):
                continue
            tag = node.get("tag")
            attrs = node.get("attrs") or {}
            if tag == "g-field" and "stepper" in attrs:
                name = attrs.get("name")
                if attrs["stepper"] not in _STEPPER_VALUES:
                    raise SchemaError(
                        f"{label}: <g-field name={name!r}> has stepper="
                        f"{attrs['stepper']!r}; it takes no value, or 'reset'"
                    )
                definition = scope.get(name) or fields.get(name)
                if isinstance(definition, dict) and definition.get("type", "text") != "number":
                    raise SchemaError(
                        f"{label}: <g-field name={name!r} stepper> needs a number field"
                    )
            inner = row_names(attrs.get("over")) if tag == "g-repeat" else scope
            walk(node.get("children") or [], label, inner)

    for key, label in (("layout_ast", "layout_html"), ("mobile_layout_ast", "mobile_layout_html")):
        walk(list(document.get(key) or []), label, {})


def _check_order_blocks(document: dict, fields: dict) -> None:
    """Refuse a `<g-order>` that would lose what it holds, or keep its order nowhere.

    Its `field` must be a text field. Its children - and a `<g-if>`'s inside
    it, which lends them when it holds - must be blocks: a `<g-repeat>`, whose
    every row is one, or a `<g-order-item>` with a `key`. Anything else has no
    key to keep its place by, so it is refused rather than drawn somewhere
    the author did not put it. Orders do not nest.
    """

    def blocks(children: list, label: str) -> None:
        for child in children:
            tag = child.get("tag") if isinstance(child, dict) else None
            if tag not in _ORDER_CHILDREN:
                what = f"<{tag}>" if tag else "text"
                raise SchemaError(
                    f"{label}: <g-order> holds {what}; it takes only <g-repeat>, "
                    "<g-order-item> and <g-if>"
                )
            if tag == "g-if":
                blocks(child.get("children") or [], label)

    def walk(nodes: list, label: str, inside: bool) -> None:
        for node in nodes:
            if not isinstance(node, dict):
                continue
            tag = node.get("tag")
            attrs = node.get("attrs") or {}
            children = node.get("children") or []
            if tag == "g-order":
                if inside:
                    raise SchemaError(f"{label}: a <g-order> cannot sit inside another")
                field = attrs.get("field")
                definition = fields.get(field) if isinstance(field, str) else None
                if (
                    not isinstance(definition, dict)
                    or definition.get("type", "text") not in _ORDER_FIELD_TYPES
                ):
                    raise SchemaError(
                        f"{label}: <g-order> keeps its order in {field!r}, which must be "
                        "a text or textarea field"
                    )
                blocks(children, label)
            elif tag == "g-order-item" and not str(attrs.get("key") or "").strip():
                raise SchemaError(f"{label}: <g-order-item> needs a 'key'")
            walk(children, label, inside or tag == "g-order")

    for key, label in (("layout_ast", "layout_html"), ("mobile_layout_ast", "mobile_layout_html")):
        walk(list(document.get(key) or []), label, False)


def _derive_html_layouts(document: dict, scope: str) -> dict[str, Any]:
    """Parse a sheet's HTML layouts and scope their stylesheets.

    Returns the derived keys (``layout_ast``, ``styles_css`` and their
    ``mobile_`` counterparts) for whichever of them the document supplies.
    """
    derived: dict[str, Any] = {}

    layout_html = document.get("layout_html")
    if layout_html is not None:
        try:
            derived["layout_ast"] = parse_layout_html(layout_html)
        except LayoutHtmlError as exc:
            raise SchemaError(f"Invalid layout_html: {exc}") from exc

    styles = document.get("styles")
    if styles is not None:
        try:
            derived["styles_css"] = scope_styles(styles, scope)
        except StylesError as exc:
            raise SchemaError(f"Invalid styles: {exc}") from exc

    # A phone layout: the same parser, allowlist and caps as the desktop pair,
    # and independent of it - a sheet with a JSON `layout` can still ship one.
    # Its stylesheet shares the sheet's scope class; the client attaches one
    # stylesheet or the other, never both, so the two cannot mix.
    mobile_layout_html = document.get("mobile_layout_html")
    if mobile_layout_html is not None:
        try:
            derived["mobile_layout_ast"] = parse_layout_html(mobile_layout_html)
        except LayoutHtmlError as exc:
            raise SchemaError(f"Invalid mobile_layout_html: {exc}") from exc

    mobile_styles = document.get("mobile_styles")
    if mobile_styles is not None:
        if mobile_layout_html is None:
            raise SchemaError("mobile_styles needs a mobile_layout_html")
        try:
            derived["mobile_styles_css"] = scope_styles(mobile_styles, scope)
        except StylesError as exc:
            raise SchemaError(f"Invalid mobile_styles: {exc}") from exc

    return derived


def _check_content_pickers(fields: dict, content_types: dict, *, per_entry: bool = True) -> None:
    """Refuse a content_ref/content_list, or a per-entry one, naming no catalog.

    The picker would otherwise open on nothing, with no way for the player to
    know why. `per_entry` False leaves per-entry pickers unchecked: a stored
    schema installed before they were checked still loads, its picker opening
    on nothing as it always did, rather than the whole sheet going blank.
    """
    for field_name, definition in fields.items():
        if not isinstance(definition, dict):
            continue
        if definition.get("type") not in _CONTENT_TYPES_FIELDS:
            continue
        pickers = [(f"Field {field_name!r}", definition)] + [
            (f"Field {field_name!r} per-entry field {per_name!r}", per_definition)
            for per_name, per_definition in (definition.get("per_entry_fields") or {}).items()
            if per_entry
            and isinstance(per_definition, dict)
            and per_definition.get("type") in _CONTENT_TYPES_FIELDS
        ]
        for what, picker in pickers:
            wanted = picker.get("content_type")
            if not isinstance(wanted, str) or wanted not in content_types:
                declared = ", ".join(sorted(content_types)) or "none declared"
                raise SchemaError(
                    f"{what} picks from content type {wanted!r}, "
                    f"which the schema does not define (has: {declared})"
                )


def _check_entry_notes(fields: dict, known: set[str], images: frozenset) -> None:
    """Check each catalog picker's `entry_note` formula, its own and its per-entry ones.

    The note reads the candidate as `entry` beside the character's own names -
    what a prompt's `entry` step `filter` reads.
    """
    names = known | {PROMPT_ENTRY_NAME}
    for field_name, definition in fields.items():
        if not isinstance(definition, dict):
            continue
        pickers = [(f"Field {field_name!r}", definition)] + [
            (f"Field {field_name!r} per-entry field {per_name!r}", per_definition)
            for per_name, per_definition in (definition.get("per_entry_fields") or {}).items()
            if isinstance(per_definition, dict)
        ]
        for what, picker in pickers:
            if "entry_note" in picker:
                _validate_condition(picker["entry_note"], f"{what} entry_note", names, images)


def validate_schema(document: Any, *, scope: str = "gc-sheet", stored: bool = False) -> dict:
    """Validate a schema document, returning it normalised.

    ``stored`` is for a document already installed, checked again on the way
    out: what a later release began refusing that is no danger to render (a
    per-entry picker naming no content type, a grant reading a field its own
    prompt picks) is let through there, so a sheet that saved fine does not
    come back empty. Everything that guards the rendered markup is checked
    either way.

    The returned document gains two derived keys the renderer uses and the
    author never writes: ``layout_ast`` (the parsed, allowlisted HTML) and
    ``styles_css`` (the filtered, scoped stylesheet), plus ``mobile_layout_ast``
    and ``mobile_styles_css`` for a sheet that ships a phone layout as well.
    Deriving them here means
    the expensive, security-critical work happens once at install rather than on
    every render, and the client is handed data instead of markup.
    """
    document = _require_dict(document, "Schema")

    schema_id = document.get("id")
    if not isinstance(schema_id, str) or not _ID_RE.match(schema_id):
        raise SchemaError(
            "Schema 'id' must be lowercase letters, digits, and single hyphens "
            "or underscores (e.g. 'dnd-5e')"
        )

    name = document.get("name")
    if not isinstance(name, str) or not name.strip():
        raise SchemaError("Schema 'name' is required")

    fields = _require_dict(document.get("fields", {}), "'fields'")
    if len(fields) > MAX_FIELDS:
        raise SchemaError(f"Schema has more than {MAX_FIELDS} fields")
    for field_name, definition in fields.items():
        _validate_field(field_name, definition)

    computed = _require_dict(document.get("computed", {}), "'computed'")
    if len(computed) > MAX_COMPUTED:
        raise SchemaError(f"Schema has more than {MAX_COMPUTED} computed values")

    overlap = set(fields) & set(computed)
    if overlap:
        raise SchemaError(
            "These names are both a field and a computed value, which is "
            f"ambiguous: {', '.join(sorted(overlap))}"
        )

    known = set(fields) | set(computed)
    images = frozenset(image_fields(document))
    asts: dict[str, tuple] = {}
    for computed_name, definition in computed.items():
        ast = _validate_computed(computed_name, definition)
        asts[computed_name] = ast
        names = referenced_names(ast)
        unknown = names - known
        if unknown:
            raise SchemaError(
                f"Computed {computed_name!r} references unknown "
                f"{'names' if len(unknown) > 1 else 'name'}: {', '.join(sorted(unknown))}"
            )
        _reject_images(names, set(images), f"Computed {computed_name!r}")

    # `visible_if` on a field, and on a layout section, is checked with the same
    # rules as a formula: it is the same expression language. So is
    # `default_from`, which derives a field's starting value from the others.
    for field_name, definition in fields.items():
        _validate_condition(
            definition.get("visible_if"), f"Field {field_name!r} visible_if", known, images
        )
        if isinstance(definition, dict) and definition.get("default_from"):
            # Fields only, not computed values: a default is worked out while
            # the field values are being assembled, before anything is computed,
            # so a computed name here would silently read as nothing.
            try:
                _validate_condition(
                    definition["default_from"],
                    f"Field {field_name!r} default_from",
                    set(fields),
                    images,
                )
            except SchemaError as exc:
                if any(name in str(exc) for name in computed):
                    raise SchemaError(
                        f"{exc} - default_from can read fields but not computed "
                        "values, which are worked out after it"
                    ) from exc
                raise
        _validate_column_formulas(field_name, definition, fields, computed, images)

    content_types = _require_dict(document.get("content_types", {}), "'content_types'")
    if len(content_types) > MAX_CONTENT_TYPES:
        raise SchemaError(f"Schema has more than {MAX_CONTENT_TYPES} content types")
    for type_name, type_definition in content_types.items():
        _validate_content_type(type_name, type_definition)

    _check_content_pickers(fields, content_types, per_entry=not stored)
    _check_entry_notes(fields, known, images)
    if not stored:
        _check_entry_rows(fields, content_types, known, images)
        _check_text_formats(fields, content_types)

    prompts = document.get("prompts")
    prompt_names = set(prompts) if isinstance(prompts, dict) else set()
    for field_name, definition in fields.items():
        if isinstance(definition, dict) and "on_pick" in definition:
            _validate_on_pick(
                field_name, definition, fields, content_types, prompt_names
            )

    # The field that holds the character's name, kept in step with it.
    name_field = document.get("name_field")
    if name_field is not None:
        if not isinstance(name_field, str) or name_field not in fields:
            raise SchemaError(f"'name_field' names unknown field {name_field!r}")
        if (fields[name_field] or {}).get("type", "text") != "text":
            raise SchemaError(f"'name_field' {name_field!r} must be a text field")

    validators = document.get("validators", [])
    if not isinstance(validators, list):
        raise SchemaError("'validators' must be a list")
    if len(validators) > MAX_VALIDATORS:
        raise SchemaError(f"Schema has more than {MAX_VALIDATORS} validators")
    for index, validator in enumerate(validators):
        _validate_validator(index, validator, known, images)

    if "prompts" in document:
        _validate_prompts(prompts, fields, known, images, content_types)
        if not stored:
            _refuse_grants_reading_picks(prompts)
    if "start_prompt" in document:
        _validate_start_prompt(document["start_prompt"], prompt_names, known, images)
    if "actions" in document:
        _validate_actions(document["actions"], fields, known, images, prompt_names)

    # A field's `on_change`: writes, and prompts, that follow a change the
    # player makes to it by hand - a box ticked that asks what for, hit points
    # at 0 that end Concentration. They read the sheet with the new value.
    for field_name, definition in fields.items():
        if isinstance(definition, dict) and "on_change" in definition:
            _validate_write_steps(
                definition["on_change"],
                f"Field {field_name!r} on_change",
                fields,
                known,
                images,
                prompts=prompt_names,
            )

    if "layout" in document:
        _validate_layout(document["layout"], known, images)

    # The derived keys come only from their source fields. A document that
    # carries them already - written by hand, or copied from another user's
    # sheet - has them dropped and rebuilt, never passed along as written.
    normalised = {
        key: value for key, value in document.items() if key not in DERIVED_LAYOUT_KEYS
    }
    normalised.update(_derive_html_layouts(document, scope))
    _check_action_buttons(normalised, document.get("actions"), document.get("prompts"))
    _check_order_blocks(normalised, fields)
    _check_steppers(normalised, fields)
    if not stored:
        _refuse_each_reading_row_computed(normalised, fields)

    if "layout" not in document and document.get("layout_html") is None:
        # Neither layout given: the renderer falls back to listing fields in
        # declaration order, which is a usable sheet for a simple system.
        normalised["layout"] = [{"title": name, "fields": list(fields)}]

    return normalised

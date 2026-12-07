"""Validation of a sheet's ``actions`` and of the writes they and prompts make.

An action is a named button that changes several values at once; its steps,
and a prompt's ``apply``, are the same list of writes, checked by
``_validate_write_steps``. A ``<g-action>`` in the layout must name an action
or a prompt the sheet declares.
"""
from typing import Any

from .base import (
    ACTION_ROW_NAME,
    MAX_ACTIONS,
    MAX_ACTION_CONFIRM,
    MAX_ACTION_LABEL,
    MAX_ACTION_STEPS,
    PROMPT_ENTRY_NAME,
    SchemaError,
    _ACTION_SET_TYPES,
    _CONTENT_TYPES_FIELDS,
    _NAME_RE,
    _require_dict,
    _validate_formula,
    _validate_label,
)
from .entries import _GRANT_TARGETS


def _validate_write_steps(
    steps: Any,
    what: str,
    fields: dict,
    known: set[str],
    images: frozenset,
    *,
    prompts: set[str],
    prompt_verbs: bool = False,
    content_types: dict | None = None,
    may_open_prompts: bool = True,
) -> None:
    """Check a list of writes, as an action's `steps` or a prompt's `apply`.

    - `{"set": field, "to": formula}` writes one field.
    - `{"each": list, "where": condition, "set": {column: formula}}` writes
      columns of the rows `where` picks (every row without it), with `row`
      naming the row - a list's columns, or a content_list's per-entry fields.
    - `{"append": list, "values": {column: formula}}` adds a row to a list.
    - `{"prompt": name}` opens one of the sheet's prompts once the writes are
      made.

    A prompt's `apply` may also:

    - `{"add": multiselect, "values": formula}` add the values a formula lists
      to a multiselect, skipping any it already has;
    - `{"pick": content field, "entry": formula, "values": {field: formula}}`
      put the entry a formula names (an `entry` step's answer) in a content_ref
      or a new row of a content_list, with its per-entry fields, and follow
      its `on_pick` as a pick by hand. A list of entries (an `entries` step's
      answer) is picked one by one, each `values` formula reading the entry
      being picked as `entry`; into a content_ref, its first entry;
    - `{"unpick": content_list, "entry": formula}` take out of a content_list
      the row of the entry a formula names (an `entry` step's answer, or each
      of an `entries` step's) - an option given up for another. A reference
      is found by its id (the copy from the answer's source first), a
      freeform row by its name, in any case. The row is found when its turn
      comes, in the list as the picks before it left it, and is taken out as
      the sheet's own write, so the list's `on_change` does not follow. Its key leaves every `_granted`
      record too, unless a row still on the list answers to it, so a pick
      changed later does not take back the same entry added again by hand;
    - `{"grant": field, "from": formula, "names": formula, "carry": {key:
      formula}, "source": field}` grant as an `on_pick` rule does, its
      properties worked out by formulas - a level's class features. `from`
      lists ids (or a multiselect's values); `names`, in the same order, are
      what each falls back to when the catalog has no such id; `carry` sets
      values on those freeform entries, other than `name`, which `names`
      sets. A formula giving text is split on its commas, so a name holding
      a comma must come in a list; a list is taken item for item, and a
      content_list's rows by their `_ref` (in `from`) or `name` (in
      `names`). What it adds is recorded under
      `source` (a content_ref with `on_pick`, so picking another class there
      takes it back), or else under the pick that opened the prompt.

    The writes (`set`, `each`, `append`, `add`) are made first, then the
    picks and unpicks in the order written, then every `grant`, wherever it is
    written, into the lists as the picks left them. Every formula reads the
    sheet as it stood when the prompt opened, plus the answers - so a grant
    may not read a field the same prompt picks (it would read the value being
    replaced): it reads the answer that pick takes its entry from instead.
    """
    if not isinstance(steps, list) or not steps:
        raise SchemaError(f"{what} must be a non-empty list of steps")
    if len(steps) > MAX_ACTION_STEPS:
        raise SchemaError(f"{what} has more than {MAX_ACTION_STEPS} steps")

    def _row_keys(target: str, where: str, *, appendable: bool) -> set[str]:
        found = fields.get(target)
        definition: dict = found if isinstance(found, dict) else {}
        field_type = definition.get("type", "text") if isinstance(found, dict) else None
        allowed = ("list",) if appendable else ("list", "content_list")
        if field_type not in allowed:
            kinds = "a list" if appendable else "a list or a content_list"
            raise SchemaError(f"{where} targets {target!r}, which is not {kinds}")
        if field_type == "list":
            return {
                column["key"]
                for column in definition.get("columns") or []
                if isinstance(column, dict) and isinstance(column.get("key"), str)
            }
        return set(definition.get("per_entry_fields") or {})

    def _cells(values: Any, keys: set[str], target: str, where: str, names_known: set[str]) -> None:
        if not isinstance(values, dict) or not values:
            raise SchemaError(f"{where} needs an object of column formulas")
        for key, source in values.items():
            if key not in keys:
                raise SchemaError(f"{where} writes {key!r}, which {target!r} does not have")
            _validate_formula(source, f"{where} {key!r}", names_known, images)

    # An `on_skip` only writes: it runs because a prompt was put aside, so it
    # opens none of its own.
    verbs_allowed = (
        ["each", "append"]
        + (["prompt"] if may_open_prompts else [])
        + (["add", "pick", "unpick", "grant"] if prompt_verbs else [])
    )
    for step_index, step in enumerate(steps):
        step = _require_dict(step, f"{what} step {step_index}")
        where = f"{what} step {step_index}"
        verbs = [verb for verb in verbs_allowed if verb in step]
        if len(verbs) > 1 or (not verbs and "set" not in step):
            names = ", ".join(repr(verb) for verb in ["set", *verbs_allowed])
            raise SchemaError(f"{where} needs exactly one of {names}")
        verb = verbs[0] if verbs else "set"
        target = step[verb]

        if verb == "prompt":
            if not isinstance(target, str) or target not in prompts:
                raise SchemaError(f"{where} opens unknown prompt {target!r}")
            continue
        if not isinstance(target, str) or target not in fields:
            raise SchemaError(f"{where} targets unknown field {target!r}")
        field_type = (fields[target] or {}).get("type", "text")

        if verb == "set":
            if field_type not in _ACTION_SET_TYPES:
                raise SchemaError(
                    f"{where} sets {target!r}, a {field_type}; 'set' writes a single "
                    "value - change a list with 'each' or 'append'"
                )
            _validate_formula(step.get("to"), f"{where} 'to'", known, images)
        elif verb == "each":
            keys = _row_keys(target, where, appendable=False)
            row_known = known | {ACTION_ROW_NAME}
            if "where" in step:
                _validate_formula(step["where"], f"{where} 'where'", row_known, images)
            _cells(step.get("set"), keys, target, f"{where} 'set'", row_known)
        elif verb == "append":
            keys = _row_keys(target, where, appendable=True)
            _cells(step.get("values"), keys, target, f"{where} 'values'", known)
        elif verb == "add":
            if field_type != "multiselect":
                raise SchemaError(f"{where} adds to {target!r}, which is not a multiselect")
            _validate_formula(step.get("values"), f"{where} 'values'", known, images)
        elif verb == "unpick":
            if field_type != "content_list":
                raise SchemaError(f"{where} takes out of {target!r}, which is not a content_list")
            _validate_formula(step.get("entry"), f"{where} 'entry'", known, images)
        elif verb == "grant":
            _validate_prompt_grant(
                step, target, field_type, where, fields, known, images, content_types or {}
            )
        else:
            if field_type not in _CONTENT_TYPES_FIELDS:
                raise SchemaError(
                    f"{where} picks into {target!r}, which is not a content_ref or a content_list"
                )
            _validate_formula(step.get("entry"), f"{where} 'entry'", known, images)
            if "values" in step:
                # Each value reads the entry being picked as `entry`, so a list
                # of entries picked at once can carry per-entry values.
                keys = set((fields[target] or {}).get("per_entry_fields") or {})
                _cells(
                    step["values"], keys, target, f"{where} 'values'", known | {PROMPT_ENTRY_NAME}
                )


def _validate_prompt_grant(
    step: dict,
    target: str,
    field_type: str,
    where: str,
    fields: dict,
    known: set[str],
    images: frozenset,
    content_types: dict,
) -> None:
    """Check a prompt's `grant` step: an `on_pick` grant whose properties are formulas."""
    if field_type not in _GRANT_TARGETS:
        raise SchemaError(
            f"{where} grants into {target!r}, a {field_type}; it must be a multiselect "
            "or a content_list"
        )
    _validate_formula(step.get("from"), f"{where} 'from'", known, images)
    for key in ("names", "carry"):
        if key in step and field_type != "content_list":
            raise SchemaError(f"{where} {key!r} needs a content_list target")
    if "names" in step:
        _validate_formula(step["names"], f"{where} 'names'", known, images)
    if "carry" in step:
        carry = step["carry"]
        if not isinstance(carry, dict) or not carry:
            raise SchemaError(f"{where} 'carry' must be an object of field: formula")
        # A freeform entry has the fields of the list's content type.
        target_fields = set(
            (content_types.get((fields[target] or {}).get("content_type")) or {}).get("fields")
            or {}
        )
        for key, formula in carry.items():
            if key == "name":
                raise SchemaError(f"{where} carries 'name', which 'names' sets")
            if key not in target_fields:
                raise SchemaError(
                    f"{where} carries into {key!r}, which the target's content type "
                    "does not declare"
                )
            _validate_formula(formula, f"{where} 'carry' {key!r}", known, images)
    if "source" in step:
        source = step["source"]
        definition = fields.get(source) if isinstance(source, str) else None
        if (
            not isinstance(definition, dict)
            or definition.get("type") != "content_ref"
            or not definition.get("on_pick")
        ):
            raise SchemaError(
                f"{where} 'source' must name a content_ref field with on_pick, "
                f"not {source!r}"
            )


def _validate_actions(
    actions: Any, fields: dict, known: set[str], images: frozenset, prompts: set[str]
) -> None:
    """Check a sheet's `actions`: named buttons that change several values at once.

    A rest is the example - every "used" counter that recovers on a long rest
    back to nought, hit points to their maximum, death saves cleared. Each step
    is data, as an `on_pick` rule is: a target and a formula, read against the
    sheet as it stands when the button is pressed. Nothing here is about one
    game; an action is only a list of writes the player could make by hand
    (see `_validate_write_steps`).
    """
    if not isinstance(actions, list):
        raise SchemaError("'actions' must be a list")
    if len(actions) > MAX_ACTIONS:
        raise SchemaError(f"Schema has more than {MAX_ACTIONS} actions")

    seen: set[str] = set()
    for index, action in enumerate(actions):
        action = _require_dict(action, f"Action {index}")
        name = action.get("name")
        if not isinstance(name, str) or not _NAME_RE.match(name):
            raise SchemaError(f"Action {index} needs a 'name' that is a valid identifier")
        if name in seen:
            raise SchemaError(f"Two actions are named {name!r}")
        seen.add(name)
        what = f"Action {name!r}"

        _validate_label(action.get("label"), what, MAX_ACTION_LABEL)
        confirm = action.get("confirm")
        if confirm is not None and (
            not isinstance(confirm, str) or not confirm.strip() or len(confirm) > MAX_ACTION_CONFIRM
        ):
            raise SchemaError(f"{what} 'confirm' must be text under {MAX_ACTION_CONFIRM} characters")
        if not isinstance(action.get("steps"), list) or not action.get("steps"):
            raise SchemaError(f"{what} needs a non-empty list of 'steps'")
        _validate_write_steps(action["steps"], what, fields, known, images, prompts=prompts)


def _check_action_buttons(document: dict, actions: Any, prompts: Any) -> None:
    """Refuse a `<g-action>` naming an action or a prompt the sheet lacks.

    The client renders nothing for an unknown `name` or `prompt`, so a typo
    would otherwise leave a missing button and no error anywhere.
    """
    prompt_names = set(prompts) if isinstance(prompts, dict) else set()
    names = {
        action["name"]
        for action in actions or []
        if isinstance(action, dict) and isinstance(action.get("name"), str)
    }
    for key, label in (("layout_ast", "layout_html"), ("mobile_layout_ast", "mobile_layout_html")):
        stack = list(document.get(key) or [])
        while stack:
            node = stack.pop()
            if not isinstance(node, dict):
                continue
            if node.get("tag") == "g-action":
                attrs = node.get("attrs") or {}
                if "prompt" in attrs:
                    if attrs["prompt"] not in prompt_names:
                        raise SchemaError(
                            f"{label}: <g-action> opens unknown prompt {attrs['prompt']!r}"
                        )
                    continue
                name = attrs.get("name")
                if name not in names:
                    raise SchemaError(f"{label}: <g-action> names unknown action {name!r}")
            stack.extend(node.get("children") or [])

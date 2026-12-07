"""Validation of a sheet's ``prompts``: windows that ask the player a few questions.

A prompt's steps, its pages, the prompt a sheet opens with, and the grants
that must not read a field the same prompt picks.
"""
from typing import Any

from ..expressions import parse, referenced_names
from .actions import _validate_write_steps
from .base import (
    MAX_PROMPTS,
    MAX_PROMPT_LABEL,
    MAX_PROMPT_OPTIONS,
    MAX_PROMPT_STEPS,
    PROMPT_ANSWER_NAME,
    PROMPT_ENTRY_NAME,
    PROMPT_ROW_NAME,
    SchemaError,
    _NAME_RE,
    _PATTERN_RE,
    _PROMPT_CATALOG_STEPS,
    _PROMPT_STEP_TYPES,
    _require_dict,
    _validate_condition,
    _validate_formula,
    _validate_label,
)
from .entries import MAX_CHOOSE_COUNT


def _refuse_grants_reading_picks(prompts: dict) -> None:
    """Refuse a prompt's grant formula that reads a field the prompt picks.

    Grants are worked out against the sheet as the prompt opened, so such a
    formula reads the old value - the class being replaced - and grants the
    wrong features with no sign of why. Run once `_validate_prompts` has
    checked every formula parses.
    """
    for prompt_name, prompt in prompts.items():
        steps = [step for step in prompt.get("apply") or [] if isinstance(step, dict)]
        picked = {
            step[verb]
            for step in steps
            for verb in ("pick", "unpick")
            if isinstance(step.get(verb), str)
        }
        for step_index, step in enumerate(steps):
            if not picked or not isinstance(step.get("grant"), str):
                continue
            carry = step.get("carry")
            formulas = [("from", step.get("from")), ("names", step.get("names"))] + [
                (f"carry {key!r}", formula)
                for key, formula in (carry.items() if isinstance(carry, dict) else [])
            ]
            for key, formula in formulas:
                if not isinstance(formula, str):
                    continue
                reads = referenced_names(parse(formula)) & picked
                if reads:
                    name = sorted(reads)[0]
                    raise SchemaError(
                        f"Prompt {prompt_name!r} 'apply' step {step_index} {key!r} reads "
                        f"{name!r}, which this prompt picks: grants are worked out as the "
                        f"prompt opened, so read the answer {name!r} is picked from instead"
                    )


def _validate_prompt_options(options: Any, where: str, known: set[str], images: frozenset) -> None:
    """A step's options: a list written out, or a formula that lists them."""
    if isinstance(options, str):
        _validate_formula(options, f"{where} 'options'", known, images)
        return
    if not isinstance(options, list) or not options:
        raise SchemaError(f"{where} needs 'options': a non-empty list or a formula")
    if len(options) > MAX_PROMPT_OPTIONS:
        raise SchemaError(f"{where} lists more than {MAX_PROMPT_OPTIONS} options")
    for option in options:
        value = option.get("value") if isinstance(option, dict) else option
        label = option.get("label", "") if isinstance(option, dict) else ""
        if (
            not isinstance(value, (str, int))
            or isinstance(value, bool)
            or not isinstance(label, str)
        ):
            raise SchemaError(f"{where} options must be text or {{value, label}} objects")


def _validate_start_prompt(
    start: Any, prompt_names: set[str], known: set[str], images: frozenset
) -> None:
    """Check a sheet's `start_prompt`: `{"prompt": name, "when": condition}`.

    The prompt the sheet opens by itself when a character is opened and
    `when` holds - a new character's first level. Put off, it is not kept
    with the prompts a pick opened: it opens again the next time, while
    `when` still holds.
    """
    start = _require_dict(start, "'start_prompt'")
    target = start.get("prompt")
    if not isinstance(target, str) or target not in prompt_names:
        raise SchemaError(f"'start_prompt' opens unknown prompt {start.get('prompt')!r}")
    _validate_condition(start.get("when"), "'start_prompt' when", known, images)


def _validate_prompt_count(count: Any, where: str, base: set[str], images: frozenset) -> None:
    """A `choose` or `entries` step's `count`: 1-20, or a formula (which may give 0)."""
    if isinstance(count, str):
        _validate_formula(count, f"{where} 'count'", base, images)
    elif isinstance(count, bool) or not isinstance(count, int) or not (
        1 <= count <= MAX_CHOOSE_COUNT
    ):
        raise SchemaError(f"{where} 'count' must be 1-{MAX_CHOOSE_COUNT} or a formula")


def _validate_prompt_step(
    step: dict,
    kind: str,
    where: str,
    fields: dict,
    base: set[str],
    images: frozenset,
    content_types: dict,
) -> None:
    """Check one prompt step's own properties, by its `type`."""
    if kind == "choose":
        target = step.get("target")
        if target is not None and (
            not isinstance(target, str)
            or target not in fields
            or (fields[target] or {}).get("type") != "multiselect"
        ):
            raise SchemaError(f"{where} 'target' must name a multiselect field")
        if "options" in step:
            _validate_prompt_options(step["options"], where, base, images)
        elif target is None:
            raise SchemaError(f"{where} needs 'options' or a multiselect 'target'")
        _validate_prompt_count(step.get("count", 1), where, base, images)
    elif kind == "distribute":
        _validate_prompt_options(step.get("options"), where, base, images)
        patterns = step.get("patterns")
        if (
            not isinstance(patterns, list)
            or not patterns
            or len(patterns) > 10
            or not all(isinstance(p, str) and _PATTERN_RE.match(p) for p in patterns)
        ):
            raise SchemaError(
                f"{where} needs 'patterns': the amounts the points may be spread in, "
                'such as ["2", "1,1"]'
            )
    elif kind in _PROMPT_CATALOG_STEPS:
        content_type = step.get("content_type")
        if not isinstance(content_type, str) or content_type not in content_types:
            raise SchemaError(f"{where} picks from unknown content type {content_type!r}")
        filters = step.get("filters")
        if filters is not None and (
            not isinstance(filters, dict)
            or not all(
                isinstance(value, (str, int)) and not isinstance(value, bool)
                for value in filters.values()
            )
        ):
            raise SchemaError(f"{where} 'filters' must map properties to fixed values")
        if "filter" in step:
            _validate_formula(
                step["filter"], f"{where} 'filter'", base | {PROMPT_ENTRY_NAME}, images
            )
        if kind == "entries":
            _validate_prompt_count(step.get("count", 1), where, base, images)
    elif kind == "number":
        for formula in ("default", "average"):
            if formula in step:
                _validate_formula(step[formula], f"{where} {formula!r}", base, images)
        for bound in ("min", "max"):
            value = step.get(bound)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (int, float))
            ):
                raise SchemaError(f"{where} {bound!r} must be a number")
    else:
        _validate_prompt_options(step.get("options"), where, base, images)


def _validate_prompt_pages(name: str, prompt: dict, prompt_names: set[str]) -> None:
    """Check a prompt's `paged`, its `pages` and each step's `page`.

    A paged prompt shows one page at a time. A step's `page` names the page it
    is on; a step without one is alone on its own. `pages` describes them by
    name: a `label`, and `later`, another of the sheet's prompts - kept among
    the choices still to make when the player skips that page.
    """
    what = f"Prompt {name!r}"
    paged = prompt.get("paged", False)
    if not isinstance(paged, bool):
        raise SchemaError(f"{what} 'paged' must be true or false")
    steps = [step for step in prompt.get("steps") or [] if isinstance(step, dict)]
    used: set[str] = set()
    for step in steps:
        if "page" not in step:
            continue
        page = step["page"]
        where = f"{what} step {step.get('key')!r}"
        if not paged:
            raise SchemaError(f"{where} has a 'page', which only a paged prompt shows")
        if not isinstance(page, str) or not _NAME_RE.match(page):
            raise SchemaError(f"{where} 'page' must be a valid identifier")
        used.add(page)
    if "pages" not in prompt:
        return
    if not paged:
        raise SchemaError(f"{what} has 'pages', which only a paged prompt shows")
    pages = _require_dict(prompt["pages"], f"{what} 'pages'")
    for page_name, page in pages.items():
        where = f"{what} page {page_name!r}"
        if not isinstance(page_name, str) or not _NAME_RE.match(page_name):
            raise SchemaError(f"{where} needs a name that is a valid identifier")
        if page_name not in used:
            raise SchemaError(f"{where} is not the 'page' of any of its steps")
        page = _require_dict(page, where)
        _validate_label(page.get("label"), where, MAX_PROMPT_LABEL, required=False)
        if "later" in page:
            later = page["later"]
            if not isinstance(later, str) or later not in prompt_names:
                raise SchemaError(f"{where} 'later' names unknown prompt {later!r}")
            if later == name:
                raise SchemaError(f"{where} 'later' must name another prompt, not its own")


def _validate_prompts(
    prompts: Any, fields: dict, known: set[str], images: frozenset, content_types: dict
) -> None:
    """Check a sheet's `prompts`: windows asking the player for a few answers.

    A level gained is the example: the hit points rolled, then an ability
    increase or a feat, the feat picked from the catalog. Each prompt is a
    list of `steps`, one question each, and an `apply` list of writes made
    once the player confirms - the same writes an action makes, reading what
    was answered as `answer.<key>` and the entry whose pick opened the prompt
    as `row`. A step's `visible_if` hides it until an earlier answer calls for
    it, so one prompt can branch.

    Steps, by `type`:

    - `choose`: `count` values from `options` (or the `target` multiselect's),
      leaving out those `target` already has.
    - `distribute`: points spread over `options` in one of the `patterns`
      allowed, each a comma-separated list of amounts ("2", "1,1").
    - `entry`: one catalog entry of `content_type`, narrowed by fixed
      `filters` and a `filter` formula reading the candidate as `entry`.
    - `entries`: `count` catalog entries, chosen as `entry` chooses one.
    - `number`: a number, starting from `default`, with a button for `average`.
    - `select`: one of `options`.

    A step's `label_formula`, when it works out to some text, is shown in
    place of its `label` - the kind of option a class replaces. A `paged`
    prompt shows its steps a page at a time (see `_validate_prompt_pages`).
    """
    prompts = _require_dict(prompts, "'prompts'")
    if len(prompts) > MAX_PROMPTS:
        raise SchemaError(f"Schema has more than {MAX_PROMPTS} prompts")
    names = set(prompts)
    base = known | {PROMPT_ANSWER_NAME, PROMPT_ROW_NAME}

    for name, prompt in prompts.items():
        if not isinstance(name, str) or not _NAME_RE.match(name):
            raise SchemaError(f"Prompt {name!r} needs a name that is a valid identifier")
        what = f"Prompt {name!r}"
        prompt = _require_dict(prompt, what)
        _validate_label(prompt.get("label"), what, MAX_PROMPT_LABEL)

        steps = prompt.get("steps")
        if not isinstance(steps, list) or not steps:
            raise SchemaError(f"{what} needs a non-empty list of 'steps'")
        if len(steps) > MAX_PROMPT_STEPS:
            raise SchemaError(f"{what} has more than {MAX_PROMPT_STEPS} steps")
        keys: set[str] = set()
        for index, step in enumerate(steps):
            where = f"{what} step {index}"
            step = _require_dict(step, where)
            key = step.get("key")
            if not isinstance(key, str) or not _NAME_RE.match(key):
                raise SchemaError(f"{where} needs a 'key' that is a valid identifier")
            if key in keys:
                raise SchemaError(f"{what} has two steps keyed {key!r}")
            keys.add(key)
            where = f"{what} step {key!r}"
            kind = step.get("type")
            if not isinstance(kind, str) or kind not in _PROMPT_STEP_TYPES:
                allowed = ", ".join(sorted(_PROMPT_STEP_TYPES))
                raise SchemaError(f"{where} needs a 'type': one of {allowed}")
            _validate_label(step.get("label"), where, MAX_PROMPT_LABEL, required=False)
            if "label_formula" in step:
                _validate_formula(step["label_formula"], f"{where} 'label_formula'", base, images)
            _validate_condition(step.get("visible_if"), f"{where} visible_if", base, images)
            _validate_prompt_step(step, kind, where, fields, base, images, content_types)
        _validate_prompt_pages(name, prompt, names)

        _validate_write_steps(
            prompt.get("apply"),
            f"{what} 'apply'",
            fields,
            base,
            images,
            prompts=names,
            prompt_verbs=True,
            content_types=content_types,
        )
        # What putting the prompt aside does instead of keeping it for later:
        # a box ticked to open it, unticked again.
        if "on_skip" in prompt:
            _validate_write_steps(
                prompt["on_skip"],
                f"{what} 'on_skip'",
                fields,
                known,
                images,
                prompts=names,
                may_open_prompts=False,
            )

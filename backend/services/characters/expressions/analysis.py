"""What a parsed formula reads, worked out without evaluating it.

Schema validation uses these to order computed values by dependency and to
catch a formula reading a list row's value that only the sheet on screen works
out.

There is no twin of this module in the frontend engine
(``frontend/src/components/characters/expressions/``): the server validates
schemas, so only it needs to look inside a formula this way.
"""
from typing import Any, Optional

from .each import ROW_NAME, _EACH_FORMS


def referenced_names(node: tuple) -> set[str]:
    """Every top-level field name an AST reads, for dependency ordering.

    Inside a per-row form's row formulas `row` names the row, not a field, so
    it is left out there.
    """
    found: set[str] = set()
    stack: list[tuple[Any, bool]] = [(node, False)]
    while stack:
        current, in_row = stack.pop()
        if not isinstance(current, tuple):
            if isinstance(current, list):
                stack.extend((item, in_row) for item in current)
            continue
        if current[0] == "name":
            if not (in_row and current[1][0] == ROW_NAME):
                found.add(current[1][0])
            continue
        if current[0] == "call" and current[1] in _EACH_FORMS and current[2]:
            args = current[2]
            # The list is read in the surrounding scope; the rest per row.
            # max_each/min_each's empty-list fallback is outer too.
            outer = [args[0]]
            inner = list(args[1:])
            if current[1] in ("max_each", "min_each") and len(args) > 3:
                outer.append(args[3])
                inner = list(args[1:3]) + list(args[4:])
            stack.extend((item, in_row) for item in outer)
            stack.extend((item, True) for item in inner)
            continue
        stack.extend((item, in_row) for item in current[1:])
    return found


#: Catalog functions that read a named property of each entry, and where the
#: property names sit among their arguments.
_PROPERTY_ARGS: dict[str, tuple[int, ...]] = {
    "ref": (1,), "sum_refs": (1,), "count_refs": (1,), "sum_qty": (1, 2), "at": (2,),
}


def row_reads(node: tuple) -> set[str]:
    """Every `row.<name>` an AST reads outside a per-row form, by name."""
    found: set[str] = set()
    stack: list[Any] = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, list):
            stack.extend(current)
            continue
        if not isinstance(current, tuple):
            continue
        if current[0] == "name":
            path = current[1]
            if len(path) > 1 and path[0] == ROW_NAME:
                found.add(path[1])
            continue
        if current[0] == "call" and current[1] in _EACH_FORMS and current[2]:
            # The rows' own `row` is another row; only the list and the
            # max_each/min_each fallback read the outer one.
            args = current[2]
            stack.append(args[0])
            if current[1] in ("max_each", "min_each") and len(args) > 3:
                stack.append(args[3])
            continue
        stack.extend(current[1:])
    return found


def each_row_reads(node: tuple, names_by_list: dict[str, set[str]]) -> Optional[tuple[str, str]]:
    """The first value a formula reads off a list's stored rows that only the screen has.

    `names_by_list` maps a list field to the row names it does not store - a
    content_list's `row_computed` values, worked out by the sheet on screen and
    never by a formula here. Returns `(list, name)` for the first such read, or
    None: `row.<name>` inside a per-row form over that list (named directly, as
    its first argument), or the name quoted as the property of a catalog
    function over it - `sum_refs(list, 'name')`. A nested form's `row` is its
    own row, and `row` outside any form is left alone: there it is whatever
    row the caller laid in the context.
    """
    stack: list[tuple[Any, Optional[str]]] = [(node, None)]
    while stack:
        current, row_list = stack.pop()
        if not isinstance(current, tuple):
            if isinstance(current, list):
                stack.extend((item, row_list) for item in current)
            continue
        if current[0] == "name":
            path = current[1]
            if (
                row_list is not None
                and len(path) > 1
                and path[0] == ROW_NAME
                and path[1] in names_by_list.get(row_list, ())
            ):
                return row_list, path[1]
            continue
        if current[0] == "call" and current[1] in _PROPERTY_ARGS and current[2]:
            args = current[2]
            over = args[0]
            if isinstance(over, tuple) and over[0] == "name" and len(over[1]) == 1:
                stored_only = names_by_list.get(over[1][0], set())
                for position in _PROPERTY_ARGS[current[1]]:
                    prop = args[position] if len(args) > position else None
                    if (
                        isinstance(prop, tuple)
                        and prop[0] == "const"
                        and prop[1] in stored_only
                    ):
                        return over[1][0], str(prop[1])
        if current[0] == "call" and current[1] in _EACH_FORMS and current[2]:
            args = current[2]
            over = args[0]
            inner_list = (
                over[1][0]
                if isinstance(over, tuple) and over[0] == "name" and len(over[1]) == 1
                else None
            )
            outer = [args[0]]
            inner = list(args[1:])
            if current[1] in ("max_each", "min_each") and len(args) > 3:
                outer.append(args[3])
                inner = list(args[1:3]) + list(args[4:])
            stack.extend((item, row_list) for item in outer)
            stack.extend((item, inner_list) for item in inner)
            continue
        stack.extend((item, row_list) for item in current[1:])
    return None

"""Reading YAML that someone else wrote: a paste, an upload, an add-on source.

``yaml.safe_load`` never runs code, but it does build whatever the text
describes, and two YAML features let a few hundred bytes describe gigabytes or
blow the stack:

* **Aliases.** ``*name`` repeats an anchored node, and an anchor can hold
  aliases of the one before it, so each level multiplies the size of the
  result. Nothing Grimoire reads needs them, so they are refused outright.
* **Nesting.** The composer recurses once per level, so text like ``[[[[...``
  runs out of stack. Documents are capped at ``MAX_DEPTH`` levels, far beyond
  any real sheet, manifest or index (which stay under about a dozen).

Both are refused while the document is being composed, before any of it is
built. The error is a ``yaml.YAMLError``, so callers already handling a
malformed document need no new ``except``. So is a value that reads as a type
but cannot be built - ``2026-13-45`` looks like a date and is not one - which
``yaml.safe_load`` lets out as a bare ``ValueError``.

Most of what comes out is stored in a JSON column or sent back as JSON, so
the types JSON has no spelling for are not built. An unquoted date
(``version: 2026-01-01``) is an innocent thing to write, so a date or time is
kept as the text it was written as. A mapping key is always the text it was
written as - ``on:``, ``1:`` and ``~:`` are the keys ``"on"``, ``"1"`` and
``"~"``, not a boolean, a number and a null - and a list or mapping used as a
key is refused. Binary data (``!!binary``) and sets (``!!set``) have no JSON
spelling and nothing here needs them, so they are refused too. So are
``.inf``, ``.nan`` and a number too large to be anything but infinite
(``1.0e+999``), which JSON has no spelling for either - PostgreSQL's JSON columns
and the API's responses both refuse them - and a whole number longer than
``MAX_INT_BITS``, more digits than Python will write out as text.
"""
import math
from typing import IO, Any, NoReturn, Union

import yaml
from yaml.composer import ComposerError
from yaml.constructor import ConstructorError

__all__ = ["MAX_DEPTH", "MAX_INT_BITS", "UntrustedYAMLError", "safe_load", "too_deep"]

#: How many levels of mapping and list a document may nest.
MAX_DEPTH = 100

#: The most bits a whole number may have: about 4200 decimal digits, under the
#: 4300 Python will write out.
MAX_INT_BITS = 14_000


class UntrustedYAMLError(ComposerError):
    """The document uses an alias, or nests deeper than ``MAX_DEPTH``."""


class _BoundedLoader(yaml.SafeLoader):
    """``SafeLoader`` without aliases, and with a nesting limit."""

    def __init__(self, stream: Union[str, bytes, IO[str], IO[bytes]]) -> None:
        super().__init__(stream)
        self._depth = 0

    def compose_node(self, parent: Any, index: Any) -> Any:
        event = self.peek_event()
        if isinstance(event, yaml.AliasEvent):
            raise UntrustedYAMLError(
                None, None, "aliases (*name) are not supported", event.start_mark
            )
        self._depth += 1
        try:
            if self._depth > MAX_DEPTH:
                raise UntrustedYAMLError(
                    None, None, f"nested more than {MAX_DEPTH} levels deep", event.start_mark
                )
            return super().compose_node(parent, index)
        finally:
            self._depth -= 1

    def construct_mapping(self, node: yaml.Node, deep: bool = False) -> dict[Any, Any]:
        """A mapping whose keys are the text they were written as.

        YAML 1.1 reads ``on``, ``yes``, ``1`` and ``~`` as a boolean, a number
        and a null, which a document stored as JSON cannot keep as keys - and
        ``1:`` beside ``'1':`` would quietly collapse into one once it was. A
        repeated key, either way, keeps its last value, as it always has.
        """
        if not isinstance(node, yaml.MappingNode):
            raise ConstructorError(
                None, None, f"expected a mapping, but found {node.id}", node.start_mark
            )
        self.flatten_mapping(node)  # ``<<:`` merge keys, as SafeLoader reads them
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            if not isinstance(key_node, yaml.ScalarNode):
                raise ConstructorError(
                    None, None, "a key must be plain text, not a list or a mapping",
                    key_node.start_mark,
                )
            mapping[str(key_node.value)] = self.construct_object(value_node, deep=deep)
        return mapping

    def construct_timestamp_text(self, node: yaml.Node) -> str:
        """A date or time, as the text it was written as.

        It is still read as a date first, so one that cannot be (``2026-13-45``)
        is refused as before rather than quietly kept.
        """
        text = str(self.construct_scalar(node))
        # ``!!timestamp`` can be written on anything, and the stock reader fails
        # with an AttributeError on text that is not shaped like a date at all.
        if not isinstance(node, yaml.ScalarNode) or not self.timestamp_regexp.match(text):
            raise ConstructorError(None, None, f"{text!r} is not a date", node.start_mark)
        self.construct_yaml_timestamp(node)
        return text

    def construct_bounded_int(self, node: yaml.Node) -> int:
        """A whole number, refused when it is too long to write back out.

        Python will not turn a number of more than 4300 digits into decimal
        text, and holds decimal input to the same cap, but reads ``0x``,
        ``0o``, ``0b`` and base-60 numbers without it - so one of those could
        be read and then fail when stored or sent back as JSON.
        """
        value: int = self.construct_yaml_int(node)
        if value.bit_length() > MAX_INT_BITS:
            raise ConstructorError(None, None, "a number is too long", node.start_mark)
        return value

    def construct_finite_float(self, node: yaml.Node) -> float:
        """A number with a decimal point or exponent, refused when not finite."""
        value: float = self.construct_yaml_float(node)
        if not math.isfinite(value):
            raise ConstructorError(
                None, None, "a number must be finite, not infinite or NaN", node.start_mark
            )
        return value

    def refuse_type(self, node: yaml.Node) -> NoReturn:
        kind = "binary data (!!binary)" if node.tag.endswith(":binary") else "a set (!!set)"
        raise ConstructorError(None, None, f"{kind} is not supported", node.start_mark)


_BoundedLoader.add_constructor(
    "tag:yaml.org,2002:timestamp", _BoundedLoader.construct_timestamp_text
)
_BoundedLoader.add_constructor("tag:yaml.org,2002:int", _BoundedLoader.construct_bounded_int)
_BoundedLoader.add_constructor(
    "tag:yaml.org,2002:float", _BoundedLoader.construct_finite_float
)
_BoundedLoader.add_constructor("tag:yaml.org,2002:binary", _BoundedLoader.refuse_type)
_BoundedLoader.add_constructor("tag:yaml.org,2002:set", _BoundedLoader.refuse_type)


def safe_load(stream: Union[str, bytes, IO[str], IO[bytes]]) -> Any:
    """``yaml.safe_load`` that refuses aliases and runaway nesting."""
    loader = _BoundedLoader(stream)
    try:
        return loader.get_single_data()
    except (ValueError, OverflowError) as exc:
        raise yaml.constructor.ConstructorError(
            None, None, f"a value could not be read: {exc}", None
        ) from exc
    finally:
        loader.dispose()


def too_deep(value: Any, limit: int = MAX_DEPTH) -> bool:
    """Whether ``value`` nests lists and dicts more than ``limit`` levels deep.

    For data parsed some other way (JSON, say) that is about to be walked
    recursively. Iterative, so it cannot itself run out of stack.
    """
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict):
            children: Any = item.values()
        elif isinstance(item, list):
            children = item
        else:
            continue
        if depth >= limit:
            return True
        stack.extend((child, depth + 1) for child in children)
    return False

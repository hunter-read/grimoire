"""Turning a formula's text into an AST: the tokeniser and the parser.

A formula is parsed, never executed: a hand-written recursive-descent parser
produces nested tuples that only ``evaluate`` walks. The bounds on what it
accepts (length, nesting, number literals) live here.

Mirrors ``frontend/src/components/characters/expressions/parser.ts``. The two
engines must agree, so a change here almost always needs the same change there.
"""
import re
from typing import Any

from .each import _EACH_FORMS
from .functions import FUNCTIONS
from .values import ExpressionError

#: How deeply parentheses, calls, conditionals and unary operators may nest.
#: Each level costs about nine Python frames, so this stays far inside the
#: interpreter's recursion limit (about 3,000 parentheses used to exhaust it).
MAX_EXPRESSION_DEPTH = 64

#: The longest expression parsed, in characters. The longest in the community
#: sheets is about 4,000; a formula on a list column runs once per row, so this
#: keeps one sheet's cost bounded.
MAX_EXPRESSION_LENGTH = 20_000

#: The longest number literal accepted, in characters. Far beyond any real
#: sheet; Python refuses to parse an int of more than 4,300 digits at all.
MAX_NUMBER_LENGTH = 32


# --- tokeniser -----------------------------------------------------------

_TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<number>\d+\.\d+|\d+)
  | (?P<string>'[^']*'|"[^"]*")
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op><=|>=|==|!=|&&|\|\||[-+*/%<>(),?:.])
    """,
    re.VERBOSE,
)

# Word operators are tokenised as names, then promoted here. Keeping them out of
# the regex means `android` does not tokenise as `and` + `roid`.
_WORD_OPS = {"and": "&&", "or": "||", "not": "not"}
_KEYWORDS = {"true": True, "false": False, "null": None}


def _tokenise(source: str) -> list[tuple[str, Any]]:
    tokens: list[tuple[str, Any]] = []
    pos = 0
    length = len(source)
    while pos < length:
        match = _TOKEN_RE.match(source, pos)
        if not match:
            raise ExpressionError(f"Unexpected character {source[pos]!r} at {pos}")
        pos = match.end()
        kind = match.lastgroup
        text = match.group()
        if kind == "ws":
            continue
        if kind == "number":
            if len(text) > MAX_NUMBER_LENGTH:
                raise ExpressionError(f"Number at {match.start()} is too long")
            tokens.append(("num", float(text) if "." in text else int(text)))
        elif kind == "string":
            tokens.append(("str", text[1:-1]))
        elif kind == "name":
            lowered = text.lower()
            if lowered in _WORD_OPS:
                tokens.append(("op", _WORD_OPS[lowered]))
            elif lowered in _KEYWORDS:
                tokens.append(("lit", _KEYWORDS[lowered]))
            else:
                tokens.append(("name", text))
        else:
            tokens.append(("op", text))
    tokens.append(("end", None))
    return tokens


# --- parser --------------------------------------------------------------
# Precedence climbing, loosest binding first. Each level returns an AST node:
# a tuple whose first element names the node type.

_COMPARISONS = {"==", "!=", "<", "<=", ">", ">="}


class _Parser:
    def __init__(self, tokens: list[tuple[str, Any]]):
        self.tokens = tokens
        self.pos = 0
        self.depth = 0

    def descend(self) -> None:
        """Count one level of nesting, refusing past MAX_EXPRESSION_DEPTH."""
        self.depth += 1
        if self.depth > MAX_EXPRESSION_DEPTH:
            raise ExpressionError(
                f"Expression is nested more than {MAX_EXPRESSION_DEPTH} levels deep"
            )

    def peek(self) -> tuple[str, Any]:
        return self.tokens[self.pos]

    def take(self) -> tuple[str, Any]:
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def expect_op(self, op: str) -> None:
        kind, value = self.take()
        if kind != "op" or value != op:
            raise ExpressionError(f"Expected {op!r}, found {value!r}")

    def at_op(self, *ops: str) -> bool:
        kind, value = self.peek()
        return kind == "op" and value in ops

    # conditional  →  or  [ '?' expr ':' expr ]
    def parse_expression(self) -> tuple:
        # Every nested sub-expression (parentheses, call arguments, conditional
        # branches) comes back through here, so this is where depth is counted.
        self.descend()
        try:
            condition = self.parse_or()
            if self.at_op("?"):
                self.take()
                when_true = self.parse_expression()
                self.expect_op(":")
                when_false = self.parse_expression()
                return ("cond", condition, when_true, when_false)
            return condition
        finally:
            self.depth -= 1

    def parse_or(self) -> tuple:
        node = self.parse_and()
        while self.at_op("||"):
            self.take()
            node = ("or", node, self.parse_and())
        return node

    def parse_and(self) -> tuple:
        node = self.parse_not()
        while self.at_op("&&"):
            self.take()
            node = ("and", node, self.parse_not())
        return node

    def parse_not(self) -> tuple:
        if self.at_op("not"):
            self.take()
            self.descend()
            try:
                return ("not", self.parse_not())
            finally:
                self.depth -= 1
        return self.parse_comparison()

    def parse_comparison(self) -> tuple:
        node = self.parse_additive()
        while self.at_op(*_COMPARISONS):
            _, op = self.take()
            node = ("compare", op, node, self.parse_additive())
        return node

    def parse_additive(self) -> tuple:
        node = self.parse_multiplicative()
        while self.at_op("+", "-"):
            _, op = self.take()
            node = ("binary", op, node, self.parse_multiplicative())
        return node

    def parse_multiplicative(self) -> tuple:
        node = self.parse_unary()
        while self.at_op("*", "/", "%"):
            _, op = self.take()
            node = ("binary", op, node, self.parse_unary())
        return node

    def parse_unary(self) -> tuple:
        if self.at_op("-", "+"):
            _, op = self.take()
            self.descend()
            try:
                operand = self.parse_unary()
            finally:
                self.depth -= 1
            return ("neg", operand) if op == "-" else operand
        return self.parse_primary()

    def parse_primary(self) -> tuple:
        kind, value = self.take()

        if kind == "num" or kind == "str" or kind == "lit":
            return ("const", value)

        if kind == "op" and value == "(":
            node = self.parse_expression()
            self.expect_op(")")
            return node

        if kind == "name":
            if self.at_op("("):
                self.take()
                args = []
                if not self.at_op(")"):
                    args.append(self.parse_expression())
                    while self.at_op(","):
                        self.take()
                        args.append(self.parse_expression())
                self.expect_op(")")
                name = value.lower()
                if name not in FUNCTIONS and name not in _EACH_FORMS:
                    raise ExpressionError(f"Unknown function {value!r}")
                return ("call", name, args)
            # A dotted path reads one key out of a nested field value. It is a
            # path, not attribute access — the walker only ever indexes dicts.
            path = [value]
            while self.at_op("."):
                self.take()
                next_kind, next_value = self.take()
                if next_kind != "name":
                    raise ExpressionError("Expected a name after '.'")
                path.append(next_value)
            return ("name", path)

        raise ExpressionError(f"Unexpected {value!r} in expression")


def parse(source: str) -> tuple:
    """Parse an expression to an AST, raising ExpressionError if it is not valid."""
    if not isinstance(source, str) or not source.strip():
        raise ExpressionError("Expression is empty")
    if len(source) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(f"Expression is longer than {MAX_EXPRESSION_LENGTH} characters")
    parser = _Parser(_tokenise(source))
    node = parser.parse_expression()
    kind, value = parser.peek()
    if kind != "end":
        raise ExpressionError(f"Unexpected trailing {value!r}")
    return node

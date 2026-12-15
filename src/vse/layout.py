"""Lexical and layout rules of SPEC.md section 4.

This module turns source text into a tree of items (sentences and blocks). It does not
interpret sentences. Sentence forms (SPEC.md section 6) are a later milestone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TOKEN = re.compile(
    r"""
    (?P<STRING>"[^"\n]*")
  | (?P<NUMBER>\d+(?:(?:_\d+)+|(?:,\d{3}(?!\d))+)?(?:\.\d+)?%?)
  | (?P<WORD>[A-Za-z][A-Za-z0-9]*(?:['\-][A-Za-z0-9]+)*)
  | (?P<PERIOD>\.)
  | (?P<COLON>:)
  | (?P<PUNCT>[,\[\]()/])
  | (?P<WS>[ ]+)
  | (?P<BAD>.)
    """,
    re.VERBOSE,
)


class LayoutError(Exception):
    """A violation of SPEC.md section 4. Reported as the NoParse diagnostic class."""

    def __init__(self, line: int, column: int, message: str) -> None:
        super().__init__(f"{line}:{column}: {message}")
        self.line = line
        self.column = column
        self.message = message


@dataclass(frozen=True)
class Token:
    kind: str  # STRING, NUMBER, WORD or PUNCT
    text: str
    line: int  # 1-based
    column: int  # 1-based


@dataclass
class Item:
    kind: str  # "sentence", "block" or "note"
    line: int
    indent: int  # column of the first token, 0-based
    tokens: list[Token] = field(default_factory=list)
    children: list[Item] = field(default_factory=list)
    text: str = ""  # raw body, for notes only

    def words(self) -> str:
        return " ".join(t.text for t in self.tokens)


def tokenize_line(line: str, number: int) -> list[Token]:
    """Tokenize one source line. Terminators are returned as PERIOD and COLON tokens."""
    tokens: list[Token] = []
    previous_end = -1
    previous_kind = ""
    for match in TOKEN.finditer(line):
        kind, text, start = match.lastgroup, match.group(), match.start()
        column = start + 1
        if kind == "WS":
            continue
        if kind == "BAD":
            if text == '"':
                raise LayoutError(number, column, "unterminated string")
            if text == "\t":
                raise LayoutError(number, column, "tab character; use spaces")
            raise LayoutError(number, column, f"unexpected character {text!r}")
        if kind == "WORD" and previous_kind == "NUMBER" and previous_end == start:
            raise LayoutError(
                number, column, "a number must be followed by a space before its unit"
            )
        tokens.append(Token(kind, text, number, column))
        previous_end, previous_kind = match.end(), kind
    return tokens


def _flat_items(text: str) -> list[Item]:
    lines = text.split("\n")
    items: list[Item] = []
    current: Item | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        number = index + 1
        index += 1
        if not line.strip():
            if current is not None:
                raise LayoutError(
                    number, 1, f"blank line inside the item that starts on line {current.line}"
                )
            continue
        tokens = tokenize_line(line, number)
        for position, token in enumerate(tokens):
            if current is None:
                first_on_line = position == 0
                indent = token.column - 1 if first_on_line else items[-1].indent
                current = Item("sentence", token.line, indent)
            if token.kind == "PERIOD":
                if not current.tokens:
                    raise LayoutError(token.line, token.column, "empty sentence")
                items.append(current)
                current = None
            elif token.kind == "COLON":
                if position != len(tokens) - 1:
                    raise LayoutError(
                        token.line, token.column, "a colon may only end a block header line"
                    )
                if not current.tokens:
                    raise LayoutError(token.line, token.column, "empty block header")
                if current.line != token.line:
                    raise LayoutError(
                        token.line, token.column, "a block header must fit on one line"
                    )
                current.kind = "block"
                items.append(current)
                header = current
                current = None
                if [t.text for t in header.tokens] == ["Note"]:
                    header.kind = "note"
                    body: list[str] = []
                    while index < len(lines):
                        raw = lines[index]
                        if raw.strip() and len(raw) - len(raw.lstrip(" ")) <= header.indent:
                            break
                        body.append(raw)
                        index += 1
                    while body and not body[-1].strip():
                        body.pop()
                    if not body:
                        raise LayoutError(header.line, header.indent + 1, "empty block")
                    header.text = "\n".join(body)
            else:
                current.tokens.append(token)
    if current is not None:
        raise LayoutError(
            len(lines), 1, f"the item that starts on line {current.line} has no terminator"
        )
    return items


def parse(text: str) -> list[Item]:
    """Return the top-level items of a document, with block bodies nested."""
    root = Item("block", 0, -1)
    stack = [root]
    for item in _flat_items(text):
        while item.indent <= stack[-1].indent:
            stack.pop()
        parent = stack[-1]
        if parent.kind != "block":
            raise LayoutError(
                item.line, item.indent + 1, f"an item cannot be nested under a {parent.kind}"
            )
        if parent.children and parent.children[0].indent != item.indent:
            raise LayoutError(
                item.line,
                item.indent + 1,
                f"indentation of {item.indent} does not match its siblings "
                f"at {parent.children[0].indent}",
            )
        parent.children.append(item)
        stack.append(item)
    _check_not_empty(root)
    return root.children


def _check_not_empty(item: Item) -> None:
    for child in item.children:
        if child.kind == "block" and not child.children:
            raise LayoutError(child.line, child.indent + 1, "empty block")
        _check_not_empty(child)


def count(items: list[Item]) -> int:
    return sum(1 + count(item.children) for item in items)

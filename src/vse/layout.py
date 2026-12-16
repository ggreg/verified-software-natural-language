"""Lexical and layout rules of SPEC.md section 4.

This module turns source text into a tree of items (sentences and blocks). It does not
interpret sentences. Sentence forms (SPEC.md section 6) are a later milestone.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

TOKEN = re.compile(
    r"""
    (?P<STRING>"[^"\n]*")
  | (?P<NUMBER>[0-9]+(?:(?:_[0-9]+)+|(?:,[0-9]{3}(?![0-9]))+)?(?:\.[0-9]+)?%?)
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

    def __init__(self, line: int, column: int, message: str, length: int = 1) -> None:
        super().__init__(f"{line}:{column}: {message}")
        self.line = line
        self.column = column
        self.message = message
        self.length = length  # code points the violation covers, for the diagnostic span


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
    previous_text = ""
    if "\t" in line:
        raise LayoutError(number, line.index("\t") + 1, "tab character; use spaces")
    for match in TOKEN.finditer(line):
        kind, text, start = match.lastgroup, match.group(), match.start()
        column = start + 1
        if kind == "WS":
            continue
        if kind == "BAD":
            if text == '"':
                raise LayoutError(number, column, "unterminated string")
            raise LayoutError(number, column, f"unexpected character '{text}' (U+{ord(text):04X})")
        if previous_end == start:  # no space since the previous token
            if previous_kind == "NUMBER" and kind in ("WORD", "NUMBER", "STRING"):
                raise LayoutError(
                    number, column, "a number must be followed by a space before its unit"
                )
            if previous_kind == "PERIOD":
                raise LayoutError(number, column, "a period must be followed by a space")
            if previous_text == "," and kind == "NUMBER":
                raise LayoutError(
                    number, column, "a comma must be followed by a space, or by three digits"
                )
        tokens.append(Token(kind, text, number, column))
        previous_end, previous_kind, previous_text = match.end(), kind, text
    return tokens


def _flat_items(text: str) -> list[Item]:
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[-1] == "":
        lines.pop()  # the newline that ends the last line does not start another
    items: list[Item] = []
    current: Item | None = None
    index = 0
    while index < len(lines):
        line = lines[index]
        number = index + 1
        index += 1
        if not line.strip(" "):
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
                if token.kind == "WORD" and token.text[0].islower():
                    raise LayoutError(
                        token.line,
                        token.column,
                        "the first word of an item is capitalized",
                        len(token.text),
                    )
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
                        if "\t" in raw:
                            raise LayoutError(
                                index + 1, raw.index("\t") + 1, "tab character; use spaces"
                            )
                        if raw.strip(" ") and len(raw) - len(raw.lstrip(" ")) <= header.indent:
                            break
                        body.append(raw)
                        index += 1
                    while body and not body[-1].strip(" "):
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
    for item in walk(root.children):
        if item.kind == "block" and not item.children:
            raise LayoutError(item.line, item.indent + 1, "empty block")
    return root.children


def walk(items: list[Item]) -> Iterator[Item]:
    """Yield every item in document order. Iterative, so nesting depth is unbounded."""
    pending = list(reversed(items))
    while pending:
        item = pending.pop()
        yield item
        pending.extend(reversed(item.children))


def count(items: list[Item]) -> int:
    return sum(1 for _ in walk(items))

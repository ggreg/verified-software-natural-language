"""Lexical and layout rules of SPEC.md section 4.

This module turns source text into a tree of items (sentences and blocks). It does not
interpret sentences.

`read` reports every violation. After one it goes on at the next item. An item whose own tokens
are in doubt is marked `broken`, so that its place is not reported as well.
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


NO_SPACE = "a period must be followed by a space"
UNTERMINATED = "unterminated string"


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
    broken: bool = False  # a violation was reported, so its tokens may be wrong or missing

    def words(self) -> str:
        return " ".join(t.text for t in self.tokens)


def tokenize_line(line: str, number: int) -> list[Token]:
    """Tokenize one source line. Raises its first violation."""
    tokens, errors = scan_line(line, number)
    if errors:
        raise errors[0]
    return tokens


def scan_line(line: str, number: int) -> tuple[list[Token], list[LayoutError]]:
    """The tokens of one source line and its violations. Terminators are tokens too."""
    tokens: list[Token] = []
    errors: list[LayoutError] = []
    previous_end = -1
    previous_kind = ""
    previous_text = ""
    if "\t" in line:
        errors.append(_tab(line, number))
        line = line.replace("\t", " ")
    for match in TOKEN.finditer(line):
        kind, text, start = match.lastgroup, match.group(), match.start()
        column = start + 1
        if kind == "WS":
            continue
        if kind == "BAD":
            if text == '"':
                errors.append(LayoutError(number, column, UNTERMINATED))
                # The string hides the rest of the line. Its last character may end the item.
                rest = line.rstrip(" ")
                if rest[-1] in ".:":
                    end = "PERIOD" if rest[-1] == "." else "COLON"
                    tokens.append(Token(end, rest[-1], number, len(rest)))
                break
            message = f"unexpected character '{text}' (U+{ord(text):04X})"
            errors.append(LayoutError(number, column, message))
            continue
        if previous_end == start:  # no space since the previous token
            message = None
            if previous_kind == "NUMBER" and kind in ("WORD", "NUMBER", "STRING"):
                message = "a number must be followed by a space before its unit"
            elif previous_kind == "PERIOD":
                message = NO_SPACE
                tokens.pop()  # it ends no item
            elif previous_text == "," and kind == "NUMBER":
                message = "a comma must be followed by a space, or by three digits"
            if message is not None:
                errors.append(LayoutError(number, column, message))
        tokens.append(Token(kind, text, number, column))
        previous_end, previous_kind, previous_text = match.end(), kind, text
    return tokens, errors


def _tab(line: str, number: int) -> LayoutError:
    return LayoutError(number, line.index("\t") + 1, "tab character; use spaces")


class _Reader:
    """Splits the text into items without nesting."""

    def __init__(self, text: str) -> None:
        self.lines = text.replace("\r\n", "\n").split("\n")
        if self.lines[-1] == "":
            self.lines.pop()  # the newline that ends the last line does not start another
        self.index = 0  # of the next line
        self.items: list[Item] = []
        self.current: Item | None = None
        self.errors: list[LayoutError] = []
        # About the last line that was read:
        self.damaged = False  # it has a violation of its own
        self.cut = False  # a violation at its end may hide the terminator
        self.open_string = False  # a string of the current item has no end yet

    def report(self, line: int, column: int, message: str, length: int = 1) -> None:
        self.errors.append(LayoutError(line, column, message, length))

    def end(self, broken: bool = False) -> Item:
        item = self.current
        assert item is not None
        item.broken = item.broken or broken
        self.items.append(item)
        self.current = None
        return item

    def run(self) -> None:
        while self.index < len(self.lines):
            line = self.lines[self.index]
            self.index += 1
            if line.strip(" "):
                self.line(line, self.index)
            elif self.current is not None:
                self.unended(self.index, "blank line inside the item that starts on line {}")
        if self.current is not None:
            at = len(self.lines)
            self.unended(at, "the item that starts on line {} has no terminator")

    def unended(self, line: int, message: str) -> None:
        start = self.current.line
        if not self.cut:
            self.report(line, 1, message.format(start))
        self.end(broken=True)

    def line(self, line: str, number: int) -> None:
        tokens, errors = scan_line(line, number)
        self.damaged = bool(errors)
        self.cut = bool(errors) and (
            not tokens
            or errors[-1].column > tokens[-1].column
            or (errors[-1].column == tokens[-1].column and errors[-1].message == NO_SPACE)
        )
        opened = bool(errors) and errors[-1].message == UNTERMINATED
        if opened and self.open_string and self.current is not None:
            errors.pop()  # the other end of a string that spans lines, which is reported
            self.current.broken = True
            opened = False
        elif self.current is None:
            self.open_string = False
        self.errors += errors
        wrong = [e.column for e in errors]  # each belongs to the item of the token after it
        for position, token in enumerate(tokens):
            if self.current is None:
                self.open_string = False
                hidden = wrong[:1] == [token.column - 1] and line[token.column - 2] != "\t"
                self.start(token, position == 0, "\t" in line[: token.column - 1], hidden)
            while wrong and wrong[0] <= token.column:
                wrong.pop(0)
                self.current.broken = True
            if token.kind == "PERIOD":
                self.period(token)
            elif token.kind == "COLON":
                self.colon(token, tokens[position + 1 :])
                return
            else:
                self.current.tokens.append(token)
        if wrong and self.current is not None:
            self.current.broken = True
        self.open_string = self.open_string or opened

    def start(self, token: Token, first_on_line: bool, after_tab: bool, hidden: bool) -> None:
        """Begin an item. `hidden` says that a wrong character stands right before the token."""
        previous = self.items[-1] if self.items else None
        # Only an item can stand before this token on its line, unless a violation hides it.
        indent = token.column - 1 if first_on_line or previous is None else previous.indent
        if first_on_line and after_tab and previous is not None:
            # Its indentation is unknown. Take the nearest place that it can have.
            indent = previous.indent + (previous.kind == "block")
        self.current = Item("sentence", token.line, indent)
        if token.kind != "WORD" or not token.text[0].islower():
            return
        if previous is not None and previous.kind != "note":
            if previous.broken and (not first_on_line or indent > previous.indent):
                self.current = self.items.pop()  # the rest of an item that ended too early
                return
            if not first_on_line:
                previous.broken = True  # both are parts of one sentence
        if not hidden:
            message = "the first word of an item is capitalized"
            self.report(token.line, token.column, message, len(token.text))
        self.current.broken = True

    def period(self, token: Token) -> None:
        self.current.kind = "sentence"
        if self.current.tokens:
            self.end()
            return
        if not self.current.broken:
            self.report(token.line, token.column, "empty sentence")
        self.current = None

    def colon(self, token: Token, rest: list[Token]) -> None:
        """End a block header. What follows on its line is no item."""
        item = self.current
        item.kind = "block"
        message = None
        if rest:
            message = "a colon may only end a block header line"
        elif not item.tokens:
            message = "empty block header"
        elif item.line != token.line and self.open_string:
            item.broken = True  # the string that spans lines is reported
        elif item.line != token.line:
            message = "a block header must fit on one line"
        if message is not None:
            self.report(token.line, token.column, message)
            self.split(token)
            self.current.broken = self.current.broken or item is self.current
        if not self.current.tokens:
            self.current.tokens.append(token)  # an item has a first token
        header = self.end()
        if [t.text for t in header.tokens] == ["Note"]:
            self.note(header)

    def split(self, colon: Token) -> None:
        """A header after a sentence without a period: two items, and only the first is broken."""
        item = self.current
        last = [t for t in item.tokens if t.line == colon.line]
        if item.line == colon.line or not last or last[0].text[0].islower():
            return
        before = Item("sentence", item.line, item.indent, item.tokens[: -len(last)], broken=True)
        self.items.append(before)
        self.current = Item("block", colon.line, last[0].column - 1, last, broken=self.damaged)

    def note(self, header: Item) -> None:
        header.kind = "note"
        body: list[str] = []
        while self.index < len(self.lines):
            raw = self.lines[self.index]
            before = raw[: len(raw) - len(raw.lstrip(" \t"))]
            if raw.strip(" ") and "\t" not in before and len(before) <= header.indent:
                break
            self.index += 1
            if "\t" in raw:
                self.errors.append(_tab(raw, self.index))
                header.broken = True
            body.append(raw)
        while body and not body[-1].strip(" "):
            body.pop()
        if not body and not header.broken:
            self.report(header.line, header.indent + 1, "empty block")
        header.text = "\n".join(body)


def read(text: str) -> tuple[list[Item], list[LayoutError]]:
    """The top-level items of a document, with block bodies nested, and every violation.

    The violations are in the order in which they were found.
    """
    reader = _Reader(text)
    reader.run()
    errors = reader.errors
    root = Item("block", 0, -1)
    stack = [root]
    # For each block, the indentation of its first item and every one that needs no report:
    # that one, those already reported, and those under an item that may be a damaged header.
    first: dict[int, int] = {}
    known: dict[int, set[int]] = {}
    for item in reader.items:
        while item.indent <= stack[-1].indent:
            stack.pop()
        above = stack[-1]
        while stack[-1].kind != "block":
            stack.pop()
        parent = stack[-1]
        parent.children.append(item)
        stack.append(item)
        if item.broken:
            continue  # its place may be wrong too
        indents = known.setdefault(id(parent), set())
        if item.indent not in indents and (above is parent or not above.broken):
            message = None
            if above is not parent:
                message = f"an item cannot be nested under a {above.kind}"
            elif item.indent != first.setdefault(id(parent), item.indent):
                message = f"indentation of {item.indent} does not match its siblings "
                message += f"at {first[id(parent)]}"
            if message is not None:
                errors.append(LayoutError(item.line, item.indent + 1, message))
        indents.add(item.indent)
    for item in walk(root.children):
        if item.kind == "block" and not item.children and not item.broken:
            errors.append(LayoutError(item.line, item.indent + 1, "empty block"))
    return root.children, errors


def parse(text: str) -> list[Item]:
    """The items of a document that breaks no layout rule. Raises the first violation."""
    items, errors = read(text)
    if errors:
        raise errors[0]
    return items


def walk(items: list[Item]) -> Iterator[Item]:
    """Yield every item in document order. Iterative, so nesting depth is unbounded."""
    pending = list(reversed(items))
    while pending:
        item = pending.pop()
        yield item
        pending.extend(reversed(item.children))


def count(items: list[Item]) -> int:
    return sum(1 for _ in walk(items))

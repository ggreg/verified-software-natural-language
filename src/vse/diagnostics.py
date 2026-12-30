"""Diagnostics of SPEC.md section 13.

Every compiler stage reports problems as Diagnostic values. A diagnostic has a class, a
source span, a message in plain English and, where possible, a suggested rewrite or question.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

CLASSES = ("NoParse", "Ambiguous", "Incomplete", "TypeError", "Conflict", "Finding", "Unsupported")


@dataclass(frozen=True)
class Span:
    """A range of source text. Lines and columns are 1-based and count code points.

    The range runs from (line, column) up to, and not including, (end_line, end_column).
    A sentence may span lines (SPEC.md 4.2), so a span may too.
    """

    line: int
    column: int
    end_line: int
    end_column: int

    def __post_init__(self) -> None:
        start, end = (self.line, self.column), (self.end_line, self.end_column)
        if self.line < 1 or self.column < 1 or end <= start:
            raise ValueError(f"not a span: {start} to {end}")

    @classmethod
    def at(cls, line: int, column: int, length: int = 1) -> Span:
        """A span of `length` code points on one line."""
        return cls(line, column, line, column + max(length, 1))


@dataclass(frozen=True)
class Diagnostic:
    cls: str
    span: Span
    message: str
    suggestion: str | None = None
    chain: tuple[str, ...] = ()  # of a Finding: lines that say where its numbers come from

    def __post_init__(self) -> None:
        if self.cls not in CLASSES:
            raise ValueError(f"unknown diagnostic class: {self.cls}")
        if not isinstance(self.span, Span):
            raise TypeError("a diagnostic needs a span")
        if not self.message or self.suggestion == "":
            raise ValueError("a diagnostic needs a message, and a suggestion cannot be empty")

    def to_json(self) -> dict[str, object]:
        """A plain mapping with a fixed set of keys, for tools."""
        return {
            "class": self.cls,
            "line": self.span.line,
            "column": self.span.column,
            "end_line": self.span.end_line,
            "end_column": self.span.end_column,
            "message": self.message,
            "suggestion": self.suggestion,
            "chain": list(self.chain),
        }


def source_lines(text: str) -> list[str]:
    """Split as the layout stage does: on line feeds, dropping one carriage return."""
    return [line.removesuffix("\r") for line in text.split("\n")]


def _width(char: str) -> int:
    """Terminal cells a character occupies."""
    if unicodedata.combining(char) or unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def _safe(text: str) -> str:
    """Replace characters that could act on a terminal with their code point."""
    return "".join(c if c.isprintable() else f"<U+{ord(c):04X}>" for c in text)


def render(diagnostic: Diagnostic, text: str, path: str = "<input>") -> str:
    """Show the diagnostic with its source line and a marker under the span.

    A span that covers several lines is marked on its first line, to the end of that line.
    """
    span = diagnostic.span
    out = [f"{path}:{span.line}:{span.column}: {diagnostic.cls}: {_safe(diagnostic.message)}"]
    lines = source_lines(text)
    if 1 <= span.line <= len(lines):
        # A character that is not printable is shown as one space, so columns still line up.
        shown = [c if c.isprintable() else " " for c in lines[span.line - 1]]
        end = span.end_column if span.end_line == span.line else len(shown) + 1
        end = min(end, len(shown) + 2)
        before = sum(_width(c) for c in shown[: span.column - 1])
        before += max(span.column - 1 - len(shown), 0)
        marked = sum(_width(c) for c in shown[span.column - 1 : end - 1])
        out.append(f"  | {''.join(shown)}")
        out.append(f"  | {' ' * before}{'^' * max(marked, 1)}")
    out += [f"  {_safe(line)}" for line in diagnostic.chain]
    if diagnostic.suggestion is not None:
        out.append(f"  suggestion: {_safe(diagnostic.suggestion)}")
    return "\n".join(out)

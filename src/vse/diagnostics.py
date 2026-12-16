"""Diagnostics of SPEC.md section 13.

Every compiler stage reports problems as Diagnostic values. A diagnostic has a class, a
source span, a message in plain English and, where possible, a suggested rewrite or question.
"""

from __future__ import annotations

from dataclasses import dataclass

CLASSES = ("NoParse", "Ambiguous", "Incomplete", "TypeError", "Conflict", "Finding", "Unsupported")


@dataclass(frozen=True)
class Span:
    """A range of columns on one source line. Lines and columns are 1-based code points."""

    line: int
    column: int
    end_column: int  # exclusive

    @classmethod
    def at(cls, line: int, column: int, length: int = 1) -> Span:
        return cls(line, column, column + max(length, 1))


@dataclass(frozen=True)
class Diagnostic:
    cls: str
    span: Span
    message: str
    suggestion: str | None = None

    def __post_init__(self) -> None:
        if self.cls not in CLASSES:
            raise ValueError(f"unknown diagnostic class: {self.cls}")

    def to_json(self) -> dict[str, object]:
        """A plain mapping with a fixed set of keys, for tools."""
        return {
            "class": self.cls,
            "line": self.span.line,
            "column": self.span.column,
            "end_column": self.span.end_column,
            "message": self.message,
            "suggestion": self.suggestion,
        }


def source_lines(text: str) -> list[str]:
    """Split as the layout stage does: on line feeds, dropping one carriage return."""
    return [line.removesuffix("\r") for line in text.split("\n")]


def render(diagnostic: Diagnostic, text: str, path: str = "<input>") -> str:
    """Show the diagnostic with its source line and a marker under the span."""
    span = diagnostic.span
    out = [f"{path}:{span.line}:{span.column}: {diagnostic.cls}: {diagnostic.message}"]
    lines = source_lines(text)
    if 1 <= span.line <= len(lines):
        line = lines[span.line - 1]
        # A tab is shown as one space so that the marker stays under the span.
        shown = "".join(c if c.isprintable() else " " for c in line)
        width = min(span.end_column, len(shown) + 2) - span.column
        out.append(f"  | {shown}")
        out.append(f"  | {' ' * (span.column - 1)}{'^' * max(width, 1)}")
    if diagnostic.suggestion:
        out.append(f"  suggestion: {diagnostic.suggestion}")
    return "\n".join(out)

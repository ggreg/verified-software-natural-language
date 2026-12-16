"""The compile pipeline. Each stage adds to one result.

Stages that exist: layout (SPEC.md section 4). Later stages are added here as they are built,
so that every tool runs the same pipeline.

Known gap: the layout stage stops at its first violation, so a document with a layout error
yields one diagnostic and no items. Later stages report per item and do not stop.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vse import layout
from vse.diagnostics import Diagnostic, Span


@dataclass(frozen=True)
class Result:
    items: list[layout.Item] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.diagnostics


def compile_text(text: str) -> Result:
    """Run every stage on one document. Never raises for a problem in the document."""
    try:
        items = layout.parse(text)
    except layout.LayoutError as error:
        # The layout stage stops at the first violation, so there is one diagnostic.
        return Result(diagnostics=[Diagnostic("NoParse", _span(error), error.message)])
    return Result(items=items)


def _span(error: layout.LayoutError) -> Span:
    return Span.at(error.line, error.column, error.length)

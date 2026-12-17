"""The compile pipeline. Each stage adds to one result.

Stages that exist: layout (SPEC.md section 4) and document structure (sections 5.1 and 5.2).
Later stages are added here as they are built, so that every tool runs the same pipeline.

Known gap: the layout stage stops at its first violation, so a document with a layout error
yields one diagnostic and no items. Later stages report per item and do not stop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from vse import document, layout
from vse.diagnostics import Diagnostic, Span


@dataclass(frozen=True)
class Result:
    items: list[layout.Item] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    document: document.Document | None = None  # None when the layout stage failed

    @property
    def ok(self) -> bool:
        return not self.diagnostics


def compile_text(text: str, path: Path | None = None) -> Result:
    """Run every stage on one document. Never raises for a problem in the document.

    The path decides the layer (SPEC.md 5.1) and where user modules are found (section 9).
    """
    try:
        items = layout.parse(text)
    except layout.LayoutError as error:
        # The layout stage stops at the first violation, so there is one diagnostic.
        return Result(diagnostics=[Diagnostic("NoParse", _span(error), error.message)])
    structure, diagnostics = document.build(items, path)
    return Result(items, diagnostics, structure)


def _span(error: layout.LayoutError) -> Span:
    return Span.at(error.line, error.column, error.length)

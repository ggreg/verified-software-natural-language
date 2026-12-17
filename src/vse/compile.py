"""The compile pipeline. Each stage adds to one result.

Stages that exist: layout (SPEC.md section 4), document structure (5.1 and 5.2), names and
term recognition (5.3). Later stages are added here as they are built, so that every tool runs
the same pipeline.

Known gap: the layout stage stops at its first violation, so a document with a layout error
yields one diagnostic and no items. Later stages report per item and do not stop.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from vse import document, layout, names, terms
from vse.diagnostics import Diagnostic, Span


@dataclass(frozen=True)
class Result:
    items: list[layout.Item] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    # None when the layout stage failed.
    document: document.Document | None = None
    names: names.Names | None = None
    sentences: list[terms.Sentence] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.diagnostics


def compile_text(text: str, path: Path | None = None) -> Result:
    """Run every stage on one document. Never raises for a problem in the document.

    The path decides the layer (SPEC.md 5.1), where user modules are found (section 9) and,
    for a profile, where its specification is.
    """
    try:
        items = layout.parse(text)
    except layout.LayoutError as error:
        # The layout stage stops at the first violation, so there is one diagnostic.
        return Result(diagnostics=[Diagnostic("NoParse", _span(error), error.message)])
    structure, diagnostics = document.build(items, path)
    specification = None
    if structure.layer == document.PROFILE:
        specification, problem = _specification(structure, path)
        if problem is not None:
            diagnostics.append(problem)
        if specification is not None:
            structure.vocabulary = specification.document.vocabulary
    declared, found = names.collect(structure, specification.names if specification else None)
    diagnostics += found
    # A profile without its specification lacks names and vocabulary. Do not report them.
    known = structure.layer != document.PROFILE or specification is not None
    sentences, found = terms.recognize(structure, declared, known)
    diagnostics = sorted(diagnostics + found, key=lambda d: (d.span.line, d.span.column))
    return Result(items, diagnostics, structure, declared, sentences)


def _specification(
    profile: document.Document, path: Path | None
) -> tuple[Result | None, Diagnostic | None]:
    """The specification of `x.eval.vse` is `x.vse` in the same directory (SPEC.md 5.1)."""
    if path is None or profile.root is None:
        return None, None
    at = document.span_of(profile.root.item.tokens)
    source = path.with_name(path.name.removesuffix(".eval.vse") + ".vse")
    try:
        result = compile_text(source.read_text(encoding="utf-8"), source)
    except (OSError, UnicodeDecodeError):
        message = f"the specification of this profile is not found: {source.name} cannot be read"
        return None, Diagnostic("Incomplete", at, message)
    if result.document is None:
        message = f"the specification in {source.name} has a layout error"
        return None, Diagnostic("Incomplete", at, message, f"Run: vse check {source.name}")
    root = result.document.root
    if root is None or root.name != profile.root.target:
        declared = f'System "{root.name}"' if root is not None else "no System"
        message = f'{source.name} declares {declared}, not System "{profile.root.target}"'
        return None, Diagnostic("Incomplete", at, message)
    return result, None


def _span(error: layout.LayoutError) -> Span:
    return Span.at(error.line, error.column, error.length)

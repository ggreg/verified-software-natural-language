"""The compile pipeline. Each stage adds to one result.

Stages that exist: layout (SPEC.md section 4), document structure (5.1 and 5.2), names and
term recognition (5.3), sentence parsing (6.4) for the forms built so far, the semantic model
(8), the checks that need several sentences, and the limits that a derived value breaks. Later
stages are added here as they are built, so that every tool runs the same pipeline.

The layout stage reports every violation. The later stages run only on a document without one.
They report per item and do not stop.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path

from vse import budgets, chains, checks, document, grammar, layout, names, terms
from vse import model as semantic
from vse.diagnostics import Diagnostic, Span


@dataclass(frozen=True)
class Result:
    items: list[layout.Item] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    # None when the layout stage failed.
    document: document.Document | None = None
    names: names.Names | None = None
    sentences: list[terms.Sentence] = field(default_factory=list)
    parsed: list[grammar.Parsed] = field(default_factory=list)  # one for each sentence
    model: semantic.Model | None = None  # only of a document without diagnostics
    specification: Result | None = None  # of a profile
    # One for each requirement that a derived value breaks. The document still has a model.
    findings: list[Diagnostic] = field(default_factory=list)

    @property
    def pending(self) -> int:
        """Sentences that no stage judged: a form that is not built, or a cause elsewhere."""
        return sum(p.pending for p in self.parsed)

    @property
    def unsupported(self) -> list[Diagnostic]:
        """One for each sentence that belongs to a later milestone.

        They are no problems of the document: it has a model, which lists these sentences.
        """
        return [p.later for p in self.parsed if p.later is not None]

    @property
    def ok(self) -> bool:
        return not self.diagnostics


def compile_text(text: str, path: Path | None = None) -> Result:
    """Run every stage on one document. Never raises for a problem in the document."""
    result = parse_text(text, path)
    if result.document is None:
        return result
    above = result.specification.model if result.specification is not None else None
    higher = result.specification.parsed if result.specification is not None else None
    clean = not result.diagnostics
    built, found = semantic.build(
        result.document, result.names, result.parsed, above, higher, clean=clean
    )
    diagnostics = [*result.diagnostics, *found]
    if not diagnostics:
        diagnostics = checks.check(built, result.document.vocabulary)
    if diagnostics:
        diagnostics.sort(key=lambda d: (d.span.line, d.span.column))
        return replace(result, diagnostics=diagnostics)
    findings = []
    if any(budgets.comparable(r) for r in built.requirements):  # else nothing needs a value
        findings = chains.findings(budgets.judge(built, result.document.vocabulary))
        findings.sort(key=lambda d: (d.span.line, d.span.column))
    return replace(result, model=built, findings=findings)


def parse_text(text: str, path: Path | None = None) -> Result:
    """Run the stages that read one sentence at a time. The result has no model.

    The path decides the layer (SPEC.md 5.1), where user modules are found (section 9) and,
    for a profile, where its specification is. The sentences of a profile without a path are
    not checked against names and vocabulary.
    """
    items, errors = layout.read(text)
    if errors:
        # The later stages do not run. One damaged header makes them report every sentence in it.
        errors.sort(key=lambda e: (e.line, e.column))
        return Result(items, [Diagnostic("NoParse", _span(e), e.message) for e in errors])
    structure, diagnostics = document.build(items, path)
    specification = None
    if structure.layer == document.PROFILE:
        specification, problem = _specification(structure, path)
        if problem is not None:
            diagnostics.append(problem)
        if specification is not None:
            structure.vocabulary = specification.document.vocabulary
            structure.failed |= specification.document.failed
            structure.missing |= specification.document.missing
    declared, found = names.collect(structure, specification.names if specification else None)
    diagnostics += found
    # A profile without its specification lacks names and vocabulary. Do not report them.
    known = structure.layer != document.PROFILE or specification is not None
    sentences, found = terms.recognize(structure, declared, known)
    diagnostics += found
    parsed, found = grammar.parse(structure, declared, sentences)
    diagnostics = sorted(diagnostics + found, key=lambda d: (d.span.line, d.span.column))
    return Result(items, diagnostics, structure, declared, sentences, parsed, None, specification)


def _specification(
    profile: document.Document, path: Path | None
) -> tuple[Result | None, Diagnostic | None]:
    """The specification of `x.eval.vse` is `x.vse` in the same directory (SPEC.md 5.1).

    A profile without a Profile sentence is a fragment. It is read with the same file. Without
    a path there is no file to read, and the caller checks the structure only.
    """
    if path is None or not profile.nodes:
        return None, None
    root = profile.root
    broken = any(
        n.rejected and n.item.tokens[:1] and n.item.tokens[0].text == "Profile"
        for n in profile.nodes
    )
    at = document.span_of((root or profile.nodes[0]).item.tokens)

    def problem(message: str, hint: str | None = None) -> tuple[None, Diagnostic | None]:
        if broken:  # the Profile sentence itself is reported
            return None, None
        return None, Diagnostic("Incomplete", at, message, hint)

    source = path.with_name(path.name.removesuffix(".eval.vse") + ".vse")
    if source.name.endswith(".eval.vse"):
        return problem(f"{source.name} is a profile, not the specification of this one")
    try:
        with source.open(encoding="utf-8", newline="") as file:  # as `vse check` reads it
            text = file.read()
    except (OSError, UnicodeDecodeError):
        return problem(
            f"the specification of this profile is not found: {source.name} cannot be read"
        )
    result = compile_text(text, source)
    if result.document is None:
        hint = f"Run: vse check {source.name}"
        return problem(f"the specification in {source.name} has a layout error", hint)
    system = result.document.root
    if root is not None and (system is None or system.name != root.target):
        declared = f'System "{system.name}"' if system is not None else "no System"
        return problem(f'{source.name} declares {declared}, not System "{root.target}"')
    if not result.ok:
        hint = f"Run: vse check {source.name}"
        _, found = problem(
            f"{source.name} has problems, so parts of this profile are unchecked", hint
        )
        return result, found
    return result, None


def _span(error: layout.LayoutError) -> Span:
    return Span.at(error.line, error.column, error.length)

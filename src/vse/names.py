"""Declared names and defined terms: the first pass of SPEC.md section 5.3.

Collects what a document declares, before any sentence is read, so that a reference may come
before its declaration. A declaration introduces a name in quotes. The left side of an
`equals` sentence (form S6) introduces a term.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from vse.diagnostics import Diagnostic
from vse.document import Document, Node, span_of
from vse.layout import Token
from vse.modules import Term, Vocabulary, split_words

Words = tuple[str, ...]


@dataclass(frozen=True, eq=False)
class Declaration:
    """A named block, root or one-line declaration. `type` is a type noun in lower case."""

    type: str
    name: str
    node: Node

    @property
    def line(self) -> int:
        return self.node.item.line


@dataclass
class Names:
    """What a document declares. A profile also sees the names of its specification."""

    declarations: dict[str, list[Declaration]] = field(default_factory=dict)  # by name
    defined: dict[Words, Node] = field(default_factory=dict)  # terms of S6 sentences
    bare: dict[Words, list[Declaration]] = field(default_factory=dict)  # by the words of a name
    uncertain: set[str] = field(default_factory=set)  # names whose declaration was rejected

    def add(self, declaration: Declaration) -> None:
        self.declarations.setdefault(declaration.name, []).append(declaration)
        # Only a name that is made of words can be written without quotes.
        words = split_words(declaration.name)
        if words and " ".join(words) == declaration.name and all(w[0].isalpha() for w in words):
            self.bare.setdefault(words, []).append(declaration)

    @property
    def longest(self) -> int:
        return max(map(len, [*self.bare, *self.defined]), default=1)


def lowered(words: Words) -> Words:
    """The words with the first letter of the first one in lower case (SPEC.md 4.1)."""
    return (words[0][:1].lower() + words[0][1:], *words[1:])


def describe(term: Term) -> str:
    """Where a reading comes from, for messages."""
    return str(term.entries[0]) if term.entries else "a function word"


def collect(
    document: Document, specification: Names | None = None
) -> tuple[Names, list[Diagnostic]]:
    names = Names()
    diagnostics: list[Diagnostic] = []
    for source in [specification] if specification is not None else []:
        for declarations in source.declarations.values():
            for declaration in declarations:
                names.add(declaration)
        names.defined.update(source.defined)
        names.uncertain |= source.uncertain
    nodes = list(document.walk())
    for node in nodes:
        if node.form in ("root", "header", "declaration") and node.name and node.kind:
            _declare(names, document.vocabulary, node, diagnostics)
        elif node.rejected and node.name:
            names.uncertain.add(node.name)
    for node in nodes:
        if node.item.kind == "sentence" and node.form is None and not node.rejected:
            _define(names, document.vocabulary, node, diagnostics)
    return names, diagnostics


def _declare(
    names: Names, vocabulary: Vocabulary, node: Node, diagnostics: list[Diagnostic]
) -> None:
    kind = node.kind or ""
    # A block kind names a type in lower case. A type noun keeps its form: `GPU`.
    declared = Declaration(kind if node.vocabulary_type else kind.lower(), node.name or "", node)
    quoted = next(t for t in node.item.tokens if t.kind == "STRING")
    same = [d for d in names.declarations.get(declared.name, ()) if d.type == declared.type]
    readings = vocabulary.terms.get(split_words(declared.name), ())
    if same:
        message = f"{declared.type} {quoted.text} is already declared on line {same[0].line}"
        diagnostics.append(Diagnostic("Conflict", span_of([quoted]), message))
        return
    if readings:
        message = f"the name {quoted.text} is also {describe(readings[0])}"
        hint = "Choose a name that is not a term of the vocabulary."
        diagnostics.append(Diagnostic("Conflict", span_of([quoted]), message, hint))
    names.add(declared)


def _define(
    names: Names, vocabulary: Vocabulary, node: Node, diagnostics: list[Diagnostic]
) -> None:
    """Record the term before `equals`, without `the` and without its owner."""
    tokens = node.item.tokens
    at = next((i for i, t in enumerate(tokens) if t.text == "equals"), 0)
    left = tokens[:at]
    if left and left[0].text in ("The", "the"):
        left = left[1:]
    for i, token in enumerate(left):
        if token.text == "of" and i > 0 and _is_reference(left[i + 1 :], names, vocabulary):
            left = left[:i]
            break
    if not left or any(t.kind != "WORD" for t in left):
        return
    words = tuple(t.text for t in left)
    words = lowered(words) if left[0] is tokens[0] else words
    if any(t.cls == "FUNCTION" for t in vocabulary.terms.get(words[:1], ())):
        return  # "If X equals Y, ..." is not a definition
    readings = vocabulary.terms.get(words, ())
    if readings:
        message = f"'{' '.join(words)}' is already defined as {describe(readings[0])}"
        diagnostics.append(Diagnostic("Conflict", span_of(left), message))
        return
    names.defined.setdefault(words, node)


def _is_reference(tokens: Iterable[Token], names: Names, vocabulary: Vocabulary) -> bool:
    tokens = list(tokens)
    if not tokens:
        return False
    words = tuple(t.text for t in tokens if t.kind == "WORD")
    if tokens[-1].kind == "STRING" and len(words) == len(tokens) - 1:
        return not words or any(t.cls == "TYPE" for t in vocabulary.terms.get(words, ()))
    if len(words) != len(tokens):
        return False
    return (words[1:] if words[0] == "the" else words) in names.bare

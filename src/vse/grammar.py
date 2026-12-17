"""Sentence parsing: SPEC.md sections 6.3 and 6.4.

A parser is a function from a position to every way of reading the terms from there. Nothing
is tried first and nothing wins: `parses` returns all distinct trees, so a sentence with two
readings is found and not guessed. Two parses differ when their trees differ.

Forms built so far: S1 (attribute) and S16 (scope). A sentence of another form is returned
without a tree and without a diagnostic, because this stage cannot judge it yet.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, ClassVar

from vse.diagnostics import Diagnostic
from vse.document import PROFILE, Document, Node, span_of
from vse.layout import Token
from vse.modules import Entry, Vocabulary
from vse.names import Declaration, Names
from vse.terms import Recognized, Sentence
from vse.units import PERCENT, Quantity, UnitError, parse_number

# ---------------------------------------------------------------------------
# Engine


@dataclass
class Input:
    """The terms of one sentence, and how far any reading of them came."""

    terms: list[Recognized]
    vocabulary: Vocabulary
    furthest: int = 0
    expected: list[str] = field(default_factory=list)
    # Names that stand after a type noun they do not have: (position, noun, declarations).
    misfits: list[tuple[int, Entry, tuple[Declaration, ...]]] = field(default_factory=list)

    def fail(self, at: int, what: str) -> None:
        if at > self.furthest:
            self.furthest, self.expected = at, []
        if at == self.furthest and what not in self.expected:
            self.expected.append(what)


Parser = Callable[[Input, int], Iterator[tuple[Any, int]]]


def term(test: Callable[[Recognized], Any], what: str) -> Parser:
    """One term. `test` returns the value to keep, or None. `what` names it in messages."""

    def run(source: Input, at: int) -> Iterator[tuple[Any, int]]:
        value = test(source.terms[at]) if at < len(source.terms) else None
        if value is None:
            source.fail(at, what)
        else:
            yield value, at + 1

    return run


def word(*texts: str) -> Parser:
    """One of these function words. The first word of a sentence has a capital letter."""

    what = " or ".join(f"'{t}'" for t in texts)

    def run(source: Input, at: int) -> Iterator[tuple[Any, int]]:
        text = source.terms[at].text if at < len(source.terms) else ""
        if at == 0:
            text = text[:1].lower() + text[1:]
        if text in texts:
            yield text, at + 1
        else:
            source.fail(at, what)

    return run


def seq(*parsers: Parser) -> Parser:
    """All of them, in order. The value is the tuple of their values."""

    def run(source: Input, at: int) -> Iterator[tuple[Any, int]]:
        if not parsers:
            yield (), at
            return
        for first, middle in parsers[0](source, at):
            for others, end in rest(source, middle):
                yield (first, *others), end

    rest = seq(*parsers[1:]) if parsers else None
    return run


def alt(*parsers: Parser) -> Parser:
    """Every reading of every alternative."""

    def run(source: Input, at: int) -> Iterator[tuple[Any, int]]:
        for parser in parsers:
            yield from parser(source, at)

    return run


def opt(parser: Parser) -> Parser:
    """With it and without it. The value is None without it."""

    def run(source: Input, at: int) -> Iterator[tuple[Any, int]]:
        yield from parser(source, at)
        yield None, at

    return run


def build(parser: Parser, make: Callable[..., Any]) -> Parser:
    """Make a tree node from the tokens that were read and the values of a `seq`."""

    def run(source: Input, at: int) -> Iterator[tuple[Any, int]]:
        for values, end in parser(source, at):
            tokens = tuple(t for found in source.terms[at:end] for t in found.tokens)
            yield make(tokens, *values), end

    return run


def parses(parser: Parser, source: Input) -> list[Any]:
    """Every distinct tree that covers all the terms."""
    out: list[Any] = []
    for tree, end in parser(source, 0):
        if end < len(source.terms):
            source.fail(end, "the end of the sentence")
        elif tree not in out:
            out.append(tree)
    return out


# ---------------------------------------------------------------------------
# Trees. The tokens locate a node in the source and do not distinguish two parses.

Tokens = tuple[Token, ...]


@dataclass(frozen=True)
class Ref:
    """A reference, resolved to one declaration."""

    tokens: Tokens = field(compare=False, repr=False)
    declaration: Declaration

    def __str__(self) -> str:
        return f'{self.declaration.type} "{self.declaration.name}"'


@dataclass(frozen=True)
class Amount:
    tokens: Tokens = field(compare=False, repr=False)
    quantity: Quantity

    def __str__(self) -> str:
        return str(self.quantity)


@dataclass(frozen=True)
class Symbol:
    tokens: Tokens = field(compare=False, repr=False)
    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True)
class AttributeSentence:
    """S1. Without an owner the attribute belongs to the enclosing block."""

    form: ClassVar[str] = "S1"
    tokens: Tokens = field(compare=False, repr=False)
    attribute: Entry
    owner: Ref | None
    value: Amount | Symbol | Ref

    def __str__(self) -> str:
        owner = f" of {self.owner}" if self.owner else ""
        return f"{self.attribute.id}{owner} is {self.value}"


@dataclass(frozen=True)
class ScopeSentence:
    """S16. `verb` is `applies to` or `evaluate under`."""

    form: ClassVar[str] = "S16"
    tokens: Tokens = field(compare=False, repr=False)
    verb: str
    part: Ref | None  # the request class of `"Interactive" in "ProductionMix"`
    target: Ref

    def __str__(self) -> str:
        part = f"{self.part} in " if self.part else ""
        return f"{self.verb} {part}{self.target}"


Tree = AttributeSentence | ScopeSentence


# ---------------------------------------------------------------------------
# Productions of SPEC.md 6.4


def entry_of(cls: str, what: str) -> Parser:
    def test(found: Recognized) -> Entry | None:
        reading = found.reading(cls)
        return reading.entries[0] if reading is not None else None

    return term(test, what)


def _declarations(source: Input, at: int, noun: Entry | None) -> Iterator[tuple[Declaration, int]]:
    """Each declaration that the name at `at` may mean. Several give several parses."""
    reading = source.terms[at].reading("REF") if at < len(source.terms) else None
    if reading is None:
        source.fail(at, "a name")
        return
    fitting = reading.declarations
    if noun is not None:
        fitting = tuple(d for d in fitting if source.vocabulary.is_a(d.type, noun))
    if not fitting and noun is not None:
        source.misfits.append((at, noun, reading.declarations))
        source.fail(at, f"the name of a {noun.id}")
    for declaration in fitting:
        yield declaration, at + 1


def _ref(source: Input, at: int) -> Iterator[tuple[Any, int]]:
    """["the"] [TYPE] REF. `the` needs a type noun or a bare name of several words (5.3)."""

    def node(start: int, end: int, declaration: Declaration) -> tuple[Ref, int]:
        tokens = tuple(t for found in source.terms[start:end] for t in found.tokens)
        return Ref(tokens, declaration), end

    for article, middle in opt(word("the"))(source, at):
        for noun, name in entry_of("TYPE", "a type noun")(source, middle):
            for declaration, end in _declarations(source, name, noun):
                yield node(at, end, declaration)
        if article and middle < len(source.terms) and len(source.terms[middle].tokens) == 1:
            continue
        for declaration, end in _declarations(source, middle, None):
            yield node(at, end, declaration)


ref: Parser = _ref


def _digits(found: Recognized) -> Quantity | None:
    reading = found.reading("NUMBER")
    if reading is None or reading.role != "digits":
        return None
    return parse_number(found.tokens[0].text)


def _unit(found: Recognized) -> Any:
    reading = found.reading("UNIT")
    return reading.unit if reading is not None else None


amount = build(
    seq(term(_digits, "a number in digits"), opt(term(_unit, "a unit"))),
    lambda tokens, number, unit: Amount(tokens, Quantity(number.value, unit) if unit else number),
)
symbol = build(
    seq(term(lambda t: t.text if "SYMBOL" in t.classes else None, "a value such as Enabled")),
    Symbol,
)
owner = build(seq(word("of"), ref), lambda _, of, found: found)

S1 = build(
    seq(
        entry_of("ATTRIBUTE", "an attribute"),
        opt(owner),
        word("is", "are"),
        alt(amount, symbol, ref),
    ),
    lambda tokens, attribute, of, _, value: AttributeSentence(tokens, attribute, of, value),
)
S16 = alt(
    build(
        seq(word("applies to"), opt(seq(ref, word("in"))), ref),
        lambda tokens, verb, part, target: ScopeSentence(
            tokens, verb, part[0] if part else None, target
        ),
    ),
    build(
        seq(word("evaluate under"), ref),
        lambda tokens, verb, target: ScopeSentence(tokens, verb, None, target),
    ),
)
SENTENCE = alt(S1, S16)


# ---------------------------------------------------------------------------
# The stage

# Sentences of these blocks belong to later milestones (SPEC.md 6.4). One that matches no form
# is `Unsupported` there and not `NoParse`. That report is the work of issue #40.
# `On` and `Repeat` always stand in a Flow.
LATER_KINDS = {
    "Flow", "Policy", "Termination", "Concurrency", "Invariant", "Liveness",
    "Scenario", "Dependency", "Regression",
}  # fmt: skip


@dataclass(frozen=True)
class Parsed:
    """One sentence. `tree` is None when it has a diagnostic or a form that is not built yet."""

    sentence: Sentence
    tree: Tree | None = None
    pending: bool = False  # nothing judged this sentence


def parse(
    document: Document, names: Names, sentences: list[Sentence]
) -> tuple[list[Parsed], list[Diagnostic]]:
    out: list[Parsed] = []
    diagnostics: list[Diagnostic] = []
    for sentence in sentences:
        if not sentence.complete:
            out.append(Parsed(sentence, pending=sentence.skipped))
            continue
        if sentence.node.form == "declaration":  # an S2 without its subject
            out.append(Parsed(sentence, pending=True))
            continue
        source = Input(sentence.terms, document.vocabulary)
        trees = parses(SENTENCE, source)
        if len(trees) == 1:
            problem = _check(trees[0], document.vocabulary)
            out.append(Parsed(sentence, trees[0] if problem is None else None))
        elif trees:
            problem = _ambiguous(sentence, trees)
            out.append(Parsed(sentence))
        elif _attempted(sentence.terms) and not _later(document, sentence.node):
            problem = _no_parse(source, names)
            out.append(Parsed(sentence))
        else:
            problem = None
            out.append(Parsed(sentence, pending=True))
        if problem is not None:
            diagnostics.append(problem)
    return out, diagnostics


def _attempted(terms: list[Recognized]) -> bool:
    """Whether the sentence can only be one of the forms built so far.

    No other M1 form begins with the words of S16, or with an attribute and has `is` or `are`.
    """
    if not terms:
        return False
    first = terms[0].text.lower()
    if first in ("applies to", "evaluate under"):
        return True
    start = terms[1:] if first == "the" else terms
    return (
        bool(start)
        and "ATTRIBUTE" in start[0].classes
        and any(t.text in ("is", "are") for t in start[1:])
    )


def _later(document: Document, node: Node) -> bool:
    return document.layer == PROFILE or any(a.kind in LATER_KINDS for a in node.ancestors())


def _ambiguous(sentence: Sentence, trees: list[Tree]) -> Diagnostic:
    readings = "; or ".join(str(t) for t in trees)
    message = f"this sentence has {len(trees)} readings: {readings}"
    hint = "Name each thing so that only one reading is left."
    return Diagnostic("Ambiguous", span_of(sentence.node.body), message, hint)


def _no_parse(source: Input, names: Names) -> Diagnostic | None:
    """What was expected where the reading that came furthest stopped."""
    at = source.furthest
    for place, noun, declared in source.misfits:
        if place == at:
            text = source.terms[at].text
            message = f"{text} is declared as {declared[0].type}, not as {noun.id}"
            return Diagnostic("Incomplete", span_of(list(source.terms[at].tokens)), message)
    if at < len(source.terms):
        found = source.terms[at]
        if "REF" not in found.classes and found.text in names.conflicting:
            return None  # a name that is also a term: its declaration is reported
    *others, last = source.expected
    expected = f"{', '.join(others)} or {last}" if others else last
    if at < len(source.terms):
        found = source.terms[at]
        message = f"expected {expected}, found '{found.text}'"
        return Diagnostic("NoParse", span_of(list(found.tokens)), message)
    message = f"the sentence ends where {expected} is expected"
    return Diagnostic("NoParse", span_of(list(source.terms[-1].tokens)), message)


def _check(tree: Tree, vocabulary: Vocabulary) -> Diagnostic | None:
    """The value of an S1 sentence against the vocabulary entry of its attribute.

    Whether the owner can have the attribute needs the enclosing block: issue #35.
    """
    if not isinstance(tree, AttributeSentence):
        return None
    attribute, value = tree.attribute, tree.value
    at = span_of(list(value.tokens))
    symbols = attribute.fields.get("symbols")
    if symbols is not None:
        if isinstance(value, Symbol) and value.name in symbols:
            return None
        message = f"{value} is not a value of '{attribute.id}'"
        return Diagnostic("TypeError", at, message, f"Write one of: {', '.join(symbols)}.")
    unit = vocabulary.value_unit(attribute)
    wanted = f"a quantity in {unit}" if unit.symbol else "a number without a unit"
    if not isinstance(value, Amount):
        return Diagnostic("TypeError", at, f"'{attribute.id}' takes {wanted}, not {value}")
    # Percent and ratios such as milliseconds/second have no dimension. The registry would
    # accept them as plain numbers.
    given = value.quantity.unit
    if (given is PERCENT) == (unit is PERCENT) and bool(given.symbol) == bool(unit.symbol):
        try:
            vocabulary.registry.narrow(value.quantity, unit)
            return None
        except UnitError:
            pass
    return Diagnostic("TypeError", at, f"'{attribute.id}' takes {wanted}, not {value}")

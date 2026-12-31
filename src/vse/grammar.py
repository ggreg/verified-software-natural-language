"""Sentence parsing: SPEC.md sections 6.3 and 6.4.

A parser is a function from a position to every way of reading the terms from there. Nothing
is tried first and nothing wins: `parses` returns all distinct trees, so a sentence with two
readings is found and not guessed. Two parses differ when their trees differ.

Forms built so far: S1 (attribute), S2 (relation), S3 (threshold), S4 (attainment), S5 (state
constraint), S6 (definition), S7 (relative change), S8 (growth bound), S9 (isolation), S16 (scope)
and S17 (edge). A sentence of another form is returned without a tree and without a diagnostic,
because this stage cannot judge it yet.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from itertools import pairwise
from typing import Any, ClassVar

from vse.diagnostics import Diagnostic
from vse.document import PROFILE, Document, Node, span_of
from vse.layout import Token
from vse.modules import Entry, Vocabulary
from vse.names import LATER_WORDS, Declaration
from vse.names import Names as Declared
from vse.terms import Recognized, Sentence
from vse.units import NUMBER_WORDS, PERCENT, Quantity, UnitError, parse_number

# A type with a meaning in the language: (module, base form).
SCENARIO = ("core", "scenario")
LOAD = ("performance", "load")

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


@dataclass(frozen=True)
class Nouns:
    """Members of a population: `successful Interactive requests`."""

    tokens: Tokens = field(compare=False, repr=False)
    qualifiers: tuple[Entry, ...]
    name: Ref | None
    type: Entry

    def __str__(self) -> str:
        words = [q.id for q in self.qualifiers]
        words += [f'"{self.name.declaration.name}"'] if self.name else []
        return " ".join([*words, self.type.id])


@dataclass(frozen=True)
class Named:
    """A quantity with a name: an attribute, a measure, or a term that S6 defines."""

    tokens: Tokens = field(compare=False, repr=False)
    words: tuple[str, ...]
    entry: Entry | None  # None for a defined term
    owner: Ref | None

    def __str__(self) -> str:
        words = " ".join(self.words)
        if self.entry is not None:
            words = f"{self.entry.kind} '{words}'"
        return words + (f" of {self.owner}" if self.owner else "")


@dataclass(frozen=True)
class Total:
    """`the sum of ... over ...` or `the mean of ... over ...`."""

    tokens: Tokens = field(compare=False, repr=False)
    function: str
    operand: Expression
    over: Nouns

    def __str__(self) -> str:
        return f"the {self.function} of {self.operand} over {self.over}"


@dataclass(frozen=True)
class Operation:
    """One operator between two or more operands. It applies from left to right."""

    tokens: Tokens = field(compare=False, repr=False)
    operator: str
    operands: tuple[Expression, ...]

    def __str__(self) -> str:
        return "(" + f" {self.operator} ".join(map(str, self.operands)) + ")"


Expression = Amount | Named | Total | Operation


@dataclass(frozen=True)
class DefinitionSentence:
    """S6."""

    form: ClassVar[str] = "S6"
    tokens: Tokens = field(compare=False, repr=False)
    term: Named
    expression: Expression

    def __str__(self) -> str:
        return f"{self.term} equals {self.expression}"


@dataclass(frozen=True)
class Names:
    """One name, or several that are joined by `and`."""

    tokens: Tokens = field(compare=False, repr=False)
    refs: tuple[Ref, ...]

    def __str__(self) -> str:
        return " and ".join(map(str, self.refs))


@dataclass(frozen=True)
class Members:
    """`every active request`, `at most 2 workers`, `4 GPUs of type "H100"`."""

    tokens: Tokens = field(compare=False, repr=False)
    count: tuple[str, int] | None  # (comparison, number); None means every
    nouns: Nouns
    kind: Ref | None = None
    variable: str | None = None  # bound here: `every request R`

    def __str__(self) -> str:
        count = f"{self.count[0]} {self.count[1]}" if self.count else "every"
        return f"{count} {self.nouns}" + (f" of type {self.kind}" if self.kind else "")


@dataclass(frozen=True)
class Pronoun:
    tokens: Tokens = field(compare=False, repr=False)
    word: str

    def __str__(self) -> str:
        return self.word


@dataclass(frozen=True)
class Variable:
    tokens: Tokens = field(compare=False, repr=False)
    name: str

    def __str__(self) -> str:
        return self.name


Argument = Names | Members | Pronoun | Variable


@dataclass(frozen=True)
class RelationSentence:
    """S2 without `modality`, S5 with it. No subject means the entity of the block."""

    tokens: Tokens = field(compare=False, repr=False)
    modality: str | None  # must, must not, may
    subject: Argument | None
    verb: Entry
    passive: bool
    object: Argument | None
    arguments: tuple[tuple[str, Argument], ...]  # (preposition, argument)

    @property
    def form(self) -> str:
        return "S2" if self.modality is None else "S5"

    def __str__(self) -> str:
        verb = self.verb.fields["passive"] if self.passive else self.verb.id
        words: list[Any] = [self.subject, self.modality, verb]
        words += [self.object, *(w for pair in self.arguments for w in pair)]
        return " ".join(str(w) for w in words if w is not None)


@dataclass(frozen=True)
class Its:
    """`its sustained payload budget`: an attribute of what the measure belongs to."""

    tokens: Tokens = field(compare=False, repr=False)
    attribute: Entry

    def __str__(self) -> str:
        return f"its {self.attribute.id}"


@dataclass(frozen=True)
class Measure:
    """`the p99 of TTFT over successful requests`, `the sustained demand of "Fabric"`."""

    tokens: Tokens = field(compare=False, repr=False)
    aggregate: Entry | None
    quantity: Named
    over: Nouns | None

    def __str__(self) -> str:
        words = f"{self.aggregate.id} of {self.quantity}" if self.aggregate else str(self.quantity)
        return words + (f" over {self.over}" if self.over else "")


@dataclass(frozen=True)
class ThresholdSentence:
    """S3. `comparison` is one of at most, at least, below, above and exactly."""

    tokens: Tokens = field(compare=False, repr=False)
    under: Ref | None
    measure: Measure
    comparison: str
    bound: Amount | Named | Its
    form = "S3"

    def __str__(self) -> str:
        return f"{self.measure} must be {self.comparison} {self.bound}"


@dataclass(frozen=True)
class Outcome:
    """A criterion of S4 with a verb: `complete successfully`."""

    tokens: Tokens = field(compare=False, repr=False)
    verb: Entry
    successfully: bool

    def __str__(self) -> str:
        return self.verb.id + (" successfully" if self.successfully else "")


@dataclass(frozen=True)
class Limit:
    """A criterion of S4 with a measure: `TTFT at most 500 milliseconds`."""

    tokens: Tokens = field(compare=False, repr=False)
    measure: Entry
    comparison: str
    bound: Amount

    def __str__(self) -> str:
        return f"{self.measure.id} {self.comparison} {self.bound}"


@dataclass(frozen=True)
class AttainmentSentence:
    """S4. Every criterion applies to the same member of the population."""

    tokens: Tokens = field(compare=False, repr=False)
    under: Ref | None
    share: Amount
    of: Nouns
    criteria: tuple[Outcome | Limit, ...]
    form = "S4"

    def __str__(self) -> str:
        return f"at least {self.share} of {self.of} must {' and '.join(map(str, self.criteria))}"


@dataclass(frozen=True)
class EdgeSentence:
    """S17: how often each member of a population uses something."""

    form: ClassVar[str] = "S17"
    tokens: Tokens = field(compare=False, repr=False)
    conditions: Nouns | None  # `In the failure-free analytical scenario,`
    relation: RelationSentence  # without the multiplicity
    each: Entry | None  # the parts of the object that each get it: `each partition of "Shard"`
    times: int

    def __str__(self) -> str:
        each = f", for each {self.each.id}" if self.each else ""
        return f"{self.relation} {self.times} times{each}"


@dataclass(frozen=True)
class Both:
    """`both pools`: the two entities of a type."""

    tokens: Tokens = field(compare=False, repr=False)
    type: Entry

    def __str__(self) -> str:
        return f"both {self.type.fields.get('plural', self.type.id)}"


@dataclass(frozen=True)
class Varied:
    """A quantity that changes, of one owner or of several: `the worker count of both pools`."""

    tokens: Tokens = field(compare=False, repr=False)
    quantity: Named
    owners: Names | Both | None  # None when the quantity has one owner, or none is written

    def __str__(self) -> str:
        return str(self.quantity) + (f" of {self.owners}" if self.owners else "")


@dataclass(frozen=True)
class Number:
    """`the number of active players`."""

    tokens: Tokens = field(compare=False, repr=False)
    of: Nouns

    def __str__(self) -> str:
        return f"the number of {self.of}"


@dataclass(frozen=True)
class Change:
    """`doubles`, `increases by 50 percent`. Doubling is an increase by 100 percent."""

    tokens: Tokens = field(compare=False, repr=False)
    direction: str  # increase or decrease
    by: Amount | None  # None for any increase

    def __str__(self) -> str:
        return self.direction + (f" by {self.by}" if self.by else "")


@dataclass(frozen=True)
class RelativeSentence:
    """S7: how much a measure changes when a quantity does."""

    form: ClassVar[str] = "S7"
    under: ClassVar[None] = None  # its block says where it holds
    tokens: Tokens = field(compare=False, repr=False)
    cause: Varied | Number
    change: Change
    measure: Measure
    direction: str
    comparison: str
    bound: Amount

    def __str__(self) -> str:
        effect = f"{self.direction} by {self.comparison} {self.bound}"
        return f"as {self.cause} {self.change}, {self.measure} must {effect}"


@dataclass(frozen=True)
class GrowthSentence:
    """S8: a measure grows at most in proportion to a quantity."""

    form: ClassVar[str] = "S8"
    under: ClassVar[None] = None
    tokens: Tokens = field(compare=False, repr=False)
    measure: Measure
    quantity: Varied | Number

    def __str__(self) -> str:
        return f"{self.measure} must grow no faster than linearly with {self.quantity}"


@dataclass(frozen=True)
class IsolationSentence:
    """S9: more load of one part must not raise a measure of another."""

    form: ClassVar[str] = "S9"
    tokens: Tokens = field(compare=False, repr=False)
    under: Ref | None  # the workload before the change
    scenario: Ref | None  # the one that states the change
    load: Ref  # what sends the load
    change: Change
    of: Ref | None  # whose measure it is: `"InteractiveTenant" TTFT p99`
    measure: Measure
    bound: Amount

    def __str__(self) -> str:
        of = f"{self.of} " if self.of else ""
        effect = f"increase {of}{self.measure} by more than {self.bound}"
        return f"load of {self.load}, {self.change}, must not {effect}"


# The sentences that need a workload and a measure. `under` is the workload they name.
Limiting = (
    ThresholdSentence | AttainmentSentence | RelativeSentence | GrowthSentence | IsolationSentence
)

Tree = (
    Limiting
    | AttributeSentence
    | RelationSentence
    | DefinitionSentence
    | ScopeSentence
    | EdgeSentence
)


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


def _tokens(source: Input, start: int, end: int) -> Tokens:
    return tuple(t for found in source.terms[start:end] for t in found.tokens)


def nouns(source: Input, at: int) -> Iterator[tuple[Nouns, int]]:
    """{QUALIFIER} [REF] TYPE."""
    qualifiers: tuple[Entry, ...] = ()
    noun = entry_of("TYPE", "a type noun")
    here: int | None = at
    while here is not None:
        for kind, end in noun(source, here):
            yield Nouns(_tokens(source, at, end), qualifiers, None, kind), end
        for declaration, middle in _declarations(source, here, None):
            name = Ref(_tokens(source, here, middle), declaration)
            for kind, end in noun(source, middle):
                yield Nouns(_tokens(source, at, end), qualifiers, name, kind), end
        found = next(entry_of("QUALIFIER", "a qualifier")(source, here), None)
        qualifiers, here = ((*qualifiers, found[0]), found[1]) if found else (qualifiers, None)


def _named(cls: str, what: str) -> Parser:
    def test(found: Recognized) -> tuple[tuple[str, ...], Entry | None] | None:
        reading = found.reading(cls)
        if reading is None:
            return None
        entry = reading.entries[0] if reading.entries else None
        return (tuple(entry.id.split(" ") if entry else found.text.split(" ")), entry)

    return term(test, what)


defined = _named("TERM", "a defined term")
quantity_name = build(
    seq(
        opt(word("the")),
        alt(defined, _named("ATTRIBUTE", "an attribute"), _named("MEASURE", "a measure")),
        opt(owner),
    ),
    lambda tokens, _, found, of: Named(tokens, *found, of),
)
OPERATORS = ("plus", "minus", "multiplied by", "divided by")
DEEPEST = 32  # groups in one sentence: parentheses, sums and means


def _operand(source: Input, at: int) -> Iterator[tuple[Expression, int]]:
    yield from amount(source, at)
    yield from quantity_name(source, at)
    for _, start in term(lambda t: t.text if t.text == "(" else None, "'('")(source, at):
        for inner, end in _expression(source, start):
            for _, after in term(lambda t: t.text if t.text == ")" else None, "')'")(source, end):
                yield inner, after  # the tree shows the grouping
    for (_, function, _), start in seq(word("the"), word("sum", "mean"), word("of"))(source, at):
        for inner, middle in _operand(source, start):
            for (_, over), end in seq(word("over"), nouns)(source, middle):
                yield Total(_tokens(source, at, end), function, inner, over), end


def _expression(source: Input, at: int) -> Iterator[tuple[Expression, int]]:
    """Operands with one kind of operator. A second kind needs parentheses."""
    # A list of open readings and not recursion: a sum may have thousands of operands.
    # What follows a place is the same for all readings that end there, so two of them are
    # enough to show an ambiguity. Without a limit, n words with two readings give 2^n trees.
    # The operands are linked from the last to the first, so that readings share them.
    kept: dict[int, int] = {}
    reading: list[tuple[str | None, tuple[Any, Expression], int]] = [
        (None, (None, first), end) for first, end in _operand(source, at)
    ]
    reading.reverse()  # the last one is read first
    while reading:
        operator, link, end = reading.pop()
        kept[end] = kept.get(end, 0) + 1
        if kept[end] > 2:
            continue
        following = source.terms[end].text if end < len(source.terms) else ""
        if following not in OPERATORS:  # an operator can only continue the expression
            yield _fold(_tokens(source, at, end), operator, link), end
        for found, after in word(*([operator] if operator else OPERATORS))(source, end):
            longer = [(found, (link, part), stop) for part, stop in _operand(source, after)]
            reading.extend(longer)


def _fold(tokens: Tokens, operator: str | None, link: tuple[Any, Expression]) -> Expression:
    operands = []
    while link is not None:
        link, operand = link
        operands.append(operand)
    first, *others = reversed(operands)
    if operator is None:
        return first
    if isinstance(first, Operation) and first.operator == operator:
        return Operation(tokens, operator, (*first.operands, *others))
    return Operation(tokens, operator, (first, *others))


TERM_DEFINED = build(
    seq(opt(word("the")), defined, opt(owner)),
    lambda tokens, _, found, of: Named(tokens, *found, of),
)
S6 = build(
    seq(
        TERM_DEFINED,
        word("equals"),
        _expression,
    ),
    lambda tokens, found, _, expression: DefinitionSentence(tokens, found, expression),
)


def _whole(found: Recognized) -> int | None:
    reading = found.reading("NUMBER")
    if reading is None:
        return None
    if reading.role == "word":
        return NUMBER_WORDS[found.tokens[0].text]
    value = parse_number(found.tokens[0].text)
    return int(value.value) if value.unit is not PERCENT and value.value.denominator == 1 else None


cardinal = term(_whole, "a whole number")
count = alt(
    build(
        seq(opt(word("exactly", "at least", "at most", "more than")), cardinal),
        lambda _, comparison, number: (comparison or "exactly", number),
    ),
    build(seq(word("a", "an")), lambda _, article: ("at least", 1)),
)
_letter = term(lambda t: t.text if "VAR" in t.classes else None, "a variable")
variable = build(seq(_letter), Variable)
pronoun = build(seq(word("it", "they", "that")), Pronoun)
one_name = build(seq(ref), lambda tokens, found: Names(tokens, (found,)))
subject = alt(
    build(
        seq(word("every", "each", "any", "a", "an"), nouns, opt(_letter)),
        lambda tokens, _, found, letter: Members(tokens, None, found, None, letter),
    ),
    one_name,
    pronoun,
    variable,
)


def _ref_list(source: Input, at: int) -> Iterator[tuple[Names, int]]:
    """REF {"," REF} "and" REF."""
    kept: dict[int, int] = {}
    reading: list[tuple[tuple[Any, Ref], int]] = [((None, r), end) for r, end in ref(source, at)]
    while reading:
        link, end = reading.pop()
        kept[end] = kept.get(end, 0) + 1
        if kept[end] > 2:  # two are enough to show an ambiguity; see `_expression`
            continue
        for _, after in word("and")(source, end):
            for found, stop in ref(source, after):
                yield Names(_tokens(source, at, stop), _unlink((link, found))), stop
        for _, after in term(lambda t: t.text if t.text == "," else None, "','")(source, end):
            reading.extend(((link, found), stop) for found, stop in ref(source, after))


object_ = alt(
    build(
        seq(count, nouns, opt(build(seq(word("of type"), ref), lambda _, of, found: found))),
        lambda tokens, number, found, kind: Members(tokens, number, found, kind),
    ),
    one_name,
    _ref_list,
    pronoun,
    variable,
)


def _preposition(found: Recognized) -> str | None:
    reading = found.reading("FUNCTION")
    return found.text if reading is not None and reading.role == "preposition" else None


def _arguments(source: Input, at: int) -> Iterator[tuple[tuple[tuple[str, Argument], ...], int]]:
    """{PREPOSITION object}."""
    kept: dict[int, int] = {}
    reading: list[tuple[Any, int]] = [(None, at)]
    while reading:
        link, end = reading.pop()
        kept[end] = kept.get(end, 0) + 1
        if kept[end] > 2:
            continue
        yield _unlink(link), end
        for found, after in term(_preposition, "a preposition")(source, end):
            reading.extend(((link, (found, o)), stop) for o, stop in object_(source, after))


def _unlink(link: Any) -> tuple[Any, ...]:
    out = []
    while link is not None:
        link, last = link
        out.append(last)
    return tuple(reversed(out))


def _finite(found: Recognized) -> tuple[Entry, bool] | None:
    reading = found.reading("VERB")
    return (reading.entries[0], reading.role == "passive") if reading is not None else None


def _active(found: Recognized) -> tuple[Entry, bool] | None:
    verb = _finite(found)
    return verb if verb is not None and not verb[1] else None


_rest = seq(term(_finite, "a verb"), object_, _arguments)
S2_ELIDED = build(
    _rest,
    lambda tokens, verb, found, others: RelationSentence(tokens, None, None, *verb, found, others),
)
S2 = alt(
    S2_ELIDED,
    build(
        seq(subject, _rest),
        lambda tokens, who, rest: RelationSentence(tokens, None, who, *rest[0], *rest[1:]),
    ),
)
_infinitive = seq(entry_of("VERB-BASE", "the base form of a verb"), opt(object_), _arguments)
S5 = alt(
    build(
        seq(subject, word("must", "must not", "may"), _infinitive),
        lambda tokens, who, modal, rest: RelationSentence(
            tokens, modal, who, rest[0], False, *rest[1:]
        ),
    ),
    build(  # `no X may` is `every X must not` (SPEC.md 6.1)
        seq(word("no"), nouns, opt(_letter), word("may"), _infinitive),
        lambda tokens, _, who, letter, modal, rest: RelationSentence(
            tokens,
            "must not",
            Members(who.tokens, None, who, None, letter),
            rest[0],
            False,
            *rest[1:],
        ),
    ),
)

_comma = term(lambda t: t.text if t.text == "," else None, "','")
_under = build(
    seq(word("under"), ref, _comma),
    lambda _, under, found, comma: found,
)
_aggregate = entry_of("AGGREGATE", "a statistic such as p99")
_measured = build(
    seq(alt(defined, _named("MEASURE", "a measure")), opt(owner)),
    lambda tokens, found, of: Named(tokens, *found, of),
)
_measured_then_aggregate = build(
    seq(alt(defined, _named("MEASURE", "a measure")), _aggregate, opt(owner)),
    lambda tokens, found, aggregate, of: (aggregate, Named(tokens, *found, of)),
)
measure = build(
    seq(
        opt(word("the")),
        alt(
            build(seq(_aggregate, word("of"), _measured), lambda _, found, of, what: (found, what)),
            _measured_then_aggregate,
            build(seq(_measured), lambda _, what: (None, what)),
        ),
        opt(build(seq(word("over"), nouns), lambda _, over, found: found)),
    ),
    lambda tokens, _, found, over: Measure(tokens, *found, over),
)
# Every comparator of SPEC.md 6.1, with the one word that the model keeps for it.
COMPARISONS = {
    "at most": "at most",
    "at least": "at least",
    "below": "below",
    "less than": "below",
    "above": "above",
    "more than": "above",
    "greater than": "above",
    "exactly": "exactly",
}
comparator = build(seq(word(*COMPARISONS)), lambda _, found: COMPARISONS[found])
bound = alt(
    amount,
    build(
        seq(word("its"), entry_of("ATTRIBUTE", "an attribute")),
        lambda tokens, _, attribute: Its(tokens, attribute),
    ),
    build(
        seq(opt(word("the")), _named("ATTRIBUTE", "an attribute"), owner),
        lambda tokens, _, found, of: Named(tokens, *found, of),
    ),
)
limit = alt(
    build(seq(word("must"), word("be"), comparator, bound), lambda _, must, be, *rest: rest),
    build(seq(word("must not"), word("exceed"), bound), lambda _, *rest: ("at most", rest[-1])),
    build(
        seq(word("must not"), word("fall below"), bound), lambda _, *rest: ("at least", rest[-1])
    ),
)
S3 = build(
    seq(opt(_under), measure, limit),
    lambda tokens, under, found, rest: ThresholdSentence(tokens, under, found, *rest),
)
_successfully = term(
    lambda t: True if "ADVERB" in t.classes and t.text == "successfully" else None,
    "'successfully'",
)
criterion = alt(
    build(
        seq(entry_of("VERB-BASE", "the base form of a verb"), opt(_successfully)),
        lambda tokens, verb, adverb: Outcome(tokens, verb, bool(adverb)),
    ),
    build(seq(entry_of("MEASURE", "a measure"), comparator, amount), Limit),
)


def _criteria(source: Input, at: int) -> Iterator[tuple[tuple[Outcome | Limit, ...], int]]:
    """criterion {("and" | "with") criterion}, up to the end of the sentence."""
    kept: dict[int, int] = {}
    reading: list[tuple[Any, int]] = [((None, c), end) for c, end in criterion(source, at)]
    while reading:
        link, end = reading.pop()
        kept[end] = kept.get(end, 0) + 1
        if kept[end] > 2:  # as in `_expression`
            continue
        if end == len(source.terms):  # a tree for each shorter reading takes quadratic time
            yield _unlink(link), end
        else:
            source.fail(end, "the end of the sentence")
        for _, after in word("and", "with")(source, end):
            reading.extend(((link, c), stop) for c, stop in criterion(source, after))


S4 = build(
    seq(opt(_under), word("at least"), amount, word("of"), nouns, word("must"), _criteria),
    lambda tokens, under, _, share, of, who, must, found: AttainmentSentence(
        tokens, under, share, who, found
    ),
)

# S17. `the payload` is the one that each member of the source has.
_the_one = build(
    seq(word("the"), nouns), lambda tokens, _, found: Members(tokens, ("exactly", 1), found)
)
_parts = build(  # each partition of "Shard": the object is "Shard"
    seq(word("every", "each"), entry_of("TYPE", "a type noun"), word("of"), ref),
    lambda tokens, _, found, of, whole: (Names(whole.tokens, (whole,)), found),
)
_whole_object = build(seq(alt(object_, _the_one)), lambda _, found: (found, None))
multiplicity = alt(
    build(
        seq(opt(word("exactly")), word("once", "twice")),
        lambda _, exactly, found: {"once": 1, "twice": 2}[found],
    ),
    build(seq(opt(word("exactly")), cardinal, word("times")), lambda _, exactly, n, times: n),
)


def _conditions(source: Input, at: int) -> Iterator[tuple[Nouns, int]]:
    """in the QUALIFIER {QUALIFIER} scenario, -- the qualifiers say when the edge holds."""
    for _, start in seq(word("in"), word("the"))(source, at):
        for found, end in nouns(source, start):
            if found.name is not None or (found.type.module, found.type.id) != SCENARIO:
                source.fail(end - 1, "the word 'scenario'")
            elif not found.qualifiers:
                source.fail(start, "a qualifier")
            else:
                yield from ((found, after) for _, after in _comma(source, end))


def _edge(tokens: Tokens, conditions: Nouns | None, rest: tuple) -> EdgeSentence:
    who, verb, target, times, others = rest
    found, each = target if target is not None else (None, None)
    relation = RelationSentence(tokens, None, who, *verb, found, others)
    return EdgeSentence(tokens, conditions, relation, each, times)


S17 = build(
    seq(
        opt(_conditions),
        seq(
            build(
                seq(word("every", "each", "any"), nouns),
                lambda tokens, _, found: Members(tokens, None, found),
            ),
            term(_active, "a verb in its active form"),
            opt(alt(_whole_object, _parts)),
            multiplicity,
            _arguments,
        ),
    ),
    _edge,
)

# S7, S8 and S9 compare two conditions.
_owners = alt(
    _ref_list,
    build(seq(word("both"), entry_of("TYPE", "a type noun")), lambda tokens, _, t: Both(tokens, t)),
)
varied = alt(
    build(seq(quantity_name), lambda tokens, found: Varied(tokens, found, None)),
    build(
        seq(
            opt(word("the")),
            alt(defined, _named("ATTRIBUTE", "an attribute"), _named("MEASURE", "a measure")),
            word("of"),
            _owners,
        ),
        lambda tokens, _, found, of, owners: Varied(tokens, Named(tokens, *found, None), owners),
    ),
    build(
        seq(opt(word("the")), word("number of"), nouns),
        lambda tokens, _, number, found: Number(tokens, found),
    ),
)
DOUBLING = Quantity(100, PERCENT)


def _verb(ident: str, *classes: str) -> Parser:
    """One verb of `core`. The compiler does not check agreement, so S7 takes both numbers."""

    def test(found: Recognized) -> str | None:
        readings = [r for r in map(found.reading, classes) if r is not None]
        named = any((r.entries[0].module, r.entries[0].id) == ("core", ident) for r in readings)
        return ident if named else None

    return term(test, f"'{ident}'" if classes == ("VERB-BASE",) else f"'{ident}s'")


def _by(*classes: str) -> Parser:
    """`increases by` or `decreases by`. `increase by` is one function word."""
    changing = alt(_verb("increase", *classes), _verb("decrease", *classes))
    return alt(
        build(seq(changing, word("by")), lambda _, direction, by: direction),
        build(seq(word("increase by")), lambda _, found: "increase"),
    )


change = alt(
    build(
        seq(_verb("double", "VERB", "VERB-BASE")),
        lambda tokens, _: Change(tokens, "increase", Amount(tokens, DOUBLING)),
    ),
    build(seq(_by("VERB", "VERB-BASE"), amount), Change),
)
S7 = build(
    seq(
        word("as"), varied, change, _comma, measure,
        word("must"), _by("VERB-BASE"), comparator, amount,
    ),
    lambda tokens, _, cause, found, comma, what, must, *effect: RelativeSentence(
        tokens, cause, found, what, *effect
    ),
)  # fmt: skip
S8 = build(
    seq(
        measure, word("must"), word("grow"), word("no faster than"), word("linearly"),
        word("with"), varied,
    ),
    lambda tokens, what, *rest: GrowthSentence(tokens, what, rest[-1]),
)  # fmt: skip


def _is_load(found: Recognized) -> bool | None:
    reading = found.reading("TYPE")
    entry = reading.entries[0] if reading is not None else None
    return True if entry is not None and (entry.module, entry.id) == LOAD else None


_added = build(
    seq(opt(seq(word("by"), amount))),
    lambda tokens, by: Change(tokens, "increase", by[1] if by else None),
)
_compared = alt(  # (the workload before the change, the scenario with it)
    build(seq(_comma, word("under"), ref), lambda _, comma, under, found: (found, None)),
    build(
        seq(_comma, word("in"), ref, word("relative to"), ref),
        lambda _, comma, into, scenario, to, found: (found, scenario),
    ),
)
S9 = build(
    seq(
        word("increasing"), ref, term(_is_load, "'load'"), _added,
        word("must not"), _verb("increase", "VERB-BASE"), opt(ref), measure,
        word("by"), word("more than"), amount, opt(_compared),
    ),
    lambda tokens, _, load, noun, added, no, verb, of, what, by, more, bound, compared: (
        IsolationSentence(tokens, *(compared or (None, None)), load, added, of, what, bound)
    ),
)  # fmt: skip
SENTENCE = alt(S1, S2, S3, S4, S5, S6, S7, S8, S9, S16)
IN_DEPENDENCY = alt(SENTENCE, S17)


def sentence_form(node: Node) -> Parser:
    """What a sentence may be, by the place where it stands."""
    if node.form == "declaration":
        return S2_ELIDED  # an S2 without its subject
    return IN_DEPENDENCY if in_dependency(node) else SENTENCE


def in_dependency(node: Node) -> bool:
    return node.parent is not None and node.parent.kind == "Dependency"


# ---------------------------------------------------------------------------
# The stage

# A sentence of these blocks that matches no M1 form is `Unsupported` and not `NoParse`.
# `On` and `Repeat` always stand in a Flow.
# The blocks whose own forms come later, with the milestone that adds them (SPEC.md 6.4).
LATER_KINDS = {
    "Flow": "M4", "On": "M4", "Repeat": "M4", "Policy": "M4", "Termination": "M4",
    "Concurrency": "M4", "Invariant": "M4", "Liveness": "M4",
    "Scenario": "M2", "Regression": "M5",
}  # fmt: skip


@dataclass(frozen=True)
class Parsed:
    """One sentence. `tree` is None when it has a diagnostic or a form that is not built yet."""

    sentence: Sentence
    tree: Tree | None = None
    pending: bool = False  # nothing judged this sentence
    later: Diagnostic | None = None  # why not, when its form belongs to a later milestone


def parse(
    document: Document, names: Declared, sentences: list[Sentence]
) -> tuple[list[Parsed], list[Diagnostic]]:
    out: list[Parsed] = []
    diagnostics: list[Diagnostic] = []
    for sentence in sentences:
        if not sentence.complete:
            out.append(Parsed(sentence, pending=sentence.skipped))
            continue
        if id(sentence.node) in names.refused:
            out.append(Parsed(sentence))  # a definition of a term that exists is reported
            continue
        groups = sum(t.text in ("(", "sum", "mean") for t in sentence.terms)
        if groups > DEEPEST:
            message = f"a sentence with more than {DEEPEST} groups is not supported"
            hint = "Define a part of the expression as a term of its own."
            at = span_of(sentence.node.body)
            diagnostics.append(Diagnostic("Unsupported", at, message, hint))
            out.append(Parsed(sentence))
            continue
        source = Input(sentence.terms, document.vocabulary)
        one_line = sentence.node.form == "declaration"  # an S2 without its subject
        trees = parses(sentence_form(sentence.node), source)
        if len(trees) == 1:
            problem = _check(trees[0], document.vocabulary)
            out.append(Parsed(sentence, trees[0] if problem is None else None))
        elif trees:
            problem = _ambiguous(sentence, trees)
            out.append(Parsed(sentence))
        elif (mixed := _mixed(sentence.terms)) is not None:
            problem = mixed
            out.append(Parsed(sentence))
        elif not one_line and (later := _later(document, sentence)) is not None:
            problem = None
            out.append(Parsed(sentence, pending=True, later=later))
        else:
            form = S2_ELIDED if one_line else _form(sentence.terms)
            if form in (None, S2) and in_dependency(sentence.node):
                form = S17
            if form is not None:
                source = Input(sentence.terms, document.vocabulary)
                parses(form, source)  # again: the message names only what this form expects
            if form is not None or source.furthest > 0 and not _instruction(sentence):
                problem = _no_parse(source, names)
            else:
                problem = _no_form(sentence)
            out.append(Parsed(sentence))
        if problem is not None:
            diagnostics.append(problem)
    return out, diagnostics


CLAUSES = ("when", "if", "while", "unless", "assuming")
OPENINGS = (*CLAUSES, "as", "under", "following", "after", "before", "until", "within", "between")


@dataclass(frozen=True)
class _Clause:
    """One way to read a sentence up to some word, for the rule on `and` with `or`."""

    main: bool  # whether the main clause has begun
    inside: bool  # whether this is a clause that a comma may end
    operator: str = ""  # the one seen in this clause
    commas: int = 0  # since the last operator; two stand for more
    between: bool = False  # whether the next `and` belongs to `between`


def _mixed(terms: list[Recognized]) -> Diagnostic | None:
    """A clause with both `and` and `or` (SPEC.md 6.1).

    A comma may end a clause or stand in a list, and nothing says which. All readings are
    followed, and the sentence is wrong when none is left. The `and` that ends a list
    (`a, b and c` or `a, b, and c`) is no operator.
    """
    words = [t.text for t in terms]  # a name keeps its quotation marks
    words[0] = words[0].lower()
    opening = words[0] in OPENINGS
    readings = {_Clause(main=not opening, inside=opening)}
    split = False  # whether some comma can end the clause in front
    last = 0  # where the last reading ended
    for at, word in enumerate(words):
        after = words[at + 1] if at + 1 < len(words) else ""
        ends = word == "," and after not in ("and", "or", "")
        following: set[_Clause] = set()
        for now in readings:
            if at and word in CLAUSES:
                following.add(_Clause(now.main, True))
            elif word == ",":
                following.add(replace(now, commas=min(now.commas + 1, 2), between=False))
                if ends and now.inside:
                    split = True
                    following.add(_Clause(True, False))
            elif word == "between":
                following.add(replace(now, between=True))
            elif word == "and" and now.between:
                following.add(replace(now, between=False))
            elif word == "and" and now.commas > (words[at - 1] == ","):
                following.add(replace(now, commas=0))
            elif word in ("and", "or"):
                if now.operator in ("", word):
                    following.add(replace(now, operator=word, commas=0))
                else:
                    last = at
            elif word in ("must", "must not", "may"):  # neither a list nor `between` goes on
                following.add(replace(now, commas=0, between=False))
            elif now.between and terms[at].classes == {"VERB"}:
                following.add(replace(now, between=False))  # `between workers` has no `and`
            else:
                following.add(now)
        readings = following
    if any(r.main or not split for r in readings):
        return None
    message = "this clause mixes 'and' with 'or', which can be grouped in two ways"
    hint = "Write two sentences, or a list."
    return Diagnostic("NoParse", span_of(list(terms[last].tokens)), message, hint)


def defined_term(sentence: Sentence, vocabulary: Vocabulary) -> Named | None:
    """The left side of an S6 sentence, also when the rest of it does not parse."""
    texts = [t.text for t in sentence.terms]
    if "equals" not in texts:
        return None
    found = parses(TERM_DEFINED, Input(sentence.terms[: texts.index("equals")], vocabulary))
    return found[0] if len(found) == 1 else None


def _form(terms: list[Recognized]) -> Parser | None:
    """The form that a sentence without a parse tried to be. None when nothing decides."""
    texts = [t.text for t in terms]
    first = texts[0].lower()
    if "equals" in texts:
        return S6
    if first in ("applies to", "evaluate under"):
        return S16
    if first in ("as", "increasing"):
        return S7 if first == "as" else S9
    if "grow" in texts:
        return S8
    start = terms[1:] if first == "the" else terms
    if start and "ATTRIBUTE" in start[0].classes and ("is" in texts or "are" in texts):
        return S1
    must = "must" in texts or "must not" in texts
    if first == "under":
        after = texts.index(",") + 1 if "," in texts else 0
        return S4 if texts[after : after + 1] == ["at least"] else S3
    if first == "at least":
        return S4
    quantified = first in ("every", "each", "any", "a", "an", "no", "it", "they", "that")
    quantified = quantified or "VAR" in terms[0].classes
    classes = start[0].classes if start else frozenset()
    measured = bool(classes & {"TERM", "MEASURE", "AGGREGATE"})
    if must and not quantified:
        limited = any(
            pair in (("must", "be"), ("must not", "exceed"), ("must not", "fall below"))
            for pair in pairwise(texts)
        )
        if limited or measured and not classes & {"REF", "TYPE"}:
            return S3
    named = measured or bool(classes & {"REF", "TYPE"})
    if "may" in texts or must and (quantified or named):
        return S5
    if must:
        return None
    verb = any("VERB" in t.classes for t in terms)
    return S2 if verb and (quantified or named or "VERB" in terms[0].classes) else None


def _later(document: Document, sentence: Sentence) -> Diagnostic | None:
    """The milestone of a sentence that matches no M1 form but belongs to a later one."""
    node, first = sentence.node, sentence.terms[0]
    blocks = list(node.ancestors())
    kind = next((b.kind for b in blocks if b.kind in LATER_KINDS), None)
    word = first.text.lower()
    if document.layer == PROFILE:
        milestone, what = "M5", "the sentences of a profile"
    elif kind is not None:
        milestone, what = LATER_KINDS[kind], f"the other sentences of a block of kind {kind}"
    elif word in LATER_WORDS:
        milestone, what = LATER_WORDS[word], f"sentences that begin with '{word}'"
    elif _instruction(sentence) and blocks and blocks[0].vocabulary_type:
        milestone, what = "M4", "steps, which begin with a verb,"
    else:
        return None
    message = f"this sentence matches no form of M1; {what} are planned for {milestone}"
    return Diagnostic("Unsupported", span_of(node.body), message)


def _instruction(sentence: Sentence) -> bool:
    classes = sentence.terms[0].classes
    return "VERB-BASE" in classes and not classes & {"TERM", "ATTRIBUTE", "MEASURE"}


def _no_form(sentence: Sentence) -> Diagnostic:
    hint = None
    if _instruction(sentence):
        hint = "Say what must do this, or state a limit with a number and a unit."
    message = "this sentence matches no sentence form"
    return Diagnostic("NoParse", span_of(sentence.node.body), message, hint)


def _ambiguous(sentence: Sentence, trees: list[Tree]) -> Diagnostic:
    readings = "; or ".join(str(t) for t in trees[:2])
    message = f"this sentence has more than one reading: {readings}"
    hint = "Name each thing so that only one reading is left."
    return Diagnostic("Ambiguous", span_of(sentence.node.body), message, hint)


def _no_parse(source: Input, names: Declared) -> Diagnostic | None:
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
    if at < len(source.terms) and source.terms[at].text in OPERATORS:
        before = next((o for o in OPERATORS if f"'{o}'" in source.expected), None)
        if before is not None:  # a second kind of operator
            found = source.terms[at]
            message = f"'{before}' and '{found.text}' in one expression need parentheses"
            hint = "Put the part that is computed first in parentheses."
            return Diagnostic("NoParse", span_of(list(found.tokens)), message, hint)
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

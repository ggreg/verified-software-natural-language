"""Values of defined quantities (SPEC.md section 8, issues #79 to #81).

Every value is exact. An expression that needs an input which the document does not state has no
value: its `Gap` names each missing input. A value that needs more than what the document states
names its assumptions. Nothing is guessed.

An attribute of a request, or of a class of requests, has one value for each class of a workload.
So has an expression with it, until a mean over the requests makes one value of them.
"""

from __future__ import annotations

from dataclasses import dataclass

from vse.formula import Formula, Reference, combine, evaluate
from vse.model import ABOVE, Definition, Expression, Model, Scope, Total
from vse.modules import CLASS, REQUEST, WORKLOAD, Entry, Vocabulary
from vse.units import Quantity, Registry
from vse.values import Operand, Value, canonical

# In bits. A short chain of definitions can square a number without end, and Python refuses to
# print a number of more than 4300 digits, which is about 14,280 bits.
LARGEST = 14_000

# Blocks whose values hold only under the condition that the block describes.
CONDITIONAL = ("scenario", "regression")

PROBABILITY = ("performance", "probability")
# Populations of requests with known classes, by their qualifiers, and what that assumes. The
# probability of a class is its share of the offered requests.
POPULATIONS: dict[tuple[tuple[str, str, str], ...], str | None] = {
    (): None,
    (("performance", "verb", "offer"),): None,
    (("systems", "verb", "admit"),): "Admission does not change the shares of the request classes.",
}


@dataclass(frozen=True)
class Missing:
    """An input that an expression needs and the document does not give."""

    kind: str  # "attribute", "condition", "owner", "measure" or "population"
    name: str
    owner: str | None = None

    def __str__(self) -> str:
        if self.kind == "owner":
            return f"the expression does not say whose '{self.name}' it means"
        if self.kind == "attribute":
            return f"nothing states '{self.name}' of {self.owner}"
        if self.kind == "condition":
            return f"'{self.name}' of {self.owner} is stated only under a condition"
        if self.kind == "measure":
            of = f" of {self.owner}" if self.owner is not None else ""
            return f"'{self.name}'{of} is a measure, and no value is assumed for it"
        of = f" of {self.owner}" if self.owner is not None else ""
        return f"the members of the population '{self.name}'{of} are not known"


@dataclass(frozen=True)
class Gap:
    """Why an expression has no value."""

    missing: tuple[Missing, ...] = ()
    undefined: tuple[str, ...] = ()  # what is wrong with a value that has all its inputs

    def __or__(self, other: Gap) -> Gap:
        return Gap(
            tuple(dict.fromkeys(self.missing + other.missing)),
            tuple(dict.fromkeys(self.undefined + other.undefined)),
        )


@dataclass(frozen=True)
class ByClass:
    """A value for a request of each class, by the ID of the class."""

    values: tuple[tuple[str, Quantity], ...]

    def __str__(self) -> str:
        return ", ".join(f"{value} for {ident}" for ident, value in self.values)


Result = Quantity | ByClass | Gap


@dataclass(frozen=True)
class Derived:
    value: Result
    assumptions: tuple[str, ...] = ()  # what must hold beside what the document states


@dataclass(frozen=True)
class Place:
    """Where an expression stands: in which file, and under which workload and class."""

    prefix: str
    workload: str | None
    request_class: str | None = None


def derive(model: Model, vocabulary: Vocabulary) -> dict[str, Derived]:
    """The value of each definition of a model, or why it has none, by the ID of the definition.

    The IDs of a specification begin with `specification/` in the results of its profile.
    """
    return Evaluator(model, vocabulary).run()


class Evaluator:
    def __init__(self, model: Model, vocabulary: Vocabulary) -> None:
        self.vocabulary = vocabulary
        self.types: dict[str, str] = {}  # of each entity
        self.fitting: dict[tuple[str, str, str], list[str]] = {}  # see `owners`
        self.blocks: dict[str, tuple[str | None, Scope | None]] = {}  # parent, scope
        self.scopes: dict[str, Scope | None] = {ABOVE: None, "": None}  # of the unnamed block
        self.classes: dict[str, list[str]] = {}  # of each workload
        self.used: dict[str, None] = {}  # the assumptions of the definition at hand
        self.assumptions: dict[str, tuple[str, ...]] = {}
        self.computed: dict[tuple[str, str, str, str], Result] = {}  # by formula
        self.definitions: dict[str, Definition] = {}
        self.stated: dict[tuple[str, str, str], Value] = {}  # owner, module, attribute
        self.conditional: set[tuple[str, str, str]] = set()
        self.results: dict[str, Result] = {}
        for part, prefix in ((model.specification, ABOVE), (model, "")):
            if part is None:
                continue
            for definition in part.definitions:
                self.definitions[prefix + definition.id] = definition
            under: dict[str | None, bool] = {None: any(s.block is None for s in part.scopes)}
            scopes = {scope.id: scope for scope in part.scopes}
            self.scopes[prefix] = next((s for s in part.scopes if s.block is None), None)
            for entity in part.entities:  # a block comes before the blocks inside it
                self.types[prefix + entity.id] = entity.type
                parent = prefix + entity.parent if entity.parent is not None else None
                scope = scopes[entity.scope] if entity.scope is not None else None
                self.blocks[prefix + entity.id] = (parent, scope)
                if vocabulary.is_kind(entity.type, *WORKLOAD):
                    self.classes[prefix + entity.id] = []
                elif vocabulary.is_kind(entity.type, *CLASS):
                    above = self.enclosing(parent, WORKLOAD)
                    if above is not None:
                        self.classes[above].append(prefix + entity.id)
                under[entity.id] = (
                    under[entity.parent] or entity.scope is not None or entity.type in CONDITIONAL
                )
            for ident, known in part.values():
                key = (prefix + known.owner, known.module, known.name)
                self.stated[key] = known.value
                if under.get(ident.rpartition("/")[0] or None, False):
                    self.conditional.add(key)

    def enclosing(self, block: str | None, kind: tuple[str, str]) -> str | None:
        """The nearest block of a kind, the block itself included."""
        while block is not None and not self.vocabulary.is_kind(self.types[block], *kind):
            block = self.blocks[block][0]
        return block

    def place(self, ident: str) -> Place:
        """The workload around a definition, or in its scope, or else the only one there is."""
        prefix = self.prefix(ident)
        block = ident.rpartition("/")[0]
        inside = block if block in self.types else None
        workload = self.enclosing(inside, WORKLOAD)
        if workload is not None:
            return Place(prefix, workload, self.enclosing(inside, CLASS))
        scope = self.blocks[inside][1] if inside is not None else self.scopes[prefix]
        if scope is not None:
            own = scope.request_class
            own = self.reference(prefix, own) if own is not None else None
            return Place(prefix, self.reference(prefix, scope.workload), own)
        visible = [i for i in self.classes if i.startswith(prefix)]
        return Place(prefix, visible[0] if len(visible) == 1 else None)

    def run(self) -> dict[str, Derived]:
        for wanted in self.definitions:
            pending = [wanted]
            while pending:  # not recursive, because a chain of definitions can be long
                ident = pending[-1]
                if ident in self.results:
                    pending.pop()
                    continue
                needs = [i for i in self.needs(ident) if i not in self.results]
                if needs:  # definitions have no cycles, or there is no model
                    pending += needs
                    continue
                pending.pop()
                self.used = {}
                self.results[ident] = self.definition(ident)
                known = not isinstance(self.results[ident], Gap)
                self.assumptions[ident] = tuple(self.used) if known else ()
        return {i: Derived(self.results[i], self.assumptions[i]) for i in self.definitions}

    def needs(self, ident: str) -> list[str]:
        prefix = self.prefix(ident)
        found = (self.reference(prefix, i) for i in self.definitions[ident].depends_on)
        return [i for i in found if i in self.definitions]

    @staticmethod
    def prefix(ident: str) -> str:
        return ABOVE if ident.startswith(ABOVE) else ""

    @staticmethod
    def reference(prefix: str, ident: str) -> str:
        """An ID as the profile writes it. One inside the specification has no prefix there."""
        return ident if ident.startswith(ABOVE) else prefix + ident

    def definition(self, ident: str) -> Result:
        return self.expression(self.definitions[ident].expression, self.place(ident))

    def expression(self, part: Expression, at: Place) -> Result:
        if isinstance(part, Value):
            assert part.quantity is not None  # a symbol is no operand
            return part.quantity
        if isinstance(part, Operand):
            return self.operand(part, at)
        if isinstance(part, Total):
            return self.total(part, at)
        return self.apply(part.operator, [self.expression(p, at) for p in part.operands])

    def total(self, part: Total, at: Place) -> Result:
        words = [*(q[2] for q in part.over.qualifiers), part.over.type[1]]
        of = self.reference(at.prefix, part.over.name) if part.over.name is not None else None
        gap = Gap((Missing("population", " ".join(words), of),))
        inner = self.expression(part.operand, at)
        members = self.members(of, at)
        known = part.over.type == REQUEST and part.over.qualifiers in POPULATIONS
        # A sum needs the number of requests, which no document states.
        if part.function != "mean" or members is None or not known:
            return gap | inner if isinstance(inner, Gap) else gap
        if not isinstance(inner, ByClass):
            return inner  # the same for every request, so its mean is the value itself
        values = dict(inner.values)
        if not members or any(ident not in values for ident in members):
            return gap
        if len(members) == 1:
            return values[members[0]]
        entry = self.vocabulary.resolve(*PROBABILITY, "attribute")
        shares = [self.attribute(entry, ident) for ident in members]
        gaps = [share for share in shares if isinstance(share, Gap)]
        if gaps:
            return self.apply("plus", [*gaps])
        assumed = POPULATIONS[part.over.qualifiers]
        if assumed is not None:
            self.used[assumed] = None
        units = [canonical(values[ident]) for ident in members]
        total = sum(s.base * v.value for s, v in zip(shares, units, strict=True))
        return bounded(Quantity(total, units[0].unit, units[0].nature))

    def members(self, name: str | None, at: Place) -> list[str] | None:
        """The classes of the requests in a population. None when they are not known."""
        if name is None:
            if at.request_class is not None:
                return [at.request_class]
            name = at.workload
        if name in self.classes:
            return self.classes[name]
        if name is not None and self.vocabulary.is_kind(self.types[name], *CLASS):
            return [name]
        return None

    def operand(self, part: Operand, at: Place) -> Result:
        if part.kind == "definition":
            assert part.target is not None
            target = self.reference(at.prefix, part.target)
            self.used.update(dict.fromkeys(self.assumptions[target]))
            found = self.results[target]
            if isinstance(found, ByClass) and at.request_class is not None:
                own = tuple(v for v in found.values if v[0] == at.request_class)
                return ByClass(own) if own else found
            return found
        assert part.module is not None
        entry = self.vocabulary.resolve(part.module, part.name, part.kind)
        owner = self.reference(at.prefix, part.owner) if part.owner is not None else None
        if part.kind == "measure":
            return self.measure(entry, owner, at)
        if owner is not None:
            return self.attribute(entry, owner)
        types = {(t.module, t.id) for t in self.vocabulary.owner_types(entry)}
        if REQUEST in types or self.vocabulary.describes_class(entry):
            return self.by_class(entry, at)
        fitting = self.fits(entry, at.prefix)
        if at.workload in fitting and all(ident in self.classes for ident in fitting):
            fitting = [at.workload]
        if len(fitting) != 1:
            return Gap((Missing("owner", part.name),))
        return self.attribute(entry, fitting[0])

    def measure(self, entry: Entry, owner: str | None, at: Place) -> Result:
        """A measure has a value only by a formula, which says what it assumes."""
        found = None
        if at.workload is not None and owner in (None, at.workload):
            found = self.by_formula(entry, at.workload)
        if found is None:
            return Gap((Missing("measure", entry.id, owner),))
        self.used[entry.fields["assumes"]] = None
        return found

    def by_class(self, entry: Entry, at: Place) -> Result:
        members = self.members(None, at)
        if not members:
            return Gap((Missing("owner", entry.id),))
        found = [(ident, self.attribute(entry, ident)) for ident in members]
        gaps = [value for _, value in found if isinstance(value, Gap)]
        return self.apply("plus", [*gaps]) if gaps else ByClass(tuple(found))

    def fits(self, entry: Entry, prefix: str) -> list[str]:
        """The entities that can have an attribute.

        An expression of a specification does not see the entities of its profile.
        """
        key = (prefix, entry.module, entry.id)
        if key not in self.fitting:
            nouns, accepts = self.vocabulary.nouns, self.vocabulary.accepts
            kinds = set(self.types.values())
            kinds = {k for k in kinds if any(accepts(entry, "of", n) for n in nouns(k))}
            self.fitting[key] = [
                i for i, k in self.types.items() if k in kinds and i.startswith(prefix)
            ]
        return self.fitting[key]

    def attribute(self, entry: Entry, owner: str) -> Result:
        """The value that the document states, or else what the formula of the attribute gives."""
        key = (owner, entry.module, entry.id)
        if key in self.conditional:
            return Gap((Missing("condition", entry.id, owner),))
        value = self.stated.get(key)
        if value is not None and value.quantity is not None:
            return value.quantity
        if value is not None and value.symbol is not None:
            stands_for = self.vocabulary.symbol_quantity(entry, value.symbol)
            if stands_for is not None:
                return stands_for
        return self.by_formula(entry, owner) or Gap((Missing("attribute", entry.id, owner),))

    def holds_under_condition(self, owner: str, entry: Entry) -> bool:
        return (owner, entry.module, entry.id) in self.conditional

    def by_formula(self, entry: Entry, owner: str) -> Result | None:
        """What the formula of a term gives for an owner, whatever the document states."""
        formula = self.vocabulary.formula(entry)
        if formula is None:
            return None
        key = (owner, entry.module, entry.kind, entry.id)
        if key not in self.computed:
            found = self.formula(formula, entry, owner)
            if isinstance(found, Quantity):  # in the unit that the attribute has
                found = canonical(Registry().narrow(found, self.vocabulary.value_unit(entry)))
            self.computed[key] = found
        return self.computed[key]

    def formula(self, formula: Formula, entry: Entry, owner: str) -> Result:
        def operand(part: Quantity | Reference) -> Result:
            if isinstance(part, Quantity):
                return part
            used = self.vocabulary.resolve(entry.module, part.name, "attribute")
            return self.attribute(used, owner)

        return evaluate(formula, operand, lambda operator, *sides: self.apply(operator, [*sides]))

    @staticmethod
    def apply(operator: str, operands: list[Result]) -> Result:
        """An operator between values, from left to right. The units have been checked."""
        classes = [tuple(i for i, _ in o.values) for o in operands if isinstance(o, ByClass)]
        if classes and not any(isinstance(o, Gap) for o in operands):
            if len(set(classes)) > 1:
                return Gap(undefined=("a combination of values for different request classes",))
            found = []
            for at, ident in enumerate(classes[0]):
                sides = [o.values[at][1] if isinstance(o, ByClass) else o for o in operands]
                found.append((ident, Evaluator.apply(operator, sides)))
            gaps = [value for _, value in found if isinstance(value, Gap)]
            return Evaluator.apply("plus", gaps) if gaps else ByClass(tuple(found))
        gap = Gap()
        for operand in operands:
            if isinstance(operand, Gap):
                gap |= operand
        if operator == "divided by" and any(
            isinstance(o, Quantity) and o.value == 0 for o in operands[1:]
        ):
            gap |= Gap(undefined=("a division by zero",))
        if gap != Gap():
            return gap
        total = operands[0]
        assert isinstance(total, Quantity)
        for operand in operands[1:]:
            assert isinstance(operand, Quantity)
            total = combine(operator, total, operand)
            limited = bounded(total)
            if isinstance(limited, Gap):
                return limited
        return total


def bounded(quantity: Quantity) -> Quantity | Gap:
    size = max(quantity.value.numerator.bit_length(), quantity.value.denominator.bit_length())
    if size > LARGEST:
        return Gap(undefined=("a number that is too long to compute",))
    return quantity

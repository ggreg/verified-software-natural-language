"""Values of defined quantities (SPEC.md section 8, issue #79).

Every value is exact. An expression that needs an input which the document does not state has no
value: its `Gap` names each missing input. Nothing is guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

from vse.formula import Formula, Reference, combine, evaluate
from vse.model import ABOVE, Definition, Expression, Model, Operation, Total
from vse.modules import Entry, Vocabulary
from vse.units import Quantity, Registry
from vse.values import Operand, Value, canonical

# In bits. A short chain of definitions can square a number without end, and Python refuses to
# print a number of more than 4300 digits, which is about 14,280 bits.
LARGEST = 14_000

# Blocks whose values hold only under the condition that the block describes.
CONDITIONAL = ("scenario", "regression")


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


Result = Quantity | Gap


def derive(model: Model, vocabulary: Vocabulary) -> dict[str, Result]:
    """The value of each definition of a model, or why it has none, by the ID of the definition.

    The IDs of a specification begin with `specification/` in the results of its profile.
    """
    return Evaluator(model, vocabulary).run()


class Evaluator:
    def __init__(self, model: Model, vocabulary: Vocabulary) -> None:
        self.vocabulary = vocabulary
        self.types: dict[str, str] = {}  # of each entity
        self.owners: dict[tuple[str, str, str], str | None] = {}  # see `only_owner`
        self.computed: dict[tuple[str, str, str], Result] = {}  # by formula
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
            for entity in part.entities:  # a block comes before the blocks inside it
                self.types[prefix + entity.id] = entity.type
                under[entity.id] = (
                    under[entity.parent] or entity.scope is not None or entity.type in CONDITIONAL
                )
            for ident, known in part.values():
                key = (prefix + known.owner, known.module, known.name)
                self.stated[key] = known.value
                if under.get(ident.rpartition("/")[0] or None, False):
                    self.conditional.add(key)

    def run(self) -> dict[str, Result]:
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
                self.results[ident] = self.definition(ident)
        return {ident: self.results[ident] for ident in self.definitions}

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
        return self.expression(self.definitions[ident].expression, self.prefix(ident))

    def expression(self, part: Expression, prefix: str) -> Result:
        if isinstance(part, Value):
            assert part.quantity is not None  # a symbol is no operand
            return part.quantity
        if isinstance(part, Operand):
            return self.operand(part, prefix)
        if isinstance(part, Total):
            words = [*(q[2] for q in part.over.qualifiers), part.over.type[1]]
            of = self.reference(prefix, part.over.name) if part.over.name is not None else None
            gap = Gap((Missing("population", " ".join(words), of),))
            inner = self.expression(part.operand, prefix)
            return gap | inner if isinstance(inner, Gap) else gap
        return self.operation(part, prefix)

    def operand(self, part: Operand, prefix: str) -> Result:
        if part.kind == "definition":
            assert part.target is not None
            return self.results[self.reference(prefix, part.target)]
        owner = self.reference(prefix, part.owner) if part.owner is not None else None
        if part.kind == "measure":
            return Gap((Missing("measure", part.name, owner),))
        assert part.module is not None
        entry = self.vocabulary.resolve(part.module, part.name, "attribute")
        if owner is None:
            owner = self.only_owner(entry, prefix)
        if owner is None:
            return Gap((Missing("owner", part.name),))
        return self.attribute(entry, owner)

    def only_owner(self, entry: Entry, prefix: str) -> str | None:
        """The one entity that can have the attribute. With several there is no answer.

        An expression of a specification does not see the entities of its profile.
        """
        key = (prefix, entry.module, entry.id)
        if key not in self.owners:
            nouns, accepts = self.vocabulary.nouns, self.vocabulary.accepts
            kinds = set(self.types.values())
            kinds = {k for k in kinds if any(accepts(entry, "of", n) for n in nouns(k))}
            fitting = [i for i, k in self.types.items() if k in kinds and i.startswith(prefix)]
            self.owners[key] = fitting[0] if len(fitting) == 1 else None
        return self.owners[key]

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
        """What the formula of an attribute gives for an owner, whatever the document states."""
        formula = self.vocabulary.formula(entry)
        if formula is None:
            return None
        key = (owner, entry.module, entry.id)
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

    def operation(self, part: Operation, prefix: str) -> Result:
        return self.apply(part.operator, [self.expression(p, prefix) for p in part.operands])

    @staticmethod
    def apply(operator: str, operands: list[Result]) -> Result:
        """An operator between values, from left to right. The units have been checked."""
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
            if max(total.value.numerator.bit_length(), total.value.denominator.bit_length()) > (
                LARGEST
            ):
                return Gap(undefined=("a number that is too long to compute",))
        return total

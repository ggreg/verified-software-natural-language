"""Limits of requirements against derived values (SPEC.md sections 8 and 12, issue #84).

A requirement is judged only when its quantity and its limit have a value for the workload and the
class that it holds for. Any other requirement has no result, and says why. A result is analytical:
`Pass` is no evidence of what was measured.
"""

from __future__ import annotations

from dataclasses import dataclass

from vse.derive import (
    CONDITIONAL,
    ByClass,
    Derivation,
    Derived,
    Evaluator,
    Gap,
    Missing,
    Place,
    Result,
)
from vse.model import ABOVE, Expression, Model, Operation, Requirement, Total
from vse.modules import CLASS, WORKLOAD, Vocabulary
from vse.thresholds import Attainment, Threshold
from vse.values import Operand, Value

PASS, FAIL = "Pass", "Fail"

MEETS = {
    "at most": lambda value, limit: value <= limit,
    "at least": lambda value, limit: value >= limit,
    "below": lambda value, limit: value < limit,
    "above": lambda value, limit: value > limit,
    "exactly": lambda value, limit: value == limit,
}


@dataclass(frozen=True)
class Judged:
    """A requirement with its result, or with the reasons why it has none."""

    requirement: Requirement
    outcome: str | None  # None when nothing is derived
    gap: Gap = Gap()
    value: Derived | None = None  # of the quantity
    limit: Derived | None = None
    failing: tuple[str, ...] = ()  # the classes that break the limit, when it differs by class

    @property
    def assumptions(self) -> tuple[str, ...]:
        sides = [side.assumptions for side in (self.value, self.limit) if side is not None]
        return tuple(dict.fromkeys(a for side in sides for a in side))


@dataclass(frozen=True)
class Report:
    """The derived values of a model, and its requirements by ID."""

    values: Derivation
    judged: dict[str, Judged]

    def findings(self) -> dict[str, Judged]:
        """What the document itself breaks. A profile does not repeat its specification."""
        return {
            ident: judged
            for ident, judged in self.judged.items()
            if judged.outcome == FAIL and not ident.startswith(ABOVE)
        }


def comparable(node: Requirement) -> bool:
    """Whether a requirement limits a quantity that can have a derived value."""
    return isinstance(node.predicate, Threshold) and node.predicate.aggregate is None


def judge(model: Model, vocabulary: Vocabulary) -> Report:
    evaluator = Evaluator(model, vocabulary)
    derived = evaluator.run()
    judge = _Judge(evaluator, model)
    judged = {}
    for part, prefix in ((model.specification, ABOVE), (model, "")):
        for requirement in part.requirements if part is not None else ():
            judged[prefix + requirement.id] = judge.requirement(requirement, prefix)
    # The inputs are read last, because a limit can add one.
    return Report(Derivation(derived, evaluator.definitions, evaluator.inputs), judged)


class _Judge:
    def __init__(self, evaluator: Evaluator, model: Model) -> None:
        self.evaluator = evaluator
        self.scopes = {
            prefix + scope.id: scope
            for part, prefix in ((model.specification, ABOVE), (model, ""))
            for scope in (part.scopes if part is not None else ())
        }
        self.vocabulary = evaluator.vocabulary

    def requirement(self, node: Requirement, prefix: str) -> Judged:
        rule = node.predicate
        if isinstance(rule, Attainment):
            return Judged(node, None, Gap((Missing("share", "requests"),)))
        if not isinstance(rule, Threshold):
            return Judged(node, None, Gap((Missing("limit", "quantity"),)))
        if rule.aggregate is not None:
            return Judged(node, None, Gap((Missing("statistic", rule.aggregate[1]),)))
        at = self.place(node, prefix)
        if isinstance(at, Gap):
            return Judged(node, None, at)
        value, limit = self.side(rule.quantity, at), self.side(rule.bound, at)
        gaps = [side.value for side in (value, limit) if isinstance(side.value, Gap)]
        if gaps:
            both = gaps[0] | gaps[-1]
            return Judged(node, None, both, value, limit)
        return self.compare(node, rule.comparison, value, limit)

    @staticmethod
    def compare(node: Requirement, comparison: str, value: Derived, limit: Derived) -> Judged:
        meets = MEETS[comparison]
        sides = [s.value for s in (value, limit)]
        classes = [tuple(i for i, _ in s.values) for s in sides if isinstance(s, ByClass)]
        if not classes:
            outcome = PASS if meets(sides[0].base, sides[1].base) else FAIL
            return Judged(node, outcome, Gap(), value, limit)
        if len(set(classes)) > 1:
            gap = Gap(undefined=("a comparison of values for different request classes",))
            return Judged(node, None, gap, value, limit)
        # The limit holds for every request, so for each class.
        left, right = (
            dict(s.values) if isinstance(s, ByClass) else dict.fromkeys(classes[0], s)
            for s in sides
        )
        failing = tuple(i for i in classes[0] if not meets(left[i].base, right[i].base))
        return Judged(node, FAIL if failing else PASS, Gap(), value, limit, failing)

    # Where a requirement holds --------------------------------------------------------------

    def place(self, node: Requirement, prefix: str) -> Place | Gap:
        """The workload and the class of a requirement. None is known under a condition."""
        evaluator = self.evaluator
        block = self.block(prefix + node.id)
        condition = self.condition(block)
        if condition is not None:
            return Gap((Missing("requirement", condition),))
        if node.under is not None:
            workload, own = node.under.workload, node.under.request_class
            own = evaluator.reference(prefix, own) if own is not None else None
            at = Place(prefix, evaluator.reference(prefix, workload), own)
        else:
            assert node.scope is not None  # a threshold without a workload is Incomplete
            at = evaluator.under(self.scopes[prefix + node.scope], prefix)
        if at.workload not in evaluator.classes:  # a scenario
            return Gap((Missing("requirement", at.workload),))
        return Place(prefix, at.workload, at.request_class, self.in_part(block))

    def block(self, ident: str) -> str | None:
        """The nearest block with a name around a sentence."""
        while ident and ident not in self.evaluator.types:  # `On` and `Repeat` have no name
            ident = ident.rpartition("/")[0]
        return ident or None

    def condition(self, block: str | None) -> str | None:
        """The nearest block around, itself included, whose content holds under a condition."""
        while block is not None:
            if self.evaluator.types[block] in CONDITIONAL:
                return block
            block = self.evaluator.blocks[block][0]
        return None

    def in_part(self, block: str | None) -> bool:
        """Whether a sentence stands in a block for a part of the system, such as a pool."""
        while block is not None:
            kind = self.evaluator.types[block]
            if any(self.vocabulary.is_kind(kind, *k) for k in (WORKLOAD, CLASS)):
                return False
            if self.evaluator.is_part(block):
                return True
            block = self.evaluator.blocks[block][0]
        return False

    # Values ---------------------------------------------------------------------------------

    def side(self, part: Value | Operand, at: Place) -> Derived:
        """The quantity or the limit, for the workload and the class of the requirement."""
        if isinstance(part, Value):
            assert part.quantity is not None  # a symbol is no limit
            return Derived(part.quantity)
        evaluator = self.evaluator
        evaluator.used, evaluator.trace = {}, {}
        found: Result = evaluator.operand(part, at)
        if part.kind == "definition" and not isinstance(found, Gap):
            found = self.elsewhere(evaluator.reference(at.prefix, part.target), at) or found
        if isinstance(found, ByClass) and at.request_class is not None:
            own = [value for ident, value in found.values if ident == at.request_class]
            found = own[0] if own else Gap((Missing("class", "value", at.request_class),))
        assumptions = () if isinstance(found, Gap) else tuple(evaluator.used)
        return Derived(found, assumptions, tuple(evaluator.trace))

    def elsewhere(self, target: str, at: Place) -> Gap | None:
        """Why the value of a definition is not one for this workload and class.

        A definition is computed where it stands. What it uses may stand somewhere else again.
        """
        evaluator = self.evaluator
        missing: dict[Missing, None] = {}
        pending, seen = [target], {target}
        while pending:
            ident = pending.pop()
            definition = evaluator.definitions[ident]
            prefix = evaluator.prefix(ident)
            place = evaluator.place(ident)
            condition = self.condition(self.block(ident))
            if condition is not None:
                missing[Missing("under", definition.term, condition)] = None
            elif place.workload is not None and place.workload != at.workload:
                missing[Missing("under", definition.term, place.workload)] = None
            elif place.request_class is not None and place.request_class != at.request_class:
                missing[Missing("under", definition.term, place.request_class)] = None
            elif at.request_class is not None and self.about_all(
                definition.expression, prefix, at.request_class
            ):
                missing[Missing("whole", definition.term, at.request_class)] = None
            for below in evaluator.traces[ident]:
                if below in evaluator.definitions and below not in seen:
                    seen.add(below)
                    pending.append(below)
        return Gap(tuple(missing)) if missing else None

    def about_all(self, part: Expression, prefix: str, own: str) -> bool:
        """Whether an expression has a mean or a measure, which is about more than one class."""
        pending = [part]
        while pending:
            part = pending.pop()
            if isinstance(part, Total):
                name = part.over.name
                if name is None or self.evaluator.reference(prefix, name) != own:
                    return True
                pending.append(part.operand)
            elif isinstance(part, Operation):
                pending += part.operands
            elif isinstance(part, Operand) and part.kind == "measure":
                return True
        return False

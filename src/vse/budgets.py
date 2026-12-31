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
from vse.thresholds import Attainment, Effect, Growth, Threshold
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
        if isinstance(rule, Effect | Growth):
            return Judged(node, None, Gap((Missing("change", "effect"),)))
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
        block = evaluator.block(prefix + node.id)
        condition = self.condition(block)
        if condition is not None:
            return Gap((Missing("requirement", condition),))
        scope = node.under
        if scope is None:
            assert node.scope is not None  # a threshold without a workload is Incomplete
            scope = self.scopes[prefix + node.scope]
        at = evaluator.under(scope, prefix)
        if at.workload not in evaluator.classes:  # a scenario
            return Gap((Missing("requirement", at.workload),))
        return Place(prefix, at.workload, at.request_class, evaluator.in_part(block))

    def condition(self, block: str | None) -> str | None:
        """The nearest block around, itself included, whose content holds under a condition."""
        while block is not None:
            if self.evaluator.types[block] in CONDITIONAL:
                return block
            block = self.evaluator.blocks[block][0]
        return None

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
            place = evaluator.place(ident)
            condition = self.condition(evaluator.block(ident))
            if condition is not None:
                missing[Missing("under", definition.term, condition)] = None
            elif place.workload is not None and place.workload != at.workload:
                missing[Missing("under", definition.term, place.workload)] = None
            elif place.request_class is not None and place.request_class != at.request_class:
                missing[Missing("under", definition.term, place.request_class)] = None
            elif (why := self.outside(definition.expression, place, at)) == "whole":
                missing[Missing("whole", definition.term, at.request_class)] = None
            elif why is not None:
                missing[Missing("outside", definition.term, at.request_class or at.workload)] = None
            for below in evaluator.traces[ident]:
                if below in evaluator.definitions and below not in seen:
                    seen.add(below)
                    pending.append(below)
        return Gap(tuple(missing)) if missing else None

    def outside(self, part: Expression, place: Place, at: Place) -> str | None:
        """Why an expression is about other requests than those of a requirement.

        "under" when it names a class or a workload outside the scope, as in `input length of "A"`
        for a requirement about B. "whole" when it is about the requests of all classes and the
        requirement is about one.
        """
        evaluator = self.evaluator
        scope = at.request_class or at.workload
        pending = [(part, place.request_class)]
        while pending:
            part, own = pending.pop()
            if isinstance(part, Operation):
                pending += [(p, own) for p in part.operands]
                continue
            if isinstance(part, Value):
                continue
            name = part.over.name if isinstance(part, Total) else part.owner
            name = evaluator.reference(place.prefix, name) if name is not None else None
            scoped = name is not None and any(
                self.vocabulary.is_kind(evaluator.types[name], *k) for k in (WORKLOAD, CLASS)
            )
            if scoped and name != scope and not name.startswith(f"{scope}/"):
                return "under"
            if isinstance(part, Total):
                own = name if scoped else own
                if at.request_class is not None and own is None:
                    return "whole"
                pending.append((part.operand, own))
            elif at.request_class is not None and self.about_all(part):
                return "whole"
        return None

    def about_all(self, part: Operand) -> bool:
        """A measure, or an attribute that a workload has and its classes do not: arrival rate."""
        if part.kind != "attribute":
            return part.kind == "measure"
        entry = self.vocabulary.resolve(part.module, part.name, part.kind)

        def fits(kind: tuple[str, str]) -> bool:
            noun = self.vocabulary.resolve(*kind, "type")
            return self.vocabulary.accepts(entry, "of", noun)

        if part.owner is not None or not fits(WORKLOAD):
            return False
        return not (self.vocabulary.describes_class(entry) or fits(CLASS))

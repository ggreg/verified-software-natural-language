"""Thresholds and attainment: the meaning of forms S3 and S4 (SPEC.md 6.3 and 6.4).

Both need a workload, a population and a measure. A missing one is `Incomplete`, because the
sentence cannot be evaluated without it. Limits are compared by dimension.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from vse import grammar
from vse.definitions import Definitions, a, misdescribed, unit_name
from vse.modules import Entry, Vocabulary
from vse.names import Declaration
from vse.relations import Population, Problem, population
from vse.units import PERCENT, Unit, UnitError
from vse.values import Operand, Value, canonical


@dataclass(frozen=True)
class Under:
    """The workload or scenario, and perhaps one of its classes, that a sentence holds for."""

    request_class: str | None
    workload: str


@dataclass(frozen=True)
class Threshold:
    """S3. Without `over`, the population is that of the workload or class."""

    aggregate: tuple[str, str] | None
    quantity: Operand
    over: Population | None
    comparison: str
    bound: Value | Operand


@dataclass(frozen=True)
class Outcome:
    verb: tuple[str, str]
    successfully: bool


@dataclass(frozen=True)
class Limit:
    measure: tuple[str, str]
    comparison: str
    bound: Value


@dataclass(frozen=True)
class Attainment:
    """S4: at least this share of the population meets every criterion together."""

    share: Value
    of: Population
    criteria: tuple[Outcome | Limit, ...]


@dataclass(frozen=True)
class Place:
    """What the block of a sentence says about it."""

    under: Under | None  # its scope
    entity: Declaration | None  # what it declares, for `its`


class Stop(Exception):
    """The sentence uses something that has a diagnostic of its own."""


class Reader:
    """Reads one sentence. Raises Problem or Stop."""

    def __init__(
        self,
        vocabulary: Vocabulary,
        terms: Definitions,
        ident: Callable[[Declaration], str],
        under: Callable[[grammar.Ref], Under],
        operand: Callable[[grammar.Named, dict[str, None]], Operand],
        place: Place,
    ) -> None:
        self.vocabulary = vocabulary
        self.terms = terms
        self.ident = ident
        self.under = under
        self.operand = operand
        self.place = place
        self.needs: dict[str, None] = {}

    def read(
        self, tree: grammar.ThresholdSentence | grammar.AttainmentSentence
    ) -> tuple[Under | None, Threshold | Attainment]:
        """The scope that the sentence states itself, and what it says."""
        own = self._scope(tree)
        holds = own or self.place.under
        if holds is None:
            message = "nothing says under which workload this holds"
            hint = "Write `Applies to` and the workload in this block, or begin with `Under`."
            raise Problem("Incomplete", tree.tokens, message, hint)
        if isinstance(tree, grammar.ThresholdSentence):
            return own, self._threshold(tree, holds)
        return own, self._attainment(tree, holds)

    def _scope(self, tree: grammar.ThresholdSentence | grammar.AttainmentSentence) -> Under | None:
        if tree.under is None:
            return None
        own, around = self.under(tree.under), self.place.under
        if around is not None and (
            own.workload != around.workload or around.request_class not in (None, own.request_class)
        ):
            message = f"{tree.under} is outside the scope of this block"
            raise Problem("Conflict", tree.under.tokens, message, "Use a block of its own.")
        for part in (own.request_class, own.workload):
            if part is not None:
                self.needs[part] = None
        return own

    # S3 --------------------------------------------------------------------------------

    def _threshold(self, tree: grammar.ThresholdSentence, holds: Under) -> Threshold:
        measure = tree.measure
        named, entry = measure.quantity, measure.quantity.entry
        unit = self._unit(named)
        if measure.over is not None:
            over = self._population(measure.over, holds)
            if entry is not None and not self.vocabulary.accepts(entry, "of", measure.over.type):
                raise self._not_of(entry, measure.over)
        else:
            over = None
        if entry is None and measure.aggregate is not None and over is None:
            message = f"nothing says over what the {measure.aggregate.id} is taken"
            raise Problem("Incomplete", measure.tokens, message, "Write `over` and the members.")
        if entry is not None and (measure.aggregate is None) == self._per_member(entry):
            kinds = " or ".join(entry.fields["of"])
            if measure.aggregate is None:
                message = f"'{entry.id}' has a value for each {kinds}, so this needs a statistic"
                hint = f"Write a percentile such as {entry.id} p99, or `At least ... percent of`."
                raise Problem("Incomplete", measure.tokens, message, hint)
            message = f"'{entry.id}' has one value, so it has no {measure.aggregate.id}"
            raise Problem("TypeError", measure.tokens, message)
        quantity = self.operand(named, self.needs)
        aggregate = measure.aggregate and (measure.aggregate.module, measure.aggregate.id)
        bound = self._bound(tree, unit)
        return Threshold(aggregate, quantity, over, tree.comparison, bound)

    def _per_member(self, entry: Entry) -> bool:
        """Whether the measure has a value for each member of a population.

        A measure of any entity, such as goodput, or of a resource has one value for a run.
        """
        kinds = [self.vocabulary.resolve(entry.module, i, "type") for i in entry.fields["of"]]
        members = [self.vocabulary.resolve("core", i, "type") for i in ("request", "operation")]
        return any(
            m == k or m in self.vocabulary.ancestors(k)
            for k in kinds
            if k.id != "entity"
            for m in members
        )

    def _unit(self, named: grammar.Named) -> Unit:
        """The unit of a measure, an attribute or a defined term."""
        if named.entry is None:
            draft = self._quietly(lambda: self.terms.find(named))
            return self._quietly(lambda: draft.unit)
        return self._quietly(lambda: self.terms.entry_unit(named, named.entry))

    @staticmethod
    def _quietly(find: Callable):
        """None means that a diagnostic was reported already."""
        found = find()
        if found is None:
            raise Stop
        return found

    def _bound(self, tree: grammar.ThresholdSentence, unit: Unit) -> Value | Operand:
        bound = tree.bound
        if isinstance(bound, grammar.Amount):
            return self._amount(str(tree.measure), bound, unit)
        if isinstance(bound, grammar.Its):
            owner = tree.measure.quantity.owner
            declared = owner.declaration if owner is not None else self.place.entity
            if declared is None:
                message = "nothing says what 'its' means"
                hint = f"Write {bound.attribute.id} of and the name."
                raise Problem("Incomplete", bound.tokens[:1], message, hint)
            words = tuple(bound.attribute.id.split(" "))
            ref = grammar.Ref(bound.tokens, declared)
            bound = grammar.Named(bound.tokens, words, bound.attribute, ref)
        given = self._unit(bound)
        if self.terms.common(unit, given) is None:
            message = f"a limit in {unit_name(unit)} cannot be '{bound.entry.id}', "
            raise Problem("TypeError", bound.tokens, message + f"which is in {unit_name(given)}")
        return self.operand(bound, self.needs)

    def _amount(self, what: str, bound: grammar.Amount, unit: Unit) -> Value:
        """A limit in the unit of the measure. A general count becomes the specific one."""
        given = bound.quantity
        # Percent and a plain number have the same dimension and are still different.
        if (given.unit is PERCENT) == (unit is PERCENT) and _plain(given.unit) == _plain(unit):
            try:
                return Value(canonical(self.vocabulary.registry.narrow(given, unit)))
            except UnitError:
                pass
        wanted = f"a quantity in {unit.symbol}" if unit.symbol else "a number without a unit"
        raise Problem("TypeError", bound.tokens, f"{what} takes {wanted}, not {bound}")

    # S4 --------------------------------------------------------------------------------

    def _attainment(self, tree: grammar.AttainmentSentence, holds: Under) -> Attainment:
        share = tree.share.quantity
        if share.unit is not PERCENT:
            message = f"a share of a population is a percentage, not {tree.share}"
            raise Problem("TypeError", tree.share.tokens, message)
        if not 0 <= share.value <= 100:
            message = f"a share is between 0 and 100 percent, not {tree.share}"
            raise Problem("TypeError", tree.share.tokens, message)
        of = self._population(tree.of, holds)
        criteria = tuple(self._criterion(c, tree.of) for c in tree.criteria)
        return Attainment(Value(canonical(share)), of, criteria)

    def _criterion(
        self, part: grammar.Outcome | grammar.Limit, of: grammar.Nouns
    ) -> Outcome | Limit:
        if isinstance(part, grammar.Outcome):
            if not self.vocabulary.accepts(part.verb, "subject", of.type):
                wanted = " or ".join(a(n) for n in part.verb.fields["subject"])
                message = f"'{part.verb.id}' takes {wanted} here, not {a(of.type.id)}"
                raise Problem("TypeError", part.tokens, message)
            return Outcome((part.verb.module, part.verb.id), part.successfully)
        entry = part.measure
        if not self._per_member(entry):
            message = f"'{entry.id}' has one value, not one for each {of.type.id}"
            raise Problem("TypeError", part.tokens, message, "Write a sentence of its own for it.")
        if not self.vocabulary.accepts(entry, "of", of.type):
            raise self._not_of(entry, of)
        unit = self.vocabulary.value_unit(entry)
        bound = self._amount(f"'{entry.id}'", part.bound, unit)
        return Limit((entry.module, entry.id), part.comparison, bound)

    # Populations -----------------------------------------------------------------------

    def _not_of(self, entry: Entry, nouns: grammar.Nouns) -> Problem:
        kinds = " or ".join(entry.fields["of"])
        message = f"'{entry.id}' is {a(entry.kind)} of {kinds}, not of {nouns.type.id}"
        return Problem("TypeError", nouns.tokens, message)

    def _population(self, nouns: grammar.Nouns, holds: Under) -> Population:
        message = misdescribed(self.vocabulary, nouns)
        if message is not None:
            raise Problem("TypeError", nouns.tokens, message)
        if nouns.name is None:
            return population(nouns, None)
        declared = nouns.name.declaration
        ident = self.ident(declared)
        outside = False
        if self.vocabulary.is_kind(declared.type, "performance", "class"):
            named = self.under(nouns.name)
            outside = named.workload != holds.workload or holds.request_class not in (None, ident)
        elif self.vocabulary.is_kind(declared.type, "core", "workload"):
            outside = ident != holds.workload
        if outside:
            message = f"{nouns.name} is outside the scope of this sentence"
            raise Problem("Conflict", nouns.name.tokens, message)
        self.needs[ident] = None
        return population(nouns, ident)


def _plain(unit: Unit) -> bool:
    return not unit.symbol

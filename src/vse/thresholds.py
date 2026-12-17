"""Thresholds and attainment: the meaning of forms S3 and S4 (SPEC.md 6.3 and 6.4).

Both need a workload, a population and a measure. A missing one is `Incomplete`, because the
sentence cannot be evaluated without it. Limits are compared by dimension.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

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

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(i for i in (self.request_class, self.workload) if i is not None)


@dataclass(frozen=True)
class Threshold:
    """S3. A quantity with one value for a run has no statistic and no population."""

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

    under: Under | None  # its scope, or the workload that holds it
    stated: bool  # whether a sentence states that scope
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
        declared: Callable[[str], Declaration | None],
        under: Callable[[grammar.Ref], Under],
        operand: Callable[[grammar.Named, dict[str, None]], Operand],
        place: Place,
    ) -> None:
        self.vocabulary = vocabulary
        self.terms = terms
        self.ident = ident
        self.declared = declared
        self.under = under
        self.operand = operand
        self.place = place
        self.needs: dict[str, None] = {}

    def read(
        self, tree: grammar.ThresholdSentence | grammar.AttainmentSentence
    ) -> tuple[Under | None, Threshold | Attainment]:
        """The scope that the sentence states itself, and what it says."""
        own = self._scope(tree)
        if own is None and not self.place.stated:
            own = self.place.under  # no Scope node says it, so the requirement does
            self._need(own)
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
        if around is not None:
            if not _inside(own.request_class or own.workload, around):
                message = f"{tree.under} is outside the scope of this block"
                raise Problem("Conflict", tree.under.tokens, message, "Use a block of its own.")
            if own.request_class is not None:
                own = replace(own, workload=around.workload)
        self._need(own)
        return own

    def _need(self, scope: Under | None) -> None:
        if scope is not None:
            self.needs.update(dict.fromkeys(scope.ids))

    # S3 --------------------------------------------------------------------------------

    def _threshold(self, tree: grammar.ThresholdSentence, holds: Under) -> Threshold:
        measure = tree.measure
        named = self._owned(measure.quantity, holds)
        entry = named.entry
        unit = self._unit(named)
        over = self._population(measure.over, holds) if measure.over is not None else None
        each = entry is not None and self._per_member(entry)
        what = f"'{entry.id}'" if entry is not None else f"'{' '.join(named.words)}'"
        if each:
            if measure.over is not None:
                if not self.vocabulary.accepts(entry, "of", measure.over.type):
                    raise self._not_of(entry, measure.over)
            elif len(entry.fields["of"]) > 1:
                kinds = " or ".join(f"`over {self._plural(entry, k)}`" for k in entry.fields["of"])
                message = f"nothing says over what {what} is taken"
                raise Problem("Incomplete", measure.tokens, message, f"Write {kinds}.")
            else:
                noun = self.vocabulary.resolve(entry.module, entry.fields["of"][0], "type")
                over = Population((), None, (noun.module, noun.id))
            if measure.aggregate is None:
                message = f"{what} has a value for each {over.type[1]}, so this needs a statistic"
                hint = f"Write a percentile such as {entry.id} p99, or `At least ... percent of`."
                raise Problem("Incomplete", measure.tokens, message, hint)
        elif entry is not None and (measure.aggregate is not None or over is not None):
            wrong = measure.aggregate.id if measure.aggregate is not None else "population"
            message = f"{what} has one value for a run, so it has no {wrong}"
            raise Problem("TypeError", measure.tokens, message)
        elif measure.aggregate is not None and over is None:
            message = f"nothing says over what the {measure.aggregate.id} is taken"
            raise Problem("Incomplete", measure.tokens, message, "Write `over` and the members.")
        elif over is not None and measure.aggregate is None:
            message = f"nothing says which statistic of {what} this is"
            raise Problem("Incomplete", measure.tokens, message, "Write one, such as p99.")
        quantity = self.operand(named, self.needs)
        aggregate = measure.aggregate and (measure.aggregate.module, measure.aggregate.id)
        bound = self._bound(tree, named, unit)
        return Threshold(aggregate, quantity, over, tree.comparison, bound)

    def _plural(self, entry: Entry, kind: str) -> str:
        noun = self.vocabulary.resolve(entry.module, kind, "type")
        return noun.fields.get("plural", noun.id)

    def _owned(self, named: grammar.Named, holds: Under) -> grammar.Named:
        """The measure with its owner, also when the sentence does not write it."""
        entry = named.entry
        if entry is not None and self._per_member(entry):
            return named
        if named.owner is not None:
            self._check_inside(named.owner, holds)
            return named
        if entry is None:
            owner = self._term_owner(named)
            if owner is not None:
                self._check_inside(grammar.Ref(named.tokens, owner), holds)
            return named
        around = self.place.entity
        if "entity" in entry.fields["of"]:
            if around is None:
                return named  # a value for the whole system
            return self._of(named, around, holds)
        scope = [self.declared(i) for i in holds.ids]
        near = [d for d in (around, *scope) if d is not None and self._has(entry, d)]
        found = list({self.ident(d): d for d in near}.values())
        kinds = " or ".join(entry.fields["of"])
        hint = f"Write {entry.id} of and the name."
        if len(found) > 1:
            message = f"'{entry.id}' can be that of {_names(found)}"
            raise Problem("Ambiguous", named.tokens, message, hint)
        if found:
            return self._of(named, found[0], holds)
        if around is not None:
            message = f"'{entry.id}' is {a(entry.kind)} of {kinds}, not of {around.type}"
            raise Problem("TypeError", named.tokens, message)
        message = f"nothing says which {kinds} has this {entry.id}"
        raise Problem("Incomplete", named.tokens, message, hint)

    def _of(self, named: grammar.Named, declared: Declaration, holds: Under) -> grammar.Named:
        owner = grammar.Ref(named.tokens, declared)
        self._check_inside(owner, holds)  # as if it were written
        return replace(named, owner=owner)

    def _term_owner(self, named: grammar.Named) -> Declaration | None:
        """The entity that a defined term belongs to, when the sentence does not write it."""
        owner = self._quietly(lambda: self.terms.find(named)).owner
        return self.declared(owner) if owner is not None else None

    def _has(self, entry: Entry, declared: Declaration) -> bool:
        """Whether the type of an entity is one that has this attribute or measure."""
        nouns = self.vocabulary.nouns(declared.type)
        return any(self.vocabulary.accepts(entry, "of", noun) for noun in nouns)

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

    def _bound(
        self, tree: grammar.ThresholdSentence, named: grammar.Named, unit: Unit
    ) -> Value | Operand:
        bound = tree.bound
        if isinstance(bound, grammar.Amount):
            return self._amount(str(tree.measure), bound, unit)
        if isinstance(bound, grammar.Its):
            ref = grammar.Ref(bound.tokens, self._its(tree, named, bound))
            words = tuple(bound.attribute.id.split(" "))
            bound = grammar.Named(bound.tokens, words, bound.attribute, ref)
        given = self._unit(bound)
        if not self.terms.limits(given, unit):
            message = f"a limit in {unit_name(unit)} cannot be '{bound.entry.id}', "
            raise Problem("TypeError", bound.tokens, message + f"which is in {unit_name(given)}")
        return self.operand(bound, self.needs)

    def _its(
        self, tree: grammar.ThresholdSentence, named: grammar.Named, bound: grammar.Its
    ) -> Declaration:
        """What the sentence named before it, or else the entity of the block (SPEC.md 5.3)."""
        before = [tree.under.declaration] if tree.under is not None else []
        if named.owner is not None:
            before.append(named.owner.declaration)
        elif named.entry is None:  # the term belongs to the entity of its definition
            owner = self._term_owner(named)
            before += [owner] if owner is not None else []
        if tree.measure.over is not None and tree.measure.over.name is not None:
            before.append(tree.measure.over.name.declaration)
        if not before and self.place.entity is not None:
            before = [self.place.entity]
        fitting = [d for d in before if self._has(bound.attribute, d)]
        found = list({self.ident(d): d for d in fitting}.values())
        hint = f"Write the {bound.attribute.id} of and the name."
        at = bound.tokens[:1]
        if len(found) > 1:
            raise Problem("Ambiguous", at, f"'its' can mean that of {_names(found)}", hint)
        if not found:
            message = f"nothing before 'its' has the attribute '{bound.attribute.id}'"
            raise Problem("Incomplete", at, message, hint)
        return found[0]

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

    def _check_inside(self, ref: grammar.Ref, holds: Under) -> None:
        """A class or a workload must be the one that the sentence holds for, or a part of it."""
        kinds = (("performance", "class"), ("core", "workload"), ("core", "scenario"))
        declared = ref.declaration
        scoped = any(self.vocabulary.is_kind(declared.type, *k) for k in kinds)
        if scoped and not _inside(self.ident(declared), holds):
            message = f"{ref} is outside the scope of this sentence"
            raise Problem("Conflict", ref.tokens, message)

    def _population(self, nouns: grammar.Nouns, holds: Under) -> Population:
        message = misdescribed(self.vocabulary, nouns)
        if message is not None:
            raise Problem("TypeError", nouns.tokens, message)
        if nouns.name is None:
            return population(nouns, None)
        ident = self.ident(nouns.name.declaration)
        self._check_inside(nouns.name, holds)
        self.needs[ident] = None
        return population(nouns, ident)


def _inside(ident: str, scope: Under) -> bool:
    """Whether an entity is what the scope names, or is declared inside it. IDs are paths."""
    whole = scope.request_class or scope.workload
    return ident == whole or ident.startswith(f"{whole}/")


def _names(found: list[Declaration]) -> str:
    return " or ".join(f'{d.type} "{d.name}"' for d in found)


def _plain(unit: Unit) -> bool:
    return not unit.symbol

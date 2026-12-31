"""Limits: the meaning of forms S3, S4, S7, S8 and S9 (SPEC.md 6.3 and 6.4).

All need a workload, a population and a measure. A missing one is `Incomplete`, because the
sentence cannot be evaluated without it. Limits are compared by dimension.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from vse import grammar
from vse.definitions import Definitions, a, misdescribed, unit_name
from vse.modules import CLASS, WORKLOAD, Entry, Vocabulary
from vse.names import Declaration
from vse.relations import Population, Problem, population
from vse.units import PERCENT, Unit, UnitError
from vse.values import Operand, Value, canonical

SCENARIO = grammar.SCENARIO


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
class Count:
    """`the number of active players`."""

    of: Population


@dataclass(frozen=True)
class Load:
    """The rate at which a tenant, a class or a workload sends requests."""

    of: str


Cause = Operand | Count | Load


@dataclass(frozen=True)
class Effect:
    """S7 and S9: what a measure does when something else changes.

    Both changes are relative to the value before. A prohibition (S9) says what must not happen.
    """

    cause: tuple[Cause, ...]  # they change together, each by the same share
    change: str  # increase or decrease
    by: Value | None  # None for any amount
    aggregate: tuple[str, str] | None
    quantity: Operand
    over: Population | None
    direction: str  # increase or decrease
    comparison: str
    bound: Value
    scenario: str | None  # the one that states the change


@dataclass(frozen=True)
class Growth:
    """S8: when the quantities grow by a factor, the measure grows by at most that factor."""

    aggregate: tuple[str, str] | None
    quantity: Operand
    over: Population | None
    by: tuple[Cause, ...]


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
        members: Callable[[Entry], list[Declaration]],
    ) -> None:
        self.vocabulary = vocabulary
        self.terms = terms
        self.ident = ident
        self.declared = declared
        self.under = under
        self.operand = operand
        self.place = place
        self.members = members
        self.needs: dict[str, None] = {}

    def read(
        self, tree: grammar.Limiting
    ) -> tuple[Under | None, Threshold | Attainment | Effect | Growth]:
        """The scope that the sentence states itself, and what it says."""
        own = self._scope(tree)
        if own is None and not self.place.stated:
            own = self.place.under  # no Scope node says it, so the requirement does
            self._need(own)
        holds = own or self.place.under
        if holds is None:
            message = "nothing says under which workload this holds"
            hint = "Write `Applies to` and the workload in this block"
            if isinstance(tree, grammar.IsolationSentence):
                hint += ", or end with `under` and the workload."
            elif isinstance(tree, grammar.ThresholdSentence | grammar.AttainmentSentence):
                hint += ", or begin with `Under`."
            else:
                hint += "."
            raise Problem("Incomplete", tree.tokens, message, hint)
        if isinstance(tree, grammar.ThresholdSentence):
            return own, self._threshold(tree, holds)
        if isinstance(tree, grammar.RelativeSentence):
            return own, self._relative(tree, holds)
        if isinstance(tree, grammar.GrowthSentence):
            measured, _, _ = self._measured(tree.measure, holds)
            return own, Growth(*measured, self._cause(tree.quantity, holds))
        if isinstance(tree, grammar.IsolationSentence):
            return own, self._isolation(tree, holds)
        return own, self._attainment(tree, holds)

    def _scope(self, tree: grammar.Limiting) -> Under | None:
        if tree.under is None:
            return None
        own, around = self.under(tree.under), self.place.under
        if around is not None:
            if isinstance(tree, grammar.IsolationSentence) and own.ids == (around.workload,):
                own = around  # the workload of the class that the block is about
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
        measured, named, unit = self._measured(tree.measure, holds)
        return Threshold(*measured, tree.comparison, self._bound(tree, named, unit))

    def _measured(
        self, measure: grammar.Measure, holds: Under
    ) -> tuple[tuple[tuple[str, str] | None, Operand, Population | None], grammar.Named, Unit]:
        """The statistic, the quantity and the population. Then the quantity as it is read."""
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
        return (aggregate, quantity, over), named, unit

    def _plural(self, entry: Entry, kind: str) -> str:
        noun = self.vocabulary.resolve(entry.module, kind, "type")
        return noun.fields.get("plural", noun.id)

    def _owned(self, named: grammar.Named, holds: Under) -> grammar.Named:
        """The measure with its owner, also when the sentence does not write it."""
        entry = named.entry
        each = entry is not None and self._per_member(entry)
        if each and entry.kind == "measure":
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
        if each and not found:
            return named  # an attribute of every request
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

    # S7, S8 and S9 ----------------------------------------------------------------------

    def _relative(self, tree: grammar.RelativeSentence, holds: Under) -> Effect:
        cause = self._cause(tree.cause, holds)
        by = self._change(tree.change)
        measured, _, _ = self._measured(tree.measure, holds)
        bound = self._percent(tree.bound, tree.direction)
        change = tree.change.direction
        return Effect(cause, change, by, *measured, tree.direction, tree.comparison, bound, None)

    def _isolation(self, tree: grammar.IsolationSentence, holds: Under) -> Effect:
        """Its force is a prohibition, so the comparison is the one that must not hold."""
        load = Load(self._sender(tree.load))
        self._check_inside(tree.load, replace(holds, request_class=None))  # it may be another class
        by = self._change(tree.change)
        measure = tree.measure
        if tree.of is not None:
            measure = self._belonging(measure, tree.of)
        measured, _, _ = self._measured(measure, holds)
        bound = self._percent(tree.bound, "increase")
        scenario = self._scenario(tree) if tree.scenario is not None else None
        change = tree.change.direction
        return Effect((load,), change, by, *measured, "increase", "above", bound, scenario)

    def _cause(
        self, part: grammar.Varied | grammar.Number, holds: Under
    ) -> tuple[Operand | Count, ...]:
        """What changes: one quantity, or the same quantity of several entities.

        It may be outside the class that the sentence holds for, but not outside the workload.
        """
        wide = replace(holds, request_class=None)
        inner = self.declared(holds.request_class) if holds.request_class is not None else None
        if isinstance(part, grammar.Number):
            return (Count(self._population(part.of, wide)),)
        named = part.quantity
        if part.owners is None:
            each = [named]
        else:
            each = [replace(named, owner=ref) for ref in self._owners(part.owners)]
        out = []
        for one in each:
            entry = one.entry
            if entry is not None and entry.kind == "measure" and self._per_member(entry):
                message = f"'{entry.id}' has a value for each {' or '.join(entry.fields['of'])}"
                hint = "Name a quantity with one value."
                raise Problem("TypeError", part.tokens, f"{message}, not one that changes", hint)
            own = inner is not None and entry is not None and self._has(entry, inner)
            one = self._owned(one, holds if own and one.owner is None else wide)
            self._unit(one)  # it is a quantity, and its owner has it
            out.append(self.operand(one, self.needs))
        return tuple(out)

    def _owners(self, owners: grammar.Names | grammar.Both) -> list[grammar.Ref]:
        if isinstance(owners, grammar.Names):
            if len({self.ident(ref.declaration) for ref in owners.refs}) < len(owners.refs):
                raise Problem("Conflict", owners.tokens, "this list names one entity twice")
            return sorted(owners.refs, key=lambda ref: self.ident(ref.declaration))
        found = self.members(owners.type)
        if len(found) == 2:
            return [grammar.Ref(owners.tokens, declared) for declared in found]
        plural = owners.type.fields.get("plural", owners.type.id)
        known = f"this document declares {len(found) or 'none'}"
        cls = "Ambiguous" if len(found) > 2 else "Incomplete"
        message = f"'{owners}' means two {plural}, and {known}"
        raise Problem(cls, owners.tokens, message, "Write their names, joined with 'and'.")

    def _sender(self, ref: grammar.Ref) -> str:
        """A part of the requests: a tenant, a client, a class or a workload."""
        kinds = (WORKLOAD, CLASS, ("systems", "tenant"), ("core", "client"))
        if not any(self.vocabulary.is_kind(ref.declaration.type, *k) for k in kinds):
            message = f"{ref} sends no requests"
            hint = "Name a tenant, a request class or a workload."
            raise Problem("TypeError", ref.tokens, message, hint)
        ident = self.ident(ref.declaration)
        self.needs[ident] = None
        return ident

    def _belonging(self, measure: grammar.Measure, of: grammar.Ref) -> grammar.Measure:
        """`"InteractiveTenant" TTFT p99`: over its requests. `"Fabric" utilization`: of it."""
        named = measure.quantity
        if named.owner is not None or measure.over is not None:
            message = f"this measure is that of {of} and of something else"
            raise Problem("Conflict", measure.tokens, message, "Name one of them.")
        entry = named.entry
        each = entry is not None and self._per_member(entry)
        if entry is None and measure.aggregate is not None or each and len(entry.fields["of"]) > 1:
            what = " ".join(named.words)
            message = f"nothing says over which members of {of} '{what}' is taken"
            hint = f'Write `over`, the name and the members, such as: over "{of.declaration.name}" '
            raise Problem("Incomplete", measure.tokens, message, f"{hint}requests.")
        if not each:
            return replace(measure, quantity=replace(named, owner=of))
        noun = self.vocabulary.resolve(entry.module, entry.fields["of"][0], "type")
        self._sender(of)
        return replace(measure, over=grammar.Nouns(of.tokens, (), of, noun))

    def _scenario(self, tree: grammar.IsolationSentence) -> str:
        """The scenario with the change. `relative to` names the workload without it."""
        found, before = tree.scenario, tree.under
        if not self.vocabulary.is_kind(found.declaration.type, *SCENARIO):
            message = f"{found} is not a scenario, which states a change"
            raise Problem("TypeError", found.tokens, message, "Write `under` and the workload.")
        if self.vocabulary.is_kind(before.declaration.type, *CLASS):
            message = f"a scenario is compared with a workload, not with {before}"
            raise Problem("TypeError", before.tokens, message)
        ident = self.ident(found.declaration)
        if ident == self.ident(before.declaration):
            raise Problem("Conflict", before.tokens, f"this compares {found} with itself")
        self.needs[ident] = None
        return ident

    def _change(self, change: grammar.Change) -> Value | None:
        if change.by is None:
            return None
        found = self._percent(change.by, change.direction)
        if found.quantity.value == 0:
            message = "a change by 0 percent changes nothing"
            raise Problem("TypeError", change.by.tokens, message)
        return found

    @staticmethod
    def _percent(amount: grammar.Amount, direction: str) -> Value:
        """A share of the value before the change (SPEC.md 6.1)."""
        given = amount.quantity
        if given.unit is not PERCENT:
            message = f"a change is stated in percent of the value before it, not as {amount}"
            raise Problem("TypeError", amount.tokens, message)
        if direction == "decrease" and given.value > 100:
            message = f"nothing decreases by more than 100 percent, and this says {amount}"
            raise Problem("TypeError", amount.tokens, message)
        return Value(canonical(given))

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

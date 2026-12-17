"""Definitions: the meaning of form S6 (SPEC.md 6.3, 6.4 and 7).

Resolves the terms that a definition names, finds definitions that depend on themselves, and
infers the unit of every expression. Values are not computed here.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from vse import grammar
from vse.diagnostics import Diagnostic
from vse.document import span_of
from vse.modules import Entry, Vocabulary
from vse.names import Words
from vse.units import PERCENT, Quantity, Registry, Unit, UnitError, base_unit


@dataclass(eq=False)
class Draft:
    """A definition while it is read.

    Only one of this document that parsed has a tree. Every other one is known too, so that a
    use of it is never taken for a use of something else: `state` says why it has no tree.
    """

    id: str
    words: Words
    owner: str | None  # ID of the entity that the term belongs to
    tree: grammar.DefinitionSentence | None
    unit: Unit | None = None
    state: str = "parsed"  # or "pending", or "reported" when it has a diagnostic
    line: int | None = None  # None in the specification of a profile
    uses: dict[int, Draft] = field(default_factory=dict)  # by the identity of the Named node

    @property
    def term(self) -> str:
        return " ".join(self.words)


def operands(expression: grammar.Expression) -> Iterator[grammar.Expression]:
    """The expression and everything inside it."""
    yield expression
    if isinstance(expression, grammar.Operation):
        for part in expression.operands:
            yield from operands(part)
    elif isinstance(expression, grammar.Total):
        yield from operands(expression.operand)


class Definitions:
    """All definitions that a document can use."""

    def __init__(
        self,
        vocabulary: Vocabulary,
        owner_id: Callable[[grammar.Ref | None], str | None],
    ) -> None:
        self.vocabulary = vocabulary
        self.owner_id = owner_id
        self.drafts: list[Draft] = []
        self.by_words: dict[Words, dict[str | None, Draft]] = {}
        self.unclear: dict[Words, str] = {}  # state of definitions whose owner is not known
        self.diagnostics: list[Diagnostic] = []

    def report(self, cls: str, tokens: tuple, message: str, hint: str | None = None) -> None:
        self.diagnostics.append(Diagnostic(cls, span_of(list(tokens)), message, hint))

    def add(self, draft: Draft) -> None:
        known = self.by_words.setdefault(draft.words, {})
        if draft.owner in known and draft.tree is not None:
            line = known[draft.owner].line
            where = "in the specification" if line is None else f"on line {line}"
            message = f"'{draft.tree.term}' is already defined {where}"
            self.report("Conflict", draft.tree.term.tokens, message)
            return
        known.setdefault(draft.owner, draft)
        self.drafts.append(draft)

    def resolve(self) -> list[Draft]:
        """Units for every definition, in an order in which each one follows what it uses."""
        new = [d for d in self.drafts if d.tree is not None]
        broken = {id(d) for d in new if not self._uses(d)}
        order = self._order(new)
        for draft in order:
            if id(draft) in broken:
                continue  # what it uses is reported
            draft.unit = self._unit(draft, draft.tree.expression)
        return [d for d in new if d.unit is not None]

    # Terms -------------------------------------------------------------------------------

    def _uses(self, draft: Draft) -> bool:
        """Find the definition of each term in the expression. False when one is missing."""
        complete = True
        for part in operands(draft.tree.expression):
            if isinstance(part, grammar.Named) and part.entry is None:
                found = self.find(part)
                if found is None:
                    complete = False
                else:
                    draft.uses[id(part)] = found
        return complete

    def find(self, part: grammar.Named) -> Draft | None:
        """The parsed definition that a use means. Without one, the cause is reported."""
        known = self.by_words.get(part.words, {})
        term = " ".join(part.words)
        owner = self.owner_id(part.owner)
        if owner in known:
            found = known[owner]
        elif part.words in self.unclear:
            return self._not_parsed(part, self.unclear[part.words])
        elif part.owner is not None and known:
            self.report("Incomplete", part.tokens, f"'{term}' is not defined for {part.owner}")
            return None
        elif len(known) == 1:
            found = next(iter(known.values()))
        elif known:
            owners = " and ".join(sorted(str(o) for o in known))
            message = f"'{term}' is defined for several entities: {owners}"
            self.report("Ambiguous", part.tokens, message, f"Say which one: the {term} of ...")
            return None
        else:
            return None  # a specification with problems, which the profile reports
        return found if found.state == "parsed" else self._not_parsed(part, found.state)

    def _not_parsed(self, part: grammar.Named, state: str) -> None:
        if state == "pending":
            message = f"the definition of '{' '.join(part.words)}' is not parsed yet"
            self.report("Incomplete", part.tokens, message)

    def _order(self, drafts: list[Draft]) -> list[Draft]:
        """Definitions after the ones they use. Reports those that depend on themselves."""
        new = {id(d) for d in drafts}
        waits = {id(d): {id(u) for u in d.uses.values()} & new for d in drafts}
        users: dict[int, list[Draft]] = {}
        for draft in drafts:
            for used in waits[id(draft)]:
                users.setdefault(used, []).append(draft)
        ready = [d for d in drafts if not waits[id(d)]]
        out = []
        while ready:
            draft = ready.pop()
            out.append(draft)
            for user in users.get(id(draft), ()):
                waits[id(user)].discard(id(draft))
                if not waits[id(user)]:
                    ready.append(user)
        # Every definition left over is in a cycle or uses one.
        left = {id(d): d for d in drafts if waits[id(d)]}
        place = {ident: n for n, ident in enumerate(left)}
        seen: set[int] = set()
        for start in drafts:
            path: list[Draft] = []
            here = start
            while id(here) in left and id(here) not in seen:
                seen.add(id(here))
                path.append(here)
                here = left[min(waits[id(here)], key=place.__getitem__)]
            if here in path:
                cycle = path[path.index(here) :]
                names = " → ".join(f"'{d.term}'" for d in (*cycle, here))
                message = f"the definition of '{here.term}' depends on itself: {names}"
                self.report("Conflict", here.tree.term.tokens, message)
        return out

    # Units -------------------------------------------------------------------------------

    def _unit(self, draft: Draft, part: grammar.Expression) -> Unit | None:
        if isinstance(part, grammar.Amount):
            unit = part.quantity.unit
            return unit if unit is PERCENT else base_unit(unit.dimension)
        if isinstance(part, grammar.Named):
            if part.entry is None:
                return draft.uses[id(part)].unit
            return self.entry_unit(part, part.entry)
        if isinstance(part, grammar.Total):
            message = misdescribed(self.vocabulary, part.over)
            if message is not None:
                self.report("TypeError", part.over.tokens, message)
                return None
            return self._unit(draft, part.operand)  # a sum or a mean of seconds is in seconds
        return self._operation(draft, part)

    def entry_unit(self, part: grammar.Named, entry: Entry) -> Unit | None:
        if part.owner is not None:
            kind = part.owner.declaration.type
            nouns = self.vocabulary.nouns(kind)
            if not any(self.vocabulary.accepts(entry, "of", noun) for noun in nouns):
                types = " or ".join(entry.fields["of"])
                message = f"'{entry.id}' is {a(entry.kind)} of {types}, not of {kind}"
                self.report("TypeError", part.owner.tokens, message)
                return None
        if "value" not in entry.fields:
            values = ", ".join(entry.fields["symbols"])
            message = f"'{entry.id}' is not a quantity; its values are {values}"
            self.report("TypeError", part.tokens, message)
            return None
        unit = self.vocabulary.value_unit(entry)
        return unit if unit is PERCENT else base_unit(unit.dimension)

    @staticmethod
    def common(one: Unit, other: Unit) -> Unit | None:
        """The unit of a sum. A general count takes the specific one (SPEC.md 7)."""
        # Percent and a plain number have the same dimension and are still different.
        if (one is PERCENT) != (other is PERCENT):
            return None
        if one.dimension == other.dimension or _narrower(other, one):
            return one
        return other if _narrower(one, other) else None

    @staticmethod
    def limits(limit: Unit, measured: Unit) -> bool:
        """Whether a quantity can be the limit of another one.

        A general count fits a specific one, and never the other way round (SPEC.md 7).
        """
        if (limit is PERCENT) != (measured is PERCENT):
            return False
        return limit.dimension == measured.dimension or _narrower(limit, measured)

    def _operation(self, draft: Draft, part: grammar.Operation) -> Unit | None:
        total: Unit | None = None
        for operand in part.operands:
            unit = self._unit(draft, operand)
            if unit is None:
                return None
            if total is None:
                total = unit
                continue
            if part.operator in ("plus", "minus"):
                total, before = self.common(total, unit), total
                if total is None:
                    verb = "add" if part.operator == "plus" else "subtract"
                    message = f"cannot {verb} {unit_name(before)} and {unit_name(unit)}"
                    self.report("TypeError", operand.tokens, message)
                    return None
                continue
            one, other = Quantity(1, total), Quantity(1, unit)
            product = one * other if part.operator == "multiplied by" else one / other
            total = base_unit(product.unit.dimension)
        return total


def _narrower(general: Unit, specific: Unit) -> bool:
    try:
        Registry().narrow(Quantity(1, general), specific)
    except UnitError:
        return False
    return True


def misdescribed(vocabulary: Vocabulary, nouns: grammar.Nouns) -> str | None:
    """What is wrong when a qualifier cannot stand before the type noun."""
    for qualifier in nouns.qualifiers:
        if not vocabulary.describes(qualifier, nouns.type):
            word = qualifier.fields.get("past", qualifier.id)
            return f"'{word}' does not describe {a(nouns.type.id)}"
    return None


def unit_name(unit: Unit) -> str:
    return unit.symbol or "a number"


def a(noun: str) -> str:
    return f"an {noun}" if noun[0] in "aeiou" else f"a {noun}"

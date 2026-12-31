"""Values of defined quantities (SPEC.md section 8, issues #79 to #81).

Every value is exact. An expression that needs an input which the document does not state has no
value: its `Gap` names each missing input. A value that needs more than what the document states
names its assumptions. Nothing is guessed.

An attribute of a request, or of a class of requests, has one value for each class of a workload.
So has an expression with it, until a mean over the requests makes one value of them.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from vse.edges import Link, links, ordered
from vse.force import PROHIBITION
from vse.formula import Formula, Reference, combine, evaluate
from vse.model import ABOVE, Definition, Expression, Load, Model, Scope, Source, Total
from vse.modules import CLASS, CORE, REQUEST, WORKLOAD, Entry, Vocabulary
from vse.relations import Entities, Population, Statement
from vse.thresholds import Under
from vse.units import Quantity, Registry, Unit
from vse.values import Operand, Value, canonical

# In bits. A short chain of definitions can square a number without end, and Python refuses to
# print a number of more than 4300 digits, which is about 14,280 bits.
LARGEST = 14_000

# Blocks whose values hold only under the condition that the block describes.
CONDITIONAL = ("scenario", "regression")

RESOURCE = ("core", "resource")
PROBABILITY = ("performance", "probability")
ARRIVALS = ("performance", "arrival rate")
ADMITTED = ("performance", "admitted request rate")
# Calls are repeated when they fail: the verb, and the attribute that says how many are.
CALL, RETRIES = ("systems", "call"), ("systems", "retry share")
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

    # "attribute", "class", "condition", "owner", "measure", "edge", "times" or "population".
    # Only of a requirement: "share", "limit", "change", "statistic", "requirement",
    # "under", "outside" or "whole".
    kind: str
    name: str
    owner: str | None = None

    def __str__(self) -> str:
        if self.kind == "owner":
            return f"the expression does not say whose '{self.name}' it means"
        if self.kind == "attribute":
            return f"nothing states '{self.name}' of {self.owner}"
        if self.kind == "edge":
            return f"no Dependency block says how often {self.owner} gets a '{self.name}'"
        if self.kind == "times":
            return f"a Dependency sentence does not say how often {self.owner} gets a '{self.name}'"
        if self.kind == "class":
            return f"an operand of the mean has no value for {self.owner}"
        if self.kind == "condition":
            return f"'{self.name}' of {self.owner} is stated only under a condition"
        if self.kind == "measure":
            of = f" of {self.owner}" if self.owner is not None else ""
            return f"'{self.name}'{of} is a measure, and no value is assumed for it"
        if self.kind == "share":
            return f"the share of {self.name} that meet the criteria is not derived"
        if self.kind == "limit":
            return f"the sentence sets no limit on a {self.name}"
        if self.kind == "change":
            return f"the {self.name} of a change is not derived until scenarios are evaluated"
        if self.kind == "statistic":
            return f"the {self.name} of a population is not derived"
        if self.kind == "requirement":
            return f"it holds only under {self.name}"
        if self.kind == "under":
            return f"'{self.name}' is computed for {self.owner}, where this does not hold"
        if self.kind == "outside":
            return f"'{self.name}' uses requests outside {self.owner}, which this is about"
        if self.kind == "whole":
            return f"'{self.name}' is about all requests, and this holds for {self.owner} only"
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
    inputs: tuple[str, ...] = ()  # IDs of definitions and of `Input`s that the value comes from


@dataclass(frozen=True)
class Input:
    """A value of a vocabulary term that a derivation uses, and where it comes from."""

    id: str
    name: str
    owner: str
    value: Result
    symbol: str | None = None  # what the document states, when that stands for the value
    formula: str | None = None  # how it is computed; else the document states the value
    assumes: str | None = None
    inputs: tuple[str, ...] = ()  # of the formula
    stated: str | None = None  # ID of the sentence
    source: Source | None = None
    by: str = "the vocabulary"  # what gives the formula


@dataclass(frozen=True)
class Derivation:
    """All derived values of a model with the inputs that they name."""

    derived: dict[str, Derived]
    definitions: dict[str, Definition]
    inputs: dict[str, Input]


@dataclass(frozen=True)
class Place:
    """Where an expression stands: in which file, and under which workload and class."""

    prefix: str
    workload: str | None
    request_class: str | None = None
    part: bool = False  # whether it is inside a part of the system, such as a pool


def derive(model: Model, vocabulary: Vocabulary) -> dict[str, Derived]:
    """The value of each definition of a model, or why it has none, by the ID of the definition.

    The IDs of a specification begin with `specification/` in the results of its profile.
    """
    return Evaluator(model, vocabulary).run()


def derivation(model: Model, vocabulary: Vocabulary) -> Derivation:
    """The same, with what each value comes from."""
    evaluator = Evaluator(model, vocabulary)
    return Derivation(evaluator.run(), evaluator.definitions, evaluator.inputs)


class Evaluator:
    def __init__(self, model: Model, vocabulary: Vocabulary) -> None:
        self.vocabulary = vocabulary
        self.types: dict[str, str] = {}  # of each entity
        self.fitting: dict[tuple[str, str, str], list[str]] = {}  # see `owners`
        self.blocks: dict[str, tuple[str | None, Scope | None]] = {}  # parent, scope
        self.scopes: dict[str, Scope | None] = {ABOVE: None, "": None}  # of the unnamed block
        self.classes: dict[str, list[str]] = {}  # of each workload
        # See `by_class`: the values, and the inputs they use.
        self.per_class: dict[tuple[str | None, ...], tuple[Result | None, tuple[str, ...]]] = {}
        self.inputs: dict[str, Input] = {}
        self.trace: dict[str, None] = {}  # the inputs of the value at hand
        self.traces: dict[str, tuple[str, ...]] = {}  # of each definition
        self.sources: dict[tuple[str, str, str], tuple[str, Source]] = {}  # as in `stated`
        self.used: dict[str, None] = {}  # the assumptions of the definition at hand
        self.assumptions: dict[str, tuple[str, ...]] = {}
        self.computed: dict[tuple[str, str, str, str], Input] = {}  # by formula
        self.definitions: dict[str, Definition] = {}
        self.stated: dict[tuple[str, str, str], Value] = {}  # owner, module, attribute
        self.conditional: set[tuple[str, str, str]] = set()
        self.results: dict[str, Result] = {}
        self.links = links(model)
        # By file and workload: the input and the assumptions of each load.
        self.loads: dict[tuple[str, str], dict[Load, tuple[Input, tuple[str, ...]]]] = {}
        self.conditional_edges: set[str] = set()
        self.uncounted: dict[Load, list[str]] = {}  # files with a relation that has no multiplicity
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
            sources = {node.id: node.source for node in (*part.attributes, *part.requirements)}
            for ident, known in part.values():
                key = (prefix + known.owner, known.module, known.name)
                self.stated[key] = known.value
                self.sources[key] = prefix + ident, sources[ident]
                if under[self.inside(prefix, ident)]:
                    self.conditional.add(key)
            # Sentences of a Dependency block about a use, without how often it happens.
            said = [(r.id, r.statement) for r in part.relations]
            said += [
                (r.id, r.predicate)
                for r in part.requirements
                if isinstance(r.predicate, Statement) and r.force != PROHIBITION
            ]
            for ident, statement in said:
                if self.types.get(self.block(prefix + ident)) != "dependency":
                    continue
                used = statement.subject if statement.passive else statement.object
                for end in (used, *(argument for _, argument in statement.arguments)):
                    for name in end.ids if isinstance(end, Entities) else ():
                        load = self.reference(prefix, name), statement.verb
                        self.uncounted.setdefault(load, []).append(prefix)
            for edge in part.edges:
                block = self.block(prefix + edge.id)
                inside = any(self.enclosing(block, kind) for kind in (WORKLOAD, CLASS))
                if inside or under[self.inside(prefix, edge.id)]:
                    self.conditional_edges.add(prefix + edge.id)

    def block(self, ident: str) -> str | None:
        """The nearest block with a name around a sentence. `On` and `Repeat` have none."""
        ident = ident.rpartition("/")[0]
        while ident and ident not in self.types:
            ident = ident.rpartition("/")[0]
        return ident or None

    def inside(self, prefix: str, ident: str) -> str | None:
        """The same, by the ID that the file itself gives to the block."""
        block = self.block(prefix + ident)
        return block.removeprefix(prefix) if block is not None else None

    def in_part(self, block: str | None) -> bool:
        """Whether a block is a part of the system, such as a pool, or stands in one."""
        while block is not None:
            if any(self.vocabulary.is_kind(self.types[block], *k) for k in (WORKLOAD, CLASS)):
                return False
            if self.is_part(block):
                return True
            block = self.blocks[block][0]
        return False

    def enclosing(self, block: str | None, kind: tuple[str, str]) -> str | None:
        """The nearest block of a kind, the block itself included."""
        while block is not None and not self.vocabulary.is_kind(self.types[block], *kind):
            block = self.blocks[block][0]
        return block

    def place(self, ident: str) -> Place:
        """The workload and the class of a definition: SPEC.md 8.

        The nearest block decides that states a scope, or that is a workload or a class.
        """
        prefix = self.prefix(ident)
        block = self.block(ident)
        if block is None:
            scope = self.scopes[prefix]
            return self.under(scope, prefix) if scope is not None else self.alone(prefix)
        part = self.in_part(block)
        while block is not None:
            above, scope = self.blocks[block]
            if scope is not None and scope.block is not None and prefix + scope.block == block:
                return replace(self.under(scope, prefix), part=part)
            if self.vocabulary.is_kind(self.types[block], *WORKLOAD):
                return Place(prefix, block, part=part)
            if self.vocabulary.is_kind(self.types[block], *CLASS):
                return Place(prefix, self.enclosing(above, WORKLOAD), block, part)
            block = above
        return replace(self.alone(prefix), part=part)

    def under(self, scope: Scope | Under, prefix: str) -> Place:
        workload, own = self.reference(prefix, scope.workload), scope.request_class
        if own is None:
            return Place(prefix, workload)
        own = self.reference(prefix, own)
        if workload in self.classes:  # a class belongs to the nearest workload around it
            workload = self.enclosing(own, WORKLOAD)
        return Place(prefix, workload, own)

    def alone(self, prefix: str) -> Place:
        """The only workload there is."""
        visible = [i for i in self.classes if i.startswith(prefix)]
        return Place(prefix, visible[0] if len(visible) == 1 else None)

    def is_part(self, block: str) -> bool:
        """Whether a block is a part of the system, such as a pool, and not a set of statements."""
        nouns = self.vocabulary.nouns(self.types[block])
        return any(n.module != CORE[0] or (n.module, n.id) == RESOURCE for n in nouns)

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
                self.used, self.trace = {}, {}
                self.results[ident] = self.definition(ident)
                known = not isinstance(self.results[ident], Gap)
                self.assumptions[ident] = tuple(self.used) if known else ()
                self.traces[ident] = tuple(self.trace)
        return {
            i: Derived(self.results[i], self.assumptions[i], self.traces[i])
            for i in self.definitions
        }

    def record(self, given: Input) -> Result:
        self.inputs[given.id] = given
        self.trace[given.id] = None
        return given.value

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
        of = self.reference(at.prefix, part.over.name) if part.over.name is not None else None
        gap = Gap((Missing("population", self.population(part.over), of),))
        if of in self.classes:
            at = Place(at.prefix, of)
        elif of is not None and self.vocabulary.is_kind(self.types[of], *CLASS):
            at = Place(at.prefix, self.enclosing(of, WORKLOAD), of)
        elif of is not None:
            return self.apply("plus", [gap, self.expression(part.operand, at)])
        inner = self.expression(part.operand, at)
        members = self.members(at)
        known = part.over.type == REQUEST and part.over.qualifiers in POPULATIONS
        # A sum needs the number of requests, which no document states.
        if part.function != "mean" or members is None or not known:
            return self.apply("plus", [gap, inner])
        if not isinstance(inner, ByClass):
            return inner  # the same for every request, so its mean is the value itself
        values = dict(inner.values)
        without = [ident for ident in members if ident not in values]
        if without or not members:
            return Gap(tuple(Missing("class", "value", i) for i in without)) if without else gap
        if len(members) == 1:
            return values[members[0]]
        entry = self.vocabulary.resolve(*PROBABILITY, "attribute")
        shares = [self.attribute(entry, ident) for ident in members]
        gaps = [share for share in shares if isinstance(share, Gap)]
        if gaps:
            return self.apply("plus", [*gaps])
        total: Quantity | Gap | None = None
        for ident, share in zip(members, shares, strict=True):
            assert isinstance(share, Quantity)
            one = canonical(values[ident])
            more = share.base * one.value + (total.value if total is not None else 0)
            total = bounded(Quantity(more, one.unit, one.nature))
            if isinstance(total, Gap):
                return total
        assumed = POPULATIONS[part.over.qualifiers]
        if assumed is not None:
            self.used[assumed] = None
        assert total is not None
        return total

    def population(self, over: Population) -> str:
        """Its words, as a sentence writes them: admitted requests."""
        entries = [self.vocabulary.resolve(m, ident, kind) for m, kind, ident in over.qualifiers]
        noun = self.vocabulary.resolve(*over.type, "type")
        words = [entry.fields.get("past", entry.id) for entry in entries]
        return " ".join([*words, noun.fields.get("plural", noun.id)])

    def members(self, at: Place) -> list[str] | None:
        """The classes of the requests at a place. None when they are not known."""
        if at.request_class is not None:
            return [at.request_class]
        return self.classes.get(at.workload) if at.workload is not None else None

    def operand(self, part: Operand, at: Place) -> Result:
        if part.kind == "definition":
            assert part.target is not None
            target = self.reference(at.prefix, part.target)
            self.used.update(dict.fromkeys(self.assumptions[target]))
            self.trace[target] = None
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
            found = self.by_class(entry, at)
            if found is not None:
                return found
        fitting = self.fits(entry, at.prefix)
        if at.workload in fitting and all(ident in self.classes for ident in fitting):
            fitting = [at.workload]
        if len(fitting) != 1:
            return Gap((Missing("owner", part.name),))
        return self.attribute(entry, fitting[0])

    def measure(self, entry: Entry, owner: str | None, at: Place) -> Result:
        """A measure has a value only by a formula, which says what it assumes.

        The formula is about all requests of a workload. One class or one part of the system has
        an unknown share of them.
        """
        if "demand" in entry.fields:
            return self.demand(entry, owner, at)
        whole = at.workload if at.request_class is None and not at.part else None
        workload = owner if owner is not None else whole
        found = self.by_formula(entry, workload) if workload in self.classes else None
        if found is None:
            return Gap((Missing("measure", entry.id, owner),))
        self.used[entry.fields["assumes"]] = None
        return found

    # Demand ----------------------------------------------------------------------------

    def demand(self, entry: Entry, owner: str | None, at: Place) -> Result:
        """The rate at which operations of one verb reach an entity, by the edges to it."""
        if owner is None:
            return Gap((Missing("owner", entry.id),))
        if at.workload is None:
            return Gap((Missing("owner", ARRIVALS[1]),))
        if at.request_class is not None:  # the edges are about the requests of all classes
            return Gap((Missing("measure", entry.id, owner),))
        verb = self.vocabulary.resolve(entry.module, entry.fields["demand"], "verb")
        load = owner, (verb.module, verb.id)
        if any(prefix.startswith(at.prefix) for prefix in self.uncounted.get(load, ())):
            return Gap((Missing("times", verb.id, owner),))
        found = self.reached(at.prefix, at.workload).get(load)
        if found is None:
            return Gap((Missing("edge", verb.id, owner),))
        given, used = found
        value = self.record(given)
        if isinstance(value, Quantity):
            self.used.update(dict.fromkeys((*used, entry.fields["assumes"])))
            unit = self.vocabulary.value_unit(entry)
            return Quantity(value.base / unit.factor, unit)
        return value

    def reached(self, prefix: str, workload: str) -> dict[Load, tuple[Input, tuple[str, ...]]]:
        """Every load that the requests of a workload cause."""
        key = (prefix, workload)
        if key not in self.loads:
            seen = [link for link in self.links if link.id.startswith(prefix)]
            into: dict[Load, list[Link]] = {}
            for link in seen:
                into.setdefault(link.load, []).append(link)
            known = self.loads[key] = {}
            outer = self.trace, self.used
            for load in ordered(seen)[0]:
                self.trace, self.used = {}, {}
                given = self.load(load, into[load], workload, known)
                self.inputs[given.id] = given
                known[load] = given, tuple(self.used)
            self.trace, self.used = outer
        return self.loads[key]

    def load(self, load: Load, into: list[Link], workload: str, known: dict) -> Input:
        """The sum over the edges to one entity. Repeated calls come on top."""
        owner, (module, verb) = load
        unit = self.vocabulary.rate_unit(module, verb)
        parts = [self.edge(link, workload, known, unit) for link in into]
        if any(prefix.startswith(into[0].prefix) for prefix in self.uncounted.get(load, ())):
            gap = Gap((Missing("times", verb, owner),))
            parts = [replace(part, value=gap) for part in parts]
        retries = None
        if load[1] == CALL:
            entry = self.vocabulary.resolve(*RETRIES, "attribute")
            if (owner, *RETRIES) in self.stated:
                self.trace = {}
                retries = self.attribute(entry, owner)
                self.used[f"Calls are repeated as often as the retry share of {owner} permits."] = (
                    None
                )
        if len(parts) == 1 and retries is None:
            return parts[0]
        for part in parts:
            self.inputs[part.id] = part
        total = self.apply("plus", [part.value for part in parts])
        text = "the sum over its sentences" if len(parts) > 1 else "its sentence"
        inputs = tuple(part.id for part in parts)
        if retries is not None:
            inputs += tuple(self.trace)
            text += f" * (1 + {{{RETRIES[1]}}})"
            if isinstance(retries, Quantity) and isinstance(total, Quantity):
                total = bounded(Quantity(total.value * (1 + retries.base), unit))
            elif isinstance(retries, Gap) and not (
                isinstance(total, Quantity) and total.value == 0
            ):
                total = self.apply("plus", [total, retries])
        name = f"{owner}/{module}:load:{verb}@{workload}"
        by = "the Dependency blocks"
        return Input(name, parts[0].name, owner, total, None, text, inputs=inputs, by=by)

    def edge(self, link: Link, workload: str, known: dict, unit: Unit) -> Input:
        """What one sentence adds: the rate of its subject, times how often each member acts."""
        self.trace = {}
        edge, owner = link.edge, link.load[0]
        module, verb = link.load[1]
        noun = unit.symbol.partition("/")[0] if unit.symbol != "times/second" else verb
        if link.id in self.conditional_edges:
            value: Result = Gap((Missing("condition", verb, owner),))
        else:
            value = self.arriving(link, workload, known)
        factor = Quantity(edge.multiplicity)
        parts: Result = Quantity(1)
        nothing = isinstance(value, Quantity) and value.value == 0
        if edge.each is not None and not nothing:
            each = self.vocabulary.resolve(*edge.each, "type")
            counting = self.vocabulary.counting(each, self.types[owner])
            assert counting is not None  # the model stage checked it
            parts = self.attribute(counting, owner)
        if isinstance(value, Quantity) and isinstance(parts, Quantity):
            value = bounded(Quantity(value.base * factor.value * parts.base, unit))
        else:
            value = self.apply("plus", [v for v in (value, parts) if isinstance(v, Gap)])
        if edge.conditions:
            words = [self.vocabulary.resolve(m, i, k) for m, k, i in edge.conditions]
            names = " and ".join(w.fields.get("past", w.id) for w in words)
            self.used[f"The scenario is {names}."] = None
        return Input(
            f"{link.id}@{workload}",
            noun,
            owner,
            value,
            inputs=tuple(self.trace),
            stated=link.id,
            source=edge.source,
        )

    def arriving(self, link: Link, workload: str, known: dict) -> Result:
        """The rate of the subject of an edge. Another workload than this one gives zero."""
        of = link.edge.members
        name = self.reference(link.prefix, of.name) if of.name is not None else None
        if link.follows in known:
            given, used = known[link.follows]
            self.used.update(dict.fromkeys(used))
            return self.record(given)
        unknown = Gap((Missing("population", self.population(of), name),))
        if of.type != REQUEST:
            return unknown
        is_class = name is not None and self.vocabulary.is_kind(self.types[name], *CLASS)
        if name is not None:
            own = self.enclosing(name, WORKLOAD) if is_class else name
            if own not in self.classes:  # another entity, or a class that no workload declares
                return unknown
            if own != workload:
                return Quantity(0)
        if of.qualifiers not in POPULATIONS:
            return unknown
        if "performance" not in self.vocabulary.modules:
            return Gap((Missing("attribute", ARRIVALS[1], workload),))
        rate = self.attribute(self.vocabulary.resolve(*ARRIVALS, "attribute"), workload)
        if POPULATIONS[of.qualifiers] is not None:  # admitted requests
            self.used[self.vocabulary.resolve(*ADMITTED, "measure").fields["assumes"]] = None
        if not is_class:
            return rate
        share = self.attribute(self.vocabulary.resolve(*PROBABILITY, "attribute"), name)
        if isinstance(rate, Quantity) and isinstance(share, Quantity):
            return bounded(Quantity(rate.base * share.base, rate.unit))
        return self.apply("plus", [v for v in (rate, share) if isinstance(v, Gap)])

    def by_class(self, entry: Entry, at: Place) -> Result | None:
        """The value for each class. None when the attribute is that of another entity here.

        An attribute that a workload can have too holds for each class that states no other value.
        """
        key = (at.prefix, at.workload, at.request_class, entry.module, entry.id)
        if key not in self.per_class:
            outer, self.trace = self.trace, {}
            self.per_class[key] = self.each_class(entry, at), tuple(self.trace)
            self.trace = outer
        found, inputs = self.per_class[key]
        self.trace.update(dict.fromkeys(inputs))
        return found

    def each_class(self, entry: Entry, at: Place) -> Result | None:
        members = self.members(at) or []
        others = self.fits(entry, at.prefix)
        own = {i for i in members if (i, entry.module, entry.id) in self.stated}
        if self.vocabulary.formula(entry) is not None:
            own = set(members)
        if not own and others:
            return None
        if not members:
            return Gap((Missing("owner", entry.id),))
        above = at.workload if at.workload in others else None
        found = []
        for ident in members:
            owner = above if ident not in own and above is not None else ident
            found.append((ident, self.attribute(entry, owner)))
        gaps = [value for _, value in found if isinstance(value, Gap)]
        return self.apply("plus", [*gaps]) if gaps else ByClass(tuple(found))

    def fits(self, entry: Entry, prefix: str) -> list[str]:
        """The entities that can have an attribute, without the classes that it describes.

        An expression of a specification does not see the entities of its profile.
        """
        key = (prefix, entry.module, entry.id)
        if key not in self.fitting:
            nouns, accepts = self.vocabulary.nouns, self.vocabulary.accepts
            kinds = set(self.types.values())
            kinds = {k for k in kinds if any(accepts(entry, "of", n) for n in nouns(k))}
            if self.vocabulary.describes_class(entry):
                kinds = {k for k in kinds if not self.vocabulary.is_kind(k, *CLASS)}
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
        if value is not None:
            symbol = value.symbol
            quantity = value.quantity
            if symbol is not None:
                quantity = self.vocabulary.symbol_quantity(entry, symbol)
            if quantity is not None:
                stated, source = self.sources[key]
                name = self.input_id(entry, owner)
                return self.record(
                    Input(name, entry.id, owner, quantity, symbol, stated=stated, source=source)
                )
        return self.by_formula(entry, owner) or Gap((Missing("attribute", entry.id, owner),))

    def holds_under_condition(self, owner: str, entry: Entry) -> bool:
        return (owner, entry.module, entry.id) in self.conditional

    @staticmethod
    def input_id(entry: Entry, owner: str) -> str:
        return f"{owner}/{entry.module}:{entry.kind}:{entry.id}"

    def by_formula(self, entry: Entry, owner: str) -> Result | None:
        """What the formula of a term gives for an owner, whatever the document states."""
        formula = self.vocabulary.formula(entry)
        if formula is None:
            return None
        key = (owner, entry.module, entry.kind, entry.id)
        if key not in self.computed:
            outer, self.trace = self.trace, {}
            found = self.formula(formula, entry, owner)
            if isinstance(found, Quantity):  # in the unit that the attribute has
                found = canonical(Registry().narrow(found, self.vocabulary.value_unit(entry)))
            text, assumes = entry.fields["formula"], entry.fields.get("assumes")
            name, inputs = self.input_id(entry, owner), tuple(self.trace)
            self.computed[key] = Input(name, entry.id, owner, found, None, text, assumes, inputs)
            self.trace = outer
        return self.record(self.computed[key])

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
        gaps = [operand for operand in operands if isinstance(operand, Gap)]
        gap = Gap(
            tuple(dict.fromkeys(m for g in gaps for m in g.missing)),
            tuple(dict.fromkeys(u for g in gaps for u in g.undefined)),
        )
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

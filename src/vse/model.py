"""The semantic model of SPEC.md section 8.

The parser's trees become typed nodes that refer to each other by ID. Nodes are immutable.
Every node knows the sentence it comes from. A kind of node is added with the sentence form
that fills it: S1 gives Attribute, S2 gives Relation, S3, S4, S5, S7, S8 and
S9 give Requirement, S6 gives Definition, S16 gives Scope, S17 gives Edge.

A node ID is the path of enclosing blocks, each as type and name, then the form and an ordinal
among the sentences of that form in the block: `workload "Mix"/S1.2`. A name holds no double
quote, so a path cannot be read in two ways. In the model of a profile, the ID of a node of its
specification begins with `specification/`.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

from vse import grammar
from vse.definitions import Definitions, Draft, misdescribed
from vse.diagnostics import Diagnostic, Span
from vse.document import HANDLERS, PROFILE, Document, Node, span_of
from vse.force import DECLARATION, LATER, OBLIGATION, force
from vse.modules import CLASS, WORKLOAD, Module, Vocabulary
from vse.names import Declaration, Names
from vse.relations import (
    Block,
    Entities,
    Population,
    Problem,
    Reader,
    Statement,
    population,
)
from vse.thresholds import Attainment, Effect, Growth, Place, Stop, Threshold, Under
from vse.thresholds import Reader as Limits
from vse.units import Unit, canonical_digits
from vse.values import Operand, Value, canonical

SCENARIO = grammar.SCENARIO


@dataclass(frozen=True)
class Source:
    """Where a node comes from. It is not part of the meaning of the node."""

    span: Span
    text: str  # the words of the sentence or header, without its layout


@dataclass(frozen=True)
class Entity:
    """A named block, root or one-line declaration."""

    id: str
    type: str  # a type noun in its base form; every block kind is one
    name: str
    parent: str | None
    scope: str | None  # the Scope that holds in the block: its own or an inherited one
    binds: tuple[str, str] | None  # (type noun, variable) of a flow
    source: Source = field(compare=False)

    @property
    def depends_on(self) -> tuple[str, ...]:
        return tuple(i for i in (self.parent, self.scope) if i is not None)


@dataclass(frozen=True)
class Attribute:
    """S1: the owner has this value."""

    id: str
    module: str
    name: str  # base form of the vocabulary term
    owner: str
    value: Value
    source: Source = field(compare=False)

    @property
    def depends_on(self) -> tuple[str, ...]:
        return (self.owner,)


@dataclass(frozen=True)
class Scope:
    """S16: the workload, and perhaps one of its classes, under which a block holds."""

    id: str
    verb: str
    block: str | None  # None for the unnamed block of the document
    request_class: str | None
    workload: str
    source: Source = field(compare=False)

    @property
    def depends_on(self) -> tuple[str, ...]:
        return tuple(i for i in (self.request_class, self.workload) if i is not None)


@dataclass(frozen=True)
class Total:
    function: str  # "sum" or "mean"
    operand: Expression
    over: Population


@dataclass(frozen=True)
class Operation:
    """One operator, applied from left to right."""

    operator: str
    operands: tuple[Expression, ...]


Expression = Value | Operand | Total | Operation


@dataclass(frozen=True)
class Definition:
    """S6: a term, what it belongs to, and the expression it stands for."""

    id: str
    term: str
    owner: str | None
    expression: Expression
    unit: Unit  # inferred, with factor one; percent stays percent
    depends_on: tuple[str, ...]
    source: Source = field(compare=False)


@dataclass(frozen=True)
class Relation:
    """S2: a statement about the designated configuration."""

    id: str
    statement: Statement
    depends_on: tuple[str, ...]
    source: Source = field(compare=False)


# What an operation acts on, and its verb: the calls to a service.
Load = tuple[str, tuple[str, str]]


@dataclass(frozen=True)
class Edge:
    """S17: each member of the subject uses the destination this many times."""

    id: str
    statement: Statement
    destination: str
    multiplicity: int
    each: tuple[str, str] | None  # the parts of the destination that each get it
    conditions: tuple[tuple[str, str, str], ...]  # qualifiers of the scenario that it assumes
    depends_on: tuple[str, ...]
    source: Source = field(compare=False)

    @property
    def load(self) -> Load:
        return self.destination, self.statement.verb

    @property
    def members(self) -> Population:
        return self.statement.subject.of

    @property
    def follows(self) -> Load | None:
        """The operations that cause this one: `Each "Shard" call reads ...`."""
        of = self.members
        return (of.name, of.type) if of.name is not None and not of.qualifiers else None


@dataclass(frozen=True)
class Equality:
    """S1 as an obligation: the attribute has this value in every reachable state."""

    module: str
    name: str
    owner: str
    value: Value


@dataclass(frozen=True)
class Requirement:
    """S3 to S5 and S7 to S9, and S1 and S2 in a block about every reachable state (SPEC.md 6.2).

    `no X may` is stored as `every X must not`.
    """

    id: str
    force: str  # obligation, prohibition or permission
    scope: str | None  # the Scope that holds in its block
    under: Under | None  # a scope that no Scope node states: `Under X,` or the workload around
    predicate: Statement | Equality | Threshold | Attainment | Effect | Growth
    depends_on: tuple[str, ...]
    source: Source = field(compare=False)


@dataclass(frozen=True)
class Unparsed:
    """Text whose meaning is not modeled yet. It is part of the model, so that changing the
    text changes the content hash."""

    id: str
    what: str  # "sentence" or "header"
    text: str
    source: Source = field(compare=False)


@dataclass(frozen=True)
class Model:
    layer: str
    name: str | None  # of the root; None for a fragment
    evaluates: str | None  # the system that a profile names
    specification: Model | None  # of a profile; None when there is no file to read it from
    modules: tuple[Module, ...]  # imported or required, sorted by name
    entities: tuple[Entity, ...]
    attributes: tuple[Attribute, ...]
    relations: tuple[Relation, ...]
    definitions: tuple[Definition, ...]
    edges: tuple[Edge, ...]
    requirements: tuple[Requirement, ...]
    scopes: tuple[Scope, ...]
    unparsed: tuple[Unparsed, ...]

    def values(self) -> list[tuple[str, Attribute | Equality]]:
        """Each value that an S1 sentence states, with its ID: facts first, then obligations."""
        out: list[tuple[str, Attribute | Equality]] = [(a.id, a) for a in self.attributes]
        return out + [
            (r.id, r.predicate) for r in self.requirements if isinstance(r.predicate, Equality)
        ]


# ---------------------------------------------------------------------------
# IDs


def type_of(node: Node) -> str:
    """The type of a named block, as `vse.names` records it."""
    kind = node.kind or ""
    return kind if node.vocabulary_type else kind.lower()


ABOVE = "specification/"  # before the IDs of a specification, in the model of its profile


class _Paths:
    """IDs of blocks. A path is built from the path above it, without recursion."""

    def __init__(self, here: set[int]) -> None:
        self._here = here
        self._known: dict[int, str] = {}
        self._handlers: dict[int, int] = {}  # ordinal among the handlers of one kind in a block

    def of(self, node: Node | None) -> str | None:
        """None stands for the unnamed block of the document."""
        if node is None:
            return None
        chain = []
        while node is not None and id(node) not in self._known:
            chain.append(node)
            node = node.parent
        path = self._known[id(node)] if node is not None else None
        for block in reversed(chain):
            own = self._own(block)
            if path is None and id(block) not in self._here:
                own = ABOVE + own
            path = f"{path}/{own}" if path else own
            self._known[id(block)] = path
        return path

    def _own(self, node: Node) -> str:
        if node.kind not in HANDLERS:
            return f'{type_of(node)} "{node.name}"'
        if id(node) not in self._handlers:
            counts: Counter[str | None] = Counter()
            for sibling in node.parent.children if node.parent else [node]:
                counts[sibling.kind] += 1
                self._handlers[id(sibling)] = counts[sibling.kind]
        return f"{node.kind.lower()}.{self._handlers[id(node)]}"


def named_block(node: Node) -> Node | None:
    """The nearest enclosing block with a name. `On` and `Repeat` have the subject of theirs."""
    return next((a for a in node.ancestors() if a.kind not in HANDLERS), None)


# ---------------------------------------------------------------------------
# Building


class _Builder:
    def __init__(
        self,
        document: Document,
        names: Names,
        parsed: list[grammar.Parsed],
        specification: Model | None,
        above: list[grammar.Parsed],
    ) -> None:
        self.document = document
        self.vocabulary: Vocabulary = document.vocabulary
        self.parsed = parsed
        self.diagnostics: list[Diagnostic] = []
        self.here = {id(n) for n in document.walk()}  # declarations of this file
        self.paths = _Paths(self.here)
        self.attributes: dict[tuple[str, str, str], Attribute] = {}  # by owner, module, name
        # The ID and line of each S1 sentence, also of one that is an obligation.
        self.values: dict[tuple[str, str, str], tuple[str, int]] = {}
        self.scopes: dict[str | None, Scope] = {}  # by block
        self.names = names
        self.above = specification
        self.above_parsed = above
        self.terms = Definitions(self.vocabulary, self.owner_id)
        self.nodes: dict[str, Node] = {}  # sentences of the definitions, by ID
        self.definitions: list[Definition] = []
        self.relations: list[Relation] = []
        self.edges: list[Edge] = []
        self.counted: dict[str, tuple[str, grammar.Entry]] = {}  # attributes that edges use
        self.loads: dict[Load, list[str]] = {}  # IDs of the edges, by what they use
        self.constraints: list[tuple[Node, str, str, Statement | Equality | None, list[str]]] = []
        self.limits: dict[str, grammar.Limiting] = {}
        self.requirements: list[Requirement] = []
        self.stopped: list[Node] = []  # sentences that use something with a diagnostic
        # Blocks with a scope sentence that is wrong, or not parsed yet: then with its node.
        self.unscoped: dict[str | None, Node | None] = {}
        self.holds: dict[str | None, str | None] = {}  # the scope in each block
        self.unparsed: list[Unparsed] = []
        self.ordinals: Counter[tuple[str | None, str]] = Counter()

    def run(self) -> list[Entity]:
        for known in self.above.definitions if self.above is not None else ():
            owner = ABOVE + known.owner if known.owner is not None else None
            words = tuple(known.term.split(" "))
            self.terms.add(Draft(ABOVE + known.id, words, owner, None, known.unit))
        for parsed in self.above_parsed:
            if parsed.tree is None:
                self.unread(parsed)
        for parsed in self.parsed:
            node, tree = parsed.sentence.node, parsed.tree
            if tree is None:
                self.unread(parsed)
            if parsed.sentence.terms[0].text.lower() in ("applies to", "evaluate under"):
                # Until `scope` accepts it.
                waits = node if parsed.pending else None
                self.unscoped[self.paths.of(named_block(node))] = waits
            if isinstance(tree, grammar.AttributeSentence):
                self.attribute(node, tree, parsed.sentence.terms[0].tokens)
            elif isinstance(tree, grammar.RelationSentence):
                self.relation(node, tree)
            elif isinstance(tree, grammar.Limiting):
                ident = self.sentence_id(node, tree.form)
                self.limits[ident] = tree  # read when all scopes and definitions are known
                self.constraints.append((node, ident, self.force(node, tree), None, []))
            elif isinstance(tree, grammar.DefinitionSentence):
                self.definition(node, tree)
            elif isinstance(tree, grammar.ScopeSentence):
                self.scope(node, tree)
            elif isinstance(tree, grammar.EdgeSentence):
                self.edge(node, tree)
            elif parsed.pending:
                self.later(node, "sentence")
        for node in self.document.walk():
            if node.kind in HANDLERS and not node.rejected:
                self.later(node, "header")
        self.connect()
        for draft in self.terms.resolve():
            self.definitions.append(self.defined(draft))
        entities = self.entities()
        self.require()
        self.diagnostics += self.terms.diagnostics
        return entities

    def report(self, cls: str, tokens: tuple, message: str, hint: str | None = None) -> None:
        self.diagnostics.append(Diagnostic(cls, span_of(list(tokens)), message, hint))

    def sentence_id(self, node: Node, form: str) -> str:
        block = self.paths.of(node if node.form == "declaration" else node.parent)
        self.ordinals[block, form] += 1
        own = f"{form}.{self.ordinals[block, form]}"
        return f"{block}/{own}" if block else own

    def later(self, node: Node, what: str) -> None:
        ident = self.paths.of(node) if what == "header" else self.sentence_id(node, "unparsed")
        # In the form that the formatter gives them, so that formatting keeps the hash.
        text = " ".join(
            canonical_digits(t.text) if t.kind == "NUMBER" else t.text for t in node.item.tokens
        )
        self.unparsed.append(Unparsed(ident or "", what, text, _source(node)))

    # S1 --------------------------------------------------------------------------------

    def attribute(self, node: Node, tree: grammar.AttributeSentence, term: tuple) -> None:
        ident = self.sentence_id(node, "S1")
        if tree.owner is not None:
            declaration = tree.owner.declaration
            owner, kind, at = declaration.node, declaration.type, tree.owner.tokens
            if id(owner) not in self.here:
                message = f"a profile cannot set an attribute of {tree.owner}"
                hint = "State the value in the specification."
                self.report("Conflict", at, message, hint)
                return
        else:
            block = named_block(node)
            if block is None:
                message = f"nothing says what has the attribute '{tree.attribute.id}'"
                types = " or ".join(tree.attribute.fields["of"])
                self.report("Incomplete", term, message, f"Which {types} is it?")
                return
            owner, kind, at = block, type_of(block), term
        if not self.fits(tree.attribute, kind):
            types = " or ".join(tree.attribute.fields["of"])
            message = f"'{tree.attribute.id}' is an attribute of {types}, not of {kind}"
            self.report("TypeError", at, message)
            return
        owner_id = self.paths.of(owner) or ""
        commits = self.force(node, tree)
        if commits is None:
            return
        key = (owner_id, tree.attribute.module, tree.attribute.id)
        if key in self.values:
            line = self.values[key][1]
            message = f"'{tree.attribute.id}' of {kind} \"{owner.name}\" is already stated"
            self.report("Conflict", term, f"{message} on line {line}")
            return
        self.values[key] = (ident, _source(node).span.line)
        if commits == OBLIGATION:
            entry = tree.attribute
            equality = Equality(entry.module, entry.id, owner_id, self.value(tree))
            self.constraints.append((node, ident, commits, equality, [owner_id]))
            return
        self.attributes[key] = Attribute(
            ident,
            tree.attribute.module,
            tree.attribute.id,
            owner_id,
            self.value(tree),
            _source(node),
        )

    def fits(self, attribute: grammar.Entry, kind: str) -> bool:
        nouns = self.vocabulary.nouns(kind)
        return any(self.vocabulary.accepts(attribute, "of", noun) for noun in nouns)

    def value(self, tree: grammar.AttributeSentence) -> Value:
        if isinstance(tree.value, grammar.Symbol):
            return Value(symbol=tree.value.name)
        assert isinstance(tree.value, grammar.Amount)  # the parser stage checked the value
        # A general count becomes the specific one: `2048 tokens` of an input length.
        unit = self.vocabulary.value_unit(tree.attribute)
        return Value(canonical(self.vocabulary.registry.narrow(tree.value.quantity, unit)))

    def force(self, node: Node, tree: grammar.Tree) -> str | None:
        """The force by SPEC.md 6.2. Reports a sentence whose force is decided later."""
        around = node if node.form == "declaration" else named_block(node)
        found = force(tree, around.kind if around is not None else None)
        if found is None:
            message = f"a sentence without 'must' or 'may' in a {around.kind} block"
            message += f" is planned for {LATER[around.kind]}"
            self.report("Unsupported", tuple(node.body), message)
        return found

    # S2 and S5 ---------------------------------------------------------------------------

    def relation(self, node: Node, tree: grammar.RelationSentence) -> None:
        ident = self.sentence_id(node, tree.form)
        read = self.statement(node, tree)
        if read is None:
            return
        statement, needs = read
        commits = self.force(node, tree)
        if commits is None:
            return
        if commits == DECLARATION:
            self.relations.append(Relation(ident, statement, tuple(needs), _source(node)))
        else:
            self.constraints.append((node, ident, commits, statement, needs))

    def statement(
        self, node: Node, tree: grammar.RelationSentence
    ) -> tuple[Statement, list[str]] | None:
        """The meaning of a relation and the IDs it names. None after a diagnostic."""
        around = node if node.form == "declaration" else named_block(node)
        block = None
        if around is not None:
            nouns = tuple(self.vocabulary.nouns(type_of(around)))
            variables = tuple(
                (b.variable[1], b.variable[0], self.paths.of(b) or "")
                for b in node.ancestors()
                if b.variable is not None
            )
            block = Block(
                self.paths.of(around) or "",
                nouns,
                around.vocabulary_type,
                variables,
                around is node,
            )
        reader = Reader(self.vocabulary, lambda r: self.paths.of(r.declaration.node) or "", block)
        try:
            statement = reader.read(tree)
        except Problem as problem:
            self.diagnostics.append(problem.diagnostic)
            return None
        return statement, list(reader.needs)

    # S17 -------------------------------------------------------------------------------

    def edge(self, node: Node, tree: grammar.EdgeSentence) -> None:
        ident = self.sentence_id(node, tree.form)
        if tree.conditions is not None:
            message = misdescribed(self.vocabulary, tree.conditions)
            if message is not None:
                self.report("TypeError", tree.conditions.tokens, message)
                return
        read = self.statement(node, tree.relation)
        if read is None:
            return
        statement, needs = read
        after = [statement.object, *(argument for _, argument in statement.arguments)]
        named = [i for part in after if isinstance(part, Entities) for i in part.ids]
        named = list(dict.fromkeys(named))
        if not named:
            message = "this sentence does not name what is used"
            self.report("Incomplete", tuple(node.body), message, "Write a declared name.")
            return
        if len(named) > 1:
            message = f"this sentence names several things that can be used: {', '.join(named)}"
            hint = "Write one sentence for each."
            self.report("Ambiguous", tuple(node.body), message, hint)
            return
        each = tree.each
        if each is not None:
            whole = tree.relation.object.refs[0].declaration
            counting = self.vocabulary.counting(each, whole.type)
            if counting is None:
                plural = each.fields.get("plural", each.id)
                message = f"no attribute says how many {plural} a {whole.type} has"
                self.report("TypeError", tree.relation.object.tokens, message)
                return
            self.counted[ident] = (named[0], counting)
        found = Edge(
            ident,
            statement,
            named[0],
            tree.times,
            (each.module, each.id) if each is not None else None,
            tuple((q.module, q.kind, q.id) for q in tree.conditions.qualifiers)
            if tree.conditions is not None
            else (),
            tuple(needs),
            _source(node),
        )
        self.edges.append(found)

    def connect(self) -> None:
        """Complete what each edge depends on, when every sentence has been read."""
        for known in self.above.edges if self.above is not None else ():
            load = (ABOVE + known.destination, known.statement.verb)
            self.loads.setdefault(load, []).append(ABOVE + known.id)
        for edge in self.edges:
            self.loads.setdefault(edge.load, []).append(edge.id)
        for at, edge in enumerate(self.edges):
            needs = dict.fromkeys(edge.depends_on)
            if edge.id in self.counted:
                needs[self.stated(*self.counted[edge.id])] = None
            needs.update(dict.fromkeys(self.loads.get(edge.follows, ())))
            needs.pop(None, None)
            self.edges[at] = replace(edge, depends_on=tuple(needs))

    def require(self) -> None:
        """The requirements, in the order of the document."""
        known = (d for several in self.names.declarations.values() for d in several)
        self.declared = {self.paths.of(d.node) or "": d for d in known}
        for node, ident, commits, statement, needs in self.constraints:
            block = named_block(node)
            place, waits = self.place(block)
            if statement is None:
                tree = self.limits[ident]
                if place is None and tree.under is None:
                    if waits is not None:
                        self.await_scope(waits)
                    self.stopped.append(node)
                    continue
                place = place or Place(None, False, self.entity_of(block))
                reader = Limits(
                    self.vocabulary,
                    self.terms,
                    lambda d: self.paths.of(d.node) or "",
                    self.declared.get,
                    self.under,
                    lambda part, into: self.operand(
                        part, self.terms.find(part) if part.entry is None else None, into
                    ),
                    place,
                    self.members,
                )
                try:
                    under, predicate = reader.read(tree)
                except Problem as problem:
                    self.diagnostics.append(problem.diagnostic)
                    continue
                except Stop:
                    self.stopped.append(node)
                    continue
                needs = list(reader.needs)
            else:
                if waits is not None:
                    self.await_scope(waits)
                alone = self.class_alone(block) if place and place.under is None else None
                if alone is not None:
                    self.report("Incomplete", tuple(node.body), f"no workload declares {alone}")
                predicate = statement
                under = place.under if place is not None and not place.stated else None
                needs = [*needs, *(under.ids if under is not None else ())]
            scope = None
            if place is not None and place.stated:
                scope = self.holds.get(self.paths.of(block))
            needs = tuple(dict.fromkeys([*needs, scope] if scope is not None else needs))
            self.requirements.append(
                Requirement(ident, commits, scope, under, predicate, needs, _source(node))
            )

    def place(self, block: Node | None) -> tuple[Place | None, Node | None]:
        """The scope around a sentence. None when it is wrong, or not parsed yet: then with it.

        A workload or a class is also the scope of what stands inside it (SPEC.md 5.3).
        """
        entity = self.entity_of(block)
        around = block
        while True:
            path = self.paths.of(around)
            if path in self.scopes:
                scope = self.scopes[path]
                return Place(Under(scope.request_class, scope.workload), True, entity), None
            if path in self.unscoped:
                return None, self.unscoped[path]
            if around is None:
                return Place(None, False, entity), None
            if self.scoping(type_of(around)) and path not in self.declared:
                return None, None  # its header has a diagnostic
            if self.scoping(type_of(around)):
                found = self.workload_of(around)
                if found is not None:
                    return Place(found, False, entity), None
            around = named_block(around)
            if around is None:
                return Place(None, False, entity), None

    def members(self, kind: grammar.Entry) -> list[Declaration]:
        """The declared entities of a type, sorted by ID."""
        if self.names.uncertain:
            raise Stop  # a declaration with a diagnostic may be one of them
        found = sorted(self.declared.items())
        return [d for _, d in found if self.vocabulary.is_a(d.type, kind)]

    def class_alone(self, block: Node | None) -> str | None:
        """A class around a sentence, when no workload is around it."""
        while block is not None:
            if self.vocabulary.is_kind(type_of(block), *CLASS):
                return f'{type_of(block)} "{block.name}"'
            block = named_block(block)
        return None

    def await_scope(self, node: Node) -> None:
        message = "this scope is not parsed yet, and other sentences of the block need it"
        found = Diagnostic("Incomplete", span_of(node.item.tokens), message)
        if found not in self.diagnostics:
            self.diagnostics.append(found)

    def scoping(self, kind: str) -> bool:
        return any(self.vocabulary.is_kind(kind, *k) for k in (WORKLOAD, SCENARIO, CLASS))

    def workload_of(self, node: Node) -> Under | None:
        """A workload, a scenario, or a class with the nearest workload that declares it."""
        ident = self.paths.of(node) or ""
        if not self.vocabulary.is_kind(type_of(node), *CLASS):
            return Under(None, ident)
        for block in node.ancestors():
            if any(self.vocabulary.is_kind(type_of(block), *k) for k in (WORKLOAD, SCENARIO)):
                return Under(ident, self.paths.of(block) or "")
        return None

    def entity_of(self, block: Node | None) -> Declaration | None:
        """The entity that a block declares, if it declares one."""
        if block is None or not block.vocabulary_type or block.name is None:
            return None
        return Declaration(type_of(block), block.name, block)

    # S6 --------------------------------------------------------------------------------

    def owner_id(self, ref: grammar.Ref | None) -> str | None:
        return self.paths.of(ref.declaration.node) if ref is not None else None

    def unread(self, parsed: grammar.Parsed) -> None:
        """Remember a definition that has no tree, with its owner if that can be read."""
        node = parsed.sentence.node
        words = self.names.terms_of.get(id(node))
        if words is None:
            return
        state = "pending" if parsed.pending else "reported"
        term = grammar.defined_term(parsed.sentence, self.vocabulary)
        if term is None:
            self.terms.unclear[words] = state
            return
        line = node.item.line if id(node) in self.here else None
        owner = self.owner_id(term.owner)
        self.terms.add(Draft("", words, owner, None, state=state, line=line))

    def definition(self, node: Node, tree: grammar.DefinitionSentence) -> None:
        ident = self.sentence_id(node, "S6")
        self.nodes[ident] = node
        words = self.names.terms_of.get(id(node), tree.term.words)
        owner = self.owner_id(tree.term.owner)
        self.terms.add(Draft(ident, words, owner, tree, line=node.item.line))

    def account(self) -> None:
        """No sentence may be missing from the model without a diagnostic."""
        if self.diagnostics:
            return
        modeled = {d.id for d in self.definitions}
        lost = [n for ident, n in self.nodes.items() if ident not in modeled] + self.stopped
        if lost:
            message = "the meaning of this sentence cannot be determined"
            self.report("Incomplete", tuple(lost[0].body), message)

    def defined(self, draft: Draft) -> Definition:
        needs: dict[str, None] = {draft.owner: None} if draft.owner is not None else {}
        expression = self.expression(draft.uses, draft.tree.expression, needs)
        return Definition(
            draft.id,
            draft.term,
            draft.owner,
            expression,
            draft.unit,
            tuple(needs),
            _source(self.nodes[draft.id]),
        )

    def expression(
        self, uses: dict[int, Draft], part: grammar.Expression, needs: dict[str, None]
    ) -> Expression:
        """The expression with IDs in place of names. Collects in `needs` what it depends on."""
        if isinstance(part, grammar.Amount):
            return Value(canonical(part.quantity))
        if isinstance(part, grammar.Operation):
            operands = tuple(self.expression(uses, p, needs) for p in part.operands)
            return Operation(part.operator, operands)
        if isinstance(part, grammar.Total):
            name = self.owner_id(part.over.name)
            if name is not None:
                needs[name] = None
            over = population(part.over, name)
            return Total(part.function, self.expression(uses, part.operand, needs), over)
        return self.operand(part, uses.get(id(part)), needs)

    def operand(self, part: grammar.Named, target: Draft | None, needs: dict[str, None]) -> Operand:
        if target is not None:
            needs[target.id] = None
            return Operand("definition", target.id, None, target.term, target.owner)
        owner = self.owner_id(part.owner)
        if owner is not None:
            needs[owner] = None
            stated = self.stated(owner, part.entry)
            if stated is not None:
                needs[stated] = None
            if "demand" in part.entry.fields:
                verb = self.vocabulary.resolve(
                    part.entry.module, part.entry.fields["demand"], "verb"
                )
                load = (owner, (verb.module, verb.id))
                needs.update(dict.fromkeys(self.loads.get(load, ())))
        return Operand(part.entry.kind, None, part.entry.module, part.entry.id, owner)

    def stated(self, owner: str, entry: grammar.Entry) -> str | None:
        """The ID of the S1 sentence that gives this attribute a value."""
        key = (owner, entry.module, entry.id)
        if key in self.values:
            return self.values[key][0]
        for ident, known in self.above.values() if self.above is not None else ():
            if (ABOVE + known.owner, known.module, known.name) == key:
                return ABOVE + ident
        return None

    # S16 -------------------------------------------------------------------------------

    def scope(self, node: Node, tree: grammar.ScopeSentence) -> None:
        ident = self.sentence_id(node, "S16")
        part, target = tree.part, tree.target
        workload = target.declaration
        if part is None and self.is_class(workload):
            around = named_block(workload.node)
            hint = None
            if around is not None:
                verb = tree.verb[0].upper() + tree.verb[1:]
                hint = f'{verb} "{workload.name}" in "{around.name}".'
            message = f"{target} needs its workload"
            self.report("Incomplete", target.tokens, message, hint)
            return
        if not any(self.vocabulary.is_kind(workload.type, *k) for k in (WORKLOAD, SCENARIO)):
            self.report("TypeError", target.tokens, f"{target} is not a workload")
            return
        if part is not None:
            if not self.is_class(part.declaration):
                self.report("TypeError", part.tokens, f"{part} is not a class of requests")
                return
            if not any(a is workload.node for a in part.declaration.node.ancestors()):
                message = f"{target} does not declare {part}"
                self.report("Incomplete", part.tokens, message)
                return
        block = self.paths.of(named_block(node))
        if block in self.scopes:
            line = self.scopes[block].source.span.line
            message = f"this block already has a scope, on line {line}"
            hint = "Use one block for each scope."
            self.report("Conflict", tuple(node.body), message, hint)
            return
        self.unscoped.pop(block, None)
        self.scopes[block] = Scope(
            ident,
            tree.verb,
            block,
            self.paths.of(part.declaration.node) if part else None,
            self.paths.of(workload.node) or "",
            _source(node),
        )

    def under(self, ref: grammar.Ref) -> Under:
        """A workload, a scenario or a class by itself. A class belongs to one workload."""
        if not self.scoping(ref.declaration.type):
            raise Problem("TypeError", ref.tokens, f"{ref} is not a workload")
        found = self.workload_of(ref.declaration.node)
        if found is None:
            raise Problem("Incomplete", ref.tokens, f"no workload declares {ref}")
        return found

    def is_class(self, declaration: Declaration) -> bool:
        return self.vocabulary.is_kind(declaration.type, *CLASS)

    # Entities --------------------------------------------------------------------------

    def entities(self) -> list[Entity]:
        own = {block: s.id for block, s in self.scopes.items() if block is not None}
        holds = self.holds
        holds[None] = self.scopes[None].id if None in self.scopes else None
        out = []
        for node in self.document.walk():  # a block comes before the blocks inside it
            named = node.form in ("root", "header", "declaration") and node.kind not in HANDLERS
            if not named or node.rejected or node.name is None:
                continue
            ident = self.paths.of(node) or ""
            parent = self.paths.of(named_block(node))
            holds[ident] = own.get(ident) or (holds.get(parent) if parent else None)
            out.append(
                Entity(
                    ident,
                    type_of(node),
                    node.name,
                    parent,
                    holds[ident],
                    node.variable,
                    _source(node),
                )
            )
        return out


def _source(node: Node) -> Source:
    return Source(span_of(node.item.tokens), node.item.words())


def build(
    document: Document,
    names: Names,
    parsed: list[grammar.Parsed],
    specification: Model | None = None,
    above: list[grammar.Parsed] | None = None,
    *,
    clean: bool = True,
) -> tuple[Model, list[Diagnostic]]:
    """The model, and what is wrong with it. The caller drops a model with a diagnostic.

    `clean` says that no earlier stage reported anything. Then a sentence that cannot be
    modeled has no diagnostic yet.
    """
    builder = _Builder(document, names, parsed, specification, above or [])
    entities = builder.run()
    if clean:
        builder.account()
    modules = document.vocabulary.modules
    model = Model(
        "profile" if document.layer == PROFILE else "specification",
        document.root.name if document.root is not None else None,
        document.root.target if document.root is not None else None,
        specification,
        tuple(modules[name] for name in sorted(modules)),
        tuple(entities),
        tuple(builder.attributes.values()),
        tuple(builder.relations),
        tuple(builder.definitions),
        tuple(builder.edges),
        tuple(builder.requirements),
        tuple(builder.scopes.values()),
        tuple(builder.unparsed),
    )
    return model, builder.diagnostics

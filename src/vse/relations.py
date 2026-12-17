"""Relations and state constraints: the meaning of forms S2 and S5 (SPEC.md 5.3, 6.1 and 6.4).

Checks a verb against its vocabulary entry: the types of its arguments, its prepositions and
how many objects it can have. Finds what a pronoun means.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from vse import grammar
from vse.definitions import a
from vse.diagnostics import Diagnostic
from vse.document import span_of
from vse.modules import Entry, Vocabulary


@dataclass(frozen=True)
class Population:
    """`successful Interactive requests`: qualifiers, a name and a type noun."""

    qualifiers: tuple[tuple[str, str, str], ...]  # (module, kind, base form)
    name: str | None  # ID of an entity
    type: tuple[str, str]


@dataclass(frozen=True)
class Entities:
    """Entities by ID. The statement holds for each of them."""

    ids: tuple[str, ...]


@dataclass(frozen=True)
class Members:
    """Members of a population: all of them, or a number of them."""

    count: tuple[str, int] | None  # (comparison, number); None means every
    of: Population
    kind: str | None  # ID of the entity after `of type`


@dataclass(frozen=True)
class Same:
    """The members that an earlier argument means: a pronoun, or a variable bound there."""

    role: str


@dataclass(frozen=True)
class Bound:
    """The variable that a flow binds in its header."""

    flow: str
    variable: str


Argument = Entities | Members | Same | Bound


@dataclass(frozen=True)
class Statement:
    """A verb and its arguments, in the order of the sentence."""

    subject: Argument
    verb: tuple[str, str]
    passive: bool
    object: Argument | None
    arguments: tuple[tuple[str, Argument], ...]  # (preposition, argument)


@dataclass(frozen=True)
class Block:
    """The entity whose block holds the sentence."""

    id: str
    nouns: tuple[Entry, ...]
    declares: bool  # whether it is declared with a type noun, so that S2 may omit it
    variables: tuple[tuple[str, str, str], ...] = ()  # (variable, type noun, flow), innermost first
    named_here: bool = False  # whether the sentence itself declares it, on one line


@dataclass(frozen=True)
class Mention:
    """Something named in the sentence, which a later pronoun can mean."""

    label: str
    meaning: Argument
    nouns: tuple[Entry, ...] = field(compare=False)


class Problem(Exception):
    """The one diagnostic of a sentence."""

    def __init__(self, cls: str, tokens: tuple, message: str, hint: str | None = None) -> None:
        super().__init__(message)
        self.diagnostic = Diagnostic(cls, span_of(list(tokens)), message, hint)


class Reader:
    """Reads one sentence. Raises Problem."""

    def __init__(
        self,
        vocabulary: Vocabulary,
        entity_id: Callable[[grammar.Ref], str],
        block: Block | None,
    ) -> None:
        self.vocabulary = vocabulary
        self.entity_id = entity_id
        self.block = block
        self.earlier: list[Mention] = []
        self.letters: dict[str, tuple[str, Entry]] = {}  # variables bound in the sentence
        self.needs: dict[str, None] = {}  # IDs, in the order of the sentence

    def read(self, tree: grammar.RelationSentence) -> Statement:
        verb = tree.verb
        # A passive form swaps the two arguments.
        first, second = ("object", "subject") if tree.passive else ("subject", "object")
        if tree.subject is None:
            subject = self._elided(tree, first)
        else:
            subject = self._argument(tree.subject, "subject", verb, verb.fields.get(first))
        found = None
        if tree.object is not None:
            found = self._argument(tree.object, "object", verb, verb.fields.get(second))
            self._number(tree)
        others = []
        for n, (preposition, argument) in enumerate(tree.arguments, 1):
            allowed = verb.fields.get("prepositions", {})
            if preposition not in allowed:
                known = ", ".join(f"'{p}'" for p in allowed)
                hint = f"It takes {known}." if known else None
                message = f"'{verb.id}' does not take '{preposition}'"
                raise Problem("TypeError", argument.tokens, message, hint)
            if preposition in (p for p, _ in others):
                message = f"'{preposition}' stands twice in this sentence"
                raise Problem("Conflict", argument.tokens, message, "Join the names with 'and'.")
            names = (allowed[preposition],)
            others.append((preposition, self._argument(argument, f"argument {n}", verb, names)))
        name = (verb.module, verb.id)
        return Statement(subject, name, tree.passive, found, tuple(others))

    def _elided(self, tree: grammar.RelationSentence, role: str) -> Argument:
        verb = tree.verb
        if self.block is None or not self.block.declares:
            message = "this sentence has no subject, and its block declares no entity"
            raise Problem("Incomplete", tree.tokens[:1], message, "Name the subject first.")
        names = verb.fields.get(role)
        if names is None or not self._fits(verb, names, list(self.block.nouns)):
            raise self._wrong_type(verb, tree.tokens[:1], names, list(self.block.nouns))
        if self.block.named_here:
            return self._name("the subject", self.block.id, self.block.nouns)
        return self._entity(self.block.id)

    def _entity(self, ident: str) -> Entities:
        self.needs[ident] = None
        return Entities((ident,))

    def _name(self, label: str, ident: str, nouns: Iterable[Entry]) -> Entities:
        """An entity that the sentence names."""
        meaning = self._entity(ident)
        self.earlier.append(Mention(label, meaning, tuple(nouns)))
        return meaning

    # Arguments ---------------------------------------------------------------------------

    def _argument(
        self, part: grammar.Argument, role: str, verb: Entry, names: tuple[str, ...] | None
    ) -> Argument:
        """The meaning of an argument. `names` are the types that the verb takes there."""
        if isinstance(part, grammar.Pronoun):
            return self._pronoun(part, verb, names)
        if isinstance(part, grammar.Variable):
            return self._variable(part, role, verb, names)
        if isinstance(part, grammar.Names):
            for one in part.refs:
                nouns = self.vocabulary.nouns(one.declaration.type)
                if not self._fits(verb, names, nouns):
                    raise self._wrong_type(verb, one.tokens, names, nouns)
            ids = tuple(self.entity_id(one) for one in part.refs)
            if len(set(ids)) < len(ids):
                raise Problem("Conflict", part.tokens, "this list names one entity twice")
            for one, ident in zip(part.refs, ids, strict=True):
                self._name(str(one), ident, self.vocabulary.nouns(one.declaration.type))
            return Entities(ids)
        nouns = part.nouns
        if not self._fits(verb, names, [nouns.type]):
            raise self._wrong_type(verb, part.tokens, names, [nouns.type])
        for qualifier in nouns.qualifiers:
            if not self.vocabulary.describes(qualifier, nouns.type):
                word = qualifier.fields.get("past", qualifier.id)
                message = f"'{word}' does not describe {a(nouns.type.id)}"
                raise Problem("TypeError", nouns.tokens, message)
        kind = self._kind(part) if part.kind is not None else None
        name = self.entity_id(nouns.name) if nouns.name is not None else None
        for ref, ident in ((nouns.name, name), (part.kind, kind)):
            if ident is not None:
                self._name(str(ref), ident, self.vocabulary.nouns(ref.declaration.type))
        self.earlier.append(Mention(f"the {role}", Same(role), (nouns.type,)))
        if part.variable is not None:
            self.letters[part.variable] = (role, nouns.type)
        qualifiers = tuple((q.module, q.kind, q.id) for q in nouns.qualifiers)
        of = Population(qualifiers, name, (nouns.type.module, nouns.type.id))
        return Members(part.count, of, kind)

    def _kind(self, part: grammar.Members) -> str:
        """`GPUs of type "H100"`: H100 is declared as a GPU or as something more general."""
        noun = part.nouns.type
        declared = part.kind.declaration.type
        general = [noun, *self.vocabulary.ancestors(noun)]
        if not any(entry in general for entry in self.vocabulary.nouns(declared)):
            message = f"{part.kind} is not a type of {noun.id}"
            raise Problem("TypeError", part.kind.tokens, message)
        return self.entity_id(part.kind)

    def _variable(
        self, part: grammar.Variable, role: str, verb: Entry, names: tuple[str, ...] | None
    ) -> Argument:
        """The quantifier of the sentence binds it, or else the nearest flow."""
        if part.name in self.letters:
            found, noun = self.letters[part.name]
            meaning: Argument = Same(found)
            nouns = [noun]
        else:
            around = self.block.variables if self.block is not None else ()
            binder = next(((t, f) for v, t, f in around if v == part.name), None)
            if binder is None:
                message = f"the variable {part.name} is not bound"
                raise Problem("Incomplete", part.tokens, message)
            type_noun, flow = binder
            meaning = Bound(flow, part.name)
            nouns = self.vocabulary.nouns(type_noun)
            self.needs[flow] = None
            self.earlier.append(Mention(part.name, meaning, tuple(nouns)))
        if not self._fits(verb, names, nouns):
            raise self._wrong_type(verb, part.tokens, names, nouns)
        return meaning

    def _pronoun(
        self, part: grammar.Pronoun, verb: Entry, names: tuple[str, ...] | None
    ) -> Argument:
        """What was named before it in the sentence, or else the entity of the block (5.3)."""
        if not self.earlier:
            if self.block is None or not self.block.declares:
                message = f"nothing says what '{part.word}' means"
                raise Problem("Incomplete", part.tokens, message, "Write the name.")
            if not self._fits(verb, names, list(self.block.nouns)):
                raise self._wrong_type(verb, part.tokens, names, list(self.block.nouns))
            return self._name("the subject", self.block.id, self.block.nouns)
        # One entity named twice is still one.
        found = [m for m in self.earlier if self._fits(verb, names, list(m.nouns))]
        fitting = list({m.meaning: m for m in found}.values())
        if len(fitting) > 1:
            message = f"'{part.word}' can mean {' or '.join(m.label for m in fitting)}"
            raise Problem("Ambiguous", part.tokens, message, "Write the name.")
        if not fitting:
            message = f"nothing before '{part.word}' in this sentence fits '{verb.id}'"
            raise Problem("Incomplete", part.tokens, message, "Write the name.")
        return fitting[0].meaning

    # Signatures --------------------------------------------------------------------------

    def _fits(self, verb: Entry, names: tuple[str, ...] | None, nouns: list[Entry]) -> bool:
        return names is not None and any(self.vocabulary.fits(verb, names, n) for n in nouns)

    def _wrong_type(
        self, verb: Entry, tokens: tuple, names: tuple[str, ...] | None, nouns: list[Entry]
    ) -> Problem:
        if names is None:
            return Problem("TypeError", tokens, f"'{verb.id}' takes no object")
        wanted = " or ".join(a(n) for n in names)
        given = a(nouns[0].id) if nouns else "this"
        return Problem("TypeError", tokens, f"'{verb.id}' takes {wanted} here, not {given}")

    def _number(self, tree: grammar.RelationSentence) -> None:
        """A verb with `objects = "one"` relates each subject to exactly one object."""
        if tree.verb.fields.get("objects") != "one" or tree.passive:
            return
        if tree.modality == "must not":
            return  # `No worker may serve more than one model` agrees with the signature
        part = tree.object
        if isinstance(part, grammar.Names):
            agrees = len(part.refs) == 1
        elif isinstance(part, grammar.Members):
            comparison, number = part.count or ("exactly", 1)
            agrees = {
                "exactly": number == 1,
                "at least": number <= 1,
                "at most": number >= 1,
                "more than": number < 1,
            }[comparison]
        else:
            agrees = True
        if not agrees:
            message = f"'{tree.verb.id}' relates each subject to one object"
            raise Problem("TypeError", part.tokens, message)

"""Document structure: SPEC.md sections 5.1 and 5.2.

Turns layout items into nodes that know what they are: a root, an import, a block header, a
one-line declaration, a note or a sentence. Reads the imported modules, because only they say
which words are type nouns. Sentences are not parsed here.

A problem in one item does not stop the others. A header that is wrong keeps its body, so that
the items inside are still checked.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from vse.diagnostics import Diagnostic, Span
from vse.layout import Item, Token
from vse.modules import (
    VARIABLE,
    ModuleError,
    Vocabulary,
    shipped_modules,
)

SPECIFICATION, PROFILE = "specification", "profile"
SPECIFICATION_KINDS = (
    "Workload", "Scenario", "Flow", "Concurrency", "Policy", "Dependency", "Contract",
    "Invariant", "Liveness", "Regression", "Termination",
)  # fmt: skip
PROFILE_KINDS = ("Measurement", "Experiment", "Evaluation", "Baseline", "Binding")
HANDLERS = ("On", "Repeat")  # they have no name
ROOTS = ("System", "Reference", "Profile")
REMOVED = {
    "Behavior": "Flow",
    "Performance": "Contract",
    "Scalability": "Contract",
    "Benchmark": "Experiment",
}


@dataclass
class Node:
    """One layout item and what it is.

    `form` is the name that conformance/forms.json uses: root, import, header, declaration or
    note. It is None for a sentence, whose form the parser decides, and for an item that was
    rejected here.
    """

    item: Item
    parent: Node | None = None
    form: str | None = None
    kind: str | None = None  # block kind, root word, or the base form of a type noun
    name: str | None = None
    target: str | None = None  # the system of a profile, the version of an import
    variable: tuple[str, str] | None = None  # (type noun, variable) that a flow binds
    body: list[Token] = field(default_factory=list)  # tokens after the name, or of a sentence
    vocabulary_type: bool = False  # whether `kind` is a type noun and not a block kind
    rejected: bool = False
    children: list[Node] = field(default_factory=list)

    def ancestors(self) -> Iterator[Node]:
        node = self.parent
        while node is not None:
            yield node
            node = node.parent


@dataclass
class Document:
    """The structure of one file. A text without a root is a fragment: `root` is None."""

    layer: str
    nodes: list[Node]
    vocabulary: Vocabulary
    root: Node | None = None
    failed: set[str] = field(default_factory=set)  # modules whose import was reported
    missing: set[str] = field(default_factory=set)  # modules whose missing import was reported

    @property
    def failed_user_modules(self) -> set[str]:
        """Imports that failed and could have defined any word."""
        return self.failed - {m.name for m in shipped_modules()}

    def walk(self) -> Iterator[Node]:
        pending = list(reversed(self.nodes))
        while pending:
            node = pending.pop()
            yield node
            pending.extend(reversed(node.children))


def span_of(tokens: list[Token]) -> Span:
    first, last = tokens[0], tokens[-1]
    return Span(first.line, first.column, last.line, last.column + len(last.text))


def layer_of(path: Path | None, items: list[Item]) -> str:
    """SPEC.md 5.1: the file name decides. Text without a .vse name is judged by its root."""
    if path is not None and path.name.endswith(".vse"):
        return PROFILE if path.name.endswith(".eval.vse") else SPECIFICATION
    profile = any(
        i.kind == "sentence" and i.tokens[0].text == "Profile" and _named(i.tokens, 1)
        for i in items
    )
    return PROFILE if profile else SPECIFICATION


def _named(tokens: list[Token], at: int) -> bool:
    return len(tokens) > at and tokens[at].kind == "STRING"


def _unquoted(token: Token) -> str:
    return token.text[1:-1] if token.kind == "STRING" else token.text


def _type_noun(
    vocabulary: Vocabulary, words: tuple[str, ...], starts: bool = True
) -> tuple[str, str] | None:
    """(base form, role) of a type noun. Only the first word of an item may be capitalized."""
    lowered = (words[0][0].lower() + words[0][1:], *words[1:])
    for candidate in (words, lowered) if starts else (words,):
        for term in vocabulary.terms.get(candidate, ()):
            if term.cls == "TYPE" and term.entry is not None:
                return term.entry.id, term.role
    return None


@cache
def _shipped_types() -> dict[str, tuple[str, str]]:
    """Each written form of a type noun, with the name and version of its shipped module."""
    out: dict[str, tuple[str, str]] = {}
    for module in shipped_modules():
        for entry in module.entries:
            if entry.kind == "type":
                found = (module.name, module.version)
                out.update({t: found for t, cls, _ in entry.forms() if cls == "TYPE"})
    return out


def _provider(words: tuple[str, ...]) -> tuple[str, str] | None:
    """The shipped module that defines a type noun."""
    text = " ".join(words)
    table = _shipped_types()
    return table.get(text) or table.get(text[0].lower() + text[1:])


def _with_first(word: str, tokens: list[Token], end: str) -> str:
    """The item with another first word, to suggest as a rewrite."""
    return " ".join([word, *(t.text for t in tokens[1:])]) + end


class _Builder:
    def __init__(self, layer: str, directory: Path | None) -> None:
        self.layer = layer
        self.directory = directory
        self.vocabulary = Vocabulary()
        self.diagnostics: list[Diagnostic] = []
        self.failed: set[str] = set()  # modules whose import was reported
        self.missing: set[str] = set()  # modules whose missing import was reported

    def report(
        self,
        node: Node,
        cls: str,
        message: str,
        suggestion: str | None = None,
        at: list[Token] | None = None,
    ) -> None:
        node.rejected = True
        span = span_of(at or node.item.tokens)
        self.diagnostics.append(Diagnostic(cls, span, message, suggestion))

    def build(self, items: list[Item]) -> Document:
        nodes: list[Node] = []
        pending: list[tuple[Item, Node | None]] = [(item, None) for item in reversed(items)]
        ordered = []
        while pending:  # not recursive, because nesting depth is unbounded
            item, parent = pending.pop()
            node = Node(item, parent)
            (parent.children if parent else nodes).append(node)
            ordered.append(node)
            pending.extend((child, node) for child in reversed(item.children))
        document = Document(self.layer, nodes, self.vocabulary)
        self._roots_and_imports(document, ordered)
        document.vocabulary = self.vocabulary
        document.failed, document.missing = self.failed, self.missing
        for node in ordered:
            if node.item.kind == "note":
                node.form, node.kind = "note", "Note"
            elif node.item.kind == "block":
                self._header(node)
            elif node.form is None and not node.rejected:
                self._sentence(node)
        self.diagnostics.sort(key=lambda d: (d.span.line, d.span.column))
        return document

    # Roots and imports -----------------------------------------------------------------

    def _roots_and_imports(self, document: Document, ordered: list[Node]) -> None:
        sentences = [n for n in ordered if n.item.kind == "sentence"]
        main = "Profile" if self.layer == PROFILE else "System"
        has_root = any(self._starts(n, main) for n in sentences)
        seen_root = False
        imports: list[Node] = []
        for node in sentences:  # in document order
            tokens = node.item.tokens
            first = tokens[0].text
            if first in ROOTS and _named(tokens, 1):
                seen_root = seen_root or first == main
                self._root(document, node, main)
            elif first == "Import" and _named(tokens, 1):
                if self._import(node, seen_root or not has_root):
                    imports.append(node)
                else:
                    self.failed.add(_unquoted(tokens[1]))
        self._load(imports)

    @staticmethod
    def _starts(node: Node, word: str) -> bool:
        return node.item.tokens[0].text == word and _named(node.item.tokens, 1)

    def _root(self, document: Document, node: Node, main: str) -> None:
        tokens = node.item.tokens
        word = tokens[0].text
        shape = f'{word} "N" for "S".' if word == "Profile" else f'{word} "N".'
        if word == "Profile":
            target = self._target(tokens[2:])
            fits = target is not None
        else:
            fits = len(tokens) == 2
        if not fits:
            self.report(node, "NoParse", f"a {word} sentence has the form: {shape}")
            return
        if node.parent is not None:
            self.report(node, "NoParse", f"a {word} sentence stands at the top level")
            return
        if word in ("System", "Profile") and word != main:
            if self.layer == PROFILE:
                message = "an evaluation profile begins with Profile, not with System"
                hint = "Move the specification to a file whose name ends in .vse, without .eval."
            else:
                message = "a specification begins with System, not with Profile"
                hint = "Move the profile to a file whose name ends in .eval.vse."
            self.report(node, "NoParse", message, hint)
            return
        if word == "Reference" and self.layer == PROFILE:
            self.report(node, "NoParse", "a Reference sentence belongs in the specification")
            return
        node.kind, node.name = word, _unquoted(tokens[1])
        if word == "Profile":
            node.target = target
        if word == main:
            if document.root is not None:
                line = document.root.item.line
                self.report(
                    node,
                    "Conflict",
                    f"a file has one {word} sentence; the first is on line {line}",
                )
                return
            document.root = node
        node.form = "root"

    def _target(self, tokens: list[Token]) -> str | None:
        """The system after `for`: a quoted name, after its type noun or not, or a bare name."""
        if len(tokens) < 2 or tokens[0].text != "for":
            return None
        words = [t for t in tokens[1:] if t.kind == "WORD"]
        if tokens[-1].kind == "STRING" and len(words) == len(tokens) - 2:
            return _unquoted(tokens[-1])
        if len(words) != len(tokens) - 1:
            return None
        texts = [t.text for t in words]
        texts = texts[1:] if texts[0] == "the" else texts
        # A bare name is one that matches no vocabulary term (SPEC.md 5.3).
        return None if not texts or tuple(texts) in self.vocabulary.terms else " ".join(texts)

    def _import(self, node: Node, after_root: bool) -> bool:
        """Check the form and the place of an Import sentence."""
        tokens = node.item.tokens
        message = None
        if not (len(tokens) == 4 and tokens[2].text == "version" and tokens[3].kind == "STRING"):
            message = 'an Import sentence has the form: Import "module" version "0.4".'
        elif self.layer == PROFILE:
            message = "a profile uses the imports of its specification"
        elif node.parent is not None:
            message = "an Import sentence stands at the top level"
        elif not after_root:
            message = "an Import sentence stands after the System sentence"
        if message is not None:
            self.report(node, "NoParse", message)
            return False
        node.kind, node.name, node.target = "Import", _unquoted(tokens[1]), _unquoted(tokens[3])
        return True

    def _load(self, imports: list[Node]) -> None:
        """Load all imports together. When that fails, find the ones that cause it."""
        pairs = [(n.name or "", n.target or "") for n in imports]
        try:
            self.vocabulary = Vocabulary(pairs, self.directory)
        except ModuleError:
            good: list[tuple[str, str]] = []
            for node, pair in zip(imports, pairs, strict=True):
                try:
                    self.vocabulary = Vocabulary([*good, pair], self.directory)
                except ModuleError as error:
                    self._bad_import(node, pair, error)
                else:
                    good.append(pair)
                    node.form = "import"
        else:
            for node in imports:
                node.form = "import"

    def _bad_import(self, node: Node, pair: tuple[str, str], error: ModuleError) -> None:
        self.failed.add(pair[0])
        try:
            Vocabulary([pair], self.directory)
        except ModuleError:  # the module is unusable by itself
            self.report(node, "Incomplete", str(error))
        else:  # it contradicts an earlier import
            self.report(node, "Conflict", str(error))

    # Headers ---------------------------------------------------------------------------

    def _header(self, node: Node) -> None:
        tokens = node.item.tokens
        words = []
        for token in tokens:
            if token.kind != "WORD":
                break
            words.append(token.text)
        first = tokens[0].text
        node.name = _unquoted(tokens[len(words)]) if _named(tokens, len(words)) else None
        node.body = tokens[len(words) + 1 :] if node.name is not None else tokens[1:]
        if first in HANDLERS:
            self._handler(node, first)
        elif len(words) > 1 and _type_noun(self.vocabulary, tuple(words)):
            self._entity(node, tuple(words))
        elif first in REMOVED:
            # The replacement decides what may stand inside, so one mistake is one diagnostic.
            node.kind = REMOVED[first]
            self._bind(node, quiet=True)
            self._removed(node, first, ":")
        elif first in (*ROOTS, "Import"):
            message = f"{first} is a sentence, not a block; end it with a period"
            self.report(node, "NoParse", message)
        elif first == "Note":
            self.report(node, "NoParse", "a Note header has no name", "Note:")
        elif first in SPECIFICATION_KINDS + PROFILE_KINDS:
            self._kind(node, first, len(words) > 1)
        else:
            self._entity(node, tuple(words))

    def _removed(self, node: Node, word: str, end: str) -> None:
        new = REMOVED[word]
        if (new in PROFILE_KINDS) == (self.layer == PROFILE):
            hint = _with_first(new, node.item.tokens, end)
        else:
            suffix = ".eval.vse" if new in PROFILE_KINDS else ".vse"
            hint = f"Write a block of kind {new} in a file whose name ends in {suffix}."
        self.report(node, "NoParse", f"{word} is no longer a block kind; use {new}", hint)

    def _kind(self, node: Node, kind: str, words_before_name: bool) -> None:
        node.kind = kind
        if node.name is None or words_before_name:
            self.report(
                node,
                "NoParse",
                f"a {kind} block needs a name in quotes after its kind",
                f'{kind} "N":',
            )
            return
        if kind == "Flow":
            if not self._bind(node):
                return
        elif node.body:
            self.report(node, "NoParse", f"a {kind} header ends after its name", at=node.body)
            return
        layer = PROFILE if kind in PROFILE_KINDS else SPECIFICATION
        if layer != self.layer:
            where = "an evaluation profile" if layer == PROFILE else "a specification"
            suffix = ".eval.vse" if layer == PROFILE else ".vse"
            self.report(
                node,
                "NoParse",
                f"a {kind} block belongs in {where}",
                f"Move the block to a file whose name ends in {suffix}.",
            )
            return
        node.form = "header"

    def _bind(self, node: Node, quiet: bool = False) -> bool:
        """Read `for each TYPE VAR` after the name of a flow."""
        rest = node.body
        if not rest:
            return True
        texts = [t.text for t in rest]
        if (
            len(rest) < 4
            or texts[:2] != ["for", "each"]
            or any(t.kind != "WORD" for t in rest)
            or not VARIABLE.fullmatch(texts[-1])
        ):
            if not quiet:
                hint = f"Flow {node.item.tokens[1].text} for each request R:"
                message = (
                    "a Flow header ends with its name or with: for each, a type noun, a variable"
                )
                self.report(node, "NoParse", message, hint, at=rest)
            return False
        found = _type_noun(self.vocabulary, tuple(texts[2:-1]), starts=False)
        node.variable = (found[0] if found else " ".join(texts[2:-1]), texts[-1])
        if found is None and not quiet:
            self._unknown_type(node, tuple(texts[2:-1]), rest[2:-1])
            return False
        return True

    def _handler(self, node: Node, word: str) -> None:
        node.kind, node.name, node.body = word, None, node.item.tokens[1:]
        texts = [t.text for t in node.body]
        flows = [a for a in node.ancestors() if a.kind == "Flow"]
        if self.layer == PROFILE:
            if flows or self._in_bad_handler(node):
                node.rejected = True  # the block around it is reported
            else:
                message = f"{word} belongs in a Flow block of a specification"
                self.report(node, "NoParse", message)
            return
        if word == "Repeat" and (texts[:1] != ["until"] or len(texts) < 2):
            self.report(node, "NoParse", "a Repeat header has the form: Repeat until condition:")
            return
        if not texts:
            self.report(node, "NoParse", "an On header names an event: On cancellation of R:")
            return
        if not flows:
            if self._in_bad_handler(node):
                node.rejected = True
            elif word == "Repeat":
                self.report(node, "NoParse", "a Repeat block stands inside a Flow block")
            else:
                self.report(
                    node,
                    "Incomplete",
                    "an On block stands inside the Flow block that binds its variables",
                    "Which flow does this event belong to? Nest the block in it.",
                )
            return
        if not any(flow.rejected for flow in flows):  # a wrong header may have lost its binding
            bound = {flow.variable[1] for flow in flows if flow.variable}
            for token in node.body:
                if (
                    token.kind == "WORD"
                    and VARIABLE.fullmatch(token.text)
                    and token.text not in bound
                ):
                    self._unbound(node, flows[0], bound, token)
                    return
        node.form = "header"

    @staticmethod
    def _in_bad_handler(node: Node) -> bool:
        return any(a.kind in HANDLERS and a.rejected for a in node.ancestors())

    def _unbound(self, node: Node, flow: Node, bound: set[str], token: Token) -> None:
        name = flow.item.tokens[1].text
        if bound:
            choices = " or ".join(sorted(bound))
            hint = f"Write {choices}, or bind {token.text} in the header of the flow."
        else:
            hint = f"Flow {name} for each request {token.text}:"
        message = f"the enclosing flow does not bind the variable {token.text}"
        self.report(node, "Incomplete", message, hint, at=[token])

    def _entity(self, node: Node, words: tuple[str, ...]) -> None:
        """A header that declares an entity of a vocabulary type."""
        if not words or node.name is None:
            self.report(
                node,
                "NoParse",
                "a block header is a block kind or a type noun, then a name in quotes",
            )
            return
        if self.layer == PROFILE:
            self.report(
                node, "NoParse", "a profile has only the block kinds " + ", ".join(PROFILE_KINDS)
            )
            return
        if node.body:
            self.report(node, "NoParse", "a block header ends after its name", at=node.body)
            return
        found = _type_noun(self.vocabulary, words)
        if found is None:
            self._unknown_type(node, words, node.item.tokens[: len(words)])
            return
        node.kind, role = found
        node.vocabulary_type = True
        if role == "plural":
            singular = node.kind[0].upper() + node.kind[1:]
            self.report(
                node,
                "NoParse",
                "a declaration names one entity; use the singular type noun",
                f"{singular} {node.item.tokens[len(words)].text}:",
            )
            return
        node.form = "header"

    def _unknown_type(self, node: Node, words: tuple[str, ...], at: list[Token]) -> None:
        text = " ".join(words)
        provider = _provider(words)
        if provider is not None and provider[0] not in self.vocabulary.imported:
            name, version = provider
            if name in self.failed or name in self.missing:
                node.rejected = True  # the import is reported, once
                return
            self.missing.add(name)
            message = f"'{text}' is a type noun of module '{name}', which is not imported"
            hint = f'Import "{name}" version "{version}".'
        elif self.failed - {m.name for m in shipped_modules()}:
            node.rejected = True  # an import that failed may define it
            return
        else:
            message = f"'{text}' is not a block kind or a type noun of an imported module"
            hint = None
        self.report(node, "Incomplete", message, hint, at=at)

    # Sentences -------------------------------------------------------------------------

    def _sentence(self, node: Node) -> None:
        """Separate one-line declarations from sentences that the parser will read."""
        tokens = node.item.tokens
        node.body = tokens
        first = tokens[0].text
        texts = [t.text for t in tokens]
        bare_root = first in ("System", "Reference") and len(tokens) <= 2
        bare_root = bare_root or (first == "Profile" and (len(tokens) == 1 or "for" in texts))
        if bare_root or first == "Import":
            self.report(node, "NoParse", f"{first} needs a name in quotes")
            return
        words = []
        for token in tokens:
            if token.kind != "WORD":
                break
            words.append(token.text)
        if not words or not _named(tokens, len(words)):
            return
        name = tokens[len(words)]
        if len(words) == 1 and first in SPECIFICATION_KINDS + PROFILE_KINDS:
            node.name = _unquoted(name)  # so that its uses are not reported again
            self.report(
                node,
                "NoParse",
                f"{first} is a block kind; its name is followed by a colon and a body",
                _with_first(first, tokens, ":"),
            )
            return
        if len(words) == 1 and first in REMOVED:
            self._removed(node, first, ":")
            return
        if self.layer == PROFILE:
            return  # a profile declares nothing, so this is a sentence about an entity
        found = _type_noun(self.vocabulary, tuple(words))
        if found is None:
            if _provider(tuple(words)) is not None:
                node.name = _unquoted(name)
                self._unknown_type(node, tuple(words), tokens[: len(words)])
            return
        if found[1] == "plural":
            return
        node.kind, node.name, node.body = found[0], _unquoted(name), tokens[len(words) + 1 :]
        if not node.body:
            self.report(
                node,
                "NoParse",
                "a declaration needs a body: a relation on the same line, or an indented block",
            )
            return
        node.form, node.vocabulary_type = "declaration", True


def build(items: list[Item], path: Path | None = None) -> tuple[Document, list[Diagnostic]]:
    """The structure of a document and the problems in it."""
    directory = path.parent / "modules" if path is not None else None
    builder = _Builder(layer_of(path, items), directory)
    return builder.build(items), builder.diagnostics

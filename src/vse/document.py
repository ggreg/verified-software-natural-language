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
from pathlib import Path

from vse.diagnostics import Diagnostic, Span
from vse.layout import Item, Token
from vse.modules import (
    SHIPPED,
    VARIABLE,
    Collision,
    Cycle,
    ModuleError,
    Vocabulary,
    parse_module,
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


def _type_noun(vocabulary: Vocabulary, words: tuple[str, ...]) -> tuple[str, str] | None:
    """(base form, role) of a type noun written at the start of an item or inside one."""
    for candidate in (words, (words[0][0].lower() + words[0][1:], *words[1:])):
        for term in vocabulary.terms.get(candidate, ()):
            if term.cls == "TYPE" and term.entry is not None:
                return term.entry.id, term.role
    return None


def _provider(words: tuple[str, ...]) -> tuple[str, str] | None:
    """The shipped module, as name and version, that defines a type noun."""
    text = " ".join(words)
    wanted = {text, text[0].lower() + text[1:]}
    for path in sorted(SHIPPED.glob("*.toml"), reverse=True):  # a newer version first
        name, version = path.stem.rsplit("-", 1)
        for entry in parse_module(path.read_text(encoding="utf-8"), name, version).entries:
            if entry.kind == "type" and wanted & {t for t, cls, _ in entry.forms()}:
                return name, version
    return None


class _Builder:
    def __init__(self, layer: str, directory: Path | None) -> None:
        self.layer = layer
        self.directory = directory
        self.vocabulary = Vocabulary()
        self.diagnostics: list[Diagnostic] = []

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
        systems = [n for n in sentences if self._starts(n, main)]
        imported: list[tuple[str, str]] = []
        for node in sentences:
            tokens = node.item.tokens
            first = tokens[0].text
            if first in ROOTS and _named(tokens, 1):
                self._root(document, node, main)
            elif first == "Import" and _named(tokens, 1):
                after = not systems or node.item.line > systems[0].item.line
                self._import(node, imported, after)

    @staticmethod
    def _starts(node: Node, word: str) -> bool:
        return node.item.tokens[0].text == word and _named(node.item.tokens, 1)

    def _root(self, document: Document, node: Node, main: str) -> None:
        tokens = node.item.tokens
        word = tokens[0].text
        shape = f'{word} "N" for "S".' if word == "Profile" else f'{word} "N".'
        if word == "Profile":
            fits = (
                len(tokens) == 4
                and tokens[2].text == "for"
                and tokens[3].kind in ("STRING", "WORD")
            )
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
            node.target = _unquoted(tokens[3])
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

    def _import(self, node: Node, imported: list[tuple[str, str]], after_root: bool) -> None:
        tokens = node.item.tokens
        if not (len(tokens) == 4 and tokens[2].text == "version" and tokens[3].kind == "STRING"):
            self.report(
                node, "NoParse", 'an Import sentence has the form: Import "module" version "0.4".'
            )
            return
        if self.layer == PROFILE:
            self.report(node, "NoParse", "a profile uses the imports of its specification")
            return
        if node.parent is not None:
            self.report(node, "NoParse", "an Import sentence stands at the top level")
            return
        if not after_root:
            self.report(node, "NoParse", "an Import sentence stands after the System sentence")
            return
        node.kind, node.name, node.target = "Import", _unquoted(tokens[1]), _unquoted(tokens[3])
        wanted = (node.name, node.target)
        try:
            self.vocabulary = Vocabulary([*imported, wanted], self.directory)
        except (Collision, Cycle) as error:
            self.report(node, "Conflict", str(error))
        except ModuleError as error:
            self.report(node, "Incomplete", str(error))
        else:
            imported.append(wanted)
            node.form = "import"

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
        if first in HANDLERS and node.name is None or words[:1] in (["On"], ["Repeat"]):
            self._handler(node, first)
            return
        if first in REMOVED and len(words) == 1:
            # The replacement decides what may stand inside, so one mistake is one diagnostic.
            replacement = node.kind = REMOVED[first]
            name = node.item.tokens[1].text if node.name is not None else '"N"'
            self.report(
                node,
                "NoParse",
                f"{first} is no longer a block kind; use {replacement}",
                f"{replacement} {name}:",
            )
            self._bind(node, quiet=True)
            return
        if first in ROOTS and len(words) == 1 and node.name is not None:
            self.report(
                node, "NoParse", f"{first} is a sentence, not a block; end it with a period"
            )
            return
        if len(words) == 1 and first in SPECIFICATION_KINDS + PROFILE_KINDS:
            self._kind(node, first)
            return
        self._entity(node, tuple(words))

    def _kind(self, node: Node, kind: str) -> None:
        node.kind = kind
        if node.name is None:
            self.report(node, "NoParse", f"a {kind} block needs a name in quotes", f'{kind} "N":')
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
        found = _type_noun(self.vocabulary, tuple(texts[2:-1]))
        node.variable = (found[0] if found else " ".join(texts[2:-1]), texts[-1])
        if found is None and not quiet:
            self._unknown_type(node, tuple(texts[2:-1]), rest[2:-1])
            return False
        return True

    def _handler(self, node: Node, word: str) -> None:
        node.kind, node.name, node.body = word, None, node.item.tokens[1:]
        texts = [t.text for t in node.body]
        if self.layer == PROFILE:
            self.report(node, "NoParse", f"{word} belongs in a Flow block of a specification")
            return
        if word == "Repeat" and (texts[:1] != ["until"] or len(texts) < 2):
            self.report(node, "NoParse", "a Repeat header has the form: Repeat until condition:")
            return
        if not texts:
            self.report(node, "NoParse", "an On header names an event: On cancellation of R:")
            return
        flow = next((a for a in node.ancestors() if a.kind == "Flow"), None)
        if flow is None:
            if word == "Repeat":
                self.report(node, "NoParse", "a Repeat block stands inside a Flow block")
            else:
                self.report(
                    node,
                    "Incomplete",
                    "an On block stands inside the Flow block that binds its variables",
                    "Which flow does this event belong to? Nest the block in it.",
                )
            return
        bound = flow.variable[1] if flow.variable else None
        for token in node.body:
            if token.kind == "WORD" and VARIABLE.fullmatch(token.text) and token.text != bound:
                self.report(
                    node,
                    "Incomplete",
                    f"the enclosing flow does not bind the variable {token.text}",
                    f"Flow {flow.item.tokens[1].text} for each request {token.text}:"
                    if bound is None
                    else f"Write {bound}, or bind {token.text} in the header of the flow.",
                    at=[token],
                )
                return
        node.form = "header"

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
            message = f"'{text}' is a type noun of module '{name}', which is not imported"
            hint = f'Import "{name}" version "{version}".'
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
        if first in ROOTS and len(tokens) == 1 or first == "Import":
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
            self.report(
                node,
                "NoParse",
                f"{first} is a block kind; its name is followed by a colon and a body",
                f"{first} {name.text}:",
            )
            return
        if self.layer == PROFILE:
            return  # a profile declares nothing, so this is a sentence about an entity
        found = _type_noun(self.vocabulary, tuple(words))
        if found is None:
            if _provider(tuple(words)) is not None:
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
        node.form = "declaration"


def build(items: list[Item], path: Path | None = None) -> tuple[Document, list[Diagnostic]]:
    """The structure of a document and the problems in it."""
    directory = path.parent / "modules" if path is not None else None
    builder = _Builder(layer_of(path, items), directory)
    return builder.build(items), builder.diagnostics

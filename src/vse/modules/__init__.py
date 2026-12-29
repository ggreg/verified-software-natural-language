"""Vocabulary modules of SPEC.md section 9: file format, loader and merged vocabulary.

A module is a TOML file named `<name>-<version>.toml`. The 0.4 modules are in this directory.
A user module is in a directory called `modules` next to the specification that imports it.

The loader reports problems as exceptions. The compiler turns them into diagnostics at the
`Import` sentence.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import Any

from vse import formula
from vse.layout import TOKEN
from vse.units import (
    NUMBER_WORDS,
    ONE,
    PERCENT,
    SECOND,
    Base,
    Quantity,
    Registry,
    Unit,
    UnitError,
)

SHIPPED = Path(__file__).parent
# Types with a meaning in the language: (module, base form).
REQUEST, WORKLOAD = ("core", "request"), ("core", "workload")
CLASS = ("performance", "class")
CORE = ("core", "0.4")


class ModuleError(Exception):
    """A module cannot be used."""


class UnknownModule(ModuleError):
    """No module has the name and version that were asked for."""


class InvalidModule(ModuleError):
    """The module file breaks the format of SPEC.md section 9."""


class Collision(ModuleError):
    """Two terms of one class are written with the same words."""


class Cycle(ModuleError):
    """A definition depends on itself."""


# For each kind: its fields, and whether each is required. `definition` is always required.
# Field types: str, list (of str), dict (str to str), bool.
KINDS: dict[str, dict[str, tuple[type, bool]]] = {
    "type": {"plural": (str, False), "is": (str, False), "count": (bool, False)},
    "attribute": {
        "of": (list, True),
        "value": (str, False),
        "symbols": (list, False),
        "plural": (str, False),
        "formula": (str, False),
        "quantities": (dict, False),
    },
    "measure": {
        "of": (list, True),
        "value": (str, True),
        "plural": (str, False),
        "formula": (str, False),
        "demand": (str, False),
        "assumes": (str, False),
    },
    "aggregate": {"plural": (str, False)},
    "verb": {
        "finite": (str, True),
        "passive": (str, False),
        "past": (str, False),
        "gerund": (str, False),
        "subject": (list, True),
        "object": (list, False),
        "objects": (str, False),
        "prepositions": (dict, False),
    },
    "event": {"plural": (str, False), "of": (list, True)},
    "qualifier": {"of": (list, True)},
    "adverb": {},
    "unit": {"plural": (str, False)},
}

# The class a written form has in the productions of SPEC.md 6.4.
CLASS_OF = {
    "type": "TYPE",
    "attribute": "ATTRIBUTE",
    "measure": "MEASURE",
    "aggregate": "AGGREGATE",
    "event": "EVENT",
    "qualifier": "QUALIFIER",
    "adverb": "ADVERB",
    "unit": "UNIT",
}
VERB_FORMS = {
    "finite": "VERB",
    "passive": "VERB",
    "past": "QUALIFIER",  # "offered requests", "a released block"
    "gerund": "GERUND",
}
WORD_LISTS = ("modal", "rejected", "function", "fixed", "preposition")

NAME = re.compile(r"[a-z][a-z0-9_]*(-[a-z][a-z0-9_]*)*")
VERSION = re.compile(r"[0-9]+(\.[0-9]+)*")
VARIABLE = re.compile(r"[B-HJ-Z][0-9]*")  # SPEC.md 5.3
DEEPEST = 32  # longest chain of `is` or `requires`
REFERENCE = re.compile(r"\{([^{}]*)\}")


@dataclass(frozen=True)
class Entry:
    """One term of a module. `id` is its base form and unique for its kind."""

    module: str
    kind: str
    id: str
    definition: str
    fields: Mapping[str, Any] = field(default_factory=dict, hash=False)

    def __str__(self) -> str:
        return f"{self.kind} '{self.id}' of module '{self.module}'"

    @property
    def references(self) -> list[str]:
        """The terms its definition names, `{id}` or `{kind:id}`, and those of its formula."""
        inputs = formula.references(self.fields.get("formula", ""))
        return REFERENCE.findall(self.definition) + [f"attribute:{i}" for i in inputs]

    def forms(self) -> list[tuple[str, str, str]]:
        """(text, class, role) for each way the term may be written."""
        aliases = self.fields.get("aliases", ())
        if self.kind == "verb":
            out = [(self.id, "VERB-BASE", "base")]
            out += [(self.fields[r], c, r) for r, c in VERB_FORMS.items() if r in self.fields]
            return out
        cls = CLASS_OF[self.kind]
        out = [(self.id, cls, "singular")]
        if self.fields.get("plural", self.id) != self.id:
            out.append((self.fields["plural"], cls, "plural"))
        out += [(alias, cls, "alias") for alias in aliases]
        if self.fields.get("count"):
            out += [(text, "UNIT", role) for text, _, role in out if role != "alias"]
        out += [(symbol, "SYMBOL", "symbol") for symbol in self.fields.get("symbols", ())]
        return out


@dataclass(frozen=True)
class Module:
    name: str
    version: str
    requires: tuple[tuple[str, str], ...]
    entries: tuple[Entry, ...]
    words: Mapping[str, tuple[str, ...]]  # word lists; only `core` has any

    @property
    def digest(self) -> str:
        """SHA-256 of what the module says. Formatting and the order of entries do not count."""
        entries = sorted(
            [e.kind, e.id, e.definition, {k: _plain(v) for k, v in e.fields.items()}]
            for e in self.entries
        )
        words = {k: sorted(v) for k, v in self.words.items()}
        body = [self.name, self.version, sorted(self.requires), entries, words]
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class Term:
    """One reading of a word sequence.

    A function word has no entry. A symbol has one entry for each attribute that permits it.
    """

    cls: str
    role: str
    entries: tuple[Entry, ...] = ()

    @property
    def entry(self) -> Entry | None:
        """The entry of a term that can have only one."""
        if len(self.entries) > 1:
            raise ValueError("a shared symbol has several entries")
        return self.entries[0] if self.entries else None


def _plain(value: Any) -> Any:
    return dict(value) if isinstance(value, Mapping) else value


def split_words(text: str) -> tuple[str, ...]:
    """The token texts of a term."""
    return tuple(m.group() for m in TOKEN.finditer(text) if m.lastgroup != "WS")


def _check_text(text: object, where: str) -> str:
    """A term is WORD tokens with single spaces. `TOKEN` is the lexer of SPEC.md 4.1."""
    if isinstance(text, str) and text and " ".join(split_words(text)) == text:
        kinds = {m.lastgroup for m in TOKEN.finditer(text)} - {"WS"}
        if kinds == {"WORD"}:
            return text
    raise InvalidModule(f"{where}: {text!r} is not a sequence of words")


def _entry(module: str, kind: str, ident: str, raw: object) -> Entry:
    where = f"{module}: {kind} '{ident}'"
    _check_text(ident, where)
    if not isinstance(raw, dict):
        raise InvalidModule(f"{where} is not a table")
    allowed = {"definition": (str, True), **KINDS[kind]}
    if kind not in ("verb", "unit"):
        allowed["aliases"] = (list, False)
    for name in raw:
        if name not in allowed:
            raise InvalidModule(f"{where} has an unknown field '{name}'")
    for name, (expected, required) in allowed.items():
        if name not in raw:
            if required:
                raise InvalidModule(f"{where} has no field '{name}'")
            continue
        value = raw[name]
        if type(value) is not expected:
            raise InvalidModule(f"{where}: '{name}' must be a {expected.__name__}")
        parts = {list: value, dict: [*value.values()] if expected is dict else []}.get(expected, [])
        if expected in (list, dict) and (
            not value or any(not isinstance(part, str) for part in parts)
        ):
            raise InvalidModule(f"{where}: '{name}' must hold at least one text")
        if expected is str and not value.strip():
            raise InvalidModule(f"{where}: '{name}' is empty")
    if kind == "attribute" and ("value" in raw) == ("symbols" in raw):
        raise InvalidModule(f"{where} needs either 'value' or 'symbols'")
    if "formula" in raw and "demand" in raw:
        raise InvalidModule(f"{where} has both a 'formula' and a 'demand'")
    if "demand" in raw and "assumes" not in raw:
        raise InvalidModule(f"{where} has a 'demand' but no 'assumes'")
    if kind == "measure" and "demand" not in raw and ("formula" in raw) != ("assumes" in raw):
        raise InvalidModule(f"{where} needs both 'formula' and 'assumes', or neither")
    if "formula" in raw and "value" not in raw:
        raise InvalidModule(f"{where} has a 'formula' but no 'value'")
    if "quantities" in raw and set(raw["quantities"]) != set(raw.get("symbols", ())):
        raise InvalidModule(f"{where}: 'quantities' must have each of its symbols and no other")
    if raw.get("objects", "many") not in ("one", "many"):
        raise InvalidModule(f'{where}: \'objects\' must be "one" or "many"')
    if "objects" in raw and "object" not in raw:
        raise InvalidModule(f"{where} has 'objects' but no 'object'")
    fields = {k: tuple(v) if isinstance(v, list) else v for k, v in raw.items()}
    definition = fields.pop("definition")
    if set("{}") & set(REFERENCE.sub("", definition)):
        raise InvalidModule(f"{where}: the definition has an unmatched brace")
    entry = Entry(module, kind, ident, definition, MappingProxyType(fields))
    seen = set()
    for text, cls, _ in entry.forms():
        _check_text(text, where)
        if (text, cls) in seen:
            raise InvalidModule(f"{where} lists the form '{text}' twice")
        seen.add((text, cls))
    return entry


def parse_module(text: str, name: str, version: str) -> Module:
    """Read the text of a module file and check it on its own, without its imports."""
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as error:  # TOMLDecodeError is a ValueError
        raise InvalidModule(f"{name}: {error}") from None
    if (data.pop("name", None), data.pop("version", None)) != (name, version):
        raise InvalidModule(f"the file for {name} {version} declares another name or version")
    requires = data.pop("requires", {})
    if not isinstance(requires, dict) or any(not isinstance(v, str) for v in requires.values()):
        raise InvalidModule(f"{name}: 'requires' must map module names to versions")
    words = data.pop("words", {})
    if words and name != CORE[0]:
        raise InvalidModule(f"{name}: only the core module defines function words")
    if not isinstance(words, dict) or any(
        key not in WORD_LISTS or not isinstance(value, list) for key, value in words.items()
    ):
        raise InvalidModule(f"{name}: 'words' may hold the lists {', '.join(WORD_LISTS)}")
    for key, values in words.items():
        for value in values:
            _check_text(value, f"{name}: words.{key}")
    entries = []
    for kind, table in data.items():
        if kind not in KINDS or not isinstance(table, dict):
            raise InvalidModule(f"{name}: unknown kind '{kind}'")
        entries += [_entry(name, kind, ident, raw) for ident, raw in table.items()]
    return Module(
        name,
        version,
        tuple(requires.items()),
        tuple(entries),
        MappingProxyType({key: tuple(value) for key, value in words.items()}),
    )


def find_module(name: str, version: str, directory: Path | None = None) -> Module:
    """Read one module. `directory` holds user modules. A shipped name cannot be replaced."""
    # Both parts become a file name, so nothing that could leave the directory is accepted.
    if not NAME.fullmatch(name) or not VERSION.fullmatch(version):
        raise UnknownModule(f"'{name}' version '{version}' is not a module name and version")
    shipped = sorted(p.stem.removeprefix(f"{name}-") for p in SHIPPED.glob(f"{name}-[0-9]*.toml"))
    folder = SHIPPED if shipped else directory
    path = folder / f"{name}-{version}.toml" if folder is not None else None
    try:
        exists = path is not None and path.is_file()
    except OSError:  # for example, a name longer than the file system permits
        exists = False
    if not exists:
        known = f"; version {', '.join(shipped)} is available" if shipped else ""
        raise UnknownModule(f"there is no module '{name}' version '{version}'{known}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise InvalidModule(f"{name}: cannot read {path.name}: {error}") from None
    return parse_module(text, name, version)


@cache
def shipped_modules() -> tuple[Module, ...]:
    """Every module in this directory. A newer version comes after an older one."""
    out = []
    for path in sorted(SHIPPED.glob("*.toml")):
        name, version = path.stem.rsplit("-", 1)
        out.append(parse_module(path.read_text(encoding="utf-8"), name, version))
    return tuple(out)


@cache
def shipped_terms() -> dict[tuple[str, ...], tuple[str, str]]:
    """The words of every shipped term, with the name and version of its module."""
    return {
        tuple(text.split(" ")): (module.name, module.version)
        for module in shipped_modules()
        for entry in module.entries
        for text, _, _ in entry.forms()
    }


class Vocabulary:
    """The terms of `core` and the imported modules.

    `terms` maps the words of a term to its readings. One reading for each class at most: two
    terms of one class with the same words are a collision. A module that an import requires is
    loaded to resolve definitions and signatures. Its terms are not added to `terms`.
    """

    def __init__(
        self, imports: Iterable[tuple[str, str]] = (), directory: Path | None = None
    ) -> None:
        self.modules: dict[str, Module] = {}
        self.imported: list[str] = []
        self._directory = directory
        for name, version in (CORE, *imports):
            if name in self.imported and name != CORE[0]:
                raise Collision(f"module '{name}' is imported twice")
            self._load(name, version, ())
            if name not in self.imported:
                self.imported.append(name)
        self._scopes = {name: self._scope(name) for name in self.modules}
        self._check_references()
        self._check_cycles()
        self.terms: dict[tuple[str, ...], tuple[Term, ...]] = {}
        self._add_terms()
        self.registry = self._registry(self.imported)
        self._value_units: dict[tuple[str, str], Unit] = {}
        self._check_values()
        self._formulas: dict[tuple[str, str, str], formula.Formula] = {}
        self._quantities: dict[tuple[str, str], dict[str, Quantity]] = {}
        self._check_formulas()
        self.longest = max(len(words) for words in self.terms)

    def _load(self, name: str, version: str, path: tuple[str, ...]) -> None:
        if name in path:
            raise Cycle(f"modules require each other: {' -> '.join((*path, name))}")
        if len(path) > DEEPEST:
            raise InvalidModule(f"{name}: more than {DEEPEST} levels of 'requires'")
        loaded = self.modules.get(name)
        if loaded is not None:
            if loaded.version != version:
                raise Collision(
                    f"module '{name}' is needed in version {loaded.version} and {version}"
                )
            return
        module = find_module(name, version, self._directory)
        for required, pinned in module.requires:
            self._load(required, pinned, (*path, name))
        self.modules[name] = module

    def _scope(self, name: str) -> dict[str, dict[str, Entry]]:
        """The entries that definitions of a module may name: id -> kind -> entry."""
        scope: dict[str, dict[str, Entry]] = {}
        visible = [CORE[0], *(r for r, _ in self.modules[name].requires if r != CORE[0])]
        for module in [*visible, *([name] if name not in visible else [])]:
            for entry in self.modules[module].entries:
                kinds = scope.setdefault(entry.id, {})
                if entry.kind in kinds:
                    raise Collision(f"{entry} has the name of {kinds[entry.kind]}")
                kinds[entry.kind] = entry
        return scope

    def resolve(self, module: str, reference: str, kind: str | None = None) -> Entry:
        """The entry that `id` or `kind:id` names inside a module."""
        if kind is None and ":" in reference:
            kind, reference = reference.split(":", 1)
        found = self._scopes[module].get(reference, {})
        if kind is not None:
            found = {k: e for k, e in found.items() if k == kind}
        if not found:
            what = f"{kind} '{reference}'" if kind else f"'{reference}'"
            raise InvalidModule(f"{module}: {what} is not defined in it or a module it requires")
        if len(found) > 1:
            choices = ", ".join(f"{k}:{reference}" for k in sorted(found))
            raise InvalidModule(f"{module}: '{reference}' has several kinds; write {choices}")
        return next(iter(found.values()))

    def _entries(self) -> Iterable[Entry]:
        for module in self.modules.values():
            yield from module.entries

    def _check_references(self) -> None:
        prepositions = set(self.modules[CORE[0]].words.get("preposition", ()))
        for entry in self._entries():
            for reference in entry.references:
                self.resolve(entry.module, reference)
            for name in ("of", "subject", "object"):
                for ident in entry.fields.get(name, ()):
                    self.resolve(entry.module, ident, "type")
            if entry.kind == "type" and "is" in entry.fields:
                self.resolve(entry.module, entry.fields["is"], "type")
            if "demand" in entry.fields:
                self.resolve(entry.module, entry.fields["demand"], "verb")
            for word, ident in entry.fields.get("prepositions", {}).items():
                if word not in prepositions:
                    raise InvalidModule(f"{entry}: '{word}' is not a preposition of core")
                self.resolve(entry.module, ident, "type")

    def _check_cycles(self) -> None:
        """Follow definitions and `is`. Signatures may be mutual: they define nothing."""
        done: set[tuple[str, str, str]] = set()

        def key(entry: Entry) -> tuple[str, str, str]:
            return entry.module, entry.kind, entry.id

        def depends(entry: Entry) -> list[Entry]:
            out = [self.resolve(entry.module, r) for r in entry.references]
            if entry.kind == "type" and "is" in entry.fields:
                out.append(self.resolve(entry.module, entry.fields["is"], "type"))
            return out

        for root in self._entries():
            if key(root) in done:
                continue
            path = [root]
            pending = [iter(depends(root))]
            while path:
                following = next(pending[-1], None)
                if following is None:
                    done.add(key(path.pop()))
                    pending.pop()
                elif key(following) in [key(e) for e in path]:
                    start = [key(e) for e in path].index(key(following))
                    names = " -> ".join(e.id for e in [*path[start:], following])
                    raise Cycle(f"{following.module}: the definition is circular: {names}")
                elif key(following) not in done:
                    path.append(following)
                    pending.append(iter(depends(following)))

    def _add_terms(self) -> None:
        table: dict[tuple[str, ...], dict[str, Term]] = {}
        reserved: dict[tuple[str, ...], str] = {}
        for role, values in self.modules[CORE[0]].words.items():
            for value in values:
                words = split_words(value)
                if words in reserved:
                    raise InvalidModule(f"core: '{value}' is in two word lists")
                reserved[words] = role
                table[words] = {"FUNCTION": Term("FUNCTION", role)}
        units = Registry()
        for name in self.imported:
            for entry in self.modules[name].entries:
                for text, cls, role in entry.forms():
                    words = split_words(text)
                    lowered = (words[0][0].lower() + words[0][1:], *words[1:])
                    if words in reserved or lowered in reserved:
                        raise Collision(f"{entry}: '{text}' is a function word")
                    if units.is_core(words):
                        raise Collision(f"{entry}: '{text}' is already defined as a core unit")
                    if len(words) == 1 and (
                        lowered[0] in NUMBER_WORDS or VARIABLE.fullmatch(words[0])
                    ):
                        raise Collision(f"{entry}: '{text}' is a number word or a variable")
                    readings = table.setdefault(words, {})
                    other = readings.get(cls)
                    if other is None:
                        readings[cls] = Term(cls, role, (entry,))
                    elif cls == "SYMBOL":  # several attributes may share a symbol
                        readings[cls] = Term(cls, role, (*other.entries, entry))
                    else:
                        raise Collision(f"'{text}' is a form of {other.entry} and of {entry}")
        self.terms = {words: tuple(readings.values()) for words, readings in table.items()}

    def _registry(self, names: Iterable[str]) -> Registry:
        """Core units, the counts and the units that the named modules declare."""
        registry = Registry()
        for name in names:
            for entry in self.modules[name].entries:
                if entry.kind != "unit" and not entry.fields.get("count"):
                    continue
                # A general count may be in a module that is required and not imported. The
                # specific count still narrows it, but its own name is not a unit here.
                general = None
                for parent in reversed(self.ancestors(entry)):
                    if parent.fields.get("count"):
                        general = Base(parent.id, parent.fields.get("plural", parent.id), general)
                try:
                    registry.add_count(
                        entry.id, entry.fields.get("plural", entry.id), kind_of=general
                    )
                except UnitError as error:
                    raise Collision(f"{entry}: {error}") from None
        return registry

    def ancestors(self, entry: Entry) -> list[Entry]:
        """The more general types of a type, nearest first."""
        out: list[Entry] = []
        while entry.kind == "type" and "is" in entry.fields:
            entry = self.resolve(entry.module, entry.fields["is"], "type")
            out.append(entry)
            if len(out) > DEEPEST:
                raise InvalidModule(f"{entry}: more than {DEEPEST} levels of 'is'")
        return out

    def is_a(self, declared: str, wanted: Entry) -> bool:
        """Whether a declared type, given by its noun, is `wanted` or narrower."""
        if declared == wanted.id:
            return True
        return any(
            term.cls == "TYPE" and wanted in self.ancestors(term.entries[0])
            for term in self.terms.get(split_words(declared), ())
        )

    def is_kind(self, declared: str, module: str, ident: str) -> bool:
        """The same for a type given by module and base form. It need not be imported here."""
        return any(
            (entry.module, entry.id) == (module, ident)
            for term in self.terms.get(split_words(declared), ())
            if term.cls == "TYPE"
            for entry in (term.entries[0], *self.ancestors(term.entries[0]))
        )

    def value_unit(self, entry: Entry) -> Unit:
        """The unit of an attribute or a measure. Its module may name units this file cannot."""
        value = entry.fields["value"]
        if value == "number":
            return ONE
        key = (entry.module, value)
        if key not in self._value_units:
            self._value_units[key] = self._units_of(self.modules[entry.module]).lookup(value)
        return self._value_units[key]

    def _units_of(self, module: Module) -> Registry:
        """The units that the entries of one module may name."""
        visible = {CORE[0], module.name, *(name for name, _ in module.requires)}
        return self._registry(n for n in self.modules if n in visible)

    def accepts(self, owner: Entry, field_name: str, given: Entry) -> bool:
        """Whether a type fits a signature field (`of`, `subject`, `object`) of an entry."""
        return self.fits(owner, owner.fields[field_name], given)

    def fits(self, owner: Entry, names: Iterable[str], given: Entry) -> bool:
        """Whether a type is one of those that an entry names, or narrower."""
        wanted = [self.resolve(owner.module, i, "type") for i in names]
        return any(w.id == "entity" for w in wanted) or any(
            kind in wanted for kind in (given, *self.ancestors(given))
        )

    def describes(self, qualifier: Entry, noun: Entry) -> bool:
        """Whether a qualifier can stand before a type noun.

        A participle describes what its verb acts on: admitted requests.
        """
        names = next(f for f in ("of", "object", "subject") if f in qualifier.fields)
        return self.accepts(qualifier, names, noun)

    def nouns(self, declared: str) -> list[Entry]:
        """The entries of a declared type, given by its noun."""
        terms = self.terms.get(split_words(declared), ())
        return [t.entries[0] for t in terms if t.cls == "TYPE"]

    def _check_values(self) -> None:
        """Each `value` is `number` or a unit that the module itself can name."""
        for module in self.modules.values():
            registry = self._units_of(module)
            for entry in module.entries:
                value = entry.fields.get("value")
                if value in (None, "number"):
                    continue
                try:
                    registry.lookup(value)
                except UnitError as error:
                    raise InvalidModule(f"{entry}: {error}") from None
                if "demand" in entry.fields:
                    verb = self.resolve(entry.module, entry.fields["demand"], "verb")
                    wanted = self.rate_unit(verb.module, verb.id)
                    if registry.lookup(value).dimension != wanted.dimension:
                        message = f"'{value}' is not a rate of the operations of '{verb.id}'"
                        raise InvalidModule(f"{entry}: {message}")

    def formula(self, entry: Entry) -> formula.Formula | None:
        return self._formulas.get((entry.module, entry.kind, entry.id))

    def symbol_quantity(self, entry: Entry, symbol: str) -> Quantity | None:
        """What a symbol stands for in a formula: BF16 is 2 bytes."""
        return self._quantities.get((entry.module, entry.id), {}).get(symbol)

    def _check_formulas(self) -> None:
        """Read each formula. Its names are attributes of the same owner, and its unit fits."""
        found = []
        for module in self.modules.values():
            if not any({"formula", "quantities"} & set(e.fields) for e in module.entries):
                continue
            registry = self._units_of(module)
            for entry in module.entries:
                key = (entry.module, entry.id)
                try:
                    if "quantities" in entry.fields:
                        self._quantities[key] = {
                            symbol: formula.literal(text, registry)
                            for symbol, text in entry.fields["quantities"].items()
                        }
                        units = [q.unit for q in self._quantities[key].values()]
                        if len({(u.dimension, u is PERCENT) for u in units}) > 1:
                            raise formula.FormulaError("'quantities' have several dimensions")
                    if "formula" in entry.fields:
                        parsed = formula.parse(entry.fields["formula"], registry)
                        self._formulas[(entry.module, entry.kind, entry.id)] = parsed
                        found.append(entry)
                except formula.FormulaError as error:
                    raise InvalidModule(f"{entry}: {error}") from None
        depths: dict[tuple[str, str, str], int] = {}
        for entry in found:
            try:
                unit = formula.unit_of(
                    self._formulas[(entry.module, entry.kind, entry.id)],
                    lambda name, entry=entry: self._input_unit(entry, name),
                )
                wanted = self.value_unit(entry)
                Registry().narrow(Quantity(1, unit), wanted)
            except (formula.FormulaError, UnitError) as error:
                raise InvalidModule(f"{entry}: {error}") from None
            self._formula_depth(entry, 0, depths)

    def _input_unit(self, entry: Entry, name: str) -> Unit:
        used = self.resolve(entry.module, name, "attribute")
        # The formula of a measure uses attributes of the workload.
        owners = self.owner_types(entry)
        if entry.kind == "measure":
            owners = [self.resolve(CORE[0], WORKLOAD[1], "type")]
        for owner in owners:
            of_class = (owner.module, owner.id) == REQUEST and self.describes_class(used)
            if not of_class and not self.accepts(used, "of", owner):
                raise formula.FormulaError(f"'{name}' is not an attribute of {owner.id}")
        if "value" in used.fields:
            return self.value_unit(used)
        quantities = self._quantities.get((used.module, used.id))
        if quantities is None:
            raise formula.FormulaError(f"the symbols of '{name}' have no 'quantities'")
        return next(iter(quantities.values())).unit

    def counting(self, noun: Entry, owner: str) -> Entry | None:
        """The attribute that says how many of a thing an entity has: partition count."""
        found = [
            entry
            for module in self.modules.values()
            for entry in module.entries
            if entry.kind == "attribute"
            and entry.fields.get("value") in (noun.id, noun.fields.get("plural"))
            and noun.module in (CORE[0], module.name, *dict(module.requires))
            and any(self.accepts(entry, "of", own) for own in self.nouns(owner))
        ]
        return found[0] if len(found) == 1 else None

    def rate_unit(self, module: str, verb: str) -> Unit:
        """Operations of a verb for each second. `reads/second` when the module counts reads."""
        try:
            return self._units_of(self.modules[module]).lookup(f"{verb}/second")
        except UnitError:
            return Unit("times/second", Fraction(1), ((SECOND, -1),))

    def owner_types(self, entry: Entry) -> list[Entry]:
        return [self.resolve(entry.module, i, "type") for i in entry.fields["of"]]

    def describes_class(self, attribute: Entry) -> bool:
        """Whether a class of requests can have the attribute. Then each of its requests has it."""
        types = self.owner_types(attribute)
        return any((t.module, t.id) == CLASS for own in types for t in (own, *self.ancestors(own)))

    def _formula_depth(self, entry: Entry, above: int, depths: dict[tuple, int]) -> int:
        """How many formulas use each other in a row. There are no cycles at this point."""
        key = (entry.module, entry.kind, entry.id)
        if key not in depths:
            names = formula.references(entry.fields.get("formula", ""))
            if above > DEEPEST:
                raise InvalidModule(
                    f"{entry}: more than {DEEPEST} formulas use each other in a row"
                )
            inputs = [self.resolve(entry.module, name, "attribute") for name in names]
            depths[key] = 1 + max(
                (self._formula_depth(e, above + 1, depths) for e in inputs), default=0
            )
        if above + depths[key] > DEEPEST + 1:
            raise InvalidModule(f"{entry}: more than {DEEPEST} formulas use each other in a row")
        return depths[key]

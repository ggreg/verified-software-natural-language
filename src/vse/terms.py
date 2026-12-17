"""Term recognition: the second pass of SPEC.md section 5.3.

Splits each sentence into terms by longest match over the vocabulary, the declared names and
the defined terms. A term keeps one reading for each class. The sentence form chooses the
class later (section 6.4), so this stage reports only what no form could repair: a word that
nothing defines, a reference without a declaration, an unbound variable.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from functools import cache

from vse.diagnostics import Diagnostic
from vse.document import Document, Node, span_of
from vse.layout import Token
from vse.modules import VARIABLE, Entry, Term, Vocabulary, shipped_modules
from vse.names import Declaration, Names, Words, lowered
from vse.units import NUMBER_WORDS, Unit

QUANTIFIERS = ("every", "each", "any", "a", "an", "no")


@dataclass(frozen=True)
class Reading:
    """One way to understand a term. The class is one of those in SPEC.md 6.4."""

    cls: str
    role: str = ""
    entries: tuple[Entry, ...] = ()
    declarations: tuple[Declaration, ...] = ()  # of a REF; more than one is ambiguous
    unit: Unit | None = None


@dataclass(frozen=True)
class Recognized:
    """A run of tokens and its readings. `words` is as written, except at a sentence start."""

    tokens: tuple[Token, ...]
    readings: tuple[Reading, ...]

    @property
    def text(self) -> str:
        return " ".join(t.text for t in self.tokens)

    @property
    def classes(self) -> frozenset[str]:
        return frozenset(r.cls for r in self.readings)

    def reading(self, cls: str) -> Reading | None:
        return next((r for r in self.readings if r.cls == cls), None)


@dataclass
class Sentence:
    """The terms of one sentence, or of the part of a declaration after its name."""

    node: Node
    terms: list[Recognized] = field(default_factory=list)
    complete: bool = True  # False when a diagnostic was reported for it


@cache
def _shipped_terms() -> dict[Words, tuple[str, str]]:
    """The words of every shipped term, with the module and version that defines it."""
    return {
        tuple(text.split(" ")): (module.name, module.version)
        for module in shipped_modules()
        for entry in module.entries
        for text, _, _ in entry.forms()
    }


class Recognizer:
    def __init__(self, document: Document, names: Names, known: bool = True) -> None:
        """`known` is False when names or vocabulary may be missing, as in a lone profile."""
        self.document = document
        self.vocabulary: Vocabulary = document.vocabulary
        self.names = names
        self.known = known and not document.failed_user_modules
        self.longest = max(self.vocabulary.longest, names.longest)
        self.reported = set(document.missing) | document.failed
        self.unbound = True  # whether to report unbound variables in the current sentence
        self.diagnostics: list[Diagnostic] = []

    def run(self) -> list[Sentence]:
        out = []
        for node in self.document.walk():
            if (
                node.rejected
                or node.item.kind != "sentence"
                or node.form not in (None, "declaration")
            ):
                continue
            out.append(self.sentence(node))
        return out

    def sentence(self, node: Node) -> Sentence:
        sentence = Sentence(node)
        tokens = node.body
        starts = node.form is None  # the body of a declaration continues a sentence
        bound = {a.variable[1] for a in node.ancestors() if a.variable}
        # A rejected header may have lost its binding, and it is reported.
        self.unbound = not any(a.rejected for a in node.ancestors())
        at = 0
        while at < len(tokens):
            term, problem = self._term(tokens, at, starts and at == 0, sentence.terms, bound)
            # One problem for each sentence: the words after it are often wrong because of it.
            if problem is not None and sentence.complete:
                sentence.complete = False
                if problem.cls != "quiet":
                    self.diagnostics.append(problem.diagnostic())
            sentence.terms.append(term)
            at += len(term.tokens)
        return sentence

    def _term(
        self, tokens: list[Token], at: int, start: bool, before: list[Recognized], bound: set[str]
    ) -> tuple[Recognized, _Problem | None]:
        token = tokens[at]
        if token.kind == "STRING":
            return self._quoted(token, before)
        if token.kind == "NUMBER":
            return Recognized((token,), (Reading("NUMBER", "digits"),)), None
        if token.kind != "WORD":
            return Recognized((token,), (Reading("PUNCT", token.text),)), None
        unit = self._unit(tokens, at, before)
        limit = max(self.longest, unit[1] if unit else 1)
        for length in range(min(limit, len(tokens) - at), 0, -1):
            run = tuple(tokens[at : at + length])
            readings = self._readings(run, start, before, bound)
            if unit is not None and unit[1] == length:
                readings = [r for r in readings if r.cls != "UNIT"]
                readings.append(Reading("UNIT", unit=unit[0]))
            elif len(readings) > 1:  # a count is a unit only after a number
                readings = [r for r in readings if r.cls != "UNIT"]
            if readings:
                term = Recognized(run, tuple(readings))
                return term, self._ambiguous(term)
        return Recognized((token,), ()), self._unknown(tokens, at, start)

    def _readings(
        self, run: tuple[Token, ...], start: bool, before: list[Recognized], bound: set[str]
    ) -> list[Reading]:
        if any(t.kind != "WORD" for t in run):
            return []
        written = tuple(t.text for t in run)
        forms = [written]
        if start and lowered(written) != written:
            forms.append(lowered(written))  # beside the written form (SPEC.md 4.1)
        out: dict[str, Reading] = {}
        for words in forms:
            found: list[Term] = list(self.vocabulary.terms.get(words, ()))
            for term in found:
                out.setdefault(term.cls, Reading(term.cls, term.role, term.entries))
            if words in self.names.defined:
                out.setdefault("TERM", Reading("TERM"))
            if len(words) == 1 and words[0] in NUMBER_WORDS:
                out.setdefault("NUMBER", Reading("NUMBER", "word"))
        # A bare name is one that matches no vocabulary term as written (SPEC.md 5.3).
        if written in self.names.bare and written not in self.vocabulary.terms:
            declarations = self._of_type(self.names.bare[written], before)
            if declarations:
                out["REF"] = Reading("REF", "bare", declarations=tuple(declarations))
        variable = written[0] if len(written) == 1 and VARIABLE.fullmatch(written[0]) else None
        if variable is not None and (variable in bound or self._quantified(before)):
            bound.add(variable)
            out["VAR"] = Reading("VAR", "bound")
        if not out and self.vocabulary.registry.is_core(written):
            out["UNIT"] = Reading("UNIT", "core")
        return list(out.values())

    @staticmethod
    def _quantified(before: list[Recognized]) -> bool:
        """Whether a variable here is bound by its sentence: `every admitted request R`."""
        if not before or "TYPE" not in before[-1].classes:
            return False
        for term in reversed(before[:-1]):
            if term.text.lower() in QUANTIFIERS:
                return True
            if not term.classes & {"QUALIFIER", "REF", "TYPE"}:
                return False
        return False

    def _unit(
        self, tokens: list[Token], at: int, before: list[Recognized]
    ) -> tuple[Unit, int] | None:
        """A unit after a number in digits. A name may stand between: 15 BatchTenant requests."""
        previous = before[-1] if before else None
        if previous is not None and "REF" in previous.classes and len(before) > 1:
            previous = before[-2]
        number = previous.reading("NUMBER") if previous is not None else None
        if number is None or number.role != "digits" or previous.tokens[0].text.endswith("%"):
            return None
        return self.vocabulary.registry.parse([t.text for t in tokens[at:]])

    # References ------------------------------------------------------------------------

    def _of_type(
        self, declarations: list[Declaration], before: list[Recognized]
    ) -> list[Declaration]:
        """Keep those of the type noun right before the name: `request class "Interactive"`."""
        noun = before[-1].reading("TYPE") if before else None
        if noun is None:
            return declarations
        wanted = noun.entries[0]
        return [d for d in declarations if self._is_a(d.type, wanted)]

    def _is_a(self, declared: str, wanted: Entry) -> bool:
        if declared == wanted.id:
            return True
        for term in self.vocabulary.terms.get(tuple(declared.split(" ")), ()):
            if term.cls == "TYPE" and wanted in self.vocabulary.ancestors(term.entries[0]):
                return True
        return False

    def _quoted(self, token: Token, before: list[Recognized]) -> tuple[Recognized, _Problem | None]:
        name = token.text[1:-1]
        declared = self.names.declarations.get(name, [])
        fitting = self._of_type(declared, before)
        term = Recognized((token,), (Reading("REF", "quoted", declarations=tuple(fitting)),))
        if fitting:
            return term, self._ambiguous(term)
        if not self.known:
            return term, _Problem("quiet")
        if declared:
            noun = before[-1].text
            message = f"{token.text} is a {declared[0].type}, not a {noun}"
            return term, _Problem("Incomplete", (token,), message)
        return term, self._undeclared(token, name)

    def _undeclared(self, token: Token, name: str) -> _Problem:
        if name in self.names.uncertain:
            return _Problem("quiet")  # its declaration is reported
        close = difflib.get_close_matches(name, self.names.declarations, n=1)
        hint = f'Did you mean "{close[0]}"?' if close else f"Where is {token.text} declared?"
        return _Problem("Incomplete", (token,), f"{token.text} is not declared", hint)

    def _ambiguous(self, term: Recognized) -> _Problem | None:
        """A name with several declarations, when the term can be nothing but a reference."""
        reference = term.reading("REF")
        if reference is None or len(reference.declarations) < 2 or len(term.readings) > 1:
            return None
        places = " and ".join(f"{d.type} (line {d.line})" for d in reference.declarations)
        first = reference.declarations[0]
        return _Problem(
            "Ambiguous",
            term.tokens,
            f"{term.text} names several declarations: {places}",
            f'Write the type noun first: {first.type} "{first.name}".',
        )

    # Unknown words ---------------------------------------------------------------------

    def _unknown(self, tokens: list[Token], at: int, start: bool) -> _Problem:
        token = tokens[at]
        if not self.known:
            return _Problem("quiet")
        provider = self._provider(tokens, at, start)
        if provider is not None:
            run, name, version = provider
            if name in self.reported:
                return _Problem("quiet")  # its import was reported, once
            self.reported.add(name)
            text = " ".join(t.text for t in run)
            message = f"'{text}' is a term of module '{name}', which is not imported"
            return _Problem("Incomplete", run, message, f'Import "{name}" version "{version}".')
        if VARIABLE.fullmatch(token.text) and not self.unbound:
            return _Problem("quiet")
        if VARIABLE.fullmatch(token.text):
            message = f"the variable {token.text} is not bound"
            hint = "Bind it in the header of a flow, or with a quantifier: every request R."
            return _Problem("Incomplete", (token,), message, hint)
        inner = token.text[1:] if start else token.text
        if any(c.isupper() or c.isdigit() for c in inner):
            return self._undeclared(token, token.text)
        message = f"'{token.text}' is not a word of VSE, a term of an imported module or a name"
        words = {" ".join(w) for w in self.vocabulary.terms if len(w) == 1}
        close = difflib.get_close_matches(token.text.lower(), words, n=1, cutoff=0.85)
        return _Problem(
            "NoParse", (token,), message, f"Did you mean '{close[0]}'?" if close else None
        )

    def _provider(
        self, tokens: list[Token], at: int, start: bool
    ) -> tuple[tuple[Token, ...], str, str] | None:
        """The longest term of a shipped module that begins here and is not imported."""
        shipped = _shipped_terms()
        for length in range(min(8, len(tokens) - at), 0, -1):
            run = tuple(tokens[at : at + length])
            words = tuple(t.text for t in run)
            for form in (words, lowered(words)) if start else (words,):
                if form in shipped and shipped[form][0] not in self.vocabulary.imported:
                    return run, *shipped[form]
        return None


@dataclass(frozen=True)
class _Problem:
    """What is wrong with a term. The class "quiet" means that the cause is reported."""

    cls: str
    tokens: tuple[Token, ...] = ()
    message: str = ""
    suggestion: str | None = None

    def diagnostic(self) -> Diagnostic:
        return Diagnostic(self.cls, span_of(list(self.tokens)), self.message, self.suggestion)


def recognize(
    document: Document, names: Names, known: bool = True
) -> tuple[list[Sentence], list[Diagnostic]]:
    recognizer = Recognizer(document, names, known)
    return recognizer.run(), recognizer.diagnostics

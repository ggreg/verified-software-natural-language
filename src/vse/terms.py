"""Term recognition: the second pass of SPEC.md section 5.3.

Splits each sentence into terms by longest match over the vocabulary, the declared names and
the defined terms. A term keeps one reading for each class. The sentence form chooses the
class later (section 6.4), so this stage reports only what no form could repair: a word that
nothing defines, a reference without a declaration, an unbound variable.
"""

from __future__ import annotations

import difflib
from collections.abc import Iterable
from dataclasses import dataclass, field

from vse.diagnostics import Diagnostic
from vse.document import PROFILE, Document, Node, span_of
from vse.layout import Token
from vse.modules import VARIABLE, Entry, Term, Vocabulary, shipped_terms
from vse.names import Declaration, Names, looks_like_a_name, lowered
from vse.units import NUMBER_WORDS, Unit

SUGGESTIONS = 20  # for each document; comparing a name with every other one is slow
LONGEST_NUMBER = 1000  # digits; Python refuses to convert much longer ones
# The rejected words of SPEC.md 6.1, with what to write in their place.
_MODAL = "Write 'must' for an obligation or 'may' for a permission."
REPLACEMENTS = {
    "may not": "Write 'must not'.",
    "should": _MODAL,
    "shall": _MODAL,
    "will": _MODAL,
    "can": _MODAL,
}
THRESHOLD = "State a limit with a number and a unit, such as: at most 500 milliseconds."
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
    complete: bool = True  # False when a term has a problem
    skipped: bool = False  # True when that problem has its cause elsewhere, and no diagnostic


class Recognizer:
    def __init__(self, document: Document, names: Names, known: bool = True) -> None:
        """`known` is False when names or vocabulary may be missing, as in a lone profile."""
        self.document = document
        self.vocabulary: Vocabulary = document.vocabulary
        self.names = names
        self.known = known
        # A module that failed to load may define any word. It defines no names or variables.
        self.words_known = known and not document.failed_user_modules
        self.suggestions = 0
        self.longest = max(self.vocabulary.longest, names.longest)
        self.reported = set(document.missing) | document.failed
        self.refused = False  # whether the current sentence defines a term that exists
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
        self.document.missing |= self.reported - self.document.failed
        return out

    def sentence(self, node: Node) -> Sentence:
        sentence = Sentence(node)
        tokens = node.body
        starts = node.form is None  # the body of a declaration continues a sentence
        bound = {a.variable[1] for a in node.ancestors() if a.variable}
        # A rejected header may have lost its binding, and it is reported.
        self.refused = id(node) in self.names.refused  # a wrong definition is reported once
        self.unbound = not any(a.rejected for a in node.ancestors())
        at = 0
        while at < len(tokens):
            term, problem = self._term(tokens, at, starts and at == 0, sentence.terms, bound)
            # One problem for each sentence: the words after it are often wrong because of it.
            if problem is not None and sentence.complete:
                sentence.complete = False
                if problem.cls == "quiet":
                    sentence.skipped = True
                else:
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
            term = Recognized((token,), (Reading("NUMBER", "digits"),))
            if sum(c.isdigit() for c in token.text.lstrip("0_,")) > LONGEST_NUMBER:
                message = f"a number with more than {LONGEST_NUMBER} digits is not supported"
                return term, _Problem("Unsupported", (token,), message)
            return term, None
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
                return term, self._rejected(term) or self._ambiguous(term, before)
        return Recognized((token,), ()), self._unknown(tokens, at, start, before)

    def _rejected(self, term: Recognized) -> _Problem | None:
        """A word that VSE leaves out on purpose: `should`, `low` (SPEC.md 6.1)."""
        if self.refused or any(r.role != "rejected" for r in term.readings):
            return None
        hint = REPLACEMENTS.get(term.text.lower(), THRESHOLD)
        return _Problem("NoParse", term.tokens, f"'{term.text}' is not used in VSE", hint)

    def _readings(
        self, run: tuple[Token, ...], start: bool, before: list[Recognized], bound: set[str]
    ) -> list[Reading]:
        if any(t.kind != "WORD" for t in run):
            return []
        written = tuple(t.text for t in run)
        if lowered(written) == ("number", "of") and ("number",) in self.names.defined:
            return []  # the term `number` of this document, with its owner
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
        after = before[-1]
        for term in reversed(before[:-1]):
            if term.text.lower() in QUANTIFIERS:
                return True
            # One type noun, and another only before a name. In `every tenant stores Q` the
            # word `stores` is therefore a verb.
            noun = "TYPE" in term.classes and "REF" in after.classes
            if not noun and not term.classes & {"QUALIFIER", "REF"}:
                return False
            after = term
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
        """Keep those of the type noun right before the name: `request class "Interactive"`.

        A word that is also a verb may be one here: `Every tenant must use "KVFabric"`. The
        sentence form decides that, so nothing is dropped.
        """
        noun = self._noun(before)
        if noun is None:
            return declarations
        return [d for d in declarations if self.vocabulary.is_a(d.type, noun)]

    @staticmethod
    def _noun(before: list[Recognized]) -> Entry | None:
        if not before or before[-1].classes & {"VERB", "VERB-BASE"}:
            return None
        noun = before[-1].reading("TYPE")
        return noun.entries[0] if noun is not None else None

    def _quoted(self, token: Token, before: list[Recognized]) -> tuple[Recognized, _Problem | None]:
        name = token.text[1:-1]
        declared = self.names.declarations.get(name, [])
        fitting = self._of_type(declared, before)
        term = Recognized((token,), (Reading("REF", "quoted", declarations=tuple(fitting)),))
        if fitting:
            return term, self._ambiguous(term, before)
        if not self.known:
            return term, _Problem("quiet")
        if declared:
            return term, self._other_type((token,), declared, before)
        return term, self._undeclared(token, name)

    def _other_type(
        self, run: tuple[Token, ...], declared: list[Declaration], before: list[Recognized]
    ) -> _Problem:
        noun = self._noun(before)
        text = " ".join(t.text for t in run)
        message = f"{text} is declared as {declared[0].type}, not as {noun.id if noun else '?'}"
        return _Problem("Incomplete", run, message)

    def _undeclared(self, token: Token, name: str) -> _Problem:
        if name in self.names.uncertain:
            return _Problem("quiet")  # its declaration is reported
        close = self._close(name, self.names.declarations, 0.6)
        hint = f'Did you mean "{close[0]}"?' if close else f"Where is {token.text} declared?"
        return _Problem("Incomplete", (token,), f"{token.text} is not declared", hint)

    def _close(self, word: str, known: Iterable[str], cutoff: float) -> list[str]:
        self.suggestions += 1
        if self.suggestions > SUGGESTIONS:
            return []
        return difflib.get_close_matches(word, known, n=1, cutoff=cutoff)

    def _ambiguous(self, term: Recognized, before: list[Recognized]) -> _Problem | None:
        """A name with several declarations, when the term can be nothing but a reference."""
        reference = term.reading("REF")
        if reference is None or len(reference.declarations) < 2 or len(term.readings) > 1:
            return None
        if before and "TYPE" in before[-1].classes and self._noun(before) is None:
            return None  # a noun or a verb stands before it; the sentence form decides
        places = " and ".join(f"{d.type} (line {d.line})" for d in reference.declarations)
        first = reference.declarations[0]
        return _Problem(
            "Ambiguous",
            term.tokens,
            f"{term.text} names several declarations: {places}",
            f'Write the type noun first: {first.type} "{first.name}".',
        )

    # Unknown words ---------------------------------------------------------------------

    def _unknown(
        self, tokens: list[Token], at: int, start: bool, before: list[Recognized]
    ) -> _Problem:
        token = tokens[at]
        if not self.known:
            return _Problem("quiet")
        for length in range(min(self.names.longest, len(tokens) - at), 0, -1):
            run = tuple(tokens[at : at + length])
            declared = self.names.bare.get(tuple(t.text for t in run))
            if declared:  # a declared name that the type noun before it does not fit
                return self._other_type(run, declared, before)
        provider = self._provider(tokens, at, start)
        if provider is not None:
            run, name, version = provider
            if name in self.reported:
                return _Problem("quiet")  # its import was reported, once
            self.reported.add(name)
            text = " ".join(t.text for t in run)
            message = f"'{text}' is a term of module '{name}', which is not imported"
            hint = f'Import "{name}" version "{version}".'
            if self.document.layer == PROFILE:
                hint = f"Add to the specification of this profile: {hint}"
            return _Problem("Incomplete", run, message, hint)
        if VARIABLE.fullmatch(token.text):
            if not self.unbound:
                return _Problem("quiet")
            message = f"the variable {token.text} is not bound"
            hint = "Bind it in the header of a flow, or with a quantifier: every request R."
            return _Problem("Incomplete", (token,), message, hint)
        if not self.words_known:
            return _Problem("quiet")
        if looks_like_a_name(token.text[1:] if start else token.text):
            return self._undeclared(token, token.text)
        message = f"'{token.text}' is not a word of VSE, a term of an imported module or a name"
        words = {" ".join(w) for w in self.vocabulary.terms if len(w) == 1}
        close = self._close(token.text.lower(), words, 0.85)
        hint = f"Did you mean '{close[0]}'?" if close else None
        return _Problem("NoParse", (token,), message, hint)

    def _provider(
        self, tokens: list[Token], at: int, start: bool
    ) -> tuple[tuple[Token, ...], str, str] | None:
        """The longest term that covers this word, of a shipped module that is not imported.

        It may begin earlier: `request` is a term of core, `request class` is not.
        """
        shipped = shipped_terms()
        for length in range(8, 0, -1):
            for first in range(max(0, at - length + 1), at + 1):
                run = tuple(tokens[first : first + length])
                if len(run) < length:
                    continue
                words = tuple(t.text for t in run)
                starts = first == 0 and (start or first < at)
                for form in (words, lowered(words)) if starts else (words,):
                    if form in shipped and shipped[form][0] not in self.vocabulary.imported:
                        return run, *shipped[form]
        return None


@dataclass(frozen=True)
class _Problem:
    """What is wrong with a term. The class "quiet" has no diagnostic.

    Its cause is elsewhere: a failed import, a rejected declaration, a missing specification.
    The sentence counts as not parsed.
    """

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

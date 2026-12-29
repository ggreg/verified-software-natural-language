"""Syntax highlighting for VSE source text.

The classification is lexical. It uses the tokens of SPEC.md section 4 and the word lists of
section 6.1, and needs no parser, so it also works on text that has errors. It can therefore
be wrong where meaning depends on the sentence form: a word is colored by what it is, not by
the role it plays.

`site/viz.js` repeats these rules for the playground. `tests/test_highlight.py` compares the
two. Change both together.
"""

from __future__ import annotations

import html
import re

from vse.layout import TOKEN

CLASSES = (
    "keyword",  # block kind or type noun in a header or declaration
    "string",  # a quoted name
    "number",
    "unit",
    "modal",  # must, must not, may
    "function",  # function words of SPEC.md 6.1 and the fixed words of forms and headers
    "variable",
    "comment",  # a Note block
    "invalid",  # a rejected word or a character the lexer refuses
)

MODALS = ("must not", "must", "may")
REJECTED = ("may not", "should", "shall", "will", "can")
FUNCTION_WORDS = (
    "exactly one of", "no faster than", "at least", "at most", "more than", "less than",
    "greater than", "fall below", "for each", "increase by", "every", "each", "any", "no",
    "exactly", "exceed", "exceeds", "below", "above", "equals", "and", "or", "unless", "when", "if",
    "while", "as", "before", "after", "concurrently", "within", "until", "eventually",
    "assuming", "once", "twice", "times", "under",
)  # fmt: skip
CORE_UNITS = (
    "percentage points", "percentage point", "percent",
    "byte", "bytes", "KB", "MB", "GB", "TB", "PB", "KiB", "MiB", "GiB", "TiB", "PiB",
    "millisecond", "milliseconds", "second", "seconds", "minute", "minutes", "hour", "hours",
)  # fmt: skip

# Words that open a one-line declaration: the roots and block kinds of SPEC.md 5.2 and the
# type nouns of the 0.4 modules (section 9). In a header, any words before the name count.
DECLARED_KINDS = frozenset((
    "System", "Reference", "Profile", "Workload", "Scenario", "Flow", "Concurrency", "Policy",
    "Dependency", "Contract", "Invariant", "Liveness", "Regression", "Termination",
    "Measurement", "Experiment", "Evaluation", "Baseline", "Binding",
    "Service", "Replica", "Instance", "Database", "Store", "Queue", "Scheduler", "Resource",
    "Hardware", "Placement", "Configuration", "Tenant", "Session", "Model", "Pool", "Worker",
    "Request class",
))  # fmt: skip

VARIABLE = re.compile(r"[B-HJ-Z][0-9]*")


def _phrases(words: tuple[str, ...]) -> list[list[str]]:
    return sorted((w.split(" ") for w in words), key=len, reverse=True)


_GROUPS = (
    ("invalid", _phrases(REJECTED)),
    ("modal", _phrases(MODALS)),
    ("function", _phrases(FUNCTION_WORDS)),
)
_UNITS = _phrases(CORE_UNITS)

Segment = tuple[str, str | None]


def _line(line: str, starts_item: bool) -> tuple[list[Segment], bool, bool]:
    """Classify one line that is not inside a Note.

    `starts_item` says whether the line begins a sentence or header, as opposed to continuing
    one. The second result says whether the next line begins one. The third says whether the
    line ends with a `Note:` header.
    """
    tokens = [(m.lastgroup, m.group()) for m in TOKEN.finditer(line)]
    solid = [i for i, (kind, _) in enumerate(tokens) if kind != "WS"]  # indexes of real tokens
    kinds = [tokens[i][0] for i in solid]
    texts = [tokens[i][1] for i in solid]
    classes: list[str | None] = [None] * len(solid)

    def word(n: int) -> str | None:
        """The word at position n, lowercased where a sentence can start."""
        if n >= len(solid) or kinds[n] != "WORD":
            return None
        initial = starts_item if n == 0 else kinds[n - 1] == "PERIOD"
        return texts[n].lower() if initial else texts[n]

    def match(n: int, phrases: list[list[str]]) -> int:
        """Length of the longest phrase that starts at position n, or 0."""
        for phrase in phrases:
            if all(word(n + k) == part for k, part in enumerate(phrase)):
                return len(phrase)
        return 0

    for n, kind in enumerate(kinds):
        if kind == "STRING":
            classes[n] = "string"
        elif kind == "BAD":
            classes[n] = "invalid"
        elif kind == "NUMBER":
            classes[n] = "number"

    # Keywords. A line may hold several items, so look at each run of tokens that starts one.
    opens_note = False
    starts = [n for n in range(len(solid)) if (starts_item if n == 0 else kinds[n - 1] == "PERIOD")]
    for at, start in enumerate(starts):
        last = at == len(starts) - 1
        end = len(solid) if last else starts[at + 1]
        if kinds[start] != "WORD":
            continue
        strings = [n for n in range(start, end) if kinds[n] == "STRING"]
        named = bool(strings) and all(k == "WORD" for k in kinds[start : strings[0]])
        if last and kinds[-1] == "COLON":  # a block header
            if texts[start:] == ["Note", ":"]:
                classes[start:] = ["comment", "comment"]
                opens_note = True
            elif named and texts[start] not in ("On", "Repeat"):
                classes[start : strings[0]] = ["keyword"] * (strings[0] - start)
            else:
                classes[start] = "keyword"
        elif named and " ".join(texts[start : strings[0]]) in DECLARED_KINDS:
            classes[start : strings[0]] = ["keyword"] * (strings[0] - start)

    # Units: after a number, a core unit, then any chain of "/ word" or "per word".
    for n, kind in enumerate(kinds):
        if kind != "NUMBER":
            continue
        end = n + 1 + match(n + 1, _UNITS)
        chained = lambda at: (  # noqa: E731
            at + 1 < len(solid)
            and kinds[at + 1] == "WORD"
            and (texts[at] == "/" or texts[at] == "per")
        )
        if end == n + 1 and kinds[n + 1 : n + 2] == ["WORD"] and chained(n + 2):
            end = n + 2  # a count unit, recognized by the rate that follows: requests/second
        if end > n + 1:
            while chained(end):
                end += 2
            classes[n + 1 : end] = ["unit"] * (end - n - 1)

    n = 0
    while n < len(solid):
        if classes[n] is None and kinds[n] == "WORD":
            for name, phrases in _GROUPS:
                length = match(n, phrases)
                if length and all(c is None for c in classes[n : n + length]):
                    classes[n : n + length] = [name] * length
                    n += length - 1
                    break
            else:
                if VARIABLE.fullmatch(texts[n]):
                    classes[n] = "variable"
        n += 1

    by_token = dict(zip(solid, classes, strict=True))
    ends_item = kinds[-1] in ("PERIOD", "COLON") if kinds else starts_item
    pieces = [(text, by_token.get(i)) for i, (_, text) in enumerate(tokens)]
    return pieces, ends_item, opens_note


def segments(text: str) -> list[Segment]:
    """Split text into (text, class) pieces. Joined, the pieces equal the input."""
    out: list[Segment] = []
    note_indent: int | None = None
    starts_item = True
    item_indent = 0  # indentation of the last item that began a line, as the layout stage counts
    lines = text.split("\n")
    for number, raw in enumerate(lines):
        line = raw.removesuffix("\r")
        ending = raw[len(line) :] + ("\n" if number < len(lines) - 1 else "")
        indent = len(line) - len(line.lstrip(" "))
        blank = not line.strip(" ")
        if note_indent is not None and (blank or indent > note_indent):
            out.append((line, None if blank else "comment"))
        else:
            if starts_item and not blank:
                item_indent = indent
            pieces, starts_item, opens_note = _line(line, starts_item)
            # An item that starts in the middle of a line has the indentation of the one before.
            note_indent = item_indent if opens_note else None
            out.extend(pieces)
        if ending:
            out.append((ending, None))
    return _merge(out)


def _merge(pieces: list[Segment]) -> list[Segment]:
    """Drop empty pieces and join neighbors of the same class."""
    out: list[Segment] = []
    for text, name in pieces:
        if not text:
            continue
        if out and out[-1][1] == name:
            out[-1] = (out[-1][0] + text, name)
        else:
            out.append((text, name))
    return out


def to_html(text: str) -> str:
    """Spans with class `vse-<class>`. The caller supplies the enclosing element."""
    return "".join(
        html.escape(piece, quote=False)
        if name is None
        else f'<span class="vse-{name}">{html.escape(piece, quote=False)}</span>'
        for piece, name in segments(text)
    )


ANSI = {
    "keyword": "1;34",
    "string": "32",
    "number": "33",
    "unit": "33",
    "modal": "1;31",
    "function": "35",
    "variable": "3",
    "comment": "2;3",
    "invalid": "4;31",
}


def to_ansi(text: str) -> str:
    """Terminal colors. A colored piece never spans lines."""
    return "".join(
        piece if name is None else f"\x1b[{ANSI[name]}m{piece}\x1b[0m"
        for piece, name in segments(text)
    )

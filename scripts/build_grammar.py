#!/usr/bin/env python3
"""Generate the TextMate grammar for VSE from the word lists in vse.highlight.

Writes editors/vscode/syntaxes/vse.tmLanguage.json. With --check, fails if the file differs.

A TextMate grammar works line by line with regular expressions. It approximates
vse.highlight: it cannot tell a continuation line from the start of a sentence.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from vse import highlight

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "editors" / "vscode" / "syntaxes" / "vse.tmLanguage.json"
WORD = r"[A-Za-z][A-Za-z0-9]*(?:['\-][A-Za-z0-9]+)*"


def alternation(words: tuple[str, ...], capitalized: bool = True) -> str:
    """Longest first. A sentence may start with any of them, so add the capitalized forms."""
    forms = set(words)
    if capitalized:
        forms |= {w[0].upper() + w[1:] for w in words}
    ordered = sorted(forms, key=lambda w: (-len(w), w))
    return "|".join(re.escape(w).replace(r"\ ", " ") for w in ordered)


# A word of the language may contain hyphens and apostrophes (SPEC.md 4.1), so "\b" is not a
# word boundary here: it would find "no" inside "no-op".
BEFORE = r"(?<![A-Za-z0-9'\-])"
AFTER = r"(?![A-Za-z0-9'\-])"


def words(pattern: str) -> str:
    return f"{BEFORE}(?:{pattern}){AFTER}"


def grammar() -> dict:
    function = alternation(highlight.FUNCTION_WORDS)
    units = alternation(highlight.CORE_UNITS, capitalized=False)
    kinds = alternation(tuple(highlight.DECLARED_KINDS), capitalized=False)
    chain = rf"(?:(?: ?/ ?| per ){WORD})"
    return {
        "$schema": "https://raw.githubusercontent.com/martinring/tmlanguage/master/tmlanguage.json",
        "name": "Verifiable Systems English",
        "scopeName": "source.vse",
        "fileTypes": ["vse"],
        "patterns": [
            {
                "name": "comment.block.note.vse",
                "begin": r"^( *)Note:\s*$",
                "while": r"^(?:\1 +\S|\s*$)",
            },
            {
                "comment": "On and Repeat headers: only the first word is the kind.",
                "match": r"^ *(On|Repeat)(?= .*:\s*$)",
                "captures": {"1": {"name": "storage.type.block.vse"}},
            },
            {
                "comment": "Header with a name: the kind or type noun before the name.",
                "match": rf'^ *({WORD}(?: {WORD})*)(?= "[^"]*".*:\s*$)',
                "captures": {"1": {"name": "storage.type.block.vse"}},
            },
            {
                "comment": "Header without a name.",
                "match": rf"^ *({WORD})(?=.*:\s*$)",
                "captures": {"1": {"name": "storage.type.block.vse"}},
            },
            {
                "comment": "One-line declaration: a root, block kind or type noun, then a name.",
                "match": rf'^ *({kinds})(?= "[^"]*")',
                "captures": {"1": {"name": "storage.type.block.vse"}},
            },
            {"name": "string.quoted.double.vse", "match": r'"[^"\n]*"'},
            {
                "comment": "A number, then a core unit or a rate such as requests/second.",
                "match": rf"{BEFORE}([0-9]+(?:[_,][0-9]+)*(?:\.[0-9]+)?%?)"
                rf"(?: ((?:{units}){AFTER}{chain}*|{WORD}{chain}+))?",
                "captures": {
                    "1": {"name": "constant.numeric.vse"},
                    "2": {"name": "keyword.other.unit.vse"},
                },
            },
            {
                "name": "invalid.illegal.rejected-word.vse",
                "match": words(alternation(highlight.REJECTED)),
            },
            {
                "name": "keyword.control.modal.vse",
                "match": words(alternation(highlight.MODALS)),
            },
            {"name": "keyword.operator.word.vse", "match": words(function)},
            {"name": "variable.parameter.vse", "match": words("[B-HJ-Z][0-9]*")},
            {
                "comment": "A character the lexer refuses (SPEC.md 4.1).",
                "name": "invalid.illegal.character.vse",
                "match": r"[^A-Za-z0-9 \"'\-.,:\[\]()/%_\r\n]",
            },
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = json.dumps(grammar(), indent=2) + "\n"
    if args.check:
        if not TARGET.exists() or TARGET.read_text(encoding="utf-8") != text:
            print(f"{TARGET.relative_to(ROOT)} is out of date. Run scripts/build_grammar.py.")
            return 1
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

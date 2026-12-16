"""Syntax highlighting: vse.highlight, its JavaScript copy, the CLI and the editor grammar."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from vse import highlight
from vse.cli import main
from vse.highlight import segments

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = [p.read_text(encoding="utf-8") for p in sorted((ROOT / "examples").glob("*.vse"))]
REJECT = json.loads((ROOT / "conformance" / "reject.json").read_text(encoding="utf-8"))["cases"]
LISTINGS = [
    p.read_text(encoding="utf-8") for p in sorted((ROOT / "conformance/listings").glob("*.txt"))
]


def classed(text: str) -> list[tuple[str, str]]:
    """The colored pieces only."""
    return [(piece, name) for piece, name in segments(text) if name]


def test_header_with_a_name():
    assert classed('Request class "Interactive":\n') == [
        ("Request", "keyword"), ("class", "keyword"), ('"Interactive"', "string"),
    ]  # fmt: skip


def test_header_without_a_name_and_a_variable():
    assert classed("On cancellation of R:\n") == [("On", "keyword"), ("R", "variable")]
    assert classed('Flow "Generate" for each request R2:\n') == [
        ("Flow", "keyword"), ('"Generate"', "string"), ("for", "function"),
        ("each", "function"), ("R2", "variable"),
    ]  # fmt: skip


def test_root_and_one_line_declarations():
    assert classed('System "S".') == [("System", "keyword"), ('"S"', "string")]
    assert classed('Tenant "T" uses request class "L".')[0] == ("Tenant", "keyword")
    assert classed('Under "Interactive", latency must be at most 5 seconds.')[0] == (
        "Under", "function",
    )  # fmt: skip


def test_threshold_sentence():
    assert classed("TTFT p99 must not exceed 500 milliseconds.") == [
        ("must", "modal"), ("not", "modal"), ("exceed", "function"),
        ("500", "number"), ("milliseconds", "unit"),
    ]  # fmt: skip


def test_units():
    assert classed("Rate is 20 requests/second.")[1] == ("requests/second", "unit")
    assert classed("Use 80 KiB per token per GPU.")[1:] == [
        ("KiB", "unit"), ("per", "unit"), ("token", "unit"), ("per", "unit"), ("GPU", "unit"),
    ]  # fmt: skip
    assert classed("Change is 5 percentage points.")[1:] == [
        ("percentage", "unit"), ("points", "unit"),
    ]  # fmt: skip
    assert classed("Probability is 75%.") == [("75%", "number")]
    assert classed("Contains 2 workers.") == [("2", "number")]  # a count is not a core unit


def test_longest_phrase_wins():
    assert classed("Use exactly one of them.")[0:3] == [
        ("exactly", "function"), ("one", "function"), ("of", "function"),
    ]  # fmt: skip
    assert classed("A session may not accept it.") == [("may", "invalid"), ("not", "invalid")]
    assert classed("A session may accept it.") == [("may", "modal")]


def test_rejected_words_and_bad_characters():
    assert classed("Latency should be low.") == [("should", "invalid")]
    assert classed("Latency ≤ 5 seconds.")[0] == ("≤", "invalid")


def test_function_word_is_matched_lowercase_only_where_a_sentence_starts():
    assert classed("Every request is counted. No request is lost.") == [
        ("Every", "function"), ("No", "function"),
    ]  # fmt: skip
    assert classed("Weight precision is No.") == []
    # A and I are English words, not variables.
    assert classed("A block is held by I.") == []


def test_continuation_line_is_not_a_declaration():
    text = 'Transfer the cache of R to "Decode"\n    through "KVFabric".\n'
    assert ("through", "keyword") not in classed(text)
    assert classed('Each worker\n  serves\n  "M".\nPool "P":\n')[-2] == ("Pool", "keyword")


def test_note_block_is_a_comment_until_the_indentation_returns():
    text = 'Note:\n  Costs $5, must not parse.\n\n  More.\nSystem "S".\n'
    assert classed(text) == [
        ("Note:", "comment"), ("  Costs $5, must not parse.", "comment"),
        ("  More.", "comment"), ("System", "keyword"), ('"S"', "string"),
    ]  # fmt: skip
    nested = 'Pool "P":\n  Note:\n    free must text\n  Contains 2 workers.\n'
    assert ("    free must text", "comment") in classed(nested)
    assert ("2", "number") in classed(nested)


@pytest.mark.parametrize("text", EXAMPLES + LISTINGS + [c["text"] for c in REJECT] + ["", "\r\n"])
def test_pieces_join_to_the_input_and_use_known_classes(text):
    pieces = segments(text)
    assert "".join(piece for piece, _ in pieces) == text
    assert {name for _, name in pieces} <= {None, *highlight.CLASSES}
    assert all(piece for piece, _ in pieces)


def test_html_escapes_and_wraps():
    # "&" is not a character of the language, so it is marked as well as escaped.
    assert highlight.to_html('Limit is 5 & "a<b".') == (
        'Limit is <span class="vse-number">5</span> <span class="vse-invalid">&amp;</span> '
        '<span class="vse-string">"a&lt;b"</span>.'
    )


def test_ansi_colors_each_line_of_a_note_separately():
    out = highlight.to_ansi("Note:\n  one\n  two\n")
    assert out.count("\x1b[0m") == 3
    assert re.sub(r"\x1b\[[0-9;]*m", "", out) == "Note:\n  one\n  two\n"


def test_cli_highlight(tmp_path, capsys):
    source = tmp_path / "a.vse"
    source.write_text("Layer count is 80.\n", encoding="utf-8")
    assert main(["highlight", str(source)]) == 0
    assert "\x1b[33m80\x1b[0m" in capsys.readouterr().out
    assert main(["highlight", "--html", str(source)]) == 0
    assert capsys.readouterr().out.startswith('<pre class="vse"><code>Layer count is <span')
    assert main(["highlight", str(tmp_path / "missing.vse")]) == 2


# ---- JavaScript copy -----------------------------------------------------------------

SCRIPT = """
const { highlightSegments } = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
console.log(JSON.stringify(cases.map((text) => highlightSegments(text))));
"""


def word_cases() -> list[str]:
    """Every listed word and unit, mid-sentence and at the start of a sentence."""
    words = highlight.MODALS + highlight.REJECTED + highlight.FUNCTION_WORDS
    cases = [f"The thing {w} it. {w[0].upper() + w[1:]} thing is here." for w in words]
    cases += [f"Limit is 5 {u} and 5 {u}/GPU per host." for u in highlight.CORE_UNITS]
    return cases


def test_javascript_highlighter_matches_python():
    if shutil.which("node") is None:
        if os.environ.get("CI"):
            pytest.fail("node is required in continuous integration")
        pytest.skip("node is not installed")
    cases = EXAMPLES + LISTINGS + [c["text"] for c in REJECT] + word_cases()
    cases += ["", "\n", "A is 1.\r\nB is 2.\r\n", 'Name is "😀" $ R.', "Note:\n\n  x\n y\nNote:\n"]
    run = subprocess.run(
        ["node", "-e", SCRIPT, str(ROOT / "site" / "viz.js")],
        input=json.dumps(cases), capture_output=True, text=True, check=True,
    )  # fmt: skip
    actual = json.loads(run.stdout)
    for text, got in zip(cases, actual, strict=True):
        want = [list(piece) for piece in segments(text)]
        assert got == want, f"viz.js disagrees with vse.highlight on {text[:60]!r}"


# ---- Editor grammar ------------------------------------------------------------------

GRAMMAR = ROOT / "editors" / "vscode" / "syntaxes" / "vse.tmLanguage.json"


def test_grammar_file_is_up_to_date():
    run = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_grammar.py"), "--check"],
        capture_output=True, text=True,
    )  # fmt: skip
    assert run.returncode == 0, run.stdout


def test_grammar_patterns_compile_and_match():
    """Python's engine stands in for the editor's. The Note rule uses a back-reference
    between two patterns, which only the editor can resolve, so it is checked by shape."""
    patterns = json.loads(GRAMMAR.read_text(encoding="utf-8"))["patterns"]
    by_scope = {}
    for pattern in patterns:
        scope = pattern.get("name") or pattern["captures"]["1"]["name"]
        if "match" in pattern:
            by_scope.setdefault(scope, []).append(re.compile(pattern["match"]))
    note = patterns[0]
    assert re.compile(note["begin"]).match("  Note:") and "\\1" in note["while"]

    def first(scope: str, text: str) -> str | None:
        found = [m for r in by_scope[scope] if (m := r.search(text))]
        return found[0].group(1 if found[0].re.groups else 0) if found else None

    assert first("storage.type.block.vse", 'Request class "Interactive":') == "Request class"
    assert first("storage.type.block.vse", "On cancellation of R:") == "On"
    assert first("storage.type.block.vse", 'System "S".') == "System"
    assert first("storage.type.block.vse", 'Under "Interactive", it is 5.') is None
    assert first("string.quoted.double.vse", 'Pool "Prefill":') == '"Prefill"'
    assert first("keyword.control.modal.vse", "It must not fail.") == "must not"
    assert first("invalid.illegal.rejected-word.vse", "It may not fail.") == "may not"
    assert first("keyword.operator.word.vse", "Hold at most 5.") == "at most"
    assert first("variable.parameter.vse", "Schedule R2 on it.") == "R2"
    [number] = by_scope["constant.numeric.vse"]
    assert number.search("Rate is 20 requests/second.").groups() == ("20", "requests/second")
    assert number.search("Limit is 1,000.5 GiB per token.").groups() == ("1,000.5", "GiB per token")
    assert number.search("Contains 2 workers.").groups() == ("2", None)
    assert number.search("TTFT p99 is fine.") is None

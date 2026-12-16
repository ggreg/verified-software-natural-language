"""Diagnostics (SPEC.md section 13) and the `vse check` command."""

import json
from pathlib import Path

import pytest

from vse.cli import main
from vse.compile import compile_text
from vse.diagnostics import CLASSES, Diagnostic, Span, render

ROOT = Path(__file__).resolve().parent.parent
REJECT = json.loads((ROOT / "conformance" / "reject.json").read_text(encoding="utf-8"))["cases"]
LAYOUT_CASES = [c for c in REJECT if c["checked_by"] == "layout"]

# Where each layout case must point: line, column, end column (exclusive).
SPANS = {
    "hyphenated-quantity": (1, 34, 35),
    "glued-unit": (1, 29, 30),
    "missing-period": (2, 1, 2),
    "colon-mid-line": (1, 15, 16),
    "uneven-indent": (3, 3, 4),
    "empty-block": (1, 1, 2),
    "abbreviation": (1, 16, 17),
    "symbol-comparator": (1, 9, 10),
    "lowercase-start": (1, 1, 8),
}


def test_the_seven_classes_of_section_13():
    assert set(CLASSES) == {
        "NoParse", "Ambiguous", "Incomplete", "TypeError", "Conflict", "Finding", "Unsupported"
    }  # fmt: skip
    with pytest.raises(ValueError):
        Diagnostic("Warning", Span.at(1, 1), "no such class")


def test_every_layout_case_has_an_expected_span():
    assert {c["id"] for c in LAYOUT_CASES} == set(SPANS)


@pytest.mark.parametrize("case", LAYOUT_CASES, ids=lambda c: c["id"])
def test_layout_case_is_one_noparse_diagnostic_at_the_right_place(case):
    result = compile_text(case["text"])
    assert not result.ok and result.items == []
    [diagnostic] = result.diagnostics
    assert diagnostic.cls == case["class"] == "NoParse"
    assert case["message"] in diagnostic.message
    span = diagnostic.span
    assert (span.line, span.column, span.end_column) == SPANS[case["id"]]


def test_a_valid_document_has_no_diagnostics():
    result = compile_text('Pool "Prefill":\n  Contains 2 workers.\n')
    assert result.ok and len(result.items) == 1


def test_render_marks_the_span_under_the_source_line():
    text = "Layer count is 80.\nlatency must be at most 5 seconds.\n"
    [diagnostic] = compile_text(text).diagnostics
    assert render(diagnostic, text, "a.vse").splitlines() == [
        "a.vse:2:1: NoParse: the first word of an item is capitalized",
        "  | latency must be at most 5 seconds.",
        "  | ^^^^^^^",
    ]


def test_render_shows_a_suggestion_and_survives_a_span_outside_the_text():
    diagnostic = Diagnostic("Incomplete", Span.at(9, 4), "no deadline", "By when?")
    assert render(diagnostic, "One line.\n").splitlines() == [
        "<input>:9:4: Incomplete: no deadline",
        "  suggestion: By when?",
    ]


def test_render_keeps_the_marker_aligned_after_a_tab():
    text = 'Name is "x"\ty.'
    [diagnostic] = compile_text(text).diagnostics
    lines = render(diagnostic, text).splitlines()
    assert lines[1] == '  | Name is "x" y.'
    assert lines[2] == "  | " + " " * 11 + "^"


def test_check_passes_the_examples(capsys):
    files = sorted(str(p) for p in (ROOT / "examples").glob("*.vse"))
    assert main(["check", *files]) == 0
    out = capsys.readouterr().out
    assert "inference-platform.vse: ok, 175 items" in out
    assert "inference-platform.eval.vse: ok, 48 items" in out


def test_check_reports_and_fails(tmp_path, capsys):
    bad = tmp_path / "bad.vse"
    bad.write_text("TTFT p99 must be at most 500ms.\n", encoding="utf-8")
    good = tmp_path / "good.vse"
    good.write_text("Layer count is 80.\n", encoding="utf-8")
    assert main(["check", str(bad), str(good)]) == 1
    out = capsys.readouterr().out
    assert f"{bad}:1:29: NoParse:" in out and f"{good}: ok, 1 items" in out


def test_check_json(tmp_path, capsys):
    bad = tmp_path / "bad.vse"
    bad.write_text("Use a codec, e.g. BF16.\n", encoding="utf-8")
    assert main(["check", "--json", str(bad)]) == 1
    [entry] = json.loads(capsys.readouterr().out)
    assert entry["file"] == str(bad) and entry["items"] == 0
    [diagnostic] = entry["diagnostics"]
    assert diagnostic == {
        "class": "NoParse",
        "line": 1,
        "column": 16,
        "end_column": 17,
        "message": "a period must be followed by a space",
        "suggestion": None,
    }


def test_check_unreadable_file_exits_2(tmp_path, capsys):
    assert main(["check", str(tmp_path / "missing.vse")]) == 2
    assert "cannot read" in capsys.readouterr().err

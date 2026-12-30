"""Diagnostics (SPEC.md section 13) and the `vse check` command."""

import json
import os
import subprocess
import sys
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


@pytest.mark.parametrize(
    "bad", [(0, 1, 1, 2), (1, 0, 1, 2), (1, 5, 1, 2), (2, 1, 1, 9), (1, 3, 1, 3)]
)
def test_span_rejects_ranges_that_are_not_ranges(bad):
    with pytest.raises(ValueError):
        Span(*bad)


def test_diagnostic_rejects_missing_parts():
    with pytest.raises(TypeError):
        Diagnostic("Finding", None, "no span")
    with pytest.raises(ValueError):
        Diagnostic("Finding", Span.at(1, 1), "")
    with pytest.raises(ValueError):
        Diagnostic("Finding", Span.at(1, 1), "message", "")


def test_render_marks_a_span_that_continues_on_later_lines_to_the_end_of_its_first_line():
    text = "At least 99 percent\n  must finish.\n"
    diagnostic = Diagnostic("Unsupported", Span(1, 4, 2, 15), "later")
    assert render(diagnostic, text).splitlines()[1:] == [
        "  | At least 99 percent",
        "  |    ^^^^^^^^^^^^^^^^",
    ]


def test_render_pads_by_display_width():
    wide = 'Name is "日本語" and 5ms.'
    [diagnostic] = compile_text(wide).diagnostics
    assert diagnostic.span.column == 20
    assert render(diagnostic, wide).splitlines()[2] == "  | " + " " * 22 + "^"
    combining = 'Name is "e\u0301" and 5ms.'
    [diagnostic] = compile_text(combining).diagnostics
    assert render(diagnostic, combining).splitlines()[2] == "  | " + " " * 17 + "^"


def test_render_keeps_control_characters_out_of_the_terminal():
    text = "Layer \x1b[31mcount."
    diagnostic = compile_text(text).diagnostics[0]
    shown = render(diagnostic, text)
    assert "\x1b" not in shown and "<U+001B>" in shown


def test_render_clamps_a_span_past_the_end_of_the_line():
    diagnostic = Diagnostic("NoParse", Span.at(1, 12, 40), "past the end")
    assert render(diagnostic, "Short.").splitlines()[2] == "  | " + " " * 11 + "^"


def test_every_layout_case_has_an_expected_span():
    assert {c["id"] for c in LAYOUT_CASES} == set(SPANS)


@pytest.mark.parametrize("case", LAYOUT_CASES, ids=lambda c: c["id"])
def test_layout_case_is_one_noparse_diagnostic_at_the_right_place(case):
    result = compile_text(case["text"])
    assert not result.ok and result.model is None and result.document is None
    [diagnostic] = result.diagnostics
    assert diagnostic.cls == case["class"] == "NoParse"
    assert case["message"] in diagnostic.message
    span = diagnostic.span
    assert (span.line, span.column, span.end_column) == SPANS[case["id"]]
    assert span.end_line == span.line


def test_check_reports_every_layout_violation(tmp_path, capsys):
    path = tmp_path / "a.vse"
    text = "Layer count is $80.\nHead dimension is 128.\nLoad is 500ms.\n"
    path.write_text(text, encoding="utf-8")
    assert [d.cls for d in compile_text(text).diagnostics] == ["NoParse", "NoParse"]
    assert len(compile_text(text).items) == 3
    assert main(["check", str(path)]) == 1
    out = capsys.readouterr().out
    assert f"{path}:1:16: NoParse" in out and f"{path}:3:12: NoParse" in out
    assert out.endswith(f"{path}: 2 problems\n")
    assert main(["layout", str(path)]) == 1
    assert len(capsys.readouterr().err.splitlines()) == 2


def test_a_valid_document_has_no_diagnostics():
    result = compile_text(
        'Import "inference" version "0.4".\nPool "Prefill":\n  Contains 2 workers.\n'
    )
    assert result.ok and len(result.items) == 2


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
    assert main(["check", "--allow-unsupported", *files]) == 0
    out = capsys.readouterr().out
    assert "inference-platform.vse: ok, 179 items, 79 sentences not supported yet\n" in out
    assert "inference-platform.eval.vse: ok, 49 items, 40 sentences not supported yet\n" in out
    assert "Unsupported" not in out and "not checked" not in out


def test_check_reports_and_fails(tmp_path, capsys):
    bad = tmp_path / "bad.vse"
    bad.write_text("TTFT p99 must be at most 500ms.\n", encoding="utf-8")
    good = tmp_path / "good.vse"
    good.write_text(
        'Import "inference" version "0.4".\nModel "M":\n  Layer count is 80.\n', encoding="utf-8"
    )
    assert main(["check", str(bad), str(good)]) == 1
    out = capsys.readouterr().out
    assert f"{bad}:1:29: NoParse:" in out and f"{good}: ok, 3 items" in out


def test_check_json(tmp_path, capsys):
    bad = tmp_path / "bad.vse"
    bad.write_text("Use a codec, e.g. BF16.\n", encoding="utf-8")
    assert main(["check", "--json", str(bad)]) == 1
    [entry] = json.loads(capsys.readouterr().out)
    assert entry["file"] == str(bad) and entry["items"] == 2
    [diagnostic] = entry["diagnostics"]
    assert diagnostic == {
        "class": "NoParse",
        "line": 1,
        "column": 16,
        "end_line": 1,
        "end_column": 17,
        "message": "a period must be followed by a space",
        "suggestion": None,
        "chain": [],
    }


def test_check_unreadable_file_exits_2(tmp_path, capsys):
    assert main(["check", str(tmp_path / "missing.vse")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_check_json_lists_every_file_including_unreadable_ones(tmp_path, capsys):
    good = tmp_path / "good.vse"
    good.write_text(
        'Import "inference" version "0.4".\nModel "M":\n  Layer count is 80.\n', encoding="utf-8"
    )
    bad = tmp_path / "bad.vse"
    bad.write_text("Layer count is 80ms.\n", encoding="utf-8")
    missing = tmp_path / "missing.vse"
    assert main(["check", "--json", str(good), str(missing), str(bad)]) == 2
    report = json.loads(capsys.readouterr().out)
    assert [entry["file"] for entry in report] == [str(good), str(missing), str(bad)]
    assert report[0]["diagnostics"] == [] and "cannot read" in report[1]["error"]
    assert len(report[2]["diagnostics"]) == 1


def test_check_does_not_fail_on_a_terminal_that_lacks_the_character(tmp_path):
    bad = tmp_path / "bad.vse"
    bad.write_text("Latency \u2264 5 seconds.\n", encoding="utf-8")
    run = subprocess.run(
        [sys.executable, "-m", "vse.cli", "check", str(bad)],
        capture_output=True, env={**os.environ, "PYTHONIOENCODING": "ascii"},
    )  # fmt: skip
    assert run.returncode == 1 and b"NoParse" in run.stdout and b"Traceback" not in run.stderr

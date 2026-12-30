"""The conformance corpus: harvested listings, reject cases and golden calculations."""

import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

from vse import highlight, layout
from vse.compile import compile_text

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "conformance"
MANIFEST = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["listings"]
REJECT = json.loads((CORPUS / "reject.json").read_text(encoding="utf-8"))["cases"]
GOLDEN = json.loads((CORPUS / "golden.json").read_text(encoding="utf-8"))["values"]
CLASSES = {"NoParse", "Ambiguous", "Incomplete", "TypeError", "Conflict", "Finding", "Unsupported"}
MILESTONES = {"M1", "M2", "M3", "M4", "M5"}
DECIDED = {"M1"}  # milestones whose listings are accepted or rejected


def test_listings_match_spec_html():
    run = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "harvest_corpus.py"), "--check"],
        capture_output=True, text=True,
    )  # fmt: skip
    assert run.returncode == 0, run.stdout


def test_manifest_covers_every_listing_once():
    files = sorted(p.name for p in (CORPUS / "listings").glob("*.txt"))
    assert [Path(e["file"]).name for e in MANIFEST] == files
    assert len(files) == 41
    assert sum(e["notation"] == "vse" for e in MANIFEST) == 35


@pytest.mark.parametrize("entry", MANIFEST, ids=lambda e: Path(e["file"]).stem)
def test_listing(entry):
    text = (CORPUS / entry["file"]).read_text(encoding="utf-8")
    if entry["notation"] != "vse":
        assert entry["status"] == "not-vse"
        with pytest.raises(layout.LayoutError):
            layout.parse(text)
        return
    if entry["status"] == "reject":
        assert entry["class"] in CLASSES
        assert "error" in entry["layout"] or entry["decided_in"] in DECIDED
    elif entry["status"] == "accept":
        assert entry["decided_in"] in DECIDED
    else:
        assert entry["status"] == "provisional" and entry["decided_in"] in MILESTONES - DECIDED
    expected = entry["layout"]
    if "items" in expected:
        assert layout.count(layout.parse(text)) == expected["items"]
    else:
        with pytest.raises(layout.LayoutError) as caught:
            layout.parse(text)
        error = expected["error"]
        assert (caught.value.line, caught.value.column) == (error["line"], error["column"])
        assert error["message"] in caught.value.message
        assert {d.cls for d in compile_text(text).diagnostics} == {entry["class"]}


def test_reject_case_ids_are_unique_and_classes_known():
    assert len({c["id"] for c in REJECT}) == len(REJECT)
    assert {c["class"] for c in REJECT} <= CLASSES
    assert {c["checked_by"] for c in REJECT} == {
        "layout",
        "structure",
        "terms",
        "parser",
        "model",
        "derivation",
        "sentence-forms",
    }
    assert all(c["decided_in"] in MILESTONES for c in REJECT if c["checked_by"] == "sentence-forms")


@pytest.mark.parametrize("case", REJECT, ids=lambda c: c["id"])
def test_reject_case(case):
    if case["checked_by"] == "layout":
        with pytest.raises(layout.LayoutError) as caught:
            layout.parse(case["text"])
        assert case["message"] in caught.value.message
        assert {d.cls for d in compile_text(case["text"]).diagnostics} == {case["class"]}
        return
    result = compile_text(case.get("context", "") + "\n" + case["text"])
    found = result.diagnostics + result.findings
    if case["checked_by"] in ("structure", "terms", "parser", "model", "derivation"):
        # Only a Finding leaves the document with a model.
        assert (result.model is not None) == (case["checked_by"] == "derivation")
        assert [d.cls for d in found] == [case["class"]]
        assert case["message"] in found[0].message
        assert case.get("suggestion", "") in (found[0].suggestion or "")
    else:
        # The parser does not have these forms yet. The case must pass the stages that exist,
        # so that its rejection is the work of the sentence forms and not an accident.
        assert found == []
        [later] = result.unsupported
        assert later.message.endswith(f"planned for {case['decided_in']}")


def test_golden_values():
    """Evaluate in order. A formula may use the results of earlier entries by id."""
    functions = {
        "ceil": math.ceil,
        "sorted": sorted,
        "min": min,
        "all": all,
        "enumerate": enumerate,
    }
    results: dict[str, float] = {}
    for value in GOLDEN:
        names = {**functions, **results, **value["inputs"]}
        # The file is part of this repository and carries the same trust as test code.
        result = eval(value["formula"], {"__builtins__": {}, **names})  # noqa: S307
        results[value["id"].replace("-", "_")] = result
        shown = round(result, value["round"]) if "round" in value else result
        assert shown == pytest.approx(value["expected"], abs=1e-9), value["id"]


def test_golden_values_depend_on_their_inputs():
    """Guard against formulas that restate their expected value."""
    constant = [v["id"] for v in GOLDEN if re.fullmatch(r"[-\d.]+", v["formula"].strip())]
    assert constant == []


def test_golden_ids_are_unique():
    assert len({v["id"] for v in GOLDEN}) == len(GOLDEN)


def test_outcome_cases_are_well_formed():
    cases = json.loads((CORPUS / "outcomes.json").read_text(encoding="utf-8"))["cases"]
    outcomes = {"Pass", "Fail", "Inconclusive", "Invalid", "Undefined", "Unsupported"}
    assert len({c["id"] for c in cases}) == len(cases)
    assert all(c["outcome"] in outcomes and c["rule"] and c["situation"] for c in cases)


FORMS = json.loads((CORPUS / "forms.json").read_text(encoding="utf-8"))
KNOWN_FORMS = {"root", "import", "header", "declaration", "note"} | {f"S{n}" for n in range(1, 18)}
M1_FORMS = {
    "root",
    "import",
    "header",
    "declaration",
    "note",
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "S6",
    "S16",
}


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_forms_cover_every_item_of_the_example(path):
    items = list(layout.walk(layout.parse((ROOT / path).read_text(encoding="utf-8"))))
    entries = FORMS["files"][path]
    assert [(e["line"], e["text"]) for e in entries] == [(i.line, i.words()) for i in items]
    for item, entry in zip(items, entries, strict=True):
        assert entry["milestone"] in MILESTONES
        if item.kind != "sentence":
            assert entry["form"] == ("note" if item.kind == "note" else "header")
        else:
            # Forms that the first tokens decide are checked against the text.
            first, second = item.tokens[0], item.tokens[1] if len(item.tokens) > 1 else None
            named = second is not None and second.kind == "STRING"
            expected = None
            if first.text in ("System", "Reference", "Profile") and named:
                expected = "root"
            elif first.text == "Import" and named:
                expected = "import"
            elif named and first.text in highlight.DECLARED_KINDS:
                expected = "declaration"
            assert entry["form"] not in ("header", "note")
            if expected or entry["form"] in ("root", "import", "declaration"):
                assert entry["form"] == expected, entry
            words = item.words()
            if entry["form"] == "S10":
                assert words.startswith("When ") and " must " in words and " within " in words
            if entry["form"] == "S16":
                assert words.startswith(("Applies to ", "Evaluate under "))
            if entry["form"] == "S4":
                assert words.startswith("At least ") and " must " in words
            if entry["form"] == "S6":
                assert " equals " in words
            if entry["form"] in ("S3", "S5"):
                assert " must " in words or " may " in words
            if entry["form"] == "S1":
                assert " is " in words or " are " in words
        if entry["form"] is None:
            assert entry["milestone"] != "M1" and entry["shape"]  # a later form says what it is
        else:
            assert entry["form"] in KNOWN_FORMS
            # A form and its milestone agree with the table in SPEC.md 6.3.
            assert (entry["form"] in M1_FORMS) == (entry["milestone"] == "M1"), entry


def test_forms_cover_both_examples_and_the_m1_listings():
    assert sorted(FORMS["files"]) == sorted(
        str(p.relative_to(ROOT)) for p in (ROOT / "examples").glob("*.vse")
    )
    decided_in_m1 = {e["file"] for e in MANIFEST if e.get("decided_in") == "M1"}
    assert set(FORMS["listings"]) == decided_in_m1
    for entry in FORMS["listings"].values():
        assert entry["expect"] in ("accept", "reject") and entry["because"]
        assert (entry["expect"] == "reject") == (entry.get("class") in CLASSES)
        if "context" in entry:
            layout.parse(entry["context"])

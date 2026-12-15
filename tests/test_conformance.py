"""The conformance corpus: harvested listings, reject cases and golden calculations."""

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from vse import layout

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "conformance"
MANIFEST = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["listings"]
REJECT = json.loads((CORPUS / "reject.json").read_text(encoding="utf-8"))["cases"]
GOLDEN = json.loads((CORPUS / "golden.json").read_text(encoding="utf-8"))["values"]
CLASSES = {"NoParse", "Ambiguous", "Incomplete", "TypeError", "Conflict", "Finding", "Unsupported"}
MILESTONES = {"M1", "M2", "M4", "M5"}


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
    assert entry["status"] == "provisional" and entry["decided_in"] in MILESTONES
    expected = entry["layout"]
    if "items" in expected:
        assert layout.count(layout.parse(text)) == expected["items"]
    else:
        with pytest.raises(layout.LayoutError) as caught:
            layout.parse(text)
        error = expected["error"]
        assert (caught.value.line, caught.value.column) == (error["line"], error["column"])
        assert error["message"] in caught.value.message


def test_reject_case_ids_are_unique_and_classes_known():
    assert len({c["id"] for c in REJECT}) == len(REJECT)
    assert {c["class"] for c in REJECT} <= CLASSES


@pytest.mark.parametrize("case", REJECT, ids=lambda c: c["id"])
def test_reject_case(case):
    if case["checked_by"] == "layout":
        with pytest.raises(layout.LayoutError) as caught:
            layout.parse(case["text"])
        assert case["message"] in caught.value.message
    else:
        # No sentence parser exists yet. Until M1 the case must at least pass layout,
        # so that its rejection is the work of the sentence forms and not an accident.
        layout.parse(case["text"])


@pytest.mark.parametrize("value", GOLDEN, ids=lambda v: v["id"])
def test_golden_value(value):
    names = {"ceil": math.ceil, "sorted": sorted, **value["inputs"]}
    result = eval(value["formula"], {"__builtins__": {}}, names)  # noqa: S307 - trusted file
    if "round" in value:
        assert round(result, value["round"]) == pytest.approx(value["expected"], abs=1e-9)
    else:
        assert result == value["expected"]


def test_golden_ids_are_unique():
    assert len({v["id"] for v in GOLDEN}) == len(GOLDEN)

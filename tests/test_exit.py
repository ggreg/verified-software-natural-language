"""The exit evidence of milestone M1 (PLAN.md). docs/m1-exit.md refers to these tests."""

import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

from vse import grammar, layout

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "conformance"
MANIFEST = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))
FORMS = json.loads((CORPUS / "forms.json").read_text(encoding="utf-8"))
ACCEPT = MANIFEST["accept"]
DECIDED = [e for e in MANIFEST["listings"] if e.get("decided_in") == "M1"]
M1_FORMS = {"S1", "S2", "S3", "S4", "S5", "S6", "S16"}

_spec = importlib.util.spec_from_file_location("snapshots", ROOT / "scripts/snapshot_models.py")
snapshots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(snapshots)


@pytest.fixture(scope="module")
def accepted():
    return {e["file"]: snapshots.compile_document(e["file"]) for e in ACCEPT}


def test_the_accept_corpus_is_complete():
    files = {e["file"] for e in ACCEPT}
    listings = {e["file"] for e in MANIFEST["listings"] if e["status"] == "accept"}
    examples = {f"../{p.relative_to(ROOT)}" for p in (ROOT / "examples").glob("*.vse")}
    assert files == listings | examples and len(ACCEPT) == len(files)
    assert {CORPUS / e["model"] for e in ACCEPT} == set((CORPUS / "models").iterdir())


@pytest.mark.parametrize("entry", ACCEPT, ids=lambda e: Path(e["file"]).name)
def test_an_accepted_document_has_the_model_of_its_snapshot(entry, accepted):
    result = accepted[entry["file"]]
    assert result.diagnostics == [] and result.model is not None
    expected = (CORPUS / entry["model"]).read_text(encoding="utf-8")
    assert snapshots.snapshot(result) == expected, "run scripts/snapshot_models.py"


def test_every_sentence_of_the_accept_corpus_has_one_parse(accepted):
    seen = Counter()
    for result in accepted.values():
        for parsed in result.parsed:
            one_line = parsed.sentence.node.form == "declaration"
            form = grammar.S2_ELIDED if one_line else grammar.SENTENCE
            source = grammar.Input(parsed.sentence.terms, result.document.vocabulary)
            trees = grammar.parses(form, source)  # every parse, not the first
            assert len(trees) == (parsed.later is None), parsed.sentence.node.item.words()
            seen["modeled" if trees else "unsupported"] += 1
    assert seen["modeled"] > 50 and seen["unsupported"] == 120


def test_the_accept_corpus_has_every_form_of_m1():
    found = {e["form"] for entries in FORMS["files"].values() for e in entries}
    assert found >= M1_FORMS


def test_every_sentence_of_the_examples_is_modeled_or_unsupported(accepted):
    for entry in ACCEPT[1:]:
        result = accepted[entry["file"]]
        sentences = [i for i in layout.walk(result.items) if i.kind == "sentence"]
        roots = sum(n.form in ("root", "import") for n in result.document.walk())
        assert len(result.parsed) == len(sentences) - roots
        assert all((p.tree is None) != (p.later is None) for p in result.parsed)


@pytest.mark.parametrize("entry", DECIDED, ids=lambda e: Path(e["file"]).stem)
def test_a_listing_is_decided_as_recorded(entry):
    result = snapshots.compile_listing(entry["file"])
    expected = FORMS["listings"][entry["file"]]
    assert expected["expect"] == entry["status"] and expected.get("class") == entry.get("class")
    assert {d.cls for d in result.diagnostics} == ({entry["class"]} if "class" in entry else set())
    assert (result.model is None) == (entry["status"] == "reject")

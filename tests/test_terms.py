"""Names and term recognition: SPEC.md section 5.3, issue #33."""

import json
from pathlib import Path

import pytest

from vse.cli import main
from vse.compile import compile_text

ROOT = Path(__file__).parent.parent
FORMS = json.loads((ROOT / "conformance" / "forms.json").read_text(encoding="utf-8"))
IMPORTS = "".join(
    f'Import "{name}" version "0.4".\n' for name in ("performance", "systems", "inference")
)
WORLD = (
    IMPORTS
    + 'Workload "ProductionMix":\n  Request class "Interactive":\n    Probability is 100 percent.\n'
    + 'Pool "Session Store":\n  Contains 2 workers.\n'
    + 'Flow "Generate" for each request R:\n  Complete R.\n'
)


def last(text, before=WORLD):
    """The terms of the last sentence, which must have no problem."""
    result = compile_text(before + text)
    assert result.ok, result.diagnostics
    return result.sentences[-1].terms


def problem(text, before=WORLD):
    found = compile_text(before + text).diagnostics
    assert len(found) == 1, found
    return found[0]


def shape(terms):
    return [(t.text, set(t.classes)) for t in terms]


# ---------------------------------------------------------------------------
# The examples


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_every_sentence_of_the_examples_is_recognized(path):
    result = compile_text((ROOT / path).read_text(encoding="utf-8"), ROOT / path)
    assert result.diagnostics == []
    expected = [
        e["line"]
        for e in FORMS["files"][path]
        if e["form"] not in ("root", "import", "header", "note")
    ]
    assert [s.node.item.line for s in result.sentences] == expected
    for sentence in result.sentences:
        assert sentence.complete
        assert all(term.readings for term in sentence.terms)
        # Nothing is lost: the terms cover the tokens, in order.
        assert [t for term in sentence.terms for t in term.tokens] == sentence.node.body


@pytest.mark.parametrize("name", sorted(FORMS["listings"]))
def test_the_m1_listings_fail_only_where_the_corpus_says(name):
    text = (ROOT / "conformance" / name).read_text(encoding="utf-8")
    context = FORMS["listings"][name].get("context", IMPORTS)
    found = compile_text(f"{context}\n{text}").diagnostics
    if name == "listings/00.txt":  # its root follows the imports, which the test adds
        text = text.replace('System "InferencePlatform".', "", 1)
        found = compile_text(f"{context}\n{text}").diagnostics
        assert [d.cls for d in found if "'means'" in d.message] == ["NoParse"]
    else:
        assert found == []


# ---------------------------------------------------------------------------
# Longest match and classes


def test_the_longest_term_wins():
    terms = last("The interval-weighted p99 of client-observed ITL must be at most 5 seconds.")
    assert shape(terms)[:4] == [
        ("The", {"FUNCTION"}),
        ("interval-weighted p99", {"AGGREGATE"}),
        ("of", {"FUNCTION"}),
        ("client-observed ITL", {"MEASURE"}),
    ]


def test_a_sentence_start_reads_both_forms():
    terms = last("Generate one output token.")
    assert terms[0].classes == {"REF", "VERB-BASE"}
    assert last("Layer count is 80.")[0].reading("ATTRIBUTE").entries[0].id == "layer count"
    # Only the first word of the sentence is read in lower case.
    assert problem("Layer count is Enabledx.").cls == "Incomplete"


def test_a_word_is_a_unit_only_after_digits():
    assert last("Contains 2 workers.")[2].classes == {"TYPE", "UNIT"}
    rate = last("Arrival rate is 20 requests/second.")[-1]
    assert (rate.text, rate.classes) == ("requests / second", {"UNIT"})
    assert "UNIT" not in last("Every worker uses one worker.")[1].classes
    percent = last("Probability is 5 percent.")[-1]
    assert percent.reading("UNIT").unit.symbol == "percent"


def test_number_words():
    terms = last("Every worker uses two GPUs.")
    assert terms[3].reading("NUMBER").role == "word"


# ---------------------------------------------------------------------------
# References


def test_quoted_and_bare_references():
    for text, at in (
        ('Applies to "ProductionMix".', 1),
        ("Applies to ProductionMix.", 1),
        ("Applies to the Session Store.", 2),
        ("Applies to Session Store.", 1),
        ('Applies to request class "Interactive".', 2),
    ):
        reference = last(text)[at].reading("REF")
        assert len(reference.declarations) == 1, text


def test_a_reference_may_come_before_its_declaration():
    later = 'Contract "C":\n  Applies to "Later".\nWorkload "Later":\n  Layer count is 80.'
    assert compile_text(WORLD + later).ok


def test_an_undeclared_name_suggests_a_close_one():
    found = problem('Applies to "ProductionMax".')
    assert (found.cls, found.suggestion) == ("Incomplete", 'Did you mean "ProductionMix"?')
    assert (found.span.column, found.span.end_column) == (12, 27)
    assert problem("Applies to ProductionMax.").cls == "Incomplete"


def test_the_type_noun_selects_among_declarations():
    both = WORLD + 'Queue "ProductionMix":\n  Hold at most 5 waiting requests.\n'
    assert problem('Applies to "ProductionMix".', both).cls == "Ambiguous"
    found = problem("Applies to ProductionMix.", both)
    assert found.suggestion == 'Write the type noun first: workload "ProductionMix".'
    (declaration,) = last('Applies to queue "ProductionMix".', both)[2].reading("REF").declarations
    assert declaration.type == "queue"
    assert "not a worker" in problem('Applies to worker "ProductionMix".', both).message


def test_a_more_general_type_noun_also_selects():
    world = WORLD + 'GPU "G":\n  Contains 2 workers.\n'
    assert len(last('Applies to hardware "G".', world)[2].reading("REF").declarations) == 1


# ---------------------------------------------------------------------------
# Declarations


def test_names_are_unique_per_type():
    pool = 'Pool "P":\n  Contains 2 workers.\n'
    assert compile_text(WORLD + pool + pool.replace("Pool", "Queue")).ok
    found = problem(pool + pool)
    assert found.cls == "Conflict" and found.span.line == 13


@pytest.mark.parametrize("name", ["layer count", "at least", "goodput", "workers"])
def test_a_name_cannot_be_a_term(name):
    assert problem(f'Pool "{name}":\n  Contains 2 workers.').cls == "Conflict"


def test_defined_terms():
    define = 'The wasted share of "ProductionMix" equals input token count plus 5.\n'
    terms = last("Wasted share must be at most 5.", WORLD + define)
    assert terms[0].classes == {"TERM"}
    assert problem("The layer count equals 5.").cls == "Conflict"
    inner = "The share of load equals 5.\n"
    assert last("Share of load must be at most 5.", WORLD + inner)[0].text == "Share of load"


# ---------------------------------------------------------------------------
# Variables


def test_variables():
    flow = 'Flow "F" for each request R:\n  Admit R to "Q".\nQueue "Q":\n  Hold 5 requests.'
    result = compile_text(IMPORTS + flow)
    assert result.ok and result.sentences[0].terms[1].classes == {"VAR"}
    assert last("Every admitted request R uses R.")[-1].classes == {"VAR"}
    assert problem("Release R.").message == "the variable R is not bound"
    # A binding ends with its sentence.
    assert problem("Every request R uses R.\nRelease R.").span.line == 12


def test_a_declared_letter_is_a_reference():
    world = WORLD + 'Pool "B":\n  Contains 2 workers.\n'
    assert last("Applies to B.", world)[1].classes == {"REF"}


# ---------------------------------------------------------------------------
# Unknown words


def test_unknown_words():
    assert problem("Every worker uses gizmos.").cls == "NoParse"
    assert problem("Gizmos use 2 GPUs.").cls == "NoParse"
    assert problem("Every worker uses GizmoNet.").cls == "Incomplete"
    assert problem("Every workr uses 2 GPUs.").suggestion == "Did you mean 'worker'?"


def test_one_problem_for_each_sentence():
    result = compile_text(WORLD + "Gizmos use gadgets.\nGadgets use gizmos.")
    assert [d.span.line for d in result.diagnostics] == [11, 12]


def test_a_missing_import_is_reported_once():
    text = "Layer count is 80.\nHead dimension is 128.\nGoodput must be at least 5."
    found = compile_text(text).diagnostics
    assert [(d.cls, d.span.line) for d in found] == [("Incomplete", 1), ("Incomplete", 3)]
    assert found[0].suggestion == 'Import "inference" version "0.4".'
    assert "'Layer count' is a term of module 'inference'" in found[0].message


def test_one_mistake_is_one_problem():
    assert problem('Import "inference" version "0.3".\nLayer count is 80.', "").cls == "Incomplete"
    assert problem('Import "games" version "1.0".\nPlayers use gizmos.', "").cls == "Incomplete"
    wrong = 'Pools "P":\n  Contains 2 workers.\nContract "C":\n  Applies to "P".'
    assert problem(wrong).span.line == 11


# ---------------------------------------------------------------------------
# Profiles


SPEC = 'System "S".\nImport "systems" version "0.4".\nTenant "T" uses "T".\n'
PROFILE = 'Profile "P" for "S".\nBaseline "B":\n  Record tenant "T".\n'


def check(tmp_path, capsys, profile, spec=None):
    if spec is not None:
        (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    path = tmp_path / "x.eval.vse"
    path.write_text(profile, encoding="utf-8")
    status = main(["check", str(path)])
    return status, capsys.readouterr().out


def test_a_profile_uses_the_names_and_vocabulary_of_its_specification(tmp_path, capsys):
    spec = SPEC + 'Import "performance" version "0.4".\n'
    assert check(tmp_path, capsys, PROFILE, spec)[0] == 0
    status, out = check(tmp_path, capsys, PROFILE.replace('"T"', '"U"'))
    assert status == 1 and '3:17: Incomplete: "U" is not declared' in out


@pytest.mark.parametrize(
    ("spec", "message"),
    [
        (None, "x.vse cannot be read"),
        ("Layer", "has a layout error"),
        ('System "Other".', 'declares System "Other", not System "S"'),
        ("Every client uses it.", "declares no System"),
    ],
)
def test_a_profile_without_its_specification_has_one_problem(tmp_path, capsys, spec, message):
    status, out = check(tmp_path, capsys, PROFILE, spec)
    assert status == 1 and message in out and out.count("Incomplete") == 1


def test_a_specification_does_not_see_the_names_of_a_profile(tmp_path, capsys):
    (tmp_path / "x.eval.vse").write_text(PROFILE, encoding="utf-8")
    (tmp_path / "x.vse").write_text(SPEC + 'Applies to "B".\n', encoding="utf-8")
    assert main(["check", str(tmp_path / "x.vse")]) == 1
    assert '"B" is not declared' in capsys.readouterr().out

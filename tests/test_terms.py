"""Names and term recognition: SPEC.md section 5.3, issue #33."""

import json
import time
from pathlib import Path
from random import Random

import pytest

from vse.cli import main
from vse.compile import parse_text as compile_text  # stages that read one sentence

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
    elif name == "listings/04.txt":  # a mean without its population, which the parser finds
        assert [d.cls for d in found] == ["NoParse"] and "'mean'" in found[0].message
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
    terms = last('Flow "F":\n  Generate one output token.')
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
    assert "not as worker" in problem('Applies to worker "ProductionMix".', both).message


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
    status = main(["check", "--allow-unsupported", str(path)])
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
    assert main(["check", "--allow-unsupported", str(tmp_path / "x.vse")]) == 1
    assert '"B" is not declared' in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Findings of the review of pull request 58

SPEC_PATH = Path("nowhere") / "a.vse"


@pytest.mark.parametrize(
    "text",
    [
        "Every tenant must use {}.",
        "Every policy requests {}.",
        "Every worker transfers {}.",
        "Every queue orders {}.",
    ],
)
def test_a_verb_that_is_also_a_noun_does_not_filter_the_name(text):
    for name in ('"Session Store"', "Session Store"):
        assert last(text.format(name))[-1].reading("REF").declarations[0].type == "pool"


@pytest.mark.parametrize(
    ("text", "cls", "word"),
    [
        ("Gizmos explode if load equals 5.", "NoParse", "Gizmos"),
        ("Release R when load equals 5.", "Incomplete", "variable R"),
        ("The wasted share of Mox equals 5.", "Incomplete", "Mox"),
        ("R equals 5.", "Incomplete", "variable R"),
        ('The wasted share of "Mox" equals 5.', "Incomplete", "Mox"),
    ],
)
def test_equals_hides_nothing(text, cls, word):
    found = problem(text)
    assert found.cls == cls and word in found.message


def test_a_definition_of_an_unimported_term():
    assert "module 'performance'" in problem("The goodput equals 5.", "").message


@pytest.mark.parametrize(
    "text",
    [
        "The low watermark equals 5.",
        "The mean wasted share equals 5.",
        'The wasted share of the workload "ProductionMix" equals 5.',
        'The wasted share of workload "ProductionMix" equals 5.',
        "The wasted share of the Session Store equals 5.",
        "The share equals 5.",
    ],
)
def test_valid_definitions(text):
    assert any("TERM" in t.classes for t in last(text))


def test_a_failed_module_hides_only_words():
    start = 'Import "games" version "1.0".\n'
    found = compile_text(f'{start}Players use gizmos.\nStart "Nope".\nRelease Q.').diagnostics
    assert [d.span.line for d in found] == [1, 3, 4]


def test_a_bare_name_of_another_type():
    found = problem("Applies to worker Session Store.")
    assert found.message == "Session Store is declared as pool, not as worker"
    assert (found.span.column, found.span.end_column) == (19, 32)


@pytest.mark.parametrize(
    "kind",
    ["Flow", "Concurrency", "Dependency", "Invariant", "Liveness", "Regression", "Termination",
     "Policy", "Scenario", "Contract", "Workload"],
)  # fmt: skip
def test_the_ambiguity_suggestion_works_for_every_kind(kind):
    world = f'{WORLD}{kind} "Z":\n  Contains 2 workers.\nQueue "Z":\n  Hold 5 requests.\n'
    found = problem('Applies to "Z".', world)
    assert found.cls == "Ambiguous"
    phrase = found.suggestion.removeprefix("Write the type noun first: ")
    reference = last(f"Applies to {phrase}", world)[-2 if phrase.endswith(".") else -1]
    assert compile_text(f"{world}Applies to {phrase}").ok, reference


def test_one_wrong_declaration_is_one_problem():
    assert problem('Contract "C" applies to "ProductionMix".\nApplies to "C".').span.line == 11
    assert problem('Tenant "T" uses "T".', "").cls == "Incomplete"


def test_the_module_of_the_whole_term_is_suggested():
    found = problem("Every request class uses it.", "")
    assert found.suggestion == 'Import "inference" version "0.4".'
    assert found.message.startswith("'request class'")


@pytest.mark.parametrize("name", ["seconds", "GiB", "two", "wasted share"])
def test_other_names_that_conflict(name):
    text = f'Pool "{name}":\n  Contains 2 workers.\nThe wasted share equals 5.'
    assert problem(text).cls == "Conflict"


def test_an_empty_name():
    assert problem('Pool "":\n  Contains 2 workers.').cls == "NoParse"
    assert problem('Pool " ":\n  Contains 2 workers.').cls == "NoParse"


def test_units_after_numbers():
    named = last('Scenario "S":\n  Offer 15 ProductionMix requests/second.')
    assert named[-1].text == "requests / second"
    word = compile_text(WORLD + "Every worker uses two requests/second.").sentences[-1].terms
    assert word[-1].text != "requests / second"
    percent = compile_text(WORLD + "Probability is 5% requests.")
    assert "UNIT" not in percent.sentences[-1].terms[-1].classes


def test_a_quantifier_binds_across_nouns_only():
    assert last("Every admitted Interactive request R uses R.")[-1].classes == {"VAR"}
    assert problem("Every worker uses request R.").cls == "Incomplete"


def test_a_digit_marks_a_name():
    assert problem("Applies to mix2.").cls == "Incomplete"
    assert problem("Mix uses it.").cls == "NoParse"


def test_a_term_stays_a_term_when_a_name_repeats_it():
    result = compile_text(WORLD + 'Pool "goodput":\n  Contains 2 workers.\nApplies to goodput.')
    assert [d.cls for d in result.diagnostics] == ["Conflict"]
    assert "REF" not in result.sentences[-1].terms[-1].classes


def test_many_undeclared_names_are_fast():
    pools = "".join(f'Pool "Name{n}x":\n  Contains 2 workers.\n' for n in range(1000))
    uses = "".join(f'Applies to "Name{n}y".\n' for n in range(1000))
    started = time.perf_counter()
    found = compile_text(WORLD + pools + uses).diagnostics
    assert len(found) == 1000
    assert sum("Did you mean" in (d.suggestion or "") for d in found) == 20
    assert time.perf_counter() - started < 5


def test_a_profile_fragment_is_checked(tmp_path, capsys):
    fragment = 'Baseline "B":\n  Record gizmos.\n'
    status, out = check(tmp_path, capsys, fragment)
    assert status == 1 and "x.vse cannot be read" in out
    spec = SPEC + 'Import "performance" version "0.4".\n'
    status, out = check(tmp_path, capsys, fragment, spec)
    assert status == 1 and "'gizmos' is not a word" in out


def test_a_wrong_profile_sentence_is_one_problem(tmp_path, capsys):
    status, out = check(tmp_path, capsys, 'Profile "P".\nBaseline "B":\n  Use it.\n')
    assert status == 1 and "x.eval.vse: 1 problem" in out


def test_a_profile_is_told_where_to_import(tmp_path, capsys):
    _, out = check(tmp_path, capsys, PROFILE, SPEC)
    assert "Add to the specification of this profile: Import" in out
    bad = SPEC + 'Import "performance" version "0.3".\n'
    _, out = check(tmp_path, capsys, PROFILE, bad)  # the import is reported there, not here
    assert "x.vse has problems" in out and "x.eval.vse: 1 problem" in out


def test_a_profile_uses_defined_terms_and_knows_rejected_names(tmp_path, capsys):
    spec = SPEC + 'The wasted share equals 5.\nTenants "U":\n  Use it.\n'
    profile = 'Profile "P" for "S".\nBaseline "B":\n  Keep wasted share.\n  Keep "U".\n'
    _, out = check(tmp_path, capsys, profile, spec)
    assert "x.vse has problems" in out and "x.eval.vse: 1 problem" in out


def test_a_profile_is_not_a_specification(tmp_path, capsys):
    (tmp_path / "x.eval.vse").write_text(PROFILE, encoding="utf-8")
    path = tmp_path / "x.eval.eval.vse"
    path.write_text('Profile "Q" for "P".\n', encoding="utf-8")
    assert main(["check", "--allow-unsupported", str(path)]) == 1
    assert "is a profile, not the specification" in capsys.readouterr().out


def test_recombined_documents_never_raise(tmp_path):
    random = Random(56)
    (tmp_path / "x.vse").write_text(WORLD, encoding="utf-8")
    lines = [
        line
        for name in ("inference-platform.vse", "inference-platform.eval.vse")
        for line in (ROOT / "examples" / name).read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("  This") and not line.startswith("Note")
    ]
    heads = ["Flow", "On", "Repeat", "Import", "System", "Profile", "Behavior", "Note", "Pool", "R"]
    tails = [
        "",
        ' "N"',
        " for each request R",
        " until R",
        ' version "0.4"',
        " for S",
        " of Q",
        " equals 5",
        ' ""',
        " the B of",
        " é",
    ]
    parsed = 0
    for _ in range(3000):
        text = []
        for _ in range(random.randint(1, 6)):
            if random.random() < 0.3:
                text.append(random.choice(lines).strip())
            else:
                head = random.choice(heads) + random.choice(tails) + random.choice(tails)
                indent = " " * random.choice([0, 0, 2, 4])
                text.append(f"{indent}{head}{random.choice('.:')}")
        result = compile_text(
            "\n".join(text), random.choice([None, SPEC_PATH, tmp_path / "x.eval.vse"])
        )
        parsed += result.document is not None
    assert parsed > 200

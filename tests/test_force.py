"""Force and rejected words: SPEC.md 6.1 and 6.2, issue #39."""

import json
import re
from pathlib import Path

import jsonschema
import pytest

from vse import serialize
from vse.compile import compile_text
from vse.serialize import content_hash, to_json

ROOT = Path(__file__).parent.parent
SCHEMA = json.loads(serialize.SCHEMA.read_text(encoding="utf-8"))
WORLD = (
    "".join(f'Import "{n}" version "0.4".\n' for n in ("performance", "systems", "inference"))
    + """Workload "Mix":
  Arrival rate is 5 requests/second.
Model "M1x":
  Layer count is 80.
Resource "Fabric":
  Sustained payload budget is 40 GiB/second.
"""
)


def model(text):
    result = compile_text(WORLD + text)
    assert result.ok and result.pending == 0, result.diagnostics
    printed = {"hash": content_hash(result.model), **to_json(result.model)}
    jsonschema.validate(printed, SCHEMA, cls=jsonschema.Draft202012Validator)
    return result.model


def problem(text):
    [found] = compile_text(WORLD + text).diagnostics
    return found


# The force table. Each row of SPEC.md 6.2, in order: how it begins there, and a sentence with
# its force, or the milestone that adds the form.
ROWS = [
    ("`must` |", "Every request must use a queue.", "obligation"),
    ("`must not`, `no … may`", "No request may use a queue.", "prohibition"),
    ("`may` |", "Every request may use a queue.", "permission"),
    ("`equals` as main verb", "The size equals 5 GB.", "definition"),
    ('"assuming …" clause', None, "M4"),
    ("`Applies to …`", 'Contract "C":\n  Applies to "Mix".', "scope"),
    ("`Allow …`, `Require …`", None, "M5"),
    ("imperative verb first | `Flow`", None, "M4"),
    ("imperative verb first | `Workload`", None, "M2"),
    ("imperative verb first | any other", None, "M4"),
    ("imperative verb first | profile kinds", None, "M5"),
    ("no modal | `Invariant`", 'Invariant "I":\n  Every request has a queue.', "obligation"),
    ("no modal | `Liveness`", None, "M4"),
    ("no modal | anything else", "Every request has a queue.", "declaration"),
]


def test_the_rows_are_those_of_the_specification():
    text = (ROOT / "SPEC.md").read_text(encoding="utf-8")
    table = text.split("### 6.2 Force")[1].split("### 6.3")[0]
    rows = re.findall(r"^\| (.+)$", table, re.MULTILINE)[1:]
    assert len(rows) == len(ROWS)
    for row, (start, _, _) in zip(rows, ROWS, strict=True):
        assert row.startswith(start)


@pytest.mark.parametrize(
    ("text", "force"), [(text, force) for _, text, force in ROWS if text is not None]
)
def test_each_row(text, force):
    before, after = model(""), model(text)
    kinds = {
        "definition": after.definitions,
        "scope": after.scopes,
        "declaration": after.relations,
    }
    if force in kinds:
        assert len(kinds[force]) == 1 and not after.requirements
    else:
        [found] = after.requirements
        assert found.force == force
        assert (after.relations, after.attributes) == (before.relations, before.attributes)


@pytest.mark.parametrize("kind", ['Invariant "I"', 'Termination "T"', 'Concurrency "C"'])
def test_every_reachable_state(kind):
    plain = model(f"{kind}:\n  Every request has a queue.")
    modal = model(f"{kind}:\n  Every request must have a queue.")
    assert plain.requirements[0].force == "obligation"
    assert plain.requirements[0].predicate == modal.requirements[0].predicate


def test_an_attribute_as_an_obligation_is_no_fact():
    built = model('Invariant "I":\n  Layer count of "M1x" is 80.')
    [found] = built.requirements
    assert found.force == "obligation" and found.predicate.owner == 'model "M1x"'
    assert found.predicate.value.quantity.value == 80
    assert found.depends_on == ('model "M1x"',)
    assert len(built.attributes) == 3  # those of WORLD
    other = model('Invariant "I":\n  Layer count of "M1x" is 81.')
    assert content_hash(built) != content_hash(other)


def test_the_nearest_block_with_a_name_decides():
    text = 'Invariant "I":\n  Pool "P":\n    Contains 2 workers.\n  Pool "Q" contains 2 workers.'
    built = model(text)
    assert len(built.relations) == 2 and not built.requirements


def test_an_invariant_has_a_scope():
    built = model('Invariant "I":\n  Applies to "Mix".\n  Every request has a queue.')
    assert built.requirements[0].scope == 'invariant "I"/S16.1'


@pytest.mark.parametrize("text", ["Every request has a queue.", 'Layer count of "M1x" is 80.'])
def test_a_liveness_block_needs_its_assumptions(text):
    found = problem(f'Liveness "L":\n  {text}')
    assert found.cls == "Unsupported" and "Liveness" in found.message and "M4" in found.message
    assert model('Liveness "L":\n  Every request must have a queue.').requirements


# Rejected words --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "word", "hint"),
    [
        ("Every request should use a queue.", "should", "'must'"),
        ("Every request shall use a queue.", "shall", "'must'"),
        ("Every request will use a queue.", "will", "'may'"),
        ("Every request can use a queue.", "can", "'may'"),
        ("Every request may not use a queue.", "may not", "'must not'"),
        ("Latency must be low.", "low", "at most"),
        ("Every request must complete quickly.", "quickly", "at most"),
        ("Every request must complete efficiently.", "efficiently", "at most"),
        ("Utilization must be balanced.", "balanced", "at most"),
        ('Flow "F":\n  Every request should use a queue.', "should", "'must'"),
        ("Will it use a queue.", "Will", "'must'"),
    ],
)
def test_rejected_words(text, word, hint):
    found = problem(text)
    assert (found.cls, found.message) == ("NoParse", f"'{word}' is not used in VSE")
    assert hint in found.suggestion


def test_a_rejected_word_may_be_part_of_a_term():
    assert model("The low load equals 5.").definitions[0].term == "low load"


# And with or -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Every request must use a queue or use a worker and use a host.",
        "When a request or a worker and a host fails, it must use a queue.",
        "Every request must use a queue when a worker or a host and a pool fails.",
        'Flow "F":\n  Admit a request and a worker or a host.',
        "Every request, a worker and a host and a queue or a pool must use a queue.",
    ],
)
def test_and_with_or(text):
    found = problem(text)
    assert found.cls == "NoParse" and "mixes" in found.message and found.suggestion


@pytest.mark.parametrize(
    "text",
    [
        "When a request or a worker fails, a host and a pool must use a queue.",
        "When a request and a host fails, a worker must use a queue or a pool.",
        "Every request must use a queue and a host when a worker or a pool fails.",
        "When a request and a host fails, it must use a queue when a worker or a pool fails.",
        "When a request fails, a host, a pool and a worker must use a queue or a pool.",
        'Flow "F":\n  Wait between a request and a worker or a host.',
    ],
)
def test_separate_clauses_and_lists_do_not_mix(text):
    result = compile_text(WORLD + text)
    assert not any("mixes" in d.message for d in result.diagnostics)

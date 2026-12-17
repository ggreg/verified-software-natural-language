"""Force and rejected words: SPEC.md 6.1 and 6.2, issue #39."""

import json
import re
import time
from pathlib import Path

import jsonschema
import pytest

from vse import serialize
from vse.compile import compile_text
from vse.force import force as decide
from vse.grammar import _mixed
from vse.model import named_block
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
    block = compile_text(WORLD + text).parsed[-1]
    kind = named_block(block.sentence.node)
    assert decide(block.tree, kind.kind if kind is not None else None) == force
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


@pytest.mark.parametrize("value", [80, 81])
def test_an_attribute_has_one_value_as_a_fact_or_an_obligation(value):
    fact = f'Invariant "I":\n  Layer count of "M1x" is {value}.'
    assert problem(fact).cls == "Conflict"
    both = f'Invariant "I":\n  Layer count of "M2x" is 80.\n  Layer count of "M2x" is {value}.'
    found = problem('Model "M2x" uses "Fabric".\n' + both)
    assert found.cls == "Conflict" and "already stated on line 12" in found.message
    late = 'Model "M2x":\n  Layer count is 80.'
    first = f'Invariant "I":\n  Layer count of "M2x" is {value}.\n{late}'
    assert problem(first).cls == "Conflict"


def test_a_definition_depends_on_a_value_in_an_invariant(tmp_path):
    stated = 'Resource "R2" uses "Fabric".\nInvariant "I":\n'
    stated += '  Sustained payload budget of "R2" is 5 GiB/second.\n'
    rule = 'The spare equals sustained payload budget of "R2".'
    [found] = model(stated + rule).definitions
    assert 'invariant "I"/S1.1' in found.depends_on
    (tmp_path / "x.vse").write_text('System "S".\n' + WORLD + stated)
    text = 'Profile "P" for "S".\n' + rule
    result = compile_text(text, tmp_path / "x.eval.vse")
    assert result.ok, result.diagnostics
    assert 'specification/invariant "I"/S1.1' in result.model.definitions[0].depends_on


CLASSES = """Workload "W":
  Request class "A":
    {a}
  Request class "B":
    {b}
Invariant "I":
"""


@pytest.mark.parametrize(("share", "cls"), [(50, None), (10, "Conflict")])
def test_probabilities_in_an_invariant_count(share, cls):
    length = "Input length is 5 prompt tokens."
    inside = CLASSES.format(a="Probability is 50 percent.", b=length)
    one = inside + f'  Probability of "B" is {share} percent.'
    two = CLASSES.format(a=length, b=length) + (
        f'  Probability of "A" is 50 percent.\n  Probability of "B" is {share} percent.'
    )
    for text in (one, two):
        if cls is None:
            model(text)
        else:
            assert problem(text).cls == cls and "sum to 60 percent" in problem(text).message


@pytest.mark.parametrize("limit", ["not exceed", "be at most", "not fall below", "be at least"])
def test_a_limit_is_an_obligation(limit):
    """SPEC.md 14, row 30: the `not` belongs to the comparison."""
    [found] = model(f'Under Mix, utilization of "Fabric" must {limit} 50 percent.').requirements
    assert found.force == "obligation"


def test_an_attribute_as_an_obligation_is_no_fact():
    world = 'Model "M2x" uses "Fabric".\n'
    built = model(world + 'Invariant "I":\n  Layer count of "M2x" is 80.')
    [found] = built.requirements
    assert found.force == "obligation" and found.predicate.owner == 'model "M2x"'
    assert found.predicate.value.quantity.value == 80
    assert found.depends_on == ('model "M2x"',)
    assert len(built.attributes) == 3  # those of WORLD
    other = model(world + 'Invariant "I":\n  Layer count of "M2x" is 81.')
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


def test_a_rejected_word_as_a_term_is_reported_once():
    assert problem("The low equals 5.").cls == "Conflict"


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
        'Flow "F":\n  Wait for a queue, a host or a pool and a worker.',
        'Flow "F":\n  Admit a worker, and release a pool or a host.',
        'Invariant "I":\n  Every request has a queue, a host or a pool and a worker.',
        "When a request, a worker or a host and a pool fails, it must use a queue.",
        "When a request fails, a worker, a host or a pool and a queue must use a worker.",
        "Every request must use a queue when a worker or a host, and a pool fails.",
        "Every request must use a queue and a worker, use a host or a pool.",
        "When a request fails, it must use a queue and a worker or a pool.",
        "When a request fails, a worker uses a queue and a host or a pool.",
        "Between a request and a host, a worker uses a queue and a host or a pool.",
        "When a request fails unless a host fails, a worker uses a queue and a host or a pool.",
        "When a request, a worker or a host fails, it must use a queue and a worker or a pool.",
        "When a request fails, it must use a queue or a worker and a pool.",
        "When a request fails, it must use a queue and a worker, or a pool.",
        "When a request fails unless a host fails, it must use a queue and a worker or a pool.",
        "Under Mix, every request must use a queue and a worker or a pool.",
        "Every transfer between workers must use a queue and a host or a pool.",
        "If a transfer between workers uses a queue and a host or a pool, it fails.",
        "Every request, a worker and a host and a queue or a pool must use a queue.",
    ],
)
def test_and_with_or(text):
    found = problem(text)
    assert found.cls == "NoParse" and "mixes" in found.message and found.suggestion


def test_the_position_is_that_of_the_second_operator():
    found = problem("When a request fails, it must use a queue and a worker or a pool.")
    assert found.span.column == 56


def test_a_long_sentence_takes_linear_time():
    text = "When " + "a request, " * 20000 + "it must use a queue and a worker or a pool."
    known = {
        t.text: t
        for t in compile_text(
            WORLD + "When a request or a worker and a pool fails, it must use a queue."
        )
        .sentences[-1]
        .terms
    }
    words = text[:-1].replace(",", " ,").split()
    terms = [known[w] for w in words if w in known]
    started = time.perf_counter()
    assert _mixed(terms) is not None
    assert time.perf_counter() - started < 5  # about 0.3 s; the quadratic version took minutes


def test_a_name_is_no_operator():
    text = 'Pool "or" uses "Fabric".\nWhen "or" and a host and a worker fails, it must use a queue.'
    assert not any("mixes" in d.message for d in compile_text(WORLD + text).diagnostics)


@pytest.mark.parametrize(
    "text",
    [
        "When a request or a worker fails, a host and a pool must use a queue.",
        "When a request, a worker and a host fails, a pool must use a queue or a host.",
        "When a request fails unless a host and a pool fails, it must use a queue or a host.",
        "Every request, a worker, and a host must use a queue or a pool.",
        "When a request, a worker, and a host fails, a pool must use a queue or a host.",
        *(
            f"{word} a request and a host fails, a worker must use a queue or a pool."
            for word in (
                "When",
                "If",
                "While",
                "Unless",
                "Assuming",
                "As",
                "Following",
                "After",
                "Before",
                "Until",
                "Within",
            )
        ),
        "Under a request and a host, a worker must use a queue or a pool.",
        "Between a request and a host, a worker must use a queue or a pool.",
        *(
            f"Every request must use a queue and a host {word} a worker or a pool fails."
            for word in ("when", "if", "while", "unless", "assuming")
        ),
        "When a request and a host fails, it must use a queue when a worker or a pool fails.",
        "When a request fails, a host, a pool and a worker must use a queue or a pool.",
        'Flow "F":\n  Wait between a request and a worker or a host.',
    ],
)
def test_separate_clauses_and_lists_do_not_mix(text):
    result = compile_text(WORLD + text)
    assert not any("mixes" in d.message for d in result.diagnostics)

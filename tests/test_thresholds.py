"""Forms S3 and S4: SPEC.md 6.1, 6.3, 6.4 and 7, issue #38."""

import json

import jsonschema
import pytest

from vse import serialize
from vse.compile import compile_text
from vse.relations import Population
from vse.serialize import content_hash, to_json
from vse.thresholds import Limit, Outcome, Under

SCHEMA = json.loads(serialize.SCHEMA.read_text(encoding="utf-8"))
WORLD = (
    "".join(f'Import "{n}" version "0.4".\n' for n in ("performance", "systems", "inference"))
    + """Workload "Mix":
  Request class "Fast":
    Probability is 50 percent.
  Request class "Slow":
    Probability is 50 percent.
Workload "Other":
  Request class "Rare":
    Probability is 100 percent.
Resource "Fabric":
  Type is Network.
  Sustained payload budget is 40 GiB/second.
The demand of "Fabric" equals 5 GiB/second.
The size equals 5 GB.
"""
)
FAST, MIX = 'workload "Mix"/request class "Fast"', 'workload "Mix"'


def requirement(text):
    result = compile_text(WORLD + text)
    assert result.ok and result.pending == 0, result.diagnostics
    printed = {"hash": content_hash(result.model), **to_json(result.model)}
    jsonschema.validate(printed, SCHEMA, cls=jsonschema.Draft202012Validator)
    return result.model.requirements[-1]


def problem(text):
    result = compile_text(WORLD + text)
    assert len(result.diagnostics) == 1, result.diagnostics
    return result.diagnostics[0]


def rejected(text, cls, words):
    found = problem(text)
    assert found.cls == cls and words in found.message, found


# Limits ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("limit", "comparison"),
    [
        ("must be at most", "at most"),
        ("must not exceed", "at most"),
        ("must be at least", "at least"),
        ("must not fall below", "at least"),
        ("must be below", "below"),
        ("must be less than", "below"),
        ("must be above", "above"),
        ("must be more than", "above"),
        ("must be greater than", "above"),
        ("must be exactly", "exactly"),
    ],
)
def test_comparisons(limit, comparison):
    found = requirement(f"Under Fast, TTFT p99 {limit} 500 milliseconds.").predicate
    assert found.comparison == comparison
    assert found.bound.quantity.value * 1000 == 500  # in seconds


def test_two_ways_to_write_one_limit_have_one_hash():
    texts = (
        "Under Fast, TTFT p99 must be at most 500 milliseconds.",
        "Under Fast, the p99 of TTFT must not exceed 0.5 seconds.",
        'Under request class "Fast", TTFT p99 must be at most 500 milliseconds.',
    )
    assert len({content_hash(compile_text(WORLD + t).model) for t in texts}) == 1
    below = "Under Fast, TTFT p99 must be below 500 milliseconds."
    assert content_hash(compile_text(WORLD + below).model) != content_hash(
        compile_text(WORLD + texts[0]).model
    )


@pytest.mark.parametrize("bound", ["5 requests/second", "5", "5 percent", "5 GB"])
def test_a_limit_has_the_dimension_of_its_measure(bound):
    rejected(f"Under Fast, TTFT p99 must be at most {bound}.", "TypeError", "in seconds")


def test_percent_is_not_a_number():
    start = 'Under Fast, the utilization of "Fabric" must be at most'
    assert requirement(f"{start} 70 percent.").predicate.bound.quantity.value == 70
    rejected(f"{start} 0.7.", "TypeError", "in percent")


def test_a_ratio_is_neither_a_percentage_nor_a_number():
    ratio = "be at most 5 milliseconds/second"
    rejected(f'Under Mix, the utilization of "Fabric" must {ratio}.', "TypeError", "in percent")
    rejected(f"The ratio equals 5.\nUnder Mix, the ratio must {ratio}.", "TypeError", "a number")


def test_a_named_bound():
    for bound in ("its sustained payload budget", 'the sustained payload budget of "Fabric"'):
        found = requirement(f'Under Mix, the demand of "Fabric" must not exceed {bound}.')
        assert found.predicate.bound.owner == 'resource "Fabric"'
        assert found.depends_on == (MIX, "S6.1", 'resource "Fabric"', 'resource "Fabric"/S1.2')
    start = "Under Mix, the size must not exceed"
    rejected(f"{start} its sustained payload budget.", "Incomplete", "'its'")
    rejected(f'{start} the sustained payload budget of "Fabric".', "TypeError", "cannot be")
    rejected(
        'Under Mix, the demand of "Fabric" must not exceed its layer count.',
        "TypeError",
        "of model",
    )
    rejected('Under Mix, the demand of "Fabric" must not exceed its type.', "TypeError", "quantity")


def test_its_means_the_entity_of_the_block():
    text = """Resource "Link":
  Sustained payload budget is 40 GiB/second.
  The load equals 5 GiB/second.
  Under Mix, the load must not exceed its sustained payload budget."""
    assert requirement(text).predicate.bound.owner == 'resource "Link"'
    contract = 'Contract "C":\n  Under Mix, the size must not exceed its sustained payload budget.'
    rejected(contract, "Incomplete", "'its'")


# Workloads -------------------------------------------------------------------------------


def test_the_scope_of_the_block():
    body = "  TTFT p99 must be at most 5 seconds."
    found = requirement(f'Contract "C":\n  Applies to "Fast" in "Mix".\n{body}')
    assert found.scope == 'contract "C"/S16.1' and found.under is None
    assert found.scope in found.depends_on
    rejected(f'Contract "C":\n{body}', "Incomplete", "workload")
    rejected("At least 5 percent of requests must complete.", "Incomplete", "workload")
    after = requirement(f'Contract "C":\n{body}\n  Applies to "Mix".')  # the order is free
    assert after.scope == 'contract "C"/S16.1'


def test_an_under_clause():
    found = requirement("Under Fast, TTFT p99 must be at most 5 seconds.")
    assert found.under == Under(FAST, MIX) and found.depends_on == (FAST, MIX)
    assert requirement("Under Mix, TTFT p99 must be at most 5 seconds.").under == Under(None, MIX)
    rejected('Under "Fabric", TTFT p99 must be at most 5 seconds.', "TypeError", "not a workload")


def test_an_under_clause_may_only_narrow():
    text = 'Contract "C":\n  Applies to {}.\n  Under {}, TTFT p99 must be at most 5 seconds.'
    assert requirement(text.format('"Mix"', "Fast")).under == Under(FAST, MIX)
    assert requirement(text.format('"Fast" in "Mix"', "Fast")).under == Under(FAST, MIX)
    for scope, under in (
        ('"Mix"', "Other"),
        ('"Mix"', "Rare"),
        ('"Fast" in "Mix"', "Slow"),
        ('"Fast" in "Mix"', "Mix"),
    ):
        rejected(text.format(scope, under), "Conflict", "outside the scope")


def test_an_under_clause_also_narrows_the_population():
    block = 'Contract "C":\n  Applies to "Mix".\n'
    text = block + "  Under Fast, TTFT p99 over {} requests must be below 5 seconds."
    assert requirement(text.format("Fast"))
    rejected(text.format("Slow"), "Conflict", "outside the scope")


# Populations and statistics --------------------------------------------------------------


def test_populations():
    found = requirement("Under Mix, TTFT p99 over admitted Fast requests must be below 5 seconds.")
    admitted = (("systems", "verb", "admit"),)
    assert found.predicate.over == Population(admitted, FAST, ("core", "request"))
    assert FAST in found.depends_on
    assert requirement("Under Mix, TTFT p99 must be below 5 seconds.").predicate.over is None


@pytest.mark.parametrize(("under", "over"), [("Fast", "Slow"), ("Mix", "Rare"), ("Mix", "Other")])
def test_a_population_outside_the_scope(under, over):
    threshold = f"Under {under}, TTFT p99 over {over} requests must be below 5 seconds."
    rejected(threshold, "Conflict", "outside the scope")
    attainment = f"Under {under}, at least 5 percent of {over} requests must complete."
    rejected(attainment, "Conflict", "outside the scope")


def test_a_population_fits_its_measure():
    start = "Under Mix, TTFT p99 over"
    rejected(f"{start} workers must be below 5 seconds.", "TypeError", "of request")
    rejected(f"{start} served requests must be below 5 seconds.", "TypeError", "describe")


def test_statistics():
    rejected("Under Mix, TTFT must be below 5 seconds.", "Incomplete", "needs a statistic")
    rejected("Under Mix, latency must be below 5 seconds.", "Incomplete", "needs a statistic")
    rejected("Under Mix, goodput p99 must be above 5 requests/second.", "TypeError", "one value")
    assert requirement("Under Mix, goodput must be above 5 requests/second.")
    assert problem("Under Mix, the p99 of TTFT p99 must be below 5 seconds.").cls == "NoParse"
    rejected("Under Mix, the p99 of the size must be below 5 GB.", "NoParse", "found 'the'")
    rejected("Under Mix, size p99 must be below 5 GB.", "Incomplete", "over what")
    assert requirement("Under Mix, size p99 over requests must be below 5 GB.").predicate.over


def test_a_definition_with_a_problem_is_reported_once():
    text = "The weight equals 5 GB plus 5 seconds.\nUnder Mix, the weight must be below 5 GB."
    rejected(text, "TypeError", "cannot add")
    pending = 'Flow "F":\n  The weight equals the first.\nUnder Mix, the weight must be below 5 GB.'
    rejected(pending, "Incomplete", "not parsed yet")


# Attainment ------------------------------------------------------------------------------


def test_attainment():
    found = requirement(
        "Under Fast, at least 99 percent of offered requests must complete successfully "
        "with TTFT at most 500 milliseconds and TPOT below 40 milliseconds."
    )
    share, of, (first, second, third) = (
        found.predicate.share,
        found.predicate.of,
        found.predicate.criteria,
    )
    assert share.quantity.value == 99 and of.qualifiers == (("performance", "verb", "offer"),)
    assert first == Outcome(("core", "complete"), True)
    assert isinstance(second, Limit) and second.measure == ("inference", "TTFT")
    assert (second.comparison, third.comparison) == ("at most", "below")
    assert found.modality == "must"
    plain = requirement("Under Fast, at least 99% of requests must complete.")
    assert plain.predicate.criteria == (Outcome(("core", "complete"), False),)


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("at least 99 of requests must complete", "percentage"),
        ("at least 120 percent of requests must complete", "between 0 and 100"),
        ("at least 9 percent of workers must complete", "'complete' takes"),
        ("at least 9 percent of served requests must complete", "describe"),
        ("at least 9 percent of requests must complete with TTFT at most 5 GB", "in seconds"),
        ("at least 9 percent of requests must complete with goodput at least 5", "one value"),
        ("at least 9 percent of operations must complete with TTFT below 5 seconds", "of request"),
    ],
)
def test_attainment_with_a_wrong_type(text, words):
    rejected(f"Under Mix, {text}.", "TypeError", words)


def test_a_wrong_sentence_names_what_its_form_expects():
    rejected("Under Mix, at least 9 percent of requests complete.", "NoParse", "'must'")
    rejected("Under Mix TTFT p99 must be below 5 seconds.", "NoParse", "','")
    rejected("Under Mix, at least 9 requests must complete.", "NoParse", "expected 'of'")
    rejected('"Fabric" must be at most 5 GB.', "NoParse", "a measure")
    rejected("TTFT p99 must complete.", "NoParse", "expected 'be'")
    rejected("Under Mix, TTFT p99 must complete.", "NoParse", "expected 'be'")
    rejected("At least 9 percent of requests must complete or complete.", "NoParse", "'or'")


def test_every_meaning_has_its_own_hash():
    texts = [
        "Under Mix, TTFT p99 must be below 5 seconds.",
        "Under Fast, TTFT p99 must be below 5 seconds.",
        "Under Mix, TTFT p95 must be below 5 seconds.",
        "Under Mix, TPOT p99 must be below 5 seconds.",
        "Under Mix, TTFT p99 over requests must be below 5 seconds.",
        "Under Mix, TTFT p99 must be below 6 seconds.",
        "Under Mix, at least 9 percent of requests must complete.",
        "Under Mix, at least 8 percent of requests must complete.",
        "Under Mix, at least 9 percent of requests must complete successfully.",
        "Under Mix, at least 9 percent of requests must succeed.",
    ]
    assert len({content_hash(compile_text(WORLD + t).model) for t in texts}) == len(texts)

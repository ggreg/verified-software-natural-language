"""Forms S3 and S4: SPEC.md 6.1, 6.3, 6.4 and 7, issue #38."""

import json
import time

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
CLASS_Q = 'Workload "Z":\n  Request class "Q":\n'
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
        "Incomplete",
        "'its'",
    )
    rejected('Under Mix, the demand of "Fabric" must not exceed its type.', "TypeError", "quantity")


LINK = """Resource "Link":
  Sustained payload budget is 40 GiB/second.
  The load equals 5 GiB/second.
"""
ITS = "must not exceed its sustained payload budget."


def test_its_means_the_entity_of_the_block():
    text = f'{LINK}  Applies to "Mix".\n  The load {ITS}'
    assert requirement(text).predicate.bound.owner == 'resource "Link"'
    # A sentence that names something does not fall back to the block.
    rejected(f"{LINK}  Under Mix, the load {ITS}", "Incomplete", "'its'")
    rejected(f'Contract "C":\n  Under Mix, the size {ITS}', "Incomplete", "'its'")


def test_its_means_the_owner_of_the_measure():
    for text in (
        f"{LINK}  Under Mix, the demand {ITS}",
        f'{LINK}  Under Mix, the demand of "Fabric" {ITS}',
        f"Under Mix, the demand {ITS}",
    ):
        assert requirement(text).predicate.bound.owner == 'resource "Fabric"'


def test_its_means_what_the_sentence_names():
    rates = "The rate equals 5 requests/second.\n"
    found = requirement(f"{rates}Under Mix, the rate must not exceed its arrival rate.")
    assert found.predicate.bound.owner == MIX
    nested = """Workload "Z":
  Request class "Q":
    Input length is 5 tokens.
    Request class "R1x":
      Input length is 5 tokens.
The weight equals 5 prompt tokens.
Under Q, weight p99 over R1x requests must not exceed its input length."""
    rejected(nested, "Ambiguous", "'its'")
    over = "Under Mix, size p99 over Fast requests must not exceed its probability."
    rejected(over, "TypeError", "cannot be")  # the probability of Fast, and not of nothing


def test_a_named_limit_is_not_narrower_than_the_measure():
    text = 'The weight equals {}.\nUnder Mix, the weight must be at most the {} of "Fast".'
    rejected(text.format("5 tokens", "input length"), "TypeError", "cannot be")
    assert requirement(text.format("input length plus 5 tokens", "input length"))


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
    each = "Under Mix, latency over requests must be below 5 seconds."
    rejected(each, "Incomplete", "needs a statistic")
    rejected("Under Mix, goodput p99 must be above 5 requests/second.", "TypeError", "one value")
    assert requirement("Under Mix, goodput must be above 5 requests/second.")
    latency = (
        "Under Mix, at least {} percent of operations must complete with latency below 5 seconds."
    )
    for share in (0, 100):  # both ends are shares, and an operation has a latency
        assert requirement(latency.format(share)).predicate.share.quantity.value == share
    assert problem("Under Mix, the p99 of TTFT p99 must be below 5 seconds.").cls == "NoParse"
    rejected("Under Mix, the p99 of the size must be below 5 GB.", "NoParse", "found 'the'")
    rejected("Under Mix, size p99 must be below 5 GB.", "Incomplete", "over what")
    assert requirement("Under Mix, size p99 over requests must be below 5 GB.").predicate.over


def test_a_definition_with_a_problem_is_reported_once():
    text = "The weight equals 5 GB plus 5 seconds.\nUnder Mix, the weight must be below 5 GB."
    rejected(text, "TypeError", "cannot add")
    pending = 'Flow "F":\n  The weight equals the first.\nUnder Mix, the weight must be below 5 GB.'
    rejected(pending, "Incomplete", "not parsed yet")


def test_a_measure_without_an_owner():
    link = requirement(f"{LINK}  Under Mix, utilization must be at most 70 percent.")
    written = requirement(
        f'{LINK}  Under Mix, the utilization of "Link" must be at most 70 percent.'
    )
    assert link.predicate == written.predicate and link.depends_on == written.depends_on
    rejected("Under Mix, utilization must be at most 70 percent.", "Incomplete", "which resource")
    pool = 'Pool "P":\n  Under Mix, {} must be at least 70 {}.'
    rejected(pool.format("utilization", "percent"), "TypeError", "not of pool")
    owned = requirement(pool.format("goodput", "requests/second"))
    assert owned.predicate.quantity.owner == 'pool "P"'
    whole = requirement("Under Mix, goodput must be at least 70 requests/second.")
    assert whole.predicate.quantity.owner is None


def test_a_measure_of_a_class():
    found = requirement("Under Fast, attainment must be at least 70 percent.")
    assert found.predicate.quantity.owner == FAST
    rejected("Under Mix, attainment must be at least 70 percent.", "Incomplete", "which class")
    text = 'Under {}, the attainment of "{}" must be at least 70 percent.'
    assert requirement(text.format("Mix", "Fast"))
    rejected(text.format("Slow", "Fast"), "Conflict", "outside the scope")
    rejected(text.format("Mix", "Rare"), "Conflict", "outside the scope")
    nested = (
        'Workload "Z":\n  Request class "Q":\n    Under Q, attainment must be at least 7 percent.'
    )
    assert requirement(nested).predicate.quantity.owner == 'workload "Z"/request class "Q"'


def test_the_population_that_is_not_written():
    short = "Under Mix, TTFT p99 must be below 5 seconds."
    long = "Under Mix, TTFT p99 over requests must be below 5 seconds."
    assert content_hash(compile_text(WORLD + short).model) == content_hash(
        compile_text(WORLD + long).model
    )
    rejected("Under Mix, latency p99 must be below 5 seconds.", "Incomplete", "over what")
    for members in ("requests", "operations"):
        found = requirement(f"Under Mix, latency p99 over {members} must be below 5 seconds.")
        assert found.predicate.over.type == ("core", members[:-1])


def test_over_needs_a_statistic():
    rejected(
        "Under Mix, goodput over requests must be above 5 requests/second.", "TypeError", "one"
    )
    rejected("Under Mix, the size over requests must be below 5 GB.", "Incomplete", "statistic")


# Nested blocks ---------------------------------------------------------------------------


def test_a_workload_is_the_scope_of_what_it_holds():
    found = requirement(
        'Workload "Z":\n  Request class "Q":\n    TTFT p99 must be below 5 seconds.'
    )
    assert found.scope is None
    assert found.under == Under('workload "Z"/request class "Q"', 'workload "Z"')
    found = requirement('Workload "Z":\n  TTFT p99 must be below 5 seconds.')
    assert found.under == Under(None, 'workload "Z"')


def test_a_class_inside_a_scenario_inside_a_workload():
    world = """Workload "W":
  Scenario "In":
    Request class "X":
      Input length is 5 tokens.
Contract "C":
  Applies to {}.
  Under X, TTFT p99 must be below 5 seconds."""
    for scope in ('"X" in "W"', '"W"'):
        found = requirement(world.format(scope))
        assert found.under == Under('workload "W"/scenario "In"/request class "X"', 'workload "W"')


def test_scenarios():
    world = 'Scenario "Burst":\n  Request class "Peak":\n    Input length is 5 tokens.\n'
    found = requirement(f"{world}Under Burst, TTFT p99 must be below 5 seconds.")
    assert found.under == Under(None, 'scenario "Burst"')
    found = requirement(f"{world}Under Peak, TTFT p99 must be below 5 seconds.")
    assert found.under.workload == 'scenario "Burst"'
    outside = f"{world}Under Mix, at least 5 percent of Burst requests must complete."
    rejected(outside, "Conflict", "outside the scope")


def test_a_class_without_a_workload():
    world = 'Request class "Alone":\n  Input length is 5 tokens.\n'
    rejected(f"{world}Under Alone, TTFT p99 must be below 5 seconds.", "Incomplete", "no workload")


@pytest.mark.parametrize(
    "scope", ['Applies to "Fast"', 'Applies to "Nowhere"', 'Applies to "Fabric"', "Applies to 5"]
)
def test_a_wrong_scope_is_reported_once(scope):
    body = "  TTFT p99 must be below 5 seconds."
    assert problem(f'Contract "C":\n  {scope}.\n{body}').span.line == WORLD.count("\n") + 2
    inner = f'Contract "C":\n  {scope}.\n  Contract "D":\n  {body}'
    assert problem(inner).span.line == WORLD.count("\n") + 2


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
    assert found.force == "obligation"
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
        "Under Mix, TTFT p99 over offered requests must be below 5 seconds.",
        "Under Mix, TTFT p99 must be below 6 seconds.",
        "Under Mix, at least 9 percent of requests must complete with TTFT below 5 seconds.",
        "Under Mix, at least 9 percent of requests must complete with TTFT at most 5 seconds.",
        "Under Mix, at least 9 percent of requests must complete.",
        "Under Mix, at least 8 percent of requests must complete.",
        "Under Mix, at least 9 percent of requests must complete successfully.",
        "Under Mix, at least 9 percent of requests must succeed.",
    ]
    assert len({content_hash(compile_text(WORLD + t).model) for t in texts}) == len(texts)


# Review of pull request 67 ---------------------------------------------------------------


def test_a_measure_that_two_classes_can_have():
    text = """Workload "Z":
  Request class "Q":
    Request class "R1x":
      Input length is 5 tokens.
    Under R1x, attainment must be at least 70 percent."""
    rejected(text, "Ambiguous", "'attainment' can be that of")


def test_a_measure_of_operations_only(tmp_path):
    (tmp_path / "modules").mkdir()
    entry = '{ of = ["operation"], value = "seconds", definition = "How long it takes." }'
    module = f'name = "extra"\nversion = "1.0"\n[measure]\n"step time" = {entry}\n'
    (tmp_path / "modules" / "extra-1.0.toml").write_text(module, encoding="utf-8")
    start = f'Import "extra" version "1.0".\n{WORLD}Under Mix, step time'
    result = compile_text(f"{start} p99 must be below 5 seconds.", tmp_path / "a.vse")
    assert result.ok and result.model.requirements[-1].predicate.over.type == ("core", "operation")
    [found] = compile_text(f"{start} must be below 5 seconds.", tmp_path / "a.vse").diagnostics
    assert "needs a statistic" in found.message


def test_a_percentage_does_not_limit_a_number():
    text = 'The ratio equals 5.\nUnder Mix, the ratio must be at most the probability of "Fast".'
    rejected(text, "TypeError", "cannot be")


def test_an_under_clause_is_read_although_the_scope_of_the_block_is_wrong():
    text = 'Contract "C":\n  Applies to "Fabric".\n  Under Fast, TTFT must be below 5 seconds.'
    found = compile_text(WORLD + text).diagnostics
    assert [d.cls for d in found] == ["TypeError", "Incomplete"]


def test_a_long_list_of_criteria():
    start = "Under Mix, at least 5 percent of requests must complete"
    started = time.perf_counter()
    assert requirement(start + " and TTFT below 5 seconds" * 4000 + ".")
    assert time.perf_counter() - started < 5


def test_the_nearest_scope_counts():
    text = """Contract "C":
  Applies to "Mix".
  Workload "Inner":
    TTFT p99 must be below 5 seconds."""
    found = requirement(text)
    assert found.scope is None and found.under.workload == 'contract "C"/workload "Inner"'


@pytest.mark.parametrize(
    "text",
    [
        'Workload "New":\n  Request class "Fast":\n    Attainment must be above 5 percent.',
        "Workload:\n  Utilization must be above 5 percent.",
        'Workload "New" for each request R:\n  Utilization must be above 5 percent.',
        'Workload "Z":\n  Workload "Z":\n    Utilization must be above 5 percent.',
        'Workload:\n  Request class "Q":\n    Utilization must be above 5 percent.',
        'Workload:\n  Request class "Q":\n    Input length is 5 tokens.\n'
        "Under Q, utilization must be above 5 percent.",
        'Workload "":\n  Request class "":\n    Attainment must be above 5 percent.',
    ],
)
def test_a_wrong_header_around_a_threshold_does_not_crash(text):
    assert compile_text(WORLD + text).diagnostics


def test_a_wrong_header_is_reported_once():
    found = problem("Workload:\n  Utilization must be above 5 percent.")
    assert found.span.line == WORLD.count("\n") + 1


def test_a_workload_block_in_a_profile_does_not_crash(tmp_path):
    (tmp_path / "x.vse").write_text(f'System "S".\n{WORLD}', encoding="utf-8")
    body = 'Workload "New":\n  Utilization must be above 5 percent.'
    assert compile_text(f'Profile "P" for "S".\n{body}', tmp_path / "x.eval.vse").diagnostics


def test_an_inherited_workload_is_a_dependency():
    inherited = f"{CLASS_Q}    TTFT p99 must be below 5 seconds."
    written = f"{CLASS_Q}    Under Q, TTFT p99 must be below 5 seconds."
    found = requirement(inherited)
    assert found.depends_on == ('workload "Z"/request class "Q"', 'workload "Z"')
    assert found.under == requirement(written).under
    assert found.depends_on == requirement(written).depends_on


@pytest.mark.parametrize(
    "measure", ["attainment must be above 5 percent", "goodput must be above 5 requests/second"]
)
def test_the_owner_lies_in_the_scope_also_when_it_is_not_written(measure):
    for scope in ('"Mix"', '"Fast" in "Mix"'):
        text = f"{CLASS_Q}    Applies to {scope}.\n    The {measure}."
        assert problem(text).cls in ("Conflict", "Ambiguous")
    rejected(f'{CLASS_Q}    Applies to "Mix".\n    The {measure}.', "Conflict", "outside the scope")


def test_the_owner_of_a_term_lies_in_the_scope():
    text = 'The pace of "Fast" equals 5 tokens.\nUnder {}, the pace{} must be below 5 tokens.'
    for owner in ("", ' of "Fast"'):
        assert requirement(text.format("Mix", owner))
        for under in ("Other", "Slow"):
            rejected(text.format(under, owner), "Conflict", "outside the scope")


def test_a_scope_that_is_not_parsed_yet():
    text = """Scenario "Burst":
  Evaluate under every class.
  TTFT p99 must be below 5 seconds.
  TPOT p99 must be below 5 seconds."""
    found = problem(text)
    assert found.cls == "Incomplete" and "not parsed yet" in found.message
    assert found.span.line == WORLD.count("\n") + 2


def test_a_state_constraint_has_the_same_scope_as_a_threshold():
    text = """Contract "C":
  Applies to "Mix".
  Workload "Inner":
    Every request must complete.
    TTFT p99 must be below 5 seconds."""
    result = compile_text(WORLD + text)
    one, other = result.model.requirements
    assert (one.scope, one.under, one.depends_on) == (other.scope, other.under, other.depends_on)
    assert one.under.workload == 'contract "C"/workload "Inner"'
    assert requirement("Every request must complete.").under is None


def test_a_state_constraint_waits_for_its_scope_too():
    text = """Contract "C":
  Applies to "Mix".
  Invariant "D":
    Evaluate under every class.
    Every request must complete."""
    found = problem(text)
    assert found.cls == "Incomplete" and "scope is not parsed yet" in found.message


def test_a_state_constraint_in_a_class_without_a_workload():
    alone = 'Request class "Alone":\n  Every request must complete.'
    rejected(alone, "Incomplete", 'no workload declares request class "Alone"')
    inner = 'Request class "Alone":\n  Pool "P":\n    Every request must complete.'
    rejected(inner, "Incomplete", 'no workload declares request class "Alone"')
    for kind in ('Pool "P"', 'Request class "Alone"'):
        scoped = f'Contract "C":\n  Applies to "Mix".\n  {kind}:\n    Every request must complete.'
        assert requirement(scoped).scope == 'contract "C"/S16.1'

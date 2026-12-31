"""Forms S7, S8 and S9, which compare two conditions: SPEC.md 6.1, 6.3 and 6.4, issue #85."""

import json
from pathlib import Path

import jsonschema
import pytest

from vse import grammar, serialize
from vse.budgets import judge
from vse.compile import compile_text
from vse.relations import Population
from vse.serialize import content_hash, to_json
from vse.thresholds import Count, Effect, Growth, Load, Under
from vse.values import Operand

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = json.loads(serialize.SCHEMA.read_text(encoding="utf-8"))
WORLD = (
    "".join(f'Import "{n}" version "0.4".\n' for n in ("performance", "systems", "inference"))
    + """Pool "A":
  Contains 2 workers.
Pool "B":
  Contains 2 workers.
Resource "Fabric":
  Type is Network.
Configuration "Production":
  Prefix caching is Disabled.
Workload "Mix":
  Arrival rate is 5 requests/second.
  Request class "Fast":
    Input length is 4 tokens.
  Request class "Slow":
    Input length is 9 tokens.
Workload "Other":
  Request class "Rare":
    Input length is 9 tokens.
Scenario "Burst":
  Goodput must be at least 1 request/second.
Tenant "T" uses request class "Fast".
Tenant "U" uses request class "Slow".
The size equals 5 GB.
"""
)
MIX, FAST, SLOW = (
    f'workload "Mix"{part}' for part in ("", *(f'/request class "{c}"' for c in ("Fast", "Slow")))
)
ISOLATED = 'must not increase "U" TTFT p99 by more than 10 percent'


def contract(text, scope='"Mix"'):
    return f'{WORLD}Contract "C":\n  Applies to {scope}.\n  {text}'


def modeled(text):
    result = compile_text(text)
    assert result.ok and result.pending == 0, result.diagnostics
    printed = {"hash": content_hash(result.model), **to_json(result.model)}
    jsonschema.validate(printed, SCHEMA, cls=jsonschema.Draft202012Validator)
    return result.model.requirements[-1]


def rejected(text, cls, words):
    [found] = compile_text(text).diagnostics
    assert found.cls == cls and words in found.message, found


def percent(value):
    assert value.quantity.unit.symbol == "percent"
    return value.quantity.value


# The example ---------------------------------------------------------------------------------


def test_the_two_sentences_of_the_example():
    path = ROOT / "examples" / "inference-platform.vse"
    model = compile_text(path.read_text(encoding="utf-8"), path).model
    found = {r.id: r for r in model.requirements}
    scaling = found['contract "ScalingEfficiency"/S7.1']
    assert scaling.force == "obligation" and scaling.under is None
    assert scaling.scope == 'contract "ScalingEfficiency"/S16.1'
    effect = scaling.predicate
    assert [(c.name, c.owner) for c in effect.cause] == [
        ("worker count", 'pool "Decode"'),
        ("worker count", 'pool "Prefill"'),
    ]
    assert (effect.change, percent(effect.by)) == ("increase", 100)
    assert (effect.quantity.name, effect.aggregate, effect.over) == (
        "sustainable capacity", None, None,
    )  # fmt: skip
    assert (effect.direction, effect.comparison) == ("increase", "at least")
    assert percent(effect.bound) == 70 and effect.scenario is None

    isolation = found['contract "TenantIsolation"/S9.1']
    assert isolation.force == "prohibition" and isolation.scope is None
    assert isolation.under == Under(None, 'workload "ProductionMix"')
    effect = isolation.predicate
    assert effect.cause == (Load('tenant "BatchTenant"'),) and percent(effect.by) == 100
    assert effect.over == Population((), 'tenant "InteractiveTenant"', ("core", "request"))
    assert effect.aggregate == ("performance", "p99") and effect.quantity.name == "TTFT"
    assert (effect.direction, effect.comparison, percent(effect.bound)) == ("increase", "above", 10)
    assert effect.scenario == 'scenario "BatchInterference"'
    assert set(isolation.depends_on) == {
        'workload "ProductionMix"',
        'tenant "BatchTenant"',
        'tenant "InteractiveTenant"',
        'scenario "BatchInterference"',
    }


# S7 ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "direction", "by"),
    [
        ("doubles", "increase", 100),
        ("increases by 50 percent", "increase", 50),
        ("decreases by 50%", "decrease", 50),
    ],
)
def test_what_changes_and_by_how_much(change, direction, by):
    text = f"As the arrival rate {change}, goodput must increase by at least 5 percent."
    found = modeled(contract(text)).predicate
    assert isinstance(found, Effect)
    assert (found.change, percent(found.by)) == (direction, by)
    assert found.cause == (Operand("attribute", None, "performance", "arrival rate", MIX),)


@pytest.mark.parametrize("comparison", ["at least", "at most", "below", "above", "exactly"])
@pytest.mark.parametrize("direction", ["increase", "decrease"])
def test_the_effect(direction, comparison):
    text = f"As the arrival rate doubles, TTFT p99 must {direction} by {comparison} 5 percent."
    found = modeled(contract(text)).predicate
    assert (found.direction, found.comparison) == (direction, comparison)
    assert found.over == Population((), None, ("core", "request"))


def test_doubling_has_one_hash():
    ways = [
        ("the worker count of both pools doubles", "at least"),
        ("worker counts of both pools increase by 100 percent", "at least"),
        ('the worker count of "A" and "B" increases by 100%', "at least"),
    ]
    texts = [f"As {way}, goodput must increase by {c} 70 percent." for way, c in ways]
    assert len({content_hash(compile_text(contract(t)).model) for t in texts}) == 1


def test_a_number_of_members_and_a_defined_term_can_change():
    text = "As {} doubles, goodput must increase by at least 80 percent."
    found = modeled(contract(text.format("the number of active requests"))).predicate
    active = (("core", "qualifier", "active"),)
    assert found.cause == (Count(Population(active, None, ("core", "request"))),)
    found = modeled(contract(text.format("the size")))
    assert found.predicate.cause[0].target == "S6.1" and "S6.1" in found.depends_on


@pytest.mark.parametrize(
    ("change", "cls", "words"),
    [
        ('the worker count of "A" and "A" doubles', "Conflict", "one entity twice"),
        ("the worker count of both queues doubles", "Incomplete", "declares none"),
        ("the worker count of both tenants doubles", "TypeError", "not of tenant"),
        ("the worker count doubles", "Incomplete", "which pool"),
        ('the prefix caching of "Production" doubles', "TypeError", "not a quantity"),
        ("TTFT doubles", "TypeError", "a value for each request"),
        ("the arrival rate increases by 0 percent", "TypeError", "changes nothing"),
        ("the arrival rate decreases by 101 percent", "TypeError", "more than 100 percent"),
        ("the arrival rate increases by 2 requests/second", "TypeError", "in percent"),
        ("the arrival rate increases by 2 percentage points", "TypeError", "in percent"),
        ('the arrival rate of "Other" doubles', "Conflict", "outside the scope"),
        ("the arrival rate changes", "NoParse", "expected"),
    ],
)
def test_a_change_that_is_wrong(change, cls, words):
    text = f"As {change}, goodput must increase by at least 5 percent."
    rejected(contract(text), cls, words)


def test_both_means_two():
    third = 'Pool "D":\n  Contains 2 workers.\n'
    text = "As the worker count of both pools doubles, goodput must increase by at least 5 percent."
    rejected(third + contract(text), "Ambiguous", "declares 3")
    # A declaration with a diagnostic may be one of the two, so nothing is said about them.
    broken = 'Queue "Q" 5:\n  Contains 2 workers.\n'
    found = compile_text(broken + contract(text.replace("both pools", "both queues"))).diagnostics
    assert found and not any("both queues" in d.message for d in found)


def test_an_effect_that_is_wrong():
    start = "As the arrival rate doubles, "
    rejected(contract(f"{start}TTFT must increase by at most 5%."), "Incomplete", "statistic")
    rejected(contract(f"{start}goodput must decrease by at least 101%."), "TypeError", "nothing")
    rejected(contract(f"{start}goodput must not increase by at most 5%."), "NoParse", "'must not'")


@pytest.mark.parametrize(
    "text",
    [
        'As the worker count of "A" doubles, goodput must increase by at least 5 percent.',
        'Goodput must grow no faster than linearly with the worker count of "A".',
        f'Increasing "T" load {ISOLATED}.',
    ],
)
def test_each_form_needs_a_workload(text):
    rejected(WORLD + text, "Incomplete", "under which workload")


def test_an_attribute_that_requests_have_too_belongs_to_the_workload():
    """Review of pull request 97: the owner was neither found nor checked."""
    end = "doubles, goodput must increase by at least 5 percent."
    plain = modeled(contract(f"As the request deadline {end}"))
    owned = modeled(contract(f'As the request deadline of "Mix" {end}'))
    assert plain.predicate == owned.predicate and plain.depends_on == owned.depends_on
    assert plain.predicate.cause[0].owner == MIX
    text = f'As the request deadline of "Other" {end}'
    rejected(contract(text), "Conflict", "outside the scope")
    text = f"As the request deadline of both workloads {end}"
    rejected(contract(text), "Conflict", "outside the scope")
    every = modeled(contract(f"As the input token count {end}"))
    assert every.predicate.cause[0].owner is None


def test_the_order_of_owners_does_not_change_the_hash():
    text = "As the worker count of {} doubles, goodput must increase by at least 5 percent."
    ways = ('"A" and "B"', '"B" and "A"', "both pools")
    assert len({content_hash(compile_text(contract(text.format(w))).model) for w in ways}) == 1


def test_both_counts_narrower_types():
    """`capacity` is a kind of resource."""
    room = 'Capacity "Room":\n  Type is Memory.\n'
    text = "As the utilization of both resources doubles, goodput must increase by at least 5%."
    found = modeled(contract(text).replace("Configuration", f"{room}Configuration", 1))
    owners = [c.owner for c in found.predicate.cause]
    assert owners == ['capacity "Room"', 'resource "Fabric"']


def test_the_ends_of_the_range_of_a_change():
    text = "As the arrival rate decreases by 100 percent, goodput must decrease by at most 100%."
    found = modeled(contract(text)).predicate
    assert percent(found.by) == percent(found.bound) == 100
    text = "As the arrival rate doubles, TTFT p99 must increase by at most 0 percent."
    assert percent(modeled(contract(text)).predicate.bound) == 0


def test_a_document_may_define_the_term_number():
    text = f'{WORLD}The number of "A" equals 5 workers.\nThe x equals number of "A" plus 2 workers.'
    result = compile_text(text)
    assert result.ok, result.diagnostics
    assert [d.term for d in result.model.definitions][-2:] == ["number", "x"]


# S8 ------------------------------------------------------------------------------------------


def test_a_growth_bound():
    text = 'The utilization of "Fabric" must grow no faster than linearly with the arrival rate.'
    found = modeled(contract(text))
    assert found.force == "obligation" and isinstance(found.predicate, Growth)
    assert found.predicate.quantity.owner == 'resource "Fabric"'
    assert [c.name for c in found.predicate.by] == ["arrival rate"]
    text = "TTFT p99 must grow no faster than linearly with the number of active requests."
    found = modeled(contract(text)).predicate
    assert found.aggregate == ("performance", "p99") and isinstance(found.by[0], Count)


def test_the_sentence_of_the_specification_with_a_module_of_its_own(tmp_path):
    (tmp_path / "modules").mkdir()
    (tmp_path / "modules" / "games-1.0.toml").write_text(
        'name = "games"\nversion = "1.0"\n[type]\n'
        'player = { plural = "players", definition = "Someone who plays." }\n[measure]\n'
        '"total CPU consumption" = { of = ["entity"], value = "seconds", definition = "Time." }\n',
        encoding="utf-8",
    )
    text = (
        'Import "games" version "1.0".\nWorkload "Play":\n'
        "  Total CPU consumption must grow no faster than linearly\n"
        "      with the number of active players.\n"
    )
    result = compile_text(text, tmp_path / "game.vse")
    assert result.ok and result.pending == 0, result.diagnostics
    [found] = result.model.requirements
    assert found.under == Under(None, 'workload "Play"')
    assert found.predicate.by[0].of.type == ("games", "player")


# S9 ------------------------------------------------------------------------------------------


def test_any_increase_of_the_load():
    found = modeled(contract(f'Increasing "T" load {ISOLATED}.')).predicate
    assert found.by is None and found.change == "increase"


@pytest.mark.parametrize(
    ("load", "ident"), [("Slow", SLOW), ("Mix", MIX), ('tenant "U"', 'tenant "U"')]
)
def test_another_class_may_send_the_load(load, ident):
    """The contract is about one class, and isolation is about what the others do to it."""
    text = f"Increasing {load} load must not increase TTFT p99 by more than 10 percent."
    found = modeled(contract(text, '"Fast" in "Mix"'))
    assert found.predicate.cause == (Load(ident),)


def test_a_limit_for_one_class_may_name_a_change_of_the_workload():
    end = "TTFT p99 must increase by at most 5 percent."
    of_all = modeled(contract(f"As the arrival rate doubles, {end}", '"Fast" in "Mix"'))
    assert of_all.predicate.cause[0].owner == MIX
    own = modeled(contract(f"As the input length doubles, {end}", '"Fast" in "Mix"'))
    assert own.predicate.cause[0].owner == FAST
    other = f'As the input length of "Slow" doubles, {end}'
    assert modeled(contract(other, '"Fast" in "Mix"')).predicate.cause[0].owner == SLOW
    rejected(contract(other.replace("Slow", "Rare"), '"Fast" in "Mix"'), "Conflict", "outside")
    count = f"As the number of Slow requests doubles, {end}"
    assert modeled(contract(count, '"Fast" in "Mix"')).predicate.cause[0].of.name == SLOW


def test_the_name_before_a_measure_is_its_population_or_its_owner():
    before = modeled(
        contract('Increasing "T" load must not increase Slow TTFT p99 by more than 5%.')
    )
    text = 'Increasing "T" load must not increase TTFT p99 over Slow requests by more than 5%.'
    assert before.predicate == modeled(contract(text)).predicate
    start = 'Increasing "T" load must not increase'
    before = modeled(contract(f'{start} "Fabric" utilization by more than 5%.')).predicate
    after = modeled(contract(f'{start} the utilization of "Fabric" by more than 5%.')).predicate
    assert before == after and before.quantity.owner == 'resource "Fabric"'


def test_where_an_isolation_sentence_holds():
    start = f'Increasing "T" load {ISOLATED}'
    under = modeled(f"{WORLD}{start}, under Mix.")
    scenario = modeled(f'{WORLD}{start}, in scenario "Burst" relative to "Mix".')
    assert under.under == scenario.under == Under(None, MIX)
    assert under.predicate.scenario is None and scenario.predicate.scenario == 'scenario "Burst"'
    inside = modeled(contract(f'{start}, in scenario "Burst" relative to "Mix".'))
    assert inside.predicate == scenario.predicate
    text = f'{start}, in "Burst" relative to "Mix".'
    one = modeled(contract(text, '"Slow" in "Mix"'))
    assert one.under == Under(SLOW, MIX) and one.predicate == scenario.predicate
    rejected(contract(text, '"Burst"'), "Conflict", "outside the scope")
    rejected(contract(text.replace("Mix", "Other"), '"Slow" in "Mix"'), "Conflict", "outside")


@pytest.mark.parametrize(
    ("text", "cls", "words"),
    [
        (f'"Fabric" load {ISOLATED}', "TypeError", "sends no requests"),
        (f'"Rare" load {ISOLATED}', "Conflict", "outside the scope"),
        (f'"T" load by 5 requests/second {ISOLATED}', "TypeError", "in percent"),
        (f'"T" throughput {ISOLATED}', "NoParse", "expected 'load'"),
        (f'"T" load {ISOLATED}, in "Mix" relative to "Mix"', "TypeError", "not a scenario"),
        (f'"T" load {ISOLATED}, in "Burst" relative to "Fast"', "TypeError", "with a workload"),
        (f'"T" load {ISOLATED}, in "Burst" relative to "Other"', "Conflict", "outside the scope"),
        (f'"T" load {ISOLATED}, in "Burst"', "NoParse", "'relative to'"),
        ('"T" load must not increase "U" TTFT p99', "NoParse", "'by'"),
        ('"T" load must not increase "U" TTFT p99 by more than 5 seconds', "TypeError", "percent"),
        ('"T" load must not increase "U" TTFT by more than 5%', "Incomplete", "statistic"),
        ('"T" load must not increase "U" latency p99 by more than 5%', "Incomplete", "over which"),
        (
            '"T" load must not increase "Fabric" TTFT p99 by more than 5%',
            "TypeError",
            "no requests",
        ),
        ('"T" load must not increase "Rare" TTFT p99 by more than 5%', "Conflict", "outside"),
        (
            '"T" load must not increase "U" TTFT p99 over Slow requests by more than 5%',
            "Conflict",
            "something else",
        ),
    ],
)
def test_an_isolation_sentence_that_is_wrong(text, cls, words):
    rejected(contract(f"Increasing {text}."), cls, words)


def test_a_scenario_is_not_compared_with_itself():
    text = f'{WORLD}Increasing "T" load {ISOLATED}, in "Burst" relative to "Burst".'
    rejected(text, "Conflict", "with itself")


# Results and parses --------------------------------------------------------------------------

FORMS = {
    "S7": "As the arrival rate doubles, goodput must increase by at least 5 percent.",
    "S8": "Goodput must grow no faster than linearly with the arrival rate.",
    "S9": f'Increasing "T" load {ISOLATED}.',
}


@pytest.mark.parametrize("form", FORMS)
def test_a_change_has_no_derived_result_yet(form):
    result = compile_text(contract(FORMS[form]))
    judged = judge(result.model, result.document.vocabulary).judged[f'contract "C"/{form}.1']
    assert judged.outcome is None
    assert [m.kind for m in judged.gap.missing] == ["change"]


@pytest.mark.parametrize("form", FORMS)
def test_each_form_has_one_parse_and_its_words_in_messages(form):
    parsed = compile_text(contract(FORMS[form])).parsed[-1]
    source = grammar.Input(parsed.sentence.terms, compile_text(WORLD).document.vocabulary)
    [tree] = grammar.parses(grammar.SENTENCE, source)
    assert tree.form == form and "must" in str(tree)

"""Form S6, unit inference and cycles: SPEC.md 6.3, 6.4 and 7, issue #36."""

import json
import time
from pathlib import Path

import jsonschema
import pytest

from vse import serialize
from vse.compile import compile_text
from vse.model import Operand, Operation, Total, Value
from vse.serialize import content_hash, to_json

ROOT = Path(__file__).parent.parent
SCHEMA = json.loads(serialize.SCHEMA.read_text(encoding="utf-8"))
IMPORTS = "".join(
    f'Import "{name}" version "0.4".\n' for name in ("performance", "systems", "inference")
)
WORLD = (
    IMPORTS
    + """Workload "Mix":
  Arrival rate is 20 requests/second.
  Request class "Interactive":
    Input length is 5 tokens.
Workload "Other":
  Arrival rate is 5 requests/second.
Resource "Fabric":
  Sustained payload budget is 40 GiB/second.
"""
)


def definitions(text, world=WORLD, path=None):
    result = compile_text(world + text, path)
    assert result.ok and result.pending == 0, result.diagnostics
    printed = {"hash": content_hash(result.model), **to_json(result.model)}
    jsonschema.validate(printed, SCHEMA, cls=jsonschema.Draft202012Validator)
    return result.model.definitions


def unit(expression, before=""):
    return definitions(f"{before}The x share equals {expression}.")[-1].unit.symbol


def problem(text, world=WORLD):
    found = compile_text(world + text).diagnostics
    assert len(found) == 1, found
    return found[0]


def test_the_definitions_of_the_example():
    path = ROOT / "examples" / "inference-platform.vse"
    payload, demand = compile_text(path.read_text(encoding="utf-8"), path).model.definitions
    assert (payload.term, payload.owner) == ("payload per request", None)
    assert payload.unit.symbol == "bytes/request"
    assert (demand.term, demand.owner) == ("sustained demand", 'resource "KVFabric"')
    assert demand.unit.symbol == "bytes/second"
    assert demand.depends_on == ('resource "KVFabric"', payload.id)
    rate, mean = demand.expression.operands
    assert rate.name == "admitted request rate" and mean.function == "mean"
    assert mean.over.qualifiers == (("systems", "verb", "admit"),)


# ---------------------------------------------------------------------------
# Expressions


def test_operators_apply_from_left_to_right():
    [one] = definitions("The x share equals 9 minus 3 minus 2.")
    [two] = definitions("The x share equals (9 minus 3) minus 2.")
    [three] = definitions("The x share equals 9 minus (3 minus 2).")
    assert one.expression == two.expression != three.expression
    assert len(one.expression.operands) == 3 and len(three.expression.operands) == 2


def test_parentheses_around_one_operand_mean_nothing():
    [one] = definitions("The x share equals ((5)).")
    assert isinstance(one.expression, Value)


def test_groups_may_mix_operators():
    [one] = definitions('The x share equals (arrival rate of "Mix" plus 3 requests/second) '
                        "multiplied by 2 seconds.")  # fmt: skip
    assert isinstance(one.expression, Operation) and one.unit.symbol == "requests"
    assert one.depends_on == ('workload "Mix"', 'workload "Mix"/S1.1')
    first = compile_text(f'{WORLD}The x share equals arrival rate of "Mix".').model
    printed = to_json(first)["definitions"][0]["expression"]
    assert printed["owner"] == 'workload "Mix"'


def test_totals_and_populations():
    [one] = definitions("The x share equals the sum of TTFT over successful Interactive requests.")
    total = one.expression
    assert isinstance(total, Total) and total.function == "sum"
    assert total.over.type == ("core", "request")
    assert total.over.name == 'workload "Mix"/request class "Interactive"'
    assert one.depends_on == (total.over.name,)
    assert total.operand == Operand("measure", None, "inference", "TTFT", None)
    nested = "the mean of the sum of TTFT over requests over workloads divided by 2"
    assert unit(nested) == "seconds"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("5 plus 3 multiplied by 2", "'plus' and 'multiplied by' in one expression"),
        ("5 plus 3 minus 2", "'plus' and 'minus' in one expression need parentheses"),
        ("5 plus", "the sentence ends where"),
        ("5 plus plus 5", "found 'plus'"),
        ("(5 plus 3", "')' or 'plus' is expected"),
        ("5 plus 3)", "found ')'"),
        ("mean of TTFT over requests", "found 'mean'"),
        ("the mean of TTFT", "'over' is expected"),
        ("the mean of TTFT over successful", "a type noun"),
    ],
)
def test_expressions_that_do_not_parse(text, message):
    found = problem(f"The x share equals {text}.")
    assert found.cls == "NoParse" and message in found.message


def test_a_long_sum_and_deep_groups():
    many = " plus ".join(["5"] * 3000)
    assert len(definitions(f"The x share equals {many}.")[0].expression.operands) == 3000
    deep = "(" * 32 + "5" + ")" * 32
    assert unit(deep) == ""
    assert problem(f"The x share equals ({deep}).").cls == "Unsupported"
    sums = "the sum of " * 33 + "TTFT" + " over requests" * 33
    assert problem(f"The x share equals {sums}.").cls == "Unsupported"


# ---------------------------------------------------------------------------
# Units


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("5", ""),
        ("2 minutes", "seconds"),
        ("5 percent plus 6%", "percent"),
        ("5 percent multiplied by 8 GB", "bytes"),
        ("5 percent multiplied by 5 percent", ""),
        ("8 GB divided by 2 GB", ""),
        ("8 GB divided by 2 seconds", "bytes/second"),
        ("input token count multiplied by logical KV-cache bytes per token", "bytes/request"),
        ("TTFT plus 5 milliseconds", "seconds"),
        ("utilization", "percent"),
    ],
)
def test_units(expression, expected):
    assert unit(expression) == expected


@pytest.mark.parametrize(
    ("expression", "message", "place"),
    [
        ("TTFT plus goodput", "cannot add seconds and requests/second", "goodput"),
        ("5 minus 5 percent", "cannot subtract a number and percent", "5 percent"),
        ("input length plus output length", "cannot add prompt tokens and output tokens", "output"),
        ("architecture plus 5", "is not a quantity; its values are", "architecture"),
        ('arrival rate of "Fabric"', "is an attribute of workload, not of resource", '"Fabric"'),
        ("the mean of TTFT over admitted GPUs", "'admitted' does not describe a GPU", "admitted"),
    ],
)
def test_units_that_do_not_fit(expression, message, place):
    text = f"The x share equals {expression}."
    found = problem(text)
    assert found.cls == "TypeError" and message in found.message
    assert found.span.column == text.index(place) + 1


# ---------------------------------------------------------------------------
# Terms that use terms


def test_a_term_may_come_before_its_definition():
    one, two = definitions("The x share equals wasted share plus 5 GB.\nWasted share equals 8 GB.")
    assert (one.term, two.term) == ("x share", "wasted share")
    assert one.unit.symbol == "bytes" and one.depends_on == ("S6.2",)


def test_one_term_for_several_owners():
    both = 'The x share of "Mix" equals 5 GB.\nThe x share of "Other" equals 5 seconds.\n'
    assert [d.unit.symbol for d in definitions(both)] == ["bytes", "seconds"]
    assert unit('y share of "Other"'.replace("y", "x"), both) == "seconds"
    found = problem(f"{both}The y share equals x share.")
    assert found.cls == "Ambiguous" and "defined for several entities" in found.message
    only = 'The x share of "Mix" equals 5 GB.\n'
    assert definitions(f"{only}The y share equals x share.")[1].unit.symbol == "bytes"
    found = problem(f'{only}The y share equals x share of "Other".')
    assert found.cls == "Incomplete" and 'not defined for workload "Other"' in found.message


def test_a_term_is_defined_once_for_each_owner():
    found = problem("The x share equals 5.\nThe x share equals 5.")
    assert found.cls == "Conflict" and "already defined on line 12" in found.message


@pytest.mark.parametrize(
    ("text", "cycle"),
    [
        ("The a1 share equals a1 share plus 5.", "'a1 share' → 'a1 share'"),
        (
            "The x share equals y share.\nThe y share equals z share.\nThe z share equals x share.",
            "'x share' → 'y share' → 'z share' → 'x share'",
        ),
        (  # a definition that only uses a cycle is not in it
            "The w share equals x share.\nThe x share equals y share.\nThe y share equals x share.",
            "'x share' → 'y share' → 'x share'",
        ),
    ],
)
def test_cycles(text, cycle):
    found = problem(text)
    assert found.cls == "Conflict" and found.message.endswith(cycle)


def test_two_cycles_are_two_problems():
    text = "The x share equals x share.\nThe y share equals y share.\nThe z share equals 5."
    assert [d.cls for d in compile_text(WORLD + text).diagnostics] == ["Conflict", "Conflict"]


def test_a_wrong_definition_is_reported_once():
    assert (
        problem("The x share equals TTFT plus goodput.\nThe y share equals x share.").span.line
        == 12
    )
    assert problem("The x share equals 5 plus.\nThe y share equals x share.").span.line == 12
    assert problem("The layer count equals 5.").cls == "Conflict"


def test_a_definition_in_a_later_block_is_not_lost():
    text = 'Flow "F":\n  The x share equals the first.\nThe y share equals x share.'
    found = problem(text)
    assert found.cls == "Incomplete" and "is not parsed yet" in found.message


def test_a_long_chain_is_fast():
    lines = [f"The n{i} share equals n{i + 1} share plus 5." for i in range(1500)]
    lines.append("The n1500 share equals 5.")
    started = time.perf_counter()
    assert len(definitions("\n".join(lines))) == 1501
    lines[-1] = "The n1500 share equals n0 share."
    assert problem("\n".join(lines)).cls == "Conflict"
    assert time.perf_counter() - started < 15


# ---------------------------------------------------------------------------
# Hash and profile


def test_the_hash_follows_the_expression():
    def digest(text):
        return content_hash(compile_text(f"{WORLD}The x share equals {text}.").model)

    assert digest("2 minutes plus 5 seconds") == digest("120 seconds plus (5 seconds)")
    assert len({digest(t) for t in ("5 plus 6", "6 plus 5", "5 minus 6", "TTFT", "ITL")}) == 5


def test_a_profile_uses_the_definitions_of_its_specification(tmp_path):
    spec = f'System "S".\n{WORLD}The x share equals 8 GB.\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    root = 'Profile "P" for "S".\n'
    path = tmp_path / "x.eval.vse"
    [found] = definitions("The y share equals x share divided by 2 seconds.", root, path)
    assert found.unit.symbol == "bytes/second"
    [again] = compile_text(f"{root}The x share equals 5.", path).diagnostics
    assert again.cls == "Conflict" and "already defined in the specification" in again.message


# ---------------------------------------------------------------------------
# Sentences that this form does not decide


@pytest.mark.parametrize(
    "text",
    [
        "When load equals 5, release it.",
        'Policy "P":\n  If load equals 5, release it.',
        'Pool "P":\n  Release it when load equals 5.',
    ],
)
def test_other_sentences_with_equals_are_pending(text):
    result = compile_text(WORLD + text)
    assert result.ok and result.pending == 1


def test_equals_elsewhere_is_not_vse():
    assert problem("If load equals 5, release it.").cls == "NoParse"


# ---------------------------------------------------------------------------
# Findings of the review of pull request 62


def test_a_capital_letter_does_not_lose_a_definition():
    text = """Peak share of "Mix" equals 5.
The Peak share equals 6.
The y share equals peak share.
The z share equals y share plus {}."""
    assert len(definitions(text.format("5"))) == 4
    assert problem(text.format("5 GB")).cls == "TypeError"
    assert len(definitions("Peak share equals 5.\nThe Peak share equals 6.")) == 2


PENDING = 'Flow "F":\n  The x share{} equals the first.\n'


def test_a_profile_and_a_pending_definition_of_its_specification(tmp_path):
    spec = f'System "S".\n{WORLD}{PENDING.format("")}'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = (
        'Profile "P" for "S".\nThe y share equals x share plus TTFT.\nThe z share equals y share.'
    )
    [found] = compile_text(text, tmp_path / "x.eval.vse").diagnostics
    assert found.cls == "Incomplete" and "'x share' is not parsed yet" in found.message


def test_a_pending_definition_counts_as_one():
    both = PENDING.format(' of "Mix"') + 'The x share of "Other" equals 6 GB.\n'
    assert problem(f"{both}The y share equals x share plus 5 GB.").cls == "Ambiguous"
    found = problem(f'{both}The y share equals x share of "Mix".')
    assert found.cls == "Incomplete" and "is not parsed yet" in found.message
    result = compile_text(f'{WORLD}{both}The y share equals x share of "Other".')
    assert result.ok and result.pending == 1


def test_a_failed_definition_is_reported_once_however_often_it_is_used():
    text = 'The x share of "Mix" equals 5 plus.\nThe x share of "Other" equals 5.\n'
    uses = "".join(f'The y{n} share equals x share of "Mix".\n' for n in range(3))
    assert problem(text + uses).span.line == 12


def test_the_ids_of_a_specification_differ_from_those_of_its_profile(tmp_path):
    spec = f'System "S".\n{WORLD}The x share equals 8 GB.\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    root = 'Profile "P" for "S".\nThe k1 share equals 5 GB.\n'
    hashes = set()
    for use in ("k1 share", "x share"):
        result = compile_text(f"{root}The b share equals {use}.", tmp_path / "x.eval.vse")
        hashes.add(content_hash(result.model))
        last = result.model.definitions[-1]
        assert last.depends_on == (("S6.1",) if use == "k1 share" else ("specification/S6.1",))
    assert len(hashes) == 2
    rate = 'The c share equals arrival rate of "Mix".'
    [*_, last] = compile_text(root + rate, tmp_path / "x.eval.vse").model.definitions
    mix = 'specification/workload "Mix"'
    assert last.depends_on == (mix, f"{mix}/S1.1")


def test_words_with_two_readings_do_not_take_exponential_time(tmp_path):
    (tmp_path / "modules").mkdir()
    entry = '{ of = ["entity"], value = "number", definition = "Both." }'
    tables = f"[attribute]\nscore = {entry}\n[measure]\nscore = {entry}\n"
    module = f'name = "games"\nversion = "1.0"\n{tables}'
    (tmp_path / "modules" / "games-1.0.toml").write_text(module, encoding="utf-8")
    start = 'Import "games" version "1.0".\nThe x share equals '
    started = time.perf_counter()
    for end, cls in ((".", "Ambiguous"), (" 5.", "NoParse")):
        text = start + " plus ".join(["score"] * 200) + end
        [found] = compile_text(text, tmp_path / "a.vse").diagnostics
        assert found.cls == cls
    [found] = compile_text(f"{start}score.", tmp_path / "a.vse").diagnostics
    assert "attribute 'score'; or x share equals measure 'score'" in found.message
    assert time.perf_counter() - started < 3


def test_a_definition_whose_owner_is_unknown_is_not_taken_for_missing():
    text = 'The x share of "Nope" equals 5.\nThe x share of "Other" equals 6.\n'
    assert '"Nope"' in problem(f'{text}The y share equals x share of "Mix".').message


def test_a_profile_names_the_owner_of_a_term_of_its_specification(tmp_path):
    spec = f'System "S".\n{WORLD}The x share of "Mix" equals 8 GB.\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = 'Profile "P" for "S".\nThe y share equals x share of "Mix".'
    [found] = compile_text(text, tmp_path / "x.eval.vse").model.definitions
    assert found.depends_on == ("specification/S6.1",)


def test_a_very_long_sum_is_linear():
    started = time.perf_counter()
    assert unit(" plus ".join(["5"] * 12000)) == ""
    assert time.perf_counter() - started < 6


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("input length plus 5 tokens", "prompt tokens"),
        ("5 tokens plus input length", "prompt tokens"),
        ("5 tokens plus token length", "tokens"),
    ],
)
def test_a_general_count_takes_the_specific_one(expression, expected):
    assert unit(expression) == expected
    [found] = definitions(f"The x share equals {expression}.")
    result = compile_text(f"{WORLD}The x share equals {expression}.")
    assert to_json(result.model)["definitions"][0]["unit"] == found.unit.symbol


@pytest.mark.parametrize("word", ["Preserve", "When", "If two", "Following", "Allow", "Require"])
def test_the_first_words_of_later_forms(word):
    result = compile_text(f"{WORLD}{word} load equals 5.")
    assert result.ok and result.pending == 1


@pytest.mark.parametrize("word", ["As", "Increasing"])
def test_the_first_words_of_s7_and_s9_begin_no_definition(word):
    assert problem(f"{word} load equals 5.").cls == "NoParse"


def test_a_base_verb_is_a_step_only_in_an_entity_block():
    assert problem("Release it when load equals 5.").cls == "NoParse"
    assert problem('Contract "C":\n  Release it when load equals 5.').cls == "NoParse"
    text = 'Pool "P":\n  Share equals 5 plus.'  # `share` is a verb, and here a defined term
    assert problem(text).cls == "NoParse"


def test_an_owner_is_a_reference_in_each_of_its_forms():
    """Review of pull request 65: these crashed or defined a term with the owner in its name."""
    pools = (
        'Pool "Zone B":\n  Tensor parallelism is 4.\nPool "Prefill":\n  Tensor parallelism is 4.\n'
    )
    first = f'{pools}The x share of "Prefill" equals 5.\n'
    for owner in ("Prefill", "pool Prefill", "the pool Prefill", 'pool "Prefill"'):
        assert problem(f"{first}The x share of {owner} equals 6.").cls == "Conflict"
    for owner in ("pool Zone B", "the Zone B", "the pool Zone B"):
        [_, found] = definitions(f"{first}The x share of {owner} equals 6.")
        assert (found.term, found.owner) == ("x share", 'pool "Zone B"')
    assert problem(f"{first}The x share of pool Nowhere equals 6.").cls == "Incomplete"

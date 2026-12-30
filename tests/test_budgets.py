"""Requirements against derived values: SPEC.md sections 8 and 12, issue #84."""

import json
from pathlib import Path

import pytest

from vse.budgets import judge
from vse.chains import report_json, report_text
from vse.cli import main
from vse.compile import compile_text

EXAMPLES = Path(__file__).parent.parent / "examples"
INFERENCE = (EXAMPLES / "inference-platform.vse").read_text(encoding="utf-8")
SEARCH = (EXAMPLES / "search-platform.vse").read_text(encoding="utf-8")
WORLD = """Import "performance" version "0.4".
Import "systems" version "0.4".
Import "inference" version "0.4".
Resource "Fabric":
  Sustained payload budget is 40 GiB/second.
Workload "W":
  Arrival rate is 100 requests/second.
  Request class "A":
    Probability is 75 percent.
    Input length is 10 tokens.
  Request class "B":
    Probability is 25 percent.
    Input length is 60 tokens.
"""
OTHER = 'Workload "V":\n  Arrival rate is 5 requests/second.\n'


def report(text, path=None):
    result = compile_text(text, path)
    assert result.ok, result.diagnostics
    return judge(result.model, result.document.vocabulary)


def last(text, world=WORLD):
    return list(report(world + text).judged.values())[-1]


def outcome(text, world=WORLD):
    return last(text, world).outcome


def reasons(text, world=WORLD):
    judged = last(text, world)
    assert judged.outcome is None and judged.gap.missing
    return [(m.kind, m.name) for m in judged.gap.missing]


# The examples ----------------------------------------------------------------------------


def test_the_network_capacity_of_the_example_passes():
    judged = report(INFERENCE).judged['contract "NetworkCapacity"/S3.1']
    assert judged.outcome == "Pass"
    assert (judged.value.value.base, judged.limit.value.base) == (25 * 2**30, 40 * 2**30)
    assert "Every offered request is admitted." in judged.assumptions
    assert compile_text(INFERENCE).findings == []


def test_a_changed_budget_gives_a_finding_with_its_chain():
    text = INFERENCE.replace("budget is 40 GiB", "budget is 20 GiB")
    result = compile_text(text)
    assert result.ok and result.model is not None  # the specification compiles
    [finding] = result.findings
    assert finding.cls == "Finding"
    assert "(25 GiB/second), and the limit is at most" in finding.message
    assert "(20 GiB/second)" in finding.message
    chain = "\n".join(finding.chain)
    for source in (
        "assuming: Every offered request is admitted.",
        "Arrival rate is 20 requests",
        "The payload per request equals",
        "Input length is 10,240 tokens",
        "Layer count is 80",
        "Sustained payload budget is 20 GiB",
    ):
        assert source in chain


def test_the_read_demand_of_the_search_example():
    judged = report(SEARCH).judged['contract "ReadCapacity"/S3.1']
    assert judged.outcome == "Pass" and judged.value.value.base == 12_080
    [finding] = compile_text(SEARCH.replace("is 8 partitions", "is 12 partitions")).findings
    assert "17,120 reads/second, and the limit is at most 15,000" in finding.message


def test_every_requirement_of_the_example_is_in_the_report():
    result = compile_text(INFERENCE)
    found = report(INFERENCE)
    assert list(found.judged) == [r.id for r in result.model.requirements]
    decided = [i for i, j in found.judged.items() if j.outcome is not None]
    assert decided == ['contract "NetworkCapacity"/S3.1']
    text = report_text(found)
    for ident, judged in found.judged.items():
        if judged.outcome is None:
            assert f"{ident} has no derived result: " in text


# Comparisons -----------------------------------------------------------------------------

RATE = "The rate equals arrival rate.\nUnder W, the rate must"


@pytest.mark.parametrize(
    ("limit", "expected"),
    [
        ("be at most 100", "Pass"),
        ("be at most 99", "Fail"),
        ("not exceed 100", "Pass"),
        ("be below 100", "Fail"),
        ("be below 101", "Pass"),
        ("be at least 100", "Pass"),
        ("be at least 101", "Fail"),
        ("not fall below 100", "Pass"),
        ("be above 100", "Fail"),
        ("be above 99", "Pass"),
    ],
)
def test_the_comparison_decides_equality(limit, expected):
    assert outcome(f"{RATE} {limit} requests/second.") == expected


def test_the_limit_may_be_in_another_unit():
    assert outcome(f"{RATE} be at most 6,000 requests/minute.") == "Pass"
    assert outcome(f"{RATE} be at most 5,999 requests/minute.") == "Fail"


# Classes ---------------------------------------------------------------------------------

SIZE = "The size equals input length multiplied by 2.\n"


def test_a_limit_holds_for_each_class():
    judged = last(f"{SIZE}Under W, the size must be at most 100 tokens.")
    assert judged.outcome == "Fail"
    assert judged.failing == ('workload "W"/request class "B"',)
    assert outcome(f"{SIZE}Under W, the size must be at most 120 tokens.") == "Pass"


def test_a_requirement_for_one_class_uses_the_value_of_that_class():
    assert outcome(f"{SIZE}Under A, the size must be at most 100 tokens.") == "Pass"
    assert outcome(f"{SIZE}Under B, the size must be at most 100 tokens.") == "Fail"
    block = 'Contract "C":\n  Applies to "B" in "W".\n  The size must be at most 100 tokens.'
    assert outcome(SIZE + block) == "Fail"


def test_a_value_about_all_requests_does_not_decide_for_one_class():
    mean = "The size equals the mean of input length over requests.\n"
    assert outcome(f"{mean}Under W, the size must be at most 20 tokens.") == "Fail"
    assert reasons(f"{mean}Under A, the size must be at most 20 tokens.") == [("whole", "size")]
    more = f"{mean}The rest equals size plus 1 token.\n"
    assert reasons(f"{more}Under A, the rest must be at most 5 tokens.") == [("whole", "size")]


# No result -------------------------------------------------------------------------------


def test_what_is_not_derived_has_no_result():
    assert reasons("Under W, TTFT p99 must be at most 5 milliseconds.") == [("statistic", "p99")]
    share = "At least 99 percent of requests must complete successfully with TTFT at most 1 second."
    assert reasons(f"Under W, {share[0].lower()}{share[1:]}") == [("share", "requests")]
    assert reasons("No worker may serve a model.") == [("limit", "quantity")]
    use = "The use equals goodput.\nUnder W, the use must be at least 1 request/second."
    assert reasons(use)[0][0] == "measure"


def test_a_limit_without_a_value_has_no_result():
    world = WORLD.replace("  Sustained payload budget is 40 GiB/second.\n", "  Type is Network.\n")
    text = 'The load of "Fabric" equals 5 GiB/second.\n'
    text += 'Under W, the load of "Fabric" must not exceed its sustained payload budget.'
    assert outcome(text) == "Pass"
    assert reasons(text, world) == [("attribute", "sustained payload budget")]


def test_a_value_for_another_workload_does_not_decide():
    rate = 'Contract "C":\n  Applies to "V".\n  The rate equals arrival rate.\n'
    limit = "the rate must be at most 50 requests/second."
    assert outcome(f"{OTHER}{rate}Under V, {limit}") == "Pass"
    assert reasons(f"{OTHER}{rate}Under W, {limit}") == [("under", "rate")]
    double = "The double equals rate multiplied by 2.\n"
    double += "Under W, the double must be at most 1 request/second."
    assert reasons(f"{OTHER}{rate}{double}") == [("under", "rate")]


def test_a_requirement_under_a_scenario_has_no_result():
    text = 'Scenario "S":\n  The surge equals 5 requests/second.\n'
    limit = "the rate must be at most 50 requests/second."
    for rule in (f"Under S, {limit}", f'Contract "C":\n  Applies to "S".\n  {limit.capitalize()}'):
        assert reasons(f"The rate equals 100 requests/second.\n{text}{rule}")[0][0] == "requirement"


def test_a_definition_in_a_scenario_does_not_decide_outside():
    text = 'Scenario "S":\n  The rate equals 100 requests/second.\n'
    assert reasons(f"{text}Under W, the rate must be at most 5 requests/second.") == [
        ("under", "rate")
    ]


# Tools -----------------------------------------------------------------------------------


def test_vse_check_reports_a_finding(tmp_path, capsys):
    path = tmp_path / "x.vse"
    path.write_text(f"{WORLD}{RATE} be at most 99 requests/second.\n", encoding="utf-8")
    assert main(["check", "--allow-unsupported", str(path)]) == 1
    out = capsys.readouterr().out
    assert ":15:1: Finding: rate is 100 requests/second" in out
    assert "line 7: Arrival rate is 100 requests / second" in out
    assert "1 finding" in out and "ok" not in out.splitlines()[-1]
    assert main(["check", "--json", str(path)]) == 1
    [entry] = json.loads(capsys.readouterr().out)
    assert entry["diagnostics"] == [] and entry["findings"][0]["class"] == "Finding"
    assert entry["findings"][0]["chain"]
    assert main(["model", str(path)]) == 0  # it has a model
    assert main(["derive", str(path)]) == 0
    assert "S3.1: Fail (derived)" in capsys.readouterr().out


def test_the_json_names_every_input_that_it_uses():
    for text in (INFERENCE, SEARCH, f"{WORLD}{SIZE}Under W, the size must be at most 5 tokens."):
        printed = report_json(report(text))
        json.dumps(printed)
        known = {e["id"] for e in printed["derived"] + printed["inputs"]}
        for entry in printed["requirements"]:
            assert (entry["outcome"] is None) == bool(entry["missing"] or entry["undefined"])
            for side in (entry["quantity"], entry["limit"]):
                assert side is None or set(side["inputs"]) <= known


def test_a_profile_reports_only_its_own_findings(tmp_path):
    spec = f'System "S".\n{WORLD}{RATE} be at most 99 requests/second.\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = 'Profile "P" for "S".\nUnder W, the rate must be at most 98 requests/second.\n'
    result = compile_text(text, tmp_path / "x.eval.vse")
    assert result.ok, result.diagnostics
    assert [d.span.line for d in result.findings] == [2]
    found = report(text, tmp_path / "x.eval.vse")
    assert {i: j.outcome for i, j in found.judged.items()} == {
        "specification/S3.1": "Fail",
        "S3.1": "Fail",
    }
    assert "rate is 100 requests/second" in report_text(found)


# Findings of the review of pull request 95 -----------------------------------------------


def test_a_definition_that_names_other_requests_does_not_decide():
    size = 'The size equals input length of "A" multiplied by 2.\n'
    assert reasons(f"{size}Under B, the size must be at most 50 tokens.") == [("outside", "size")]
    assert outcome(f"{size}Under A, the size must be at most 50 tokens.") == "Pass"
    assert outcome(f"{size}Under W, the size must be at most 10 tokens.") == "Fail"  # A is in W
    limit = "the rate must be at most 50 requests/second."
    for rate, under in (('arrival rate of "V"', "W"), ('admitted request rate of "W"', "V")):
        text = f"{OTHER}The rate equals {rate}.\nUnder {under}, {limit}"
        assert reasons(text) == [("outside", "rate")]
    mean = 'The size equals the mean of input length over "W" requests.\n'
    text = f"{OTHER}{mean}Under V, the size must be at most 5 tokens."
    assert reasons(text) == [("outside", "size")]


def test_a_mean_in_a_block_for_one_class_is_about_that_class():
    text = 'Contract "C":\n  Applies to "A" in "W".\n'
    text += "  The size equals the mean of input length over requests.\n"
    assert outcome(f"{text}  The size must be at most 5 tokens.") == "Fail"
    assert outcome(f"{text}  The size must be at most 10 tokens.") == "Pass"


@pytest.mark.parametrize("target", ['"C" in "U"', '"C" in "N"'])
def test_a_class_belongs_to_the_nearest_workload(target):
    text = """Workload "U":
  Arrival rate is 5 requests/second.
  Workload "N":
    Arrival rate is 7 requests/second.
    Request class "C":
      Input length is 9 tokens.
  The rate equals arrival rate.
"""
    limit = "he rate must be at most 6 requests/second."
    assert reasons(f"{text}  Under C, t{limit}") == [("under", "rate")]
    block = f'Contract "K":\n  Applies to {target}.\n  T{limit}'
    assert reasons(text + block) == [("under", "rate")]


REPEAT = """  Flow "F" for each request R:
    Repeat until the stopping condition of R:
      """


def test_a_repeat_block_keeps_the_scope_around_it():
    text = f'Contract "X":\n  Applies to "A" in "W".\n{REPEAT}The size equals input length.\n'
    assert reasons(f"{text}Under B, the size must be at most 5 tokens.") == [("under", "size")]


def test_a_repeat_block_keeps_the_condition_around_it():
    world = WORLD.replace("  Sustained payload budget is 40 GiB/second.\n", "  Type is Network.\n")
    text = f'Scenario "Z":\n{REPEAT}Sustained payload budget of "Fabric" is 9 GiB/second.\n'
    text += 'The load of "Fabric" equals 5 GiB/second.\n'
    text += 'Under W, the load of "Fabric" must not exceed its sustained payload budget.'
    assert reasons(text, world) == [("condition", "sustained payload budget")]


def test_a_scoped_block_in_a_pool_is_in_a_part_of_the_system():
    text = 'Pool "K":\n  Contract "X":\n    Applies to "W".\n'
    text += "    The rate equals admitted request rate.\n"
    text += "    The rate must be at most 5 requests/second."
    assert reasons(text) == [("measure", "admitted request rate")]


def test_the_arrival_rate_of_a_workload_does_not_decide_for_one_class():
    assert reasons(f"{RATE.replace('Under W', 'Under A')} be at most 80 requests/second.") == [
        ("whole", "rate")
    ]

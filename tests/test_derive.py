"""Values of definitions: SPEC.md section 8, issue #79."""

import json
from fractions import Fraction
from pathlib import Path

import pytest

from vse.compile import compile_text
from vse.derive import Gap, Missing, derive
from vse.units import PERCENT, Quantity, base_unit

ROOT = Path(__file__).parent.parent
GOLDEN = {
    v["id"]: v
    for v in json.loads((ROOT / "conformance" / "golden.json").read_text(encoding="utf-8"))[
        "values"
    ]
}
IMPORTS = "".join(f'Import "{m}" version "0.4".\n' for m in ("performance", "systems", "inference"))
WORLD = (
    IMPORTS
    + """Model "M":
  Parameter count is 70,000,000,000.
  Layer count is 80.
  Key-value head count is 8.
  Head dimension is 128.
Hardware "H":
  GPU memory capacity is 80 GB.
Pool "P":
  Tensor parallelism is 4.
Resource "Fabric":
  Sustained payload budget is 40 GiB/second.
Workload "Mix":
  Arrival rate is 20 requests/second.
  Request class "Interactive":
    Probability is 75 percent.
    Input length is 2,048 tokens.
    Output length is 256 tokens.
  Request class "LongContext":
    Probability is 25 percent.
    Input length is 10,240 tokens.
    Output length is 1,024 tokens.
"""
)


def compiled(text, path=None):
    result = compile_text(text, path)
    assert result.ok, result.diagnostics
    return result


def evaluated(result):
    found = derive(result.model, result.document.vocabulary)
    return {ident: derived.value for ident, derived in found.items()}


def value(expression, before=""):
    result = compiled(f"{WORLD}{before}The x share equals {expression}.")
    return list(evaluated(result).values())[-1]


# Golden rows that need only units and stated values ------------------------------------------

KV = 'The kv size equals 2 multiplied by layer count of "M" multiplied by key-value head count of '
KV += '"M" multiplied by head dimension of "M" multiplied by 2 bytes/token.\n'
PAYLOADS = KV + 'The short payload equals input length of "Interactive" multiplied by kv size.\n'
PAYLOADS += 'The long payload equals input length of "LongContext" multiplied by kv size.\n'
PAYLOADS += 'The mean payload equals (probability of "Interactive" multiplied by short payload) '
PAYLOADS += 'plus (probability of "LongContext" multiplied by long payload).\n'


def mix(attribute):
    parts = (f'(probability of "{c}" multiplied by {attribute} of "{c}")' for c in CLASSES)
    return " plus ".join(parts)


CLASSES = ("Interactive", "LongContext")
DOUBLE_LONG = "(15 requests/second multiplied by (short payload divided by 1 request)) plus "
DOUBLE_LONG += "(10 requests/second multiplied by (long payload divided by 1 request))"
# Rows whose unit in the table is less exact than the one that the compiler gives.
OTHER_UNIT = {
    "kv-kib-per-token-per-gpu": "tensor parallelism is a plain number, so GPU is not in the unit",
    "mean-input": "the table does not say which tokens",
    "mean-input-isolation": "the table does not say which tokens",
    "mean-output": "the table does not say which tokens",
    "offered-output-rate": "the table does not say which tokens",
}
ROWS = {
    "kv-bytes-per-token": (KV, "kv size", "bytes per token"),
    "kv-kib-per-token": (KV, "kv size", "KiB per token"),
    "kv-kib-per-token-per-gpu": (KV, 'kv size divided by tensor parallelism of "P"', "KiB/token"),
    "weights-gb": ("", 'parameter count of "M" multiplied by 2 bytes', "GB"),
    "weights-gib": ("", 'parameter count of "M" multiplied by 2 bytes', "GiB"),
    "gpu-memory-gib": ("", 'GPU memory capacity of "H"', "GiB"),
    "mean-input": ("", mix("input length"), "prompt tokens"),
    "mean-output": ("", mix("output length"), "output tokens"),
    "payload-interactive": (PAYLOADS, "short payload", "GiB"),
    "payload-longcontext": (PAYLOADS, "long payload", "GiB"),
    "payload-mean": (PAYLOADS, "mean payload", "GiB"),
    "demand-reference": (
        PAYLOADS,
        'arrival rate of "Mix" multiplied by (mean payload divided by 1 request)',
        "GiB/second",
    ),
    "demand-double-long": (PAYLOADS, DOUBLE_LONG, "GiB/second"),
    "offered-output-rate": (
        "",
        f'arrival rate of "Mix" multiplied by (({mix("output length")}) divided by 1 request)',
        "output tokens/second",
    ),
    "weight-shard-gib": (
        "",
        '(parameter count of "M" multiplied by 2 bytes) divided by tensor parallelism of "P"',
        "GiB",
    ),
    "demand-scale-up": (
        PAYLOADS,
        "40 requests/second multiplied by (mean payload divided by 1 request)",
        "GiB/second",
    ),
    "mean-input-isolation": (
        "",
        '(60 percent multiplied by input length of "Interactive") plus '
        '(40 percent multiplied by input length of "LongContext")',
        "prompt tokens",
    ),
    "demand-isolation-99": (PAYLOADS, f"99 percent multiplied by ({DOUBLE_LONG})", "GiB/second"),
    "tpot-trace": (
        "",
        "(390 milliseconds minus 300 milliseconds) divided by (4 minus 1)",
        "milliseconds",
    ),
    "gateway-limit": ("", "4 multiplied by 35 requests/second", "requests/second"),
    "ceiling": (
        PAYLOADS,
        'sustained payload budget of "Fabric" divided by (mean payload divided by 1 request)',
        "requests/second",
    ),
}


@pytest.mark.parametrize("ident", ROWS)
def test_golden_rows(ident):
    before, expression, unit = ROWS[ident]
    result = compiled(f"{WORLD}{before}The x share equals {expression}.")
    found = list(evaluated(result).values())[-1]
    assert isinstance(found, Quantity), found
    words = tuple(unit.replace("/", " / ").split())
    target, used = result.document.vocabulary.registry.parse(words)
    assert used == len(words)
    row = GOLDEN[ident]
    assert (unit.replace(" per ", "/") == row["unit"]) != (ident in OTHER_UNIT)
    got = found.to(target).value
    if "round" in row:
        assert round(float(got), row["round"]) == row["expected"]
    else:
        assert got == Fraction(str(row["expected"]))


# Expressions -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("9 minus 3 minus 2", "4"),
        ("9 minus (3 minus 2)", "8"),
        ("12 divided by 3 divided by 2", "2"),
        ("1 divided by 3", "1/3"),
        ("0.1 plus 0.2", "0.3"),
        ("2 minutes plus 5 seconds", "125 seconds"),
        ("1 KiB minus 1 KB", "24 bytes"),
        ("50 percent multiplied by 8 seconds", "4 seconds"),
        ("50 percent plus 20 percent", "70 percent"),
        ("50 percent multiplied by 50 percent", "0.25"),
        ("3 tokens plus 2 prompt tokens", "5 prompt tokens"),
        ("5 prompt tokens minus 2 tokens", "3 prompt tokens"),
        ("3 prompt tokens multiplied by 2 bytes/token", "6 bytes"),
    ],
)
def test_values_are_exact(expression, expected):
    assert str(value(expression)) == expected


UNITS = [expression for before, expression, _ in ROWS.values() if before != KV]
UNITS += ["5 percent", "z share plus 5 percent", "3 tokens plus 2 prompt tokens"]


@pytest.mark.parametrize("expression", UNITS)
def test_a_value_has_the_unit_that_the_compiler_inferred(expression):
    text = f"The z share equals 20 percent.\n{PAYLOADS}The x share equals {expression}."
    result = compiled(f"{WORLD}{text}")
    values = evaluated(result).values()
    for found, definition in zip(values, result.model.definitions, strict=True):
        if definition.unit is PERCENT:
            assert found.unit is PERCENT
        else:
            assert base_unit(found.unit.dimension) == definition.unit


def test_definitions_use_each_other_in_any_order():
    text = (
        "The first share equals second share plus 1.\nThe second share equals third share plus 1.\n"
    )
    result = compiled(f"{IMPORTS}{text}The third share equals 5.")
    assert [str(v) for v in evaluated(result).values()] == ["7", "6", "5"]


# What has no value -------------------------------------------------------------------------


def test_every_missing_input_is_named():
    found = value("TTFT plus ITL plus TTFT")
    assert found == Gap((Missing("measure", "TTFT"), Missing("measure", "ITL")))
    assert "is a measure" in str(found.missing[0])


def test_an_attribute_that_nothing_states():
    found = value('layer count of "N"', 'Model "N":\n  Head dimension is 128.\n')
    assert found == Gap((Missing("attribute", "layer count", 'model "N"'),))
    assert str(found.missing[0]) == "nothing states 'layer count' of model \"N\""


def test_an_attribute_without_an_owner_is_that_of_the_only_entity_that_can_have_it():
    assert value("layer count") == Quantity(80)
    second = 'Model "N":\n  Head dimension is 128.\n'
    assert value("layer count", second) == Gap((Missing("owner", "layer count"),))
    assert value("runtime reserve per GPU") == Gap((Missing("owner", "runtime reserve per GPU"),))


def test_a_total_needs_its_population():
    found = value("the mean of TTFT over successful Interactive requests")
    assert [m.kind for m in found.missing] == ["population", "measure"]
    assert found.missing[0].owner == 'workload "Mix"/request class "Interactive"'


def test_a_gap_passes_to_what_depends_on_it():
    text = "The first share equals TTFT.\nThe second share equals first share plus ITL.\n"
    found = list(evaluated(compiled(f"{WORLD}{text}")).values())
    assert [m.name for m in found[1].missing] == ["TTFT", "ITL"]


def test_a_division_by_zero_is_undefined():
    assert value("5 divided by (3 minus 3)").undefined == ("a division by zero",)
    found = value("TTFT divided by 0")
    assert found.undefined and found.missing
    assert value("0 divided by 5") == Quantity(0)


def test_a_number_cannot_grow_without_end():
    text = "The s0 share equals 3.\n" + "".join(
        f"The s{n + 1} share equals s{n} share multiplied by s{n} share.\n" for n in range(60)
    )
    found = list(evaluated(compiled(IMPORTS + text)).values())
    assert found[3] == Quantity(3**8)
    assert found[-1].undefined == ("a number that is too long to compute",)
    assert all(len(str(v)) > 0 for v in found if isinstance(v, Quantity))  # each can be shown


def test_missing_inputs_of_two_owners_have_two_texts():
    text = 'Resource "Other":\n  Type is Network.\n'
    found = value('goodput of "Fabric" plus goodput of "Other"', text)
    assert len({str(m) for m in found.missing}) == 2


@pytest.mark.parametrize(
    ("block", "holds"),
    [
        ('Invariant "I":\n  ', True),
        ('Invariant "I":\n  Applies to "Mix".\n  ', False),
        ('Scenario "S":\n  ', False),
        ('Regression "R":\n  ', False),
    ],
)
def test_a_value_under_a_condition_is_not_used_outside_it(block, holds):
    text = 'Model "N":\n  Head dimension is 128.\n' + block + 'Layer count of "N" is 7.\n'
    found = value('layer count of "N"', text)
    expected = Gap((Missing("condition", "layer count", 'model "N"'),))
    assert found == (Quantity(7) if holds else expected)


def test_one_term_of_two_owners():
    text = 'The kv share of "M" equals 5.\nThe kv share of "Fabric" equals 6.\n'
    assert value('kv share of "M" minus kv share of "Fabric"', text) == Quantity(-1)


def test_a_long_chain_of_definitions():
    text = "".join(f"The s{n} share equals s{n + 1} share plus 1.\n" for n in range(1500))
    found = evaluated(compiled(f"{IMPORTS}{text}The s1500 share equals 0."))
    assert next(iter(found.values())) == Quantity(1500)


# Files -------------------------------------------------------------------------------------


def test_a_profile_uses_the_values_of_its_specification(tmp_path):
    spec = f'System "S".\n{WORLD}The first share equals input length of "Interactive".\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = 'Profile "P" for "S".\nThe second share equals first share plus '
    text += 'input length of "LongContext".'
    found = evaluated(compiled(text, tmp_path / "x.eval.vse"))
    assert {k: str(v) for k, v in found.items()} == {
        "specification/S6.1": "2,048 prompt tokens",
        "S6.1": "12,288 prompt tokens",
    }


def test_a_missing_input_has_one_name_in_a_profile(tmp_path):
    total = 'goodput of "Fabric" plus the mean of goodput over Interactive requests'
    spec = f'System "S".\n{WORLD}The first share equals {total}.\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = f'Profile "P" for "S".\nThe second share equals first share plus {total}.'
    found = list(evaluated(compiled(text, tmp_path / "x.eval.vse")).values())
    assert found[0] == found[1]
    assert found[1].missing[0].owner == 'specification/resource "Fabric"'


# Request classes: issue #81 -------------------------------------------------------------------

ALL_ADMITTED = "Every offered request is admitted."
SAME_MIX = "Admission does not change the shares of the request classes."


def golden(ident):
    return Fraction(str(GOLDEN[ident]["expected"]))


def test_the_payload_and_the_demand_of_the_example():
    path = ROOT / "examples" / "inference-platform.vse"
    text = path.read_text(encoding="utf-8")
    text += "\nThe mean input equals the mean of input length over offered requests.\n"
    text += "The mean payload equals the mean of the payload per request over admitted requests.\n"
    result = compiled(text, path)
    found = derive(result.model, result.document.vocabulary).values()
    payload, demand, tokens, mean = found
    assert {i.split('"')[-2]: q.base / 2**30 for i, q in payload.value.values} == {
        "Interactive": golden("payload-interactive"),
        "LongContext": golden("payload-longcontext"),
    }
    assert payload.assumptions == ()
    assert tokens.value.value == golden("mean-input") and tokens.assumptions == ()
    assert mean.value.base / 2**30 == golden("payload-mean") == Fraction(5, 4)
    assert mean.assumptions == (SAME_MIX,)
    assert demand.value.base / 2**30 == golden("demand-reference") == 25
    assert demand.assumptions == (ALL_ADMITTED, SAME_MIX)


def mean(what="input length", over="requests", before=""):
    return value(f"the mean of {what} over {over}", before)


@pytest.mark.parametrize(
    ("over", "expected"),
    [
        ("requests", 4096),
        ("offered requests", 4096),
        ("admitted requests", 4096),
        ("Interactive requests", 2048),
        ("admitted LongContext requests", 10240),
        ("Mix requests", 4096),
    ],
)
def test_a_mean_over_a_known_population(over, expected):
    assert mean(over=over).value == expected


@pytest.mark.parametrize("over", ["completed requests", "successful requests", "workers"])
def test_a_mean_over_another_population_is_not_known(over):
    assert [m.kind for m in mean(over=over).missing] == ["population"]


def test_a_sum_over_requests_needs_their_number():
    found = value("the sum of input length over requests")
    assert [m.kind for m in found.missing] == ["population"]


def test_only_a_mean_over_several_classes_uses_their_shares():
    text = "The x share equals the mean of input length over admitted Interactive requests."
    result = compiled(WORLD + text)
    [found] = derive(result.model, result.document.vocabulary).values()
    assert found.assumptions == ()


def test_values_of_classes_are_combined_class_by_class():
    found = value("input length divided by output length")
    assert [str(q) for _, q in found.values] == [
        "8 prompt tokens/output token",
        "10 prompt tokens/output token",
    ]
    assert mean("(input length divided by output length)").value == Fraction(17, 2)
    assert mean("layer count").value == 80  # the same for every request


def test_one_class_without_a_value():
    text = 'Workload "Other":\n  Arrival rate is 1 request/second.\n'
    text += '  Request class "A":\n    Probability is 50 percent.\n    Input length is 5 tokens.\n'
    text += '  Request class "B":\n    Probability is 50 percent.\n'
    found = mean(over="Other requests", before=text)
    assert [(m.kind, m.owner) for m in found.missing] == [
        ("attribute", 'workload "Other"/request class "B"')
    ]


def test_classes_without_probabilities():
    world = WORLD.replace("    Probability is 75 percent.\n", "")
    world = world.replace("    Probability is 25 percent.\n", "")
    result = compiled(f"{world}The x share equals the mean of input length over requests.")
    [found] = evaluated(result).values()
    assert [(m.kind, m.name) for m in found.missing] == [("attribute", "probability")] * 2


SECOND = """Workload "Other":
  Arrival rate is 3 requests/second.
  Request class "Short":
    Probability is 100 percent.
    Input length is 5 tokens.
"""


def test_a_scope_says_which_workload_is_meant():
    assert value("arrival rate", SECOND) == Gap((Missing("owner", "arrival rate"),))
    assert value("input length", SECOND) == Gap((Missing("owner", "input length"),))
    text = f'{WORLD}{SECOND}Contract "C":\n  Applies to "Other".\n'
    text += "  The aa share equals arrival rate.\n"
    text += "  The bb share equals the mean of input length over requests.\n"
    text += 'Contract "D":\n  Applies to "Interactive" in "Mix".\n'
    text += "  The cc share equals the mean of input length over requests.\n"
    assert [str(v) for v in evaluated(compiled(text)).values()] == [
        "3 requests/second",
        "5 prompt tokens",
        "2,048 prompt tokens",
    ]


def test_values_of_two_workloads_are_not_combined():
    text = SECOND + "  The aa share equals input length.\n"
    text += 'Contract "C":\n  Applies to "Mix".\n  The bb share equals input length.\n'
    assert value("aa share plus bb share", text).undefined
    found = mean("aa share", "Mix requests", text)
    assert [(m.kind, m.owner.split('"')[-2]) for m in found.missing] == [
        ("class", "Interactive"),
        ("class", "LongContext"),
    ]


def test_a_measure_has_a_value_only_by_an_assumption():
    result = compiled(f'{WORLD}The x share equals admitted request rate of "Mix".')
    [found] = derive(result.model, result.document.vocabulary).values()
    assert str(found.value) == "20 requests/second" and found.assumptions == (ALL_ADMITTED,)
    other = value('admitted request rate of "P"')
    assert other == Gap((Missing("measure", "admitted request rate", 'pool "P"'),))
    assert [m.kind for m in value("goodput").missing] == ["measure"]


def test_assumptions_pass_to_the_definitions_that_use_a_value():
    text = (
        "The aa share equals admitted request rate.\nThe bb share equals aa share plus aa share.\n"
    )
    text += "The cc share equals aa share plus goodput.\n"
    result = compiled(WORLD + text)
    found = list(derive(result.model, result.document.vocabulary).values())
    assert [f.assumptions for f in found] == [(ALL_ADMITTED,), (ALL_ADMITTED,), ()]


# Formulas of vocabulary attributes: issue #80 ------------------------------------------------

KV_BYTES = "logical KV-cache bytes per token"


def test_the_kv_bytes_of_the_example():
    path = ROOT / "examples" / "inference-platform.vse"
    text = path.read_text(encoding="utf-8") + f"\nThe x share equals {KV_BYTES}.\n"
    result = compiled(text, path)
    found = list(evaluated(result).values())[-1]
    assert found.unit.symbol == "bytes/token"
    assert found.value == GOLDEN["kv-bytes-per-token"]["expected"]
    unit, _ = result.document.vocabulary.registry.parse(("KiB", "/", "token"))
    assert found.to(unit).value == GOLDEN["kv-kib-per-token"]["expected"] == 320


MODEL = 'Model "N":\n  Layer count is 2.\n  Key-value head count is 3.\n'


def test_a_formula_names_what_it_misses():
    found = value(f'{KV_BYTES} of "N"', MODEL)
    assert [(m.kind, m.name, m.owner) for m in found.missing] == [
        ("attribute", "head dimension", 'model "N"'),
        ("attribute", "KV-cache precision", 'model "N"'),
    ]


@pytest.mark.parametrize(("precision", "size"), [("BF16", 2), ("FP32", 4), ("INT8", 1)])
def test_a_symbol_stands_for_its_quantity(precision, size):
    text = f"{MODEL}  Head dimension is 5.\n  KV-cache precision is {precision}.\n"
    assert value(f'{KV_BYTES} of "N"', text).value == 2 * 2 * 3 * 5 * size


@pytest.mark.parametrize(
    ("stated", "agrees"), [("120 bytes/token", True), ("121 bytes/token", False)]
)
def test_a_stated_value_agrees_with_its_formula(stated, agrees):
    text = f"{MODEL}  Head dimension is 5.\n  KV-cache precision is BF16.\n"
    result = compile_text(f"{IMPORTS}{text}  Logical KV-cache bytes per token is {stated}.\n")
    if agrees:
        assert result.ok
        return
    [found] = result.diagnostics
    assert found.cls == "Conflict" and found.span.line == 9
    assert "121 bytes/token here, but its formula gives 120 bytes/token" in found.message


def test_a_stated_value_is_used_when_the_formula_has_no_value():
    text = f"{MODEL}  Logical KV-cache bytes per token is 7 bytes/token.\n"
    assert value(f'{KV_BYTES} of "N"', text).value == 7


def test_a_value_under_a_condition_is_not_compared_with_the_formula():
    text = f"{MODEL}  Head dimension is 5.\n  KV-cache precision is BF16.\n"
    text += 'Scenario "S":\n  Logical KV-cache bytes per token of "N" is 7 bytes/token.\n'
    assert compile_text(IMPORTS + text).ok


def test_a_profile_does_not_change_the_values_of_its_specification(tmp_path):
    spec = f'System "S".\n{IMPORTS}The x share equals warmup duration.\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = 'Profile "P" for "S".\nMeasurement "Q":\n  Warmup duration is 60 seconds.\n'
    text += "The y share equals warmup duration.\n"
    result = compile_text(text, tmp_path / "x.eval.vse")
    assert result.ok, result.diagnostics
    above, own = evaluated(result).values()
    assert above == Gap((Missing("owner", "warmup duration"),))
    assert str(own) in ("60 seconds", "1 minute")


LONGER = (
    SECOND.replace("100 percent", "60 percent")
    + """  Request class "Long":
    Probability is 40 percent.
    Input length is 10 tokens.
"""
)


@pytest.mark.parametrize(
    ("over", "expected"),
    [("Mix requests", 4096), ("admitted Other requests", 7), ("Interactive requests", 2048)],
)
@pytest.mark.parametrize("scope", ["", '"Mix"', '"Other"', '"Interactive" in "Mix"'])
def test_a_named_population_decides_the_workload_of_its_mean(scope, over, expected):
    text = f"{WORLD}{LONGER}"
    text += f'Contract "C":\n  Applies to {scope}.\n  ' if scope else ""
    result = compiled(f"{text}The aa share equals the mean of input length over {over}.")
    [found] = evaluated(result).values()
    assert found.value == expected


def test_a_measure_of_a_named_workload():
    assert str(value('admitted request rate of "Other"', LONGER)) == "3 requests/second"
    assert str(value('admitted request rate of "Mix"', LONGER)) == "20 requests/second"


@pytest.mark.parametrize(
    ("inside", "scope", "length", "rate"),
    [
        ("Mix", '"Interactive" in "Mix"', 2048, 20),
        ("Other", '"Mix"', 4096, 20),
        ("Other", '"Interactive" in "Mix"', 2048, 20),
        ("Mix", None, 4096, 20),
        ("Other", None, 7, 3),
    ],
)
def test_the_nearest_scope_decides(inside, scope, length, rate):
    block = '  Contract "In":\n' + (f"    Applies to {scope}.\n" if scope else "")
    block += "    The aa share equals the mean of input length over requests.\n"
    block += "    The bb share equals arrival rate.\n"
    text = WORLD + LONGER + block
    if inside == "Mix":
        text = WORLD + block + LONGER
    assert [v.value for v in evaluated(compiled(text)).values()] == [length, rate]


@pytest.mark.parametrize(
    "block",
    [
        'Contract "C":\n  Applies to "Interactive" in "Mix".\n',
        'Pool "Q":\n',
        'Resource "R":\n',
        'Pool "Q":\n  Contract "C":\n  ',
    ],
)
def test_the_rate_of_a_workload_is_not_that_of_a_class_or_a_part(block):
    result = compiled(f"{WORLD}{block}  The aa share equals admitted request rate.")
    [found] = evaluated(result).values()
    assert [m.kind for m in found.missing] == ["measure"]


def test_a_class_without_a_workload_has_its_own_values():
    text = f'{WORLD}Request class "Solo":\n  Input length is 7 tokens.\n'
    text += "  The aa share equals input length.\n"
    text += "  The bb share equals the mean of input length over requests.\n"
    length, average = evaluated(compiled(text)).values()
    assert [(i, q.value) for i, q in length.values] == [('request class "Solo"', 7)]
    assert average.value == 7


def test_an_attribute_that_the_workload_states_for_its_requests():
    world = f"{WORLD}  Request deadline is 120 seconds.\n"
    result = compiled(f"{world}The aa share equals request deadline.")
    [found] = evaluated(result).values()
    assert found.base == 120

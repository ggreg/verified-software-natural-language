"""Quantities and units: one group of tests per rule of SPEC.md section 7."""

import json
from fractions import Fraction
from pathlib import Path

import pytest

from vse.units import (
    NUMBER_WORDS,
    PERCENT,
    Quantity,
    Registry,
    UndefinedError,
    UnitError,
    format_number,
    parse_number,
    quantity,
    relative_change,
    standard_registry,
)

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = {
    v["id"]: v
    for v in json.loads((ROOT / "conformance/golden.json").read_text(encoding="utf-8"))["values"]
}
R = standard_registry()


def q(text: str) -> Quantity:
    number, *unit = text.replace("/", " / ").split()
    return quantity(R, number, unit)


# ---- Number tokens (SPEC.md 4.1) ------------------------------------------------------


def test_separators_and_decimals():
    assert parse_number("50,000").value == parse_number("50_000").value == 50000
    assert parse_number("70_000_000_000").value == 70 * 10**9
    assert parse_number("0.625").value == Fraction(5, 8)


def test_percent_sign_and_word_are_the_same():
    assert parse_number("99%") == q("99 percent")
    assert q("99 percent").unit is PERCENT
    with pytest.raises(UnitError):
        quantity(R, "99%", ["seconds"])


def test_number_words_zero_to_twelve():
    assert NUMBER_WORDS["zero"] == 0 and NUMBER_WORDS["twelve"] == 12 and len(NUMBER_WORDS) == 13


# ---- Bytes and time -------------------------------------------------------------------


def test_decimal_and_binary_bytes_are_core_definitions():
    assert q("1 GB").base == 10**9
    assert q("1 GiB").base == 2**30
    assert q("1 KiB").base == 2**10
    assert q("1 GB").compare(q("1 GiB")) == -1
    with pytest.raises(UnitError):
        Registry().add_count("GB", "GBs")  # a specification cannot redefine them


def test_time_units():
    assert q("500 milliseconds").to(R.lookup("seconds")).value == Fraction(1, 2)
    assert q("2 hours").compare(q("120 minutes")) == 0


def test_rates_with_slash_and_per_are_the_same_unit():
    assert q("20 requests/second").compare(q("20 requests per second")) == 0
    assert q("1 request/second").compare(q("60 requests/minute")) == 0
    assert R.lookup("KiB/token/GPU").dimension == R.lookup("KiB per token per GPU").dimension


# ---- Conversion and dimension errors ---------------------------------------------------


def test_compatible_units_are_converted_before_comparison():
    assert q("140 GB").compare(q("130 GiB")) == 1
    assert (q("1 GiB") + q("1024 MiB")).value == 2


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("5 seconds", "5 requests/second"),  # the wrong-unit case of conformance/reject.json
        ("20 requests/second", "20 tokens/second"),  # counts are typed
        ("4 GPUs", "4 workers"),
        ("5 percent", "5 percentage points"),  # distinct
        ("80", "80 GB"),
    ],
)
def test_incompatible_dimensions_are_a_type_error(left, right):
    with pytest.raises(UnitError):
        q(left).compare(q(right))
    with pytest.raises(UnitError):
        q(left) + q(right)
    with pytest.raises(UnitError):
        q(left).to(q(right).unit)


def test_requests_become_tokens_only_through_a_named_mean():
    mean_output = q("448 output tokens/request")
    rate = q("20 requests/second") * mean_output
    assert rate.to(R.lookup("output tokens/second")).value == 8960
    with pytest.raises(UnitError):
        rate.to(R.lookup("requests/second"))


def test_unknown_unit_is_an_error_and_parse_reports_what_it_used():
    with pytest.raises(UnitError):
        q("5 furlongs")
    assert R.parse(["GiB", "/", "second", "of", "budget"])[1] == 3
    assert R.parse(["workers", "per", "pool"])[1] == 1  # "pool" is not a unit here
    assert R.parse(["budget"]) is None


# ---- General and specific counts ------------------------------------------------------


def test_a_general_count_is_accepted_where_a_specific_one_is_expected():
    prompt = R.lookup("prompt tokens")
    assert R.narrow(q("2048 tokens"), prompt) == Quantity(Fraction(2048), prompt)
    rate = R.narrow(q("8960 tokens/second"), R.lookup("output tokens/second"))
    assert rate.value == 8960


def test_a_specific_count_never_becomes_another_or_the_general_one():
    with pytest.raises(UnitError):
        R.narrow(q("2048 output tokens"), R.lookup("prompt tokens"))
    with pytest.raises(UnitError):
        R.narrow(q("2048 prompt tokens"), R.lookup("tokens"))
    with pytest.raises(UnitError):
        R.narrow(q("2048 requests"), R.lookup("prompt tokens"))
    with pytest.raises(UnitError):
        q("5 prompt tokens").compare(q("5 output tokens"))


def test_a_specific_count_cancels_against_its_general_count():
    assert (q("100 output tokens") / q("5 tokens")).compare(q("20")) == 0
    rate = q("8960 output tokens") / q("2 seconds")
    assert rate.unit.dimension == R.lookup("output tokens/second").dimension
    with pytest.raises(UnitError):  # two different specific counts do not cancel
        (q("100 output tokens") / q("5 prompt tokens")).compare(q("20"))


def test_narrowing_matches_base_by_base():
    ratio = R.lookup("output tokens/prompt token")
    for text in ("5", "5 percent", "5 tokens"):
        with pytest.raises(UnitError):
            R.narrow(q(text), ratio)
    with pytest.raises(UnitError):
        R.narrow(q("5 tokens") * q("2 tokens"), R.lookup("output tokens").per(R.lookup("second")))
    assert R.narrow(q("500 milliseconds"), R.lookup("seconds")).value == Fraction(1, 2)


def test_kinds_of_kinds():
    registry = standard_registry()
    cached = registry.add_count("cached prompt token", "cached prompt tokens", "prompt tokens")
    for text in ("5 tokens", "5 prompt tokens"):
        number, *unit = text.split()
        assert registry.narrow(quantity(registry, number, unit), cached).value == 5
    with pytest.raises(UnitError):
        registry.narrow(quantity(registry, "5", ["output", "tokens"]), cached)


@pytest.mark.parametrize("general", ["GiB", "hours", "percentage points", "percent", "furlongs"])
def test_only_a_count_can_be_generalized(general):
    registry = standard_registry()
    with pytest.raises(UnitError):
        registry.add_count("blob", "blobs", kind_of=general)
    assert registry.parse(["blobs"]) is None  # a failed declaration leaves nothing behind


def test_a_failed_declaration_changes_nothing():
    registry = standard_registry()
    with pytest.raises(UnitError):
        registry.add_count("datum", "bytes", kind_of="tokens")
    assert registry.parse(["datum"]) is None
    registry.add_count("datum", "data", kind_of="tokens")  # the name is still free


def test_percent_is_not_part_of_a_rate():
    assert R.parse(["percent", "/", "second"])[1] == 1
    assert R.parse(["requests", "per", "percent"])[1] == 1
    with pytest.raises(UnitError):
        R.lookup("percent/second")


def test_floating_point_is_refused():
    with pytest.raises(TypeError):
        Quantity(0.1)
    with pytest.raises(TypeError):
        q("5 seconds") * 0.1
    with pytest.raises(TypeError):
        q("5 seconds") / 0.5
    with pytest.raises(UnitError):
        q("5 seconds") + 5


def test_unit_equality_ignores_the_text():
    assert (q("5 GiB") * q("2")).unit != R.lookup("GiB")  # bytes, a different factor
    assert (q("5 bytes") * q("2")).unit == R.lookup("bytes")
    assert q("1 GiB") != q("1024 MiB") and q("1 GiB").compare(q("1024 MiB")) == 0
    with pytest.raises(UnitError):
        R.lookup("GiB").per(R.lookup("requests/second"))  # only a unit-term follows "/"


# ---- Percent, relative change, logical and physical -----------------------------------


def test_percent_of_a_value():
    assert (q("20 requests/second") * q("70 percent")).to(R.lookup("requests/second")).value == 14


def test_relative_change_and_zero_reference():
    assert relative_change(q("440 milliseconds"), q("400 milliseconds")) == q("10 percent")
    assert relative_change(q("21 requests/second"), q("20 requests/second")).value == 5
    with pytest.raises(UndefinedError):
        relative_change(q("5 seconds"), q("0 seconds"))
    with pytest.raises(UndefinedError):
        q("5 seconds") / q("0 seconds")


def test_logical_and_physical_quantities_do_not_mix():
    logical = Quantity(Fraction(10), R.lookup("GiB"), "logical")
    physical = Quantity(Fraction(32), R.lookup("GB"), "physical")
    for operation in (logical.compare, logical.__add__, logical.__mul__):
        with pytest.raises(UnitError):
            operation(physical)
    half = Quantity(Fraction(5), R.lookup("GiB"), "logical") / logical
    assert half.nature is None and half.compare(q("50 percent")) == 0
    assert (logical * 2).nature == "logical"
    assert (logical * q("20 requests/second")).nature == "logical"


# ---- Exact arithmetic and the golden table --------------------------------------------


def test_values_are_exact():
    third = q("1 second") / 3
    assert third.value == Fraction(1, 3) and (third * 3).compare(q("1 second")) == 0
    assert (q("0.1 seconds") + q("0.2 seconds")).compare(q("0.3 seconds")) == 0


def test_golden_unit_conversions():
    gb = q("140 GB")
    assert gb.value == GOLDEN["weights-gb"]["expected"]
    gib = gb.to(R.lookup("GiB"))
    assert gib.value == Fraction(140 * 10**9, 2**30)
    # The table gives these two to two decimals. Round the exact value, not a float.
    assert round(gib.value, 2) == Fraction(str(GOLDEN["weights-gib"]["expected"]))
    shard = (gb / 4).to(R.lookup("GiB")).value
    assert round(shard, 2) == Fraction(str(GOLDEN["weight-shard-gib"]["expected"]))
    per_token = q(f"{GOLDEN['kv-bytes-per-token']['expected']} bytes/token")
    assert per_token.to(R.lookup("KiB/token")).value == GOLDEN["kv-kib-per-token"]["expected"]
    per_gpu = (per_token / q("4 GPUs")).to(R.lookup("KiB/token/GPU"))
    assert per_gpu.value == GOLDEN["kv-kib-per-token-per-gpu"]["expected"]
    payload = (q("2048 tokens") * per_token).to(R.lookup("GiB"))
    assert payload.value == Fraction(str(GOLDEN["payload-interactive"]["expected"]))
    # The example multiplies an input token count, in prompt tokens, by bytes per token.
    prompt = (q("2048 prompt tokens") * per_token).to(R.lookup("GiB"))
    assert prompt.value == payload.value
    demand = q("20 requests/second") * q("1.25 GiB/request")
    assert demand.to(R.lookup("GiB/second")).value == GOLDEN["demand-reference"]["expected"]
    assert demand.compare(q("40 GiB/second")) == -1
    assert (q("32.5 requests/second") * q("1.25 GiB/request")).compare(q("40 GiB/second")) == 1


# ---- Text ------------------------------------------------------------------------------


def test_canonical_text():
    assert str(q("50_000 requests")) == "50,000 requests"
    assert str(q("1 request")) == "1 request"
    assert str(q("1 request/second")) == "1 request/second"
    assert str(q("99%")) == "99 percent"
    assert str(q("40.625 GiB/second")) == "40.625 GiB/second"
    assert str(q("20 requests/second") * q("1.25 GiB/request")) == "26,843,545,600 bytes/second"
    assert format_number(Fraction(1, 3)) == "1/3"
    assert format_number(Fraction(-5, 4)) == "-1.25"

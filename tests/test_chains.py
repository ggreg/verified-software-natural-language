"""Derivation chains and `vse derive`: SPEC.md section 8, issue #82."""

import json
from fractions import Fraction
from pathlib import Path

import pytest

from vse.chains import shown, to_text
from vse.cli import main
from vse.compile import compile_text
from vse.derive import derivation
from vse.units import Quantity, standard_registry

EXAMPLE = Path(__file__).parent.parent / "examples" / "inference-platform.vse"
IMPORTS = "".join(
    f'Import "{name}" version "0.4".\n' for name in ("performance", "systems", "inference")
)
R = standard_registry()


def text_of(text, path=None):
    result = compile_text(text, path)
    assert result.ok, result.diagnostics
    return to_text(derivation(result.model, result.document.vocabulary))


def printed(capsys, *args):
    status = main(["derive", *map(str, args)])
    out, err = capsys.readouterr()
    return status, out, err


def test_the_demand_of_the_example_leads_to_its_sentences(capsys):
    status, out, _ = printed(capsys, EXAMPLE)
    assert status == 0
    payload, demand = out.split("\n\n")
    value = "26,843,545,600 bytes/second (25 GiB/second)"
    assert demand.splitlines()[0] == f'sustained demand of resource "KVFabric" = {value}'
    assert "  assuming: Every offered request is admitted." in demand.splitlines()
    assert "Arrival rate is 20 requests" in demand and "defined on line 177" in demand
    for sentence in (
        "Layer count is 80",
        "KV-cache precision is BF16, and BF16 is 2 bytes",
        "Input length is 2,048 tokens",
        "Input length is 10,240 tokens",
    ):
        assert sentence in payload


def leaves(report, ident):
    """The sentences under a derived value, by following the IDs of the report."""
    nodes = {n["id"]: n for n in report["derived"] + report["inputs"]}
    pending, seen, out = [ident], set(), []
    while pending:
        node = nodes[pending.pop()]  # every ID that is named exists
        if node["id"] in seen:
            continue
        seen.add(node["id"])
        pending += node["inputs"]
        if node["source"] is not None:
            out.append(node["source"])
        else:
            assert node["formula"] and node["inputs"]
    return out


def test_the_json_of_the_example(capsys):
    status, out, _ = printed(capsys, "--json", EXAMPLE)
    assert status == 0
    report = json.loads(out)
    demand = report["derived"][1]
    quantity = demand["value"]["quantity"]
    assert Fraction(int(quantity["numerator"]), int(quantity["denominator"])) == 25 * 2**30
    assert len(demand["assumptions"]) == 2 and demand["missing"] == demand["undefined"] == []
    found = leaves(report, demand["id"])
    # The definition and that of the payload, the rate, and two probabilities and lengths.
    # The key-value bytes use four attributes of the model.
    assert len(found) == 2 + 1 + 2 + 2 + 4
    lines = EXAMPLE.read_text(encoding="utf-8").splitlines()
    for source in found:
        first = source["text"].split(" ")[0]
        assert lines[source["line"] - 1].strip().startswith(first)


def test_a_definition_without_a_value_says_why():
    out = text_of(f"{IMPORTS}The aa share equals 1 divided by 0.\nThe bb share equals goodput.")
    first, second = out.split("\n\n")
    assert first.splitlines()[0] == "aa share has no value: it contains a division by zero"
    assert "bb share has no value: 'goodput' is a measure" in second


def test_an_input_is_explained_once():
    text = f'{IMPORTS}Model "M":\n  Layer count is 2.\n'
    out = text_of(f"{text}The aa share equals layer count multiplied by layer count.")
    assert out.count("Layer count is 2") == 1


def test_a_line_of_the_specification_is_marked_in_a_profile(tmp_path):
    spec = f'System "S".\n{IMPORTS}Pool "P":\n  Tensor parallelism is 4.\n'
    spec += "The aa share equals tensor parallelism.\n"
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = 'Profile "Q" for "S".\nThe bb share equals aa share multiplied by 2.'
    first, second = text_of(text, tmp_path / "x.eval.vse").split("\n\n")
    assert "  line 7 of the specification: The aa share equals tensor parallelism" in first
    assert "    line 6 of the specification: Tensor parallelism is 4" in first
    assert second.splitlines()[:2] == [
        "bb share = 8",
        "  line 2: The bb share equals aa share multiplied by 2",
    ]
    assert "defined on line 7 of the specification" in second


@pytest.mark.parametrize(
    ("number", "unit", "expected"),
    [
        (2**30, "bytes", "1,073,741,824 bytes (1 GiB)"),
        (80 * 10**9, "bytes/second", "80,000,000,000 bytes/second (80 GB/second)"),
        (1000, "bytes", "1,000 bytes (1 KB)"),
        (999, "bytes", "999 bytes"),
        (1234567, "bytes", "1,234,567 bytes"),
        (0, "bytes", "0 bytes"),
        (-2048, "bytes", "-2,048 bytes (-2 KiB)"),
        (5000, "seconds", "5,000 seconds"),
        (2, "GiB", "2 GiB"),
    ],
)
def test_a_large_number_of_bytes_is_shown_in_two_units(number, unit, expected):
    assert shown(Quantity(number, R.lookup(unit))) == expected


def test_exit_status(tmp_path, capsys):
    path = tmp_path / "x.vse"
    path.write_text(f"{IMPORTS}The aa share equals goodput.\n", encoding="utf-8")
    assert printed(capsys, path)[0] == 0  # no value, which is no failure of the file
    path.write_text(IMPORTS, encoding="utf-8")
    assert printed(capsys, path)[:2] == (0, "no definitions\n")
    path.write_text("The aa share equals nothing.\n", encoding="utf-8")
    status, out, err = printed(capsys, path)
    assert status == 1 and out == "" and "NoParse" in err
    assert printed(capsys, tmp_path / "none.vse")[0] == 2

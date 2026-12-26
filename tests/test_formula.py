"""Formulas in module files: SPEC.md section 9, issue #80."""

import pytest

from vse import formula
from vse.compile import compile_text
from vse.derive import derive
from vse.modules import Cycle, InvalidModule, Vocabulary
from vse.units import PERCENT, base_unit, standard_registry

R = standard_registry()


def value(parsed):
    return formula.evaluate(parsed, lambda part: part, formula.combine)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2", "2"),
        ("2 + 3 * 4", "14"),
        ("(2 + 3) * 4", "20"),
        ("12 / 3 / 2", "2"),
        ("9 - 3 - 2", "4"),
        ("2*3 bytes", "6 bytes"),
        ("6 bytes / 2 seconds", "3 bytes/second"),
        ("0.5 * 4 GPUs", "2 GPUs"),
        ("((7))", "7"),
        ("6 bytes/second * 2 seconds", "12 bytes"),
        ("6 bytes per second", "6 bytes/second"),
        ("5 bytes-3 bytes", "2 bytes"),
    ],
)
def test_arithmetic(text, expected):
    assert str(value(formula.parse(text, R))) == expected


@pytest.mark.parametrize(
    "text",
    ["", "2 +", "* 2", "2 3", "(2", "2)", "{a} {b}", "2 parsecs", "bytes", "2 ^ 3", "{}", "-1"]
    + ["(" * 40 + "1" + ")" * 40, "1 / 0", "1 / (0.0)", "9" * 5000, "2 bytes /"],
)
def test_a_text_that_is_no_formula(text):
    with pytest.raises(formula.FormulaError):
        formula.parse(text, R)


def load(
    tmp_path, entries, types='box = { definition = "A box." }\nbag = { definition = "A bag." }'
):
    (tmp_path / "m-1.0.toml").write_text(
        f'name = "m"\nversion = "1.0"\n[type]\n{types}\n[attribute]\n{entries}\n', encoding="utf-8"
    )
    return Vocabulary([("m", "1.0")], tmp_path)


def entry(name, value="bytes", of="box", **fields):
    more = "".join(f", {k} = {v if k != 'formula' else repr(v)}" for k, v in fields.items())
    return f'"{name}" = {{ of = ["{of}"], value = "{value}"{more}, definition = "It." }}\n'


SIZE = entry("size")
GRADE = '"grade" = { of = ["box"], symbols = ["Small", "Big"], definition = "It."'


def test_a_module_with_formulas(tmp_path):
    text = (
        SIZE
        + entry("cost", formula="2 * {size}")
        + entry("rate", "bytes/second", formula="{cost} / 1 second")
    )
    text += GRADE + ', quantities = { Small = "1 byte", Big = "2 bytes" } }\n'
    text += entry("weight", formula="{grade} * 3")
    found = load(tmp_path, text)
    weight = found.resolve("m", "weight", "attribute")
    assert found.formula(weight) is not None
    grade = found.resolve("m", "grade", "attribute")
    assert str(found.symbol_quantity(grade, "Big")) == "2 bytes"
    assert found.formula(found.resolve("m", "size", "attribute")) is None


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (SIZE + entry("cost", "seconds", formula="{size}"), "bytes is not seconds"),
        (SIZE + entry("cost", formula="{size} + 1 second"), "is not"),
        (SIZE + entry("cost", formula="{size} + 1 percent"), "percentage"),
        (entry("cost", formula="{size}"), "'size' is not defined"),
        (entry("cost", formula="{box}"), "'box' is not defined"),
        (entry("size", of="bag") + entry("cost", formula="{size}"), "not an attribute of box"),
        (SIZE + entry("cost", formula="{size"), "expected"),
        (SIZE + entry("cost", formula="{size} 2"), "unexpected"),
        (GRADE + " }\n" + entry("cost", formula="{grade}"), "no 'quantities'"),
        (GRADE + ', quantities = { Small = "1 byte" } }', "each of its symbols"),
        (GRADE + ', quantities = { Small = "1 byte", Big = "x" } }', "not a number"),
        (GRADE + ', quantities = { Small = "1 byte", Big = "2" } }', "several dimensions"),
        (GRADE + ', formula = "2" }', "no 'value'"),
        (GRADE + ', quantities = { Small = "5 percent", Big = "2" } }', "several dimensions"),
        (GRADE + ', quantities = { Small = "1", Big = "2", Huge = "3" } }', "no other"),
        (entry("cost", quantities='{ Small = "1" }'), "no other"),
    ],
)
def test_a_module_with_a_wrong_formula_is_rejected(tmp_path, text, message):
    with pytest.raises(InvalidModule, match=message):
        load(tmp_path, text)


def test_the_formula_of_a_measure_says_what_it_assumes(tmp_path):
    def measure(more):
        text = 'load = { of = ["workload"], value = "bytes", definition = "It." }\n[measure]\n'
        text += f'cost = {{ of = ["box"], value = "bytes", {more} definition = "It." }}'
        return load(tmp_path, entry("size") + text)

    measure('formula = "2 * {load}", assumes = "Nothing is lost.",')
    for more in ('formula = "{load}",', 'assumes = "Nothing is lost.",'):
        with pytest.raises(InvalidModule, match="or neither"):
            measure(more)
    with pytest.raises(InvalidModule, match="not an attribute of workload"):
        measure('formula = "{size}", assumes = "Nothing is lost.",')


def test_formulas_that_use_each_other(tmp_path):
    with pytest.raises(Cycle):
        load(tmp_path, entry("one", formula="{two}") + entry("two", formula="{one}"))

    def chain(n):
        text = entry("s0") + "".join(
            entry(f"s{i + 1}", formula=f"{{s{i}}} + {{s{i}}}") for i in range(n)
        )
        return load(tmp_path, text)

    chain(32)
    for n in (33, 3000):
        with pytest.raises(InvalidModule, match="in a row"):
            chain(n)


# Values: a formula gives the unit that its attribute declares --------------------------------

COUNTS = """box = { plural = "boxes", definition = "A box." }
bit = { plural = "bits", count = true, definition = "A bit." }
"red bit" = { plural = "red bits", is = "bit", count = true, definition = "A red {bit}." }
"blue bit" = { plural = "blue bits", is = "bit", count = true, definition = "A blue {bit}." }"""
BOX = 'Import "m" version "1.0".\nBox "B":\n  Part is 1.\n  Whole is 4.\n'


@pytest.fixture
def path(tmp_path):
    (tmp_path / "modules").mkdir()
    text = entry("part", "number") + entry("whole", "number")
    text += entry("fill", "percent", formula="{part} / {whole}")
    text += entry("load", "percent", formula="{fill} + 5 percent")
    text += entry("general", "bits", formula="{whole} * 1 bit")
    text += entry("reds", "red bits", formula="2 * {general}")
    text += entry("blues", "blue bits", formula="3 * {general}")
    text += entry("ratio", "red bits/blue bit", formula="{reds} / {blues}")
    text += entry("extra", "red bits/blue bit", formula="{ratio} + 1 red bit / 1 blue bit")
    text += entry("long", "number", formula="{part}" + " + {part}" * 3000)
    load(tmp_path / "modules", text, COUNTS)
    return tmp_path / "x.vse"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("fill", "25 percent"),
        ("load", "30 percent"),
        ("reds", "8 red bits"),
        ("ratio", "2/3 red bits/blue bit"),
        ("extra", "5/3 red bits/blue bit"),
        ("long", "3,001"),
    ],
)
def test_a_formula_gives_the_declared_unit(path, name, expected):
    result = compile_text(f'{BOX}The x share equals {name} of "B".\n', path)
    assert result.ok, result.diagnostics
    [found] = derive(result.model, result.document.vocabulary).values()
    found = found.value
    assert str(found) == expected
    [definition] = result.model.definitions
    if definition.unit is PERCENT:
        assert found.unit is PERCENT
    else:
        assert base_unit(found.unit.dimension) == definition.unit
    if "/3" not in expected:  # a document cannot state a fraction
        assert compile_text(f"{BOX}  {name.capitalize()} is {expected}.\n", path).ok


def test_a_conflict_shows_the_declared_unit(path):
    [found] = compile_text(f"{BOX}  Fill is 26 percent.\n", path).diagnostics
    assert found.cls == "Conflict" and "its formula gives 25 percent" in found.message

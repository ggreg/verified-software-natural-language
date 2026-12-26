"""Formulas in module files: SPEC.md section 9, issue #80."""

import pytest

from vse import formula
from vse.modules import Cycle, InvalidModule, Vocabulary
from vse.units import Quantity, standard_registry

R = standard_registry()


def value(part):
    if isinstance(part, Quantity):
        return part
    return formula.combine(part.operator, value(part.left), value(part.right))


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
    ],
)
def test_arithmetic(text, expected):
    assert str(value(formula.parse(text, R))) == expected


@pytest.mark.parametrize(
    "text",
    ["", "2 +", "* 2", "2 3", "(2", "2)", "{a} {b}", "2 parsecs", "bytes", "2 ^ 3", "{}", "-1"]
    + ["(" * 40 + "1" + ")" * 40],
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
    ],
)
def test_a_module_with_a_wrong_formula_is_rejected(tmp_path, text, message):
    with pytest.raises(InvalidModule, match=message):
        load(tmp_path, text)


def test_formulas_that_use_each_other(tmp_path):
    with pytest.raises(Cycle):
        load(tmp_path, entry("one", formula="{two}") + entry("two", formula="{one}"))

    def chain(n):
        text = entry("s0") + "".join(
            entry(f"s{i + 1}", formula=f"{{s{i}}} + {{s{i}}}") for i in range(n)
        )
        return load(tmp_path, text)

    chain(30)
    for n in (40, 3000):
        with pytest.raises(InvalidModule, match="in a row"):
            chain(n)

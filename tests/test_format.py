"""The canonical form of SPEC.md section 4.4."""

import json
from pathlib import Path
from random import Random

import pytest

from vse import layout
from vse.cli import main
from vse.compile import compile_text
from vse.format import format_text
from vse.serialize import content_hash
from vse.units import canonical_digits, parse_number

ROOT = Path(__file__).parent.parent
EXAMPLES = sorted((ROOT / "examples").glob("*.vse"))
FORMS = json.loads((ROOT / "conformance" / "forms.json").read_text(encoding="utf-8"))["files"]
IMPORTS = "".join(f'Import "{m}" version "0.4".\n' for m in ("performance", "systems", "inference"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", ""),
        ("\n  \n", ""),
        ("A.", "A.\n"),
        ("\n\n  A.\r\n\r\n\r\n\r\n  B.\r\n\r\n", "A.\n\nB.\n"),
        ("A. B.   C.", "A.\nB.\nC.\n"),
        ("\nA. B.", "A.\nB.\n"),
        ("A:\n\n     B:\n      C.\n\n\n     D.", "A:\n  B:\n    C.\n\n  D.\n"),
        ("A.\nB:\n  C.\nD.\nE.", "A.\n\nB:\n  C.\n\nD.\nE.\n"),
        ("A   b\n c\n        d  .", "A b\n    c\n    d.\n"),
        ("A:\n  B\n  c.", "A:\n  B\n      c.\n"),
        ("A b\n.", "A b.\n"),
        ("A\n, b\n/ c [ 1 , 2 ] ( d ) .", "A, b/c [1, 2] (d).\n"),
        ("A (\n b).", "A (b).\n"),
        ('A "x  y"  2048 b.', 'A "x  y" 2,048 b.\n'),
        ('A "1_000" "[ 2048".', 'A "1_000" "[ 2048".\n'),
        ("5 is a. 1_000 is b.", "5 is a.\n1,000 is b.\n"),
    ],
)
def test_the_canonical_form(text, expected):
    assert format_text(text) == expected
    assert format_text(expected) == expected


def test_a_note_moves_as_a_whole():
    text = 'A:\n     Note :\n\n          x  1_000.\n         "y\n   \n            z \n\n     B.\n'
    expected = 'A:\n  Note:\n\n     x  1_000.\n    "y\n\n       z \n\n  B.\n'
    assert format_text(text) == format_text(expected) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", "0"),
        ("999", "999"),
        ("2048", "2,048"),
        ("70_000_000_000", "70,000,000,000"),
        ("1_2", "12"),
        ("1,234,567.50", "1,234,567.50"),
        ("1000.1234%", "1,000.1234%"),
        ("1000%", "1,000%"),
        ("007", "7"),
        ("0000.5", "0.5"),
        ("9" * 6000, ",".join(["999"] * 2000)),
    ],
)
def test_the_canonical_form_of_a_number(text, expected):
    assert canonical_digits(text) == expected
    assert canonical_digits(expected) == expected
    [token] = layout.tokenize_line(expected, 1)
    assert (token.kind, token.text) == ("NUMBER", expected)
    if len(text) < 1000:
        assert parse_number(text) == parse_number(expected)


def test_a_carriage_return_at_the_end_of_a_note_line_is_dropped():
    text = "Note:\n  hello\r\r\n  \r\r\n  a\rb\r"
    assert format_text(text) == "Note:\n  hello\n\n  a\rb\n"
    assert format_text(format_text(text)) == format_text(text)
    with pytest.raises(layout.LayoutError, match="empty block"):
        format_text("Note:\n  \r\r\n")


def test_leading_zeros_do_not_make_a_number_long():
    text = f'{IMPORTS}Flow "F":\n  Hold at most {"0" * 5000}5 requests.\n'
    before, after = compile_text(text), compile_text(format_text(text))
    assert before.ok and content_hash(before.model) == content_hash(after.model)


def test_nesting_depth_is_unbounded():
    text = "".join(" " * n + "A:\n" for n in range(2000)) + " " * 2000 + "B."
    assert format_text(text).endswith("\n" + " " * 4000 + "B.\n")


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_the_examples_are_in_canonical_form(path):
    text = path.read_bytes().decode("utf-8")
    assert format_text(text) == text


# Properties ------------------------------------------------------------------------------


def note_text(text):
    """The lines of a note without the indentation they share."""
    lines = [line.rstrip("\r") for line in text.split("\n")]
    lines = [line if line.strip(" ") else "" for line in lines]
    while lines and not lines[-1]:
        lines.pop()
    margin = min((len(x) - len(x.lstrip(" ")) for x in lines if x), default=0)
    return [line[margin:] for line in lines]


def shape(items):
    """What formatting must keep: the tree, its tokens and the words of notes."""
    return [
        (
            item.kind,
            [parse_number(t.text) if t.kind == "NUMBER" else t.text for t in item.tokens],
            note_text(item.text),
            shape(item.children),
        )
        for item in items
    ]


def spelling(random, digits):
    """Another way to write a number."""
    whole, point, rest = digits.replace(",", "").replace("_", "").partition(".")
    percent = "%" * whole.endswith("%")
    whole = whole.removesuffix("%")
    if len(whole) > 1 and random.random() < 0.5:
        at = random.randint(1, len(whole) - 1)
        whole = f"{whole[:at]}_{whole[at:]}"
    return whole + percent + point + rest


def scramble(random, items):
    """The same document in another layout."""
    out = []

    def write(siblings, indent):
        inline = False  # whether the next item may follow on the same line
        for item in siblings:
            if inline and item.kind == "sentence" and random.random() < 0.2:
                out[-1] += " " * random.randint(1, 3)
            else:
                out.extend([" " * random.randint(0, 3)] * random.choice((0, 0, 1, 2)))
                out.append(" " * indent)
            for i, token in enumerate(item.tokens):
                text = spelling(random, token.text) if token.kind == "NUMBER" else token.text
                if i and item.kind == "sentence" and random.random() < 0.15:
                    # A line that is not the first may have any indentation.
                    out.append(" " * random.randint(0, 9) + text)
                else:
                    out[-1] += " " * (random.randint(1, 3) if i else 0) + text
            out[-1] += " " * random.randint(0, 1) + ("." if item.kind == "sentence" else ":")
            inner = indent + random.randint(1, 5)
            if item.kind == "note":
                out.extend(" " * inner + line for line in item.text.split("\n"))
            write(item.children, inner)
            inline = item.kind == "sentence"

    write(items, random.randint(0, 3))
    return random.choice(("\n", "\r\n")).join(out) + "\n" * random.randint(0, 2)


def check_properties(text):
    once = format_text(text)
    assert format_text(once) == once
    assert shape(layout.parse(once)) == shape(layout.parse(text))
    return once


WORDS = ["a", "Pool", "it's", "KV-cache", '"x  y"', '""', '"é. :"', "7", "2048", "1_0", "12,345.60"]
WORDS += ["0010", "99%", "1000.5%", ",", "/", "[", "]", "(", ")"]


NOTE_LINES = ["x. ", "  1_000 :", "", '"\\ ', "y\r", " \r", "\rz\r\r"]


def random_items(random, depth=0):
    out = []
    for _ in range(random.randint(1, 4)):
        kind = random.choice(("sentence", "sentence", "block", "note"))
        if kind == "note":
            body = "\n".join(random.choices(NOTE_LINES, k=3))
            tokens, body = [layout.Token("WORD", "Note", 1, 1)], f"t\n{body}\nt"
            out.append(layout.Item("note", 1, 0, tokens, text=body))
            continue
        words = ["The", *random.choices(WORDS, k=random.randint(0, 9))]
        item = layout.Item("sentence", 1, 0, layout.tokenize_line(" ".join(words), 1))
        if kind == "block" and depth < 4:
            item.kind, item.children = "block", random_items(random, depth + 1)
        out.append(item)
    return out


def test_formatting_random_layouts():
    random = Random(41)
    for _ in range(2000):
        check_properties(scramble(random, random_items(random)))


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.name)
def test_formatting_keeps_the_hash_of_the_examples(path, tmp_path):
    random = Random(41)
    expected = content_hash(compile_text(path.read_text(encoding="utf-8"), path).model)
    for _ in range(5):
        for example in EXAMPLES:
            messy = scramble(random, layout.parse(example.read_text(encoding="utf-8")))
            (tmp_path / example.name).write_bytes(messy.encode("utf-8"))
        copy = tmp_path / path.name
        messy = copy.read_bytes().decode("utf-8")
        assert content_hash(compile_text(messy, copy).model) == expected
        assert content_hash(compile_text(check_properties(messy), copy).model) == expected


def test_formatting_keeps_the_hash_of_generated_documents():
    """Blocks of the specification with some of their items, in any order and layout."""
    random = Random(41)
    [path] = [p for p in EXAMPLES if not p.name.endswith(".eval.vse")]
    items = layout.parse(path.read_text(encoding="utf-8"))
    # What other blocks name is always there, so that most documents have a model.
    named = ("Model", "Hardware", "Pool", "Workload", "Resource", "Queue", "Tenant")
    fixed = [i for i in items if i.tokens[0].text in named]
    blocks = [i for i in items if i.kind == "block" and i not in fixed]
    built = parsed = 0
    for _ in range(150):
        chosen = []
        for block in random.sample(blocks, 4):
            some = random.sample(block.children, random.randint(1, len(block.children)))
            chosen.append(layout.Item("block", 1, 0, block.tokens, some))
        text = scramble(random, layout.parse(IMPORTS) + fixed + chosen)
        before, after = compile_text(text), compile_text(check_properties(text))
        assert [d.cls for d in before.diagnostics] == [d.cls for d in after.diagnostics]
        if before.model is not None:
            built += 1
            parsed += bool(before.model.requirements)
            assert content_hash(before.model) == content_hash(after.model)
    assert built > 50 and parsed > 20


def test_a_number_of_an_unparsed_sentence_has_one_hash():
    text = IMPORTS + 'Flow "F":\n  Hold at most {} requests.\n'
    hashes = {content_hash(compile_text(text.format(n)).model) for n in ("2048", "2_048", "2,048")}
    assert len(hashes) == 1
    assert content_hash(compile_text(text.format("2049")).model) not in hashes


# Command line ----------------------------------------------------------------------------


def test_the_command_rewrites_files(tmp_path, capsys):
    path = tmp_path / "a.vse"
    path.write_bytes(b"A  b.\r\nC 1000.\r\n")
    assert main(["format", "--check", str(path)]) == 1
    assert capsys.readouterr().out == f"{path}: not formatted\n"
    assert path.read_bytes() == b"A  b.\r\nC 1000.\r\n"
    assert main(["format", str(path)]) == 0
    assert capsys.readouterr().out == f"{path}: formatted\n"
    assert path.read_bytes() == b"A b.\nC 1,000.\n"
    for flags in ([], ["--check"]):
        assert main(["format", *flags, str(path)]) == 0
        assert capsys.readouterr().out == f"{path}: already formatted\n"


def test_the_command_leaves_a_broken_file(tmp_path, capsys):
    broken, good = tmp_path / "a.vse", tmp_path / "b.vse"
    broken.write_text("A  b", encoding="utf-8")
    good.write_text("A  b.", encoding="utf-8")
    assert main(["format", str(broken), str(good)]) == 1
    assert "has no terminator" in capsys.readouterr().err
    assert broken.read_text(encoding="utf-8") == "A  b"
    assert good.read_text(encoding="utf-8") == "A b.\n"
    assert main(["format", str(tmp_path / "none.vse"), str(broken)]) == 2

"""The website's layout playground (site/viz.js) must agree with vse.layout."""

import json
import os
import shutil
import subprocess
from pathlib import Path
from random import Random

import pytest

from vse import layout

ROOT = Path(__file__).resolve().parent.parent

CASES = [
    "",
    'System "S".\n',
    "Layer count is 80",
    "Layer count is 80\n",
    "Layer count is 80\n\nHead dimension is 128.",
    'Pool "P": Contains 2 workers.',
    'Pool "P":\n  Contains 2 workers.\n   Tensor parallelism is 4.',
    'Pool "P":\n    Contains 2 workers.\n  Tensor parallelism is 4.',
    'Pool "P":\r\n  Contains 2 workers.\r\n',
    "Its 120-second deadline.",
    "TTFT must be at most 500ms.",
    "X is 1,2.",
    "X is 1_000,000.",
    "X is 50,000 and 70_000_000_000 and 0.1 percent and 99%.",
    "Version is 1.2.3.",
    "layer count is 80.",
    "Layer count is ٨٠.",
    "\tLayer count is 80.",
    "A is 1.\n\t\nB is 2.",
    'Name is "x\ty".',
    "Note:\n\tfree text\n",
    'Note:\n  Costs $5, e.g. 120-second runs: fine.\n\n  More.\nSystem "S".\n',
    'Pool "P":\n  Note:\n    free: text\n  Contains 2 workers.\n',
    'Note:\nSystem "S".',
    'Pool "P":',
    ".",
    ":",
    'System "Inference.',
    "R is active. P owns R.\n  Nested is bad.",
    "A is 1.\u2028B is 2.",
    "A is 1.\rB is 2.",
    "A is 1.\u00a0",
    "It's a 'quote.",
    "Back\\slash is 1.",
    'Name is "😀" $.',
    'Name is "😀"\tx.',
    "Bell \x07 is 1.",
    "Layer count is $80.\nHead dimension is 128.\nLoad is 500ms.\n",
    'Pool "P": Contains 2 workers.\n  Tensor parallelism is 4.\n\nLayer count is 80\n\nX is 1.',
    'Layer count is 80\nPool "P":\n  Contains 2 workers.',
    "A:\n\tB is 1.\n  C is 2.\n   D is 3.\n   E is 4.\n",
]

PIECES = ["A", "b", 'Pool "P"', '"x', '"', " ", "  ", "\n", "\n", "\n  ", "\n\n", ".", ".", ":"]
PIECES += [":\n  ", "Note:\n", "\t", "$", "5", "ms", ",", "1.2.3", "e.g.", "\r", "\u00a0", "😀"]

SCRIPT = """
const { readLayout, countItems } = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const tree = (items) => items.map((i) => [
  i.kind, i.line, i.indent, i.broken, i.text,
  i.tokens.map((t) => [t.kind, t.text, t.line, t.column]), tree(i.children),
]);
console.log(JSON.stringify(cases.map((text) => {
  const { items, errors } = readLayout(text);
  return {
    count: countItems(items), items: tree(items),
    errors: errors.map((e) => [e.line, e.column, e.message]),
  };
})));
"""


def tree(items) -> list:
    return [
        [
            i.kind, i.line, i.indent, i.broken, i.text,
            [[t.kind, t.text, t.line, t.column] for t in i.tokens], tree(i.children),
        ]
        for i in items
    ]  # fmt: skip


def python_result(text: str) -> dict:
    items, errors = layout.read(text)
    found = [[e.line, e.column, e.message] for e in errors]
    return {"count": layout.count(items), "items": tree(items), "errors": found}


def test_javascript_layout_rules_match_python():
    if shutil.which("node") is None:
        if os.environ.get("CI"):
            pytest.fail("node is required in continuous integration")
        pytest.skip("node is not installed")
    random = Random(46)
    examples = [p.read_text(encoding="utf-8") for p in sorted((ROOT / "examples").glob("*.vse"))]
    mixed = ["".join(random.choices(PIECES, k=random.randint(1, 16))) for _ in range(3000)]
    cases = CASES + examples + mixed
    run = subprocess.run(
        ["node", "-e", SCRIPT, str(ROOT / "site" / "viz.js")],
        input=json.dumps(cases), capture_output=True, text=True, check=True,
    )  # fmt: skip
    actual = json.loads(run.stdout)
    expected = [python_result(text) for text in cases]
    for text, want, got in zip(cases, expected, actual, strict=True):
        assert got == want, f"viz.js disagrees with vse.layout on {text[:60]!r}"

"""The website's layout playground (site/viz.js) must agree with vse.layout."""

import json
import os
import shutil
import subprocess
from pathlib import Path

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
]

SCRIPT = """
const { parseLayout, countItems, LayoutError } = require(process.argv[1]);
const cases = JSON.parse(require("fs").readFileSync(0, "utf8"));
const results = cases.map((text) => {
  try {
    return { count: countItems(parseLayout(text)) };
  } catch (error) {
    if (!(error instanceof LayoutError)) throw error;
    return { line: error.line, column: error.column, message: error.detail };
  }
});
console.log(JSON.stringify(results));
"""


def python_result(text: str) -> dict:
    try:
        return {"count": layout.count(layout.parse(text))}
    except layout.LayoutError as error:
        return {"line": error.line, "column": error.column, "message": error.message}


def test_javascript_layout_rules_match_python():
    if shutil.which("node") is None:
        if os.environ.get("CI"):
            pytest.fail("node is required in continuous integration")
        pytest.skip("node is not installed")
    examples = [p.read_text(encoding="utf-8") for p in sorted((ROOT / "examples").glob("*.vse"))]
    cases = CASES + examples
    run = subprocess.run(
        ["node", "-e", SCRIPT, str(ROOT / "site" / "viz.js")],
        input=json.dumps(cases), capture_output=True, text=True, check=True,
    )  # fmt: skip
    actual = json.loads(run.stdout)
    expected = [python_result(text) for text in cases]
    for text, want, got in zip(cases, expected, actual, strict=True):
        assert got == want, f"viz.js disagrees with vse.layout on {text[:60]!r}"

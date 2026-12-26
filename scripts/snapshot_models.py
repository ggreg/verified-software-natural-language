"""Write the model of every accepted document into conformance/models/.

`conformance/manifest.json` lists the accepted documents under "accept". Run
`uv run python scripts/snapshot_models.py` after a change that alters a model on purpose, and
read the difference. A test fails when a committed snapshot is not what the compiler builds.
"""

from __future__ import annotations

import json
from pathlib import Path

from vse.compile import Result, compile_text
from vse.serialize import content_hash, to_json

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "conformance"
IMPORTS = "".join(f'Import "{m}" version "0.4".\n' for m in ("performance", "systems", "inference"))


def read(name: str) -> str:
    return (CORPUS / name).read_text(encoding="utf-8")


def compile_listing(name: str) -> Result:
    """Compile a listing of SPEC.html after the context that forms.json gives it."""
    text = read(name)
    context = json.loads(read("forms.json"))["listings"][name].get("context", IMPORTS)
    if text.startswith("System "):  # the imports stand after the System sentence
        root, text = text.split("\n", 1)
        context = f"{root}\n{context}"
    return compile_text(f"{context}\n{text}")


def compile_document(name: str) -> Result:
    if name.startswith("listings/"):
        return compile_listing(name)
    path = CORPUS / name
    return compile_text(path.read_text(encoding="utf-8"), path)


def snapshot(result: Result) -> str:
    if result.model is None:
        raise SystemExit(f"an accepted document has no model: {result.diagnostics}")
    model = {"hash": content_hash(result.model), **to_json(result.model)}
    return json.dumps(model, indent=1, ensure_ascii=False) + "\n"


def main() -> None:
    for entry in json.loads(read("manifest.json"))["accept"]:
        target = CORPUS / entry["model"]
        target.parent.mkdir(exist_ok=True)
        target.write_text(snapshot(compile_document(entry["file"])), encoding="utf-8")
        print(target.relative_to(ROOT))


if __name__ == "__main__":
    main()

"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from vse import __version__, highlight, layout, serialize
from vse.compile import compile_text
from vse.diagnostics import render


def _read(path: Path) -> str:
    # newline="" keeps line endings as written, so the file is checked as it is stored.
    with path.open(encoding="utf-8", newline="") as source:
        return source.read()


def _layout(files: list[Path]) -> int:
    failures = 0
    for path in files:
        try:
            items = layout.parse(_read(path))
        except layout.LayoutError as error:
            failures += 1
            print(f"{path}:{error}", file=sys.stderr)
        except (OSError, UnicodeDecodeError) as error:
            failures += 1
            print(f"{path}: cannot read: {error}", file=sys.stderr)
        else:
            print(f"{path}: ok, {layout.count(items)} items")
    return 1 if failures else 0


def _check(files: list[Path], as_json: bool) -> int:
    """Exit 0 when no file has a diagnostic, 1 when one has, 2 when a file cannot be read."""
    status = 0
    report = []
    for path in files:
        try:
            text = _read(path)
        except (OSError, UnicodeDecodeError) as error:
            status = 2
            print(f"{path}: cannot read: {error}", file=sys.stderr)
            report.append({"file": str(path), "error": f"cannot read: {error}"})
            continue
        result = compile_text(text, path)
        if result.diagnostics:
            status = max(status, 1)
        if as_json:
            entry = {"file": str(path), "items": layout.count(result.items)}
            entry["not_parsed"] = result.pending
            entry["diagnostics"] = [d.to_json() for d in result.diagnostics]
            report.append(entry)
            continue
        for diagnostic in result.diagnostics:
            print(render(diagnostic, text, str(path)))
        count = len(result.diagnostics)
        summary = f"ok, {layout.count(result.items)} items"
        if count:
            summary = f"{count} {'problem' if count == 1 else 'problems'}"
        if result.pending:
            many = "sentence" if result.pending == 1 else "sentences"
            summary += f", {result.pending} {many} not parsed yet"
        print(f"{path}: {summary}")
    if as_json:
        print(json.dumps(report, indent=2))
    return status


def _model(path: Path, only_hash: bool) -> int:
    """Print the model as JSON. A file with a diagnostic has no model."""
    try:
        text = _read(path)
    except (OSError, UnicodeDecodeError) as error:
        print(f"{path}: cannot read: {error}", file=sys.stderr)
        return 2
    result = compile_text(text, path)
    if result.model is None:
        for diagnostic in result.diagnostics:
            print(render(diagnostic, text, str(path)), file=sys.stderr)
        return 1
    digest = serialize.content_hash(result.model)
    if only_hash:
        print(digest)
    else:
        print(json.dumps({"hash": digest, **serialize.to_json(result.model)}, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vse", description="Verifiable Systems English tools")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="run every compiler stage and print diagnostics")
    check.add_argument("files", nargs="+", type=Path)
    check.add_argument("--json", action="store_true", help="print diagnostics as JSON")
    model = commands.add_parser("model", help="print the semantic model as JSON")
    model.add_argument("file", type=Path)
    model.add_argument("--hash", action="store_true", help="print only the content hash")
    color = commands.add_parser("highlight", help="print a file with syntax highlighting")
    color.add_argument("file", type=Path)
    color.add_argument("--html", action="store_true", help="print an HTML <pre> element")
    only_layout = commands.add_parser("layout", help="check only the layout rules of SPEC.md 4")
    only_layout.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # Source text may hold characters the terminal encoding lacks. Never fail on output.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="backslashreplace")
    if args.command == "check":
        return _check(args.files, args.json)
    if args.command == "model":
        return _model(args.file, args.hash)
    if args.command == "highlight":
        try:
            text = _read(args.file)
        except (OSError, UnicodeDecodeError) as error:
            print(f"{args.file}: cannot read: {error}", file=sys.stderr)
            return 2
        if args.html:
            print(f'<pre class="vse"><code>{highlight.to_html(text)}</code></pre>')
        else:
            sys.stdout.write(highlight.to_ansi(text))
        return 0
    return _layout(args.files)


if __name__ == "__main__":
    sys.exit(main())

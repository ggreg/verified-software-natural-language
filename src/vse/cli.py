"""Command line entry point."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from vse import __version__, budgets, chains, highlight, layout, serialize
from vse.compile import Result, compile_text
from vse.diagnostics import render
from vse.format import format_text


def _read(path: Path) -> str:
    # newline="" keeps line endings as written, so the file is checked as it is stored.
    with path.open(encoding="utf-8", newline="") as source:
        return source.read()


def _place(error: layout.LayoutError) -> tuple[int, int]:
    return error.line, error.column


def _layout(files: list[Path]) -> int:
    failures = 0  # files
    for path in files:
        try:
            items, errors = layout.read(_read(path))
        except (OSError, UnicodeDecodeError) as error:
            failures += 1
            print(f"{path}: cannot read: {error}", file=sys.stderr)
            continue
        failures += bool(errors)
        for error in sorted(errors, key=_place):
            print(f"{path}:{error}", file=sys.stderr)
        if not errors:
            print(f"{path}: ok, {layout.count(items)} items")
    return 1 if failures else 0


def _check(files: list[Path], as_json: bool, allow_unsupported: bool = False) -> int:
    """Exit 0 when no file has a diagnostic or finding, 1 when one has, 2 when one is unreadable.

    With `allow_unsupported`, sentences of later milestones are counted and do not fail.
    """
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
        unsupported = result.unsupported
        unchecked = result.pending - len(unsupported)
        if result.diagnostics or result.findings or unsupported and not allow_unsupported:
            status = max(status, 1)
        if as_json:
            entry = {"file": str(path), "items": layout.count(result.items)}
            entry["not_checked"] = unchecked
            entry["unsupported"] = [d.to_json() for d in unsupported]
            entry["diagnostics"] = [d.to_json() for d in result.diagnostics]
            entry["findings"] = [d.to_json() for d in result.findings]
            report.append(entry)
            continue
        shown = result.diagnostics + result.findings + ([] if allow_unsupported else unsupported)
        for diagnostic in sorted(shown, key=lambda d: (d.span.line, d.span.column)):
            print(render(diagnostic, text, str(path)))
        count = len(result.diagnostics)
        summary = f"{layout.count(result.items)} items"
        if count:
            summary = f"{count} {'problem' if count == 1 else 'problems'}"
        elif result.findings:
            count = len(result.findings)
            summary += f", {count} {'finding' if count == 1 else 'findings'}"
        elif allow_unsupported or not unsupported:
            summary = f"ok, {summary}"
        for number, what in ((len(unsupported), "not supported yet"), (unchecked, "not checked")):
            if number:
                summary += f", {number} {'sentence' if number == 1 else 'sentences'} {what}"
        print(f"{path}: {summary}")
    if as_json:
        print(json.dumps(report, indent=2))
    return status


def _compiled(path: Path) -> Result | int:
    """A result with a model, or the exit status after the reason is printed."""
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
    return result


def _derive(path: Path, as_json: bool) -> int:
    """Print the value of each definition and the result of each requirement.

    A missing value or a requirement that fails is no failure of this command.
    """
    result = _compiled(path)
    if isinstance(result, int):
        return result
    assert result.model is not None and result.document is not None
    found = budgets.judge(result.model, result.document.vocabulary)
    if as_json:
        digest = serialize.content_hash(result.model)
        print(json.dumps({"hash": digest, **chains.report_json(found)}, indent=2))
    else:
        print(chains.report_text(found))
    return 0


def _model(path: Path, only_hash: bool) -> int:
    """Print the model as JSON. A file with a diagnostic has no model."""
    result = _compiled(path)
    if isinstance(result, int):
        return result
    assert result.model is not None
    digest = serialize.content_hash(result.model)
    if only_hash:
        print(digest)
    else:
        print(json.dumps({"hash": digest, **serialize.to_json(result.model)}, indent=2))
    return 0


def _format(files: list[Path], only_check: bool) -> int:
    """Rewrite each file in canonical form, or with `only_check` say which files are not in it.

    Exit 0 when every file is in canonical form at the end, 1 when one is not, 2 when a file
    cannot be read or written. A file with a layout problem is left as it is.
    """
    status = 0
    for path in files:
        try:
            text = _read(path)
            result = format_text(text)
            if result != text and not only_check:
                # newline="" writes line feeds on every platform.
                with path.open("w", encoding="utf-8", newline="") as target:
                    target.write(result)
        except layout.LayoutError as error:
            status = max(status, 1)
            for found in sorted(layout.read(text)[1], key=_place) or [error]:
                print(f"{path}:{found}", file=sys.stderr)
        except (OSError, UnicodeDecodeError) as error:
            status = 2
            print(f"{path}: cannot format: {error}", file=sys.stderr)
        else:
            if result == text:
                print(f"{path}: already formatted")
            elif only_check:
                status = max(status, 1)
                print(f"{path}: not formatted")
            else:
                print(f"{path}: formatted")
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vse", description="Verifiable Systems English tools")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="run every compiler stage and print diagnostics")
    check.add_argument("files", nargs="+", type=Path)
    check.add_argument("--json", action="store_true", help="print diagnostics as JSON")
    check.add_argument(
        "--allow-unsupported",
        action="store_true",
        help="count the sentences of later milestones instead of failing on them",
    )
    model = commands.add_parser("model", help="print the semantic model as JSON")
    model.add_argument("file", type=Path)
    model.add_argument("--hash", action="store_true", help="print only the content hash")
    values = commands.add_parser(
        "derive", help="print derived values and the requirements they decide"
    )
    values.add_argument("file", type=Path)
    values.add_argument("--json", action="store_true", help="print the values as JSON")
    form = commands.add_parser("format", help="rewrite files in canonical form")
    form.add_argument("files", nargs="+", type=Path)
    form.add_argument(
        "--check", action="store_true", help="change no file; fail when one is not in that form"
    )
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
        return _check(args.files, args.json, args.allow_unsupported)
    if args.command == "model":
        return _model(args.file, args.hash)
    if args.command == "derive":
        return _derive(args.file, args.json)
    if args.command == "format":
        return _format(args.files, args.check)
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

"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from vse import __version__, layout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vse", description="Verifiable Systems English tools")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("layout", help="check the layout rules of SPEC.md section 4")
    check.add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)

    failures = 0
    for path in args.files:
        try:
            # newline="" keeps line endings as written, so the file is checked as it is stored.
            with path.open(encoding="utf-8", newline="") as source:
                items = layout.parse(source.read())
        except layout.LayoutError as error:
            failures += 1
            print(f"{path}:{error}", file=sys.stderr)
        except (OSError, UnicodeDecodeError) as error:
            failures += 1
            print(f"{path}: cannot read: {error}", file=sys.stderr)
        else:
            print(f"{path}: ok, {layout.count(items)} items")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

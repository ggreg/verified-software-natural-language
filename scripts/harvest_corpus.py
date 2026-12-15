"""Extract every code listing from SPEC.html into conformance/listings/.

The listings are the historical corpus: text exactly as the design proposal wrote it.
Run `uv run python scripts/harvest_corpus.py` to regenerate them, or with `--check` to
verify that the committed files still match SPEC.html.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "conformance" / "listings"


def listings() -> list[str]:
    source = (ROOT / "SPEC.html").read_text(encoding="utf-8")
    blocks = re.findall(r"<pre[^>]*>(.*?)</pre>", source, flags=re.S)
    return [html.unescape(re.sub(r"<[^>]+>", "", block)).rstrip("\n") + "\n" for block in blocks]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if committed files differ")
    args = parser.parse_args(argv)

    stale = []
    texts = listings()
    for index, text in enumerate(texts):
        path = TARGET / f"{index:02d}.txt"
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(path.name)
        else:
            TARGET.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    extra = {p.name for p in TARGET.glob("*.txt")} - {f"{i:02d}.txt" for i in range(len(texts))}
    if not args.check:
        for name in extra:
            (TARGET / name).unlink()
    if args.check and (stale or extra):
        print(f"conformance/listings is out of date: {sorted(stale) + sorted(extra)}")
        return 1
    print(f"{len(texts)} listings {'checked' if args.check else 'written'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

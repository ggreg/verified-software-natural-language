"""The canonical form of a document (SPEC.md section 4.4).

The formatter needs only the layout stage, so it also formats a document that has other problems.
It changes indentation, spacing, blank lines and the form of numbers. It never changes a word, a
string, the text of a note or the order of items. A line break inside a sentence stays, unless it
stands where the canonical form has no space.
"""

from __future__ import annotations

from vse import layout
from vse.units import canonical_digits

STEP = 2  # spaces for each level
CONTINUATION = 4  # more spaces than the sentence that continues

NO_SPACE_BEFORE = {",", "]", ")", "/"}
NO_SPACE_AFTER = {"[", "(", "/"}


def format_text(text: str) -> str:
    """The canonical form of a document. Raises LayoutError when the layout stage fails."""
    source = text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    after_block = False  # whether the last item of the top level was a block
    pending = [(item, 0, i == 0) for i, item in enumerate(layout.parse(text))][::-1]
    while pending:  # iterative, so nesting depth is unbounded
        item, depth, first = pending.pop()
        blank = _blank_before(item, source)
        if depth == 0:
            blank = blank or item.kind != "sentence" or after_block
            after_block = item.kind != "sentence"
        if blank and not first:
            out.append("")
        out += _item(item, depth)
        pending += [(child, depth + 1, i == 0) for i, child in enumerate(item.children)][::-1]
    return "".join(f"{line}\n" for line in out)


def _blank_before(item: layout.Item, source: list[str]) -> bool:
    """Whether the item starts its line and the line above is blank."""
    before = source[item.line - 1][: item.tokens[0].column - 1]
    return not before.strip(" ") and item.line > 1 and not source[item.line - 2].strip(" ")


def _item(item: layout.Item, depth: int) -> list[str]:
    margin = " " * (STEP * depth)
    lines = [margin]
    previous: layout.Token | None = None
    for token in item.tokens:
        if previous is not None and not _joined(previous, token):
            if token.line == previous.line:
                lines[-1] += " "
            else:
                lines.append(margin + " " * CONTINUATION)
        lines[-1] += canonical_digits(token.text) if token.kind == "NUMBER" else token.text
        previous = token
    lines[-1] += "." if item.kind == "sentence" else ":"
    return lines + _note(item, STEP * (depth + 1)) if item.kind == "note" else lines


def _joined(left: layout.Token, right: layout.Token) -> bool:
    """Whether no space and no line break stands between two tokens."""
    return (left.kind == "PUNCT" and left.text in NO_SPACE_AFTER) or (
        right.kind == "PUNCT" and right.text in NO_SPACE_BEFORE
    )


def _note(note: layout.Item, indent: int) -> list[str]:
    """The body of a note, moved as a whole. Its own indentation and spacing stay."""
    # A carriage return at the end of a line would become a part of the line ending.
    lines = [line.rstrip("\r") for line in note.text.split("\n")]
    while lines and not lines[-1].strip(" "):
        lines.pop()
    if not lines:
        raise layout.LayoutError(note.line, note.tokens[0].column, "empty block")
    margin = min(len(line) - len(line.lstrip(" ")) for line in lines if line.strip(" "))
    return [" " * indent + line[margin:] if line.strip(" ") else "" for line in lines]

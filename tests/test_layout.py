"""One passing and one failing case for each rule in SPEC.md sections 4.1 to 4.3."""

from pathlib import Path

import pytest

from vse import cli, layout

ROOT = Path(__file__).resolve().parent.parent


def kinds(text: str) -> list[str]:
    return [t.kind for t in layout.tokenize_line(text, 1)]


def texts(text: str) -> list[str]:
    return [t.text for t in layout.tokenize_line(text, 1)]


def fails(text: str, fragment: str) -> layout.LayoutError:
    with pytest.raises(layout.LayoutError) as caught:
        layout.parse(text)
    assert fragment in caught.value.message
    return caught.value


# 4.1 Characters and tokens


def test_decimal_point_belongs_to_the_number():
    assert texts("Keep error rate below 0.1 percent.") == [
        "Keep", "error", "rate", "below", "0.1", "percent", ".",
    ]  # fmt: skip


def test_thousands_separators_denote_one_number():
    assert texts("50,000 70_000_000_000 1,234,567.5") == ["50,000", "70_000_000_000", "1,234,567.5"]


def test_list_separator_needs_a_space():
    assert texts("[2, 4, 8]") == ["[", "2", ",", "4", ",", "8", "]"]
    assert texts("[2,400]") == ["[", "2,400", "]"]


def test_comma_before_a_digit_must_be_a_thousands_separator():
    for text in ["X is 1,2.", "X is 1,2345.", "X is 1_000,000.", "X is 1,000_000.", "P99,000."]:
        with pytest.raises(layout.LayoutError):
            layout.parse(text)


def test_only_ascii_letters_and_digits():
    fails("Layer count is ٨٠.", "unexpected character")
    fails("Layer count is １２.", "unexpected character")
    fails("Café count is 2.", "unexpected character")


def test_period_must_be_followed_by_a_space():
    fails("Version is 1.2.3.", "period must be followed by a space")
    fails("P99.5 latency is 3 seconds.", "period must be followed by a space")


def test_first_word_of_an_item_is_capitalized():
    fails("layer count is 80.", "capitalized")
    fails('pool "P":\n  Contains 2 workers.', "capitalized")
    assert layout.count(layout.parse('"IndexStore" has 2 replicas. 2 replicas exist.')) == 2


def test_percent_sign_attaches_to_the_number():
    assert texts("at least 99% of") == ["at", "least", "99%", "of"]


def test_words_may_contain_hyphens_and_apostrophes():
    assert texts("the fleet's KV-cache end-to-end p99") == [
        "the", "fleet's", "KV-cache", "end-to-end", "p99",
    ]  # fmt: skip


def test_string_keeps_its_punctuation():
    assert kinds('using "Search-Benchmark-A. v2: x"') == ["WORD", "STRING"]


def test_hyphenated_quantity_is_rejected():
    fails("Its 120-second deadline.", "unexpected character '-'")


def test_number_glued_to_unit_is_rejected():
    fails("TTFT must be at most 500ms.", "followed by a space")
    fails("X is 99%5.", "followed by a space")
    fails('X is 5"ms".', "followed by a space")


def test_tab_is_rejected_everywhere():
    fails("\tLayer count is 80.", "tab")
    fails("A is 1.\n\t\nB is 2.", "tab")
    fails('Name is "x\ty".', "tab")
    fails("Note:\n\tfree text\n", "tab")


def test_other_whitespace_is_rejected():
    fails("A is 1.\n\u00a0\nB is 2.", "unexpected character")
    fails("A is 1.\rB is 2.", "unexpected character")


def test_crlf_line_endings_are_accepted():
    assert layout.count(layout.parse('Pool "P":\r\n  Contains 2 workers.\r\n')) == 2


def test_empty_document_has_no_items():
    assert layout.parse("") == []
    assert layout.parse("\n\n") == []


def test_unterminated_string_is_rejected():
    fails('System "Inference.', "unterminated string")


def test_other_characters_are_rejected():
    fails("Cost is at most $5.", "unexpected character '$'")
    fails("Latency ≤ 5 seconds.", "unexpected character")


# 4.2 Items and nesting


def test_sentence_may_span_lines_with_any_continuation_indent():
    items = layout.parse("When a session ends,\nits resources\n      must be released.")
    assert len(items) == 1 and items[0].kind == "sentence"
    assert items[0].words() == "When a session ends , its resources must be released"


def test_two_sentences_on_one_line_share_a_level():
    items = layout.parse('Pool "P":\n  R is active. P owns R.\n  Layer count is 80.')
    assert [c.words() for c in items[0].children] == [
        "R is active", "P owns R", "Layer count is 80",
    ]  # fmt: skip


def test_blocks_nest_by_indentation():
    text = (
        'Workload "W":\n'
        "  Arrival rate is 20 requests/second.\n"
        '  Request class "A":\n'
        "    Probability is 100 percent.\n"
        "  Client retries are Disabled.\n"
        'System "S".\n'
    )
    items = layout.parse(text)
    assert [i.kind for i in items] == ["block", "sentence"]
    workload = items[0]
    assert [c.kind for c in workload.children] == ["sentence", "block", "sentence"]
    assert workload.children[1].children[0].words() == "Probability is 100 percent"
    assert layout.count(items) == 6


def test_missing_period_is_reported_at_the_blank_line():
    error = fails("Layer count is 80\n\nHead dimension is 128.", "blank line inside the item")
    assert error.line == 2


def test_missing_terminator_at_end_of_file():
    fails("Layer count is 80", "has no terminator")
    assert fails("Layer count is 80\n", "has no terminator").line == 1


def test_blank_lines_between_block_items_are_allowed():
    items = layout.parse('Pool "P":\n\n  Contains 2 workers.\n\n  Tensor parallelism is 4.\n')
    assert len(items[0].children) == 2


def test_deep_nesting_does_not_overflow():
    depth = 3000
    text = "".join(" " * i + f'Pool "P{i}":\n' for i in range(depth)) + " " * depth + "X is 1.\n"
    assert layout.count(layout.parse(text)) == depth + 1


def test_colon_must_end_its_line():
    fails('Pool "P": Contains 2 workers.', "colon may only end")


def test_header_must_fit_on_one_line():
    fails('Flow "Generate"\n  for each request R:\n  Admit R.', "must fit on one line")


def test_item_indented_deeper_than_a_sibling_sentence_is_rejected():
    fails(
        'Pool "P":\n  Contains 2 workers.\n   Tensor parallelism is 4.', "nested under a sentence"
    )


def test_siblings_share_one_indentation():
    fails('Pool "P":\n    Contains 2 workers.\n  Tensor parallelism is 4.', "does not match")


def test_item_cannot_nest_under_a_sentence():
    fails("Layer count is 80.\n  Head dimension is 128.", "nested under a sentence")


def test_empty_block_is_rejected():
    fails('Pool "P":\nSystem "S".', "empty block")
    fails('Pool "P":', "empty block")


def test_empty_sentence_and_header_are_rejected():
    fails(".", "empty sentence")
    fails(":", "empty block header")


# 4.3 Commentary


def test_note_body_is_raw_text():
    text = (
        "Note:\n"
        "  Costs about $5, e.g. for 120-second runs: see below.\n"
        "\n"
        "  Second paragraph\n"
        'System "S".\n'
    )
    items = layout.parse(text)
    assert [i.kind for i in items] == ["note", "sentence"]
    assert items[0].text.endswith("Second paragraph")
    assert "$5" in items[0].text


def test_nested_note_ends_at_its_header_indentation():
    text = 'Pool "P":\n  Note:\n    free text: anything\n  Contains 2 workers.\n'
    items = layout.parse(text)
    assert [c.kind for c in items[0].children] == ["note", "sentence"]


def test_empty_note_is_rejected():
    fails('Note:\nSystem "S".', "empty block")


def test_note_at_end_of_file():
    items = layout.parse('System "S".\nNote:\n  last words\n')
    assert items[1].kind == "note" and items[1].text == "  last words"


# Every violation is reported


def problems(text):
    items, errors = layout.read(text)
    return items, sorted((e.line, e.column, e.message) for e in errors)


def test_two_violations_are_reported_and_the_items_between_them_are_read():
    text = "Layer count is $80.\nHead dimension is 128.\nX is 1.\nLoad is 500ms.\n"
    items, found = problems(text)
    assert [(line, column) for line, column, _ in found] == [(1, 16), (4, 12)]
    assert [(i.words(), i.broken) for i in items] == [
        ("Layer count is 80", True),
        ("Head dimension is 128", False),
        ("X is 1", False),
        ("Load is 500 ms", True),
    ]


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        ("A is $1 and 5ms.\nB is 1.", [1, 1]),
        ("A is 1.2.3.\nB is 1.", [1]),
        ("Use e.g. five.\nB is 1.", [1]),
        ("Use approx. five.\nB is 1.", [1]),
        ('System "S.\nB is 1.', [1]),
        ('Pool "P:\n  B is 1.', [1]),
        ('Pool "P": A is 1.\n  B is 1.\n  C is 2.', [1]),
        ("Note: a remark.\n  It costs $5.\nB is 1.", [1]),
        ("A is 1\n\nB is 1.\n\nC is 1", [2, 5]),
        ("A is 1\nPool:\n  B is 1.", [2]),
        ('Flow "F"\n  for each request R:\n  B is 1.', [2]),
        ("A is 80 GB.x\n\nB is 1.", [1]),
        ("A is 80 GB.x", [1]),
        ("A:\n  B is 1.\n   C is 1.\n   D is 1.\n  E is 1.", [3]),
        ("A:\n    B is 1.\n  C is 1.\n  D is 1.\n    E is 1.", [3]),
        ("A:\n  B:\n\t\tC is 1.\n\t\tD is 1.\n  E is 1.", [3, 4]),
        ("A is 1.\n\tB is 1.\nC is 1.", [2]),
        ("Note:\n  \ta\n\tb\n  c\nB is 1.", [2, 3]),
        ("A:\nB:\nC is 1.", [1, 2]),
        ("$ $\nA is 1.", [1, 1]),
        ("b is 1.\nA is 1.\nc is 1.", [1, 3]),
        (". .\nA is 1.\n:", [1, 1, 3]),
        # Correct items after a damaged first header or sentence
        ('Pool "P";\n  B is 1.\n  C is 1.\nD is 1.\nE is 1.', [1]),
        ('Sys:\n  Pool "P"\n\n    B is 1.\n    C is 1.\n  D is 1.', [3]),
        ('Pool "P\n  B is 1.\n  C is 1.\nD is 1.', [1]),
        ("A is $1.\n   B is 1.\nC is 1.\n  D is 1.", [1, 4]),
        # A violation in the place of the terminator hides it. One further left does not.
        ("A is 80;\n\nB is 1.", [1]),
        ("A is 80\t\n\nB is 1.", [1]),
        ("TTFT P99.5 is 3 ms\n\nB is 1.", [1, 2]),
        ("A is 1.2.3. B is 1\n\nC is 1.", [1, 2]),
        ("A is 1.2\n\nB is 1.", [2]),
        # A string on two lines
        ('Import "infer\n  ence" version "0.4".\nA is 1.', [1]),
        ('Pool "infer\n  ence":\n  A is 1.', [1]),
        ('System "S.\nPool "P.\nA is 1.', [1, 2]),
        ('$nable "X" is 1.\nA is 1.', [1]),
    ],
)
def test_one_mistake_is_one_violation(text, lines):
    items, found = problems(text)
    assert [line for line, _, _ in found] == lines, found
    assert all(i.tokens for i in layout.walk(items))


def test_many_violations_take_linear_time():
    for text in ("A $\n\n", "A $ b\n\n", "A is 1\nP:\n  B is 1.\n", 'A "b\n', "A.\n  B.\n"):
        items, errors = layout.read(text * 20000)  # quadratic code needs more than a minute
        assert errors


def test_a_header_after_a_missing_period_keeps_its_body():
    items, [_] = problems('A is 1\nPool "P":\n  B is 1.')
    assert [(i.kind, i.broken, len(i.children)) for i in items] == [
        ("sentence", True, 0),
        ("block", False, 1),
    ]


# The reference examples


@pytest.mark.parametrize("path", sorted((ROOT / "examples").glob("*.vse")), ids=lambda p: p.name)
def test_reference_examples_satisfy_the_layout_rules(path):
    expected = {
        "inference-platform.vse": 179,
        "inference-platform.eval.vse": 49,
        "search-platform.vse": 28,
    }
    assert layout.count(layout.parse(path.read_text(encoding="utf-8"))) == expected[path.name]


def test_examples_exist():
    assert len(list((ROOT / "examples").glob("*.vse"))) == 3


def test_cli_reports_success_and_failure(tmp_path, capsys):
    good = tmp_path / "good.vse"
    good.write_text('System "S".\n')
    bad = tmp_path / "bad.vse"
    bad.write_text("Its 120-second deadline.\n")
    assert cli.main(["layout", str(good)]) == 0
    assert cli.main(["layout", str(good), str(bad)]) == 1
    captured = capsys.readouterr()
    assert "ok, 1 items" in captured.out
    assert "bad.vse:1:8" in captured.err


def test_cli_reports_unreadable_files_and_continues(tmp_path, capsys):
    binary = tmp_path / "binary.vse"
    binary.write_bytes(b"\xff\xfe")
    good = tmp_path / "good.vse"
    good.write_bytes(b'System "S".\r\n')
    assert cli.main(["layout", str(tmp_path / "missing.vse"), str(binary), str(good)]) == 1
    captured = capsys.readouterr()
    assert captured.err.count("cannot read") == 2
    assert "good.vse: ok, 1 items" in captured.out

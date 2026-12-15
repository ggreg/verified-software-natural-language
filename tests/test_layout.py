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


def test_comma_followed_by_other_than_three_digits_is_a_separator():
    assert texts("1,2") == ["1", ",", "2"]
    assert texts("1,2345") == ["1", ",", "2345"]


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


def test_tab_is_rejected():
    fails("\tLayer count is 80.", "tab")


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


# The reference examples


@pytest.mark.parametrize("path", sorted((ROOT / "examples").glob("*.vse")), ids=lambda p: p.name)
def test_reference_examples_satisfy_the_layout_rules(path):
    assert layout.count(layout.parse(path.read_text(encoding="utf-8"))) > 40


def test_examples_exist():
    assert len(list((ROOT / "examples").glob("*.vse"))) == 2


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

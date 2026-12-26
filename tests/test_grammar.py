"""The parser engine and forms S1 and S16: SPEC.md 6.3 and 6.4, issue #34."""

import json
import re
from fractions import Fraction
from pathlib import Path

import pytest

from vse import grammar
from vse.cli import main
from vse.compile import parse_text as compile_text  # stages that read one sentence
from vse.grammar import Input, alt, build, opt, parses, seq, term
from vse.modules import Vocabulary
from vse.terms import Recognized

ROOT = Path(__file__).parent.parent
FORMS = json.loads((ROOT / "conformance" / "forms.json").read_text(encoding="utf-8"))
IMPORTS = "".join(
    f'Import "{name}" version "0.4".\n' for name in ("performance", "systems", "inference")
)
WORLD = (
    IMPORTS
    + 'Workload "ProductionMix":\n  Request class "Interactive":\n    Probability is 100 percent.\n'
    + 'Pool "Session Store":\n  Tensor parallelism is 4.\n'
)


BUILT = ("S1", "S2", "S3", "S4", "S5", "S6", "S16", "declaration")


def last(text, world=WORLD):
    result = compile_text(world + text)
    assert result.ok, result.diagnostics
    return result.parsed[-1].tree


def problem(text, world=WORLD):
    found = compile_text(world + text).diagnostics
    assert len(found) == 1, found
    return found[0]


# ---------------------------------------------------------------------------
# Engine, with a toy grammar over letters


class Letter:
    def __init__(self, text):
        self.text, self.tokens = text, (text,)


def letter(text):
    return term(lambda t: t.text if t.text == text else None, text)


def read(parser, text):
    source = Input([Letter(c) for c in text], None)
    return parses(parser, source), source


def test_an_ambiguous_grammar_gives_both_parses():
    """a [b] [b] c: one b may be the first or the second."""
    toy = seq(letter("a"), opt(letter("b")), opt(letter("b")), letter("c"))
    assert read(toy, "abc")[0] == [("a", "b", None, "c"), ("a", None, "b", "c")]
    assert len(read(toy, "abbc")[0]) == 1
    assert len(read(toy, "ac")[0]) == 1


def test_alternatives_do_not_hide_each_other():
    short = build(seq(letter("a")), lambda _, a: "short")
    long = build(seq(letter("a"), letter("b")), lambda _, a, b: "long")
    then = seq(alt(short, long), opt(letter("b")))
    assert read(then, "ab")[0] == [("short", "b"), ("long", None)]


def test_equal_trees_are_one_parse():
    same = alt(letter("a"), letter("a"))
    assert read(same, "a")[0] == ["a"]


def test_a_parse_covers_every_term_and_failure_says_where():
    toy = seq(letter("a"), alt(letter("b"), letter("c")))
    found, source = read(toy, "abb")
    assert found == [] and (source.furthest, source.expected) == (2, ["the end of the sentence"])
    found, source = read(toy, "ad")
    assert found == [] and (source.furthest, source.expected) == (1, ["b", "c"])
    assert read(toy, "a")[1].furthest == 1
    assert read(toy, "")[0] == []


# ---------------------------------------------------------------------------
# The examples


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_the_examples_parse_as_the_corpus_says(path):
    """S1, S6 and S16 sentences have one parse of that form. No other sentence has a parse."""
    result = compile_text((ROOT / path).read_text(encoding="utf-8"), ROOT / path)
    assert result.ok
    expected = {e["line"]: e["form"] for e in FORMS["files"][path]}
    milestones = {e["line"]: e["milestone"] for e in FORMS["files"][path]}
    built = 0
    for parsed in result.parsed:
        line = parsed.sentence.node.item.line
        form = expected[line]
        one_line = form == "declaration"  # an S2 without its subject
        if form in BUILT:
            built += 1
            assert parsed.tree.form == ("S2" if one_line else form) and not parsed.pending
            # The stage reports a second parse. Check the count here without its help.
            source = Input(parsed.sentence.terms, result.document.vocabulary)
            form_parser = grammar.S2_ELIDED if one_line else grammar.SENTENCE
            assert len(parses(form_parser, source)) == 1
        else:
            assert parsed.tree is None and parsed.pending
            assert parsed.later.message.endswith(f"planned for {milestones[line]}")
    assert built == sum(f in BUILT for f in expected.values())
    assert result.pending == len(result.unsupported) == len(result.parsed) - built


# ---------------------------------------------------------------------------
# S1


def test_attribute_sentences():
    tree = last("Layer count is 80.")
    assert (tree.form, tree.attribute.id, tree.owner) == ("S1", "layer count", None)
    assert tree.value.quantity.value == 80
    assert last("Client retries are Disabled.").value.name == "Disabled"
    budget = last("Sustained payload budget is 40 GiB/second.").value.quantity
    assert budget.base == 40 * 2**30


@pytest.mark.parametrize(
    "owner",
    [
        '"ProductionMix"',
        "ProductionMix",
        'workload "ProductionMix"',
        'the workload "ProductionMix"',
    ],
)
def test_an_attribute_may_name_its_owner(owner):
    tree = last(f"Arrival rate of {owner} is 20 requests/second.")
    assert str(tree.owner) == 'workload "ProductionMix"'


def test_the_article_of_a_bare_name():
    assert last("Applies to the Session Store.").target.declaration.name == "Session Store"
    assert problem("Applies to the ProductionMix.").cls == "NoParse"
    assert problem('Applies to the "ProductionMix".').cls == "NoParse"


def test_percent_forms_are_one_value():
    for text in ("5 percent", "5%"):
        assert last(f"Probability is {text}.").value.quantity.base == Fraction(1, 20)


@pytest.mark.parametrize(
    "text",
    [
        "Request deadline is 2 minutes.",
        "Input length is 2048 tokens.",
        "Input length is 2048 prompt tokens.",
        "GPU memory capacity is 80 GB.",
        "Arrival rate is 1200 requests per minute.",
    ],
)
def test_units_that_fit(text):
    assert last(text).form == "S1"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("Request deadline is 120 GB.", "takes a quantity in seconds, not 120 GB"),
        ("Request deadline is 120.", "takes a quantity in seconds, not 120"),
        ("Output length is 5 prompt tokens.", "takes a quantity in output tokens"),
        ("Layer count is 80 GPUs.", "takes a number without a unit, not 80 GPUs"),
        ("Layer count is 80 percent.", "takes a number without a unit, not 80 percent"),
        ("Probability is 1.", "takes a quantity in percent, not 1"),
        ("Layer count is Enabled.", "takes a number without a unit, not Enabled"),
        ("Layer count is ProductionMix.", 'not workload "ProductionMix"'),
        ("Prefix caching is 5.", "5 is not a value of 'prefix caching'"),
    ],
)
def test_values_that_do_not_fit_the_attribute(text, message):
    found = problem(text)
    assert found.cls == "TypeError" and message in found.message


def test_a_symbol_error_lists_the_values_and_marks_the_value():
    found = problem("Prefix caching is BF16.")
    assert found.suggestion == "Write one of: Enabled, Disabled."
    assert (found.span.column, found.span.end_column) == (19, 23)


# ---------------------------------------------------------------------------
# S16


def test_scope_sentences():
    tree = last('Applies to "Interactive" in "ProductionMix".')
    assert str(tree) == 'applies to request class "Interactive" in workload "ProductionMix"'
    assert last("Applies to ProductionMix.").part is None
    assert last('Evaluate under "ProductionMix".').verb == "evaluate under"


def test_a_sentence_that_stops_early_or_goes_on():
    found = problem("Applies to.")
    assert found.message.startswith("the sentence ends where") and "a name" in found.message
    found = problem('Evaluate under "Interactive" in "ProductionMix".')
    assert found.message == "expected the end of the sentence, found 'in'"
    assert (found.cls, found.span.column) == ("NoParse", 30)


# ---------------------------------------------------------------------------
# Several readings, and sentences this stage cannot judge


def test_a_name_with_two_declarations_gives_two_parses():
    """`request` is a noun and a verb, so term recognition leaves the choice to the parser."""
    world = WORLD + 'Request "Z":\n  Contains 2 workers.\nFlow "Z":\n  Contains 2 workers.\n'
    tree = last('Applies to request "Z".', world)
    assert tree.target.declaration.type == "request"


def test_more_than_one_parse_is_ambiguous():
    result = compile_text(WORLD + "Applies to ProductionMix.")
    sentence = result.sentences[-1]
    reading = sentence.terms[1].readings[0]
    other = result.names.declarations["Session Store"][0]
    both = type(reading)("REF", "bare", declarations=(*reading.declarations, other))
    sentence.terms[1] = Recognized(sentence.terms[1].tokens, (both,))
    parsed, [found] = grammar.parse(result.document, result.names, [sentence])
    assert found.cls == "Ambiguous" and "has more than one reading" in found.message
    assert 'workload "ProductionMix"; or applies to pool "Session Store"' in found.message
    assert parsed[0].tree is None and not parsed[0].pending


def test_a_name_of_another_type_after_a_noun_that_is_also_a_verb():
    found = problem('Applies to request "ProductionMix".')
    assert (found.cls, found.message) == (
        "Incomplete",
        '"ProductionMix" is declared as workload, not as request',
    )


@pytest.mark.parametrize(
    "text",
    [
        "Allow TTFT p99 at most 5 seconds.",
        'Flow "F":\n  Layer count is the queue.',
    ],
)
def test_a_sentence_of_a_later_form_is_pending_and_not_wrong(text):
    result = compile_text(WORLD + text)
    assert result.ok and result.parsed[-1].pending


def test_a_one_line_declaration_holds_a_relation():
    found = problem('Tenant "T" layer count is 80.')
    assert (found.cls, found.message) == ("NoParse", "expected a verb, found 'layer count'")


def test_a_profile_sentence_of_no_form_is_pending(tmp_path):
    (tmp_path / "x.vse").write_text('System "S".\n' + WORLD, encoding="utf-8")
    text = 'Profile "P" for "S".\nBaseline "B":\n  Layer count is the queue.'
    result = compile_text(text, tmp_path / "x.eval.vse")
    assert result.ok and result.pending == 1


def test_a_sentence_with_an_earlier_problem_is_not_parsed():
    result = compile_text(WORLD + "Layer count is gizmos.")
    assert [d.cls for d in result.diagnostics] == ["NoParse"]
    assert "'gizmos' is not a word" in result.diagnostics[0].message
    assert result.pending == 0


def test_units_resolve_in_the_module_of_the_attribute(tmp_path):
    """The module may use a count that this file does not import."""
    (tmp_path / "modules").mkdir()
    module = (
        'name = "games"\nversion = "1.0"\nrequires = { inference = "0.4" }\n[attribute]\n'
        'stamina = { of = ["entity"], value = "prompt tokens", definition = "Energy." }\n'
    )
    (tmp_path / "modules" / "games-1.0.toml").write_text(module, encoding="utf-8")
    text = 'Import "games" version "1.0".\nStamina is 5.'
    [found] = compile_text(text, tmp_path / "a.vse").diagnostics
    assert found.message == "'stamina' takes a quantity in prompt tokens, not 5"


def test_check_says_how_much_it_did_not_parse(tmp_path, capsys):
    path = tmp_path / "a.vse"
    path.write_text(
        IMPORTS + 'Model "M":\n  Layer count is 80.\n' + "Allow TTFT p99 at most 5 seconds.\n",
        encoding="utf-8",
    )
    assert main(["check", "--allow-unsupported", str(path)]) == 0
    end = "ok, 6 items, 1 sentence not supported yet\n"
    assert capsys.readouterr().out == f"{path}: {end}"
    assert main(["check", str(path)]) == 1
    out = capsys.readouterr().out
    assert f"{path}:6:1: Unsupported: " in out and "planned for M5" in out
    assert out.endswith(f"{path}: 6 items, 1 sentence not supported yet\n")
    for flags, status in ((["--json"], 1), (["--json", "--allow-unsupported"], 0)):
        assert main(["check", *flags, str(path)]) == status
        [entry] = json.loads(capsys.readouterr().out)
        assert (entry["diagnostics"], entry["not_checked"]) == ([], 0)
        assert [(d["class"], d["line"]) for d in entry["unsupported"]] == [("Unsupported", 6)]


def test_allowing_unsupported_sentences_allows_nothing_else(tmp_path, capsys):
    path = tmp_path / "a.vse"
    for bad in ("Increase throughput.", "The load equals " + "(" * 40 + "5" + ")" * 40 + "."):
        path.write_text(f"{IMPORTS}Allow TTFT p99 at most 5 seconds.\n{bad}\n", encoding="utf-8")
        assert main(["check", "--allow-unsupported", str(path)]) == 1
        assert capsys.readouterr().out.endswith("1 problem, 1 sentence not supported yet\n")


def test_diagnostics_and_unsupported_sentences_are_shown_in_order(tmp_path, capsys):
    path = tmp_path / "a.vse"
    text = "Increase throughput.\nAllow TTFT p99 at most 5 seconds.\nUse more GPUs.\n"
    path.write_text(IMPORTS + text, encoding="utf-8")
    main(["check", str(path)])
    found = re.findall(r"^\S+:(\d+):\d+: (\w+)", capsys.readouterr().out, re.MULTILINE)
    assert found == [("4", "NoParse"), ("5", "Unsupported"), ("6", "NoParse")]


@pytest.mark.parametrize(
    ("text", "milestone"),
    [
        ('Pool "P":\n  Hold at most 5 requests.', "M4"),
        ('Flow "F":\n  On cancellation:\n    Hold a request.', "M4"),
        ('Contract "C":\n  Preserve a request.', "M2"),
        ('Contract "C":\n  Require a request.', "M5"),
        ('Contract "C":\n  Following a request, it fails.', "M4"),
        ('Regression "R":\n  When a request, it fails.', "M5"),
        ('Invariant "I":\n  Pool "P":\n    Every request of the pool.', "M4"),
    ],
)
def test_the_milestone_of_a_later_sentence(text, milestone):
    result = compile_text(WORLD + text)
    assert result.ok, result.diagnostics
    [found] = result.unsupported
    assert found.cls == "Unsupported" and found.message.endswith(f"planned for {milestone}")


@pytest.mark.parametrize(
    "text",
    [
        "Increase throughput.",
        "Use more GPUs.",
        'Contract "C":\n  Hold at most 5 requests.',
        'Tenant "T":\n  Pool "P" layer count is 80.',
        'Every pools use "Z".',
        "Must use a queue.",
        "If load equals 5, release it.",
    ],
)
def test_a_sentence_of_no_form_is_wrong(text):
    result = compile_text(WORLD + text)
    assert not result.unsupported and not result.pending
    assert result.diagnostics and {d.cls for d in result.diagnostics} <= {"NoParse", "Incomplete"}


def test_an_instruction_gets_a_hint():
    for text in ("Increase throughput.", "Use more GPUs."):
        found = problem(text)
        assert found.message == "this sentence matches no sentence form"
        assert "Say what must do this" in found.suggestion
    assert problem("Must use a queue.").suggestion is None


def test_vocabulary_is_a():
    vocabulary = Vocabulary([("systems", "0.4")])
    hardware = vocabulary.resolve("systems", "hardware", "type")
    assert vocabulary.is_a("GPU", hardware) and not vocabulary.is_a("queue", hardware)


# ---------------------------------------------------------------------------
# Findings of the review of pull request 59


@pytest.mark.parametrize("number", ["9" * 1001, "9" * 5000, "1." + "3" * 5000])
def test_a_very_long_number_is_a_diagnostic_and_not_a_crash(number, tmp_path):
    text = f"Layer count is {number}."
    assert problem(text).cls == "Unsupported"
    assert last(f"Layer count is {'9' * 1000}.").value.quantity.value > 0
    (tmp_path / "x.vse").write_text('System "S".\n' + WORLD + text, encoding="utf-8")
    result = compile_text('Profile "P" for "S".', tmp_path / "x.eval.vse")
    assert ["x.vse has problems" in d.message for d in result.diagnostics] == [True]


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("5", "Applies to 5."),
        ("5", "Layer count is 80 5."),
        ("99%", "Applies to 99%."),
        (",", "Layer count is 80, 5."),
    ],
)
def test_a_name_that_is_no_word_hides_nothing(name, text):
    world = f'{WORLD}Workload "{name}":\n  Arrival rate is 5 requests/second.\n'
    assert problem(text, world).cls == "NoParse"


def test_skipped_sentences_are_counted():
    result = compile_text("Layer count is 80.\nHead dimension is 128.")
    assert (len(result.diagnostics), result.pending) == (1, 1)
    result = compile_text("Gizmo frobs the blah.", Path("x.eval.vse").with_name("x.vse"))
    assert (len(result.diagnostics), result.pending) == (1, 0)


def test_a_profile_is_not_ok_when_its_specification_is_not(tmp_path, capsys):
    spec = 'System "S".\nLayer count is 80.\n'  # `inference` is not imported
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    path = tmp_path / "x.eval.vse"
    profile = 'Profile "P" for "S".\nBaseline "B":\n  Layer count is 80 GB.\n'
    path.write_text(profile, encoding="utf-8")
    assert main(["check", str(path)]) == 1
    out = capsys.readouterr().out
    assert "x.vse has problems" in out and "suggestion: Run: vse check x.vse" in out
    assert out.endswith("x.eval.vse: 1 problem, 1 sentence not checked\n")


@pytest.mark.parametrize(
    "text",
    [
        "Layer count is 80 milliseconds/second.",
        "Layer count is 80 GPUs/GPU.",
        "Layer count is 3 prompt tokens/token.",
    ],
)
def test_a_ratio_is_not_a_plain_number(text):
    found = problem(text)
    assert found.cls == "TypeError" and "a number without a unit" in found.message


def test_function_words_have_a_capital_only_at_the_start():
    world = WORLD + 'Pool "Is":\n  Contains 2 workers.\nPool "In":\n  Contains 2 workers.\n'
    assert compile_text(world + "Layer count Is 80.").parsed[-1].tree is None
    assert problem('Applies to "Interactive" In "ProductionMix".', world).cls == "NoParse"


def test_are_is_an_attempt_and_the_end_is_marked():
    assert problem("Client retries are the queue.").cls == "NoParse"
    found = problem("Layer count is.")
    assert (found.span.column, found.span.end_column) == (13, 15)


@pytest.mark.parametrize(
    "kind",
    ["Flow", "Policy", "Termination", "Concurrency", "Invariant", "Liveness", "Scenario",
     "Dependency", "Regression"],
)  # fmt: skip
def test_blocks_of_later_milestones_are_pending(kind):
    result = compile_text(f'{WORLD}{kind} "Z":\n  Layer count is the queue.')
    assert result.ok and result.pending == 1


def test_diagnostics_are_in_document_order():
    text = 'Layer count is.\nApplies to "Nope".\nPool "two":\n  Contains 2 workers.'
    lines = [d.span.line for d in compile_text(WORLD + text).diagnostics]
    assert len(lines) == 3 and lines == sorted(lines)

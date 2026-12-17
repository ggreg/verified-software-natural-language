"""Vocabulary modules: SPEC.md section 9 and issue #31."""

import json
import re
from pathlib import Path

import pytest

from vse import highlight, layout, units
from vse.modules import (
    CORE,
    SHIPPED,
    Collision,
    Cycle,
    InvalidModule,
    UnknownModule,
    Vocabulary,
    find_module,
    split_words,
)

ROOT = Path(__file__).parent.parent
SHIPPED_IMPORTS = [(name, "0.4") for name in ("performance", "systems", "inference")]
VOCABULARY = Vocabulary(SHIPPED_IMPORTS)
FORMS = json.loads((ROOT / "conformance" / "forms.json").read_text(encoding="utf-8"))


def write(directory, name, body, version="1.0", head=""):
    text = f'name = "{name}"\nversion = "{version}"\n{head}\n{body}\n'
    (directory / f"{name}-{version}.toml").write_text(text, encoding="utf-8")


def load(directory, *names):
    return Vocabulary([(name, "1.0") for name in names], directory)


def classes(vocabulary, text):
    return {term.cls for term in vocabulary.terms.get(split_words(text), ())}


# ---------------------------------------------------------------------------
# The shipped modules


def test_the_four_modules_load_alone_and_together():
    assert sorted(p.name for p in SHIPPED.glob("*.toml")) == [
        f"{name}-0.4.toml" for name in ("core", "inference", "performance", "systems")
    ]
    for pair in SHIPPED_IMPORTS:
        Vocabulary([pair])
    assert VOCABULARY.imported == ["core", "performance", "systems", "inference"]


def test_core_is_always_imported_and_may_be_named():
    assert Vocabulary().imported == ["core"]
    assert Vocabulary([CORE]).imported == ["core"]


def test_a_required_module_does_not_add_its_terms():
    only = Vocabulary([("inference", "0.4")])
    assert "systems" in only.modules
    assert classes(only, "TTFT") == {"MEASURE"}
    assert not classes(only, "autoscaler")
    with pytest.raises(units.UnitError):
        only.registry.lookup("replicas")


def test_forms_have_the_classes_of_the_productions():
    assert classes(VOCABULARY, "uses") == {"VERB"}
    assert classes(VOCABULARY, "shared by") == {"VERB"}
    assert classes(VOCABULARY, "belong to") == {"VERB-BASE"}
    assert classes(VOCABULARY, "workers") == {"TYPE", "UNIT"}
    assert classes(VOCABULARY, "Disabled") == {"SYMBOL"}
    assert classes(VOCABULARY, "interval-weighted p99") == {"AGGREGATE"}
    assert classes(VOCABULARY, "offered") == {"QUALIFIER"}
    assert classes(VOCABULARY, "transfers") == {"TYPE", "VERB"}
    assert classes(VOCABULARY, "at least") == {"FUNCTION"}


def test_the_registry_has_the_counts_of_spec_section_7():
    for text in ("requests", "tokens", "GPUs", "workers", "replicas", "prompt tokens"):
        mine, standard = VOCABULARY.registry.lookup(text), units.standard_registry().lookup(text)
        assert (mine.factor, mine.dimension) == (standard.factor, standard.dimension)
    general = units.quantity(VOCABULARY.registry, "2048", ["tokens"])
    VOCABULARY.registry.narrow(general, VOCABULARY.registry.lookup("prompt tokens"))
    assert str(units.quantity(VOCABULARY.registry, "5", ["USD"])) == "5 USD"


def test_the_highlighter_and_core_agree_on_function_words():
    words = VOCABULARY.modules["core"].words
    assert set(highlight.MODALS) == set(words["modal"])
    assert set(highlight.REJECTED) <= set(words["rejected"])
    every = {word for values in words.values() for word in values}
    assert set(highlight.FUNCTION_WORDS) <= every


def test_the_highlighter_knows_the_entity_types_of_spec_section_9():
    kinds = {k.lower() for k in highlight.DECLARED_KINDS}
    spec = (ROOT / "SPEC.md").read_text(encoding="utf-8")
    row = re.search(r"\| `systems` \| [^:|]*: ([^.]*)\.", spec).group(1)
    for noun in [n.strip().lower() for n in row.split(",")]:
        assert noun in kinds
        assert "TYPE" in classes(VOCABULARY, noun)


# ---------------------------------------------------------------------------
# Every word of the examples


FIXED_HEADER_WORDS = {
    "System", "Import", "version", "Reference", "Profile", "Workload", "Scenario", "Flow",
    "Concurrency", "Policy", "Dependency", "Contract", "Invariant", "Liveness", "Regression",
    "Termination", "Measurement", "Experiment", "Evaluation", "Baseline", "Binding",
}  # fmt: skip


def items_of(text):
    return [i for i in layout.walk(layout.parse(text)) if i.kind != "note"]


def declared_names(items):
    """Quoted names, split into words: a name may also be written bare (SPEC.md 5.3)."""
    return {split_words(t.text.strip('"')) for i in items for t in i.tokens if t.kind == "STRING"}


def defined_terms(items):
    """Terms that S6 sentences define: the words before `equals`, or before `of`."""
    out = set()
    for item in items:
        words = [t.text for t in item.tokens]
        if "equals" in words:
            left = words[: words.index("equals")]
            left = left[: left.index("of")] if "of" in left else left
            out.add(tuple(left[1:] if left[0] in ("The", "the") else left))
    return out


def segment(item, vocabulary, extra):
    """[(words, classes)] by longest match. Classes are empty for an unknown word."""
    tokens, at, out = item.tokens, 0, []
    while at < len(tokens):
        token = tokens[at]
        if token.kind != "WORD":
            out.append(((token.text,), {token.kind}))
            at += 1
            continue
        unit = vocabulary.registry.parse([t.text for t in tokens[at:]])
        found = None
        for n in range(len(tokens) - at, 0, -1):
            words = tuple(t.text for t in tokens[at : at + n])
            lowered = (words[0][0].lower() + words[0][1:], *words[1:])
            for candidate in (words, lowered) if at == 0 else (words,):
                readings = {t.cls for t in vocabulary.terms.get(candidate, ())}
                readings |= extra.get(candidate, set())
                if unit and n <= unit[1]:
                    readings.add("UNIT")
                if n == 1 and words[0].lower() in units.NUMBER_WORDS:
                    readings.add("NUMBER")
                if n == 1 and highlight.VARIABLE.fullmatch(words[0]):
                    readings.add("VAR")
                if n == 1 and at == 0 and words[0] in FIXED_HEADER_WORDS:
                    readings.add("KIND")
                if readings and found is None:
                    found = (words, readings)
            if found:
                break
        out.append(found or ((token.text,), set()))
        at += len(out[-1][0])
    return out


def extra_terms(*item_lists):
    extra = {("for",): {"FUNCTION"}, ("version",): {"FUNCTION"}}
    for items in item_lists:
        for words in declared_names(items):
            extra.setdefault(words, set()).add("REF")
        for words in defined_terms(items):
            extra.setdefault(words, set()).add("TERM")
    return extra


EXAMPLES = {p: items_of((ROOT / p).read_text(encoding="utf-8")) for p in FORMS["files"]}
EXTRA = extra_terms(*EXAMPLES.values())


@pytest.mark.parametrize("path", sorted(EXAMPLES))
def test_every_word_of_the_examples_is_known(path):
    unknown = {
        words[0]: item.line
        for item in EXAMPLES[path]
        for words, found in segment(item, VOCABULARY, EXTRA)
        if not found
    }
    assert unknown == {}


M1_LISTINGS = [name for name in FORMS["listings"] if name != "listings/00.txt"]


@pytest.mark.parametrize("name", M1_LISTINGS)
def test_every_word_of_the_m1_listings_is_known(name):
    # Listing 00 is left out: it states rules about the notation itself, in free prose.
    items = items_of((ROOT / "conformance" / name).read_text(encoding="utf-8"))
    context = items_of(FORMS["listings"][name].get("context", ""))
    extra = extra_terms(items, context)
    unknown = [w for i in items for w, found in segment(i, VOCABULARY, extra) if not found]
    assert unknown == []


def sentences(form):
    """(text, segments) of the example sentences that forms.json gives this form."""
    out = []
    for path, entries in FORMS["files"].items():
        lines = {e["line"] for e in entries if e["form"] == form}
        for item in EXAMPLES[path]:
            if item.line in lines:
                out.append((item.words(), segment(item, VOCABULARY, EXTRA)))
    assert out
    return out


def test_s1_sentences_begin_with_an_attribute_that_takes_their_value():
    for text, found in sentences("S1"):
        attribute, copula = found[0], found[1]
        assert "ATTRIBUTE" in attribute[1], text
        assert copula[0] in (("is",), ("are",)), text
        words = (attribute[0][0][0].lower() + attribute[0][0][1:], *attribute[0][1:])
        readings = VOCABULARY.terms.get(attribute[0]) or VOCABULARY.terms[words]
        entry = next(t.entry for t in readings if t.cls == "ATTRIBUTE")
        value = [w for words, _ in found[2:] for w in words]
        if found[2][1] == {"NUMBER"}:
            given = units.quantity(VOCABULARY.registry, value[0], value[1:])
            wanted = entry.fields["value"]
            unit = units.ONE if wanted == "number" else VOCABULARY.registry.lookup(wanted)
            VOCABULARY.registry.narrow(given, unit)  # raises when the unit does not fit
        else:
            assert value[0] in entry.fields["symbols"], text


def test_the_other_m1_sentences_have_the_classes_their_form_needs():
    needs = {
        "S2": {"VERB"},
        "declaration": {"VERB"},
        "S3": {"MEASURE", "TERM"},
        "S4": {"QUALIFIER"},
        "S5": {"VERB-BASE"},
        "S6": {"TERM"},
    }
    for form, wanted in needs.items():
        for text, found in sentences(form):
            assert any(wanted & readings for _, readings in found), (form, text)


def test_imperatives_in_entity_blocks_begin_with_a_base_verb():
    # SPEC.md 6.4: this is what makes them Unsupported and not NoParse.
    checked = 0
    for item in EXAMPLES["examples/inference-platform.vse"]:
        if item.kind == "block" and item.tokens[0].text in ("Queue", "Scheduler"):
            for child in item.children:
                assert "VERB-BASE" in segment(child, VOCABULARY, EXTRA)[0][1], child.words()
                checked += 1
    assert checked == 13


# ---------------------------------------------------------------------------
# Finding a module


def test_a_version_is_pinned():
    with pytest.raises(UnknownModule, match="version '0.5'; version 0.4 is available"):
        Vocabulary([("inference", "0.5")])
    with pytest.raises(UnknownModule, match="no module 'games'"):
        Vocabulary([("games", "1.0")])


@pytest.mark.parametrize(
    ("name", "version"),
    [("../core", "0.4"), ("a/b", "1.0"), ("Core", "0.4"), ("core", "../0.4"), ("", "1"), ("a", "")],
)
def test_an_import_cannot_leave_the_module_directory(name, version, tmp_path):
    with pytest.raises(UnknownModule, match="is not a module name and version"):
        find_module(name, version, tmp_path)


def test_a_user_module_is_read_from_the_given_directory(tmp_path):
    write(
        tmp_path,
        "games",
        '[type]\nplayer = { plural = "players", count = true, definition = "A {client}." }',
    )
    vocabulary = load(tmp_path, "games")
    assert classes(vocabulary, "players") == {"TYPE", "UNIT"}
    assert vocabulary.registry.lookup("players").symbol == "players"


def test_a_user_module_cannot_replace_a_shipped_one(tmp_path):
    write(tmp_path, "systems", "", version="9.0")
    with pytest.raises(UnknownModule, match="version 0.4 is available"):
        Vocabulary([("systems", "9.0")], tmp_path)


def test_one_module_has_one_version(tmp_path):
    write(tmp_path, "base", "")
    write(tmp_path, "base", "", version="2.0")
    write(tmp_path, "user", "", head='requires = { base = "2.0" }')
    with pytest.raises(Collision, match="needed in version 1.0 and 2.0"):
        load(tmp_path, "base", "user")
    with pytest.raises(Collision, match="imported twice"):
        load(tmp_path, "base", "base")


# ---------------------------------------------------------------------------
# Collisions and cycles


def test_two_imports_with_one_term_collide(tmp_path):
    write(tmp_path, "one", '[type]\ncart = { plural = "carts", definition = "x" }')
    write(tmp_path, "two", '[type]\nwagon = { plural = "carts", definition = "x" }')
    load(tmp_path, "one")
    load(tmp_path, "two")
    with pytest.raises(Collision, match="'carts' is a form of type 'cart' .* and of type 'wagon'"):
        load(tmp_path, "one", "two")


def test_one_word_may_have_two_classes(tmp_path):
    write(
        tmp_path,
        "shop",
        '[type]\norder = { definition = "x" }\n'
        '[verb]\norder = { finite = "orders", subject = ["entity"], definition = "x" }',
    )
    assert classes(load(tmp_path, "shop"), "order") == {"TYPE", "VERB-BASE"}


def test_a_term_cannot_be_a_function_word(tmp_path):
    write(tmp_path, "bad", '[type]\nmust = { definition = "x" }')
    with pytest.raises(Collision, match="'must' is a function word"):
        load(tmp_path, "bad")


def test_a_module_cannot_redefine_a_core_unit(tmp_path):
    write(tmp_path, "bad", '[unit]\nGB = { definition = "x" }')
    with pytest.raises(Collision, match="already defined"):
        load(tmp_path, "bad")


@pytest.mark.parametrize(
    "body",
    [
        '[type]\na1 = { definition = "{a1}" }',
        '[type]\na1 = { definition = "{b1}" }\nb1 = { definition = "{c1}" }\n'
        'c1 = { definition = "{a1}" }',
        '[type]\na1 = { is = "b1", definition = "x" }\nb1 = { is = "a1", definition = "x" }',
        '[type]\na1 = { is = "b1", count = true, definition = "x" }\n'
        'b1 = { is = "a1", count = true, definition = "x" }',
        '[type]\na1 = { definition = "{b1}" }\n'
        '[measure]\nb1 = { of = ["a1"], value = "seconds", definition = "{a1}" }',
    ],
)
def test_a_circular_definition_is_rejected(tmp_path, body):
    write(tmp_path, "loop", body)
    with pytest.raises(Cycle, match="circular: .*a1"):
        load(tmp_path, "loop")


def test_modules_cannot_require_each_other(tmp_path):
    write(tmp_path, "one", "", head='requires = { two = "1.0" }')
    write(tmp_path, "two", "", head='requires = { one = "1.0" }')
    with pytest.raises(Cycle, match="one -> two -> one"):
        load(tmp_path, "one")


def test_a_shared_definition_is_not_a_cycle(tmp_path):
    write(
        tmp_path,
        "diamond",
        '[type]\na1 = { definition = "{b1} {c1}" }\nb1 = { definition = "{d1}" }\n'
        'c1 = { definition = "{d1}" }\nd1 = { definition = "x" }',
    )
    load(tmp_path, "diamond")


# ---------------------------------------------------------------------------
# The file format


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("[type", "bad:"),
        ('[noun]\nx1 = { definition = "x" }', "unknown kind 'noun'"),
        ("[type]\nx1 = {}", "no field 'definition'"),
        ('[type]\nx1 = { definition = " " }', "'definition' is empty"),
        ('[type]\nx1 = { definition = "x", colour = "red" }', "unknown field 'colour'"),
        ('[type]\nx1 = { definition = "x", count = "yes" }', "'count' must be a bool"),
        ('[type]\n"x  1" = { definition = "x" }', "is not a sequence of words"),
        ('[type]\n"x/y" = { definition = "x" }', "is not a sequence of words"),
        ('[type]\nx1 = { definition = "{y1}" }', "'y1' is not defined"),
        ('[type]\nx1 = { definition = "{request}" }', "write type:request, verb:request"),
        ('[attribute]\nx1 = { of = ["entity"], definition = "x" }', "either 'value' or 'symbols'"),
        ('[attribute]\nx1 = { of = [], value = "number", definition = "x" }', "at least one"),
        ('[measure]\nx1 = { of = ["y1"], value = "seconds", definition = "x" }', "type 'y1'"),
        ('[measure]\nx1 = { of = ["entity"], value = "jiffies", definition = "x" }', "not a unit"),
        ('[verb]\nx1 = { subject = ["entity"], definition = "x" }', "no field 'finite'"),
        (
            '[verb]\nx1 = { finite = "x2", subject = ["entity"], prepositions = { near = "entity" }'
            ', definition = "x" }',
            "'near' is not a preposition",
        ),
        ('[words]\nmodal = ["ought"]', "only the core module"),
    ],
)
def test_a_malformed_module_is_rejected(tmp_path, body, message):
    write(tmp_path, "bad", body)
    with pytest.raises(InvalidModule, match=re.escape(message)):
        load(tmp_path, "bad")


def test_the_file_must_declare_its_own_name(tmp_path):
    (tmp_path / "one-1.0.toml").write_text('name = "two"\nversion = "1.0"\n', encoding="utf-8")
    with pytest.raises(InvalidModule, match="another name or version"):
        load(tmp_path, "one")

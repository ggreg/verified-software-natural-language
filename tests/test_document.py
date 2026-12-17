"""Document structure: SPEC.md sections 5.1 and 5.2, issue #32."""

import json
from pathlib import Path
from random import Random

import pytest

from vse import highlight, layout
from vse.cli import main
from vse.compile import Result
from vse.document import PROFILE, PROFILE_KINDS, SPECIFICATION, SPECIFICATION_KINDS, build

ROOT = Path(__file__).parent.parent
FORMS = json.loads((ROOT / "conformance" / "forms.json").read_text(encoding="utf-8"))
IMPORTS = "".join(
    f'Import "{name}" version "0.4".\n' for name in ("performance", "systems", "inference")
)
SPEC = Path("a.vse")
EVAL = Path("a.eval.vse")


def structure(text, path=None):
    """The result of the first two stages. Later stages have their own tests."""
    try:
        items = layout.parse(text)
    except layout.LayoutError:
        return Result()
    tree, diagnostics = build(items, path)
    return Result(items, diagnostics, tree)


def problems(text, path=None):
    return [(d.cls, d.span.line, d.message) for d in structure(text, path).diagnostics]


def only(text, path=None):
    found = problems(text, path)
    assert len(found) == 1, found
    return found[0]


def nodes(text, path=None):
    result = structure(text, path)
    assert result.ok, result.diagnostics
    return list(result.document.walk())


# ---------------------------------------------------------------------------
# The examples and the corpus


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_the_examples_have_the_forms_of_the_corpus(path):
    result = structure((ROOT / path).read_text(encoding="utf-8"), ROOT / path)
    assert result.diagnostics == []
    structural = {"root", "import", "header", "declaration", "note"}
    expected = [e["form"] if e["form"] in structural else None for e in FORMS["files"][path]]
    assert [n.form for n in result.document.walk()] == expected


def test_the_example_tree_has_kinds_names_and_bindings():
    path = ROOT / "examples/inference-platform.vse"
    document = structure(path.read_text(encoding="utf-8"), path).document
    assert (document.layer, document.root.name) == (SPECIFICATION, "InferencePlatform")
    flow = next(n for n in document.nodes if n.kind == "Flow")
    assert (flow.name, flow.variable) == ("Generate", ("request", "R"))
    assert [c.kind for c in flow.children if c.form == "header"] == ["Repeat", "On"]
    workload = next(n for n in document.nodes if n.kind == "Workload")
    assert [(c.kind, c.name) for c in workload.children if c.form == "header"] == [
        ("request class", "Interactive"),
        ("request class", "LongContext"),
    ]
    tenant = next(n for n in document.nodes if n.form == "declaration")
    assert (tenant.kind, tenant.name) == ("tenant", "InteractiveTenant")
    assert [t.text for t in tenant.body] == ["uses", "request", "class", '"Interactive"']
    assert document.vocabulary.imported == ["core", "performance", "systems", "inference"]


def test_the_profile_names_its_system():
    path = ROOT / "examples/inference-platform.eval.vse"
    document = structure(path.read_text(encoding="utf-8"), path).document
    assert document.layer == PROFILE
    assert (document.root.name, document.root.target) == (
        "InferenceEvaluation",
        "InferencePlatform",
    )


@pytest.mark.parametrize("name", sorted(FORMS["listings"]))
def test_the_m1_listings_have_no_structural_problem(name):
    text = (ROOT / "conformance" / name).read_text(encoding="utf-8")
    context = FORMS["listings"][name].get("context", "")
    found = problems(f"{context}\n{text}")
    if name == "listings/00.txt":  # it has no Import, so its type nouns are unknown
        assert found and all("which is not imported" in message for _, _, message in found)
    else:
        assert found == []


def test_the_highlighter_knows_every_block_kind():
    assert set(SPECIFICATION_KINDS + PROFILE_KINDS) <= highlight.DECLARED_KINDS


# ---------------------------------------------------------------------------
# Every header form


@pytest.mark.parametrize("kind", SPECIFICATION_KINDS)
def test_specification_kinds(kind):
    text = f'{kind} "N":\n  Layer count is 80.'
    assert nodes(text, SPEC)[0].kind == kind
    cls, _, message = only(text, EVAL)
    assert cls == "NoParse" and "belongs in a specification" in message


@pytest.mark.parametrize("kind", PROFILE_KINDS)
def test_profile_kinds(kind):
    text = f'{kind} "N":\n  Warmup duration is 5 minutes.'
    assert nodes(text, EVAL)[0].kind == kind
    cls, _, message = only(text, SPEC)
    assert cls == "NoParse" and "belongs in an evaluation profile" in message


@pytest.mark.parametrize("kind", SPECIFICATION_KINDS + PROFILE_KINDS)
def test_a_block_kind_needs_a_name_and_nothing_after_it(kind):
    path = EVAL if kind in PROFILE_KINDS else SPEC
    assert "needs a name in quotes" in only(f"{kind}:\n  Complete R.", path)[2]
    assert only(f'{kind} "N" for now:\n  Complete R.', path)[0] == "NoParse"
    assert "followed by a colon" in only(f'{kind} "N".', path)[2]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("Behavior", "Flow"),
        ("Performance", "Contract"),
        ("Scalability", "Contract"),
        ("Benchmark", "Experiment"),
    ],
)
def test_a_removed_header_names_its_replacement(old, new):
    for header in (f'{old} "N"', old):
        [diagnostic] = structure(f"{header}:\n  Complete R.").diagnostics
        assert diagnostic.cls == "NoParse" and f"use {new}" in diagnostic.message
        if new == "Experiment":  # it belongs in the other layer
            assert ".eval.vse" in diagnostic.suggestion
        elif '"' in header:
            assert diagnostic.suggestion == f'{new} "N":'
        else:
            assert diagnostic.suggestion == f"{new}:"


def test_a_removed_header_does_not_cause_errors_inside_it():
    text = 'Behavior "B" for each request R:\n  On cancellation of R:\n    Stop R.'
    assert "use Flow" in only(text)[2]


def test_entity_headers():
    text = IMPORTS + 'Request class "A":\n  Probability is 5 percent.\nGPU "G":\n  Type is Network.'
    assert [n.kind for n in nodes(text) if n.form == "header"] == ["request class", "GPU"]
    cls, _, message = only(IMPORTS + 'Pools "P":\n  Contains 2 workers.')
    assert cls == "NoParse" and "singular" in message
    assert only(IMPORTS + 'Widget "W":\n  Contains 2 workers.')[0] == "Incomplete"
    assert only(IMPORTS + 'Pool "P" of "Q":\n  Contains 2 workers.')[0] == "NoParse"
    assert only(IMPORTS + "Pool:\n  Contains 2 workers.")[0] == "NoParse"


def test_a_missing_import_is_suggested():
    [diagnostic] = structure('Pool "P":\n  Contains 2 workers.').diagnostics
    assert diagnostic.suggestion == 'Import "inference" version "0.4".'
    assert (diagnostic.span.column, diagnostic.span.end_column) == (1, 5)
    [diagnostic] = structure('Tenant "T" uses request class "C".').diagnostics
    assert diagnostic.suggestion == 'Import "systems" version "0.4".'


# ---------------------------------------------------------------------------
# Flows, handlers and loops


def test_flow_bindings():
    assert nodes('Flow "F":\n  Complete it.')[0].variable is None
    bound = nodes(IMPORTS + 'Flow "F" for each request class C1:\n  Complete C1.')[3]
    assert bound.variable == ("request class", "C1")
    for bad in ("for each request", "for each R", "for request R", "for each request A", "R"):
        assert only(f'Flow "F" {bad}:\n  Complete it.')[0] == "NoParse", bad
    assert only('Flow "F" for each widget W:\n  Complete W.')[0] == "Incomplete"


def test_handlers_may_nest_inside_a_flow():
    text = (
        'Flow "F" for each request R:\n  Repeat until the end of R:\n    On timeout of R:\n'
        "      Stop R."
    )
    assert [n.form for n in nodes(text)] == ["header", "header", "header", None]


def test_handlers_outside_a_flow():
    assert only("On timeout of R:\n  Stop R.")[0] == "Incomplete"
    assert only('Policy "P":\n  On timeout of R:\n    Stop R.')[0] == "Incomplete"
    assert only("Repeat until the end:\n  Stop R.")[0] == "NoParse"


def test_malformed_handlers():
    flow = 'Flow "F" for each request R:\n  '
    for bad in ("On", "Repeat", "Repeat until", "Repeat while R"):
        assert only(f"{flow}{bad}:\n    Stop R.")[0] == "NoParse", bad
    assert only('Flow "F":\n  On timeout of R:\n    Stop R.')[0] == "Incomplete"


# ---------------------------------------------------------------------------
# Roots and imports


def test_roots():
    assert only('System "A".\nSystem "B".')[1] == 2
    assert only('Profile "A" for "S".\nProfile "B" for "S".')[0] == "Conflict"
    assert only('System "A" now.')[0] == "NoParse"
    assert only('Profile "A".', EVAL)[0] == "NoParse"
    assert only('Contract "C":\n  System "A".')[0] == "NoParse"
    assert only('System "A":\n  Layer count is 80.')[0] == "NoParse"
    assert only("System.")[0] == "NoParse"
    assert nodes('Profile "A" for S.')[0].target == "S"


def test_the_file_name_decides_the_layer():
    assert "begins with System" in only('Profile "A" for "S".', SPEC)[2]
    assert "begins with Profile" in only('System "S".', EVAL)[2]
    assert structure('Profile "A" for "S".').document.layer == PROFILE
    assert structure("Layer count is 80.").document.layer == SPECIFICATION


def test_a_text_without_a_root_is_a_fragment():
    result = structure("Layer count is 80.")
    assert result.ok and result.document.root is None


def test_imports():
    assert only('Import "systems".')[0] == "NoParse"
    assert only("Import systems.")[0] == "NoParse"
    assert only('Contract "C":\n  Import "systems" version "0.4".')[0] == "NoParse"
    assert "after the System" in only('Import "systems" version "0.4".\nSystem "S".')[2]
    assert "its specification" in only('Import "systems" version "0.4".', EVAL)[2]
    twice = 'Import "systems" version "0.4".\n' * 2
    assert only(twice)[:2] == ("Conflict", 2)


def test_a_bad_import_does_not_hide_the_good_ones():
    found = problems('Import "nothing" version "1.0".\n' + IMPORTS + 'Pool "P":\n  Contains it.')
    assert [(cls, line) for cls, line, _ in found] == [("Incomplete", 1)]


def test_user_modules_are_found_next_to_the_file(tmp_path, capsys):
    (tmp_path / "modules").mkdir()
    (tmp_path / "modules" / "games-1.0.toml").write_text(
        'name = "games"\nversion = "1.0"\n[type]\nplayer = { definition = "A {client}." }\n',
        encoding="utf-8",
    )
    source = tmp_path / "game.vse"
    source.write_text(
        'System "G".\nImport "games" version "1.0".\nPlayer "P":\n  Contains it.\n',
        encoding="utf-8",
    )
    assert main(["check", str(source)]) == 0
    assert "ok, 4 items" in capsys.readouterr().out
    (tmp_path / "modules" / "games-1.0.toml").write_text("[", encoding="utf-8")
    assert main(["check", str(source)]) == 1
    assert "2:1: Incomplete: games:" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Declarations and recovery


def test_declarations():
    declared = nodes(IMPORTS + 'Tenant "T" uses request class "C".')[-1]
    assert (declared.form, declared.kind, declared.name) == ("declaration", "tenant", "T")
    assert only(IMPORTS + 'Tenant "T".')[0] == "NoParse"


@pytest.mark.parametrize(
    "text", ['Applies to "A" in "B".', 'Shared by "A" and "B".', '"A" uses "B".']
)
def test_sentences_that_begin_with_other_words_are_not_declarations(text):
    if text.startswith('"'):
        text = "Every request uses it. " + text
    assert nodes(IMPORTS + text)[-1].form is None


def test_every_problem_is_reported_in_source_order():
    text = (
        'Measurement "M":\n  Behavior "B":\n    Complete it.\n'
        'System "S".\nRepeat until the end:\n  Stop it.\nTenant "T".\n'
    )
    assert [line for _, line, _ in problems(text)] == [1, 2, 5, 7]


def test_deep_nesting_does_not_overflow():
    depth = 3000
    text = "\n".join(" " * n + f'Contract "C{n}":' for n in range(depth))
    result = structure(text + "\n" + " " * depth + "Layer count is 80.")
    assert result.ok and sum(1 for _ in result.document.walk()) == depth + 1


# ---------------------------------------------------------------------------
# Findings of the review of pull request 56


@pytest.mark.parametrize(
    "header",
    [
        "Flow",
        "Behavior",
        "Flow Generate for each request R",
        'Flow "F" for request R',
        'Flow "F" R',
    ],
)
def test_a_wrong_flow_header_is_reported_once(header):
    handlers = "  On timeout of R:\n    Stop R.\n  Repeat until the end of R:\n    Stop R."
    assert only(f"{header}:\n{handlers}")[:2] == ("NoParse", 1)
    assert only(f"{header}:\n{handlers}", EVAL)[:2] == ("NoParse", 1)


def test_a_misplaced_handler_is_reported_once():
    nested = "On timeout of R:\n  On failure of R:\n    Repeat until the end:\n      Stop R."
    assert only(nested)[:2] == ("Incomplete", 1)
    cls, line, message = only(nested, EVAL)
    assert (cls, line) == ("NoParse", 1) and "belongs in a Flow block" in message


def test_a_handler_sees_the_variables_of_every_enclosing_flow():
    text = (
        'Flow "F" for each request R:\n  Flow "G" for each client C:\n'
        "    On timeout of R:\n      Stop C."
    )
    assert problems(text) == []
    [diagnostic] = structure(text.replace("timeout of R", "timeout of Q")).diagnostics
    assert (diagnostic.span.line, diagnostic.span.column, diagnostic.span.end_column) == (3, 19, 20)
    assert "C or R" in diagnostic.suggestion


@pytest.mark.parametrize(
    "bad",
    [
        'Import "inference" version "0.3".',
        'Import "inference".',
        'Import "inference" version "0.4".\nSystem "S".',
    ],
)
def test_a_wrong_import_is_reported_once(bad):
    pools = 'Pool "P":\n  Contains it.\nPool "Q":\n  Contains it.'
    assert only(f"{bad}\n{pools}")[1] == 1


def test_a_missing_import_is_reported_once_per_module():
    text = 'Pool "P":\n  Contains it.\nWorker "W":\n  Contains it.\nGPU "G":\n  Contains it.'
    assert [line for _, line, _ in problems(text)] == [1, 5]


def test_items_may_share_a_line():
    assert problems('System "S". Import "systems" version "0.4".') == []
    assert "after the System" in only('Import "systems" version "0.4". System "S".')[2]


@pytest.mark.parametrize(
    "text",
    [
        'Behavior "B" for each request R:\n  On timeout of R:\n    Stop R.',
        'Flow "F" for each request R.',
    ],
)
def test_following_the_suggestion_fixes_the_problem(text):
    [diagnostic] = structure(text).diagnostics
    rest = text.partition("\n")[2] or "  Stop R."
    assert problems(f"{diagnostic.suggestion}\n{rest}") == []


def test_a_replacement_in_the_other_layer_is_said():
    [diagnostic] = structure('Performance "P":\n  Stop it.', EVAL).diagnostics
    assert "ends in .vse" in diagnostic.suggestion


@pytest.mark.parametrize("header", ['Note "x"', 'Import "systems"', "Import", 'Reference "R"'])
def test_fixed_words_that_open_no_named_block(header):
    assert only(f"{header}:\n  Stop it.")[0] == "NoParse"


def test_a_type_noun_inside_a_header_is_not_capitalized():
    assert only('Flow "F" for each Request R:\n  Stop R.')[0] == "Incomplete"


@pytest.mark.parametrize(
    ("target", "name"),
    [('"S"', "S"), ("S1a", "S1a"), ("the Session Store", "Session Store"), ('service "S"', "S")],
)
def test_profile_targets(target, name):
    assert nodes(f'Profile "P" for {target}.')[0].target == name


@pytest.mark.parametrize("target", ["every", "the", "80", '"A" "B"', ""])
def test_profile_targets_that_are_not_names(target):
    assert only(f'Profile "P" for {target}.')[0] == "NoParse"


@pytest.mark.parametrize("text", ["System S.", "Reference R.", "Profile P for S.", 'Behavior "B".'])
def test_roots_and_removed_kinds_do_not_pass_as_sentences(text):
    assert only(text)[0] == "NoParse"


def test_an_import_version_is_quoted():
    assert only('Import "systems" version 0.4.', SPEC)[0] == "NoParse"


def test_what_a_profile_may_hold():
    assert only('Reference "R".', EVAL)[0] == "NoParse"
    assert "only the block kinds" in only('Pool "P":\n  Contains it.', EVAL)[2]
    assert nodes('Workload class "C" is used.', EVAL)[0].form is None
    assert nodes('Request "C" is used.', EVAL)[0].form is None


def test_a_sentence_about_several_entities_is_not_a_declaration():
    assert nodes(IMPORTS + 'Pools "A" and "B" use it.')[-1].form is None


def test_structure_and_import_problems_are_sorted():
    text = 'Widget "W":\n  Stop it.\nImport "systems" version "0.3".\nSystem "S" now.'
    assert [line for _, line, _ in problems(text)] == [1, 3, 4]
    text = 'Contract:\n  Stop it.\nSystem "S" now.'
    assert [line for _, line, _ in problems(text)] == [1, 3]


def _module(directory, name, body, head=""):
    (directory / f"{name}-1.0.toml").write_text(
        f'name = "{name}"\nversion = "1.0"\n{head}\n{body}\n', encoding="utf-8"
    )


def test_import_classes(tmp_path):
    folder = tmp_path / "modules"
    folder.mkdir()
    path = tmp_path / "a.vse"
    _module(folder, "loop", '[type]\na1 = { definition = "{a1}" }')
    _module(folder, "cart", '[type]\ncart = { definition = "x" }')
    _module(folder, "shop", '[type]\ncart = { definition = "y" }')
    for n in range(50):
        _module(folder, f"m{n}", "", f'requires = {{ m{n + 1} = "1.0" }}')
    _module(folder, "m50", "")
    assert only('Import "loop" version "1.0".\nA1x "N":\n  Stop it.', path)[0] == "Incomplete"
    assert only('Import "m0" version "1.0".', path)[0] == "Incomplete"
    both = 'Import "cart" version "1.0".\nImport "shop" version "1.0".'
    assert only(both, path)[:2] == ("Conflict", 2)


def test_recombined_documents_never_raise():
    random = Random(56)
    lines = [
        line
        for name in ("inference-platform.vse", "inference-platform.eval.vse")
        for line in (ROOT / "examples" / name).read_text(encoding="utf-8").splitlines()
        if line and not line.startswith("  This") and not line.startswith("Note")
    ]
    heads = ["Flow", "On", "Repeat", "Import", "System", "Profile", "Behavior", "Note", "Pool", "R"]
    tails = ["", ' "N"', " for each request R", " until R", ' version "0.4"', " for S", " of Q"]
    parsed = 0
    for _ in range(1500):
        text = []
        for _ in range(random.randint(1, 6)):
            if random.random() < 0.3:
                text.append(random.choice(lines).strip())
            else:
                head = random.choice(heads) + random.choice(tails) + random.choice(tails)
                indent = " " * random.choice([0, 0, 2, 4])
                text.append(f"{indent}{head}{random.choice('.:')}")
        result = structure("\n".join(text), random.choice([None, SPEC, EVAL]))
        parsed += result.document is not None
    assert parsed > 200

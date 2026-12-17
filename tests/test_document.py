"""Document structure: SPEC.md sections 5.1 and 5.2, issue #32."""

import json
from pathlib import Path

import pytest

from vse import highlight
from vse.cli import main
from vse.compile import compile_text
from vse.document import PROFILE, PROFILE_KINDS, SPECIFICATION, SPECIFICATION_KINDS

ROOT = Path(__file__).parent.parent
FORMS = json.loads((ROOT / "conformance" / "forms.json").read_text(encoding="utf-8"))
IMPORTS = "".join(
    f'Import "{name}" version "0.4".\n' for name in ("performance", "systems", "inference")
)
SPEC = Path("a.vse")
EVAL = Path("a.eval.vse")


def problems(text, path=None):
    return [(d.cls, d.span.line, d.message) for d in compile_text(text, path).diagnostics]


def only(text, path=None):
    found = problems(text, path)
    assert len(found) == 1, found
    return found[0]


def nodes(text, path=None):
    result = compile_text(text, path)
    assert result.ok, result.diagnostics
    return list(result.document.walk())


# ---------------------------------------------------------------------------
# The examples and the corpus


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_the_examples_have_the_forms_of_the_corpus(path):
    result = compile_text((ROOT / path).read_text(encoding="utf-8"), ROOT / path)
    assert result.diagnostics == []
    structural = {"root", "import", "header", "declaration", "note"}
    expected = [e["form"] if e["form"] in structural else None for e in FORMS["files"][path]]
    assert [n.form for n in result.document.walk()] == expected


def test_the_example_tree_has_kinds_names_and_bindings():
    path = ROOT / "examples/inference-platform.vse"
    document = compile_text(path.read_text(encoding="utf-8"), path).document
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
    document = compile_text(path.read_text(encoding="utf-8"), path).document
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
        [diagnostic] = compile_text(f"{header}:\n  Complete R.").diagnostics
        assert diagnostic.cls == "NoParse" and f"use {new}" in diagnostic.message
        assert diagnostic.suggestion == f'{new} "N":'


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
    [diagnostic] = compile_text('Pool "P":\n  Contains 2 workers.').diagnostics
    assert diagnostic.suggestion == 'Import "inference" version "0.4".'
    assert (diagnostic.span.column, diagnostic.span.end_column) == (1, 5)
    [diagnostic] = compile_text('Tenant "T" uses request class "C".').diagnostics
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
    assert compile_text('Profile "A" for "S".').document.layer == PROFILE
    assert compile_text("Layer count is 80.").document.layer == SPECIFICATION


def test_a_text_without_a_root_is_a_fragment():
    result = compile_text("Layer count is 80.")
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
    result = compile_text(text + "\n" + " " * depth + "Layer count is 80.")
    assert result.ok and sum(1 for _ in result.document.walk()) == depth + 1

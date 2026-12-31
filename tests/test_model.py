"""The semantic model, its hash and `vse model`: SPEC.md section 8, issue #35."""

import hashlib
import json
import re
import time
from dataclasses import FrozenInstanceError
from fractions import Fraction
from pathlib import Path
from random import Random

import jsonschema
import pytest

from vse import serialize
from vse.cli import main
from vse.compile import compile_text, parse_text
from vse.model import build, canonical
from vse.serialize import canonical_json, content_hash, to_json
from vse.units import PERCENT, Quantity, Registry

ROOT = Path(__file__).parent.parent
FORMS = json.loads((ROOT / "conformance" / "forms.json").read_text(encoding="utf-8"))
SCHEMA = json.loads(serialize.SCHEMA.read_text(encoding="utf-8"))
IMPORTS = "".join(
    f'Import "{name}" version "0.4".\n' for name in ("performance", "systems", "inference")
)
MIX = """Workload "Mix":
  Arrival rate is 20 requests/second.
  Request class "A":
    Probability is 75 percent.
    Input length is 2048 tokens.
  Request class "B":
    Probability is 25 percent.
"""


def model(text, path=None, imports=IMPORTS):
    result = compile_text(imports + text, path)
    assert result.ok, result.diagnostics
    return result.model


def problem(text):
    result = compile_text(IMPORTS + text)
    assert len(result.diagnostics) == 1 and result.model is None, result.diagnostics
    return result.diagnostics[0]


def example(path):
    return (ROOT / path).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Done when


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_every_item_of_the_examples_is_in_the_model(path):
    """Each item is modeled once, or listed as unparsed. Only notes and imports are left out."""
    built = compile_text(example(path), ROOT / path).model
    lines = {
        "S1": [],
        "S2": [],
        "S3": [],
        "S4": [],
        "S5": [],
        "S6": [],
        "S7": [],
        "S9": [],
        "S16": [],
        "S17": [],
        "named": [],
        "later": [],
    }
    for entry in FORMS["files"][path]:
        form = entry["form"]
        if form in ("S1", "S2", "S3", "S4", "S5", "S6", "S7", "S9", "S16", "S17"):
            lines[form].append(entry["line"])
        elif form in ("root", "header", "declaration"):
            handler = entry["text"].startswith(("On ", "Repeat "))
            lines["later" if handler else "named"].append(entry["line"])
            if form == "declaration":
                lines["S2"].append(entry["line"])
        elif form not in ("import", "note"):
            lines["later"].append(entry["line"])

    def at(nodes):
        return sorted(n.source.span.line for n in nodes)

    assert at(built.attributes) == lines["S1"] and at(built.scopes) == lines["S16"]
    assert at(built.definitions) == lines["S6"] and at(built.edges) == lines["S17"]
    states = {"examples/inference-platform.vse": [205]}.get(path, [])  # S2 in an Invariant
    assert at(built.relations) == [n for n in lines["S2"] if n not in states]
    limits = [n for form in ("S3", "S4", "S5", "S7", "S9") for n in lines[form]]
    assert at(built.requirements) == sorted(limits + states)
    assert at(built.entities) == lines["named"] and at(built.unparsed) == sorted(lines["later"])
    ids = [
        n.id
        for n in (
            *built.entities,
            *built.attributes,
            *built.definitions,
            *built.edges,
            *built.relations,
            *built.requirements,
            *built.scopes,
            *built.unparsed,
        )
    ]
    assert len(set(ids)) == len(ids)


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_the_output_validates_against_the_schema(path, capsys):
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    assert main(["model", str(ROOT / path)]) == 0
    printed = json.loads(capsys.readouterr().out)
    jsonschema.validate(printed, SCHEMA, cls=jsonschema.Draft202012Validator)
    assert main(["model", "--hash", str(ROOT / path)]) == 0
    assert capsys.readouterr().out.strip() == printed["hash"]


def test_the_schema_is_strict():
    printed = {"hash": "0" * 64, **to_json(model(MIX))}
    jsonschema.validate(printed, SCHEMA)
    printed["entities"][0]["colour"] = "red"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(printed, SCHEMA)


def reformat(text):
    """Other indentation, blank lines and notes. The sentences stay the same."""
    lines = [re.sub(r"^ +", lambda m: m[0] * 2, line) for line in text.split("\n")]
    return "\n\nNote:\n  A remark.\n\n" + "\n".join(
        f"\n{line}" if line and not line.startswith(" ") else line for line in lines
    )


@pytest.mark.parametrize("path", sorted(FORMS["files"]))
def test_reformatting_leaves_the_hash_unchanged(path, tmp_path):
    for name in FORMS["files"]:
        (tmp_path / Path(name).name).write_text(reformat(example(name)), encoding="utf-8")
    copy = tmp_path / Path(path).name
    before = compile_text(example(path), ROOT / path).model
    after = compile_text(copy.read_text(encoding="utf-8"), copy).model
    assert before.attributes[0].source != after.attributes[0].source
    assert content_hash(before) == content_hash(after)


# ---------------------------------------------------------------------------
# Hash


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("20 requests/second", "1200 requests/minute"),
        ("20 requests/second", "20 requests per second"),
        ("2048 tokens", "2,048 prompt tokens"),
        ("75 percent", "75%"),
    ],
)
def test_two_ways_to_write_one_value_have_one_hash(old, new):
    assert old in MIX
    assert content_hash(model(MIX)) == content_hash(model(MIX.replace(old, new)))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("20 requests/second", "21 requests/second"),
        ('"Mix"', '"Other"'),
        ('"A"', '"C"'),
        ("    Input length is 2048 tokens.\n", ""),
        ("Arrival rate is 20 requests/second", "Every client uses 2 workers"),
    ],
)
def test_a_change_of_meaning_changes_the_hash(old, new):
    assert old in MIX
    assert content_hash(model(MIX)) != content_hash(model(MIX.replace(old, new)))


def test_a_sentence_that_is_not_parsed_counts_in_the_hash():
    one, two = (model(f"{MIX}Every client uses {n} workers.") for n in (2, 3))
    assert content_hash(one) != content_hash(two)
    flow = 'Flow "F" for each request R:\n  On {} of R:\n    Complete R.\n'
    one, two = (model(flow.format(event)) for event in ("cancellation", "failure"))
    assert content_hash(one) != content_hash(two)


def test_percent_and_a_number_differ():
    text = canonical_json(model(MIX))
    assert '"numerator":"75","unit":"percent"' in text


def test_a_module_counts_by_its_content(tmp_path):
    (tmp_path / "modules").mkdir()
    file = tmp_path / "modules" / "games-1.0.toml"
    body = 'name = "games"\nversion = "1.0"\n[type]\nplayer = { definition = "A person." }\n'
    hashes = []
    for text in (body, f"# remark\n{body}\n", body.replace("A person", "A client")):
        file.write_text(text, encoding="utf-8")
        games = model(
            'Player "P":\n  Uses it.', tmp_path / "a.vse", 'Import "games" version "1.0".\n'
        )
        hashes.append(content_hash(games))
    assert hashes[0] == hashes[1] != hashes[2]


def test_a_profile_hash_follows_its_specification(tmp_path):
    profile = 'Profile "P" for "S".\nMeasurement "M":\n  Warmup duration is 5 minutes.\n'
    hashes = []
    for mix in (MIX, MIX.replace("20 requests", "30 requests")):
        (tmp_path / "x.vse").write_text(f'System "S".\n{IMPORTS}{mix}', encoding="utf-8")
        built = model(profile, tmp_path / "x.eval.vse", "")
        assert built.specification.name == "S" and built.attributes[0].value.quantity.value == 300
        hashes.append(content_hash(built))
    assert hashes[0] != hashes[1]


# ---------------------------------------------------------------------------
# Nodes


def test_ids_are_paths_and_local():
    built = model(MIX)
    assert [a.id for a in built.attributes] == [
        'workload "Mix"/S1.1',
        'workload "Mix"/request class "A"/S1.1',
        'workload "Mix"/request class "A"/S1.2',
        'workload "Mix"/request class "B"/S1.1',
    ]
    longer = model(MIX.replace("    Input", "    Output length is 5 tokens.\n    Input"))
    assert longer.attributes[-1].id == built.attributes[-1].id
    two = model('Flow "F" for each request R:\n  On failure of R:\n    Complete R.\n'
                '  On cancellation of R:\n    Complete R.\n')  # fmt: skip
    assert [u.id for u in two.unparsed] == [
        'flow "F"/on.1/unparsed.1',
        'flow "F"/on.2/unparsed.1',
        'flow "F"/on.1',
        'flow "F"/on.2',
    ]


def test_nodes_are_immutable_and_exact():
    built = model('Model "M":\n  Layer count is 0.1.')
    assert built.attributes[0].value.quantity.value == Fraction(1, 10)
    with pytest.raises(FrozenInstanceError):
        built.attributes[0].owner = "x"


def test_an_attribute_belongs_to_its_block_or_to_the_named_owner():
    built = model(f'{MIX}Arrival process of "Mix" is ClosedLoop.')
    assert built.attributes[-1].owner == 'workload "Mix"'
    assert built.attributes[-1].id == "S1.1"


@pytest.mark.parametrize(
    ("text", "cls", "message"),
    [
        ("Layer count is 80.", "Incomplete", "nothing says what has the attribute"),
        ('Pool "P":\n  Layer count is 80.', "TypeError", "is an attribute of model, not of pool"),
        (f'{MIX}Layer count of "Mix" is 80.', "TypeError", "not of workload"),
        (
            'Workload "W":\n  Request class "A":\n    Arrival rate is 5 requests/second.',
            "TypeError",
            "not of request class",
        ),
        (
            f'{MIX}Arrival rate of "Mix" is 20 requests/second.',
            "Conflict",
            "is already stated on line 5",
        ),
    ],
)
def test_attributes_that_do_not_fit(text, cls, message):
    found = problem(text)
    assert found.cls == cls and message in found.message


def test_a_profile_cannot_change_its_specification(tmp_path):
    (tmp_path / "x.vse").write_text(f'System "S".\n{IMPORTS}{MIX}', encoding="utf-8")
    text = 'Profile "P" for "S".\nMeasurement "M":\n  Prefix reuse of "Mix" is Disabled.\n'
    [found] = compile_text(text, tmp_path / "x.eval.vse").diagnostics
    assert found.cls == "Conflict" and "a profile cannot set" in found.message


# ---------------------------------------------------------------------------
# Scopes and inheritance


def test_a_nested_block_inherits_the_scope_unless_it_has_its_own():
    built = model(
        f'{MIX}Contract "C":\n  Applies to "A" in "Mix".\n'
        '  Queue "Q":\n    Hold 5 requests.\n'
        '  Queue "R":\n    Applies to "Mix".\n    Queue "T":\n      Hold 5 requests.\n'
        'Contract "D":\n  Queue "U":\n    Hold 5 requests.\n'
    )
    scope = {e.name: e.scope for e in built.entities}
    assert scope["C"] == scope["Q"] == 'contract "C"/S16.1'
    assert scope["R"] == scope["T"] == 'contract "C"/queue "R"/S16.1'
    assert scope["D"] is None and scope["U"] is None
    first = built.scopes[0]
    assert first.request_class == 'workload "Mix"/request class "A"'
    assert first.depends_on == (first.request_class, 'workload "Mix"')


def test_a_scope_outside_a_block_holds_for_no_block():
    built = model(f'{MIX}Contract "C":\n  Every client uses it.\nApplies to "Mix".')
    assert built.scopes[0].block is None
    assert all(e.scope is None for e in built.entities)


def test_a_handler_has_the_scope_and_the_subject_of_its_flow():
    text = 'Flow "F" for each request R:\n  On failure of R:\n    Applies to "Mix".\n'
    scope = model(MIX + text).scopes[0]
    assert (scope.id, scope.block) == ('flow "F"/on.1/S16.1', 'flow "F"')


def test_a_one_line_declaration_contains_its_sentence():
    built = model(f'{MIX}Tenant "T" uses request class "A".')
    assert built.entities[-1].id == 'tenant "T"'
    assert built.relations[-1].id == 'tenant "T"/S2.1'


def test_canonical_units():
    minutes = Registry().lookup("minutes")
    assert str(canonical(Quantity(Fraction(2), minutes))) == "120 seconds"
    assert canonical(Quantity(Fraction(5), PERCENT)) == Quantity(Fraction(5), PERCENT)


def test_a_scenario_is_a_scope():
    text = 'Scenario "X":\n  Keep it.\nContract "C":\n  Applies to "X".'
    assert model(text).scopes[0].workload == 'scenario "X"'


@pytest.mark.parametrize(
    ("scope", "cls", "message"),
    [
        ('Applies to "A".', "Incomplete", "needs its workload"),
        ('Applies to "P".', "TypeError", 'pool "P" is not a workload'),
        ('Applies to "P" in "Mix".', "TypeError", 'pool "P" is not a class of requests'),
        ('Applies to "A" in "X".', "Incomplete", 'scenario "X" does not declare'),
        ('Applies to "A" in "P".', "TypeError", 'pool "P" is not a workload'),
        ('Applies to "A" in "Empty".', "Incomplete", "does not declare request class"),
        ('Applies to "Mix".\n  Evaluate under "Empty".', "Conflict", "already has a scope"),
    ],
)
def test_scopes_that_do_not_fit(scope, cls, message):
    world = (
        f'{MIX}Pool "P":\n  Contains 2 workers.\n'
        'Workload "Empty":\n  Arrival rate is 5 requests/second.\n'
        'Scenario "X":\n  Keep it.\n'
    )
    found = problem(f'{world}Contract "C":\n  {scope}')
    assert found.cls == cls and message in found.message


def test_a_class_without_its_workload_gets_a_rewrite():
    assert (
        problem(f'{MIX}Contract "C":\n  Applies to "A".').suggestion == 'Applies to "A" in "Mix".'
    )


# ---------------------------------------------------------------------------
# Probabilities


def test_class_probabilities_sum_to_exactly_100_percent():
    found = problem(MIX.replace("25 percent", "24.999 percent"))
    assert found.cls == "Conflict" and "sum to 99.999 percent" in found.message
    assert found.span.line == 4
    thirds = MIX.replace("75 percent", "33.3%").replace("25 percent", "66.7%")
    assert model(thirds)


def test_a_class_without_a_probability():
    found = problem(MIX.replace("    Probability is 25 percent", "    Output length is 5 tokens"))
    assert found.cls == "Incomplete" and 'request class "B" has no probability' in found.message
    none = re.sub(r"    Probability is \d+ percent", "    Output length is 5 tokens", MIX)
    assert model(none)


def test_workloads_are_summed_apart():
    assert model(MIX + MIX.replace('"Mix"', '"Two"').replace('"A"', '"C"').replace('"B"', '"D"'))


def test_one_mistake_is_not_also_a_wrong_sum():
    assert problem(MIX.replace("25 percent", "25 GB")).cls == "TypeError"


# ---------------------------------------------------------------------------
# Command


def test_model_command_needs_a_file_without_problems(tmp_path, capsys):
    path = tmp_path / "a.vse"
    path.write_text("Layer count is 80.", encoding="utf-8")
    assert main(["model", str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "Incomplete" in captured.err
    assert main(["model", str(tmp_path / "none.vse")]) == 2


# ---------------------------------------------------------------------------
# Findings of the review of pull request 60


def games(tmp_path, body, requires='requires = { performance = "0.4" }', name="games"):
    (tmp_path / "modules").mkdir(exist_ok=True)
    text = f'name = "{name}"\nversion = "1.0"\n{requires}\n{body}'
    (tmp_path / "modules" / f"{name}-1.0.toml").write_text(text, encoding="utf-8")
    return tmp_path / "a.vse"


GAMES = 'Import "games" version "1.0".\n'


def test_deep_nesting():
    text = "".join(f'{"  " * n}Queue "Q{n}":\n' for n in range(1500))
    built = model(f"{text}{'  ' * 1500}Hold 5 requests.")
    assert len(built.entities) == 1500 and built.unparsed[0].id.count("/") == 1500


def test_a_large_document_is_fast():
    part = MIX + 'Contract "C":\n  Applies to "A" in "Mix".\n'
    for name in ('"Mix"', '"A"', '"B"', '"C"'):
        part = part.replace(name, f'{name[:-1]}#"')
    text = "".join(part.replace("#", str(n)) for n in range(2000))
    parsed = parse_text(IMPORTS + text)
    started = time.perf_counter()
    built, found = build(parsed.document, parsed.names, parsed.parsed)
    assert not found and len(built.scopes) == 2000
    assert time.perf_counter() - started < 2


def test_a_class_is_known_when_its_module_is_only_required():
    text = 'Workload "W":\n  Request class "A":\n    Input length is 5 tokens.\nContract "C":\n  '
    only = 'Import "inference" version "0.4".\n'
    assert model(f'{text}Applies to "A" in "W".', imports=only).scopes
    [found] = compile_text(f'{only}{text}Applies to "A".').diagnostics
    assert found.cls == "Incomplete" and "needs its workload" in found.message


def test_a_class_belongs_to_the_nearest_workload():
    nested = """Workload "W":
  Request class "A":
    Probability is 50 percent.
  Queue "Q":
    Request class "B":
      Probability is {} percent.
"""
    assert model(nested.format(50))
    assert 'workload "W" sum to 90 percent' in problem(nested.format(40)).message
    found = problem('Request class "A":\n  Probability is 50 percent.')
    assert found.cls == "Incomplete" and "is in no workload" in found.message


def test_narrower_types_of_a_module(tmp_path):
    path = games(
        tmp_path,
        '[type]\n"priority class" = { is = "class", definition = "A class." }\n'
        '"batch workload" = { is = "workload", definition = "A workload." }\n',
    )
    text = 'Batch workload "W":\n  Request class "A":\n    Probability is 100 percent.\n'
    scoped = f'{text}Contract "C":\n  Applies to "A" in "W".'
    assert model(scoped, path, IMPORTS + GAMES).scopes[0].workload == 'batch workload "W"'
    other = f'{text}  Priority class "P":\n    Uses it.\n'
    [found] = compile_text(IMPORTS + GAMES + other, path).diagnostics
    assert found.cls == "Incomplete" and 'priority class "P" has no probability' in found.message


def test_a_probability_of_another_module_is_not_a_share(tmp_path):
    path = games(
        tmp_path,
        '[attribute]\nprobability = { of = ["entity"], value = "number", definition = "Odds." }\n',
        'requires = { inference = "0.4" }',
    )
    text = 'Workload "W":\n  Request class "A":\n    Probability is 0.3.\n'
    assert model(text, path, 'Import "inference" version "0.4".\n' + GAMES)


def test_the_system_of_a_profile_is_in_the_hash_without_a_file():
    one, two = (compile_text(f'Profile "P" for "{n}".').model for n in "ST")
    assert (one.evaluates, two.evaluates) == ("S", "T")
    assert content_hash(one) != content_hash(two)


def test_a_profile_reads_its_specification_as_the_command_does(tmp_path):
    (tmp_path / "x.vse").write_bytes(b'System "S".\rImport "systems" version "0.4".\r')
    [found] = compile_text('Profile "P" for "S".', tmp_path / "x.eval.vse").diagnostics
    assert "has a layout error" in found.message


def test_nodes_keep_what_the_sentence_says():
    text = (
        f'{MIX}Contract "C":\n  Evaluate under "Mix".\n  Tenant "T" uses request class "A".\n'
        'Flow "F" for each request R:\n  Complete R.\n'
    )
    built = model(text)
    by_name = {e.name: e for e in built.entities}
    assert to_json(built)["scopes"][0]["verb"] == built.scopes[0].verb == "evaluate under"
    assert by_name["T"].scope == by_name["C"].scope is not None
    assert by_name["F"].binds == ("request", "R") and by_name["C"].binds is None


def test_a_flow_is_not_a_workload():
    found = problem('Flow "F":\n  Complete it.\nContract "C":\n  Applies to "F".')
    assert found.cls == "TypeError" and 'flow "F" is not a workload' in found.message


def test_the_order_of_imports_does_not_count(tmp_path):
    for imports in (IMPORTS.splitlines(keepends=True), [GAMES, 'Import "arena" version "1.0".\n']):
        hashes = set()
        for order in (imports, imports[::-1]):
            for name in ("games", "arena"):
                body = f'[type]\n{name[:-1]}er = {{ definition = "One." }}\n'
                games(tmp_path, body, "", name)
            hashes.add(content_hash(model("", tmp_path / "a.vse", "".join(order))))
        assert len(hashes) == 1


def test_a_class_of_another_module_is_not_a_class_of_requests(tmp_path):
    path = games(tmp_path, '[type]\nclass = { definition = "A lesson." }\n', "")
    text = 'Workload "W":\n  Class "A":\n    Uses it.\nContract "C":\n  Applies to "A" in "W".'
    [found] = compile_text(GAMES + text, path).diagnostics
    assert found.cls == "TypeError" and "is not a class of requests" in found.message


def test_the_module_digest_ignores_order_and_sees_requirements(tmp_path):
    one = 'player = { definition = "A." }\n'
    two = 'arena = { definition = "B." }\n'
    hashes = []
    for body, requires in (
        (one + two, ""),
        (two + one, ""),
        (one + two, 'requires = { core = "0.4" }'),
    ):
        path = games(tmp_path, f"[type]\n{body}", requires)
        hashes.append(content_hash(model("", path, GAMES)))
    assert hashes[0] == hashes[1] != hashes[2]


def test_the_canonical_form_is_utf_8():
    built = model('Pool "Zürich":\n  Contains 2 workers.')
    assert 'pool \\"Zürich\\"' in canonical_json(built)
    assert content_hash(built) == hashlib.sha256(canonical_json(built).encode("utf-8")).hexdigest()


def test_a_conflicting_name_of_the_specification_is_not_reported_in_the_profile(tmp_path):
    spec = f'System "S".\n{IMPORTS}Pool "goodput":\n  Contains 2 workers.\n'
    (tmp_path / "x.vse").write_text(spec, encoding="utf-8")
    text = 'Profile "P" for "S".\nApplies to goodput.'
    [found] = compile_text(text, tmp_path / "x.eval.vse").diagnostics
    assert "x.vse has problems" in found.message


def test_recombined_documents_have_valid_models():
    random = Random(60)
    lines = [
        line.strip()
        for name in FORMS["files"]
        for line in example(name).splitlines()
        if line.strip().endswith((".", ":")) and not line.startswith(("Note", "  This", "System"))
    ]
    built = 0
    for _ in range(1000):
        # Half of the documents stand in a Flow. There a line of a later form is `Unsupported`
        # and the document keeps its model. At the top level it is `NoParse`.
        text, low = (['Flow "Recombined":'], 1) if random.random() < 0.5 else ([], 0)
        depth = low
        for line in random.choices(lines, k=random.randint(1, 5)):
            text.append("  " * depth + line)
            depth = depth + 1 if line.endswith(":") else random.randint(low, depth)
        result = compile_text(IMPORTS + WORLD + "\n".join(text))
        if result.model is not None:
            built += 1
            printed = {"hash": content_hash(result.model), **to_json(result.model)}
            VALIDATOR.validate(printed)
    assert built > 60


WORLD = """Workload "ProductionMix":
  Request class "Interactive":
    Output length is 5 tokens.
Pool "Prefill":
  Contains 2 workers.
"""
VALIDATOR = jsonschema.Draft202012Validator(SCHEMA)

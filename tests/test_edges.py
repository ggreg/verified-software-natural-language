"""Dependency edges and demand with multiplicity: form S17, issue #83."""

from pathlib import Path

import pytest

from vse.chains import to_json, to_text
from vse.compile import compile_text
from vse.derive import Gap, derivation

ROOT = Path(__file__).parent.parent
EXAMPLE = (ROOT / "examples" / "search-platform.vse").read_text(encoding="utf-8")
WORLD = """Import "performance" version "0.4".
Import "systems" version "0.4".
Service "A":
  Partition count is 4 partitions.
Service "B":
  Contains 2 replicas.
Database "D":
  Contains 2 replicas.
"""
LOAD = """Workload "W":
  Arrival rate is 100 requests/second.
  Class "X":
    Probability is 75 percent.
  Class "Y":
    Probability is 25 percent.
"""
READS = '\nThe demand of "D" equals read rate of "D".\n'
CALLS = '\nThe demand of "A" equals call rate of "A".\n'


def found(text, path=None):
    result = compile_text(text, path)
    assert result.ok, result.diagnostics
    return derivation(result.model, result.document.vocabulary)


def last(edges, before=LOAD, after=READS):
    lines = "".join(f"  {edge}\n" for edge in edges)
    return list(found(f'{WORLD}{before}Dependency "E":\n{lines}{after}').derived.values())[-1]


def rate(*edges, **more):
    value = last(edges, **more).value
    assert not isinstance(value, Gap), value
    return value.base


def reasons(*edges, **more):
    value = last(edges, **more).value
    assert isinstance(value, Gap), value
    return [(m.kind, m.name) for m in value.missing]


def edge(sentence):
    result = compile_text(f'{WORLD}Dependency "E":\n  {sentence}')
    assert result.ok, result.diagnostics
    return result.model.edges[0]


# Done when -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("partitions", "expected"),
    [(4, 7040), (6, 9560), (8, 12080), (10, 14600), (12, 17120), (16, 22160)],
)
def test_the_read_demand_of_x2(partitions, expected):
    text = EXAMPLE.replace("is 8 partitions", f"is {partitions} partitions")
    [demand] = found(text).derived.values()
    assert str(demand.value) == f"{expected:,} reads/second"
    assert len(demand.assumptions) == 2


def test_x2_without_retries():
    text = EXAMPLE.replace("is 8 partitions", "is 12 partitions")
    [demand] = found(text.replace("is 5 percent", "is 0 percent")).derived.values()
    assert demand.value.base == 16400
    text = text.replace("  Retry share is 5 percent.\n", "")
    [demand] = found(text).derived.values()
    assert demand.value.base == 16400
    assert demand.assumptions == ("The Dependency blocks state every read that requests cause.",)


def test_the_chain_of_x2_leads_to_its_sentences():
    derived = found(EXAMPLE)
    text = to_text(derived)
    for words in (
        "calls each partition of",
        "Retry share is 5",
        "Partition count is 8",
        "Arrival rate is 1,200",
        'calls of service "Shard" = 9,600 calls/second',
    ):
        assert words in text
    known = {given["id"] for given in to_json(derived)["inputs"]}
    assert all(i in known for given in to_json(derived)["inputs"] for i in given["inputs"])


# The form ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "times"),
    [("once", 1), ("exactly once", 1), ("twice", 2), ("3 times", 3), ("exactly three times", 3)],
)
def test_multiplicity(words, times):
    assert edge(f'Each request calls "A" {words}.').multiplicity == times


def test_the_payload_is_one_payload():
    network = 'Resource "N":\n  Type is Network.\n'
    texts = [f'Each request transfers {o} payload once through "N".' for o in ("the", "one")]
    models = [compile_text(f'{WORLD}{network}Dependency "E":\n  {t}').model for t in texts]
    assert models[0].edges == models[1].edges
    assert models[0].edges[0].destination == 'resource "N"'


def test_an_edge_depends_on_what_its_rate_needs():
    text = """Dependency "E":
  Each request calls each partition of "A" once.
  Each "A" call reads "D" once.
The demand of "D" equals read rate of "D".
"""
    model = compile_text(WORLD + text).model
    first, second = model.edges
    assert first.depends_on == ('service "A"', 'service "A"/S1.1')
    assert set(second.depends_on) == {'database "D"', 'service "A"', first.id}
    assert second.id in model.definitions[0].depends_on


# Rates ---------------------------------------------------------------------------------------


def test_edges_to_one_destination_add_up():
    assert rate('Each request reads "D" twice.', 'Each "X" request reads "D" once.') == 275


def test_a_class_has_its_share_of_the_requests():
    assert rate('Each offered "Y" request reads "D" 4 times.') == 100


def test_admitted_requests_are_an_assumption():
    derived = last(['Each admitted request reads "D" once.'])
    assert derived.value.base == 100
    assert "Every offered request is admitted." in derived.assumptions


def test_the_clause_in_front_is_an_assumption():
    derived = last(['In the failure-free scenario, each request reads "D" once.'])
    assert "The scenario is failure-free." in derived.assumptions


def test_repeated_calls_cause_reads_and_other_operations_do_not_repeat():
    retries = 'Retry share of "A" is 10 percent.\n'
    edges = 'Each request calls "A" once.', 'Each "A" call reads "D" once.'
    assert rate(*edges, before=LOAD + retries) == 110
    assert rate(*edges, before=LOAD + retries, after=CALLS) == 110


def test_another_workload_adds_nothing():
    other = LOAD.replace('"W"', '"V"').replace('"X"', '"P"').replace('"Y"', '"Q"')
    scoped = 'Contract "C":\n  Applies to "W".\n  The demand of "D" equals read rate of "D".\n'
    edges = 'Each "P" request reads "D" 7 times.', 'Each "X" request reads "D" once.'
    assert rate(*edges, before=LOAD + other, after=scoped) == 75


def test_what_is_missing_is_named():
    assert reasons('Each request calls "A" once.') == [("edge", "read")]
    assert reasons('Each successful request reads "D" once.') == [
        ("population", "successful requests")
    ]
    assert reasons('Each "A" call reads "D" once.') == [("population", "calls")]
    assert reasons('Each request reads "D" once.', before="") == [("owner", "arrival rate")]
    missing = [("attribute", "partition count")]
    assert reasons('Each request calls each partition of "B" once.',
                   'Each "B" call reads "D" once.') == missing  # fmt: skip
    after = "\nThe demand equals read rate multiplied by 2.\n"
    assert reasons('Each request reads "D" once.', after=after) == [("owner", "read rate")]


def test_a_relation_without_a_multiplicity_leaves_the_sum_open():
    assert reasons('Each request reads "D".') == [("times", "read")]
    assert reasons('Each request reads "D" once.', 'Each request reads "D".') == [("times", "read")]
    edges = (
        'Each request calls "A".',
        'Each request calls "A" once.',
        'Each "A" call reads "D" once.',
    )
    assert reasons(*edges) == [("times", "call")]


def test_an_edge_in_a_block_with_a_scope_holds_only_there():
    assert reasons('Applies to "W".', 'Each request reads "D" once.') == [("condition", "read")]


def test_a_class_scope_has_no_demand():
    after = (
        'Contract "C":\n  Applies to "X" in "W".\n  The demand of "D" equals read rate of "D".\n'
    )
    assert reasons('Each request reads "D" once.', after=after) == [("measure", "read rate")]


def test_a_long_chain_of_edges():
    names = [f"S{n}" for n in range(1500)]
    services = "".join(f'Service "{n}":\n  Contains 2 replicas.\n' for n in names)
    edges = [f'Each request calls "{names[0]}" once.']
    edges += [
        f'Each "{one}" call calls "{other}" once.'
        for one, other in zip(names, names[1:], strict=False)
    ]
    lines = "".join(f"  {e}\n" for e in reversed(edges))
    end = f'The demand of "{names[-1]}" equals call rate of "{names[-1]}".\n'
    derived = found(f'{WORLD}{LOAD}{services}Dependency "E":\n{lines}{end}')
    [demand] = derived.derived.values()
    assert demand.value.base == 100
    assert "Arrival rate is 100" in to_text(derived)


def test_a_cycle_names_its_members():
    text = 'Dependency "E":\n  Each "A" call calls "B" once.\n  Each "B" call calls "A" once.\n'
    text += '  Each request calls "A" once.\n  Each "B" call reads "D" once.\n'
    [problem] = compile_text(WORLD + text).diagnostics
    assert problem.cls == "Conflict" and "→" in problem.message


# Profiles ------------------------------------------------------------------------------------


def test_a_profile_sees_the_edges_of_its_specification(tmp_path):
    (tmp_path / "x.vse").write_text(EXAMPLE, encoding="utf-8")
    text = """Profile "P" for "SearchPlatform".
The measured demand of "IndexStore" equals read rate of "IndexStore".
"""
    path = tmp_path / "x.eval.vse"
    assert compile_text(text, path).ok
    values = [d.value.base for d in found(text, path).derived.values()]
    assert values == [12080, 10080]


# Found in the review of #94 --------------------------------------------------------------------

MODULE = """name = "mine"
version = "1.0"
requires = { systems = "0.4" }
[type]
"fetch" = { plural = "fetches", count = true, definition = "F." }
[attribute]
"request capacity" = { of = ["service"], value = "requests", definition = "C." }
[measure]
"fetch rate" = { of = ["entity"], value = "fetches/minute", demand = "fetch", assumes = "All.", definition = "R." }
[verb]
fetch = { finite = "fetches", passive = "fetched by", subject = ["entity"], object = ["entity"], definition = "V." }
"""  # noqa: E501


def fetched(tmp_path, *edges):
    (tmp_path / "modules").mkdir()
    (tmp_path / "modules" / "mine-1.0.toml").write_text(MODULE, encoding="utf-8")
    lines = "".join(f"  {edge}\n" for edge in edges)
    text = f'Import "mine" version "1.0".\n{WORLD}{LOAD}Request capacity of "A" is 6 requests.\n'
    text += f'Dependency "E":\n{lines}The demand of "D" equals fetch rate of "D".\n'
    text += 'The other demand of "A" equals fetch rate of "A".\n'
    return [d.value for d in found(text, tmp_path / "x.vse").derived.values()]


def test_a_demand_in_another_unit_is_converted(tmp_path):
    first, _ = fetched(tmp_path, 'Each request fetches "D" 3 times.')
    assert str(first) == "18,000 fetches/minute"


def test_parts_may_be_counted_in_a_unit_of_core(tmp_path):
    _, second = fetched(tmp_path, 'Each request fetches each request of "A" once.')
    assert str(second) == "36,000 fetches/minute"


def test_a_passive_relation_is_about_its_subject(tmp_path):
    edges = (
        'Each request fetches "D" once.',
        'Each request fetches "A" once.',
        '"D" fetched by "A".',
    )
    first, second = fetched(tmp_path, *edges)
    assert isinstance(first, Gap) and first.missing[0].kind == "times"
    assert not isinstance(second, Gap)


def test_what_another_workload_lacks_does_not_matter():
    other = LOAD.replace('"W"', '"V"').replace('"X"', '"P"').replace('"Y"', '"Q"')
    scoped = 'Contract "C":\n  Applies to "W".\n  ' + READS.strip()
    for edges in (
        ['Each successful "V" request reads "D" once.'],
        ['Each "V" request calls each partition of "B" once.', 'Each "B" call reads "D" once.'],
    ):
        edges.append('Each "W" request reads "D" once.')
        assert rate(*edges, before=LOAD + other, after=scoped) == 100


def test_a_class_without_a_workload_has_no_rate():
    alone = 'Class "Z":\n  Contains 2 replicas.\n'
    edges = 'Each "Z" request reads "D" 9 times.', 'Each request reads "D" once.'
    assert reasons(*edges, before=LOAD + alone) == [("population", "requests")]


@pytest.mark.parametrize("indent", ["  ", "    "])
def test_an_edge_inside_a_workload_or_a_class_holds_only_there(indent):
    nested = f'{indent}Dependency "N":\n{indent}  Each request reads "D" 5 times.\n'
    derived = found(WORLD + LOAD + nested + READS.lstrip())
    [demand] = derived.derived.values()
    assert [m.kind for m in demand.value.missing] == ["condition"]


def test_a_permission_leaves_the_sum_open_and_a_prohibition_does_not():
    once = 'Each request reads "D" once.'
    assert reasons(once, 'Each request may read "D".') == [("times", "read")]
    assert rate(once, 'No session may read "D".') == 100

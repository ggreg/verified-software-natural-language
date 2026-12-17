"""Forms S2 and S5, verb signatures and pronouns: SPEC.md 5.3, 6.1 and 6.4, issue #37."""

import json
import time

import jsonschema
import pytest

from vse import serialize
from vse.compile import compile_text
from vse.modules import shipped_modules
from vse.relations import Bound, Entities, Members, Same
from vse.serialize import content_hash, to_json

SCHEMA = json.loads(serialize.SCHEMA.read_text(encoding="utf-8"))
WORLD = (
    "".join(f'Import "{n}" version "0.4".\n' for n in ("performance", "systems", "inference"))
    + """Model "M1x":
  Layer count is 80.
Model "M2x":
  Layer count is 80.
Hardware "H100":
  GPU memory capacity is 80 GB.
Pool "Prefill":
  Tensor parallelism is 4.
Pool "Decode":
  Tensor parallelism is 4.
Resource "Fabric":
  Sustained payload budget is 40 GiB/second.
"""
)


def model(text):
    result = compile_text(WORLD + text)
    assert result.ok and result.pending == 0, result.diagnostics
    printed = {"hash": content_hash(result.model), **to_json(result.model)}
    jsonschema.validate(printed, SCHEMA, cls=jsonschema.Draft202012Validator)
    return result.model


def relation(text):
    return model(text).relations[-1].statement


def requirement(text):
    return model(text).requirements[-1]


def problem(text):
    result = compile_text(WORLD + text)
    assert len(result.diagnostics) == 1, result.diagnostics
    return result.diagnostics[0]


@pytest.mark.parametrize(
    ("words", "count"),
    [
        ("a worker", ("at least", 1)),
        ("2 workers", ("exactly", 2)),
        ("two workers", ("exactly", 2)),
        ("exactly 2 workers", ("exactly", 2)),
        ("at least 2 workers", ("at least", 2)),
        ("at most 2 workers", ("at most", 2)),
        ("more than 2 workers", ("more than", 2)),
        ("zero workers", ("exactly", 0)),
    ],
)
def test_cardinalities(words, count):
    found = relation(f"Every pool contains {words}.")
    assert found.subject.count is None and found.object.count == count


@pytest.mark.parametrize("word", ["Every", "Each", "Any", "A"])
def test_universal_subjects_have_one_meaning(word):
    text = "{} pool contains 2 workers."
    assert content_hash(model(text.format(word))) == content_hash(model(text.format("Every")))


@pytest.mark.parametrize("number", ["2.5", "50 percent"])
def test_a_cardinality_is_a_whole_number(number):
    assert problem(f"Every pool contains {number} workers.").cls == "NoParse"


def test_no_may_is_every_must_not():
    one = requirement("No operation may access a released block.")
    other = requirement("Every operation must not access a released block.")
    assert one.modality == "must not" and one.predicate == other.predicate
    assert one.predicate.object.of.qualifiers == (("core", "verb", "release"),)


@pytest.mark.parametrize("modality", ["must", "must not", "may"])
def test_modalities(modality):
    found = requirement(f'"Prefill" {modality} use "Fabric".')
    assert found.modality == modality
    assert found.depends_on == ('pool "Prefill"', 'resource "Fabric"')


def test_a_requirement_holds_in_the_scope_of_its_block():
    world = 'Workload "W":\n  Arrival rate is 5 requests/second.\n'
    body = 'Contract "C":\n  Applies to "W".\n  Every worker must serve a model.'
    found = requirement(world + body)
    assert found.scope == 'contract "C"/S16.1' and found.scope in found.depends_on
    assert requirement("Every worker must serve a model.").scope is None


def test_lists_and_passives():
    found = relation('Resource "Net":\n  Shared by "Prefill" and "Decode".')
    assert found.passive and found.subject == Entities(('resource "Net"',))
    assert found.object == Entities(('pool "Prefill"', 'pool "Decode"'))
    third = 'Pool "Third":\n  Tensor parallelism is 4.\n'
    long = relation(f'{third}"Fabric" shared by "Prefill", "Third" and "Decode".')
    assert long.object.ids == ('pool "Prefill"', 'pool "Third"', 'pool "Decode"')
    assert problem('"Fabric" shared by "Prefill" and "Prefill".').cls == "Conflict"
    # The signature is that of the active verb: pools share a resource.
    assert problem('"Prefill" shared by "Fabric".').cls == "TypeError"


def test_prepositions():
    found = relation("Each worker occupies 4 GPUs on one host.")
    [(word, where)] = found.arguments
    assert word == "on" and where.count == ("exactly", 1)
    assert (
        "does not take 'through'" in problem("Each worker occupies a GPU through a host.").message
    )
    assert problem("Each worker occupies a GPU on a queue.").cls == "TypeError"
    twice = problem("Each worker occupies a GPU on a host on one host.")
    assert twice.cls == "Conflict" and "twice" in twice.message


def test_every_type_that_a_shipped_verb_names_can_be_checked():
    vocabulary = compile_text(WORLD).document.vocabulary
    [noun] = vocabulary.nouns("worker")
    seen = 0
    for module in shipped_modules():
        for entry in module.entries:
            if entry.kind == "verb":
                names = [*entry.fields.get("prepositions", {}).values()]
                names += [*entry.fields.get("subject", ()), *entry.fields.get("object", ())]
                vocabulary.fits(entry, names, noun)
                seen += 1
    assert seen > 50


def test_of_type():
    found = relation('Each worker uses 4 GPUs of type "H100".')
    assert found.object.kind == 'hardware "H100"'
    wrong = problem('Each worker uses 4 GPUs of type "Prefill".')
    assert wrong.cls == "TypeError" and "is not a type of GPU" in wrong.message


def test_a_qualifier_must_describe_its_noun():
    assert problem("Every admitted worker uses a GPU.").cls == "TypeError"


# Number of objects -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "agrees"),
    [
        ('Each worker serves "M1x".', True),
        ("Each worker serves a model.", True),
        ("Each worker serves at least one model.", True),
        ("Each worker serves at most 2 models.", True),
        ("Each worker must serve exactly one model.", True),
        ("No worker may serve more than one model.", True),
        ("Each worker may serve 2 models.", False),
        ("Each worker may serve a model.", True),
        ('Each worker serves "M1x" and "M2x".', False),
        ("Each worker serves 2 models.", False),
        ("Each worker serves zero models.", False),
        ("Each worker serves at least 2 models.", False),
        ("Each worker serves at most zero models.", False),
        ("Each worker serves more than one model.", False),
        ("Each worker must serve 2 models.", False),
        ("Each worker uses 2 GPUs.", True),
        ('"M1x" served by 2 workers.', True),
    ],
)
def test_a_verb_with_one_object(text, agrees):
    if agrees:
        model(text)
    else:
        found = problem(text)
        assert (found.cls, found.message) == (
            "TypeError",
            "'serve' relates each subject to one object",
        )


# Subjects, pronouns and variables --------------------------------------------------------


def test_the_elided_subject_is_the_entity_of_the_block():
    found = relation('Pool "P":\n  Contains 2 workers.')
    assert found.subject == Entities(('pool "P"',))
    assert relation('Pool "P" contains 2 workers.') == found
    assert problem("Contains 2 workers.").cls == "Incomplete"
    assert problem('Contract "C":\n  Contains 2 workers.').cls == "Incomplete"
    assert problem('Resource "R1x":\n  Serves "M1x".').cls == "TypeError"


def test_a_pronoun_means_the_one_that_fits():
    ambiguous = problem('"Prefill" transfers a queue to it.')
    assert ambiguous.cls == "Ambiguous"
    assert 'can mean pool "Prefill" or the object' in ambiguous.message
    assert relation('"Prefill" uses it.') == relation('"Prefill" uses "Prefill".')
    assert relation("Every pool uses it.").object == Same("subject")
    # Only a resource can stand after `through`, and a model is none.
    none = problem('"M1x" transfers a model through it.')
    assert none.cls == "Incomplete" and "nothing before 'it'" in none.message
    only = relation('"M1x" transfers "Fabric" through it.')
    assert only.arguments == (("through", Entities(('resource "Fabric"',))),)


@pytest.mark.parametrize(
    "text",
    [
        'Pool "P" transfers a queue to it.',
        '"Prefill" transfers "Fabric" and "H100" through it.',
        'Each worker transfers 4 GPUs of type "H100" through it.',
        'Every "Prefill" worker uses it.',
        'Pool "P":\n  It transfers a queue to it.',
        'Flow "F" for each request R:\n  R transfers a queue to it.',
    ],
)
def test_every_name_before_a_pronoun_counts(text):
    assert problem(text).cls == "Ambiguous"


def test_a_pronoun_takes_the_member_of_a_list_that_fits():
    found = relation('"Prefill" transfers "Fabric" and "M1x" through it.')
    assert found.arguments == (("through", Entities(('resource "Fabric"',))),)


def test_one_entity_named_twice_is_not_ambiguous():
    found = relation('"Prefill" transfers "Prefill" to it.')
    assert found.arguments == (("to", Entities(('pool "Prefill"',))),)
    flow = relation('Flow "F" for each request R:\n  R transfers R to it.')
    assert flow.arguments == (("to", Bound('flow "F"', "R")),)


@pytest.mark.parametrize("word", ["It", "They", "That"])
def test_a_pronoun_does_not_mean_a_block_without_an_entity(word):
    found = problem(f'Contract "C":\n  {word} contains 2 workers.')
    assert found.cls == "Incomplete"
    assert relation(f'Pool "P":\n  {word} contains 2 workers.').subject.ids == ('pool "P"',)
    nested = 'Pool "P":\n  Contract "C":\n    It must contain 2 workers.'
    assert problem(nested).cls == "Incomplete"


def test_a_pronoun_without_an_earlier_name_means_the_block():
    found = relation('Pool "P":\n  It contains 2 workers.')
    assert found.subject == Entities(('pool "P"',))
    assert problem("It contains 2 workers.").cls == "Incomplete"
    assert problem('Resource "R1x":\n  It serves "M1x".').cls == "TypeError"


def test_variables():
    found = relation("Every queue Q uses Q.")
    assert found.object == Same("subject")
    assert problem("Every queue Q serves a model.").cls == "TypeError"
    flow = 'Flow "F" for each request R:\n  R uses "Fabric".'
    assert relation(flow).subject == Bound('flow "F"', "R")
    assert 'flow "F"' in model(flow).relations[-1].depends_on
    wrong = problem('Flow "F" for each request R:\n  R serves "M1x".')
    assert wrong.cls == "TypeError" and "not a request" in wrong.message


@pytest.mark.parametrize(
    "text",
    [
        "Every tenant stores Q.",
        "Every policy requests Q.",
        "Every queue orders Q.",
        "Every network counts R2.",
    ],
)
def test_a_verb_that_is_also_a_noun_binds_nothing(text):
    found = problem(text)
    assert found.cls == "Incomplete" and "bound" in found.message
    # `network` is also a qualifier, so there only the parse shows that `counts` is the verb.
    found_with_the_terms = not compile_text(WORLD + text).sentences[-1].complete
    assert found_with_the_terms == ("network" not in text)


def test_which_variable_is_meant():
    flow = 'Flow "F" for each request R:\n'
    assert relation(f"{flow}  Every queue R uses R.").object == Same("subject")
    assert requirement("No queue Q may use Q.").predicate.object == Same("subject")


def test_names_inside_an_argument_are_dependencies():
    found = model('Every "Prefill" worker uses 4 GPUs of type "H100".').relations[-1]
    assert found.depends_on == ('pool "Prefill"', 'hardware "H100"')


def test_a_verb_without_an_object():
    found = problem("Every pool waits a queue.")
    assert found.cls == "TypeError" and "takes no object" in found.message


def test_rejected_words_are_pending():
    for text in ('"Prefill" should use "Fabric".', "Every pool should use requests."):
        result = compile_text(WORLD + text)
        assert result.ok and result.pending == 1


def test_only_a_sentence_with_a_limit_can_be_a_threshold():
    load = "Load equals 5 requests/second.\n"
    assert problem(f"{load}Load uses a queue.").cls == "NoParse"
    assert problem(f'{load}Load must use "Fabric".').cls == "NoParse"
    assert problem(f"{load}Load must be at most 6 requests/second.").cls == "Incomplete"


def test_a_scope_outside_any_block_holds_for_a_requirement_there():
    world = 'Workload "W":\n  Arrival rate is 5 requests/second.\nApplies to "W".\n'
    assert requirement(f"{world}Every worker must serve a model.").scope == "S16.1"


# Robustness ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        '"Fabric" shared by ' + '"Prefill", ' * 3000 + '"Decode" and "Fabric".',
        "Each worker occupies a GPU" + " on a host" * 3000 + ".",
    ],
)
def test_long_sentences(text):
    started = time.perf_counter()
    assert not compile_text(WORLD + text).ok
    assert time.perf_counter() - started < 5


def test_a_statement_changes_the_hash():
    texts = [
        "Every pool uses a queue.",
        "Every pool uses 2 queues.",
        "Every queue uses a pool.",
        "Every pool must use a queue.",
        "Every pool may use a queue.",
        "Every pool accepts a queue.",
        "Every active pool uses a queue.",
    ]
    results = [compile_text(WORLD + t) for t in texts]
    hashes = {content_hash(r.model) for r in results if r.ok}
    assert len(hashes) == sum(r.ok for r in results) >= 6


def test_members_are_members():
    assert isinstance(relation("Every pool contains a worker.").object, Members)

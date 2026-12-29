"""Checks that need several sentences. They read a complete model (SPEC.md sections 7 and 13).

They run only on a document without other diagnostics. A sentence that was rejected would make
a sum or a list look incomplete, and one mistake would be reported twice.
"""

from __future__ import annotations

from vse.derive import RETRIES, Evaluator
from vse.diagnostics import Diagnostic
from vse.edges import links, ordered
from vse.formula import references
from vse.model import Entity, Model
from vse.modules import CLASS, WORKLOAD, Vocabulary
from vse.units import Quantity, format_number


def check(model: Model, vocabulary: Vocabulary) -> list[Diagnostic]:
    return (
        probabilities(model, vocabulary)
        + formulas(model, vocabulary)
        + repeats(model)
        + cycles(model)
    )


def repeats(model: Model) -> list[Diagnostic]:
    """A retry share is a part of the calls, and a repeated call is not repeated again."""
    nodes = {n.id: n for n in (*model.attributes, *model.requirements)}
    message = "a retry share is between 0 and 100 percent"
    return [
        Diagnostic("TypeError", nodes[ident].source.span, message)
        for ident, known in model.values()
        if (known.module, known.name) == RETRIES and known.value.quantity.base > 1
    ]


def cycles(model: Model) -> list[Diagnostic]:
    """No operation causes itself through the edges (SPEC.md 6.4, S17)."""
    _, cycle = ordered(links(model))
    own = next((link for link in cycle if not link.prefix), None)
    if own is None:
        return []  # none, or one that the specification reports
    owners = [link.load[0] for link in reversed(cycle)]
    message = f"these operations cause themselves: {' → '.join([*owners, owners[0]])}"
    return [Diagnostic("Conflict", own.edge.source.span, message)]


def formulas(model: Model, vocabulary: Vocabulary) -> list[Diagnostic]:
    """A stated value agrees with the formula of its attribute (SPEC.md 7), if that has a value."""
    out = []
    evaluator = None
    for ident, known in model.values():
        entry = vocabulary.resolve(known.module, known.name, "attribute")
        if vocabulary.formula(entry) is None or known.value.quantity is None:
            continue
        evaluator = evaluator or Evaluator(model, vocabulary)
        if evaluator.holds_under_condition(known.owner, entry):
            continue
        found = evaluator.by_formula(entry, known.owner)
        if isinstance(found, Quantity) and found.base != known.value.quantity.base:
            message = f"'{entry.id}' is {known.value.quantity} here, but its formula gives {found}"
            names = dict.fromkeys(references(entry.fields["formula"]))
            hint = "Leave the sentence out"
            hint += f", or correct what the formula uses: {', '.join(names)}." if names else "."
            source = next(n for n in (*model.attributes, *model.requirements) if n.id == ident)
            out.append(Diagnostic("Conflict", source.source.span, message, hint))
    return out


def probabilities(model: Model, vocabulary: Vocabulary) -> list[Diagnostic]:
    """The probabilities of the classes of one workload sum to exactly 100 percent.

    A class belongs to the nearest workload around it. When one class of a workload states a
    probability, every class does.
    """
    out = []
    stated = {
        a.owner: a
        for _, a in model.values()
        if (a.module, a.name) == ("performance", "probability")
    }
    workloads: dict[str, Entity | None] = {}  # the nearest one, the entity itself included
    groups: dict[str, list[Entity]] = {}
    for entity in model.entities:  # a block comes before the blocks inside it
        above = workloads.get(entity.parent) if entity.parent is not None else None
        own = vocabulary.is_kind(entity.type, *WORKLOAD)
        workloads[entity.id] = entity if own else above
        if not vocabulary.is_kind(entity.type, *CLASS):
            continue
        if above is not None:
            groups.setdefault(above.id, []).append(entity)
        elif entity.id in stated:
            message = f'{entity.type} "{entity.name}" has a probability but is in no workload'
            hint = "Declare the class inside its workload."
            out.append(Diagnostic("Incomplete", entity.source.span, message, hint))
    for ident, classes in groups.items():
        missing = [e for e in classes if e.id not in stated]
        if len(missing) == len(classes):
            continue  # a workload may leave the shares open
        for entity in missing:
            message = f'{entity.type} "{entity.name}" has no probability, but others here have'
            out.append(Diagnostic("Incomplete", entity.source.span, message))
        quantities = [stated[e.id].value.quantity for e in classes if e.id in stated]
        total = sum(q.value for q in quantities if q is not None)
        block = workloads[ident]
        if not missing and block is not None and total != 100:
            message = (
                f'the class probabilities of {block.type} "{block.name}" sum to '
                f"{format_number(total)} percent, not 100"
            )
            out.append(Diagnostic("Conflict", block.source.span, message))
    return out

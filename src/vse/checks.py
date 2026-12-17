"""Checks that need several sentences. They read a complete model (SPEC.md sections 7 and 13).

They run only on a document without other diagnostics. A sentence that was rejected would make
a sum or a list look incomplete, and one mistake would be reported twice.
"""

from __future__ import annotations

from vse.diagnostics import Diagnostic
from vse.model import CLASS, WORKLOAD, Entity, Model
from vse.modules import Vocabulary
from vse.units import format_number


def check(model: Model, vocabulary: Vocabulary) -> list[Diagnostic]:
    return probabilities(model, vocabulary)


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

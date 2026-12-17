"""Checks that need several sentences. They read a complete model (SPEC.md sections 7 and 13).

They run only on a document without other diagnostics. A sentence that was rejected would make
a sum or a list look incomplete, and one mistake would be reported twice.
"""

from __future__ import annotations

from vse.diagnostics import Diagnostic
from vse.model import Attribute, Entity, Model
from vse.units import format_number


def check(model: Model) -> list[Diagnostic]:
    return probabilities(model)


def probabilities(model: Model) -> list[Diagnostic]:
    """The probabilities of the classes of one workload sum to exactly 100 percent."""
    out = []
    stated = {a.owner: a for a in model.attributes if a.name == "probability"}
    groups: dict[str, list[tuple[Entity, Attribute | None]]] = {}
    for entity in model.entities:
        if entity.parent is not None and (entity.type == "request class" or entity.id in stated):
            groups.setdefault(entity.parent, []).append((entity, stated.get(entity.id)))
    parents = {e.id: e for e in model.entities}
    for parent, classes in groups.items():
        found = [a for _, a in classes if a is not None]
        missing = [e for e, a in classes if a is None]
        if not found:
            continue  # a workload may leave the shares open
        if missing:
            for entity in missing:
                message = f'{entity.type} "{entity.name}" has no probability, but others here have'
                out.append(Diagnostic("Incomplete", entity.source.span, message))
            continue
        total = sum(a.value.quantity.value for a in found if a.value.quantity is not None)
        if total != 100:
            block = parents[parent]
            message = (
                f'the class probabilities of {block.type} "{block.name}" sum to '
                f"{format_number(total)} percent, not 100"
            )
            out.append(Diagnostic("Conflict", block.source.span, message))
    return out

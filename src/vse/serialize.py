"""Canonical serialization and content hash of a model (SPEC.md section 8).

`to_json` gives the form that schema/model-0.1.json describes. The canonical form leaves out
the `source` of each node, sorts the keys and has no optional whitespace. The content hash is
the SHA-256 of its UTF-8 bytes. Layout, notes, and two ways to write one value do not change it.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from vse.model import Entity, Equality, Expression, Model, Operation, Source, Total
from vse.relations import Argument, Bound, Entities, Population, Same, Statement
from vse.thresholds import (
    Attainment,
    Cause,
    Count,
    Effect,
    Growth,
    Limit,
    Load,
    Outcome,
    Threshold,
)
from vse.units import Quantity, Unit
from vse.values import Value

VERSION = "0.1"
SCHEMA = Path(__file__).parent / "schema" / f"model-{VERSION}.json"


def _dimension(unit: Unit) -> list[list[Any]]:
    return [[base.singular, power] for base, power in unit.dimension]


def quantity_json(quantity: Quantity) -> dict[str, Any]:
    # Text, because many JSON readers round large integers.
    return {
        "numerator": str(quantity.value.numerator),
        "denominator": str(quantity.value.denominator),
        "unit": quantity.unit.symbol,
        "dimension": _dimension(quantity.unit),
        "nature": quantity.nature,
    }


def _value(value: Value) -> dict[str, Any]:
    if value.quantity is None:
        return {"symbol": value.symbol, "provenance": value.provenance}
    return {"quantity": quantity_json(value.quantity), "provenance": value.provenance}


def _qualifiers(part: tuple[tuple[str, str, str], ...]) -> list[dict[str, str]]:
    return [{"module": m, "kind": k, "name": n} for m, k, n in part]


def _population(part: Population) -> dict[str, Any]:
    return {
        "qualifiers": _qualifiers(part.qualifiers),
        "name": part.name,
        "type": {"module": part.type[0], "name": part.type[1]},
    }


def _argument(part: Argument) -> dict[str, Any]:
    if isinstance(part, Entities):
        return {"entities": list(part.ids)}
    if isinstance(part, Same):
        return {"same_as": part.role}
    if isinstance(part, Bound):
        return {"variable": part.variable, "flow": part.flow}
    count = part.count and {"comparison": part.count[0], "number": str(part.count[1])}
    return {"count": count, "of": _population(part.of), "kind": part.kind}


def _statement(part: Statement) -> dict[str, Any]:
    return {
        "subject": _argument(part.subject),
        "verb": {"module": part.verb[0], "name": part.verb[1]},
        "passive": part.passive,
        "object": _argument(part.object) if part.object is not None else None,
        "arguments": [
            {"preposition": preposition, "value": _argument(argument)}
            for preposition, argument in part.arguments
        ],
    }


def _criterion(part: Outcome | Limit) -> dict[str, Any]:
    if isinstance(part, Outcome):
        verb = {"module": part.verb[0], "name": part.verb[1]}
        return {"verb": verb, "successfully": part.successfully}
    return {
        "measure": {"module": part.measure[0], "name": part.measure[1]},
        "comparison": part.comparison,
        "bound": _value(part.bound),
    }


def _measured(part: Threshold | Effect | Growth) -> dict[str, Any]:
    return {
        "aggregate": part.aggregate and {"module": part.aggregate[0], "name": part.aggregate[1]},
        "quantity": _expression(part.quantity),
        "over": _population(part.over) if part.over is not None else None,
    }


def _cause(part: Cause) -> dict[str, Any]:
    if isinstance(part, Load):
        return {"load": part.of}
    if isinstance(part, Count):
        return {"number_of": _population(part.of)}
    return _expression(part)


def _predicate(
    part: Statement | Equality | Threshold | Attainment | Effect | Growth,
) -> dict[str, Any]:
    if isinstance(part, Statement):
        return _statement(part)
    if isinstance(part, Equality):
        return {
            "attribute": {"module": part.module, "name": part.name},
            "owner": part.owner,
            "value": _value(part.value),
        }
    if isinstance(part, Attainment):
        return {
            "share": _value(part.share),
            "of": _population(part.of),
            "criteria": [_criterion(c) for c in part.criteria],
        }
    if isinstance(part, Growth):
        return {**_measured(part), "linear_in": [_cause(c) for c in part.by]}
    if isinstance(part, Effect):
        return {
            "cause": [_cause(c) for c in part.cause],
            "change": {"direction": part.change, "by": _value(part.by) if part.by else None},
            **_measured(part),
            "direction": part.direction,
            "comparison": part.comparison,
            "bound": _value(part.bound),
            "scenario": part.scenario,
        }
    return {
        **_measured(part),
        "comparison": part.comparison,
        "bound": _expression(part.bound),
    }


def _expression(part: Expression) -> dict[str, Any]:
    if isinstance(part, Value):
        return _value(part)
    if isinstance(part, Operation):
        operands = [_expression(p) for p in part.operands]
        return {"operator": part.operator, "operands": operands}
    if isinstance(part, Total):
        over = _population(part.over)
        return {"function": part.function, "of": _expression(part.operand), "over": over}
    if part.kind == "definition":
        return {"definition": part.target}
    return {part.kind: {"module": part.module, "name": part.name}, "owner": part.owner}


def source_json(source: Source) -> dict[str, Any]:
    span = source.span
    return {
        "line": span.line,
        "column": span.column,
        "end_line": span.end_line,
        "end_column": span.end_column,
        "text": source.text,
    }


def _entity(entity: Entity) -> dict[str, Any]:
    binds = entity.binds and {"type": entity.binds[0], "variable": entity.binds[1]}
    return {
        "id": entity.id,
        "type": entity.type,
        "name": entity.name,
        "parent": entity.parent,
        "scope": entity.scope,
        "binds": binds,
        "depends_on": list(entity.depends_on),
    }


def to_json(model: Model, sources: bool = True) -> dict[str, Any]:
    def node(body: dict[str, Any], source: Source) -> dict[str, Any]:
        return {**body, "source": source_json(source)} if sources else body

    above = model.specification
    return {
        "schema": VERSION,
        "layer": model.layer,
        "name": model.name,
        "evaluates": model.evaluates,
        "specification": above and {"name": above.name, "hash": content_hash(above)},
        "modules": [
            {"name": m.name, "version": m.version, "digest": m.digest} for m in model.modules
        ],
        "entities": [node(_entity(e), e.source) for e in model.entities],
        "attributes": [
            node(
                {
                    "id": a.id,
                    "attribute": {"module": a.module, "name": a.name},
                    "owner": a.owner,
                    "value": _value(a.value),
                    "depends_on": list(a.depends_on),
                },
                a.source,
            )
            for a in model.attributes
        ],
        "relations": [
            node(
                {"id": r.id, **_statement(r.statement), "depends_on": list(r.depends_on)},
                r.source,
            )
            for r in model.relations
        ],
        "definitions": [
            node(
                {
                    "id": d.id,
                    "term": d.term,
                    "owner": d.owner,
                    "expression": _expression(d.expression),
                    "unit": d.unit.symbol,
                    "dimension": _dimension(d.unit),
                    "depends_on": list(d.depends_on),
                },
                d.source,
            )
            for d in model.definitions
        ],
        "edges": [
            node(
                {
                    "id": e.id,
                    "kind": "configured",
                    **_statement(e.statement),
                    "to": e.destination,
                    "multiplicity": str(e.multiplicity),
                    "each": e.each and {"module": e.each[0], "name": e.each[1]},
                    "conditions": _qualifiers(e.conditions),
                    "depends_on": list(e.depends_on),
                },
                e.source,
            )
            for e in model.edges
        ],
        "requirements": [
            node(
                {
                    "id": r.id,
                    "force": r.force,
                    "scope": r.scope,
                    "under": r.under
                    and {"class": r.under.request_class, "workload": r.under.workload},
                    "predicate": _predicate(r.predicate),
                    "depends_on": list(r.depends_on),
                },
                r.source,
            )
            for r in model.requirements
        ],
        "scopes": [
            node(
                {
                    "id": s.id,
                    "verb": s.verb,
                    "block": s.block,
                    "class": s.request_class,
                    "workload": s.workload,
                    "depends_on": list(s.depends_on),
                },
                s.source,
            )
            for s in model.scopes
        ],
        "unparsed": [
            node({"id": u.id, "what": u.what, "text": u.text}, u.source) for u in model.unparsed
        ],
    }


def canonical_json(model: Model) -> str:
    body = to_json(model, sources=False)
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def content_hash(model: Model) -> str:
    return hashlib.sha256(canonical_json(model).encode()).hexdigest()

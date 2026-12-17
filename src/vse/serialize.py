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

from vse.model import Entity, Model, Source, Value
from vse.units import Quantity

VERSION = "0.1"
SCHEMA = Path(__file__).parent / "schema" / f"model-{VERSION}.json"


def _quantity(quantity: Quantity) -> dict[str, Any]:
    # Text, because many JSON readers round large integers.
    return {
        "numerator": str(quantity.value.numerator),
        "denominator": str(quantity.value.denominator),
        "unit": quantity.unit.symbol,
        "dimension": [[base.singular, power] for base, power in quantity.unit.dimension],
        "nature": quantity.nature,
    }


def _value(value: Value) -> dict[str, Any]:
    if value.quantity is None:
        return {"symbol": value.symbol, "provenance": value.provenance}
    return {"quantity": _quantity(value.quantity), "provenance": value.provenance}


def _source(source: Source) -> dict[str, Any]:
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
        return {**body, "source": _source(source)} if sources else body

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

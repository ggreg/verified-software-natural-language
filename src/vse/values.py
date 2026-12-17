"""Values and named quantities in the model (SPEC.md section 8)."""

from __future__ import annotations

from dataclasses import dataclass

from vse.units import PERCENT, Quantity, base_unit


@dataclass(frozen=True)
class Value:
    """A quantity in canonical units, or one of the symbols that the attribute permits."""

    quantity: Quantity | None = None
    symbol: str | None = None
    provenance: str = "declared"


@dataclass(frozen=True)
class Operand:
    """A quantity with a name. A defined term has the ID of its definition as `target`."""

    kind: str  # "definition", "attribute" or "measure"
    target: str | None
    module: str | None
    name: str
    owner: str | None


def canonical(quantity: Quantity) -> Quantity:
    """One form for equal amounts: 2 minutes and 120 seconds. Percent stays percent."""
    if quantity.unit is PERCENT:
        return quantity
    return Quantity(quantity.base, base_unit(quantity.unit.dimension), quantity.nature)

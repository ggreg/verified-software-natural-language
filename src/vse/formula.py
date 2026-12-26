"""Formulas of vocabulary attributes (SPEC.md section 9) and the arithmetic of expressions.

A formula is written in a module file: `2 * {layer count} / 1 token`. A name in braces is another
attribute of the same owner. `*` and `/` come before `+` and `-`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from vse.units import PERCENT, Quantity, Registry, Unit, UnitError, base_unit, parse_number

TOKEN = re.compile(r"\s*(?:\{([^{}]+)\}|([0-9]+(?:\.[0-9]+)?)|([A-Za-z][A-Za-z ]*[A-Za-z])|(\S))")
OPERATORS = {"*": "multiplied by", "/": "divided by", "+": "plus", "-": "minus"}
DEEPEST = 32  # groups


class FormulaError(Exception):
    """A formula breaks the rules of SPEC.md section 9."""


@dataclass(frozen=True)
class Reference:
    name: str


@dataclass(frozen=True)
class Step:
    operator: str
    left: Formula
    right: Formula


Formula = Quantity | Reference | Step


def combine(operator: str, one: Quantity, other: Quantity) -> Quantity:
    """One step of an expression. Raises UndefinedError or UnitError."""
    if operator == "multiplied by":
        return one * other
    if operator == "divided by":
        return one / other
    one, other = _alike(one, other)
    return one + other if operator == "plus" else one - other


def _alike(one: Quantity, other: Quantity) -> tuple[Quantity, Quantity]:
    """Two operands of a sum in one unit. A general count takes the specific one (SPEC.md 7)."""
    if (one.unit is PERCENT) != (other.unit is PERCENT):
        raise UnitError("cannot add a percentage and another quantity")
    if one.unit is PERCENT:
        return one, other
    registry = Registry()  # `narrow` needs no unit of the document
    try:
        return one, registry.narrow(other, base_unit(one.unit.dimension))
    except UnitError:
        return registry.narrow(one, base_unit(other.unit.dimension)), other


def literal(text: str, registry: Registry) -> Quantity:
    """A number and perhaps a unit: `2 bytes`."""
    found = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(?: (\S.*))?", text)
    if found is None:
        raise FormulaError(f"'{text}' is not a number with a unit")
    return _quantity(found[1], found[2], registry)


def _quantity(number: str, unit: str | None, registry: Registry) -> Quantity:
    value = parse_number(number).value
    try:
        return Quantity(value, registry.lookup(unit)) if unit else Quantity(value)
    except UnitError as error:
        raise FormulaError(str(error)) from None


def references(text: str) -> list[str]:
    return re.findall(r"\{([^{}]*)\}", text)


def parse(text: str, registry: Registry) -> Formula:
    parser = _Parser(text, registry)
    found = parser.sum(0)
    if parser.token is not None:
        raise FormulaError(f"unexpected '{parser.shown}' in the formula")
    return found


class _Parser:
    def __init__(self, text: str, registry: Registry) -> None:
        self.registry = registry
        self.tokens: Iterator[re.Match[str]] = TOKEN.finditer(text.strip())
        self.token: re.Match[str] | None = None
        self.next()

    def next(self) -> None:
        self.token = next(self.tokens, None)

    @property
    def shown(self) -> str:
        return self.token[0].strip() if self.token is not None else "the end"

    def symbol(self, *wanted: str) -> str | None:
        """The operator or parenthesis at this place, which is then read."""
        found = self.token[4] if self.token is not None else None
        if found not in wanted:
            return None
        self.next()
        return found

    def sum(self, depth: int) -> Formula:
        return self.steps(lambda: self.steps(lambda: self.operand(depth), "*", "/"), "+", "-")

    def steps(self, operand: Callable[[], Formula], *operators: str) -> Formula:
        left = operand()
        while (operator := self.symbol(*operators)) is not None:
            left = Step(OPERATORS[operator], left, operand())
        return left

    def operand(self, depth: int) -> Formula:
        if self.symbol("("):
            if depth == DEEPEST:
                raise FormulaError(f"a formula has at most {DEEPEST} groups inside each other")
            found = self.sum(depth + 1)
            if not self.symbol(")"):
                raise FormulaError(f"expected ')' in the formula, found '{self.shown}'")
            return found
        token = self.token
        if token is None or not (token[1] or token[2]):
            raise FormulaError(f"expected a number or a name in braces, found '{self.shown}'")
        self.next()
        if token[1]:
            return Reference(token[1])
        unit = None
        if self.token is not None and self.token[3]:
            unit = self.token[3]
            self.next()
        return _quantity(token[2], unit, self.registry)


def unit_of(formula: Formula, unit: Callable[[str], Unit]) -> Unit:
    """The unit of a formula, from the unit of each name in it."""

    def one(part: Formula) -> Quantity:
        if isinstance(part, Reference):
            return Quantity(1, unit(part.name))
        if isinstance(part, Quantity):
            return Quantity(1, part.unit)
        # A sum instead of a difference, so that no value is zero.
        operator = "plus" if part.operator == "minus" else part.operator
        return Quantity(1, combine(operator, one(part.left), one(part.right)).unit)

    try:
        return one(formula).unit
    except UnitError as error:
        raise FormulaError(str(error)) from None

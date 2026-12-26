"""Formulas of vocabulary attributes (SPEC.md section 9) and the arithmetic of expressions.

A formula is written in a module file: `2 * {layer count} / 1 token`. A name in braces is another
attribute of the same owner. `*` and `/` come before `+` and `-`.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from vse.units import PERCENT, Quantity, Registry, Unit, UnitError, base_unit, parse_number

WORD = r"[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z][A-Za-z0-9]*)*"
# A `/` before a letter belongs to the unit, because no operand begins with a letter.
UNIT = rf"{WORD}(?:(?:\s+|\s*/\s*){WORD})*"
TOKEN = re.compile(rf"\s*(?:\{{([^{{}}]+)\}}|([0-9]+(?:\.[0-9]+)?)|({UNIT})|(\S))")
OPERATORS = {"*": "multiplied by", "/": "divided by", "+": "plus", "-": "minus"}
DEEPEST = 32  # groups
LONGEST_NUMBER = 1000  # digits, as in a document


class FormulaError(Exception):
    """A formula breaks the rules of SPEC.md section 9."""


@dataclass(frozen=True)
class Reference:
    name: str


# Operands and operators, each operator after its two operands: `2 * {a} + 1` is 2 a * 1 +.
# A sequence and not a tree, so that a long formula needs no deep recursion.
Formula = tuple[Quantity | Reference | str, ...]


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
    if len(number) > LONGEST_NUMBER:
        raise FormulaError(f"a number has at most {LONGEST_NUMBER} digits")
    value = parse_number(number).value
    try:
        return Quantity(value, registry.lookup(unit)) if unit else Quantity(value)
    except UnitError as error:
        raise FormulaError(str(error)) from None


def references(text: str) -> list[str]:
    return re.findall(r"\{([^{}]*)\}", text)


def parse(text: str, registry: Registry) -> Formula:
    parser = _Parser(text, registry)
    parser.sum(0)
    if parser.token is not None:
        raise FormulaError(f"unexpected '{parser.shown}' in the formula")
    return tuple(parser.out)


class _Parser:
    def __init__(self, text: str, registry: Registry) -> None:
        self.registry = registry
        self.tokens: Iterator[re.Match[str]] = TOKEN.finditer(text.strip())
        self.token: re.Match[str] | None = None
        self.out: list[Quantity | Reference | str] = []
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

    def sum(self, depth: int) -> None:
        self.steps(lambda: self.steps(lambda: self.operand(depth), "*", "/"), "+", "-")

    def steps(self, operand: Callable[[], None], *operators: str) -> None:
        operand()
        while (operator := self.symbol(*operators)) is not None:
            operand()
            last = self.out[-1]
            if operator == "/" and isinstance(last, Quantity) and last.value == 0:
                raise FormulaError("the formula divides by zero")
            self.out.append(OPERATORS[operator])

    def operand(self, depth: int) -> None:
        if self.symbol("("):
            if depth == DEEPEST:
                raise FormulaError(f"a formula has at most {DEEPEST} groups inside each other")
            self.sum(depth + 1)
            if not self.symbol(")"):
                raise FormulaError(f"expected ')' in the formula, found '{self.shown}'")
            return
        token = self.token
        if token is None or not (token[1] or token[2]):
            raise FormulaError(f"expected a number or a name in braces, found '{self.shown}'")
        self.next()
        if token[1]:
            self.out.append(Reference(token[1]))
            return
        unit = None
        if self.token is not None and self.token[3]:
            unit = re.sub(r"\s*/\s*", "/", " ".join(self.token[3].split()))
            self.next()
        self.out.append(_quantity(token[2], unit, self.registry))


def evaluate[T](
    formula: Formula, operand: Callable[[Quantity | Reference], T], step: Callable[[str, T, T], T]
) -> T:
    """Go through a formula with a stack. `step` gets an operator and the values of its sides."""
    stack: list[T] = []
    for part in formula:
        if isinstance(part, str):
            right = stack.pop()
            stack.append(step(part, stack.pop(), right))
        else:
            stack.append(operand(part))
    return stack.pop()


def unit_of(formula: Formula, unit: Callable[[str], Unit]) -> Unit:
    """The unit of a formula, from the unit of each name in it."""

    def operand(part: Quantity | Reference) -> Unit:
        return unit(part.name) if isinstance(part, Reference) else part.unit

    def step(operator: str, one: Unit, other: Unit) -> Unit:
        # A sum has the unit of a difference, and both sides are 1, so that no value is zero.
        operator = "plus" if operator == "minus" else operator
        return combine(operator, Quantity(1, one), Quantity(1, other)).unit

    try:
        return evaluate(formula, operand, step)
    except UnitError as error:
        raise FormulaError(str(error)) from None

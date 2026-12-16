"""Quantities, units and dimensions of SPEC.md section 7.

Values are exact rationals. A unit is a factor and a dimension. A dimension is a product of
powers of base dimensions: bytes, seconds, percentage points, and one base per kind of count
(requests, output tokens, GPUs, ...). Requests and tokens are different bases, so
requests/second never equals tokens/second.

This module reports problems as exceptions. The compiler turns UnitError into a `TypeError`
diagnostic and UndefinedError into the `Undefined` outcome.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from fractions import Fraction


class UnitError(Exception):
    """Dimensions or kinds disagree. Becomes a `TypeError` diagnostic."""


class UndefinedError(Exception):
    """The value has no meaning, such as a change relative to zero."""


@dataclass(frozen=True, order=True)
class Base:
    """A base dimension, named by the unit that measures it."""

    singular: str
    plural: str


Dimension = tuple[tuple[Base, int], ...]  # sorted, no zero exponents


def _combine(a: Dimension, b: Dimension, sign: int) -> Dimension:
    powers = dict(a)
    for base, exponent in b:
        powers[base] = powers.get(base, 0) + sign * exponent
    return tuple(sorted((base, e) for base, e in powers.items() if e))


def _symbol(dimension: Dimension) -> str:
    """Canonical text for a product of base units: `bytes/second`."""
    over = [b.plural if e == 1 else f"{b.plural}^{e}" for b, e in dimension if e > 0]
    under = [b.singular for b, e in dimension if e < 0 for _ in range(-e)]
    return "/".join(["·".join(over) or "1", *under]) if under else "·".join(over)


@dataclass(frozen=True)
class Unit:
    symbol: str  # as written after a number: "GiB", "requests/second"
    factor: Fraction  # one of this unit, in base units
    dimension: Dimension
    singular: str = ""  # as written after "/" or "per": "request"

    def __truediv__(self, other: Unit) -> Unit:
        return Unit(
            f"{self.symbol}/{other.singular or other.symbol}",
            self.factor / other.factor,
            _combine(self.dimension, other.dimension, -1),
        )

    def __str__(self) -> str:
        return self.symbol


ONE = Unit("", Fraction(1), ())
PERCENT = Unit("percent", Fraction(1, 100), (), "percent")
BYTE = Base("byte", "bytes")
SECOND = Base("second", "seconds")
PERCENTAGE_POINT = Base("percentage point", "percentage points")


def base_unit(dimension: Dimension) -> Unit:
    """The unit with factor one for a dimension."""
    return Unit(_symbol(dimension), Fraction(1), dimension)


class Registry:
    """The units a document may use. Core units are fixed. Vocabulary modules add counts."""

    def __init__(self) -> None:
        self._units: dict[tuple[str, ...], Unit] = {}
        self._general: dict[Base, Base] = {}  # a specific count -> the count it is a kind of
        self._longest = 1
        scale = [("byte", "bytes", 1)]
        scale += [(n, n, 10 ** (3 * (i + 1))) for i, n in enumerate(("KB", "MB", "GB", "TB", "PB"))]
        scale += [
            (n, n, 2 ** (10 * (i + 1))) for i, n in enumerate(("KiB", "MiB", "GiB", "TiB", "PiB"))
        ]
        for singular, plural, factor in scale:
            self._add(singular, plural, Fraction(factor), ((BYTE, 1),))
        for singular, factor in (
            ("millisecond", Fraction(1, 1000)),
            ("second", Fraction(1)),
            ("minute", Fraction(60)),
            ("hour", Fraction(3600)),
        ):
            self._add(singular, singular + "s", factor, ((SECOND, 1),))
        self._add("percentage point", "percentage points", Fraction(1), ((PERCENTAGE_POINT, 1),))
        self._units[("percent",)] = PERCENT
        self._core = frozenset(self._units)

    def _add(self, singular: str, plural: str, factor: Fraction, dimension: Dimension) -> Unit:
        unit = Unit(plural, factor, dimension, singular)
        for name in {singular, plural}:
            words = tuple(name.split(" "))
            if words in self._units:
                # SPEC.md 7: core definitions cannot be redefined. Neither can a count.
                raise UnitError(f"the unit '{name}' is already defined")
            self._units[words] = unit
            self._longest = max(self._longest, len(words))
        return unit

    def add_count(self, singular: str, plural: str, kind_of: str | None = None) -> Unit:
        """Declare a kind of count. `kind_of` names a more general count it narrows."""
        base = Base(singular, plural)
        if kind_of is not None:
            general = self.lookup(kind_of)
            if len(general.dimension) != 1 or general.dimension[0][1] != 1:
                raise UnitError(f"'{kind_of}' is not a count")
            self._general[base] = general.dimension[0][0]
        return self._add(singular, plural, Fraction(1), ((base, 1),))

    def parse(self, words: Sequence[str]) -> tuple[Unit, int] | None:
        """Read the longest unit at the start of `words`: token texts, with "/" as a token.

        Follows SPEC.md 7: unit-term, then any number of ("/" | "per") unit-term. Division
        associates to the left, so KiB/token/GPU is (KiB per token) per GPU.
        Returns the unit and how many words it used, or None when no unit starts here.
        """
        found = self._term(words, 0)
        if found is None:
            return None
        unit, used = found
        while used < len(words) and words[used] in ("/", "per"):
            following = self._term(words, used + 1)
            if following is None:
                break
            unit, used = unit / following[0], used + 1 + following[1]
        return unit, used

    def _term(self, words: Sequence[str], start: int) -> tuple[Unit, int] | None:
        for length in range(min(self._longest, len(words) - start), 0, -1):
            unit = self._units.get(tuple(words[start : start + length]))
            if unit is not None:
                return unit, length
        return None

    def lookup(self, text: str) -> Unit:
        """The unit written as `text`, such as "GiB/second" or "workers per pool"."""
        words = text.replace("/", " / ").split()
        found = self.parse(words)
        if found is None or found[1] != len(words):
            raise UnitError(f"'{text}' is not a unit")
        return found[0]

    def _generalize(self, dimension: Dimension) -> Dimension:
        out: Dimension = ()
        for base, exponent in dimension:
            out = _combine(out, ((self._general.get(base, base), exponent),), 1)
        return out

    def narrow(self, quantity: Quantity, unit: Unit) -> Quantity:
        """Convert, also accepting a general count where a specific one is expected.

        "2048 tokens" is accepted where prompt tokens are expected. Output tokens are not:
        a specific count never converts to a different specific count.
        """
        if quantity.unit.dimension == unit.dimension:
            return quantity.to(unit)
        target = dict(unit.dimension)
        same_shape = self._generalize(quantity.unit.dimension) == self._generalize(unit.dimension)
        specific_kept = all(
            target.get(base) == exponent
            for base, exponent in quantity.unit.dimension
            if base in self._general
        )
        if not (same_shape and specific_kept):
            raise UnitError(f"{quantity.unit.symbol or 'a number'} is not {unit.symbol}")
        return Quantity(quantity.base / unit.factor, unit, quantity.nature)


def standard_registry() -> Registry:
    """Core units and the counts SPEC.md section 7 names. Modules add the rest."""
    registry = Registry()
    for singular, plural in (
        ("request", "requests"),
        ("token", "tokens"),
        ("GPU", "GPUs"),
        ("worker", "workers"),
        ("replica", "replicas"),
    ):
        registry.add_count(singular, plural)
    registry.add_count("prompt token", "prompt tokens", kind_of="tokens")
    registry.add_count("output token", "output tokens", kind_of="tokens")
    return registry


Number = int | Fraction


@dataclass(frozen=True)
class Quantity:
    """A value with a unit. `nature` is "logical", "physical" or None (SPEC.md 7)."""

    value: Fraction
    unit: Unit = ONE
    nature: str | None = None

    def __post_init__(self) -> None:
        if self.nature not in (None, "logical", "physical"):
            raise ValueError(f"unknown nature: {self.nature}")
        object.__setattr__(self, "value", Fraction(self.value))

    @property
    def base(self) -> Fraction:
        """The value in base units."""
        return self.value * self.unit.factor

    def to(self, unit: Unit) -> Quantity:
        if unit.dimension != self.unit.dimension:
            raise UnitError(f"{self.unit.symbol or 'a number'} is not {unit.symbol or 'a number'}")
        return Quantity(self.base / unit.factor, unit, self.nature)

    def _same_kind(self, other: Quantity, verb: str) -> None:
        if other.unit.dimension != self.unit.dimension:
            raise UnitError(
                f"cannot {verb} {self.unit.symbol or 'a number'} "
                f"and {other.unit.symbol or 'a number'}"
            )
        if other.nature != self.nature:
            raise UnitError(
                f"cannot {verb} a {self.nature or 'plain'} quantity and "
                f"a {other.nature or 'plain'} quantity"
            )

    def _nature_with(self, other: Quantity) -> str | None:
        if self.nature and other.nature and self.nature != other.nature:
            raise UnitError("cannot combine a logical quantity with a physical quantity")
        return self.nature or other.nature

    def __add__(self, other: Quantity) -> Quantity:
        self._same_kind(other, "add")
        return Quantity(self.value + other.to(self.unit).value, self.unit, self.nature)

    def __sub__(self, other: Quantity) -> Quantity:
        self._same_kind(other, "subtract")
        return Quantity(self.value - other.to(self.unit).value, self.unit, self.nature)

    def __mul__(self, other: Quantity | Number) -> Quantity:
        if not isinstance(other, Quantity):
            return Quantity(self.value * other, self.unit, self.nature)
        dimension = _combine(self.unit.dimension, other.unit.dimension, 1)
        return Quantity(self.base * other.base, base_unit(dimension), self._nature_with(other))

    __rmul__ = __mul__

    def __truediv__(self, other: Quantity | Number) -> Quantity:
        if not isinstance(other, Quantity):
            if other == 0:
                raise UndefinedError("division by zero")
            return Quantity(self.value / other, self.unit, self.nature)
        if other.value == 0:
            raise UndefinedError("division by zero")
        dimension = _combine(self.unit.dimension, other.unit.dimension, -1)
        return Quantity(self.base / other.base, base_unit(dimension), self._nature_with(other))

    def compare(self, other: Quantity) -> int:
        """-1, 0 or 1 after conversion. Comparing different dimensions is an error."""
        self._same_kind(other, "compare")
        return (self.base > other.base) - (self.base < other.base)

    def __str__(self) -> str:
        if self.unit is PERCENT or not self.unit.symbol:
            return format_number(self.value) + (" percent" if self.unit is PERCENT else "")
        singular = self.value == 1 and self.unit.singular
        return f"{format_number(self.value)} {self.unit.singular if singular else self.unit.symbol}"


def relative_change(new: Quantity, reference: Quantity) -> Quantity:
    """(new - reference) / reference, in percent. Undefined for a zero reference."""
    difference = new - reference
    if reference.value == 0:
        raise UndefinedError("a change relative to zero is undefined; compare absolute values")
    return Quantity(difference.base / reference.base * 100, PERCENT)


NUMBER_WORDS = {
    word: number
    for number, word in enumerate(
        ("zero", "one", "two", "three", "four", "five", "six")
        + ("seven", "eight", "nine", "ten", "eleven", "twelve")
    )
}


def parse_number(text: str) -> Quantity:
    """The value of a NUMBER token (SPEC.md 4.1). `99%` is 99 percent."""
    percent = text.endswith("%")
    digits = text.removesuffix("%").replace(",", "").replace("_", "")
    return Quantity(Fraction(digits), PERCENT if percent else ONE)


def format_number(value: Fraction) -> str:
    """Canonical text: commas between thousands (SPEC.md Q8), exact decimals, else a fraction."""
    value = Fraction(value)
    denominator = value.denominator
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    if denominator != 1:
        return f"{value.numerator:,}/{value.denominator:,}"
    sign = "-" if value < 0 else ""
    whole, rest = divmod(abs(value), 1)
    digits = ""
    while rest:
        rest *= 10
        digit, rest = divmod(rest, 1)
        digits += str(int(digit))
    return f"{sign}{int(whole):,}" + (f".{digits}" if digits else "")


def quantity(registry: Registry, number: str, unit: Iterable[str] = ()) -> Quantity:
    """A quantity from a NUMBER token and the unit words that follow it."""
    value = parse_number(number)
    words = list(unit)
    if not words:
        return value
    if value.unit is PERCENT:
        raise UnitError("a number that ends in % takes no unit")
    found = registry.parse(words)
    if found is None or found[1] != len(words):
        raise UnitError(f"'{' '.join(words)}' is not a unit")
    return Quantity(value.value, found[0])

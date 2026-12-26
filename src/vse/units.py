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
from dataclasses import dataclass, field
from fractions import Fraction


class UnitError(Exception):
    """Dimensions or kinds disagree. Becomes a `TypeError` diagnostic."""


class UndefinedError(Exception):
    """The value has no meaning, such as a change relative to zero."""


@dataclass(frozen=True)
class Base:
    """A base dimension, named by the unit that measures it.

    A count may be a kind of a more general count: prompt tokens are a kind of tokens.
    """

    singular: str
    plural: str
    kind_of: Base | None = None

    def ancestors(self) -> list[Base]:
        out, base = [], self.kind_of
        while base is not None:
            out.append(base)
            base = base.kind_of
        return out


Dimension = tuple[tuple[Base, int], ...]  # sorted by name, no zero exponents


def _combine(a: Dimension, b: Dimension, sign: int) -> Dimension:
    """Multiply (sign 1) or divide (sign -1) two dimensions.

    A specific count cancels against its general count (SPEC.md 7): prompt tokens times
    bytes per token gives bytes.
    """
    powers = dict(a)
    for base, exponent in b:
        powers[base] = powers.get(base, 0) + sign * exponent
    for base in list(powers):
        for general in base.ancestors():
            mine, theirs = powers.get(base, 0), powers.get(general, 0)
            if mine * theirs < 0:
                cancelled = min(abs(mine), abs(theirs)) * (1 if mine > 0 else -1)
                powers[base] = mine - cancelled
                powers[general] = theirs + cancelled
    return tuple(sorted(((b, e) for b, e in powers.items() if e), key=lambda p: p[0].singular))


def _symbol(dimension: Dimension) -> str:
    """Canonical text for a product of base units: `bytes/second`."""
    over = [b.plural if e == 1 else f"{b.plural}^{e}" for b, e in dimension if e > 0]
    under = [b.singular for b, e in dimension if e < 0 for _ in range(-e)]
    return "/".join(["·".join(over) or "1", *under]) if under else "·".join(over)


@dataclass(frozen=True)
class Unit:
    """Two units are equal when their factor and dimension are. The text is not compared."""

    symbol: str = field(compare=False)  # as written after a number: "GiB", "requests/second"
    factor: Fraction  # one of this unit, in base units
    dimension: Dimension
    singular: str = field(default="", compare=False)  # as written after "/" or "per"

    def per(self, term: Unit) -> Unit:
        """This unit divided by one unit-term, as the rate syntax of SPEC.md 7 writes it."""
        if not term.singular or "/" in term.singular:
            raise UnitError(f"'{term.symbol}' cannot follow '/' or 'per'")
        return Unit(
            f"{self.symbol}/{term.singular}",
            self.factor / term.factor,
            _combine(self.dimension, term.dimension, -1),
            f"{self.singular}/{term.singular}" if self.singular else "",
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
        self._counts: dict[Base, Unit] = {}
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
        names = [tuple(name.split(" ")) for name in {singular, plural}]
        for words in names:  # check every name before changing anything
            if words in self._units:
                # SPEC.md 7: core definitions cannot be redefined. Neither can a count.
                raise UnitError(f"the unit '{' '.join(words)}' is already defined")
        for words in names:
            self._units[words] = unit
            self._longest = max(self._longest, len(words))
        return unit

    def add_count(self, singular: str, plural: str, kind_of: str | Base | None = None) -> Unit:
        """Declare a kind of count. `kind_of` is a more general count it narrows.

        A `Base` need not be in this registry: its name then stays unusable as a unit.
        """
        general = kind_of if isinstance(kind_of, Base) else None
        if isinstance(kind_of, str):
            named = self._units.get(tuple(kind_of.split(" ")))
            general = next((b for b, u in self._counts.items() if u == named), None)
            if general is None:
                raise UnitError(f"'{kind_of}' is not a count")
        base = Base(singular, plural, general)
        unit = self._add(singular, plural, Fraction(1), ((base, 1),))
        self._counts[base] = unit
        return unit

    def is_core(self, words: Sequence[str]) -> bool:
        """Whether the words are a unit that SPEC.md 7 fixes."""
        return tuple(words) in self._core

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
        # Percent is a ratio, not a unit-term: it neither starts nor joins a rate.
        while unit is not PERCENT and used < len(words) and words[used] in ("/", "per"):
            following = self._term(words, used + 1)
            if following is None or following[0] is PERCENT:
                break
            unit, used = unit.per(following[0]), used + 1 + following[1]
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

    def narrow(self, quantity: Quantity, unit: Unit) -> Quantity:
        """Convert, also accepting a general count where a specific one is expected.

        "2048 tokens" is accepted where prompt tokens are expected. Output tokens are not:
        a specific count never converts to a different specific count, or to the general one.
        Each base of the quantity must match one base of the target with the same exponent:
        the same base, or a kind of it.
        """
        wanted = list(unit.dimension)
        for base, exponent in quantity.unit.dimension:
            exact = [w for w in wanted if w == (base, exponent)]
            kinds = [w for w in wanted if w[1] == exponent and base in w[0].ancestors()]
            if not exact and not kinds:
                wanted = None
                break
            wanted.remove((exact or kinds)[0])
        if wanted != []:
            raise UnitError(
                f"{quantity.unit.symbol or 'a number'} is not {unit.symbol or 'a number'}"
            )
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


def _exact(value: Number) -> Fraction:
    """Refuse floating point. Every value in the compiler is an exact rational."""
    if isinstance(value, float) or not isinstance(value, int | Fraction):
        raise TypeError(f"a quantity needs an exact number, not {type(value).__name__}")
    return Fraction(value)


@dataclass(frozen=True)
class Quantity:
    """A value with a unit. `nature` is "logical", "physical" or None (SPEC.md 7)."""

    value: Fraction
    unit: Unit = ONE
    nature: str | None = None

    def __post_init__(self) -> None:
        if self.nature not in (None, "logical", "physical"):
            raise ValueError(f"unknown nature: {self.nature}")
        object.__setattr__(self, "value", _exact(self.value))

    @property
    def base(self) -> Fraction:
        """The value in base units."""
        return self.value * self.unit.factor

    def to(self, unit: Unit) -> Quantity:
        if unit.dimension != self.unit.dimension:
            raise UnitError(f"{self.unit.symbol or 'a number'} is not {unit.symbol or 'a number'}")
        return Quantity(self.base / unit.factor, unit, self.nature)

    def _same_kind(self, other: Quantity, verb: str) -> None:
        if not isinstance(other, Quantity):
            raise UnitError(f"cannot {verb} a quantity and a bare Python number")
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

    def _nature_with(self, other: Quantity, dimension: Dimension) -> str | None:
        if self.nature and other.nature and self.nature != other.nature:
            raise UnitError("cannot combine a logical quantity with a physical quantity")
        # A ratio of two quantities of one nature is a plain number: 5 GiB of 10 GiB is half.
        return (self.nature or other.nature) if dimension else None

    def __add__(self, other: Quantity) -> Quantity:
        self._same_kind(other, "add")
        return Quantity(self.value + other.to(self.unit).value, self.unit, self.nature)

    def __sub__(self, other: Quantity) -> Quantity:
        self._same_kind(other, "subtract")
        return Quantity(self.value - other.to(self.unit).value, self.unit, self.nature)

    def __mul__(self, other: Quantity | Number) -> Quantity:
        if not isinstance(other, Quantity):
            return Quantity(self.value * _exact(other), self.unit, self.nature)
        dimension = _combine(self.unit.dimension, other.unit.dimension, 1)
        nature = self._nature_with(other, dimension)
        return Quantity(self.base * other.base, base_unit(dimension), nature)

    __rmul__ = __mul__

    def __truediv__(self, other: Quantity | Number) -> Quantity:
        if not isinstance(other, Quantity):
            if other == 0:
                raise UndefinedError("division by zero")
            return Quantity(self.value / _exact(other), self.unit, self.nature)
        if other.value == 0:
            raise UndefinedError("division by zero")
        dimension = _combine(self.unit.dimension, other.unit.dimension, -1)
        nature = self._nature_with(other, dimension)
        return Quantity(self.base / other.base, base_unit(dimension), nature)

    def compare(self, other: Quantity) -> int:
        """-1, 0 or 1 after conversion. Comparing different dimensions is an error.

        Use this, not `==`, to ask whether two quantities are the same amount: `==` is
        structural, so 1 GiB and 1024 MiB are different values that compare as 0.
        """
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
    digits = canonical_digits(text).removesuffix("%").replace(",", "")
    return Quantity(Fraction(digits), PERCENT if percent else ONE)


def canonical_digits(text: str) -> str:
    """A NUMBER token with commas between thousands (SPEC.md 4.4). The fraction stays as written."""
    whole, point, rest = text.replace(",", "").replace("_", "").partition(".")
    percent = "%" if whole.endswith("%") else ""
    whole = whole.removesuffix("%").lstrip("0") or "0"
    # Grouped as text, because Python refuses to convert a very long number.
    head = len(whole) % 3
    groups = [whole[:head]] * bool(head) + [whole[i : i + 3] for i in range(head, len(whole), 3)]
    return ",".join(groups) + percent + point + rest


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
    while rest:  # many digits at a time, and fewer than Python refuses to print
        some, rest = divmod(rest * 10**1000, 1)
        digits += f"{int(some):01000d}"
    digits = digits.rstrip("0")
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

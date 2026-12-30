"""Derived values with what they come from, as text and as JSON (SPEC.md section 8, issue #82)."""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from vse.budgets import Judged, Report
from vse.derive import ByClass, Derivation, Derived, Gap, Result
from vse.diagnostics import Diagnostic
from vse.model import ABOVE, Source
from vse.serialize import quantity_json, source_json
from vse.thresholds import Threshold
from vse.units import Quantity, format_number

SCALES = {f"{letter}iB": 1024 ** (n + 1) for n, letter in enumerate("KMGTP")}
SCALES |= {f"{letter}B": 1000 ** (n + 1) for n, letter in enumerate("KMGTP")}


def shown(quantity: Quantity) -> str:
    """A quantity, with a large number of bytes also in its shortest exact unit."""
    text = str(quantity)
    whole, _, rest = quantity.unit.symbol.partition("/")
    if whole != "bytes" or quantity.unit.factor != 1:
        return text
    amounts = [(Fraction(quantity.value, size), name) for name, size in SCALES.items()]
    # At most three decimals, so that the second form is exact and short.
    exact = [a for a in amounts if 1 <= abs(a[0]) < 1024 and (a[0] * 1000).denominator == 1]
    if not exact:
        return text
    amount, name = min(exact, key=lambda a: abs(a[0]))
    return f"{text} ({format_number(amount)} {name}{'/' + rest if rest else ''})"


def _line(ident: str, source: Source) -> str:
    where = " of the specification" if ident.startswith(ABOVE) else ""
    return f"line {source.span.line}{where}"


def _values(name: str, value: Result) -> list[str]:
    """One line for a value, or one for each class or each reason why there is none."""
    if isinstance(value, Quantity):
        return [f"{name} = {shown(value)}"]
    if isinstance(value, ByClass):
        return [f"{name} = {shown(one)}, for {ident}" for ident, one in value.values]
    reasons = [str(m) for m in value.missing] + [f"it contains {u}" for u in value.undefined]
    return [f"{name} has no value: {reason}" for reason in reasons]


def to_text(found: Derivation) -> str:
    """A block of lines for each definition. A line below another one says where that comes from."""
    if not found.derived:
        return "no definitions"
    return "\n\n".join("\n".join(_block(found, ident)) for ident in found.derived)


def _owner(found: Derivation, ident: str) -> str | None:
    """The owner of a defined term, by the ID that it has in the whole report."""
    owner = found.definitions[ident].owner
    if owner is None or owner.startswith(ABOVE) or not ident.startswith(ABOVE):
        return owner
    return ABOVE + owner


def _title(found: Derivation, ident: str) -> str:
    owner, term = _owner(found, ident), found.definitions[ident].term
    return f"{term} of {owner}" if owner is not None else term


def _block(found: Derivation, ident: str) -> list[str]:
    derived, source = found.derived[ident], found.definitions[ident].source
    out = _values(_title(found, ident), derived.value)
    out.append(f"  {_line(ident, source)}: {source.text}")
    out += [f"  assuming: {assumption}" for assumption in derived.assumptions]
    return out + _inputs(found, derived.inputs, 1)


def _inputs(
    found: Derivation, inputs: tuple[str, ...], depth: int, whole: bool = False
) -> list[str]:
    """What a value comes from. With `whole`, also what the definitions among it come from."""
    out: list[str] = []
    seen: set[str] = set()
    pending = [(key, depth) for key in reversed(inputs)]

    def add(key: str, depth: int) -> None:
        pad = "  " * depth
        if key in found.definitions:
            where = _line(key, found.definitions[key].source)
            if isinstance(found.derived[key].value, Gap):  # the reasons are in its own block
                out.append(f"{pad}{_title(found, key)} has no value: see {where}")
                return
            lines = _values(_title(found, key), found.derived[key].value)
            if whole and key in seen:
                out.extend(f"{pad}{line} (see above)" for line in lines)
                return
            seen.add(key)
            out.extend(pad + line for line in lines)
            if whole:
                out.append(f"{pad}  {where}: {found.definitions[key].source.text}")
                below = found.derived[key].inputs
                pending.extend((i, depth + 1) for i in reversed(below))
            else:
                out.append(f"{pad}  defined on {where}")
            return
        given = found.inputs[key]
        lines = _values(f"{given.name} of {given.owner}", given.value)
        if key in seen:
            out.extend(f"{pad}{line} (see above)" for line in lines)
            return
        seen.add(key)
        out.extend(pad + line for line in lines)
        if given.stated is not None and given.source is not None:
            stands = f", and {given.symbol} is {given.value}" if given.symbol is not None else ""
            out.append(f"{pad}  {_line(given.stated, given.source)}: {given.source.text}{stands}")
        else:
            out.append(f"{pad}  by {given.by}: {given.formula}")
        pending.extend((below, depth + 1) for below in reversed(given.inputs))

    while pending:  # not recursive, because a chain of edges can be long
        add(*pending.pop())
    return out


def _value(value: Result) -> dict[str, Any] | None:
    if isinstance(value, Quantity):
        return {"quantity": quantity_json(value)}
    if isinstance(value, ByClass):
        return {"by_class": [{"class": i, "quantity": quantity_json(q)} for i, q in value.values]}
    return None


def _gap(value: Result) -> dict[str, Any]:
    gap = value if isinstance(value, Gap) else Gap()
    return {
        "missing": [
            {"kind": m.kind, "name": m.name, "owner": m.owner, "message": str(m)}
            for m in gap.missing
        ],
        "undefined": list(gap.undefined),
    }


def to_json(found: Derivation) -> dict[str, Any]:
    """`inputs` hold IDs of entries of the two lists. A null value has its reasons beside it."""
    return {
        "derived": [
            {
                "id": ident,
                "term": found.definitions[ident].term,
                "owner": _owner(found, ident),
                "value": _value(derived.value),
                **_gap(derived.value),
                "assumptions": list(derived.assumptions),
                "inputs": list(derived.inputs),
                "source": source_json(found.definitions[ident].source),
            }
            for ident, derived in found.derived.items()
        ],
        "inputs": [
            {
                "id": given.id,
                "name": given.name,
                "owner": given.owner,
                "value": _value(given.value),
                **_gap(given.value),
                "symbol": given.symbol,
                "formula": given.formula,
                "assumes": given.assumes,
                "inputs": list(given.inputs),
                "stated_by": given.stated,
                "source": source_json(given.source) if given.source is not None else None,
            }
            for given in found.inputs.values()
        ],
    }


# Requirements ------------------------------------------------------------------------------


def _quantity(ident: str, rule: Threshold) -> str:
    """The quantity that a requirement limits, as the report names it."""
    name, owner = rule.quantity.name, rule.quantity.owner
    if owner is None:
        return name
    above = ident.startswith(ABOVE) and not owner.startswith(ABOVE)
    return f"{name} of {ABOVE if above else ''}{owner}"


def _amounts(side: Derived, classes: tuple[str, ...]) -> list[Quantity]:
    """The value of one side for each of the classes, or the only one."""
    if isinstance(side.value, ByClass):
        values = dict(side.value.values)
        return [values[i] for i in classes]
    assert isinstance(side.value, Quantity)
    return [side.value] * max(len(classes), 1)


def _comparison(ident: str, judged: Judged) -> str:
    """The numbers that decide a requirement: of the classes that break it, if some do."""
    rule = judged.requirement.predicate
    assert isinstance(rule, Threshold) and judged.value is not None and judged.limit is not None
    sides = [side.value for side in (judged.value, judged.limit)]
    classes = judged.failing or next(
        (tuple(i for i, _ in s.values) for s in sides if isinstance(s, ByClass)), ()
    )
    pairs = zip(_amounts(judged.value, classes), _amounts(judged.limit, classes), strict=True)
    parts = [
        f"{shown(value)}, and the limit is {rule.comparison} {shown(at)}" for value, at in pairs
    ]
    if classes:
        parts = [f"{part}, for {i}" for part, i in zip(parts, classes, strict=True)]
    return f"{_quantity(ident, rule)} is {'; '.join(parts)}"


def _reasons(judged: Judged) -> list[str]:
    undefined = [f"it contains {u}" for u in judged.gap.undefined]
    return [str(m) for m in judged.gap.missing] + undefined


def _used(judged: Judged) -> tuple[str, ...]:
    sides = [side.inputs for side in (judged.value, judged.limit) if side is not None]
    return tuple(dict.fromkeys(i for side in sides for i in side))


def findings(report: Report) -> list[Diagnostic]:
    """One for each requirement that a derived value breaks, with its whole chain."""
    out = []
    for ident, judged in report.findings().items():
        chain = [f"assuming: {assumption}" for assumption in judged.assumptions]
        chain += _inputs(report.values, _used(judged), 0, whole=True)
        span = judged.requirement.source.span
        out.append(Diagnostic("Finding", span, _comparison(ident, judged), chain=tuple(chain)))
    return out


def _judged(report: Report, ident: str, judged: Judged) -> list[str]:
    source = judged.requirement.source
    where = f"  {_line(ident, source)}: {source.text}"
    if judged.outcome is None:
        return [f"{ident} has no derived result: {why}" for why in _reasons(judged)] + [where]
    out = [f"{ident}: {judged.outcome} (derived)", where, f"  {_comparison(ident, judged)}"]
    out += [f"  assuming: {assumption}" for assumption in judged.assumptions]
    return out + _inputs(report.values, _used(judged), 1)


def report_text(report: Report) -> str:
    """The definitions, and then every requirement, also one without a result."""
    blocks = [to_text(report.values)]
    blocks += ["\n".join(_judged(report, ident, j)) for ident, j in report.judged.items()]
    return "\n\n".join(blocks)


def _side(side: Derived | None) -> dict[str, Any] | None:
    if side is None:
        return None
    return {"value": _value(side.value), **_gap(side.value), "inputs": list(side.inputs)}


def report_json(report: Report) -> dict[str, Any]:
    """`outcome` is null for a requirement without a derived result."""
    requirements = [
        {
            "id": ident,
            "outcome": judged.outcome,
            "evidence": "Derived" if judged.outcome is not None else None,
            "comparison": rule.comparison
            if isinstance(rule := judged.requirement.predicate, Threshold)
            else None,
            "quantity": _side(judged.value),
            "limit": _side(judged.limit),
            "failing_classes": list(judged.failing),
            **_gap(judged.gap),
            "assumptions": list(judged.assumptions),
            "source": source_json(judged.requirement.source),
        }
        for ident, judged in report.judged.items()
    ]
    return {**to_json(report.values), "requirements": requirements}

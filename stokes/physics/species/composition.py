"""A mixture's composition as text, parsed against a mechanism's species (ADR-0052 decision 5).

The grammar is closed: ``NAME: number`` pairs separated by commas or semicolons, where ``NAME`` is
one of the mechanism's species (exactly as the mechanism spells it, ``CH2(S)`` included) and the
number is a non-negative decimal. Fractions are normalised to sum to one, but a sum more than 1 %
away from one is refused: "O2: 0.21, N2: 0.97" is a typing error, not a mixture to rescale.

Mole fractions become mass fractions with the mechanism's molar masses. Results are tuples of
``(species, fraction)`` in the mechanism's species order, with zero fractions dropped, so the same
mixture always reads back the same way.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence

from stokes.errors import StokesError

#: How far the typed fractions may sum from one before the text is refused.
SUM_TOLERANCE = 0.01
#: The most text a composition may be; a mixture of every GRI species fits in well under this.
MAX_TEXT = 4000
BASES: tuple[str, ...] = ("mass", "mole")

_PAIR = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9()\-+*_]*?)\s*[:=]\s*([0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*$"
)


class CompositionInvalid(StokesError):
    """A composition that cannot be read, names a species the mechanism lacks, or does not sum
    to one."""

    code = "species.composition"


Fractions = tuple[tuple[str, float], ...]


def parse(text: str, species: Sequence[str]) -> dict[str, float]:
    """The fractions ``text`` gives, by species, before normalising. Empty text is an empty map."""
    if len(text) > MAX_TEXT:
        raise CompositionInvalid(f"a composition is at most {MAX_TEXT} characters")
    known = set(species)
    found: dict[str, float] = {}
    for part in re.split(r"[;,](?![^()]*\))", text):
        if not part.strip():
            continue
        match = _PAIR.match(part)
        if match is None:
            raise CompositionInvalid(
                f"{part.strip()!r} is not 'SPECIES: fraction'",
                details={"text": part.strip()[:80]},
            )
        name, value = match.group(1), float(match.group(2))
        if name not in known:
            hint = next((s for s in species if s.upper() == name.upper()), None)
            raise CompositionInvalid(
                f"{name!r} is not a species of this mechanism"
                + (f"; did you mean {hint!r}?" if hint else ""),
                details={"species": name},
            )
        if name in found:
            raise CompositionInvalid(f"{name!r} is given twice", details={"species": name})
        if not math.isfinite(value) or value < 0:
            raise CompositionInvalid(f"{name!r} has a negative or non-finite fraction")
        found[name] = value
    return found


def normalised(
    text: str,
    species: Sequence[str],
    molar_masses: Mapping[str, float],
    basis: str = "mass",
) -> Fractions:
    """Mass fractions in the mechanism's species order; refuses an empty or unbalanced mixture."""
    if basis not in BASES:
        raise CompositionInvalid(f"basis must be one of {', '.join(BASES)}; got {basis!r}")
    found = parse(text, species)
    total = sum(found.values())
    if not found or total <= 0:
        raise CompositionInvalid("a composition needs at least one species with a fraction above 0")
    if abs(total - 1.0) > SUM_TOLERANCE:
        raise CompositionInvalid(
            f"the {basis} fractions sum to {total:.4g}, not 1",
            details={"sum": total, "basis": basis},
        )
    if basis == "mole":
        weighted = {name: value * molar_masses[name] for name, value in found.items()}
        total = sum(weighted.values())
        found = weighted
    return tuple((name, found[name] / total) for name in species if found.get(name, 0.0) > 0)


def mean_molar_mass(fractions: Fractions, molar_masses: Mapping[str, float]) -> float:
    """The mixture's molar mass from its mass fractions, in the molar masses' unit."""
    return 1.0 / sum(y / molar_masses[name] for name, y in fractions)


def text_of(fractions: Fractions) -> str:
    """The canonical text for a composition, as `parse` reads it back."""
    return ", ".join(f"{name}: {value:.6g}" for name, value in fractions)

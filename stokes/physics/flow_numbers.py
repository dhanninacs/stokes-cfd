"""The dimensionless numbers that say what kind of flow a case has, and the words for them.

Standard definitions (White, *Fluid Mechanics*, ch. 6, and Incropera et al., *Fundamentals of Heat
and Mass Transfer*, ch. 6, 8 and 9), each tested against a case worked by hand:

    D_h = 4 A / P_wetted            Re = rho U D_h / mu          Pr = mu cp / k
    Ma  = U / sqrt(gamma R T), gamma = cp / (cp - R)
    Gr  = g beta dT D_h^3 / nu^2    Ri = Gr / Re^2

A fluid whose viscosity follows the strain rate has no single Re. For the power law the
generalised number of Metzner and Reed (1955) is used, ``rho U^(2-n) D^n /
(8^(n-1) k ((3n+1)/(4n))^n)``, which keeps ``f = 64 / Re`` and so the laminar limit; for the
others the viscosity is taken at the Newtonian wall shear rate ``8 U / D_h``, and the reply says so.

**The thresholds are those of a round pipe**: below 2300 a disturbance dies out, by 4000 the flow is
usually turbulent. Other ducts come close with D_h; free jets, bends, separated and external flow do
not follow them, so the text stays a suggestion. Like every formula here: to be checked by a person.

Import rule: the standard library only.
"""

from __future__ import annotations

import math

GAS_CONSTANT = 8.31446261815324
LAMINAR_BELOW = 2300.0
TURBULENT_ABOVE = 4000.0
SOURCE = (
    "round-pipe values (White, Fluid Mechanics, ch. 6), applied with the hydraulic diameter; "
    "other shapes differ"
)
#: Richardson numbers between which forced and natural convection both matter (Incropera, ch. 9).
MIXED = (0.1, 10.0)
#: Above this Mach number the density changes by about 5 % (White, ch. 9).
COMPRESSIBLE_ABOVE = 0.3

LAMINAR, TRANSITIONAL, TURBULENT = "laminar", "transitional", "turbulent"


def hydraulic_diameter(area: float, perimeter: float) -> float | None:
    """``4 A / P``, or None when no wall touches the opening."""
    return 4.0 * area / perimeter if area > 0.0 and perimeter > 0.0 else None


def reynolds(density: float, speed: float, diameter: float, viscosity: float) -> float:
    return density * speed * diameter / viscosity


def power_law_reynolds(
    density: float, speed: float, diameter: float, consistency: float, exponent: float
) -> float:
    """Metzner and Reed's generalised number; Newton's for an exponent of 1."""
    n = exponent
    shape = 8.0 ** (n - 1.0) * ((3.0 * n + 1.0) / (4.0 * n)) ** n
    return float(density * speed ** (2.0 - n) * diameter**n / (consistency * shape))


def prandtl(viscosity: float, specific_heat: float, conductivity: float) -> float:
    return viscosity * specific_heat / conductivity


def mach(speed: float, temperature: float, specific_heat: float, molar_mass: float) -> float | None:
    """The Mach number of an ideal gas, or None when cp does not exceed R / M."""
    gas = GAS_CONSTANT / molar_mass
    if specific_heat <= gas or temperature <= 0.0:
        return None
    return speed / math.sqrt(specific_heat / (specific_heat - gas) * gas * temperature)


def grashof(
    gravity: float, expansion: float, difference: float, length: float, kinematic: float
) -> float:
    return gravity * expansion * difference * length**3 / kinematic**2


def regime(value: float) -> str:
    if value < LAMINAR_BELOW:
        return LAMINAR
    return TRANSITIONAL if value <= TURBULENT_ABOVE else TURBULENT


def convection(richardson: float) -> str:
    """Which kind of convection the Richardson number says carries the flow."""
    low, high = MIXED
    if richardson < low:
        return "forced"
    return "mixed" if richardson <= high else "natural"

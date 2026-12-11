"""Published correlations the turbulent preview is judged against (pure functions, no GPU).

Darcy friction factors ``f`` (four times the Fanning factor) and Nusselt numbers for a smooth round
pipe; a square duct is read on its hydraulic diameter, which is the usual practice and carries a
known deviation of roughly 10 % (the corners' secondary flow).
"""

from __future__ import annotations

import math

#: Fanning friction factor times Reynolds number of fully developed laminar flow: Shah and London
#: for the square duct, Hagen-Poiseuille for the pipe.
LAMINAR_FRE = {"duct": 14.227, "pipe": 16.0}


def petukhov_friction(reynolds: float) -> float:
    """Darcy friction factor of a smooth pipe, Petukhov: ``(0.790 ln Re - 1.64)^-2``
    (3,000 to 5 million)."""
    return float((0.790 * math.log(reynolds) - 1.64) ** -2)


def blasius_friction(reynolds: float) -> float:
    """Darcy friction factor of a smooth pipe, Blasius: ``0.316 Re^-0.25`` (below 100,000)."""
    return float(0.316 * reynolds**-0.25)


def gnielinski_nusselt(reynolds: float, prandtl: float, friction: float | None = None) -> float:
    """Fully developed Nusselt number, Gnielinski (1976), with Petukhov's friction unless given:
    ``(f/8)(Re - 1000)Pr / (1 + 12.7 sqrt(f/8)(Pr^(2/3) - 1))``."""
    f = petukhov_friction(reynolds) if friction is None else friction
    return float(
        (f / 8.0)
        * (reynolds - 1000.0)
        * prandtl
        / (1.0 + 12.7 * math.sqrt(f / 8.0) * (prandtl ** (2.0 / 3.0) - 1.0))
    )


def entrance_factor(length_over_diameter: float) -> float:
    """The mean Nusselt number of a duct ``L/D`` long over its fully developed one (Gnielinski's
    ``1 + (D/L)^(2/3)``), for the length-averaged figure."""
    return float(1.0 + length_over_diameter ** (-2.0 / 3.0))


def wall_units(speed: float, friction: float, viscosity: float, distance: float) -> float:
    """``y+`` of a point ``distance`` from the wall: ``distance * u_tau / nu`` with the wall shear
    velocity ``u_tau = U sqrt(f / 8)`` from a Darcy friction factor."""
    return distance * speed * math.sqrt(friction / 8.0) / viscosity


def percent(value: float, reference: float) -> float:
    """``value`` against ``reference`` as a signed percentage."""
    return 100.0 * (value / reference - 1.0)

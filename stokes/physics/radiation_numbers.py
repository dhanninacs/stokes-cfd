"""Thermal radiation's hand formulas (ADR-0058).

Standard relations (Incropera et al., *Fundamentals of Heat and Mass Transfer*, ch. 1 and 13;
Modest, *Radiative Heat Transfer*, for the slabs), each tested against a case worked by hand:

    black emission              E = sigma T^4
    radiation coefficient       h_r = e sigma (T1 + T2) (T1^2 + T2^2)      (Incropera eq. 1.9)
    grey parallel plates, transparent gas
                                q = sigma (T1^4 - T2^4) / (1/e1 + 1/e2 - 1)
    black plates with a grey gas between them, no conduction, in the P1 approximation
                                q = sigma (T1^4 - T2^4) / (1 + 3 a L / 4)

Like every formula here: to be checked by a person. Standard library only.
"""

from __future__ import annotations

#: The Stefan-Boltzmann constant, W/(m2 K4) (CODATA 2018, exact from the SI's defining constants).
STEFAN_BOLTZMANN = 5.670374419e-8

#: The usual span of the convection coefficient, W/(m2 K), for a gas that moves by buoyancy alone
#: and for one that is driven (Incropera, Table 1.1). Orders of magnitude, not a design value.
FREE_GAS = (2.0, 25.0)
FORCED_GAS = (25.0, 250.0)
CONVECTION_SOURCE = "typical values for gases (Incropera et al., Table 1.1)"
COEFFICIENT_SOURCE = "h_r = e sigma (T1 + T2)(T1^2 + T2^2) (Incropera et al., eq. 1.9)"

#: A share of the convective heat above which radiation is worth solving.
MATTERS_ABOVE = 0.1


def radiation_coefficient(emissivity: float, hot: float, cold: float) -> float:
    """``h_r``, W/(m2 K): the radiation between a surface and its surroundings as a coefficient."""
    return emissivity * STEFAN_BOLTZMANN * (hot + cold) * (hot * hot + cold * cold)


def plate_exchange(hot: float, cold: float, e_hot: float = 1.0, e_cold: float = 1.0) -> float:
    """W/m2 between two large parallel grey plates with a transparent gas between them."""
    black = STEFAN_BOLTZMANN * (hot**4 - cold**4)
    return black / (1.0 / e_hot + 1.0 / e_cold - 1.0)


def p1_slab(hot: float, cold: float, optical_thickness: float) -> float:
    """W/m2 the P1 model carries between black plates with a grey gas at radiative equilibrium."""
    return STEFAN_BOLTZMANN * (hot**4 - cold**4) / (1.0 + 0.75 * optical_thickness)


def radiative_wall_temperature(hottest: float, flux: float, emissivity: float) -> float:
    """K: the most a wall given ``flux`` W/m2 can reach when radiation alone carries it away, to
    surroundings no hotter than ``hottest``."""
    return float((hottest**4 + max(flux, 0.0) / (emissivity * STEFAN_BOLTZMANN)) ** 0.25)


def wall_gain(emissivity: float, temperature: float, conductance: float) -> float:
    """How strongly a wall's own radiation answers a change of its temperature, over conduction
    into the cell beside it: ``4 e sigma T^3 / (k / delta)``."""
    return 4.0 * emissivity * STEFAN_BOLTZMANN * temperature**3 / conductance

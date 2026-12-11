"""An equilibrium flamelet table for Fast mode's reacting preview (ADR-0047 addendum 11).

Runs **inside the materials worker** (``worker_main``'s ``flamelet`` request): Cantera is
imported in the function here and nowhere in the API process.

Two streams, a fuel and an oxidiser, mix along the mixture fraction ``Z`` (1 the fuel, 0 the
oxidiser): the elements and the enthalpy mix linearly, and each mixture is taken to chemical
equilibrium at constant enthalpy and pressure (``equilibrate("HP")``), the infinitely fast chemistry
of a Burke-Schumann flame with every product species. With ``react`` off the mixture is frozen. The
table is sampled uniformly in ``Z ** (1/3)``, which puts most points near the lean side where a
hydrocarbon or hydrogen flame's stoichiometric mixture fraction lies (0.028 for hydrogen in air).

**A strained flamelet** (``strain`` > 0, 1/s): the table is instead read from a laminar counter-flow
diffusion flame at that global strain (Cantera's ``CounterflowDiffusionFlame``, unity Lewis number,
the same transport the solve's default ``unityLewisFourier`` takes), mapped onto the mixture
fraction. Its peak sits below equilibrium by the heat that diffuses away from the reaction zone and
the radicals left unrecombined: for hydrogen in air at 293 K, 2277 K at a strain of 48 1/s and
2096 K at 765 1/s against equilibrium's 2395 K. A flame that does not burn at that strain
(``Tmax`` within ``EXTINCT_RISE`` of the inlets) falls back to equilibrium, and the reply says so.

**The case's own counter-flow** (``counterflow``: ``{"width", "u_fuel", "u_ox"}``, m and m/s): when
the case's fuel and oxidiser inlets face each other, its flame is a counter-flow in that gap at
those speeds, and the table is that flame. The gap matters as much as the strain: hydrogen in air
between inlets 20 mm apart at 0.1 m/s peaks at 2277 K, the same flame in an 80 mm gap at the same
scalar dissipation 50 K hotter, because the cold inlets close by draw heat from it. Should that
flame not burn (or not solve), the strained flamelet above is taken instead.

The reply carries the table flame's scalar dissipation at the stoichiometric mixture fraction,
``chi_st = 2 alpha |dZ/dx|^2`` there (1/s), the flamelet's own measure of how hard it is strained.

**Other streams** (``others``: a list of ``{"T", "Y"}``): an inlet that is neither the fuel nor the
oxidiser, such as a pilot of burnt gas, enters at its own mixture fraction, Bilger's on the two
streams (``others_z``); the table still mixes the two streams only, so such a stream is taken to be
what they make at that mixture fraction (a pilot burning the same fuel in the same air is).
"""

from __future__ import annotations

import math
import warnings
from typing import Any

#: Points in the table.
POINTS = 128
#: A counter-flow flame whose hottest point is less than this above its inlets did not burn, K.
EXTINCT_RISE = 300.0


def flamelet(message: dict[str, Any]) -> dict[str, Any]:  # Any: JSON in and out
    """The table: ``z``, ``T`` (K), ``rho`` (kg/m3), ``mu`` (Pa s), ``alpha`` (m2/s, the thermal
    diffusivity, which unity Lewis number gives every species), ``Y`` (species -> mass fractions),
    and the stoichiometric mixture fraction."""
    import cantera as ct
    import numpy as np

    from stokes.physics.materials.mechanism_convert import BUILTIN

    source = str(message.get("source", ""))
    text = message.get("text")
    if source in BUILTIN:
        gas = ct.Solution(BUILTIN[source][0])
    elif isinstance(text, str) and text:
        gas = ct.Solution(yaml=text)
    else:
        raise ValueError(f"unknown mechanism {source!r}")
    pressure = float(message.get("pressure") or ct.one_atm)
    react = bool(message.get("react", True))
    points = int(message.get("points") or POINTS)

    def stream(entry: dict[str, Any]) -> tuple[Any, float]:  # Any: an ndarray
        gas.TPY = float(entry["T"]), pressure, {str(k): float(v) for k, v in entry["Y"].items()}
        return gas.Y.copy(), float(gas.enthalpy_mass)

    y_fuel, h_fuel = stream(message["fuel"])
    y_ox, h_ox = stream(message["oxidiser"])
    # The stoichiometric mixture fraction: where the fuel's and the oxidiser's elements balance.
    gas.TPY = 300.0, pressure, y_fuel
    phi_fuel = _oxygen_need(gas)
    gas.TPY = 300.0, pressure, y_ox
    phi_ox = _oxygen_need(gas)
    z_st = -phi_ox / (phi_fuel - phi_ox) if phi_fuel != phi_ox else 0.0
    s = np.linspace(0.0, 1.0, points)
    z = s**3
    own = message.get("counterflow") or None
    strained, model, strain = (
        _strained(gas, message, pressure, z, z_st) if react else (None, "equilibrium", 0.0)
    )
    chi_st = strained[2] if strained is not None else 0.0
    temperature, rho, mu, alpha = [], [], [], []
    fractions = np.zeros((points, gas.n_species))
    for i, zi in enumerate(z):
        if strained is not None:
            gas.TPY = strained[0][i], pressure, strained[1][i]
        else:
            y = zi * y_fuel + (1.0 - zi) * y_ox
            h = zi * h_fuel + (1.0 - zi) * h_ox
            gas.HPY = h, pressure, y
            if react and 0.0 < zi < 1.0:
                with warnings.catch_warnings():
                    # A stream below the thermo fits' 300 K (a 293 K inlet) is read a few kelvin
                    # past their range, which Cantera warns about once per point: harmless, and
                    # 128 of them buried the worker's log.
                    warnings.filterwarnings("ignore", message=".*outside valid range.*")
                    gas.equilibrate("HP")
        temperature.append(gas.T)
        rho.append(gas.density)
        mu.append(gas.viscosity)
        alpha.append(gas.thermal_conductivity / (gas.density * gas.cp_mass))
        fractions[i] = gas.Y
    kept = [k for k in range(gas.n_species) if fractions[:, k].max() > 1e-6]
    beta_fuel = _bilger(gas, 300.0, pressure, y_fuel)
    beta_ox = _bilger(gas, 300.0, pressure, y_ox)
    others_z = [
        (_bilger(gas, 300.0, pressure, stream(entry)[0]) - beta_ox) / (beta_fuel - beta_ox)
        for entry in message.get("others") or []
    ]
    return {
        "z": z.tolist(),
        "T": temperature,
        "rho": rho,
        "mu": mu,
        "alpha": alpha,
        "Y": {gas.species_names[k]: fractions[:, k].tolist() for k in kept},
        "z_st": float(z_st),
        "react": react,
        "model": model,
        "strain": strain if strained is not None else 0.0,
        "chi_st": chi_st,
        "width": float(own["width"]) if model == "counterflow" and own else 0.0,
        "others_z": [float(v) for v in others_z],
    }


def _strained(
    gas: Any,  # Any: a cantera.Solution
    message: dict[str, Any],  # Any: JSON
    pressure: float,
    z: Any,  # Any: an ndarray
    z_st: float,
) -> tuple[tuple[Any, Any, float] | None, str, float]:  # Any: ndarrays
    """The table's counter-flow flame (``_counterflow``'s), its model and its global strain (1/s):
    the case's own between its facing inlets when the message gives them and it burns, else the
    equal-momentum flame at the message's strain; ``(None, "equilibrium", 0)`` without a strain."""
    own = message.get("counterflow") or None
    if own:
        width, u_fuel, u_ox = float(own["width"]), float(own["u_fuel"]), float(own["u_ox"])
        found = _counterflow(gas, message, pressure, z, z_st, width, u_fuel, u_ox)
        if found is not None:
            return found, "counterflow", (u_fuel + u_ox) / width
    strain = float(message.get("strain") or 0.0)
    if strain <= 0.0:
        return None, "equilibrium", 0.0
    width = 0.02 * min(4.0, max(0.25, math.sqrt(50.0 / strain)))
    found = _counterflow(gas, message, pressure, z, z_st, width, None, strain * width / 4.0)
    return found, ("strained" if found is not None else "equilibrium (extinguished)"), strain


def _counterflow(
    gas: Any,  # Any: a cantera.Solution
    message: dict[str, Any],  # Any: JSON
    pressure: float,
    z: Any,  # Any: an ndarray
    z_st: float,
    width: float,
    u_fuel: float | None,
    u_ox: float,
) -> tuple[Any, Any, float] | None:  # Any: ndarrays
    """Temperature and mass fractions at mixture fractions ``z`` from a counter-flow diffusion flame
    between inlets ``width`` (m) apart, and its scalar dissipation at ``z_st`` (1/s); None when it
    does not burn. ``u_fuel`` None meets the oxidiser with equal momentum, so Seshadri and
    Williams' global strain is ``4 u_ox / width``."""
    import cantera as ct
    import numpy as np

    fuel, ox = message["fuel"], message["oxidiser"]

    def composition(entry: dict[str, Any]) -> dict[str, float]:  # Any: JSON
        return {str(k): float(v) for k, v in entry["Y"].items()}

    gas.TPY = float(fuel["T"]), pressure, composition(fuel)
    rho_fuel = gas.density
    gas.TPY = float(ox["T"]), pressure, composition(ox)
    rho_ox = gas.density
    if u_fuel is None:
        u_fuel = u_ox * math.sqrt(rho_ox / rho_fuel)
    flame = ct.CounterflowDiffusionFlame(gas, width=width)
    flame.transport_model = "unity-Lewis-number"
    flame.P = pressure
    flame.fuel_inlet.Y, flame.fuel_inlet.T = composition(fuel), float(fuel["T"])
    flame.fuel_inlet.mdot = rho_fuel * u_fuel
    flame.oxidizer_inlet.Y, flame.oxidizer_inlet.T = composition(ox), float(ox["T"])
    flame.oxidizer_inlet.mdot = rho_ox * u_ox
    flame.set_refine_criteria(ratio=3, slope=0.08, curve=0.15, prune=0.03)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*outside valid range.*")
        try:
            flame.solve(loglevel=0, auto=True)
        except ct.CanteraError:
            return None
    inlets = max(float(fuel["T"]), float(ox["T"]))
    if float(flame.T.max()) < inlets + EXTINCT_RISE:
        return None
    # Bilger's coupling function, normalised by the STREAMS: Cantera's own `mixture_fraction`
    # normalises by the end points of the grid, and at a low strain products and nitrogen diffuse
    # up to the fuel inlet (its hydrogen-element fraction was 0.57 at 0.1 m/s in 20 mm), which
    # stretched the table along Z by 1.75 and put its peak at Z = 0.057 for a Z_st of 0.0285.
    beta_fuel = _bilger(gas, float(fuel["T"]), pressure, composition(fuel))
    beta_ox = _bilger(gas, float(ox["T"]), pressure, composition(ox))
    beta = np.array([_bilger(gas, 300.0, pressure, flame.Y[:, j]) for j in range(flame.T.size)])
    zf = (beta - beta_ox) / (beta_fuel - beta_ox)
    alpha = flame.thermal_conductivity / (flame.density * flame.cp_mass)
    chi = 2.0 * alpha * np.gradient(zf, flame.grid) ** 2
    by_z = np.argsort(zf)
    chi_st = float(np.interp(z_st, zf[by_z], chi[by_z]))
    ends = (
        (float(ox["T"]), _vector(gas, composition(ox))),
        (float(fuel["T"]), _vector(gas, composition(fuel))),
    )
    t_out, y_out = _onto(z, zf, flame.T, flame.Y, ends)
    return t_out, y_out, chi_st


def _onto(
    z: Any,  # Any: ndarrays throughout
    zf: Any,
    temperature: Any,
    fractions: Any,
    ends: tuple[tuple[float, Any], tuple[float, Any]],
) -> tuple[Any, Any]:
    """A flame's temperature and mass fractions (on its grid, at mixture fractions ``zf``) at the
    table's ``z``; ``ends`` are the oxidiser's and the fuel's own ``(T, Y)``."""
    import numpy as np

    zf = np.clip(zf, 0.0, 1.0)
    order = np.argsort(zf)
    zf, keep = np.unique(zf[order], return_index=True)
    # The ends are the streams themselves. A counter-flow's inlets sit inside 0 and 1, far inside
    # in a narrow gap at a low strain (products diffuse up to the fuel inlet: Z reached only 0.65
    # between inlets 20 mm apart at 0.1 m/s), so the mixtures past the flame's own range are its
    # last state mixed with the stream, linearly in Z as an inert mixing is. Held at the flame's
    # last state instead, they were cold products, 9% water in what is nearly pure hydrogen.
    temperature = temperature[order][keep]
    fractions = fractions[:, order][:, keep]
    if zf[0] > 0.0:
        zf = np.concatenate([[0.0], zf])
        temperature = np.concatenate([[ends[0][0]], temperature])
        fractions = np.concatenate([ends[0][1][:, None], fractions], axis=1)
    if zf[-1] < 1.0:
        zf = np.concatenate([zf, [1.0]])
        temperature = np.concatenate([temperature, [ends[1][0]]])
        fractions = np.concatenate([fractions, ends[1][1][:, None]], axis=1)
    t_out = np.interp(z, zf, temperature)
    y_out = np.stack([np.interp(z, zf, row) for row in fractions], axis=1)
    t_out[0], y_out[0] = ends[0]
    t_out[-1], y_out[-1] = ends[1]
    y_out = np.clip(y_out, 0.0, None)
    y_out /= y_out.sum(axis=1, keepdims=True)
    return t_out, y_out


def _bilger(
    gas: Any, temperature: float, pressure: float, fractions: Any
) -> float:  # Any: Solution
    """Bilger's coupling function ``2 Z_C / W_C + Z_H / (2 W_H) - Z_O / W_O`` of a composition."""
    gas.TPY = temperature, pressure, fractions
    value = 0.0
    for name, weight in (("C", 2.0), ("H", 0.5), ("O", -1.0)):
        if name in gas.element_names:
            value += weight * gas.elemental_mass_fraction(name) / gas.atomic_weight(name)
    return float(value)


def _vector(gas: Any, fractions: dict[str, float]) -> Any:  # Any: a cantera.Solution, an ndarray
    gas.TPY = 300.0, gas.P, fractions
    return gas.Y.copy()


def _oxygen_need(gas: Any) -> float:  # Any: a cantera.Solution
    """Moles of O atoms short per kg for complete oxidation (C to CO2, H to H2O): positive for a
    fuel, negative for an oxidiser."""
    need = 0.0
    for name, coefficient in (("C", 2.0), ("H", 0.5), ("O", -1.0)):
        if name in gas.element_names:
            need += coefficient * gas.elemental_mass_fraction(name) / gas.atomic_weight(name)
    return need

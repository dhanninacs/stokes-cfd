"""`solve.radiation_advice`: how much radiation would carry beside convection, before a run.

**It suggests and never changes anything**, as `solve.flow_regime` does for turbulence. The two
temperatures are the hottest and the coldest the set-up gives anything; the radiation between them
as a coefficient, `h_r = e sigma (T1 + T2)(T1^2 + T2^2)`, is set against the usual span of the
convection coefficient of a gas. Where a wall has only a heat flux its temperature is a result, so
the comparison is left out and the reply says so. Liquids are left alone: they stop thermal
radiation close to the surface, so it adds nothing that conduction does not carry.

Formulas and the span: `stokes.physics.radiation_numbers`. Read-only, not journaled.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, command
from stokes.physics import radiation_numbers as rn

if TYPE_CHECKING:
    from stokes.model import Node

#: The material densities, kg/m3, above which a fluid is taken for a liquid here.
LIQUID_ABOVE = 200.0


def temperatures(boundaries: list[Node], region_starts: list[float]) -> list[tuple[str, float]]:
    """`(where, K)` of every temperature the set-up fixes on its boundaries, and the solids'."""
    from stokes.run.thermal import number

    found = []
    for node in boundaries:
        kind = str(node.params.get("kind") or "")
        thermal = str(node.params.get("thermal") or "adiabatic")
        name = None
        if kind.endswith("_inlet") or (kind == "wall" and thermal == "temperature"):
            name = "temperature"
        elif kind == "wall" and thermal == "convection":
            name = "ambient_temperature"
        for param in (name, "radiation_temperature"):
            value = number(node.params.get(param)) if param else 0.0
            if value > 0.0 and (param == name or not kind.startswith("wall")):
                found.append((str(node.name), value))
    found += [("a region's start", value) for value in region_starts if value > 0.0]
    return found


def advice(hot: float, cold: float, emissivity: float, driven: bool) -> dict[str, Any]:
    """The comparison and what it says, for two temperatures in K."""
    radiation = rn.radiation_coefficient(emissivity, hot, cold)
    low, high = rn.FORCED_GAS if driven else rn.FREE_GAS
    least, most = radiation / high, radiation / low
    percent = f"{100 * least:.0f} to {100 * most:.0f} %"
    if least >= rn.MATTERS_ABOVE:
        verdict, text = "matters", f"Radiation carries {percent} of what convection does: solve it"
    elif most >= rn.MATTERS_ABOVE:
        verdict = "may_matter"
        text = f"Radiation may matter: {percent} of what convection carries"
    else:
        verdict, text = "small", f"Radiation is small here: {percent} of what convection carries"
    return {
        "verdict": verdict,
        "suggestion": text,
        "hot": hot,
        "cold": cold,
        "emissivity": emissivity,
        "radiation_coefficient": radiation,
        "convection_coefficient": [low, high],
        "ratio": [least, most],
    }


@command("solve.radiation_advice", params=(), mutates=False)
def solve_radiation_advice(ctx: CommandContext) -> dict[str, Any]:
    """Whether radiation is worth solving, from the temperatures set: `{verdict, suggestion, hot,
    cold, emissivity, radiation_coefficient, convection_coefficient, ratio, sources}`.

    `verdict` is `matters`, `may_matter`, `small` or `unknown` (fewer than two temperatures are
    set, or the fluids are liquids); `ratio` the radiation coefficient over the usual span of the
    convection coefficient of a gas, driven or moving by buoyancy alone. An estimate of the order
    of magnitude, to be checked by a person. Suggests only: nothing changes."""
    from stokes.api.commands.setup_plan import boundary_nodes, region_nodes
    from stokes.engines.model import SETTINGS_PATH
    from stokes.run.thermal import number

    project = ctx.session.require_project()
    settings = project.find(SETTINGS_PATH)
    params = settings.params if settings is not None else {}
    boundaries = [b for b in boundary_nodes(project) if b.type == "boundary"]
    regions = region_nodes(project)
    sources = {"radiation": rn.COEFFICIENT_SOURCE, "convection": rn.CONVECTION_SOURCE}

    def unknown(why: str) -> dict[str, Any]:
        return {"verdict": "unknown", "suggestion": why, "ratio": None, "sources": sources}

    fluids = [r for r in regions if r.params.get("kind") == "fluid"]
    if fluids and all(_is_liquid(ctx, r) for r in fluids):
        return unknown("A liquid stops thermal radiation: leave it off")
    starts = [number(r.params.get("start_temperature")) for r in regions]
    held = temperatures(boundaries, starts)
    hottest = max(held, key=lambda item: item[1], default=("", 0.0))
    coldest = min(held, key=lambda item: item[1], default=("", 0.0))
    if hottest[1] <= coldest[1]:
        return unknown("Set two different temperatures to compare radiation with convection")
    emissivity = float(params.get("wall_emissivity") or 0.9)
    driven = any(str(b.params.get("kind") or "").endswith("_inlet") for b in boundaries)
    return {
        **advice(hottest[1], coldest[1], emissivity, driven),
        "between": [hottest[0], coldest[0]],
        "sources": sources,
    }


def _is_liquid(ctx: CommandContext, region: Node) -> bool:
    """Whether a region's fluid is denser than any gas a case here holds; False when unknown."""
    from stokes.errors import StokesError
    from stokes.run.snapshot import _reference_temperature, _scalar

    material = str(region.params.get("material") or "")
    if not material:
        return False
    try:
        found = ctx.session.execute(
            "material.evaluate",
            material=material,
            properties=["density"],
            T=[_reference_temperature(ctx.session, material)],
        )
    except StokesError:
        return False
    return _scalar(found, "density") > LIQUID_ABOVE

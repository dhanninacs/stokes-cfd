"""The set-up check's findings about the flow conditions of ADR-0022's 2026-12-15 addendum: walls
that move or are rough, developed and swirling inlets, and what the chosen solver can write of
them. ``stokes.physics.conditions.checks`` calls these; the case writers refuse the same
combinations at the run (``stokes.compile.of14.features``), so a user hears of them here first.

Import rule: ``stokes.geometry.model`` at module level; the engine settings inside the functions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from stokes.model import Node
    from stokes.physics.conditions.checks import _Report

#: The engines that run OpenFOAM's own flow solvers, which read every condition Stokes writes.
OPENFOAM_ENGINES: tuple[str, ...] = (
    "of14.incompressibleFluid",
    "of14.kOmegaSST",
    "of14.fluid",
    "of14.multicomponentFluid",
    "of14.incompressibleVoF",
)


def _number(params: Any, name: str) -> float:  # Any: node params
    value = params.get(name)
    return float(getattr(value, "value", value) or 0.0)


def moving_wall(params: Any) -> bool:  # Any: node params
    """Whether the boundary is a wall that drives the flow: no inlet is then needed."""
    return params.get("kind") == "wall" and params.get("shear") in ("moving", "rotating")


def openfoam_only(params: Any) -> list[str]:  # Any: node params
    """The conditions a boundary asks for that only OpenFOAM's own solvers read, in words."""
    kind = params.get("kind")
    out: list[str] = []
    if kind == "wall":
        shear = params.get("shear")
        if shear in ("moving", "rotating"):
            out.append(f"a {shear} wall")
        if shear != "slip" and _number(params, "roughness_height") > 0.0:
            out.append("a rough wall")
        if params.get("thermal") == "convection":
            out.append("a wall with convection")
    flows = kind in ("mass_flow_inlet", "volume_flow_inlet")
    normal = kind == "velocity_inlet" and (params.get("direction") or "normal") == "normal"
    if (flows or normal) and params.get("inlet_profile") == "developed":
        out.append("a developed inlet profile")
    if flows and _number(params, "swirl_speed") != 0.0:
        out.append("a swirling inlet")
    return out


def condition_findings(report: _Report, node: Node) -> None:
    """``setup.condition_unsupported`` and ``setup.roughness_model`` for one boundary."""
    from stokes.engines.model import SETTINGS_PATH

    settings = report.project.find(SETTINGS_PATH)
    if settings is None:
        return
    engine = str(settings.params.get("engine") or "")
    fix = {"action": "condition.edit", "node": node.id}
    asked = openfoam_only(node.params)
    energy = bool(settings.params.get("energy"))
    if not energy:
        asked = [words for words in asked if words != "a wall with convection"]
    if asked and engine and engine not in OPENFOAM_ENGINES:
        report.add(
            "setup.condition_unsupported",
            "error",
            f"{node.name} is {asked[0]}, which the chosen solver cannot write",
            suggestion="choose one of the OpenFOAM 14 solvers, or a plain condition",
            nodes=(node.id,),
            fix=fix,
        )
    model = str(settings.params.get("turbulence") or "laminar")
    if "a rough wall" in asked and model.startswith("kOmega"):
        # **Measured on FoamWin 14 (2026-12-15)**, a channel with 3 mm sand grains (ks+ over 90):
        # k-epsilon, realizable and RNG came within 10 to 14 % of the rough log law's friction;
        # k-omega, k-omega 2006 and k-omega SST gave 0.031 to 0.036 where the law gives 0.059.
        report.add(
            "setup.roughness_model",
            "warning",
            f"{node.name} is rough, and {model} gives a rough wall too little friction (about "
            "40 % low on a fully rough channel)",
            suggestion="choose a k-epsilon model, which came within 14 % on the same channel",
            nodes=(node.id,),
            fix=fix,
        )
    if (
        node.params.get("inlet_profile") == "developed"
        and _number(node.params, "swirl_speed") != 0.0
        and node.params.get("kind") in ("mass_flow_inlet", "volume_flow_inlet")
    ):
        report.add(
            "setup.value_invalid",
            "error",
            f"{node.path}: a developed profile and a swirl cannot be given together",
            suggestion="make the profile uniform, or the swirl zero",
            nodes=(node.id,),
            fix=fix,
        )

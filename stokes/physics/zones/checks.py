"""What a zone still needs before it can run, from the tree alone (ADR-0057).

`problem_of` is one sentence for a zone's row and its form; `add_findings` puts the same sentences
in `setup.check`, so a set-up is not called ready with a zone the mesh or the solve would refuse.
What needs the geometry (the body inside the flow, the walls that turn) is the mesh's and the
solve's to say.
"""

from __future__ import annotations

from typing import Any

from stokes.physics.zones.model import (
    HEAT_EXCHANGER,
    HEAT_SOURCE,
    POROUS_ZONE,
    ROTATING_ZONE,
)
from stokes.physics.zones.placement import INSIDE, Placed, placed_zones
from stokes.physics.zones.support import WORDS, refusal, sliding_refusal


def problem_of(project: Any, zone: Placed) -> str:  # Any: Project
    """Why the zone cannot run as the project stands, or an empty string."""
    if zone.part is None:
        return "its body is gone: choose a body"
    if zone.part.params.get("simulate", True) is False:
        return f"its body {zone.part.name} is left out of the simulation"
    solid = str(zone.region.params.get("kind")) == "solid"
    if zone.placement == INSIDE and solid:
        return f"{zone.part.name} is in no region: give it a material of its own first"
    why = _values(zone.node) or _meshable(project, zone)
    if why:
        return why
    from stokes.mesh.conjugate import is_multi_region

    settings, several = _settings(project), is_multi_region(project)
    refused = refusal(
        zone.node.type,
        settings["engine"],
        energy=settings["energy"],
        several=several,
        solid=solid,
    )
    if refused is None and zone.node.params.get("motion") == "sliding":
        slides = sliding_refusal(
            settings["engine"], transient=settings["transient"], several=several
        )
        refused = f"it {slides}" if slides else None
    return refused or ""


def _values(node: Any) -> str:  # noqa: PLR0911 - one return per kind; Any: Node
    """What is missing from the zone's own numbers."""
    if node.type == HEAT_SOURCE:
        given = str(node.params.get("given"))
        return "" if _si(node, given) else f"give it a {given.replace('_', ' ')}"
    if node.type == ROTATING_ZONE:
        return "" if _si(node, "speed") else "give it a speed"
    if node.type == HEAT_EXCHANGER:
        given = str(node.params.get("given"))
        needed = "conductance" if given == "conductance" else "rated_flow"
        if not _si(node, needed):
            return f"give it a {needed.replace('_', ' ')}"
        if _si(node, "other_flow") and not _si(node, "rated_flow"):
            return "give it a rated flow: this flow's, to go with the other side's"
        return ""
    if node.type == POROUS_ZONE:
        given = str(node.params.get("given"))
        if given == "curve" and not node.params.get("curve"):
            return "give it the points of its pressure-drop curve"
        names = [f"{law}_{i}" for law in ("darcy", "forchheimer") for i in (1, 2, 3)]
        if given == "coefficients" and not any(_si(node, name) for name in names):
            return "give it a resistance coefficient"
        if given == "coefficients" and min(_si(node, name) for name in names) < 0:
            return "its coefficients cannot be below zero"
    return ""


def _si(node: Any, name: str) -> float:  # Any: Node
    value = node.params.get(name)
    return float(getattr(value, "value", value) or 0.0)


def _meshable(project: Any, zone: Placed) -> str:  # Any: Project
    from stokes.mesh.errors import MeshInvalid
    from stokes.mesh.inner_zones import refuse_for
    from stokes.mesh.model import SETTINGS_PATH

    if zone.placement != INSIDE:
        return ""
    settings = project.find(SETTINGS_PATH)
    params = settings.params if settings is not None else {}
    two_d = str(params.get("two_d") or "off") not in ("off", "")
    try:
        refuse_for(project, str(params.get("mesher") or "blockmesh"), two_d=two_d)
    except MeshInvalid as exc:
        return str(exc)
    return ""


def _settings(project: Any) -> dict[str, Any]:  # Any: Project
    from stokes.engines.catalogue import solves_species
    from stokes.engines.model import SETTINGS_PATH

    node = project.find(SETTINGS_PATH)
    params = node.params if node is not None else {}
    engine = str(params.get("engine") or "of14.incompressibleFluid")
    return {
        "engine": engine,
        "energy": bool(params.get("energy")) or solves_species(engine),
        "transient": bool(params.get("transient")),
    }


def _way_out(why: str, what: str, name: str) -> str:
    """What to do about ``why``; many reasons end in it ("...: make the run transient, or ...")."""
    if why.startswith("give it "):
        return f"give {name} {why.removeprefix('give it ')}"
    said = why.rpartition(": ")[2]
    if said != why and said.startswith(("make ", "turn it on", "choose ", "give ", "set ")):
        return f"{name}: {said}"
    return f"change the {what} {name}, or delete it"


def add_findings(project: Any, report: Any) -> None:  # Any: Project, the check's report
    """`setup.zone_invalid` for each zone with a problem."""
    for zone in placed_zones(project):
        why = problem_of(project, zone)
        if why:
            what = WORDS[zone.node.type].removeprefix("a ")
            report.add(
                "setup.zone_invalid",
                "error",
                f"the {what} {zone.node.name}: {why}",
                suggestion=_way_out(why, what, zone.node.name),
                nodes=(zone.node.id,),
            )


def turns(region: Any) -> bool:  # Any: Node
    """Whether the region has a rotating zone, which drives a flow with no inlet."""
    from stokes.physics.zones.placement import zones_of

    return any(node.type == ROTATING_ZONE for node in zones_of(region))

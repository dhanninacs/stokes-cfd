"""What the model knows of a Fluent mesh's zones: each boundary's type, each domain's kind.

The host writes the file (`stokes_agent.fluent_mesh`) from the mesh alone; which patch is a velocity
inlet and which region is solid is in the model, so the client sends it along. Headless, standard
library only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: A boundary's kind -> the Fluent zone type nearest to it.
ZONE_TYPES: dict[str, str] = {
    "velocity_inlet": "velocity-inlet",
    "volume_flow_inlet": "velocity-inlet",
    "mass_flow_inlet": "mass-flow-inlet",
    "pressure_inlet": "pressure-inlet",
    "pressure_outlet": "pressure-outlet",
    "mass_flow_outlet": "pressure-outlet",
    "device_intake": "pressure-outlet",
    "device_exhaust": "velocity-inlet",
    "wall": "wall",
    "slip_wall": "wall",
    "symmetry": "symmetry",
    "unassigned": "wall",
}


def fluent_zones(session: Any, status: Mapping[str, Any]) -> dict[str, Any]:  # Any: Session, JSON
    """``types`` by patch, the ``solids`` and the name of the ``rest``, for the current mesh."""
    from stokes.run.snapshot import _kind_of, _with_patch_meta

    project = session.require_project()
    held = _with_patch_meta(project, dict(status))
    types = {}
    for patch in held.get("patch_types") or {}:
        kind = ZONE_TYPES.get(_kind_of(project, held, str(patch)))
        if kind is not None:
            types[str(patch)] = kind
    result = project.find(str(status["result"]))
    meta = result.meta if result is not None else {}
    regions = [r for r in meta.get("regions") or () if isinstance(r, Mapping)]
    rest = str(meta.get("default_region") or "")
    if not rest:
        fluids = [str(r["name"]) for r in regions if r.get("kind") != "solid"]
        rest = fluids[0] if len(fluids) == 1 else _only_region(project)
    return {
        "types": types,
        "solids": [str(r["name"]) for r in regions if r.get("kind") == "solid"],
        "rest": rest,
    }


def _only_region(project: Any) -> str:  # Any: Project
    """The model's one fluid region's name, for a mesh of one body."""
    names = [
        str(node.name)
        for node in project.nodes()
        if node.type == "region" and node.params.get("kind") != "solid"
    ]
    return names[0] if len(names) == 1 else "fluid"


def facts(said: Mapping[str, Any]) -> list[str]:  # Any: JSON
    """What the file holds, for the export's README."""
    made = said.get("fluent")
    if not isinstance(made, Mapping):
        return []
    domains, zones = dict(made.get("domains") or {}), dict(made.get("zones") or {})
    sides = [name for name, kind in zones.items() if kind == "interface"]
    lines = [
        "mesh.msh is an Ansys Fluent mesh (3D, metres). Read it with File > Read > Mesh.",
        "Cell zones: " + ", ".join(domains.values()) + ".",
        "Boundaries: "
        + ", ".join(f"{name} ({kind})" for name, kind in zones.items() if kind != "interior")
        + ".",
    ]
    if sides:
        lines.append("Join these with a mesh interface in Fluent: " + ", ".join(sides) + ".")
    return lines

"""The outer walls of a solid region in a multi-region case (ADR-0042 addendum 2026-12-15).

A solid's faces that no fluid touches are a boundary of the conduction in it: a heated base, a
cold plate, a face that loses heat to the room. Each boundary of the solid's region becomes the
temperature condition its ``thermal`` switch names, as a fluid's wall does (`stokes.run.thermal`);
a face no boundary holds is adiabatic.

Import rule: headless; the model and the snapshot records.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.compile.snapshot import PatchCondition
from stokes.run.errors import SolveInvalid
from stokes.run.thermal import thermal_values

if TYPE_CHECKING:
    from stokes.model.project import Project


def solid_walls(project: Project, part: str, types: dict[str, Any]) -> tuple[PatchCondition, ...]:
    """The conditions on the outer faces of the solid body ``part``, by mesh patch. An adiabatic
    wall is left out: it is what the writer gives a patch without one."""
    from stokes.api.commands.setup_plan import bodies_of, boundary_nodes, ref_node, region_nodes

    out = []
    for region in region_nodes(project):
        if part not in bodies_of(ref_node(project, region, "tag", "tag")):
            continue
        for boundary in boundary_nodes(project, region):
            tag = project.find(str(boundary.params.get("tag") or ""))
            patch = str(tag.name) if tag is not None else str(boundary.name)
            kind = str(boundary.params.get("kind") or "")
            if kind == "symmetry" or patch not in types:
                continue
            if kind != "wall":
                raise SolveInvalid(
                    f"{boundary.path} is a {kind.replace('_', ' ')} on a solid: nothing flows "
                    "through it. Make it a wall, or put it on the fluid's body",
                    code="solve.unsupported_kind",
                    details={"boundary": boundary.id, "kind": kind},
                )
            values = thermal_values(dict(boundary.params), kind, patch)
            if values.get("thermal") != "zeroGradient":
                out.append(PatchCondition(patch, str(types[patch]), "wall", **values))
    return tuple(out)

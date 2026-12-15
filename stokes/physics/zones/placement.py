"""Which body a zone is on, and whether it is a whole mesh region or a volume inside one (ADR-0057).

**A mesh region is a body a region holds** (ADR-0042), so a zone on such a body covers the whole of
that mesh region. **A zone on a body no region holds is a volume inside the region's flow**: the
body is geometry laid over the fluid's, and the mesher gives the cells in it a cell zone of the same
mesh. Nothing else in the tree says which, so the region tags and the mesh cannot disagree.

Tree reads only; the standard library at module level.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from stokes.physics.zones.model import ZONE_TYPES, ZONES_GROUP

WHOLE = "whole"
INSIDE = "inside"


@dataclass(frozen=True)
class Placed:
    """A zone node with its region, its body and what it covers."""

    node: Any  # Any: model Node
    region: Any  # Any: model Node
    #: The part, or None when the zone names one that is gone.
    part: Any  # Any: model Node or None
    placement: str


def zones_of(region: Any) -> list[Any]:  # Any: Node
    """The region's zone nodes, in tree order."""
    group = region.child(ZONES_GROUP)
    return [] if group is None else [n for n in group.children if n.type in ZONE_TYPES]


def held_parts(project: Any) -> dict[str, Any]:  # Any: Project, Node
    """Part id to the region that holds it."""
    from stokes.api.commands.setup_plan import bodies_of, ref_node

    out: dict[str, Any] = {}
    for node in _regions(project):
        for part in bodies_of(ref_node(project, node, "tag", "tag")):
            out.setdefault(part, node)
    return out


def _regions(project: Any) -> list[Any]:  # Any: Project, Node
    group = project.find("/regions")
    return [] if group is None else [n for n in group.children if n.type == "region"]


def placed_zones(project: Any) -> list[Placed]:  # Any: Project
    """Every zone of the project, in tree order."""
    found = [(region, node) for region in _regions(project) for node in zones_of(region)]
    if not found:
        return []
    held = held_parts(project)
    out: list[Placed] = []
    for region, node in found:
        part = project.find(str(node.params.get("body") or ""))
        part = part if part is not None and part.type == "part" else None
        whole = part is not None and part.id in held
        out.append(Placed(node, region, part, WHOLE if whole else INSIDE))
    return out


def inside_bodies(project: Any) -> list[tuple[Any, Any]]:  # Any: Project, Node
    """``(part, region)`` of every body that is a volume inside a region's flow, each once, left-out
    bodies not counted."""
    out: dict[str, tuple[Any, Any]] = {}
    for zone in placed_zones(project):
        if zone.placement != INSIDE or zone.part is None:
            continue
        if zone.part.params.get("simulate", True) is False:
            continue
        out.setdefault(str(zone.part.id), (zone.part, zone.region))
    return list(out.values())

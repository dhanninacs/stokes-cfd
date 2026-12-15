"""Refinement regions: smaller cells inside a volume, or within a distance of a boundary's faces.

A `mesh_refinement` node under `/mesh/refinements` asks for a cell size somewhere the surface sizes
do not reach: in a box, a sphere or a cylinder (a wake, a jet, a gap between parts), or in the
layer of cells within a distance of a tag's faces (`near`). This module reads the nodes into the
plain records a snapshot carries (`SnappySnapshot.refinement_regions`), says which meshers can make
them, and says what is worth a warning. The drivers write the records
(`stokes.mesh.drivers.refine_entries`, and the Gmsh driver's own size fields).

**Sizes, not levels** (ADR-0024): a region stores a length. snappyHexMesh halves the base cell a
whole number of times, so the record also carries the level that comes closest
(`stokes.mesh.levels`), and the page shows the size really achieved.

**A region only refines.** A cell size at or above the base size changes nothing, on any mesher;
the precheck says so by the region's name instead of leaving it to be noticed.

Standard library only, except the numpy-free model types passed in: the reader is called by every
snapshot build.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.mesh.errors import MeshInvalid
from stokes.mesh.levels import level_for
from stokes.mesh.model import GMSH_MESHERS, REFINEMENTS_PATH

#: The code of every refusal that names a mesher and a region it cannot make.
UNSUPPORTED = "mesh.refinement_unsupported"

Vec = tuple[float, float, float]
Box = tuple[float, float, float, float, float, float]


def refinement_nodes(project: Any) -> list[Any]:  # Any: Project, Node
    """The project's `mesh_refinement` nodes, in tree order."""
    group = project.find(REFINEMENTS_PATH)
    return [] if group is None else [n for n in group.children if n.type == "mesh_refinement"]


def _si(node: Any, name: str) -> float:
    value = node.params.get(name)
    found = getattr(value, "value", value)
    if isinstance(found, bool) or not isinstance(found, (int, float)) or not math.isfinite(found):
        raise MeshInvalid(
            f"the refinement {node.name!r} has no usable {name.replace('_', ' ')}",
            details={"code": "mesh.invalid", "refinement": str(node.id), "parameter": name},
        )
    return float(found)


def _positive(node: Any, name: str) -> float:
    value = _si(node, name)
    if value <= 0.0:
        raise MeshInvalid(
            f"the {name.replace('_', ' ').replace('.', ' ')} of the refinement {node.name!r} must "
            f"be greater than zero; got {value:g} m",
            details={"code": "mesh.invalid", "refinement": str(node.id), "parameter": name},
        )
    return value


def _vector(node: Any, name: str) -> Vec:
    return (_si(node, f"{name}.x"), _si(node, f"{name}.y"), _si(node, f"{name}.z"))


def shape_of(node: Any) -> dict[str, Any]:
    """The node's geometry in metres, checked: what it takes to write or draw the shape."""
    shape = str(node.params.get("shape") or "box")
    if shape == "near":
        return {
            "shape": shape,
            "tag": str(node.params.get("tag") or ""),
            "distance": _positive(node, "distance"),
        }
    centre = _vector(node, "centre")
    if shape == "sphere":
        return {"shape": shape, "centre": centre, "radius": _positive(node, "radius")}
    if shape == "cylinder":
        axis = str(node.params.get("axis") or "z")
        half = 0.5 * _positive(node, "length")
        index = "xyz".index(axis)
        ends = []
        for sign in (-1.0, 1.0):
            point = list(centre)
            point[index] += sign * half
            ends.append(tuple(point))
        return {
            "shape": shape,
            "point1": ends[0],
            "point2": ends[1],
            "radius": _positive(node, "radius"),
        }
    size = tuple(_positive(node, f"size.{axis}") for axis in "xyz")
    return {
        "shape": "box",
        "min": tuple(c - 0.5 * s for c, s in zip(centre, size, strict=True)),
        "max": tuple(c + 0.5 * s for c, s in zip(centre, size, strict=True)),
    }


def region_records(
    project: Any, base_size: float, surface_names: tuple[str, ...]
) -> tuple[dict[str, Any], ...]:
    """Every refinement as a record a driver writes, or a refusal naming the one that cannot be.

    A volume's dictionary name is made up (`refine_1`, ...), never the node's: a rename must not
    make the mesh stale, and a name from a project file must not reach a dictionary. ``node`` is
    the id, so a message can find its way back.
    """
    taken = set(surface_names)
    records: list[dict[str, Any]] = []
    for number, node in enumerate(refinement_nodes(project), start=1):
        size = _positive(node, "cell_size")
        record: dict[str, Any] = {
            **shape_of(node),
            "node": str(node.id),
            "size": size,
            "level": level_for(base_size, size).level,
        }
        if record["shape"] == "near":
            tag = project.find(record.pop("tag")) if record["tag"] else None
            if tag is None:
                raise MeshInvalid(
                    f"the refinement {node.name!r} names no boundary; choose whose faces it "
                    "refines near",
                    details={"code": "mesh.invalid", "refinement": str(node.id)},
                )
            if str(tag.name) not in taken:
                raise MeshInvalid(
                    f"the refinement {node.name!r} is near {tag.name!r}, which is not a surface "
                    "of this mesh: choose a boundary of the meshed body, or remove it",
                    details={"code": "mesh.invalid", "refinement": str(node.id)},
                )
            record["surface"] = str(tag.name)
        else:
            name = f"refine_{number}"
            while name in taken:
                name += "_v"
            taken.add(name)
            record["name"] = name
        records.append(record)
    return tuple(records)


def refuse_for(project: Any, mesher: str) -> None:
    """Refuse the regions ``mesher`` cannot make, naming the first (blockMesh: any; Gmsh: volumes).

    Gmsh has box, ball and cylinder size fields, but the agent admits only the statements Stokes
    writes today (`stokes_agent.geo_lint`), and widening that grammar is a change of its own.
    """
    for node in refinement_nodes(project):
        near = str(node.params.get("shape")) == "near"
        if mesher in GMSH_MESHERS and near:
            continue
        what = "refine near a boundary" if near else "refine inside a volume"
        label = "Gmsh" if mesher in GMSH_MESHERS else "blockMesh"
        raise MeshInvalid(
            f"{label} cannot {what} ({node.name!r}): choose snappyHexMesh or a cfMesh type, or "
            "remove the refinement",
            details={"code": UNSUPPORTED, "mesher": mesher, "refinement": str(node.id)},
        )


def bounds_of(record: dict[str, Any]) -> Box:
    """A volume record's bounding box."""
    if record["shape"] == "box":
        return (*record["min"], *record["max"])
    radius = float(record["radius"])
    if record["shape"] == "sphere":
        low = high = record["centre"]
        reach = [radius] * 3
    else:
        low, high = record["point1"], record["point2"]
        reach = [0.0 if low[i] != high[i] else radius for i in range(3)]
    return (
        low[0] - reach[0],
        low[1] - reach[1],
        low[2] - reach[2],
        high[0] + reach[0],
        high[1] + reach[1],
        high[2] + reach[2],
    )


def volume_in(record: dict[str, Any], domain: Box) -> float:
    """About how much of a volume record lies in the domain's box, in m³.

    Exact for a box. For a sphere or a cylinder it is the shape's own volume times the share of its
    bounding box that is inside, which is right when it is wholly in or out and an estimate between.
    """
    box = bounds_of(record)
    inside = math.prod(
        max(0.0, min(box[i + 3], domain[i + 3]) - max(box[i], domain[i])) for i in range(3)
    )
    if record["shape"] == "box":
        return inside
    whole = math.prod(box[i + 3] - box[i] for i in range(3))
    radius = float(record["radius"])
    if record["shape"] == "sphere":
        own = 4.0 / 3.0 * math.pi * radius**3
    else:
        own = math.pi * radius**2 * math.dist(record["point1"], record["point2"])
    return own * inside / whole


def findings_for(project: Any, snap: Any) -> list[tuple[str, str, str]]:
    """What the precheck says about each region, as `(code, message, node id)`: one that changes
    nothing, one outside the body, and one whose size the levels miss by more than a fifth."""
    out: list[tuple[str, str, str]] = []
    base = float(snap.base_size)
    domain = getattr(snap, "domain_bbox", None) or snap.bbox
    levelled = str(getattr(snap, "mesher", "")) == "snappy"
    for record in getattr(snap, "refinement_regions", ()) or ():
        node = project.find(record["node"])
        name = str(node.name) if node is not None else str(record["node"])
        size = float(record["size"])
        if size >= base or (levelled and int(record["level"]) == 0):
            out.append(
                (
                    "mesh.refinement_idle",
                    f"{name}: {size * 1000:.4g} mm cells are not finer than the base size of "
                    f"{base * 1000:.4g} mm, so it changes nothing",
                    record["node"],
                )
            )
            continue
        if record["shape"] != "near" and volume_in(record, domain) <= 0.0:
            out.append(
                (
                    "mesh.refinement_outside",
                    f"{name} is outside the meshed body, so it changes nothing",
                    record["node"],
                )
            )
            continue
        choice = level_for(base, size)
        if levelled and choice.warns:
            out.append(
                (
                    "mesh.level_rounding",
                    f"{name}: the requested size is {size * 1000:.4g} mm, but the refinement "
                    f"levels achieve {choice.achieved * 1000:.4g} mm",
                    record["node"],
                )
            )
    return out

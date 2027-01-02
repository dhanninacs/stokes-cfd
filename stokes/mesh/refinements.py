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
from stokes.mesh.model import FILL_MESHERS, GMSH_MESHERS, REFINEMENTS_PATH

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


def shape_of(node: Any) -> dict[str, Any]:  # noqa: PLR0911 - one return per shape
    """The node's geometry in metres, checked: what it takes to write or draw the shape."""
    shape = str(node.params.get("shape") or "box")
    if shape == "near":
        return {
            "shape": shape,
            "tag": str(node.params.get("tag") or ""),
            "distance": _positive(node, "distance"),
        }
    if shape == "solution":
        return {
            "shape": shape,
            "run": str(node.params.get("run") or ""),
            "field": str(node.params.get("field") or "U"),
            "share": _positive(node, "share"),
            **({"coarsen": True} if node.params.get("coarsen") else {}),
        }
    if shape == "edges":
        return {
            "shape": shape,
            "tag": str(node.params.get("tag") or ""),
            "other_tag": str(node.params.get("other_tag") or ""),
            "distance": max(0.0, _si(node, "distance")),
            "end_size": max(0.0, _si(node, "end_size")),
        }
    if shape == "body":
        return {"shape": shape, "body": str(node.params.get("body") or "")}
    if shape == "wake":
        way = _vector(node, "direction")
        if math.hypot(*way) == 0.0:
            raise MeshInvalid(
                f"the wake {node.name!r} has no direction: give the way the flow goes",
                details={
                    "code": "mesh.invalid",
                    "refinement": str(node.id),
                    "parameter": "direction",
                },
            )
        return {
            "shape": shape,
            "tag": str(node.params.get("tag") or ""),
            "direction": way,
            "lengths": _positive(node, "lengths"),
            "spread": max(0.0, _si(node, "spread")),
            "end_size": max(0.0, _si(node, "end_size")),
        }
    centre = _vector(node, "centre")
    if shape == "slab":
        return {
            "shape": shape,
            "centre": centre,
            "axis": str(node.params.get("axis") or "z"),
            "distance": _positive(node, "distance"),
        }
    if shape == "taper":
        return _taper_of(node, centre)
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
        radius, inner = _si(node, "radius"), _si(node, "inner_radius")
        if not 0.0 <= inner <= radius or (inner == radius and radius > 0.0):
            raise MeshInvalid(
                f"the refinement {node.name!r} needs an inner radius below its radius; got "
                f"{inner:g} m and {radius:g} m",
                details={
                    "code": "mesh.invalid",
                    "refinement": str(node.id),
                    "parameter": "inner_radius",
                },
            )
        return {
            "shape": shape,
            "point1": ends[0],
            "point2": ends[1],
            "radius": radius,
            **({"inner": inner} if inner > 0.0 else {}),
        }
    size = tuple(_positive(node, f"size.{axis}") for axis in "xyz")
    box: dict[str, Any] = {
        "shape": "box",
        "min": tuple(c - 0.5 * s for c, s in zip(centre, size, strict=True)),
        "max": tuple(c + 0.5 * s for c, s in zip(centre, size, strict=True)),
    }
    if shape == "directional":
        box |= {"shape": shape, "axis": str(node.params.get("axis") or "z")}
    return box


def _taper_of(node: Any, centre: Vec) -> dict[str, Any]:
    """A tapered box: its two end points, and its width and height at each."""
    axis = "xyz".index(str(node.params.get("axis") or "z"))
    across = [i for i in range(3) if i != axis]
    half = 0.5 * _positive(node, "length")
    ends = [
        tuple(c + sign * half if i == axis else c for i, c in enumerate(centre))
        for sign in (-1.0, 1.0)
    ]
    sizes = [
        tuple(_positive(node, f"{end}.{'xyz'[i]}") for i in across)
        for end in ("near_size", "far_size")
    ]
    return {
        "shape": "taper",
        "point1": ends[0],
        "point2": ends[1],
        "axis": "xyz"[axis],
        "side": tuple(1.0 if i == across[0] else 0.0 for i in range(3)),
        "size1": sizes[0],
        "size2": sizes[1],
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
        if record["shape"] == "edges":
            _edge_tags(project, node, record, set(surface_names))
        elif record["shape"] == "near":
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
            if record["shape"] == "wake" and project.find(record["tag"] or "") is None:
                raise MeshInvalid(
                    f"the refinement {node.name!r} names no boundary; choose the body whose wake "
                    "gets the smaller cells",
                    details={"code": "mesh.invalid", "refinement": str(node.id)},
                )
            if record["shape"] == "body" and project.find(record["body"] or "") is None:
                raise MeshInvalid(
                    f"the refinement {node.name!r} names no body; choose the part whose inside "
                    "gets the smaller cells",
                    details={"code": "mesh.invalid", "refinement": str(node.id)},
                )
            name = f"refine_{number}"
            while name in taken:
                name += "_v"
            taken.add(name)
            record["name"] = name
        records.append(record)
    return tuple(records)


def _edge_tags(project: Any, node: Any, record: dict[str, Any], surfaces: set[str]) -> None:
    """The names of the boundaries an `edges` record is about, in place of their ids."""
    for key, word in (("tag", "surface"), ("other_tag", "other")):
        ref = record.pop(key)
        tag = project.find(ref) if ref else None
        if tag is None and key == "other_tag":
            record[word] = ""
            continue
        if tag is None or str(tag.name) not in surfaces:
            raise MeshInvalid(
                f"the refinement {node.name!r} is along the edges of "
                f"{str(tag.name) if tag is not None else 'no boundary'!r}, which is not a surface "
                "of this mesh: choose a boundary of the meshed body",
                details={"code": "mesh.invalid", "refinement": str(node.id)},
            )
        record[word] = str(tag.name)


def refuse_for(project: Any, mesher: str) -> None:
    """Refuse the regions ``mesher`` cannot make, naming the first (blockMesh: any; Gmsh: volumes).

    Gmsh has box, ball and cylinder size fields, but the agent admits only the statements Stokes
    writes today (`stokes_agent.geo_lint`), and widening that grammar is a change of its own.
    """
    if mesher in FILL_MESHERS:
        return  # shape by shape, in `refuse_shapes`
    for node in refinement_nodes(project):
        near = str(node.params.get("shape")) == "near"
        if mesher in GMSH_MESHERS and near:
            continue
        what = "refine near a boundary" if near else "refine inside a volume"
        label = {"gmsh": "Gmsh"}.get(mesher, "blockMesh")
        raise MeshInvalid(
            f"{label} cannot {what} ({node.name!r}): choose snappyHexMesh or a cfMesh type, or "
            "remove the refinement",
            details={"code": UNSUPPORTED, "mesher": mesher, "refinement": str(node.id)},
        )


#: What snappyHexMesh and the fill from a surface mesh have no word for, as a refusal says it.
_CFMESH_ONLY = {
    "taper": "a tapered box",
    "slab": "thin cells at a plane",
    "directional": "cells made thin one way in a box",
    "edges": "cells of a size along edges",
    "solution": "cells sized by a solution",
}


def refuse_shapes(records: tuple[dict[str, Any], ...], mesher: str) -> None:
    """Refuse a shape the mesher has no word for (ADR-0070): a tapered box, a slab."""
    if mesher != "snappy" and mesher not in FILL_MESHERS:
        return
    snappy = mesher == "snappy"
    label = "snappyHexMesh" if snappy else "Filling from the surface mesh"
    for record in records:
        what = _CFMESH_ONLY.get(record["shape"], "")
        if "inner" in record:
            what = "a hollow cylinder"
        elif record["shape"] == "body" and not snappy:
            what = "small cells inside another body"
        elif snappy and record["shape"] == "cylinder" and not record["radius"]:
            what = "small cells along a line"
        if what:
            raise MeshInvalid(
                f"{label} cannot make {what}; choose hex-dominant, tetrahedral or polyhedral "
                "(cfMesh), or another shape",
                details={
                    "code": UNSUPPORTED,
                    "mesher": mesher,
                    "refinement": str(record["node"]),
                },
            )


#: The shapes with a volume of their own. The others reach across the part, follow another part or a
#: boundary's edges, or come from a run, and their extent is not known from the record.
VOLUMES: tuple[str, ...] = ("box", "sphere", "cylinder", "taper")


def bounds_of(record: dict[str, Any]) -> Box:
    """A volume record's bounding box."""
    if record["shape"] == "taper":
        axis = "xyz".index(record["axis"])
        across = [i for i in range(3) if i != axis]
        low, high = list(record["point1"]), list(record["point2"])
        for k, i in enumerate(across):
            half = 0.5 * max(record["size1"][k], record["size2"][k])
            low[i], high[i] = low[i] - half, high[i] + half
        return (low[0], low[1], low[2], high[0], high[1], high[2])
    if record["shape"] == "box":
        return (*record["min"], *record["max"])
    radius = float(record["radius"])
    if record["shape"] == "sphere":
        low = high = record["centre"]
        reach = [radius] * 3
    else:
        low, high = record["point1"], record["point2"]
        length = math.dist(low, high)
        # A disc across a unit direction n reaches sqrt(1 - n_i^2) of its radius along axis i
        share = [1.0 - ((high[i] - low[i]) / length) ** 2 if length else 1.0 for i in range(3)]
        reach = [radius * math.sqrt(max(0.0, a)) for a in share]
        low, high = (
            [min(a, b) for a, b in zip(low, high, strict=True)],
            [max(a, b) for a, b in zip(low, high, strict=True)],
        )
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
    if record["shape"] == "taper":
        (a, b), (c, d) = record["size1"], record["size2"]
        # The area across is quadratic along the axis: Simpson's rule is exact
        middle = 0.25 * (a + c) * (b + d)
        length = math.dist(record["point1"], record["point2"])
        return float(length * (a * b + 4.0 * middle + c * d) / 6.0 * inside / whole)
    radius = float(record["radius"])
    if record["shape"] == "sphere":
        own = 4.0 / 3.0 * math.pi * radius**3
    else:
        ring = radius**2 - float(record.get("inner", 0.0)) ** 2
        own = math.pi * ring * math.dist(record["point1"], record["point2"])
    return own * inside / whole if whole > 0.0 else 0.0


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
        if record["shape"] not in (*VOLUMES, "near"):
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

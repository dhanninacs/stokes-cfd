"""A CGNS file (``.cgns``) with a volume mesh in it.

From the published standard (the CGNS Standard Interface Data Structures and their HDF5 layout).
Zones of elements, of cells of any shape (``NGON_n``, ``NFACE_n``) and of regular blocks are read,
each a body, or several where it names sets of its cells; a boundary is a ``BC_t`` with the name of
its family, or its own, and the type it says. Zones that the file joins point to point become one
mesh.

Two programs' habits are allowed for, measured on their files: Gmsh keeps a surface's name under a
family of another name, calls faces ``CellCenter``, and lists its volumes as boundaries.

Elements of higher order are read by their corners. Refused by name: 2D meshes, ghost points, zones
that overlap or meet without sharing their faces, and what `cgns_tree` refuses.

Headless; numpy only, with h5py in `cgns_tree`.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

from stokes.mesh import cgns_blocks, cgns_poly
from stokes.mesh.cgns_elements import Elements, read_elements
from stokes.mesh.cgns_joints import same_points
from stokes.mesh.cgns_tree import CgnsFileError, Node, opened
from stokes.mesh.element_mesh import (
    FaceSet,
    NamedFaces,
    Volume,
    assemble,
    name_faces,
    outside_faces,
    type_of,
)
from stokes.mesh.fluent_file import FluentMesh
from stokes.mesh.fluent_file import Zone as MeshZone

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]
    Mask = npt.NDArray[np.bool_]

#: What a boundary condition's type says the boundary is. Any other says nothing.
_TYPES = (
    ("Inflow", "velocity-inlet"),
    ("Outflow", "pressure-outlet"),
    ("Symmetry", "symmetry"),
    ("Wall", "wall"),
)
_UNITS = {"Meter": "m", "Centimeter": "cm", "Millimeter": "mm", "Foot": "ft", "Inch": "inch"}


@dataclass(frozen=True)
class Boundary:
    """One boundary of a zone: element numbers, or points, or faces already found."""

    name: str
    type: str
    elements: I64 | None = None
    points: I64 | None = None
    corners: I64 | None = None
    sheet: bool = True
    """Whether its faces between two cells were put there on purpose."""
    solid: bool | None = None
    """For a set of cells, whether the file says it is solid; None when it does not say."""


@dataclass
class Zone:
    """One zone as read. Its points count from ``first`` in the whole file."""

    name: str
    node: Node
    size: I64
    """Points and cells, or a block's points in each direction."""
    block: bool
    points: F64
    first: int
    held: Elements
    boundaries: list[Boundary] = field(default_factory=list)


def read(path: Path) -> tuple[FluentMesh, tuple[str, ...]]:
    """The mesh of ``path`` and what to tell the person, or `CgnsFileError`."""
    import numpy as np

    with opened(path) as root:
        base = _base(root)
        families = {node.name: node for node in base.children("Family_t")}
        zones: list[Zone] = []
        for node in base.children("Zone_t"):
            zones.append(_zone(node, families, sum(len(z.points) for z in zones)))
        if not zones:
            raise CgnsFileError("the file has no mesh in it")
        same, shared, notes = same_points(zones)
    points = np.concatenate([zone.points for zone in zones])
    poly = [zone.held.poly for zone in zones if zone.held.poly is not None]
    if not poly:
        mesh, lost = _from_cells(points, zones, same, shared)
        if lost:
            notes.append(f"{lost} boundary faces lie on no cell and were left out")
    elif len(poly) == len(zones):
        mesh = _from_faces(points, zones, poly, same, shared)
    else:
        raise CgnsFileError(
            "the file has zones of polyhedra beside zones of plain elements; save it with one kind"
        )
    if any(zone.held.second for zone in zones):
        notes.append("second-order elements were read by their corners")
    return mesh, tuple(notes)


def length_unit(path: Path) -> str | None:
    """The unit the file says its points are in, or None when it does not say."""
    with opened(path) as root:
        base = _base(root)
        for zone in base.children("Zone_t")[:1]:
            grid = zone.named("GridCoordinates")
            for node in ((grid.named("CoordinateX") if grid else None), grid, zone, base):
                found = node.first("DimensionalUnits_t") if node else None
                # Five words of 32 letters: mass, length, time, temperature, angle
                word = found.words()[1:2] if found else []
                if word and word[0] in _UNITS:
                    return _UNITS[word[0]]
    return None


# ------------------------------------------------------------------------------------- the tree


def _base(root: Node) -> Node:
    bases = root.children("CGNSBase_t")
    for base in bases:
        if base.whole().ravel().tolist() == [3, 3]:
            return base
    raise CgnsFileError(
        "the mesh is two-dimensional; Stokes reads 3D meshes"
        if bases
        else "the file has no CGNS base in it"
    )


def _zone(node: Node, families: dict[str, Node], first: int) -> Zone:
    import numpy as np

    kind = node.first("ZoneType_t")
    block = kind is None or kind.text() != "Unstructured"
    sizes = node.whole().ravel()
    if sizes.size != (9 if block else 3) or (sizes < 0).any():
        raise CgnsFileError(f"the zone {node.name!r} has no usable size")
    size = sizes[:3] if block else sizes[:2]
    count = int(size.prod()) if block else int(size[0])
    grid = node.named("GridCoordinates") or node.first("GridCoordinates_t")
    axes = [grid.named(f"Coordinate{axis}") if grid else None for axis in "XYZ"]
    if None in axes:
        raise CgnsFileError(f"the zone {node.name!r} has no x, y and z coordinates")
    columns = [axis.real().ravel() for axis in axes if axis is not None]
    if any(column.size != count for column in columns):
        raise CgnsFileError(
            f"the zone {node.name!r} has other points than its size says; save it without ghost "
            "(rind) points"
        )
    if block and (size < 2).any():
        raise CgnsFileError(f"the block {node.name!r} is flat; Stokes reads 3D meshes")
    held = (
        Elements(cells=[(cgns_blocks.cells(size), np.empty(0, dtype=np.int64))])
        if block
        else read_elements(node, count, int(size[1]))
    )
    own = node.first("FamilyName_t")
    name = _family(own.text(), families)[0] if own else ""
    zone = Zone(name or node.name, node, size, block, np.stack(columns, axis=1), first, held)
    for conditions in node.children("ZoneBC_t"):
        zone.boundaries.extend(_boundary(bc, zone, families) for bc in conditions.children("BC_t"))
    if not zone.boundaries:
        # Some programs write no boundaries and name their face elements instead
        zone.boundaries = [
            Boundary(n, type_of(n), elements=k, sheet=held.poly is None) for n, k in held.sections
        ]
    if not block:
        # Sets of cells by name: StokesMesh keeps the bodies of one zone apart with them
        for region in node.children("ZoneSubRegion_t"):
            if region.whole().ravel()[:1].tolist() == [3]:
                kind = region.named("Kind")
                solid = {"solid": True, "fluid": False}.get(kind.text() if kind else "")
                zone.boundaries.append(replace(_boundary(region, zone, families), solid=solid))
    return zone


def _family(name: str, families: dict[str, Node]) -> tuple[str, str]:
    """The name a family gives, and the boundary type it says."""
    node = families.get(name.rsplit("/", 1)[-1])
    if node is None:
        return name, ""
    under, says = node.first("FamilyName_t"), node.first("FamilyBC_t")
    return (under.text() or under.name) if under else node.name, says.text() if says else ""


def _boundary(node: Node, zone: Zone, families: dict[str, Node]) -> Boundary:
    family = node.first("FamilyName_t")
    name, says = _family(family.text(), families) if family else ("", "")
    name = name or node.name
    own = node.text()
    kind = next((k for said in (own, says) for word, k in _TYPES if word in said), "")
    kind = kind or type_of(name)
    at = node.first("GridLocation_t")
    place = at.text() if at else "Vertex"
    for key, elements in (("PointList", False), ("PointRange", False), ("ElementList", True),
                          ("ElementRange", True)):  # fmt: skip
        held = node.named(key)
        if held is None:
            continue
        rows: I64 = held.whole().reshape(-1, 3 if zone.block else 1)
        if zone.block:
            return _block_boundary(name, kind, zone, rows, place, key.endswith("Range"))
        rows = rows.ravel()
        if key.endswith("Range"):
            rows = _span(rows, zone)
        if elements or place != "Vertex":
            return Boundary(name, kind, elements=rows)
        if rows.size and (rows.min() < 1 or rows.max() > len(zone.points)):
            raise CgnsFileError(f"the boundary {name!r} names a point that is not in the file")
        return Boundary(name, kind, points=rows - 1)
    return Boundary(name, kind)


def _span(ends: I64, zone: Zone) -> I64:
    import numpy as np

    low, high = int(ends.min()), int(ends.max())
    if ends.size != 2 or high - low >= max(zone.held.last, len(zone.points)):
        raise CgnsFileError("a boundary's range is larger than the mesh")
    return np.arange(low, high + 1)


def _block_boundary(
    name: str, kind: str, zone: Zone, rows: I64, place: str, span: bool
) -> Boundary:
    if not span:
        if place != "Vertex":
            raise CgnsFileError(f"the boundary {name!r} lists the faces of a block one by one")
        return Boundary(name, kind, points=cgns_blocks.points_of(zone.size, rows))
    still = None
    if place != "Vertex":
        held = [k for k in range(3) if rows[0, k] == rows[1, k]]
        named = "IJK".find(place[0]) if place[1:] == "FaceCenter" else -1
        still = named if named >= 0 else held[0] if len(held) == 1 else -1
        if still < 0:
            raise CgnsFileError(f"the boundary {name!r} does not say which way its faces look")
    return Boundary(name, kind, corners=cgns_blocks.faces(zone.size, rows, still))


# ------------------------------------------------------------------------------------- the mesh


def _from_cells(points: F64, zones: list[Zone], same: I64, shared: Mask) -> tuple[FluentMesh, int]:
    """One mesh of every zone's cells, found to be neighbours by the points they share."""
    import numpy as np

    volumes: list[Volume] = []
    blocks: list[tuple[I64, I64]] = []
    sets: dict[tuple[str, str, str], list[I64]] = {}
    for zone in zones:
        sizes = [len(corners) for corners, _ in zone.held.cells]
        numbers = np.concatenate([held for _, held in zone.held.cells])
        bodies = np.split(_bodies(zone, numbers, sum(sizes), volumes), np.cumsum(sizes)[:-1])
        for (corners, _), body in zip(zone.held.cells, bodies, strict=True):
            if corners.min() < 0 or corners.max() >= len(zone.points):
                raise CgnsFileError("a cell names a point that is not in the file")
            blocks.append((same[corners + zone.first], body))
        outside = None
        for boundary in zone.boundaries:
            corners_ = boundary.corners
            if boundary.elements is not None:
                corners_ = zone.held.loops(boundary.elements)
                corners_ = corners_[corners_[:, 0] >= 0]
            elif boundary.points is not None:
                if outside is None:
                    outside = outside_faces(zone.points, [(c, c[:, 0]) for c, _ in zone.held.cells])
                on = np.zeros(len(zone.points) + 1, dtype=bool)
                on[boundary.points] = on[-1] = True
                corners_ = outside[on[outside].all(axis=1)]
            if corners_ is None or not corners_.size:
                continue
            if corners_.max() >= len(zone.points):
                raise CgnsFileError("a face names a point that is not in the file")
            whole = np.where(corners_ >= 0, corners_ + zone.first, -1)
            key = (boundary.name, boundary.type, _inside(boundary, shared[whole[whole >= 0]]))
            sets.setdefault(key, []).append(np.where(whole >= 0, same[whole], -1))
    named = [FaceSet(n, np.concatenate(held), k, i) for (n, k, i), held in sets.items()]
    return assemble(points, blocks, volumes, named)


def _from_faces(
    points: F64, zones: list[Zone], poly: list[cgns_poly.Poly], same: I64, shared: Mask
) -> FluentMesh:
    """One mesh of every zone's polyhedra."""
    import numpy as np

    mesh = cgns_poly.joined(points, poly, [zone.first for zone in zones], same)
    volumes: list[Volume] = []
    of, sets, face = [], list[NamedFaces](), 0
    for zone, held in zip(zones, poly, strict=True):
        of.append(_bodies(zone, held.cell_numbers, held.cells, volumes))
        ends = held.offsets[:-1]
        for boundary in zone.boundaries:
            if boundary.elements is not None:
                at = cgns_poly.places(held.numbers, boundary.elements)
                rows = np.unique(at[at >= 0])
            elif boundary.points is not None:
                on = np.zeros(len(zone.points), dtype=bool)
                on[boundary.points] = True
                rows = np.flatnonzero(np.logical_and.reduceat(on[held.nodes], ends))
                rows = rows[mesh.neighbour[rows + face] < 0]
            else:
                continue
            joint = np.logical_and.reduceat(shared[held.nodes + zone.first], ends)[rows]
            sets.append(
                NamedFaces(boundary.name, boundary.type, _inside(boundary, joint), rows + face)
            )
        face += ends.size
    cells = np.concatenate(of)
    name_faces(mesh, cells, volumes, _merged(sets))
    for index, volume in enumerate(volumes):
        members = np.flatnonzero(cells == index)
        if members.size:
            mesh.domains.append(MeshZone(index, volume.name, volume.kind, members))
    return mesh


def _merged(sets: list[NamedFaces]) -> list[NamedFaces]:
    """The sets with those of one name and kind put together."""
    import numpy as np

    found: dict[tuple[str, str, str], list[I64]] = {}
    for held in sets:
        found.setdefault((held.name, held.type, held.inside), []).append(held.members)
    return [NamedFaces(*key, np.concatenate(members)) for key, members in found.items()]


def _inside(boundary: Boundary, shared: Mask) -> str:
    """What the boundary's faces between two cells are. A sheet drawn in the mesh is a wall; a name
    on the faces where two zones are joined, or on a list of faces of every kind, is none."""
    if boundary.type == "wall" or (boundary.sheet and not (shared.size and shared.all())):
        return "wall"
    return ""


def _bodies(zone: Zone, numbers: I64, cells: int, volumes: list[Volume]) -> I64:
    """The body of each cell: the zone, or the set of cells a region or a boundary lists."""
    import numpy as np

    def add(name: str, solid: bool | None = None) -> int:
        # The format has no word for a solid: StokesMesh's files say it, and else only a name can
        solid = "solid" in name.lower() if solid is None else solid
        volumes.append(Volume(name, "solid" if solid else "fluid"))
        return len(volumes) - 1

    out = np.full(cells, add(zone.name), dtype=np.int64)
    if numbers.size != cells:
        return out
    for boundary in zone.boundaries:
        if boundary.elements is not None:
            held = np.isin(numbers, boundary.elements)
            if held.any():
                out[held] = add(boundary.name, boundary.solid)
    return out

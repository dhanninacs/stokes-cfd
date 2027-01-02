"""Where the zones of a CGNS file meet: which points of one are points of another.

Only what the file says is joined is joined (``GridConnectivity1to1_t``, and ``GridConnectivity_t``
of the kind ``Abutting1to1``), and only where the two points are at one place: a periodic pair is
written the same way and is not one. Zones that overlap, or meet with other faces on either side,
are refused: their cells are not neighbours, and OpenFOAM would need an interface between them.

Headless; numpy only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from stokes.mesh import cgns_blocks
from stokes.mesh.cgns_tree import CgnsFileError, Node

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    from stokes.mesh.cgns_file import Zone

    F64 = npt.NDArray[np.float64]
    I64 = npt.NDArray[np.int64]
    Pairs = tuple[I64, I64]

#: How far apart, as a share of the mesh's size, two points that are one may lie.
_NEAR = 1e-5


def same_points(zones: list[Zone]) -> tuple[I64, npt.NDArray[np.bool_], list[str]]:
    """The one number of every point, which points are in more than one zone, and notes."""
    import numpy as np

    points = np.concatenate([zone.points for zone in zones])
    same = np.arange(len(points))
    shared = np.zeros(len(points), dtype=bool)
    near = _NEAR * float(np.linalg.norm(np.ptp(points, axis=0))) if len(points) else 0.0
    # Gmsh writes "duct V2" for the zone it calls "duct_V2"
    by_name = {zone.node.name.replace(" ", "_"): zone for zone in zones}
    here, there, notes = [], [], []
    for zone in zones:
        for group in zone.node.children("ZoneGridConnectivity_t"):
            for node in group.children():
                if not node.label.startswith("GridConnectivity"):
                    continue
                name = node.text().rsplit("/", 1)[-1]
                other = by_name.get(name.replace(" ", "_"))
                if other is None:
                    raise CgnsFileError(f"{zone.name!r} is joined to {name!r}, which is not there")
                pair = None if _periodic(node) else _pairs(zone, other, node)
                if pair is not None and not _together(points, pair, near):
                    pair = None
                if pair is None:
                    notes.append(
                        f"{node.name}: joined to {other.name} as a periodic pair or without saying "
                        "where, so its faces are a boundary"
                    )
                    continue
                here.append(pair[0])
                there.append(pair[1])
    if here:
        a, b = np.concatenate(here), np.concatenate(there)
        shared[a] = shared[b] = True
        same = _merged(same, a, b)
    elif len(zones) > 1 and not notes:
        notes.append("the file does not say how its zones are joined; each is a body by itself")
    return same, shared, notes


def _merged(same: I64, a: I64, b: I64) -> I64:
    """The lowest number among the points each one is joined to, however long the chain."""
    import numpy as np

    while True:
        low = np.minimum(same[a], same[b])
        found = same.copy()
        np.minimum.at(found, a, low)
        np.minimum.at(found, b, low)
        found = found[found]
        if np.array_equal(found, same):
            return same
        same = found


def _periodic(node: Node) -> bool:
    return any(p.first("Periodic_t") for p in node.children("GridConnectivityProperty_t"))


def _together(points: F64, pair: Pairs, near: float) -> bool:
    import numpy as np

    return bool((np.linalg.norm(points[pair[0]] - points[pair[1]], axis=1) <= near).all())


def _pairs(zone: Zone, other: Zone, node: Node) -> Pairs | None:
    """The points of a joint in the whole file's numbers, those of the zone and of the other; None
    when the file leaves one side out."""
    import numpy as np

    plain = node.label == "GridConnectivity1to1_t"
    kind = node.first("GridConnectivityType_t")
    if not plain and (kind is None or kind.text() != "Abutting1to1"):
        raise CgnsFileError(
            f"the zones {zone.name!r} and {other.name!r} overlap or meet without sharing their "
            "faces; join them into one mesh in the program that made them"
        )
    mine = _listed(node, "PointList", zone)
    theirs = _listed(node, "PointListDonor", other)
    ends, donor = _listed(node, "PointRange", zone), _listed(node, "PointRangeDonor", other)
    place = node.first("GridLocation_t")
    if plain and zone.block and other.block and ends is not None and donor is not None:
        turn = node.named("Transform")
        ways = turn.whole().ravel() if turn else np.array([1, 2, 3])
        found = cgns_blocks.joint(zone.size, other.size, ends, donor, ways)
        return found[0] + zone.first, found[1] + other.first
    if mine is None and ends is not None and not zone.block:
        mine = np.arange(int(ends.min()), int(ends.max()) + 1).reshape(-1, 1)
    if theirs is None and donor is not None and not other.block:
        theirs = np.arange(int(donor.min()), int(donor.max()) + 1).reshape(-1, 1)
    if mine is None or theirs is None or len(mine) != len(theirs):
        return None
    if place is None or place.text() == "Vertex":
        return _numbers(zone, mine), _numbers(other, theirs)
    if zone.block or other.block:
        return None
    return _corners(zone, mine.ravel(), other, theirs.ravel())


def _listed(node: Node, key: str, zone: Zone) -> I64 | None:
    held = node.named(key)
    return None if held is None else held.whole().reshape(-1, 3 if zone.block else 1)


def _numbers(zone: Zone, rows: I64) -> I64:
    if zone.block:
        return cgns_blocks.points_of(zone.size, rows) + zone.first
    if (rows < 1).any() or (rows > len(zone.points)).any():
        raise CgnsFileError(f"a joint of {zone.name!r} names a point that is not in the file")
    numbers: I64 = rows.ravel() - 1 + zone.first
    return numbers


def _corners(zone: Zone, mine: I64, other: Zone, theirs: I64) -> Pairs | None:
    """The points of faces joined one to one: each corner with the nearest of the other face."""
    import numpy as np

    a, b = zone.held.loops(mine), other.held.loops(theirs)
    width = max(a.shape[1], b.shape[1])
    a, b = (np.pad(r, ((0, 0), (0, width - r.shape[1])), constant_values=-1) for r in (a, b))
    counts = (a >= 0).sum(axis=1)
    if (counts == 0).any() or (counts != (b >= 0).sum(axis=1)).any():
        return None
    here, there = [], []
    for size in np.unique(counts).tolist():
        p, q = a[counts == size][:, :size], b[counts == size][:, :size]
        gap = zone.points[p][:, :, None] - other.points[q][:, None]
        near = np.einsum("nijk,nijk->nij", gap, gap).argmin(axis=2)
        here.append(p.ravel())
        there.append(np.take_along_axis(q, near, axis=1).ravel())
    return np.concatenate(here) + zone.first, np.concatenate(there) + other.first

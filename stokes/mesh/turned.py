"""A part turned so that one of its flat boundaries faces along an axis, with all that is placed
about it (ADR-0070 addendum).

Cells cut from a grid lie along a tilted boundary when the part is turned to the grid first and its
mesh turned back. StokesMesh turns the surface by itself when the surface is all there is. Where
something is placed by coordinates (a refined volume, cell sizes at points) the turn has to be known
when the dictionary is written, so it is worked out here, everything is staged turned, and the
program is handed the turn to take back.

Pure: the staged text and the records in, new ones out. numpy only.
"""

from __future__ import annotations

import dataclasses
import itertools
from typing import Any

from stokes.mesh.controls import ALIGNED_FILE
from stokes.mesh.edge_sizes import SIZES_FILE
from stokes.mesh.errors import MeshInvalid

#: The three directions that become x, y and z, one on a line: what `stokesmesh align-back` reads.
TURN_FILE = ALIGNED_FILE.removesuffix(".stl") + ".turn"
#: The tokens of one facet of an ASCII STL, and where its nine coordinates are among them.
_FACET_TOKENS = 21
_CORNERS = (8, 9, 10, 12, 13, 14, 16, 17, 18)
#: How far a boundary's area may fall short of a flat one's, and how close two sides are to one way.
FLAT = 1e-4
SAME_WAY = 1e-4


def solids_of(text: str) -> list[tuple[str, Any]]:
    """Each solid of an ASCII STL as Stokes writes it: its name, and its corners, (n, 3, 3)."""
    import numpy as np

    out = []
    for piece in text.split("endsolid"):
        at = piece.find("solid ")
        if at < 0:
            continue
        words = piece[at:].split()
        facets = np.asarray(words[2:]).reshape(-1, _FACET_TOKENS)
        out.append((words[1], facets[:, _CORNERS].astype("float64").reshape(-1, 3, 3)))
    return out


def frame_of(corners: Any, name: str) -> Any:  # Any: numpy arrays
    """The turn that lays a flat boundary square to an axis, and its straight sides along the other
    two: a 3 x 3 rotation whose rows become x, y and z. Of the 24 there are, the smallest turn."""
    import numpy as np

    areas = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    whole, every = areas.sum(axis=0), float(np.linalg.norm(areas, axis=1).sum())
    if every <= 0.0 or float(np.linalg.norm(whole)) < (1.0 - FLAT) * every:
        raise MeshInvalid(
            f"{name!r} is not flat, so no cells can lie along it; choose a flat boundary, or set "
            "its cells back to free",
            details={"code": "mesh.control_unsupported", "settings": ["align_cells"]},
        )
    normal = whole / np.linalg.norm(whole)
    side = _longest_way(_rim(corners), normal)
    own = np.stack([normal, side, np.cross(normal, side)])
    best, most = own, -np.inf
    for order in itertools.permutations(range(3)):
        for signs in itertools.product((1.0, -1.0), repeat=3):
            frame = own[list(order)] * np.asarray(signs)[:, None]
            if np.linalg.det(frame) > 0.0 and float(np.trace(frame)) > most + 1e-9:
                best, most = frame, float(np.trace(frame))
    return best


def _rim(corners: Any) -> Any:
    """The sides of the boundary's outline, (n, 3): the edges only one of its triangles has."""
    import numpy as np

    points = corners.reshape(-1, 3)
    span = float(np.ptp(points, axis=0).max()) or 1.0
    places = np.round(points / (1e-6 * span)).astype("int64")
    _, first, weld = np.unique(places, axis=0, return_index=True, return_inverse=True)
    triangles = weld.reshape(-1, 3)
    pairs = np.sort(triangles[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    edges, count = np.unique(pairs, axis=0, return_counts=True)
    ends = points[first[edges[count == 1]]]
    return ends[:, 1] - ends[:, 0]


def _longest_way(sides: Any, normal: Any) -> Any:
    """Of the directions the sides run in, the one with the most length along it or square to it."""
    import numpy as np

    flat = sides - np.outer(sides @ normal, normal)
    lengths = np.linalg.norm(flat, axis=1)
    flat, lengths = flat[lengths > 0.0], lengths[lengths > 0.0]
    ways = flat / lengths[:, None]
    if not len(ways):
        return np.linalg.svd(normal[None])[2][1]
    # The angle in the plane, a quarter turn making no difference
    across = np.cross(normal, ways[0])
    quarter = 0.5 * np.pi
    angles = np.mod(np.arctan2(ways @ across, ways @ ways[0]), quarter)
    angles[angles > quarter - SAME_WAY] -= quarter
    order = np.argsort(angles)
    groups = np.concatenate([[0], np.cumsum(np.diff(angles[order]) > SAME_WAY)])
    held = np.bincount(groups, weights=lengths[order])
    among = order[groups == int(np.argmax(held))]
    return ways[among[int(np.argmax(lengths[among]))]]


def _turned_text(text: str, frame: Any) -> str:
    """An ASCII STL turned. One place stays one place: each is turned once."""
    import numpy as np

    from stokes.geometry.export import Solid, ascii_stl_text

    out = []
    for name, corners in solids_of(text):
        points, where = np.unique(corners.reshape(-1, 3), axis=0, return_inverse=True)
        moved = (points @ frame.T)[where.reshape(-1)].reshape(-1, 3, 3)
        out.append(ascii_stl_text(Solid(name, moved.astype("float32"))))
    return "".join(out)


def _turned_sizes(text: str, frame: Any) -> str:
    """The points with a cell size of their own, turned (`stokes.mesh.edge_sizes`)."""
    import numpy as np

    count, _, body = text.partition("(")
    numbers = body.replace("(", " ").replace(")", " ").split()
    rows = np.asarray(numbers, dtype="float64").reshape(-1, 4)
    rows[:, :3] = rows[:, :3] @ frame.T
    lines = "".join(f"({x:.9g} {y:.9g} {z:.9g} {s:.6g})\n" for x, y, z, s in rows.tolist())
    return f"{count}(\n{lines})\n"


def _turned_region(region: dict[str, Any], frame: Any) -> dict[str, Any]:
    """A refined volume's record in the turned part. A box comes out as a tapered one that does
    not taper, which is the one with a direction of its own."""
    import numpy as np

    def at(point: Any) -> tuple[float, ...]:
        return tuple(float(x) for x in frame @ np.asarray(point, dtype="float64"))

    if region["shape"] == "box":
        low, high = np.asarray(region["min"]), np.asarray(region["max"])
        middle, size = 0.5 * (low + high), (high - low).tolist()
        return {
            **{k: v for k, v in region.items() if k not in ("min", "max")},
            "shape": "taper",
            "point1": at((middle[0], middle[1], low[2])),
            "point2": at((middle[0], middle[1], high[2])),
            "side": at((1.0, 0.0, 0.0)),
            "size1": (size[0], size[1]),
            "size2": (size[0], size[1]),
        }
    out = {
        k: at(v) if k in ("centre", "point1", "point2", "side") else v for k, v in region.items()
    }
    if region["shape"] == "slab":
        out["normal"] = at([1.0 if axis == region["axis"] else 0.0 for axis in "xyz"])
    return out


def turned(snap: Any, surface: str, folder: str) -> Any:  # Any: a snapshot
    """The record with the part and all that is placed about it turned, and the turn staged. The
    surface as drawn stays too: the finished mesh is compared with it."""
    from stokes.mesh.drivers.refine_entries import body_file

    files = dict(snap.stl_files)
    name = str(snap.controls["align_with"])
    frame = frame_of(dict(solids_of(files[surface]))[name], name)
    files[ALIGNED_FILE] = _turned_text(files[surface], frame)
    files[TURN_FILE] = "".join(f"{x:.17e} {y:.17e} {z:.17e}\n" for x, y, z in frame.tolist())
    for region in snap.refinement_regions:
        if region["shape"] == "body":
            path = f"{folder}/{body_file(region)}"
            files[path] = _turned_text(files[path], frame)
    if SIZES_FILE in files:
        files[SIZES_FILE] = _turned_sizes(files[SIZES_FILE], frame)
    regions = tuple(_turned_region(region, frame) for region in snap.refinement_regions)
    return dataclasses.replace(snap, stl_files=files, refinement_regions=regions)

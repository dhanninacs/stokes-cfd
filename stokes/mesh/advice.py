"""Which mesher and settings suit a part, worked out from its shape (ADR-0071).

There are eight meshers and some sixty settings. Someone who does not mesh for a living, and an
agent that has never seen the part, should not have to choose among them blind. `measure` takes
the few numbers that decide it from the part's own triangles: is the surface closed, does one
outline run all the way through, how wide are the passages, how tight are the bends. `advise` turns
them into one recommendation: a mesher, the settings that differ from the defaults, a sentence for
each, and the runner-up with what it is better at.

**Every sentence states what was measured and what follows from it**, so a person can disagree with
it. The rules of thumb (cells across a passage, degrees per cell) are practice, not theorems: they
give a mesh to start from, and only a mesh study says whether it is fine enough.

numpy inside the functions; no session, no tree. The command reads those (`mesh.advise`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

#: Cells across the typical passage, by how much detail is asked for.
CELLS_ACROSS: dict[str, int] = {"coarse": 8, "medium": 14, "fine": 24}
#: The most cells a suggestion may lead to, by the same word: larger cells are suggested instead.
MOST_CELLS: dict[str, float] = {"coarse": 3e5, "medium": 1.5e6, "fine": 5e6}
#: Passages narrower than this many base cells get cells of their own.
NARROW = 5
#: Rays followed through the part, and the most ray-triangle tests in one call.
RAYS = 500
MOST_TESTS = 6e7


@dataclass(frozen=True)
class Shape:
    """What was measured, in metres."""

    triangles: int
    size: tuple[float, float, float]
    volume: float
    open_edges: int
    #: Width of the passages: the middle one, and the narrowest twentieth.
    passage: float
    narrowest: float
    #: The tightest bend of a smooth wall, as a radius. None when no wall is curved.
    bend: float | None
    #: How far one outline runs unchanged, and which way. None when it does not.
    sweep: float | None
    direction: tuple[float, float, float] | None
    #: The width of a swept body across its direction, for telling a plate from a duct.
    across: float = 0.0
    #: Every face square to one of three directions: a duct, an enclosure, a heat sink.
    square: bool = False

    @property
    def closed(self) -> bool:
        return self.open_edges == 0

    def to_json(self) -> dict[str, Any]:
        def text(value: float | None) -> float | None:
            return None if value is None else float(f"{value:.4g}")

        return {
            "size": [text(x) for x in self.size],
            "volume": text(self.volume),
            "closed": self.closed,
            "open_edges": self.open_edges,
            "typical_passage": text(self.passage),
            "narrowest_passage": text(self.narrowest),
            "tightest_bend_radius": text(self.bend),
            "square_faces": self.square,
            "swept_length": text(self.sweep),
            "swept_direction": None
            if self.direction is None
            else [text(x) for x in self.direction],
        }


@dataclass
class Advice:
    """One recommendation."""

    mesher: str
    values: dict[str, Any]
    because: list[str]
    cells: int
    #: The runner-up: its id and when to take it instead.
    instead: list[dict[str, str]] = field(default_factory=list)
    #: What would be better with a program this host does not have.
    missing: list[str] = field(default_factory=list)


def length_text(value: float) -> str:
    """A length a person reads and `mesh.configure` takes: two figures, in millimetres."""
    if value <= 0.0:
        return "0 [mm]"
    mm = value * 1000.0
    digits = max(0, 1 - math.floor(math.log10(mm)))
    return f"{round(mm, digits):.{digits}f} [mm]"


def shown(value: float) -> str:
    """The same length in a sentence."""
    return length_text(value).replace(" [mm]", " mm")


def volume_of(positions: Any, triangles: Any) -> float:  # Any: arrays
    """The volume a closed surface encloses, in cubic metres."""
    import numpy as np

    points = np.asarray(positions, dtype=np.float64)
    q = points[np.asarray(triangles, dtype=np.int64)] - points.mean(axis=0)
    return abs(float(np.einsum("ij,ij->i", q[:, 0], np.cross(q[:, 1], q[:, 2])).sum()) / 6.0)


def measure(positions: Any, triangles: Any) -> Shape:  # Any: arrays, metres and point numbers
    """Read a part's triangles. Costs well under a second up to a few hundred thousand of them."""
    import numpy as np

    points = np.asarray(positions, dtype=np.float64)
    corner = np.asarray(triangles, dtype=np.int64)
    low, high = points.min(axis=0), points.max(axis=0)
    extent = float(np.linalg.norm(high - low))
    # Faces of a CAD part bring their own copies of the points on their edges
    _, same = np.unique(np.round((points - low) / (1e-6 * extent)), axis=0, return_inverse=True)
    corner_id = same.reshape(-1)[corner]
    keep = (
        (corner_id[:, 0] != corner_id[:, 1])
        & (corner_id[:, 1] != corner_id[:, 2])
        & (corner_id[:, 2] != corner_id[:, 0])
    )
    corner, corner_id = corner[keep], corner_id[keep]
    p = points[corner]
    cross = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    double = np.linalg.norm(cross, axis=1)
    normal = cross / np.maximum(double, 1e-300)[:, None]

    ends = np.sort(corner_id[:, [[0, 1], [1, 2], [2, 0]]].reshape(-1, 2), axis=1)
    _, edge, count = np.unique(ends, axis=0, return_inverse=True, return_counts=True)
    open_edges = int((count != 2).sum())
    bend = _tightest_bend(p, normal, double, edge.reshape(-1), count)
    passages = _passages(p, normal, double, extent)
    sweep = _sweep(p, normal, extent)
    return Shape(
        triangles=len(corner),
        size=tuple(float(x) for x in high - low),  # type: ignore[arg-type]  # three axes
        volume=volume_of(points, corner),
        open_edges=open_edges,
        passage=float(np.median(passages)) if len(passages) else float((high - low).min()),
        narrowest=float(np.percentile(passages, 5)) if len(passages) else 0.0,
        bend=bend,
        sweep=None if sweep is None else sweep[1],
        direction=None if sweep is None else sweep[0],
        across=0.0 if sweep is None else sweep[2],
        square=_square(normal),
    )


def _square(normal: Any) -> bool:
    """Whether every triangle is square to one of three directions, themselves square."""
    import numpy as np

    one = normal[0]
    left = normal[np.abs(normal @ one) < 1.0 - 1e-6]
    if len(left) == 0 or np.abs(left @ one).max() > 1e-4:
        return False
    two = left[0]
    return bool(
        np.all((np.abs(left @ two) > 1.0 - 1e-6) | (np.abs(left @ np.cross(one, two)) > 1.0 - 1e-6))
    )


def _tightest_bend(p: Any, normal: Any, double: Any, edge: Any, count: Any) -> float | None:
    """The radius of the tightest bend, leaving out sharp edges and the finest twentieth.

    A wall that turns by an angle between two triangles, over the distance between their middles,
    bends with that distance over that angle.
    """
    import numpy as np

    order = np.argsort(edge, kind="stable")
    pairs = order[np.isin(edge[order], np.flatnonzero(count == 2))].reshape(-1, 2)
    if not len(pairs):
        return None
    one, two = pairs[:, 0] // 3, pairs[:, 1] // 3
    k = pairs[:, 0] % 3
    length = np.linalg.norm(p[one, (k + 1) % 3] - p[one, k], axis=1)
    turn = np.arccos(np.clip(np.einsum("ij,ij->i", normal[one], normal[two]), -1.0, 1.0))
    smooth = (turn > np.radians(0.5)) & (turn < np.radians(35.0)) & (length > 0.0)
    if smooth.sum() < 8:
        return None
    apart = 0.5 * (double[one] + double[two])[smooth] / length[smooth]
    return float(np.percentile(apart / turn[smooth], 5))


def _passages(p: Any, normal: Any, double: Any, extent: float) -> Any:
    """Widths straight across the part, from places spread evenly over its walls."""
    import numpy as np

    rays = int(min(RAYS, max(40, MOST_TESTS / max(len(p), 1))))
    share = np.cumsum(double)
    if not len(share) or share[-1] <= 0.0:
        return np.zeros(0)
    picked = np.searchsorted(share, (np.arange(rays) + 0.5) / rays * share[-1])
    # A place of its own on the triangle for each: a wall can be two triangles, and has to count by
    # its area (Roberts' R2 sequence, folded into the triangle)
    k = np.arange(rays) + 1.0
    b, c = (0.5 + 0.7548776662466927 * k) % 1.0, (0.5 + 0.5698402909980532 * k) % 1.0
    b, c = np.where(b + c > 1.0, 1.0 - b, b), np.where(b + c > 1.0, 1.0 - c, c)
    start = np.einsum("ijk,ij->ik", p[picked], np.stack([1.0 - b - c, b, c], axis=1))
    a, e1, e2 = p[:, 0], p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    widths = []
    for origin, n, me in zip(start, normal[picked], picked, strict=True):
        # Moller and Trumbore, Journal of Graphics Tools 2 (1997) 21, for all triangles at once
        h = np.cross(n, e2)
        det = np.einsum("ij,ij->i", e1, h)
        ok = np.abs(det) > 1e-12 * np.maximum(double, 1e-300)
        inverse = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = origin - a
        u = np.einsum("ij,ij->i", s, h) * inverse
        q = np.cross(s, e1)
        v = (q @ n) * inverse
        t = np.einsum("ij,ij->i", e2, q) * inverse
        hit = ok & (u >= 0.0) & (v >= 0.0) & (u + v <= 1.0) & (np.abs(t) > 1e-7 * extent)
        hit[me] = False
        # The side with an odd number of walls in front of it is the inside
        ahead, behind = t[hit & (t > 0.0)], -t[hit & (t < 0.0)]
        if len(ahead) % 2 != len(behind) % 2:
            inside = ahead if len(ahead) % 2 else behind
            widths.append(inside.min())
    return np.asarray(widths)


def _sweep(p: Any, normal: Any, extent: float) -> tuple[Any, float, float] | None:
    """The longest way one outline runs unchanged between two flat ends, or None."""
    import numpy as np

    signs = np.where(normal[:, 0] < -1e-6, -1.0, 1.0)
    signs = np.where(np.abs(normal[:, 0]) > 1e-6, signs, np.where(normal[:, 1] < -1e-6, -1.0, 1.0))
    flat = np.abs(normal[:, 0]) + np.abs(normal[:, 1]) <= 2e-6
    signs = np.where(flat, np.sign(normal[:, 2]), signs)
    ways = np.unique(np.round(normal * signs[:, None], 5), axis=0)
    best: tuple[Any, float, float] | None = None
    for way in ways[:400]:
        d = way / max(float(np.linalg.norm(way)), 1e-300)
        c = np.abs(normal @ d)
        ends = c > 1.0 - 1e-4
        if not np.all(ends | (c < 1e-3)):
            continue
        heights = np.unique(np.round(p[ends].reshape(-1, 3) @ d / (1e-6 * extent)))
        if len(heights) != 2:
            continue
        length = float((heights[1] - heights[0]) * 1e-6 * extent)
        if best is None or length > best[1]:
            flatp = p.reshape(-1, 3) - np.outer(p.reshape(-1, 3) @ d, d)
            across = float(np.linalg.norm(flatp.max(axis=0) - flatp.min(axis=0)))
            best = (tuple(float(x) for x in d), length, across)
    return best


def advise(
    shape: Shape,
    *,
    detail: str = "medium",
    regions: int = 1,
    turbulent: bool = False,
    stokesmesh: bool = True,
    fills: bool = False,
) -> Advice:
    """The mesher and settings for a part, with a sentence for each.

    ``regions`` is how many bodies the set-up meshes; ``stokesmesh`` whether the host has it,
    and ``fills`` whether it is one that fills a volume from a surface mesh (ADR-0072).
    """
    size = shape.passage / CELLS_ACROSS[detail]
    because = [
        f"The passages are typically {shown(shape.passage)} wide; "
        f"{CELLS_ACROSS[detail]} cells across them is {shown(size)}."
    ]
    most = MOST_CELLS[detail]
    if shape.volume / size**3 > most:
        size = (shape.volume / most) ** (1.0 / 3.0)
        because = [
            f"The passages are typically {shown(shape.passage)} wide, but the part is large: "
            f"{shown(size)} cells keep it near {most:,.0f} cells."
        ]
    values: dict[str, Any] = {"base_size": length_text(size)}
    cells = shape.volume / size**3
    advice = Advice("snappy", values, because, 0)

    if regions > 1:
        because.append(
            f"The set-up has {regions} bodies that share walls; snappyHexMesh meshes them together."
            " With a cfMesh type or filled, shared_faces keeps the same faces on both sides and"
            " adds layers; with a cfMesh type, separate_bodies gives each body its own cells."
        )
    elif not shape.closed:
        _leaky(shape, advice, size, stokesmesh)
    elif shape.square and stokesmesh:
        cells = _structured(advice, size, shape)
    elif shape.sweep is not None and stokesmesh and shape.sweep > 0.002 * max(shape.size):
        cells = _swept(shape, advice, size)
    elif stokesmesh:
        cells = _hexahedra(shape, advice, size)
        if fills:
            advice.instead.append(
                {
                    "mesher": "filled",
                    "when": "curved walls matter most (drag, wall heat), or you want to look at "
                    "the surface mesh before the volume is filled",
                }
            )
    else:
        advice.instead.append(
            {"mesher": "cfmesh", "when": "you want fewer, more regular cells inside the part"}
        )
        if shape.narrowest < NARROW * size:
            values["surface_size"] = length_text(shape.narrowest / NARROW)
            because.append(
                f"The narrowest passages are {shown(shape.narrowest)}, so the walls get "
                f"{shown(shape.narrowest / NARROW)} cells."
            )
    if not stokesmesh and regions == 1:
        advice.missing.append(
            "StokesMesh is not on this host. With it, cells follow curves and narrow gaps by "
            "themselves, and a body with one outline all the way through is swept."
        )
    values["layers"] = 5 if turbulent else 3
    because.append(
        "The flow is turbulent, so the walls get 5 thin layers; `mesh.layer_height` gives the "
        "first one's height for a y+."
        if turbulent
        else "The walls get 3 thin layers, where the velocity changes fastest."
    )
    if stokesmesh:
        values["improve_mesh"] = True
        because.append("Cells outside the quality limits are improved after meshing.")
    advice.cells = int(cells)
    return advice


def _leaky(shape: Shape, advice: Advice, size: float, stokesmesh: bool) -> None:
    advice.because.append(
        f"The surface has {shape.open_edges} open edges, so it is not closed and no mesher can "
        "tell inside from outside."
    )
    if stokesmesh:
        advice.mesher = "cfmesh"
        advice.values |= {
            "surface_step": "wrap",
            "surface_step_size": length_text(0.5 * size),
            "wrap_gap": length_text(size),
        }
        advice.because.append(
            f"It is wrapped first, which closes openings up to {shown(size)}. For wider ones, "
            "raise wrap_gap; repairing the CAD is better where you can."
        )
    else:
        advice.because.append("Repair the part first: `geometry.check` says where it is open.")


def _structured(advice: Advice, size: float, shape: Shape) -> float:
    advice.mesher = "structured"
    advice.because.append(
        "Every face is square to three directions, so one regular grid of hexahedra keeps the "
        "shape exactly, with cells that grow from the walls."
    )
    if 0.0 < shape.narrowest < 1.5 * size:
        advice.because.append(
            f"The narrowest place is {shown(shape.narrowest)}: every space between two planes gets "
            "at least one cell, and more where walls bound it."
        )
    advice.instead.append(
        {"mesher": "cfmesh", "when": "you want small cells in one place without lines of them"}
    )
    # Lines of thin cells run from every wall through the whole body (measured: 2 to 5 times)
    return 3.0 * shape.volume / size**3


def _swept(shape: Shape, advice: Advice, size: float) -> float:
    assert shape.sweep is not None  # the caller asked
    advice.mesher = "swept"
    plate = shape.sweep < 0.2 * shape.across
    if plate:
        layers = max(4, round(shape.sweep / size))
        why = f"It is a plate {shown(shape.sweep)} thick: {layers} even rows of cells through it"
    else:
        # Along a duct the flow changes slowly, so cells may be longer than they are wide
        layers = max(10, min(400, round(shape.sweep / (3.0 * size))))
        why = f"One outline runs {shown(shape.sweep)} through the part unchanged: it is swept in "
        why += f"{layers} rows, three times as long as they are wide"
    advice.values["sweep_layers"] = layers
    advice.because.append(why + ", all hexahedra.")
    advice.instead += [
        {
            "mesher": "structured",
            "when": "the outline is round, four-sided or a ring: more regular cells still",
        },
        {"mesher": "cfmesh", "when": "something inside the part needs smaller cells in one place"},
    ]
    # Walls get cells of half the size, and layers: measured 3.6 times the plain count on a pipe
    return 3.0 * shape.volume / shape.sweep / size**2 * layers


def _hexahedra(shape: Shape, advice: Advice, size: float) -> float:
    advice.mesher = "cfmesh"
    values, because = advice.values, advice.because
    smallest = size
    if 0.0 < shape.narrowest < NARROW * size:
        smallest = max(shape.narrowest / NARROW, size / 16.0)
        values["gap_cells"] = NARROW
        because.append(
            f"The narrowest passages are {shown(shape.narrowest)}: {NARROW} cells are kept across "
            "every gap."
        )
    if shape.bend is not None and shape.bend < 4.0 * size:
        smallest = min(smallest, max(shape.bend * math.radians(15.0), size / 8.0))
        values["curvature_angle"] = 15.0
        because.append(
            f"Walls bend as tightly as {shown(shape.bend)}: a cell turns by 15 degrees at most."
        )
    if smallest < size:
        values["smallest_size"] = length_text(0.9 * smallest)
    if 0.0 < shape.narrowest < 1.5 * size:
        values["keep_thin_passages"] = True
    advice.instead.append(
        {"mesher": "cfmesh_poly", "when": "the flow has no main direction, as in a manifold"}
    )
    # The finer cells sit near the walls; how many there are is known only after meshing
    return shape.volume / size**3 * (1.0 if smallest >= size else 3.0)

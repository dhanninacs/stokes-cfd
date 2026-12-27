"""A zone's body laid inside the flow, as a cell zone of the fluid's own mesh (ADR-0057).

A porous block or a rotor's volume is not a mesh region: the flow passes through its faces. So its
body is staged as one more `refinementSurfaces` entry of snappyHexMesh with a `faceZone` and a
`cellZone` (the form of the install's `etc/templates/inflowOutflowRotating`), which snaps cell faces
onto it and leaves them internal. Nothing is split there and no patch appears.

**Where the body lies on the fluid's own walls** (a block that fills its duct), those triangles are
not staged: snappyHexMesh snaps a face to the first surface it meets, and a zone surface lying on a
wall makes the wall a baffle (ADR-0042, measured). The zone's surface is then open, so its cells are
found by a walk from a point inside (`mode insidePoint`) instead of by a test of every cell
(`mode inside`, which needs a closed surface). A walk finds one piece only, so a body whose flow is
in several pieces and lies on walls is refused.

**In a mesh of several regions** snappyHexMesh can give a cell one zone, and a zone's walls stop its
host's walk. So before the split the inner zones are folded into their hosts, and after it they are
written as cell zones of the region's own mesh (`stokes_agent.inner_zones`).

numpy inside the functions only, as the rest of `stokes.mesh`.
"""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session
    from stokes.model.project import Project

#: The code of every refusal that names a mesher which cannot set a volume apart.
UNSUPPORTED = "mesh.zone_unsupported"
#: The search grid's cells along the longest side of a zone body.
GRID = 36
#: A piece of the zone's flow smaller than this share of it is the grid's own roughness.
PIECE_SHARE = 0.02
#: A zone triangle lies on a wall within this share of a base cell (`conjugate.ON_SURFACE_FRACTION`
#: has the reasoning).
ON_WALL = 0.02


@dataclass(frozen=True)
class InnerZone:
    """One body inside the flow: its cell zone, its surface and how its cells are found."""

    #: The cell zone's and the face zone's name.
    name: str
    part: str
    #: The mesh region it is in; empty in a mesh of one region.
    host: str
    #: The staged surface, under `constant/geometry`.
    file: str
    level_min: int
    level_max: int
    #: `inside` for a closed surface; `insidePoint` for one open at the walls.
    mode: str
    inside_point: tuple[float, float, float]
    #: The surface's own hash, for the mesh basis.
    digest: str

    def basis(self) -> list[Any]:  # Any: JSON
        return [
            self.name,
            self.host,
            self.level_min,
            self.level_max,
            self.mode,
            list(self.inside_point),
            self.digest,
        ]


def refuse_for(project: Any, mesher: str, *, two_d: bool = False) -> None:  # Any: Project
    """Refuse the inside zones a mesher (or a 2D mesh) cannot make, naming the first."""
    from stokes.physics.zones.placement import inside_bodies

    found = inside_bodies(project)
    if not found:
        return
    part = found[0][0]
    what = "A 2D mesh" if two_d and mesher == "snappy" else _MESHERS.get(mesher, "cfMesh")
    if mesher in ("snappy", "structured") and not two_d:
        return
    raise MeshInvalid(
        f"{what} cannot set apart the cells of a body inside the flow ({part.name!r}, which a zone "
        "names): choose snappyHexMesh, or Structured for "
        "square bodies, in 3D, or put the zone on the whole fluid body",
        details={"code": UNSUPPORTED, "mesher": mesher, "part": str(part.id)},
    )


#: The meshers' names in a message; every other surface mesher here is a cfMesh type.
_MESHERS = {
    "blockmesh": "blockMesh",
    "gmsh": "Gmsh",
    "filled": "Filling from the surface mesh",
    "file": "An imported mesh",
}

#: The last few bodies laid in their hosts, by the geometry they were laid with: the staleness
#: check builds the snapshot after every model edit, and neither body has changed.
_CACHE: OrderedDict[tuple[Any, ...], tuple[str, Any, str, tuple[float, float, float]]] = (
    OrderedDict()
)
_CACHE_SIZE = 16
_LOCK = threading.Lock()


def with_inner_zones(session: Session, project: Project, snap: Any) -> Any:  # Any: SnappySnapshot
    """``snap`` (a `SnappySnapshot`) with the project's inside zones; itself when there are none."""
    from stokes.mesh import snapshot as base
    from stokes.mesh.conjugate import region_bodies, region_word
    from stokes.mesh.drivers.snappy import GEOMETRY_DIR
    from stokes.mesh.levels import level_pair
    from stokes.physics.zones.placement import inside_bodies

    found = inside_bodies(project)
    if not found:
        return snap
    refuse_for(project, str(snap.mesher), two_d=bool(snap.two_d))
    if str(snap.domain) != "part":
        raise MeshInvalid(
            "a zone inside the flow is meshed in a fluid body, not around one: make the flow a "
            "body (Enclosure) and set the domain to it",
            details={"code": UNSUPPORTED, "domain": str(snap.domain)},
        )
    hosts = {str(parts[0].id): name for _n, _k, parts, name in region_bodies(project)}
    if not snap.zones:
        hosts = {str(snap.domain_part): ""}
    taken = {z.name for z in snap.zones} | set(snap.surface_names())
    made: list[InnerZone] = []
    stl_files = dict(snap.stl_files)
    for part, region in found:
        local = base._body_mesh_settings(part)
        size = float(local.get("size") or snap.base_size)
        low, high = level_pair(snap.base_size, size)
        extra = int(local.get("refinement") or 0)
        name = f"in_{region_word(str(part.name))}"
        while name in taken:
            name += "_z"
        taken.add(name)
        host, surface, mode, point = _laid_once(session, part, region, hosts, snap.base_size)
        if str(snap.mesher) == "structured":
            # Its blocks are told apart by which body they lie in, so by the whole of it
            surface, mode = _triangles(session, part), "inside"
        text = _stl(name, surface)
        stl_files[f"{GEOMETRY_DIR}/{name}.stl"] = text
        made.append(
            InnerZone(
                name=name,
                part=str(part.id),
                host=hosts[host],
                file=f"{name}.stl",
                level_min=low + extra,
                level_max=high + extra,
                mode=mode,
                inside_point=point,
                digest=hashlib.sha1(text.encode("ascii"), usedforsecurity=False).hexdigest(),
            )
        )
    return replace(snap, stl_files=stl_files, inner_zones=tuple(made))


def _stl(name: str, corners: Any) -> str:  # Any: numpy array
    from stokes.geometry.export import MAX_STAGED_BYTES, Solid, ascii_stl_size, ascii_stl_text

    size = ascii_stl_size(len(corners))
    if size > MAX_STAGED_BYTES:
        raise MeshInvalid(
            f"the surface of the zone body {name!r} would be {size / 1048576:.1f} MiB of ASCII "
            f"STL, over the {MAX_STAGED_BYTES / 1048576:.1f} MiB the agent can stage",
            details={"code": "mesh.too_large_to_stage", "surface": name, "bytes": size},
        )
    return ascii_stl_text(Solid(name=name, corners=corners.astype("float32"), faces=1))


def _triangles(session: Session, part: Any) -> Any:  # Any: Node, numpy array
    import numpy as np

    from stokes.geometry.store import GeometryStore
    from stokes.mesh.snapshot import _arrays

    mesh = GeometryStore.of(session).mesh(str(part.id))
    if mesh is None:
        raise MeshInvalid(
            f"the body {part.name!r} has no display mesh yet; wait for it",
            details={"code": "mesh.invalid", "part": str(part.id)},
        )
    positions, indices, _ids = _arrays(mesh)
    return np.asarray(positions, dtype="float64")[np.asarray(indices).reshape(-1, 3)]


def _laid_once(
    session: Session, part: Any, region: Any, hosts: dict[str, str], base_size: float
) -> tuple[str, Any, str, tuple[float, float, float]]:  # Any: Node, numpy array
    """:func:`_laid`, worked out once per version of the bodies."""
    from stokes.geometry.store import GeometryStore

    store = GeometryStore.of(session)
    project = session.require_project()
    bodies = [(body, project.find(body)) for body in sorted(hosts)]
    key = (
        store.basis(part),
        str(region.id),
        base_size,
        *((body, store.basis(node)) for body, node in bodies if node is not None),
    )
    with _LOCK:
        found = _CACHE.get(key)
    if found is None:
        found = _laid(session, part, region, hosts, base_size)
        with _LOCK:
            _CACHE[key] = found
            while len(_CACHE) > _CACHE_SIZE:
                _CACHE.popitem(last=False)
    return found


def _laid(
    session: Session, part: Any, region: Any, hosts: dict[str, str], base_size: float
) -> tuple[str, Any, str, tuple[float, float, float]]:  # Any: Node, numpy array
    """Where a zone's body lies: the host body's part id, the surface to stage, the mode its cells
    are found with and a point of the flow inside it."""
    from stokes.api.commands.setup_plan import bodies_of, ref_node
    from stokes.mesh.on_surface import off_surface

    project = session.require_project()
    zone = _triangles(session, part)
    held = [body for body in bodies_of(ref_node(project, region, "tag", "tag")) if body in hosts]
    best: tuple[int, str, Any, tuple[float, float, float], int] | None = None
    for body in held:
        host = _triangles(session, project.find(body))
        points, count, pieces = _flow_inside(zone, host)
        if count and (best is None or count > best[0]):
            best = (count, body, host, points, pieces)
    if best is None:
        raise MeshInvalid(
            f"the zone body {part.name!r} is not inside the flow of {region.name!r}. Lay it over "
            "the fluid body; a body that only touches the fluid is joined to it first (Combine, "
            "Unite, keeping the original)",
            details={"code": "mesh.zone_outside", "part": str(part.id), "region": str(region.id)},
        )
    _count, body, host, point, pieces = best
    kept = off_surface(zone, host, ON_WALL * base_size)
    closed = len(kept) == len(zone)
    if not closed and pieces > 1:
        raise MeshInvalid(
            f"the flow inside the zone body {part.name!r} is in {pieces} separate pieces, and it "
            "lies on the fluid's walls: make one zone body for each piece",
            details={"code": "mesh.zone_in_pieces", "part": str(part.id), "pieces": pieces},
        )
    return body, zone if closed else kept, "inside" if closed else "insidePoint", point


def share_in_flow(session: Session, part: Any, region: Any) -> float:  # Any: Node
    """The share of a zone body's volume that lies in the region's flow: 1 for a block inside its
    duct, less where it reaches into the walls. Counted on the search grid, so 1 % is its limit."""
    from stokes.api.commands.setup_plan import bodies_of, ref_node

    project = session.require_project()
    zone = _triangles(session, part)
    whole = _flow_inside(zone, zone)[1]
    counts = [
        _flow_inside(zone, _triangles(session, project.find(body)))[1]
        for body in bodies_of(ref_node(project, region, "tag", "tag"))
    ]
    return min(1.0, max(counts, default=0) / whole) if whole else 0.0


def _flow_inside(zone: Any, host: Any) -> tuple[tuple[float, float, float], int, int]:  # Any: numpy
    """The flow in a zone's body on a grid over it: its deepest point, its cell count (0 when the
    two do not overlap) and how many separate pieces it is in."""
    import numpy as np

    from stokes.geometry.inside import Columns

    low, high = zone.reshape(-1, 3).min(axis=0), zone.reshape(-1, 3).max(axis=0)
    step = float((high - low).max()) / GRID
    shape = np.maximum(4, np.ceil((high - low) / step).astype("int64"))
    axes = [low[a] + (np.arange(shape[a]) + 0.5) * (high[a] - low[a]) / shape[a] for a in range(3)]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    pitch = float(((high - low) / shape).min()) / 3.0
    flow = np.ones(len(grid), dtype=bool)
    for body in (zone, host):
        rows = np.arange(3 * len(body)).reshape(-1, 3)
        flow &= Columns(body.reshape(-1, 3), rows, pitch).inside(grid)
    cells = flow.reshape(tuple(shape))
    if not cells.any():
        return (0.0, 0.0, 0.0), 0, 0
    at = np.unravel_index(int(np.argmax(_depth(cells))), cells.shape)
    point = (float(axes[0][at[0]]), float(axes[1][at[1]]), float(axes[2][at[2]]))
    return point, int(cells.sum()), _pieces(cells)


def _depth(cells: Any) -> Any:  # Any: numpy arrays
    """How many times each cell outlives its neighbours being peeled off: the deepest is last."""
    import numpy as np

    depth = np.zeros(cells.shape, dtype="int64")
    left = np.pad(cells, 1)
    while left.any():
        depth += left[1:-1, 1:-1, 1:-1]
        core = left.copy()
        for axis in range(3):
            core &= np.roll(left, 1, axis=axis) & np.roll(left, -1, axis=axis)
        left = core
    return depth


def _pieces(cells: Any) -> int:  # Any: numpy array
    """The face-connected pieces of a boolean grid that hold at least `PIECE_SHARE` of it."""
    import numpy as np

    label = np.where(cells, np.arange(cells.size).reshape(cells.shape) + 1, 0)
    label = np.pad(label, 1)
    inside = label > 0
    while True:
        before = label.copy()
        for axis in range(3):
            for shift in (1, -1):
                label = np.where(inside, np.maximum(label, np.roll(label, shift, axis=axis)), 0)
        if np.array_equal(label, before):
            break
    _names, sizes = np.unique(label[inside], return_counts=True)
    return int((sizes >= PIECE_SHARE * sizes.sum()).sum())


def inside_exact(points: Any, surface: Any) -> Any:  # Any: numpy arrays
    """Which of ``points`` (N, 3) are inside the closed ``surface`` (T, 3, 3): an odd number of
    crossings along one skew ray. Every pair is tested, so it is for a few thousand points."""
    import numpy as np

    points = np.asarray(points, dtype="float64").reshape(-1, 3)
    out = np.zeros(len(points), dtype=bool)
    if len(points) == 0 or len(surface) == 0:
        return out
    ray = np.array([0.5376519, 0.3571283, 0.7637621])
    a = surface[:, 0]
    e1, e2 = surface[:, 1] - a, surface[:, 2] - a
    h = np.cross(ray, e2)
    det = np.einsum("ij,ij->i", e1, h)
    good = np.abs(det) > 1e-300
    a, e1, e2, h, inv = a[good], e1[good], e2[good], h[good], 1.0 / det[good]
    chunk = max(1, 4_000_000 // max(1, len(a)))
    for start in range(0, len(points), chunk):
        s = points[start : start + chunk, None, :] - a[None]
        u = np.einsum("nti,ti->nt", s, h) * inv
        q = np.cross(s, e1[None])
        v = np.einsum("nti,i->nt", q, ray) * inv
        t = np.einsum("nti,ti->nt", q, e2) * inv
        hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 0)
        out[start : start + chunk] = hit.sum(axis=1) % 2 == 1
    return out


def flow_bodies(session: Session, part: Any, regions: list[Any]) -> list[str]:  # Any: Node
    """The ids of the ``regions`` with a body, other than ``part``, whose inside ``part`` lies in.
    A body whose display mesh is not loaded is not counted."""
    from stokes.api.commands.setup_plan import bodies_of, ref_node
    from stokes.geometry.store import GeometryStore

    project = session.require_project()
    store = GeometryStore.of(session)
    if store.mesh(str(part.id)) is None:
        return []
    zone = _triangles(session, part)
    out: list[str] = []
    for region in regions:
        for body in bodies_of(ref_node(project, region, "tag", "tag")):
            node = project.find(body)
            if body == part.id or node is None or store.mesh(body) is None:
                continue
            if _flow_inside(zone, _triangles(session, node))[1]:
                out.append(str(region.id))
                break
    return out

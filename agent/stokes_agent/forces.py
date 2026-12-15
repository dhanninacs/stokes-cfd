"""The force and moment on each wall of a finished case, from its own fields (ADR-0023 addendum).

A run measures forces while it solves only when the user asked for a force monitor. This gives them
for any finished run, so Results can always say what pushes on the walls. For a wall face of area
vector ``S`` (out of the fluid) and centre ``x``:

* pressure: ``p S`` (less the operating pressure where the solver's p is absolute);
* viscous: ``mu_eff |S| (U_c - U_w)_t / d``, the tangential part of the velocity difference between
  the cell centre and the wall over their normal distance ``d``. With no slip and no divergence the
  velocity gradient at a wall is its normal derivative alone, so this is OpenFOAM's
  ``-devTau . S`` there; ``mu_eff = mu + mu_t`` with ``nut`` as the run's wall function wrote it;
* moments about the origin, ``x cross F`` face by face; a client moves them to another point by
  ``M_c = M_0 - c cross F``.

These are the sums OpenFOAM's ``forces`` function object makes: on a plane channel of 1,200 cells
both gave the same wall shear force (measured, the ADR's addendum). The sign is the force of the
fluid **on** the wall.

The cell centres are the volume-weighted ones the solver uses (pyramids over each face). Reads the
ASCII case (`foamascii`) and nothing else; numpy.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .foamascii import FoamReadError, PolyMesh, VolField, read_field, read_mesh

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

    F64 = npt.NDArray[np.float64]

#: The velocity conditions that hold no shear: the fluid slides along the wall.
SLIP_TYPES = frozenset({"slip", "fixedNormalSlip", "symmetry", "symmetryPlane"})
MAX_HEADER_BYTES = 64 * 1024


class _Faces:
    """Every face's centre and area vector, from flat arrays (a list per face is too slow)."""

    def __init__(self, mesh: PolyMesh) -> None:
        import itertools

        import numpy as np

        sizes = np.fromiter((len(f) for f in mesh.faces), dtype=np.int64, count=len(mesh.faces))
        flat = np.fromiter(itertools.chain.from_iterable(mesh.faces), dtype=np.int64)
        starts = np.concatenate([[0], np.cumsum(sizes)[:-1]])
        points = mesh.points[flat]
        middle = np.add.reduceat(points, starts, axis=0) / sizes[:, None]
        # The next point round each face; the last one's next is the first.
        following = np.arange(1, len(flat) + 1)
        following[starts + sizes - 1] = starts
        about = np.repeat(middle, sizes, axis=0)
        fan = 0.5 * np.cross(points - about, points[following] - about)
        self.areas: F64 = np.add.reduceat(fan, starts, axis=0)
        # The centre weighs each fan triangle by its area along the face's normal.
        length = np.linalg.norm(self.areas, axis=1)
        unit = self.areas / np.where(length > 0, length, 1.0)[:, None]
        weight = np.einsum("ij,ij->i", fan, np.repeat(unit, sizes, axis=0))
        centroid = (about + points + points[following]) / 3.0
        total = np.add.reduceat(weight, starts)
        moment = np.add.reduceat(centroid * weight[:, None], starts, axis=0)
        safe = np.where(total > 0, total, 1.0)[:, None]
        self.centres: F64 = np.where(total[:, None] > 0, moment / safe, middle)


def cell_centres(mesh: PolyMesh, faces: _Faces, cells: Any) -> F64:  # Any: array of cell ids
    """The volume-weighted centres of ``cells``, from the pyramids over their faces."""
    import numpy as np

    count = mesh.cells
    wanted = np.zeros(count, dtype=bool)
    wanted[cells] = True
    inner = len(mesh.neighbour)
    own = np.flatnonzero(wanted[mesh.owner])
    other = np.flatnonzero(wanted[mesh.neighbour]) if inner else np.zeros(0, dtype=np.int64)
    cell = np.concatenate([mesh.owner[own], mesh.neighbour[other]])
    face = np.concatenate([own, other])
    sign = np.concatenate([np.ones(len(own)), -np.ones(len(other))])
    share = np.maximum(np.bincount(cell, minlength=count), 1)
    centre = faces.centres[face]
    guess = (
        np.stack([np.bincount(cell, centre[:, i], minlength=count) for i in range(3)], axis=1)
        / share[:, None]
    )
    height = centre - guess[cell]
    volume = sign * np.einsum("ij,ij->i", faces.areas[face], height)
    middle = 0.75 * centre + 0.25 * guess[cell]
    total = np.bincount(cell, volume, minlength=count)
    summed = np.stack(
        [np.bincount(cell, middle[:, i] * volume, minlength=count) for i in range(3)], axis=1
    )
    safe = np.where(np.abs(total) > 0, total, 1.0)[:, None]
    found: F64 = np.where(total[:, None] > 0, summed / safe, guess)[cells]
    return found


def is_kinematic(case: Path, time: str) -> bool:
    """Whether the case's p is p/rho (m²/s²), from the dimensions it was written with."""
    try:
        with (case / time / "p").open("rb") as handle:
            head = handle.read(MAX_HEADER_BYTES).decode("utf-8", errors="replace")
    except OSError as exc:
        raise FoamReadError("the case has no pressure field to take forces from") from exc
    found = re.search(r"\bdimensions\s+\[\s*([-\d.]+)", head)
    if found is None:
        raise FoamReadError("the pressure field does not state its dimensions")
    return float(found.group(1)) == 0.0


def _optional(case: Path, time: str, name: str, mesh: PolyMesh) -> VolField | None:
    return read_field(case, time, name, mesh) if (case / time / name).is_file() else None


def wall_forces(
    case: Path,
    time: str,
    *,
    nu: float,
    density: float,
    p_ref: float = 0.0,
    region: str = "",
    walls: list[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """``{wall: {pressure, viscous, moment_pressure, moment_viscous, area}}`` in N, N m and m².

    ``nu`` is the kinematic viscosity (m²/s) and ``density`` the fluid's (kg/m³); ``p_ref`` (Pa) is
    taken off an absolute pressure. ``walls`` defaults to every patch of type ``wall``.
    """
    import numpy as np

    at = f"{time}/{region}" if region else time
    mesh = read_mesh(case, region)
    kinematic = is_kinematic(case, at)
    pressure = read_field(case, at, "p", mesh)
    velocity = read_field(case, at, "U", mesh)
    nut = _optional(case, at, "nut", mesh)
    faces = _Faces(mesh)
    out: dict[str, dict[str, Any]] = {}
    for name in walls if walls is not None else [p.name for p in mesh.patches if p.type == "wall"]:
        patch = mesh.patch(name)
        rows = slice(patch.start, patch.start + patch.size)
        if patch.size == 0:
            continue
        cells = mesh.owner[rows]
        area, centre = faces.areas[rows], faces.centres[rows]
        size = np.linalg.norm(area, axis=1)
        normal = area / np.where(size > 0, size, 1.0)[:, None]
        # A condition that stores no face value (zeroGradient) has its cell's.
        stored = pressure.patches.get(name)
        p = pressure.internal[cells] if stored is None else stored
        pascal = p * density if kinematic else p - p_ref
        push = area * pascal[:, None]
        drag = np.zeros_like(push)
        if velocity.types.get(name) not in SLIP_TYPES:
            wall = velocity.patches.get(name)
            if wall is None:
                if velocity.types.get(name) not in ("noSlip", ""):
                    raise FoamReadError(
                        f"U on {name} is {velocity.types.get(name)!r} with no stored value"
                    )
                wall = np.zeros((patch.size, 3))
            away = np.einsum("ij,ij->i", normal, centre - cell_centres(mesh, faces, cells))
            slide = velocity.internal[cells] - wall
            slide = slide - normal * np.einsum("ij,ij->i", slide, normal)[:, None]
            eddy = np.zeros(patch.size)
            if nut is not None:
                held = nut.patches.get(name)
                eddy = nut.internal[cells] if held is None else held
            mu = density * (nu + eddy)
            safe = np.where(away > 0, away, np.inf)  # a folded face shears nothing
            drag = slide * (mu * size / safe)[:, None]
        out[name] = {
            "pressure": push.sum(axis=0).tolist(),
            "viscous": drag.sum(axis=0).tolist(),
            "moment_pressure": np.cross(centre, push).sum(axis=0).tolist(),
            "moment_viscous": np.cross(centre, drag).sum(axis=0).tolist(),
            "area": float(size.sum()),
        }
    return out

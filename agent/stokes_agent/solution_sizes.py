"""Cell sizes for a new mesh, from a solution on an old one (ADR-0070).

The error of a finite volume solution shows as jumps: where a field differs much from one cell to
the next, the cells are too large for it. The cells are put in order of their largest jump, and
those that hold a given share of all of it are asked for at half their size (bulk marking, as in
Doerfler, SIAM J. Numer. Anal. 33, 1996). Every other cell already finer than the base size keeps
its size, so a mesh refined once is not lost when it is refined again. With ``coarsen``, one whose
jump is so small that it would stay well below the marked ones at twice the size may grow back to
it, towards the base size; the mesher's own sizes at walls stay as they are.

The names of `stokes_agent.criteria` (``wakes``, ``shocks``, ``heat``, ``free_surface``) follow what
one is after in place of a field.

The field ``eddies`` is none the solver writes: it asks for cells a fifth of the large eddies' size,
which is what a large-eddy simulation wants (`stokes_agent.eddies`), from the k and the epsilon or
omega of a steady run. ``share`` then says nothing, for every cell too large for that is asked to
shrink.

The answer is one point for a cell with the size wanted there, the list StokesMesh reads
(``sizesFrom``). Reads a finished job's folder and writes this job's. numpy, imported where used.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .criteria import CRITERIA, criterion
from .foamascii import FoamReadError, read_field, read_mesh

SIZES_FILE = "constant/geometry/sizes.txt"
#: The most sizes written; above it only the cells asked to shrink are listed, largest jump first.
MAX_SIZES = 1_000_000
#: As every size given to the mesher, a hair above it (`stokes.mesh.drivers.refine_entries`).
NUDGE = 1.001
#: The name that asks for cells fit for an LES in place of a field.
EDDIES = "eddies"
#: A cell may grow when its jump is below this much of the smallest one marked: twice the size makes
#: the jump about twice as large, so it stays at half of what would have it shrink again.
CALM = 0.25


def cell_measures(mesh: Any) -> tuple[Any, Any]:  # Any: a PolyMesh, numpy arrays
    """Each cell's middle, and its size: the side of a square like its largest face. A flat layer
    cell counts by its width, because layers are the mesher's own and not to be refined away."""
    import numpy as np

    cells = mesh.cells
    size = np.zeros(cells)
    middle, count = np.zeros((cells, 3)), np.zeros(cells)
    for face, points in enumerate(mesh.faces):
        corners = mesh.points[points]
        centre = corners.mean(axis=0)
        spokes = corners - centre
        area = 0.5 * float(np.linalg.norm(np.cross(spokes, np.roll(spokes, -1, axis=0)).sum(0)))
        side = area**0.5
        inner = face < len(mesh.neighbour)
        for cell in (mesh.owner[face], mesh.neighbour[face]) if inner else (mesh.owner[face],):
            size[cell] = max(size[cell], side)
            middle[cell] += centre
            count[cell] += 1
    return middle / np.maximum(count, 1.0)[:, None], size


def jumps(mesh: Any, values: Any) -> Any:
    """The largest difference between each cell and a neighbour."""
    import numpy as np

    inner = len(mesh.neighbour)
    values = np.asarray(values, dtype=np.float64).reshape(mesh.cells, -1)
    between = np.linalg.norm(values[mesh.owner[:inner]] - values[mesh.neighbour], axis=1)
    out = np.zeros(mesh.cells)
    np.maximum.at(out, mesh.owner[:inner], between)
    np.maximum.at(out, mesh.neighbour, between)
    return out


def wanted_sizes(
    size: Any, jump: Any, share: float, smallest: float, base: float, *, coarsen: bool = False
) -> Any:
    """The size asked of every cell; 0 for a cell nothing is asked of."""
    import numpy as np

    order = np.argsort(-jump, kind="stable")
    held = np.cumsum(jump[order])
    total = float(held[-1]) if len(held) else 0.0
    marked = np.zeros(len(size), dtype=bool)
    if total > 0.0:
        marked[order[: int(np.searchsorted(held, share * total)) + 1]] = True
        marked &= jump > 0.0
    out = np.where(size < 0.75 * base, size, 0.0)
    if coarsen and marked.any():
        calm = ~marked & (jump < CALM * float(jump[marked].min()))
        out = np.where(calm, np.where(2.0 * size < 0.75 * base, 2.0 * out, 0.0), out)
    # A cell comes out up to twice as small as asked and never larger, so an old size is asked for
    # with room above it, and half of it likewise
    out = np.where(marked, 0.5 * size, out)
    return np.where(out > 0.0, np.maximum(1.2 * out, smallest), 0.0)


def eddy_sizes(source: Path, time: str, mesh: Any) -> Any:
    """A fifth of the size of the large eddies in each cell."""
    from .eddies import ENOUGH_CELLS, length_scale, resolves_eddies

    if resolves_eddies(source):
        raise FoamReadError(
            "that run is an LES; follow a steady run with a k-epsilon or k-omega model"
        )
    found: dict[str, Any] = {}
    for name in ("k", "epsilon", "omega"):
        if (source / time / name).is_file():
            found[name] = read_field(source, time, name, mesh).internal
    eddy = length_scale(found.get("k"), found.get("epsilon"), found.get("omega"))
    if eddy is None:
        raise FoamReadError("that run has no k with epsilon or omega to tell the eddies' size from")
    return eddy / ENOUGH_CELLS


def _for_eddies(size: Any, eddy: Any, smallest: float, base: float) -> Any:
    import numpy as np

    kept = np.where(size < 0.75 * base, 1.2 * size, 0.0)
    large = (eddy > 0.0) & (eddy < size)
    out = np.where(large, eddy, kept)
    return np.where(out > 0.0, np.maximum(out, smallest), 0.0)


def write_sizes(
    case: Path,
    source: Path,
    time: str,
    field: str,
    share: float,
    smallest: float,
    base: float,
    *,
    coarsen: bool = False,
) -> str:
    """Write the sizes for ``case`` from the finished job in ``source``; what was done, in words."""
    import numpy as np

    mesh = read_mesh(source)
    if mesh.cells == 0:
        raise FoamReadError("that run's mesh has no cells")
    middle, size = cell_measures(mesh)
    if field == EDDIES:
        eddy = eddy_sizes(source, time, mesh)
        if not np.isfinite(eddy).all():
            raise FoamReadError("that run holds values that are not numbers; it diverged")
        jump = size / np.maximum(eddy, 1e-300)
        wanted = _for_eddies(size, eddy, smallest, base)
    else:
        named = field in CRITERIA
        values = (
            criterion(source, time, field, mesh)
            if named
            else read_field(source, time, field, mesh).internal
        )
        if not np.isfinite(values).all():
            raise FoamReadError(
                f"{field} of that run holds values that are not numbers; it diverged"
            )
        jump = jumps(mesh, values)
        wanted = wanted_sizes(size, jump, share, smallest, base, coarsen=coarsen)
    shrink = (wanted > 0.0) & (wanted < 0.8 * size)
    keep = np.flatnonzero(wanted > 0.0)
    if len(keep) > MAX_SIZES:
        keep = np.flatnonzero(shrink)
        keep = keep[np.argsort(-jump[keep], kind="stable")][:MAX_SIZES]
    rows = np.column_stack([middle[keep], NUDGE * wanted[keep]])
    lines = [f"({x:.9g} {y:.9g} {z:.9g} {s:.6g})" for x, y, z, s in rows.tolist()]
    target = case / SIZES_FILE
    if target.is_file():  # sizes along edges, staged with the case
        lines += [line for line in target.read_text(encoding="ascii").splitlines() if " " in line]
    target.parent.mkdir(parents=True, exist_ok=True)
    text = f"{len(lines)}\n(\n" + "\n".join(lines) + "\n)\n"
    target.write_text(text, encoding="ascii")
    if field == EDDIES:
        return (
            f"{int(shrink.sum())} of {mesh.cells} cells are larger than a fifth of the eddies "
            f"there and are asked to shrink; {len(keep)} sizes written"
        )
    fine = size < 0.75 * base
    may = int((fine & ((wanted == 0.0) | (wanted > 1.9 * size))).sum())
    grown = f"; {may} cells may grow" if coarsen else ""
    return (
        f"{int(shrink.sum())} of {mesh.cells} cells hold {100 * share:.0f} % of the jumps in "
        f"{field} and are asked for at half their size; {len(keep)} sizes written{grown}"
    )

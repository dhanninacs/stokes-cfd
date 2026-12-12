"""The lattice's size and placement (ADR-0047 decision 6).

One setting, the fidelity (1 to 5, as Discovery's slider), sets the number of cells across the
smallest side of the fluid's bounding box. The cells are cubes; the grid is the box plus
``PADDING`` cells on every side, so every fluid cell has a solid neighbour layer around it and no
step ever reads past the grid. A cap on the cell count (the adapter's buffer limit: the
populations are one buffer) coarsens the grid rather than refusing it, and the grid says it did.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from stokes.fast.errors import FastInvalid

#: Cells across the fluid box's smallest side, per fidelity.
CELLS_ACROSS = {1: 24, 2: 32, 3: 48, 4: 64, 5: 96}
#: Cells across the smaller side of a 2D case's plane, per fidelity: eight times the 3D figure, so
#: fidelity 5 is a plane of about a million cells on a 2:1 box, which steps as fast as a 3D grid
#: of 100 cubed.
CELLS_ACROSS_2D = {1: 192, 2: 256, 3: 384, 4: 512, 5: 768}
FIDELITY_DEFAULT = 2
PADDING = 2
#: The most cells any grid holds. What caps a grid in practice is the adapter's largest buffer
#: binding, which the populations' one buffer must fit (``cell_limit``): 28 million cells in f32
#: and 56 million in 16 bits at the usual 2 GiB.
MAX_CELLS = 64_000_000


def bytes_per_cell(storage: str = "f32") -> int:
    """Bytes a lattice cell needs on the device: nineteen populations (4 bytes each, 2 in 16-bit
    storage), a flag, the velocity with the density, the stress's mean, and two temperatures:
    108, or 70. (Two population buffers made it 184.)"""
    return 19 * (2 if storage == "f16" else 4) + (1 + 4 + 1 + 2) * 4


def cell_limit(max_binding: int, storage: str = "f32") -> int:
    """The cells a grid may hold on an adapter whose largest buffer binding is ``max_binding``
    bytes: the populations are the largest buffer."""
    return min(MAX_CELLS, max_binding // (19 * (2 if storage == "f16" else 4)))


@dataclass(frozen=True)
class Grid:
    """A box of cubic cells; positions in metres."""

    nx: int
    ny: int
    nz: int
    origin: tuple[float, float, float]
    """The low corner of cell (0, 0, 0), m."""
    dx: float
    """The cell size, m."""
    fidelity: int
    coarsened: bool = False
    """True when the cell cap made the cells larger than the fidelity asked for."""
    flat: int = -1
    """The axis across a 2D case's plane (ADR-0031 ``planar``), which has one cell and wraps onto
    itself; -1 in 3D."""
    depth: float = 0.0
    """A 2D case's thickness across its plane, m: how deep the one cell's faces are when a flow
    is turned into m3/s. 0 in 3D."""

    @property
    def cells(self) -> int:
        return self.nx * self.ny * self.nz

    def centre(self, i: int, j: int, k: int) -> tuple[float, float, float]:
        """The centre of cell (i, j, k), m."""
        return (
            self.origin[0] + (i + 0.5) * self.dx,
            self.origin[1] + (j + 0.5) * self.dx,
            self.origin[2] + (k + 0.5) * self.dx,
        )

    def to_json(self) -> dict[str, object]:
        return {
            "nx": self.nx,
            "ny": self.ny,
            "nz": self.nz,
            "cells": self.cells,
            "origin": list(self.origin),
            "dx": self.dx,
            "fidelity": self.fidelity,
            "coarsened": self.coarsened,
            "flat": self.flat,
        }


def grid_for(
    low: tuple[float, float, float],
    high: tuple[float, float, float],
    fidelity: int = FIDELITY_DEFAULT,
    max_cells: int = MAX_CELLS,
    flat: int = -1,
) -> Grid:
    """The grid over the box ``low``..``high`` (m) at ``fidelity``.

    **A 2D case** (``flat`` the axis across its plane, ADR-0031 ``planar``) has one cell across
    the plane, centred on the slab's mid-plane, and no padding there: the lattice wraps onto
    itself along ``flat`` (``stokes.fast.wgsl.strides``), which is a periodic depth of one cell
    and makes the flow exactly 2D. The fidelity then counts the cells across the plane's smaller
    side from ``CELLS_ACROSS_2D``: a plane of cells costs what a 3D grid's one layer does.
    """
    if fidelity not in CELLS_ACROSS:
        raise FastInvalid(
            f"the fidelity is 1 to 5; got {fidelity}",
            details={"fidelity": fidelity, "allowed": sorted(CELLS_ACROSS)},
        )
    sides = [high[a] - low[a] for a in range(3)]
    if not all(math.isfinite(s) and s > 0.0 for s in sides):
        raise FastInvalid("the fluid has no finite, non-empty box", details={"box": [low, high]})
    limit = min(max_cells, MAX_CELLS)
    if flat >= 0:
        in_plane = [sides[a] for a in range(3) if a != flat]
        dx = min(in_plane) / CELLS_ACROSS_2D[fidelity]
    else:
        dx = min(sides) / CELLS_ACROSS[fidelity]
    coarsened = False
    while _count(sides, dx, flat) > limit:
        dx *= 1.05
        coarsened = True
    counts = [1 if a == flat else math.ceil(sides[a] / dx) + 2 * PADDING for a in range(3)]
    # Centre the box in the grid, so the padding is the same on both sides of every axis (and the
    # one cell of a 2D case's depth sits on the slab's mid-plane).
    origin = tuple(low[a] - 0.5 * (counts[a] * dx - sides[a]) for a in range(3))
    depth = sides[flat] if flat >= 0 else 0.0
    return Grid(counts[0], counts[1], counts[2], origin, dx, fidelity, coarsened, flat, depth)  # type: ignore[arg-type]  # three floats


def _count(sides: list[float], dx: float, flat: int = -1) -> int:
    return math.prod(
        1 if a == flat else math.ceil(s / dx) + 2 * PADDING for a, s in enumerate(sides)
    )

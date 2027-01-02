"""CGNS files written node by node with h5py from the published layout, for the reader's tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import h5py
import numpy as np

_TYPES = {"i4": b"I4", "i8": b"I8", "f4": b"R4", "f8": b"R8", "i1": b"C1"}
#: The faces of a cell of eight corners, normals outwards, by the side of the box they are on.
SIDES = {
    "x0": [0, 4, 7, 3],
    "x1": [1, 2, 6, 5],
    "y0": [0, 1, 5, 4],
    "y1": [3, 7, 6, 2],
    "z0": [0, 3, 2, 1],
    "z1": [4, 5, 6, 7],
}


def node(parent: Any, name: str, label: str, value: Any = None, **kept: Any) -> Any:  # Any: h5py
    """One node. Text becomes characters; ``kept`` goes to the dataset."""
    made = parent.create_group(name)
    if isinstance(value, str):
        value = np.frombuffer(value.encode(), dtype=np.int8)
    held = None if value is None else np.asarray(value)
    kind = b"MT" if held is None else _TYPES[held.dtype.str[1:]]
    for key, word, size in (("name", name.encode(), 33), ("label", label.encode(), 33),
                            ("type", kind, 3)):  # fmt: skip
        made.attrs.create(key, np.bytes_(word), dtype=f"S{size}")
    if held is not None:
        made.create_dataset(" data", data=held, **kept)
    return made


def base(file: h5py.File, dims: tuple[int, int] = (3, 3)) -> Any:
    node(file, "CGNSLibraryVersion", "CGNSLibraryVersion_t", np.array([4.0], "f4"))
    return node(file, "Base", "CGNSBase_t", np.array(dims, "i4"))


def coordinates(zone: Any, points: np.ndarray, shape: tuple[int, ...] | None = None) -> Any:
    grid = node(zone, "GridCoordinates", "GridCoordinates_t")
    for axis, column in zip("XYZ", points.T, strict=True):
        node(grid, f"Coordinate{axis}", "DataArray_t", column.reshape(shape or -1))
    return grid


def elements(
    zone: Any, name: str, kind: int, first: int, rows: Any, offsets: Any = None, last: int = 0
) -> Any:
    flat = np.asarray(rows, "i4").ravel()
    count = last - first + 1 if last else len(rows)
    made = node(zone, name, "Elements_t", np.array([kind, 0], "i4"))
    node(made, "ElementRange", "IndexRange_t", np.array([first, first + count - 1], "i4"))
    node(made, "ElementConnectivity", "DataArray_t", flat)
    if offsets is not None:
        node(made, "ElementStartOffset", "DataArray_t", np.asarray(offsets, "i4"))
    return made


def condition(
    zone: Any, name: str, kind: str, key: str, rows: Any, place: str = "", family: str = ""
) -> Any:
    """A boundary condition; ``key`` is how it names its faces or points."""
    held = zone.get("ZoneBC") or node(zone, "ZoneBC", "ZoneBC_t")
    made = node(held, name, "BC_t", kind)
    label = "IndexRange_t" if key.endswith("Range") else "IndexArray_t"
    node(made, key, label, np.asarray(rows, "i4"))
    if place:
        node(made, "GridLocation", "GridLocation_t", place)
    if family:
        node(made, "FamilyName", "FamilyName_t", family)
    return made


class Box:
    """A box of cubes: its points, cells and outside faces, one-based as the file has them."""

    def __init__(
        self, cells: tuple[int, int, int], size: tuple[float, float, float], x0: float = 0
    ):
        n = np.array(cells)
        k, j, i = np.meshgrid(*(np.arange(m + 1) for m in n[::-1]), indexing="ij")
        at = np.stack([i.ravel(), j.ravel(), k.ravel()], axis=1)
        self.n = n
        self.points = at * (np.array(size) / n) + (x0, 0.0, 0.0)
        k, j, i = (a.ravel() for a in np.meshgrid(*(np.arange(m) for m in n[::-1]), indexing="ij"))
        self.at = np.stack([i, j, k], axis=1)
        ring = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        corners = ring + [(a, b, 1) for a, b, _ in ring]
        self.cells = np.stack([self._number(self.at + np.array(c)) for c in corners], axis=1)

    def _number(self, at: np.ndarray) -> np.ndarray:
        return 1 + at[:, 0] + (self.n[0] + 1) * (at[:, 1] + (self.n[1] + 1) * at[:, 2])

    def side(self, name: str) -> np.ndarray:
        axis = "xyz".index(name[0])
        on = self.at[:, axis] == (0 if name[1] == "0" else self.n[axis] - 1)
        return self.cells[on][:, SIDES[name]]

    def walls(self) -> np.ndarray:
        return np.concatenate([self.side(s) for s in ("y0", "y1", "z0", "z1")])

    def sizes(self) -> np.ndarray:
        return np.array([[len(self.points)], [len(self.cells)], [0]], "i4")

    def faces(self) -> tuple[np.ndarray, np.ndarray]:
        """Every face once, and the (one-based) cells its normal leaves and enters."""
        rows = np.concatenate([self.cells[:, s] for s in SIDES.values()])
        cell = np.tile(np.arange(1, len(self.cells) + 1), 6)
        _, first, back = np.unique(
            np.sort(rows, axis=1), axis=0, return_index=True, return_inverse=True
        )
        enters = np.zeros(len(first), int)
        other = np.ones(len(rows), bool)
        other[first] = False
        enters[back.ravel()[other]] = cell[other]
        return rows[first], np.stack([cell[first], enters])


def zone(parent: Any, name: str, box: Box) -> Any:
    made = node(parent, name, "Zone_t", box.sizes())
    node(made, "ZoneType", "ZoneType_t", "Unstructured")
    coordinates(made, box.points)
    return made


def write_block(
    path: Path, cells: tuple[int, int, int], size: tuple[float, float, float], name: str = "water"
) -> None:
    """``inlet`` at x = 0, ``outlet`` at the other end, ``walls`` round it, as plain elements."""
    box = Box(cells, size)
    with h5py.File(path, "w") as file:
        made = zone(base(file), name, box)
        elements(made, "cells", 17, 1, box.cells)
        at = len(box.cells) + 1
        for side, rows, kind in (
            ("inlet", box.side("x0"), "BCInflow"),
            ("outlet", box.side("x1"), "BCOutflow"),
            ("walls", box.walls(), "BCWall"),
        ):
            elements(made, f"{side}_faces", 7, at, rows)
            span = [[at], [at + len(rows) - 1]]
            condition(made, side, kind, "PointRange", span, "FaceCenter")
            at += len(rows)

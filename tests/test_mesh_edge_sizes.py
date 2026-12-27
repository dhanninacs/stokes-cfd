"""Edges read off a display mesh, and the sizes put along them (ADR-0070)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from stokes.mesh.edge_sizes import MAX_POINTS, edge_lines, sizes_along, sizes_text
from stokes.mesh.errors import MeshInvalid


def _cube(n: int = 4) -> tuple[Any, Any, Any]:
    """A unit cube, each face its own n x n grid, and the face of every triangle."""
    points, triangles, faces = [], [], []
    ticks = np.linspace(0.0, 1.0, n + 1)
    for face in range(6):
        axis, at = face // 2, float(face % 2)
        u, v = (i for i in range(3) if i != axis)
        start = len(points)
        for a in ticks:
            for b in ticks:
                p = [0.0, 0.0, 0.0]
                p[axis], p[u], p[v] = at, a, b
                points.append(p)
        for i in range(n):
            for j in range(n):
                k = start + i * (n + 1) + j
                triangles += [(k, k + 1, k + n + 2), (k, k + n + 2, k + n + 1)]
                faces += [face, face]
    return np.array(points), np.array(triangles), np.array(faces)


def _length(line: Any) -> float:
    return float(np.linalg.norm(np.diff(line, axis=0), axis=1).sum())


def test_the_rim_of_a_face_is_its_four_edges() -> None:
    points, triangles, faces = _cube()
    lines = edge_lines(points, triangles, faces == 0, None)
    assert len(lines) == 4
    assert [_length(line) for line in lines] == pytest.approx([1.0] * 4)
    assert all(line[:, 0].max() == 0.0 for line in lines), "on the face x = 0"
    # Shared with one neighbour only: one edge
    (one,) = edge_lines(points, triangles, faces == 0, faces == 2)
    assert np.ptp(one[:, 2]) == 1.0 and one[:, :2].max() == 0.0
    # Opposite faces share none
    assert edge_lines(points, triangles, faces == 0, faces == 1) == []


def test_sizes_grow_from_the_ends_of_an_edge() -> None:
    line = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    rows = sizes_along(line, 0.1, 0.02, 0.0)
    assert rows[0].tolist() == [0.0, 0.0, 0.0, 0.02] and rows[-1, 3] == pytest.approx(0.02)
    middle = rows[np.abs(rows[:, 0] - 0.5) < 0.2]
    assert middle[:, 3] == pytest.approx(0.1)
    # No cell of the size wanted can lie between two points and miss both
    assert (np.diff(rows[:, 0]) <= 0.5 * np.maximum(rows[:-1, 3], rows[1:, 3]) + 1e-12).all()
    assert (np.diff(rows[: len(rows) // 2, 3]) >= 0.0).all()
    even = sizes_along(line, 0.1, 0.0, 0.0)
    assert set(even[:, 3]) == {0.1}
    wide = sizes_along(line, 0.1, 0.0, 0.2)
    assert np.linalg.norm(wide[:, 1:3], axis=1).max() == pytest.approx(0.2)


def test_the_file_is_a_count_and_a_list_and_is_not_allowed_to_explode() -> None:
    text = sizes_text([np.array([[0.0, 0.5, -1e-3, 2e-4]])])
    assert text == "1\n(\n(0 0.5 -0.001 0.0002002)\n)\n"
    line = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0]])
    with pytest.raises(MeshInvalid, match="too many cells"):
        sizes_text([np.zeros((MAX_POINTS + 1, 4))])
    with pytest.raises(MeshInvalid, match="too many cells"):
        sizes_along(line, 0.001, 0.0, 0.5)

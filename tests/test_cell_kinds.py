"""What the cells of a mesh are (`stokes_agent.cell_kinds`), on a box worked out by hand: 2 x 2
columns with three flat layers on the wall at z = 0 and two cubes above them."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from stokes_agent import cell_kinds, meshcut

HEIGHTS = (0.0, 0.1, 0.22, 0.364, 1.364, 2.364)


def _write(case: Path, heights: tuple[float, ...] = HEIGHTS, n: int = 2) -> None:
    """The box as OpenFOAM has it: faces inside first, then the wall below, then the rest."""
    up = len(heights) - 1

    def point(i: int, j: int, k: int) -> int:
        return (k * (n + 1) + j) * (n + 1) + i

    def cell(i: int, j: int, k: int) -> int | None:
        inside = 0 <= i < n and 0 <= j < n and 0 <= k < up
        return (k * n + j) * n + i if inside else None

    inner, wall, rest = [], [], []
    for k in range(up + 1):
        for j in range(n + 1):
            for i in range(n + 1):
                around = {
                    (1, 0, 0): [(0, 0, 0), (0, 1, 0), (0, 1, 1), (0, 0, 1)],
                    (0, 1, 0): [(0, 0, 0), (0, 0, 1), (1, 0, 1), (1, 0, 0)],
                    (0, 0, 1): [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)],
                }
                for (a, b, c), corners in around.items():
                    if any(p[0] + i > n or p[1] + j > n or p[2] + k > up for p in corners):
                        continue
                    face = [point(i + x, j + y, k + z) for x, y, z in corners]
                    low, high = cell(i - a, j - b, k - c), cell(i, j, k)
                    if low is not None and high is not None:
                        inner.append((low, high, face))
                    elif low is not None:
                        rest.append((low, -1, face))
                    elif high is not None:
                        side = wall if c and k == 0 else rest
                        side.append((high, -1, face[::-1]))
    faces = [*sorted(inner), *wall, *rest]
    folder = case / "constant" / "polyMesh"
    folder.mkdir(parents=True)

    def put(name: str, kind: str, rows: list[str]) -> None:
        head = f"FoamFile\n{{\n format ascii;\n class {kind};\n object {name};\n}}\n"
        body = f"{len(rows)}\n(\n" + "\n".join(rows) + "\n)\n"
        (folder / name).write_text(head + body, encoding="ascii")

    points = [f"({i} {j} {z})" for z in heights for j in range(n + 1) for i in range(n + 1)]
    put("points", "vectorField", points)
    put("faces", "faceList", [f"4({' '.join(map(str, f))})" for _, _, f in faces])
    put("owner", "labelList", [str(o) for o, _, _ in faces])
    put("neighbour", "labelList", [str(m) for _, m, _ in faces if m >= 0])
    at = len(inner)
    put(
        "boundary",
        "polyBoundaryMesh",
        [
            f"floor {{ type wall; nFaces {len(wall)}; startFace {at}; }}",
            f"rest {{ type patch; nFaces {len(rest)}; startFace {at + len(wall)}; }}",
        ],
    )


def test_flat_cells_on_a_wall_are_layers_and_cubes_above_are_not(tmp_path: Path) -> None:
    _write(tmp_path)
    found = cell_kinds.read_kinds(tmp_path)
    assert found.layer.tolist() == [k for k in (1, 2, 3, 0, 0) for _ in range(4)]
    assert set(found.shape.tolist()) == {cell_kinds.SHAPES.index("hexahedron")}
    assert found.size == pytest.approx(np.ones(20))
    assert found.counts() == {"layer": 12, "hexahedron": 8}


def test_a_cell_much_thinner_or_higher_than_the_one_below_ends_the_stack(tmp_path: Path) -> None:
    _write(tmp_path, (0.0, 0.4, 0.5, 1.5))
    assert cell_kinds.read_kinds(tmp_path).layer.reshape(3, 4)[:, 0].tolist() == [1, 0, 0]
    _write(tmp_path / "high", (0.0, 0.1, 0.2, 0.8))
    high = cell_kinds.read_kinds(tmp_path / "high").layer.reshape(3, 4)
    assert high[:, 0].tolist() == [1, 2, 0]


def test_a_mesh_without_a_wall_has_no_layers(tmp_path: Path) -> None:
    _write(tmp_path)
    boundary = tmp_path / "constant" / "polyMesh" / "boundary"
    boundary.write_text(boundary.read_text("ascii").replace("type wall", "type patch"), "ascii")
    assert not cell_kinds.read_kinds(tmp_path).layer.any()


def test_the_kinds_come_with_the_cut(tmp_path: Path) -> None:
    pytest.importorskip("vtkmodules")
    _write(tmp_path)
    (tmp_path / "system").mkdir()
    (tmp_path / "system" / "controlDict").write_text("FoamFile { format ascii; }\n", "ascii")
    plain = meshcut.cut_mesh(tmp_path, [0.5, 0.0, 0.0], [1.0, 0.0, 0.0])
    assert "layers" not in plain
    for _ in range(2):  # the second time from what is held
        cut = meshcut.cut_mesh(tmp_path, [0.5, 0.0, 0.0], [1.0, 0.0, 0.0], by_type=True)
        assert cut["positions"] == plain["positions"] and cut["counts"]["layer"] == 12
        layers, shapes = (np.frombuffer(cut[k], dtype="uint8") for k in ("layers", "shapes"))
        triangles = np.frombuffer(cut["triangles"], dtype="<u4").reshape(-1, 3)
        points = np.frombuffer(cut["positions"], dtype="<f4").reshape(-1, 3)
        middle = points[triangles].mean(axis=1)[:, 2]
        assert (np.searchsorted(HEIGHTS, middle) == np.where(layers, layers, 9)).sum() == 12
        assert (layers[middle > HEIGHTS[3]] == 0).all() and (shapes == 4).all()
        assert np.frombuffer(cut["sizes"], dtype="<f4") == pytest.approx(np.ones(len(triangles)))

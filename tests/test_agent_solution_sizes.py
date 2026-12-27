"""Cell sizes from a solution (ADR-0070), on a row of cells small enough to work out by hand."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from stokes_agent.foamascii import FoamReadError
from stokes_agent.solution_sizes import SIZES_FILE, wanted_sizes, write_sizes


def _row(case: Path, values: list[float]) -> None:
    """Cells of 1 x 1 x 1 m in a row along x, and a scalar on them, as OpenFOAM writes both."""
    n = len(values)
    points = [(x, y, z) for x in range(n + 1) for y, z in ((0, 0), (1, 0), (1, 1), (0, 1))]
    inner = [[4 * i + k for k in range(4)] for i in range(1, n)]
    owner, outer = list(range(n - 1)), []
    for i in range(n):
        a, b = 4 * i, 4 * i + 4
        sides = [[a + k, b + k, b + (k + 1) % 4, a + (k + 1) % 4] for k in range(4)]
        ends = ([[0, 3, 2, 1]] if i == 0 else []) + (
            [[b, b + 1, b + 2, b + 3]] if i == n - 1 else []
        )
        outer += [(f, i) for f in sides + ends]
    faces = inner + [f for f, _ in outer]
    owner += [i for _, i in outer]
    folder = case / "constant" / "polyMesh"
    folder.mkdir(parents=True)

    def put(path: Path, rows: list[str]) -> None:
        path.write_text(f"{len(rows)}\n(\n" + "\n".join(rows) + "\n)\n", encoding="ascii")

    put(folder / "points", [f"({x} {y} {z})" for x, y, z in points])
    put(folder / "faces", [f"4({' '.join(map(str, f))})" for f in faces])
    put(folder / "owner", [str(o) for o in owner])
    put(folder / "neighbour", [str(i) for i in range(1, n)])
    (folder / "boundary").write_text(
        f"1\n(\nwalls\n{{\n type wall;\n nFaces {len(outer)};\n startFace {n - 1};\n}}\n)\n"
    )
    (case / "5").mkdir()
    numbers = "\n".join(map(str, values))
    (case / "5" / "T").write_text(
        "FoamFile { format ascii; class volScalarField; }\ndimensions [0 0 0 1 0 0 0];\n"
        f"internalField nonuniform List<scalar>\n{n}\n(\n{numbers}\n)\n;\n"
        "boundaryField\n{\n walls\n {\n  type zeroGradient;\n }\n}\n"
    )


def _sizes(case: Path) -> list[list[float]]:
    lines = (case / SIZES_FILE).read_text().splitlines()
    rows = [[float(x) for x in line.strip("()").split()] for line in lines if " " in line]
    assert int(lines[0]) == len(rows)
    return rows


def test_the_cells_beside_a_step_are_asked_for_at_half_their_size(tmp_path: Path) -> None:
    source, case = tmp_path / "old", tmp_path / "new"
    _row(source, [300.0, 300.0, 300.0, 400.0, 400.0, 400.0])
    said = write_sizes(case, source, "5", "T", 0.9, 0.1, 1.0)
    rows = _sizes(case)
    assert "2 of 6 cells" in said
    assert sorted(row[:3] for row in rows) == [[2.5, 0.5, 0.5], [3.5, 0.5, 0.5]]
    assert all(0.5 <= row[3] < 0.7 for row in rows)


def test_sizes_staged_with_the_case_are_kept(tmp_path: Path) -> None:
    source, case = tmp_path / "old", tmp_path / "new"
    _row(source, [1.0, 2.0])
    (case / SIZES_FILE).parent.mkdir(parents=True)
    (case / SIZES_FILE).write_text("1\n(\n(9 9 9 0.25)\n)\n")
    write_sizes(case, source, "5", "T", 0.5, 0.1, 1.0)
    assert [9.0, 9.0, 9.0, 0.25] in _sizes(case)


def test_an_even_field_asks_for_nothing_and_a_diverged_one_is_refused(tmp_path: Path) -> None:
    _row(tmp_path / "even", [5.0, 5.0, 5.0])
    write_sizes(tmp_path / "new", tmp_path / "even", "5", "T", 0.5, 0.1, 1.0)
    assert _sizes(tmp_path / "new") == []
    _row(tmp_path / "bad", [5.0, float("nan"), 5.0])
    with pytest.raises(FoamReadError):
        write_sizes(tmp_path / "new", tmp_path / "bad", "5", "T", 0.5, 0.1, 1.0)


def test_cells_already_fine_stay_fine() -> None:
    size = np.array([1.0, 0.5, 0.25, 0.25])
    jump = np.array([0.0, 0.0, 0.0, 9.0])
    wanted = wanted_sizes(size, jump, 0.5, 0.2, 1.0)
    # The base cell is left alone, two keep their size, and the last halves as far as it may
    assert wanted == pytest.approx([0.0, 0.6, 0.3, 0.2])

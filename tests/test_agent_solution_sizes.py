"""Cell sizes from a solution (ADR-0070), on a row of cells small enough to work out by hand."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from stokes_agent.criteria import criterion
from stokes_agent.foamascii import FoamReadError, inner_neighbours, read_mesh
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


def test_small_cells_that_are_not_needed_any_more_may_grow() -> None:
    size = np.array([1.0, 0.25, 0.5, 0.25, 0.25])
    jump = np.array([0.0, 0.1, 0.1, 3.0, 9.0])
    wanted = wanted_sizes(size, jump, 0.5, 0.1, 1.0, coarsen=True)
    # The second cell goes back to 0.5, the third to the base size; the fourth changes too much for
    # twice the size, so it stays; the last is the one marked
    assert wanted == pytest.approx([0.0, 0.6, 0.0, 0.3, 0.15])
    kept = wanted_sizes(size, jump, 0.5, 0.1, 1.0)
    assert kept == pytest.approx([0.0, 0.3, 0.6, 0.3, 0.15]), "only when asked"
    still = wanted_sizes(size, np.zeros(5), 0.5, 0.1, 1.0, coarsen=True)
    assert still == pytest.approx([0.0, 0.3, 0.6, 0.3, 0.3]), "an even field says nothing"


def _add(case: Path, name: str, dimensions: str, values: list[str], kind: str = "scalar") -> None:
    rows = "\n".join(values)
    (case / "5" / name).write_text(
        f"FoamFile {{ format ascii; }}\ndimensions [{dimensions}];\n"
        f"internalField nonuniform List<{kind}>\n{len(values)}\n(\n{rows}\n)\n;\n"
        "boundaryField\n{\n}\n"
    )


def test_what_each_criterion_compares(tmp_path: Path) -> None:
    case = tmp_path / "run"
    _row(case, [400.0, 100.0])
    mesh = read_mesh(case)
    assert list(criterion(case, "5", "heat", mesh)) == [400.0, 100.0]
    with pytest.raises(FoamReadError, match="no U"):
        criterion(case, "5", "wakes", mesh)
    _add(case, "U", "0 1 -1 0 0 0 0", ["(3 0 4)", "(0 2 0)"], "vector")
    _add(case, "p", "0 2 -2 0 0 0 0", ["1", "2"])
    # Kinematic: p + U^2 / 2
    assert list(criterion(case, "5", "wakes", mesh)) == pytest.approx([13.5, 4.0])
    with pytest.raises(FoamReadError, match="incompressible"):
        criterion(case, "5", "shocks", mesh)
    _add(case, "p", "1 -1 -2 0 0 0 0", ["100", "200"])
    with pytest.raises(FoamReadError, match="no rho"):
        criterion(case, "5", "wakes", mesh)
    _add(case, "rho", "1 -3 0 0 0 0 0", ["2", "10"])
    assert list(criterion(case, "5", "wakes", mesh)) == pytest.approx([125.0, 220.0])
    # The speed over the root of T: the Mach number but for a constant
    assert list(criterion(case, "5", "shocks", mesh)) == pytest.approx([0.25, 0.2])
    with pytest.raises(FoamReadError, match="no free surface"):
        criterion(case, "5", "free_surface", mesh)
    _add(case, "alpha.water", "0 0 0 0 0 0 0", ["1", "0"])
    assert list(criterion(case, "5", "free_surface", mesh)) == [1.0, 0.0]


def test_a_criterion_by_name_sets_the_sizes(tmp_path: Path) -> None:
    source, case = tmp_path / "old", tmp_path / "new"
    _row(source, [300.0, 300.0, 300.0, 400.0, 400.0, 400.0])
    said = write_sizes(case, source, "5", "heat", 0.9, 0.1, 1.0, coarsen=True)
    assert "2 of 6 cells" in said and "jumps in heat" in said and "0 cells may grow" in said


def test_a_cfmesh_neighbour_list_gives_the_same_sizes(tmp_path: Path) -> None:
    """The cfMesh programs write -1 for every outside face. Read as a cell, it is the last one: here
    every cell then jumped against its 400, and the first three were refined for nothing."""
    plain, padded = tmp_path / "plain", tmp_path / "padded"
    for case in (plain, padded):
        _row(case, [300.0, 300.0, 300.0, 300.0, 400.0, 400.0])
    file = padded / "constant" / "polyMesh" / "neighbour"
    inside = file.read_text().split("(\n")[1].split("\n)")[0].split("\n")
    rows = inside + ["-1"] * 26
    file.write_text(f"{len(rows)}\n(\n" + "\n".join(rows) + "\n)\n", encoding="ascii")
    assert len(read_mesh(padded).neighbour) == 5
    written = []
    for case in (plain, padded):
        new = tmp_path / f"new_{case.name}"
        write_sizes(new, case, "5", "T", 0.9, 0.1, 1.0)
        written.append(_sizes(new))
    assert written[0] == written[1] and len(written[0]) == 2
    with pytest.raises(ValueError, match="names no cell"):
        inner_neighbours(np.array([1, -1, 2]))

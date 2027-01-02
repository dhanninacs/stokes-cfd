"""Is the mesh fine enough for an LES (`results.les_check`, `stokes_agent.eddies`): the volumes, the
two fields, their sums on cells small enough to work out by hand, and the sizes that follow."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.api.session import Session
from stokes.errors import StokesError

pytest.importorskip("vtkmodules")

from stokes_agent import eddies
from stokes_agent.foamascii import FoamReadError
from stokes_agent.solution_sizes import write_sizes
from tests.test_agent_gradient import block
from tests.test_agent_solution_sizes import _row, _sizes
from tests.test_monitor_commands import duct, finished, session  # noqa: F401 - the fixtures


def field(case: Path, name: str, values: list[Any], kind: str = "scalar") -> None:
    rows = "\n".join(str(v).replace(",", "") for v in values)
    (case / "5" / name).write_text(
        f"FoamFile {{ format ascii; class vol{kind[0].upper()}{kind[1:]}Field; object {name}; }}\n"
        f"dimensions [0 0 0 0 0 0 0];\ninternalField nonuniform List<{kind}>\n{len(values)}\n"
        f"(\n{rows}\n)\n;\nboundaryField\n{{\n walls\n {{\n  type zeroGradient;\n }}\n}}\n"
    )


def model(case: Path, kind: str) -> None:
    (case / "constant" / "momentumTransport").write_text(f"simulationType {kind};\n")


def steady(case: Path, lengths: list[float]) -> None:
    """A row of 1 m cells with k = 1 and the epsilon that makes the eddies these sizes."""
    _row(case, [300.0] * len(lengths))
    kinds = {"points": "vectorField", "faces": "faceList", "boundary": "polyBoundaryMesh"}
    for file in (case / "constant" / "polyMesh").iterdir():
        kind = kinds.get(file.name, "labelList")
        head = f"FoamFile {{ format ascii; class {kind}; object {file.name}; }}\n"
        file.write_text(head + file.read_text())
    (case / "system").mkdir(exist_ok=True)
    (case / "system" / "controlDict").write_text("FoamFile { format ascii; }\n")
    model(case, "RAS")
    field(case, "k", [1.0] * len(lengths))
    field(case, "epsilon", [1.0 / one for one in lengths])


@pytest.mark.parametrize("polyhedra", [False, True])
def test_the_volumes_of_skewed_cells(polyhedra: bool) -> None:
    """The block is a unit cube under a linear map, so each cell is its determinant over 27."""
    whole = float(np.linalg.det([[1.0, 0.0, 0.1], [0.3, 1.0, 0.0], [0.0, 0.2, 1.0]]))
    found = eddies.cell_volumes(block(3, polyhedra))
    assert found == pytest.approx(np.full(27, whole / 27))


def test_omega_gives_the_same_eddies_as_epsilon() -> None:
    k, epsilon = np.array([2.0, 0.5]), np.array([3.0, 4.0])
    one = eddies.length_scale(k, epsilon, None)
    assert one == pytest.approx(k**1.5 / epsilon)
    assert eddies.length_scale(k, None, epsilon / (0.09 * k)) == pytest.approx(one)
    assert eddies.length_scale(None, epsilon, None) is None


def test_a_steady_run_says_how_much_is_fine_enough(tmp_path: Path) -> None:
    """Eddies of 10, 5, 2.5 and 1 m over cells of 1 m: half is enough. The third needs cells of
    0.5 m, which is 8 for one; the fourth would need 0.2 m and may have 0.25: 64 for one."""
    steady(tmp_path, [10.0, 5.001, 2.5, 1.0])
    found = eddies.check(tmp_path, None, 0.25)
    assert (found["kind"], found["cells"], found["time"]) == ("before", 4, 5.0)
    assert found["share"] == pytest.approx(0.5)
    assert found["mean"] == pytest.approx(18.5 / 4, rel=1e-3)
    assert found["cells_needed"] == pytest.approx(2 + 8 + 64, rel=1e-4)
    assert found["reachable"] == pytest.approx(0.75)


@pytest.mark.parametrize("own_k", [True, False])
def test_an_les_says_how_much_it_resolved(tmp_path: Path, own_k: bool) -> None:
    """Squares of 1, 2 and 3 beside other products that must not count: k_res = 3. With k_sgs = 1
    that is 0.75, and in the second cell, with none, all of it."""
    steady(tmp_path, [1.0, 1.0])
    model(tmp_path, "LES")
    field(tmp_path, "UPrime2Mean", [(1.0, 9.0, 9.0, 2.0, 9.0, 3.0)] * 2, "symmTensor")
    if own_k:
        field(tmp_path, "kMean", [1.0, 0.0])
    else:
        field(tmp_path, "nutMean", [0.094, 0.0])
    found = eddies.check(tmp_path, None, 0.25)
    assert found["kind"] == "after" and "cells_needed" not in found
    assert found["mean"] == pytest.approx((0.75 + 1.0) / 2, rel=1e-5)
    assert found["share"] == pytest.approx(0.5)


def test_what_cannot_be_checked_says_why(tmp_path: Path) -> None:
    steady(tmp_path, [1.0, 1.0])
    model(tmp_path, "LES")
    with pytest.raises(StokesError, match="turn on time averages"):
        eddies.check(tmp_path, None, 0.25)
    model(tmp_path, "RAS")
    (tmp_path / "5" / "k").unlink()
    with pytest.raises(StokesError, match="k-epsilon or k-omega"):
        eddies.check(tmp_path, None, 0.25)


def test_the_field_is_on_every_cut(tmp_path: Path) -> None:
    from stokes_agent import extract

    steady(tmp_path, [4.0, 4.0, 4.0])
    field(tmp_path, "U", [(1.0, 0.0, 0.0)] * 3, "vector")
    cut = extract.cut_slice(tmp_path, [1.5, 0.5, 0.4], [0.0, 0.0, 1.0], None)
    assert cut["fields"]["eddyCells"] == pytest.approx(4.0 + 0.0 * cut["fields"]["eddyCells"])
    assert "resolvedShare" not in cut["fields"]


def test_the_next_mesh_follows_the_eddies(tmp_path: Path) -> None:
    source, case = tmp_path / "old", tmp_path / "new"
    steady(source, [10.0, 2.5, 0.5])
    said = write_sizes(case, source, "5", "eddies", 0.5, 0.25, 1.0)
    assert said.startswith("2 of 3 cells")
    assert [round(row[3], 3) for row in _sizes(case)] == [0.5, 0.25]
    model(source, "LES")
    with pytest.raises(FoamReadError, match="steady run"):
        write_sizes(case, source, "5", "eddies", 0.5, 0.25, 1.0)


def test_the_command_says_it_in_words_and_asks_the_host_once(
    session: Session,  # noqa: F811 - the fixture
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[dict[str, Any]] = []
    sums = {"kind": "before", "time": 40.0, "cells": 52000, "enough": 5.0, "mean": 6.0}

    class Runner:
        def call(self, method: str, **params: Any) -> dict[str, Any]:
            asked.append({"method": method, **params})
            return {**sums, "share": 0.62, "cells_needed": 3.1e6, "reachable": 0.9}

    from stokes.run.hosts import HostRegistry

    monkeypatch.setattr(HostRegistry, "runner", lambda self, name: Runner())
    finished(session, id="r_0000beef", state="done")
    found = session.execute("results.les_check", run="r_0000beef", smallest="0.2 [mm]", wait=True)
    assert found["says"].startswith("In 62 % of the volume the cells are fine enough for an LES")
    assert "3.1 million cells in all, against 52,000 now" in found["says"]
    assert "0.2 mm" in found["says"] and "brings it to 90 %" in found["says"]
    assert found["next"][0]["params"]["field"] == "eddies"
    session.execute("results.les_check", run="r_0000beef", smallest="0.2 [mm]")
    assert len(asked) == 1 and asked[0]["smallest"] == pytest.approx(2e-4)
    finished(session, id="r_0000cafe", state="failed")
    with pytest.raises(StokesError, match="no solved fields"):
        session.execute("results.les_check", run="r_0000cafe")

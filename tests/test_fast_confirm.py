"""Fast mode's Confirm (ADR-0050): the steady laminar conjugate solve on the preview's cells.

The solver against the exact square-duct flow and its own heat balance, and the problem built from
hand-made cells, run on the CPU without a GPU. The end-to-end run through ``fast.start`` and
``fast.confirm`` is in ``tests/test_fast_api.py`` (it needs the preview's adapter).
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.fast.case import FastCase, Zone
from stokes.fast.confirm import (
    CPU_MAX_UNKNOWNS,
    Problem,
    build,
    choose_backend,
    compare,
    run,
    summarise,
)
from stokes.fast.errors import FastInvalid
from stokes.fast.grid import Grid
from stokes.fast.ports import Port
from stokes.fast.wgsl import VOID


def _duct_problem(n: int, thermal: bool) -> tuple[Problem, float, float, float]:
    """A square duct a wide, 20 a long, inlet at -x, outlet at +x, a heat flux on its -z wall:
    the solver's own input, with the exact fully developed pressure gradient."""
    a, length, speed, rho, mu = 0.3e-3, 6e-3, 0.2, 1000.0, 1e-3
    h = a / n
    nx = round(length / h)
    shape = (nx, n, n)
    cells = np.arange(nx * n * n).reshape(shape)
    inlet, outlet, bottom = cells[0].ravel(), cells[-1].ravel(), cells[:, :, 0].ravel()
    flux = 1e5

    def per_face(on_inlet: float, on_outlet: float, on_bottom: float) -> np.ndarray:
        return np.concatenate(
            [
                np.full(inlet.size, on_inlet),
                np.full(outlet.size, on_outlet),
                np.full(bottom.size, on_bottom),
            ]
        )

    arrays: dict[str, Any] = {  # Any: several dtypes
        "shape": np.array(shape),
        "h0": np.full(nx, h), "h1": np.full(n, h), "h2": np.full(n, h),
        "kind": np.ones(nx * n * n, np.int8), "zone": np.zeros(nx * n * n, np.int64),
        "flow_on": np.ones(nx * n * n, bool), "flat": np.array(-1), "thermal": np.array(thermal),
        "bcell": np.concatenate([inlet, outlet, bottom]),
        "bdir": per_face(1, 0, 5).astype(np.int64), "bkind": per_face(1, 2, 4).astype(np.int64),
        "bval": per_face(speed, 0.0, flux), "btemp": per_face(300.0, 0.0, 0.0),
        "rho": np.array([rho]), "mu": np.array([mu]), "cp": np.array([4180.0]),
        "kappa": np.array([0.6]), "max_iter": np.array(60), "tol": np.array(1e-6),
    }  # fmt: skip
    series = sum(math.tanh(m * math.pi / 2) / m**5 for m in range(1, 200, 2))
    exact = speed * a * a / (a**4 / (12 * mu) * (1 - 192 / math.pi**5 * series))
    problem = Problem(arrays, np.zeros(0, np.int64), 0, nx * n * n)
    return problem, exact, h, flux * length * a


def test_the_solver_gives_the_square_duct_its_pressure_gradient_and_keeps_its_heat() -> None:
    """Second order in the cell: -5.4 % at 8 cells across, -2.5 % at 12 (measured 2026-12-05);
    the heat in is the heat out to round-off."""
    problem, exact, h, heat = _duct_problem(8, thermal=True)
    arrays, meta = run(problem, "cpu")
    nx, n, _ = (int(v) for v in problem.arrays["shape"])
    p = arrays["p"].reshape(nx, n, n)
    i0, i1 = nx // 3, 2 * nx // 3
    slope = (p[i0, n // 2, n // 2] - p[i1, n // 2, n // 2]) / ((i1 - i0) * h)
    assert slope == pytest.approx(exact, rel=0.07)
    assert slope < exact  # the staircase's square corners are not the error: the cells are
    assert meta["history"][-1]["change"] < 1e-6
    assert meta["energy"]["heat_in"] == pytest.approx(heat, rel=1e-9)
    assert meta["energy"]["heat_out"] == pytest.approx(heat, rel=1e-6)
    assert np.nanmax(arrays["T"]) > 300.0


def _cube_case(side: float, speed: float) -> FastCase:
    """A cube of water with an inlet over its whole -x face and an outlet over its +x face."""

    def port(name: str, kind: str, x: float, normal: float) -> Port:
        return Port(
            name=name, kind=kind, origin=(x, -side / 2, -side / 2), normal=(normal, 0.0, 0.0),
            u=(0.0, 1.0, 0.0), v=(0.0, 0.0, 1.0), u_min=0.0, v_min=0.0, pixel=side / 8,
            mask=np.ones((8, 8), np.uint8), area=side * side,
            velocity=(speed, 0.0, 0.0) if kind == "inlet" else (0.0, 0.0, 0.0),
            temperature=300.0 if kind == "inlet" else None,
        )  # fmt: skip

    zone = Zone("water", "fluid", "", nu=1e-6, rho=1000.0, cp=4180.0, kappa=0.6, wall="heat_flux",
                wall_value=1000.0)  # fmt: skip
    return FastCase(
        field_text="", low=(-side / 2,) * 3, high=(side / 2,) * 3,  # type: ignore[arg-type]  # three floats
        ports=(port("inlet", "inlet", -side / 2, -1.0), port("outlet", "outlet", side / 2, 1.0)),
        nu=1e-6, zones=(zone,), thermal=True,
    )  # fmt: skip


def _cube_cells(side: float, n: int) -> tuple[Grid, np.ndarray]:
    """The cells a classification gives the cube: fluid inside, void padding, the end layers
    touching the ports (lattice order, x fastest)."""
    pad = 2
    count = n + 2 * pad
    dx = side / n
    grid = Grid(count, count, count, (-side / 2 - pad * dx,) * 3, dx, 1)  # type: ignore[arg-type]  # three floats
    k, j, i = np.meshgrid(*(np.arange(count),) * 3, indexing="ij")
    inside = (i >= pad) & (i < pad + n) & (j >= pad) & (j < pad + n) & (k >= pad) & (k < pad + n)
    codes = np.where(inside, 0, VOID).astype(np.uint32)
    adj = np.where(inside & (i == pad), 1, np.where(inside & (i == pad + n - 1), 2, 0))
    return grid, (codes | (adj.astype(np.uint32) << 8)).ravel()


def test_the_problem_holds_the_inlets_flow_and_the_outlets_take_it() -> None:
    side, speed = 0.01, 0.002
    case = _cube_case(side, speed)
    grid, flags = _cube_cells(side, 10)
    problem = build(case, grid, flags)
    assert problem.fluid_cells == 1000
    kinds = problem.arrays["bkind"]
    assert int((kinds == 1).sum()) == 100 and int((kinds == 2).sum()) == 100
    assert int((kinds == 4).sum()) == 4 * 100  # the side walls' heat flux
    arrays, meta = run(problem, "cpu")
    result = summarise(case, grid, problem, arrays, meta, preview=None)
    stream = result["streams"][0]
    assert stream["flow"] == pytest.approx(speed * side * side, rel=1e-9)
    assert stream["flow_out"] == pytest.approx(stream["flow"], rel=1e-9)
    assert stream["dp"] > 0.0
    assert result["converged"] and result["backend"] == "cpu"
    # 4 walls of 1 cm2 at 1000 W/m2: 0.4 W, carried out by the water.
    assert stream["heat"] == pytest.approx(0.4, rel=1e-3)
    assert result["heat_in"] == pytest.approx(0.4, rel=1e-9)
    assert result["bodies"][0]["t_max"] > stream["t_out"] > 300.0


def test_a_port_the_cells_miss_is_refused_by_name() -> None:
    side = 0.01
    case = _cube_case(side, 0.002)
    grid, flags = _cube_cells(side, 10)
    flags = flags & ~np.uint32(0xFF00)  # no cell touches a port
    with pytest.raises(FastInvalid, match="inlet"):
        build(case, grid, flags)


def test_the_cpu_refuses_a_lattice_too_large_for_it() -> None:
    assert choose_backend("cpu", 1000) == "cpu"
    with pytest.raises(FastInvalid, match="lower the fidelity"):
        choose_backend("cpu", CPU_MAX_UNKNOWNS + 1)
    with pytest.raises(FastInvalid):
        choose_backend("cuda", 10)


def test_the_comparison_is_the_previews_difference_from_confirm() -> None:
    rows = compare(
        [{"name": "water", "flow": 1.0, "dp": 110.0}], [{"name": "water", "flow": 1.0, "dp": 100.0}]
    )
    dp = next(r for r in rows if r["figure"] == "dp")
    assert dp["difference"] == pytest.approx(0.1)
    assert next(r for r in rows if r["figure"] == "flow")["difference"] == 0.0


def test_the_gpu_python_probe_refuses_what_cannot_run_the_solve(tmp_path: Path) -> None:
    """Settings > Compute stores a GPU Python only once it imports CuPy and nvmath (ADR-0050)."""
    import sys

    from stokes.fast.confirm import probe_gpu_python

    assert probe_gpu_python("python")["detail"] == "the path must be absolute"
    assert (
        probe_gpu_python(str(tmp_path / "python.exe"))["detail"] == "there is no file at that path"
    )
    other = tmp_path / "tool.exe"
    other.write_bytes(b"")
    assert probe_gpu_python(str(other))["detail"] == "it is not a python executable"
    # This test's own Python has no CuPy: refused, with the import's error as the reason.
    found = probe_gpu_python(sys.executable)
    assert found["ok"] is False and "cupy" in found["detail"].lower()


def test_auto_takes_the_gpu_only_where_one_is_set_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("STOKES_CONFIRM_GPU_PYTHON", raising=False)
    assert choose_backend("auto", 1000) == "cpu"
    with pytest.raises(FastInvalid, match="Settings > Compute"):
        choose_backend("gpu", 1000)
    python = tmp_path / "python.exe"
    python.write_bytes(b"")
    assert choose_backend("auto", 1000, str(python)) == "gpu"
    assert choose_backend("cpu", 1000, str(python)) == "cpu"
    # The environment variable wins over the stored path.
    monkeypatch.setenv("STOKES_CONFIRM_GPU_PYTHON", str(tmp_path / "missing.exe"))
    assert choose_backend("auto", 1000, str(python)) == "gpu"


def test_the_stored_gpu_python_is_refused_unless_it_works(tmp_path: Path) -> None:
    import sys

    from stokes.api import Session
    from stokes.errors import StokesError

    session = Session()
    with pytest.raises(StokesError, match=r"cupy|CuPy|No module"):
        session.execute("compute.set_confirm_python", path=sys.executable)
    assert session.execute("compute.set_confirm_python", path="")["confirm_gpu_python"] == ""
    check = session.execute("fast.check")
    assert check["confirm"]["gpu"] is False and check["confirm"]["cpu_max"] == CPU_MAX_UNKNOWNS


def _silent_solver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Problem:
    """A solver that writes nothing for a minute, as the real one does inside a long step."""
    import stokes.fast.confirm as confirm

    script = tmp_path / "silent_solver.py"
    script.write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    monkeypatch.setattr(confirm, "SOLVER", script)
    return Problem({"x": np.zeros(1)}, np.zeros(0, np.int64), 1, 1)


def test_a_stop_ends_a_silent_solve_without_waiting_for_its_next_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stop was read only when the solver wrote a line, so a stopped Confirm kept its solver
    (every core, gigabytes of LU) running through a step of minutes, into whatever came next.
    ``run`` returns only after the solver has exited, so returning in seconds is the proof."""
    import threading
    import time

    from stokes.fast.confirm import FastConfirmFailed

    problem = _silent_solver(tmp_path, monkeypatch)
    cancel = threading.Event()
    threading.Timer(1.0, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(FastConfirmFailed, match="stopped") as caught:
        run(problem, "cpu", cancel=cancel)
    assert caught.value.details == {"stopped": True}
    assert time.monotonic() - started < 20.0


def test_a_folder_still_held_does_not_hide_why_the_solve_ended(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On Windows the solver outlives its launcher by a moment and holds its folder."""
    import shutil

    import stokes.fast.confirm as confirm

    remove, tries = shutil.rmtree, []

    def held(folder: str) -> None:
        tries.append(folder)
        if len(tries) < 3:
            raise PermissionError(32, "in use")
        remove(folder)

    monkeypatch.setattr(confirm.shutil, "rmtree", held)
    with pytest.raises(ValueError, match="stopped"), confirm._scratch() as folder:
        raise ValueError("stopped")
    assert len(tries) == 3 and not Path(folder).exists()
    # Held for good, it is left and said so in the log; the reason still comes through
    monkeypatch.setattr(confirm, "_REMOVE_SECONDS", 0.0)
    tries.clear()
    with pytest.raises(ValueError, match="stopped"), confirm._scratch() as folder:
        raise ValueError("stopped")
    remove(folder)


def test_the_timeout_ends_a_silent_solve(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The time limit, like the stop, holds while the solver writes nothing."""
    import time

    import stokes.fast.confirm as confirm

    problem = _silent_solver(tmp_path, monkeypatch)
    monkeypatch.setattr(confirm, "TIMEOUT", 1.0)
    started = time.monotonic()
    with pytest.raises(confirm.FastConfirmFailed, match="longer than"):
        run(problem, "cpu")
    assert time.monotonic() - started < 20.0

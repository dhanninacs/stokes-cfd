"""Confirm a Fast preview (ADR-0050): the steady laminar conjugate solve on the lattice's own cells.

The lattice-Boltzmann preview is quick and approximate. Confirm takes the cells its last
classification marked (each cell's zone, fluid or solid, and the port it touches), the case's
ports, materials and thermal walls, and solves the steady laminar flow and the temperature on those
same cells by finite volumes to convergence (``stokes.fast.confirm_solver``, in its own process).
Its figures are the Streams table's, so they sit beside the preview's line for line.

The GPU solve needs CuPy and nvmath-python with cuDSS: the user's own install, named by
``STOKES_CONFIRM_GPU_PYTHON`` (a Python that has them), never a Stokes dependency. Without it the
CPU solves with SciPy, which is fine for small grids and slow above ``CPU_MAX_UNKNOWNS``.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import IO, Any

import numpy as np
from numpy.typing import NDArray

from stokes import workspace_root
from stokes.fast.case import FastCase
from stokes.fast.errors import FastError, FastInvalid
from stokes.fast.grid import Grid
from stokes.fast.ports import INLET, OUTLET, WALL_FLUX, WALL_TEMPERATURE
from stokes.fast.wgsl import SOLID_BIT, THERMAL_PLANE_TOLERANCE, VOID
from stokes.fast.zones import reference_temperature
from stokes.log import fields, get_logger

log = get_logger(__name__)

#: The Python with CuPy and nvmath-python (cuDSS) that runs the GPU solve; unset: the CPU.
GPU_PYTHON_ENV = "STOKES_CONFIRM_GPU_PYTHON"
#: The most unknowns (a pressure per fluid cell, a velocity per face) a solve takes. Measured on a
#: square duct (2026-12-05, RTX 4000 Ada, 20 GB): 132 k unknowns in 14 s on the GPU and 132 s on
#: the CPU; 1.08 M in 88 s on the GPU; 2.65 M filled the card's memory with the LU's fill-in and
#: had not finished after 20 minutes. The cap is what was measured to work.
CPU_MAX_UNKNOWNS = 150_000
GPU_MAX_UNKNOWNS = 1_200_000
#: Picard steps and the change (of the largest velocity) that ends them.
MAX_STEPS = 60
TOLERANCE = 1e-5
#: A port face's direction must lean this far towards the port's outward normal (cosine).
FACING = 0.5
#: Seconds a solve may take before it is stopped.
TIMEOUT = 3600.0
#: How often the solve's loop looks at the stop and the timeout while the solver is silent, and
#: how long the solver may take to exit once its output has ended (or once it is killed).
_POLL_SECONDS = 0.2
_EXIT_SECONDS = 30.0
_REMOVE_SECONDS = 10.0

SOLVER = Path(__file__).with_name("confirm_solver.py")
#: What the worker's environment keeps: the system's paths, and the profile folders CuPy keeps its
#: compiled kernels in.
_ENVIRONMENT = (
    "PATH", "SYSTEMROOT", "TEMP", "TMP", "CUDA_PATH", "HOME", "USERPROFILE", "HOMEDRIVE",
    "HOMEPATH", "LOCALAPPDATA", "APPDATA",
)  # fmt: skip
_INLET, _OUTLET, _WALL_T, _WALL_Q = 1, 2, 3, 4
_STEP = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))


class FastConfirmFailed(FastError):
    """The Confirm solve could not run or did not finish (ADR-0050)."""

    code = "fast.confirm_failed"


@dataclass
class Problem:
    """The arrays the solver reads, and what ties them back to the case."""

    arrays: dict[str, NDArray[Any]]  # Any: the solver's arrays are of several dtypes
    port_of_face: NDArray[np.int64]
    """For each boundary entry, the index of its port in ``case.ports``; -1 for a zone's wall."""
    unknowns: int
    fluid_cells: int
    notes: list[str] = field(default_factory=list)


def gpu_python(configured: str | None = None) -> str | None:
    """The Python for the GPU solve, if it exists: ``STOKES_CONFIRM_GPU_PYTHON`` when set, else the
    one stored in Settings > Compute (``preferences.compute.confirm_gpu_python``), passed in."""
    for found in (os.environ.get(GPU_PYTHON_ENV, "").strip(), (configured or "").strip()):
        if found and Path(found).is_file():
            return found
    return None


#: The modules the GPU solve imports; the probe imports them and nothing else.
_PROBE = "import cupy, nvmath; cupy.cuda.runtime.getDeviceCount(); print(cupy.__version__)"


def probe_gpu_python(path: str, timeout: float = 120.0) -> dict[str, Any]:  # Any: JSON
    """Whether ``path`` is a Python that imports CuPy and nvmath and sees a GPU: ``{ok, detail}``.

    An absolute path to a file named ``python`` or ``python.exe``, run with only the import above
    (argv list, no shell, a minimal environment, an empty working folder); its error output is the
    detail when it fails."""
    target = Path(path)
    if not target.is_absolute():
        return {"ok": False, "detail": "the path must be absolute"}
    if not target.is_file():
        return {"ok": False, "detail": "there is no file at that path"}
    if target.name.lower() not in ("python", "python.exe", "python3", "python3.exe"):
        return {"ok": False, "detail": "it is not a python executable"}
    env = {key: os.environ[key] for key in _ENVIRONMENT if key in os.environ}
    # Run as the solve runs (no `-I`: an environment may keep its packages in the user site, which
    # `-I` hides), from an empty folder so nothing is imported from the working directory.
    try:
        with tempfile.TemporaryDirectory(prefix="stokes-probe-") as folder:
            done = subprocess.run(  # noqa: S603 - argv list, the user's chosen interpreter, fixed code
                [str(target), "-c", _PROBE],
                capture_output=True, text=True, timeout=timeout, env=env, check=False, cwd=folder,
            )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "detail": f"it did not run: {exc}"}
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()
        return {"ok": False, "detail": tail[-1] if tail else f"exit {done.returncode}"}
    return {"ok": True, "detail": f"CuPy {done.stdout.strip()} with nvmath and a GPU"}


def _solver_order(values: NDArray[Any], grid: Grid) -> NDArray[Any]:  # Any: any dtype
    """The lattice's flat order (x fastest) to the solver's (z fastest)."""
    return values.reshape(grid.nz, grid.ny, grid.nx).transpose(2, 1, 0).ravel()


def build(case: FastCase, grid: Grid, flags: NDArray[np.uint32]) -> Problem:  # noqa: PLR0912, PLR0915 - one boundary walk
    """The problem on the cells ``flags`` classified (the runner's last classification)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    zones = case.all_zones
    codes = _solver_order(flags & 0xFF, grid).astype(np.int64)
    adj = _solver_order((flags >> 8) & 0xFF, grid).astype(np.int64)
    n = codes.size
    nx, ny, nz = grid.nx, grid.ny, grid.nz
    void = codes == VOID
    solid = ~void & (codes & SOLID_BIT != 0)
    fluid = ~void & ~solid
    plain = codes & 0x7F
    zone = np.where(void, -1, np.where(plain == 0, 0, plain - 1))
    if zone.max(initial=-1) >= len(zones):
        raise FastInvalid("the lattice's cells name a zone the case does not have")
    kind = np.where(void, 0, np.where(solid, 2, 1)).astype(np.int8)
    i, j, k = (
        a.ravel() for a in np.meshgrid(np.arange(nx), np.arange(ny), np.arange(nz), indexing="ij")
    )
    size, strides = (nx, ny, nz), (ny * nz, nz, 1)

    def neighbour(cells: NDArray[np.int64], d: int) -> NDArray[np.int64]:
        axis, sign = d // 2, (1 if d % 2 == 0 else -1)
        index = (i, j, k)[axis][cells] + sign
        inside = (index >= 0) & (index < size[axis])
        return np.where(inside, cells + sign * strides[axis], -1)

    directions = [d for d in range(6) if d // 2 != grid.flat]
    # The fluid joined to an opening flows; a pocket the openings never reach stays still.
    flow_ports = {p for p, port in enumerate(case.ports) if port.kind in (INLET, OUTLET)}
    rows, cols = [], []
    every = np.arange(n)
    for d in directions[::2]:
        other = neighbour(every, d)
        ok = (other >= 0) & fluid
        ok[ok] &= fluid[other[ok]] & (zone[other[ok]] == zone[ok])
        rows.append(every[ok])
        cols.append(other[ok])
    links = coo_matrix(
        (np.ones(sum(r.size for r in rows)), (np.concatenate(rows), np.concatenate(cols))),
        shape=(n, n),
    )
    _count, label = connected_components(links, directed=False)
    touching = fluid & np.isin(adj - 1, list(flow_ports))
    flow_on = fluid & np.isin(label, np.unique(label[touching]))

    h = grid.dx
    widths = [np.full(c, h) for c in size]
    if grid.flat >= 0:
        widths[grid.flat] = np.full(1, grid.depth if grid.depth > 0.0 else h)
    face_area = [
        widths[1][0] * widths[2][0],
        widths[0][0] * widths[2][0],
        widths[0][0] * widths[1][0],
    ]
    reference = reference_temperature(case)

    bcell: list[NDArray[np.int64]] = []
    bdir: list[NDArray[np.int64]] = []
    bkind: list[NDArray[np.int64]] = []
    bval: list[NDArray[np.float64]] = []
    btemp: list[NDArray[np.float64]] = []
    bport: list[NDArray[np.int64]] = []
    taken = np.zeros((6, n), bool)
    notes: list[str] = []
    if case.solve_family not in ("", "laminar"):
        notes.append(
            f"Confirm is laminar; the solve is set to {case.solve_model}: where the flow is "
            "turbulent, its figures are not that model's"
        )
    for p in sorted(flow_ports):
        port = case.ports[p]
        cells = np.flatnonzero(flow_on & (adj == p + 1))
        normal = np.asarray(port.normal, float)
        found: list[tuple[NDArray[np.int64], int]] = []
        for d in directions:
            lean = float(np.dot(_STEP[d], normal))
            if lean < FACING:
                continue
            other = neighbour(cells, d)
            open_ = other < 0
            open_[~open_] = ~(fluid[other[~open_]] & (zone[other[~open_]] == zone[cells[~open_]]))
            found.append((cells[open_], d))
        faces = sum(c.size * face_area[d // 2] for c, d in found)
        if faces <= 0.0:
            raise FastInvalid(
                f"{port.name}: no lattice face lies on the opening, so Confirm cannot hold its "
                "condition; a finer fidelity resolves it",
                details={"port": port.name},
            )
        rho = zones[port.zone].rho
        for c, d in found:
            taken[d, c] = True
            bcell.append(c)
            bdir.append(np.full(c.size, d))
            bport.append(np.full(c.size, p))
            if port.kind == INLET:
                flow = max(-float(np.dot(port.velocity, normal)), 0.0) * port.area
                bkind.append(np.full(c.size, _INLET))
                bval.append(np.full(c.size, flow / faces))
                temperature = port.temperature if port.temperature is not None else reference
                btemp.append(np.full(c.size, temperature))
            else:
                bkind.append(np.full(c.size, _OUTLET))
                bval.append(np.full(c.size, port.pressure * rho))
                btemp.append(np.zeros(c.size))
        covered = sum(c.size * face_area[d // 2] for c, d in found)
        if abs(covered - port.area) > 0.25 * port.area:
            notes.append(
                f"{port.name}: the lattice's faces on the opening cover "
                f"{covered / port.area:.0%} of its area; the flow is held, the profile is the "
                "staircase's"
            )
    if case.thermal:
        walls = [
            (q, port)
            for q, port in enumerate(case.ports)
            if port.kind in (WALL_TEMPERATURE, WALL_FLUX)
        ]
        active = np.flatnonzero(~void)
        for d in directions:
            other = neighbour(active, d)
            edge = other < 0
            edge[~edge] = void[other[~edge]]
            cells = active[edge & ~taken[d, active]]
            if cells.size == 0:
                continue
            centre = np.stack(
                [grid.origin[a] + ((i, j, k)[a][cells] + 0.5) * widths[a][0] for a in range(3)],
                axis=1,
            )
            if grid.flat >= 0:
                centre[:, grid.flat] = grid.origin[grid.flat] + 0.5 * widths[grid.flat][0]
            centre += 0.5 * h * np.asarray(_STEP[d], float)
            kind_of = np.zeros(cells.size, np.int64)
            value = np.zeros(cells.size)
            port_of = np.full(cells.size, -1)
            for q, port in walls:
                r = centre - np.asarray(port.origin)
                near = np.abs(r @ np.asarray(port.normal)) <= THERMAL_PLANE_TOLERANCE * h
                a = r @ np.asarray(port.u) - port.u_min
                b = r @ np.asarray(port.v) - port.v_min
                ix = np.floor(a / port.pixel).astype(np.int64)
                iy = np.floor(b / port.pixel).astype(np.int64)
                inside = near & (ix >= 0) & (iy >= 0) & (ix < port.width) & (iy < port.height)
                hit = np.zeros(cells.size, bool)
                hit[inside] = port.mask[iy[inside], ix[inside]] != 0
                hit &= port_of < 0
                if port.kind == WALL_TEMPERATURE:
                    kind_of[hit] = _WALL_T
                    value[hit] = port.temperature if port.temperature is not None else reference
                else:
                    kind_of[hit] = _WALL_Q
                    value[hit] = port.heat_flux
                port_of[hit] = q
            for z, body in enumerate(zones):
                own = (zone[cells] == z) & (port_of < 0)
                if body.wall == "temperature":
                    kind_of[own] = _WALL_T
                    value[own] = body.wall_value
                elif body.wall == "heat_flux":
                    kind_of[own] = _WALL_Q
                    value[own] = body.wall_value
            keep = kind_of > 0
            bcell.append(cells[keep])
            bdir.append(np.full(int(keep.sum()), d))
            bkind.append(kind_of[keep])
            bval.append(value[keep])
            btemp.append(np.zeros(int(keep.sum())))
            bport.append(port_of[keep])

    def joined(parts: list[NDArray[Any]], dtype: Any) -> NDArray[Any]:  # Any: any dtype
        return np.concatenate(parts).astype(dtype) if parts else np.zeros(0, dtype)

    per_zone = {
        "rho": [z.rho for z in zones],
        "mu": [z.nu * z.rho for z in zones],
        "cp": [z.cp for z in zones],
        "kappa": [z.kappa for z in zones],
    }
    flowing = int(flow_on.sum())
    faces_estimate = 3 * flowing
    arrays: dict[str, NDArray[Any]] = {  # Any: several dtypes
        "shape": np.array(size, np.int64),
        "h0": widths[0], "h1": widths[1], "h2": widths[2],
        "kind": kind, "zone": zone.astype(np.int64), "flow_on": flow_on,
        "flat": np.array(grid.flat), "thermal": np.array(bool(case.thermal)),
        "bcell": joined(bcell, np.int64), "bdir": joined(bdir, np.int64),
        "bkind": joined(bkind, np.int64), "bval": joined(bval, np.float64),
        "btemp": joined(btemp, np.float64),
        "max_iter": np.array(MAX_STEPS), "tol": np.array(TOLERANCE),
        **{key: np.asarray(v, np.float64) for key, v in per_zone.items()},
    }  # fmt: skip
    return Problem(arrays, joined(bport, np.int64), flowing + faces_estimate, flowing, notes)


# ------------------------------------------------------------------ the process


def run(
    problem: Problem,
    backend: str,
    progress: Callable[[dict[str, Any]], None] | None = None,  # Any: JSON
    cancel: threading.Event | None = None,
    configured: str | None = None,
) -> tuple[dict[str, NDArray[Any]], dict[str, Any]]:  # Any: arrays of several dtypes; JSON
    """Solve in a worker process: ``gpu`` with the GPU Python (``gpu_python``), ``cpu`` with this
    one."""
    python = gpu_python(configured) if backend == "gpu" else sys.executable
    if python is None:
        raise FastConfirmFailed(
            f"the GPU solve needs a Python with CuPy and nvmath-python named by {GPU_PYTHON_ENV}",
            details={"backend": backend},
        )
    with _scratch() as folder:
        source, target = Path(folder) / "in.npz", Path(folder) / "out.npz"
        np.savez(source, **problem.arrays)  # type: ignore[arg-type]  # numpy's stub reads a key as allow_pickle
        argv = [python, str(SOLVER), str(source), str(target), backend]
        env = {key: os.environ[key] for key in _ENVIRONMENT if key in os.environ}
        process = subprocess.Popen(  # noqa: S603 - argv list, our own script, no shell
            argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=folder, env=env
        )
        errors: list[str] = []
        lines: queue.Queue[str | None] = queue.Queue()
        # Both pipes are read on threads, so the loop below wakes every _POLL_SECONDS whether or
        # not the solver writes: a step can take minutes, and a stop or the timeout must not wait
        # for its line (a stopped Confirm left the solver, all cores and gigabytes of LU, running).
        reader = threading.Thread(target=lambda: errors.extend(process.stderr or []), daemon=True)
        reader.start()
        threading.Thread(target=_pump, args=(process.stdout, lines), daemon=True).start()
        started = time.monotonic()
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    raise FastConfirmFailed("Confirm was stopped", details={"stopped": True})
                if time.monotonic() - started > TIMEOUT:
                    raise FastConfirmFailed(
                        f"Confirm took longer than {TIMEOUT:.0f} s and was stopped"
                    )
                try:
                    line = lines.get(timeout=_POLL_SECONDS)
                except queue.Empty:
                    continue
                if line is None:
                    break
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if progress is not None and isinstance(message, dict) and "progress" in message:
                    progress(message["progress"])
            try:
                code = process.wait(timeout=_EXIT_SECONDS)
            except subprocess.TimeoutExpired as exc:
                raise FastConfirmFailed(
                    "the solve closed its output but did not exit", details={"backend": backend}
                ) from exc
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=_EXIT_SECONDS)
        reader.join(timeout=5.0)
        if code != 0 or not target.is_file():
            tail = "".join(errors)[-1500:]
            raise FastConfirmFailed(
                f"the {backend} solve failed (exit {code})",
                details={"backend": backend, "log": tail},
            )
        with np.load(target, allow_pickle=False) as data:
            arrays = {key: data[key] for key in data.files}
        meta: dict[str, Any] = json.loads(
            target.with_name("out.npz.json").read_text(encoding="utf-8")
        )  # Any: JSON
    return arrays, meta


@contextlib.contextmanager
def _scratch() -> Iterator[str]:
    """A folder of the solve's own, removed afterwards. On Windows a virtual environment's Python
    is a launcher: the solver itself ends a moment after the launcher that was stopped, and holds
    its folder until then, so removing it is tried again rather than hiding why the solve ended."""
    folder = str(workspace_root.scratch("stokes-confirm-"))
    try:
        yield folder
    finally:
        until = time.monotonic() + _REMOVE_SECONDS
        while True:
            try:
                shutil.rmtree(folder)
                break
            except OSError as error:
                if time.monotonic() > until:
                    log.warning("a Confirm folder was left", extra=fields(error=str(error)))
                    break
                time.sleep(0.1)


def _pump(stream: IO[str] | None, lines: queue.Queue[str | None]) -> None:
    """Every line of ``stream`` onto ``lines``, then None once it ends (or fails)."""
    try:
        for line in stream or ():
            lines.put(line)
    except (OSError, ValueError):  # the pipe closed under the reader: the process was killed
        pass
    finally:
        lines.put(None)


# ------------------------------------------------------------------ the figures


def summarise(
    case: FastCase,
    grid: Grid,
    problem: Problem,
    arrays: dict[str, NDArray[Any]],  # Any: several dtypes
    meta: dict[str, Any],  # Any: JSON
    preview: list[dict[str, Any]] | None = None,  # Any: JSON
) -> dict[str, Any]:  # Any: JSON
    """Confirm's Streams table (as ``stokes.fast.zones.streams`` has it), each zone's hottest and
    coldest cell, how the solve went, and beside the preview's streams the differences."""
    u, p = arrays["u_face"], arrays["p"]
    kinds, cells, axes, high = (
        arrays["face_kind"],
        arrays["face_cell"],
        arrays["face_axis"],
        arrays["face_high"],
    )
    temperature = arrays.get("T")
    widths = [problem.arrays["h0"][0], problem.arrays["h1"][0], problem.arrays["h2"][0]]
    area_of_axis = np.array([widths[1] * widths[2], widths[0] * widths[2], widths[0] * widths[1]])
    boundary = np.flatnonzero(kinds > 0)
    bport = problem.port_of_face
    kind_in = problem.arrays["bkind"]
    flow_rows = np.flatnonzero((kind_in == _INLET) | (kind_in == _OUTLET))
    flow_rows = flow_rows[problem.arrays["flow_on"][problem.arrays["bcell"][flow_rows]]]
    port_of = bport[flow_rows]
    out_speed = np.where(high[boundary], u[boundary], -u[boundary])  # + leaving the fluid
    face_flow = out_speed * area_of_axis[axes[boundary]]
    owner = cells[boundary]
    zone_of_cell = problem.arrays["zone"]
    on_faces = _OnFaces(port_of, face_flow, owner, p, temperature)
    streams = [
        _stream(case, index, on_faces)
        for index, z in enumerate(case.all_zones)
        if z.kind == "fluid"
    ]
    bodies = _bodies(case, zone_of_cell, temperature)
    history = meta.get("history", [])
    last = history[-1]["change"] if history else 0.0
    out: dict[str, Any] = {  # Any: JSON
        "streams": streams,
        "bodies": bodies,
        "backend": meta.get("backend"),
        "steps": len(history),
        "converged": bool(not history or last < TOLERANCE),
        "change": last,
        "unknowns": int(meta.get("unknowns", 0)),
        "fluid_cells": problem.fluid_cells,
        "seconds": float(meta.get("flow_s", 0.0)) + float(meta.get("energy_s", 0.0)),
        "grid": grid.to_json(),
        "notes": list(problem.notes),
    }
    if "energy" in meta:
        out["heat_in"] = meta["energy"]["heat_in"]
        out["heat_out"] = meta["energy"]["heat_out"]
    if preview:
        out["comparison"] = compare(preview, streams)
    return out


def compare(
    preview: list[dict[str, Any]], confirmed: list[dict[str, Any]]
) -> list[dict[str, Any]]:  # Any: JSON
    """For each stream both have: the preview's and Confirm's value of each figure, and the
    preview's difference from Confirm as a share of Confirm's."""
    rows = []
    by_name = {s["name"]: s for s in preview}
    for stream in confirmed:
        other = by_name.get(stream["name"])
        if other is None:
            continue
        for key in ("flow", "dp", "t_out", "heat"):
            if key in stream and key in other:
                ours, theirs = float(stream[key]), float(other[key])
                rows.append({
                    "stream": stream["name"], "figure": key, "preview": theirs, "confirm": ours,
                    "difference": (theirs - ours) / abs(ours) if ours else None,
                })  # fmt: skip
    return rows


def choose_backend(asked: str, unknowns: int, configured: str | None = None) -> str:
    """The backend for a solve of ``unknowns``: ``auto`` takes the GPU where one is set up."""
    if asked not in ("auto", "gpu", "cpu"):
        raise FastInvalid(
            f"the backend is auto, gpu or cpu; got {asked!r}", details={"backend": asked}
        )
    backend = asked if asked != "auto" else ("gpu" if gpu_python(configured) else "cpu")
    if backend == "gpu" and gpu_python(configured) is None:
        raise FastInvalid(
            "Confirm on the GPU needs a Python with CuPy and nvmath-python: set it in Settings > "
            "Compute, or choose the CPU",
            details={"backend": backend},
        )
    limit = GPU_MAX_UNKNOWNS if backend == "gpu" else CPU_MAX_UNKNOWNS
    if unknowns > limit:
        hint = "" if backend == "gpu" else " (or set up the GPU in Settings > Compute)"
        raise FastInvalid(
            f"Confirm on the {backend} takes up to {limit:,} unknowns; this lattice has about "
            f"{unknowns:,}: lower the fidelity{hint}",
            details={"backend": backend, "unknowns": unknowns, "limit": limit},
        )
    return backend


@dataclass
class _OnFaces:
    """The solution on the openings' faces, for the Streams table."""

    port: NDArray[np.int64]
    """Each opening face's port (an index into ``case.ports``)."""
    flow: NDArray[np.float64]
    """Each face's volume flow, m3/s, positive out of the fluid."""
    owner: NDArray[np.int64]
    pressure: NDArray[np.float64]
    temperature: NDArray[np.float64] | None


def _stream(case: FastCase, index: int, on: _OnFaces) -> dict[str, Any]:  # Any: JSON
    """One fluid zone's line of the Streams table."""
    zone = case.all_zones[index]
    inlets = [q for q, port in enumerate(case.ports) if port.zone == index and port.kind == INLET]
    outlets = [q for q, port in enumerate(case.ports) if port.zone == index and port.kind == OUTLET]
    on_in, on_out = np.isin(on.port, inlets), np.isin(on.port, outlets)
    flow_in = float(-on.flow[on_in].sum())
    entry: dict[str, Any] = {  # Any: JSON
        "name": zone.name,
        "flow": flow_in,
        "flow_out": float(on.flow[on_out].sum()),
        "mass_flow": zone.rho * flow_in,
        "inlets": [case.ports[q].name for q in inlets],
        "outlets": [case.ports[q].name for q in outlets],
    }

    def mean_pressure(ports: list[int]) -> float:
        """The mean over the ports of each port's cells' mean pressure, as the preview has it."""
        means = []
        for q in ports:
            own = np.unique(on.owner[on.port == q])
            if own.size:
                means.append(float(on.pressure[own].mean()))
        return float(np.mean(means)) if means else math.nan

    if inlets and outlets:
        entry["dp"] = mean_pressure(inlets) - mean_pressure(outlets)
    if on.temperature is not None and case.thermal and zone.cp > 0.0:
        entering = [t for q in inlets if (t := case.ports[q].temperature) is not None]
        leaving = np.maximum(on.flow[on_out], 0.0)
        if entering and leaving.sum() > 0.0:
            t_in = float(np.mean(entering))
            t_out = float((leaving * on.temperature[on.owner[on_out]]).sum() / leaving.sum())
            entry["t_in"], entry["t_out"] = t_in, t_out
            entry["heat"] = zone.rho * flow_in * zone.cp * (t_out - t_in)
    return entry


def _bodies(
    case: FastCase, zone_of_cell: NDArray[np.int64], temperature: NDArray[np.float64] | None
) -> list[dict[str, Any]]:  # Any: JSON
    """Each zone's hottest and coldest cell, K; empty without the temperature."""
    if temperature is None:
        return []
    found = []
    for index, zone in enumerate(case.all_zones):
        own = temperature[zone_of_cell == index]
        own = own[np.isfinite(own)]
        if own.size:
            found.append(
                {
                    "name": zone.name,
                    "kind": zone.kind,
                    "t_max": float(own.max()),
                    "t_min": float(own.min()),
                }
            )
    return found

"""Fast mode's Spalart-Allmaras model (ADR-0047 addendum 8) on the GPU: the shader's functions are
the numpy ones, the wall distance is exact on a pipe and a duct, the model stays bounded and holds
its inlet, a laminar lattice never takes it, and a run can change to it and back.

``gpu`` tests: skipped without a hardware adapter (``tests/conftest.py``).
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
import pytest

from stokes.fast import lattice
from stokes.fast.lattice import SA_CHI_IN, SA_NU_MAX
from stokes.fast.runner import FastRunner
from tests.fast_validation.harness import Spec, build_case

pytestmark = pytest.mark.gpu


def _run_shader(device: Any, code: str, values: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    """Run a one-input compute shader (``rin`` to ``rout``, four floats a value) over ``values``."""
    import wgpu

    source = device.create_buffer_with_data(
        data=np.ascontiguousarray(values, np.float32).tobytes(), usage=wgpu.BufferUsage.STORAGE
    )
    out = device.create_buffer(
        size=values.shape[0] * 16, usage=wgpu.BufferUsage.STORAGE | wgpu.BufferUsage.COPY_SRC
    )
    pipeline = device.create_compute_pipeline(
        layout="auto",
        compute={"module": device.create_shader_module(code=code), "entry_point": "main"},
    )
    group = device.create_bind_group(
        layout=pipeline.get_bind_group_layout(0),
        entries=[
            {"binding": i, "resource": {"buffer": b, "offset": 0, "size": b.size}}
            for i, b in enumerate((source, out))
        ],
    )
    encoder = device.create_command_encoder()
    compute = encoder.begin_compute_pass()
    compute.set_pipeline(pipeline)
    compute.set_bind_group(0, group)
    compute.dispatch_workgroups((values.shape[0] + 63) // 64)
    compute.end()
    device.queue.submit([encoder.finish()])
    return np.frombuffer(device.queue.read_buffer(out), dtype=np.float32).reshape(-1, 4).copy()


def test_the_shaders_functions_are_the_numpy_ones() -> None:
    """``saFv1``, ``saFv2``, ``saFw`` and ``saTerms`` on the GPU against ``lattice.sa_*``: 32-bit
    arithmetic against 64, over chi from 0 to 1000, r from 0 to 10 and a spread of cells."""
    from stokes.fast.device import open_device
    from stokes.fast.sa import _SA

    code = "\n".join(
        [
            _SA,
            "@group(0) @binding(0) var<storage, read> rin: array<vec4f>;",
            "@group(0) @binding(1) var<storage, read_write> rout: array<vec4f>;",
            "@compute @workgroup_size(64) fn main(@builtin(global_invocation_id) g: vec3u) {",
            "  if (g.x >= arrayLength(&rin)) { return; }",
            "  let v = rin[g.x];",
            "  let t = saTerms(v.x, v.y, v.z, v.w);",
            "  let c = v.x / v.y;",
            "  rout[g.x] = vec4f(saFv1(c), saFv2(c), saFw(v.z * 10.0), t.x + t.y * 1e-3);",
            "}",
        ]
    )
    rng = np.random.default_rng(7)
    n = 512
    nu = 10.0 ** rng.uniform(-4.0, -2.0, n)
    chi = 10.0 ** rng.uniform(-1.0, 3.0, n)
    values = np.stack(
        [chi * nu, nu, rng.uniform(0.0, 1.0, n), 10.0 ** rng.uniform(-0.3, 1.5, n)], axis=1
    ).astype(np.float32)
    # Production and destruction are tiny numbers at these viscosities: compare each on its own
    # by packing the vorticity as a fraction of the cap.
    vort = rng.uniform(0.0, 0.2, n).astype(np.float32)
    packed = values.copy()
    packed[:, 2] = vort
    device, _info = open_device()
    try:
        got = _run_shader(device, code, values)
        terms = _run_shader(device, code, packed)
    finally:
        device.destroy()
    for k in range(n):
        n_k, nu_k = float(values[k, 0]), float(values[k, 1])
        assert got[k, 0] == pytest.approx(lattice.sa_fv1(n_k / nu_k), rel=1e-4, abs=1e-7)
        assert got[k, 1] == pytest.approx(lattice.sa_fv2(n_k / nu_k), rel=1e-4, abs=1e-5)
        assert got[k, 2] == pytest.approx(lattice.sa_fw(float(values[k, 2]) * 10.0), rel=1e-4)
        production, rate = lattice.sa_terms(n_k, nu_k, float(vort[k]), float(values[k, 3]))
        assert terms[k, 3] == pytest.approx(production + rate * 1e-3, rel=2e-4)


def _lattice_of(shape: str, scale: float | None = None, fidelity: int = 2) -> tuple[Any, Any, Any]:
    """A classified lattice of a short pipe or duct with the model on: (device, lattice, grid).
    ``scale`` multiplies the field (so it is no longer a distance)."""
    from stokes.fast.device import Lattice, open_device, params_bytes
    from stokes.fast.grid import grid_for
    from stokes.fast.lattice import scaling_for
    from stokes.fast.ports import pack_ports

    case = build_case(Spec(shape, 5000.0, "auto", fidelity, "air", length=6.0, thermal=False))
    text = case.field_text.rstrip()
    if scale is not None:
        last = text.strip().splitlines()[-1].split()[0]
        number = int(last[1:])
        text += f"\n_{number + 1} const {scale}\n_{number + 2} mul {last} _{number + 1}"
    grid = grid_for(case.low, case.high, fidelity)
    device, _info = open_device()
    lat = Lattice(device, grid)
    table, masks = pack_ports([], 1.0, {})
    lat.load(text, table, masks)
    lat.set_sa(True)
    lat.classify(params_bytes(grid, scaling_for(grid.dx, 0.1, 1e-6), 1, 0, init=True))
    return device, lat, grid


def _exact(shape: str, grid: Any) -> np.ndarray[Any, Any]:
    """The distance to the wall, in cells, of every (z, y) of a section of the 10 mm pipe/duct."""
    j, k = np.meshgrid(np.arange(grid.ny), np.arange(grid.nz))
    y = grid.origin[1] + (j + 0.5) * grid.dx
    z = grid.origin[2] + (k + 0.5) * grid.dx
    side = 0.01
    if shape == "pipe":
        return (side / 2 - np.hypot(y - side / 2, z - side / 2)) / grid.dx  # type: ignore[no-any-return]
    return np.minimum.reduce([y, side - y, z, side - z]) / grid.dx  # type: ignore[no-any-return]


@pytest.mark.parametrize("shape", ["pipe", "duct"])
def test_the_wall_distance_is_exact_on_a_pipe_and_a_duct(shape: str) -> None:
    """``|phi| / |grad phi|`` from the implicit field against the exact distance, cell by cell in a
    mid section: to a thousandth of a cell on the pipe (a distance field, curved) and the square
    duct (a distance field with creases on its diagonals and corners, where the central gradient
    alone is 0.71 and made the distance 41 % too large before the gradient's length was held at
    least 1; and on the pipe's axis, where it is 0). Measured: 0.0000 on both, fidelity 2 and 3."""
    device, lat, grid = _lattice_of(shape)
    try:
        dist = lat.read_distance().reshape(grid.nz, grid.ny, grid.nx)[:, :, grid.nx // 2]
        fluid = (lat.read_flags() & 0xFF).reshape(grid.nz, grid.ny, grid.nx)[
            :, :, grid.nx // 2
        ] == 0
        exact = _exact(shape, grid)
        assert fluid.sum() > 500
        assert np.max(np.abs(dist - exact)[fluid]) < 1e-3
    finally:
        lat.destroy()
        device.destroy()


@pytest.mark.parametrize(("scale", "share"), [(2.0, 1.0), (0.5, 0.5)])
def test_the_wall_distance_with_a_field_that_is_not_a_distance(scale: float, share: float) -> None:
    """A field twice a distance (``|grad phi| = 2``) still gives the exact distance next to a wall;
    one half of a distance (``|grad phi| = 0.5``, below the 1 the shader holds the gradient to)
    gives half of it, a lower bound: the statements made in the shader's comment. Next to a wall
    means within 3 cells of it and more than 4 from the next one; at a crease of a field that is
    no distance the central gradient is short and the distance is up to twice too large (the
    medial planes of the duct), which is what holding the gradient's length to 1 cannot fix."""
    device, lat, grid = _lattice_of("duct", scale=scale)
    try:
        dist = lat.read_distance().reshape(grid.nz, grid.ny, grid.nx)[:, :, grid.nx // 2]
        fluid = (lat.read_flags() & 0xFF).reshape(grid.nz, grid.ny, grid.nx)[
            :, :, grid.nx // 2
        ] == 0
        assert fluid.sum() > 500
        j, k = np.meshgrid(np.arange(grid.ny), np.arange(grid.nz))
        walls = np.stack(
            [
                grid.origin[1] + (j + 0.5) * grid.dx,
                0.01 - (grid.origin[1] + (j + 0.5) * grid.dx),
                grid.origin[2] + (k + 0.5) * grid.dx,
                0.01 - (grid.origin[2] + (k + 0.5) * grid.dx),
            ]
        )
        walls = np.sort(walls / grid.dx, axis=0)
        side = fluid & (walls[0] <= 3.0) & (walls[1] > 4.0)
        assert side.sum() > 50
        assert np.max(np.abs(dist - share * walls[0])[side]) < 2e-3
        if scale < 1.0:
            assert np.all(dist[fluid] <= _exact("duct", grid)[fluid] + 1e-3)  # a lower bound
        else:
            assert np.all(dist[fluid] <= 2.0 * _exact("duct", grid)[fluid] + 1e-3)
    finally:
        lat.destroy()
        device.destroy()


# ---------------------------------------------------------------------------- a run


def _grab(
    monkeypatch: pytest.MonkeyPatch, steps: int, closure: str
) -> tuple[FastRunner, dict[str, Any]]:
    """A runner with a hook that reads the lattice's model fields once ``steps`` lattice steps
    have been taken (on the runner's own thread, where the device may be used)."""
    grabbed: dict[str, Any] = {}
    original = FastRunner._sample

    def sample(self: FastRunner, lat: Any, *args: Any) -> Any:
        out = original(self, lat, *args)
        if "done" not in grabbed and args[1] >= steps:
            grabbed["done"] = True
            grabbed["sa"] = lat.sa
            grabbed["grid"] = lat.grid
            grabbed["flags"] = lat.read_flags()
            grabbed["scaling"] = self._scaling
            grabbed["mean"] = lat.read_eddy_viscosity()
            if lat.sa:
                grabbed["chi"] = lat.read_chi()
            grabbed["vel"] = np.frombuffer(
                lat.device.queue.read_buffer(lat.vel), dtype=np.float32
            ).reshape(-1, 4)
        return out

    monkeypatch.setattr(FastRunner, "_sample", sample)
    runner = FastRunner(lambda *_a, **_k: None, density=1.204)
    runner.configure(turbulence=closure)
    return runner, grabbed


def _wait_for(grabbed: dict[str, Any], seconds: float = 240.0) -> None:
    deadline = time.monotonic() + seconds
    while "done" not in grabbed and time.monotonic() < deadline:
        time.sleep(0.2)
    assert "done" in grabbed, "the run did not get there"


def test_the_model_stays_bounded_holds_its_inlet_and_is_a_sane_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Air in a 6 D pipe at Re 5,000, fidelity 2, 30,000 steps: every eddy viscosity is finite, in
    ``[0, SA_NU_MAX]`` lattice units (the stability cap, which is never what limits it: the largest
    is a small fraction of it), the cells next to the inlet hold chi = 3, and across the pipe the
    eddy viscosity rises from nothing at the wall to a plateau of some ten to twenty times the
    molecular one (a pipe at this Reynolds number has about 8 from the mixing length)."""
    runner, grabbed = _grab(monkeypatch, 30_000, "spalart_allmaras")
    case = build_case(Spec("pipe", 5000.0, "auto", 2, "air", length=6.0, thermal=False))
    runner.start(case, fidelity=2, warm_start=False)
    try:
        _wait_for(grabbed)
    finally:
        runner.stop()
    assert grabbed["sa"] and grabbed["scaling"].les
    grid = grabbed["grid"]
    flags = grabbed["flags"]
    fluid = (flags & 0xFF) == 0
    nut, chi = grabbed["mean"], grabbed["chi"]
    assert np.all(np.isfinite(nut[fluid])) and np.all(np.isfinite(chi[fluid]))
    assert nut[fluid].min() >= 0.0 and nut[fluid].max() <= SA_NU_MAX
    assert nut[fluid].max() < 0.25 * SA_NU_MAX  # the cap is protection, not what limits it
    nul = (grabbed["scaling"].tau - 0.5) / 3.0
    inlet = fluid & (((flags >> 8) & 0xFF) == 1)
    assert inlet.sum() > 100
    assert np.all(np.abs(chi[inlet] - SA_CHI_IN) < 1e-4)
    section = (nut / nul).reshape(grid.nz, grid.ny, grid.nx)[:, :, int(0.7 * grid.nx)]
    live = fluid.reshape(grid.nz, grid.ny, grid.nx)[:, :, int(0.7 * grid.nx)]
    plateau = float(np.max(section[live]))
    assert 5.0 < plateau < 40.0
    assert float(np.mean(section[live])) > 0.25 * plateau  # a profile, not a thin layer


def test_a_laminar_lattice_never_takes_the_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """The square duct at Re 200 (cell Reynolds number 6) asked for ``spalart_allmaras`` stays
    laminar (as it does for every closure): no model buffers are made, the eddy-viscosity buffer
    is all zeros and ``les`` is false. (The existing laminar controls pin the friction itself.)"""
    runner, grabbed = _grab(monkeypatch, 4_000, "spalart_allmaras")
    case = build_case(Spec("duct", 200.0, "auto", 2, "air", length=6.0, thermal=False))
    runner.start(case, fidelity=2, warm_start=False)
    try:
        _wait_for(grabbed)
        status = runner.status()
    finally:
        runner.stop()
    assert grabbed["sa"] is False and not grabbed["scaling"].les
    assert not np.any(grabbed["mean"])
    assert status["closure"] == "spalart_allmaras" and status["les"] is False


def test_a_run_changes_to_the_model_and_back_without_losing_the_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The closure is changed by hand while the run goes: WALE to Spalart-Allmaras and back. The
    model's buffers appear and the eddy viscosity starts clean (the buffer was the shear-improved
    closure's stress), the run never fails and its frames stay valid."""
    runner = FastRunner(lambda *_a, **_k: None, density=1.204)
    runner.configure(turbulence="wale")
    case = build_case(Spec("pipe", 5000.0, "auto", 2, "air", length=6.0, thermal=False))
    runner.start(case, fidelity=2, warm_start=False)

    def reach(step: int) -> dict[str, Any]:
        deadline = time.monotonic() + 240.0
        while time.monotonic() < deadline:
            status = runner.status()
            assert status["state"] != "failed", status
            if status["frame"]["step"] >= step:
                return status
            time.sleep(0.2)
        raise AssertionError("the run did not get there")

    try:
        reach(8_000)
        runner.configure(turbulence="spalart_allmaras")
        time.sleep(1.0)
        status = reach(runner.frame().step + 12_000)
        assert status["closure"] == "spalart_allmaras" and status["les"]
        assert not status["frame"]["unstable"]
        runner.configure(turbulence="wale")
        time.sleep(1.0)
        status = reach(runner.frame().step + 8_000)
        assert status["closure"] == "wale" and status["state"] == "running"
    finally:
        runner.stop()

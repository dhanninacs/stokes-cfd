"""Fast mode in 2D (ADR-0047 addendum 10): a planar case's lattice is one cell deep across its plane
and wraps onto itself there, so the flow is exactly 2D.

The streaming is ``stokes.fast.inplace``'s on a periodic box one cell deep, which the numpy
reference proves; the grid, the shaders and the flows through the ports are checked here without
a GPU, and the ``gpu`` test holds the lattice to plane Poiseuille flow.
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from stokes.fast import lattice
from stokes.fast.case import FastCase
from stokes.fast.grid import CELLS_ACROSS_2D, grid_for
from stokes.fast.kernel import step_shader
from stokes.fast.lattice import Scaling
from stokes.fast.ports import INLET, OUTLET, inlet_gains, port_from_triangles
from stokes.fast.steady import settle_steps
from stokes.fast.wgsl import _offset, classify_shader, compile_field, strides, thermal_shader


def _collide(arriving: np.ndarray) -> np.ndarray:
    """A stand-in for a collision: local to a cell, and mixing every direction."""
    return np.asarray(np.roll(arriving, 5, axis=0) * 1.01 + 0.1 * np.tanh(arriving.sum(axis=0)))


def test_a_2d_grid_is_one_cell_deep_on_the_slabs_mid_plane() -> None:
    low, high = (0.0, 0.0, 0.0), (0.06, 0.005, 0.01)
    grid = grid_for(low, high, fidelity=1, flat=2)
    assert grid.nz == 1 and grid.flat == 2 and grid.depth == pytest.approx(0.01)
    assert grid.dx == pytest.approx(0.005 / CELLS_ACROSS_2D[1])
    assert grid.centre(0, 0, 0)[2] == pytest.approx(0.005)  # the mid-plane
    assert grid.ny == CELLS_ACROSS_2D[1] + 4  # the in-plane sides keep their padding
    three = grid_for(low, high, fidelity=1)
    assert three.flat == -1 and three.depth == 0.0 and three.nz > 1


def test_a_2d_grid_is_capped_on_its_plane_alone() -> None:
    grid = grid_for((0.0, 0.0, 0.0), (0.2, 0.1, 0.5), fidelity=5, max_cells=100_000, flat=2)
    assert grid.coarsened and grid.nz == 1 and grid.cells <= 100_000


def test_the_neighbour_across_the_plane_is_the_cell_itself() -> None:
    nx, ny = 7, 5
    for d in range(lattice.Q):
        c = (lattice.CX[d], lattice.CY[d], lattice.CZ[d])
        assert _offset(d, nx, ny, flat=2) == c[0] + nx * c[1]
        assert _offset(d, nx, ny, flat=0) == nx * (c[1] + ny * c[2])
        assert _offset(d, nx, ny) == c[0] + nx * (c[1] + ny * c[2])
    assert strides(2) == ("1u", "P.nx", "0u")
    assert strides() == ("1u", "P.nx", "P.nx * P.ny")


def test_in_place_streaming_one_cell_deep_is_plain_periodic_streaming() -> None:
    """The one buffer, read and written in place, carries what plain streaming carries on a box
    one cell deep: a link across the plane is the cell's own, both ways."""
    from stokes.fast.inplace import arriving_of, step_in_place, step_plain

    stored = np.random.default_rng(3).normal(size=(19, 1, 5, 6))
    plain = arriving_of(stored, 0)
    for step in range(7):
        parity = step % 2
        assert np.array_equal(arriving_of(stored, parity), plain)
        stored = step_in_place(stored, parity, _collide)
        plain = step_plain(plain, _collide)


@pytest.mark.parametrize("parity", [0, 1])
def test_no_two_cells_share_a_place_one_cell_deep(parity: int) -> None:
    """Every cell still reads and writes nineteen places of its own when its neighbours across
    the plane are itself, so the order the GPU runs the cells in does not matter."""
    from stokes.fast.inplace import at_cell, regular_slot

    shape = (1, 4, 5)  # z, y, x
    places: set[tuple[int, int, int, int]] = set()
    count = 0
    for x in np.ndindex(*shape):
        places.add((0, *x))
        count += 1
        for d in range(1, lattice.Q):
            c = (lattice.CZ[d], lattice.CY[d], lattice.CX[d])
            source = tuple((x[a] - c[a]) % shape[a] for a in range(3))
            places.add((regular_slot(d, parity), *(x if at_cell(d) else source)))
            count += 1
    assert len(places) == count == 19 * 20


def test_the_2d_shaders_wrap_across_the_plane_and_read_the_mid_plane() -> None:
    field = [(compile_field("_0 var-x"), False)]
    classify = classify_shader(field, 8, 8, flat=2)
    assert "k == 0u" not in classify and "i == 0u" in classify and "j == P.ny - 1u" in classify
    assert "p.z = P.oz + 0.5 * P.dx;" in classify
    assert "k == 0u" in classify_shader(field, 8, 8)
    step = step_shader(field, 8, 8, flat=2)
    assert "diffOf(id, 0u, code, uc)" in step and "P.nx * P.ny, code" not in step
    for d in range(1, lattice.Q):
        assert f"let s{d} = u32(i32(id) - ({_offset(d, 8, 8, 2)}));" in step
    # The temperature exchanges nothing across the plane: the neighbour there is the cell.
    assert thermal_shader(8, 8, flat=2).count("let s = u32") == 4
    assert thermal_shader(8, 8).count("let s = u32") == 6


def test_a_2d_cell_face_is_as_deep_as_the_slab() -> None:
    """One cell stands for the slab's whole depth, so the flow through it is dx times the depth
    times the speed, and an inlet's gain compares like with like."""
    scaling = Scaling(dx=1e-4, dt=1e-5, nu=1e-6, depth=0.01)
    assert scaling.face == pytest.approx(1e-6)
    assert Scaling(dx=1e-4, dt=1e-5, nu=1e-6).face == pytest.approx(1e-8)
    side, depth, dx = 0.005, 0.01, 0.005 / 192
    port = port_from_triangles(
        _rectangle(0.0, side, depth), "in", INLET, (-1, 0, 0), velocity=(0.01, 0, 0)
    )
    gains = inlet_gains([port], [np.ones(192)], dx, face=dx * depth)
    assert gains["in"] == pytest.approx(1.0, rel=1e-6)


def test_the_steady_window_counts_the_plane_alone() -> None:
    grid = grid_for((0.0, 0.0, 0.0), (0.06, 0.005, 0.01), fidelity=1, flat=2)
    scaling = Scaling(dx=grid.dx, dt=1e-5, nu=1e-6, inlet_lattice_speed=0.05)
    viscous = (CELLS_ACROSS_2D[1] + 4) ** 2 / scaling.nu_lattice
    through = grid.nx / 0.05
    assert settle_steps(grid, scaling) == int(0.5 * min(viscous, through))


def _rectangle(x: float, height: float, depth: float) -> np.ndarray:
    p = [(x, 0.0, 0.0), (x, height, 0.0), (x, height, depth), (x, 0.0, depth)]
    return np.array([[p[0], p[1], p[2]], [p[0], p[2], p[3]]])


def _channel(height_mm: float, length_mm: float, depth_mm: float, speed: float) -> FastCase:
    """Two plates ``height_mm`` apart along x, as a 2D case across z."""
    from stokes.implicit.features import box
    from stokes.implicit.graph import to_text

    text = to_text(
        box((length_mm, height_mm, depth_mm), (length_mm / 2, height_mm / 2, depth_mm / 2)).field()
    )
    h, length, depth = height_mm * 1e-3, length_mm * 1e-3, depth_mm * 1e-3
    inlet = port_from_triangles(
        _rectangle(0.0, h, depth), "inlet", INLET, (-1, 0, 0), velocity=(speed, 0, 0)
    )
    outlet = port_from_triangles(_rectangle(length, h, depth), "outlet", OUTLET, (1, 0, 0))
    return FastCase(
        text, (0.0, 0.0, 0.0), (length, h, depth), (inlet, outlet), 1e-6, flat=2, depth=depth
    )


def test_a_watched_point_is_read_from_the_cell_that_holds_it() -> None:
    from stokes.fast.runner import cells_at

    grid = grid_for((0.0, 0.0, 0.0), (0.06, 0.005, 0.01), fidelity=1, flat=2)
    inside = (0.03, 0.0025, 0.009)  # off the mid-plane: a 2D case has one cell across
    i = int((inside[0] - grid.origin[0]) // grid.dx)
    j = int((inside[1] - grid.origin[1]) // grid.dx)
    far = (1.0, -1.0, 0.0)  # clamped into the grid
    cells = cells_at(grid, np.array([inside, far]))
    assert int(cells[0]) == i + grid.nx * j
    assert int(cells[1]) == grid.nx - 1


@pytest.mark.gpu
def test_a_2d_channel_gives_plane_poiseuille_flow() -> None:
    """Re 25 between plates 5 mm apart: past the entrance the pressure gradient is 12 nu U / H^2
    (f Re = 24 on twice the gap), the peak is 1.5 times the mean, the inlet delivers its height
    times its depth times its speed, and nothing varies across the plane. A watched point on the
    centre line reads the peak after every batch, and a run that does not hold keeps stepping."""
    from stokes.fast.runner import FastRunner

    speed, height, nu = 0.005, 0.005, 1e-6
    runner = FastRunner(lambda *_a, **_k: None)
    runner.watch([(0.028, 0.0025, 0.005)])
    runner.start(_channel(5.0, 30.0, 10.0, speed), fidelity=1, hold=False)
    try:
        deadline = time.monotonic() + 240
        status: dict = {}  # type: ignore[type-arg]
        # Settled: the pressure drop moved less than 1e-4 of itself over at least 20,000 steps. Two
        # polls of the same frame (frames come a few times a second, not every poll) prove nothing.
        previous: tuple[int, float] | None = None
        while time.monotonic() < deadline:
            time.sleep(1.0)
            status = runner.status()
            assert status["state"] not in ("failed", "stopped"), status
            frame = runner.frame()
            step = int(status["frame"]["step"])
            if previous is None or step - previous[0] >= 20_000:
                if previous is not None and abs(frame.dp - previous[1]) < 1e-4 * abs(frame.dp):
                    break
                previous = (step, frame.dp)
        samples = runner.watched()
        frame = runner.frame()
        assert not frame.holding
        assert len(samples) > 100 and samples[-1][0] > samples[0][0]
        assert samples[-1][1] > samples[0][1] > 0.0
        assert float(samples[-1][2][0, 0]) == pytest.approx(1.5 * speed, rel=0.01)
        assert float(samples[-1][2][0, 1]) == pytest.approx(0.0, abs=1e-3 * speed)
        assert status["grid"]["nz"] == 1 and not frame.unstable and frame.guard == 0
        x, y = frame.positions[:, 0], frame.positions[:, 1]
        window = (x > 0.012) & (x < 0.027)
        columns = np.unique(np.round(x[window], 7))
        means = [frame.values["p"][window][np.isclose(x[window], c)].mean() for c in columns]
        gradient = np.polyfit(columns, means, 1)[0]
        assert -gradient == pytest.approx(12 * nu * speed / height**2, rel=0.01)
        assert frame.flow_in == pytest.approx(speed * height * 0.01, rel=0.005)
        assert abs(frame.imbalance) < 0.005
        last = x > 0.027
        assert float(frame.values["U"][last].max()) == pytest.approx(1.5 * speed, rel=0.01)
        # No flow across the plane: zero but for float32 round-off (it read 3e-9 m/s now and then
        # beside the 0.0075 m/s peak, about one part in two million).
        assert float(np.abs(frame.values["Uz"]).max()) < 1e-6 * 1.5 * speed
        del y
    finally:
        runner.stop()

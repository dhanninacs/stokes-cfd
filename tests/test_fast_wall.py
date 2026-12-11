"""Fast mode's wall function (ADR-0047 addendum 6), without a GPU: Spalding's law and its inverse
in numpy, the option's path through the scaling and the runner, and what the shader carries."""

from __future__ import annotations

import math
import struct

import numpy as np
import pytest

from stokes.fast import lattice
from stokes.fast.errors import FastInvalid
from stokes.fast.kernel import step_shader
from stokes.fast.runner import FastRunner
from stokes.fast.wgsl import PARAM_WORDS, compile_field

K, B = 0.41, 5.2


def _law(u_plus: float) -> float:
    """Spalding's formula, written out in the test as the papers print it."""
    x = K * u_plus
    return u_plus + math.exp(-K * B) * (math.exp(x) - 1.0 - x - x**2 / 2.0 - x**3 / 6.0)


def _u_plus(y_plus: float) -> float:
    """The law's inverse by bisection: the reference the Newton iteration is held to."""
    low, high = 0.0, 60.0
    for _ in range(200):
        mid = 0.5 * (low + high)
        low, high = (mid, high) if _law(mid) < y_plus else (low, mid)
    return 0.5 * (low + high)


# ------------------------------------------------------------------------------ the law


@pytest.mark.parametrize("y_plus", [1.0, 10.0, 30.0, 100.0, 1000.0])
def test_the_law_and_its_inverse_agree_to_1e_minus_6(y_plus: float) -> None:
    """``u+(y+)`` from the iteration the shader repeats, against the formula inverted by
    bisection: at the points the plan names."""
    reference = _u_plus(y_plus)
    assert lattice.spalding_yplus(reference) == pytest.approx(y_plus, rel=1e-7)
    found = lattice.spalding_uplus(reference * y_plus)
    assert found == pytest.approx(reference, rel=1e-6)
    assert lattice.wall_viscosity_ratio(reference * y_plus) == pytest.approx(
        y_plus / reference, rel=1e-6
    )


def test_the_iteration_converges_from_its_start_over_y_plus_of_0_1_to_1e4() -> None:
    """The residual of ``u+ y+(u+) = r`` is at round-off for every ``y+`` between 0.1 and 10,000,
    in the eight steps the shader takes: the start (``sqrt(r)`` or the log law's) is on the right
    side of the root and Newton's method comes down."""
    for y_plus in np.logspace(-1.0, 4.0, 200):
        reference = _u_plus(float(y_plus))
        found = lattice.spalding_uplus(reference * float(y_plus))
        assert found == pytest.approx(reference, rel=1e-6), y_plus


def test_low_y_plus_cells_get_the_molecular_viscosity_from_the_same_formula() -> None:
    """There is no switch by ``y+`` (decision 37): the one formula gives ``u+ = y+`` in the viscous
    sublayer, so a wall cell of low ``y+`` gets ``nu_eff`` of ``nu``, and the log law
    ``ln(E y+) / k`` with ``E = exp(k B)`` in the log layer."""
    for y_plus in (0.01, 0.1, 1.0):
        u_plus = lattice.spalding_uplus(y_plus * y_plus)
        assert u_plus == pytest.approx(y_plus, rel=2e-3)
        assert lattice.wall_viscosity_ratio(y_plus * y_plus) == pytest.approx(1.0, abs=2e-3)
    for y_plus in (1e3, 1e4):
        u_plus = _u_plus(y_plus)
        assert u_plus == pytest.approx(math.log(math.exp(K * B) * y_plus) / K, rel=5e-3)
        # The wall cell's viscosity is the eddy viscosity of the law: y+ / u+ times the molecular.
        assert lattice.wall_viscosity_ratio(u_plus * y_plus) == pytest.approx(
            y_plus / u_plus, rel=1e-6
        )


def test_the_inversion_is_safe_for_what_a_lattice_can_hand_it() -> None:
    """Nothing, zero, a negative or a huge number: no NaN, and the viscosity ratio stays at
    least 1 (the wall function never lowers the molecular viscosity)."""
    for r in (0.0, -1.0, math.nan, math.inf):
        assert lattice.spalding_uplus(r) == 0.0
        assert lattice.wall_viscosity_ratio(r) == 1.0
    huge = lattice.spalding_uplus(1e12)
    assert math.isfinite(huge) and 0.0 < huge <= lattice.SPALDING_U_MAX
    assert lattice.wall_viscosity_ratio(1e-12) >= 1.0


# ------------------------------------------------------------------------------ the option


def test_the_wall_model_is_in_force_only_with_the_les() -> None:
    """A laminar lattice resolves its walls: whatever is asked for, it keeps them exact."""
    laminar = lattice.scaling_for(1e-3, 0.005, 1e-6, wall_model="spalding")
    assert not laminar.les and laminar.wall_model == "off"
    turbulent = lattice.scaling_for(1e-3, 0.1, 1e-6)
    assert turbulent.les and turbulent.wall_model == "spalding"  # auto
    forced = lattice.scaling_for(1e-3, 0.1, 1e-6, wall_model="spalding")
    assert forced.wall_model == "spalding"
    assert lattice.scaling_for(1e-3, 0.1, 1e-6, wall_model="off").wall_model == "off"
    # A laminar flow run as a turbulent preview (the LES forced): the model is in force, and its
    # wall cells of low y+ get the molecular viscosity from the formula itself.
    assert lattice.scaling_for(1e-3, 0.005, 1e-6, les=True).wall_model == "spalding"
    with pytest.raises(FastInvalid, match="wall model"):
        lattice.scaling_for(1e-3, 0.1, 1e-6, wall_model="log")


def test_the_runner_takes_and_reports_the_wall_model() -> None:
    runner = FastRunner(lambda *_a, **_k: None)
    assert runner.status()["wall_model"] == "auto"
    runner.configure(wall_model="spalding")
    assert runner.status()["wall_model"] == "spalding"
    with pytest.raises(FastInvalid, match="wall model"):
        runner.configure(wall_model="nope")
    assert runner.status()["wall_model"] == "spalding"


def test_the_params_carry_the_wall_function_and_the_block_is_a_whole_number_of_words() -> None:
    from stokes.fast.device import params_bytes
    from stokes.fast.grid import grid_for

    grid = grid_for((0.0, 0.0, 0.0), (0.02, 0.01, 0.01), 1)
    scaling = lattice.scaling_for(grid.dx, 0.1, 1e-6)
    off = params_bytes(grid, scaling, 1, 0)
    on = params_bytes(grid, scaling, 1, 0, wall=True)
    assert len(off) == len(on) == 4 * PARAM_WORDS
    assert struct.unpack_from("<I", off, 96)[0] == 0
    flag, y_plus, kappa, b = struct.unpack_from("<Ifff", on, 96)
    assert (flag, y_plus) == (1, 0.0) and kappa == pytest.approx(K) and b == pytest.approx(B)
    # The last word of the block before the wall's is still the step count the clock writes.
    assert struct.unpack_from("<I", on, 92)[0] == 0


def test_the_step_shader_has_the_wall_function_inside_the_closure_only() -> None:
    step = step_shader([(compile_field("_0 var-x"), False)], 8, 8)
    # One formula at every wall cell: no threshold, no second wall result to compare with.
    assert "wall_y" not in step and "te = 0.5 + (t0 - 0.5) * max(rwall / (upl * upl), 1.0);" in step
    assert "fn spaldingUplus(r: f32) -> f32 {" in step
    assert "wallN += 1.0;" in step
    assert "if (P.wall == 1u && wallN > 0.0) {" in step
    # It replaces the closure's relaxation time, before the regularised collision uses it, and
    # sits inside the branch a laminar lattice (smag = 0) never enters.
    closure = step.index("if (P.smag > 0.0) {")
    wall = step.index("if (P.wall == 1u && wallN > 0.0) {")
    keep = step.index("let keep = 1.0 - 1.0 / te;")
    laminar = step.index("o0 = f0 - wp * (f0 - e0);")
    assert closure < wall < keep < laminar


# ------------------------------------------------------------------------------ the fallback


def test_a_runaway_drops_an_automatic_wall_function_and_never_an_explicit_one() -> None:
    """Decision 36: the first recovery of a run left to ``auto`` turns the wall function off; one
    asked for by name, or one that is not in force, is not touched."""
    from stokes.fast.health import wall_fallback

    assert wall_fallback("auto", "spalding")
    assert not wall_fallback("spalding", "spalding")
    assert not wall_fallback("off", "off")
    assert not wall_fallback("auto", "off")  # laminar, or already dropped


def test_the_runner_scales_without_the_wall_function_once_it_has_dropped_it() -> None:
    from stokes.fast.case import FastCase
    from stokes.fast.ports import INLET, port_from_triangles
    from stokes.fast.runner import WALL_DROPPED_NOTE

    square = np.array(
        [[(0, 0, 0), (0, 0.01, 0), (0, 0.01, 0.01)], [(0, 0, 0), (0, 0.01, 0.01), (0, 0, 0.01)]]
    )
    inlet = port_from_triangles(square, "in", INLET, (-1, 0, 0), velocity=(0.1, 0, 0))
    case = FastCase("_0 var-x", (0.0, 0.0, 0.0), (0.01, 0.01, 0.01), (inlet,), 1e-6)
    runner = FastRunner(lambda *_a, **_k: None)
    runner._case = case
    runner._scaling = lattice.scaling_for(1e-3, 0.1, 1e-6, wall_model=runner._wall_model)
    assert runner._scaling.wall_model == "spalding" and "wall_note" not in runner.status()
    runner._wall_dropped = True
    runner._scaling = runner._scale(1e-3, case, 0.05)
    status = runner.status()
    assert runner._scaling.wall_model == "off" and status["wall"] == "off"
    assert status["wall_model"] == "auto" and status["wall_note"] == WALL_DROPPED_NOTE
    runner.configure(wall_model="spalding")  # asking by name forgets the drop
    assert not runner._wall_dropped


def test_a_bad_option_does_not_stop_the_running_preview() -> None:
    """``fast.start`` checks its options before it stops the preview that is running."""
    from stokes.api.fast_state import FastService

    class Running:
        stopped = False
        alive = True

        def stop(self) -> None:
            self.stopped = True

    service = FastService(object())  # type: ignore[arg-type]
    running = Running()
    service._runner = running
    for options in ({"wall_model": "log"}, {"turbulence": "nope"}):
        with pytest.raises(FastInvalid):
            service.start(2, None, None, **options)
        assert not running.stopped and service._runner is running

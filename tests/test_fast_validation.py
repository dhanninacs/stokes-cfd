"""The turbulent preview against published correlations (docs/plans/FAST-TURB-1-VALIDATION.md):
the harness's references and cases without a GPU, and the baseline on the GPU.

The ``gpu`` tests pin today's figures so a later change (a wall function, a one-equation closure)
cannot move them unseen: a band round the measured error, not a claim that the figure is right.
The long sweep that made the table is ``tests/test_fast_validation_sweep.py``.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from stokes.fast.errors import FastTooFast
from stokes.fast.grid import CELLS_ACROSS
from stokes.fast.lattice import RE_CELL_MAX, scaling_for
from tests.fast_validation import references as ref
from tests.fast_validation.harness import (
    AIR,
    WALL_TEMPERATURE,
    WATER,
    Spec,
    _fluid_cells,
    build_case,
    measure,
)

# ------------------------------------------------------------------------------ without a GPU


def test_the_correlations_give_their_published_values() -> None:
    """Petukhov at 10,000 is 0.0315 and Blasius 0.0316; Gnielinski's Nusselt number for air at
    10,000 is about 29.8 and for water (Pr 7) about 80; the laminar constants are Shah and
    London's and Poiseuille's."""
    assert ref.petukhov_friction(1e4) == pytest.approx(0.03148, rel=2e-3)
    assert ref.blasius_friction(1e4) == pytest.approx(0.0316, rel=2e-3)
    assert ref.gnielinski_nusselt(1e4, 0.7) == pytest.approx(29.8, rel=0.01)
    assert 75.0 < ref.gnielinski_nusselt(1e4, 7.0) < 90.0
    assert ref.LAMINAR_FRE == {"duct": 14.227, "pipe": 16.0}
    assert ref.percent(1.1, 1.0) == pytest.approx(10.0)
    # y+ = y u_tau / nu with u_tau = U sqrt(f / 8): a Darcy f of 0.032 at 1 m/s, 1e-6 m2/s, 0.1 mm.
    assert ref.wall_units(1.0, 0.032, 1e-6, 1e-4) == pytest.approx(6.32, rel=1e-3)


def test_the_fluids_have_the_prandtl_numbers_the_plan_names() -> None:
    assert AIR.prandtl == pytest.approx(0.71, abs=0.02)
    assert WATER.prandtl == pytest.approx(7.0, abs=0.3)


def test_the_cell_reynolds_limit_caps_a_turbulent_preview_below_twenty_thousand() -> None:
    """The plan's Reynolds numbers of 20,000 and 50,000 cannot be asked of the product: a cell
    Reynolds number is the Reynolds number over the cells across, and no fidelity (96 cells at
    most) brings 20,000 under ``RE_CELL_MAX``; 10,000 needs fidelity 4. Measured on the lattice's
    own rule, so a raised limit shows here first."""
    nu, side = AIR.nu, 0.01
    for reynolds in (20_000.0, 50_000.0):
        for across in CELLS_ACROSS.values():
            with pytest.raises(FastTooFast):
                scaling_for(side / across, reynolds * nu / side, nu)
    assert RE_CELL_MAX * CELLS_ACROSS[5] == 19_200.0
    for fidelity, across in CELLS_ACROSS.items():
        speed = 10_000.0 * nu / side
        if 10_000.0 / across > RE_CELL_MAX:
            assert fidelity < 4
            with pytest.raises(FastTooFast):
                scaling_for(side / across, speed, nu)
        else:
            assert fidelity >= 4 and scaling_for(side / across, speed, nu).les


def test_a_pipe_case_has_the_pipes_area_the_speed_and_the_thermal_zone() -> None:
    spec = Spec("pipe", 10_000.0, "auto", 2, "water")
    case = build_case(spec)
    inlet, outlet = case.ports
    assert spec.speed == pytest.approx(10_000.0 * 1e-6 / 0.01)
    assert inlet.area == pytest.approx(math.pi * 0.005**2, rel=1e-3)
    assert outlet.area == pytest.approx(inlet.area)
    assert inlet.velocity[0] == pytest.approx(spec.speed) and inlet.temperature == 300.0
    (zone,) = case.zones
    assert zone.wall == "temperature" and zone.wall_value == WALL_TEMPERATURE
    assert case.thermal and case.low[0] == 0.0 and case.high[0] == pytest.approx(0.4)
    duct = build_case(Spec("duct", 10_000.0, "auto", 2, "air", thermal=False))
    assert duct.ports[0].area == pytest.approx(1e-4) and not duct.thermal and not duct.zones
    with pytest.raises(ValueError, match="pipe or duct"):
        build_case(Spec("elbow"))


def test_a_sections_fluid_cells_are_the_vertices_on_half_cells() -> None:
    """The plane's mesh has a vertex at each fluid cell's centre and a ring of wall vertices moved
    half a cell towards the fluid, which are not on half cells in both directions."""
    dx, origin = 0.001, (0.0, 0.0, 0.0)
    positions = np.array(
        [
            [0.0, 0.0015, 0.0025],  # a centre: cells (1, 2)
            [0.0, 0.0010, 0.0025],  # a ring vertex on a cell edge
            [0.0, 0.0035, 0.0045],  # a centre: cells (3, 4)
            [0.0, 0.0030, 0.0030],  # a corner of ring cells
        ],
        dtype=np.float32,
    )
    centre, j, k = _fluid_cells(positions, origin, dx)
    assert centre.tolist() == [True, False, True, False]
    assert j.tolist() == [1, 3] and k.tolist() == [2, 4]


# ------------------------------------------------------------------------------ on the GPU


@pytest.mark.gpu
@pytest.mark.slow
@pytest.mark.parametrize(
    ("shape", "pinned"),
    [("duct", 14.559), ("pipe", 16.258)],
)
def test_the_laminar_controls_stay_where_they_were(shape: str, pinned: float) -> None:
    """Re 300 at fidelity 1, 30 diameters long (cell Reynolds number 12.5: laminar in truth, a
    turbulent preview to the lattice, shear-improved by ``auto``): the friction constant fRe is
    within 1 % of today's 14.559 (square duct, +2.33 % of Shah and London's 14.227) and 16.258
    (pipe, +1.61 % of 16). A closure that adds an eddy viscosity to a laminar shear moves these
    by 5 % (plain Smagorinsky: +5.6 %, ADR-0047 addendum 4). At fidelity 2 and 40 diameters, in
    the sweep, they read +0.81 % and +0.37 %. **Part of each figure is entrance bias**: the
    sections lie 15 to 28 diameters from the inlet, and laminar flow at Re 300 is developed
    only after about 0.06 Re D = 18 D, so the figures are regression pins of a developing-flow
    reading, not a measure of the closure's laminar bias alone."""
    row = measure(
        Spec(shape, 300.0, "auto", 1, "air", length=30.0, thermal=False, warm=2.5, window=5.0)
    )
    assert "error" not in row, row
    assert row["frames_per_section"] >= 8
    assert row["closure_used"] == "shear_improved" and row["les"]
    assert row["guard_max"] == 0 and row["unstable_frames"] == 0
    # The harness lifts the balance check of the run-away rule, so the balance is asserted here.
    assert row["imbalance_rms"] < 0.05
    assert row["fanning_re"] == pytest.approx(pinned, rel=0.01)
    assert abs(row["fanning_re_error_pct"]) < 3.0
    assert row["flow_ratio"] == pytest.approx(1.0, abs=0.02)


@pytest.mark.gpu
@pytest.mark.slow
def test_the_turbulent_pipe_baseline_is_pinned() -> None:
    """**The baseline later plans must not move unseen.** Air in a smooth pipe at Re 5,000 (the
    plan's 20,000 is past the lattice's cell Reynolds limit at every fidelity), fidelity 2 (cell
    Reynolds number 156, ``auto`` takes Smagorinsky), 20 diameters long, read over one
    flow-through after one and a half:

    - Darcy f 0.125 against Petukhov's 0.0386: **+224 %** (twice repeated: 0.1248 and 0.1255);
    - Nusselt number 32.1 against Gnielinski's 16.8: **+91 %** (31.95 and 32.27);
    - the first cell's y+ is 5.4.

    **These are developing-flow regression figures, not a comparison with Petukhov or
    Gnielinski**: the sections lie 10 to 18 diameters from a uniform inlet, inside the
    development length (about 25 D). The comparison is the 40 D table in the plan (+210 % and
    +73 % for the same case, read at 20 to 37 D); the halves of the sections differ by 4 to 5 %
    here (Nu 17 %), the friction asserted below as a diagnostic.

    The bands are +-8 % of those figures: a wall function or a one-equation closure that works
    will fall out of them, and this is where it should be seen to.

    **The wall model is off here, on purpose**: this is the plan-1 baseline, measured before the
    wall function existed. The shipped default (``auto``, the wall function on) and the
    Spalart-Allmaras model have their own pins below (ADR-0047 addenda 6 and 8)."""
    row = measure(Spec("pipe", 5000.0, "auto", 2, "air", "off", length=20.0, warm=1.5, window=2.5))
    assert "error" not in row, row
    assert row["closure_used"] == "smagorinsky" and row["fidelity_used"] == 2
    assert row["wall_used"] == "off"
    assert row["cell_reynolds"] == pytest.approx(156.25) and row["tau"] < 0.501
    assert row["frames_per_section"] >= 8
    assert row["guard_max"] == 0 and row["unstable_frames"] == 0
    # The harness lifts the balance check of the run-away rule, so the balance is asserted here.
    assert row["imbalance_rms"] < 0.05
    # A diagnostic, not a pin: the halves of the sections differed 4 to 11 % over the runs measured.
    assert row["f_halves_differ_pct"] < 15.0
    assert row["flow_ratio"] == pytest.approx(1.0, abs=0.02)
    assert row["f"] == pytest.approx(0.1252, rel=0.08)
    assert row["f_error_petukhov_pct"] == pytest.approx(224.0, abs=20.0)
    assert row["nu"] == pytest.approx(32.1, rel=0.08)
    assert row["nu_error_pct"] == pytest.approx(91.0, abs=14.0)
    assert row["y_plus"] == pytest.approx(5.43, rel=0.02)


@pytest.mark.gpu
@pytest.mark.slow
def test_the_turbulent_pipe_with_the_shipped_wall_function_is_pinned() -> None:
    """**The shipped default** (``wall_model="auto"``: Spalding's formula on every wall cell of a
    turbulent preview, ADR-0047 addendum 6) at the baseline's case, measured 2026-11-26 (two
    runs): Darcy f 0.0681 and 0.0654 (**+76 % and +69 %** of Petukhov's 0.0386, against the
    baseline's +215 % to +218 %), Nusselt number 36.2 and 37.3 (+116 % and +123 %, against +90 %:
    the wall function does not touch the temperature's walls, so the Nusselt number gets no better),
    and the halves of the sections differ 20 to 25 % in f (the LES with the wall function is noisy:
    the baseline's were 4 to 8 %). Developing-flow regression figures, as the baseline's are
    (sections 10 to 18 diameters from a uniform inlet). Wide bands: the point is that the wall
    function moves the friction to a third and a later change moves it again."""
    row = measure(Spec("pipe", 5000.0, "auto", 2, "air", "auto", length=20.0, warm=1.5, window=2.5))
    assert "error" not in row, row
    assert row["closure_used"] == "smagorinsky" and row["wall_used"] == "spalding"
    assert row["guard_max"] == 0 and row["unstable_frames"] == 0
    assert row["imbalance_rms"] < 0.05
    assert row["f_halves_differ_pct"] < 40.0
    assert row["flow_ratio"] == pytest.approx(1.0, abs=0.02)
    assert row["f"] == pytest.approx(0.0668, rel=0.12)
    assert row["f_error_petukhov_pct"] == pytest.approx(72.0, abs=20.0)
    assert row["nu"] == pytest.approx(36.7, rel=0.08)
    assert row["nu_error_pct"] == pytest.approx(120.0, abs=15.0)


@pytest.mark.gpu
@pytest.mark.slow
def test_the_turbulent_pipe_with_spalart_allmaras_is_pinned() -> None:
    """**Spalart-Allmaras** (``turbulence="spalart_allmaras"``, the wall function on, ADR-0047
    addendum 8) at the same case, measured 2026-11-26 (two runs): Darcy f 0.0547 and 0.0548
    (**+42 %** of Petukhov's, against the LES's +215 % without and +69 to +76 % with the wall
    function), Nusselt number 26.1 and 26.1 (+56 %, with an eddy diffusivity at Pr_t 0.85), the
    halves of the sections 5 and 11 % apart. The same developing-flow reading as the others (10 to
    18 diameters from a uniform inlet): the long-pipe table in the plan is the comparison with the
    correlations. Bands: f and Nu within +-8 % of those figures, the percentages within
    +-12 points."""
    row = measure(
        Spec(
            "pipe", 5000.0, "spalart_allmaras", 2, "air", "auto", length=20.0, warm=1.5, window=2.5
        )
    )
    assert "error" not in row, row
    assert row["closure_used"] == "spalart_allmaras" and row["wall_used"] == "spalding"
    assert row["guard_max"] == 0 and row["unstable_frames"] == 0
    assert row["imbalance_rms"] < 0.05
    assert row["f_halves_differ_pct"] < 20.0
    assert row["flow_ratio"] == pytest.approx(1.0, abs=0.02)
    assert row["f"] == pytest.approx(0.0548, rel=0.08)
    assert row["f_error_petukhov_pct"] == pytest.approx(42.0, abs=12.0)
    assert row["nu"] == pytest.approx(26.1, rel=0.08)
    assert row["nu_error_pct"] == pytest.approx(56.0, abs=12.0)


@pytest.mark.gpu
@pytest.mark.slow
def test_a_long_turbulent_start_that_rings_is_not_taken_for_a_runaway() -> None:
    """**A finding of 2026-11-25** (plan FAST-TURB-1), fixed 2026-12-24, for one configuration:
    air, pipe 40 diameters long, Re 5,000, fidelity 2 (cell Reynolds number 156), no warm start.
    The start-up rings acoustically: with the rule lifted the outflow overshoots the inflow by
    67 % (``imbalance_overshoot_max``) with the guard idle, then settles to a 0.2 % rms balance
    in the read window. The rule counted those frames as a runaway and failed the run. Its peaks
    fall by half each period, which ``health.ringing`` now tells from an oscillation that lasts.
    **The wall function must still be in force**: a rule that only waited longer let the run finish
    with it dropped, at twice the friction (0.12 against 0.059)."""
    row = measure(Spec("pipe", 5000.0, "auto", 2, "air", warm=2.0, window=0.2, lift_health=False))
    assert "error" not in row, row
    assert row["unstable_frames"] == 0 and row["guard_max"] == 0
    assert row["imbalance_overshoot_max"] > 0.5  # it did ring
    assert row["imbalance_rms"] < 0.05
    assert row["f"] == pytest.approx(0.059, rel=0.12)  # 0.0590 with the rule lifted

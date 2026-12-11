"""Fast mode's Spalart-Allmaras model and its following of the solve's model (ADR-0047 addendum 8),
without a GPU: the model's functions and sources against hand-worked values, the wall treatment's
formula, the shaders' structure, the option and the mapping.
"""

from __future__ import annotations

import math
import re

import numpy as np
import pytest

from stokes.fast import lattice
from stokes.fast.case import FastCase
from stokes.fast.errors import FastInvalid
from stokes.fast.following import follow
from stokes.fast.lattice import (
    SA_CB1,
    SA_CB2,
    SA_CHI_IN,
    SA_CV1,
    SA_CW1,
    SA_KAPPA,
    SA_NU_MAX,
    SA_SIGMA,
    sa_fv1,
    sa_fv2,
    sa_fw,
    sa_terms,
    sa_update,
    sa_wall_chi,
)
from stokes.fast.ports import INLET, port_from_triangles
from stokes.fast.runner import FastRunner

# ------------------------------------------------------------------------------ the model


def test_the_constants_are_the_standard_models() -> None:
    """Wilcox's equations 4.24 to 4.30 (read in the local corpus): cb1 0.1355, cb2 0.622, sigma 2/3,
    cv1 7.1, cw2 0.3, cw3 2, kappa 0.41, and cw1 = cb1 / kappa^2 + (1 + cb2) / sigma."""
    assert (SA_CB1, SA_CB2, SA_CV1) == (0.1355, 0.622, 7.1)
    assert pytest.approx(2.0 / 3.0) == SA_SIGMA
    assert (lattice.SA_CW2, lattice.SA_CW3, SA_KAPPA) == (0.3, 2.0, 0.41)
    assert pytest.approx(3.2391, abs=1e-4) == SA_CW1
    assert pytest.approx(0.1355 / 0.41**2 + 1.622 / (2.0 / 3.0)) == SA_CW1


def test_the_damping_functions_at_known_points() -> None:
    # fv1 is one half at chi = cv1 (chi^3 = cv1^3), 1 / (1 + 7.1^3) at chi = 1, 0 at 0, 1 far out.
    assert sa_fv1(7.1) == pytest.approx(0.5)
    assert sa_fv1(1.0) == pytest.approx(1.0 / (1.0 + 7.1**3))
    assert sa_fv1(0.0) == 0.0
    assert sa_fv1(1e4) == pytest.approx(1.0, abs=1e-9)
    # fv2 = 1 - chi / (1 + chi fv1): 1 at 0; at chi = 7.1 it is 1 - 7.1 / 4.55, negative.
    assert sa_fv2(0.0) == 1.0
    assert sa_fv2(7.1) == pytest.approx(1.0 - 7.1 / (1.0 + 7.1 * 0.5))
    assert sa_fv2(7.1) < 0.0


def test_the_wall_destruction_function_is_one_at_r_one_and_flat_far_out() -> None:
    """g = r + cw2 (r^6 - r) is 1 at r = 1, so fw = 1 there (the log layer's balance); fw tends to
    (1 + cw3^6)^(1/6) = 65^(1/6) = 2.0059 as r grows, which is why r is capped at 10."""
    assert sa_fw(1.0) == pytest.approx(1.0)
    assert sa_fw(0.0) == 0.0
    assert sa_fw(10.0) == pytest.approx(65.0 ** (1.0 / 6.0), rel=1e-4)
    assert sa_fw(0.5) == pytest.approx(0.3556, abs=1e-3)  # g = 0.5 + 0.3 (1/64 - 0.5)


def test_the_sources_against_a_hand_worked_cell() -> None:
    """n = nu = 1 (chi 1), vorticity 0.4, d = 1: fv2 = 1 - 1 / (1 + fv1) = 0.0027785, S~ = 0.4 +
    0.0027785 / 0.41^2 = 0.416528; r = n / (S~ kappa^2 d^2) = 14.3 is held at 10 where fw is
    2.00517; production cb1 S~ n = 0.056440; destruction rate cw1 fw n / d^2 = 6.4949."""
    production, rate = sa_terms(1.0, 1.0, 0.4, 1.0)
    assert production == pytest.approx(0.1355 * 0.416528, rel=1e-4)
    assert production == pytest.approx(0.056440, rel=1e-4)
    assert rate == pytest.approx(SA_CW1 * 2.005175, rel=1e-4)
    assert rate == pytest.approx(6.4949, rel=1e-4)


def test_the_stilda_floor_and_the_rate_cap_hold() -> None:
    # A vorticity past the cap: S~ is held at SA_S_MAX (0.5), so production is cb1 * 0.5 * n.
    production, _ = sa_terms(1.0, 1.0, 5.0, 1.0)
    assert production == pytest.approx(SA_CB1 * lattice.SA_S_MAX)
    # chi large makes fv2 negative; S~ is floored at 0.3 of the vorticity, never negative.
    production, rate = sa_terms(100.0, 1.0, 0.1, 1.0)
    assert production >= SA_CB1 * 0.3 * 0.1 * 100.0 * (1 - 1e-9)
    assert rate > 0.0
    # No eddy viscosity, no source: the trivial solution.
    assert sa_terms(0.0, 1.0, 1.0, 1.0) == (0.0, 0.0)
    # A cell on the wall (d tiny) is finite, not a division by zero.
    assert all(math.isfinite(x) for x in sa_terms(0.01, 1e-3, 0.1, 0.0))


def test_the_destruction_is_taken_implicitly_and_the_value_is_held() -> None:
    # An enormous rate leaves a small positive value, where an explicit step would go negative.
    assert 0.0 <= sa_update(0.01, 0.01, 1e6) < 1e-6
    assert sa_update(0.01, 0.02, 1.0) == pytest.approx(0.01)
    assert sa_update(0.01, -5.0, 0.0) == 0.0  # never negative
    assert sa_update(0.01, 50.0, 0.0) == SA_NU_MAX  # never past the stability cap


def test_the_wall_chi_is_kappa_y_plus_through_spaldings_law() -> None:
    """chi = kappa y+ with y+ = (u y / nu) / u+: at y+ = 300 in the log layer the eddy viscosity
    n fv1 is kappa u_tau y to four figures; at y+ = 1 (the sublayer) fv1 takes it to nothing, with
    no switch between the two."""
    for y_plus in (1.0, 5.0, 30.0, 300.0, 3000.0):
        u_plus = lattice.spalding_uplus(1.0)  # any start; then the u+ whose y+ is asked for
        lo, hi = 1e-3, 50.0
        for _ in range(200):  # bisect u+ for y+(u+) = y_plus
            u_plus = 0.5 * (lo + hi)
            lo, hi = (u_plus, hi) if lattice.spalding_yplus(u_plus) < y_plus else (lo, u_plus)
        chi = sa_wall_chi(u_plus * y_plus)
        assert chi == pytest.approx(SA_KAPPA * y_plus, rel=1e-4)
    assert sa_fv1(sa_wall_chi(300.0 * 18.5)) * SA_KAPPA * 300.0 > 120.0  # log layer: kappa y+
    assert sa_fv1(SA_KAPPA * 1.0) < 1e-3  # the sublayer: nothing
    assert sa_wall_chi(0.0) == 0.0 and sa_wall_chi(-1.0) == 0.0  # a cell at rest


def test_the_inlet_value_is_the_low_end_of_the_recommended_range() -> None:
    assert SA_CHI_IN == 3.0


# ------------------------------------------------------------------------------ the shaders


def test_the_shader_has_the_models_pieces_and_the_wall_treatment() -> None:
    from stokes.fast.sa import distance_shader, sa_shader
    from stokes.fast.wgsl import compile_field

    shader = sa_shader(8, 8)
    for piece in (
        "fn saFv1(", "fn saFv2(", "fn saFw(", "fn saTerms(", "fn spaldingUplus(",
        "let pd = saTerms(nc, nul, vort, d);",
        "chi = P.wall_kappa * rr / spaldingUplus(rr);",
        "let nn = clamp(rest / (1.0 + pd.y), 0.0, NU_MAX);",
        "CB2 / SIGMA * dot(gr, gr)",
    ):  # fmt: skip
        assert piece in shader, piece
    # One formula at every wall cell (ADR-0047 decision 37): the wall-cell rule is one call of
    # Spalding's law, with no branch that chooses between two wall results. The only condition
    # inside it is that the cell moves at all (``rr > 0``, which the law cannot take the root of).
    start = shader.index("if (P.wall == 1u && adj == 0u && walled) {")
    rule = shader[start : shader.index("return;", start)]
    assert re.findall(r"if \(([^)]*)\)", rule) == [
        "P.wall == 1u && adj == 0u && walled",  # a wall cell under the wall model, whatever its y+
        "rr > 0.0",
    ]
    assert rule.count("spaldingUplus(") == 1 and rule.count("cdst[id] =") == 1
    # The inlet cells are held, the wall cells (under the wall model) are not solved.
    assert shader.index("portF(adj - 1u, 3u) < 0.5") < shader.index("P.wall == 1u && adj == 0u")
    field = [(compile_field("_0 var-x"), False)]
    assert "fn phiOf(" in distance_shader(field)


def test_the_step_takes_the_eddy_viscosity_into_the_relaxation_time() -> None:
    from stokes.fast.kernel import step_shader
    from stokes.fast.wgsl import compile_field, thermal_shader

    step = step_shader([(compile_field("_0 var-x"), False)], 8, 8)
    sa = step.index("if (P.closure == 4u) {")
    wall = step.index("if (P.wall == 1u && wallN > 0.0) {")
    keep = step.index("let keep = 1.0 - 1.0 / te;")
    assert sa < wall < keep  # the wall function replaces it in a wall cell, as it replaces the LES
    assert "te = t0 + 3.0 * mean[id];" in step
    # The temperature takes an eddy diffusivity only with the model, and only between fluid cells.
    thermal = thermal_shader(8, 8)
    assert "if (P.closure == 4u && moving && cn == code) {" in thermal
    assert "nut[id]" in thermal and "nut[s]" in thermal


# ------------------------------------------------------------------------------ the option


def test_the_closure_is_a_choice_beside_the_les_ones() -> None:
    assert lattice.CLOSURES["spalart_allmaras"] == 4
    assert lattice.closure_constant("spalart_allmaras") > 0.0  # it switches the branch on
    turbulent = lattice.scaling_for(1e-3, 0.1, 1e-6, closure="spalart_allmaras")
    assert turbulent.les and turbulent.closure == "spalart_allmaras"
    assert turbulent.wall_model == "spalding"
    # A laminar lattice stays laminar whatever the closure asked (as for every closure).
    assert not lattice.scaling_for(1e-3, 0.005, 1e-6, closure="spalart_allmaras").les
    with pytest.raises(FastInvalid, match="closure"):
        lattice.scaling_for(1e-3, 0.1, 1e-6, closure="k_omega")


def test_the_runner_takes_the_closure_and_a_hand_chosen_one_wins() -> None:
    runner = FastRunner(lambda *_a, **_k: None)
    runner.configure(turbulence="spalart_allmaras")
    assert runner.status()["turbulence"] == "spalart_allmaras"
    with pytest.raises(FastInvalid, match="closure"):
        runner.configure(turbulence="k_omega")
    case = _case(solve_model="kOmegaSST", solve_family="RAS")
    runner.configure(turbulence="wale")
    assert runner._closure(case) == "wale"  # the solve's model does not override the choice
    runner.configure(turbulence="auto")
    assert runner._closure(case) == "spalart_allmaras"  # auto follows it


def _case(**kwargs: str) -> FastCase:
    square = np.array(
        [[(0, 0, 0), (0, 0.01, 0), (0, 0.01, 0.01)], [(0, 0, 0), (0, 0.01, 0.01), (0, 0, 0.01)]]
    )
    inlet = port_from_triangles(square, "in", INLET, (-1, 0, 0), velocity=(0.1, 0, 0))
    return FastCase("_0 var-x", (0.0, 0.0, 0.0), (0.01, 0.01, 0.01), (inlet,), 1e-6, **kwargs)  # type: ignore[arg-type]


# ------------------------------------------------------------------------------ the mapping


@pytest.mark.parametrize(
    "name",
    [
        "kEpsilon", "RNGkEpsilon", "realizableKE", "LaunderSharmaKE", "kOmega", "kOmega2006",
        "kOmegaSST", "kOmegaSSTLM", "kOmegaSSTSAS", "buoyantKEpsilon", "qZeta", "LRR", "SSG",
        "v2f", "kkLOmega", "ShihQuadraticKE",
    ],
)  # fmt: skip
def test_every_rans_model_maps_to_spalart_allmaras_and_the_status_names_both(name: str) -> None:
    got = follow(name, "RAS")
    assert got.closure == "spalart_allmaras" and not got.same
    assert name in got.note and "Spalart-Allmaras" in got.note
    assert got.refused == (name in ("LRR", "SSG", "v2f", "kkLOmega"))
    assert ("not the solve's model" in got.note) == got.refused


def test_every_registered_rans_model_is_covered() -> None:
    """The mapping is total over the registry: no RANS model of the solve falls through."""
    from stokes.engines.turbulence import MODELS

    for spec in MODELS:
        got = follow(spec.name, spec.family)
        if spec.family == "RAS":
            assert got.closure == "spalart_allmaras", spec.name
        assert got.solve_model == spec.name


def test_the_solves_own_spalart_allmaras_is_the_same_model() -> None:
    got = follow("SpalartAllmaras", "RAS")
    assert got.closure == "spalart_allmaras" and got.same and not got.refused


def test_laminar_maps_to_the_laminar_lattice_and_les_to_its_closure() -> None:
    laminar = follow("laminar", "laminar")
    assert laminar.closure is None and laminar.same  # the lattice's own rule (auto)
    assert follow("Smagorinsky", "LES").closure == "smagorinsky"
    assert follow("WALE", "LES").closure == "wale"
    assert follow("WALE", "LES").same
    other = follow("kEqn", "LES")
    assert other.closure is None and not other.same and not other.refused
    for name in (
        "SpalartAllmarasDES",
        "SpalartAllmarasDDES",
        "SpalartAllmarasIDDES",
        "kOmegaSSTDES",
    ):
        des = follow(name, "LES")
        assert des.closure == "spalart_allmaras" and des.refused and "not the solve's" in des.note
    assert follow("DeardorffDiffStress", "LES").refused
    assert follow("", "").closure is None and follow("", "").note == ""


def test_the_status_says_what_the_preview_follows() -> None:
    runner = FastRunner(lambda *_a, **_k: None)
    case = _case(solve_model="kOmegaSST", solve_family="RAS")
    runner._case = case
    runner._scaling = runner._scale(1e-3, case, 0.05)
    status = runner.status()
    assert status["closure"] == "spalart_allmaras" and status["les"]
    assert status["following"]["solve_model"] == "kOmegaSST" and status["following"]["active"]
    assert "kOmegaSST" in status["following"]["note"]
    runner.configure(turbulence="vreman")  # a hand-chosen one wins, and the status says so
    runner._scaling = runner._scale(1e-3, case, 0.05)
    status = runner.status()
    assert status["closure"] == "vreman" and not status["following"]["active"]


# ------------------------------------------------------------------------------ the fallback


def test_a_run_that_follows_the_solve_drops_spalart_allmaras_when_it_runs_away() -> None:
    """Decision 43: the first recovery of a run whose preview follows the solve's RANS model starts
    again with the LES closure; a model asked for by name is not overridden, and a laminar lattice
    (the model is not in force) has nothing to drop."""
    from stokes.fast.health import sa_fallback

    assert sa_fallback("auto", "spalart_allmaras", True)
    assert not sa_fallback("spalart_allmaras", "spalart_allmaras", True)  # by name
    assert not sa_fallback("auto", "spalart_allmaras", False)  # laminar
    assert not sa_fallback("auto", "smagorinsky", True)  # nothing to drop


def test_the_runner_runs_the_les_closure_once_it_has_dropped_the_model() -> None:
    from stokes.fast.runner import SA_DROPPED_NOTE

    runner = FastRunner(lambda *_a, **_k: None)
    case = _case(solve_model="kOmegaSST", solve_family="RAS")
    runner._case = case
    runner._scaling = runner._scale(1e-3, case, 0.05)
    assert runner._scaling.closure == "spalart_allmaras" and "closure_note" not in runner.status()
    runner._sa_dropped = True
    runner._scaling = runner._scale(1e-3, case, 0.05)
    status = runner.status()
    assert runner._scaling.closure in lattice.CLOSURES and status["closure"] != "spalart_allmaras"
    assert status["closure_note"] == SA_DROPPED_NOTE
    # The status agrees with itself: what the preview follows is what it runs, and it says so.
    following = status["following"]
    assert following["closure"] == status["closure"] and following["same"] is False
    assert following["solve_model"] == "kOmegaSST" and "LES closure" in following["note"]
    assert "Spalart-Allmaras went unstable" in following["note"]
    # Asking for a model by name, or for another, forgets the drop.
    runner.configure(turbulence="spalart_allmaras")
    assert not runner._sa_dropped and runner._closure(case) == "spalart_allmaras"


# ------------------------------------------------------------------------------ the guard


def test_a_guard_trip_with_spalart_allmaras_halves_the_speed_before_dropping_it() -> None:
    """A restrictive core (a dense plate exchanger) makes the guard hold its throats whatever the
    closure; halving the lattice speed is its cure, so Spalart-Allmaras is dropped only when the
    guard still holds at a speed that was already lowered. The wall function then goes, and only
    after it. A run that never followed a RANS model keeps the speed halving."""
    from stokes.fast.health import guard_response

    follow_sa = ("auto", "spalart_allmaras", True)
    # First trip at the asked-for speed: halve it, SA stays.
    assert guard_response(*follow_sa, False, "auto", "spalding", False) == "speed"
    # Still holding at a lowered speed: now SA is dropped.
    assert guard_response(*follow_sa, False, "auto", "spalding", True) == "sa"
    # With SA gone (the closure in force is the LES), the wall function is next, then the speed.
    les = ("auto", "smagorinsky", True)
    assert guard_response(*les, True, "auto", "spalding", True) == "wall"
    assert guard_response(*les, True, "auto", "off", True) == "speed"
    # Never followed a RANS model: the speed, as it always was; an explicit model is not dropped.
    assert guard_response(*les, False, "auto", "spalding", True) == "speed"
    assert (
        guard_response("spalart_allmaras", "spalart_allmaras", True, False, "auto", "off", True)
        == "speed"
    )
    # The loop answers through it, and the speed answer is the one that halves.
    import inspect

    loop = inspect.getsource(FastRunner._loop)
    assert "guard_response(" in loop and loop.index('answer == "sa"') < loop.index(
        "speed > SPEED_MIN"
    )


def test_a_sweep_written_before_the_wall_model_resumes() -> None:
    """A row of a pre-branch results file has no ``wall_model`` or ``solve_model``: they meant the
    plan-1 baseline (no wall function, no solve), and the key reads them so."""
    from tests.fast_validation.__main__ import KEYS, _key

    old = {"shape": "pipe", "reynolds": 5000.0, "closure": "auto", "fidelity": 2, "fluid": "air",
           "length": 40.0, "thermal": True}  # fmt: skip
    key = _key(old)
    assert len(key) == len(KEYS) and key[KEYS.index("wall_model")] == "off"
    assert key[KEYS.index("solve_model")] == ""
    new = {**old, "wall_model": "auto", "solve_model": "kOmegaSST"}
    assert _key(new)[KEYS.index("wall_model")] == "auto" and _key(new) != key


def test_the_guard_answer_of_a_run_that_never_followed_a_rans_model_is_plan_twos() -> None:
    """Plan 2's behaviour, pinned: with no Spalart-Allmaras in force or dropped, a guard that holds
    the flow is answered by halving the lattice speed, whatever the closure, the wall model and the
    speed already reached; the wall function is not dropped on the guard (only on a runaway,
    decision 36), and the first trip is never answered by dropping anything."""
    from itertools import product

    from stokes.fast.health import guard_response

    closures = ("smagorinsky", "shear_improved", "wale", "vreman")
    for requested, closure, turbulent, wall, in_force, lowered in product(
        ("auto", *closures), closures, (True, False), ("auto", "off", "spalding"),
        ("spalding", "off"), (True, False),
    ):  # fmt: skip
        assert (
            guard_response(requested, closure, turbulent, False, wall, in_force, lowered) == "speed"
        )

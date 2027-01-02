"""`run.diagnose` and `run.compare`: why a run went wrong, and two runs side by side."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.errors import StokesError
from stokes.run import diagnose
from stokes.run.records import RunRecord
from stokes.run.store import RunStore


def blocks(*values: float, name: str = "p") -> list[dict[str, Any]]:
    return [{"residuals": {name: v}} for v in values]


FALLING = blocks(1, 0.8, 0.5, 0.3, 0.2, 0.1, 0.05, 0.02, 0.01, 0.005)
RISING = blocks(1, 0.8, 0.5, 0.3, 0.2, 0.01, 0.02, 0.1, 0.6, 0.9)


def test_a_residual_that_climbs_back_is_a_divergence() -> None:
    assert diagnose.growing(FALLING) is None
    assert diagnose.growing(RISING) == ("p", 0.01, 0.9)
    found = diagnose.diagnose(state="done_unconverged", error="", blocks=RISING, lines=[])
    assert found["diverged"] and found["cause"] == "diverged"
    assert "after 10 iterations" in found["message"]


def test_a_run_that_goes_on_with_nan_is_a_divergence_however_it_ends() -> None:
    """Measured: the solver prints `nan` and continues, and the parser keeps no residual for it."""
    lost = [*blocks(1, 0.9, 0.8), {"residuals": {}}, {"residuals": {"p": None}}]
    assert diagnose.lost_numbers(lost) == 3
    found = diagnose.diagnose(state="done", error="", blocks=lost, lines=[], transient=True)
    assert found["diverged"] and "after 3 steps" in found["message"]
    assert diagnose.lost_numbers(lost[:4]) is None, "one empty block may be a cut-off line"
    assert diagnose.lost_numbers([{"residuals": {}}] * 5) is None, "nothing was ever reported"


def test_a_lost_mass_balance_is_seen_behind_ordinary_residuals() -> None:
    """Measured on the engine: residuals of 0.3 beside a continuity error of 1e58."""

    def run(*errors: float) -> list[dict[str, Any]]:
        return [{"residuals": {"p": 0.3}, "continuity": {"local": e}} for e in errors]

    assert diagnose.mass_lost(run(3.8e-5, 1e-3, 6e20)) == (3.8e-5, 6e20)
    assert diagnose.lost(run(3.8e-5, 1e-3, 6e20))
    assert diagnose.mass_lost(run(200.0, 5.0, 300.0)) is None, "a fast case starts high"
    assert diagnose.mass_lost(run(1e-12, 1e-9, 1e-3)) is None, "large growth of nothing"
    found = diagnose.diagnose(state="done", error="", blocks=run(1e-5, 1, 1e9), lines=[])
    assert found["diverged"] and "mass balance" in found["evidence"][0]


def test_a_transient_run_s_rising_residuals_are_not_one() -> None:
    found = diagnose.diagnose(state="done", error="", blocks=RISING, lines=[], transient=True)
    assert found["cause"] == "none"


def test_a_small_wobble_is_not_one() -> None:
    wobble = blocks(1, 0.8, 0.5, 0.3, 0.2, 1e-5, 2e-4, 5e-4, 9e-4, 2e-3)
    assert diagnose.growing(wobble) is None, "a hundred times up, and still small"


@pytest.mark.parametrize(
    ("error", "lines"),
    [
        ("agent.step_failed: solve exited 136", []),
        ("agent.step_failed: solve exited 3221225616", []),
        ("agent.step_failed: solve exited 1", ["#1  Foam::sigFpe::sigHandler(int)"]),
        (
            "agent.step_failed: solve exited 1",
            ["FOAM FATAL ERROR:", "Negative initial temperature"],
        ),
        ("", ["GAMG:  Solving for p, Initial residual = nan, Final residual = nan"]),
        ("agent.diverged: the residual of p was no longer a number in iteration 223", []),
    ],
)
def test_the_signs_of_a_blow_up(error: str, lines: list[str]) -> None:
    found = diagnose.diagnose(state="failed", error=error, blocks=[], lines=lines)
    assert found["diverged"], found


def test_another_failure_is_not_called_a_divergence() -> None:
    found = diagnose.diagnose(
        state="failed",
        error="agent.step_failed: solve exited 1",
        blocks=FALLING,
        lines=["--> FOAM FATAL IO ERROR:", "keyword div(phi,k) is undefined", "file: fvSchemes"],
    )
    assert found["cause"] == "failed" and not found["diverged"]
    assert found["message"] == "keyword div(phi,k) is undefined"


def test_each_press_goes_one_step_lower_and_stops() -> None:
    first = diagnose.smaller_factors({"relax_pressure": 1.0, "relax_velocity": 0.9})
    assert first == {"relax_pressure": 0.3, "relax_velocity": 0.7}
    second = diagnose.smaller_factors(first)
    assert second == {"relax_pressure": 0.21, "relax_velocity": 0.49}
    assert diagnose.smaller_factors({"relax_velocity": 0.1}) == {}


# ---------------------------------------------------------------- through the API


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    made = Session()
    made.execute("project.new", name="duct")
    made.execute("solve.configure", engine="of14.incompressibleFluid", values={"iterations": 100})
    return made


def a_run(session: Session, run_id: str, **over: Any) -> str:
    values: dict[str, Any] = {"engine": "of14.incompressibleFluid", "state": "done"}
    store = RunStore.of(session)
    store.add(RunRecord(id=run_id, name=run_id, **{**values, **over}))
    return run_id


def test_a_diverged_run_offers_settings_one_press_applies(session: Session) -> None:
    run = a_run(session, "r_aaaaaaaa", state="failed", error="agent.step_failed: solve exited 136")
    RunStore.of(session).replace_history(
        run, [{"iteration": i, **b} for i, b in enumerate(RISING, 1)]
    )
    found = session.execute("run.diagnose", run=run)
    assert found["diverged"] and len(found["evidence"]) == 2
    fixes = {f["id"]: f for f in found["fixes"]}
    assert fixes["smaller_relaxation"]["configure"] == {
        "relax_pressure": 0.3,
        "relax_velocity": 0.7,
    }
    assert fixes["check_mesh"]["configure"] is None
    session.execute("solve.configure", values=fixes["smaller_relaxation"]["configure"])
    again = {f["id"]: f for f in session.execute("run.diagnose", run=run)["fixes"]}
    assert again["smaller_relaxation"]["configure"]["relax_velocity"] == 0.49


def test_a_transient_run_is_offered_half_the_time_step(session: Session) -> None:
    session.execute("solve.configure", values={"transient": True, "delta_t": 0.01})
    run = a_run(session, "r_aaaaaaaa", state="failed", error="solve exited 136", transient=True)
    ids = {f["id"]: f["configure"] for f in session.execute("run.diagnose", run=run)["fixes"]}
    assert ids["smaller_time_step"] == {"delta_t": 0.005} and "smaller_relaxation" not in ids


def test_a_run_at_its_limit_is_offered_more_iterations(session: Session) -> None:
    run = a_run(session, "r_aaaaaaaa", state="done_unconverged", iterations=100)
    found = session.execute("run.diagnose", run=run)
    assert found["cause"] == "iteration_limit"
    assert [f["configure"] for f in found["fixes"]] == [{"iterations": 200}]


def test_a_stopped_or_finished_run_needs_nothing(session: Session) -> None:
    stopped = a_run(session, "r_aaaaaaaa", state="done_unconverged", stopped=True)
    done = a_run(session, "r_bbbbbbbb")
    for run in (stopped, done):
        found = session.execute("run.diagnose", run=run)
        assert found["cause"] == "none" and found["fixes"] == []


def test_an_imported_case_gets_the_reason_and_no_settings(session: Session) -> None:
    run = a_run(
        session, "r_aaaaaaaa", engine="of14.external", state="failed", error="solve exited 136"
    )
    found = session.execute("run.diagnose", run=run)
    assert found["diverged"] and found["fixes"] == []


def test_two_runs_side_by_side(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    openings = {"fluid": {"inlets": ["inlet"], "outlets": ["outlet"], "material": ""}}
    monkeypatch.setattr("stokes.api.commands.results_streams._openings", lambda _p: openings)

    def monitors(p: float) -> dict[str, Any]:
        return {
            "inlet": {"flow_rate": -1e-3, "p_mean": p},
            "outlet": {"flow_rate": 1e-3, "p_mean": 0.0},
        }

    one = a_run(
        session, "r_aaaaaaaa", density=1000.0, monitors=monitors(2.0), timings={"seconds": 10.0}
    )
    two = a_run(
        session, "r_bbbbbbbb", density=1000.0, monitors=monitors(3.0), timings={"seconds": 5.0}
    )
    found = session.execute("run.compare", runs=[one, two])
    assert [r["id"] for r in found["runs"]] == [one, two]
    rows = {r["key"]: r for r in found["rows"]}
    assert rows["pressure_drop"]["units"] == "Pa"
    assert rows["pressure_drop"]["values"] == [pytest.approx(2000.0), pytest.approx(3000.0)]
    assert rows["pressure_drop"]["change"] == [None, pytest.approx(0.5)]
    assert rows["seconds"]["change"][1] == pytest.approx(-0.5)
    assert "T_out" not in rows, "an isothermal run has no temperature row"


def test_an_old_run_s_kinematic_drop_is_never_set_beside_pascals(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    openings = {"fluid": {"inlets": ["inlet"], "outlets": ["outlet"], "material": ""}}
    monkeypatch.setattr("stokes.api.commands.results_streams._openings", lambda _p: openings)
    same = {"inlet": {"flow_rate": -1.0, "p_mean": 2.0}, "outlet": {"flow_rate": 1.0, "p_mean": 0}}
    old = a_run(session, "r_aaaaaaaa", monitors=same)
    new = a_run(session, "r_bbbbbbbb", monitors=same, density=1000.0)
    rows = session.execute("run.compare", runs=[old, new])["rows"]
    drops = {r["units"]: r["values"] for r in rows if r["key"] == "pressure_drop"}
    assert drops == {"m2/s2": [2.0, None], "Pa": [None, 2000.0]}


def test_comparing_needs_two_different_runs(session: Session) -> None:
    run = a_run(session, "r_aaaaaaaa")
    for wrong in ([run], [run, run], "r_aaaaaaaa", [run, 3]):
        with pytest.raises(StokesError) as caught:
            session.execute("run.compare", runs=wrong)
        assert caught.value.code in ("run.compare", "validation", "api.invalid_params")
    with pytest.raises(StokesError, match="no run"):
        session.execute("run.compare", runs=[run, "r_zzzzzzzz"])


def test_queries_are_not_journaled(session: Session, tmp_path: Path) -> None:
    run = a_run(session, "r_aaaaaaaa")
    before = len(session.journal.records)
    session.execute("run.diagnose", run=run)
    session.execute("solve.relaxation")
    assert len(session.journal.records) == before


def test_nothing_is_judged_while_the_history_is_on_its_way(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = a_run(session, "r_aaaaaaaa", state="done_unconverged", iterations=100)
    monkeypatch.setattr(RunStore, "_history_from_host", lambda _self, _record: True)
    found = session.execute("run.diagnose", run=run)
    assert found["loading"] and found["cause"] == "none" and found["fixes"] == []


def test_what_the_solver_said_is_given_whole_and_without_where_it_was_raised() -> None:
    """OpenFOAM breaks a sentence over lines; the first alone read "Patches a and b are potentially
    not geometrically"."""
    lines = [
        "--> FOAM FATAL ERROR: ",
        "",
        "Patches a and b are potentially not geometrically ",
        "similar enough to be coupled.",
        "",
        "The distance between the centres of these patches is 0.003.",
        "",
        "Check that the patches are geometrically similar.",
        "",
        "    From function Foam::cyclicTransform::cyclicTransform(const Foam::word&)",
        "FOAM exiting",
    ]
    assert diagnose.fatal_line(lines) == (
        "Patches a and b are potentially not geometrically similar enough to be coupled. "
        "The distance between the centres of these patches is 0.003."
    )
    assert diagnose.fatal_line([lines[0], "no 0/U", "", "    From function x"]) == "no 0/U"

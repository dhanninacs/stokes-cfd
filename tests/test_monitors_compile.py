"""User-defined monitors in the case, and the agent's reading of them (ADR-0023 addendum).

The golden `controlDict` holds every kind of monitor; the same functions were run on a plane channel
with FoamWin 14 (win.19) before it was written, and the rows below are in the shapes that run wrote.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import FoamError, FuncInclude, render_func_include
from stokes.compile.monitors import HELD_RESIDUAL_TARGET, reading
from stokes.compile.snapshot import MonitorSpec, PatchCondition, SolveSnapshot
from stokes.run.executors import case_for
from stokes.run.monitors import (
    files_of,
    is_user_table,
    monitor_records,
    series,
    summary,
    thinned,
)
from stokes_agent.convergence import BadCriterion, MonitorWatch
from stokes_agent.flags import ALLOWED_FLAGS
from stokes_agent.lint import lint_text
from stokes_agent.parsers.foamrun import FoamRunParser
from stokes_agent.stopping import STOP_FILES

GOLDEN = Path(__file__).parent / "golden" / "compile" / "monitors"
WALLS = ("walls",)

MONITORS = (
    MonitorSpec("mid", "point", "p", position=(0.05, 0.005, -1e-05), scale=2.0, unit="Pa"),
    MonitorSpec("mid_speed", "point", "U_mag", position=(0.05, 0.005, 0.005)),
    MonitorSpec("avg", "surface", "p", "area_average", ("inlet",)),
    MonitorSpec("bulk", "surface", "U_mag", "mass_average", ("outlet",)),
    MonitorSpec("low", "surface", "p", "min", WALLS),
    MonitorSpec("high", "surface", "p", "max", WALLS),
    MonitorSpec("total", "surface", "p", "integral", ("inlet",)),
    MonitorSpec("flow", "surface", "", "flow_rate", ("inlet", "outlet")),
    MonitorSpec(
        "drop", "surface", "p", "difference", ("inlet",), ("outlet",), tolerance=1e-4, window=5
    ),
    MonitorSpec("mean_x", "volume", "U_x", "average"),
    MonitorSpec("peak", "volume", "U_mag", "max"),
    MonitorSpec("least", "volume", "p", "min"),
    MonitorSpec("drag", "force", patches=WALLS, density=2.0),
    MonitorSpec(
        "twist",
        "force",
        patches=WALLS,
        quantity="moment",
        part="viscous",
        direction=(0.0, 0.0, 1.0),
        centre=(0.0, -0.5, 0.0),
        density=2.0,
    ),
)


def case(**changes: Any) -> SolveSnapshot:
    base = SolveSnapshot(
        settings_id="n_duct",
        engine="of14.incompressibleFluid",
        turbulence="laminar",
        iterations=500,
        write_interval=100,
        residual_target=1e-5,
        nu=1e-3,
        rho=2.0,
        patches=(
            PatchCondition("inlet", "patch", "velocity_inlet", velocity=(0.1, 0.0, 0.0)),
            PatchCondition("outlet", "patch", "pressure_outlet", pressure=0.0),
            PatchCondition("walls", "wall", "wall"),
        ),
        monitor_patches=("inlet", "outlet"),
        user_monitors=MONITORS,
    )
    return dataclasses.replace(base, **changes)


# ---------------------------------------------------------------- the case


def test_every_kind_is_written_as_the_golden_says() -> None:
    files, _ = case_for(case())
    expected = (GOLDEN / "controlDict").read_text(encoding="utf-8")
    assert files["system/controlDict"] == expected


def test_the_energy_engine_takes_the_operating_pressure_off_its_forces() -> None:
    snap = case(
        engine="of14.fluid",
        energy=True,
        mu=2e-3,
        cp=1000.0,
        kappa=0.1,
        patches=tuple(
            dataclasses.replace(p, thermal="zeroGradient", temperature=None)
            if p.kind == "wall"
            else dataclasses.replace(p, thermal="inletOutlet", temperature=300.0)
            for p in case().patches
        ),
        user_monitors=(MonitorSpec("drag", "force", patches=WALLS),),
    )
    control = case_for(snap)[0]["system/controlDict"]
    assert "forcesCompressible(funcName=mon_drag, patches=(walls)" in control
    assert "pRef=101325.0)" in control


def test_a_case_without_monitors_is_unchanged() -> None:
    bare = case(user_monitors=())
    files, steps = case_for(bare)
    assert "mon_" not in files["system/controlDict"]
    assert all("stop" not in step.get("parse_params", {}) for step in steps)


def test_every_function_passes_the_agents_lint() -> None:
    for name, text in case_for(case())[0].items():
        assert lint_text(name, text) == []
    live = [dataclasses.replace(m, tolerance=0.0, window=0) for m in MONITORS]
    files, _ = case_for(case(engine="coupled.simple", user_monitors=tuple(live)))
    for name, text in files.items():
        assert lint_text(name, text) == []


@pytest.mark.parametrize("call", ['patchAverage(patch="(a|b);x")', "probes(points=((1 2 $x)))"])
def test_a_call_outside_the_two_new_shapes_is_still_refused(call: str) -> None:
    with pytest.raises(FoamError):
        render_func_include(FuncInclude(call))


def test_a_stop_travels_with_the_solve_step() -> None:
    _, steps = case_for(case())
    stop = steps[-1]["parse_params"]["stop"]
    assert (stop["rule"], stop["residual_target"]) == ("any", 1e-5)
    assert [(m["name"], m["folder"], m["file"]) for m in stop["monitors"]] == [
        ("drop", "mon_drop", "fieldValueDelta.dat")
    ]


def test_all_holds_back_the_solvers_own_residual_stop() -> None:
    files, steps = case_for(case(stop_rule="all"))
    assert f"p               {HELD_RESIDUAL_TARGET!r};" in files["system/fvSolution"]
    assert steps[-1]["parse_params"]["stop"]["residual_target"] == 1e-5
    # With nothing that may stop the run the rule means nothing, and the solver keeps its target.
    watching = case(stop_rule="all", user_monitors=MONITORS[:1])
    assert repr(HELD_RESIDUAL_TARGET) not in case_for(watching)[0]["system/fvSolution"]


def test_the_engines_that_call_no_functions_read_them_after_the_run() -> None:
    quiet = tuple(dataclasses.replace(m, tolerance=0.0, window=0) for m in MONITORS)
    files, steps = case_for(case(engine="coupled.simple", user_monitors=quiet))
    assert "mon_" not in files["system/controlDict"]
    assert "mon_mid" in files["system/user_monitors"]
    # foamPostProcess reads only what `fields` names: the weight needs a flow rate beside it.
    assert "patchFlowRate(funcName=monitorFlux" in files["system/user_monitors"]
    assert "forces" not in files["system/user_monitors"]
    assert "mon_drag" in files["system/user_forces"]
    added = {s["name"]: s["argv"] for s in steps if s["name"].startswith("user_monitors")}
    assert added["user_monitors"] == [
        "foamPostProcess",
        "-latestTime",
        "-dict",
        "system/user_monitors",
    ]
    assert added["user_monitors_forces"][1:3] == ["-solver", "incompressibleFluid"]


def test_the_agent_allows_those_files_and_no_other() -> None:
    import re

    spec = ALLOWED_FLAGS["foamPostProcess"]["-dict"]
    for good in ("system/user_monitors", "system/user_forces", "system/hot/user_monitors"):
        assert re.fullmatch(str(spec.pattern), good)
    for bad in ("system/../user_monitors", "system/controlDict", "/etc/user_monitors"):
        assert not re.fullmatch(str(spec.pattern), bad)


@pytest.mark.parametrize(
    ("change", "error", "word"),
    [
        ({"engine": "coupled.simple"}, CompileUnsupported, "only after it has finished"),
        ({"transient": True}, CompileUnsupported, "transient"),
        ({"user_monitors": (MONITORS[0], MONITORS[0])}, CompileInvalid, "two monitors"),
        (
            {"user_monitors": (MonitorSpec("a", "surface", "p", "median", ("inlet",)),)},
            CompileInvalid,
            "median",
        ),
        (
            {"user_monitors": (MonitorSpec("a", "force", patches=WALLS, direction=(0, 0, 0)),)},
            CompileInvalid,
            "direction",
        ),
    ],
)
def test_what_cannot_be_measured_is_refused_by_name(
    change: dict[str, Any], error: type[Exception], word: str
) -> None:
    with pytest.raises(error, match=word):
        case_for(case(**change))


# ---------------------------------------------------------------- reading the files back

FORCES = """# Forces
# CofR          : (0 0 0)
# Time          forces(pressure viscous)\tmoments(pressure viscous)
0               ((9 9 9) (9 9 9)) ((9 9 9) (9 9 9))
1               ((1 0 0) (0.5 0 0)) ((0 0 4) (0 0 2))
2               ((2 0 0) (0.5 0 0)) ((0 0 6) (0 0 3))
"""


def _record(name: str, **changes: Any) -> dict[str, Any]:
    spec = dataclasses.replace(next(m for m in MONITORS if m.name == name), **changes)
    return monitor_records(case(user_monitors=(spec,)))[0]


def test_a_force_is_the_sum_of_its_parts_along_the_direction() -> None:
    assert series(_record("drag"), [FORCES]) == [(1.0, 1.5), (2.0, 2.5)]
    assert series(_record("twist"), [FORCES]) == [(1.0, 2.0), (2.0, 3.0)]
    half = _record("drag", scale=0.5, part="pressure")
    assert series(half, [FORCES])[-1] == (2.0, 1.0)


def test_a_speed_at_a_point_is_the_vectors_length_and_a_lost_probe_is_no_value() -> None:
    text = "# Probe 0 (0 0 0)\n# Time 0\n1 (3 4 0)\n2 (-1.79e307 -1.79e307 -1.79e307)\n"
    assert series(_record("mid_speed"), [text]) == [(1.0, 5.0)]


def test_an_absolute_pressure_is_read_as_gauge() -> None:
    record = _record("avg", offset=101325.0)
    assert series(record, ["1 101335\n"]) == [(1.0, 10.0)]


def test_a_resumed_runs_files_join_in_time_order() -> None:
    record = _record("avg")
    paths = [
        "postProcessing/mon_avg/20/surfaceFieldValue.dat",
        "postProcessing/mon_avg/0/surfaceFieldValue.dat",
        "postProcessing/mon_avg2/0/surfaceFieldValue.dat",
        "postProcessing/mon_avg/0/other.dat",
    ]
    assert files_of(record, paths) == [paths[1], paths[0]]
    assert series(record, ["1 5\n20 6\n", "20 7\n21 8\n"]) == [(1.0, 5.0), (20.0, 7.0), (21.0, 8.0)]


def test_the_summary_averages_the_last_window() -> None:
    rows = [(float(i), float(i)) for i in range(1, 11)]
    found = summary({"window": 4}, rows)
    assert (found["value"], found["average"], found["averaged"]) == (10.0, 8.5, 4)
    assert found["spread"] == 3.0
    assert summary({"window": 4}, [])["value"] is None
    assert thinned(rows, 3)[-1] == (10.0, 10.0)


def test_the_raw_files_of_a_monitor_are_not_listed_beside_it() -> None:
    assert is_user_table("postProcessing/mon_drop.region1/0/surfaceFieldValue.dat")
    assert is_user_table("postProcessing/hot/mon_drop/0/fieldValueDelta.dat")
    assert not is_user_table("postProcessing/patchFlowRate(patch=inlet)/0/surfaceFieldValue.dat")


# ---------------------------------------------------------------- stop when steady


def _stop(rule: str = "any", **changes: Any) -> dict[str, Any]:
    monitor = {"name": "drop", "tolerance": 0.01, "window": 3, **reading(MONITORS[8]).to_json()}
    monitor.update(changes)
    return {"rule": rule, "residual_target": 1e-3, "monitors": [monitor]}


def _write(job: Path, values: list[float]) -> None:
    folder = job / "postProcessing" / "mon_drop" / "0"
    folder.mkdir(parents=True, exist_ok=True)
    rows = "".join(f"{i}\t{v}\n" for i, v in enumerate(values))
    (folder / "fieldValueDelta.dat").write_text(f"# Time\tp\n{rows}", encoding="utf-8")


def test_a_value_that_settles_ends_the_run(tmp_path: Path) -> None:
    watch = MonitorWatch(tmp_path, _stop())
    assert watch.check({}) == []  # no file yet is not settled, and not an error
    _write(tmp_path, [0, 5, 3, 2])
    assert watch.check({}) == []
    _write(tmp_path, [0, 5, 3, 2, 2.0, 2.001, 2.0])
    assert watch.check({}) == ["drop"]


def test_a_value_that_never_moved_is_not_evidence(tmp_path: Path) -> None:
    _write(tmp_path, [0, *([7.0] * 40)])
    assert MonitorWatch(tmp_path, _stop()).check({}) == []


def test_all_also_waits_for_the_residuals(tmp_path: Path) -> None:
    _write(tmp_path, [0, 5, 3, 2, 2.0, 2.001, 2.0])
    watch = MonitorWatch(tmp_path, _stop("all"))
    assert watch.check({"p": 1e-2, "Ux": 1e-4}) == []
    assert watch.check({"p": 1e-4, "Ux": 1e-4}) == ["drop"]


def _level(watch: MonitorWatch, rows: int = 100, **residuals: float) -> MonitorWatch:
    """The watch after that many iterations with these residuals."""
    for _ in range(rows):
        watch.saw(residuals or {"p": 1.0})
    return watch


def test_watched_waits_for_every_monitor_but_not_for_the_target(tmp_path: Path) -> None:
    rule = _stop("watched")
    other = {**rule["monitors"][0], "name": "other", "folder": "mon_other"}
    rule["monitors"].append(other)
    watch = _level(MonitorWatch(tmp_path, rule))
    _write(tmp_path, [0, 5, 3, 2, 2.0, 2.001, 2.0])
    assert watch.check({"p": 1.0}) == [], "the other has nothing to say yet"
    folder = tmp_path / "postProcessing" / "mon_other" / "0"
    folder.mkdir(parents=True)
    still = "".join(f"{i}\t7.0\n" for i in range(8))
    (folder / "fieldValueDelta.dat").write_text(still, encoding="utf-8")
    # A number that is given never moves: it is not waited for, and alone it says nothing
    assert watch.check({"p": 1.0}) == ["drop"]
    rule["monitors"] = [other]
    assert _level(MonitorWatch(tmp_path, rule)).check({}) == []


def test_watched_is_not_taken_in_by_a_number_that_rests_on_its_way(tmp_path: Path) -> None:
    """The pressure drop stands still while the flow is still changing: the residuals say so."""
    _write(tmp_path, [0, 5, 3, 2, 2.0, 2.001, 2.0])

    def said(*stretches: float, rule: str = "watched") -> list[str]:
        watch = MonitorWatch(tmp_path, _stop(rule))
        window = _stop()["monitors"][0]["window"]
        for level in stretches:
            _level(watch, rows=window, p=level, k=2e-2)
        return watch.check({})

    assert said(3e-2, 3.1e-2) == ["drop"], "level above the target is as far as it goes"
    assert said(3e-2, 2e-2) == [], "still falling"
    assert said(2e-2, 3e-2) == [], "rising: another state is on its way"
    assert said(3e-2, 2e-2, rule="any") == ["drop"], "the first number to settle, as it says"
    assert said() == [], "no residual read yet"
    watch = MonitorWatch(tmp_path, {**_stop("watched"), "residual_target": 1e-3})
    _level(watch, rows=50, p=5e-4)
    _level(watch, rows=50, p=1e-5)
    assert watch.check({}) == ["drop"], "under the target it may fall as it likes"


def test_a_swing_about_a_mean_that_stands_still_has_settled(tmp_path: Path) -> None:
    import math

    def said(rule: str, values: list[float]) -> list[str]:
        _write(tmp_path, values)
        return _level(MonitorWatch(tmp_path, _stop(rule, tolerance=0.01, window=10))).check({})

    def wave(grow: float = 0.0, drift: float = 0.0) -> list[float]:
        return [
            0.0,
            *(10 + drift * i + (0.5 + grow * i) * math.sin(1.3 * i + 0.4) for i in range(60)),
        ]

    assert said("watched", wave()) == ["drop"]
    assert said("any", wave()) == [], "only where every number is watched"
    assert said("watched", wave()[:45]) == [], "two stretches, after the first window"
    assert said("watched", wave(grow=0.05)) == [], "it swings wider and wider"
    assert said("watched", wave(drift=0.05)) == [], "its mean still moves"
    slow = [10 + 8 * math.exp(-i / 25) for i in range(60)]
    assert said("watched", [0.0, *slow]) == [], "a slow approach crosses no mean twice"


def test_heat_waits_for_its_own_target_where_there_are_solids(tmp_path: Path) -> None:
    _write(tmp_path, [0, 5, 3, 2, 2.0, 2.001, 2.0])
    watch = MonitorWatch(tmp_path, {**_stop("all"), "heat_target": 1e-5})
    assert watch.check({"water.p_rgh": 1e-4, "water.h": 1e-4, "steel.e": 1e-6}) == []
    assert watch.check({"water.p_rgh": 1e-4, "water.h": 1e-6, "steel.e": 1e-4}) == []
    assert watch.check({"water.p_rgh": 1e-4, "water.h": 1e-6, "steel.e": 1e-6}) == ["drop"]


def test_the_target_of_heat_stays_within_the_linear_solvers_reach() -> None:
    from stokes.compile.of14.multi_region import heat_target

    assert heat_target(1e-3) == pytest.approx(1e-5)
    assert heat_target(1e-6) == pytest.approx(1e-7), "tighter would never be met"
    assert heat_target(1e-9) == 1e-9, "what the user asked for stands"


@pytest.mark.parametrize(
    "change",
    [{"folder": "../mon_drop"}, {"file": "../x"}, {"tolerance": 2}, {"window": 1}, {"columns": []}],
)
def test_a_criterion_that_is_not_plain_names_and_numbers_is_refused(
    tmp_path: Path, change: dict[str, Any]
) -> None:
    with pytest.raises(BadCriterion):
        MonitorWatch(tmp_path, _stop(**change))


BLOCK = (
    "Time = {n}s",
    "smoothSolver:  Solving for Ux, Initial residual = 0.1, Final residual = 1e-3, No Iterations 2",
    "ExecutionTime = 1 s  ClockTime = 1 s",
)


def test_the_parser_asks_for_the_graceful_stop_once_and_says_why(tmp_path: Path) -> None:
    parser = FoamRunParser(job_dir=tmp_path, stop=_stop())
    _write(tmp_path, [0, 5, 3, 2, 2.0, 2.001, 2.0])
    events = parser.feed([line.format(n=6) for line in BLOCK])
    assert events[0] == ("monitor.converged", {"monitors": ["drop"], "time": 6.0})
    assert all((tmp_path / name).exists() for name in STOP_FILES)
    again = parser.feed([line.format(n=7) for line in BLOCK])
    assert "monitor.converged" not in [name for name, _ in again]
    assert parser.report()["converged_on"] == ["drop"]


def test_a_bad_criterion_costs_the_stop_and_not_the_residuals(tmp_path: Path) -> None:
    parser = FoamRunParser(job_dir=tmp_path, stop=_stop(window=1))
    assert parser.feed([line.format(n=1) for line in BLOCK])[0][0] == "monitor.residual"
    assert "tolerance or window" in parser.report()["stop_error"]

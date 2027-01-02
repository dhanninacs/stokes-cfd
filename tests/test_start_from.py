"""A run started from another run's fields: the agent's `start_fields` action on hand-written cases,
its argument checks, and `run.start`'s `start_from`. The real solver's part is
``tests/engine/test_start_from_engine.py``."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any, cast

import pytest

from stokes.api import Session
from stokes.run.errors import SolveInvalid
from stokes.run.store import RunStore
from stokes_agent.foamascii import FoamReadError
from stokes_agent.jobs import JobBadParams, JobStore, Step
from stokes_agent.start_fields import SOURCE, take_fields
from tests.test_run_commands import FakeRunner, a_mesh, install_fake, session

__all__ = ["session"]  # the fixture, used by name below

OWNER = 'FoamFile{class labelList; note "nCells:2";}\n3\n(0 0 1)\n'
BOUNDARY = """FoamFile{class polyBoundaryMesh;}
2
(
    inlet { type patch; nFaces 1; startFace 1; }
    sides { type empty; nFaces 1; startFace 2; }
)
"""


def field(name: str, cls: str, dims: str, value: str, inlet: str = "zeroGradient") -> str:
    return (
        f"FoamFile\n{{\n    format ascii;\n    class {cls};\n    object {name};\n}}\n"
        f"dimensions      [{dims}];\n\ninternalField   {value};\n\n"
        f"boundaryField\n{{\n    inlet {{ type {inlet}; }}\n    sides {{ type empty; }}\n}}\n"
    )


VELOCITY = "nonuniform List<vector> \n2\n(\n(1 0 0)\n(2.5e-1 -3 0)\n)\n"


def write(case: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        (case / rel).parent.mkdir(parents=True, exist_ok=True)
        (case / rel).write_text(text, encoding="utf-8")
    return case


@pytest.fixture
def cases(tmp_path: Path) -> tuple[Path, Path]:
    """The new case (a faster inlet, at rest) and a finished one, on one mesh."""
    mesh = {
        f"constant/polyMesh/{name}": "FoamFile{}\n0()\n"
        for name in ("points", "faces", "neighbour")
    } | {"constant/polyMesh/owner": OWNER, "constant/polyMesh/boundary": BOUNDARY}
    system = {f"system/{name}": "x 1;\n" for name in ("controlDict", "fvSchemes", "fvSolution")}
    new = write(
        tmp_path / "new",
        {
            **mesh,
            **system,
            "0/U": field("U", "volVectorField", "0 1 -1 0 0 0 0", "uniform (0 0 0)", "fast"),
            "0/p": field("p", "volScalarField", "1 -1 -2 0 0 0 0", "uniform 7"),
            "0/k": field("k", "volScalarField", "0 2 -2 0 0 0 0", "uniform 3"),
        },
    )
    old = write(
        tmp_path / "old",
        {
            **mesh,
            "50/U": field("U", "volVectorField", "0 1 -1 0 0 0 0", VELOCITY, "slow"),
            "50/p": field("p", "volScalarField", "0 2 -2 0 0 0 0", "uniform 1"),
            "50/phi": field("phi", "surfaceScalarField", "0 3 -1 0 0 0 0", "uniform 1"),
        },
    )
    return new, old


def test_the_values_are_taken_and_the_conditions_are_not(cases: tuple[Path, Path]) -> None:
    new, old = cases
    message = take_fields(new, old, "50", "same")
    text = (new / "0/U").read_text()
    assert "(2.5e-1 -3 0)" in text and "type fast" in text and "slow" not in text
    # p is p/rho there and a pressure here, and that run had no k: both stay as the case has them.
    assert "uniform 7" in (new / "0/p").read_text() and "uniform 3" in (new / "0/k").read_text()
    assert "p (other units)" in message and "k (not in that run)" in message
    assert not (new / "0/phi").exists()


def test_another_mesh_is_not_taken_cell_by_cell(cases: tuple[Path, Path]) -> None:
    new, old = cases
    (old / "constant/polyMesh/owner").write_text(OWNER.replace("0 0 1", "0 1 1"))
    with pytest.raises(FoamReadError, match="another mesh"):
        take_fields(new, old, "50", "same")


@pytest.mark.parametrize("bad", ["(1 0 nan)", "(1 0 #calc)", "(1 0 0); libs (evil)"])
def test_only_numbers_are_taken(cases: tuple[Path, Path], bad: str) -> None:
    new, old = cases
    before = (new / "0/U").read_text()
    text = (old / "50/U").read_text().replace("(1 0 0)", bad, 1)
    (old / "50/U").write_text(text)
    if bad.endswith("(evil)"):  # cut at its own `;`: an unclosed list is not numbers we keep
        take_fields(new, old, "50", "same")
        assert "libs" not in (new / "0/U").read_text()
        return
    with pytest.raises(FoamReadError, match="not numbers"):
        take_fields(new, old, "50", "same")
    assert (new / "0/U").read_text() == before


def test_another_mesh_is_staged_with_plain_fields(cases: tuple[Path, Path]) -> None:
    new, old = cases
    take_fields(new, old, "50", "map")
    staged = new / SOURCE
    text = (staged / "50/U").read_text()
    assert "(2.5e-1 -3 0)" in text and "slow" not in text
    assert "zeroGradient" in text and "empty" in text
    assert (staged / "constant/polyMesh/owner").read_text() == OWNER
    assert sorted(p.name for p in (staged / "50").iterdir()) == ["U"]
    assert "uniform (0 0 0)" in (new / "0/U").read_text()  # mapFieldsPar writes it, not this


def test_only_a_large_steady_run_is_mapped_by_the_nearest_cell() -> None:
    from types import SimpleNamespace

    from stokes.run.executors import maps_quickly

    def said(cells: int, transient: bool) -> bool:
        return maps_quickly(cast("Any", SimpleNamespace(cells=cells, transient=transient)))

    assert said(50_000, False)
    assert not said(49_999, False) and not said(5_000_000, True) and not said(0, False)


@pytest.mark.parametrize("quick", [False, True])
def test_the_mapping_reads_the_staged_folder_only(tmp_path: Path, quick: bool) -> None:
    from stokes.run.executors import start_steps

    files: dict[str, str] = {}
    steps = start_steps(files, "j_aaaaaaaaaaaa", "map", quick=quick)
    argv = tuple(steps[1]["argv"])
    assert argv[:2] == ("mapFieldsPar", SOURCE)
    assert ("nearest" in argv) is quick
    store = JobStore(tmp_path / "jobs")
    store._check_flags(Step("mapFields", argv))
    for bad in (("mapFieldsPar", "../x", *argv[2:]), (*argv, "-case", "/etc"), argv[:3]):
        with pytest.raises(JobBadParams):
            store._check_flags(Step("mapFields", bad))
    assert "patchMap" in files["system/mapFieldsDict"]
    assert len(start_steps({}, "j_aaaaaaaaaaaa", "same")) == 1


@pytest.mark.parametrize(
    "action",
    [
        {"op": "start_fields", "job": "../elsewhere", "mode": "same"},
        {"op": "start_fields", "job": "j_aaaaaaaaaaaa", "mode": "copy"},
        {"op": "start_fields", "job": "j_aaaaaaaaaaaa", "mode": "same", "path": "x"},
        {"op": "start_fields", "job": "j_aaaaaaaaaaaa", "mode": "same"},  # no such job
    ],
)
def test_the_action_names_a_finished_job_and_nothing_else(
    tmp_path: Path, action: dict[str, Any]
) -> None:
    from stokes.errors import StokesError

    with pytest.raises(StokesError):
        JobStore(tmp_path / "jobs")._check_action(Step("startFields", (), action=action), None)


def test_the_action_runs_no_program(tmp_path: Path) -> None:
    action = {"op": "start_fields", "job": "j_aaaaaaaaaaaa", "mode": "same"}
    with pytest.raises(JobBadParams, match="runs no program"):
        JobStore(tmp_path / "jobs")._check_action(Step("s", ("foamRun",), action=action), None)


# ---------------------------------------------------------------- run.start


def finished(session: Session, monkeypatch: pytest.MonkeyPatch) -> tuple[FakeRunner, str]:
    fake = FakeRunner()
    install_fake(session, fake, monkeypatch)
    a_mesh(session)
    session.execute("solve.configure", values={"iterations": 100})
    first = session.execute("run.start")["run"]
    RunStore.of(session).finish(
        first, state="done", report={"converged": True}, history=[], monitors={}, status={}
    )
    return fake, first


def test_start_from_always_runs_and_says_what_it_started_from(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake, first = finished(session, monkeypatch)
    again = session.execute("run.start", start_from=first)
    assert again["reused"] is False and again["run"] != first
    assert (again["started_from"], again["start_mode"]) == (first, "same")
    record = RunStore.of(session).record(again["run"])
    assert record is not None and record.started_from == first
    steps = [p for m, p in fake.calls if m == "job.create"][-1]["steps"]
    source = RunStore.of(session).record(first)
    assert source is not None
    assert steps[0]["action"] == {"op": "start_fields", "job": source.job, "mode": "same"}


def test_start_from_refuses_what_has_no_fields(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, first = finished(session, monkeypatch)
    with pytest.raises(SolveInvalid) as caught:
        session.execute("run.start", start_from="r_99999999")
    assert caught.value.code == "run.no_start"
    store = RunStore.of(session)
    good = store.record(first)
    assert good is not None
    store.add(dataclasses.replace(good, id="r_00000001", state="failed"))
    with pytest.raises(SolveInvalid, match="only a finished solve has fields"):
        session.execute("run.start", start_from="r_00000001")
    store.add(dataclasses.replace(good, id="r_00000002", host="cluster"))
    with pytest.raises(SolveInvalid, match="its fields are on cluster"):
        session.execute("run.start", start_from="r_00000002")


def test_a_changed_mesh_is_mapped(session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    fake, first = finished(session, monkeypatch)
    RunStore.of(session).update(first, mesh_job="j_another00000")
    again = session.execute("run.start", start_from=first)
    assert again["start_mode"] == "map"
    steps = [p for m, p in fake.calls if m == "job.create"][-1]["steps"]
    assert [s["name"] for s in steps][:2] == ["startFields", "mapFields"]


def test_a_transient_run_started_from_another_does_not_stand_in_for_one_that_was_not(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, first = finished(session, monkeypatch)
    store = RunStore.of(session)
    basis = store.record(first).basis  # type: ignore[union-attr]
    assert store.reusable(basis) is not None
    store.update(first, started_from="r_0", transient=True)
    assert store.reusable(basis) is None

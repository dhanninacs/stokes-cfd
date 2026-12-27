"""A study over a solid's own dimensions (ADR-0065): each point is a rebuilt body whose inlet is
still the inlet. The mesher and the solver are stood in for; what they are handed is real."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session, private_runs
from stokes.run.records import RunRecord
from stokes.run.store import RunStore

MM = 1e-3


class Solver:
    """A stand-in that notes the body each point was meshed on: its volume, and where the inlet and
    the outlet are."""

    def __init__(self) -> None:
        self.seen: list[dict[str, float]] = []

    def mesh(self, session: Session, *, force: bool, noted: Any, check: Any) -> dict[str, Any]:
        noted("m", "local")
        project = session.require_project()
        part = str(project.get("/mesh/settings").params["domain_part"])
        ends = {a["tag"].rpartition("/")[2]: a for a in session.execute("tag.anchor")["anchors"]}
        self.seen.append(
            {
                "volume": session.execute("geometry.measure", part=part)["volume"],
                "inlet": ends["inlet"]["position"][0],
                "outlet": ends["outlet"]["position"][0],
            }
        )
        return {"cells": 1000, "ok": True, "state": "done", "reused": False}

    def solve(
        self, session: Session, host: str, *, force: bool, noted: Any, check: Any
    ) -> dict[str, Any]:
        noted("j")
        store = RunStore.of(session)
        record = store.add(
            RunRecord(
                id=store.new_id(),
                name="duct",
                state="done",
                engine="of14.incompressibleFluid",
                density=1.0,
                mesh_basis="basis",
                monitors={
                    "inlet": {"flow_rate": -1.0, "p_mean": self.seen[-1]["outlet"]},
                    "outlet": {"flow_rate": 1.0, "p_mean": 0.0},
                },
            )
        )
        return {"id": record.id, "state": "done", "iterations": 5, "converged": True}


@pytest.fixture
def solver(monkeypatch: pytest.MonkeyPatch) -> Solver:
    made = Solver()
    monkeypatch.setattr(private_runs, "make_mesh", made.mesh)
    monkeypatch.setattr(private_runs, "solve", made.solve)
    return made


@pytest.fixture
def case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Session:
    """A duct with rounded edges and a hole bored in its side, so there are more walls than one
    plane rule could find again."""
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    session = Session()
    session.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    built = session.execute(
        "cad.build",
        parameters={"L": "60 [mm]", "side": "20 [mm]"},
        features=[
            {
                "name": "duct",
                "type": "box",
                "params": {"plane": "yz", "width": "side", "height": "side", "depth": "L"},
            },
            {
                "name": "round",
                "type": "fillet",
                "params": {"where": {"along": [1, 0, 0]}, "size": "side / 10"},
            },
        ],
        tags={"inlet": {"at": "x_min"}, "outlet": {"at": "x_max"}, "walls": "rest"},
    )
    assert built["ok"], built
    part = built["bodies"][0]["id"]
    for tag, kind, values in (
        ("inlet", "velocity_inlet", {"velocity": "1 [m/s]"}),
        ("outlet", "pressure_outlet", {"pressure": "0 [Pa]"}),
        ("walls", "wall", {}),
    ):
        session.execute("boundary.assign", target=f"/geometry/tags/{tag}", kind=kind, values=values)
    session.execute(
        "mesh.configure", values={"domain": "part", "domain_part": part, "base_size": "2 [mm]"}
    )
    air = session.execute("material.create", name="air", kind="fluid", template="gas")
    session.execute("region.assign", target=part, material=air["id"], name="fluid")
    session.execute("project.save")
    return session


def test_a_study_varies_the_dimensions_of_a_solid(case: Session, solver: Solver) -> None:
    offered = {i["parameter"] for i in case.execute("study.inputs")["inputs"]}
    assert {"L", "side", "/geometry/operations/duct.depth"} <= offered
    assert "/geometry/operations/duct.radius" not in offered, "a rectangle has no radius"
    case.execute("study.create", name="sweep", engine="run")
    case.execute("study.add_variable", study="sweep", parameter="L", values=[0.06, 0.12], name="L")
    case.execute(
        "study.add_variable", study="sweep", parameter="side", values=[0.02, 0.04], name="s"
    )
    case.execute("study.add_response", study="sweep", expression="run.pressure_drop", name="dp")
    case.execute("study.generate", study="sweep")
    done = case.execute("study.update", study="sweep")
    rows = case.execute("study.results", study="sweep")["points"]
    assert (done["done"], done["failed"]) == (4, 0), [r.get("error") for r in rows]
    assert len(solver.seen) == 4
    for seen, length, side in zip(
        sorted(solver.seen, key=lambda s: s["volume"]),
        (60, 120, 60, 120),
        (20, 20, 40, 40),
        strict=True,
    ):
        corner = (4 - 3.141593) * (side / 10) ** 2
        assert seen["volume"] == pytest.approx((side**2 - corner) * length * MM**3, rel=2e-3)
        assert seen["inlet"] == pytest.approx(0.0, abs=1e-9)
        assert seen["outlet"] == pytest.approx(length * MM)
    live = case.require_project().get("/physics/parameters/L").params["value"]
    assert live.value == pytest.approx(0.06), "the project itself is not touched"

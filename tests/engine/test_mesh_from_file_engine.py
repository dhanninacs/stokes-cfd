"""Solving on the mesh a Fluent file brought, against the same cells made by Stokes' own meshers.

The file is a box of hexahedra on a 1 mm grid, which blockMesh (one flow) and snappyHexMesh (a flow
under a steel plate, both boxes on the grid) make too: the answers have to agree closely.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests import cgns_block, nastran_block
from tests.fluent_block import write_block

pytestmark = [pytest.mark.engine, pytest.mark.slow]

#: Oil: slow enough to be laminar in the 10 mm duct.
OIL = {
    "density": "1000 [kg/m^3]",
    "viscosity": "0.05 [Pa*s]",
    "specific_heat": "2000 [J/(kg*K)]",
    "thermal_conductivity": "0.6 [W/(m*K)]",
}
STEEL = {
    "density": "8000 [kg/m^3]",
    "specific_heat": "500 [J/(kg*K)]",
    "thermal_conductivity": "16 [W/(m*K)]",
}
IN = {"velocity": "0.1 [m/s]", "temperature": "300 [K]"}
OUT = {"pressure": "0 [Pa]", "backflow_temperature": "300 [K]"}
HOT = {"thermal": "temperature", "temperature": "350 [K]"}


def _session(tmp_path: Path, name: str) -> Any:  # Any: `Session`, imported once the home is set
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name=name, path=str(tmp_path / f"{name}.stokes"))
    return session


def _material(session: Any, name: str, kind: str, values: dict[str, str]) -> str:
    template = "liquid" if kind == "fluid" else "solid"
    made = session.execute("material.create", name=name, kind=kind, template=template)
    for key, value in values.items():
        session.execute("parameter.set", node=f"{made['path']}/{key}", name="value", value=value)
    return str(made["id"])


def _solved(session: Any, energy: bool) -> dict[str, float]:
    session.execute("mesh.generate", wait=True, force=True)
    results = session.execute("mesh.list")["results"]
    assert results[0]["state"] == "done", session.execute("mesh.status")
    chosen = {"engine": "of14.fluid"} if energy else {}
    values = {"energy": energy, "iterations": 3000, "residual_target": 1e-7}
    session.execute("solve.configure", **chosen, values=values)
    run = session.execute("run.start", wait=True)["run"]
    stream = dict(session.execute("results.streams", run=run)["streams"][0])
    print(f">> {results[0]['mesher']} {results[0]['cells']} cells", stream)
    return stream | {"cells": results[0]["cells"]}


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))


def _imported(session: Any, source: Path) -> dict[str, Any]:  # Any: JSON
    node = session.execute("geometry.import", path=str(source), wait=True)
    made = session.execute("mesh.use_zones", node=node["id"])
    return {entry["name"]: entry["id"] for entry in (*made["regions"], *made["boundaries"])}


@pytest.mark.parametrize("suffix", ["msh", "nas", "cgns"])
def test_a_flow_gives_the_same_pressure_drop_as_blockmesh(tmp_path: Path, suffix: str) -> None:
    source = tmp_path / f"duct.{suffix}"
    if suffix == "msh":
        write_block(source, (40, 10, 10), (0.04, 0.01, 0.01))
    elif suffix == "cgns":
        cgns_block.write_block(source, (40, 10, 10), (0.04, 0.01, 0.01))
    else:
        nastran_block.write_block(source, (40, 10, 10), (40.0, 10.0, 10.0), style="large")
    ours = _session(tmp_path, "file")
    ids = _imported(ours, source)
    ours.execute("region.set", region=ids["water"], material=_material(ours, "oil", "fluid", OIL))
    ours.execute("boundary.set", boundary=ids["inlet"], values={"velocity": "0.1 [m/s]"})
    found = _solved(ours, energy=False)

    theirs = _session(tmp_path, "block")
    built = theirs.execute(
        "cad.build",
        features=[
            {
                "name": "duct",
                "type": "box",
                "params": {"width": "40 [mm]", "height": "10 [mm]", "depth": "10 [mm]"},
            }
        ],
    )
    part = built["bodies"][0]["id"]
    oil = _material(theirs, "oil", "fluid", OIL)
    theirs.execute("region.create", name="water", kind="fluid", bodies=[part], material=oil)
    for at, kind, values in (
        ("x_min", "velocity_inlet", {"velocity": "0.1 [m/s]"}),
        ("x_max", "pressure_outlet", {}),
    ):
        side = theirs.execute("geometry.faces", part=part, where={"at": at})
        theirs.execute("boundary.assign", target=side["members"], kind=kind, values=values)
    theirs.execute(
        "mesh.configure",
        mesher="blockmesh",
        values={"domain_part": part, "base_size": "1 [mm]", "accept_unassigned": True},
    )
    expected = _solved(theirs, energy=False)
    assert found["cells"] == expected["cells"] == 4000
    assert found["pressure_drop"] == pytest.approx(expected["pressure_drop"], rel=1e-3)


@pytest.mark.parametrize("shadow", [False, True])
def test_heat_crosses_the_wall_of_an_imported_mesh(tmp_path: Path, shadow: bool) -> None:
    source = tmp_path / "plate.msh"
    write_block(source, (40, 10, 14), (0.04, 0.01, 0.014), solid_from=10, shadow=shadow)
    session = _session(tmp_path, "plate")
    ids = _imported(session, source)
    oil, steel = (
        _material(session, "oil", "fluid", OIL),
        _material(session, "steel", "solid", STEEL),
    )
    session.execute("region.set", region=ids["water"], material=oil)
    session.execute("region.set", region=ids["steel_plate"], material=steel)
    session.execute("boundary.set", boundary=ids["inlet"], values=IN)
    session.execute("boundary.set", boundary=ids["outlet"], values=OUT)
    session.execute("boundary.set", boundary=ids["heated_top"], values=HOT)
    stream = _solved(session, energy=True)
    assert stream["cells"] == 5600
    assert stream["mass_flow_out"] == pytest.approx(0.01, rel=1e-3)
    gained = stream["heat"]
    # A laminar thermal entrance on one wall (Leveque, the shear of a developed square duct), less
    # the plate's own resistance, gives 14.4 W; a 1 mm grid has under one cell in that layer, so it
    # reads low (11.7 W at 0.5 mm, 2026-12-26)
    assert gained == pytest.approx(10.38, rel=0.02)

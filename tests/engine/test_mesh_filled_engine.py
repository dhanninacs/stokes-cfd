"""A volume filled from a surface mesh, meshed and solved (ADR-0072).

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_mesh_filled_engine.py

It needs a StokesMesh with `fill`, and Gmsh; it is skipped without them.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

FILLS = {
    "poly_hexcore": {"hex", "poly"},
    "polyhedra": {"poly"},
    # A cube beside smaller ones or tetrahedra counts as a polyhedron, and in a pipe 12 cells across
    # every one of them can be
    "hexcore": {"tet", "prism"},
    "tetrahedra": {"tet", "prism"},
    "hexahedra": {"hex", "tet"},
}


@pytest.fixture
def session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    return Session()


def meshed(session: Any, ok: bool = True, **values: Any) -> Any:
    """The finished mesh's result node."""
    from stokes.errors import StokesError

    session.execute("mesh.configure", mesher="filled", values={"cores": 4, **values})
    try:
        session.execute("mesh.generate", wait=True, force=True)
    except StokesError as error:
        if "no StokesMesh that fills" in str(error):
            pytest.skip("this install's StokesMesh cannot fill from a surface mesh")
        raise
    status = session.execute("mesh.status")
    if "no StokesMesh that fills" in str(status):
        pytest.skip("this install's StokesMesh cannot fill from a surface mesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node is not None and (node.params["ok"] is True or not ok), node.params["quality"]
    return node


def oil_through_a_pipe(session: Any, length: str = "60 [mm]") -> str:
    """10 mm wide, Re = 10."""
    session.execute("project.new", name="filled")
    size = {"radius": "5 [mm]", "depth": length}
    pipe = [{"name": "pipe", "type": "cylinder", "params": size}]
    part = str(session.execute("cad.build", features=pipe)["bodies"][0]["id"])
    oil = session.execute("material.create", name="oil", kind="fluid", template="liquid")
    for name, value in (("density", "900 [kg/m^3]"), ("viscosity", "0.09 [Pa*s]")):
        session.execute("parameter.set", node=f"{oil['path']}/{name}", name="value", value=value)
    session.execute("region.create", name="flow", kind="fluid", bodies=[part], material="oil")
    taken = set()
    for name, at, kind in (
        ("inlet", "z_min", "velocity_inlet"),
        ("outlet", "z_max", "pressure_outlet"),
    ):
        face = session.execute("geometry.faces", part=part, where={"at": at})["members"]
        taken |= {f for m in face for f in m["faces"]}
        values = {"velocity": "0.1 [m/s]"} if name == "inlet" else {"pressure": "0 [Pa]"}
        session.execute("boundary.assign", target=face, kind=kind, name=name, values=values)
    faces = [f["id"] for f in session.execute("geometry.faces", part=part)["faces"]]
    wall = [{"part": part, "faces": [f for f in faces if f not in taken]}]
    session.execute("boundary.assign", target=wall, kind="wall", name="wall")
    return part


@pytest.mark.parametrize("fill", FILLS)
def test_a_pipe_loses_the_pressure_poiseuille_says(session: Any, fill: str) -> None:
    """A pipe of 60 mm less one of 30 mm: what is lost at the inlet, more or less of it by mesher
    (8 to 14 % of the whole with cfMesh's), is the same in both. The rest falls by 32 mu U / D^2.

    Polyhedra were within 0.1 % of that at 7,500 and at 41,000 cells. Tetrahedra read 9 to 11 % more
    with `Gauss linear` gradients, and 3 to 3.5 % with those they have now (`gradient_schemes`)."""
    drops, law = [], 0.0
    for length in (30, 60):
        part = oil_through_a_pipe(session, f"{length} [mm]")
        node = meshed(
            session,
            domain_part=part,
            volume_fill=fill,
            base_size="1.2 [mm]",
            surface_size="0.8 [mm]",
            layers=4,
            layer_mode="first_height",
            first_layer_height="0.1 [mm]",
        )
        kinds = {k for k, n in node.params["quality"]["cell_types"].items() if n}
        assert FILLS[fill] <= kinds, kinds
        session.execute("solve.configure", values={"iterations": 3000, "residual_target": 1e-6})
        run = session.execute("run.start", wait=True)["run"]
        stream = session.execute("results.streams", run=run)["streams"][0]
        drops.append(float(stream["pressure_drop"]))
        speed = stream["mass_flow_out"] / (3.141593 * 0.005**2)  # m3/s from this engine
        law = 32 * 0.09 * speed / 0.01**2 * 0.03
    lost = drops[1] - drops[0]
    print(f"pressure: {fill} {node.params['cells']} cells, {lost:.2f} Pa, law {law:.2f} Pa")
    if fill in ("polyhedra", "poly_hexcore"):
        assert lost == pytest.approx(law, rel=0.03)
    else:
        assert law < lost < 1.05 * law


def test_the_surface_mesh_can_be_looked_at_first(session: Any, tmp_path: Path) -> None:
    part = oil_through_a_pipe(session)
    node = meshed(session, ok=False, domain_part=part, base_size="1 [mm]", stop_after="surface")
    job = tmp_path / "agent" / "jobs" / str(node.params["job"])
    assert node.meta["preview"] == "surface"
    said = re.search(r'"triangles": (\d+)', (job / "log.checkSurface").read_text())
    boundary = (job / "constant/polyMesh/boundary").read_text()
    faces = sum(int(n) for n in re.findall(r"nFaces\s+(\d+)", boundary))
    assert said is not None and faces == int(said.group(1)) > 500


def test_the_shape_of_a_part_with_corners_is_kept(session: Any, tmp_path: Path) -> None:
    """A block with a square hole through it: inner and outer corners, layers on every wall."""
    session.execute("project.new", name="corners")
    size = {"width": "20 [mm]", "height": "20 [mm]", "depth": "10 [mm]"}
    hole = {"width": "8 [mm]", "height": "8 [mm]", "depth": "10 [mm]", "combine": "cut"}
    built = session.execute(
        "cad.build",
        features=[
            {"name": "block", "type": "box", "params": size},
            {"name": "hole", "type": "box", "params": hole},
        ],
    )
    values = {"domain_part": built["bodies"][-1]["id"], "accept_unassigned": True}
    node = meshed(session, base_size="1 [mm]", layers=3, volume_fill="poly_hexcore", **values)
    log = tmp_path / "agent/jobs" / str(node.params["job"])
    said = next(p for p in (log / "log.check", log / "log.checkMesh") if p.is_file()).read_text()
    volume = float(re.findall(r"Total volume = ([0-9.e-]+[0-9])", said)[0])
    print(f"cells: {node.params['cells']}, volume {volume:.6e}")
    assert volume == pytest.approx(10e-3 * (20e-3**2 - 8e-3**2), rel=1e-6)

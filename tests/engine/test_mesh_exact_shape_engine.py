"""A mesh against the exact shape: finer flats and the cells its curvature asks for (ADR-0070).

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 \\
        python -m pytest -q -s tests/engine/test_mesh_exact_shape_engine.py
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from tests.engine.ducts import check_log

pytestmark = [pytest.mark.engine, pytest.mark.slow]


def _meshed(session: Any, tmp_path: Path, ok: bool = True, **values: Any) -> tuple[Any, Any]:
    """The mesh as read off the disk, and its result node."""
    from stokes_agent.foamascii import read_mesh

    session.execute("mesh.configure", values=values)
    session.execute("mesh.generate", wait=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=40))
    node = session.require_project().find(status["path"])
    assert node is not None and (node.params["ok"] is True or not ok), node.params["quality"]
    return read_mesh(tmp_path / "agent" / "jobs" / str(node.params["job"])), node


def _body(session: Any, features: list[dict[str, Any]]) -> str:
    session.execute("project.new", name="exact")
    built = session.execute("cad.build", features=features)
    assert built["ok"], built
    return str(built["bodies"][0]["id"])


def test_finer_flats_make_a_rounder_pipe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A 20 mm pipe in 0.5 mm cells: how far its wall is from the true circle."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    import numpy as np

    from stokes.api import Session

    session = Session()
    size = {"radius": "10 [mm]", "depth": "10 [mm]"}
    part = _body(session, [{"name": "pipe", "type": "cylinder", "params": size}])
    settings = {"domain_part": part, "base_size": "1 [mm]", "surface_size": "0.5 [mm]"}
    session.execute("mesh.configure", mesher="cfmesh", values={"cores": 2, "layers": 0})
    settings["accept_unassigned"] = True

    def off(mesh: Any) -> float:
        """The largest distance of a point on the round wall from the circle."""
        patch = mesh.patches[0]
        faces = mesh.faces[patch.start : patch.start + patch.size]
        p = mesh.points[sorted({int(k) for face in faces for k in face if k >= 0})]
        side = p[np.abs(p[:, 2] - p[:, 2].mean()) < 0.004]
        return float(np.abs(np.hypot(side[:, 0], side[:, 1]) - 0.01).max())

    coarse, before = _meshed(session, tmp_path, **settings)
    session.execute("geometry.surface_detail", nodes=[part], detail="finest")
    fine, after = _meshed(session, tmp_path)
    assert after.params["job"] != before.params["job"], "a finer surface is another mesh"
    print(f"off the circle: {1e6 * off(coarse):.2f} um, then {1e6 * off(fine):.2f} um")
    assert off(fine) < 0.25 * off(coarse)


def test_the_exact_shape_puts_the_cells_at_a_blades_nose(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A NACA 0012 section of 100 mm in 4 mm cells, 15 degrees to a cell: small at the nose, and
    with fewer cells than its triangles ask for (3,524 against 9,786, 2026-12-26), whose edges
    along the nearly flat sides look like bends."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    import numpy as np

    from stokes.api import Session

    session = Session()
    wing = {"naca": "0012", "chord": "100 [mm]", "depth": "10 [mm]"}
    part = _body(session, [{"name": "blade", "type": "wing", "params": wing}])
    session.execute("mesh.configure", mesher="cfmesh", values={"cores": 2, "layers": 0})
    counts = {}
    for source in ("triangles", "exact"):
        mesh, _node = _meshed(
            session,
            tmp_path,
            domain_part=part,
            base_size="4 [mm]",
            surface_size="4 [mm]",
            curvature_angle=15.0,
            curvature_source=source,
            smallest_size="0.2 [mm]",
            accept_unassigned=True,
        )
        x = mesh.points[:, 0]
        nose = np.unique(np.round(1e6 * mesh.points[x < x.min() + 0.0016][:, 1], 1))
        counts[source] = (mesh.cells, len(nose))
    print(f"cells and points round the nose: {counts}")
    assert counts["exact"][0] < 0.6 * counts["triangles"][0]
    assert counts["exact"][1] >= 7, "a half turn at 15 degrees a cell"


def test_a_dented_face_is_not_meshed_as_corners(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 40 mm block read from an STL, its top scanned with bumps: tetrahedra held to every sharp
    edge, with the bumps left out by their length, and with that wall's edges smoothed out."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session
    from stokes.geometry.store import GeometryStore

    n, dents = 40, {(5 + 7 * k % 31, 5 + 11 * k % 31) for k in range(10)}

    def top(i: int, j: int) -> tuple[float, float, float]:
        return float(i), float(j), 20.0 + (0.72 if (i, j) in dents else 0.0)

    rim = [(i, 0) for i in range(n)] + [(n, i) for i in range(n)]
    rim += [(n - i, n) for i in range(n)] + [(0, n - i) for i in range(n)]
    faces = []
    for i in range(n):
        for j in range(n):
            a, b, c, d = top(i, j), top(i + 1, j), top(i + 1, j + 1), top(i, j + 1)
            faces += [(a, b, c), (a, c, d)]
    for k, (x, y) in enumerate(rim):
        u, v = rim[(k + 1) % len(rim)]
        faces += [((x, y, 0), (u, v, 0), (u, v, 20)), ((x, y, 0), (u, v, 20), (x, y, 20))]
        faces.append(((n / 2, n / 2, 0), (u, v, 0), (x, y, 0)))
    lines = ["solid block"]
    for face in faces:
        lines += ["facet normal 0 0 0", "outer loop"]
        lines += [f"vertex {p[0]:g} {p[1]:g} {p[2]:g}" for p in face]
        lines += ["endloop", "endfacet"]
    source = tmp_path / "block.stl"
    source.write_text("\n".join([*lines, "endsolid block"]), encoding="ascii")

    session = Session()
    session.execute("project.new", name="cast")
    session.execute("geometry.import", path=str(source), units="mm")
    assert GeometryStore.of(session).wait(timeout=120)
    part = session.require_project().get("/geometry/parts/block").id
    sides = session.execute("geometry.faces", part=part)["faces"]
    flat = [f["id"] for f in sides if f["area"] > 5e-4 and f["centroid"][2] < 0.0199]
    cast = [f["id"] for f in sides if f["id"] not in flat]
    walls = {}
    for name, ids in (("walls", flat), ("cast", cast)):
        made = session.execute(
            "boundary.assign", target=[{"part": part, "faces": ids}], kind="wall", name=name
        )
        walls[name] = made["boundary"]["id"]
    session.execute("mesh.configure", mesher="cfmesh_tet", values={"cores": 2, "layers": 0})
    settings = {"domain_part": part, "base_size": "1.2 [mm]", "mark_edges": True}
    worst = {}
    for name, shortest, inside in (
        ("all", "0 [mm]", "keep"),
        ("long", "16 [mm]", "keep"),
        ("smooth", "0 [mm]", "smooth"),
    ):
        session.execute("parameter.set", node=walls["cast"], name="sharp_edges", value=inside)
        # Held to every one, the mesh is past the limits Stokes judges it by
        _mesh, node = _meshed(
            session, tmp_path, ok=name != "all", **settings, shortest_edge=shortest
        )
        worst[name] = float(node.params["quality"]["max_non_ortho"])
    print(f"worst non-orthogonality: {worst}")
    # 74.7 degrees with every edge, 60.7 without the bumps' (2026-12-26)
    assert max(worst["long"], worst["smooth"]) < 65 < 70 < worst["all"]


def test_a_structured_pipe_loses_the_pressure_poiseuille_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 10 mm pipe, 60 mm long, on a square core in a ring with cells growing from its wall, with
    slow oil through it: past the entrance the pressure falls by 32 mu U / D^2 a metre."""
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    size = {"radius": "5 [mm]", "depth": "60 [mm]"}
    part = _body(session, [{"name": "pipe", "type": "cylinder", "params": size}])
    oil = session.execute("material.create", name="oil", kind="fluid", template="liquid")
    for name, value in (("density", "900 [kg/m^3]"), ("viscosity", "0.09 [Pa*s]")):
        session.execute("parameter.set", node=f"{oil['path']}/{name}", name="value", value=value)
    session.execute("region.create", name="flow", kind="fluid", bodies=[part], material="oil")
    ends = {}
    for name, at, kind in (
        ("inlet", "z_min", "velocity_inlet"),
        ("outlet", "z_max", "pressure_outlet"),
    ):
        face = session.execute("geometry.faces", part=part, where={"at": at})
        ends[name] = face["members"]
        values = {"velocity": "0.1 [m/s]"} if name == "inlet" else {"pressure": "0 [Pa]"}
        session.execute("boundary.assign", target=ends[name], kind=kind, name=name, values=values)
    taken = {f for member in ends.values() for m in member for f in m["faces"]}
    rest = [
        f["id"]
        for f in session.execute("geometry.faces", part=part)["faces"]
        if f["id"] not in taken
    ]
    wall = [{"part": part, "faces": rest}]
    session.execute("boundary.assign", target=wall, kind="wall", name="wall")
    session.execute("mesh.configure", mesher="structured", values={"cores": 2})
    mesh, node = _meshed(
        session,
        tmp_path,
        domain_part=part,
        base_size="0.8 [mm]",
        layers=3,
        along_size="1.5 [mm]",
    )
    quality = node.params["quality"]
    assert {k for k, n in quality["cell_types"].items() if n} == {"hex"}
    assert float(quality["max_non_ortho"]) < 30
    session.execute("solve.configure", values={"iterations": 2000, "residual_target": 1e-6})
    run = session.execute("run.start", wait=True)["run"]
    stream = session.execute("results.streams", run=run)["streams"][0]
    # Re = 10: the entrance adds its own loss, about 2.0 rho U^2 / 2 (fully developed long before)
    speed = stream["mass_flow_out"] / (3.141593 * 0.005**2)  # m3/s from this engine
    law = 32 * 0.09 * speed / 0.01**2 * 0.06
    print(f"{mesh.cells} cells, {stream['pressure_drop']:.1f} Pa, Poiseuille {law:.1f} Pa")
    assert law < stream["pressure_drop"] < 1.12 * law


def test_the_mesh_follows_a_line_drawn_on_a_flat_face(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A round heater of 7.3 mm marked on a flat floor: no edge is sharp there, and yet the cells
    end on its rim, because it is a boundary of its own."""
    import numpy as np

    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session
    from stokes_agent.foamascii import read_mesh

    session = Session()
    session.execute("project.new", name="heater")
    block = {"width": "20 [mm]", "height": "20 [mm]", "depth": "8 [mm]"}
    spot = {"profile": "circle", "radius": "3.65 [mm]"}
    built = session.execute(
        "cad.build",
        features=[
            {"name": "block", "type": "box", "params": block},
            {"name": "heater", "type": "patch", "params": spot},
        ],
    )
    part = built["bodies"][-1]["id"]
    floor = session.execute("geometry.faces", part=part, where={"at": "z_min"})
    assert floor["count"] == 2, floor
    smallest = min(floor["faces"], key=lambda f: f["area"])["id"]
    members = [{"part": part, "faces": [smallest]}]
    session.execute("boundary.assign", target=members, kind="wall", name="heater")
    values = {"domain_part": part, "base_size": "1 [mm]", "accept_unassigned": True}
    session.execute("mesh.configure", mesher="cfmesh", values={**values, "mark_edges": True})
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", status
    node = session.require_project().find(status["path"])
    assert node is not None
    mesh = read_mesh(tmp_path / "agent/jobs" / str(node.params["job"]))
    patch = mesh.patch("heater")
    points = np.asarray(mesh.points)
    faces = [mesh.faces[f] for f in range(patch.start, patch.start + patch.size)]
    edges: dict[tuple[int, int], int] = {}
    for face in faces:
        for a, b in zip(face, [*face[1:], face[0]], strict=True):
            edges[min(a, b), max(a, b)] = edges.get((min(a, b), max(a, b)), 0) + 1
    rim = points[sorted({p for edge, n in edges.items() if n == 1 for p in edge})]
    radii = 1e3 * np.hypot(rim[:, 0], rim[:, 1])
    print(f"{len(rim)} points on the rim, radius {radii.min():.4f} to {radii.max():.4f} mm")
    assert len(rim) >= 16 and np.abs(rim[:, 2]).max() < 1e-8
    assert np.abs(radii - 3.65).max() < 0.02


def test_an_orifice_is_one_structured_mesh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pipe of 20 mm with a plate of 5 mm whose hole is 10 mm wide: hexahedra only, thin ones at
    the pipe, at the hole and at both sides of the plate."""
    import math

    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", name="orifice")
    pieces = [("before", 10, 30, 0), ("hole", 5, 5, 30), ("after", 10, 40, 35)]
    built = session.execute(
        "cad.build",
        features=[
            {
                "name": name,
                "type": "cylinder",
                "params": {
                    "radius": f"{radius} [mm]",
                    "depth": f"{length} [mm]",
                    "origin": ["0 [mm]", "0 [mm]", f"{start} [mm]"],
                    **({"combine": "join"} if start else {}),
                },
            }
            for name, radius, length, start in pieces
        ],
    )
    part = built["bodies"][-1]["id"]
    for name, at, kind in (
        ("inlet", "z_min", "velocity_inlet"),
        ("outlet", "z_max", "pressure_outlet"),
    ):
        face = session.execute("geometry.faces", part=part, where={"at": at})["members"]
        session.execute("boundary.assign", target=face, kind=kind, name=name)
    values = {
        "domain_part": part,
        "base_size": "1.5 [mm]",
        "accept_unassigned": True,
        "layers": 4,
        "layer_mode": "first_height",
        "first_layer_height": "0.2 [mm]",
    }
    session.execute("mesh.configure", mesher="structured", values=values)
    session.execute("mesh.generate", wait=True, force=True)
    status = session.execute("mesh.status")
    if "StokesMesh" in str(status):
        pytest.skip("this install has no StokesMesh")
    assert status["state"] == "done", (status, session.execute("mesh.log", lines=20))
    node = session.require_project().find(status["path"])
    assert node is not None and node.params["ok"] is True
    kinds = {k: n for k, n in node.params["quality"]["cell_types"].items() if n}
    print(f"cells: {kinds}, worst angle {node.params['quality']['max_non_ortho']}")
    assert set(kinds) == {"hex"}
    said = check_log(tmp_path / "agent/jobs" / str(node.params["job"]))
    volume = float(re.findall(r"Total volume = ([0-9.e-]+[0-9])", said)[0])
    exact = math.pi * 1e-9 * (100 * 70 + 25 * 5)
    assert volume == pytest.approx(exact, rel=0.01)

"""Two fluids with a free surface through Stokes' commands, against a tank at rest and a
measured dam break (ADR-0059).

    STOKES_ENGINE_TESTS=1 STOKES_FREE_SURFACE_HOST=local STOKES_FOAMWIN_ENV=<of14-env.ps1> \\
        python -m pytest -q tests/engine/test_free_surface_engine.py

**The dam break's numbers are printed ones, not digitised**: J. C. Martin and W. J. Moyce, "An
experimental study of the collapse of liquid columns on a rigid horizontal plane", Phil. Trans. R.
Soc. Lond. A 244 (1952) 312-324, Table 2 (p. 317), rectangular section, n2 = 2, a = 2 1/4 in, the
column of means: the front's distance Z = z/a against T = n t sqrt(g/a). Transcribed by eye from the
scanned page; to be checked by a person. The authors shifted every record in time so that T = 1.19
at Z = 1.44, because the moment the dam gave way was not known, and the comparison does the same.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

HOST = os.environ.get("STOKES_FREE_SURFACE_HOST", "")
needs_host = pytest.mark.skipif(
    not (HOST.startswith("wsl:") or HOST == "local"),
    reason="set STOKES_FREE_SURFACE_HOST=wsl:<distro> or local",
)
MARTIN_MOYCE = (
    (1.67, 1.43),
    (1.89, 1.63),
    (2.11, 1.83),
    (2.33, 1.98),
    (2.56, 2.20),
    (2.78, 2.32),
    (3.00, 2.51),
    (3.22, 2.65),
    (3.44, 2.83),
    (3.67, 2.97),
    (3.89, 3.11),
    (4.11, 3.33),
    (5.00, 4.02),
)
NORMALISED_AT = (1.44, 1.19)
G = 9.81


def tank(
    tmp_path: Path, size: tuple[float, float], cell: float, *, top: str, fill: dict[str, Any]
) -> Any:
    """A 2D tank of water and air, gravity down y, meshed with blockMesh; ``top`` is its lid."""
    from stokes.api import Session
    from stokes.geometry.store import GeometryStore
    from tools.e2e_support import _output_part, _ranges

    session = Session()
    session.execute("project.new", path=str(tmp_path / "tank"), name="tank")
    box = {"shape": "box", "size": [*size, cell], "position": [0, 0, 0]}
    part = _output_part(
        session, session.execute("operation.create", type="primitive", params=box, wait=True)
    )
    mesh = GeometryStore.of(session).mesh(part)
    assert mesh is not None
    sides: dict[str, list[int]] = {"tank": [], "lid": []}
    for solid in mesh.solids:
        points = np.asarray(solid.positions, dtype="float64").reshape(-1, 3)
        corners = np.asarray(solid.indices).reshape(-1, 3)
        ids = np.asarray(solid.face_ids)
        for face in {int(f) for f in ids}:
            x, y, _z = points[np.unique(corners[ids == face])].mean(axis=0)
            if abs(y - size[1]) < 1e-6:
                sides["lid"].append(face)
            elif min(abs(x), abs(x - size[0]), abs(y)) < 1e-6:
                sides["tank"].append(face)
    for name, kind in (("tank", "wall"), ("lid", top)):
        members = [{"part": part, "faces": _ranges(sorted(sides[name]))}]
        tag = session.execute("tag.create", name=name, kind="boundary", members=members)["id"]
        session.execute("boundary.assign", target=tag, kind=kind, values={})
    water = session.execute("material.add_from_library", fluid="water_liquid")
    air = session.execute("material.add_from_library", fluid="air")
    session.execute("region.assign", target=part, material=water["id"], name="fluid")
    session.execute(
        "mesh.configure",
        mesher="blockmesh",
        values={
            "domain": "part",
            "domain_part": part,
            "base_size": cell,
            "two_d": "planar",
            "plane": "xy",
            "host": HOST,
        },
    )
    session.execute("mesh.generate", wait=True)
    session.execute("fluids.free_surface", second_fluid=air["id"], gravity=[0, -G, 0], fill=fill)
    return session


def solve(session: Any, **values: Any) -> str:
    from stokes.run.store import RunStore

    session.execute("solve.configure", values={"host": HOST, **values})
    run = str(session.execute("run.start", wait=True)["run"])
    record = RunStore.of(session).status(run)
    assert record["state"] == "done", record
    return run


def at_time(session: Any, run: str, time: float) -> None:
    from stokes.run.store import RunStore

    RunStore.of(session).select_time(run, time)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    return tmp_path


@needs_host
def test_a_tank_at_rest_stays_at_rest(home: Path) -> None:
    """The pressure difference over the tank is the weight of the two columns and nothing moves."""
    cell = 0.0025
    session = tank(home, (0.1, 0.1), cell, top="wall", fill={"shape": "level", "level": 0.05})
    run = solve(session, end_time=1.0, delta_t=1e-3, write_time=0.5)
    status = session.execute("fluids.status")
    level = session.execute("results.liquid_level", run=run, point=[0.05, 0.05, 0.0])["level"]
    assert level == pytest.approx(0.05, abs=0.5 * cell)  # whole cells are filled
    heavy, light = status["heavier"]["density"], status["lighter"]["density"]
    weight = G * (heavy * level + light * (0.1 - level))
    fields = {f["name"]: f for f in session.execute("run.fields", run=run)["fields"]}
    span = fields["p"]["volume"]["max"] - fields["p"]["volume"]["min"]
    # The volume range is over cell centres and points: at most half a cell short at each end.
    assert weight * (1 - cell / level) < span < weight * 1.005
    assert fields["U_mag"]["max"] < 5e-3
    assert abs(session.execute("run.phase_volume", run=run)["percent"]) < 1e-3


@needs_host
def test_a_dam_break_runs_out_as_martin_and_moyce_measured(home: Path) -> None:
    a = 2.25 * 0.0254
    fill = {"shape": "box", "centre": [a / 2, a, 0], "size": [a, 2 * a, 1]}
    session = tank(home, (6 * a, 2.5 * a), a / 20, top="pressure_outlet", fill=fill)
    run = solve(session, end_time=0.24, delta_t=1e-4, write_time=0.01)
    assert abs(session.execute("run.phase_volume", run=run)["percent"]) < 1e-2

    times, fronts = [], []
    written = [t for t in session.execute("run.fields", run=run)["times"] if t > 0]
    for time in written:
        at_time(session, run, time)
        times.append(math.sqrt(2) * time * math.sqrt(G / a))
        fronts.append(front(session, run) / a)
    assert np.all(np.diff(fronts) > 0)
    z0, t0 = NORMALISED_AT
    shift = t0 - float(np.interp(z0, fronts, times))
    for z, measured in MARTIN_MOYCE:
        computed = float(np.interp(z, fronts, times)) + shift
        assert computed == pytest.approx(measured, rel=0.07), z


def front(session: Any, run: str) -> float:
    """How far along x the floor is wet: the free surface's greatest x."""
    from stokes.run.fields import slice_arrays
    from stokes.run.store import RunStore

    store = RunStore.of(session)
    loaded = store.iso_artifact_for(store.iso_request(run, "alpha.heavy", 0.5))
    assert loaded is not None
    positions, _triangles, _edges = slice_arrays(*loaded)
    return float(np.asarray(positions)[:, 0].max())

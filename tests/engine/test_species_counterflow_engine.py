"""A hydrogen/air counter-flow flame through Stokes' commands, pre to post (ADR-0052).

    STOKES_ENGINE_TESTS=1 STOKES_SPECIES_HOST=local STOKES_FOAMWIN_ENV=<of14-env.ps1> \\
        python -m pytest -q tests/engine/test_species_counterflow_engine.py
    STOKES_ENGINE_TESTS=1 STOKES_SPECIES_HOST=wsl:Ubuntu-24.04 python -m pytest -q ...

A 20 mm x 20 mm plane box in 2D: pure hydrogen enters at x min, air at x max, both at 0.1 m/s and
300 K, and leaves through the two y sides. The box starts as air at 2000 K, so the mixing layer
ignites at once (the same arrangement as OpenFOAM's own counter-flow tutorials, built here from a
primitive and the public Cantera `h2o2` mechanism). The test checks the whole path: the mechanism
is converted in the materials worker, staged, run through `chemkinToFoam` as the job's first step,
solved by `multicomponentFluid`, its species residual folded into "Yi", and its species fields
reach the results catalogue with their values. The flame must stay hot and make water.

Needs a host whose OpenFOAM 14 has `chemkinToFoam` and `multicomponentFluid` (any FoamWin, or
Linux/WSL). Skips without `STOKES_SPECIES_HOST`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytestmark = [pytest.mark.engine, pytest.mark.slow]

HOST = os.environ.get("STOKES_SPECIES_HOST", "")


def _faces(session: Any, part: str) -> dict[str, list[int]]:
    """The box's faces by side: fuel (x min), air (x max), z sides, outlets (y)."""
    from stokes.geometry.store import GeometryStore

    mesh = GeometryStore.of(session).mesh(part)
    assert mesh is not None
    pos, idx, fid, off = [], [], [], 0
    for solid in mesh.solids:
        p = np.asarray(solid.positions, dtype="float64")
        pos.append(p)
        idx.append(np.asarray(solid.indices) + off)
        fid.append(np.asarray(solid.face_ids))
        off += len(p)
    verts, corners, faces = np.concatenate(pos), np.concatenate(idx), np.concatenate(fid)
    lo, hi = verts.min(axis=0), verts.max(axis=0)
    tol = 1e-6 * float(np.linalg.norm(hi - lo))
    out: dict[str, list[int]] = {"fuel": [], "air": [], "z": [], "outlet": []}
    for face in sorted({int(f) for f in faces}):
        centre = verts[np.unique(corners[faces == face])].mean(axis=0)
        if abs(centre[0] - lo[0]) <= tol:
            out["fuel"].append(face)
        elif abs(centre[0] - hi[0]) <= tol:
            out["air"].append(face)
        elif abs(centre[2] - lo[2]) <= tol or abs(centre[2] - hi[2]) <= tol:
            out["z"].append(face)
        else:
            out["outlet"].append(face)
    return out


@pytest.mark.skipif(
    not (HOST.startswith("wsl:") or HOST == "local"),
    reason="set STOKES_SPECIES_HOST=wsl:<distro> or local",
)
def test_a_hydrogen_counterflow_flame_burns_and_reaches_the_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOKES_HOME", str(tmp_path / "home"))
    if HOST == "local":
        monkeypatch.setenv("STOKES_AGENT_HOME", str(tmp_path / "agent"))
    from stokes.api import Session

    session = Session()
    session.execute("project.new", path=str(tmp_path / "flame"), name="flame")
    created = session.execute(
        "operation.create",
        type="primitive",
        params={
            "shape": "box",
            "size": ["20 [mm]", "20 [mm]", "1 [mm]"],
            "position": ["0 [mm]", "0 [mm]", "0 [mm]"],
        },
        wait=True,
    )
    from tools.e2e_support import _output_part, _ranges

    part = _output_part(session, created)
    faces = _faces(session, part)
    inflow = {"velocity": "0.1 [m/s]", "temperature": "300 [K]"}
    for name, kind, values in (
        ("fuel", "velocity_inlet", {**inflow, "composition": "H2: 1"}),
        ("air", "velocity_inlet", {**inflow, "composition": "O2: 0.21, N2: 0.79"}),
        (
            "outlet",
            "pressure_outlet",
            # Gauge, as every boundary pressure: 0 is the operating pressure (1 atm).
            {"pressure": "0 [Pa]", "backflow_temperature": "300 [K]"},
        ),
    ):
        tag = session.execute(
            "tag.create",
            name=name,
            members=[{"part": part, "faces": _ranges(faces[name])}],
            kind="boundary",
        )["id"]
        session.execute("boundary.assign", target=tag, kind=kind, values=values)
    material = session.execute("material.create", name="gas", kind="fluid", template="gas")
    session.execute("region.assign", target=part, material=material["id"], name="fluid")

    session.execute(
        "mesh.configure",
        mesher="blockmesh",
        values={
            "domain": "part",
            "domain_part": part,
            "base_size": "0.5 [mm]",
            "two_d": "planar",
            "plane": "xy",
            "host": HOST,
        },
    )
    session.execute("mesh.generate", wait=True)
    assert session.execute("mesh.status")["state"] == "done"

    mechanism = session.execute("species.mechanism", source="h2o2")
    assert "H2O" in mechanism["species"] and "N2" in mechanism["species"]
    session.execute(
        "solve.configure",
        engine="of14.multicomponentFluid",
        values={
            "mechanism": "h2o2",
            "composition_basis": "mole",
            "initial_composition": "O2: 0.21, N2: 0.79",
            "initial_temperature": "2000 [K]",
            "transient": True,
            "delta_t": "1e-6 [s]",
            "adjustable_time_step": True,
            "max_courant": 0.4,
            "end_time": "0.005 [s]",
            "write_time": "0.0025 [s]",
            "host": HOST,
        },
    )
    started = session.execute("run.start", wait=True)
    from stokes.run.store import RunStore

    record = RunStore.of(session).status(started["run"])
    assert record["state"] == "done", record

    residuals = session.execute("run.residuals", run=started["run"])
    assert "Yi" in (residuals.get("fields") or {}), sorted(residuals.get("fields") or {})

    status = session.execute("run.fields", run=started["run"])
    fields = {str(entry["name"]): entry for entry in status["fields"]}
    assert {"H2", "O2", "H2O", "N2", "T"} <= set(fields), sorted(fields)
    assert float(fields["T"]["max"]) > 2000.0, fields["T"]
    assert float(fields["H2O"]["max"]) > 0.05, fields["H2O"]
    assert fields["H2O"]["units"] == "1", fields["H2O"]

    variables = session.execute("results.variables", run=started["run"])
    by_name = {v["name"]: v for v in variables["variables"]}
    assert by_name["H2O"]["group"] == "Species", by_name["H2O"]
    assert by_name["H2O"]["units"] == "1", by_name["H2O"]

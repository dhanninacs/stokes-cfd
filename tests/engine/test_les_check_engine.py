"""Whether a mesh is fine enough for an LES, on the real solver: a turbulent duct solved steadily,
the mesh refined where its eddies ask for it, and a few steps of an LES that say what it resolved.

    STOKES_FOAMWIN_ENV=<of14-env.ps1> STOKES_ENGINE_TESTS=1 pytest -q <this file>
"""

from __future__ import annotations

from pathlib import Path

import pytest

from stokes.api import Session
from tests.engine import test_monitors_engine as monitors

pytestmark = pytest.mark.engine


def offered(session: Session) -> set[str]:
    found = session.execute("results.variables")["variables"]
    return {v["name"] for v in found if v["available"]}


def test_a_mesh_is_checked_refined_and_checked_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(monitors, "SPEED", 20.0)
    session = monitors.duct(tmp_path, monkeypatch, turbulence="kOmegaSST", iterations=150)

    session.execute("mesh.configure", mesher="cfmesh", values={"base_size": "2 [mm]"})
    session.execute("mesh.generate", wait=True)
    session.execute("run.start", wait=True)
    first = session.execute("results.les_check", wait=True, smallest="0.5 [mm]")
    assert first["kind"] == "before" and 0.0 <= first["share"] < 0.9
    assert first["cells_needed"] > 2 * first["cells"]
    assert "eddyCells" in offered(session)

    step = first["next"][0]
    session.execute(step["command"], **step["params"])
    session.execute("mesh.generate", wait=True)
    session.execute("run.start", wait=True, start_from=first["run"])
    second = session.execute("results.les_check", wait=True, smallest="0.5 [mm]")
    print(first["says"], second["says"])
    # Cells are halved and no less, so the mesh has somewhat more than the sum foretold
    assert 0.9 < second["cells"] / first["cells_needed"] < 1.5
    assert second["share"] > first["share"] and second["mean"] > 1.7 * first["mean"]

    values = {"turbulence": "WALE", "transient": True, "delta_t": 1e-5, "end_time": 4e-4}
    session.execute("solve.configure", values={**values, "time_average": True})
    session.execute("run.start", wait=True, start_from=second["run"])
    last = session.execute("results.les_check", wait=True)
    print(last["says"])
    assert last["kind"] == "after" and 0.0 < last["mean"] <= 1.0
    assert "resolvedShare" in offered(session)

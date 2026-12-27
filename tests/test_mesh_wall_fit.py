"""First-layer heights from a run's wall shear (`stokes.mesh.wall_fit`); the real thing is in
`tests/engine/test_mesh_fit_engine.py`."""

from __future__ import annotations

import numpy as np
import pytest

from stokes.api import Session
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.wall_fit import fit


def test_the_height_follows_from_the_friction_velocity() -> None:
    """u_tau = 0.05 m/s in water: y+ 1 is a centre at 20 um, so a cell of 40 um."""
    shear, areas = np.full(10, 0.05**2), np.ones(10)
    found = fit(np.full(10, 7.0), shear, areas, target=1.0, nu=1e-6)
    assert found is not None
    assert found.friction_velocity == pytest.approx(0.05)
    assert found.first_height == pytest.approx(40e-6)
    assert found.y_plus_mean == found.y_plus_high == 7.0


def test_resolving_goes_by_the_high_shear_and_wall_functions_by_the_mean() -> None:
    """A tenth of the wall has three times the friction velocity."""
    shear = np.where(np.arange(100) < 10, 0.09, 0.01)
    y_plus = np.sqrt(shear) * 100
    fine = fit(y_plus, shear, np.ones(100), target=1.0, nu=1e-6)
    coarse = fit(y_plus, shear, np.ones(100), target=50.0, nu=1e-6)
    assert fine is not None and coarse is not None
    assert fine.friction_velocity == pytest.approx(0.3)
    assert coarse.friction_velocity == pytest.approx(0.12)
    # The same faces, but the fast ones are too small to matter
    small = fit(y_plus, shear, np.where(shear > 0.05, 0.01, 1.0), target=1.0, nu=1e-6)
    assert small is not None and small.friction_velocity == pytest.approx(0.1)


def test_a_wall_without_flow_has_no_height() -> None:
    assert fit(np.zeros(3), np.zeros(3), np.ones(3), target=1.0, nu=1e-6) is None
    nothing = np.array([np.nan])
    assert fit(nothing, nothing, np.ones(1), target=1.0, nu=1e-6) is None


def test_the_command_needs_a_mesh_and_a_run() -> None:
    session = Session()
    session.execute("project.new", name="p")
    with pytest.raises(MeshInvalid, match="mesh and solve first"):
        session.execute("mesh.fit_layers", y_plus=1)
    session.execute("mesh.configure", mesher="cfmesh", values={"layers": 3})
    with pytest.raises(MeshInvalid, match="to 500; got 0"):
        session.execute("mesh.fit_layers", y_plus=0)
    # A journal has the heights, and needs no run
    session.execute("mesh.fit_layers", y_plus=1, heights={"all": 2e-5})
    settings = session.require_project().get("/mesh/settings").params
    assert settings["first_layer_height"].value == pytest.approx(2e-5)
    assert settings["layer_mode"] == "first_height"
    session.execute("history.undo")
    assert session.require_project().get("/mesh/settings").params["layer_mode"] != "first_height"

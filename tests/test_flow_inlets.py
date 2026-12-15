"""Volumetric-flow inlets, and the walls a conjugate case couples by itself (user requests)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from stokes.api import Session
from stokes.compile.of14.boundaries import validate_patch, velocity_field
from stokes.compile.snapshot import PatchCondition
from stokes.llm.bench import add_duct
from stokes.run.errors import SolveInvalid
from stokes.run.snapshot import _patches, mean_speed
from tests.selection_support import add_part, cube, new_session, part

STATUS = {"patch_types": {"inlet": "patch"}, "patches": ["inlet"]}


@pytest.fixture
def duct(tmp_path: Path) -> Session:
    """A 0.05 x 0.05 m duct with a volumetric-flow inlet of 9 m3/h: 1 m/s."""
    session = new_session(tmp_path)
    add_duct(session)
    session.execute(
        "boundary.assign",
        target=[{"part": "duct", "faces": [0]}],
        kind="volume_flow_inlet",
        name="inlet",
        values={"volume_flow": "9 [m**3/h]"},
    )
    return session


def _node(session: Session) -> Any:
    return next(n for n in session.require_project().nodes() if n.type == "boundary")


def test_the_speed_is_the_flow_over_the_area(duct: Session) -> None:
    assert mean_speed(duct, _node(duct), "inlet") == pytest.approx(1.0, rel=1e-4)
    [inlet] = _patches(duct, duct.require_project(), STATUS)
    assert inlet.kind == "velocity_inlet"
    assert inlet.velocity == pytest.approx((1.0, 0.0, 0.0), rel=1e-4, abs=1e-9)
    assert inlet.volume_flow == pytest.approx(0.0025)
    [speed_only] = _patches(duct, duct.require_project(), STATUS, exact_flow=False)
    assert speed_only.volume_flow is None and speed_only.velocity == inlet.velocity


def test_the_inlet_carries_its_turbulence_and_temperature(duct: Session) -> None:
    [inlet] = _patches(duct, duct.require_project(), STATUS, energy=True, turbulence=True)
    assert inlet.turbulence_mode and inlet.thermal == "fixedValue" and inlet.temperature


def test_openfoam_gets_the_flow_itself() -> None:
    inlet = PatchCondition(
        "inlet", "patch", "velocity_inlet", velocity=(1.0, 0.0, 0.0), volume_flow=0.0025
    )
    validate_patch(inlet, 1.0)
    text = str(velocity_field(inlet))
    assert "flowRateInletVelocity" in text and "volumetricFlowRate" in text and "0.0025" in text


def test_a_flow_of_zero_is_refused_by_name(duct: Session) -> None:
    node = _node(duct)
    node.params["volume_flow"] = 0.0
    with pytest.raises(SolveInvalid, match="'inlet' needs a volumetric flow above zero"):
        mean_speed(duct, node, "inlet")


def _conjugate(tmp_path: Path) -> tuple[Session, str, str]:
    """A fluid cube and a solid cube touching on one face, each in its own region."""
    session = new_session(tmp_path)
    fluid = add_part(session, "fluid_body", part(cube(0.01, name="fluid_body")))
    solid = add_part(session, "plate", part(cube(0.01, (0.01, 0.0, 0.0), name="plate")))
    session.execute("region.create", name="water", kind="fluid", bodies=[fluid])
    session.execute("region.create", name="metal", kind="solid", bodies=[solid])
    session.execute(
        "mesh.configure",
        mesher="snappy",
        values={"domain": "part", "domain_part": fluid, "base_size": "1 [mm]"},
    )
    return session, fluid, solid


def test_a_wall_shared_with_a_solid_is_not_unassigned(tmp_path: Path) -> None:
    session, fluid, solid = _conjugate(tmp_path)
    entries = {p["part"]: p for p in session.execute("boundary.uncovered")["parts"]}
    assert entries[fluid]["shared"] == [{"with": "plate", "faces": 1, "ranges": [[1, 1]]}]
    assert entries[fluid]["faces"] == 5 and [1, 1] not in entries[fluid]["ranges"]
    assert entries[solid]["shared"] == [{"with": "fluid_body", "faces": 1, "ranges": [[0, 0]]}]


def test_one_body_shares_nothing(duct: Session) -> None:
    [entry] = duct.execute("boundary.uncovered", part="duct")["parts"]
    assert entry["shared"] == [] and entry["faces"] == 5

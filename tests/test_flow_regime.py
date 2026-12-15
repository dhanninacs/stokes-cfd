"""`solve.flow_regime` and what it is made of: the numbers against cases worked by hand, the wetted
perimeter on a square and a circle, and the command on a duct (owner's request: the Reynolds number
beside the laminar or turbulent choice)."""

from __future__ import annotations

import itertools
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from stokes.api import Session
from stokes.geometry.perimeter import faces_across, opening
from stokes.llm.bench import add_duct
from stokes.physics import flow_numbers as fn
from tests.selection_support import cube, mesh_from_corners, new_session, part


def pipe(radius: float = 0.01, length: float = 0.05, sides: int = 96) -> Any:
    """A closed cylinder along x: face 0 the disc at x = 0, 1 the one at x = length, 2 the wall."""
    angle = np.linspace(0.0, 2 * np.pi, sides + 1)
    ring = np.column_stack([radius * np.cos(angle), radius * np.sin(angle)])
    ring[-1] = ring[0]
    tris, ids = [], []
    for (y0, z0), (y1, z1) in itertools.pairwise(ring):
        tris += [
            [(0, 0, 0), (0, y1, z1), (0, y0, z0)],
            [(length, 0, 0), (length, y0, z0), (length, y1, z1)],
            [(0, y0, z0), (0, y1, z1), (length, y1, z1)],
            [(0, y0, z0), (length, y1, z1), (length, y0, z0)],
        ]
        ids += [0, 1, 2, 2]
    return part(mesh_from_corners(np.array(tris, dtype=float), ids, name="pipe"))


# ---------------------------------------------------------------- the wetted perimeter


def test_a_square_openings_perimeter_is_its_four_sides() -> None:
    area, wetted = opening(part(cube(0.02)), [0])
    assert area == pytest.approx(4e-4, rel=1e-6)
    assert wetted == pytest.approx(0.08, rel=1e-6)
    assert fn.hydraulic_diameter(area, wetted) == pytest.approx(0.02, rel=1e-6)


def test_the_diagonal_of_a_face_is_not_outline_and_two_faces_share_theirs() -> None:
    """Faces 0 and 2 meet on one side: six sides of the eight are left."""
    assert opening(part(cube(1.0)), [0, 2])[1] == pytest.approx(6.0, rel=1e-6)


def test_a_symmetry_plane_is_not_wetted() -> None:
    """Half a square duct cut by a symmetry plane has the whole duct's hydraulic diameter."""
    half = cube(1.0)
    corners = half.positions[half.indices].astype(float) * np.array([1.0, 0.5, 1.0])
    assert half.face_ids is not None
    mesh = part(mesh_from_corners(corners, half.face_ids))
    area, wetted = opening(mesh, [0], dry=[3])
    assert (area, wetted) == pytest.approx((0.5, 2.0), rel=1e-6)
    assert fn.hydraulic_diameter(area, wetted) == pytest.approx(1.0, rel=1e-6)


def test_a_circles_hydraulic_diameter_is_its_diameter() -> None:
    area, wetted = opening(pipe(radius=0.01), [0])
    assert wetted == pytest.approx(2 * math.pi * 0.01, rel=1e-3)
    assert area == pytest.approx(math.pi * 1e-4, rel=1e-3)
    assert fn.hydraulic_diameter(area, wetted) == pytest.approx(0.02, rel=1e-3)


def test_an_opening_no_wall_touches_has_no_perimeter() -> None:
    mesh = part(cube(1.0))
    assert opening(mesh, [0], dry=[2, 3, 4, 5])[1] == 0.0
    assert opening(mesh, [])[0] == 0.0
    assert fn.hydraulic_diameter(1.0, 0.0) is None


def test_the_two_sides_of_a_2d_domain() -> None:
    assert faces_across(part(cube(1.0)), 2) == [4, 5]


# ---------------------------------------------------------------- the numbers


def test_the_numbers_against_hand_calculations() -> None:
    # Water, 998 kg/m3 and 1.0 mPa s, at 1 m/s in a 20 mm pipe: 998 x 1 x 0.02 / 0.001 = 19,960.
    assert fn.reynolds(998.0, 1.0, 0.02, 1.0e-3) == pytest.approx(19960.0)
    # 1.0e-3 x 4182 / 0.6 = 6.97.
    assert fn.prandtl(1.0e-3, 4182.0, 0.6) == pytest.approx(6.97)
    # Air at 300 K: a = sqrt(1.4 x 287 x 300) = 347 m/s, so 100 m/s is Mach 0.288.
    assert fn.mach(100.0, 300.0, 1005.0, 0.02897) == pytest.approx(0.288, abs=1e-3)
    assert fn.mach(1.0, 300.0, 200.0, 0.02897) is None
    # 9.81 x (1/300) x 10 x 0.1^3 / (1.6e-5)^2 = 1.277e6.
    assert fn.grashof(9.81, 1 / 300, 10.0, 0.1, 1.6e-5) == pytest.approx(1.277e6, rel=1e-3)


def test_the_generalised_number_keeps_the_laminar_friction_factor() -> None:
    """`f = 64 / Re`: the pressure drop of a power-law fluid in a pipe is
    ``dp/L = (2 k / R) (U (3n + 1) / (n R))^n`` (the Rabinowitsch result)."""
    rho, speed, d, k, n = 1100.0, 0.5, 0.02, 2.0, 0.4
    r = d / 2
    drop = 2 * k / r * (speed * (3 * n + 1) / (n * r)) ** n
    friction = drop * d / (0.5 * rho * speed**2)
    assert 64.0 / fn.power_law_reynolds(rho, speed, d, k, n) == pytest.approx(friction, rel=1e-12)
    assert fn.power_law_reynolds(rho, speed, d, k, 1.0) == pytest.approx(
        fn.reynolds(rho, speed, d, k)
    )


@pytest.mark.parametrize(
    ("value", "word"),
    [
        (2299.0, "laminar"),
        (2300.0, "transitional"),
        (4000.0, "transitional"),
        (4001.0, "turbulent"),
    ],
)
def test_the_thresholds(value: float, word: str) -> None:
    assert fn.regime(value) == word


def test_the_words_for_convection() -> None:
    assert [fn.convection(r) for r in (0.01, 1.0, 100.0)] == ["forced", "mixed", "natural"]


# ---------------------------------------------------------------- the command


@pytest.fixture
def duct(tmp_path: Path) -> Session:
    """Water in a 50 x 50 mm duct, 200 mm long, in at 1 m/s."""
    session = new_session(tmp_path)
    part_id = add_duct(session)
    water = session.execute("material.create", name="water", template="liquid")
    for prop, value in (("density", 1000.0), ("viscosity", 1e-3)):
        session.execute(
            "material.set_method",
            material="water",
            property=prop,
            method="constant",
            params={"value": value},
        )
    session.execute("region.assign", target=part_id, material=water["id"], name="fluid")
    for name, face, kind, values in (
        ("inlet", 0, "velocity_inlet", {"velocity": "1 [m/s]"}),
        ("outlet", 1, "pressure_outlet", {}),
    ):
        session.execute(
            "boundary.assign",
            target=[{"part": "duct", "faces": [face]}],
            kind=kind,
            name=name,
            values=values,
        )
    session.execute("solve.configure", values={"turbulence": "laminar"})
    return session


def _set(session: Session, kind: str = "velocity_inlet", **values: Any) -> None:
    session.execute(
        "boundary.set", boundary="/regions/fluid/boundaries/inlet", kind=kind, values=values
    )


def test_a_turbulent_duct_with_a_laminar_model_is_told_so(duct: Session) -> None:
    before = duct.require_project().find("/solver/settings").params["turbulence"]  # type: ignore[union-attr]
    found = duct.execute("solve.flow_regime")
    [inlet] = found["inlets"]
    assert inlet["hydraulic_diameter"] == pytest.approx(0.05, rel=1e-5)
    assert inlet["reynolds"] == pytest.approx(50000.0, rel=1e-5)
    assert inlet["mach"] is None and inlet["prandtl"] > 0
    assert (found["regime"], found["agrees"], found["suggested_model"]) == (
        "turbulent",
        False,
        "kOmegaSST",
    )
    assert "above 4000" in found["suggestion"]
    assert found["thresholds"]["source"]
    assert duct.require_project().find("/solver/settings").params["turbulence"] == before  # type: ignore[union-attr]


def test_the_first_layer_is_the_mesh_pages_own_estimate(duct: Session) -> None:
    [inlet] = duct.execute("solve.flow_regime")["inlets"]
    own = duct.execute("mesh.layer_height", y_plus=30, velocity=1.0, length="50 [mm]")
    assert [e["y_plus"] for e in inlet["first_layer"]] == [1.0, 30.0]
    assert inlet["first_layer"][1]["first_height"] == pytest.approx(own["first_height"], rel=1e-5)


def test_a_slow_flow_is_laminar_and_a_turbulent_model_is_questioned(duct: Session) -> None:
    _set(duct, velocity="0.02 [m/s]")
    found = duct.execute("solve.flow_regime")
    assert found["regime"] == "laminar" and found["agrees"] is True
    assert "first_layer" not in found["inlets"][0]
    duct.execute("solve.configure", values={"turbulence": "kOmegaSST"})
    found = duct.execute("solve.flow_regime")
    assert (found["agrees"], found["suggested_model"]) == (False, "laminar")


def test_the_speed_of_a_flow_inlet_is_the_flow_over_its_area(duct: Session) -> None:
    _set(duct, kind="mass_flow_inlet", mass_flow="2.5 [kg/s]")
    [inlet] = duct.execute("solve.flow_regime")["inlets"]
    assert inlet["speed"] == pytest.approx(1.0, rel=1e-5)


def test_a_wall_made_symmetric_is_not_wetted(duct: Session) -> None:
    duct.execute(
        "boundary.assign",
        target=[{"part": "duct", "faces": [2]}],
        kind="symmetry",
        name="mid",
    )
    [inlet] = duct.execute("solve.flow_regime")["inlets"]
    assert inlet["wetted_perimeter"] == pytest.approx(0.15, rel=1e-5)


def test_a_2d_channel_counts_its_two_walls(duct: Session) -> None:
    duct.execute("mesh.configure", values={"two_d": "planar", "plane": "xy"})
    [inlet] = duct.execute("solve.flow_regime")["inlets"]
    assert inlet["hydraulic_diameter"] == pytest.approx(0.1, rel=1e-5)  # twice the gap


def test_what_is_missing_is_said(duct: Session) -> None:
    _set(duct, kind="pressure_inlet")
    found = duct.execute("solve.flow_regime")
    assert found["inlets"][0]["reason"] == "its speed comes out of the run"
    assert found["regime"] is None and found["suggestion"] == ""


def test_buoyancy_adds_grashof_and_richardson(duct: Session) -> None:
    duct.execute("material.create", name="air", template="gas")
    duct.execute("region.assign", target="/regions/fluid", material="air")
    _set(duct, velocity="0.1 [m/s]", temperature="290 [K]")
    duct.execute(
        "boundary.assign",
        target=[{"part": "duct", "faces": [4]}],
        kind="wall",
        name="hot",
        values={"thermal": "temperature", "temperature": "310 [K]"},
    )
    duct.execute(
        "solve.configure",
        values={
            "engine": "of14.fluid",
            "energy": True,
            "density_model": "Boussinesq",
            "gravity": [0.0, 0.0, -9.81],
        },
    )
    [inlet] = duct.execute("solve.flow_regime")["inlets"]
    nu = inlet["viscosity"] / inlet["density"]
    assert inlet["grashof"] == pytest.approx(9.81 / 300 * 20 * 0.05**3 / nu**2, rel=1e-3)
    assert inlet["richardson"] == pytest.approx(inlet["grashof"] / inlet["reynolds"] ** 2)
    assert inlet["convection"] == "mixed"
    assert inlet["mach"] == pytest.approx(0.1 / math.sqrt(1.4 * 287 * 290), rel=5e-3)


def test_a_power_law_fluid_has_its_generalised_number_and_no_turbulence_model(
    duct: Session,
) -> None:
    duct.execute(
        "material.set_method",
        material="water",
        property="viscosity",
        method="shear_power_law",
        params={
            "consistency": 0.02,
            "exponent": 0.6,
            "viscosity_min": 1e-5,
            "viscosity_max": 1.0,
        },
    )
    found = duct.execute("solve.flow_regime")
    [inlet] = found["inlets"]
    assert inlet["reynolds"] == pytest.approx(
        fn.power_law_reynolds(1000.0, 1.0, 0.05, 0.02, 0.6), rel=1e-4
    )
    assert found["suggested_model"] is None and "laminar only" in found["suggestion"]

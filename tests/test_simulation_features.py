"""The features made for simulation (ADR-0065): airfoils, coils, patches, half models, tube banks
and copies, each against its volume or area in closed form."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session

MM = 1e-3


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> Session:
    made = Session()
    folder: Path = tmp_path_factory.mktemp("features")
    made.execute("project.new", path=str(folder / "p.stokes"), name="p")
    return made


def _build(session: Session, *features: dict[str, Any], **more: Any) -> dict[str, Any]:
    return dict(session.execute("cad.build", features=list(features), **more))


def _box(name: str, **params: Any) -> dict[str, Any]:
    size = {"width": "40 [mm]", "height": "40 [mm]", "depth": "10 [mm]"}
    return {"name": name, "type": "box", "params": {**size, **params}}


@pytest.mark.parametrize("naca", ["0012", "2412"])
def test_an_airfoil_has_the_area_of_its_formula(session: Session, naca: str) -> None:
    out = _build(
        session,
        {
            "name": f"wing_{naca}",
            "type": "wing",
            "params": {"naca": naca, "chord": "100 [mm]", "depth": "50 [mm]", "attack": "5 [deg]"},
        },
    )
    assert out["ok"], out
    c = (0.2969, -0.1260, -0.3516, 0.2843, -0.1036)
    area = 2 * 5 * 0.12 * (c[0] / 1.5 + c[1] / 2 + c[2] / 3 + c[3] / 4 + c[4] / 5)
    assert out["bodies"][0]["volume"] == pytest.approx(area * 0.1**2 * 0.05, rel=4e-3)
    assert out["bodies"][0]["faces"] == 4, "one face for each side, not one for each point"
    low, high = out["bodies"][0]["box"]["min"], out["bodies"][0]["box"]["max"]
    assert high[1] + low[1] < 0.0 or naca == "2412", "the nose is up, so the tail is down"
    assert low[0] == pytest.approx(-0.025, abs=1e-3)


def test_a_wrong_airfoil_is_refused(session: Session) -> None:
    out = _build(session, {"name": "bad_wing", "type": "wing", "params": {"naca": "23012"}})
    assert not out["ok"] and "0012 or 2412" in out["error"]


def test_a_coil_is_its_section_times_its_length(session: Session) -> None:
    out = _build(
        session,
        {
            "name": "coil",
            "type": "coil",
            "params": {
                "radius": "20 [mm]",
                "pitch": "8 [mm]",
                "turns": 3.5,
                "diameter": "5 [mm]",
                "wall": "1 [mm]",
            },
        },
    )
    assert out["ok"], out
    length = 3.5 * math.hypot(2 * math.pi * 20, 8)
    volume = math.pi * (2.5**2 - 1.5**2) * length * MM**3
    assert out["bodies"][0]["volume"] == pytest.approx(volume, rel=0.02)
    tight = {"pitch": "4 [mm]", "diameter": "5 [mm]"}
    refused = _build(session, {"name": "tight", "type": "coil", "params": tight})
    assert "the turns touch" in refused["error"]


def test_a_patch_marks_a_wall_and_later_features_leave_it(session: Session) -> None:
    """A 10 mm heater on a 40 mm face: the body keeps its volume, the face is two, and drilling
    the body elsewhere does not merge them again."""
    spot = {"profile": "circle", "radius": "5 [mm]", "origin": [0, 0, "10 [mm]"]}
    out = _build(
        session,
        _box("block"),
        {"name": "heater", "type": "patch", "params": spot},
        {
            "name": "corner",
            "type": "hole",
            "params": {
                "where": {"at": "z_max", "largest": 1},
                "offset": ["15 [mm]", "15 [mm]", 0],
                "diameter": "4 [mm]",
            },
        },
        tags={"heater": {"at": "z_max", "smallest": 1}, "walls": "rest"},
    )
    assert out["ok"], out
    assert out["features"][1]["bodies"][0]["volume"] == pytest.approx(16000 * MM**3)
    assert out["features"][1]["bodies"][0]["faces"] == 7
    assert out["bodies"][0]["faces"] == 8
    part = out["bodies"][0]["id"]
    areas = sorted(
        f["area"]
        for f in session.execute("geometry.faces", part=part, where={"at": "z_max"})["faces"]
    )
    assert areas[0] == pytest.approx(math.pi * 25 * MM**2, rel=0.01)
    assert out["tags"]["heater"] == 1


def test_a_patch_off_the_surface_says_so(session: Session) -> None:
    off = {"profile": "circle", "radius": "5 [mm]", "origin": [0, 0, "25 [mm]"]}
    out = _build(session, _box("block_2"), {"name": "off", "type": "patch", "params": off})
    assert "does not lie on a flat face" in out["error"]
    inside = {**off, "radius": "40 [mm]", "origin": [0, 0, "5 [mm]"]}
    out = _build(session, {"name": "in", "type": "patch", "on": "block_2", "params": inside})
    assert "runs through the body" in out["error"]


def test_an_intersection_keeps_what_both_have(session: Session) -> None:
    rod = {"combine": "intersect", "radius": "10 [mm]", "depth": "10 [mm]"}
    out = _build(session, _box("cube"), {"name": "disc", "type": "cylinder", "params": rod})
    assert out["bodies"][0]["volume"] == pytest.approx(math.pi * 1000 * MM**3, rel=2e-3)


def test_half_a_model(session: Session) -> None:
    half = {"normal": "+x", "keep": "above"}
    out = _build(session, _box("whole"), {"name": "half", "type": "split", "params": half})
    (body,) = out["bodies"]
    assert body["volume"] == pytest.approx(8000 * MM**3)
    assert body["box"]["min"][0] == pytest.approx(0.0, abs=1e-6)


def test_a_staggered_tube_bank_cut_from_a_duct(session: Session) -> None:
    bank = {
        "count": 4,
        "pitch": "10 [mm]",
        "rows": 3,
        "row_pitch": "8 [mm]",
        "staggered": True,
    }
    tube = {"radius": "2 [mm]", "depth": "10 [mm]"}
    out = _build(
        session,
        {"name": "tube", "type": "cylinder", "params": tube},
        {"name": "bank", "type": "grid_pattern", "params": bank},
    )
    assert out["ok"], out
    assert len(out["bodies"]) == 12
    centres = {
        tuple(round((b["box"]["min"][k] + b["box"]["max"][k]) / 2 / MM) for k in (0, 1))
        for b in out["bodies"]
    }
    assert (0, 0) in centres and (5, 8) in centres and (0, 16) in centres


def test_a_copy_leaves_the_original(session: Session) -> None:
    move = {"offset": ["60 [mm]", 0, 0], "copy": True}
    out = _build(session, _box("one"), {"name": "two", "type": "move", "params": move})
    lefts = sorted(b["box"]["min"][0] for b in out["bodies"])
    assert lefts == pytest.approx([-0.02, 0.04])

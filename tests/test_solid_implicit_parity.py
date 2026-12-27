"""Solid and implicit bodies read by each other's tools (ADR-0065 decision 10): every shape and
feature said both ways has the same volume."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session
from stokes.errors import StokesError

MM = 1e-3


@pytest.fixture(scope="module")
def session(tmp_path_factory: pytest.TempPathFactory) -> Session:
    from stokes.implicit import runner

    try:
        runner.find_mesher()
    except StokesError:
        pytest.skip("the implicit mesher is not built here")
    made = Session()
    folder: Path = tmp_path_factory.mktemp("parity")
    made.execute("project.new", path=str(folder / "p.stokes"), name="p")
    return made


_COUNT = iter(range(10_000))


def _make(
    session: Session, type_: str, inputs: list[str] | None = None, **params: Any
) -> dict[str, Any]:
    made = session.execute(
        "operation.create",
        type=type_,
        name=f"op_{next(_COUNT)}",
        inputs=inputs or [],
        params=params,
        wait=True,
    )
    return dict(made)


def _body(session: Session, type_: str, inputs: list[str] | None = None, **params: Any) -> str:
    made = _make(session, type_, inputs, **params)
    assert made["status"] == "ok", made["error"]
    return str(made["outputs"][0])


def _volume(session: Session, part: str) -> float:
    return float(session.execute("geometry.measure", part=part)["volume"])


def _as_implicit(session: Session, part: str) -> str:
    out = _body(session, "implicit_convert", [part])
    assert session.require_project().get(out).params["family"] == "implicit"
    return out


BLOCK = {"width": "20 [mm]", "height": "16 [mm]", "depth": "10 [mm]"}
SHAPES: list[tuple[str, dict[str, Any]]] = [
    ("solid_sketch", BLOCK),
    ("solid_sketch", {**BLOCK, "depth": "-10 [mm]", "plane": "yz"}),
    ("solid_sketch", {"profile": "ellipse", **BLOCK}),
    (
        "solid_sketch",
        {"profile": "airfoil", "chord": "40 [mm]", "attack": "6 [deg]", "naca": "2412"},
    ),
    ("solid_sketch", {"profile": "circle", "method": "revolve", "axis_distance": "15 [mm]"}),
    ("primitive", {"shape": "box", "size": [0.02, 0.01, 0.005], "position": [0.001, 0, 0]}),
    ("primitive", {"shape": "cylinder", "size": [0.005, 0.02, 0], "axis": "x"}),
    ("pipe", {"path": [[0, 0, 0], [0.05, 0, 0]], "diameter": "10 [mm]", "wall": "2 [mm]"}),
    (
        "pipe",
        {
            "path": [[0, 0, 0], [0.05, 0, 0], [0.05, 0.05, 0], [0.05, 0.05, 0.04]],
            "diameter": "10 [mm]",
            "bend_radius": "12 [mm]",
        },
    ),
    ("pipe", {"path": [[0, 0, 0], [0.05, 0, 0], [0.05, 0.04, 0]], "diameter": "10 [mm]"}),
    (
        "pipe",
        {
            "path": [[0, 0, 0], [0.05, 0, 0], [0.05, 0.05, 0]],
            "section": "rectangle",
            "width": "12 [mm]",
            "height": "6 [mm]",
            "bend_radius": "15 [mm]",
        },
    ),
    ("coil", {"radius": "15 [mm]", "pitch": "9 [mm]", "turns": 2.5, "diameter": "5 [mm]"}),
    ("transition", {"end_section": "circle", "shift": ["5 [mm]", 0, 0]}),
    ("transition", {"start_section": "rectangle", "start_height": "10 [mm]", "wall": "2 [mm]"}),
]


@pytest.mark.parametrize(("type_", "params"), SHAPES)
def test_a_solid_shape_is_the_same_as_a_field(
    session: Session, type_: str, params: dict[str, Any]
) -> None:
    solid = _body(session, type_, **params)
    field = _as_implicit(session, solid)
    assert _volume(session, field) == pytest.approx(_volume(session, solid), rel=0.02)
    boxes = [session.require_project().get(p).params["bbox"] for p in (solid, field)]
    span = max(boxes[0][k + 3] - boxes[0][k] for k in range(3))
    assert boxes[1] == pytest.approx(boxes[0], abs=0.02 * span), "and in the same place"


FEATURES: list[tuple[str, dict[str, Any]]] = [
    ("hole", {"where": {"at": "z_max"}, "diameter": "5 [mm]"}),
    (
        "hole",
        {
            "where": {"at": "x_max"},
            "kind": "counterbore",
            "diameter": "3 [mm]",
            "head_diameter": "6 [mm]",
            "through": False,
            "depth": "9 [mm]",
        },
    ),
    (
        "hole",
        {
            "where": {"at": "z_min"},
            "kind": "countersink",
            "diameter": "3 [mm]",
            "head_diameter": "7 [mm]",
        },
    ),
    ("hollow", {"thickness": "2 [mm]"}),
    ("split_solid", {"normal": "+x", "keep": "above"}),
    ("transform", {"kind": "rotate", "axis": "z", "angle": "30 [deg]"}),
    (
        "pattern_solid",
        {"kind": "linear", "axis": "x", "count": 3, "pitch": "15 [mm]", "merge": True},
    ),
    ("solid_sketch", {"combine": "cut", "profile": "circle", "depth": "6 [mm]"}),
    ("solid_sketch", {"combine": "imprint", "profile": "circle", "radius": "3 [mm]"}),
]


@pytest.mark.parametrize(("type_", "params"), FEATURES)
def test_a_feature_is_the_same_on_either_kind_of_body(
    session: Session, type_: str, params: dict[str, Any]
) -> None:
    """The feature on a solid, that solid as a field, and the feature on an implicit block."""
    solid = _body(session, type_, [_body(session, "solid_sketch", **BLOCK)], **params)
    expected = _volume(session, solid)
    assert _volume(session, _as_implicit(session, solid)) == pytest.approx(expected, rel=0.02)
    block = _body(session, "implicit_sketch", **BLOCK)
    on_implicit = _body(session, type_, [block], **params)
    assert session.require_project().get(on_implicit).params["family"] == "brep"
    assert _volume(session, on_implicit) == pytest.approx(expected, rel=1e-3)


PRIMITIVES: list[dict[str, Any]] = [
    {"kind": "box", "size": [0.02, 0.01, 0.006]},
    {"kind": "rounded_box", "size": [0.02, 0.01, 0.006], "corner_radius": "1.5 [mm]"},
    {"kind": "cylinder", "radius": "5 [mm]", "length": "12 [mm]", "axis": "y"},
    {"kind": "cone", "radius": "5 [mm]", "top_radius": "2 [mm]", "length": "12 [mm]"},
    {"kind": "sphere", "radius": "6 [mm]", "position": ["3 [mm]", 0, 0]},
    {"kind": "torus", "radius": "10 [mm]", "tube_radius": "3 [mm]", "axis": "x"},
    {"kind": "capsule", "radius": "4 [mm]", "length": "10 [mm]"},
]


@pytest.mark.parametrize("params", PRIMITIVES, ids=lambda p: p["kind"])
def test_an_implicit_shape_is_the_same_as_a_solid(session: Session, params: dict[str, Any]) -> None:
    body = _body(session, "implicit_primitive", **params)
    solid = _body(session, "to_solid", [body])
    assert session.require_project().get(solid).params["family"] == "brep"
    assert _volume(session, solid) == pytest.approx(_volume(session, body), rel=0.01)


def test_a_chain_of_implicit_tools_takes_a_fillet_and_leaves_as_step(session: Session) -> None:
    block = _body(session, "implicit_sketch", **BLOCK)
    rod = _body(session, "implicit_primitive", kind="cylinder", radius=0.004, length=0.04)
    cut = _body(session, "implicit_boolean", [block], op="difference", tools=[rod])
    grown = _body(session, "implicit_offset", [cut], kind="offset", distance="-1 [mm]")
    rounded = _make(session, "edge_blend", [grown], where={"curve": "circle"}, size="0.5 [mm]")
    assert rounded["status"] == "ok", rounded["error"]
    volume = (18 * 14 - math.pi * 25) * 8 * MM**3
    assert _volume(session, rounded["outputs"][0]) == pytest.approx(volume, rel=0.02)


def test_a_modelled_solid_takes_a_lattice_and_a_blend(session: Session) -> None:
    tube = _body(session, "pipe", path=[[0, 0, 0], [0, 0, 0.03]], diameter="20 [mm]")
    filled = _body(session, "implicit_lattice", [tube], cell="8 [mm]", thickness="1.5 [mm]")
    assert 0.0 < _volume(session, filled) < 0.6 * _volume(session, tube)
    block = _body(session, "solid_sketch", **BLOCK)
    joined = _body(session, "implicit_boolean", [block], tools=[tube], blend_radius="3 [mm]")
    assert _volume(session, joined) > _volume(session, tube)


def test_what_has_no_other_form_says_so(session: Session) -> None:
    block = _body(session, "solid_sketch", **BLOCK)
    rounded = _body(session, "edge_blend", [block], where={"at": "z_max"}, size="1 [mm]")
    made = _make(session, "implicit_convert", [rounded])
    assert "a blended Union" in made["error"]
    body = _body(session, "implicit_primitive", kind="box", size=[0.02, 0.02, 0.02])
    lattice = _body(session, "implicit_lattice", [body], cell="8 [mm]", thickness="1.5 [mm]")
    made = _make(session, "hole", [lattice], where={"at": "z_max"})
    assert "a lattice has no exact solid" in made["error"]
    picked = _make(session, "hole", [body], faces=[{"part": body, "faces": [[0, 0]]}])
    assert "Convert it with To solid" in picked["error"]

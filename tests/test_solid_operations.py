"""The solid-modelling operations (ADR-0065) against volumes known in closed form.

Each runs as the worker runs it, on a body of its own; the last group goes through
``operation.create`` with picks, as the app and an agent do.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("OCP", reason="needs the cad extra (OCP)")

from stokes.api import Session
from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import load
from stokes.geometry.operations.base import OpContext, OpInput, OpResult, check_shape
from stokes.geometry.operations.faces import face_list, map_history, subshape_list

MM3 = 1e-9
PART = "n_00000001"


def box(x: float = 40, y: float = 30, z: float = 20) -> Any:  # Any: OCP TopoDS_Shape
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox

    return BRepPrimAPI_MakeBox(x, y, z).Shape()


def cylinder(r: float = 10, h: float = 30) -> Any:  # Any: OCP TopoDS_Shape
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder

    return BRepPrimAPI_MakeCylinder(r, h).Shape()


def run(op: str, shape: Any = None, **params: Any) -> OpResult:  # Any: OCP shape, JSON
    inputs = [] if shape is None else [OpInput(PART, "body", shape)]
    return load(op)(OpContext(params, inputs))


def volume(result: OpResult, index: int = 0) -> float:
    """mm^3, of a result that must be a sound, closed solid."""
    after = check_shape(result.outputs[index].shape)
    assert after["valid"] and after["closed"] and after["solids"] >= 1, after
    return float(after["volume"]) / MM3


def pick(kind: str, shape: Any, where: Callable[[tuple[float, ...]], bool]) -> list[dict[str, Any]]:
    """The faces or edges whose centre (mm) ``where`` accepts, as the stored members."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    found = []
    items = face_list(shape) if kind == "faces" else subshape_list(shape, "edge")
    for index, item in enumerate(items):
        props = GProp_GProps()
        if kind == "faces":
            BRepGProp.SurfaceProperties_s(item, props)
        else:
            BRepGProp.LinearProperties_s(item, props)
        c = props.CentreOfMass()
        if where((c.X(), c.Y(), c.Z())):
            found.append(index)
    assert found, "the test picked nothing"
    return [{"part": PART, kind: found}]


def near(value: float, wanted: float) -> bool:
    return value == pytest.approx(wanted, rel=1e-6)


# ------------------------------------------------------------------ fillet and chamfer
def test_a_fillet_and_a_chamfer_take_off_exactly_what_they_should() -> None:
    body = box()
    edge = pick("edges", body, lambda c: c[0] < 1e-6 and c[1] < 1e-6)  # one 20 mm edge
    assert near(
        volume(run("edge_blend", body, kind="fillet", edges=edge, size=0.005)),
        24000 - (1 - math.pi / 4) * 25 * 20,
    )
    assert near(
        volume(run("edge_blend", body, kind="chamfer", edges=edge, size=0.005)), 24000 - 12.5 * 20
    )


def test_filleting_every_edge_makes_round_corners() -> None:
    # A box grown by a sphere: the core, its slabs, its quarter cylinders and one ball.
    r, (a, b, c) = 4.0, (40 - 8, 30 - 8, 20 - 8)
    wanted = (
        a * b * c
        + 2 * r * (a * b + b * c + c * a)
        + math.pi * r * r * (a + b + c)
        + 4 / 3 * math.pi * r**3
    )
    result = run("edge_blend", box(), edges=[{"part": PART, "edges": "all"}], size=0.004)
    assert near(volume(result), wanted)


def test_a_fillet_too_large_says_what_would_fit() -> None:
    body = box()
    edge = pick("edges", body, lambda c: c[0] < 1e-6 and c[1] < 1e-6)
    with pytest.raises(
        OperationFailed, match=r"35 mm does not fit.*largest that works is about"
    ) as why:
        run("edge_blend", body, edges=edge, size=0.035)
    assert 0.02 < why.value.details["fits"] < 0.031  # the 30 mm side is what runs out


def test_a_fillet_with_no_edge_picked_is_refused() -> None:
    with pytest.raises(OperationInvalid, match="pick the edges first"):
        run("edge_blend", box(), edges=[], size=0.001)


def test_tags_on_the_other_faces_follow_a_fillet() -> None:
    body = box()
    edge = pick("edges", body, lambda c: c[0] < 1e-6 and c[1] < 1e-6)
    result = run("edge_blend", body, edges=edge, size=0.005)
    output = result.outputs[0]
    table = map_history(output.history, [OpInput(PART, "body", body)], output.shape)[PART]
    # Every face of the box is still on the output, trimmed or whole, each as one face of its own.
    assert sorted(table) == list(range(6))
    assert len({new for ids in table.values() for new in ids}) == 6


# ------------------------------------------------------------------ shell
def test_a_shell_leaves_the_wall_and_the_opening() -> None:
    body = box()
    end = pick("faces", body, lambda c: c[0] < 1e-6)
    assert near(volume(run("hollow", body, faces=end, thickness=0.002)), 24000 - 38 * 26 * 16)
    outside = run("hollow", body, faces=end, thickness=0.002, outward=True)
    assert near(volume(outside), 42 * 34 * 24 - 24000)


def test_a_shell_with_no_opening_is_a_closed_void() -> None:
    assert near(volume(run("hollow", box(), faces=[], thickness=0.002)), 24000 - 36 * 26 * 16)


def test_a_wall_thicker_than_the_body_is_refused() -> None:
    body = box()
    with pytest.raises(OperationFailed):
        run("hollow", body, faces=pick("faces", body, lambda c: c[0] < 1e-6), thickness=0.012)


# ------------------------------------------------------------------ thicken
def sheet(*faces: Any) -> Any:  # Any: OCP faces in, an open shell out
    from stokes.geometry.operations.repair_common import loose_shells, sew

    return loose_shells(sew(list(faces), 1e-3, False).SewedShape())[0]


def wrapped(r: float, h: float) -> Any:  # Any: the round face of a cylinder
    return next(f for f in face_list(cylinder(r, h)) if check_shape(f)["faces"] and _round(f))


def _round(face: Any) -> bool:
    from stokes.geometry.operations.solid_common import planar

    return planar(face) is None


@pytest.mark.parametrize("side", ["both", "front", "back"])
def test_a_flat_sheet_gets_its_thickness_on_the_side_asked_for(side: str) -> None:
    top = next(f for f in face_list(box()) if _level(f, 2) == pytest.approx(20))
    made = run("thicken", top, thickness=0.002, side=side)
    assert near(volume(made), 40 * 30 * 2)
    low, high = {"both": (19, 21), "front": (20, 22), "back": (18, 20)}[side]
    z = [k * 1000 for k in (check_shape(made.outputs[0].shape)["bbox"][i] for i in (2, 5))]
    assert z == pytest.approx([low, high], abs=1e-3)


def _level(face: Any, axis: int) -> float:
    from stokes.geometry.operations.solid_common import planar

    found = planar(face)
    return found[0][axis] if found is not None and abs(found[1][axis]) > 0.9 else math.nan


def test_a_folded_and_a_round_sheet_keep_their_thickness() -> None:
    faces = face_list(box())
    top = next(f for f in faces if _level(f, 2) == pytest.approx(20))
    end = next(f for f in faces if _level(f, 0) == pytest.approx(40))
    angle = run("thicken", sheet(top, end), thickness=0.002)
    # Two plates 30 wide round a square corner: the middle of the sheet is in the middle of both
    assert near(volume(angle), 30 * (41 * 21 - 39 * 19))
    pipe = run("thicken", wrapped(10, 30), thickness=0.002)
    assert near(volume(pipe), math.pi * (11**2 - 9**2) * 30)


def test_a_solid_or_a_closed_sheet_is_not_thickened() -> None:
    from stokes.geometry.operations.repair_common import subshapes

    with pytest.raises(OperationInvalid, match="a solid already"):
        run("thicken", box(), thickness=0.001)
    with pytest.raises(OperationInvalid, match="closed all round"):
        run("thicken", subshapes(box(), "SHELL")[0], thickness=0.001)
    with pytest.raises(OperationFailed):
        run("thicken", wrapped(10, 30), thickness=0.05)


# ------------------------------------------------------------------ push and pull
@pytest.mark.parametrize(("distance", "wanted"), [(5, 45), (-5, 35), (-39, 1)])
def test_a_flat_face_moves_both_ways(distance: float, wanted: float) -> None:
    body = box()
    end = pick("faces", body, lambda c: c[0] > 39.9)
    assert near(volume(run("push_pull", body, faces=end, distance=distance / 1000)), wanted * 600)


def test_a_cylinder_gets_another_radius_and_a_bore_gets_narrower() -> None:
    body = cylinder()
    side = pick("faces", body, lambda c: 1 < c[2] < 29)
    assert near(volume(run("push_pull", body, faces=side, distance=0.002)), math.pi * 144 * 30)
    top = pick("faces", box(), lambda c: c[2] > 19.9)
    bored = run("hole", box(), faces=top, diameter=0.01).outputs[0].shape
    wall = pick(
        "faces", bored, lambda c: abs(c[0] - 20) < 1 and abs(c[1] - 15) < 1 and 1 < c[2] < 19
    )
    assert near(
        volume(run("push_pull", bored, faces=wall, distance=0.002)), 24000 - math.pi * 9 * 20
    )


def test_pushing_a_face_past_the_other_side_is_refused() -> None:
    body = box()
    with pytest.raises(OperationFailed):
        run("push_pull", body, faces=pick("faces", body, lambda c: c[0] > 39.9), distance=-0.05)


# ------------------------------------------------------------------ holes
def test_each_kind_of_hole_removes_its_own_shape() -> None:
    body = box()
    top = pick("faces", body, lambda c: c[2] > 19.9)
    through = math.pi * 2.5**2 * 20
    assert near(volume(run("hole", body, faces=top, diameter=0.005)), 24000 - through)
    blind = run("hole", body, faces=top, diameter=0.005, through=False, depth=0.008)
    assert near(volume(blind), 24000 - math.pi * 2.5**2 * 8)
    bore = run(
        "hole",
        body,
        faces=top,
        kind="counterbore",
        diameter=0.005,
        head_diameter=0.01,
        head_depth=0.003,
    )
    assert near(volume(bore), 24000 - through - math.pi * (25 - 6.25) * 3)
    sink = run(
        "hole",
        body,
        faces=top,
        kind="countersink",
        diameter=0.005,
        head_diameter=0.01,
        head_angle=math.pi / 2,
    )
    cone = math.pi * 2.5 / 3 * (25 + 12.5 + 6.25) - math.pi * 6.25 * 2.5
    assert near(volume(sink), 24000 - through - cone)


def test_a_hole_is_moved_along_its_face_and_never_off_it() -> None:
    body = box()
    top = pick("faces", body, lambda c: c[2] > 19.9)
    # The 7 mm across the face counts, the 3 mm along its normal does not.
    moved = run("hole", body, faces=top, diameter=0.005, offset=[0.007, 0.0, 0.003])
    assert moved.report["at"] == pytest.approx([0.027, 0.015, 0.020])
    with pytest.raises(OperationInvalid, match="misses the body"):
        run("hole", body, faces=top, diameter=0.005, offset=[0.1, 0.0, 0.0])


def test_a_hole_needs_one_flat_face() -> None:
    body = cylinder()
    with pytest.raises(OperationInvalid, match="flat face"):
        run("hole", body, faces=pick("faces", body, lambda c: 1 < c[2] < 29), diameter=0.002)
    with pytest.raises(OperationInvalid, match="the one flat face"):
        run("hole", body, faces=[{"part": PART, "faces": "all"}], diameter=0.002)


# ------------------------------------------------------------------ split and pattern
@pytest.mark.parametrize("normal", ["+z", "-z", "+x", "-y"])
def test_a_split_gives_the_two_sides_of_the_plane(normal: str) -> None:
    result = run("split_solid", box(), normal=normal, position=[0.01, 0.01, 0.005])
    size = {"x": (40, 10), "y": (30, 10), "z": (20, 5)}[normal[1]]
    low = 24000 * size[1] / size[0]
    below = low if normal[0] == "+" else 24000 - low
    assert [o.name for o in result.outputs] == ["body_below", "body_above"]
    assert near(volume(result, 0), below) and near(volume(result, 1), 24000 - below)


def test_a_plane_beside_the_body_is_refused() -> None:
    with pytest.raises(OperationInvalid, match="misses the body"):
        run("split_solid", box(), normal="+z", position=[0.0, 0.0, 0.05])


def test_a_pattern_is_bodies_or_one_body() -> None:
    apart = run("pattern_solid", box(), kind="linear", axis="x", count=3, pitch=0.05)
    assert [o.name for o in apart.outputs] == ["body", "body_2", "body_3"]
    assert all(near(volume(apart, i), 24000) for i in range(3))
    joined = run("pattern_solid", box(), kind="linear", axis="x", count=3, pitch=0.04, merge=True)
    assert near(volume(joined), 72000)
    assert len(face_list(joined.outputs[0].shape)) == 6  # one long box, no seams left on it


def test_a_full_turn_is_spaced_evenly_and_a_part_turn_ends_at_its_angle() -> None:
    def places(**more: Any) -> list[tuple[float, float]]:  # Any: JSON
        result = run(
            "pattern_solid",
            box(2, 2, 2),
            kind="polar",
            axis="z",
            centre=[-0.01, 0.001, 0.0],
            **more,
        )
        boxes = [check_shape(o.shape)["bbox"] for o in result.outputs]
        return [((b[0] + b[3]) / 2 * 1000 + 10, (b[1] + b[4]) / 2 * 1000 - 1) for b in boxes]

    assert places(count=4)[1] == pytest.approx((0, 11), abs=1e-3)
    assert places(count=3, angle=math.pi / 2)[-1] == pytest.approx((0, 11), abs=1e-3)


# ------------------------------------------------------------------ sketches
def sketch(entities: list[dict[str, Any]], **more: Any) -> OpResult:  # Any: JSON
    return run("solid_sketch", None, profile="custom", entities=entities, **{"depth": 0.01, **more})


def ring(*points: tuple[float, float]) -> list[dict[str, Any]]:  # Any: JSON
    pairs = zip(points, [*points[1:], points[0]], strict=True)
    return [
        {"kind": "line", "a": [a[0] / 1000, a[1] / 1000], "b": [b[0] / 1000, b[1] / 1000]}
        for a, b in pairs
    ]


def test_a_drawn_profile_is_pulled_exactly_with_its_holes_and_islands() -> None:
    plate = ring((-20, -15), (20, -15), (20, 15), (-20, 15))
    hole = {"kind": "circle", "c": [0.0, 0.0], "r": 0.008}
    island = {"kind": "circle", "c": [0.0, 0.0], "r": 0.003}
    assert near(volume(sketch([*plate, hole])), (1200 - math.pi * 64) * 10)
    # A pin inside the hole is material again, a body of its own beside the plate.
    three = sketch([*plate, hole, island])
    assert near(
        check_shape(three.outputs[0].shape)["volume"] / MM3,
        (1200 - math.pi * 64 + math.pi * 9) * 10,
    )
    # Drawn clockwise, the plate is still material and the hole still a hole.
    assert near(
        volume(sketch([*ring((-20, 15), (20, 15), (20, -15), (-20, -15)), hole])),
        (1200 - math.pi * 64) * 10,
    )


def test_an_arc_stays_an_arc() -> None:
    half = [
        {"kind": "arc", "a": [0.01, 0.0], "m": [0.0, 0.01], "b": [-0.01, 0.0]},
        {"kind": "line", "a": [-0.01, 0.0], "b": [0.01, 0.0]},
    ]
    assert near(volume(sketch(half)), math.pi * 100 / 2 * 10)


@pytest.mark.parametrize(
    ("profile", "sizes", "area"),
    [
        ("rectangle", {"width": 0.02, "height": 0.01}, 200),
        (
            "rounded_rectangle",
            {"width": 0.02, "height": 0.01, "corner_radius": 0.002},
            200 - (4 - math.pi) * 4,
        ),
        ("circle", {"radius": 0.005}, math.pi * 25),
        ("slot", {"radius": 0.004, "slot_length": 0.01}, math.pi * 16 + 80),
        ("polygon", {"radius": 0.01, "sides": 6}, 1.5 * math.sqrt(3) * 100),
    ],
)
@pytest.mark.parametrize("plane", ["xy", "yz", "zx"])
def test_named_profiles_have_their_areas_on_every_plane(
    profile: str, sizes: dict[str, float], area: float, plane: str
) -> None:
    assert near(
        volume(run("solid_sketch", None, profile=profile, plane=plane, depth=0.01, **sizes)),
        area * 10,
    )


def test_a_pull_goes_the_way_its_sign_says_and_both_ways_when_asked() -> None:
    def span(**more: Any) -> tuple[float, float]:  # Any: JSON
        box_ = check_shape(
            run("solid_sketch", None, profile="circle", radius=0.005, **more).outputs[0].shape
        )["bbox"]
        return box_[2] * 1000, box_[5] * 1000

    assert span(depth=0.01) == pytest.approx((0, 10), abs=1e-3)
    assert span(depth=-0.01) == pytest.approx((-10, 0), abs=1e-3)
    assert span(depth=0.01, symmetric=True) == pytest.approx((-5, 5), abs=1e-3)


@pytest.mark.parametrize("plane", ["xy", "yz", "zx"])
def test_a_circle_on_the_axis_turns_into_a_sphere(plane: str) -> None:
    """Create > Sphere, and cad.build's sphere: the profile sits on the axis it turns about."""
    size = {"radius": 0.01, "axis_distance": 0.0, "origin": [0.03, 0.02, 0.01]}
    made = run("solid_sketch", profile="circle", method="revolve", plane=plane, **size)
    assert near(volume(made), 4.0 / 3.0 * math.pi * 10.0**3)
    tall = {"width": 0.004, "height": 0.05, "axis_distance": 0.0}
    rod = run("solid_sketch", profile="rectangle", method="revolve", plane=plane, **tall)
    assert near(volume(rod), math.pi * 2.0**2 * 50.0)


def test_a_revolve_is_pappus_theorem_and_may_touch_the_axis() -> None:
    quarter = run(
        "solid_sketch",
        None,
        profile="circle",
        radius=0.002,
        method="revolve",
        axis_distance=0.01,
        angle=math.pi / 2,
    )
    assert near(volume(quarter), math.pi * 4 * math.pi / 2 * 10)
    # A profile standing on the axis makes a solid cylinder; one across it is refused.
    on = ring((0, 0), (5, 0), (5, 20), (0, 20))
    assert near(volume(sketch(on, method="revolve")), math.pi * 25 * 20)
    with pytest.raises(OperationInvalid, match="crosses the revolve axis"):
        sketch(ring((-1, 0), (5, 0), (5, 20), (-1, 20)), method="revolve")


def test_an_open_or_crossing_sketch_is_refused_in_the_sketchers_words() -> None:
    with pytest.raises(OperationInvalid, match="not closed"):
        sketch(ring((0, 0), (10, 0), (10, 10))[:2])
    with pytest.raises(OperationInvalid):
        sketch(ring((0, 0), (10, 10), (10, 0), (0, 10)))


def test_a_boss_and_a_pocket() -> None:
    disc = {"profile": "circle", "radius": 0.005, "origin": [0.02, 0.015, 0.02]}
    boss = run("solid_sketch", box(), combine="join", depth=0.01, **disc)
    assert near(volume(boss), 24000 + math.pi * 25 * 10)
    pocket = run("solid_sketch", box(), combine="cut", depth=-0.005, **disc)
    assert near(volume(pocket), 24000 - math.pi * 25 * 5)
    assert pocket.outputs[0].name == "body"
    with pytest.raises(OperationInvalid, match="pick the body to cut first"):
        run("solid_sketch", None, combine="cut", depth=0.005, **disc)


# ------------------------------------------------------------------ pipes and transitions
L_PATH = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.07], [0.07, 0.0, 0.07]]


def test_a_bent_pipe_has_the_length_of_its_centre_line() -> None:
    line = 50 + math.pi / 2 * 20 + 50
    solid = run("pipe", None, path=L_PATH, bend_radius=0.02, diameter=0.01)
    assert near(volume(solid), math.pi * 25 * line)
    tube = run("pipe", None, path=L_PATH, bend_radius=0.02, diameter=0.01, wall=0.001)
    assert near(volume(tube), math.pi * (25 - 16) * line)
    duct = run(
        "pipe", None, path=L_PATH, bend_radius=0.02, section="rectangle", width=0.01, height=0.006
    )
    assert near(volume(duct), 60 * line)


def test_a_mitred_pipe_and_a_point_in_the_middle_of_a_straight_run() -> None:
    assert near(volume(run("pipe", None, path=L_PATH, diameter=0.01)), math.pi * 25 * 140)
    straight = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.03], [0.0, 0.0, 0.1]]
    assert near(
        volume(run("pipe", None, path=straight, bend_radius=0.02, diameter=0.01)),
        math.pi * 25 * 100,
    )


@pytest.mark.parametrize(
    ("params", "words"),
    [
        ({"path": [[0, 0, 0]]}, "two points"),
        ({"path": L_PATH, "bend_radius": 0.08}, "needs 80 mm of straight pipe"),
        ({"path": L_PATH, "bend_radius": 0.002}, "folds the pipe"),
        ({"path": L_PATH, "wall": 0.005}, "nothing is left inside"),
        ({"path": [[0, 0, 0], [0, 0, 0.1], [0, 0, 0]]}, "turns back on itself"),
    ],
)
def test_a_pipe_that_cannot_be_bent_says_why(params: dict[str, Any], words: str) -> None:
    with pytest.raises(OperationInvalid, match=words):
        run("pipe", None, diameter=0.01, **params)


def test_a_reducer_is_a_cone_and_a_transition_joins_square_to_round() -> None:
    ends = {"start_section": "circle", "start_width": 0.02, "length": 0.03}
    cone = run("transition", None, **ends, end_section="circle", end_width=0.01)
    assert near(volume(cone), math.pi * 30 / 3 * (100 + 50 + 25))
    # Cavalieri: a sideways shift changes no volume, and the length stays the length.
    moved = run(
        "transition", None, **ends, end_section="circle", end_width=0.01, shift=[0.01, 0.0, 0.5]
    )
    assert volume(moved) == pytest.approx(volume(cone), rel=1e-4)
    square = run(
        "transition", None, **ends, end_section="rectangle", end_width=0.03, end_height=0.03
    )
    assert math.pi * 100 * 30 < volume(square) < 900 * 30
    walled = run(
        "transition",
        None,
        **ends,
        end_section="rectangle",
        end_width=0.03,
        end_height=0.03,
        wall=0.001,
    )
    assert 0 < volume(walled) < volume(square) / 2


# ------------------------------------------------------------------ through the API
def test_a_part_is_modelled_through_the_api_and_leaves_as_step(tmp_path: Path) -> None:
    """A flange as an agent would make it: a disc, a bore, a bolt hole, a chamfer; then STEP."""
    session = Session()
    session.execute("project.new", name="flange", path=str(tmp_path / "flange.stokes"))
    disc = session.execute(
        "operation.create",
        type="solid_sketch",
        params={"profile": "circle", "radius": "30 [mm]", "depth": "10 [mm]"},
        wait=True,
    )
    assert disc["status"] == "ok", disc
    body = disc["outputs"][0]

    def flat(part: str, z: float) -> list[dict[str, Any]]:  # Any: JSON
        rows = session.execute("geometry.faces", part=part)["faces"]
        up = [f["id"] for f in rows if f["normal"][2] > 0.99 and abs(f["centroid"][2] - z) < 1e-6]
        return [{"part": part, "faces": [[f, f] for f in up]}]

    bored = session.execute(
        "operation.create",
        type="hole",
        inputs=[body],
        params={"faces": flat(body, 0.01), "diameter": "20 [mm]"},
        wait=True,
    )
    assert bored["status"] == "ok", bored
    ring_ = bored["outputs"][0]
    bolt = session.execute(
        "operation.create",
        type="hole",
        inputs=[ring_],
        params={
            "faces": flat(ring_, 0.01),
            "diameter": "6 [mm]",
            "offset": ["22 [mm]", "0 [mm]", "0 [mm]"],
        },
        wait=True,
    )
    after = bolt["report"]["check_after"]
    assert after["volume"] == pytest.approx(math.pi * (900 - 100 - 9) * 10 * MM3, rel=1e-6)
    # The rim of the disc, found the way an agent finds it: the long circles.
    drilled = bolt["outputs"][0]
    rims = session.execute(
        "geometry.edges", part=drilled, where={"curve": "circle", "length_min": "150 [mm]"}
    )
    assert rims["count"] == 2 and rims["total"] > 6
    assert all(e["length"] == pytest.approx(2 * math.pi * 0.03, rel=1e-6) for e in rims["edges"])
    bevel = session.execute(
        "operation.create",
        type="edge_blend",
        inputs=[drilled],
        params={"kind": "chamfer", "edges": rims["members"], "size": "1 [mm]"},
        wait=True,
    )
    # Pappus: each bevel is a triangle of 0.5 mm^2 whose centroid runs round at 30 - 1/3 mm.
    ring_off = 2 * 0.5 * 2 * math.pi * (30 - 1 / 3)
    wanted = math.pi * (900 - 100 - 9) * 10 - ring_off
    assert bevel["report"]["check_after"]["volume"] == pytest.approx(wanted * MM3, rel=1e-6)

    written = session.execute("geometry.export_step", parts=bevel["outputs"], path="flange.step")
    assert written["solids"] == 1
    again = session.execute("geometry.import", path=written["file"], wait=True)
    back = session.execute("geometry.measure", part=again["id"])
    assert back["volume"] == pytest.approx(wanted * MM3, rel=1e-3)  # measured on the mesh
    # Undo takes back the import, then the bevel: the drilled body is on show again.
    session.execute("history.undo")
    session.execute("history.undo")
    assert session.require_project().find(bevel["id"]) is None
    assert session.require_project().find(drilled).params["visible"] is True


def test_edges_are_found_by_face_direction_and_place(tmp_path: Path) -> None:
    session = Session()
    session.execute("project.new", name="edges", path=str(tmp_path / "edges.stokes"))
    made = session.execute(
        "operation.create",
        type="primitive",
        params={"shape": "box", "size": ["40 [mm]", "30 [mm]", "20 [mm]"]},
        wait=True,
    )
    part = made["outputs"][0]

    def count(**where: Any) -> int:  # Any: JSON
        return int(session.execute("geometry.edges", part=part, where=where)["count"])

    assert count() == 12
    assert count(along=[0, 0, 1]) == count(along=[0, 0, -2]) == 4
    assert count(length_max="25 [mm]") == 4
    assert count(curve="circle") == 0
    top = session.execute("geometry.faces", part=part, where={"at": "z_max"})["faces"][0]["id"]
    assert count(faces=[top]) == 4
    assert count(box={"min": [-1, -1, 0.019], "max": [1, 1, 1]}) == 4
    for bad in ({"curve": "wavy"}, {"colour": "red"}, {"along": [0, 0, 0]}, {"faces": "all"}):
        with pytest.raises(
            Exception, match=r"curve must be|unknown filter|not be zero|list of face"
        ):
            session.execute("geometry.edges", part=part, where=bad)


def test_the_fluid_role_moves_on_with_the_model(tmp_path: Path) -> None:
    """A body an operation replaced is a step: giving its successor the fluid role must not bring
    it back into the simulation as a solid."""
    from stokes.api import Session
    from stokes.mesh.errors import MeshInvalid

    session = Session()
    session.execute("project.new", path=str(tmp_path / "p.stokes"), name="p")
    made = session.execute("operation.create", type="solid_sketch", wait=True)
    box = made["outputs"][0]
    session.execute("mesh.configure", values={"base_size": "1 [mm]"})
    session.execute("mesh.body_role", part=box, role="fluid")
    moved = session.execute(
        "operation.create", type="hollow", inputs=[box], params={"thickness": "1 [mm]"}, wait=True
    )
    shell = moved["outputs"][0]
    session.execute("mesh.body_role", part=shell, role="fluid")
    project = session.require_project()
    assert project.get(box).params["simulate"] is False
    assert project.get(shell).params["simulate"] is True
    # A guess that arrives after the box was hollowed out must not bring it back.
    with pytest.raises(MeshInvalid, match="a step of the model"):
        session.execute("mesh.body_role", part=box, role="fluid")
    session.execute("operation.delete", op=moved["id"])
    assert project.get(box).params["simulate"] is True
    assert project.get(box).params["visible"] is True


def test_a_small_circle_on_a_large_plate_is_sampled_round() -> None:
    """Its edge is picked and drawn from the samples, so they must follow it whatever the part's
    size: the error allowed as a fraction of the whole part made it a square."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    from stokes.geometry.topology_brep import part_topology

    plate = BRepPrimAPI_MakeBox(200.0, 200.0, 5.0).Shape()
    drill = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(100, 100, -1), gp_Dir(0, 0, 1)), 4.0, 7.0)
    record = part_topology(
        BRepAlgoAPI_Cut(plate, drill.Shape()).Shape(), part="p", basis="b", scale=1e-3
    )
    circles = [e.points for e in record.edges if e.points.shape[0] > 2]
    assert len(circles) == 2
    for points in circles:
        middle = (points[1:, :2] + points[:-1, :2]) / 2 - 0.1
        assert float(np.hypot(*middle.T).min()) > 0.0039  # a chord's middle, of a 4 mm radius
    assert sorted(e.points.shape[0] for e in record.edges)[:12] == [2] * 12

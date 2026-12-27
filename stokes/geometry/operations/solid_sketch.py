"""The ``solid_sketch`` operation: a sketch pulled or revolved into an exact solid (ADR-0065).

The parameters are ``implicit_sketch``'s, so the sketcher and the pull handle draw for both; the
result is a B-rep. With bodies picked, ``combine`` joins the new solid to them (one body), cuts it
from each or keeps what of each lies inside it (each keeps its name): a boss and a pocket, in one
step of the history. ``imprint`` pulls nothing: it marks the profile on the flat face it lies on, so
an inlet, a heater or a jet can be a patch of a wall without changing the body.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import MM_PER_M, OpContext, OpOutput, OpResult
from stokes.geometry.operations.solid_profile import profile_faces

COMBINE = ("new", "join", "cut", "intersect", "imprint")
_VERBS = {
    "join": "join",
    "cut": "cut",
    "intersect": "keep a part of",
    "imprint": "mark",
}
FULL_TURN = 2 * math.pi
SQUARE = 1.0 - 1e-9
SEAT = 1e-3
"""How far, in mm, a sketch may be from the flat face it was drawn on and still be put on it."""


def run(ctx: OpContext) -> OpResult:
    """Pull or revolve the profile, then join it to or cut it from the inputs."""
    combine = sc.choice(ctx, "combine", COMBINE)
    if combine != "new" and not ctx.inputs:
        raise OperationInvalid(
            f"pick the body to {_VERBS[combine]} first, or make a new body",
            details={"parameter": "combine"},
        )
    if combine != "new":
        _seat(ctx)
    if combine == "imprint":
        return _imprinted(ctx)
    method = sc.choice(ctx, "method", ("extrude", "revolve"))
    ctx.progress("solid", 0.1, "reading the sketch")
    solid = _pulled(ctx) if method == "extrude" else _revolved(ctx)
    report = {
        "method": method,
        "combine": combine,
        "check_before": [ctx.check(i.shape) for i in ctx.inputs],
    }
    if combine == "new" or not ctx.inputs:
        return sc.finish(ctx, _name(ctx), solid, None, report, "the sketch")
    ctx.progress("solid", 0.5, "joining" if combine == "join" else "cutting")
    op, act = ("cut", "the cut") if combine == "cut" else ("common", "the intersection")
    if combine == "join":
        bodies = [item.shape for item in ctx.inputs]
        shape, history = sc.boolean("fuse", rm.joined(bodies), [solid])
        return sc.finish(ctx, ctx.inputs[0].name, shape, history, report, "the join")
    outputs = []
    for item in ctx.inputs:
        shape, history = sc.boolean(op, item.shape, [solid])
        after = ctx.check(shape)
        if not after["solids"]:
            raise OperationFailed(f"{act} left nothing of {item.name}")
        outputs.append(OpOutput(item.name, shape, history, report={"check_after": after}))
    warnings = [
        f"{o.name} has faults after {act}" for o in outputs if not o.report["check_after"]["valid"]
    ]
    ctx.progress("solid", 1.0, "cut")
    return OpResult(outputs, report=report, warnings=warnings)


def _seat(ctx: OpContext) -> None:
    """Move the sketch's plane onto the flat face it was drawn on, when it is within :data:`SEAT`.

    A face's place reaches a client through the display mesh, in single precision: a plane picked
    there is a few nanometres off, which marks nothing and leaves a sliver in a join."""
    from stokes.geometry.operations.faces import face_list

    origin = sc.three(ctx, "origin")
    _, _, w = sc.PLANES[sc.choice(ctx, "plane", tuple(sc.PLANES))]
    gaps = []
    for face in (f for item in ctx.inputs for f in face_list(item.shape)):
        flat = sc.planar(face)
        if flat is not None and abs(sum(a * b for a, b in zip(flat[1], w, strict=True))) > SQUARE:
            gaps.append(sum((flat[0][k] - origin[k]) * w[k] for k in range(3)))
    gap = min(gaps, key=abs, default=math.inf)
    if abs(gap) <= SEAT:
        moved = [(origin[k] + gap * w[k]) / MM_PER_M for k in range(3)]
        ctx.params = {**ctx.params, "origin": moved}


def _imprinted(ctx: OpContext) -> OpResult:
    """Each input with the profile marked on it: the same body, its face divided by the drawing."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter

    from stokes.geometry.operations.faces import face_list

    profile = profile_faces(ctx)
    outputs = []
    before = []
    marked: list[list[int]] = []
    for item in ctx.inputs:
        ctx.progress("solid", 0.4, f"marking {item.name}")
        check = ctx.check(item.shape)
        before.append(check)
        algo = BRepAlgoAPI_Splitter()
        algo.SetArguments(sc.listed([item.shape]))
        algo.SetTools(sc.listed(profile))
        algo.SetToFillHistory(True)
        algo.Build()
        if not algo.IsDone():
            raise OperationFailed(f"OCCT could not mark {item.name}")
        shape = algo.Shape()
        after = ctx.check(shape)
        if after["solids"] != check["solids"]:
            raise OperationInvalid(
                "the sketch runs through the body: draw it on one of its flat faces",
                details={"parameter": "origin"},
            )
        if len(face_list(shape)) <= len(face_list(item.shape)):
            raise OperationInvalid(
                f"the sketch does not lie on a flat face of {item.name}: move its plane onto one",
                details={"parameter": "origin"},
            )
        report = {"check_after": after}
        outputs.append(OpOutput(item.name, shape, algo.History(), report=report))
        marked.append(_same_faces(face_list(shape), profile))
    ctx.progress("solid", 1.0, "marked")
    # The new faces' ids on each output, so a client can pick what was just drawn.
    return OpResult(
        outputs, report={"combine": "imprint", "check_before": before, "marked": marked}
    )


def _same_faces(faces: list[Any], drawn: list[Any]) -> list[int]:  # Any: TopoDS_Face
    """The faces with the centre and area of a drawn one, by index. A profile that ran over the
    edge of its face has none: what is left of it is not what was drawn."""

    def measured(face: Any) -> tuple[float, float, float, float]:  # Any: TopoDS_Face
        from OCP.BRepGProp import BRepGProp
        from OCP.GProp import GProp_GProps

        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        centre = props.CentreOfMass()
        return centre.X(), centre.Y(), centre.Z(), props.Mass()

    wanted = [measured(face) for face in drawn]
    found = []
    for index, face in enumerate(faces):
        x, y, z, area = measured(face)
        if any(
            math.dist((x, y, z), w[:3]) < 10 * SEAT and abs(area - w[3]) <= 1e-4 * w[3]
            for w in wanted
        ):
            found.append(index)
    return found


def _name(ctx: OpContext) -> str:
    """What a new body is called: the shape it is, or ``body`` for a drawn sketch."""
    profile = str(ctx.params.get("profile", "rectangle"))
    if str(ctx.params.get("method", "extrude")) == "extrude":
        return {
            "airfoil": "wing",
            "rectangle": "box",
            "circle": "cylinder",
            "polygon": "prism",
        }.get(profile, "body")
    if profile != "circle":
        return "body"
    return "ring" if sc.number(ctx, "axis_distance", 0.02) else "sphere"


def _pulled(ctx: OpContext) -> object:
    """The profile along the plane's normal; a negative distance pulls the other way."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location

    depth = ctx.mm(sc.number(ctx, "depth", 0.01))
    if depth == 0.0:
        raise OperationInvalid("the pull distance is zero", details={"parameter": "depth"})
    _, _, w = sc.PLANES[sc.choice(ctx, "plane", tuple(sc.PLANES))]
    faces = profile_faces(ctx)
    shape = rm.joined(faces)
    if bool(ctx.params.get("symmetric", False)):
        back = gp_Trsf()
        back.SetTranslation(gp_Vec(*(-depth / 2 * k for k in w)))
        shape = shape.Moved(TopLoc_Location(back))
    maker = BRepPrimAPI_MakePrism(shape, gp_Vec(*(depth * k for k in w)))
    if not maker.IsDone():
        raise OperationFailed("OCCT could not pull the profile")
    return maker.Shape()


def _revolved(ctx: OpContext) -> object:
    """The profile about the plane's second axis, on whichever side of it the profile lies."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt

    angle = sc.number(ctx, "angle", FULL_TURN)
    if not 0.0 < angle <= FULL_TURN + 1e-9:
        raise OperationInvalid(
            "a revolve turns by more than 0 and at most a full turn", details={"parameter": "angle"}
        )
    drawn = str(ctx.params.get("profile")) == "custom"
    faces = profile_faces(ctx, 0.0 if drawn else rm.length(ctx, "axis_distance", 0.02))
    u, v, _ = sc.PLANES[sc.choice(ctx, "plane", tuple(sc.PLANES))]
    origin = sc.three(ctx, "origin")
    low, high = _reach(faces, origin, u)
    if not drawn and high > 1e-6 and abs(low + high) <= 1e-3 * high:
        # A shape set on the axis itself is the half of it turned round: a circle makes a sphere
        room = 4.0 * max(high, *(abs(end) for end in _reach(faces, origin, v)))
        faces = [_half(face, origin, u, v, room) for face in faces]
        low = 0.0
    if low < -1e-6 and high > 1e-6:
        raise OperationInvalid(
            "the profile crosses the revolve axis: keep it on one side of the plane's second axis",
            details={"from": low, "to": high},
        )
    axis = gp_Ax1(gp_Pnt(*origin), gp_Dir(*v))
    shape = rm.joined(faces)
    full = angle >= FULL_TURN - 1e-9
    maker = (
        BRepPrimAPI_MakeRevol(shape, axis) if full else BRepPrimAPI_MakeRevol(shape, axis, angle)
    )
    if not maker.IsDone():
        raise OperationFailed("OCCT could not revolve the profile")
    return maker.Shape()


def _half(face: object, origin: sc.Vec, u: sc.Vec, v: sc.Vec, size: float) -> object:
    """The part of a face on the far side of the axis along u; ``size`` is wider than the face."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    from stokes.geometry.operations.faces import face_list

    w = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    corner = [o - 0.5 * size * (b + c) for o, b, c in zip(origin, v, w, strict=True)]
    room = BRepPrimAPI_MakeBox(gp_Ax2(gp_Pnt(*corner), gp_Dir(*w), gp_Dir(*u)), size, size, size)
    cut = BRepAlgoAPI_Common(face, room.Shape())
    if not cut.IsDone():
        raise OperationFailed("OCCT could not halve the profile at the axis")
    kept: list[object] = face_list(cut.Shape())
    if len(kept) != 1:
        raise OperationFailed("the profile has no single half beside the axis")
    return kept[0]


def _reach(faces: list[object], origin: sc.Vec, u: sc.Vec) -> tuple[float, float]:
    """How far the profile lies along u from the axis, in mm."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    for face in faces:
        BRepBndLib.AddOptimal_s(face, box, True, False)
    lo, hi = box.CornerMin(), box.CornerMax()
    ends = [
        sum((p - o) * k for p, o, k in zip(corner, origin, u, strict=True))
        for corner in ((lo.X(), lo.Y(), lo.Z()), (hi.X(), hi.Y(), hi.Z()))
    ]
    return min(ends), max(ends)

"""The ``push_pull`` operation: move picked faces along their own normal, and the body follows.

A positive distance adds material, a negative one takes it away. The faces around a flat face
extend or shorten to meet it; a cylinder gets a larger or smaller radius (a bore with a positive
distance gets narrower, since that adds material). Exact, and on an imported body as well as on one
made here: the direct editing a STEP file with no history needs.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpResult
from stokes.geometry.operations.pick_facts import picked


def run(ctx: OpContext) -> OpResult:
    """Offset the picked faces of the one input."""
    body = sc.one_body(ctx, "push or pull")
    distance = ctx.mm(sc.number(ctx, "distance", 0.001))
    if distance == 0.0:
        raise OperationInvalid("the distance is zero", details={"parameter": "distance"})
    report: dict[str, Any] = {}  # Any: JSON
    faces = picked(ctx, "faces", report)
    if not faces:
        raise OperationInvalid("pick the faces first", details={"parameter": "faces"})
    ctx.progress("solid", 0.2, f"{len(faces)} face(s)")
    before = ctx.check(body.shape)
    shape, history = _moved(ctx, body.shape, faces, distance, before["volume"])
    at, way = sc.middle_of(faces[0])
    report["handle"] = sc.handle(sc.add(at, way, distance), way)
    report |= {"faces": len(faces), "check_before": [before]}
    word = "the pull" if distance > 0 else "the push"
    return sc.finish(ctx, body.name, shape, history, report, word)


def _moved(
    ctx: OpContext, shape: Any, faces: list[Any], distance: float, volume: float
) -> tuple[Any, Any]:  # Any: OCP shape and faces in, shape and history out
    """The faces offset with their neighbours extended; flat faces fall back to a straight pull."""
    maker = _offset(shape, faces, distance)
    if maker is not None and not maker.Shape().IsNull():
        made = _solid(maker.Shape())
        after = ctx.check(made)
        grew = after["volume"] > volume
        if after["valid"] and after["solids"] and grew == (distance > 0):
            return made, sc.history_of(shape, maker)
    flat = [sc.planar(face) for face in faces]
    if any(f is None for f in flat):
        raise OperationFailed(
            "these faces cannot move that far: the faces beside them do not reach. Try a smaller "
            "distance, or fewer faces at once"
        )
    prisms = [_prism(face, f[1], distance) for face, f in zip(faces, flat, strict=True) if f]
    return sc.boolean("fuse" if distance > 0 else "cut", shape, prisms)


def _offset(shape: Any, faces: list[Any], distance: float) -> Any | None:  # Any: OCP
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Mode
    from OCP.GeomAbs import GeomAbs_JoinType

    maker = BRepOffset_MakeOffset()
    try:
        maker.Initialize(
            shape,
            0.0,
            sc.TOLERANCE,
            BRepOffset_Mode.BRepOffset_Skin,
            False,
            False,
            GeomAbs_JoinType.GeomAbs_Intersection,
            False,
            False,
        )
        for face in faces:
            maker.SetOffsetOnFace(face, distance)
        maker.MakeOffsetShape()
        return maker if maker.IsDone() else None
    except Exception:  # OCCT's failures share no Python base class; the straight pull comes next
        return None


def _solid(shape: Any) -> Any:  # Any: OCP TopoDS_Shape
    """The offset as a solid: OCCT hands it back as the closed shell round it."""
    shells = [] if rm.solids(shape) else rm.loose_shells(shape)
    return rm.make_solid(shells[0]) if len(shells) == 1 else shape


def _prism(face: Any, normal: sc.Vec, distance: float) -> Any:  # Any: OCP face in, solid out
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec

    return BRepPrimAPI_MakePrism(face, gp_Vec(*(distance * k for k in normal))).Shape()

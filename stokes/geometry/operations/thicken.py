"""The ``thicken`` operation: an open sheet of faces turned into a solid of one thickness.

What a mid-surface model or a vane drawn without thickness needs before it can be meshed as a body,
or stand in a flow. ``both`` puts half the thickness on each side, so the sheet ends up in the
middle; ``front`` and ``back`` keep one side where the sheet is, ``front`` being the side its faces
point to.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import MM_PER_M, OpContext, OpResult
from stokes.geometry.operations.faces import face_list

SIDES = ("both", "front", "back")


def run(ctx: OpContext) -> OpResult:
    """Give the one input, a sheet, its thickness."""
    body = sc.one_body(ctx, "a thickness")
    thickness = sc.positive(ctx, "thickness", 0.001, "the thickness")
    side = sc.choice(ctx, "side", SIDES)
    if rm.solids(body.shape):
        raise OperationInvalid(
            f"{body.name} is a solid already: move its faces with Push/pull, or hollow it with "
            "Shell",
            details={"inputs": 1},
        )
    before = ctx.check(body.shape)
    if rm.free_edges(body.shape) == 0:
        raise OperationInvalid(
            f"{body.name} is closed all round: make it a solid, then hollow it with Shell",
            details={"inputs": 1},
        )
    sheets = _sheets(body.shape)
    ctx.progress("solid", 0.2, f"{len(sheets)} sheet(s)")
    made = []
    for sheet in sheets:
        if side == "both":
            front, back = _layer(sheet, 0.5 * thickness), _layer(sheet, -0.5 * thickness)
            made.append(sc.boolean("fuse", front, [back])[0])
        else:
            made.append(_layer(sheet, thickness if side == "front" else -thickness))
    shape = made[0] if len(made) == 1 else rm.joined(made)
    report = {"side": side, "sheets": len(sheets), "check_before": [before]}
    result = sc.finish(ctx, body.name, shape, None, report, "the thickness")
    volume = result.report["check_after"]["volume"] * MM_PER_M**3
    flat = thickness * sum(sc.area_of(face) for face in face_list(body.shape))
    if not 0.5 * flat < volume < 2.0 * flat:
        raise OperationFailed(
            f"{body.name} bends more tightly than it is to be thick: try a smaller thickness",
            details={"parameter": "thickness"},
        )
    return result


def _sheets(shape: Any) -> list[Any]:  # Any: OCP TopoDS_Shape in, shells out
    """The connected sheets: the shells the body has, or its loose faces sewn along shared edges."""
    shells = rm.loose_shells(shape)
    held = sum(len(face_list(shell)) for shell in shells)
    if shells and held == len(face_list(shape)):
        return list(shells)
    sewn = rm.sew([shape], sc.TOLERANCE, False).SewedShape()
    shells = rm.loose_shells(sewn)
    loose = [f for f in face_list(sewn) if not any(_holds(shell, f) for shell in shells)]
    return [*shells, *loose]


def _holds(shell: Any, face: Any) -> bool:  # Any: OCP shell and face
    return any(face.IsSame(other) for other in face_list(shell))


def _layer(sheet: Any, distance: float) -> Any:  # Any: OCP shell or face in, solid out
    """The solid between the sheet and itself moved ``distance`` mm along its normals."""
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Mode
    from OCP.GeomAbs import GeomAbs_JoinType

    maker = BRepOffset_MakeOffset()
    try:
        maker.Initialize(
            sheet,
            distance,
            sc.TOLERANCE,
            BRepOffset_Mode.BRepOffset_Skin,
            False,
            False,
            GeomAbs_JoinType.GeomAbs_Intersection,
            True,  # with walls between the two sheets
            False,
        )
        maker.MakeOffsetShape()
        shape = maker.Shape() if maker.IsDone() else None
    except Exception as exc:  # OCCT's failures share no Python base class
        raise OperationFailed(_TOO_THICK) from exc
    if shape is None or shape.IsNull():
        raise OperationFailed(_TOO_THICK)
    if not rm.solids(shape):
        shells = rm.loose_shells(shape)
        if len(shells) != 1:
            raise OperationFailed(_TOO_THICK)
        shape = rm.make_solid(shells[0])
    return shape


_TOO_THICK = "OCCT could not make this thickness: try a thinner one"

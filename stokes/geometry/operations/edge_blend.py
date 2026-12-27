"""The ``edge_blend`` operation: round (``fillet``) or bevel (``chamfer``) picked edges of a body.

Exact: a fillet of a straight edge is a cylinder, of two that meet a sphere. All picked edges are
one feature, so corners where they meet come out right. A radius the body has no room for is
refused with the largest that fits, found by trying: OCCT itself says only that it failed.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import MM_PER_M, OpContext, OpResult
from stokes.geometry.operations.pick_facts import picked

KINDS = ("fillet", "chamfer")
_WORDS = {"fillet": "the fillet", "chamfer": "the chamfer"}


def run(ctx: OpContext) -> OpResult:
    """Blend the picked edges of the one input."""
    body = sc.one_body(ctx, "a fillet or a chamfer")
    kind = sc.choice(ctx, "kind", KINDS)
    size = sc.positive(ctx, "size", 0.001, "the radius" if kind == "fillet" else "the distance")
    report: dict[str, Any] = {}  # Any: JSON
    edges = _distinct(picked(ctx, "edges", report))
    if not edges:
        raise OperationInvalid("pick the edges first", details={"parameter": "edges"})
    ctx.progress("solid", 0.2, f"{len(edges)} edge(s)")
    maker = _blend(kind, body.shape, edges, size)
    if maker is None:
        fits = _largest(kind, body.shape, edges, size)
        hint = f"; the largest that works is about {fits:.3g} mm" if fits else ""
        raise OperationFailed(
            f"{_WORDS[kind]} of {size:.4g} mm does not fit these edges{hint}",
            details={"size": size / MM_PER_M, "fits": fits / MM_PER_M if fits else None},
        )
    history = sc.history_of(body.shape, maker)
    report["handle"] = sc.handle(*sc.middle_of_edge(body.shape, edges[0]))
    report |= {"kind": kind, "edges": len(edges), "check_before": [ctx.check(body.shape)]}
    return sc.finish(ctx, body.name, maker.Shape(), history, report, _WORDS[kind])


def _distinct(edges: list[Any]) -> list[Any]:  # Any: TopoDS_Edge
    out: list[Any] = []
    for edge in edges:
        if not any(edge.IsSame(seen) for seen in out):
            out.append(edge)
    return out


def _blend(kind: str, shape: Any, edges: list[Any], size: float) -> Any | None:  # Any: OCP
    """The finished maker, or None when OCCT could not or the result is not a sound solid."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet

    make = BRepFilletAPI_MakeFillet if kind == "fillet" else BRepFilletAPI_MakeChamfer
    try:
        maker: Any = make(shape)  # Any: OCP BRepFilletAPI maker
        for edge in edges:
            maker.Add(size, edge)
        maker.Build()
        if not maker.IsDone() or not BRepCheck_Analyzer(maker.Shape()).IsValid():
            return None
    except Exception:  # OCCT's failures (StdFail_NotDone, Standard_Failure) share no Python base
        return None
    return maker


def _largest(kind: str, shape: Any, edges: list[Any], size: float) -> float:  # Any: OCP
    """The largest size below ``size`` that works, to about 3 %; 0 when none was found."""
    low, high = 0.0, size
    for _ in range(9):
        middle = (low + high) / 2
        if _blend(kind, shape, edges, middle) is None:
            high = middle
        else:
            low = middle
        if low and (high - low) < 0.03 * low:
            break
    return low

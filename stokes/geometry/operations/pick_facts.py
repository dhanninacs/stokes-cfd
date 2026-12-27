"""What :mod:`stokes.geometry.pick_rules` asks of a body, read from its exact B-rep (ADR-0065), and
the faces or edges a feature works on: the ones its rule picks, or the ones it names.

Import rule: OCP inside the functions, as everywhere in the package.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationInvalid
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import MM_PER_M, OpContext
from stokes.geometry.pick_rules import (
    EdgeFacts,
    FaceFacts,
    Rule,
    Vec,
    describe,
    pick_edges,
    pick_faces,
    validate_rule,
)

_SURFACES = ("plane", "cylinder", "cone", "sphere", "torus")
_CURVES = {"bspline": "spline", "bezier": "spline"}


def picked(ctx: OpContext, kind: str, report: dict[str, Any]) -> list[Any]:  # Any: JSON; shapes
    """The ``faces`` or ``edges`` of the one input that the feature works on, and which they were
    in ``report``. A rule wins over a list: it is what the model means, the list is where that was
    when it was picked."""
    rules: list[Rule] = validate_rule(ctx.params.get("where"), kind)
    if not rules:
        members = sc.members(ctx, kind)
        return ctx.faces(members) if kind == "faces" else ctx.edges(members)
    from stokes.geometry.operations.faces import face_list, subshape_list

    shape = sc.one_body(ctx, "a pick rule").shape
    faces = face_facts(shape)
    if kind == "faces":
        ids, shapes, count = pick_faces(rules, faces), face_list(shape), len(faces)
    else:
        edges = edge_facts(shape)
        ids, shapes, count = pick_edges(rules, edges, faces), subshape_list(shape, "edge"), 0
        count = len(edges)
    if not ids:
        raise OperationInvalid(
            f"no {describe(rules, kind)}: the body has {count} {kind} and none is that",
            details={"parameter": "where", kind: count},
        )
    report["picked"] = {kind: ids}
    return [shapes[i] for i in ids]


def face_facts(shape: Any) -> list[FaceFacts]:  # Any: TopoDS_Shape
    """Every face, numbered as picks number them."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    from stokes.geometry.operations.faces import face_list

    out = []
    for index, face in enumerate(face_list(shape)):
        surface = BRepAdaptor_Surface(face)
        word = _word(surface.GetType(), "GeomAbs_")
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face, props)
        centre = props.CentreOfMass()
        flat = sc.planar(face)
        low, high = _box(face)
        out.append(
            FaceFacts(
                index,
                word if word in _SURFACES else "other",
                _metres((centre.X(), centre.Y(), centre.Z())),
                None if flat is None else flat[1],
                props.Mass() / MM_PER_M**2,
                _surface_radius(surface, word),
                low,
                high,
            )
        )
    return out


def edge_facts(shape: Any) -> list[EdgeFacts]:  # Any: TopoDS_Shape
    """Every edge with a length, numbered as picks number them, with the faces it bounds. The seam
    where a round face closes on itself is left out: no one sees an edge there."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepGProp import BRepGProp
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.GProp import GProp_GProps

    from stokes.geometry.operations.faces import face_list, subshape_list

    edges = subshape_list(shape, "edge")
    around: list[list[int]] = [[] for _ in edges]
    seams: set[int] = set()
    buckets: dict[int, list[int]] = {}
    for index, edge in enumerate(edges):
        buckets.setdefault(hash(edge), []).append(index)
    for number, face in enumerate(face_list(shape)):
        for edge in subshape_list(face, "edge"):
            for index in buckets.get(hash(edge), ()):
                if edges[index].IsSame(edge) and number not in around[index]:
                    around[index].append(number)
                    if BRep_Tool.IsClosed_s(edge, face):
                        seams.add(index)
    out = []
    for index, edge in enumerate(edges):
        if index in seams or BRep_Tool.Degenerated_s(edge):
            continue
        curve = BRepAdaptor_Curve(edge)
        word = _word(curve.GetType(), "GeomAbs_").removesuffix("curve")
        word = _CURVES.get(word, word)
        props = GProp_GProps()
        BRepGProp.LinearProperties_s(edge, props)
        centre = props.CentreOfMass()
        point, along = gp_Pnt(), gp_Vec()
        curve.D1((curve.FirstParameter() + curve.LastParameter()) / 2, point, along)
        low, high = _box(edge)
        out.append(
            EdgeFacts(
                index,
                word if word in ("line", "circle", "ellipse", "spline") else "other",
                _metres((centre.X(), centre.Y(), centre.Z())),
                (along.X(), along.Y(), along.Z()),
                props.Mass() / MM_PER_M,
                curve.Circle().Radius() / MM_PER_M if word == "circle" else None,
                low,
                high,
                tuple(around[index]),
            )
        )
    return out


def _word(kind: Any, prefix: str) -> str:  # Any: a GeomAbs enum value
    return str(kind.name).removeprefix(prefix).lower()


def _surface_radius(surface: Any, word: str) -> float | None:  # Any: BRepAdaptor_Surface
    if word == "cylinder":
        return float(surface.Cylinder().Radius()) / MM_PER_M
    if word == "sphere":
        return float(surface.Sphere().Radius()) / MM_PER_M
    if word == "torus":
        return float(surface.Torus().MinorRadius()) / MM_PER_M
    return None


def _box(shape: Any) -> tuple[Vec, Vec]:  # Any: TopoDS_Shape
    """The exact box, with no tolerance added: a face at an end must read as at it."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    low, high = box.CornerMin(), box.CornerMax()
    return _metres((low.X(), low.Y(), low.Z())), _metres((high.X(), high.Y(), high.Z()))


def _metres(v: Vec) -> Vec:
    return v[0] / MM_PER_M, v[1] / MM_PER_M, v[2] / MM_PER_M

"""The ``flow_volume`` operation: the fluid inside solid bodies, from their openings (ADR-0065).

What a CAD program's volume extract does. The openings are the faces or edges picked: a flat face
with holes in it (the end of a tube, a flange) gives the rim of each hole, edges give the loops they
make. With nothing picked, every hole in a flat face counts. Each rim is closed with a cap, the
space the caps and the bodies enclose is found, and the part of it that is not the bodies' own
material is the fluid. No seed point and no cap tag to prepare, which is what ``extract_fluid`` asks
for; that one stays for surfaces and for open shells.

Every opening of the fluid gets a tag of its own, ``opening_1`` and so on, largest first, and the
surface that touches the bodies ``walls``: the inlet and the outlet are there to be named. A hole
that leads nowhere (a bolt hole through a flange) makes a volume too, so only the largest volume is
kept unless ``all_volumes`` asks for each.

Import rule: OCP inside the functions, as everywhere in the package.
"""

from __future__ import annotations

from typing import Any

from stokes.geometry.errors import OperationFailed, OperationInvalid
from stokes.geometry.operations import solid_common as sc
from stokes.geometry.operations.base import OpContext, OpOutput, OpResult
from stokes.geometry.operations.cap import _planar_cap, _smooth_cap
from stokes.geometry.pick_rules import EDGE_TESTS, FACE_TESTS

MOST_OPENINGS = 200


def run(ctx: OpContext) -> OpResult:
    """Cap the openings and take the space inside."""
    if not ctx.inputs:
        raise OperationInvalid("pick the bodies the fluid flows through")
    before = [ctx.check(item.shape) for item in ctx.inputs]
    ctx.progress("fluid", 0.1, "finding the openings")
    report: dict[str, Any] = {"check_before": before}  # Any: JSON
    loops = _openings(ctx, report)
    if len(loops) > MOST_OPENINGS:
        raise OperationInvalid(f"{len(loops)} openings: pick the ones the fluid uses")
    caps = []
    for loop in loops:
        cap = _planar_cap(loop) or _smooth_cap(loop)
        if cap is None:
            raise OperationFailed("OCCT could not close one of the openings")
        caps.append(cap)
    ctx.progress("fluid", 0.3, f"closing {len(caps)} opening(s)")
    volumes = _enclosed(ctx, caps)
    if not volumes:
        raise OperationInvalid(
            f"the {len(caps)} opening(s) enclose no space inside the bodies: pick every opening "
            "the fluid passes, or check that the bodies touch",
            details={"openings": len(caps)},
        )
    if not bool(ctx.params.get("all_volumes", False)):
        volumes = volumes[:1]
    outputs = []
    openings = 0
    for index, (shape, history) in enumerate(volumes):
        name = f"{ctx.inputs[0].name}_fluid" + (f"_{index + 1}" if index else "")
        after = ctx.check(shape)
        tags = _tags(shape, caps, history, openings, index)
        openings += sum(tag.startswith("opening_") for tag in tags)
        outputs.append(OpOutput(name, shape, None, tags, {"check_after": after}))
    faults = [o.name for o in outputs if not o.report["check_after"]["valid"]]
    ctx.progress("fluid", 1.0, "the fluid is ready")
    report |= {"openings": len(caps), "volumes": len(outputs)}
    return OpResult(
        outputs,
        report=report,
        warnings=[f"{n} has faults: check it before meshing" for n in faults],
    )


# ------------------------------------------------------------------ openings
def _openings(ctx: OpContext, report: dict[str, Any]) -> list[Any]:  # Any: JSON; TopoDS_Wire
    """The rims to close: from the pick, or every hole in a flat face."""
    from stokes.geometry.operations.faces import face_list

    where = ctx.params.get("where") or []
    faces: list[Any] = []  # Any: TopoDS_Face
    edges: list[Any] = []  # Any: TopoDS_Edge
    if where:
        faces, edges = _by_rule(ctx, where, report)
    else:
        members = sc.members(ctx, "openings")
        faces = ctx.faces([m for m in members if "faces" in m])
        edges = ctx.edges([m for m in members if "edges" in m])
    if faces or edges:
        loops = [rim for face in faces for rim in _rims(face)] + _loops(edges)
        if not loops:
            raise OperationInvalid(
                "the picked faces have no hole in them, and the edges make no loop: pick the rim "
                "of each opening, or the flat face around it",
                details={"parameter": "openings"},
            )
        return loops
    found = [
        rim
        for item in ctx.inputs
        for face in face_list(item.shape)
        if sc.planar(face) is not None
        for rim in _rims(face)
    ]
    if not found:
        raise OperationInvalid(
            "no opening was found: the bodies have no hole in a flat face. Pick the edges round "
            "each opening",
            details={"parameter": "openings"},
        )
    return found


def _by_rule(
    ctx: OpContext, rules: list[dict[str, Any]], report: dict[str, Any]
) -> tuple[list[Any], list[Any]]:  # Any: JSON rules; TopoDS faces and edges
    """The faces and edges of every body that the rules pick; a rule that could mean either picks
    faces."""
    from stokes.geometry.operations.faces import face_list, subshape_list
    from stokes.geometry.operations.pick_facts import edge_facts, face_facts
    from stokes.geometry.pick_rules import describe, pick_edges, pick_faces

    of_faces = [r for r in rules if set(r) <= FACE_TESTS]
    of_edges = [r for r in rules if not set(r) <= FACE_TESTS and set(r) <= EDGE_TESTS]
    faces: list[Any] = []  # Any: TopoDS_Face
    edges: list[Any] = []  # Any: TopoDS_Edge
    for item in ctx.inputs:
        facts = face_facts(item.shape)
        listed = face_list(item.shape)
        faces.extend(listed[i] for i in pick_faces(of_faces, facts))
        if of_edges:
            all_edges = subshape_list(item.shape, "edge")
            ids = pick_edges(of_edges, edge_facts(item.shape), facts)
            edges.extend(all_edges[i] for i in ids)
    if not faces and not edges:
        raise OperationInvalid(
            f"no {describe(rules, 'faces or edges')} on these bodies",
            details={"parameter": "where"},
        )
    report["picked"] = {"faces": len(faces), "edges": len(edges)}
    return faces, edges


def _rims(face: Any) -> list[Any]:  # Any: TopoDS_Face in, TopoDS_Wire out
    """The loops of a face other than the one round its outside: the holes in it."""
    from OCP.BRepTools import BRepTools

    from stokes.geometry.operations import repair_common as rm

    outer = BRepTools.OuterWire_s(face)
    return [w for w in rm.subshapes(face, "WIRE") if not w.IsSame(outer)]


def _loops(edges: list[Any]) -> list[Any]:  # Any: TopoDS_Edge in, TopoDS_Wire out
    """The closed loops loose edges make, whatever order they were picked in."""
    if not edges:
        return []
    from OCP.BRep import BRep_Tool
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_HSequenceOfShape

    loose, joined = TopTools_HSequenceOfShape(), TopTools_HSequenceOfShape()
    for edge in edges:
        loose.Append(edge)
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(loose, 1e-4, False, joined)
    wires = [TopoDS.Wire(joined.Value(i + 1)) for i in range(joined.Length())]
    return [w for w in wires if BRep_Tool.IsClosed_s(w)]


# ------------------------------------------------------------------ the space inside
def _enclosed(ctx: OpContext, caps: list[Any]) -> list[tuple[Any, Any]]:  # Any: TopoDS_Face, OCP
    """The spaces the bodies and the caps close off, largest first, without the bodies' own
    material, each with the history of the whole."""
    from OCP.BOPAlgo import BOPAlgo_MakerVolume
    from OCP.TopoDS import TopoDS

    from stokes.geometry.operations import repair_common as rm
    from stokes.geometry.operations.faces import face_list

    faces = [f for item in ctx.inputs for f in face_list(item.shape)]
    maker: Any = BOPAlgo_MakerVolume()  # Any: an OCP BOPAlgo_MakerVolume
    maker.SetArguments(sc.listed([*faces, *caps]))
    maker.SetIntersect(True)
    maker.SetAvoidInternalShapes(True)
    maker.SetToFillHistory(True)
    ctx.progress("fluid", 0.5, "making the volume")
    maker.Perform()
    if maker.HasErrors():
        raise OperationFailed("OCCT could not make a volume from these bodies and openings")
    history = maker.History()
    found = []
    for piece in rm.subshapes(maker.Shape(), "SOLID"):
        solid = TopoDS.Solid(piece)
        if _touches(solid, caps, history) and not _is_material(ctx, solid):
            found.append((ctx.check(solid)["volume"], solid))
    found.sort(key=lambda item: -item[0])
    return [(solid, history) for _, solid in found]


def _cap_faces(shape: Any, caps: list[Any], history: Any) -> list[list[Any]]:  # Any: OCP
    """The faces of ``shape`` each cap became."""
    from stokes.geometry.operations.faces import face_list

    own = face_list(shape)
    return [[f for f in own if any(f.IsSame(new) for new in sc.now(history, cap))] for cap in caps]


def _touches(solid: Any, caps: list[Any], history: Any) -> bool:  # Any: OCP
    return any(_cap_faces(solid, caps, history))


def _is_material(ctx: OpContext, solid: Any) -> bool:  # Any: TopoDS_Solid
    """Whether the space is one of the bodies: a point just inside it lies in one."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_State

    from stokes.geometry.operations.faces import face_list

    at, way = sc.middle_of(max(face_list(solid), key=sc.area_of))
    step = 1e-3 * max(sc.area_of(f) for f in face_list(solid)) ** 0.5
    inside = gp_Pnt(*sc.add(at, way, -step))
    for item in ctx.inputs:
        test = BRepClass3d_SolidClassifier(item.shape)
        test.Perform(inside, 1e-7)
        if test.State() == TopAbs_State.TopAbs_IN:
            return True
    return False


def _tags(
    shape: Any, caps: list[Any], history: Any, before: int, volume: int
) -> dict[str, list[Any]]:  # Any: OCP
    """``opening_1`` ... largest first, and ``walls`` for the rest. The next volume counts on from
    the one before it, so that two flows through one part have an inlet and an outlet each."""
    from stokes.geometry.operations.faces import face_list

    groups = [g for g in _cap_faces(shape, caps, history) if g]
    groups.sort(key=lambda g: -sum(sc.area_of(f) for f in g))
    tags = {f"opening_{before + i + 1}": faces for i, faces in enumerate(groups)}
    caught = [f for g in groups for f in g]
    walls = [f for f in face_list(shape) if not any(f.IsSame(c) for c in caught)]
    rest = f"walls_{volume + 1}" if volume else "walls"
    return {**tags, rest: walls} if walls else tags

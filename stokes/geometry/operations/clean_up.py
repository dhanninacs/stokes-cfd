"""The ``clean_up`` operation: the small details of a body taken away by kind and size (ADR-0073).

One output, ``<input>_cleaned``. What counts as a detail, and how large it is, is
:mod:`stokes.geometry.details`; this module removes the ones up to the size given for their kind.
A size of 0 leaves a kind alone, and a detail that holds a face to be kept stays: one of ``keep``,
or one that the rule ``keep_where`` picks.

**Kinds that are a group of faces** go through ``BRepAlgoAPI_Defeaturing``, which grows the faces
round them. All of a kind are tried at once; when that fails or the body comes out unsound, each
half of them by itself, down to one, so that a single hole OCCT cannot close does not cost the
other ninety-nine. What could not be removed is in the report with its place, and the run goes on.
The body is read again after each kind, since the faces have other numbers then: studs and pockets
first (with the rounds at their feet), then holes, chamfers and fillets.

**Hollows and loose solids** are taken out of the shape. **Narrow and small faces** are removed in
the same way as a feature, and what is left of them, with the **short edges**, is merged into its
neighbours by Shape Healing's small-face and wireframe tools.

A result is taken only when it is valid, as closed as before, holds as many solids, and its volume
changed by no more than the boxes round what went: OCCT can answer "done" with a body that is not.

Import rule: OCP inside the functions, as everywhere in the package.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from types import SimpleNamespace
from typing import Any

from stokes.geometry.details import FEATURES, MERGED, WHOLE, Detail, chosen, find
from stokes.geometry.operations import repair_common as rm
from stokes.geometry.operations import unify as unify_op
from stokes.geometry.operations.base import MM_PER_M, OpContext, OpOutput, OpResult
from stokes.geometry.operations.solid_common import members, one_body

ORDER: tuple[str, ...] = (
    *("small_bodies", "voids", "pockets", "bosses", "holes", "chamfers", "fillets"),
    *("small_faces", "narrow_faces"),
)
"""The kinds in the order they go; short edges come last."""
MOST_TOLD = 50
"""Details the report names of those that could not be removed."""

Shape = Any  # Any: an OCP TopoDS_Shape


class _Work:
    """The body as it is by now, how its faces got there, and what happened to the details."""

    def __init__(self, shape: Shape, keep: Sequence[Any]) -> None:
        from OCP.BRepTools import BRepTools_History

        self.shape = shape
        self.kept = list(keep)
        self.history: Any = BRepTools_History()
        self.removed: dict[str, int] = {}
        self.left: list[Detail] = []

    def details(self) -> list[Detail]:
        from stokes.geometry.operations.detail_facts import body_of

        return find(body_of(self.shape))

    def kept_ids(self) -> set[int]:
        from stokes.geometry.operations.faces import ids_of

        return set(ids_of(self.shape, self.kept)) if self.kept else set()

    def take(self, kind: str, shape: Shape, history: Any, count: int) -> None:
        self.kept = [image for face in self.kept for image in _images(history, face)]
        self.history.Merge(history)
        self.shape = shape
        self.removed[kind] = self.removed.get(kind, 0) + count


def run(ctx: OpContext) -> OpResult:
    """Take the details away kind by kind and (by default) unify what that left on one surface."""
    item = one_body(ctx, "a clean-up")
    limits = {k: rm.length(ctx, k, 0.0) / MM_PER_M for k in (*FEATURES, *MERGED, *WHOLE)}
    limits = {kind: size for kind, size in limits.items() if size > 0.0}
    keep = _kept(ctx, item.shape)
    before = ctx.check(item.shape)
    work = _Work(item.shape, keep)
    for number, kind in enumerate(k for k in ORDER if k in limits):
        ctx.progress("clean_up", 0.05 + 0.08 * number, f"removing {kind.replace('_', ' ')}")
        found = chosen(work.details(), {kind: limits[kind]}, work.kept_ids())
        if kind in WHOLE:
            _drop_whole(work, kind, found)
        else:
            _remove(work, kind, found)
    small = max(limits.get(kind, 0.0) for kind in MERGED)
    if small > 0.0:
        ctx.progress("clean_up", 0.85, "merging what is too small")
        _merge_small(work, limits)
    warnings = []
    if not work.removed:
        warnings.append("no detail is that small, so the body is as it was")
    elif bool(ctx.params.get("unify", True)):
        shape, history = unify_op.merge(
            work.shape,
            ctx.mm(unify_op.DEFAULT_LINEAR_TOLERANCE),
            unify_op.DEFAULT_ANGULAR_TOLERANCE,
            work.kept,
            ctx,
        )
        if _sound(work.shape, shape, 0.0):
            work.take("unified", shape, history, 0)
            work.removed.pop("unified")
    if work.left:
        warnings.append(
            f"{len(work.left)} detail(s) could not be removed and were left as they were"
        )
    after = ctx.check(work.shape)
    report = {
        "removed": work.removed,
        "left": [d.to_json() for d in work.left[:MOST_TOLD]],
        "left_count": len(work.left),
        "faces_before": before["faces"],
        "faces_after": after["faces"],
        "volume_before": before["volume"],
        "volume_after": after["volume"],
        "check_before": [before],
        "check_after": after,
    }
    output = OpOutput(
        f"{item.name}_cleaned", work.shape, work.history, report={"check_after": after}
    )
    ctx.progress("clean_up", 1.0, f"cleaned: {after['faces']} face(s)")
    return OpResult([output], report=report, warnings=warnings)


def _kept(ctx: OpContext, shape: Shape) -> list[Any]:  # Any: TopoDS_Face
    from stokes.geometry.operations.pick_facts import face_facts
    from stokes.geometry.pick_rules import pick_faces, validate_rule

    keep = ctx.faces(members(ctx, "keep"))
    if rules := validate_rule(ctx.params.get("keep_where"), "faces"):
        faces = rm.faces(shape)
        keep += [faces[i] for i in pick_faces(rules, face_facts(shape))]
    return keep


def _images(history: Any, face: Any) -> list[Any]:  # Any: BRepTools_History, TopoDS_Face
    """What a face became: itself when nothing happened to it."""
    if rm.removed(history, face):
        return []
    return list(history.Modified(face)) or [face]


# ---------------------------------------------------------------- features
def _remove(work: _Work, kind: str, details: list[Detail]) -> None:
    """Remove these, all at once or in halves. A half that worked gives the others new faces, so
    each detail is held by its faces and followed."""
    faces = rm.faces(work.shape)
    waiting = [(d, [faces[i] for i in d.faces]) for d in details]
    groups = [waiting] if waiting else []
    while groups:
        group = groups.pop()
        now = [(d, own) for d, own in group if own]
        if not now:
            continue
        room = sum(_room(own) for _d, own in now)
        found = _grown_over([f for _d, own in now for f in own], work.shape)
        if found is not None and _sound(work.shape, found[0], room):
            shape, history = found
            work.take(kind, shape, history, len(now))
            groups = [
                [(d, [i for f in own for i in _images(history, f)]) for d, own in g] for g in groups
            ]
        elif len(now) == 1:
            work.left.append(now[0][0])
        else:
            half = len(now) // 2
            groups += [now[half:], now[:half]]


def _grown_over(faces: list[Any], shape: Shape) -> tuple[Shape, Any] | None:  # Any: a history
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Defeaturing

    from stokes.geometry.operations.defeature import _listed

    tool = BRepAlgoAPI_Defeaturing()
    tool.SetShape(shape)
    tool.AddFacesToRemove(_listed(faces))
    tool.SetRunParallel(False)
    tool.SetToFillHistory(True)
    try:
        tool.Build()
    except Exception:  # OCCT's failures share no base class; the detail is left as it was
        return None
    if not tool.IsDone():
        return None
    history = tool.History()
    # "Done" also when it gave up on some of them
    return (tool.Shape(), history) if all(rm.removed(history, f) for f in faces) else None


def _room(faces: list[Any]) -> float:  # Any: TopoDS_Face
    """The volume of the box round some faces, in m³: what taking them away can change at most."""
    from stokes.geometry.operations.pick_facts import _box

    boxes = [_box(face) for face in faces]
    low = [min(b[0][k] for b in boxes) for k in range(3)]
    high = [max(b[1][k] for b in boxes) for k in range(3)]
    return math.prod(h - x for x, h in zip(low, high, strict=True))


def _sound(before: Shape, after: Shape, room: float) -> bool:
    from stokes.geometry.operations.base import check_shape

    if after is None or after.IsNull():
        return False
    was, now = check_shape(before), check_shape(after)
    slack = 1e-6 * abs(was["volume"])
    return bool(
        now["faces"] > 0
        and (now["valid"] or not was["valid"])
        and (now["closed"] or not was["closed"])
        and now["solids"] == was["solids"]
        and abs(now["volume"] - was["volume"]) <= 1.05 * room + slack
    )


# ---------------------------------------------------------------- hollows and loose bodies
def _drop_whole(work: _Work, kind: str, details: list[Detail]) -> None:
    from OCP.ShapeBuild import ShapeBuild_ReShape

    if not details:
        return
    context = ShapeBuild_ReShape()
    gone = [set(d.faces) for d in details]
    for part in rm.subshapes(work.shape, "SHELL" if kind == "voids" else "SOLID"):
        if set(_ids(work.shape, part)) in gone:
            context.Remove(part)
    shape = context.Apply(work.shape)
    if shape is None or shape.IsNull() or not rm.faces(shape):
        work.left += details
        return
    work.take(kind, shape, _history(work.shape, context), len(details))


def _ids(shape: Shape, part: Shape) -> list[int]:
    from stokes.geometry.operations.faces import ids_of

    return list(ids_of(shape, rm.faces(part)))


def _history(shape: Shape, context: Any) -> Any:  # Any: ShapeBuild_ReShape, BRepTools_History
    from OCP.BRepTools import BRepTools_History

    history = BRepTools_History()
    stay = rm._held(rm.faces(context.Apply(shape)))
    for face in rm.faces(shape):
        image = context.Apply(face)
        if image is None or image.IsNull() or not rm._holds(stay, image):
            history.Remove(face)
        elif not image.IsSame(face):
            history.AddModified(face, image)
    return history


# ---------------------------------------------------------------- too small to be a face
def _merge_small(work: _Work, limits: dict[str, float]) -> None:
    """Merge what is left of the small faces, strips and edges into its neighbours."""
    from OCP.ShapeFix import ShapeFix_FixSmallFace, ShapeFix_Wireframe

    def small_faces(context: Any, size: float) -> Shape:  # Any: ShapeBuild_ReShape
        fixer = ShapeFix_FixSmallFace()
        fixer.Init(work.shape)
        fixer.SetContext(context)
        fixer.SetPrecision(size)
        fixer.FixSpotFace()
        fixer.FixStripFace()
        return fixer.Shape()

    def small_edges(context: Any, size: float) -> Shape:  # Any: ShapeBuild_ReShape
        wireframe = ShapeFix_Wireframe(work.shape)
        wireframe.SetContext(context)
        wireframe.SetPrecision(size)
        wireframe.ModeDropSmallEdges = True
        wireframe.FixSmallEdges()
        return wireframe.Shape()

    faces = max(limits.get("small_faces", 0.0), limits.get("narrow_faces", 0.0))
    _heal(work, "small_faces", "FACE", faces, small_faces)
    _heal(work, "short_edges", "EDGE", limits.get("short_edges", 0.0), small_edges)


def _heal(
    work: _Work, kind: str, what: str, limit: float, fix: Callable[[Any, float], Shape]
) -> None:  # Any: ShapeBuild_ReShape
    from OCP.ShapeBuild import ShapeBuild_ReShape

    if limit <= 0.0:
        return
    count = len(rm.unique(work.shape, what))
    context = ShapeBuild_ReShape()
    area = sum(_room([face]) ** (2.0 / 3.0) for face in rm.faces(work.shape))
    shape = fix(context, limit * MM_PER_M)
    if shape is None or shape.IsNull():
        return
    fewer = count - len(rm.unique(shape, what))
    if fewer > 0 and _sound(work.shape, shape, area * limit):
        inputs = [SimpleNamespace(shape=work.shape)]
        history = rm.history_from_contexts(inputs, [context])  # type: ignore[arg-type]
        work.take(kind, shape, history, fewer)
        if kind == "small_faces":
            work.left = [d for d in work.left if d.kind not in ("small_faces", "narrow_faces")]

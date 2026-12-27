"""A solid as an implicit recipe (ADR-0065): what lets a blend, a lattice, an offset or a shape
optimisation read a body made with the solid tools.

The other direction is :mod:`stokes.geometry.operations.exact_of`. Here each solid operation is said
again in the implicit builders' words (:mod:`stokes.geometry.operations.implicit`), from its SI
parameters, so the field is the shape itself and not a sampling of its triangles, and it follows the
model's parameters like any implicit body. A few shapes have a builder of their own for it
(``implicit_pipe``, ``implicit_coil``, ``implicit_transition``: :mod:`stokes.implicit.sweeps`).

What a field cannot say exactly is refused with what to do instead: a fillet of picked edges, a
pulled face, a shell open at picked faces, and a body that was imported.

Pure: dictionaries in, dictionaries out. Import rule: the standard library and the errors.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from stokes.geometry.errors import OperationInvalid

Recipe = dict[str, Any]  # Any: JSON
AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}
NORMALS = {"xy": AXES["z"], "yz": AXES["x"], "zx": AXES["y"]}
CLEAR = 1e-3
"""Metres a drill starts above the face it goes into."""

_REFUSED = {
    "edge_blend": "a fillet or chamfer of picked edges has no implicit form: use the implicit tool "
    "before it, or round the seams with a blended Union",
    "push_pull": "a pulled face has no implicit form: change the size it comes from instead",
    "thicken": "a thickened sheet has no implicit form",
    "defeature": "a body with faces removed has no implicit form",
    "clean_up": "a cleaned body has no implicit form",
    "enclosure": "an enclosure has no implicit form: subtract the body from a box instead",
    "flow_volume": "an extracted fluid has no implicit form: model the fluid itself, or subtract "
    "the solid from a box",
}


def recipe_of(
    op_type: str,
    params: Recipe,
    inputs: Sequence[Recipe],
    tools: Sequence[Recipe],
    output: int,
    report: Recipe,
    reach: float,
) -> Recipe:
    """Output ``output`` of a solid operation as an implicit recipe. ``report`` is the operation's
    last run (where a hole went), ``reach`` a length in metres past every point of the body."""
    build = _BUILDERS.get(op_type)
    if build is None:
        raise OperationInvalid(
            _REFUSED.get(op_type, "this body has no implicit form: it was not made with the tools"),
            details={"type": op_type},
        )
    made: Recipe = build(params, list(inputs), list(tools), output, {**report, "reach": reach})
    return made


def _recipe(kind: str, params: Recipe, inputs: Sequence[Recipe] = (), **more: Any) -> Recipe:
    return {"type": kind, "params": params, "inputs": list(inputs), **more}


def _union(bodies: Sequence[Recipe]) -> Recipe:
    if len(bodies) == 1:
        return bodies[0]
    return _recipe("implicit_boolean", {"op": "union"}, bodies[:1], tools=list(bodies[1:]))


def _combined(op: str, body: Recipe, tools: Sequence[Recipe]) -> Recipe:
    return _recipe("implicit_boolean", {"op": op}, [body], tools=list(tools))


def _number(params: Recipe, name: str, default: float) -> float:
    value = params.get(name)
    return default if value is None else float(value)


# ------------------------------------------------------------------ the operations
def _sketch(p: Recipe, inputs: list[Recipe], _t: Any, output: int, _r: Recipe) -> Recipe:
    combine = p.get("combine") or "new"
    if combine == "imprint":
        return inputs[output]  # marked, not changed
    own = {k: v for k, v in p.items() if k not in ("combine", "naca", "chord", "attack")}
    if own.get("profile") == "airfoil":
        own |= {"profile": "custom", "entities": _airfoil(p)}
    depth = _number(p, "depth", 0.01)
    if depth < 0.0:  # pulled against the normal: the same pull from the other end
        normal = NORMALS[str(p.get("plane") or "xy")]
        origin = p.get("origin") or [0.0, 0.0, 0.0]
        moved = [o + n * depth for o, n in zip(origin, normal, strict=True)]
        own |= {"depth": -depth, "origin": origin if p.get("symmetric") else moved}
    drawn = _recipe("implicit_sketch", own)
    if combine == "new" or not inputs:
        return drawn
    if combine == "join":
        return _union([*inputs, drawn])
    return _combined("difference" if combine == "cut" else "intersection", inputs[output], [drawn])


def _airfoil(p: Recipe) -> list[Recipe]:
    """The section as short lines, turned to its angle of attack about the quarter chord."""
    from stokes.geometry.operations.solid_profile import naca_side

    digits = str(p.get("naca") or "0012")
    chord, raised = _number(p, "chord", 0.1), _number(p, "attack", 0.0)
    ring = [*naca_side(digits, 1), *reversed(naca_side(digits, -1)[1:-1])]
    cos, sin = math.cos(raised), math.sin(raised)
    points = []
    for x, y in ring:
        a, b = (x - 0.25) * chord, y * chord
        points.append([a * cos + b * sin, b * cos - a * sin])
    ends = [*points[1:], points[0]]
    return [{"kind": "line", "a": a, "b": b} for a, b in zip(points, ends, strict=True)]


def _primitive(p: Recipe, _i: Any, _t: Any, _o: int, _r: Recipe) -> Recipe:
    size = [float(v) for v in p.get("size") or (0.01, 0.01, 0.01)]
    at = [float(v) for v in p.get("position") or (0.0, 0.0, 0.0)]
    kind = p.get("shape") or "box"
    if kind == "box":
        centre = [a + s / 2 for a, s in zip(at, size, strict=True)]
        return _recipe("implicit_primitive", {"kind": "box", "size": size, "position": centre})
    if kind == "cylinder":
        axis = str(p.get("axis") or "z")
        middle = [a + k * size[1] / 2 for a, k in zip(at, AXES[axis], strict=True)]
        own = {"kind": "cylinder", "radius": size[0], "length": size[1], "axis": axis}
        return _recipe("implicit_primitive", {**own, "position": middle})
    return _recipe("implicit_primitive", {"kind": "sphere", "radius": size[0], "position": at})


def _boolean(p: Recipe, inputs: list[Recipe], tools: Any, output: int, _r: Recipe) -> Recipe:
    op = p.get("op") or "fuse"
    if op == "fuse":
        return _union([*inputs, *tools])
    others = tools or inputs[1:]
    if op == "cut":
        return _combined("difference", inputs[output], others)
    return _combined("intersection", inputs[output], [_union(others)])


def _transform(p: Recipe, inputs: list[Recipe], _t: Any, output: int, _r: Recipe) -> Recipe:
    own = {k: v for k, v in p.items() if k != "copy"}
    if not p.get("copy"):
        return _recipe("implicit_transform", own, [inputs[output]])
    body = inputs[output // 2]  # each body as it stood, then moved
    return _recipe("implicit_transform", own, [body]) if output % 2 else body


def _split(p: Recipe, inputs: list[Recipe], _t: Any, output: int, _r: Recipe) -> Recipe:
    keep = p.get("keep") or "both"
    side = output if keep == "both" else ("below", "above").index(keep)
    own = {"normal": p.get("normal") or "+z", "position": p.get("position") or [0.0, 0.0, 0.0]}
    return _recipe("implicit_split", own, inputs[:1], output=side)


def _pattern(p: Recipe, inputs: list[Recipe], _t: Any, output: int, _r: Recipe) -> Recipe:
    count = round(_number(p, "count", 3))
    axis = str(p.get("axis") or "x")
    copies: list[Recipe] = []

    def moved(offset: Sequence[float]) -> Recipe:
        return _recipe("implicit_transform", {"kind": "translate", "offset": list(offset)}, inputs)

    if p.get("kind") == "polar":
        angle = _number(p, "angle", 2 * math.pi)
        full = abs(abs(angle) - 2 * math.pi) < 1e-9
        step = angle / (count if full else count - 1)
        turn = {"kind": "rotate", "axis": axis, "centre": p.get("centre") or [0.0, 0.0, 0.0]}
        copies = [
            _recipe("implicit_transform", {**turn, "angle": step * i}, inputs) for i in range(count)
        ]
    else:
        grid = p.get("kind") == "grid"
        along, across = AXES[axis], AXES[str(p.get("row_axis") or "y")]
        pitch, apart = _number(p, "pitch", 0.02), _number(p, "row_pitch", 0.02)
        for row in range(round(_number(p, "rows", 3)) if grid else 1):
            shift = pitch / 2 if p.get("staggered") and row % 2 else 0.0
            copies += [
                moved(
                    [
                        (pitch * i + shift) * a + apart * row * b
                        for a, b in zip(along, across, strict=True)
                    ]
                )
                for i in range(count)
            ]
    return _union(copies) if p.get("merge") else copies[output]


def _hollow(p: Recipe, inputs: list[Recipe], _t: Any, _o: int, _r: Recipe) -> Recipe:
    if p.get("faces") or p.get("where"):
        raise OperationInvalid(
            "a shell open at picked faces has no implicit form: shell it closed and cut the "
            "openings, or use the implicit tool before it"
        )
    own = {"kind": "shell", "distance": _number(p, "thickness", 0.002)}
    return _recipe("implicit_offset", {**own, "outward": p.get("outward") is True}, inputs[:1])


def _hole(p: Recipe, inputs: list[Recipe], _t: Any, _o: int, report: Recipe) -> Recipe:
    """The drill as cylinders, where the last run put it."""
    at, along = report.get("at"), (report.get("handle") or {}).get("along")
    if at is None or along is None:
        raise OperationInvalid("the hole has not been drilled yet: run it first")
    axis = next((n for n, a in AXES.items() if abs(_dot(a, along)) > 1 - 1e-6), None)
    if axis is None:
        raise OperationInvalid("a hole in a slanted face has no implicit form")
    deep = report["reach"] if p.get("through", True) else _number(p, "depth", 0.01)

    def drill(diameter: float, depth: float) -> Recipe:
        middle = [a + k * (CLEAR - depth) / 2 for a, k in zip(at, along, strict=True)]
        own = {"kind": "cylinder", "radius": diameter / 2, "length": depth + CLEAR, "axis": axis}
        return _recipe("implicit_primitive", {**own, "position": middle})

    diameter = _number(p, "diameter", 0.005)
    tools = [drill(diameter, deep)]
    head = _number(p, "head_diameter", 0.01)
    if p.get("kind") == "counterbore":
        tools.append(drill(head, _number(p, "head_depth", 0.003)))
    elif p.get("kind") == "countersink":
        depth = head / 2 / math.tan(_number(p, "head_angle", math.pi / 2) / 2)
        middle = [a - k * depth / 2 for a, k in zip(at, along, strict=True)]
        up = _dot(AXES[axis], along) > 0
        ends = {"radius": 0.0 if up else head / 2, "top_radius": head / 2 if up else 0.0}
        own = {"kind": "cone", "length": depth, "axis": axis, "position": middle, **ends}
        tools.append(_recipe("implicit_primitive", own))
    return _combined("difference", inputs[0], tools)


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


def _shape(kind: str) -> Any:  # Any: a builder
    def build(p: Recipe, _i: Any, _t: Any, _o: int, _r: Recipe) -> Recipe:
        return _recipe(kind, p)

    return build


def _same(_p: Recipe, inputs: list[Recipe], _t: Any, output: int, _r: Recipe) -> Recipe:
    return inputs[output]


_BUILDERS: dict[str, Any] = {  # Any: builders of one signature
    "solid_sketch": _sketch,
    "primitive": _primitive,
    "boolean": _boolean,
    "transform": _transform,
    "split_solid": _split,
    "pattern_solid": _pattern,
    "hollow": _hollow,
    "hole": _hole,
    "to_solid": _same,
    "unify": _same,
    "pipe": _shape("implicit_pipe"),
    "coil": _shape("implicit_coil"),
    "transition": _shape("implicit_transition"),
}

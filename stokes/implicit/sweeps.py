"""Pipes, coils and transitions as fields (ADR-0065): the solid operations of those names, for a
body the implicit tools read.

A pipe is the smallest of its pieces' fields: a round or rectangular bar for each straight run, cut
square at its ends or along the mitre, and a part of a torus for each bend. A coil is the distance
to the nearest turn of its helix. A transition interpolates its two sections along its length. A
tube is the outer field without the inner one, which runs on past both ends so that they are open.

Lengths are millimetres here. Import rule: as the package, the standard library and the graph.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from stokes.implicit.errors import ImplicitInvalid
from stokes.implicit.features import Body
from stokes.implicit.frame import Frame
from stokes.implicit.graph import Expr, atan2, lift, maximum, minimum

Vec3 = tuple[float, float, float]
_WORLD: tuple[tuple[Vec3, Vec3, Vec3], ...] = (
    ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
    ((0.0, 1.0, 0.0), (0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
)


# ------------------------------------------------------------------ vectors
def _sub(a: Vec3, b: Vec3) -> Vec3:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _add(a: Vec3, b: Vec3, t: float = 1.0) -> Vec3:
    return a[0] + b[0] * t, a[1] + b[1] * t, a[2] + b[2] * t


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]


def _unit(a: Vec3) -> Vec3:
    size = math.hypot(*a)
    if size <= 0.0:
        raise ImplicitInvalid("a direction has no length")
    return a[0] / size, a[1] / size, a[2] / size


def _turn(a: Vec3, about: Vec3, angle: float) -> Vec3:
    """``a`` turned by ``angle`` about the unit vector ``about``."""
    cos, sin = math.cos(angle), math.sin(angle)
    out = _add((a[0] * cos, a[1] * cos, a[2] * cos), _cross(about, a), sin)
    return _add(out, about, _dot(about, a) * (1 - cos))


def across(normal: Vec3) -> tuple[Vec3, Vec3]:
    """The two directions of a section facing ``normal``, as the solid operations choose them."""
    for u, _, w in _WORLD:
        if abs(_dot(w, normal)) > 0.999:
            return u, _unit(_cross(normal, u))
    seed = (0.0, 0.0, 1.0) if abs(normal[2]) < 0.9 else (1.0, 0.0, 0.0)
    first = _unit(_cross(seed, normal))
    return first, _unit(_cross(normal, first))


Point = tuple[Expr, Expr, Expr]


def _along(p: Point, at: Vec3, way: Vec3) -> Expr:
    """How far the point is past ``at`` along ``way``."""
    total = lift(-_dot(at, way))
    for x, k in zip(p, way, strict=True):
        if k:
            total = total + x * k
    return total


def _root(e: Expr) -> Expr:
    return maximum(e, lift(0.0)).sqrt()


# ------------------------------------------------------------------ pipe
@dataclass(frozen=True)
class _Piece:
    """One run or bend, with the directions of the section where it begins."""

    start: Vec3
    end: Vec3
    way: Vec3
    leaves: Vec3
    u: Vec3
    v: Vec3
    centre: Vec3 | None = None
    about: Vec3 = (0.0, 0.0, 1.0)
    cut_start: Vec3 | None = None
    cut_end: Vec3 | None = None
    """The mitre's normal at a corner without a bend; None is square."""


def pipe(
    points: Sequence[Vec3], bend: float, section: str, size: tuple[float, float], wall: float
) -> Body:
    """A section swept along a path: ``size`` is the diameter twice, or the width and height."""
    if len(points) < 2 or min(size) <= 0.0:
        raise ImplicitInvalid("a pipe needs two points and a size")
    pieces = _pieces(points, bend)

    def field(p: Point, inset: float, past: float) -> Expr:
        shrunk = (size[0] - 2 * inset, size[1] - 2 * inset)
        parts = [
            _piece(p, piece, section, shrunk, past if i == 0 else 0.0, past if i == last else 0.0)
            for i, piece in enumerate(pieces)
        ]
        out = parts[0]
        for part in parts[1:]:
            out = minimum(out, part)
        return out

    last = len(pieces) - 1
    reach = math.hypot(*size) / 2 if section == "rectangle" else size[0] / 2
    low = tuple(min(q[k] for q in points) - reach * 1.5 for k in range(3))
    high = tuple(max(q[k] for q in points) + reach * 1.5 for k in range(3))
    return _tube(field, (_three(low), _three(high)), wall, min(size), max(size))


def _pieces(points: Sequence[Vec3], bend: float) -> list[_Piece]:
    ways = [_unit(_sub(b, a)) for a, b in itertools.pairwise(points)]
    u, v = across(ways[0])
    out: list[_Piece] = []
    here, mitre = points[0], None
    for i, way in enumerate(ways):
        corner = points[i + 1]
        if i == len(ways) - 1:
            out.append(_Piece(here, corner, way, way, u, v, cut_start=mitre))
            break
        after = ways[i + 1]
        turned = _cross(way, after)
        if math.hypot(*turned) < 1e-9:  # straight on: one run ends where the next begins
            out.append(_Piece(here, corner, way, way, u, v, cut_start=mitre))
            here, mitre = corner, None
            continue
        about = _unit(turned)
        angle = math.acos(max(-1.0, min(1.0, _dot(way, after))))
        if bend > 0.0:
            back = bend * math.tan(angle / 2)
            begin, finish = _add(corner, way, -back), _add(corner, after, back)
            if _dot(_sub(begin, here), way) > 1e-9:
                out.append(_Piece(here, begin, way, way, u, v, cut_start=mitre))
            centre = _add(begin, _cross(about, way), bend)
            out.append(_Piece(begin, finish, way, after, u, v, centre, about))
            here, mitre = finish, None
        else:
            seam = _unit(_add(way, after))
            out.append(_Piece(here, corner, way, way, u, v, cut_start=mitre, cut_end=seam))
            here, mitre = corner, seam
        u, v = _turn(u, about, angle), _turn(v, about, angle)
    return out


def _piece(
    p: Point, piece: _Piece, section: str, size: tuple[float, float], before: float, after: float
) -> Expr:
    """One piece's field; ``before`` and ``after`` run it on past an end of the pipe."""
    if piece.centre is None:
        side = _bar(p, piece, section, size)
    else:
        side = _bend(p, piece, piece.centre, section, size)
    first = piece.cut_start or piece.way
    final = piece.cut_end or piece.leaves
    ends = maximum(-_along(p, piece.start, first) - before, _along(p, piece.end, final) - after)
    return maximum(side, ends)


def _bar(p: Point, piece: _Piece, section: str, size: tuple[float, float]) -> Expr:
    a, b = _along(p, piece.start, piece.u), _along(p, piece.start, piece.v)
    if section == "circle":
        return _root(a.square() + b.square()) - size[0] / 2
    return maximum(a.abs() - size[0] / 2, b.abs() - size[1] / 2)


def _bend(p: Point, piece: _Piece, centre: Vec3, section: str, size: tuple[float, float]) -> Expr:
    radius = math.dist(centre, piece.start)
    out = _unit(_sub(piece.start, centre))
    height = _along(p, centre, piece.about)
    flat = _along(p, centre, out).square() + _along(p, centre, piece.way).square()
    ring = _root(flat) - radius
    if section == "circle":
        return _root(ring.square() + height.square()) - size[0] / 2
    if abs(_dot(piece.about, piece.v)) > 0.999:
        wide, high = size
    elif abs(_dot(piece.about, piece.u)) > 0.999:
        high, wide = size
    else:
        raise ImplicitInvalid(
            "a rectangular pipe that bends out of its own plane has no implicit form"
        )
    return maximum(ring.abs() - wide / 2, height.abs() - high / 2)


# ------------------------------------------------------------------ coil
def coil(
    radius: float,
    pitch: float,
    turns: float,
    diameter: float,
    wall: float,
    axis: Vec3,
    at: Vec3,
) -> Body:
    """A round pipe along a helix about ``axis``, from ``at`` upwards."""
    if min(radius, pitch, turns, diameter) <= 0.0 or (turns > 1 and diameter >= pitch):
        raise ImplicitInvalid("a coil's turns must not touch, and its sizes must be positive")
    u, v = across(axis)
    round_ = 2 * math.pi * radius
    lean = round_ / math.hypot(round_, pitch)

    def field(p: Point, inset: float, past: float) -> Expr:
        a, b, w = _along(p, at, u), _along(p, at, v), _along(p, at, axis)
        turn = atan2(b, a) * (1 / (2 * math.pi))
        # How far above the nearest turn the point is, and which turn that is.
        above = (w - turn * pitch + pitch / 2).mod(pitch) - pitch / 2
        which = (w - above) * (1 / pitch)
        off = _root(a.square() + b.square()) - radius
        side = _root(off.square() + (above * lean).square()) - (diameter / 2 - inset)
        ends = maximum(-which * round_ - past, (which - turns) * round_ - past)
        return maximum(side, ends)

    height = turns * pitch
    wide = radius + diameter
    corners = [
        _add(_add(_add(at, u, i * wide), v, j * wide), axis, k)
        for i in (-1, 1)
        for j in (-1, 1)
        for k in (-diameter, height + diameter)
    ]
    low = tuple(min(c[k] for c in corners) for k in range(3))
    high = tuple(max(c[k] for c in corners) for k in range(3))
    # Past an end by less than a turn's gap, or the bore would open into the turn above.
    return _tube(field, (_three(low), _three(high)), wall, diameter, min(diameter, round_ / 20))


# ------------------------------------------------------------------ transition
def transition(
    start: tuple[str, float, float],
    end: tuple[str, float, float],
    length: float,
    way: Vec3,
    at: Vec3,
    shift: Vec3,
    wall: float,
) -> Body:
    """From one section (its kind, width and height) to another, ``shift`` moving the end."""
    if min(length, start[1], end[1]) <= 0.0:
        raise ImplicitInvalid("a transition's sizes must be positive")
    u, v = across(way)
    side_u, side_v = _dot(shift, u), _dot(shift, v)

    def section(kind: str, a: Expr, b: Expr, wide: Expr, high: Expr) -> Expr:
        if kind == "circle":
            return _root(a.square() + b.square()) - wide * 0.5
        return maximum(a.abs() - wide * 0.5, b.abs() - high * 0.5)

    def field(p: Point, inset: float, past: float) -> Expr:
        w = _along(p, at, way)
        t = w * (1 / length)
        a, b = _along(p, at, u) - t * side_u, _along(p, at, v) - t * side_v

        def between(first: float, last: float) -> Expr:
            return lift(first - 2 * inset) + t * (last - first)

        if start[0] == end[0]:
            side = section(start[0], a, b, between(start[1], end[1]), between(start[2], end[2]))
        else:
            # A circle into a rectangle: each section's own field, weighed by how near it is.
            ends_ = [
                section(k, a, b, lift(wide - 2 * inset), lift(high - 2 * inset))
                for k, wide, high in (start, end)
            ]
            side = ends_[0] * (lift(1.0) - t) + ends_[1] * t
        return maximum(side, maximum(-w - past, w - length - past))

    reach = max(start[1], start[2], end[1], end[2])
    far = _add(_add(at, way, length), shift)
    low = tuple(min(at[k], far[k]) - reach for k in range(3))
    high_ = tuple(max(at[k], far[k]) + reach for k in range(3))
    return _tube(field, (_three(low), _three(high_)), wall, min(start[1], end[1]), length / 4)


# ------------------------------------------------------------------ shared
def _three(v: Sequence[float]) -> Vec3:
    a, b, c = v
    return a, b, c


def _tube(
    field: Callable[[Point, float, float], Expr],
    box: tuple[Vec3, Vec3],
    wall: float,
    size: float,
    past: float,
) -> Body:
    """The solid, or its wall when there is one: the inner field runs ``past`` both ends."""
    if wall < 0.0 or 2 * wall >= size:
        raise ImplicitInvalid("the wall leaves nothing inside")

    def make(frame: Frame) -> Expr:
        p = frame.leaves()
        outer = field(p, 0.0, 0.0)
        return outer if wall == 0.0 else maximum(outer, -field(p, wall, past))

    return Body(make, box, wall or size, "bound")

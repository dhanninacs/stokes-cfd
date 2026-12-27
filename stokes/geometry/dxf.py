"""The outline in a DXF drawing, as the entities of a sketch (ADR-0065).

A DXF file is pairs of lines, a group code and its value; this reads the ones an outline is made of:
LINE, ARC, CIRCLE, ELLIPSE, SPLINE, LWPOLYLINE and POLYLINE, in model space. Text, dimensions,
hatches and block references are counted and left out. Ends that nearly meet are brought together:
drawings are full of gaps too small to see, and a profile has to close.

The file is untrusted: its size, its number of entities and every number are checked. Written from
the published DXF reference; standard library only.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from stokes.geometry.errors import GeometryFileError

MAX_BYTES = 64 * 1024 * 1024
MAX_ENTITIES = 2000
"""What a sketch takes (`stokes.implicit.profile2d.MAX_ENTITIES`)."""
#: Ends closer than this share of the drawing's size are one point.
MEET = 1e-4
#: `$INSUNITS` to metres, for the length units drawings are made in.
UNITS: dict[int, float] = {
    1: 0.0254,
    2: 0.3048,
    4: 1e-3,
    5: 1e-2,
    6: 1.0,
    8: 2.54e-8,
    9: 2.54e-5,
    13: 1e-6,
    14: 0.1,
}

Point = tuple[float, float]
Entity = dict[str, Any]  # Any: JSON


@dataclass
class Drawing:
    """What was read, in metres."""

    entities: list[Entity] = field(default_factory=list)
    scale: float = 0.0
    """Metres per drawing unit; 0 when the file does not say."""
    layers: dict[str, int] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    joined: int = 0
    """Ends that were brought together."""


@dataclass
class _Raw:
    """One entity as it stands in the file."""

    kind: str
    pairs: list[tuple[int, str]] = field(default_factory=list)
    vertices: list[_Raw] = field(default_factory=list)

    def text(self, code: int, default: str = "") -> str:
        return next((v for c, v in self.pairs if c == code), default)

    def number(self, code: int, default: float | None = None) -> float:
        raw = self.text(code)
        if raw == "" and default is not None:
            return default
        return _number(raw, self.kind)

    def numbers(self, code: int) -> list[float]:
        return [_number(v, self.kind) for c, v in self.pairs if c == code]

    def flag(self, code: int) -> int:
        return int(self.number(code, 0.0))


def _number(raw: str, what: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or abs(value) > 1e12:
        raise GeometryFileError(f"the drawing has a {what} with a value that is not a number")
    return value


def _pairs(path: Path) -> Iterator[tuple[int, str]]:
    size = path.stat().st_size
    if size > MAX_BYTES:
        raise GeometryFileError(
            f"{path.name} is {size / 1048576:.0f} MB; a drawing can have {MAX_BYTES >> 20} MB",
            details={"path": str(path), "size": size},
        )
    data = path.read_bytes()
    if data.startswith(b"AutoCAD Binary DXF"):
        raise GeometryFileError(
            f"{path.name} is a binary DXF; save it as ASCII DXF", details={"path": str(path)}
        )
    lines = data.decode("utf-8", errors="replace").splitlines()
    for at in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[at])
        except ValueError:
            raise GeometryFileError(
                f"{path.name} is not a DXF drawing (line {at + 1})", details={"path": str(path)}
            ) from None
        yield code, lines[at + 1].strip()


def _read(path: Path) -> tuple[float, list[_Raw]]:
    """Metres per unit (0 when not said) and the entities of the drawing's own section."""
    scale, section, variable = 0.0, "", ""
    found: list[_Raw] = []
    now: _Raw | None = None
    polyline: _Raw | None = None
    seen_section = False
    for code, value in _pairs(path):
        if code == 0:
            now = None
            if value == "ENDSEC":
                section = ""
            elif value == "VERTEX" and polyline is not None:
                now = _Raw(value)
                polyline.vertices.append(now)
            elif section == "ENTITIES" and value != "SEQEND":
                now = _Raw(value)
                found.append(now)
                polyline = now if value == "POLYLINE" else None
                if len(found) > 50 * MAX_ENTITIES:
                    raise GeometryFileError(f"{path.name} has too many entities for an outline")
            continue
        if code == 2 and section == "" and value in ("HEADER", "ENTITIES", "BLOCKS", "TABLES"):
            section, seen_section = value, True
        elif section == "HEADER":
            if code == 9:
                variable = value
            elif variable == "$INSUNITS" and code == 70:
                scale = UNITS.get(int(_number(value, "unit")), 0.0)
        elif now is not None:
            now.pairs.append((code, value))
    if not seen_section:
        raise GeometryFileError(f"{path.name} is not a DXF drawing", details={"path": str(path)})
    return scale, found


def _bulged(a: Point, b: Point, bulge: float) -> Entity | None:
    """One side of a polyline: a line, or the arc whose quarter-angle tangent is ``bulge``."""
    if math.dist(a, b) == 0.0:
        return None
    if abs(bulge) < 1e-9:
        return {"kind": "line", "a": a, "b": b}
    # The arc's middle lies off the chord's by bulge times half of it, to the right going a to b
    middle = (
        0.5 * (a[0] + b[0]) + 0.5 * bulge * (b[1] - a[1]),
        0.5 * (a[1] + b[1]) - 0.5 * bulge * (b[0] - a[0]),
    )
    return {"kind": "arc", "a": a, "m": middle, "b": b}


def _polyline(points: list[Point], bulges: list[float], closed: bool) -> list[Entity]:
    n = len(points)
    if n < 2:
        return []
    sides = [
        _bulged(points[i], points[(i + 1) % n], bulges[i]) for i in range(n if closed else n - 1)
    ]
    return [side for side in sides if side is not None]


def _round(at: Callable[[float], Point], start: float, sweep: float) -> list[Entity]:
    """An ellipse's arc as splines, in two halves when it closes on itself."""
    parts = 2 if sweep > 2 * math.pi - 1e-6 else 1
    out: list[Entity] = []
    for part in range(parts):
        low, step = start + sweep * part / parts, sweep / parts / 24
        points = [at(low + step * i) for i in range(25)]
        out.append({"kind": "spline", "points": points})
    return out


def _bspline(raw: _Raw) -> list[Entity]:
    """A SPLINE's curve through points on it, dense enough that the sketch's own spline follows."""
    points = list(zip(raw.numbers(10), raw.numbers(20), strict=False))
    knots, degree = raw.numbers(40), raw.flag(71)
    if len(points) < 2 or not 1 <= degree <= 10 or len(knots) != len(points) + degree + 1:
        fit = list(zip(raw.numbers(11), raw.numbers(21), strict=False))
        if len(fit) < 3:
            raise GeometryFileError("the drawing has a spline that cannot be read")
        return [{"kind": "spline", "points": fit}]
    weights = raw.numbers(41) or [1.0] * len(points)
    if len(weights) != len(points) or any(w <= 0.0 for w in weights):
        raise GeometryFileError("the drawing has a spline with unusable weights")
    low, high = knots[degree], knots[len(points)]
    count = max(24, 8 * len(points))

    def at(t: float) -> Point:
        span = degree
        while span < len(points) - 1 and t >= knots[span + 1]:
            span += 1
        held = [
            (points[i][0] * weights[i], points[i][1] * weights[i], weights[i])
            for i in range(span - degree, span + 1)
        ]
        for r in range(1, degree + 1):
            for j in range(degree, r - 1, -1):
                left = knots[j + span - degree]
                width = knots[j + 1 + span - r] - left
                share = (t - left) / width if width > 0.0 else 0.0
                held[j] = tuple(  # type: ignore[assignment]
                    (1.0 - share) * p + share * q for p, q in zip(held[j - 1], held[j], strict=True)
                )
        x, y, w = held[degree]
        return x / w, y / w

    curve = [at(low + (high - low) * i / count) for i in range(count + 1)]
    if math.dist(curve[0], curve[-1]) < 1e-9 * (1.0 + math.hypot(*curve[0])):
        half = count // 2
        return [
            {"kind": "spline", "points": curve[: half + 1]},
            {"kind": "spline", "points": curve[half:]},
        ]
    return [{"kind": "spline", "points": curve}]


def _light(raw: _Raw) -> list[Entity]:
    points: list[Point] = []
    bulges: list[float] = []
    x = 0.0
    for code, value in raw.pairs:
        if code == 10:
            x = _number(value, raw.kind)
        elif code == 20:
            points.append((x, _number(value, raw.kind)))
            bulges.append(0.0)
        elif code == 42 and bulges:
            bulges[-1] = _number(value, raw.kind)
    return _polyline(points, bulges, bool(raw.flag(70) & 1))


def _heavy(raw: _Raw) -> list[Entity]:
    points = [(v.number(10), v.number(20)) for v in raw.vertices]
    bulges = [v.number(42, 0.0) for v in raw.vertices]
    return _polyline(points, bulges, bool(raw.flag(70) & 1))


def _line(raw: _Raw) -> list[Entity]:
    side = _bulged((raw.number(10), raw.number(20)), (raw.number(11), raw.number(21)), 0.0)
    return [side] if side is not None else []


def _ellipse(raw: _Raw) -> list[Entity]:
    x, y = raw.number(10), raw.number(20)
    u, v, ratio = raw.number(11), raw.number(21), raw.number(40)
    start, end = raw.number(41, 0.0), raw.number(42, 2 * math.pi)

    def on(t: float) -> Point:
        c, s = math.cos(t), ratio * math.sin(t)
        return x + c * u - s * v, y + c * v + s * u

    return _round(on, start, (end - start) % (2 * math.pi) or 2 * math.pi)


def _circle(raw: _Raw) -> list[Entity]:
    """A CIRCLE, or an ARC, which runs counter-clockwise between two angles."""
    (x, y), radius = (raw.number(10), raw.number(20)), raw.number(40)
    if radius <= 0.0:
        return []
    start, end = (math.radians(raw.number(code, 0.0)) for code in (50, 51))
    sweep = (end - start) % (2 * math.pi)
    if raw.kind == "CIRCLE" or sweep < 1e-9:
        return [{"kind": "circle", "c": (x, y), "r": radius}]
    a, m, b = (
        (x + radius * math.cos(t), y + radius * math.sin(t))
        for t in (start, start + 0.5 * sweep, end)
    )
    return [{"kind": "arc", "a": a, "m": m, "b": b}]


#: One entity of the file as the sketch's, in drawing units.
_READERS: dict[str, Callable[[_Raw], list[Entity]]] = {
    "LINE": _line,
    "ARC": _circle,
    "CIRCLE": _circle,
    "ELLIPSE": _ellipse,
    "SPLINE": _bspline,
    "LWPOLYLINE": _light,
    "POLYLINE": _heavy,
}


def _moved(entity: Entity, to: Callable[[Point], Point]) -> Entity:
    out = dict(entity)
    for key in ("a", "m", "b", "c"):
        if key in out:
            out[key] = to(out[key])
    if "points" in out:
        out["points"] = [to(p) for p in out["points"]]
    return out


def _scaled(x: float, y: float) -> Callable[[Point], Point]:
    return lambda p: (p[0] * x, p[1] * y)


def _corners(entity: Entity) -> list[Point]:
    if entity["kind"] == "circle":
        (x, y), r = entity["c"], entity["r"]
        return [(x - r, y - r), (x + r, y + r)]
    return entity["points"] if "points" in entity else [entity["a"], entity["b"]]


def _meet(entities: list[Entity], near: float) -> int:
    """Bring ends closer than ``near`` to one point, in place; how many were moved."""
    boxes: dict[tuple[int, int], list[Point]] = {}
    moved = 0

    def common(p: Point) -> Point:
        nonlocal moved
        i, j = (math.floor(c / near) for c in p)
        for a in (i - 1, i, i + 1):
            for b in (j - 1, j, j + 1):
                for q in boxes.get((a, b), ()):
                    if math.dist(p, q) < near:
                        moved += p != q
                        return q
        boxes.setdefault((i, j), []).append(p)
        return p

    for entity in entities:
        if entity["kind"] == "circle":
            continue
        if "points" in entity:
            points = entity["points"]
            entity["points"] = [common(points[0]), *points[1:-1], common(points[-1])]
        else:
            entity["a"], entity["b"] = common(entity["a"]), common(entity["b"])
    return moved


def read_drawing(path: Path, layers: list[str] | None = None, scale: float = 0.0) -> Drawing:
    """The outline in the file, in metres. ``scale`` (metres per unit) stands when it is given, else
    the file's own unit, else millimetres. ``layers`` keeps only the layers named."""
    said, found = _read(path)
    out = Drawing(scale=said)
    metres = scale or said or 1e-3
    names, skipped = Counter[str](), Counter[str]()
    wanted = {name.lower() for name in layers} if layers else None
    for raw in found:
        if raw.flag(67):  # on a sheet, not in the drawing
            continue
        layer = raw.text(8, "0")
        if raw.kind not in _READERS:
            skipped[raw.kind] += 1
            continue
        names[layer] += 1
        if wanted is not None and layer.lower() not in wanted:
            continue
        # An entity drawn on the back of its plane has its x the other way round
        turned = raw.kind not in ("LINE", "SPLINE", "ELLIPSE") and raw.number(230, 1.0) < 0.0
        to = _scaled(-metres if turned else metres, metres)
        for entity in _READERS[raw.kind](raw):
            made = _moved(entity, to)
            if "r" in made:
                made["r"] = made["r"] * metres
            out.entities.append(made)
    out.layers, out.skipped = dict(sorted(names.items())), dict(sorted(skipped.items()))
    if not out.entities:
        where = f" on {', '.join(layers)}" if layers else ""
        raise GeometryFileError(
            f"{path.name} has no lines, arcs or curves{where}",
            details={"layers": list(out.layers), "skipped": out.skipped},
        )
    if len(out.entities) > MAX_ENTITIES:
        raise GeometryFileError(
            f"the outline has {len(out.entities)} pieces and a sketch takes {MAX_ENTITIES}; name "
            "the layers to read",
            details={"layers": out.layers},
        )
    corners = [p for entity in out.entities for p in _corners(entity)]
    size = max(max(c[i] for c in corners) - min(c[i] for c in corners) for i in (0, 1))
    out.joined = _meet(out.entities, MEET * size) if size > 0.0 else 0
    out.entities = [
        entity
        for entity in out.entities
        if entity["kind"] in ("circle", "spline") or math.dist(entity["a"], entity["b"]) > 0.0
    ]
    return out

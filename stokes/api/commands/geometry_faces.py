"""geometry.faces: every face of a part, with its centroid, normal and area, in one call.

**Why**: an agent finding a part's openings by where they are (the inlet at the low-x end, the
returns in the ceiling, the rack fronts) looped `tag.create` -> `tag.anchor` -> `tag.delete` for
each face - 330 calls for a 110-face air volume in a data-hall demo (2026-12-13). The numbers were
already in the selection cache's fingerprints (`stokes.geometry.fingerprints`); this reads them
for a whole part at once, optionally filtered by a box, a direction or an area range, and returns
`members` ready for `tag.create` and `boundary.assign`.

Read-only and not journaled. Import rule: numpy inside the handler only (the headless core's import
budget); the geometry store and selection cache as `selection` uses them.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.api.commands.selection import MEMBERS_HELP, _Geometry, _given
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.geometry.errors import MeshUnavailable

#: The most faces one reply carries; page with `offset` past it.
MAX_LIMIT = 5000
#: The sort keys a caller may ask for.
SORTS = ("id", "area", "x", "y", "z")
#: The ends of a part a face can lie on (`at`, and the filter of that name).
ENDS = ("x_min", "x_max", "y_min", "y_max", "z_min", "z_max")
#: How near the extreme of the centroids counts as "at the end", as a share of the largest extent.
END_SHARE = 0.01


def _vector(value: Any, name: str) -> tuple[float, float, float]:  # Any: JSON
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValidationError(f"{name} needs three numbers", details={"parameter": name})
    try:
        x, y, z = (float(v) for v in value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{name} needs three numbers", details={"parameter": name}) from exc
    if not all(math.isfinite(v) for v in (x, y, z)):
        raise ValidationError(f"{name} must be finite", details={"parameter": name})
    return x, y, z


def _area(value: Any, name: str) -> float:  # Any: JSON
    """An area limit in m2: a number (SI) or a quantity text such as '5 [mm^2]'."""
    from stokes.units import dimension, parse_quantity, to_si

    if isinstance(value, str):
        dim = dimension("area")
        area = float(to_si(parse_quantity(value, dim), dim))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        area = float(value)
    else:
        raise ValidationError(f"{name} needs an area", details={"parameter": name})
    if not math.isfinite(area) or area < 0.0:
        raise ValidationError(
            f"{name} must be an area of zero or more", details={"parameter": name}
        )
    return area


def _mask(fp: Any, total: int, filters: dict[str, Any]) -> Any:  # Any: Fingerprints, JSON, mask
    """Which faces pass the filters: a box on the centroid, a direction cone, an area range, an
    end of the part."""
    import numpy as np

    keep = np.ones(total, dtype=bool)
    unknown = set(filters) - {"box", "normal", "angle_deg", "area_min", "area_max", "at"}
    if unknown:
        raise ValidationError(
            f"unknown filter {sorted(unknown)[0]!r}", details={"parameter": "where"}
        )
    if "box" in filters:
        box = filters["box"]
        if not isinstance(box, dict) or "min" not in box or "max" not in box:
            raise ValidationError("box needs min and max", details={"parameter": "where.box"})
        low = np.asarray(_vector(box["min"], "where.box.min"))
        high = np.asarray(_vector(box["max"], "where.box.max"))
        keep &= np.all((fp.centroid >= low) & (fp.centroid <= high), axis=1)
    if "normal" in filters:
        direction = np.asarray(_vector(filters["normal"], "where.normal"))
        length = float(np.linalg.norm(direction))
        if length == 0.0:
            raise ValidationError("normal must not be zero", details={"parameter": "where.normal"})
        angle = float(filters.get("angle_deg", 10.0))
        norms = np.linalg.norm(fp.normal, axis=1)
        cosine = (fp.normal @ (direction / length)) / np.where(norms > 0, norms, 1.0)
        keep &= cosine >= math.cos(math.radians(angle))
    if "area_min" in filters:
        keep &= fp.area >= _area(filters["area_min"], "where.area_min")
    if "area_max" in filters:
        keep &= fp.area <= _area(filters["area_max"], "where.area_max")
    if "at" in filters:
        end = filters["at"]
        if end not in ENDS:
            raise ValidationError(
                f"at must be one of {', '.join(ENDS)}", details={"parameter": "where.at"}
            )
        low, high, tol = _extent(fp)
        axis = "xyz".index(end[0])
        # The rule of `_ends`, over every face at once.
        if end.endswith("_min"):
            keep &= (fp.centroid[:, axis] - low[axis] <= tol) & (fp.normal[:, axis] < -0.5)
        else:
            keep &= (high[axis] - fp.centroid[:, axis] <= tol) & (fp.normal[:, axis] > 0.5)
    return keep


def _extent(fp: Any) -> tuple[Any, Any, float]:  # Any: Fingerprints, arrays
    """The lowest and highest centroid per axis, and how near one counts as being at it."""
    import numpy as np

    low, high = fp.centroid.min(axis=0), fp.centroid.max(axis=0)
    return low, high, END_SHARE * float(np.max(high - low) or 1.0)


def _ends(centroid: Any, normal: Any, low: Any, high: Any, tol: float) -> list[str]:  # Any: arrays
    """The part's ends a face lies on: its centroid at the extreme of an axis, facing outwards."""
    out = []
    for axis, label in enumerate("xyz"):
        if abs(centroid[axis] - low[axis]) <= tol and normal[axis] < -0.5:
            out.append(f"{label}_min")
        if abs(centroid[axis] - high[axis]) <= tol and normal[axis] > 0.5:
            out.append(f"{label}_max")
    return out


@command(
    "geometry.faces",
    params=(
        ParamDef("part", "string", description="The part: id or path."),
        ParamDef(
            "where",
            "object",
            required=False,
            description="Filters, all optional: box {min: [x,y,z], max: [x,y,z]} on the centroid "
            "(metres); normal [x,y,z] with angle_deg (default 10) on the outward normal; "
            "area_min and area_max (m2, or a quantity such as '5 [mm^2]'); at, the end of the part "
            "a face lies on: x_min, x_max, y_min, y_max, z_min or z_max.",
        ),
        ParamDef(
            "sort",
            "string",
            required=False,
            default="id",
            description="Order: id, area (largest first), x, y or z (centroid, ascending).",
        ),
        ParamDef(
            "limit", "integer", required=False, default=2000, description="At most this many."
        ),
        ParamDef("offset", "integer", required=False, default=0, description="Skip this many."),
    ),
    mutates=False,
)
def geometry_faces(
    ctx: CommandContext,
    part: str,
    where: dict[str, Any] | None = None,  # Any: JSON filters
    sort: str = "id",
    limit: int = 2000,
    offset: int = 0,
) -> dict[str, Any]:  # Any: JSON
    """The part's faces (after the filters), each `{id, centroid, normal, area}` in SI, with
    `total` (before the filters), `count` (after them) and `members` for `tag.create`."""
    import numpy as np

    from stokes.geometry.topology import part_face_count

    if sort not in SORTS:
        raise ValidationError(
            f"sort must be one of {', '.join(SORTS)}", details={"parameter": "sort"}
        )
    if not 1 <= int(limit) <= MAX_LIMIT or int(offset) < 0:
        raise ValidationError(
            f"limit must be 1 to {MAX_LIMIT} and offset 0 or more",
            details={"parameter": "limit"},
        )
    geo = _Geometry(ctx)
    nodes = geo.part_nodes(part)
    if len(nodes) != 1:
        raise ValidationError(
            f"{part} names {len(nodes)} parts; name one part", details={"part": part}
        )
    node = nodes[0]
    mesh = geo.mesh(node.id)
    if mesh is None:
        raise MeshUnavailable(f"{node.path} has no surface mesh yet", details={"part": node.path})
    fp = geo.cache.fingerprints({node.id: mesh})[node.id]
    total = part_face_count(mesh)
    ids = np.arange(total, dtype=np.int64)
    keep = _mask(fp, total, dict(where or {}))
    chosen = ids[keep]
    if sort == "area":
        chosen = chosen[np.argsort(-fp.area[chosen], kind="stable")]
    elif sort in ("x", "y", "z"):
        axis = "xyz".index(sort)
        chosen = chosen[np.argsort(fp.centroid[chosen, axis], kind="stable")]
    page = chosen[int(offset) : int(offset) + int(limit)]
    # **Where each face sits, in words** (ADR-0056): a small model read a face whose normal points
    # to +x as "the low-x end" and set the inlet on the wrong end. `at` names the ends of the part
    # the face lies on (x_min ... z_max), from the centroids' extent, within 1 % of it.
    low, high, tol = _extent(fp)
    faces = [
        {
            "id": int(i),
            "centroid": [float(v) for v in fp.centroid[i]],
            "normal": [float(v) for v in fp.normal[i]],
            "area": float(fp.area[i]),
            "at": _ends(fp.centroid[i], fp.normal[i], low, high, tol),
        }
        for i in page
    ]
    return {
        "part": node.id,
        "path": node.path,
        "total": int(total),
        "count": int(chosen.size),
        "faces": faces,
        "members": [{"part": node.id, "faces": [int(i) for i in page]}] if page.size else [],
    }


def measure_displays(
    measured: dict[str, Any],
    system: str,  # Any: JSON
) -> dict[str, str]:
    """A measurement's volume, area and centroid as text in a project's display units
    (``"2000 mm**3"``), so a client shows them without converting; an absent value has no entry."""
    from stokes.units import display_unit, format_quantity, quantity
    from stokes.units.dimensions import dimension

    def text(value: float, name: str) -> str:
        shown = quantity(value, dimension(name).si_unit)
        return format_quantity(shown, display_unit(name, system), precision=5)

    out = {
        name: text(measured[name], name)
        for name in ("volume", "area")
        if measured.get(name) is not None
    }
    centroid = measured.get("centroid")
    if centroid is not None:
        words = [text(v, "length").split(" ", 1)[0] for v in centroid]
        out["centroid"] = f"{', '.join(words)} {display_unit('length', system)}"
    return out


#: A face whose mean normal is at least this long is flat: 1 is a plane, 0 a closed surface.
FLAT = 1.0 - 1e-6


@command(
    "geometry.measure_selection",
    params=(ParamDef("members", "array", description=MEMBERS_HELP),),
    mutates=False,
)
def geometry_measure_selection(
    ctx: CommandContext,
    members: list[Any],  # Any: JSON members
) -> dict[str, Any]:  # Any: JSON
    """What a pick measures, in SI: `{parts, faces, area, centroid, normal, flat, volume, closed,
    displays}`.

    `area` is the faces' total and `centroid` its area-weighted centre. `normal` is the outward unit
    normal of one face (of a curved one, its mean), null for several. `volume` is the bodies' total
    when every member is a whole part, else null; `closed` then says whether each of them is
    watertight. Bodies that overlap are counted twice. `displays` has the volume, area and
    centroid as text in the project's display units."""
    import numpy as np

    from stokes.geometry.measure import measure_part

    geo = _Geometry(ctx)
    chosen = [m for m in _given(geo, members) if m.faces != ()]
    if not chosen:
        raise ValidationError("pick at least one face or body", details={"parameter": "members"})
    whole = all(m.whole for m in chosen)
    area, count, moment = 0.0, 0, np.zeros(3)
    volume, closed = 0.0, True
    normal: list[float] | None = None
    flat: bool | None = None
    for member in chosen:
        mesh = geo.need_mesh(member.part)
        fp = geo.cache.fingerprints({member.part: mesh})[member.part]
        missing = member.beyond(fp.faces)
        if missing:
            raise ValidationError(
                f"{geo.path(member.part)} has no face {missing[0]}", details={"part": member.part}
            )
        ids = member.ids(fp.faces)
        area += float(fp.area[ids].sum())
        moment += (fp.centroid[ids] * fp.area[ids, None]).sum(axis=0)
        count += int(ids.size)
        if whole:
            found = measure_part(mesh)
            volume += found.volume
            closed = closed and found.closed
        if len(chosen) == 1 and ids.size == 1:
            mean = fp.normal[ids[0]]
            length = float(np.linalg.norm(mean))
            flat = length >= FLAT
            normal = [float(v) for v in mean / length] if length > 1e-9 else None
    out: dict[str, Any] = {
        "parts": len({m.part for m in chosen}),
        "faces": count,
        "area": area,
        "centroid": [float(v) for v in moment / area] if area > 0.0 else None,
        "normal": normal,
        "flat": flat,
        "volume": volume if whole else None,
        "closed": closed if whole else None,
    }
    return {**out, "displays": measure_displays(out, geo.project.display_units)}

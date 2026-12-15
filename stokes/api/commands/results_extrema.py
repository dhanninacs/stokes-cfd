"""`results.extrema`: where a run's field is lowest and highest on the surfaces named, with units.

`results.range` says how far a field goes; this says **where** its ends are, for the marks the
viewport draws and for an agent that has to point at a hot spot. It reads the same surfaces and the
same field names, expressions and field functions as the other `results.*` reports
(`stokes.api.commands.results`), from caches, and changes nothing.

It answers for the **surfaces named**, not for the volume: a velocity maximum inside a duct is on
no boundary, and shows only on a cut through it. Several cuts can be named at once (`planes`).
"""

from __future__ import annotations

from typing import Any

from stokes.api.commands.results import (
    DENSITY,
    FIELD,
    RUN,
    _density,
    _functions,
    _load,
    _Loaded,
    _patch_nodes,
    _values,
)
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError

#: The most surfaces one ask may name. Wider than a report table's, which a person reads row by row.
MAX_ASKED = 2000


def _refs(surfaces: list[Any]) -> list[str]:  # Any: JSON
    if not isinstance(surfaces, list) or not all(isinstance(s, str) and s for s in surfaces):
        raise ValidationError("each surface is a patch id, path or name, or 'slice'")
    return [str(s) for s in surfaces]


def _planes(planes: list[Any] | None) -> list[str]:  # Any: JSON
    if planes is None:
        return []
    if not isinstance(planes, list) or not all(isinstance(p, str) and p for p in planes):
        raise ValidationError(
            "each plane is a text 'ox,oy,oz,nx,ny,nz' in metres", details={"parameter": "planes"}
        )
    return [str(p) for p in planes]


@command(
    "results.extrema",
    params=(
        FIELD,
        RUN,
        ParamDef(
            "surfaces",
            "array",
            required=False,
            description="Boundary patches (node id, path or patch name) and/or 'slice' (the run's "
            "own mid-plane); default: every boundary patch, or none when planes are given.",
        ),
        ParamDef(
            "planes",
            "array",
            required=False,
            description="Cuts to look at as well, each as 'ox,oy,oz,nx,ny,nz' in metres.",
        ),
        DENSITY,
    ),
    mutates=False,
)
def results_extrema(
    ctx: CommandContext,
    field: str,
    run: str | None = None,
    surfaces: list[Any] | None = None,
    planes: list[Any] | None = None,
    density: float | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Where a field is lowest and highest on the surfaces: `{run, field, units, position_units,
    surfaces, min, max}`, each end `{value, position: [x, y, z], surface, surface_id, points}`.

    `points` is how many points share the value: above 1 the place is the first of them (a no-slip
    wall is at zero speed everywhere). The answer is for the surfaces named, never for the fluid
    between them. Codes: those of `results.range`.
    """
    from stokes.post.extrema import Extreme, extrema

    cuts = _planes(planes)
    if surfaces is None:
        refs = [] if cuts else [node.id for node in _patch_nodes(ctx)]
    else:
        refs = _refs(surfaces)
    asked: list[tuple[str, str | None]] = [(ref, None) for ref in refs]
    asked += [("slice", plane) for plane in cuts]
    if not asked:
        raise ValidationError(
            "there is no boundary to look at; name a surface or a plane", code="results.no_surface"
        )
    if surfaces is not None and len(asked) > MAX_ASKED:
        raise ValidationError(f"at most {MAX_ASKED} surfaces in one ask")
    rho = _density(ctx, density)
    functions = _functions(ctx)
    loaded: list[_Loaded] = []
    pairs: list[tuple[Any, Any]] = []  # Any: Surface, np.ndarray
    units = ""
    for ref, plane in asked:
        one = _load(ctx, run, ref, plane)
        values, units = _values(ctx, one, field, rho, functions)
        loaded.append(one)
        pairs.append((one.surface, values))

    def end(found: Extreme) -> dict[str, Any]:  # Any: JSON
        on = loaded[found.index]
        return {
            "value": found.value,
            "position": list(found.position),
            "surface": on.surface.name,
            "surface_id": on.node_id or "slice",
            "points": found.points,
        }

    low, high = extrema(pairs)
    return {
        "run": loaded[0].run,
        "field": field,
        "units": units,
        "position_units": "m",
        "surfaces": len(asked),
        "min": end(low),
        "max": end(high),
    }

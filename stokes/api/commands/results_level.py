"""What a person reads off a free-surface run (ADR-0059): `run.phase_volume`, whether the run kept
its fluid, and `results.liquid_level`, how high the surface is at a point or on a wall.

Both read only what the run already holds: the monitors every free-surface run writes
(`stokes.run.phase_volume`) and the fields at the time that is shown.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError
from stokes.run.errors import SolveInvalid

RUN = ParamDef("run", "string", required=False, description="The run; default: the current one.")


def _fluids(record: Any) -> dict[str, Any]:  # Any: RunRecord, JSON
    """The run's two fluids from its record, or the refusal for a run that has one."""
    found: dict[str, Any] = dict(getattr(record, "two_fluids", None) or {})
    if not found:
        raise SolveInvalid(
            f"run {record.id} has one fluid, so it has no free surface", code="results.one_fluid"
        )
    return found


@command("run.phase_volume", params=(RUN,), mutates=False)
def run_phase_volume(ctx: CommandContext, run: str | None = None) -> dict[str, Any]:
    """How well a free-surface run kept the heavier fluid's volume, so far or at its end.

    `{run, fluid, state, text, initial, volume, left, unaccounted, percent, time}`: volumes in m3;
    `left` is what went out through the openings (negative: came in), `unaccounted` the change that
    does not explain, and `percent` that as a share of the fluid. `state` is `waiting`, with the
    rest null, until the solver has written a step. `text` is the sentence the cards show. Asks the
    run's host."""
    from stokes.api.commands.run import _run_host
    from stokes.run.executors import output_paths, read_whole
    from stokes.run.monitors import files_of
    from stokes.run.phase_volume import OUTFLOW_NAME, VOLUME_NAME, balance, rows_of, sentence

    found, runner = _run_host(ctx, run)
    fluid = str(_fluids(found).get("heavier") or "")
    paths = output_paths(runner, found.job)

    def rows(name: str) -> list[tuple[float, float]]:
        record = next((r for r in found.user_monitors if r["name"] == name), None)
        if record is None:
            return []
        texts = [read_whole(runner, found.job, path) for path in files_of(record, paths)]
        return rows_of([text for text in texts if text is not None])

    outflow = rows(OUTFLOW_NAME)
    kept = balance(rows(VOLUME_NAME), outflow)
    out: dict[str, Any] = {"run": found.id, "fluid": fluid, "state": "waiting", "text": ""}
    if kept is None:
        empty = ("time", "initial", "volume", "left", "change", "unaccounted", "percent")
        return {**out, **dict.fromkeys(empty)}
    return {
        **out,
        "state": "ready",
        "text": sentence(fluid, kept, openings=bool(outflow)),
        **kept,
    }


@command(
    "results.liquid_level",
    params=(
        RUN,
        ParamDef(
            "point",
            "array",
            required=False,
            description="[x, y, z] in metres: the level on the line through it along gravity.",
        ),
        ParamDef(
            "patch",
            "string",
            required=False,
            description="A boundary surface instead (id, path or name): how far up it is wetted.",
        ),
    ),
    mutates=False,
)
def results_liquid_level(
    ctx: CommandContext,
    run: str | None = None,
    point: list[float] | None = None,
    patch: str | None = None,
) -> dict[str, Any]:
    """How high the heavier fluid stands at the time shown, at a point or on a wall.

    `{run, fluid, level, depth, levels, bottom, top, at}`, metres: `level` is the height of the
    surface along the direction against gravity from the origin (null when the line or the wall has
    none), `depth` the same above the lowest fluid on that line or wall, and `levels` every height
    the line crosses the surface at (a wave that breaks, a bubble). `at` says `surface`, `full` (all
    of it the heavier fluid) or `dry`. The surface is where the share of the heavier fluid is one
    half. Asks the run's host for a plane cut the first time a point is read."""
    if (point is None) == (patch is None):
        raise ValidationError("give a point or a boundary surface, one of the two")
    from stokes.api.commands.results import _load, _run_fields, _store
    from stokes.compile.two_phase import ALPHA
    from stokes.post.level import highest

    run_id = _run_fields(ctx, run)[0]
    fluids = _fluids(_store(ctx).record(run_id))
    ux, uy, uz = (float(v) for v in fluids.get("up") or (0.0, 0.0, 1.0))
    up = (ux, uy, uz)
    out: dict[str, Any] = {"run": run_id, "fluid": fluids.get("heavier")}
    if patch is not None:
        wall = _load(ctx, run_id, patch, None)
        heights = wall.surface.positions @ [ux, uy, uz]
        bottom, top = float(heights.min()), float(heights.max())
        level = highest(wall.surface.positions, wall.surface.triangles, wall.fields[ALPHA], up)
        levels = [] if level is None or level >= top else [level]
        return {**out, **_answer(levels, level is not None, bottom, top), "patch": wall.node_id}
    levels, full, bottom, top = _at_point(ctx, run_id, _checked(point), up)
    return {**out, **_answer(levels, full, bottom, top)}


def _answer(levels: list[float], wet: bool, bottom: float, top: float) -> dict[str, Any]:
    level = levels[-1] if levels else None
    return {
        "level": level,
        "depth": (top - bottom if wet else 0.0) if level is None else level - bottom,
        "levels": levels,
        "bottom": bottom,
        "top": top,
        "at": "surface" if level is not None else "full" if wet else "dry",
    }


def _checked(point: Any) -> tuple[float, float, float]:  # Any: JSON
    import math

    if (
        not isinstance(point, list)
        or len(point) != 3
        or not all(isinstance(v, int | float) and not isinstance(v, bool) for v in point)
        or not all(math.isfinite(v) for v in point)
    ):
        raise ValidationError("the point is [x, y, z] in metres")
    return (float(point[0]), float(point[1]), float(point[2]))


def _at_point(
    ctx: CommandContext,
    run: str,
    point: tuple[float, float, float],
    up: tuple[float, float, float],
) -> tuple[list[float], bool, float, float]:
    """The surface's heights on the vertical through a point, whether the line's foot is in the
    heavier fluid, and the line's ends. One plane that holds the vertical is cut; a second, at
    right angles, when the first one misses the fluid or cannot be cut."""
    import numpy as np

    from stokes.api.commands.results import _load
    from stokes.compile.two_phase import ALPHA
    from stokes.post.level import SURFACE, crossings

    axes = sorted(range(3), key=lambda i: abs(up[i]))[:2]
    problem: Exception | None = None
    for axis in axes:
        normal = np.zeros(3)
        normal[axis] = 1.0
        normal -= np.dot(normal, up) * np.asarray(up)
        normal /= np.linalg.norm(normal)
        n = (float(normal[0]), float(normal[1]), float(normal[2]))
        try:
            cut = _load(ctx, run, "slice", ",".join(repr(v) for v in (*point, *n)))
            surface, values = cut.surface, cut.fields[ALPHA]
            heights, bottom, top = crossings(
                surface.positions, surface.triangles, values, point, up, n
            )
        except (StokesError, ValueError, KeyError) as exc:
            problem = exc
            continue
        foot = int(np.argmin(surface.positions @ np.asarray(up)))
        return heights, bool(np.reshape(values, -1)[foot] >= SURFACE), bottom, top
    raise SolveInvalid(
        "the vertical through that point does not cross the fluid; pick a point inside it",
        code="results.level_outside",
    ) from problem

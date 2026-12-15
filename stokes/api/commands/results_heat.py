"""`results.heat_balance`: what each wall and opening gives the fluid, split into conduction at the
surface (the convective part) and radiation, of a run with radiation on (ADR-0058).

The solver integrates each patch every iteration (`stokes.compile.of14.radiation.functions`), from
its own face values rather than from what the pictures interpolate: a row holds the whole heat of a
wall and the radiation it takes in, both in W. Here everything is **positive into the fluid**:

    wall:     total = the whole heat,  radiative = -qr,  convective = total - radiative
    opening:  radiative = -qr (what shines in less what shines out); the gas's own heat is the
              stream's, in `results.streams`

and the balance of a region is the sum over its walls and openings against what its stream gained.
A settled case closes to well under a percent; a larger difference means it has not settled.

Read-only, headless.
"""

from __future__ import annotations

import bisect
import math
import re
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.compile.of14.radiation import HEAT_PREFIX
from stokes.errors import ValidationError

_TABLE_RE = re.compile(
    rf"^postProcessing/(?:(?P<region>[A-Za-z][A-Za-z0-9_]*)/)?{HEAT_PREFIX}(?P<patch>\w+)/"
    r"(?P<time>[0-9.eE+-]+)/surfaceFieldValue\.dat$"
)
#: The end of a table that is read: a row is about 60 bytes, so this is thousands of iterations.
TAIL_BYTES = 256 * 1024

Row = tuple[float, float, float]


def rows_of(text: str) -> list[Row]:
    """`(time, whole heat, radiation into the patch)` of every finite row."""
    out: list[Row] = []
    for raw in text.splitlines():
        cells = raw.split()
        if len(cells) != 3 or cells[0].startswith("#"):
            continue
        try:
            time, whole, radiated = (float(cell) for cell in cells)
        except ValueError:
            continue
        if math.isfinite(time) and math.isfinite(whole) and math.isfinite(radiated):
            out.append((time, whole, radiated))
    return out


def row_at(rows: list[Row], time: float | None) -> Row:
    """The last row, or the one written nearest ``time``."""
    if time is None:
        return rows[-1]
    at = bisect.bisect_left([row[0] for row in rows], time)
    return min(rows[max(at - 1, 0) : at + 1], key=lambda row: abs(row[0] - time))


def surface(name: str, region: str, opening: str, row: Row) -> dict[str, Any]:
    """One patch's heat, W, positive into the fluid."""
    _, whole, radiated = row
    radiative = 0.0 - radiated
    entry: dict[str, Any] = {"name": name, "region": region, "radiative": radiative}
    if opening:
        return {**entry, "kind": opening, "convective": None, "total": None}
    return {**entry, "kind": "wall", "convective": whole - radiative, "total": whole}


def balance(surfaces: list[dict[str, Any]], gained: float | None) -> dict[str, Any]:
    """A region's sums, and how far they are from what its stream gained (None when unknown)."""
    walls = [s for s in surfaces if s["kind"] == "wall"]
    given = sum(s["total"] for s in walls) + sum(
        s["radiative"] for s in surfaces if s["kind"] != "wall"
    )
    moved = max((abs(s["total"] or s["radiative"]) for s in surfaces), default=0.0)
    out: dict[str, Any] = {
        "convective": sum(s["convective"] for s in walls),
        "radiative": sum(s["radiative"] for s in surfaces),
        "given": given,
        "gained": gained,
        "imbalance": None,
    }
    if gained is not None and moved > 0.0:
        out["imbalance"] = abs(given - gained) / max(moved, abs(gained))
    return out


@command(
    "results.heat_balance",
    params=(
        ParamDef("run", "string", required=False, description="The run; default: the current one."),
        ParamDef(
            "time",
            "number",
            required=False,
            description="A written time (s): the numbers at it. Omit it for the run's last.",
        ),
    ),
    mutates=False,
)
def results_heat_balance(
    ctx: CommandContext, run: str | None = None, time: float | None = None
) -> dict[str, Any]:
    """The heat each wall and opening gives the fluid, convective and radiative apart, for a run
    with radiation: `{run, time, surfaces: [{name, region, kind, convective, radiative, total}],
    regions: [{region, convective, radiative, given, gained, imbalance}], units}`.

    In W, positive into the fluid. `kind` is `wall`, `inlet` or `outlet`; an opening has only its
    radiation, because the gas's own heat is the stream's `gained` (`results.streams`). `given` is
    what the walls and openings add up to, and `imbalance` its difference from `gained` as a share
    of the largest heat: above about 0.01 the run has not settled. `gained` leaves out a device's
    or another source's heat and, without flow through the region, is zero."""
    from stokes.api.commands.results_streams import opening_of
    from stokes.api.commands.run import _run_host
    from stokes.run.executors import output_paths, read_tail

    found, runner = _run_host(ctx, run)
    latest: dict[tuple[str, str], tuple[float, str]] = {}
    for path in output_paths(runner, found.job):
        match = _TABLE_RE.match(path)
        if match is None:
            continue
        key = (match["region"] or "", match["patch"])
        started = float(match["time"])
        if key not in latest or started >= latest[key][0]:
            latest[key] = (started, path)
    if not latest:
        raise ValidationError(
            "this run has no heat balance: it was solved without radiation, or has not started",
            code="results.no_heat_balance",
        )
    openings = opening_of(ctx.session.require_project())
    surfaces: list[dict[str, Any]] = []
    sampled: float | None = None
    for (region, patch), (_, path) in sorted(latest.items()):
        rows = rows_of(read_tail(runner, found.job, path, TAIL_BYTES) or "")
        if not rows:
            continue
        row = row_at(rows, time)
        sampled = row[0]
        surfaces.append(surface(patch, region, openings.get(patch, ""), row))
    gained = _gained(ctx, found.id, time)
    regions = []
    for region in dict.fromkeys(s["region"] for s in surfaces):
        own = [s for s in surfaces if s["region"] == region]
        flows = any(s["kind"] != "wall" for s in own)
        heat = (gained.get(region) if region else next(iter(gained.values()), None)) if flows else 0
        regions.append({"region": region, **balance(own, None if heat is None else float(heat))})
    return {
        "run": found.id,
        "time": sampled,
        "surfaces": surfaces,
        "regions": regions,
        "units": "W",
    }


def _gained(ctx: CommandContext, run: str, time: float | None) -> dict[str, float | None]:
    """What each region's stream gained, W, by region name; empty without openings."""
    from stokes.api.commands.results_streams import results_streams

    try:
        answer = results_streams(ctx, run=run, time=time)
    except ValidationError:
        return {}
    return {str(s["region"]): s.get("heat") for s in answer["streams"]}

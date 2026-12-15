"""`run.compare`: two or more runs' results side by side, for the table beside their curves.

Every number is the one another command answers for that run (`run.status`, `results.streams`), so
the table cannot disagree with the Results panel. The curves are `run.residuals` and `run.monitor`,
asked per run.

**The openings are the model's as it is now.** A run whose inlet has since been renamed or deleted
has no value in that row, shown as missing and never as zero. The heat uses the material's specific
heat as it is now, as `results.streams` does.

Read-only, headless.
"""

from __future__ import annotations

import math
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError

MAX_RUNS = 4

#: A stream's rows: key, label, and the reply's unit key.
_STREAM_ROWS: tuple[tuple[str, str, str], ...] = (
    ("pressure_drop", "Pressure drop", "pressure"),
    ("mass_flow", "Flow in", "mass_flow"),
    ("mass_flow_out", "Flow out", "mass_flow"),
    ("T_in", "Inlet temperature", "temperature"),
    ("T_out", "Outlet temperature", "temperature"),
    ("heat", "Heat gained", "heat"),
)


@command(
    "run.compare",
    params=(
        ParamDef(
            "runs", "array", description=f"2 to {MAX_RUNS} run ids; the first is the reference."
        ),
    ),
    mutates=False,
)
def run_compare(ctx: CommandContext, runs: list[Any]) -> dict[str, Any]:  # Any: JSON
    """Runs side by side: `{runs: [{id, name, state, engine, stale, converged, transient}], rows}`.

    Each row is `{key, label, stream, units, values, change}`: one value per run in the order asked
    for (null where the run has none) and, per run, its change from the first as a fraction (null
    for the first, for a missing value and for a reference of zero). A temperature's change is a
    difference in K, since a fraction of an absolute temperature says little. Values whose units
    differ between the runs (an old run's kinematic pressure beside pascals) are two rows.
    """
    ids = _ids(runs)
    store = _store(ctx)
    heads = []
    table: dict[tuple[str, str, str], dict[str, Any]] = {}
    for index, run_id in enumerate(ids):
        status = store.status(run_id)
        heads.append(
            {
                key: status.get(key)
                for key in ("id", "name", "state", "engine", "stale", "converged", "transient")
            }
        )
        for key, label, stream, units, value in _numbers(ctx, run_id, status):
            row = table.setdefault(
                (stream, key, units),
                {
                    "key": key,
                    "label": label,
                    "stream": stream,
                    "units": units,
                    "values": [None] * len(ids),
                },
            )
            row["values"][index] = value
    rows = [{**row, "change": _changes(row)} for row in table.values()]
    return {"runs": heads, "rows": rows}


def _ids(runs: Any) -> list[str]:  # Any: JSON
    if not isinstance(runs, list) or not all(isinstance(r, str) and r for r in runs):
        raise ValidationError("runs is a list of run ids; run.list has them", code="run.compare")
    ids = list(dict.fromkeys(runs))
    if not 2 <= len(ids) <= MAX_RUNS:
        raise ValidationError(
            f"choose 2 to {MAX_RUNS} different runs to compare; run.list has them",
            code="run.compare",
        )
    return ids


def _store(ctx: CommandContext) -> Any:  # Any: RunStore (run.py owns its construction)
    from stokes.api.commands.run import _store as run_store

    return run_store(ctx)


def _numbers(
    ctx: CommandContext, run_id: str, status: dict[str, Any]
) -> list[tuple[str, str, str, str, float | None]]:
    """`(key, label, stream, units, value)` of everything a run has to show, in table order."""
    from stokes.api.commands.results_streams import results_streams

    out: list[tuple[str, str, str, str, float | None]] = []
    try:
        answer = results_streams(ctx, run_id)
    except StokesError:
        answer = {"streams": [], "units": {}}  # no inlet or outlet was monitored
    several = len(answer["streams"]) > 1
    for stream in answer["streams"]:
        name = str(stream["region"]) if several else ""
        for key, label, unit in _STREAM_ROWS:
            value = _finite(stream.get(key))
            if value is not None:
                out.append((key, label, name, str(answer["units"].get(unit) or ""), value))
    steps = "Time steps" if status.get("transient") else "Iterations"
    out.append(("iterations", steps, "", "", _finite(status.get("iterations"))))
    out.append(
        ("seconds", "Run time", "", "s", _finite((status.get("timings") or {}).get("seconds")))
    )
    return out


def _finite(value: Any) -> float | None:  # Any: JSON
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _changes(row: dict[str, Any]) -> list[float | None]:  # Any: JSON
    first = row["values"][0]
    out: list[float | None] = [None]
    for value in row["values"][1:]:
        if first is None or value is None:
            out.append(None)
        elif row["units"] == "K":
            out.append(value - first)
        else:
            out.append(None if first == 0 else (value - first) / abs(first))
    return out

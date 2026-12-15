"""Whether a free-surface run kept its fluid: the heavier one's volume, followed (ADR-0059).

The volume-of-fluid method conserves each fluid to the solver's tolerance, and a run that loses some
is wrong however good its picture looks. So every free-surface run carries two monitors nobody has
to ask for: the volume of the heavier fluid, and what of it leaves through the openings. They are
ordinary monitors (`stokes.compile.monitors`), so they plot live and stay in the record; `balance`
turns them into the one number a person checks.

**The balance.** The change of volume since the start, less what came in through the openings:

    V(t) - V(0) + sum over the steps of Q_out dt,   as a share of V(0),

with `Q_out` the solver's own flux of the heavier fluid (`alphaPhi.heavy`), which is the mean over
the step that ends where its row is written (`twoPhaseSolver::alphaPredictor`), so the sum is the
step-by-step bookkeeping the solver itself does and not a quadrature of it. In a closed tank it is
the change of volume.
"""

from __future__ import annotations

import math
from dataclasses import replace
from itertools import pairwise
from typing import Any

from stokes.compile.snapshot import MonitorSpec, SolveSnapshot
from stokes.compile.two_phase import ALPHA, ALPHA_FLUX

#: The two monitors' names. Not a name a person is offered, so theirs never collide by accident.
VOLUME_NAME = "heavier_fluid_volume"
OUTFLOW_NAME = "heavier_fluid_outflow"

Rows = list[tuple[float, float]]


def with_phase_monitors(snap: SolveSnapshot) -> SolveSnapshot:
    """``snap`` with the two monitors; unchanged for every other engine."""
    case = snap.two_phase
    if case is None:
        return snap
    label = case.heavy.label.replace("_", " ")
    monitors = [
        MonitorSpec(
            name=VOLUME_NAME,
            kind="volume",
            operation="integral",
            field=ALPHA,
            unit="m3",
            label=f"Volume of {label}",
        )
    ]
    if snap.monitor_patches:
        monitors.append(
            MonitorSpec(
                name=OUTFLOW_NAME,
                kind="surface",
                operation="flow_rate",
                field=ALPHA_FLUX,
                patches=snap.monitor_patches,
                unit="m3/s",
                label=f"Flow of {label} out of the openings",
            )
        )
    return replace(snap, user_monitors=(*monitors, *snap.user_monitors))


def fluid_names(snap: Any) -> dict[str, Any]:  # Any: SolveSnapshot
    """What a run's record keeps of its two fluids: their names, so a result reads the same after
    the model has changed, and the direction against gravity; {} for a single fluid."""
    from stokes.compile.of14.vof_setup import up_of

    case = snap.two_phase
    if case is None:
        return {}
    return {
        "heavier": case.heavy.label,
        "lighter": case.light.label,
        "up": list(up_of(case.gravity)),
    }


def rows_of(texts: list[str]) -> Rows:
    """``(time, value)`` of a one-value function object's files, the start (time 0) included."""
    found: dict[float, float] = {}
    for text in texts:
        for line in text.splitlines():
            words = line.split()
            if len(words) < 2 or words[0].startswith("#"):
                continue
            try:
                at, value = float(words[0]), float(words[1])
            except ValueError:
                continue
            if math.isfinite(at) and math.isfinite(value):
                found[at] = value
    return sorted(found.items())


def balance(volume: Rows, outflow: Rows) -> dict[str, Any] | None:
    """The volume at the start and now, what left, and the share nothing accounts for; None before
    the run has written a step."""
    if len(volume) < 2:
        return None
    if outflow:
        # A run that is going has written its two files to different steps: compare them where both
        # have a row.
        volume = [row for row in volume if row[0] <= outflow[-1][0]] or volume[:1]
    start, first = volume[0]
    end, last = volume[-1]
    left = 0.0
    for (before, _value), (at, rate) in pairwise(outflow):
        if start < at <= end:
            left += rate * (at - max(before, start))
    # With an empty start (a tank being filled) the share is of what is there now.
    whole = max(abs(first), abs(last))
    lost = last - first + left
    return {
        "time": end,
        "initial": first,
        "volume": last,
        "left": left,
        "change": last - first,
        "unaccounted": lost,
        "percent": 100.0 * lost / whole if whole > 0 else 0.0,
    }


def sentence(fluid: str, found: dict[str, Any], *, openings: bool) -> str:
    """The balance as a person reads it: "water volume changed 0.02 %", or that what is there
    agrees with what came in and out, once any of it did."""
    percent = abs(float(found["percent"]))
    figure = "less than 0.001" if percent < 0.001 else f"{percent:.2g}"
    name = fluid.replace("_", " ")
    moved = abs(float(found["left"])) > 1e-6 * max(abs(found["initial"]), abs(found["volume"]))
    if not (openings and moved):
        return f"{name} volume changed {figure} %"
    return f"{name} volume agrees with its inflow and outflow to {figure} %"

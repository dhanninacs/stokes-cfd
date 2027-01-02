"""`run.stability`: whether a finished steady flow holds when it is pushed (ADR-0023 addendum
2027-01-02, second part).

A steady run can end, converged, on a flow that solves the equations and is not the one that would
be seen: an evenly split jet in a widening duct, which goes over to one wall at the least push. The
answer can be far off and nothing in the run shows it. `run.start start_from=<run> push=true` pushes
the flow out of balance and solves again; this says what came of it. The agent compares the two
velocity fields (`stokes_agent.steadiness`). Read-only, headless.
"""

from __future__ import annotations

import json
import math
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError

#: The file the agent's comparison is in.
CHANGE_FILE = "fieldChange.json"
#: Below the first the flow came back, above the second it did not; of the whole velocity field.
#: Eight stable flows, laminar and turbulent, came back to within 0.0007 and the unstable one ended
#: 0.36 away (the addendum's table).
HELD, LEFT = 0.01, 0.05


@command(
    "run.stability",
    params=(
        ParamDef(
            "run",
            "string",
            required=False,
            description="The run to judge, or the check made of it; default: the current one.",
        ),
    ),
    mutates=False,
)
def run_stability(ctx: CommandContext, run: str | None = None) -> dict[str, Any]:  # Any: JSON
    """Whether a converged steady flow is the one that would be seen, or only one that solves the
    equations: `{run, check, state, whole, worst, message, next}`.

    `state` is `unchecked` (`next` is the call that checks it, or null where it cannot be checked),
    `running`, `holds` (the pushed flow came back), `left` (it did not: use `check`'s result, or a
    run in time where the flow swings), `unclear` or `failed`. `whole` and `worst` say how far the
    velocity ended from where it was, over the field and in the worst cell, as parts of 1. Worth
    asking of a symmetric shape the flow widens or splits in, above all before a mesh study.
    """
    from stokes.api.commands.run import _store
    from stokes.run.errors import RunNotFound
    from stokes.run.records import EXTERNAL_ENGINE

    store = _store(ctx)
    found = store.record(run)
    if found is None:
        raise RunNotFound(f"no run {run or '(current)'}")
    check = found if found.pushed else _newest_check(store, found.id)
    judged = check.started_from if check is not None else found.id
    reply: dict[str, Any] = {
        "run": judged,
        "check": check.id if check is not None else "",
        "state": "unchecked",
        "whole": None,
        "worst": None,
        "message": "",
        "next": None,
    }
    if check is None:
        ours = found.engine != EXTERNAL_ENGINE and found.kind != "mesh"
        if ours and found.state == "done" and not found.transient:
            params = {"start_from": found.id, "push": True}
            reply["next"] = {"command": "run.start", "params": params}
            reply["message"] = "Not checked: a push shows whether this flow is stable."
        else:
            reply["message"] = "Only a converged steady run of the model can be checked."
        return reply
    if not check.final:
        return {**reply, "state": "running", "message": "The pushed flow is being solved."}
    moved = _change(ctx, check.id) if check.successful else None
    if moved is None:
        said = "The check gave no answer: the pushed run did not finish or could not be compared."
        return {**reply, "state": "failed", "message": said}
    state, message = verdict(moved["whole"])
    return {**reply, **moved, "state": state, "message": message}


def _newest_check(store: Any, run_id: str) -> Any:  # Any: RunStore, RunRecord or None
    for record in store.all_records():  # the newest first
        if record.get("pushed") and record.get("started_from") == run_id:
            return store.record(record["id"])
    return None


def verdict(whole: float) -> tuple[str, str]:
    """``(state, message)`` for a velocity field that ended ``whole`` of itself away."""
    if whole < HELD:
        return "holds", "The flow came back after a push, so it is stable."
    if whole > LEFT:
        return (
            "left",
            f"The flow did not come back: its velocity ended {whole:.0%} away. The first result is "
            "not a stable flow. Use the check's own result; if its numbers swing, solve in time.",
        )
    return (
        "unclear",
        f"The flow ended {whole:.1%} away: not settled enough to say. Run it with a lower residual "
        "target and check again.",
    )


def _change(ctx: CommandContext, run_id: str) -> dict[str, float] | None:
    """The agent's comparison, or None where there is none."""
    from stokes.api.commands.run import _run_host

    try:
        found, runner = _run_host(ctx, run_id)
        reply = runner.call("job.read", job=found.job, path=CHANGE_FILE, max_bytes=4096)
        read = json.loads(str(reply.get("text") or ""))
        whole, worst = float(read["whole"]), float(read["worst"])
    except (StokesError, ValueError, KeyError, TypeError, AttributeError):
        return None
    if not (math.isfinite(whole) and math.isfinite(worst)):
        return None
    return {"whole": whole, "worst": worst}

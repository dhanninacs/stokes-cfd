"""`results.les_check`: is the mesh fine enough for a large-eddy simulation?

Asked of a steady run it looks ahead: how many cells lie across the large eddies, in how much of the
volume that is enough, and how many cells the mesh would have with the rest brought there. Asked of
an LES it looks back: how much of the turbulent energy it resolved. The agent makes the sums where
the case is (`job.les_check`, `stokes_agent.eddies`); the answer is kept in the run's record.

Reading a case takes seconds to minutes and a command runs on the session thread, so the first ask
starts a worker and answers ``state: "reading"``; ``results.les_ready`` ``{run_id}`` or
``results.les_failed`` ``{run_id, code, message}`` follows, as with `results.forces`. ``wait: true``
reads it in place.
"""

from __future__ import annotations

import math
import threading
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError
from stokes.log import fields as log_fields
from stokes.log import get_logger

log = get_logger(__name__)

UNAVAILABLE = "results.les_unavailable"
READ_TIMEOUT_S = 1800.0


@command(
    "results.les_check",
    params=(
        ParamDef("run", "string", required=False, description="The run; default: the newest."),
        ParamDef(
            "smallest",
            "any",
            required=False,
            description="The cells needed are counted with none smaller: '0.2 [mm]'. Default: "
            "base size / 8.",
        ),
        ParamDef("wait", "boolean", required=False, description="Read it before answering."),
    ),
    mutates=False,
)
def results_les_check(
    ctx: CommandContext,
    run: str | None = None,
    smallest: Any = None,  # Any: a quantity's text or a number
    wait: bool = False,
) -> dict[str, Any]:
    """Whether a run's mesh is fine enough for an LES, and what would make it so.

    After a steady run: the share of the volume with 5 or more cells across the large eddies, the
    cells needed for the rest, and the command that refines there. After an LES: the share of the
    turbulent energy it resolved (80 % is the usual aim). ``{run, state: "ready", kind, share, mean,
    enough, cells, cells_needed?, reachable?, says, next}``, or ``{run, state: "reading"}`` until
    ``results.les_ready``. The same as a field: `eddyCells` or `resolvedShare`.
    """
    from stokes.api.commands.run import _store
    from stokes.run.errors import RunNotFound

    store = _store(ctx)
    found = store.record(run) if run else store.newest_result()
    if found is None:
        raise RunNotFound(f"no finished run {run or ''}".strip())
    if not found.successful or not found.job or found.kind == "mesh":
        raise ValidationError("this run has no solved fields to look at", code=UNAVAILABLE)
    size = _smallest(ctx, smallest)
    if found.les_check.get("smallest") != size:
        from stokes.run.hosts import HostRegistry

        runner = HostRegistry.of(ctx.session).runner(found.host or "local")
        if not wait:
            _read_in_background(store, found, runner, size)
            return {"run": found.id, "state": "reading"}
        _read(store, found, runner, size)
        found = store.record(found.id) or found
    return _answer(found)


def _smallest(ctx: CommandContext, given: Any) -> float:  # Any: a quantity's text or a number
    from stokes.units import dimension, parse_quantity, to_si

    if given is not None:
        length = dimension("length")
        value = float(
            given
            if isinstance(given, int | float)
            else to_si(parse_quantity(str(given), length), length)
        )
        if not (math.isfinite(value) and value > 0):
            raise ValidationError(
                "smallest is a size above zero", details={"parameter": "smallest"}
            )
        return value
    settings = ctx.session.require_project().find("/mesh/settings")
    base = settings.params.get("base_size") if settings is not None else None
    return 0.125 * float(getattr(base, "value", base) or 0.005)


def _read(store: Any, found: Any, runner: Any, smallest: float) -> None:
    reply = runner.call("job.les_check", job=found.job, timeout=READ_TIMEOUT_S, smallest=smallest)
    store.update(found.id, les_check={**reply, "smallest": smallest})


def _read_in_background(store: Any, found: Any, runner: Any, smallest: float) -> None:
    """`_read` on a worker, one per run at a time, announced by its event."""
    name = f"stokes-les-{found.id}"
    if any(t.name == name and t.is_alive() for t in threading.enumerate()):
        return

    def failed(code: str, exc: Exception) -> None:
        store.emit_event(
            "results.les_failed", {"run_id": found.id, "code": code, "message": str(exc)}
        )

    def work() -> None:
        try:
            _read(store, found, runner, smallest)
        except StokesError as exc:
            failed(exc.code, exc)
        except Exception as exc:
            log.warning("the LES check failed", exc_info=True, extra=log_fields(run=found.id))
            failed(UNAVAILABLE, exc)
        else:
            store.emit_event("results.les_ready", {"run_id": found.id})

    threading.Thread(target=work, name=name, daemon=True).start()


def _answer(found: Any) -> dict[str, Any]:
    """The sums in the record with the sentence that says what they mean."""
    kept: dict[str, Any] = found.les_check
    share = 100.0 * float(kept["share"])
    out = {"run": found.id, "state": "ready", **kept, "next": []}
    if kept["kind"] == "after":
        out["says"] = (
            f"The run resolved {100.0 * float(kept['mean']):.0f} % of the turbulent energy on "
            f"average, and 80 % or more in {share:.0f} % of the volume. 80 % is the usual aim. "
            "It counts only once the averages span many passes of the eddies."
        )
        return out
    needed = float(kept["cells_needed"])
    out["says"] = (
        f"In {share:.0f} % of the volume the cells are fine enough for an LES: 5 or more across "
        "the large eddies."
    )
    if needed > 1.01 * float(kept["cells"]):
        out["says"] += (
            f" The rest needs about {_count(needed)} cells in all, against {_count(kept['cells'])} "
            f"now, with none smaller than {1000.0 * float(kept['smallest']):.3g} mm."
        )
        reach = 100.0 * float(kept["reachable"])
        if reach < 95.0:
            out["says"] += (
                f" That brings it to {reach:.0f} %; beyond that, allow smaller cells. Beside a "
                "wall no mesh gets there."
            )
        out["next"] = [
            {
                "command": "mesh.adapt",
                "params": {"run": found.id, "field": "eddies", "smallest": kept["smallest"]},
            }
        ]
    return out


def _count(cells: float) -> str:
    """A cell count as it is said: 840, 52,000, 3.1 million."""
    if cells >= 1e6:
        return f"{cells / 1e6:.3g} million"
    return f"{float(f'{cells:.2g}'):,.0f}"

"""``run.queue`` and its changes: the runs that wait their turn (`stokes.run.queue`).

`run.start` with ``queue: true`` puts a run in; a study of design points takes its turns in the same
list. None of these changes the model, so none is journaled.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command

ENTRY = ParamDef("entry", "string", description="An entry's id, or its run's.")


def _queue(ctx: CommandContext) -> Any:  # Any: RunQueue, imported late
    from stokes.api.commands.run import _store
    from stokes.run.queue import RunQueue

    _store(ctx)  # its events go to the session, whoever starts the runs
    return RunQueue.of(ctx.session)


@command("run.queue", params=(), mutates=False)
def run_queue(ctx: CommandContext) -> dict[str, Any]:
    """What solves, what waits its turn (in order) and what has ended since the project was opened:
    ``{running, waiting, done}``, each a list of ``{id, kind: run | study, label, state, run,
    error}``. Follow it by the ``run.queue_changed`` event."""
    if ctx.session.project_path is None:
        return {"running": [], "waiting": [], "done": []}
    return dict(_queue(ctx).listing())


@command(
    "run.queue_move",
    params=(
        ENTRY,
        ParamDef("place", "integer", description="Its new place among those waiting; 0 is next."),
    ),
    mutates=False,
)
def run_queue_move(ctx: CommandContext, entry: str, place: int) -> dict[str, Any]:
    """Move a waiting run up or down the line. Answers `run.queue`."""
    queue = _queue(ctx)
    queue.move(entry, int(place))
    return dict(queue.listing())


@command("run.queue_cancel", params=(ENTRY,), mutates=False)
def run_queue_cancel(ctx: CommandContext, entry: str) -> dict[str, Any]:
    """Take a waiting run out of the line, or stop the one that is solving (as `run.cancel` does; a
    study keeps its finished points). Answers `run.queue`."""
    queue = _queue(ctx)
    queue.cancel(entry)
    return dict(queue.listing())

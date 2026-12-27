"""history.* commands: undo and redo."""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, command
from stokes.errors import ValidationError


@command("history.undo")
def history_undo(ctx: CommandContext) -> dict[str, Any]:
    """Undo the last command."""
    cmd = ctx.session.undo.undo(ctx.session.require_project())
    ctx.session.emit("history.changed")
    return {"undone": cmd.describe() if cmd else None, "kind": cmd.name if cmd else None}


@command("history.redo")
def history_redo(ctx: CommandContext) -> dict[str, Any]:
    """Redo the last undone command."""
    cmd = ctx.session.undo.redo(ctx.session.require_project())
    ctx.session.emit("history.changed")
    return {"redone": cmd.describe() if cmd else None, "kind": cmd.name if cmd else None}


@command("history.state", mutates=False)
def history_state(ctx: CommandContext) -> dict[str, Any]:
    """What undo and redo would do next."""
    undo = ctx.session.undo
    return {
        "can_undo": undo.can_undo,
        "can_redo": undo.can_redo,
        "undo": undo.undo_text,
        "redo": undo.redo_text,
        "undo_kind": undo.undo_kind,
        "redo_kind": undo.redo_kind,
    }


@command("history.undo_agent", mutates=False)
def history_undo_agent(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Take back every change MCP agents made to this project, from their first change on, one
    `history.undo` per step. Changes the user made in between go too: the
    history is one line. Refused when there is nothing to take back or the history no longer
    reaches back that far (it holds the last 1,000 steps)."""
    session = ctx.session
    session.require_project()
    steps = session.undo.steps_since(session.agent_mark) if session.agent_marked else None
    if steps is None:
        raise ValidationError(
            "no agent changes to take back here, or the history no longer reaches back to the "
            "first; use history.undo step by step",
            code="history.undo_agent_unavailable",
        )
    for _ in range(steps):
        session.execute("history.undo")
    session.agent_marked = False
    return {"undone": steps}

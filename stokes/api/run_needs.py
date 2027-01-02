"""What the open project's run needs of a GPU, and what it would take on a given card.

Used wherever a machine is offered by the hour. This version has no estimate to give: every machine
is offered, with its price an hour and no figure for the run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.engines.cards import Card


def run_needs(ctx: CommandContext) -> tuple[float, dict[str, Any]]:  # Any: JSON
    """The GPU memory of this project's run and what `run_on` needs; (0, {}) when not known."""
    del ctx
    return 0.0, {}


def run_on(
    card: Card, ident: str, memory: float, price: float, run: dict[str, Any]
) -> dict[str, Any] | None:  # Any: JSON
    """The project's run on this machine; None when it is not known."""
    del card, ident, memory, price, run
    return None

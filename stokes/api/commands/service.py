"""``service.*``: run on Stokes Cloud with the credit of one's account (ADR-0078).

**Only a person signs in, opens a page or starts a machine**: starting one spends credit and sends
the case to another computer. An agent can look at the offers, use a machine that is there
(``run.start`` with its host) and give an idle one back. No command pays, and none takes or returns
a token.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.api.run_needs import run_needs, run_on

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.cloud_host import Cloud

EXTENSION = "cloud"
_lock = threading.Lock()


def _cloud(ctx: CommandContext) -> Cloud:
    """The session's side of the service, watching a machine an earlier window left open."""
    from stokes.api.cloud_host import Cloud
    from stokes.workspace.merge import stokes_home

    with _lock:
        found = ctx.session.extensions.get(EXTENSION)
        if not isinstance(found, Cloud):
            found = Cloud(ctx.session, stokes_home())
            ctx.session.extensions[EXTENSION] = found
            found.machines.resume()
    return found


def _state(cloud: Cloud) -> dict[str, Any]:  # Any: JSON
    from stokes.cloud.machines import DEFAULT_HOURS, DEFAULT_IDLE_MINUTES, MAX_HOURS

    return {
        "offered": cloud.service.offered,
        "can_start": bool(cloud.service.authorities),
        "signed_in": cloud.service.offered and cloud.client.signed_in,
        "signing_in": cloud.signing_in,
        "problem": cloud.problem,
        "account": cloud.account.to_json() if cloud.account is not None else None,
        "machine": cloud.machines.describe(),
        "hours": DEFAULT_HOURS,
        "max_hours": MAX_HOURS,
        "idle_minutes": DEFAULT_IDLE_MINUTES,
    }


@command(
    "service.status",
    params=(
        ParamDef(
            "refresh",
            "boolean",
            required=False,
            default=False,
            description="Ask the service for the credit now; without it nothing is sent.",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def service_status(ctx: CommandContext, refresh: bool = False) -> dict[str, Any]:  # Any: JSON
    """Stokes Cloud: whether someone is signed in, the credit (US$) and the machine, with its host
    name, state, cost so far and seconds left. A ``ready`` one is used by giving its ``host`` to
    ``mesh.generate`` or ``run.start``."""
    cloud = _cloud(ctx)
    if refresh:
        cloud.refresh()
    return _state(cloud)


@command(
    "service.sign_in",
    human_only=True,  # it gives this computer the right to spend the account's credit
    params=(),
    requires_project=False,
    mutates=False,
)
def service_sign_in(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Open Stokes Cloud's sign-in page in the browser. Event ``service.changed`` says when it is
    done. Stokes never sees the password."""
    return _cloud(ctx).sign_in()


@command("service.sign_out", params=(), requires_project=False, mutates=False)
def service_sign_out(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """Forget the sign-in on this computer and end its right to the account. A machine that is
    there ends itself when it is idle."""
    cloud = _cloud(ctx)
    cloud.sign_out()
    return _state(cloud)


@command(
    "service.open",
    human_only=True,  # it opens a page in the user's browser
    params=(
        ParamDef(
            "page",
            "string",
            description="account, credit (buy some), results (what was kept of ended machines) "
            "or about.",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def service_open(ctx: CommandContext, page: str) -> dict[str, Any]:  # Any: JSON
    """Open a page of Stokes Cloud in the browser. Credit is bought there, never in Stokes."""
    from stokes.errors import ValidationError

    if page not in ("account", "credit", "results", "about"):
        raise ValidationError(
            "the page is account, credit, results or about", details={"page": page[:60]}
        )
    return _cloud(ctx).open(page)


@command("service.offers", params=(), requires_project=False, mutates=False)
def service_offers(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The machines of Stokes Cloud: card, memory, price an hour and country. ``minimum`` is the
    least a machine costs. ``keep_days`` 0 means that an ended machine takes its results with it.
    Starts nothing."""
    from stokes.engines.cards import card_named

    needs, run = run_needs(ctx)
    rows = []
    for offer in _cloud(ctx).machines.offers():
        if offer.memory < needs:
            continue
        card = card_named(offer.card)
        row = offer.to_json()
        row["run"] = (
            run_on(card, offer.id, offer.memory, offer.price, run) if card is not None else None
        )
        rows.append(row)
    return {"memory": needs, "offers": rows}


@command(
    "service.start",
    human_only=True,  # it spends credit and sends the case to another computer
    params=(
        ParamDef("offer", "string", description="The offer's id, from service.offers."),
        ParamDef(
            "max_price", "number", description="US$ an hour agreed to; a dearer one is refused."
        ),
        ParamDef("hours", "number", required=False, description="0.25 to 6; default 2."),
        ParamDef(
            "idle_minutes",
            "number",
            required=False,
            description="End it after this long with nothing running; 1 to 60, default 10.",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def service_start(
    ctx: CommandContext,
    offer: str,
    max_price: float,
    hours: float | None = None,
    idle_minutes: float | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Start a machine of Stokes Cloud. It becomes a host by itself in some minutes (event
    ``service.changed``, state ``ready``). The service ends it when it has been idle, when its hours
    are up, or by ``service.end``, and never charges more than those hours or the offer's minimum.
    **What was not brought back when it ends is lost**, unless the offer has ``keep_days``: set
    ``bring_back`` in the solver settings for the whole case. Event ``service.changed`` carries a
    ``warning`` when the end is near."""
    from stokes.cloud.machines import DEFAULT_HOURS, DEFAULT_IDLE_MINUTES

    cloud = _cloud(ctx)
    cloud.machines.start(
        offer=offer,
        max_price=float(max_price),
        hours=float(hours if hours is not None else DEFAULT_HOURS),
        idle_minutes=float(idle_minutes if idle_minutes is not None else DEFAULT_IDLE_MINUTES),
    )
    return _state(cloud)


@command(
    "service.end",
    params=(
        ParamDef(
            "force",
            "boolean",
            required=False,
            default=False,
            description="End it even while something runs there; that work is lost.",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def service_end(ctx: CommandContext, force: bool = False) -> dict[str, Any]:  # Any: JSON
    """Give the machine of Stokes Cloud back now: it is destroyed with the cases on it, and the
    credit that was held for it and not used is free again."""
    cloud = _cloud(ctx)
    cloud.machines.end(force=bool(force))
    return _state(cloud)

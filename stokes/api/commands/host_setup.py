"""Setting a host up: ``host.check``, ``host.keygen`` and ``host.usage``.

ADR-0062, M2 (the first two) and M7 (``host.usage``).

Three commands a person or an assistant uses, in this order, to take a machine from an address to
somewhere a run can go:

* ``host.keygen`` makes the key Stokes logs in with (once) and returns the public half to install;
* ``host.check`` walks the host contract and says what is missing, with what to do about each;
* ``host.usage`` says what a host has been used for (wall and GPU time of the jobs that ended
  there), which is what a cloud machine's bill is checked against.

**None of them trusts a host.** ``host.trust`` stays the only way a host key is accepted, and it
takes a fingerprint a person has compared (``host.check`` reports the fingerprint and says so).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.log import get_logger

log = get_logger(__name__)

if TYPE_CHECKING:  # pragma: no cover - typing only, so `stokes.run` stays out of the module load
    from stokes.run.hosts import HostRegistry


def _registry(ctx: CommandContext) -> HostRegistry:
    """The session's host registry (imported late: `stokes.run` pulls in the agent)."""
    from stokes.run.hosts import HostRegistry

    return HostRegistry.of(ctx.session)


@command(
    "host.check",
    params=(
        ParamDef("host", "string", required=False, default="local", description="The host."),
        ParamDef(
            "connect",
            "boolean",
            required=False,
            default=True,
            description="Ask the agent what it has. On a host with no agent running this starts "
            "one (it exits when idle); false stops before that.",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def host_check(ctx: CommandContext, host: str = "local", connect: bool = True) -> dict[str, Any]:
    """Is this host ready to mesh and solve? Every step of the host contract, and what is missing.

    The reply has ``ready`` (an agent answers and has OpenFOAM 14), ``gpu_ready`` (also a GPU and
    gpuSimpleFoam), ``checks`` (each step: ok, missing, action, info or skipped, with a fix),
    ``missing`` (only what needs doing), the host key's ``fingerprint`` and whether it is
    ``trusted``, the ``agent`` (version, protocol, supervised), ``attached`` (whether the agent
    was already running when this connected), ``solvers``, ``engines`` and ``gpus``.

    **It never trusts a host.** For an untrusted one it reports the fingerprint to compare with
    what the machine's owner gives; the person confirms it, then ``host.trust``. Do not pass the
    fingerprint from this reply to ``host.trust`` unconfirmed.
    """
    from stokes.run.host_check import check_host

    return check_host(_registry(ctx), host, connect=connect)


@command(
    "host.keygen",
    params=(),
    requires_project=False,
    mutates=False,
    human_only=True,  # only the user sets up and trusts hosts
)
def host_keygen(ctx: CommandContext) -> dict[str, Any]:
    """Make the key pair Stokes logs in to hosts with, if there is none, and return the public half.

    One ed25519 pair in the Stokes folder on this computer, never replaced once it exists. The
    reply has ``public_key`` (the line to add to ``~/.ssh/authorized_keys`` on a host), its
    ``fingerprint``, ``key`` (the private key's path, to give ``host.add``) and ``created``. The
    private key itself is never returned, logged or copied.
    """
    del ctx
    from stokes.run.ssh_keys import ensure_key

    return ensure_key()


#: The most a `since` may be in the future before it is a mistake (clock skew is allowed for).
_SKEW_S = 86_400.0


@command(
    "host.usage",
    params=(
        ParamDef("host", "string", required=False, default="local", description="The host."),
        ParamDef(
            "since",
            "number",
            required=False,
            description="Only jobs that ended after this time, in seconds since the epoch. "
            "Empty for everything the host has recorded.",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def host_usage(
    ctx: CommandContext, host: str = "local", since: float | None = None
) -> dict[str, Any]:
    """What a host has been used for: wall time and GPU time of the jobs that ended there.

    The agent keeps one line per finished job, which outlives the job itself. The reply is the
    agent's summary (totals, seconds per program, the most recent jobs) and ``gpus_held``, the cards
    held by running jobs now. It is what an hourly-billed machine's cost is checked against.

    Read only: it asks the agent and changes nothing. An agent older than ADR-0062 M7 has no
    record, which is ``host.usage_unsupported``.
    """
    import time

    if since is not None and (
        isinstance(since, bool) or since < 0 or since > time.time() + _SKEW_S
    ):
        raise ValidationError(
            "since must be a time in seconds since the epoch, not in the future",
            code="host.bad_since",
            details={"since": since},
        )
    runner = _registry(ctx).runner(host)
    try:
        reply = runner.call("host.usage", since=since, timeout=60.0)
    except Exception as exc:
        if "unknown method" in str(exc).lower():
            raise ValidationError(
                f"the agent on {host} keeps no usage record; update it",
                code="host.usage_unsupported",
                details={"host": host},
            ) from exc
        raise
    if not isinstance(reply, dict):
        raise ValidationError(
            f"the agent on {host} gave no usage summary", code="host.usage_unsupported"
        )
    return {"host": host, **reply}

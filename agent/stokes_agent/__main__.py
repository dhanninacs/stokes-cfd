"""``stokes-agent`` entry point.

``stokes-agent --serve`` binds to loopback on an ephemeral port and prints one
JSON line with host, port and token to stdout so a launcher can read it from
the pipe (never from the process list). ``STOKES_AGENT_TOKEN`` sets the token
instead of generating one. ``stokes-agent --probe`` prints the host probe.

**``--state-dir`` makes it a DETACHED agent** (T-159a): it generates its own secret into that
directory rather than printing one, `setsid`s away from the ssh session, records itself in
`session.json`, and exits after twelve idle hours. A client starts it over ssh and then reads the
files - which is why no secret is ever an argument here. See `stokes_agent.daemon`.

**``--no-idle-exit`` with ``--state-dir`` makes it a SUPERVISED agent** (ADR-0062): the same serve
mode, secret file and session record, but it stays in the foreground for systemd (or any
supervisor) to own, never exits for being idle, and stops cleanly on SIGTERM. A client attaches to
it exactly as it attaches to a detached agent it started earlier.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import signal
import sys
import time
from typing import TYPE_CHECKING

from stokes_agent.probe import probe_host
from stokes_agent.protocol import PROTOCOL_VERSION

if TYPE_CHECKING:  # pragma: no cover - typing only, so `--probe` does not load the server
    from stokes_agent.server import AgentServer


def _idle_exit_default() -> int:
    """The agent's own twelve hours. **Read from `daemon` rather than repeated**, so a client and an
    agent cannot disagree about what "idle" means - and imported lazily so `--probe` stays cheap.
    """
    from stokes_agent.daemon import IDLE_EXIT_S

    return IDLE_EXIT_S


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="stokes-agent")
    parser.add_argument("--serve", action="store_true", help="run the agent server")
    parser.add_argument("--probe", action="store_true", help="print the host probe and exit")
    # **`--host` is the record the mesh slice needs** (T-140): the base probe plus every OpenFOAM
    # install
    # this machine can drive. `--probe` stays as it is, because `tests/test_agent.py` relies on its
    # shape.
    parser.add_argument(
        "--host",
        action="store_true",
        help="print the host record (the probe plus the OpenFOAM installs) and exit",
    )
    parser.add_argument("--port", type=int, default=0, help="port (default: ephemeral)")
    # **`--state-dir` is what makes this a remote agent**: it writes its own secret and a session
    # record, and detaches. The token it uses is generated from that secret rather than given.
    parser.add_argument(
        "--state-dir",
        default=None,
        help="detach and keep state here (a remote agent; no token is printed)",
    )
    # **The idle exit, on the command line so the DETACHED agent actually gets it** (Opus recheck
    # round 3, finding 3). `should_exit_idle` and the serve-loop wiring both existed, and
    # `_serve_detached` built its server without a value - so the wiring never ran in production.
    # Configurable because the alternative is a test that waits twelve hours.
    parser.add_argument(
        "--idle-exit",
        type=int,
        default=None,
        help="exit after this many idle seconds (default: twelve hours)",
    )
    # **The supervised agent** (ADR-0062): a service a supervisor starts at boot and restarts. An
    # idle exit there is a restart loop at best and a host that looks dead at worst, so it is
    # switched off by name rather than by a very large `--idle-exit`, which would still detach.
    parser.add_argument(
        "--no-idle-exit",
        action="store_true",
        help="run under a supervisor (systemd): stay in the foreground and never exit when idle; "
        "needs --state-dir",
    )
    # **The owner's idle hook** (ADR-0062, M7; `watchdog`): off unless both the program and the
    # agent's state directory are given here. Nothing over the protocol can set it.
    parser.add_argument(
        "--idle-hook",
        default=None,
        help="an absolute path to a program of yours to run once the host has been idle "
        "(no job, no request) for --idle-hook-after minutes; needs --state-dir. Off by default",
    )
    parser.add_argument(
        "--idle-hook-after",
        type=int,
        default=None,
        help="idle minutes before --idle-hook runs (default: 30)",
    )
    args = parser.parse_args(argv)
    hook: str | None = None
    hook_s: int | None = None
    if args.idle_hook_after is not None and args.idle_hook is None:
        parser.error("--idle-hook-after needs --idle-hook")
    if args.idle_hook is not None:
        from stokes_agent import watchdog

        if args.state_dir is None:
            parser.error("--idle-hook needs --state-dir (it is for an agent on a host)")
        try:
            hook = watchdog.check_hook(args.idle_hook)
            minutes = args.idle_hook_after
            hook_s = 60 * watchdog.check_minutes(
                watchdog.DEFAULT_MINUTES if minutes is None else minutes
            )
        except ValueError as exc:
            parser.error(str(exc))
    if args.no_idle_exit and args.idle_exit is not None:
        parser.error("--no-idle-exit and --idle-exit cannot be given together")
    if args.no_idle_exit and args.state_dir is None:
        # Without a state directory this is the local agent, which prints its token to a pipe and
        # has no idle exit to switch off: a supervisor asking for it has left out the half that
        # lets a client find the agent.
        parser.error("--no-idle-exit needs --state-dir (a supervised agent keeps its state there)")
    if args.host:
        from stokes_agent.engine_env import host_record

        sys.stdout.write(json.dumps(host_record(), default=str) + "\n")
        return
    if args.probe or not args.serve:
        sys.stdout.write(json.dumps(probe_host(), default=str) + "\n")
        return
    _require_wire_codec()
    if args.state_dir is not None:
        asyncio.run(
            _serve_detached(
                args.port,
                args.state_dir,
                args.idle_exit,
                supervised=args.no_idle_exit,
                idle_hook=hook,
                idle_hook_s=hook_s,
            )
        )
        return
    asyncio.run(_serve(args.port))


def _require_wire_codec() -> None:
    """Stop before announcing an address when `msgpack` is missing, saying how to install it.

    **The protocol imports it at the first message, not at start-up**, so an agent without it
    printed its address, accepted the connection and then died on the first frame: the desktop
    saw only a cancelled call ("the agent in Ubuntu-24.04 could not be used: CancelledError"),
    measured on a WSL Ubuntu 24.04 whose Python had no `msgpack`. Exiting here puts the reason on
    stderr before the address, which the WSL and SSH runners already report.
    """
    try:
        import msgpack  # noqa: F401 - imported to prove the protocol can encode a frame
    except ImportError:
        sys.stderr.write(
            "stokes-agent needs the Python package msgpack, which this interpreter does not have "
            f"({sys.executable}). Install it, e.g. `sudo apt install python3-msgpack` on Ubuntu "
            "or `python3 -m pip install msgpack`.\n"
        )
        raise SystemExit(2) from None


async def _serve(port: int) -> None:
    from stokes_agent.server import AgentServer

    server = AgentServer(port=port, token=os.environ.get("STOKES_AGENT_TOKEN") or None)
    host, bound = await server.start()
    sys.stdout.write(json.dumps({"host": host, "port": bound, "token": server.token}) + "\n")
    sys.stdout.flush()
    await server.serve_forever()


async def _serve_detached(
    port: int,
    state_dir_argument: str,
    idle_exit: int | None = None,
    *,
    supervised: bool = False,
    idle_hook: str | None = None,
    idle_hook_s: int | None = None,
) -> None:
    """A detached agent: own secret, session record, idle exit (T-159a).

    **``supervised`` is the same agent owned by a supervisor** (ADR-0062): it does not detach (the
    supervisor tracks this very process), it has no idle exit, SIGTERM stops its jobs and then the
    server, and it removes its session record on the way out. Everything a client relies on - the
    serve mode, the 0600 secret, `session.json` - is unchanged, which is what lets a client that
    did not start it attach.

    **No token is printed.** The local `_serve` prints one because its launcher reads the pipe; this
    one is started by `ssh`, whose stdout a client would have to hold open for as long as the agent
    lives. The secret goes to a 0600 file instead, and a client reads it over ssh when it attaches -
    which is also why it cannot appear in `ps`.
    """
    from stokes_agent import daemon
    from stokes_agent.server import AgentServer

    folder = daemon.state_dir(state_dir_argument)
    secret = daemon.read_secret(folder) or daemon.new_secret()
    daemon.write_secret(folder, secret)
    # **`mode="serve"`, and this is a SECURITY fix, not a tidiness one** (Opus H1, reproduced).
    #
    # The default is `local`, which accepts a **v2 bare-token hello** - so a process reaching
    # port could skip the mutual handshake entirely by asking for the older protocol, and the
    # downgrade rule would never run in production. Measured on this tree before the fix: the agent
    # built here reported `mode=<Mode.LOCAL>` and answered a v2 hello with `ok: true`.
    #
    # A detached remote agent is reached over a network, so it is a **serve** agent by
    # definition: the mode is how the agent was started, never something a client can ask for.
    # **`idle_exit_s` is passed, and that is the whole of finding 3.** Without it the serve loop
    # never created the idle task, so a detached agent ran for ever however the code above was
    # written. `None` keeps the agent's own default, which is the twelve hours in `daemon`.
    if supervised:
        idle_exit_s: int | None = None
    else:
        idle_exit_s = idle_exit if idle_exit is not None else _idle_exit_default()
    server = AgentServer(
        port=port,
        token=secret,
        mode="serve",
        idle_exit_s=idle_exit_s,
        supervised=supervised,
        idle_hook=idle_hook,
        idle_hook_s=idle_hook_s,
    )
    host, bound = await server.start()
    if supervised:
        _stop_on_sigterm(server)
    else:
        daemon.detach()
    daemon.write_session(
        folder,
        daemon.Session(
            pid=os.getpid(),
            port=bound,
            started=time.time(),
            protocol=PROTOCOL_VERSION,
            supervised=supervised,
        ),
    )
    # **One line, and it carries no secret**: whoever is reading this pipe learns where to look, not
    # how to authenticate.
    sys.stdout.write(json.dumps({"host": host, "port": bound, "state_dir": str(folder)}) + "\n")
    sys.stdout.flush()
    try:
        await server.serve_forever()
    finally:
        if supervised:
            # **Only its own record, and only the supervised agent's**: the detached agent leaves
            # its record behind as it always has, and a client treats a dead pid as "none".
            daemon.clear_session(folder, os.getpid())


def _stop_on_sigterm(server: AgentServer) -> None:
    """Make SIGTERM (a supervisor's stop) end the jobs and then the server, in that order.

    **Jobs first**, as `agent.shutdown` does it: a job never outlives the agent that started it
    (ADR-0024), and an unhandled SIGTERM would leave them `running` on disk for the next agent's
    `recover` to find. Windows' event loop has no signal handlers; the supervised agent is a
    Linux service, and elsewhere the default action stands.
    """
    loop = asyncio.get_running_loop()
    pending: set[asyncio.Task[None]] = set()

    async def stop() -> None:
        await server.shutdown_jobs()
        server.request_stop()

    def on_signal() -> None:
        task = loop.create_task(stop())
        pending.add(task)
        task.add_done_callback(pending.discard)

    with contextlib.suppress(NotImplementedError, ValueError, RuntimeError):
        loop.add_signal_handler(signal.SIGTERM, on_signal)


if __name__ == "__main__":
    main()

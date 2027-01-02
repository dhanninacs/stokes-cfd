"""The idle hook: run the host owner's own command when nothing has happened for a while
(ADR-0062, M7).

A cloud machine bills while it sits idle. The agent knows when it is idle; what to do about it -
power the machine off, tell someone, stop an instance through a provider's tool - is the owner's
to decide, so the agent does exactly one thing: after N idle minutes it runs **the one program the
owner named when starting the agent** (`--idle-hook`), once, and goes on serving.

**Off unless asked for, and never anything of our own.** There is no default command, no shutdown
call in this code, and no way to set or change the hook over the protocol: it is an argument of
the agent's own command line, which only someone who can start the agent writes. The program is
run directly (an argv list, no shell), with a short environment and a time limit.

**Idle** means no job running and no request from any client for the whole period. A client that
is connected and silent does not keep a cloud machine awake; one that asks anything does. The
hook runs once per idle period: activity re-arms it.
"""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from stokes.log import fields, get_logger

log = get_logger(__name__)

#: How long the owner's program may take before it is stopped.
HOOK_TIMEOUT_S = 120.0
#: The default wait when `--idle-hook` is given without `--idle-hook-after` (minutes).
DEFAULT_MINUTES = 30
#: The bounds of `--idle-hook-after`, in minutes: a minute to a week.
MINUTES_BOUNDS = (1, 7 * 24 * 60)


def check_hook(raw: str) -> str:
    """The hook as an absolute path to a program this account may run, or a `ValueError` saying
    what is wrong with it.

    Refused: a relative path (it would resolve against wherever the agent happened to start), a
    directory, a file that is not executable, and on POSIX a file or a folder that someone other
    than its owner can write - a program anyone can replace is not the owner's command any more.
    """
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError(f"the idle hook {raw!r} must be an absolute path")
    if not path.is_file():
        raise ValueError(f"the idle hook {raw!r} is not a file")
    if not os.access(path, os.X_OK):
        raise ValueError(f"the idle hook {raw!r} is not executable")
    if os.name != "nt":
        for item in (path, path.parent):
            mode = stat.S_IMODE(item.stat().st_mode)
            if mode & 0o022:
                raise ValueError(
                    f"{item} is writable by users other than its owner (mode {mode:04o}); an "
                    "idle hook must be a program only its owner can change"
                )
    return str(path)


def check_minutes(value: int) -> int:
    low, high = MINUTES_BOUNDS
    if not low <= value <= high:
        raise ValueError(f"--idle-hook-after must be from {low} to {high} minutes")
    return value


def run_hook(program: str, idle_seconds: float) -> int | None:
    """Run the owner's program once and return its exit code (None when it could not be run or
    did not finish). Blocking: the caller runs it off the event loop.

    The environment is the agent's `PATH`, `HOME` and locale plus `STOKES_IDLE_SECONDS`; nothing a
    client sent is in it, and the program gets no arguments.
    """
    environment = {
        key: os.environ[key]
        for key in ("PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT")
        if key in os.environ
    }
    environment["STOKES_IDLE_SECONDS"] = str(int(idle_seconds))
    try:
        done = subprocess.run(  # noqa: S603 - the host owner's own program, argv, no shell
            [program],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=environment,
            timeout=HOOK_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("the idle hook could not be run", extra=fields(error=str(exc)[:200]))
        return None
    log.info("the idle hook ran", extra=fields(rc=done.returncode, idle=int(idle_seconds)))
    return done.returncode

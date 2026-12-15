"""The graceful stop of a running solver: the files OpenFOAM's `stopAtFile` function watches.

Every case Stokes writes carries `#includeFunc stopAtFile(action=writeNow)`. Once its file exists,
the solver writes the iteration it is on and ends with exit 0, so the job's later steps run and the
result can be read and resumed.

**The file is `stop`** (measured on FoamWin 14, win.19, 2026-12-15): Foundation 14's own template
`caseDicts/functions/control/stopAtFile` says `file "$FOAM_CASE/stop"`, and that entry wins over the
function object's default, which is a file named after the call text. Stokes created only the second
one, so a stop was never seen and the 60 s watchdog cancelled the job instead. With `stop` the same
run ended in 0.09 s with its iteration written. Both are created: an install whose template leaves
`file` out watches the second.

Two things ask for it: the user's Stop (`JobStore.stop`) and a monitor that has settled
(`stokes_agent.convergence`). Standard library only.
"""

from __future__ import annotations

from pathlib import Path

#: The file named after the function's call text. `stokes.compile.of14.control.STOP_FUNC` writes
#: exactly this call, and a test pins the two together.
STOP_FILE = "stopAtFile(action=writeNow)"
#: The file the installed template names.
TEMPLATE_STOP_FILE = "stop"
STOP_FILES: tuple[str, ...] = (TEMPLATE_STOP_FILE, STOP_FILE)


def request_stop(job_dir: Path) -> None:
    """Ask the solver running in ``job_dir`` to write its iteration and end."""
    for name in STOP_FILES:
        (job_dir / name).touch(exist_ok=True)

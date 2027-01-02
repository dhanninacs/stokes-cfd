"""When the MPI launcher fails before the program it was to start has said a word.

Microsoft's ``mpiexec`` starts the ranks through a service of its own, and on a busy computer that
conversation now and then breaks off: it prints ``Failed to post close command error 1717`` (or
1726, both the remote procedure call's) and ends, with nothing started. That says nothing about the
case, so the step is launched again. Only a log that holds nothing else counts: once the program
has written a line, its failure is its own and is told as such.

Headless: the standard library.
"""

from __future__ import annotations

from pathlib import Path

#: Launches of one step in all, the first included.
ATTEMPTS = 3
#: Seconds to wait before the second launch; twice as long before the third.
PAUSE_S = 2.0
#: A log longer than this is not the launcher's alone.
_MAX_BYTES = 4096
_SAID = (
    "ERROR: Failed to post close command error",
    "ERROR: unable to tear down the job tree",
)


def gave_up(log_path: Path) -> bool:
    """Whether the log holds the launcher's own broken start and nothing else."""
    try:
        if log_path.stat().st_size > _MAX_BYTES:
            return False
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return bool(lines) and all(line.startswith(_SAID) for line in lines)

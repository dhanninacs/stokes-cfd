"""One job per GPU: lock files that survive the agent (ADR-0062, M5).

The GPU programs each take a whole card. Two of them on one card do not fail cleanly: the second
runs out of memory part-way, or both run at a fraction of their speed and neither says why. So a
job that needs a GPU takes a lock on one before it starts, is given that card alone through
``CUDA_VISIBLE_DEVICES``, and gives the lock back when it ends.

**A lock is a file**, ``<state root>/gpu-locks/gpu<index>.lock``, holding the pid and start time
of the agent that took it and the job it is for. A file, because the question "is this card busy"
must have the same answer for a second agent on the machine and for this agent after a restart.
**A lock whose holder is gone is nobody's**: the pid is checked (and its start time, where the
platform gives one, since pids are reused), and a job never outlives the agent that started it
(ADR-0024), so a dead holder means a free card.

**When every card is busy the job is refused, by name, and stays queued.** Not queued here: the
app has its own run queue, and a second queue on the host would have to survive restarts and
order the jobs of clients that cannot see each other.

Which cards exist comes from the probe (`probe.gpus`, `nvidia-smi` once per agent). A host owner
who sets ``CUDA_VISIBLE_DEVICES`` for the agent limits it to those cards, and
``STOKES_AGENT_GPU_LOCK=0`` switches all of this off. A host where no card is found is left
exactly as it was: no lock and no variable, because there is nothing to count.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from stokes.log import fields, get_logger

log = get_logger(__name__)

#: The folder of lock files, beside the jobs root.
LOCK_FOLDER = "gpu-locks"
#: Set to `0`, `false`, `no` or `off` in the agent's environment to switch the lock off.
SWITCH = "STOKES_AGENT_GPU_LOCK"
#: The variable a job's GPU is given through, and the one a host owner limits the agent with.
VISIBLE = "CUDA_VISIBLE_DEVICES"
#: The programs that take a whole card by themselves.
GPU_PROGRAMS = frozenset(
    {
        "gpuSimpleFoam",
        "gpuPimpleFoam",
        "gpuFluidFoam",
        "gpuVoFFoam",
        "gpuSpeciesFoam",
        "gpuAdjointFoam",
        "coupledSimpleFoamAmgX",
    }
)
MAX_LOCK_BYTES = 4096
_INDEX = re.compile(r"\A[0-9]{1,3}\Z")


def enabled() -> bool:
    return os.environ.get(SWITCH, "1").strip().lower() not in ("0", "false", "no", "off")


def devices(found: list[dict[str, Any]]) -> list[str]:
    """The device ids a job may be given, as `CUDA_VISIBLE_DEVICES` spells them.

    The probe's cards by index, unless the agent's own environment already names a subset: then
    only those, and only the ones written as plain indices (a UUID cannot be matched to the
    probe's list here, so a host limited by UUIDs gets no lock rather than a wrong one).
    """
    every = [str(index) for index in range(len(found))]
    limited = os.environ.get(VISIBLE)
    if limited is None:
        return every
    wanted = [word.strip() for word in limited.split(",") if word.strip()]
    if not all(_INDEX.match(word) for word in wanted):
        return []
    return [word for word in wanted if word in every]


def lock_dir(jobs_root: Path) -> Path:
    return jobs_root.parent / LOCK_FOLDER


def _lock_file(folder: Path, device: str) -> Path:
    return folder / f"gpu{device}.lock"


def read(folder: Path, device: str) -> dict[str, Any] | None:
    """What a lock file holds, or None when there is none or it is not a lock."""
    try:
        with _lock_file(folder, device).open("rb") as handle:
            data = json.loads(handle.read(MAX_LOCK_BYTES).decode("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("pid"), int):
        return None
    return data


def holder_alive(lock: dict[str, Any]) -> bool:
    """Whether the agent that took a lock is still that process."""
    from stokes_agent import daemon
    from stokes_agent.jobs import _proc_start_ticks

    pid = int(lock["pid"])
    if not daemon.process_alive(pid):
        return False
    recorded = lock.get("start_ticks")
    now = _proc_start_ticks(pid)
    # A start time that is known on both sides and differs is another program under a reused pid.
    return not (isinstance(recorded, int) and now is not None and recorded != now)


def acquire(
    jobs_root: Path, job: str, found: list[dict[str, Any]], still_ours: Any = None
) -> dict[str, Any] | None:
    """Take a free card for ``job``. The lock's record, or None when every card is busy.

    ``still_ours(job) -> bool`` says whether a job this very agent locked a card for is still
    going; a lock of ours for a job that has ended is stale too (a crash between a job's end and
    its release).
    """
    from stokes_agent.jobs import _proc_start_ticks

    folder = lock_dir(jobs_root)
    folder.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        folder.chmod(0o700)
    mine = os.getpid()
    for device in devices(found):
        held = read(folder, device)
        path = _lock_file(folder, device)
        if held is not None:
            ours = held.get("pid") == mine and holder_alive(held)
            if ours and held.get("job") == job:
                return held
            stale = not holder_alive(held) or (
                ours and still_ours is not None and not still_ours(str(held.get("job")))
            )
            if not stale:
                continue
            log.info("a stale GPU lock was cleared", extra=fields(device=device))
            with contextlib.suppress(OSError):
                path.unlink()
        elif path.exists():
            # A file that is not a lock (cut short by a crash): nobody holds it.
            with contextlib.suppress(OSError):
                path.unlink()
        card = found[int(device)] if int(device) < len(found) else {}
        record = {
            "device": device,
            "name": str(card.get("name") or ""),
            "pid": mine,
            "start_ticks": _proc_start_ticks(mine),
            "job": job,
            "since": time.time(),
        }
        try:
            # `x`: created only if absent, so two agents racing for one card cannot both win.
            with path.open("x", encoding="utf-8") as handle:
                handle.write(json.dumps(record))
        except FileExistsError:
            continue
        return record
    return None


def release(jobs_root: Path, job: str) -> None:
    """Give back every card this agent holds for ``job``. Never another holder's."""
    folder = lock_dir(jobs_root)
    try:
        entries = sorted(folder.glob("gpu*.lock"))
    except OSError:
        return
    for path in entries:
        device = path.name[len("gpu") : -len(".lock")]
        held = read(folder, device)
        if held is not None and held.get("pid") == os.getpid() and held.get("job") == job:
            with contextlib.suppress(OSError):
                path.unlink()


def holders(jobs_root: Path, found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Who holds each card now, for a refusal that names them and for `host.usage`."""
    folder = lock_dir(jobs_root)
    out: list[dict[str, Any]] = []
    for device in devices(found):
        held = read(folder, device)
        if held is not None and holder_alive(held):
            out.append({"device": device, "job": held.get("job"), "since": held.get("since")})
    return out

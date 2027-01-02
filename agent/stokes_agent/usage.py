"""What this host's jobs used: wall time and GPU time, kept after the jobs are gone (ADR-0062, M7).

A job's record is deleted with the job, so "how long did the runs on this machine take" cannot be
answered from the records. When a job ends, one line is appended to ``<state root>/usage.jsonl``:
when it started and ended, each step's program and seconds, and the GPU it held and for how long.
`host.usage` adds those lines up. It says what a machine really did,
which is what a bill for it is compared with.

**No case content and no file names**: a line holds the job's id and label, program names and
numbers. Appended with one `write` per line; a line that cannot be read back is skipped, never
fatal. The file is bounded: past `MAX_LEDGER_BYTES` the oldest half is dropped.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from stokes.log import fields, get_logger

log = get_logger(__name__)

LEDGER = "usage.jsonl"
#: The most the ledger may hold; at about 400 bytes a job this is tens of thousands of jobs.
MAX_LEDGER_BYTES = 16 * 1024 * 1024
#: The most lines one `host.usage` reads and the most jobs it lists.
MAX_LINES = 100_000
MAX_LISTED = 500
_lock = threading.Lock()


def ledger_path(jobs_root: Path) -> Path:
    return jobs_root.parent / LEDGER


def _seconds(start: object, end: object) -> float:
    """Seconds between two of the record's ISO timestamps; 0 when either is missing or odd."""
    try:
        return max(0.0, (_stamp(end) - _stamp(start)))
    except (TypeError, ValueError):
        return 0.0


def _stamp(value: object) -> float:
    if not isinstance(value, str):
        raise TypeError("not a timestamp")
    return datetime.fromisoformat(value).timestamp()


def entry(state: dict[str, Any]) -> dict[str, Any]:
    """The ledger line for a finished job's record. Pure."""
    steps = []
    first: str | None = None
    for step in state.get("steps") or []:
        if not isinstance(step, dict):
            continue
        started = step.get("started")
        if first is None and isinstance(started, str):
            first = started
        argv = step.get("argv") or []
        steps.append(
            {
                "name": str(step.get("name") or ""),
                "program": str(argv[0]) if argv else str(step.get("action") or ""),
                "state": str(step.get("state") or ""),
                "ranks": step.get("ranks", 1),
                "seconds": round(_seconds(started, step.get("ended")), 3),
            }
        )
    ended = state.get("ended")
    gpu = state.get("gpu") if isinstance(state.get("gpu"), dict) else None
    wall = round(_seconds(first, ended), 3)
    line: dict[str, Any] = {
        "job": str(state.get("id") or ""),
        "label": str(state.get("label") or "")[:120],
        "state": str(state.get("state") or ""),
        "started": first or "",
        "ended": ended if isinstance(ended, str) else "",
        "wall_seconds": wall,
        "steps": steps,
        "gpu": None,
        "gpu_seconds": 0.0,
    }
    if gpu is not None:
        line["gpu"] = {"device": str(gpu.get("device") or ""), "name": str(gpu.get("name") or "")}
        # The card is held from the job's start to its end, whichever steps used it.
        line["gpu_seconds"] = wall
    return line


def record(jobs_root: Path, state: dict[str, Any]) -> None:
    """Append a finished job to the ledger. Never raises: usage is not worth failing a job for."""
    try:
        line = json.dumps(entry(state), separators=(",", ":")) + "\n"
        path = ledger_path(jobs_root)
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            _trim(path)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(line)
            if os.name != "nt":
                with contextlib.suppress(OSError):
                    path.chmod(0o600)
    except (OSError, TypeError, ValueError) as exc:
        log.warning("a job's usage was not recorded", extra=fields(error=str(exc)[:200]))


def _trim(path: Path) -> None:
    """Drop the oldest half once the ledger passes its bound."""
    try:
        if path.stat().st_size <= MAX_LEDGER_BYTES:
            return
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    except OSError:
        return
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text("".join(lines[len(lines) // 2 :]), encoding="utf-8")
    temp.replace(path)


def read(jobs_root: Path) -> list[dict[str, Any]]:
    """Every readable line of the ledger, oldest first."""
    out: list[dict[str, Any]] = []
    try:
        with ledger_path(jobs_root).open("r", encoding="utf-8", errors="replace") as handle:
            for number, raw in enumerate(handle):
                if number >= MAX_LINES:
                    break
                try:
                    data = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(data, dict):
                    out.append(data)
    except OSError:
        return []
    return out


def summary(
    jobs_root: Path, since: float | None = None, now: float | None = None
) -> dict[str, Any]:
    """Totals and the jobs behind them, for jobs that ENDED at or after ``since`` (epoch seconds).

    ``programs`` adds up each program's step seconds, which is what an estimate is compared with;
    ``gpus`` adds up each card's held seconds. ``jobs`` lists the newest `MAX_LISTED`.
    """
    chosen = []
    for line in read(jobs_root):
        try:
            ended = _stamp(line.get("ended"))
        except (TypeError, ValueError):
            ended = 0.0
        if since is None or ended >= since:
            chosen.append(line)
    programs: dict[str, dict[str, float]] = {}
    gpus: dict[str, dict[str, Any]] = {}
    states: dict[str, int] = {}
    wall = 0.0
    gpu_seconds = 0.0
    for line in chosen:
        wall += float(line.get("wall_seconds") or 0.0)
        states[str(line.get("state"))] = states.get(str(line.get("state")), 0) + 1
        held = float(line.get("gpu_seconds") or 0.0)
        card = line.get("gpu")
        if isinstance(card, dict) and held:
            gpu_seconds += held
            key = str(card.get("device"))
            slot = gpus.setdefault(key, {"device": key, "name": card.get("name"), "seconds": 0.0})
            slot["seconds"] += held
            slot["jobs"] = int(slot.get("jobs", 0)) + 1
        for step in line.get("steps") or []:
            if not isinstance(step, dict) or not step.get("program"):
                continue
            slot2 = programs.setdefault(str(step["program"]), {"seconds": 0.0, "steps": 0})
            slot2["seconds"] += float(step.get("seconds") or 0.0)
            slot2["steps"] += 1
    return {
        "since": since,
        "until": now if now is not None else time.time(),
        "jobs_counted": len(chosen),
        "states": states,
        "wall_seconds": round(wall, 3),
        "wall_hours": round(wall / 3600.0, 4),
        "gpu_seconds": round(gpu_seconds, 3),
        "gpu_hours": round(gpu_seconds / 3600.0, 4),
        "gpus": sorted(gpus.values(), key=lambda item: str(item["device"])),
        "programs": {name: programs[name] for name in sorted(programs)},
        "jobs": chosen[-MAX_LISTED:],
    }

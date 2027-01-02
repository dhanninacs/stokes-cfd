"""Ending a steady run once the numbers the user watches have settled (ADR-0023 addendum).

The solver stops by itself at the residual target. A monitor can carry a criterion of its own: its
value has moved by less than ``tolerance`` of itself over the last ``window`` iterations,

    max(v) - min(v) <= tolerance * |mean(v)|   over the last ``window`` + 1 rows.

**Decided here, beside the solver**: the agent reads each iteration from the log as it is written,
so it can look at the monitors' files at the same moment, with no client connected. When the rule is
met it asks for the graceful stop (`stopping.request_stop`), the one the user's Stop uses.

``rule`` says how the criteria combine: ``any`` ends the run at the first monitor that settles (the
solver still ends it at its residual target), ``watched`` when every one of them has and the
residuals have stopped moving too (or, again, at the residual target), ``all`` waits for every
monitor **and** for every residual of the last iteration to be under ``residual_target``; the case
is then written with the solver's own residual stop held back
(`stokes.compile.monitors.HELD_RESIDUAL_TARGET`).

**A number can stand still on the way to its answer.** A heated step held a pressure drop of the
wrong sign for 150 iterations before its jet went over to one wall. Its residuals were still on the
move, which is why ``watched`` looks at them (`_Residuals.still`). A steady state that is unstable
and has level residuals passes for the answer here, as it does for the residual target.

**Some flows never stand still**: a wake goes on swinging about a mean that has long stopped moving.
Under ``watched`` such a value has settled too (`_Watched.swinging`), judged on two stretches of
``2 * window`` iterations, one after the other.

Two values are never taken for a settled one: a value that has not moved since the first iteration
(the flow rate through a fixed-velocity inlet says nothing about the solution), and a window that
began in the first ``window`` iterations.

The parameters come from a client, so they are checked (`MonitorWatch`): a monitor's folder and file
are plain names under `postProcessing/`, never a path. A file that cannot be read yet is "not
settled", never an error: a parser may not fail a job. Standard library only.
"""

from __future__ import annotations

import math
import re
from collections import deque
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

#: A monitor's folder under `postProcessing/` (a region's folder first in a multi-region case).
FOLDER_RE = re.compile(r"^(?:[A-Za-z][A-Za-z0-9_]{0,63}/)?mon_[A-Za-z0-9_]{1,64}$")
#: `surfaceFieldValue.dat`, `forces.dat`, or a probe's field.
FILE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.]{0,63}$")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
MAX_MONITORS = 64
MAX_WINDOW = 100_000
MAX_COLUMNS = 64
#: A swinging value is judged on two stretches of this many windows each. It must cross its mean so
#: often in both, or it is drifting, and swing at most this much more in the second: else it grows.
STRETCH = 2
MIN_CROSSINGS = 4
MAX_GROWTH = 1.25
#: A residual stands still when its mean over a window is this close to the window's before.
RESIDUAL_BAND = 1.1
#: The most of a monitor's file read at one look; the rest is read at the next.
MAX_READ_BYTES = 4 * 1024 * 1024
#: A probe outside the mesh writes about -1.8e307.
NOT_FOUND = 1e300


class BadCriterion(ValueError):
    """The client's stop parameters are not ones this module can apply."""


def row_value(
    line: str,
    columns: tuple[int, ...],
    weights: tuple[float, ...],
    norm: bool,
    offset: float = 0.0,
) -> tuple[float, float] | None:
    """`(time, value)` of one row, or None for a comment or a row that does not read."""
    words = line.replace("(", " ").replace(")", " ").split()
    if not words or words[0].startswith("#"):
        return None
    try:
        numbers = [float(word) for word in words]
        picked = [numbers[1 + c] for c in columns]
    except (ValueError, IndexError):
        return None
    if norm:
        value = math.sqrt(sum(v * v for v in picked))
    else:
        value = sum(w * v for w, v in zip(weights, picked, strict=True))
        if abs(value) <= NOT_FOUND:
            value -= offset
    if not math.isfinite(value) or abs(value) > NOT_FOUND or not math.isfinite(numbers[0]):
        return None
    return numbers[0], value


class _Watched:
    """One monitor's recent values, read from its file as it grows."""

    def __init__(self, root: Path, data: dict[str, Any]) -> None:
        self.name = str(data.get("name"))
        folder, self.file = str(data.get("folder")), str(data.get("file"))
        if not (NAME_RE.match(self.name) and FOLDER_RE.match(folder) and FILE_RE.match(self.file)):
            raise BadCriterion("a monitor's name, folder or file is not a plain name")
        self.folder = root / "postProcessing" / folder
        self.columns = tuple(int(c) for c in data.get("columns") or ())
        self.weights = tuple(float(w) for w in data.get("weights") or ())
        if (
            not 1 <= len(self.columns) <= MAX_COLUMNS
            or len(self.columns) != len(self.weights)
            or any(not 0 <= c < MAX_COLUMNS for c in self.columns)
        ):
            raise BadCriterion(f"monitor {self.name}: bad columns")
        self.norm = data.get("norm") is True
        self.offset = float(data.get("offset") or 0.0)
        self.tolerance = float(data.get("tolerance", 0))
        self.window = int(data.get("window", 0))
        if not 0 < self.tolerance < 1 or not 2 <= self.window <= MAX_WINDOW:
            raise BadCriterion(f"monitor {self.name}: bad tolerance or window")
        self.values: deque[float] = deque(maxlen=2 * STRETCH * self.window)
        self.rows = 0
        self.moved = False
        self._path: Path | None = None
        self._offset = 0

    def read(self) -> None:
        """Take the rows written since the last look."""
        path = self._path or self._find()
        if path is None:
            return
        self._path = path
        try:
            with path.open("rb") as handle:
                handle.seek(self._offset)
                chunk = handle.read(MAX_READ_BYTES)
        except OSError:
            return
        end = chunk.rfind(b"\n") + 1  # a row still being written waits for the next look
        self._offset += end
        for line in chunk[:end].decode("utf-8", errors="replace").splitlines():
            found = row_value(line, self.columns, self.weights, self.norm, self.offset)
            # The row at the start is the initial field, not an iteration.
            if found is None or found[0] <= 0:
                continue
            self.rows += 1
            if self.values and found[1] != self.values[-1]:
                self.moved = True
            self.values.append(found[1])

    def _find(self) -> Path | None:
        """The file under the newest time folder (a resumed run starts a new one)."""
        best: tuple[float, Path] | None = None
        try:
            for entry in self.folder.iterdir():
                try:
                    at = float(entry.name)
                except ValueError:
                    continue
                path = entry / self.file
                if path.is_symlink() or not path.is_file():
                    continue
                if best is None or at > best[0]:
                    best = (at, path)
        except OSError:
            return None
        return None if best is None else best[1]

    @property
    def still(self) -> bool:
        """It has not moved at all, as a flow rate that is given: nothing to wait for."""
        return not self.moved and self.rows >= 2 * self.window

    @property
    def settled(self) -> bool:
        if not self.moved or self.rows < 2 * self.window or len(self.values) <= self.window:
            return False
        last = list(self.values)[-self.window - 1 :]
        return max(last) - min(last) <= self.tolerance * abs(sum(last) / len(last))

    @property
    def swinging(self) -> bool:
        """It goes round and round a mean that no longer moves, and no wider than before."""
        length = STRETCH * self.window
        if not self.moved or self.rows < 2 * length + self.window or len(self.values) < 2 * length:
            return False
        values = list(self.values)
        before, after = values[:length], values[length:]
        mean_before, mean = sum(before) / length, sum(after) / length
        return (
            abs(mean - mean_before) <= self.tolerance * abs(mean)
            and max(after) - min(after) <= MAX_GROWTH * (max(before) - min(before))
            and _crossings(before, mean_before) >= MIN_CROSSINGS
            and _crossings(after, mean) >= MIN_CROSSINGS
        )


def _crossings(values: list[float], mean: float) -> int:
    """How often the values pass from one side of their mean to the other."""
    above = [value > mean for value in values]
    return sum(a != b for a, b in pairwise(above))


class _Residuals:
    """Each field's residual over the last two windows, to say whether they have stopped moving."""

    def __init__(self, window: int) -> None:
        self.window = window
        self.logs: dict[str, deque[float]] = {}

    def saw(self, residuals: dict[str, float]) -> None:
        for name, value in residuals.items():
            log = self.logs.setdefault(name, deque(maxlen=2 * self.window))
            log.append(math.log(value) if math.isfinite(value) and value > 0 else -700.0)

    def still(self, target: Callable[[str], float]) -> bool:
        """Every field is under its target, or has a mean that no longer moves."""
        return bool(self.logs) and all(
            self._still(list(log), target(name)) for name, log in self.logs.items()
        )

    def _still(self, log: list[float], target: float) -> bool:
        window = self.window
        if len(log) >= window and target > 0 and max(log[-window:]) < math.log(target):
            return True
        if len(log) < 2 * window:
            return False
        moved = (sum(log[window:]) - sum(log[:window])) / window
        return abs(moved) <= math.log(RESIDUAL_BAND)


class MonitorWatch:
    """The stop rule of one solve step."""

    def __init__(self, job_dir: Path, params: dict[str, Any]) -> None:
        monitors = params.get("monitors")
        if not isinstance(monitors, list) or not 1 <= len(monitors) <= MAX_MONITORS:
            raise BadCriterion("stop needs a list of monitors")
        if params.get("rule", "any") not in ("any", "all", "watched"):
            raise BadCriterion("the stop rule is any, all or watched")
        self.job_dir = job_dir
        self.all = params.get("rule") == "all"
        self.watched = params.get("rule") == "watched"
        self.residual_target = float(params.get("residual_target", 0))
        #: The energy's own, where a flow waits for its solids; the others' when none is given.
        self.heat_target = float(params.get("heat_target") or self.residual_target)
        self._monitors = [_Watched(job_dir, m) for m in monitors if isinstance(m, dict)]
        if not self._monitors:
            raise BadCriterion("stop needs a list of monitors")
        self._residuals = _Residuals(max(m.window for m in self._monitors))

    def saw(self, residuals: dict[str, float]) -> None:
        """One iteration's residuals; called for every one, where `check` may skip some."""
        self._residuals.saw(residuals)

    def _target(self, residual: str) -> float:
        """A residual's target; ``water.e`` and ``steel.h`` are the energy of a region."""
        return (
            self.heat_target
            if residual.rsplit(".", maxsplit=1)[-1] in ("e", "h")
            else self.residual_target
        )

    def check(self, residuals: dict[str, float]) -> list[str]:
        """The monitors the run has converged on after this iteration; empty while it has not."""
        for monitor in self._monitors:
            monitor.read()
        settled = [m.name for m in self._monitors if m.settled or (self.watched and m.swinging)]
        if self.watched and not all(m.still or m.name in settled for m in self._monitors):
            return []
        if self.watched and not self._residuals.still(self._target):
            return []
        if not self.all:
            return settled
        if len(settled) < len(self._monitors):
            return []
        under = bool(residuals) and all(v < self._target(name) for name, v in residuals.items())
        return settled if under else []

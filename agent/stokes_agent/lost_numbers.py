"""Seeing in a solver's log that its numbers are lost (ADR-0024 addendum 2027-01-02).

**A solver does not stop on `nan`**: it prints it and goes on, and a linear solver that can no
longer converge takes its most sweeps every time. Measured on flow round a ball (2027-01-01): the
pressure became `nan` at iteration 223, and each iteration after it took 1,000 pressure sweeps, to
the end of the run. Nothing computed from such a field is a number again, so the supervisor ends
the step.

Watched beside the step's parser and not in it: a step without one (the start-up of natural
convection, a potential flow) can lose its numbers too. Standard library only.
"""

from __future__ import annotations

import re

#: `GAMG:  Solving for p, Initial residual = nan, Final residual = nan, No Iterations 1000`; the
#: region's name first in a multi-region run. Windows' C runtime also writes `-nan(ind)`.
_SOLVE = re.compile(
    r"^\s*(?:[A-Za-z]\w{0,31}\s+)?\S+:\s+Solving for ([\w().+*-]{1,64}), "
    r"Initial residual = (\S{1,32}), Final residual = (\S{1,32}), No Iterations"
)
_TIME = re.compile(r"^\s*Time = ([-0-9.eE+]{1,32})[A-Za-z]*\s*$")
_NOT_A_NUMBER = re.compile(r"^[-+]?(?:nan|inf)", re.IGNORECASE)
#: This many equations must say it: one line cut short or garbled does not end a run.
ENOUGH = 2


class NumberWatch:
    """Reads a step's log as it is written. ``lost`` is the error record once its numbers are."""

    def __init__(self) -> None:
        self._time = ""
        self._iteration = 0
        self._seen = 0
        self._first: dict[str, str] = {}
        self.lost: dict[str, str] | None = None

    def feed(self, lines: list[str]) -> None:
        """Take the lines in order; after the numbers are lost nothing more is read."""
        for line in lines:
            if self.lost is not None:
                return
            if "Time = " in line and (found := _TIME.match(line)) is not None:
                self._time = found.group(1)
                self._iteration += 1
            elif "Solving for" in line:
                self._solve(line)

    def _solve(self, line: str) -> None:
        found = _SOLVE.match(line)
        if found is None:
            return
        if not any(_NOT_A_NUMBER.match(word) for word in found.group(2, 3)):
            return
        if not self._seen:
            self._first = {
                "field": found.group(1),
                "time": self._time,
                "iteration": str(self._iteration),
            }
        self._seen += 1
        if self._seen < ENOUGH:
            return
        first = self._first
        self.lost = {
            "code": "agent.diverged",
            "message": f"the residual of {first['field']} was no longer a number in iteration "
            f"{first['iteration']} (time {first['time'] or '0'}), so the solver was stopped",
            **first,
        }

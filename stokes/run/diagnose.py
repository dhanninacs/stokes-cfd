"""Why a run diverged or stopped short, in plain words, and what can be changed about it.

Pure functions over what the run already left: its state and error, the residual history the agent
parsed, and the tail of its log. They name a cause only with evidence for it, which is returned, and
propose settings changes as the arguments of `solve.configure`, so a client offers each as one press
and the user's undo takes it back.

**How a divergence is recognised.** Any of: the solver stopped on a floating-point exception (its
words in the log, or the operating system's exit code); its residuals stopped being numbers; its
mass balance error grew a million times; it said a temperature went negative or could not be found
from the energy; or a steady residual grew, the last value at least ten times the smallest before it
and above 0.1. An initial residual is normalised to about 1 at the start, so 0.1 is a run that has
gone back to where it began.

**What is proposed.** Smaller under-relaxation starts from the classic SIMPLE pair, 0.3 for
pressure and 0.7 for momentum (Patankar, *Numerical Heat Transfer and Fluid Flow*, 1980; Ferziger
and Peric, *Computational Methods for Fluid Dynamics*), and goes 30 % lower each time from there; a
transient run halves its time step, which halves the Courant number. These are starting points, not
guarantees, and are to be checked by a person.

No first-order start is offered: no writer has such a setting (2026-12), and one that only looked
like it would change nothing.

Import rules: standard library only. Headless.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any

#: A residual that grew by this much from its smallest, and is above `HIGH`, is diverging.
GROWTH = 10.0
HIGH = 0.1
#: A continuity error this many times its smallest, and above 1, is a solution that is lost.
MASS_GROWTH = 1e6
#: Blocks at the start that are ignored: every residual jumps about there.
SETTLING = 5
#: One more step down, and the least factor proposed.
STEP = 0.7
LEAST = 0.1
#: What a first smaller choice goes to at most: the classic SIMPLE pair.
FIRST_PRESSURE = 0.3
FIRST_EQUATIONS = 0.7

DIVERGED = "diverged"
SHORT = "iteration_limit"
OTHER = "failed"
NOTHING = "none"

#: Floating-point faults as an exit code: POSIX SIGFPE (8, shown as 136 or -8) and Windows'
#: NTSTATUS 0xC000008D to 0xC0000093.
_EXIT_CODE = re.compile(r"exited (-?\d+)")
_FPE_CODES = frozenset({-8, 136, *range(0xC000008D, 0xC0000094)})

#: What the agent ends a step with once its residuals are not numbers (ADR-0024 addendum).
STOPPED_LOST = "agent.diverged"

_LOG_SIGNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"sigFpe|floating[- ]point exception", re.IGNORECASE),
        "the solver stopped on a number too large to compute with",
    ),
    (
        re.compile(r"negative initial temperature|negative temperature", re.IGNORECASE),
        "the temperature went below absolute zero",
    ),
    (
        re.compile(r"Maximum number of iterations exceeded"),
        "a temperature could not be found from the energy",
    ),
    (
        re.compile(r"residual = [-+]?(?:nan|inf)\b", re.IGNORECASE),
        "the solver's numbers stopped being numbers",
    ),
)


def growing(blocks: Sequence[dict[str, Any]]) -> tuple[str, float, float] | None:
    """`(field, smallest, last)` of the residual that grew the most, or None when none did."""
    worst: tuple[str, float, float] | None = None
    tail = blocks[SETTLING:]
    names = {str(name) for block in tail for name in block.get("residuals") or {}}
    for name in sorted(names):
        values = [
            float(v)
            for block in tail
            if isinstance(v := (block.get("residuals") or {}).get(name), int | float)
            and math.isfinite(v)
            and v > 0
        ]
        if len(values) < 3:
            continue
        low, last = min(values[:-1]), values[-1]
        if (
            last >= HIGH
            and last >= GROWTH * low
            and (worst is None or last / low > worst[2] / worst[1])
        ):
            worst = (name, low, last)
    return worst


def lost_numbers(blocks: Sequence[dict[str, Any]]) -> int | None:
    """How many iterations a run had when its residuals stopped being numbers, or None.

    The solver does not stop on `nan`: it prints it and goes on (measured 2026-12-15 on FoamWin 14,
    a transient duct at a Courant number of 200: `nan` from step 11, still solving 60 steps and four
    minutes later). Since 2027-01-02 the agent stops it; an older one on a host does not.
    The log parser keeps numbers only, so such an iteration is a block with no residual. Two in a
    row at the end, after ones that had them, is the sign."""

    def has(block: dict[str, Any]) -> bool:
        values = (block.get("residuals") or {}).values()
        return any(isinstance(v, int | float) and math.isfinite(v) for v in values)

    kept = len(blocks)
    while kept and not has(blocks[kept - 1]):
        kept -= 1
    return kept if kept and len(blocks) - kept >= 2 else None


def mass_lost(blocks: Sequence[dict[str, Any]]) -> tuple[float, float] | None:
    """`(smallest, last)` continuity error when it has grown out of all proportion, or None.

    **The initial residuals can look ordinary in a solution that is lost**: they are normalised by
    the field's own size. Measured (2026-12-15, FoamWin 14, `of14.fluid` unrelaxed): every residual
    under 1 with a local continuity error of 1e58. The error's scale depends on the case (a steady
    run's `deltaT` is 1), so it is judged by its growth."""
    errors = [
        float(v)
        for block in blocks
        if isinstance(v := (block.get("continuity") or {}).get("local"), int | float)
        and math.isfinite(v)
        and v > 0
    ]
    if len(errors) < 3:
        return None
    low, last = min(errors[:-1]), errors[-1]
    return (low, last) if last > 1 and last >= MASS_GROWTH * low else None


def lost(blocks: Sequence[dict[str, Any]]) -> bool:
    """Whether a solution is beyond saving while it still runs: no numbers, or no mass balance."""
    return lost_numbers(blocks) is not None or mass_lost(blocks) is not None


def log_sign(lines: Sequence[str]) -> str:
    """The first sign of divergence the log's tail shows, in words; "" for none."""
    for pattern, words in _LOG_SIGNS:
        if any(pattern.search(line) for line in lines):
            return words
    return ""


def fault_code(error: str) -> bool:
    """Whether the record's error is a step that ended on a floating-point fault."""
    found = _EXIT_CODE.search(error)
    return found is not None and int(found.group(1)) in _FPE_CODES


def fatal_line(lines: Sequence[str]) -> str:
    """What the log says under its `FOAM FATAL` heading, as one line, or "".

    The first two paragraphs: OpenFOAM breaks its sentences over several lines, and the first
    often only names what the second explains. Where it was raised is not for the reader."""
    for index, line in enumerate(lines):
        if "FOAM FATAL" not in line:
            continue
        paragraphs: list[list[str]] = [[]]
        for later in lines[index + 1 : index + 16]:
            words = later.strip()
            if words.startswith(("From ", "file: ", "in file ", "FOAM exiting", "FOAM aborting")):
                break
            if words:
                paragraphs[-1].append(words)
            elif paragraphs[-1]:
                paragraphs.append([])
        return " ".join(" ".join(p) for p in paragraphs[:2] if p)[:400]
    return ""


def diagnose(
    *,
    state: str,
    error: str,
    blocks: Sequence[dict[str, Any]],
    lines: Sequence[str],
    transient: bool = False,
) -> dict[str, Any]:
    """`{cause, diverged, message, evidence: [..]}` for a run that has ended.

    Lost numbers are a divergence however the run ended: a transient one reaches its end time on
    `nan` and is recorded as finished. A transient run's residuals are each step's own and rise and
    fall with the flow, so their growth is not read as one."""
    ended = lost_numbers(blocks)
    mass = mass_lost(blocks)
    if state not in ("failed", "done_unconverged") and ended is None and mass is None:
        return {"cause": NOTHING, "diverged": False, "message": "", "evidence": []}
    evidence: list[str] = []
    grew = None if transient else growing(blocks[:ended])
    if grew is not None:
        evidence.append(f"the {grew[0]} residual rose from {grew[1]:.1e} to {grew[2]:.1e}")
    if mass is not None:
        evidence.append(f"the mass balance error rose from {mass[0]:.1e} to {mass[1]:.1e}")
    said = log_sign(lines)
    if not said and (ended is not None or error.startswith(STOPPED_LOST)):
        said = "the solver's numbers stopped being numbers"
    if not said and fault_code(error):
        said = _LOG_SIGNS[0][1]
    if said:
        evidence.append(said)
    if evidence:
        after = len(blocks) if ended is None else ended
        unit = "step" if transient else "iteration"
        where = f" after {after} {unit}{'' if after == 1 else 's'}" if after else ""
        return {
            "cause": DIVERGED,
            "diverged": True,
            "message": f"The solution blew up{where}: each step made the error larger.",
            "evidence": evidence,
        }
    if state == "done_unconverged":
        return {
            "cause": SHORT,
            "diverged": False,
            "message": "The run stopped at its limit with the residuals above the target.",
            "evidence": [],
        }
    said = fatal_line(lines)
    return {
        "cause": OTHER,
        "diverged": False,
        "message": said or error,
        "evidence": [said] if said else [],
    }


def smaller_factors(current: dict[str, float]) -> dict[str, float]:
    """Each factor one step smaller, or {} when every one is already at the least.

    ``current`` is what the run used: the user's factor, or the engine's own."""
    out: dict[str, float] = {}
    for name, value in current.items():
        first = FIRST_PRESSURE if name == "relax_pressure" else FIRST_EQUATIONS
        wanted = first if value > first else round(value * STEP, 2)
        wanted = max(LEAST, wanted)
        if wanted < value:
            out[name] = wanted
    return out

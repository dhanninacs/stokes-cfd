"""Where a steady run's linear solvers stop, from the residual target the run is asked to reach.

An equation whose residual is already below its solver's tolerance is not solved at all, and a
solver that stops early leaves an error the next equation reads. Both end in the same way: the
residuals hover above the target and the run goes on to its last iteration.
"""

from __future__ import annotations

from stokes.compile.snapshot import SolveSnapshot

#: Of the residual target: where the solvers stop.
#: With the tutorial's 1e-5 and a target of 1e-6 the velocity stood still before the target: a
#: lid-driven cavity took 6000 iterations without converging, and 447 with this (2027-01-01).
TRANSPORT_SHARE = 0.1

#: The thermal engine's pressure. Its residual is small beside a large pressure drop while its
#: gradient still moves the slow parts of the flow: a duct with a porous block hovered at 1-3e-6
#: for 1000 iterations at a tenth of a 1e-6 target, and converged in 123 at a hundredth
#: (2027-01-02). The flow solver needs no such thing: 140 iterations at a tenth, 164 at a
#: hundredth.
PRESSURE_SHARE = 0.01

#: What round-off allows.
LEAST = 1e-10


def linear_tolerance(target: float, usual: float, share: float = TRANSPORT_SHARE) -> float:
    """``share`` of the residual target, or ``usual`` when that is lower."""
    return min(usual, max(float(f"{target * share:.3g}"), LEAST))


def pressure_tolerance(snap: SolveSnapshot, usual: float) -> float:
    """The thermal engine's pressure solver's; a physical-time run keeps its usual one."""
    return (
        usual if snap.transient else linear_tolerance(snap.residual_target, usual, PRESSURE_SHARE)
    )

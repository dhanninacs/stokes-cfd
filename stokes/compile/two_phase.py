"""Two immiscible fluids and how they start, as plain immutable records (ADR-0059).

`SolveSnapshot.two_phase` carries one `TwoPhaseCase` for the `of14.incompressibleVoF` engine (and
its GPU twin, `gpu.vof`) and None for every other, and then it is out of the run basis.
`stokes.run.two_phase` builds it from the model; `stokes.compile.of14.vof` writes it.

**The heavier fluid is OpenFOAM's first phase**, always named `heavy`, and the lighter one `light`:
the names are the writer's, so the phase fraction field is `alpha.heavy` whatever the materials are
called, a renamed material leaves the run valid, and a name from a project file never reaches a
dictionary. `label` is the name a person reads.

Standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass

Vec = tuple[float, float, float]

#: The engine that solves them: `foamRun -solver incompressibleVoF`.
ENGINE = "of14.incompressibleVoF"
#: The same case run by gpuVoFFoam on one GPU (ADR-0062 M4; `stokes.compile.of14.gpu_vof`).
GPU_ENGINE = "gpu.vof"
#: The engines that solve two fluids: every one takes a `TwoPhaseCase`.
ENGINES: tuple[str, ...] = (ENGINE, GPU_ENGINE)
#: The condition kinds the writer has. Not here, so refused by name: a mass-flow outlet and the
#: device pair (`flowRateOutletVelocity` fixes a flow of the mixture, whose density at the opening
#: is part of the answer).
KINDS: tuple[str, ...] = (
    "velocity_inlet",
    "mass_flow_inlet",
    "volume_flow_inlet",
    "pressure_inlet",
    "pressure_outlet",
    "wall",
    "slip_wall",
    "symmetry",
    "unassigned",
    "empty",
    "wedge",
)

#: The kinds gpuVoFFoam has conditions for (`stokes.compile.of14.gpu_vof`): walls, openings, and
#: a 2D case's front and back.
GPU_KINDS: tuple[str, ...] = ("pressure_outlet", "pressure_inlet", "wall", "unassigned", "empty")

#: The phases as OpenFOAM names them, the heavier first (`alpha1` is its fraction).
HEAVY = "heavy"
LIGHT = "light"
#: The phase fraction the solver carries: the heavier fluid's share of a cell, 0 to 1.
ALPHA = f"alpha.{HEAVY}"
#: The heavier fluid's volume flux through every face, m3/s (the solver's own, `alphaPhi.<phase>`).
ALPHA_FLUX = f"alphaPhi.{HEAVY}"

#: What is filled at the start: everything below a level, inside a shape, inside a body, or nothing.
FILL_SHAPES: tuple[str, ...] = ("level", "box", "sphere", "cylinder", "body", "none")


@dataclass(frozen=True)
class PhaseFluid:
    """One of the two fluids, at its material's reference temperature, in SI."""

    #: The material's name: for people, never for a dictionary, and out of the run basis.
    label: str
    #: kg/m3.
    rho: float
    #: Dynamic viscosity, Pa s.
    mu: float


@dataclass(frozen=True)
class Fill:
    """Where one fluid is at time zero; the other fills the rest.

    ``shape`` is one of `FILL_SHAPES`. ``level`` is the height of the surface, metres along the
    direction against gravity from the origin. ``surface`` is the closed surface of a body as ASCII
    STL text.
    """

    shape: str
    level: float = 0.0
    low: Vec = (0.0, 0.0, 0.0)
    high: Vec = (0.0, 0.0, 0.0)
    centre: Vec = (0.0, 0.0, 0.0)
    point1: Vec = (0.0, 0.0, 0.0)
    point2: Vec = (0.0, 0.0, 0.0)
    radius: float = 0.0
    surface: str = ""
    #: The fluid inside the shape: `HEAVY` or `LIGHT`.
    inside: str = HEAVY


@dataclass(frozen=True)
class TwoPhaseCase:
    """Two fluids that do not mix, and the surface between them."""

    heavy: PhaseFluid
    light: PhaseFluid
    #: Surface tension between them, N/m.
    sigma: float
    #: m/s2. Kept here because the snapshot's own gravity belongs to the energy equation.
    gravity: Vec
    fill: Fill
    #: The largest Courant number in the cells near the surface (`maxAlphaCo`).
    max_interface_courant: float = 0.5
    #: s: the explicit surface tension's own limit on the adaptive step; 0 for none
    #: (`stokes.run.two_phase.capillary_step`).
    max_delta_t: float = 0.0

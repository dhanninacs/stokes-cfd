"""D3Q19 constants and the scaling between SI and lattice units (ADR-0047 decision 5).

A lattice step moves information one cell, so the cell size ``dx`` and the step ``dt`` fix every
conversion: a velocity is ``u_lattice * dx / dt``, a kinematic viscosity ``nu_lattice * dx**2 /
dt``, and a kinematic pressure ``(rho - 1) / 3 * (dx / dt)**2`` (the lattice's speed of sound is
``1 / sqrt(3)``). ``dt`` is chosen so that the fastest inlet moves ``u_lattice`` cells per step:
small enough for the lattice's weak compressibility, large enough for the relaxation time ``tau``
to stay away from its stability limit.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from stokes.fast.errors import FastInvalid, FastTooFast

Q = 19

#: Lattice velocities: rest, the six axis directions, then the twelve edge diagonals.
CX = (0, 1, -1, 0, 0, 0, 0, 1, -1, 1, -1, 1, -1, 1, -1, 0, 0, 0, 0)
CY = (0, 0, 0, 1, -1, 0, 0, 1, -1, -1, 1, 0, 0, 0, 0, 1, -1, 1, -1)
CZ = (0, 0, 0, 0, 0, 1, -1, 0, 0, 0, 0, 1, -1, -1, 1, 1, -1, -1, 1)
#: The direction opposite each one.
OPP = (0, 2, 1, 4, 3, 6, 5, 8, 7, 10, 9, 12, 11, 14, 13, 16, 15, 18, 17)
#: The weights: 1/3 at rest, 1/18 along the axes, 1/36 on the diagonals.
W = (1 / 3, *(1 / 18,) * 6, *(1 / 36,) * 12)

#: The two-relaxation-time collision's magic parameter. 3/16 puts bounce-back walls exactly half
#: way whatever the viscosity, which a laminar preview wants (fRe within 0.1 % on the square duct).
#: The turbulent preview does not use it: its collision is the regularised one (the step shader).
MAGIC = 3.0 / 16.0


#: The lattice speed of the fastest inlet by default, and the one used for a restrictive core.
SPEED = 0.05
SPEED_RESTRICTIVE = 0.02
#: The slowest lattice speed a restrictive core is given.
SPEED_MIN = 0.004
#: **The largest lattice viscosity** (a relaxation time of 1). A slow, viscous flow at the default
#: lattice speed would have a relaxation time far above 1 and a pressure drop of the order of the
#: lattice's own density: measured on a square duct at a cell Reynolds number of 0.016 (2026-11-22),
#: tau was 10.1, the density reached the guard's cap of 2 and a fifth of the flow got through. Below
#: a cell Reynolds number of ``SPEED / NU_LATTICE_MAX`` (0.3) the lattice speed is lowered to hold
#: this viscosity instead (diffusive scaling).
NU_LATTICE_MAX = 1.0 / 6.0
#: **Stability is set by the cell Reynolds number** ``U dx / nu``, which the lattice speed does not
#: change (it scales the lattice velocity and viscosity alike). Measured on a square duct
#: (2026-11-21): stable and within 1.5 % of fRe = 14.227 at 3.1, stable at 6.3, unstable at 15.6. Up
#: to ``RE_CELL_LAMINAR`` the lattice runs as it is; above it a Smagorinsky subgrid viscosity (LES)
#: keeps it stable, as a turbulent preview; above ``RE_CELL_MAX`` the cells are refused as coarse.
RE_CELL_LAMINAR = 8.0
RE_CELL_MAX = 200.0
#: The Smagorinsky constant of the LES, and the factor ``18 sqrt(2) Cs^2`` the shader takes.
SMAGORINSKY = 0.17
SMAGORINSKY_FACTOR = 18.0 * math.sqrt(2.0) * SMAGORINSKY * SMAGORINSKY
#: The turbulent preview's closures, as the shader numbers them.
CLOSURES = {"smagorinsky": 0, "shear_improved": 1, "wale": 2, "vreman": 3, "spalart_allmaras": 4}
#: The RANS closure beside the LES ones (ADR-0047 addendum 8, decision 38): it shares the one
#: ``turbulence`` option, the lattice's turbulent branch and the wall model; what differs is that
#: its eddy viscosity is a transported field (``stokes.fast.device.Lattice``'s ``chi``) and not a
#: local function of the populations or the velocity gradient.
SPALART_ALLMARAS = "spalart_allmaras"
#: **The WALE constant**, for the model in the form used here, ``nu_t = (Cw D)^2 Dw(u)`` with
#: ``Dw`` the operator of Nicoud and Ducros (1999, their equation 13) and ``D`` the cell: 0.5.
#: Read in Baya Toda, Cabrit, Balarac, Bose, Lee, Choi and Nicoud, "A subgrid-scale model based
#: on singular values for LES in complex geometries", Center for Turbulence Research, Summer
#: Program 2010, table 1, which gives ``Cw ~ 0.50`` beside ``Cs ~ 0.18`` and ``Cv ~ 0.28`` as the
#: values Nicoud and Ducros and Vreman recommend, in this same form (Nicoud is an author of
#: both). The 1999 paper itself could not be opened, so its calibration (often quoted as
#: ``Cw^2 ~ 10.6 Cs^2``, which would give 0.55 to 0.59) is not what this rests on; the same table's
#: own estimate from random velocity gradients is 0.63. Other codes' constants are for other
#: forms (OpenFOAM's 0.325 sits in a k-equation form) and do not transfer. Measured here
#: (ADR-0047 addendum 4): between 0.5 and 0.6 a turbulent duct's pressure drop moves 3 %, and
#: a laminar one's friction not at all.
WALE = 0.5
#: **Vreman's constant** (Vreman 2004): 2.5 times the square of the Smagorinsky constant, 0.072
#: here; the table above has ``Cv ~ 0.28`` in the form ``(Cv D)^2``, which is 0.078.
VREMAN = 2.5 * SMAGORINSKY * SMAGORINSKY
#: Lattice steps the shear-improved closure's running mean of the stress spans.
MEAN_STEPS = 2000.0
#: **Which closure a turbulent preview takes by itself.** Up to this cell Reynolds number the
#: shear-improved one: a duct that is laminar in truth reads fRe +2.3 % with it (Re 300, the
#: entrance's share) where plain Smagorinsky read +7.4 %, and a pipe -0.1 % where it read
#: +5.1 %. Above it plain Smagorinsky, which is the smoother of the two: at 62 to 195 the
#: shear-improved flow rate wanders 7 to 9 % along a duct against 1.3 % (measured 2026-11-22).
RE_CELL_SHEAR_IMPROVED = 30.0
#: **The wall model** (ADR-0047 addendum 6, decision 37): with the turbulent preview on, ``auto``
#: and ``spalding`` give every wall cell Spalding's formula; ``off`` none. There is no switch by
#: ``y+`` and no laminar and turbulent wall result to choose between: in the viscous sublayer the
#: formula returns ``u+ = y+``, so the effective viscosity there is the molecular one. ``auto``
#: differs from ``spalding`` only in that a run that ran away drops it (decision 36).
AUTO = "auto"
WALL_MODELS = (AUTO, "off", "spalding")
#: **Spalding's law of the wall** (Spalding 1961, "A single formula for the law of the wall", J.
#: Appl. Mech. 28, not read): ``y+ = u+ + exp(-kB) (exp(k u+) - 1 - k u+ - (k u+)^2 / 2 - (k u+)^3
#: / 6)``, with von Karman's constant and the log law's additive constant. Read in Cengel and
#: Cimbala, Fluid Mechanics, equation 10-85 (PDF page 607, book page 580), which gives ``k`` as
#: 0.40 to 0.41 and ``B`` as 5.0 to 5.5 for the log law; 0.41 and 5.2 lie inside
#: those ranges and are the choice made here.
KAPPA = 0.41
SPALDING_B = 5.2
#: Newton steps the shader takes to invert the law (the numpy twin takes the same number).
SPALDING_STEPS = 8
#: The largest ``u+`` the inversion considers: ``exp(k u+)`` stays finite in 32 bits.
SPALDING_U_MAX = 60.0
#: **The standard Spalart-Allmaras model** (Spalart and Allmaras 1994, La Recherche Aerospatiale 1,
#: not read), in the form and with the constants printed as equations 4.24 to 4.30 of Wilcox,
#: Turbulence Modeling for CFD, 3rd edition (read, PDF page 136 of the local corpus): no trip term
#: (``ft2`` is absent, which is what the NASA Turbulence Modeling Resource calls SA-noft2; its page
#: could not be opened, a certificate error), the vorticity as the deformation measure.
#: ``Dn/Dt = cb1 S~ n - cw1 fw (n / d)^2 + (1 / sigma) (div((nu + n) grad n) + cb2 |grad n|^2)``,
#: ``nu_t = n fv1``, ``chi = n / nu``, ``fv1 = chi^3 / (chi^3 + cv1^3)``, ``fv2 = 1 - chi / (1 +
#: chi fv1)``, ``S~ = S + n fv2 / (kappa^2 d^2)``, ``r = n / (S~ kappa^2 d^2)``,
#: ``g = r + cw2 (r^6 - r)``, ``fw = g ((1 + cw3^6) / (g^6 + cw3^6))^(1/6)``,
#: ``cw1 = cb1 / kappa^2 + (1 + cb2) / sigma``.
SA_CB1 = 0.1355
SA_CB2 = 0.622
SA_SIGMA = 2.0 / 3.0
SA_CV1 = 7.1
SA_CW2 = 0.3
SA_CW3 = 2.0
SA_KAPPA = 0.41
SA_CW1 = SA_CB1 / (SA_KAPPA * SA_KAPPA) + (1.0 + SA_CB2) / SA_SIGMA
#: **The inlet's and the start's value of chi = n / nu**: 3, the low end of the 3 to 5 the NASA
#: Turbulence Modeling Resource recommends for a free stream (recalled, its page not read). The
#: lattice stores ``chi - SA_CHI_IN`` so that a buffer cleared to zero is the start state.
SA_CHI_IN = 3.0
#: **The limiter on S~**, ``S~ >= SA_STILDA_MIN S``: ``fv2`` goes negative at chi of a few, and a
#: vorticity of zero in a core makes r blow up. 0.3 is the common implementations' limit (recalled
#: from them, not read in a paper here, and our own protection against a negative source).
SA_STILDA_MIN = 0.3
#: ``r`` is held at most 10 (as every implementation does), and the production's rate of growth
#: ``S~`` (per lattice step) at most ``SA_S_MAX``: past it the explicit step would overshoot.
SA_R_MAX = 10.0
SA_S_MAX = 0.5
#: **The explicit step's stability, measured by construction.** The diffusion ``(nu + n) / sigma``
#: in six directions is stable to a coefficient of 1/6 per direction, i.e. ``nu + n <= 1/9`` in
#: lattice units; ``n`` is held at most ``SA_NU_MAX`` (0.04, with the relaxation time at most about
#: 0.62 from it). The destruction, stiff where ``n / d^2`` is large, is treated implicitly.
SA_NU_MAX = 0.04
#: The wall distance floor, in cells: a cell centre never lies on the wall.
SA_DISTANCE_MIN = 0.02
#: **The turbulent Prandtl number** of the eddy diffusivity the temperature takes with the model
#: (``alpha_t = nu_t / Pr_t``): 0.85, the usual default of Reynolds-analogy treatments (Fluent's,
#: recalled; its theory guide section 4.2.8 states the analogy, the number is not in the text read).
PRANDTL_TURBULENT = 0.85
#: The largest lattice diffusivity of the temperature's explicit step (stable to 1/6), which
#: a solid is given whatever its own: only its conductivity matters once the field is steady.
DIFFUSIVITY_LATTICE_MAX = 1.0 / 8.0
#: The most steps a reacting case's mixture fraction takes in one lattice step (``Scaling.
#: scalar_steps``): past it the lattice speed is lowered again.
SCALAR_STEPS_MAX = 16


@dataclass(frozen=True)
class Scaling:
    """How SI and lattice units relate for one grid and one flow."""

    dx: float
    """Cell size, m."""
    dt: float
    """Time step, s."""
    nu: float
    """Kinematic viscosity, m2/s."""
    les: bool = False
    """True when the cell Reynolds number needs the Smagorinsky model."""
    inlet_lattice_speed: float = SPEED
    """The fastest inlet's speed in lattice units (cells per step)."""
    closure: str = "smagorinsky"
    """The turbulent preview's closure: a key of ``CLOSURES``."""
    reynolds: float = 0.0
    """The largest cell Reynolds number of the fluid zones."""
    wall_model: str = "off"
    """The wall model in force: ``off`` or ``spalding`` (never on a laminar lattice)."""

    depth: float = 0.0
    """A 2D case's thickness across its plane, m (``stokes.fast.grid.Grid.depth``); 0 in 3D."""
    scalar_steps: int = 1
    """The scalar's steps in one lattice step, each of ``dt / scalar_steps`` (a reacting case's
    mixture fraction, ``scaling_for``'s ``substep``); 1 elsewhere."""

    @property
    def face(self) -> float:
        """The area of a cell's face that a flow through a port crosses, m2: ``dx`` squared, or
        in a 2D case ``dx`` times the slab's depth (the one cell stands for the whole depth)."""
        return self.dx * (self.depth if self.depth > 0.0 else self.dx)

    def rates(self, nu: float) -> tuple[float, float]:
        """The symmetric and antisymmetric relaxation rates of a fluid of viscosity ``nu``."""
        relax = 3.0 * nu * self.dt / (self.dx * self.dx)
        return 1.0 / (relax + 0.5), 1.0 / (MAGIC / relax + 0.5)

    @property
    def speed(self) -> float:
        """A lattice velocity of 1 in m/s: ``dx / dt``."""
        return self.dx / self.dt

    @property
    def nu_lattice(self) -> float:
        return self.nu * self.dt / (self.dx * self.dx)

    @property
    def tau(self) -> float:
        return 3.0 * self.nu_lattice + 0.5

    @property
    def omega_plus(self) -> float:
        """The symmetric relaxation rate, 1 / tau."""
        return 1.0 / self.tau

    @property
    def omega_minus(self) -> float:
        """The antisymmetric rate of the laminar collision, from the magic parameter."""
        return 1.0 / (MAGIC / (self.tau - 0.5) + 0.5)

    def to_lattice(self, velocity: float) -> float:
        return velocity / self.speed

    def to_si(self, velocity: float) -> float:
        return velocity * self.speed

    def pressure(self, density: float) -> float:
        """The kinematic pressure (m2/s2) of a lattice density, relative to density 1."""
        return (density - 1.0) / 3.0 * self.speed * self.speed

    def density(self, pressure: float) -> float:
        """The lattice density of a kinematic pressure (m2/s2), relative to pressure 0."""
        return 1.0 + 3.0 * pressure / (self.speed * self.speed)


def scaling_for(
    dx: float,
    fastest: float,
    nu: float,
    speed: float = SPEED,
    les: bool = False,
    closure: str | None = None,
    zones: Sequence[tuple[float, float]] = (),
    diffusivity: float = 0.0,
    wall_model: str = AUTO,
    substep: bool = False,
) -> Scaling:
    """The scaling that moves the fastest inlet ``speed`` cells per step (fewer in a viscous flow:
    ``NU_LATTICE_MAX``), with the LES switched on
    above ``RE_CELL_LAMINAR`` (or always, with ``les``: the flow sped up somewhere past what the
    inlet says); ``FastTooFast`` above ``RE_CELL_MAX``. ``wall_model`` (``WALL_MODELS``) is in force
    only with the LES: a laminar lattice resolves its walls and keeps them exact."""
    for name, value in (("cell size", dx), ("inlet speed", fastest), ("viscosity", nu)):
        if not (math.isfinite(value) and value > 0.0):
            raise FastInvalid(f"the {name} must be positive; got {value}", details={name: value})
    # Every fluid zone as (its fastest inlet, its viscosity): the cell Reynolds number is the
    # largest of theirs, the lattice viscosity that is capped the most viscous one's, and
    # ``fastest`` the fastest inlet of them all.
    flows = [(u, v) for u, v in zones if v > 0.0] or [(fastest, nu)]
    fastest = max(fastest, *(u for u, _ in flows))
    reynolds = max(cell_reynolds(dx, u, v) for u, v in flows)
    stiffest = max(v for _, v in flows)
    if reynolds > RE_CELL_MAX:
        raise FastTooFast(
            "the flow is too fast for these cells even as a turbulent preview: raise the fidelity, "
            "or lower the inlet speed "
            f"(cell Reynolds number {reynolds:.3g}, at most {RE_CELL_MAX:g})",
            details={"cell_reynolds": reynolds, "max": RE_CELL_MAX},
        )
    speed = min(speed, cell_reynolds(dx, fastest, stiffest) * NU_LATTICE_MAX)
    scalar_steps = 1
    if diffusivity > 0.0:
        # A fluid that conducts faster than the temperature's explicit step allows (a liquid
        # metal, a slow gas) lowers the lattice speed the same way. **With ``substep`` (a reacting
        # case's mixture fraction) the scalar takes several steps of its own instead**, up to
        # ``SCALAR_STEPS_MAX``: a flame's hot gas diffuses ten times faster than its streams, and
        # a lattice slowed for it sits near tau's limit (0.505 in a 60 mm hydrogen counter-flow,
        # whose flow then never settled; ADR-0047 decision 40).
        fit = fastest * dx / diffusivity * DIFFUSIVITY_LATTICE_MAX
        if substep:
            speed = min(speed, fit * SCALAR_STEPS_MAX)
            scalar_steps = max(1, math.ceil(speed / fit - 1e-9))
        else:
            speed = min(speed, fit)
    if closure is None:
        closure = "shear_improved" if reynolds <= RE_CELL_SHEAR_IMPROVED else "smagorinsky"
    if closure not in CLOSURES:
        raise FastInvalid(
            f"the turbulence closure is one of {sorted(CLOSURES)}; got {closure!r}",
            details={"closure": closure},
        )
    if wall_model not in WALL_MODELS:
        raise FastInvalid(
            f"the wall model is one of {list(WALL_MODELS)}; got {wall_model!r}",
            details={"wall_model": wall_model},
        )
    turbulent = les or reynolds > RE_CELL_LAMINAR
    return Scaling(
        dx=dx,
        dt=speed * dx / fastest,
        nu=nu,
        les=turbulent,
        inlet_lattice_speed=speed,
        closure=closure,
        reynolds=reynolds,
        wall_model="off" if wall_model == "off" or not turbulent else "spalding",
        scalar_steps=scalar_steps,
    )


def closure_constant(closure: str) -> float:
    """What the step shader takes as ``smag`` for a closure: ``18 sqrt(2) Cs^2`` for the two that
    read the stress from the populations, the model's own constant for WALE and Vreman."""
    if closure == "wale":
        return WALE * WALE
    if closure == "vreman":
        return VREMAN
    if closure == SPALART_ALLMARAS:
        return 1.0  # any positive number: it only switches the turbulent branch on
    return SMAGORINSKY_FACTOR


def eddy_viscosity(closure: str, gradient: NDArray[np.float64]) -> float:
    """The lattice eddy viscosity WALE or Vreman gives a velocity gradient (``gradient[i, j]`` is
    the derivative of velocity component ``i`` along axis ``j``, per cell and step).

    The arithmetic of ``stokes.fast.kernel``'s ``nutOf`` in numpy, so the formulas are tested
    without a GPU: the gradient is scaled to unit size first, as there.

    WALE: ``(Cw)^2 (Sd:Sd)^(3/2) / ((S:S)^(5/2) + (Sd:Sd)^(5/4))`` with ``S`` the strain rate and
    ``Sd`` the traceless symmetric part of the gradient's square. Vreman: ``c sqrt(B / (a:a))``
    with ``a`` the gradient's transpose, ``b = a^T a`` and ``B`` the sum of ``b``'s three principal
    2 x 2 minors. Both vanish in a pure shear.
    """
    if closure not in ("wale", "vreman"):
        raise FastInvalid(
            f"only wale and vreman take a velocity gradient; got {closure!r}",
            details={"closure": closure},
        )
    g = np.asarray(gradient, dtype=np.float64)
    size = float(np.sum(g * g))
    if size < 1e-30:
        return 0.0
    norm = math.sqrt(size)
    h = g / norm
    if closure == "wale":
        square = h @ h
        deviator = 0.5 * (square + square.T) - np.trace(square) / 3.0 * np.eye(3)
        strain = 0.5 * (h + h.T)
        a = float(np.sum(deviator * deviator))
        b = float(np.sum(strain * strain))
        den = b**2.5 + a**1.25
        return 0.0 if den < 1e-30 else closure_constant(closure) * norm * a**1.5 / den
    b_ = h @ h.T
    minors = (
        b_[0, 0] * b_[1, 1]
        - b_[0, 1] ** 2
        + b_[0, 0] * b_[2, 2]
        - b_[0, 2] ** 2
        + b_[1, 1] * b_[2, 2]
        - b_[1, 2] ** 2
    )
    return closure_constant(closure) * norm * math.sqrt(max(float(minors), 0.0))


def spalding_yplus(u_plus: float) -> float:
    """``y+`` of Spalding's law at ``u+``: ``u+ + exp(-kB) (exp(k u+) - 1 - k u+ - (k u+)^2 / 2 -
    (k u+)^3 / 6)``. It runs from the viscous sublayer (``y+ = u+``) through the log layer."""
    return _spalding(u_plus)[0]


def _spalding(u_plus: float) -> tuple[float, float]:
    """The law's ``y+`` and its derivative with respect to ``u+``. The cubic's remainder is summed
    as a series below ``k u+`` of 0.5, where the difference of exponentials loses its digits."""
    x = KAPPA * u_plus
    if x < 0.5:
        rest = x**4 / 24.0 * (1.0 + x / 5.0 + x * x / 30.0 + x**3 / 210.0)
        slope = x**3 / 6.0 * (1.0 + x / 4.0 + x * x / 20.0 + x**3 / 120.0)
    else:
        e = math.exp(x)
        rest = e - 1.0 - x - 0.5 * x * x - x**3 / 6.0
        slope = e - 1.0 - x - 0.5 * x * x
    damp = math.exp(-KAPPA * SPALDING_B)
    return u_plus + damp * rest, 1.0 + damp * KAPPA * slope


def spalding_uplus(reynolds_y: float) -> float:
    """``u+`` of Spalding's law for a wall cell whose velocity ``u`` at the distance ``y`` has
    ``u y / nu = reynolds_y`` (``= u+ y+``, which needs no friction velocity to be known).

    The arithmetic of ``stokes.fast.kernel``'s ``spaldingUplus`` in numpy, so the inversion is
    tested without a GPU: Newton's method on ``u+ y+(u+) - reynolds_y``, which is convex and
    increasing in ``u+``, so from a start at or past the root it comes down monotonically. The
    start is ``sqrt(reynolds_y)`` (the sublayer's answer, always past the root, since ``y+ >= u+``)
    and, above 30, the log law's by three fixed-point steps if that is smaller.
    """
    if not (math.isfinite(reynolds_y) and reynolds_y > 0.0):
        return 0.0
    u = math.sqrt(reynolds_y)
    if reynolds_y > 30.0:
        log_u = 12.0
        for _ in range(3):
            log_u = min(
                max(
                    math.log(max(reynolds_y / log_u * math.exp(KAPPA * SPALDING_B), 1.0)) / KAPPA,
                    1.0,
                ),
                40.0,
            )
        u = min(u, log_u)
    for _ in range(SPALDING_STEPS):
        y, slope = _spalding(u)
        u = min(max(u - (u * y - reynolds_y) / (y + u * slope), 1e-6), SPALDING_U_MAX)
    return u


def wall_viscosity_ratio(reynolds_y: float) -> float:
    """The effective viscosity over the molecular one that makes the wall cell's stress the law's:
    ``nu_eff = u_tau^2 y / u``, so ``nu_eff / nu = (u y / nu) / u+^2``; at least 1."""
    u_plus = spalding_uplus(reynolds_y)
    return 1.0 if u_plus <= 0.0 else max(reynolds_y / (u_plus * u_plus), 1.0)


def sa_fv1(chi: float) -> float:
    """The viscous damping ``chi^3 / (chi^3 + cv1^3)`` of the eddy viscosity ``nu_t = n fv1``."""
    c3 = chi**3
    return c3 / (c3 + SA_CV1**3)


def sa_fv2(chi: float) -> float:
    """``1 - chi / (1 + chi fv1)``: the correction of the modified vorticity."""
    return 1.0 - chi / (1.0 + chi * sa_fv1(chi))


def sa_fw(r: float) -> float:
    """The wall-destruction function ``g ((1 + cw3^6) / (g^6 + cw3^6))^(1/6)``, ``g = r + cw2
    (r^6 - r)``; 1 at ``r = 1`` (the log layer's balance)."""
    g = r + SA_CW2 * (r**6 - r)
    return g * math.pow((1.0 + SA_CW3**6) / (g**6 + SA_CW3**6), 1.0 / 6.0)


def sa_terms(n: float, nu: float, vorticity: float, d: float) -> tuple[float, float]:
    """The model's two local sources at a cell, ``(production, destruction rate)``: ``cb1 S~ n``
    and ``cw1 fw n / d^2`` (the destruction is the rate times ``n``), for the transported ``n``,
    the molecular ``nu``, the vorticity's magnitude and the wall distance ``d`` (any one unit of
    length and time). The arithmetic of ``stokes.fast.kernel``'s ``saTerms`` in numpy, with the
    limiters stated at ``SA_STILDA_MIN``, ``SA_R_MAX`` and ``SA_S_MAX``."""
    d = max(d, 1e-12)
    chi = n / nu
    stilda = vorticity + n * sa_fv2(chi) / (SA_KAPPA * SA_KAPPA * d * d)
    stilda = min(max(stilda, SA_STILDA_MIN * vorticity, 1e-20), SA_S_MAX)
    r = min(n / (stilda * SA_KAPPA * SA_KAPPA * d * d), SA_R_MAX)
    return SA_CB1 * stilda * n, SA_CW1 * sa_fw(r) * n / (d * d)


def sa_update(n: float, rest: float, destruction_rate: float) -> float:
    """The explicit step's new ``n``: ``rest`` is the old value plus everything but the
    destruction, which is taken implicitly (``n_new = rest / (1 + rate)``), held in ``[0,
    SA_NU_MAX]``."""
    return min(max(rest / (1.0 + destruction_rate), 0.0), SA_NU_MAX)


def sa_wall_chi(reynolds_y: float) -> float:
    """``chi`` of a wall cell under the wall model: ``kappa y+``, the log layer's ``n = kappa
    u_tau y`` (there ``fv1 -> 1``, so ``nu_t = kappa u_tau y``, as Spalding's viscosity has it),
    with ``y+ = u y / (nu u+)`` from the cell's velocity and distance through Spalding's law
    (``spalding_uplus``). In the sublayer ``chi`` is small and ``fv1`` is smaller still, so the
    eddy viscosity vanishes there without any switch. 0 for a cell at rest."""
    if not (math.isfinite(reynolds_y) and reynolds_y > 0.0):
        return 0.0
    return KAPPA * reynolds_y / spalding_uplus(reynolds_y)


def cell_reynolds(dx: float, speed: float, nu: float) -> float:
    """``U dx / nu``: what decides whether the lattice is stable as it is."""
    return speed * dx / nu

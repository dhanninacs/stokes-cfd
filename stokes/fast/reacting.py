"""Fast mode's reacting preview (ADR-0047 addendum 11): a non-premixed flame by mixture fraction.

**The model.** Two streams (a fuel and an oxidiser) mix; the mixture fraction ``Z`` (1 in the fuel,
0 in the oxidiser) is a passive scalar carried by the temperature's step, which already solves
advection and diffusion on the lattice's cells. Every other quantity is a function of ``Z`` from a
**flamelet table** (``Flamelet``), computed by Cantera in the materials worker
(``stokes.physics.materials.flamelet_compute``): temperature, density, viscosity, diffusivity and
every species' mass fraction. The table is a **strained laminar flamelet**: a counter-flow diffusion
flame with unity Lewis number, the solve's default transport. When the fuel and oxidiser inlets face
each other (``opposed_inlets``) the flame is the case's own counter-flow, in that gap at those
speeds: the cold inlets close by cool a confined flame, by 50 K in hydrogen between inlets 20 mm
apart, so the gap matters as much as the strain. Otherwise it is solved at the case's strain
(``case_strain``: the streams' closing speed over the distance between their inlets). Its peak sits
below equilibrium as a solved flame's does (an H2/air counter-flow at 0.1 m/s: equilibrium read 2395
K, the solve about 2300 K); a flame that would not burn at that strain falls back to equilibrium and
the status says so. The flame sits where the mixture is stoichiometric, needs no ignition, and holds
no extinction, lift-off or other unsteady finite-rate effect. The solve
(``of14.multicomponentFluid``) has the kinetics; this is a preview of where the flame is and how it
moves the flow.

**How the flame moves the flow** (``stokes.fast.kernel``, ``P.react``). A reacting cell's
populations carry the mass flux ``j = rho_r u`` (``rho_r`` the mixture's density over the
oxidiser's), so the light gas has its own inertia:

- the equilibrium is ``w (drho + 3 c.j + (4.5 (c.j)^2 - 1.5 j.j) / rho_r)``: the pressure waves
  keep the lattice's sound speed (a body force for the inertia would raise it by ``1/sqrt(rho_r)``
  and was unstable), and the velocity is ``j / rho_r``; the inlets and outlets carry ``rho_r``;
- **the flame's expansion** is the continuity equation ``div j = -d rho_r/dt``: the lattice gains
  what the cell's density loses in the scalar's step, and a steady flame gains none, its expansion
  being the velocity of the same mass flux;
- **the viscous stress is the velocity's**: the cell takes the regularised collision with the
  stress rebuilt from ``grad u`` (``-(2 tau/3) rho_r (S - div u / 3)``), where the populations'
  own stress, from ``grad j``, would miss the flame's dilatation; the viscosity is the mixture's
  own (``nu(Z)``) through the relaxation time;
- the scalar's diffusivity is ``rho alpha (Z) / rho(Z)`` per cell, with the eddy diffusivity of the
  turbulent preview's closure (``nu_t / Sc_t``).

**Turbulent mixing below the cell** (ADR-0047 decision 38). A cell's ``Z`` is a filtered mean; in a
turbulent flame the mixing inside the cell is not resolved, and the table read at the mean is too
hot where the mean is near stoichiometric. The cell's sub-grid variance is the algebraic (gradient)
model ``Z_v = C_V dx^2 |grad Z|^2`` (``VARIANCE_CONSTANT``), and every property is the table's
average over a beta PDF of that mean and variance: the density as ``1 / mean(1/rho)`` (a Favre
PDF), the viscosity, ``rho alpha``, the temperature and the species as means. The table is
two-dimensional, along ``Z`` and the normalised variance ``S = Z_v / (Z (1 - Z))``
(``VARIANCE_LEVELS`` columns, ``gpu_table``). A laminar flame, whose gradients the lattice
resolves, sees a small ``S`` and nearly the flamelet itself. The conductances between cells keep
the flamelet's own ``rho alpha`` (at ``S`` 0) so that the scalar's fluxes stay conservative.

**More than two streams.** An inlet whose composition is neither the fuel's nor the oxidiser's (a
pilot of burnt gas) enters at its own mixture fraction, Bilger's on the two streams, computed by the
worker. The oxidiser is the stream with the most oxygen, the fuel the one with the most unburnt
fuel (every species but oxygen, nitrogen, the noble gases, water and carbon dioxide).

Measured on the 2D H2/air counter-flow (20 mm gap, 0.1 m/s each way, ADR-0047 decision 37) in a
60 mm tall box, against the planar similarity solution of an unconfined counter-flow: the flame
(Z_st) at 9.0 mm against the reference's 9.9 mm and OpenFOAM's 9.7 mm, the stagnation point at
2.9 mm against 2.4 and 2.7 mm, the peak centreline speed 19 % high (OpenFOAM's 19 % low). In a
20 mm square box OpenFOAM's flame depends on its mesh (12.9 mm on 0.2 mm cells, unsteady between
8 and 15 mm on 0.1 mm cells), so that box is no reference.

**Left out, and said so in the status:** buoyancy, radiation, heat lost to the walls (the table is
adiabatic), and any solid body (the mixture fraction does not conduct).

Pure numpy, so it is tested without a GPU or Cantera; the table comes from the worker.
"""

from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from stokes.fast.errors import FastInvalid, FastUnsupportedBoundary
from stokes.fast.ports import INLET, OUTLET, Port

if TYPE_CHECKING:
    from stokes.api.session import Session
    from stokes.fast.case import Zone

#: Rows in the shaders' table (the worker's points).
TABLE_ROWS = 128
#: The strain the table's counter-flow flame is solved at is clamped to this range, 1/s: below it
#: the flame is all but the equilibrium one, above it a hydrogen or methane flame in air nears
#: extinction.
STRAIN_RANGE = (5.0, 1000.0)
#: The turbulent Schmidt number of the mixture fraction's eddy diffusivity.
SCHMIDT_TURBULENT = 0.7
#: The species the panel offers besides the mixture fraction and the temperature, when the table
#: has them (most mechanisms name their products so).
SHOWN_SPECIES = ("H2O", "CO2", "OH", "CO", "H2", "CH4", "O2", "NO")
#: Columns of the table along the normalised sub-grid variance ``S``, at
#: ``S = VARIANCE_MAX (k / (n - 1))^2``, so the small variances of a resolved flame are fine.
VARIANCE_LEVELS = 9
#: The largest normalised variance the table holds (1 is two separate streams in the cell).
VARIANCE_MAX = 0.9
#: ``C_V`` in the gradient model of the sub-grid variance, ``Z_v = C_V dx^2 |grad Z|^2``. Dynamic
#: procedures give values of about 0.05 to 0.3 on LES grids; this is a fixed middle value.
VARIANCE_CONSTANT = 0.15
#: Species that are not fuel: the oxidiser, the diluents and the products of complete combustion.
NOT_FUEL = frozenset({"O2", "N2", "AR", "Ar", "HE", "He", "H2O", "CO2"})
_CACHE: dict[str, Flamelet] = {}
_PDF_CACHE: dict[str, dict[str, NDArray[np.float64]]] = {}
_CACHE_SIZE = 8
_lock = threading.Lock()


@dataclass(frozen=True)
class Flamelet:
    """The equilibrium table along the mixture fraction, and the two streams it mixes."""

    z: NDArray[np.float64] = field(repr=False)
    temperature: NDArray[np.float64] = field(repr=False)
    """K."""
    rho: NDArray[np.float64] = field(repr=False)
    """kg/m3."""
    nu: NDArray[np.float64] = field(repr=False)
    """Kinematic viscosity, m2/s."""
    alpha: NDArray[np.float64] = field(repr=False)
    """Thermal (and, at unity Lewis number, every species') diffusivity, m2/s."""
    species: dict[str, NDArray[np.float64]] = field(repr=False)
    """Mass fractions by species."""
    z_st: float = 0.0
    react: bool = True
    model: str = "equilibrium"
    """``counterflow`` (the case's own, between its facing inlets), ``strained`` (a counter-flow
    flame at ``strain``), ``equilibrium``, or ``equilibrium (extinguished)`` when the counter-flow
    flame did not burn at the case's strain."""
    strain: float = 0.0
    """The strain the table's flame was solved at, 1/s; 0 for equilibrium."""
    chi_st: float = 0.0
    """The table flame's scalar dissipation at the stoichiometric mixture fraction, 1/s; 0 for
    equilibrium."""
    gap: float = 0.0
    """The inlets' gap the table's counter-flow was solved in, m (model ``counterflow``)."""
    fuel: str = ""
    """The fuel stream's inlets, for messages."""
    oxidiser: str = ""
    digest: str = ""
    others_z: tuple[float, ...] = ()
    """Each other stream's mixture fraction, in the order of the request's ``others``."""

    @property
    def peak(self) -> float:
        """The hottest temperature of the table, K."""
        return float(self.temperature.max())

    @property
    def shown(self) -> tuple[str, ...]:
        """The species fields the panel offers."""
        return tuple(s for s in SHOWN_SPECIES if s in self.species and self.species[s].max() > 1e-4)

    @property
    def max_diffusivity(self) -> float:
        """The largest diffusivity along the table, m2/s (for the lattice's time step)."""
        return float(self.alpha.max())

    def gpu_table(self, reference: float) -> NDArray[np.float32]:
        """The uniform block the shaders read (``REACT_TABLE`` in ``stokes.fast.wgsl``): row 0 the
        reference the scalar is carried less, the rows, the columns and ``C_V``; then
        ``VARIANCE_LEVELS`` columns of ``TABLE_ROWS`` rows, column ``k`` at the normalised variance
        ``variance_levels()[k]``, the rows uniform in ``Z ** (1/3)``: ``rho / rho_ox``,
        ``nu / nu_ox``, the temperature over the oxidiser's (for the tests and the eye; the
        shaders do not read it) and ``(rho alpha) / (rho alpha)_ox``, each the beta PDF's
        average."""
        means = self._pdf_means()
        out = np.zeros((1 + TABLE_ROWS * VARIANCE_LEVELS, 4), dtype=np.float32)
        out[0] = (reference, TABLE_ROWS, VARIANCE_LEVELS, VARIANCE_CONSTANT)
        block = np.stack(
            [
                means["rho"] / self.rho[0],
                means["nu"] / self.nu[0],
                means["T"] / self.temperature[0],
                means["rho_alpha"] / (self.rho[0] * self.alpha[0]),
            ],
            axis=-1,
        )  # (levels, rows, 4)
        out[1:] = block.reshape(-1, 4)
        return out

    def fields(
        self,
        z: NDArray[np.floating[Any]],
        variance: NDArray[np.floating[Any]] | None = None,
    ) -> dict[str, NDArray[np.float32]]:
        """The values the panel shows at mixture fractions ``z``: ``Z``, ``T`` and the shown
        species; with ``variance`` (the normalised sub-grid variance ``S`` per value) each is the
        beta PDF's average, and ``Zvar`` (the variance itself) is added."""
        zc = np.clip(np.asarray(z, dtype=np.float64), 0.0, 1.0)
        out = {"Z": zc.astype(np.float32)}
        if variance is None:
            out["T"] = np.interp(zc, self.z, self.temperature).astype(np.float32)
            for name in self.shown:
                out[name] = np.interp(zc, self.z, self.species[name]).astype(np.float32)
            return out
        sv = np.clip(np.asarray(variance, dtype=np.float64), 0.0, VARIANCE_MAX)
        means = self._pdf_means()
        out["T"] = _lookup(means["T"], zc, sv).astype(np.float32)
        for name in self.shown:
            out[name] = _lookup(means["Y:" + name], zc, sv).astype(np.float32)
        out["Zvar"] = (sv * zc * (1.0 - zc)).astype(np.float32)
        return out

    def _pdf_means(self) -> dict[str, NDArray[np.float64]]:
        """The beta PDF's averages at the table's rows and columns, ``(levels, rows)`` each:
        ``rho`` (``1 / mean(1/rho)``), ``nu``, ``rho_alpha``, ``T`` and ``Y:<species>`` for the
        shown ones."""
        cached = _PDF_CACHE.get(self.digest) if self.digest else None
        if cached is not None:
            return cached
        rows = np.linspace(0.0, 1.0, TABLE_ROWS) ** 3
        weights, nodes = beta_weights(rows, variance_levels())
        props = {
            "inv_rho": 1.0 / self.rho,
            "nu": self.nu,
            "alpha": self.alpha,
            "T": self.temperature,
            **{"Y:" + n: self.species[n] for n in self.shown},
        }
        at_nodes = {k: np.interp(nodes, self.z, v) for k, v in props.items()}
        means = {k: weights @ v for k, v in at_nodes.items()}  # (levels, rows)
        rho = 1.0 / means.pop("inv_rho")
        out = {"rho": rho, "rho_alpha": rho * means.pop("alpha"), **means}
        # With no variance the cell is the flamelet itself, read as the one-column table read it.
        exact = {"rho": self.rho, "rho_alpha": self.rho * self.alpha, "nu": self.nu}
        exact |= {"T": self.temperature, **{"Y:" + n: self.species[n] for n in self.shown}}
        for key, values in exact.items():
            out[key][0] = np.interp(rows, self.z, values)
        if self.digest:
            if len(_PDF_CACHE) >= _CACHE_SIZE:
                _PDF_CACHE.pop(next(iter(_PDF_CACHE)))
            _PDF_CACHE[self.digest] = out
        return out

    def summary(self) -> dict[str, Any]:  # Any: JSON
        return {
            "z_st": self.z_st,
            "peak_temperature": self.peak,
            "species": list(self.shown),
            "react": self.react,
            "fuel": self.fuel,
            "oxidiser": self.oxidiser,
            "model": _model_text(self),
            "strain": self.strain,
            "chi_st": self.chi_st,
            "left_out": [
                "finite-rate chemistry (no ignition, lift-off or extinction)",
                "buoyancy",
                "radiation and wall heat loss",
            ],
        }


def variance_levels() -> NDArray[np.float64]:
    """The normalised variances of the table's columns."""
    k = np.arange(VARIANCE_LEVELS, dtype=np.float64)
    return VARIANCE_MAX * (k / (VARIANCE_LEVELS - 1)) ** 2


#: Points of the quadrature the beta PDF is integrated on, clustered at both ends.
_NODES = 1601


def beta_weights(
    means: NDArray[np.float64], levels: NDArray[np.float64]
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Quadrature weights ``(levels, means, nodes)`` and the nodes in ``Z`` such that
    ``weights @ f(nodes)`` is the beta PDF's average of ``f`` at each mean and normalised variance.

    The PDF's shape parameters are ``a = Z (1/S - 1)`` and ``b = (1 - Z)(1/S - 1)``. Each interval
    between nodes takes its share of the probability, the PDF at its midpoint times its width,
    except the two end intervals, which take the integral of ``z^(a-1)`` (and of
    ``(1-z)^(b-1)``) exactly, so a PDF that is infinite at an end (``a`` or ``b`` below 1) has its
    mass there; each interval's mass is split between its two nodes, and the weights are normalised.
    A variance of 0 (or a mean at 0 or 1) is the mean itself, by linear interpolation."""
    from math import lgamma

    t = np.linspace(0.0, 1.0, _NODES)
    nodes = 0.5 * (1.0 - np.cos(np.pi * t))
    width = np.diff(nodes)
    mid = 0.5 * (nodes[1:] + nodes[:-1])
    out = np.zeros((levels.size, means.size, nodes.size))
    for li, sv in enumerate(levels):
        for mi, zm in enumerate(means):
            if sv <= 0.0 or zm <= 0.0 or zm >= 1.0:
                j = int(np.clip(np.searchsorted(nodes, zm) - 1, 0, nodes.size - 2))
                f = (zm - nodes[j]) / width[j]
                out[li, mi, j] = 1.0 - f
                out[li, mi, j + 1] = f
                continue
            g = 1.0 / sv - 1.0
            a, b = max(zm * g, 1e-6), max((1.0 - zm) * g, 1e-6)
            log_beta = lgamma(a) + lgamma(b) - lgamma(a + b)
            mass = np.exp((a - 1.0) * np.log(mid) + (b - 1.0) * np.log1p(-mid) - log_beta) * width
            h0, h1 = width[0], width[-1]
            mass[0] = np.exp(
                a * np.log(h0) - np.log(a) + (b - 1.0) * np.log1p(-0.5 * h0) - log_beta
            )
            mass[-1] = np.exp(
                b * np.log(h1) - np.log(b) + (a - 1.0) * np.log1p(-0.5 * h1) - log_beta
            )
            mass = np.nan_to_num(mass, nan=0.0, posinf=0.0)
            w = np.zeros(nodes.size)
            # The end intervals' mass sits at the end itself (the PDF piles up there); the others'
            # is split between their two nodes.
            w[0] += mass[0]
            w[-1] += mass[-1]
            inner = mass[1:-1]
            w[1:-2] += 0.5 * inner
            w[2:-1] += 0.5 * inner
            total = float(w.sum())
            if total <= 0.0:
                j = int(np.clip(np.searchsorted(nodes, zm) - 1, 0, nodes.size - 2))
                w[:] = 0.0
                w[j] = 1.0
                total = 1.0
            out[li, mi] = w / total
    return out, nodes


def _lookup(
    table: NDArray[np.float64], z: NDArray[np.float64], sv: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Bilinear in the table's ``(levels, rows)``: rows uniform in ``Z ** (1/3)``, columns at
    ``variance_levels``."""
    x = np.cbrt(np.clip(z, 0.0, 1.0)) * (TABLE_ROWS - 1)
    i = np.clip(np.floor(x).astype(np.int64), 0, TABLE_ROWS - 2)
    fx = x - i
    y = np.sqrt(np.clip(sv, 0.0, VARIANCE_MAX) / VARIANCE_MAX) * (VARIANCE_LEVELS - 1)
    k = np.clip(np.floor(y).astype(np.int64), 0, VARIANCE_LEVELS - 2)
    fy = y - k
    lo = table[k, i] * (1.0 - fx) + table[k, i + 1] * fx
    hi = table[k + 1, i] * (1.0 - fx) + table[k + 1, i + 1] * fx
    return np.asarray(lo * (1.0 - fy) + hi * fy, dtype=np.float64)


def subgrid_variance(
    z: NDArray[np.floating[Any]], gradient_squared: NDArray[np.floating[Any]]
) -> NDArray[np.float64]:
    """The normalised sub-grid variance ``S`` from the mean and ``|grad Z|^2`` in cells (``dx`` 1),
    as the shaders have it."""
    zc = np.clip(np.asarray(z, dtype=np.float64), 0.0, 1.0)
    zv = VARIANCE_CONSTANT * np.asarray(gradient_squared, dtype=np.float64)
    share = zv / np.maximum(zc * (1.0 - zc), 1e-6)
    return np.asarray(np.clip(share, 0.0, VARIANCE_MAX), dtype=np.float64)


def plane_variance(
    below: NDArray[np.floating[Any]],
    here: NDArray[np.floating[Any]],
    above: NDArray[np.floating[Any]],
    fluid: NDArray[np.bool_],
) -> NDArray[np.float64]:
    """The normalised sub-grid variance on a plane of cells from it and its two neighbouring
    planes (``(n2, n1)`` each, ``fluid`` where all three are the same fluid), by the central
    differences the shaders take (one-sided at a wall, halved)."""

    def half(forward: Any, backward: Any, ok_f: Any, ok_b: Any) -> Any:  # Any: ndarrays
        return 0.5 * (np.where(ok_f, forward, 0.0) + np.where(ok_b, backward, 0.0))

    c = np.asarray(here, dtype=np.float64)
    ok = np.asarray(fluid, dtype=bool)
    g2 = np.zeros_like(c)
    for ax in (0, 1):
        fwd = np.roll(c, -1, axis=ax) - c
        bwd = c - np.roll(c, 1, axis=ax)
        okf = np.roll(ok, -1, axis=ax) & ok
        okb = np.roll(ok, 1, axis=ax) & ok
        edge = [slice(None)] * 2
        edge[ax] = slice(-1, None)
        okf[tuple(edge)] = False
        edge[ax] = slice(0, 1)
        okb[tuple(edge)] = False
        g2 += half(fwd, bwd, okf, okb) ** 2
    normal = half(np.asarray(above, np.float64) - c, c - np.asarray(below, np.float64), ok, ok)
    g2 += normal**2
    return subgrid_variance(c, g2)


def _model_text(flamelet: Flamelet) -> str:
    if flamelet.model == "counterflow":
        return (
            f"the inlets' own counter-flow flamelet ({flamelet.gap * 1e3:.3g} mm gap, "
            f"{flamelet.strain:.0f} 1/s) by mixture fraction"
        )
    if flamelet.model == "strained":
        return f"strained laminar flamelet at {flamelet.strain:.0f} 1/s by mixture fraction"
    return f"{flamelet.model} mixture fraction"


def from_reply(
    reply: dict[str, Any], fuel: str, oxidiser: str, digest: str
) -> Flamelet:  # Any: JSON
    """A table from the worker's reply, checked."""
    z = np.asarray(reply["z"], dtype=np.float64)
    arrays = {k: np.asarray(reply[k], dtype=np.float64) for k in ("T", "rho", "mu", "alpha")}
    if z.ndim != 1 or z.size < 8 or any(a.shape != z.shape for a in arrays.values()):
        raise FastInvalid("the flamelet table is malformed")
    if not all(np.isfinite(a).all() and (a > 0).all() for a in arrays.values()):
        raise FastInvalid("the flamelet table has a value that is not positive")
    species = {str(k): np.asarray(v, dtype=np.float64) for k, v in reply["Y"].items()}
    return Flamelet(
        z=z,
        temperature=arrays["T"],
        rho=arrays["rho"],
        nu=arrays["mu"] / arrays["rho"],
        alpha=arrays["alpha"],
        species=species,
        z_st=float(reply.get("z_st", 0.0)),
        react=bool(reply.get("react", True)),
        model=str(reply.get("model", "equilibrium")),
        strain=float(reply.get("strain") or 0.0),
        chi_st=float(reply.get("chi_st") or 0.0),
        gap=float(reply.get("width") or 0.0),
        others_z=tuple(float(v) for v in reply.get("others_z") or ()),
        fuel=fuel,
        oxidiser=oxidiser,
        digest=digest,
    )


def reacting_case(
    session: Session,
    project: Any,  # Any: Project
    ports: list[Port],
    zones: list[Zone],
) -> tuple[list[Port], list[Zone], Flamelet]:
    """The case's ports and zones for the reacting preview, and its table: each inlet carries its
    stream's mixture fraction in place of a temperature, and each fluid the oxidiser's properties
    (the table scales them per cell)."""
    from stokes.engines.model import SETTINGS_PATH
    from stokes.run.species import patch_composition, species_case

    if any(z.kind == "solid" for z in zones):
        raise FastUnsupportedBoundary(
            "the reacting preview takes fluid bodies only; a solid body would conduct the "
            "mixture fraction",
            details={"code": "fast.reacting_solid"},
        )
    settings = project.find(SETTINGS_PATH)
    params = settings.params
    basis = str(params.get("composition_basis") or "mass")
    case = species_case(session, params, 300.0)
    by_name = {
        node.name: node for node in project.root.walk() if getattr(node, "type", "") == "boundary"
    }
    streams: dict[tuple[tuple[str, float], ...], list[Port]] = {}
    for port in ports:
        if port.kind != INLET:
            continue
        from stokes.api.fast_inputs import boundary_name

        node = by_name.get(boundary_name(port.name))
        fractions = patch_composition(
            case, node.params if node is not None else None, "velocity_inlet", port.name, basis
        )
        assert fractions is not None
        key = tuple((n, round(y, 6)) for n, y in fractions)
        streams.setdefault(key, []).append(port)
    if len(streams) < 2:
        raise FastInvalid(
            f"the reacting preview mixes a fuel and an oxidiser; the inlets have "
            f"{len(streams)} composition",
            details={"code": "fast.reacting_streams", "streams": len(streams)},
        )

    def oxygen(key: tuple[tuple[str, float], ...]) -> float:
        return dict(key).get("O2", 0.0)

    def unburnt(key: tuple[tuple[str, float], ...]) -> float:
        return sum(y for n, y in key if n not in NOT_FUEL)

    keys = list(streams)
    ox = max(keys, key=oxygen)
    rest = [k for k in keys if k != ox]
    fu = max(rest, key=unburnt)
    if unburnt(fu) <= 0.0:
        raise FastInvalid(
            "the reacting preview needs a fuel: no inlet carries one",
            details={"code": "fast.reacting_streams", "streams": len(streams)},
        )
    others = [k for k in rest if k != fu]
    ox_ports, fu_ports = streams[ox], streams[fu]

    def temperature(group: list[Port]) -> float:
        found = [p.temperature for p in group if p.temperature]
        return float(np.mean(found)) if found else 300.0

    request = {
        "type": "flamelet",
        "strain": round(case_strain(fu_ports, ox_ports), 1) if case.reactions else 0.0,
        "counterflow": opposed_inlets(fu_ports, ox_ports) if case.reactions else None,
        "source": case.mechanism,
        "text": _mechanism_text(session, params),
        "fuel": {"T": temperature(fu_ports), "Y": dict(fu)},
        "oxidiser": {"T": temperature(ox_ports), "Y": dict(ox)},
        **(
            {"others": [{"T": temperature(streams[k]), "Y": dict(k)} for k in others]}
            if others
            else {}
        ),
        "react": case.reactions,
        "pressure": 101325.0,
    }
    digest = hashlib.sha256(
        json.dumps({**request, "text": case.digest}, sort_keys=True).encode()
    ).hexdigest()[:16]
    flamelet = _table(
        request, digest, ", ".join(p.name for p in fu_ports), ", ".join(p.name for p in ox_ports)
    )
    if len(flamelet.others_z) != len(others):
        raise FastInvalid("the flamelet table has no mixture fraction for every stream")
    value = {p.name: 1.0 for p in fu_ports}
    for key, zk in zip(others, flamelet.others_z, strict=True):
        value.update({p.name: min(max(zk, 0.0), 1.0) for p in streams[key]})
    rho_ox, nu_ox, alpha_ox = (
        float(flamelet.rho[0]),
        float(flamelet.nu[0]),
        float(flamelet.alpha[0]),
    )
    # An inlet brings its own stream's density (over the oxidiser's) whatever the cell next to it
    # holds: the lattice's mass flux there is that times the inlet's velocity.
    placed = [
        replace(
            p,
            temperature=value.get(p.name, 0.0),
            density=stream_density(flamelet, value.get(p.name, 0.0)),
        )
        if p.kind == INLET
        else p
        for p in ports
        if p.kind in (INLET, OUTLET)  # thermal walls do not hold a mixture fraction
    ]
    fluids = [
        replace(
            z,
            nu=nu_ox,
            rho=rho_ox,
            cp=1.0,
            kappa=rho_ox * alpha_ox,
            start=0.0,
            wall="adiabatic",
            wall_value=0.0,
        )
        for z in zones
    ]
    return placed, fluids, flamelet


def stream_density(flamelet: Flamelet, z: float) -> float:
    """A stream's density over the oxidiser's, at its mixture fraction (an inlet's: the mass flux
    it brings is its velocity in this, whatever the cell next to it holds)."""
    return float(np.interp(z, flamelet.z, flamelet.rho)) / float(flamelet.rho[0])


#: The lattice speed a reacting case's hot outflow is planned at (``hot_speed``): a third of the
#: guard's 0.3, as the outflow is not uniform (twice its mean at a wide counter-flow's outlets).
HOT_LATTICE_SPEED = 0.1


def hot_speed(ports: tuple[Port, ...], flamelet: Flamelet) -> float:
    """The speed a reacting case's burnt gas leaves at if all of it is at the flame's density,
    m/s: the inlets' mass flow over the outlets' area. A flame's expansion (seven times in
    hydrogen or methane in air) runs the outflow far past every inlet's speed where the outlets are
    narrower than the inlets (a counter-flow's sides: 2.5 m/s from inlets at 0.1, measured
    2026-12-07), and the guard then clips it every step and the flame never settles. The runner
    plans the lattice speed on it; a jet's own head is not in it (its fuel's speed is). The
    flame's density is the table's at its peak temperature, not its lowest: that is a light fuel's
    own (hydrogen's, 0.07 of air's), which planned for 17 m/s, and a lattice that slow sits at tau
    0.505, where the flame ran away (measured 2026-12-08)."""
    rho = np.asarray(flamelet.rho, dtype=np.float64)
    burnt = float(rho[int(np.argmax(flamelet.temperature))]) / float(rho[0])
    mass = sum(
        float(np.linalg.norm(p.velocity)) * p.area * (p.density if p.density > 0.0 else 1.0)
        for p in ports
        if p.kind == INLET
    )
    out = sum(p.area for p in ports if p.kind == OUTLET)
    if out <= 0.0 or burnt <= 0.0:
        return 0.0
    return mass / (out * burnt)


def case_strain(fuel: list[Port], oxidiser: list[Port]) -> float:
    """A global strain rate for the table's flamelet, 1/s: the streams' closing speed over the
    distance between their inlets, ``(|u_fuel| + |u_ox|) / L``, from the fastest pair. It is the
    counter-flow's own measure (Seshadri and Williams' ``2 u / L`` per stream, less the density
    factor); for a jet it is an order of magnitude, which is what the table needs: the peak moves
    only 180 K between 24 and 765 1/s in hydrogen.
    """
    best = 0.0
    for f in fuel:
        for o in oxidiser:
            gap = float(np.linalg.norm(np.subtract(f.origin, o.origin)))
            if gap <= 0.0:
                continue
            speed = float(np.linalg.norm(f.velocity)) + float(np.linalg.norm(o.velocity))
            best = max(best, speed / gap)
    low, high = STRAIN_RANGE
    return float(min(max(best, low), high))


#: Two inlets face each other when their normals are this close to opposite and each stream flows
#: this close to along its normal (cosines).
FACING = 0.95


def opposed_inlets(fuel: list[Port], oxidiser: list[Port]) -> dict[str, float] | None:
    """The counter-flow the case is, when a fuel and an oxidiser inlet face each other across the
    fluid: ``{"width", "u_fuel", "u_ox"}`` (the gap between their planes, m, and each stream's
    speed into it, m/s), from the pair that closes fastest; None for any other arrangement (a jet,
    a coflow, inlets side by side), which takes ``case_strain``."""
    best: tuple[float, dict[str, float]] | None = None
    for f in fuel:
        nf = np.asarray(f.normal, dtype=np.float64)
        for o in oxidiser:
            no = np.asarray(o.normal, dtype=np.float64)
            if float(nf @ no) > -FACING:
                continue
            gap = float(np.subtract(o.origin, f.origin) @ -nf)  # o lies inward of f
            speeds = []
            for port, n in ((f, nf), (o, no)):
                v = np.asarray(port.velocity, dtype=np.float64)
                speed = float(np.linalg.norm(v))
                inward = float(-(v @ n))
                speeds.append(inward if speed > 0.0 and inward >= FACING * speed else 0.0)
            if gap <= 0.0 or min(speeds) <= 0.0:
                continue
            closing = (speeds[0] + speeds[1]) / gap
            if best is None or closing > best[0]:
                best = (closing, {"width": gap, "u_fuel": speeds[0], "u_ox": speeds[1]})
    return best[1] if best is not None else None


def _mechanism_text(session: Session, params: Any) -> str | None:  # Any: settings params
    """A user's mechanism file's text (the worker loads the built-in ones by name)."""
    if str(params.get("mechanism") or "") != "file":
        return None
    from stokes.physics.species.mechanism import resolve_file
    from stokes.run.species import _project_dir

    path = resolve_file(str(params.get("mechanism_file") or ""), _project_dir(session))
    return path.read_text(encoding="utf-8", errors="strict")


def _table(request: dict[str, Any], digest: str, fuel: str, oxidiser: str) -> Flamelet:  # Any: JSON
    with _lock:
        found = _CACHE.get(digest)
    if found is not None:
        return found
    from stokes.errors import StokesError
    from stokes.physics.materials import worker

    try:
        reply = worker.request(request, timeout=300.0)
    except StokesError as exc:
        raise FastInvalid(f"the flamelet table could not be made: {exc.message}") from exc
    flamelet = from_reply(reply, fuel, oxidiser, digest)
    with _lock:
        if len(_CACHE) >= _CACHE_SIZE:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[digest] = flamelet
    return flamelet

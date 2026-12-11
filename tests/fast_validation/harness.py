"""The validation harness: a public pipe or square duct through the Fast runner, reduced to a
Darcy friction factor and a Nusselt number (docs/plans/FAST-TURB-1-VALIDATION.md).

**What is measured, and how.** The turbulent preview never settles, so the runner is stepped for a
stated number of flow-through times (warm-up), then read for a window. The display plane is
moved across the duct's cross-sections in turn (``fast.configure`` ``axis=0`` and an offset), one
section per frame, so every section sees frames spread across the whole window. A section gives the
mean pressure of its cells and the energy flux ``sum(Ux T)`` over the volume flow ``sum(Ux)``: the
mixing-cup temperature, whose time mean is the ratio of the time means (it holds the turbulent heat
flux). Over eight sections in the last half of the duct:

- Darcy ``f = 2 D (-dp/dx) / U^2`` from the straight line through the sections' mean (kinematic)
  pressures;
- ``Nu = Re Pr D / 4 * (-d ln(Tw - Tb) / dx)`` from the line through the sections' ``ln(Tw - Tb)``
  (a wall at a fixed temperature, an inlet colder: the fully developed form of the energy balance).

**Developed** is judged by the same two figures read over each half of the sections: the shares
by which the halves differ are reported (the plan asks for 2 %).

The lattice, the closures and the thermal step are used as the product has them; only the cases are
built here (``FastCase`` directly, as ``tests/test_fast_gpu.py`` does, with the field of an implicit
``box`` or ``cylinder``).
"""

from __future__ import annotations

import math
import time
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np

from stokes.fast.case import FastCase, Zone
from stokes.fast.ports import INLET, OUTLET, port_from_triangles
from stokes.fast.runner import FastRunner
from stokes.implicit.features import box, cylinder
from stokes.implicit.graph import to_text
from tests.fast_validation import references as ref

MM = 1e-3
#: The wall's and the inlet's temperatures, K. The wall is fixed; the inlet is colder.
WALL_TEMPERATURE = 350.0
INLET_TEMPERATURE = 300.0
#: Segments of the pipe's inlet and outlet discs (the polygon's area is 0.9997 of the circle's).
DISC_SEGMENTS = 128


@dataclass(frozen=True)
class Fluid:
    """Constant properties of a fluid (SI)."""

    name: str
    nu: float
    rho: float
    cp: float
    kappa: float

    @property
    def prandtl(self) -> float:
        return self.nu * self.rho * self.cp / self.kappa


#: Air at 20 degrees C and water at 20 degrees C (rounded handbook values).
AIR = Fluid("air", 1.516e-5, 1.204, 1005.0, 0.0257)
WATER = Fluid("water", 1.0e-6, 998.0, 4182.0, 0.598)
FLUIDS = {f.name: f for f in (AIR, WATER)}


@dataclass(frozen=True)
class Spec:
    """One run: what to build, how to close it and how long to read."""

    shape: str = "pipe"
    """``pipe`` or ``duct`` (square)."""
    reynolds: float = 5000.0
    closure: str = "auto"
    fidelity: int = 2
    fluid: str = "air"
    wall_model: str = "auto"
    """The wall model asked for (``auto``, ``off`` or ``spalding``): ``off`` is the plan-1 baseline,
    before the wall function existed; ``auto`` is what the product ships and the default here. The
    command line's ``run`` and ``sweep`` default to ``off`` so that the plan-1 table and the rows
    of a sweep written before the wall model was a column stay reproducible and resumable."""
    solve_model: str = ""
    """The turbulence model the case's solve is set to (``kOmegaSST``...), for a run that follows
    it (``closure="auto"``, ``stokes.fast.following``); "" for none."""
    diameter: float = 10.0
    """The pipe's diameter or the duct's side, mm."""
    length: float = 40.0
    """The length in diameters (the plan asks for 40 or more)."""
    thermal: bool = True
    warm: float = 2.0
    """Flow-through times stepped before reading."""
    window: float = 1.5
    """Flow-through times read."""
    sections: int = 8
    read_from: float = 0.5
    read_to: float = 0.92
    """The sections lie between these shares of the length."""
    timeout: float = 3600.0
    warm_start: bool = False
    """Let a fine lattice start from a coarse pass's flow, as the product does at fidelity 4 and
    5 (``stokes.fast.runner.WARM_FROM``); the warm-up is then counted from the fine lattice's first
    step."""
    lift_health: bool = True
    """Lift the run-away rule's imbalance limit (``stokes.fast.health.IMBALANCE_MAX``) for this
    process. A long duct's start-up rings acoustically for about a flow-through, its outflow
    swinging 60 to 80 % about the inflow, and the rule fails the run as ``fast.unstable`` (measured
    2026-11-25, the plan's findings); the figures are read after the ringing has died down, and
    the frames' own swing is reported."""

    @property
    def speed(self) -> float:
        """The bulk speed that gives the Reynolds number, m/s."""
        return self.reynolds * FLUIDS[self.fluid].nu / (self.diameter * MM)


def _disc(x: float, centre: tuple[float, float], radius: float) -> np.ndarray:
    """A disc at ``x`` as a fan of triangles (m)."""
    angles = np.linspace(0.0, 2.0 * np.pi, DISC_SEGMENTS, endpoint=False)
    ring = [(x, centre[0] + radius * np.cos(a), centre[1] + radius * np.sin(a)) for a in angles]
    hub = (x, centre[0], centre[1])
    return np.array([[hub, ring[i], ring[(i + 1) % DISC_SEGMENTS]] for i in range(DISC_SEGMENTS)])


def _square(x: float, side: float) -> np.ndarray:
    p = [(x, 0.0, 0.0), (x, side, 0.0), (x, side, side), (x, 0.0, side)]
    return np.array([[p[0], p[1], p[2]], [p[0], p[2], p[3]]])


def build_case(spec: Spec) -> FastCase:
    """The pipe or duct along x from 0, its inlet at x = 0 at the bulk speed and its outlet at the
    far end; with the temperature, walls at ``WALL_TEMPERATURE`` and an inlet at
    ``INLET_TEMPERATURE``."""
    fluid = FLUIDS[spec.fluid]
    d_mm = spec.diameter
    length_mm = spec.length * d_mm
    d, length = d_mm * MM, length_mm * MM
    if spec.shape == "pipe":
        body = cylinder(d_mm / 2, length_mm, (length_mm / 2, d_mm / 2, d_mm / 2), "x")
        inlet_faces = _disc(0.0, (d / 2, d / 2), d / 2)
        outlet_faces = _disc(length, (d / 2, d / 2), d / 2)
    elif spec.shape == "duct":
        body = box((length_mm, d_mm, d_mm), (length_mm / 2, d_mm / 2, d_mm / 2))
        inlet_faces, outlet_faces = _square(0.0, d), _square(length, d)
    else:
        raise ValueError(f"the shape is pipe or duct; got {spec.shape!r}")
    text = to_text(body.field())
    low, high = (tuple(c * MM for c in corner) for corner in body.bounded())
    ports = (
        port_from_triangles(
            inlet_faces,
            "inlet",
            INLET,
            (-1, 0, 0),
            velocity=(spec.speed, 0, 0),
            temperature=INLET_TEMPERATURE if spec.thermal else None,
        ),
        port_from_triangles(outlet_faces, "outlet", OUTLET, (1, 0, 0)),
    )
    zones: tuple[Zone, ...] = ()
    if spec.thermal:
        zones = (
            Zone(
                "fluid",
                "fluid",
                text,
                nu=fluid.nu,
                rho=fluid.rho,
                cp=fluid.cp,
                kappa=fluid.kappa,
                wall="temperature",
                wall_value=WALL_TEMPERATURE,
            ),
        )
    family = ""
    if spec.solve_model:
        from stokes.engines.turbulence import model

        family = model(spec.solve_model).family
    return FastCase(
        text,
        low,  # type: ignore[arg-type]  # three floats
        high,  # type: ignore[arg-type]
        ports,
        fluid.nu,
        zones=zones,
        thermal=spec.thermal,
        solve_model=spec.solve_model,
        solve_family=family,
    )


@dataclass
class _Section:
    """What one cross-section's frames add up to."""

    frames: int = 0
    cells: int = 0
    pressure: float = 0.0
    flow: float = 0.0
    energy: float = 0.0
    x: float = 0.0


def _fluid_cells(
    positions: np.ndarray[Any, Any],  # Any: float32 (n, 3)
    origin: tuple[float, float, float],
    dx: float,
) -> tuple[np.ndarray[Any, Any], np.ndarray[Any, Any], np.ndarray[Any, Any]]:  # Any: arrays
    """Which of a section mesh's vertices are fluid cell centres, and those cells' indices (j, k).

    The mesh has one vertex per fluid cell at its centre and a ring of wall vertices moved half a
    cell towards the fluid, so a centre is the vertex whose two in-plane coordinates both fall on
    half cells."""
    cj = (positions[:, 1].astype(np.float64) - origin[1]) / dx
    ck = (positions[:, 2].astype(np.float64) - origin[2]) / dx
    centre = (np.abs(cj % 1.0 - 0.5) < 1e-2) & (np.abs(ck % 1.0 - 0.5) < 1e-2)
    return centre, np.floor(cj[centre]).astype(np.int64), np.floor(ck[centre]).astype(np.int64)


def _wait(runner: FastRunner, done: Any, seconds: float) -> dict[str, Any]:  # Any: predicate, JSON
    """Poll the runner's status until ``done`` says so; a failed or stopped run is returned."""
    deadline = time.monotonic() + seconds
    status: dict[str, Any] = {}  # Any: JSON
    while time.monotonic() < deadline:
        time.sleep(0.05)
        status = runner.status()
        if status["state"] in ("failed", "stopped") or done(status):
            return status
    status["timed_out"] = True
    return status


def _on_the_asked_lattice(status: dict[str, Any], fidelity: int) -> bool:  # Any: JSON
    """Whether the run has its asked-for lattice (or a finer one the product chose) and a frame
    sampled on it: a warm start's coarse pass is not."""
    grid = status.get("grid")
    return (
        grid is not None
        and grid["fidelity"] >= fidelity
        and not status["warming"]
        and status["frame"]["step"] > 0
        and status["frame"]["fidelity"] == grid["fidelity"]
    )


def measure(spec: Spec) -> dict[str, Any]:  # Any: JSON
    """Run ``spec`` and return its figures as a flat, JSON-ready dict (see the module docstring).

    ``error`` is set when the product refuses or loses the run (a cell Reynolds number past
    ``RE_CELL_MAX``, a runaway); the figures are then absent."""
    started = time.monotonic()
    fluid = FLUIDS[spec.fluid]
    case = build_case(spec)
    from stokes.fast import health

    runner = FastRunner(lambda *_a, **_k: None, density=fluid.rho)
    runner.configure(axis=0, turbulence=spec.closure, wall_model=spec.wall_model)
    out: dict[str, Any] = asdict(spec)  # Any: JSON
    out.update(prandtl=fluid.prandtl, speed=spec.speed)
    limit = health.IMBALANCE_MAX
    try:
        if spec.lift_health:
            health.IMBALANCE_MAX = math.inf
        runner.start(case, fidelity=spec.fidelity, warm_start=spec.warm_start)
        status = _wait(
            runner,
            lambda s: _on_the_asked_lattice(s, spec.fidelity),
            1800.0,
        )
        if status.get("timed_out") or status["state"] in ("failed", "stopped"):
            out["error"] = status.get("error", {"code": "timeout"})
            return out
        if "grid" not in status:
            out["error"] = {"code": "timeout"}
            return out
        grid, dt = status["grid"], status["dt"]
        dx, origin = grid["dx"], tuple(grid["origin"])
        length = spec.length * spec.diameter * MM
        flow_through = length / spec.speed / dt  # lattice steps
        out.update(
            fidelity_used=grid["fidelity"],
            cells=grid["cells"],
            grid=[grid["nx"], grid["ny"], grid["nz"]],
            dx=dx,
            dt=dt,
            tau=status["tau"],
            closure_used=status["closure"],
            wall_used=status["wall"],
            les=status["les"],
            cell_reynolds=status["cell_reynolds"],
            flow_through_steps=flow_through,
        )
        base = runner.frame().step
        _run_window(runner, spec, out, case, grid, origin, flow_through, base)
        # What the run ended with: a run that followed the solve may have dropped a model (the
        # health rules, ``stokes.fast.health``), and the figures are of what it ended with.
        final = runner.status()
        out.update(
            closure_final=final["closure"],
            wall_final=final["wall"],
            closure_note=final.get("closure_note", ""),
            wall_note=final.get("wall_note", ""),
        )
    finally:
        runner.stop()
        health.IMBALANCE_MAX = limit
    out["seconds"] = time.monotonic() - started
    _reduce(spec, out)
    return out


def _run_window(
    runner: FastRunner,
    spec: Spec,
    out: dict[str, Any],  # Any: JSON
    case: FastCase,
    grid: dict[str, Any],  # Any: JSON
    origin: tuple[float, float, float],
    flow_through: float,
    base: int,
) -> None:
    """Warm up, then read the sections frame by frame; the sums go into ``out["_sections"]``."""
    dx = grid["dx"]
    length = spec.length * spec.diameter * MM
    wall = {"deadline": time.monotonic() + spec.timeout}
    indices = sorted(
        {
            round((case.low[0] + f * length - origin[0]) / dx - 0.5)
            for f in np.linspace(spec.read_from, spec.read_to, spec.sections)
        }
    )
    # The plane's index for an offset is ``int((offset - origin) / dx)``: ask for cell centres.
    offsets = [origin[0] + (i + 0.5) * dx for i in indices]
    sections = [_Section(x=offsets[k] - case.low[0]) for k in range(len(indices))]
    warm_end = base + spec.warm * flow_through
    read_end = base + (spec.warm + spec.window) * flow_through
    here = 0
    runner.configure(offset=offsets[here])
    last = -1
    stats = {"steady": 0, "frames": 0, "guard": 0, "unstable": 0}
    swings: list[float] = []
    since_ramp = 0.0
    drops: list[float] = []
    streams: list[tuple[float, float]] = []
    while True:
        if time.monotonic() > wall["deadline"]:
            out["error"] = {"code": "timeout", "message": "the run did not finish in time"}
            return
        state = runner.status()["state"]
        if state in ("failed", "stopped"):
            out["error"] = runner.status().get("error", {"code": state})
            return
        frame = runner.frame()
        if frame.step == last or frame.step == 0:
            time.sleep(0.01)
            continue
        last = frame.step
        if frame.step >= read_end:
            break
        if frame.step - base >= 2000:  # past the inlets' ramp
            since_ramp = max(since_ramp, frame.imbalance)  # the overshoot; filling is below
        stats["guard"] = max(stats["guard"], frame.guard)
        if frame.unstable:
            stats["unstable"] += 1
        if frame.step < warm_end:
            continue
        stats["frames"] += 1
        stats["steady"] += int(frame.steady)
        swings.append(frame.imbalance)
        drops.append(frame.dp)
        if frame.streams and "t_out" in frame.streams[0]:
            streams.append((frame.streams[0]["t_out"], frame.streams[0]["heat"]))
        if frame.axis != 0 or frame.plane != indices[here]:
            continue  # the plane has not moved yet: the next frame
        _add(sections[here], frame, origin, dx, spec.thermal)
        here = (here + 1) % len(indices)
        runner.configure(offset=offsets[here])
    out["_sections"] = sections
    out["_streams"] = streams
    out["frames"] = stats["frames"]
    out["imbalance_rms"] = float(np.sqrt(np.mean(np.square(swings)))) if swings else math.nan
    out["imbalance_overshoot_max"] = since_ramp
    out["imbalance_max"] = float(np.max(np.abs(swings))) if swings else math.nan
    out["dp_mean"] = float(np.mean(drops)) if drops else math.nan
    out["dp_variation"] = float(np.std(drops) / abs(np.mean(drops))) if drops else math.nan
    out["steady_frames"] = stats["steady"]
    out["guard_max"] = stats["guard"]
    out["unstable_frames"] = stats["unstable"]
    out["steps"] = runner.frame().step - base
    out["mlups"] = runner.frame().mlups


def _add(
    section: _Section,
    frame: Any,  # Any: stokes.fast.runner.Frame
    origin: tuple[float, float, float],
    dx: float,
    thermal: bool,
) -> None:
    """Add one frame of a section to its sums."""
    centre, j, k = _fluid_cells(frame.positions, origin, dx)
    ux = frame.values["Ux"][centre].astype(np.float64)
    section.frames += 1
    section.cells += int(ux.size)
    section.pressure += float(frame.values["p"][centre].mean())
    section.flow += float(ux.sum())
    if not thermal:
        return
    tc, tj, tk = _fluid_cells(frame.thermal_positions, origin, dx)
    shape = (int(max(j.max(), tj.max())) + 1, int(max(k.max(), tk.max())) + 1)
    warm = np.zeros(shape)
    warm[tj, tk] = frame.values["T"][tc]
    section.energy += float((ux * warm[j, k]).sum())


def _reduce(spec: Spec, out: dict[str, Any]) -> None:  # Any: JSON
    """Friction and Nusselt number from the sections, against the references."""
    sections: list[_Section] = out.pop("_sections", [])
    streams: list[tuple[float, float]] = out.pop("_streams", [])
    if "error" in out or not sections or any(s.frames == 0 for s in sections):
        out.setdefault("error", {"code": "no_frames", "message": "a section had no frame"})
        return
    fluid = FLUIDS[spec.fluid]
    d = spec.diameter * MM
    speed, re = spec.speed, spec.reynolds
    dx = out["dx"]
    x = np.array([s.x for s in sections])
    pressure = np.array([s.pressure / s.frames for s in sections])
    flow = np.array([s.flow / s.frames for s in sections]) * dx * dx
    area = math.pi * d * d / 4.0 if spec.shape == "pipe" else d * d
    out["frames_per_section"] = min(s.frames for s in sections)
    out["flow_ratio"] = float(np.mean(flow) / (speed * area))
    out["flow_spread"] = float((flow.max() - flow.min()) / np.mean(flow))
    out["section_area_ratio"] = float(
        np.mean([s.cells / s.frames for s in sections]) * dx * dx / area
    )
    half = len(x) // 2

    def friction(sel: slice) -> float:
        slope = np.polyfit(x[sel], pressure[sel], 1)[0]
        return float(2.0 * d * -slope / speed**2)

    f = friction(slice(None))
    out["f"] = f
    out["f_first_half"], out["f_second_half"] = (
        friction(slice(0, half)),
        friction(slice(half, None)),
    )
    out["f_halves_differ_pct"] = 100.0 * abs(out["f_first_half"] - out["f_second_half"]) / f
    out["fanning_re"] = f / 4.0 * re
    reference = out["fanning_re_reference"] = ref.LAMINAR_FRE[
        "pipe" if spec.shape == "pipe" else "duct"
    ]
    out["fanning_re_error_pct"] = ref.percent(out["fanning_re"], reference)
    f_petukhov, f_blasius = ref.petukhov_friction(re), ref.blasius_friction(re)
    out.update(
        f_petukhov=f_petukhov,
        f_blasius=f_blasius,
        f_error_petukhov_pct=ref.percent(f, f_petukhov),
        f_error_blasius_pct=ref.percent(f, f_blasius),
        y_plus=ref.wall_units(speed, f_petukhov, fluid.nu, out["dx"] / 2.0),
        y_plus_measured=ref.wall_units(speed, f, fluid.nu, out["dx"] / 2.0),
        f_ports=2.0 * d * out["dp_mean"] / (spec.length * d * speed**2),
        cells_across=out["grid"][1] - 4,
    )
    if not spec.thermal:
        return
    bulk = np.array([s.energy / s.flow for s in sections]) + 0.0  # Tb(x), K
    theta = np.log(WALL_TEMPERATURE - bulk)

    def nusselt(sel: slice) -> float:
        slope = np.polyfit(x[sel], theta[sel], 1)[0]
        return float(re * fluid.prandtl / 4.0 * d * -slope)

    nu = nusselt(slice(None))
    out["bulk_temperatures"] = [float(t) for t in bulk]
    out["nu"] = nu
    out["nu_first_half"], out["nu_second_half"] = (
        nusselt(slice(0, half)),
        nusselt(slice(half, None)),
    )
    out["nu_halves_differ_pct"] = 100.0 * abs(out["nu_first_half"] - out["nu_second_half"]) / nu
    nu_gnielinski = ref.gnielinski_nusselt(re, fluid.prandtl)
    out["nu_gnielinski"] = nu_gnielinski
    out["nu_error_pct"] = ref.percent(nu, nu_gnielinski)
    # The length-averaged figure from the outlet's mixing-cup temperature, against Gnielinski with
    # its entrance factor.
    t_out = float(np.mean([s[0] for s in streams])) if streams else float("nan")
    hot_in, hot_out = WALL_TEMPERATURE - INLET_TEMPERATURE, WALL_TEMPERATURE - t_out
    if 0.0 < hot_out < hot_in:
        mean_difference = (hot_in - hot_out) / math.log(hot_in / hot_out)
        perimeter = math.pi * d if spec.shape == "pipe" else 4.0 * d
        heat = fluid.rho * speed * area * fluid.cp * (t_out - INLET_TEMPERATURE)
        h = heat / (perimeter * spec.length * d * mean_difference)
        out["t_out"] = t_out
        out["nu_mean"] = h * d / fluid.kappa
        out["nu_mean_gnielinski"] = nu_gnielinski * ref.entrance_factor(spec.length)
        out["nu_mean_error_pct"] = ref.percent(out["nu_mean"], out["nu_mean_gnielinski"])

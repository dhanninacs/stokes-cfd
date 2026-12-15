"""`results.forces`: the pressure and viscous force on each wall of a finished run.

A force monitor measures while the run solves; this answers for a run that had none, from the fields
it wrote. The agent makes the sums where the case is (`job.forces`, `stokes_agent.forces`), once per
run: the force and the moment about the origin on every wall, kept in the run's record. The total, a
direction, another moment centre and the coefficients are then arithmetic on those, so asking again
costs nothing and needs no host.

**Reading a large case takes a while** (the whole mesh is parsed), and a command runs on the session
thread, so the first ask starts a worker and answers ``state: "reading"``;
``results.forces_ready`` ``{run_id}`` or ``results.forces_failed`` ``{run_id, code, message}``
follows, as `run.iso_surface`'s cut does. ``wait: true`` (the CLI, a script) reads it in place.

Refused as ``results.forces_unavailable``: a run with no written fields, an imported case (its
fluid is its own), and a gas, whose density varies from cell to cell and is not written; a force
monitor measures those.
"""

from __future__ import annotations

import math
import threading
from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError, ValidationError
from stokes.log import fields as log_fields
from stokes.log import get_logger

log = get_logger(__name__)

UNAVAILABLE = "results.forces_unavailable"
#: A large case's mesh and fields are text: parsing millions of cells takes minutes.
READ_TIMEOUT_S = 1800.0
Vector = tuple[float, float, float]


@command(
    "results.forces",
    params=(
        ParamDef("run", "string", required=False, description="The run; default: the current one."),
        ParamDef(
            "walls", "array", required=False, description="Wall names to total; default: all."
        ),
        ParamDef(
            "direction",
            "array",
            required=False,
            description="[x, y, z]: also give the force along it, and the moment about it.",
        ),
        ParamDef(
            "centre", "array", required=False, description="[x, y, z] m: the moments' centre."
        ),
        ParamDef(
            "reference_velocity", "number", required=False, description="Coefficients: V, m/s."
        ),
        ParamDef("reference_area", "number", required=False, description="Coefficients: A, m2."),
        ParamDef(
            "reference_length", "number", required=False, description="A moment coefficient: L, m."
        ),
        ParamDef(
            "reference_density",
            "number",
            required=False,
            description="Coefficients: kg/m3; default: the run's fluid.",
        ),
        ParamDef("wait", "boolean", required=False, description="Read it before answering."),
    ),
    mutates=False,
)
def results_forces(
    ctx: CommandContext,
    run: str | None = None,
    walls: list[Any] | None = None,  # Any: JSON
    direction: list[Any] | None = None,
    centre: list[Any] | None = None,
    wait: bool = False,
    **references: float,
) -> dict[str, Any]:  # Any: JSON
    """The force (N) and moment (N m) of the fluid on the walls of a finished run.

    ``{run, state: "ready", time, walls: [{name, area, pressure, viscous, total, moment}],
    total: {...}, along?: {pressure, viscous, total, moment}, coefficients?: {force, moment?}}``,
    each force a vector; or ``{run, state: "reading"}`` while the host reads the case
    (``results.forces_ready`` follows). The steady force at the last written iteration."""
    from stokes.api.commands.run import _store
    from stokes.run.errors import RunNotFound

    store = _store(ctx)
    found = store.record(run) if run else store.newest_result()
    if found is None:
        raise RunNotFound(f"no finished run {run or ''}".strip())
    axis, about = _direction(direction), _vector(centre or [0.0, 0.0, 0.0], "centre")
    if not found.forces:
        asked = _reads(ctx, found)
        if not wait:
            _read_in_background(store, found, asked)
            return {"run": found.id, "state": "reading"}
        _read(store, found, asked)
    return _answer(found, walls, axis, about, references)


def _reads(ctx: CommandContext, found: Any) -> tuple[Any, dict[str, dict[str, float]]]:
    """The runner and the fluids of a run whose forces can be read, or why not."""
    from stokes.run.hosts import HostRegistry
    from stokes.run.records import EXTERNAL_ENGINE

    if not found.successful or not found.job or found.kind == "mesh":
        raise ValidationError("this run has no solved fields to take forces from", code=UNAVAILABLE)
    if found.engine == EXTERNAL_ENGINE:
        raise ValidationError(
            "an imported case's forces are its own: add a forces function to its controlDict",
            code=UNAVAILABLE,
        )
    fluids = found.fluids
    if not fluids:
        raise ValidationError(
            "this run was made before its fluid was recorded; run it again for the forces",
            code=UNAVAILABLE,
        )
    if any(f["density"] <= 0 for f in fluids.values()):
        raise ValidationError(
            "a gas's density varies, as that of two fluids does, and is not written; add a force "
            "monitor and run again",
            code=UNAVAILABLE,
        )
    return HostRegistry.of(ctx.session).runner(found.host or "local"), fluids


def _read(store: Any, found: Any, asked: tuple[Any, dict[str, dict[str, float]]]) -> None:
    """Ask the host for every fluid's walls and keep the answer in the record."""
    runner, fluids = asked
    walls: dict[str, Any] = {}
    time = ""
    for region, fluid in fluids.items():
        reply = runner.call(
            "job.forces",
            job=found.job,
            timeout=READ_TIMEOUT_S,
            region=region,
            **fluid,
        )
        time = str(reply.get("time") or "")
        for name, values in (reply.get("walls") or {}).items():
            # The walls two regions share carry the region's name already (`<a>_to_<b>`).
            kept = walls.get(name)
            walls[name] = values if kept is None else _sum([kept, values])
    store.update(found.id, forces={"time": time, "walls": walls})


def _read_in_background(
    store: Any, found: Any, asked: tuple[Any, dict[str, dict[str, float]]]
) -> None:
    """`_read` on a worker, one per run at a time, announced by its event."""
    name = f"stokes-forces-{found.id}"
    if any(t.name == name and t.is_alive() for t in threading.enumerate()):
        return

    def work() -> None:
        try:
            _read(store, found, asked)
        except StokesError as exc:
            store.emit_event(
                "results.forces_failed",
                {"run_id": found.id, "code": exc.code, "message": str(exc)},
            )
            return
        except Exception as exc:
            log.warning("reading forces failed", exc_info=True, extra=log_fields(run=found.id))
            store.emit_event(
                "results.forces_failed",
                {"run_id": found.id, "code": UNAVAILABLE, "message": str(exc)},
            )
            return
        store.emit_event("results.forces_ready", {"run_id": found.id})

    threading.Thread(target=work, name=name, daemon=True).start()


# ---------------------------------------------------------------- arithmetic on the sums

_PARTS = ("pressure", "viscous", "moment_pressure", "moment_viscous")


def _sum(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {p: [math.fsum(r[p][i] for r in rows) for i in range(3)] for p in _PARTS}
    out["area"] = math.fsum(float(r["area"]) for r in rows)
    return out


def _row(name: str, data: dict[str, Any], centre: Vector) -> dict[str, Any]:
    """A wall's force and its moment about ``centre``: ``M_c = M_0 - c x F``."""
    force = [p + v for p, v in zip(data["pressure"], data["viscous"], strict=True)]
    arm = _cross(centre, force)
    origin = zip(data["moment_pressure"], data["moment_viscous"], arm, strict=True)
    return {
        "name": name,
        "area": data["area"],
        "pressure": data["pressure"],
        "viscous": data["viscous"],
        "total": force,
        "moment": [p + v - a for p, v, a in origin],
    }


def _cross(a: Vector, b: list[float]) -> Vector:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _dot(a: Vector, b: list[float]) -> float:
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def _answer(
    found: Any,
    wanted: list[Any] | None,
    axis: Vector | None,
    centre: Vector,
    references: dict[str, float],
) -> dict[str, Any]:
    walls: dict[str, Any] = found.forces.get("walls") or {}
    names = [str(n) for n in wanted] if wanted else list(walls)
    missing = next((n for n in names if n not in walls), None)
    if missing is not None or not names:
        raise ValidationError(
            f"this run has no wall {missing!r}; it has {', '.join(walls) or 'none'}",
            code="results.unknown_surface",
            details={"surface": missing},
        )
    total = _row("total", _sum([walls[n] for n in names]), centre)
    out: dict[str, Any] = {
        "run": found.id,
        "state": "ready",
        "time": found.forces.get("time"),
        "walls": [_row(n, walls[n], centre) for n in names],
        "total": total,
    }
    if axis is not None:
        out["along"] = {
            key: _dot(axis, total[key]) for key in ("pressure", "viscous", "total", "moment")
        }
        coefficients = _coefficients(found, out["along"], references)
        if coefficients:
            out["coefficients"] = coefficients
    return out


def _coefficients(
    found: Any, along: dict[str, float], references: dict[str, float]
) -> dict[str, float]:
    """``F / (½ rho V² A)`` and, with a length, ``M / (½ rho V² A L)``; none without V and A."""
    speed, area = references.get("reference_velocity"), references.get("reference_area")
    if not speed or not area or speed < 0 or area < 0:
        return {}
    fluids: list[dict[str, float]] = list(found.fluids.values())
    own = fluids[0]["density"] if fluids else 0.0
    rho = references.get("reference_density") or own
    base = 0.5 * rho * speed * speed * area
    if base <= 0:
        return {}
    out = {"force": along["total"] / base}
    length = references.get("reference_length")
    if length and length > 0:
        out["moment"] = along["moment"] / (base * length)
    return out


def _vector(raw: list[Any], what: str) -> Vector:  # Any: JSON
    numbers = [float(v) for v in raw if isinstance(v, int | float) and not isinstance(v, bool)]
    if len(raw) != 3 or len(numbers) != 3 or not all(math.isfinite(v) for v in numbers):
        raise ValidationError(f"{what} is three numbers", details={"parameter": what})
    return (numbers[0], numbers[1], numbers[2])


def _direction(raw: list[Any] | None) -> Vector | None:
    from stokes.model.monitors import unit_vector

    if raw is None:
        return None
    unit = unit_vector(_vector(raw, "direction"))
    if unit is None:
        raise ValidationError("direction is zero", details={"parameter": "direction"})
    return unit

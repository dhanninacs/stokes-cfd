"""The facts of a results report, gathered from the model and the run, and the file they make.

`run.report` and the download route both call :func:`build_report`, so the two say the same thing.
Everything here is read from what other commands answer (`run.fields`, `run.residuals`, the mesh's
status, the boundaries' own rule for which values are in use); nothing is computed again.

**The set-up is the model's as it is now.** A run records what it was made from as a hash, not as a
copy, so when the model has changed since, the report says so above the set-up.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from stokes.model.nodes import Node
    from stokes.post.report import ReportImage, ReportSection
    from stokes.run.records import RunRecord
    from stokes.run.store import RunStore

log = logging.getLogger(__name__)

#: The solver settings a report prints, when they are set (the rest are numerics with defaults).
SETTINGS = (
    "turbulence",
    "energy",
    "density_model",
    "radiation",
    "wall_emissivity",
    "absorption_coefficient",
    "transient",
    "delta_t",
    "end_time",
    "iterations",
    "residual_target",
    "gravity",
    "operating_pressure",
    "initial_temperature",
)
#: The settings that mean something only for a transient run, or only for a steady one.
TRANSIENT_ONLY = ("delta_t", "end_time")
STEADY_ONLY = ("iterations", "residual_target")
ENERGY_ONLY = ("density_model", "initial_temperature", "operating_pressure")
#: Printed for a run with radiation only, the model's name with them.
RADIATION_ONLY = ("radiation", "wall_emissivity", "absorption_coefficient")

#: The values a boundary uses only with a turbulence model, or only with the energy equation.
TURBULENCE_VALUES = ("turbulence", "intensity", "viscosity_ratio", "length_scale")
THERMAL_VALUES = (
    "temperature",
    "backflow_temperature",
    "heat",
    "thermal",
    "heat_flux",
    "heat_transfer_coefficient",
    "ambient_temperature",
)
RADIATION_VALUES = ("emissivity", "radiation_temperature")
#: checkMesh's numbers a reader judges a mesh by, with their labels and units.
QUALITY = (
    ("max_non_ortho", "Largest non-orthogonality", " deg"),
    ("avg_non_ortho", "Mean non-orthogonality", " deg"),
    ("max_skewness", "Largest skewness", ""),
    ("max_aspect_ratio", "Largest aspect ratio", ""),
    ("min_volume", "Smallest cell", " m3"),
    ("max_volume", "Largest cell", " m3"),
    ("failed_checks", "Failed checks", ""),
)

Rows = list[tuple[str, ...]]


def _text(value: Any) -> str:  # Any: a JSON parameter value
    """A parameter's value as a report prints it."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, list):
        return ", ".join(_text(v) for v in value)
    return str(value).replace("_", " ")


def _shown(session: Any, node: Node, name: str) -> str:  # Any: Session
    """A node's parameter in the project's display unit, or "" when it is not set."""
    from stokes.api.summaries import summarise

    summary = summarise(session.require_project(), node)
    display = (summary.get("displays") or {}).get(name)
    if display is not None:
        return str(display)
    value = summary["params"].get(name)
    return "" if value is None or value in ("", []) else _text(value)


def _number(value: Any) -> float:  # Any: a float, or a quantity holding one
    held = getattr(value, "value", value)
    return float(held) if isinstance(held, int | float) else 0.0


def _radiates(params: Any) -> bool:  # Any: node params
    return str(params.get("radiation") or "none") != "none"


def _settings(session: Any) -> Rows:  # Any: Session
    from stokes.engines.model import SETTINGS_PATH

    project = session.require_project()
    node = project.find(SETTINGS_PATH)
    if node is None:
        return []
    labels = {p.name: p.label for p in project.registry.get(node.type).params}
    transient, energy = bool(node.params.get("transient")), bool(node.params.get("energy"))
    left_out = {
        *(STEADY_ONLY if transient else TRANSIENT_ONLY),
        *(() if energy else ENERGY_ONLY),
        *(() if _radiates(node.params) else RADIATION_ONLY),
    }
    rows: Rows = []
    for name in SETTINGS:
        text = "" if name in left_out or name not in labels else _shown(session, node, name)
        if name == "gravity" and not any(_number(v) for v in node.params.get("gravity") or ()):
            text = ""
        if text:
            rows.append((labels[name], text))
    return rows


def _regions(session: Any) -> Rows:  # Any: Session
    project = session.require_project()
    rows: Rows = []
    for node in project.root.walk():
        if node.type == "region":
            material = project.find(str(node.params.get("material") or ""))
            name = material.name if material is not None else "no material"
            rows.append((node.name, str(node.params.get("kind") or ""), name))
    return rows


def _boundaries(session: Any) -> Rows:  # Any: Session
    """Each boundary with its kind and the values that kind uses, by the catalogue's own rule."""
    from stokes.engines.model import SETTINGS_PATH
    from stokes.physics.conditions.catalogue import BY_ID

    project = session.require_project()
    solver = project.find(SETTINGS_PATH)
    solved = solver.params if solver is not None else {}
    unused = {
        *(TURBULENCE_VALUES if str(solved.get("turbulence") or "laminar") == "laminar" else ()),
        *(() if solved.get("energy") else THERMAL_VALUES),
        *(() if _radiates(solved) else RADIATION_VALUES),
    }
    rows: Rows = []
    for node in project.root.walk():
        if node.type != "boundary":
            continue
        kind = BY_ID.get(str(node.params.get("kind") or ""))
        labels = {p.name: p.label for p in project.registry.get("boundary").params}
        profiles = node.params.get("profiles") or {}
        values = []
        for use in kind.uses(node.params) if kind is not None else ():
            if use.name in unused:
                continue
            text = _shown(session, node, use.name)
            if use.name in profiles:
                text = "varies in time"
            if text:
                values.append(f"{labels.get(use.name, use.name)}: {text}")
        label = kind.label if kind is not None else str(node.params.get("kind") or "")
        rows.append((node.name, label, "; ".join(values)))
    return rows


def _mesh(session: Any, used: str) -> Rows:  # Any: Session
    """The mesh's counts and quality; `used` is the mesh result the run was solved on."""
    from stokes.mesh.service import MeshService

    status = MeshService.of(session).status()
    if not status.get("result"):
        return []
    rows: Rows = [("Cells", f"{int(status['cells']):,}")]
    rows += [(k.capitalize(), f"{int(v):,}") for k, v in (status.get("nodes") or {}).items()]
    rows.append(("Quality check", "passed" if status.get("ok") else "not passed"))
    quality = status.get("quality") or {}
    for name, label, unit in QUALITY:
        value = quality.get(name)
        if isinstance(value, int | float) and not isinstance(value, bool):
            rows.append((label, f"{value:.4g}{unit}"))
    if status.get("stale"):
        rows.append(("State", "the model has changed since this mesh"))
    if used and used != str(status["result"]):
        rows.append(("Run", "solved on another mesh than this one"))
    return rows


def _monitors(record: RunRecord, pressure: str) -> Rows:
    """The run's last value of every number its monitors hold, one row for each surface."""
    units = {"flow_rate": "m3/s", "p_mean": pressure, "T_area": "K", "T_mean": "K"}
    names = {"flow_rate": "Flow rate (out of the fluid)", "p_mean": "Mean pressure"}
    rows: Rows = []
    for surface, held in (record.monitors or {}).items():
        for name, value in held.items() if isinstance(held, dict) else ():
            if isinstance(value, int | float) and not isinstance(value, bool):
                label = names.get(name, name.replace("_", " "))
                rows.append((str(surface), label, f"{value:.6g}", units.get(name, "")))
    return rows


def _measured(session: Any) -> Rows:  # Any: Session
    from stokes.model.reference_data import REFERENCE_TYPE

    rows: Rows = []
    for node in session.require_project().root.walk():
        if node.type == REFERENCE_TYPE:
            p = node.params
            count = len((p.get("points") or {}).get("x") or [])
            rows.append((str(p.get("name")), str(p.get("field")), str(count), str(p.get("source"))))
    return rows


def report_sections(session: Any, record: RunRecord, fields: list[Any]) -> list[ReportSection]:
    """The report's tables in reading order: set-up, mesh, then what the run answered."""
    from stokes.post.report import ReportSection

    units = {str(f.get("name")): str(f.get("units") or "") for f in fields if isinstance(f, dict)}
    changed = "The model has changed since this run; the set-up below is the model's as it is now."
    note = changed if record.stale else ""
    residuals = [(name, f"{value:.3g}") for name, value in (record.last_residuals or {}).items()]
    return [
        ReportSection("Set-up", (), tuple(_settings(session)), note),
        ReportSection("Materials", ("Region", "Kind", "Material"), tuple(_regions(session))),
        ReportSection("Boundaries", ("Name", "Kind", "Values"), tuple(_boundaries(session))),
        ReportSection("Mesh", (), tuple(_mesh(session, record.mesh_result))),
        ReportSection("Final residuals", ("Field", "Residual"), tuple(residuals)),
        ReportSection(
            "Monitors",
            ("Surface", "Value", "Last", "Units"),
            tuple(_monitors(record, units.get("p", ""))),
        ),
        ReportSection(
            "Measured data", ("Name", "Field", "Points", "File"), tuple(_measured(session))
        ),
    ]


def build_report(
    session: Any,  # Any: Session
    store: RunStore,
    run_id: str | None,
    notes: str = "",
    images: tuple[ReportImage, ...] = (),
) -> tuple[str, str]:
    """The run's id and its report as HTML. `run.not_found` for a run there is none of."""
    from dataclasses import replace

    from stokes.errors import StokesError
    from stokes.post.report import report_from_run, report_html
    from stokes.run.errors import RunNotFound

    found = store.record(run_id)
    if found is None:
        raise RunNotFound(f"no run {run_id or '(current)'}")
    fields = store.fields_status(found.id).get("fields") or []
    report = report_from_run(
        project=session.require_project().name,
        run_id=found.id,
        record=found,
        fields={"fields": fields},
        residuals=store.residuals(found.id),
        images=images,
        notes=notes,
    )
    try:
        sections = tuple(report_sections(session, found, fields))
    except StokesError:
        # A model too broken to describe still has a run worth reporting.
        log.warning("the report's set-up could not be read", exc_info=True)
        sections = ()
    return found.id, report_html(replace(report, sections=sections))

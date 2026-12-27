"""`mesh.study_*`: does the answer still change when the cells get smaller? (ADR-0034 addendum)

`mesh.study_create` meshes and solves the case at three cell sizes on private copies
(`stokes.api.mesh_study`), and `mesh.study_result` compares chosen outputs and gives the Grid
Convergence Index (`stokes.post.gci`).

None of these is journaled, as `shape.optimise` is not: the study changes nothing in the model, and
a replay must not start six jobs.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.model import SETTINGS_PATH

DEFAULT_RATIO = 1.5
MIN_RATIO, MAX_RATIO = 1.2, 3.0

STUDY = ParamDef(
    "study", "string", required=False, description="The study's id; default: the newest."
)
WAIT = ParamDef(
    "wait",
    "boolean",
    required=False,
    default=False,
    description="Return when it has finished (not allowed on the server thread).",
)


def _studies(ctx: CommandContext) -> Any:  # Any: MeshStudies, imported late
    from stokes.api.mesh_study import MeshStudies

    return MeshStudies.of(ctx.session)


def _refuse_wait(ctx: CommandContext, wait: bool) -> None:
    from stokes.errors import ValidationError
    from stokes.geometry.store import GeometryStore

    if wait and GeometryStore.of(ctx.session).blocks_session():
        raise ValidationError("wait=true would block the server; follow the mesh_study.* events")


def _cells_now(ctx: CommandContext) -> tuple[float, int]:
    """About the cells the project's own sizes give, and the limit; refused when it cannot mesh."""
    from stokes.api.mesh_study import MeshStudyError

    setup = ctx.session.execute("setup.check")
    wrong = next((f for f in setup["findings"] if f["severity"] == "error"), None)
    if wrong is not None:
        raise MeshStudyError(
            f"this case cannot be solved yet: {wrong['message']}", code="mesh.study_not_ready"
        )
    return cells_now(ctx)


def cells_now(ctx: CommandContext) -> tuple[float, int]:
    """The same for a case that only has to be meshed."""
    from stokes.api.mesh_study import MeshStudyError
    from stokes.mesh.service import MeshService
    from stokes.mesh.snapshot import snapshot_for

    service = MeshService.of(ctx.session)
    prepared = service.prepared()
    findings = prepared["precheck"].get("findings") or []
    blocked = next((f for f in findings if f.get("severity") == "block"), None)
    if blocked is not None:
        raise MeshStudyError(
            f"this case cannot be meshed yet: {blocked['message']}", code="mesh.study_not_ready"
        )
    settings = ctx.session.require_project().get(SETTINGS_PATH)
    limit = int(settings.params.get("max_cells") or 0)
    estimate = prepared.get("estimate")
    if estimate is not None:
        return 0.5 * (float(estimate["low"]) + float(estimate["high"])), limit
    return float(service._cells(snapshot_for(ctx.session, settings))), limit


@command(
    "mesh.study_create",
    params=(
        ParamDef(
            "ratio",
            "number",
            required=False,
            default=DEFAULT_RATIO,
            description="How many times larger each mesh's cells are than the next finer one's "
            f"({MIN_RATIO} to {MAX_RATIO}).",
        ),
        ParamDef(
            "surfaces",
            "array",
            required=False,
            description="Extra outputs to compare, beside every stream's pressure drop, outlet "
            "temperature, heat, flow and flow split: [{surface, quantity, field?, plane?}] as "
            "results.surface_integrals names them.",
        ),
        WAIT,
    ),
    mutates=False,
)
def mesh_study_create(
    ctx: CommandContext,
    ratio: float = DEFAULT_RATIO,
    surfaces: list[Any] | None = None,
    wait: bool = False,
) -> dict[str, Any]:
    """Mesh and solve the case at three cell sizes, to see if the mesh still changes the answer.

    The medium mesh has the project's own sizes; every size in the model is multiplied by ``ratio``
    for the coarse one and divided by it for the fine one. The three run one after another on
    copies, coarsest first; the project stays as it is and can be edited meanwhile. Each step is a
    ``mesh_study.progress`` event and the end a ``mesh_study.finished``. Answers the study's record;
    read the comparison with mesh.study_result.
    """
    from stokes.api.mesh_study import LEVELS, MeshStudyError, estimated_cells, now
    from stokes.api.mesh_study_outputs import check_surfaces
    from stokes.model.ids import new_id

    _refuse_wait(ctx, wait)
    project = ctx.session.require_project()
    ratio = float(ratio)
    if not MIN_RATIO <= ratio <= MAX_RATIO:
        raise MeshStudyError(
            f"the ratio is {MIN_RATIO} to {MAX_RATIO}; got {ratio:g}", code="mesh.study_invalid"
        )
    extra = check_surfaces(surfaces)
    studies = _studies(ctx)
    studies.root()  # refuses an unsaved project before anything is worked out
    if studies.busy() is not None:
        raise MeshStudyError(
            "a mesh study is already running; wait for it or cancel it", code="mesh.study_busy"
        )
    cells, limit = _cells_now(ctx)
    settings = project.get(SETTINGS_PATH).params
    dimensions = 2 if str(settings.get("two_d") or "off") != "off" else 3
    factors = (ratio, 1.0, 1.0 / ratio)
    expected = [estimated_cells(cells, factor, dimensions) for factor in factors]
    if limit and expected[-1] > limit:
        raise MeshStudyError(
            f"the fine mesh would have about {expected[-1]:,} cells, over the limit of {limit:,}: "
            "use a smaller ratio, a larger base size, or raise the limit",
            code="mesh.study_too_large",
            details={"cells": expected, "max_cells": limit},
        )
    base = float(settings["base_size"].value)
    notes = []
    layered = int(settings.get("layers") or 0) > 0
    if layered and str(settings.get("layer_mode")) == "first_height":
        notes.append(
            "The first layer height is the same on all three meshes, so the cells at the wall are "
            "not refined with the rest."
        )
    levels = [
        {
            "name": name,
            "factor": factor,
            "base_size": base * factor,
            "expected_cells": count,
            "state": "queued",
            "step": "",
            "cells": 0,
            "mesh_ok": False,
            "mesh_job": "",
            "run_job": "",
            "host": "",
            "run_state": "",
            "iterations": 0,
            "seconds": 0.0,
            "values": {},
            "error": "",
        }
        for name, factor, count in zip(LEVELS, factors, expected, strict=True)
    ]
    record: dict[str, Any] = {
        "id": new_id("n"),
        "created": now(),
        "home": str(ctx.session.project_path),
        "state": "queued",
        "error": "",
        "ratio": ratio,
        "dimensions": dimensions,
        "surfaces": extra,
        "notes": notes,
        "seconds": 0.0,
        "levels": levels,
    }
    studies.prepare(record, project)
    studies.start(record, wait)
    return dict(studies.record(record["id"]))


@command("mesh.study_status", params=(STUDY,), mutates=False)
def mesh_study_status(ctx: CommandContext, study: str | None = None) -> dict[str, Any]:
    """Where a study is: its state, and each level's state, step, cell count and error."""
    return dict(_studies(ctx).record(study))


@command("mesh.study_list", params=(), mutates=False)
def mesh_study_list(ctx: CommandContext) -> dict[str, Any]:
    """The project's mesh studies, oldest first, and the id of the one running (or null)."""
    if ctx.session.project_path is None:
        return {"studies": [], "running": None}
    studies = _studies(ctx)
    return {"studies": studies.records(), "running": studies.busy()}


@command("mesh.study_cancel", params=(), mutates=False)
def mesh_study_cancel(ctx: CommandContext) -> dict[str, Any]:
    """Stop the running study: its mesh or run is cancelled. The finished levels are kept, and
    mesh.study_resume does the rest."""
    return {"cancelled": bool(_studies(ctx).cancel())}


@command("mesh.study_resume", params=(STUDY, WAIT), mutates=False)
def mesh_study_resume(
    ctx: CommandContext, study: str | None = None, wait: bool = False
) -> dict[str, Any]:
    """Run the levels a cancelled, failed or interrupted study has not finished. They use the model
    as it was when the study was made."""
    from stokes.api.mesh_study import UNFINISHED, MeshStudyError

    _refuse_wait(ctx, wait)
    studies = _studies(ctx)
    record = studies.record(study)
    if record["state"] not in UNFINISHED:
        raise MeshStudyError(
            f"this study is {record['state']}; there is nothing to resume",
            code="mesh.study_invalid",
        )
    if record.get("home") != str(ctx.session.project_path):
        raise MeshStudyError(
            "this study was made in another copy of the project; start a new one here",
            code="mesh.study_invalid",
        )
    studies.start(record, wait)
    return dict(studies.record(record["id"]))


@command(
    "mesh.study_remove",
    params=(ParamDef("study", "string", description="The study's id."),),
    mutates=False,
)
def mesh_study_remove(ctx: CommandContext, study: str) -> dict[str, Any]:
    """Delete a study with its three meshes and runs. `jobs_left` names any the host kept because
    it could not be reached."""
    return {"removed": study, "jobs_left": list(_studies(ctx).remove(study))}


@command(
    "mesh.study_result",
    params=(
        STUDY,
        ParamDef(
            "outputs",
            "array",
            required=False,
            description="Which outputs, by the keys in `available` (pressure_drop, "
            "outlet_temperature, flow_split.<outlet>...). Default: the first of pressure drop, "
            "outlet temperature and flow split the case has, and any surface output.",
        ),
    ),
    mutates=False,
)
def mesh_study_result(
    ctx: CommandContext, study: str | None = None, outputs: list[Any] | None = None
) -> dict[str, Any]:
    """A finished study's outputs against the cell count, with the Grid Convergence Index.

    Each of `outputs` has the three `cells` and `values` (coarse, medium, fine), the observed
    `order`, the `extrapolated` value, the `change` from medium to fine and the `gci` (fractions),
    and the answer as a `sentence`. Where the values rise and fall or drift apart there is no
    index: `verdict` is `oscillatory` or `divergent` and the sentence says what to do. `cautions`
    lists what weakens the comparison, such as a level that stopped before it converged.
    """
    from stokes.api.mesh_study import MeshStudyError
    from stokes.api.mesh_study_outputs import answer, available, chosen

    record = _studies(ctx).record(study)
    if record["state"] != "done":
        done = sum(level["state"] == "done" for level in record["levels"])
        raise MeshStudyError(
            f"the study is {record['state']} with {done} of 3 meshes solved; a comparison needs "
            "all three",
            code="mesh.study_unfinished",
            details={"state": record["state"], "done": done},
        )
    cautions = list(record.get("notes") or [])
    for level in record["levels"]:
        if level["run_state"] == "done_unconverged":
            cautions.append(
                f"The {level['name']} run stopped before it converged, so part of the change is "
                "the solver's, not the mesh's."
            )
        if not level["mesh_ok"]:
            cautions.append(f"The {level['name']} mesh did not pass its quality limits.")
    return {
        "study": record["id"],
        "ratio": record["ratio"],
        "levels": record["levels"],
        "available": available(record),
        "outputs": [answer(record, key) for key in chosen(record, outputs)],
        "cautions": cautions,
    }

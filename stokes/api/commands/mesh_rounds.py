"""`mesh.adapt_rounds` and its companions: refine by the run, several times, until the answer stands
still (`stokes.api.mesh_rounds`).

Starting, reading, stopping and removing are not journaled, as `mesh.study_create` is not: they
change nothing in the model, and a replay must not start the jobs again.
"""

from __future__ import annotations

from typing import Any

from stokes.api.commands.mesh_adapt import NAME
from stokes.api.commands.mesh_study import WAIT, _cells_now
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.model import SETTINGS_PATH

ROUNDS = ParamDef(
    "adaptation", "string", required=False, description="The id; default: the newest."
)
DEFAULT_ROUNDS = 5
DEFAULT_TOLERANCE = 0.01


def _rounds(ctx: CommandContext) -> Any:  # Any: MeshRounds, imported late
    from stokes.api.mesh_rounds import MeshRounds

    return MeshRounds.of(ctx.session)


def _invalid(why: str) -> Exception:
    from stokes.api.mesh_study import MeshStudyError

    return MeshStudyError(why, code="mesh.study_invalid")


def _refuse_wait(ctx: CommandContext, wait: bool) -> None:
    from stokes.errors import ValidationError
    from stokes.geometry.store import GeometryStore

    if wait and GeometryStore.of(ctx.session).blocks_session():
        raise ValidationError("wait=true would block the server; follow the mesh_rounds.* events")


@command(
    "mesh.adapt_rounds",
    params=(
        ParamDef(
            "field",
            "string",
            required=False,
            default="U",
            description="What to follow, as mesh.adapt has it: wakes, shocks, heat, free_surface, "
            "or a field such as U.",
        ),
        ParamDef(
            "tolerance",
            "number",
            required=False,
            default=DEFAULT_TOLERANCE,
            description="Stop when every number watched moves by less than this part of it from "
            "one round to the next: 0.0001 to 0.2.",
        ),
        ParamDef(
            "rounds",
            "integer",
            required=False,
            default=DEFAULT_ROUNDS,
            description="The most meshes to make, the first one included: 2 to 8.",
        ),
        ParamDef(
            "max_cells",
            "integer",
            required=False,
            description="A mesh of more cells is not solved, and ends the rounds. Default: the "
            "limit in the mesh settings.",
        ),
        ParamDef(
            "outputs",
            "array",
            required=False,
            description="The numbers to watch, as mesh.study_result names them (pressure_drop, "
            "outlet_temperature, heat, flow_split.<outlet>, surface_1). Default: the pressure "
            "drops, the flow splits and the surface outputs; the heat too when heat is followed.",
        ),
        ParamDef(
            "surfaces",
            "array",
            required=False,
            description="Extra numbers to watch: [{surface, quantity, field?, plane?}], as "
            "mesh.study_create takes them.",
        ),
        ParamDef("share", "number", required=False, description="As mesh.adapt has it."),
        ParamDef("smallest", "any", required=False, description="As mesh.adapt has it."),
        ParamDef(
            "coarsen",
            "boolean",
            required=False,
            default=True,
            description="Cells made small in an earlier round and not needed any more grow again.",
        ),
        WAIT,
    ),
    mutates=False,
)
def mesh_adapt_rounds(
    ctx: CommandContext,
    field: str = "U",
    tolerance: float = DEFAULT_TOLERANCE,
    rounds: int = DEFAULT_ROUNDS,
    max_cells: int | None = None,
    outputs: list[Any] | None = None,
    surfaces: list[Any] | None = None,
    share: float | None = None,
    smallest: Any = None,  # Any: a quantity's text or a number
    coarsen: bool = True,
    wait: bool = False,
) -> dict[str, Any]:
    """Mesh, solve, refine where the run says so, and again, until the answer stands still.

    The rounds are made on a copy, so the project stays as it is and can be edited meanwhile; each
    starts from the run before it. Start from a coarse mesh: that is what makes this cheaper than
    one fine mesh. `mesh_rounds.progress` and `mesh_rounds.finished` are the events, and
    mesh.adapt_result has the rounds and the verdict. mesh.adapt_use then takes the last round over.
    Needs what mesh.adapt needs, and a project that has been saved.
    """
    from stokes.api.mesh_rounds import MOST, new_round
    from stokes.api.mesh_study import MeshStudyError, now
    from stokes.api.mesh_study_outputs import check_surfaces
    from stokes.model.ids import new_id

    _refuse_wait(ctx, wait)
    project = ctx.session.require_project()
    if not 1e-4 <= float(tolerance) <= 0.2:
        raise _invalid(f"the tolerance is 0.0001 to 0.2, as a part of the number; got {tolerance}")
    if not 2 <= int(rounds) <= MOST:
        raise _invalid(f"rounds is 2 to {MOST}; got {rounds}")
    if field == "eddies":
        raise _invalid("cells for an LES are asked for once, not in rounds; use mesh.adapt")
    made = _rounds(ctx)
    made.root()  # refuses an unsaved project before anything is worked out
    if made.busy() is not None:
        raise MeshStudyError(
            "a mesh is being refined in rounds already; wait for it or cancel it",
            code="mesh.study_busy",
        )
    extra = check_surfaces(surfaces)
    _refuse_mesher(project)
    _cells, limit = _cells_now(ctx)
    budget = int(max_cells or limit or 0)
    if budget < 100:
        raise _invalid("give max_cells: the most cells a round may have")
    follow = {"field": field, "coarsen": bool(coarsen)}
    follow |= {"share": float(share)} if share is not None else {}
    follow |= {"smallest": smallest} if smallest is not None else {}
    record: dict[str, Any] = {
        "id": new_id("n"),
        "created": now(),
        "home": str(ctx.session.project_path),
        "state": "queued",
        "error": "",
        "ended": "",
        "follow": follow,
        "tolerance": float(tolerance),
        "rounds": int(rounds),
        "max_cells": budget,
        "outputs": [str(key) for key in outputs or []],
        "surfaces": extra,
        "seconds": 0.0,
        "levels": [new_round(0)],
    }
    made.prepare(record, project)
    made.start(record, wait)
    return _answer(made, record["id"])


def _refuse_mesher(project: Any) -> None:  # Any: Project
    """Refuse a mesher that cannot follow a run **now**, not after the first round is solved."""
    from stokes.mesh.model import CFMESH_MESHERS

    settings = project.find(SETTINGS_PATH)
    mesher = str(settings.params.get("mesher") or "") if settings is not None else ""
    if mesher not in CFMESH_MESHERS:
        raise _invalid(
            f"the mesher {mesher!r} cannot follow a run; choose one of {', '.join(CFMESH_MESHERS)}"
        )


def _answer(made: Any, which: str | None) -> dict[str, Any]:  # Any: MeshRounds
    from stokes.api.mesh_rounds import answer

    return answer(made.record(which))


@command("mesh.adapt_result", params=(ROUNDS,), mutates=False)
def mesh_adapt_result(ctx: CommandContext, adaptation: str | None = None) -> dict[str, Any]:
    """Where mesh.adapt_rounds is, or how it ended: each round's cells, numbers and how far they
    moved, and the `verdict` in words. `state` is `none` when nothing was refined in rounds yet."""
    made = _rounds(ctx)
    if adaptation is None and not made.records():
        return {"state": "none", "next": [{"command": "mesh.adapt_rounds", "params": {}}]}
    return _answer(made, adaptation)


@command("mesh.adapt_cancel", params=(), mutates=False)
def mesh_adapt_cancel(ctx: CommandContext) -> dict[str, Any]:
    """Stop the rounds: the mesh or run under way is cancelled. mesh.adapt_resume goes on."""
    return {"cancelled": bool(_rounds(ctx).cancel())}


@command(
    "mesh.adapt_resume",
    params=(
        ROUNDS,
        ParamDef("rounds", "integer", required=False, description="Allow this many now: 2 to 8."),
        ParamDef("max_cells", "integer", required=False, description="Allow this many cells now."),
        WAIT,
    ),
    mutates=False,
)
def mesh_adapt_resume(
    ctx: CommandContext,
    adaptation: str | None = None,
    rounds: int | None = None,
    max_cells: int | None = None,
    wait: bool = False,
) -> dict[str, Any]:
    """Go on with rounds that were cancelled, cut off or failed, from the round they were in; or,
    with more `rounds` or `max_cells` allowed, with ones that ended there before they settled."""
    from stokes.api.mesh_rounds import MOST, go_on

    _refuse_wait(ctx, wait)
    if rounds is not None and not 2 <= int(rounds) <= MOST:
        raise _invalid(f"rounds is 2 to {MOST}; got {rounds}")
    made = _rounds(ctx)
    record = made.record(adaptation)
    if record.get("home") != str(ctx.session.project_path):
        raise _invalid("these rounds were made in another copy of the project; start new ones here")
    go_on(record, rounds, max_cells)
    made.start(record, wait)
    return _answer(made, record["id"])


@command(
    "mesh.adapt_remove",
    params=(ParamDef("adaptation", "string", description="The id of the rounds."),),
    mutates=False,
)
def mesh_adapt_remove(ctx: CommandContext, adaptation: str) -> dict[str, Any]:
    """Delete rounds with their meshes and runs; what mesh.adapt_use took over stays."""
    return {"removed": adaptation, "jobs_left": list(_rounds(ctx).remove(adaptation))}


@command(
    "mesh.adapt_use",
    params=(
        ROUNDS,
        ParamDef("values", "object", required=False, description="Filled in for the journal."),
    ),
)
def mesh_adapt_use(
    ctx: CommandContext,
    adaptation: str | None = None,
    values: dict[str, Any] | None = None,  # Any: JSON
) -> dict[str, Any]:
    """Take the last good round over into the project. Its finished run is then among the project's
    runs, and one refinement, from_solution, makes the same mesh at the next mesh.generate. One undo
    step for the refinement; the runs stay."""
    from stokes.api.mesh_rounds import take_over
    from stokes.mesh.refinements import refinement_nodes

    session = ctx.session
    project = session.require_project()
    done = ""
    if values is None:
        made = _rounds(ctx)
        record = made.record(adaptation)
        if record["state"] != "done":
            raise _invalid(f"these rounds are {record['state']}; wait for them or resume them")
        source, done = take_over(session, made, record)
        follow = dict(record["follow"])
        smallest = follow.pop("smallest", None)
        values = {"run": source, **follow}
        if smallest is None:
            base = project.get(SETTINGS_PATH).params["base_size"]
            smallest = 0.125 * float(getattr(base, "value", base))
        values["cell_size"] = smallest
    ctx.record(values=values)
    node = next((n for n in refinement_nodes(project) if n.params.get("shape") == "solution"), None)
    if node is None:
        found = session.execute("mesh.refine_add", shape="solution", name=NAME, **values)
    else:
        found = session.execute("mesh.refine_set", refinement=node.id, **values)
    return {
        "refinement": found["id"],
        "run": done,
        "follows": values["run"],
        "next": [
            {"command": "mesh.generate", "params": {}},
            {"command": "run.start", "params": {"start_from": done}},
        ],
    }

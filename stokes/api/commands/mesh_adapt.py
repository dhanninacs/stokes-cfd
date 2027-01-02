"""`mesh.adapt`: smaller cells where a finished run says they are needed (`stokes.mesh.adapt`)."""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.errors import MeshInvalid

NAME = "from_solution"


@command(
    "mesh.adapt",
    params=(
        ParamDef("run", "string", required=False, description="A finished run; default: current."),
        ParamDef(
            "field",
            "string",
            required=False,
            description="What to follow: wakes (shear layers and wakes, by the total pressure), "
            "shocks (by the Mach number), heat, free_surface; or a field the run wrote: U "
            "(default), T, p, k; or eddies: cells fine enough for an LES, from a steady run "
            "(results.les_check).",
        ),
        ParamDef(
            "share",
            "number",
            required=False,
            description="The cells holding this share of the changes are halved: 0.05 to 0.95, "
            "default 0.5.",
        ),
        ParamDef(
            "smallest",
            "any",
            required=False,
            description="No cell is asked to be smaller: '0.2 [mm]'. Default: base size / 8.",
        ),
        ParamDef(
            "coarsen",
            "boolean",
            required=False,
            description="Cells an earlier round made small and that are not needed any more may "
            "grow again. Default: as the refinement has it, at first no.",
        ),
    ),
)
def mesh_adapt(
    ctx: CommandContext,
    run: str | None = None,
    field: str | None = None,
    share: float | None = None,
    smallest: Any = None,  # Any: a quantity's text or a number
    coarsen: bool | None = None,
) -> dict[str, Any]:
    """Refine the mesh where a finished run's field changes most from cell to cell.

    Sets one refinement named from_solution, or points the one there at the newer run; cells
    refined before stay so. Answers `next`: mesh again, then solve again from that run. Repeat until
    the numbers you care about stop moving, or let mesh.adapt_rounds do that. Needs a cfMesh type
    with StokesMesh, and one body.
    """
    from stokes.mesh.refinements import refinement_nodes
    from stokes.run.store import RunStore

    project = ctx.session.require_project()
    store = RunStore.of(ctx.session)
    record = store.record(run) if run else store.current()
    if record is None:
        raise MeshInvalid(
            "there is no finished run to follow; solve first, or name one (run.list)",
            details={"code": "mesh.invalid", "parameter": "run"},
        )
    values: dict[str, Any] = {"run": record.id}
    if field is not None:
        values["field"] = field
    if share is not None:
        values["share"] = share
    if coarsen is not None:
        values["coarsen"] = coarsen
    settings = project.find("/mesh/settings")
    base = settings.params.get("base_size") if settings is not None else None
    node = next((n for n in refinement_nodes(project) if n.params.get("shape") == "solution"), None)
    if smallest is not None:
        values["cell_size"] = smallest
    elif node is None:
        values["cell_size"] = 0.125 * float(getattr(base, "value", base) or 0.005)
    if node is None:
        made = ctx.session.execute("mesh.refine_add", shape="solution", name=NAME, **values)
    else:
        made = ctx.session.execute("mesh.refine_set", refinement=node.id, **values)
    return {
        "refinement": made["id"],
        "run": record.id,
        "field": made["field"],
        "next": [
            {"command": "mesh.generate", "params": {}},
            {"command": "run.start", "params": {"start_from": record.id}},
        ],
    }

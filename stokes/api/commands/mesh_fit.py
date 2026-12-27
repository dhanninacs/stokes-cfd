"""`mesh.fit_layers`: first-layer heights from the wall shear of a finished run (#54)."""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.model import SETTINGS_PATH

#: The meshers that take a first height for each wall by itself; the others have one for all.
_WALL_BY_WALL = ("cfmesh", "cfmesh_tet", "cfmesh_poly", "polyhex")


@command(
    "mesh.fit_layers",
    params=(
        ParamDef(
            "y_plus",
            "number",
            description="The y+ to aim for: 1 to resolve the wall (k-omega SST, heat, "
            "separation), 30 to 100 with wall functions (k-epsilon).",
        ),
        ParamDef("run", "string", required=False, description="A finished run; default: current."),
        ParamDef(
            "heights",
            "object",
            required=False,
            description="Filled in for the journal: metres by boundary id, or by 'all'.",
        ),
    ),
)
def mesh_fit_layers(
    ctx: CommandContext,
    y_plus: float,
    run: str | None = None,
    heights: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Set the first layer height so that the walls get the y+ asked for, from a finished run's own
    wall shear instead of the flat-plate guess of mesh.layer_height.

    Hex-dominant, tetrahedral, polyhedral and poly-hexcore take a height for each wall; the other
    meshers get the one height the most sheared wall needs. Layers have to be on. Answers each
    wall's y+ in that run and its new height. One undo step; then mesh again and solve again.
    """
    session = ctx.session
    project = session.require_project()
    settings = project.find(SETTINGS_PATH)
    if settings is None:
        raise MeshInvalid("there is no mesh set-up yet; mesh and solve first")
    bad = isinstance(y_plus, bool) or not isinstance(y_plus, int | float)
    if bad or not 0.05 <= y_plus <= 500:
        raise MeshInvalid(f"y+ is 0.05 to 500; got {y_plus!r}")
    mesher = str(settings.params.get("mesher") or "snappy")
    rows: list[dict[str, Any]] = []
    if heights is None:
        rows = _walls(ctx, float(y_plus), run)
        if mesher in _WALL_BY_WALL:
            heights = {row["boundary"]: row["first_height"] for row in rows if row["boundary"]}
        if not heights or any(not row["boundary"] for row in rows):
            # Walls nobody named, and a mesher with one height: the lowest suits them all
            heights = {**(heights or {}), "all": min(row["first_height"] for row in rows)}
    ctx.record(heights=heights)
    try:
        with session.undo.grouped(f"First layers for y+ {y_plus:g}", project):
            if "all" in heights:
                values = {
                    "layer_mode": "first_height",
                    "first_layer_height": f"{heights['all']:.4g} [m]",
                }
                session.execute("mesh.configure", values=values)
            for boundary, height in heights.items():
                if boundary != "all":
                    session.execute(
                        "parameter.set",
                        node=boundary,
                        name="layer_first_height",
                        value=f"{height:.4g} [m]",
                    )
    except Exception:
        session.emit("history.changed")
        raise
    return {
        "y_plus": float(y_plus),
        "walls": rows,
        "heights": heights,
        "next": [
            {"command": "mesh.generate", "params": {}},
            {"command": "run.start", "params": {}},
        ],
    }


def _walls(ctx: CommandContext, target: float, run: str | None) -> list[dict[str, Any]]:
    """Each wall of the run that has layers and a flow along it."""
    import numpy as np

    from stokes.api.commands.results import _load, _run_fields
    from stokes.mesh.layers import WALL_KIND
    from stokes.mesh.model import RESULTS_PATH, active_result
    from stokes.mesh.wall_fit import fit
    from stokes.run.errors import RunNotFound
    from stokes.run.snapshot import _domain_part, _evaluate

    project = ctx.session.require_project()
    try:
        run_id, _data, _header = _run_fields(ctx, run)
    except RunNotFound as exc:
        raise MeshInvalid(
            "there is no finished run to go by; mesh and solve first",
            details={"code": "mesh.no_wall_shear"},
        ) from exc
    result = active_result(project.find(RESULTS_PATH))
    density, viscosity = _evaluate(ctx.session, project, _domain_part(project))
    owners = {
        str(tag.name): node
        for node, param in ((n, "tag") for n in project.nodes() if n.type == "boundary")
        if (tag := project.find(str(node.params.get(param) or ""))) is not None
    }
    rows = []
    for patch in (n for n in (result.children if result else ()) if n.type == "mesh_patch"):
        name = str(patch.params.get("name") or patch.name)
        boundary = owners.get(name)
        if boundary is not None and str(boundary.params.get("kind")) != WALL_KIND:
            continue
        loaded = _load(ctx, run_id, str(patch.id), None)
        fields = loaded.fields
        if "yPlus" not in fields or "wallShearStress_mag" not in fields:
            continue
        points, corners = loaded.surface.positions, loaded.surface.triangles
        p = np.asarray(points, dtype=float)[np.asarray(corners)]
        areas = 0.5 * np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)

        def on_faces(key: str, held: Any = fields, of: Any = corners) -> Any:  # Any: arrays
            return np.asarray(held[key], dtype=float)[np.asarray(of)].mean(axis=1)

        in_pascal = loaded.units.get("wallShearStress_mag", "") == "Pa"
        shear = on_faces("wallShearStress_mag") / (density if in_pascal else 1.0)
        found = fit(on_faces("yPlus"), shear, areas, target=target, nu=viscosity / density)
        if found is None:
            continue
        rows.append(
            {
                "name": name,
                "boundary": str(boundary.id) if boundary is not None else "",
                "y_plus_mean": round(found.y_plus_mean, 3),
                "y_plus_high": round(found.y_plus_high, 3),
                "friction_velocity": found.friction_velocity,
                "first_height": float(f"{found.first_height:.4g}"),
            }
        )
    if not rows:
        raise MeshInvalid(
            "that run has no wall with a shear stress to go by; it needs a finished, turbulent or "
            "laminar run on the mesh in use",
            details={"code": "mesh.no_wall_shear", "run": run_id},
        )
    return rows

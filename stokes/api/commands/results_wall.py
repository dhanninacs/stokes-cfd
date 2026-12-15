"""`results.wall_profile`: a field along the wall's normal from a point on it.

The run's host cuts the fluid with one plane that holds the normal (the cut every slice uses, cached
per run), and `stokes.post.wall_profile` reads the line off the cut's own triangles. When the wall
carries a shear stress the answer has the profile in wall units too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command

if TYPE_CHECKING:
    import numpy as np

    from stokes.api.commands.results import _Loaded
    from stokes.post.wall_profile import WallPoint


def _wall_units(
    ctx: CommandContext,
    patch: _Loaded,
    wall: WallPoint,
    distance: np.ndarray,
    velocity: np.ndarray | None,
) -> tuple[dict[str, Any] | None, str]:  # Any: JSON
    """The profile in wall units, or None and the reason there is none."""
    from stokes.errors import StokesError
    from stokes.post.wall_profile import WallProfileInvalid, wall_units
    from stokes.run.snapshot import _domain_part, _evaluate

    stress = patch.fields.get("wallShearStress_mag")
    if stress is None or velocity is None:
        return None, "this run has no wall shear stress on that surface"
    try:
        density, viscosity = _evaluate(
            ctx.session,
            ctx.session.require_project(),
            _domain_part(ctx.session.require_project()),
        )
    except StokesError as exc:
        return None, f"the fluid's viscosity is not known: {exc}"
    nu = viscosity / density
    # An incompressible run's stress is over the density (m2/s2) already; a compressible's is Pa.
    in_pascal = patch.units.get("wallShearStress_mag", "") == "Pa"
    at_wall = wall.value(stress)
    try:
        friction, y_plus, u_plus = wall_units(
            distance, velocity, wall.inward, at_wall / density if in_pascal else at_wall, nu
        )
    except WallProfileInvalid as exc:
        return None, exc.message
    return {
        "y_plus": [float(v) for v in y_plus],
        "u_plus": [float(v) for v in u_plus],
        "friction_velocity": friction,
        "wall_shear_stress": at_wall if in_pascal else at_wall * density,
        "kinematic_viscosity": nu,
        "density": density,
    }, ""


@command(
    "results.wall_profile",
    params=(
        ParamDef("run", "string", required=False, description="The run; default: the current one."),
        ParamDef("patch", "string", description="The wall: a boundary patch (id, path or name)."),
        ParamDef("point", "array", description="[x, y, z] in metres, on the wall."),
        ParamDef(
            "field",
            "string",
            description="A field, a component, a field function's name or an expression.",
        ),
        ParamDef(
            "length",
            "number",
            required=False,
            description="How far from the wall, in metres; default: half way across the fluid.",
        ),
    ),
    mutates=False,
)
def results_wall_profile(
    ctx: CommandContext,
    patch: str,
    point: list[float],
    field: str,
    run: str | None = None,
    length: float | None = None,
) -> dict[str, Any]:  # Any: JSON
    """A field against the distance from a wall, along its normal (a boundary-layer profile).

    The samples are where the normal crosses the triangles of the cut mesh, so there are as many as
    the mesh has there. Answers `{run, patch, name, field, units, point, normal, end, along,
    values, across, plus, plus_why}`: `along` is the distance from the wall and `across` the whole
    way to the other side, in metres. `plus` is `{y_plus, u_plus, friction_velocity,
    wall_shear_stress, kinematic_viscosity, density}` with the material's viscosity at its reference
    temperature (`y+ = y u_tau / nu`, `u+ = u / u_tau`, u the speed along the wall relative to it),
    or null with the reason in `plus_why`. Asks the run's host for the cut the first time. Codes:
    `results.wall_profile_invalid`, `results.unavailable`.
    """
    import numpy as np

    from stokes.api.commands.results import _density, _load, _values, _velocity
    from stokes.post.wall_profile import (
        WallProfileInvalid,
        along_normal,
        clip,
        cut_through,
        wall_point,
    )

    if not isinstance(point, list) or not all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in point
    ):
        raise WallProfileInvalid("the point is [x, y, z] in metres")
    if length is not None and not (np.isfinite(length) and length > 0):
        raise WallProfileInvalid("the length must be a positive number of metres")
    wall_patch = _load(ctx, run, patch, None)
    if wall_patch.kind != "patch":
        raise WallProfileInvalid("a profile starts on a wall; pick a boundary surface")
    wall = wall_point(wall_patch.surface, point)
    origin, normal = cut_through(wall_patch.surface, wall)
    cut = _load(ctx, run, "slice", ",".join(repr(v) for v in (*origin, *normal)))
    values, units = _values(ctx, cut, field, _density(ctx, None), None)
    velocity = _velocity(cut)
    columns = values[:, None] if velocity is None else np.column_stack([values, velocity])
    distance, columns = along_normal(cut.surface, wall, normal, columns)
    across = float(distance[-1])
    distance, columns = clip(distance, columns, length if length is not None else across / 2)
    moving = None if velocity is None else columns[:, 1:4]
    plus, why = _wall_units(ctx, wall_patch, wall, distance, moving)
    finite = np.isfinite(columns[:, 0])
    return {
        "run": wall_patch.run,
        "patch": wall_patch.node_id,
        "name": wall_patch.surface.name,
        "field": field,
        "units": units,
        "point": [float(v) for v in wall.point],
        "normal": [float(v) for v in wall.inward],
        "end": [float(v) for v in wall.point + wall.inward * float(distance[-1])],
        "along": [float(v) for v in distance],
        "values": [float(v) if ok else None for v, ok in zip(columns[:, 0], finite, strict=True)],
        "across": across,
        "plus": plus,
        "plus_why": why,
    }

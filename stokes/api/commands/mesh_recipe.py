"""mesh.recipe and its companions: a mesh set-up as one document (ADR-0070 addendum).

Headless: the commands and the model (`stokes.mesh.recipe`)."""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command


@command(
    "mesh.recipe",
    params=(
        ParamDef(
            "save",
            "string",
            required=False,
            description="Also keep it under this name: letters, digits and underscores.",
        ),
        ParamDef("overwrite", "boolean", required=False, default=False),
    ),
    mutates=False,
)
def mesh_recipe(
    ctx: CommandContext, save: str | None = None, overwrite: bool = False
) -> dict[str, Any]:
    """The mesh set-up in one piece: the mesher, the settings that are not the usual ones, what each
    boundary asks for, the refinements and the changes to the finished mesh in their order.

    Change it as you like and give it to mesh.apply_recipe, here or in another project."""
    from stokes.mesh import recipe

    found = recipe.recipe_of(ctx.session.require_project())
    if save is not None:
        recipe.save(save, found, overwrite)
    return {"recipe": found, "saved": recipe.saved()}


@command(
    "mesh.apply_recipe",
    params=(
        ParamDef(
            "recipe",
            "any",
            description="A recipe as mesh.recipe returns it, or the name of a saved one.",
        ),
        ParamDef("seed", "string", required=False, description="Reuse the ids of a journal."),
    ),
)
def mesh_apply_recipe(ctx: CommandContext, recipe: Any, seed: str | None = None) -> dict[str, Any]:
    """Make the mesh set-up the recipe's: every setting it does not name goes back to its default,
    and its refinements and changes replace those here. The part, the host and the cores stay.

    `left_out` names what this model has no boundary or body for. One undo step."""
    from stokes.mesh import recipe as recipes
    from stokes.model.ids import new_id

    found = recipes.checked(recipes.read(recipe) if isinstance(recipe, str) else recipe)
    seed = seed or new_id("r")
    ctx.record(recipe=found, seed=seed)
    session = ctx.session
    try:
        with session.undo.grouped("Mesh recipe", session.require_project()):
            left = recipes.use(session, found, seed)
    except Exception:
        # What the first half announced has been taken back: clients read the tree again.
        session.emit("history.changed")
        raise
    return {"left_out": left}

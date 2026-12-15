"""``template.*``: whole set-ups for a kind of case, previewed, edited and applied as one undo step
(ADR-0022 addendum; ``stokes.api.setup_templates``, ``setup_apply`` and ``setup_saved``)."""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command

TEMPLATE = ParamDef("template", "string", description="A template's id (template.list).")


@command("template.list", params=(), requires_project=False, mutates=False)
def template_list(ctx: CommandContext) -> dict[str, Any]:
    """The set-up templates: ``{templates: [{id, label, summary, own, solid}]}``. ``own`` marks the
    user's; ``solid`` one that needs a solid body beside the fluid's."""
    from stokes.api.setup_templates import templates

    del ctx
    return {"templates": templates()}


@command(
    "template.preview",
    params=(
        TEMPLATE,
        ParamDef("fluid", "string", required=False, description="The body the fluid fills."),
        ParamDef("solid", "string", required=False, description="The solid body."),
    ),
    mutates=False,
)
def template_preview(
    ctx: CommandContext, template: str, fluid: str | None = None, solid: str | None = None
) -> dict[str, Any]:
    """What a template would do to this project, and why; nothing is changed.

    ``{template, label, bodies: {fluid, solid?}, choices, materials, settings, boundaries: [{name,
    kind, include, faces, count, why, values}], mesh, monitors, missing}``; each setting, value and
    mesh size is ``{name, label, unit, value, why, required, choices: [{id, label}]}``. A value only
    the user knows (a speed, a temperature, a heat) is null and named in ``missing``. Edit the plan
    and give it to template.apply."""
    from stokes.api.setup_templates import plan_of

    return plan_of(ctx.session, template, fluid, solid)


@command(
    "template.apply",
    params=(
        ParamDef("plan", "object", description="A plan from template.preview, edited."),
        ParamDef("seed", "string", required=False, description="Journals: names the new ids."),
    ),
)
def template_apply(
    ctx: CommandContext, plan: dict[str, Any], seed: str | None = None
) -> dict[str, Any]:
    """Make the set-up a plan describes, as one undo step: ``{boundaries: {role: id}, monitors:
    [names]}``. Values are SI numbers or quantity text. Refused, with nothing changed, while a
    value is missing (``template.incomplete``) or when any part of it cannot be made. A face the
    plan takes leaves the boundary that had it; faces no boundary holds are walls."""
    from stokes.api.setup_apply import apply_plan
    from stokes.model.ids import new_id

    seed = seed or new_id("t")
    ctx.record(seed=seed)
    try:
        return apply_plan(ctx.session, plan, seed)
    except Exception:
        # What the first half announced has been taken back: clients read the tree again.
        ctx.session.emit("history.changed")
        raise


@command(
    "template.save",
    params=(
        ParamDef("name", "string", description="Letters, digits and underscores; names the file."),
        ParamDef("label", "string", required=False, default="", description="Display name."),
        ParamDef("summary", "string", required=False, default=""),
        ParamDef("overwrite", "boolean", required=False, default=False),
    ),
    mutates=False,
)
def template_save(
    ctx: CommandContext, name: str, label: str = "", summary: str = "", overwrite: bool = False
) -> dict[str, Any]:
    """Save this project's set-up as a template of the user's own, for another geometry: the solver
    settings, the boundaries with their values and where they are, the cell size relative to the
    body, and the surface and volume monitors. Not the geometry, the materials or any result."""
    from stokes.api.setup_saved import save

    return {"template": save(ctx.session, name, label, summary, overwrite)}


@command("template.remove", params=(TEMPLATE,), requires_project=False, mutates=False)
def template_remove(ctx: CommandContext, template: str) -> dict[str, Any]:
    """Delete a template of the user's own. The projects it was used in stay as they are."""
    from stokes.api.setup_saved import remove

    del ctx
    remove(template)
    return {"removed": template}

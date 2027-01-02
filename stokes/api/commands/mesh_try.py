"""Steering the mesh: what there is to change, variants side by side, and a cell count to aim for.

`mesh.settings` explains, `mesh.try` meshes variants on private copies (`stokes.api.mesh_trials`)
and `mesh.trials` compares them, `mesh.try_use` makes one of them the project's own.
"""

from __future__ import annotations

import re
from typing import Any

from stokes.api.commands.mesh_study import WAIT, _refuse_wait, cells_now
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.model import SETTINGS_PATH

TRIAL = ParamDef("trial", "string", required=False, description="The trial's id; default: newest.")
_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")


@command(
    "mesh.settings",
    params=(
        ParamDef(
            "about",
            "string",
            required=False,
            description="What you want, in words: 'cells in narrow gaps', 'y+', 'leaky surface', "
            "'fewer cells'. The settings that help come first. Default: all, in working order.",
        ),
        ParamDef(
            "mesher", "string", required=False, description="For this mesher; default: the chosen."
        ),
        ParamDef(
            "everything",
            "boolean",
            required=False,
            default=False,
            description="Also the settings this mesher does not read, marked read: false.",
        ),
    ),
    mutates=False,
)
def mesh_settings(
    ctx: CommandContext, about: str = "", mesher: str | None = None, everything: bool = False
) -> dict[str, Any]:
    """Every mesh setting: its value, default, choices, what it does, and what it needs beside it.

    Read this before changing a mesh by hand; mesh.configure sets them, mesh.try compares several
    at once. Lengths are in metres here; mesh.configure takes '2 [mm]' too. A wall's own layers and
    sizes are on its boundary, and smaller cells in a place are mesh.refine_add. What has no setting
    can be set in the mesher's own dictionary with mesh.entry_set; `by_hand` counts those.
    """
    from stokes.mesh.catalogue import MESHERS
    from stokes.mesh.entries import used
    from stokes.mesh.settings_guide import WISHES, explain

    node = ctx.session.project.find(SETTINGS_PATH) if ctx.session.project is not None else None
    values = dict(node.params) if node is not None else {}
    chosen = str(mesher or values.get("mesher") or "snappy")
    known = [spec.id for spec in MESHERS]
    if chosen not in known:
        raise MeshInvalid(f"there is no mesher {chosen!r}; there are {', '.join(known)}")
    rows = explain(values, chosen, about or "", bool(everything))
    out: dict[str, Any] = {"mesher": chosen, "settings": rows}
    if mine := used(values.get("entries"), chosen):
        out["by_hand"] = len(mine)
    if about and not rows:
        out["message"] = f"no setting of {chosen} is about that; try: {', '.join(WISHES)}"
    return out


@command(
    "mesh.try",
    params=(
        ParamDef(
            "variants",
            "array",
            description="Up to 12: [{name, values?, mesher?, scale?, cells?, also?}]. `values` as "
            "mesh.configure takes them; `scale` times every cell size, or `cells` for about that "
            "many; `also` other calls, [{command, params}], of parameter.set, mesh.refine_*, "
            "mesh.edit_*, mesh.entry_* and mesh.body_role.",
        ),
        ParamDef(
            "goals",
            "object",
            required=False,
            description="What the mesh has to meet: max_cells, min_cells, max_non_ortho, "
            "avg_non_ortho, max_skewness, max_aspect_ratio.",
        ),
        ParamDef(
            "with_current",
            "boolean",
            required=False,
            default=True,
            description="Mesh the project as it is as well, to compare with.",
        ),
        WAIT,
    ),
    mutates=False,
)
def mesh_try(
    ctx: CommandContext,
    variants: list[Any],
    goals: dict[str, Any] | None = None,
    with_current: bool = True,
    wait: bool = False,
) -> dict[str, Any]:
    """Mesh the case several ways on copies, and say which comes closest to the goals.

    The project stays as it is and can be edited meanwhile. One variant after another is meshed;
    one that fails is noted and the rest go on. `mesh_trial.progress` and `mesh_trial.finished`
    are the events. Then mesh.trials compares them and mesh.try_use takes one. The project has to
    be saved once.
    """
    from stokes.api.mesh_study import MeshStudyError, now
    from stokes.api.mesh_trials import AS_SET, MOST, MeshTrials
    from stokes.mesh.trials import checked_goals
    from stokes.model.ids import new_id

    _refuse_wait(ctx, wait)
    project = ctx.session.require_project()
    aims = checked_goals(goals)
    trials = MeshTrials.of(ctx.session)
    trials.root()  # refuses an unsaved project before anything is worked out
    if trials.busy() is not None:
        raise MeshStudyError(
            "variants are being meshed already; wait for them or cancel them",
            code="mesh.study_busy",
        )
    chosen = _variants(variants)
    if with_current:
        chosen.insert(0, {"name": AS_SET})
    if len(chosen) > MOST:
        raise MeshInvalid(f"at most {MOST} at a time, with the project as it is counted")
    if any("cells" in v for v in chosen):
        cells, _limit = cells_now(ctx)
        for variant in chosen:
            if "cells" in variant:
                variant["scale"] = _scale_for(cells, variant["cells"], project)
    record: dict[str, Any] = {
        "id": new_id("n"),
        "created": now(),
        "home": str(ctx.session.project_path),
        "state": "queued",
        "error": "",
        "goals": aims,
        "seconds": 0.0,
        "levels": [
            {
                "name": variant["name"],
                "variant": {k: v for k, v in variant.items() if k != "name"},
                "state": "queued",
                "step": "",
                "cells": 0,
                "mesh_ok": False,
                "mesh_job": "",
                "run_job": "",
                "host": "",
                "quality": {},
                "next": [],
                "seconds": 0.0,
                "error": "",
            }
            for variant in chosen
        ],
    }
    trials.prepare(record, project)
    trials.start(record, wait)
    return _answer(trials.record(record["id"]))


@command("mesh.trials", params=(TRIAL,), mutates=False)
def mesh_trials(ctx: CommandContext, trial: str | None = None) -> dict[str, Any]:
    """The variants of mesh.try, best first: what each changed, its cells and quality, the goals it
    missed, or why it could not be meshed. `verdict` says it in one sentence."""
    from stokes.api.mesh_trials import MeshTrials

    return _answer(MeshTrials.of(ctx.session).record(trial))


@command("mesh.try_cancel", params=(), mutates=False)
def mesh_try_cancel(ctx: CommandContext) -> dict[str, Any]:
    """Stop meshing variants. Those that are done can still be compared and used."""
    from stokes.api.mesh_trials import MeshTrials

    return {"cancelled": bool(MeshTrials.of(ctx.session).cancel())}


@command(
    "mesh.try_remove",
    params=(ParamDef("trial", "string", description="The trial's id."),),
    mutates=False,
)
def mesh_try_remove(ctx: CommandContext, trial: str) -> dict[str, Any]:
    """Delete a trial with its variants' meshes. What mesh.try_use made of it stays in the project.
    `jobs_left` names any the host kept because it could not be reached."""
    from stokes.api.mesh_trials import MeshTrials

    return {"removed": trial, "jobs_left": list(MeshTrials.of(ctx.session).remove(trial))}


@command(
    "mesh.try_use",
    params=(
        ParamDef("variant", "string", description="Its name, as mesh.trials lists it."),
        TRIAL,
        ParamDef("change", "object", required=False, description="Filled in for the journal."),
    ),
)
def mesh_try_use(
    ctx: CommandContext,
    variant: str,
    trial: str | None = None,
    change: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Make a variant's changes in the project, as one undo step. Then mesh.generate: the same
    settings give the same mesh."""
    from stokes.api import mesh_trials as made

    session = ctx.session
    if change is None:
        record = made.MeshTrials.of(session).record(trial)
        found = next((level for level in record["levels"] if level["name"] == variant), None)
        if found is None:
            names = ", ".join(level["name"] for level in record["levels"])
            raise MeshInvalid(f"there is no variant {variant!r} in this trial; it has {names}")
        change = dict(found["variant"])
    ctx.record(change=change)
    try:
        with session.undo.grouped(f"Mesh as {variant}", session.require_project()):
            made.change(session, change)
    except Exception:
        session.emit("history.changed")
        raise
    return {"variant": variant, "changed": change, "next": "mesh.generate"}


@command(
    "mesh.fit_cells",
    params=(
        ParamDef("cells", "integer", description="About how many cells the mesh should have."),
        ParamDef("scale", "number", required=False, description="Filled in for the journal."),
    ),
)
def mesh_fit_cells(ctx: CommandContext, cells: int, scale: float | None = None) -> dict[str, Any]:
    """Make every cell size larger or smaller by one factor, so that the mesh has about this many
    cells. It goes by the estimate, or by the finished mesh when that is still up to date, which is
    much closer: mesh, call this, mesh again. One undo step."""
    from stokes.api.mesh_trials import scale as scaled
    from stokes.mesh.service import MeshService

    project = ctx.session.require_project()
    status = MeshService.of(ctx.session).status()
    fresh = status.get("state") == "done" and not status.get("stale") and status.get("cells")
    now = float(status["cells"]) if fresh else cells_now(ctx)[0]
    factor = float(scale) if scale else _scale_for(now, cells, project)
    ctx.record(scale=factor)
    try:
        with ctx.session.undo.grouped("Fit the cell count", project):
            count = scaled(ctx.session, factor)
    except Exception:
        ctx.session.emit("history.changed")
        raise
    return {
        "scale": factor,
        "sizes_changed": count,
        "from_cells": round(now),
        "from": "the finished mesh" if fresh else "the estimate",
    }


def _scale_for(now: float, wanted: Any, project: Any) -> float:  # Any: a number, Project
    good = isinstance(wanted, int | float) and not isinstance(wanted, bool)
    if not good or not 100 <= wanted <= 1e9:
        raise MeshInvalid(f"the number of cells is 100 to a billion; got {wanted!r}")
    if now <= 0:
        raise MeshInvalid("this case has no cell count to start from; see mesh.precheck")
    node = project.find(SETTINGS_PATH)
    flat = node is not None and str(node.params.get("two_d") or "off") != "off"
    return float(round((now / float(wanted)) ** (1.0 / (2 if flat else 3)), 4))


def _variants(sent: Any) -> list[dict[str, Any]]:  # Any: what the caller sent
    from stokes.api.mesh_trials import ALSO, AS_SET

    if not isinstance(sent, list) or not sent:
        raise MeshInvalid("variants is a list with one entry or more; each has a name")
    out: list[dict[str, Any]] = []
    for number, entry in enumerate(sent, start=1):
        if not isinstance(entry, dict):
            raise MeshInvalid(f"variant {number} is an object with a name and what it changes")
        allowed = {"name", "values", "mesher", "scale", "cells", "also"}
        if unknown := sorted(set(entry) - allowed):
            raise MeshInvalid(
                f"variant {number} has {', '.join(map(str, unknown))}; it takes "
                f"{', '.join(sorted(allowed))}. Settings go into values"
            )
        name = str(entry.get("name") or f"variant_{number}")
        if not _NAME.fullmatch(name) or name == AS_SET or name in [v["name"] for v in out]:
            raise MeshInvalid(
                f"{name!r} cannot be a variant's name: letters, digits, - and _, each once, and "
                f"not {AS_SET}"
            )
        scale = entry.get("scale", 1.0)
        if isinstance(scale, bool) or not isinstance(scale, int | float) or not 0.05 <= scale <= 20:
            raise MeshInvalid(f"{name}: scale is 0.05 to 20; got {scale!r}")
        for call in entry.get("also") or []:
            if not isinstance(call, dict) or call.get("command") not in ALSO:
                raise MeshInvalid(f"{name}: also takes calls of {', '.join(ALSO)}")
        if len(entry) == ("name" in entry):
            raise MeshInvalid(f"{name} changes nothing")
        out.append({**entry, "name": name})
    return out


def _answer(record: dict[str, Any]) -> dict[str, Any]:  # Any: JSON
    from stokes.mesh.trials import ranked, verdict

    goals = dict(record.get("goals") or {})
    keep = ("name", "state", "step", "cells", "mesh_ok", "quality", "next", "seconds", "error")
    rows = [
        {**{k: level.get(k) for k in keep}, "changes": level.get("variant") or {}}
        for level in record["levels"]
    ]
    order = ranked(rows, goals)
    out = {k: record.get(k) for k in ("id", "state", "error", "goals", "seconds")}
    out["variants"] = order
    if record["state"] not in ("queued", "running"):
        out["verdict"] = verdict(order, goals)
        if order and order[0].get("rank"):
            out["best"] = order[0]["name"]
    return out

"""``project.duplicate``: a second project from one that is open or only listed.

``everything`` is a snapshot of the whole folder (what `project.save_copy` makes of the open
project): meshes, runs, results, studies. ``setup`` is the case without what was computed from it:
the model, its geometry and the imported files, with no mesh result, no run and empty design
tables, so it is small and nothing in it can be mistaken for a result of the new case.

The project that is open stays open and is not changed; neither is the source.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError

if TYPE_CHECKING:
    from stokes.model import Project

CONTENTS = ("everything", "setup")
_COMPUTED = frozenset(
    {
        "runs",
        "studies",
        "mesh-studies",
        "coarse-start",
        "brought-back",
        "mesh-trials",
        "logs",
        "cache/mesh",
        "cache/results",
        "cache/slices",
    }
)
"""What a set-up copy leaves out, by path in the project folder: what a job or a study made."""


@command(
    "project.duplicate",
    params=(
        ParamDef(
            "name",
            "string",
            required=False,
            description="The new project's name; default: the source's with _copy.",
        ),
        ParamDef(
            "content",
            "string",
            required=False,
            default="everything",
            description="everything: meshes, runs and studies too; setup: the case alone.",
        ),
        ParamDef(
            "source",
            "string",
            required=False,
            description="The .stokes folder to duplicate; default: the open project, with its "
            "unsaved changes.",
        ),
        ParamDef(
            "path",
            "string",
            required=False,
            description="The new project's folder; default: beside the source, after its name.",
        ),
    ),
    requires_project=False,
    mutates=False,
)
def project_duplicate(
    ctx: CommandContext,
    name: str | None = None,
    content: str = "everything",
    source: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    """Duplicate a project with everything, or its set-up only. Answers ``{path, name, content,
    warnings}`` and puts the new project in the recent list; open it with `project.open`."""
    from stokes.api.commands.project import _copy_destination, _copy_to, _remember
    from stokes.model.folders import check_name
    from stokes.model.persist import project_dir

    if content not in CONTENTS:
        raise ValidationError(
            f"content is {' or '.join(CONTENTS)}; got {content!r}", details={"parameter": "content"}
        )
    here = ctx.session.project_path
    folder = project_dir(source) if source is not None else here
    if folder is None:
        raise ValidationError("no project is open; name the one to duplicate with source")
    folder = Path(folder)
    is_open = here is not None and folder.resolve() == Path(here).resolve()
    project = ctx.session.require_project() if is_open else _load(folder)
    made = check_name(name or f"{project.name}_copy")
    target = _copy_destination(made, path or str(_free(folder, made, name)), folder)
    if is_open and content == "everything":
        reply = _copy_to(ctx, name=made, path=str(target), switch=False)
        place, warnings = Path(reply["copy"]), list(reply.get("warnings") or [])
    else:
        place, warnings = _copy(folder, target, content, project, made)
        if is_open:
            _open_geometry(ctx, project, place)
    _remember(place, ctx.session)
    ctx.session.emit("project.duplicated", path=str(place), name=made)
    return {"path": str(place), "name": made, "content": content, "warnings": warnings}


def _free(folder: Path, name: str, given: str | None) -> Path:
    """A folder beside the source: the name's own, numbered when only the default is taken."""
    from stokes.model.persist import project_dir

    target, number = project_dir(folder.with_name(name)), 2
    while given is None and target.exists():
        target, number = project_dir(folder.with_name(f"{name}_{number}")), number + 1
    return target


def _load(folder: Path) -> Project:
    from stokes.model import load_project

    return load_project(folder)


def _copy(
    folder: Path, target: Path, content: str, project: Project, name: str
) -> tuple[Path, list[str]]:
    """Copy the folder (or the set-up in it) and write the model under its new name."""
    import copy

    from stokes.model import Project, save_project
    from stokes.model import project_copy as copier
    from stokes.model.folders import check as check_folder
    from stokes.model.persist import discard_recovery, project_dir

    place = check_folder(project_dir(target))
    skip = set(_COMPUTED) if content == "setup" else set()
    try:
        warnings = copier.copy_project(folder, place, skip=skip)
    except copier.CopyError as exc:
        raise ValidationError(str(exc), code="project.copy_failed") from exc
    discard_recovery(place)
    made = Project.from_json(copy.deepcopy(project.to_json()), node_registry=project.registry)
    made.name = name
    if content == "setup":
        _forget_results(made)
        # The copier reports what it was told to leave out; here that is what was asked for.
        warnings = [w for w in warnings if not w.endswith("is not in the copy")]
    save_project(made, place)
    return place, warnings


def _forget_results(project: Project) -> None:
    from stokes.mesh.model import RESULTS_PATH, result_nodes

    for node in result_nodes(project.find(RESULTS_PATH)):
        project.remove(node.id)
    for node in list(project.nodes()):
        if node.type == "study":
            project.set_param(node.id, "status", "idle")


def _open_geometry(ctx: CommandContext, project: Project, place: Path) -> None:
    """The open project's shapes may be in memory alone: their stores write them into the copy."""
    for key in ("geometry", "tag"):
        hook = getattr(ctx.session.extensions.get(key), "project_copied", None)
        if callable(hook):
            hook(project, place)

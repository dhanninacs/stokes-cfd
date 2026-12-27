"""`view.*` commands: the saved views of a run's results (plan RESULTS-OVERHAUL §3.5, brief R4).

A view is a `view` node under `/views` (`stokes.model.views`) holding a name and the figure's
record, the sidecar object the image export writes. `view.save` adds or replaces by name as ONE
undo step (the `/views` group is created inside it when the project has none, as `case.import`
makes `/cases`), so undo takes a save back whole and a replay finds the same node ids. The server
never reads a record.

There is no `view.apply` that changes the project: applying a view is the front end setting its
own stores from the record (`web/src/panels/viewsModel.ts`). **`view.show` asks every open window
to do that** (ADR-0056): an agent names a saved view, or a field, colour map, range and
streamlines, and the windows apply it as if the user had picked it from the Views menu. The
server only checks and relays.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.model import AddNode, Command, Composite, RemoveNode, SetParam

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.model.nodes import Node

VIEW_REF = ParamDef("view", "string", description="A view's id, its tree path or its name.")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _views(ctx: CommandContext) -> list[Node]:
    """The project's view nodes, in tree order (the order they were first saved in)."""
    from stokes.model.views import VIEW_TYPE, VIEWS_PATH

    group = ctx.session.require_project().find(VIEWS_PATH)
    return [] if group is None else [n for n in group.children if n.type == VIEW_TYPE]


def _view(ctx: CommandContext, ref: str) -> Node:
    """The view an id, a path or a name points at. A name is the text the user gave it."""
    found = ctx.session.require_project().find(ref)
    if found is not None:
        from stokes.model.views import VIEW_TYPE

        if found.type == VIEW_TYPE:
            return found
    for node in _views(ctx):
        if node.params.get("name") == ref:
            return node
    raise ValidationError(
        f"there is no saved view {ref!r}", code="view.unknown", details={"view": ref}
    )


def _summary(node: Node) -> dict[str, Any]:  # Any: JSON
    return {
        "id": node.id,
        "name": node.params.get("name", ""),
        "created": node.params.get("created", ""),
    }


@command(
    "view.save",
    params=(
        ParamDef("name", "string", description="What the view is called; the same name replaces."),
        ParamDef(
            "record",
            "object",
            description="The figure's settings: the sidecar object the image export writes.",
        ),
        ParamDef("node_id", "string", required=False, description="Reuse an id (journals)."),
        ParamDef("created", "string", required=False, description="The stamp to keep (journals)."),
    ),
)
def view_save(
    ctx: CommandContext,
    name: str,
    record: dict[str, Any],  # Any: JSON
    node_id: str | None = None,
    created: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Save a view under a name, as one undo step: adds it, or replaces the view of that name.

    A replaced view keeps its place in the list and its id; its record and its `created` stamp are
    the new ones. Reply `{id, name, created, replaced}`. Codes: `view.name_invalid` (empty, over 80
    characters or a control character), `validation` for a record that is not an object or is over
    256 KB.
    """
    from stokes.model.ids import is_id, new_id, stable_id
    from stokes.model.views import VIEW_TYPE, VIEWS_GROUP, VIEWS_PATH, clean_name

    project = ctx.session.require_project()
    text = clean_name(name)
    if node_id is not None and not is_id(node_id):
        raise ValidationError(f"{node_id!r} is not a node id", code="validation")
    stamp = created or _now()
    existing = next((n for n in _views(ctx) if n.params.get("name") == text), None)
    steps: list[Command] = []
    if existing is not None:
        steps.append(SetParam(existing.id, "record", record))
        steps.append(SetParam(existing.id, "created", stamp))
        chosen = existing.id
    else:
        chosen = node_id or new_id()
        if project.find(chosen) is not None:
            raise ValidationError(f"node id {chosen} is taken", code="validation")
        group = project.find(VIEWS_PATH)
        if group is None:
            steps.append(AddNode("/", "group", VIEWS_GROUP, node_id=stable_id("g", VIEWS_PATH)))
        steps.append(
            AddNode(
                VIEWS_PATH,
                VIEW_TYPE,
                f"v_{chosen[2:]}",
                {"name": text, "record": record, "created": stamp},
                node_id=chosen,
            )
        )
    made_group = any(isinstance(s, AddNode) and s.type == "group" for s in steps)
    ctx.session.undo.push(Composite(label=f"Save view {text}", commands=steps), project)
    ctx.record(node_id=chosen, created=stamp)
    if made_group:
        ctx.session.emit("node.added", node_id=stable_id("g", VIEWS_PATH), path=VIEWS_PATH)
    if existing is None:
        ctx.session.emit("node.added", node_id=chosen, path=project.get(chosen).path)
    else:
        ctx.session.emit("node.changed", node_id=chosen, path=existing.path, param="record")
    return {"id": chosen, "name": text, "created": stamp, "replaced": existing is not None}


@command("view.list", params=(), mutates=False)
def view_list(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """The saved views, in the order they were first saved: `{views: [{id, name, created}]}`."""
    return {"views": [_summary(n) for n in _views(ctx)]}


@command("view.get", params=(VIEW_REF,), mutates=False)
def view_get(ctx: CommandContext, view: str) -> dict[str, Any]:  # Any: JSON
    """A saved view's record, as it was saved (the sidecar object). Code: `view.unknown`."""
    record = _view(ctx, view).params.get("record")
    return dict(record) if isinstance(record, dict) else {}


@command("view.remove", params=(VIEW_REF,))
def view_remove(ctx: CommandContext, view: str) -> dict[str, Any]:  # Any: JSON
    """Remove a saved view, as one undo step. Reply `{id, name}`. Code: `view.unknown`."""
    project = ctx.session.require_project()
    target = _view(ctx, view)
    summary = _summary(target)
    cmd = RemoveNode(target.id)
    result = ctx.session.undo.push(cmd, project)
    ctx.session.emit("node.removed", node_id=cmd.node_id, path=result["path"], parent=cmd.parent_id)
    return {"id": summary["id"], "name": summary["name"]}


#: The colour maps the front end draws (`web/src/state/colormap.ts`, COLORMAP_IDS), and `auto`: each
#: quantity in its own map.
COLORMAPS = (
    "viridis",
    "inferno",
    "plasma",
    "magma",
    "cividis",
    "mako",
    "rocket",
    "turbo",
    "greys",
    "aurora",
    "ember",
    "ocean",
    "coolwarm",
    "bluered",
    "spectral",
    "iceburn",
    "eclipse",
    "auto",
)
SEEDS = ("line", "plane", "rake", "sphere", "inlet")


def _partial(
    field: str | None,
    colormap: str | None,
    reverse: bool | None,
    range_min: float | None,
    range_max: float | None,
    streamlines: bool | None,
    seeds: str | None,
    count: int | None,
    mid_slice: bool | None,
    fade_walls: bool | None,
) -> dict[str, Any]:  # Any: JSON
    """The sidecar's `stokes` part holding only the settings given."""
    stokes: dict[str, Any] = {}  # Any: JSON, the sidecar's `stokes` part
    if field:
        stokes["field"] = {"name": field}
    if colormap is not None:
        stokes["map"] = colormap
    if reverse is not None:
        stokes["reverse"] = bool(reverse)
    if range_min is not None and range_max is not None:
        stokes["range"] = {"min": float(range_min), "max": float(range_max), "locked": True}
    if streamlines is not None:
        stokes["looks"] = {"streamlines": bool(streamlines)}
    extras: dict[str, Any] = {}  # Any: JSON
    if seeds is not None or count is not None:
        extras["stream"] = {"seeds": seeds or "line", "count": int(count or 50)}
    if mid_slice is not None:
        extras["midSlice"] = bool(mid_slice)
    if fade_walls is not None:
        extras["fadeWalls"] = bool(fade_walls)
    if extras:
        stokes["extras"] = extras
    return stokes


@command(
    "view.show",
    params=(
        ParamDef("view", "string", required=False, description="A saved view (id, path or name)."),
        ParamDef(
            "field", "string", required=False, description="The field to colour by (run.fields)."
        ),
        ParamDef(
            "colormap", "string", required=False, description=f"One of {', '.join(COLORMAPS)}."
        ),
        ParamDef("reverse", "boolean", required=False, description="Reverse the colour map."),
        ParamDef("range_min", "number", required=False, description="Fix the colour range (SI)."),
        ParamDef("range_max", "number", required=False, description="Fix the colour range (SI)."),
        ParamDef("streamlines", "boolean", required=False, description="Draw streamlines."),
        ParamDef(
            "seeds", "string", required=False, description=f"Streamline seeds: {', '.join(SEEDS)}."
        ),
        ParamDef(
            "count", "integer", required=False, description="How many streamlines (1 to 2000)."
        ),
        ParamDef("mid_slice", "boolean", required=False, description="Show the mid-plane slice."),
        ParamDef(
            "fade_walls", "boolean", required=False, description="Fade the walls to see inside."
        ),
    ),
    mutates=False,
)
def view_show(
    ctx: CommandContext,
    view: str | None = None,
    field: str | None = None,
    colormap: str | None = None,
    reverse: bool | None = None,
    range_min: float | None = None,
    range_max: float | None = None,
    streamlines: bool | None = None,
    seeds: str | None = None,
    count: int | None = None,
    mid_slice: bool | None = None,
    fade_walls: bool | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Show a results view in every open window: a saved view, or the settings given (each one
    left out keeps what the window shows). Raises the `view.show` event with the record and
    changes nothing in the project. Reply `{record, name}`."""
    if view is not None:
        node = _view(ctx, view)
        record = node.params.get("record")
        if not isinstance(record, dict):
            raise ValidationError(f"view {view!r} has no record", code="validation")
        ctx.session.emit("view.show", record=record, name=node.params.get("name", ""))
        return {"record": record, "name": node.params.get("name", "")}
    if colormap is not None and colormap not in COLORMAPS:
        raise ValidationError(
            f"colormap must be one of {', '.join(COLORMAPS)}", details={"parameter": "colormap"}
        )
    if seeds is not None and seeds not in SEEDS:
        raise ValidationError(
            f"seeds must be one of {', '.join(SEEDS)}", details={"parameter": "seeds"}
        )
    if (range_min is None) != (range_max is None) or (
        range_min is not None and range_max is not None and not range_min < range_max
    ):
        raise ValidationError(
            "give range_min and range_max together, min below max",
            details={"parameter": "range_min"},
        )
    if count is not None and not 1 <= int(count) <= 2000:
        raise ValidationError("count must be 1 to 2000", details={"parameter": "count"})
    stokes = _partial(
        field,
        colormap,
        reverse,
        range_min,
        range_max,
        streamlines,
        seeds,
        count,
        mid_slice,
        fade_walls,
    )
    if not stokes:
        raise ValidationError("name a view or at least one setting to show", code="validation")
    record = {"stokes": stokes, "partial": True}
    ctx.session.emit("view.show", record=record, name="")
    return {"record": record, "name": ""}

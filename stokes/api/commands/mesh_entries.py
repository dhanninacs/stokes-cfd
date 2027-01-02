"""Words of the mesher's own dictionary, set by hand for what has no setting (issue #53).

`mesh.entries` shows a dictionary as it will be written, `mesh.entry_set` records one entry and
`mesh.entry_reset` drops it again. The stored form and what it may hold are
`stokes.mesh.entries`; the case is written with the entry before it is recorded, so a value the file
cannot take is refused here and never reaches the mesher.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError
from stokes.mesh.errors import MeshInvalid
from stokes.mesh.model import SETTINGS_PATH
from stokes.model import Node, SetParam

FILE = ParamDef(
    "file",
    "string",
    required=False,
    description="Which dictionary, such as meshDict; default: the chosen mesher's main one.",
)


@command("mesh.entries", params=(FILE,), mutates=False)
def mesh_entries(ctx: CommandContext, file: str | None = None) -> dict[str, Any]:  # Any: JSON
    """The mesher's own dictionary as it will be written, and the entries set in it by hand.

    Each row is `{path, kind: entry | block | directive, text}`; one set by hand has `set: true`
    and, where the settings write that word too, `original`. `entries` has every entry of the
    project, with `used: false` for one that the chosen mesher's files do not take.
    """
    from stokes.compile.of14.external import entry_text, rows
    from stokes.mesh.entries import FILES, file_of, used, written

    node = _settings(ctx)
    mesher = str(node.params.get("mesher") or "snappy")
    name = file_of(mesher, file)
    stored = _items(node)
    mine = used(stored, mesher)
    plain = written(ctx.session, node, entries=False).get(name, "").encode()
    made = written(ctx.session, node, entries=True).get(name, "").encode() if mine else plain
    by_hand = {tuple(item["path"]) for item in mine if item["file"] == name}
    out = rows(made)
    for row in out:
        if row["kind"] == "entry" and tuple(row["path"]) in by_hand:
            row["set"] = True
            row["original"] = entry_text(plain, row["path"])
    return {
        "mesher": mesher,
        "file": name,
        "files": list(FILES[mesher]),
        "rows": out,
        "entries": [{**item, "used": item in mine} for item in stored],
    }


@command(
    "mesh.entry_set",
    params=(
        ParamDef(
            "path", "array", description='The keys down to it: ["boundaryLayers", "nLayers"].'
        ),
        ParamDef(
            "value",
            "any",
            description="A number, boolean, word, list, or {tokens: [...]} for several side by "
            "side. Lengths in metres, as the file has them.",
        ),
        FILE,
    ),
)
def mesh_entry_set(
    ctx: CommandContext,
    path: list[Any],  # Any: JSON from the caller, checked by stored()
    value: Any,  # Any: JSON from the caller, checked by stored()
    file: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Set one word of the mesher's own dictionary, for what has no setting. One undo step.

    Look in mesh.settings first: a setting is checked and explained, this is not. It wins over the
    setting that writes the same word, and setting it again replaces it. `text` is what the file
    will say; `original` what it said. While the case cannot be written (`not_tried` says why), only
    the value's form is checked. Mesh again to see what it did.
    """
    import copy

    from stokes.cases.overrides import stored, upsert
    from stokes.compile.of14.external import entry_text
    from stokes.mesh.entries import file_of, written

    node = _settings(ctx)
    name = file_of(str(node.params.get("mesher") or "snappy"), file)
    item = stored(name, path, value)
    items = upsert(_items(node), item)
    out: dict[str, Any] = {"file": name, "path": item["path"], "entries": len(items)}
    try:
        plain = written(ctx.session, node, entries=False)
    except StokesError as exc:  # no geometry yet, or settings that do not go together
        out["not_tried"] = exc.message
    else:
        if name not in plain:
            raise MeshInvalid(
                f"this case has no {name}", details={"code": "mesh.entry_file", "file": name}
            )
        trial = copy.copy(node)
        trial.params = {**node.params, "entries": items}
        made = written(ctx.session, trial, entries=True)
        out["text"] = entry_text(made[name].encode(), item["path"])
        out["original"] = entry_text(plain[name].encode(), item["path"])
    _record(ctx, node, items)
    return {**out, "next": "mesh.generate"}


@command(
    "mesh.entry_reset",
    params=(
        ParamDef(
            "path", "array", required=False, description="The entry; default: all of the file's."
        ),
        ParamDef(
            "file",
            "string",
            required=False,
            description="Which dictionary, such as meshDict; default: every one.",
        ),
    ),
)
def mesh_entry_reset(
    ctx: CommandContext,
    path: list[Any] | None = None,  # Any: JSON from the caller
    file: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Take back entries set by hand, as one undo step: one, a file's, or all without arguments."""
    from stokes.cases.overrides import check_path

    node = _settings(ctx)
    keys = list(check_path(path)) if path is not None else None
    name = file if file is None or "/" in file else f"system/{file}"
    before = _items(node)
    after = [
        item
        for item in before
        if not (name in (None, item["file"]) and (keys is None or item["path"] == keys))
    ]
    if len(after) != len(before):
        _record(ctx, node, after)
    return {"removed": len(before) - len(after), "entries": len(after)}


def _settings(ctx: CommandContext) -> Node:
    node = ctx.session.require_project().find(SETTINGS_PATH)
    if node is None:
        raise MeshInvalid("there are no mesh settings yet; choose a mesher with mesh.configure")
    return node


def _items(node: Node) -> list[dict[str, Any]]:  # Any: JSON
    return [dict(item) for item in node.params.get("entries") or []]


def _record(ctx: CommandContext, node: Node, items: list[dict[str, Any]]) -> None:  # Any: JSON
    ctx.session.undo.push(SetParam(node.id, "entries", items), ctx.session.require_project())
    ctx.session.emit("node.changed", node_id=node.id, path=node.path, param="entries")

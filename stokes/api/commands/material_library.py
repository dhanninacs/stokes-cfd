"""Materials that move between projects (ADR-0018 decision 9): duplicate one, write it to a file,
read it back, and keep it in the personal library.

``material.export`` and ``material.import`` exchange the record of
``stokes.physics.materials.exchange``: SI numbers in JSON, checked on the way in as untrusted
input. A client that has the file already (a browser) passes the record itself; ``path`` is for a
caller on this computer. ``material.save_to_library`` keeps the same record in
``<Stokes home>/materials``, where ``material.library_search`` finds it under the provider
``user_library`` and ``material.add_from_library`` adds it to any project.

Errors: ``materials.record_invalid``, ``materials.name_taken``, ``materials.fluid_unknown``,
``validation``. Import rule: as ``stokes.api.commands.material``, whose helpers these share.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from stokes.api.commands.material import (
    MATERIAL,
    NODE_ID,
    _emit_group,
    _material,
    _material_summary,
    _push,
    _service,
    _unique,
)
from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import ValidationError
from stokes.physics.materials import adding
from stokes.physics.materials.model import KIND_PROPERTIES

if TYPE_CHECKING:
    from stokes.model import Node
    from stokes.physics.materials.exchange import Parsed

#: A property's provenance, carried by a duplicate: it is the same fit of the same library.
_PROVENANCE: tuple[str, ...] = ("library", "fit", "signature", "detached", "missing", "data")


def add_parsed(
    ctx: CommandContext, parsed: Parsed, name: str | None, node_id: str | None, label: str
) -> dict[str, Any]:  # Any: JSON
    """Add a checked record to the project as a user material, one undo step."""
    from stokes.physics.materials.authoring import create_command, ensure_materials_group

    project = ctx.session.require_project()
    _service(ctx)
    _emit_group(ctx.session, ensure_materials_group(project))
    final = name or _unique(project, adding.node_name(parsed.name))
    cmd = create_command(
        final,
        parsed.kind,
        parsed.params,
        parsed.properties,
        node_id=node_id,
        label=label.format(name=final),
        material_meta={"origin": parsed.origin} if parsed.origin else None,
    )
    results = _push(ctx, cmd)
    ctx.record(name=final, node_id=results[0]["id"])
    return _material_summary(project, project.get(results[0]["id"]))


@command(
    "material.duplicate",
    params=(
        MATERIAL,
        ParamDef("name", "string", required=False, description="Default: the name with _copy."),
        NODE_ID,
    ),
)
def material_duplicate(
    ctx: CommandContext, material: str, name: str | None = None, node_id: str | None = None
) -> dict[str, Any]:  # Any: JSON
    """Copy a material, its expressions and its library provenance included, as one undo step. No
    region uses the copy until it is assigned."""
    from stokes.model import QuantityValue
    from stokes.physics.materials.authoring import create_command

    project = ctx.session.require_project()
    node = _material(project, material)
    _service(ctx).require_idle(node.id, node.name)

    def copied(source: Node) -> dict[str, Any]:  # Any: parameter values
        return {
            key: (value.expr or value.value) if isinstance(value, QuantityValue) else value
            for key, value in source.params.items()
            if value is not None
        }

    kind = str(node.params.get("kind"))
    children = {c.name: c for c in node.children if c.type == "property"}
    lacking = [p for p in KIND_PROPERTIES[kind] if p not in children]
    if lacking:
        raise ValidationError(f"{node.name} has no {', '.join(lacking)} property to copy")
    final = name or _unique(project, f"{node.name}_copy")
    cmd = create_command(
        final,
        kind,
        copied(node),
        {p: copied(children[p]) for p in KIND_PROPERTIES[kind]},
        metas={
            p: {k: children[p].meta[k] for k in _PROVENANCE if k in children[p].meta}
            for p in KIND_PROPERTIES[kind]
        },
        node_id=node_id,
        label=f"duplicate material {node.name}",
    )
    results = _push(ctx, cmd)
    ctx.record(name=final, node_id=results[0]["id"])
    return _material_summary(project, project.get(results[0]["id"]))


def _file(ctx: CommandContext, path: str, *, existing: bool) -> Path:
    """The .json file a path names, outside the project's own folder."""
    target = Path(path).expanduser().resolve()
    if target.suffix.lower() != ".json":
        raise ValidationError(
            f"a material file ends in .json; got {target.name}", details={"path": str(target)}
        )
    if existing and not target.is_file():
        raise ValidationError(f"no file {target}", details={"path": str(target)})
    if not existing:
        if target.exists() and not target.is_file():
            raise ValidationError(f"{target} is not a file", details={"path": str(target)})
        if not target.parent.is_dir():
            raise ValidationError(f"no folder {target.parent}", details={"path": str(target)})
        folder = ctx.session.project_path
        if folder is not None and target.is_relative_to(Path(folder).resolve()):
            raise ValidationError(
                f"export outside the project folder {folder}", details={"path": str(target)}
            )
    return target


@command(
    "material.export",
    params=(
        MATERIAL,
        ParamDef(
            "path",
            "string",
            required=False,
            description="A .json file to write on this computer. Without it only the record is "
            "returned, for the client to save.",
        ),
    ),
    mutates=False,
)
def material_export(
    ctx: CommandContext, material: str, path: str | None = None
) -> dict[str, Any]:  # Any: JSON
    """One material as a JSON record in SI numbers: its state and each property's method. An
    expression is written as the value it has now."""
    from stokes.physics.materials import exchange

    node = _material(ctx.session.require_project(), material)
    record = exchange.record_of(node)
    exchange.parse(record)  # a file that could not be imported again is refused here, not there
    reply = {
        "material": node.id,
        "file_name": f"{node.name}.material.json",
        "record": record,
        "file": None,
    }
    if path is not None:
        target = _file(ctx, path, existing=False)
        try:
            target.write_text(exchange.text_of(record), encoding="utf-8")
        except OSError as exc:
            raise ValidationError(f"cannot write {target}: {exc}") from exc
        reply["file"] = str(target)
    return reply


@command(
    "material.import",
    params=(
        ParamDef(
            "record",
            "object",
            required=False,
            description="The record itself, as material.export returns it.",
        ),
        ParamDef("path", "string", required=False, description="Or a .json file of one."),
        ParamDef("name", "string", required=False, description="Default: the record's name."),
        NODE_ID,
    ),
)
def material_import(
    ctx: CommandContext,
    record: dict[str, Any] | None = None,  # Any: untrusted JSON, checked by exchange.parse
    path: str | None = None,
    name: str | None = None,
    node_id: str | None = None,
) -> dict[str, Any]:  # Any: JSON
    """Add the material of a record or a file to the project as one undo step. The record is
    checked against the method catalogue first; what it makes is a user material."""
    from stokes.physics.materials import exchange

    if record is None and path is None:
        raise ValidationError("material.import needs a record or a path")
    raw: Any = record  # Any: untrusted JSON
    if raw is None:
        target = _file(ctx, str(path), existing=True)
        try:
            with target.open("rb") as handle:
                raw = exchange.load_text(handle.read(exchange.MAX_BYTES + 1))
        except OSError as exc:
            raise ValidationError(f"cannot read {target}: {exc}") from exc
    result = add_parsed(ctx, exchange.parse(raw), name, node_id, "import material {name}")
    ctx.record(record=raw)  # a replay does not need the file
    return result


@command(
    "material.save_to_library",
    params=(
        MATERIAL,
        ParamDef("name", "string", required=False, description="Default: the material's name."),
        ParamDef(
            "overwrite",
            "boolean",
            required=False,
            default=False,
            description="Replace a saved material of that name.",
        ),
    ),
    mutates=False,
)
def material_save_to_library(
    ctx: CommandContext, material: str, name: str | None = None, overwrite: bool = False
) -> dict[str, Any]:  # Any: JSON
    """Keep a material in your personal library, for every project on this computer."""
    from stokes.physics.materials import exchange
    from stokes.physics.materials.providers import user_library

    node = _material(ctx.session.require_project(), material)
    record = exchange.record_of(node)
    exchange.parse(record)
    final = name or node.name
    path = user_library.save(final, record, overwrite=overwrite)
    return {"provider": user_library.NAME, "fluid": final, "file": str(path)}


@command(
    "material.remove_from_library",
    params=(ParamDef("name", "string", description="The saved material's name."),),
    mutates=False,
    requires_project=False,
)
def material_remove_from_library(ctx: CommandContext, name: str) -> dict[str, Any]:  # Any: JSON
    """Delete a saved material's file from your personal library; projects that use it keep their
    own copy."""
    from stokes.physics.materials.providers import user_library

    user_library.remove(name)
    return {"removed": name}

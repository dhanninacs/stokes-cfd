"""Entries set by hand in the mesher's own dictionary, for what has no setting (issue #53).

A mesher reads more words than Stokes has settings for. One of them can be set as a recorded
override: `{file, path, value}`, the same typed item an imported case's edits are
(`stokes.cases.overrides`), kept in the mesh settings' `entries`. **A value is a typed token, never
text**: it cannot add a directive, a variable or code, and the host's own check still reads the file
that comes out.

They are applied to the file after the driver has written it, so they win over the setting that
wrote the same word. They count for the mesh's basis: a mesh is out of date when one changes. An
entry for a file that the chosen mesher does not write is kept and not used, so a change of mesher
and back loses nothing.

Headless; imports `stokes.cases` and the drivers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:  # the schema that reads this module is the model's own
    from stokes.model import Node

_CARTESIAN = ("system/meshDict",)
#: What each mesher reads and a person may add to, its main one first. StokesMesh's own programs
#: take no dictionary: what they can do is a setting.
FILES: dict[str, tuple[str, ...]] = {
    "blockmesh": ("system/blockMeshDict",),
    "snappy": (
        "system/snappyHexMeshDict",
        "system/surfaceFeaturesDict",
        "system/blockMeshDict",
    ),
    "cfmesh": _CARTESIAN,
    "cfmesh_tet": _CARTESIAN,
    "cfmesh_poly": _CARTESIAN,
    "polyhex": _CARTESIAN,
    "swept": _CARTESIAN,
}


def validate_entries(node: Node, value: Any) -> Any:  # Any: the stored JSON list
    """`entries` when written: every item a typed override of a file some mesher reads."""
    from stokes.cases.overrides import parse_list

    known = {name for names in FILES.values() for name in names}
    for item in parse_list(value):
        if item.file not in known:
            raise MeshInvalid(
                f"{item.file} is not a mesher's dictionary; there are {', '.join(sorted(known))}",
                details={"code": "mesh.entry_file", "file": item.file},
            )
    return value


def file_of(mesher: str, name: str | None) -> str:
    """The file ``name`` means for this mesher: its main one by default, and `meshDict` will do."""
    files = FILES.get(mesher, ())
    if not files:
        raise MeshInvalid(
            f"{mesher} reads no dictionary; what it can do is in mesh.settings",
            details={"code": "mesh.entry_file", "mesher": mesher},
        )
    if name is None:
        return files[0]
    full = name if "/" in name else f"system/{name}"
    if full not in files:
        raise MeshInvalid(
            f"{mesher} does not read {name}; it reads {', '.join(files)}",
            details={"code": "mesh.entry_file", "mesher": mesher, "file": name},
        )
    return full


def used(items: Any, mesher: str) -> list[dict[str, Any]]:  # Any: the stored JSON list
    """Those of the stored entries this mesher's files take, as plain JSON."""
    files = FILES.get(mesher, ())
    return [dict(item) for item in items or [] if item.get("file") in files]


def with_entries(snap: Any, items: Any) -> Any:  # Any: a mesher's snapshot, the stored list
    """The snapshot carrying the entries its mesher takes, which puts them into its basis."""
    import dataclasses

    mine = used(items, str(snap.mesher))
    if not mine:
        return snap
    if getattr(snap, "apart", ()) or getattr(snap, "placed", ()):
        raise MeshInvalid(
            "entries of the mesher's own dictionary work on one mesh; this set-up meshes several "
            "bodies, each with its own. Remove them (mesh.entry_reset) or mesh one body",
            details={"code": "mesh.control_unsupported", "settings": ["entries"]},
        )
    return dataclasses.replace(snap, controls={**snap.controls, "entries": mine})


def apply(files: dict[str, str], snap: Any) -> dict[str, str]:  # Any: a mesher's snapshot
    """The driver's files with the snapshot's entries set in them."""
    items = (getattr(snap, "controls", None) or {}).get("entries")
    if not items:
        return files
    from stokes.cases.overrides import parse_list
    from stokes.compile.of14.external import write

    wanted = parse_list(items)
    touched = {item.file for item in wanted}
    made = write({name: files[name].encode() for name in touched if name in files}, wanted)
    return {**files, **{name: data.decode() for name, data in made.items()}}


def written(session: Any, settings: Node, *, entries: bool) -> dict[str, str]:  # Any: Session
    """The dictionaries of the case as it is set, with or without the entries set by hand."""
    from stokes.mesh.drivers import driver_for
    from stokes.mesh.snapshot import snapshot_for

    snap = snapshot_for(session, settings)
    made = driver_for(str(snap.mesher)).write(snap)
    files = {name: made[name] for name in FILES.get(str(snap.mesher), ()) if name in made}
    return apply(files, snap) if entries else files


def said(items: Any) -> str:  # Any: the snapshot's JSON list
    """One line on a mesh made with entries set by hand, or nothing."""
    if not items:
        return ""
    names = ", ".join("/".join(item["path"]) for item in items[:4])
    more = f" and {len(items) - 4} more" if len(items) > 4 else ""
    return f"set by hand in the mesher's own dictionary: {names}{more}"

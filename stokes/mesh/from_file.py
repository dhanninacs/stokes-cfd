"""The record for a mesh a file brought: which boundary holds which of its faces (ADR-0070).

The file itself is not read here, since this runs after every edit of the model: each part keeps
its domain's zones and cell count from the import (``meta["mesh_file"]``), and that is enough.

Headless.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from stokes.mesh.errors import MeshInvalid

if TYPE_CHECKING:  # pragma: no cover - typing only
    from stokes.api.session import Session
    from stokes.model.nodes import Node
    from stokes.model.project import Project

#: The mesher id, and the key a part's facts are kept under.
MESHER = "file"
META = "mesh_file"
UNASSIGNED = "unassigned"


def facts_of(part: Node) -> dict[str, Any] | None:  # Any: JSON
    """What the file said of the part's domain, or None for a part that is not from a mesh."""
    facts = part.meta.get(META)
    if not isinstance(facts, dict) or not isinstance(facts.get("faces"), list):
        return None
    return facts


def shared_in_file(parts: list[Node]) -> dict[str, dict[int, str]] | None:
    """Per part, the faces it shares and the name of the body on the other side; None when the
    parts are not the bodies of one mesh file."""
    from stokes.geometry.store import solid_index

    facts = [facts_of(part) for part in parts]
    if None in facts or len({part.params.get("source") for part in parts}) != 1:
        return None
    names = {solid_index(part): str(part.name) for part in parts}
    return {
        str(part.id): {
            face_id: names[int(face["other"])]
            for face_id, face in enumerate((held or {})["faces"])
            if int(face["other"]) in names
        }
        for part, held in zip(parts, facts, strict=True)
    }


def _refuse(message: str, code: str = "mesh.not_a_mesh_file", **details: Any) -> MeshInvalid:
    return MeshInvalid(message, details={"code": code, **details})


def _parts(project: Any, domain_part: Any) -> list[tuple[str, str, Node]]:
    """``(region name, kind, part)`` of every body of the file, in the file's order.

    Several bodies need a region each; one body needs none.
    """
    from stokes.geometry.store import solid_index
    from stokes.mesh.conjugate import region_bodies

    held = [(name, kind, parts[0]) for _node, kind, parts, name in region_bodies(project)]
    first = project.find(str(domain_part or "")) or (held[0][2] if held else None)
    if first is None or first.type != "part":
        found = [n for n in project.root.walk() if n.type == "part" and facts_of(n) is not None]
        first = found[0] if found else None
    if first is None or facts_of(first) is None:
        raise _refuse(
            "this mesher uses the mesh a file brought, and the part has none: import a Fluent "
            ".msh, a Nastran .nas or .bdf or a CGNS .cgns file, or choose another mesher"
        )
    source = first.params.get("source")
    every = [
        n for n in project.root.walk() if n.type == "part" and n.params.get("source") == source
    ]
    group = first.parent
    every = sorted((n for n in every if n.parent is group), key=solid_index)
    if len(every) == 1:
        return [("", "fluid", first)]
    by_part = {str(part.id): (name, kind) for name, kind, part in held}
    missing = [str(p.name) for p in every if str(p.id) not in by_part]
    if missing:
        raise _refuse(
            f"every body of the mesh needs a region; {', '.join(missing)} has none "
            "(mesh.use_zones makes them)",
            "mesh.region_missing",
            parts=missing,
        )
    foreign = [name for name, _kind, part in held if part not in every]
    if foreign:
        raise _refuse(
            f"{', '.join(foreign)} is not in the imported mesh; leave it out, or choose a mesher "
            "that meshes every body",
            "mesh.region_apart",
            regions=foreign,
        )
    return [(*by_part[str(part.id)], part) for part in every]


def build_file_snapshot(
    session: Session, settings: Node, *, project: Project | None = None
) -> Any:  # Any: `FileSnapshot`
    """The record: every outside face in one boundary, those in none under ``unassigned``."""
    from stokes.geometry.meshfile import unit_scale
    from stokes.geometry.store import GeometryStore, solid_index
    from stokes.mesh import snapshot as base
    from stokes.mesh.drivers.filemesh import FilePatch, FileSnapshot
    from stokes.mesh.drivers.snappy import Surface, Zone
    from stokes.model import registry

    tree = project if project is not None else session.require_project()
    own = base._params(settings, registry)
    bodies = _parts(tree, own["domain_part"])
    several = len(bodies) > 1
    store = GeometryStore.of(session)
    faces: dict[str, list[tuple[int, int]]] = {}
    kinds: dict[str, str] = {}
    members: dict[str, Any] = {}
    digests: dict[str, str] = {}
    of_region: dict[str, list[str]] = {}
    pairs: set[tuple[str, str]] = set()
    bases, cells = [], 0
    names = {solid_index(part): name for name, _kind, part in bodies}
    solid = {solid_index(part): kind == "solid" for _name, kind, part in bodies}
    for name, _kind, part in bodies:
        facts, body, basis = facts_of(part), solid_index(part), store.basis(part)
        if facts is None:
            raise _refuse(f"{part.name} lost what its mesh file said; import the file again")
        cells += int(facts["cells"])
        bases.append(basis)
        outside = {i for i, face in enumerate(facts["faces"]) if int(face["other"]) < 0}
        for face in facts["faces"]:
            other = int(face["other"])
            if other in names and several:
                if not (solid[body] or solid[other]):
                    raise _refuse(
                        f"the flows {name!r} and {names[other]!r} share a wall with no thickness; "
                        "put a solid between them in the mesh",
                        "mesh.fluids_touch",
                        regions=[name, names[other]],
                    )
                pairs.add((min(name, names[other]), max(name, names[other])))
        tags, tag_kinds, found, digest = base._tag_faces(tree, part, len(facts["faces"]), basis)
        claimed: dict[int, str] = {}
        for tag in sorted(tags):
            for face_id in sorted(tags[tag] & outside):
                if face_id in claimed:
                    raise _refuse(
                        f"{claimed[face_id]!r} and {tag!r} both hold the face "
                        f"{facts['faces'][face_id]['name']!r} of {part.name}",
                        "mesh.invalid",
                    )
                claimed[face_id] = tag
                faces.setdefault(tag, []).append((body, face_id))
        for face_id in sorted(outside - claimed.keys()):
            faces.setdefault(UNASSIGNED, []).append((body, face_id))
        kinds |= tag_kinds
        members |= found
        digests |= digest
        of_region[name] = [n for n, held in faces.items() if any(b == body for b, _ in held)]
    for name in faces:
        if kinds.get(name) == "cyclic":
            raise _refuse(
                f"{name!r} is a periodic side; Stokes cannot pair the sides of a mesh from a file "
                "yet",
                "mesh.control_unsupported",
            )
    types = {
        name: "wall"
        if name == UNASSIGNED
        else {"wall": "wall", "symmetry": "symmetry"}.get(kinds.get(name, ""), "patch")
        for name in faces
    }
    solids = [name for name, kind, _part in bodies if kind == "solid"]
    first = bodies[0][2]
    return FileSnapshot(
        mesher=MESHER,
        surfaces=tuple(Surface(name, "", name, types[name]) for name in sorted(faces)),
        max_non_ortho=float(own["max_non_ortho"]),
        max_skewness=float(own["max_skewness"]),
        settings_id=str(settings.id),
        domain="part",
        domain_part=str(first.id),
        part_basis="+".join(bases),
        side_kinds={n: "patch" if t == "patch" else "wall" for n, t in types.items()},
        side_tags=base._tag_node_ids(tree),
        tag_members=members,
        tag_digests={n: d for n, d in digests.items() if n in faces},
        zones=tuple(
            Zone(name=name, kind="solid" if kind == "solid" else "fluid", part=str(part.id))
            for name, kind, part in bodies
        )
        if several
        else (),
        default_region=(solids or [bodies[-1][0]])[-1] if several else "",
        interfaces=tuple(sorted(pairs)),
        region_patches={n: tuple(p) for n, p in of_region.items()} if several else {},
        source=str(first.params.get("source") or ""),
        scale=unit_scale(str(first.params.get("units") or "m")),
        cells=cells,
        patches=tuple(FilePatch(n, types[n], tuple(held)) for n, held in sorted(faces.items())),
        region_names=names if several else {},
    )

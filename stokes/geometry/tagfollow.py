"""A solid's boundary tags across a run of the operation that makes it (ADR-0065).

A new dimension makes the body again, and its faces are new faces. Their tags follow by number while
the body keeps the same faces, which a change of dimension does: OCCT builds the same faces in the
same order. That is checked, not assumed (the count, and the way each tagged flat face looks). When
the faces did change, a flat boundary still in its own plane is found by it
(:mod:`stokes.geometry.retag`), and a tag that cannot be found that way either is left stale for the
user, never guessed: the floor of a pocket that is gone must not become the face above it.

Used by the operation store after every run, and by the studies. Import rule: numpy inside the
functions.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from stokes.geometry.errors import OperationInvalid

if TYPE_CHECKING:
    from stokes.geometry.carry import Event
    from stokes.geometry.mesh import PartMesh
    from stokes.model.nodes import Node
    from stokes.model.project import Project

SAME_WAY = 0.996
"""Cosine of about 5 degrees: a tagged flat face still looks the way it did."""


@dataclass(frozen=True)
class SolidTags:
    """How one solid's boundary tags are found again."""

    faces: int
    tags: Mapping[str, tuple[int, ...]]
    ways: Mapping[int, tuple[float, float, float]]
    """The normal of each tagged flat face."""
    rules: list[Any] | None  # Any: retag.Rule
    why: str
    """Why there are no plane rules, when there are none."""

    def find(self, mesh: PartMesh) -> dict[str, list[int]]:
        """Each tag's face ids on the rebuilt mesh; :class:`OperationInvalid` when one is lost."""
        from stokes.geometry.retag import apply_rules, faces_of

        now, _ = faces_of(mesh)
        same = len(now) == self.faces and all(
            i in now and sum(a * b for a, b in zip(now[i].normal, way, strict=True)) >= SAME_WAY
            for i, way in self.ways.items()
        )
        if same:
            return {tag: list(ids) for tag, ids in self.tags.items()}
        if self.rules is None:
            raise OperationInvalid(
                f"the rebuilt body has {len(now)} faces where it had {self.faces}, and its "
                f"boundaries cannot be found again: {self.why}"
            )
        return apply_rules(mesh, self.rules)


def tags_on(project: Project, mesh: PartMesh | None, part: Node) -> SolidTags | None:
    """The tags that hold faces of ``part`` as it is now, or None when none does. A member picked on
    an earlier version of the part is left out: its numbers are of another surface."""
    from stokes.geometry.carry import tags_of
    from stokes.geometry.retag import faces_of, rules_for
    from stokes.geometry.selection import load_members

    held: dict[str, tuple[int, ...]] = {}
    basis = part.params.get("basis") or None
    for tag in tags_of(project):
        raw = tag.params.get("members")
        for member in load_members(raw) if raw else ():
            if member.part != part.id or member.faces is None:
                continue
            if member.basis is None or member.basis == basis:
                held[tag.id] = tuple(int(i) for i in member.ids(None))
    if not held or mesh is None:
        return None
    faces, _ = faces_of(mesh)
    rules, why = None, ""
    try:
        rules = rules_for(mesh, [(tag, list(ids)) for tag, ids in held.items()])
    except OperationInvalid as exc:
        why = exc.message
    ways = {
        i: faces[i].normal for ids in held.values() for i in ids if i in faces and _flat(mesh, i)
    }
    return SolidTags(len(faces), held, ways, rules, why)


def _flat(mesh: PartMesh, face: int) -> bool:
    """Whether every triangle of the face looks one way."""
    import numpy as np

    for solid in mesh.solids:
        ids = np.asarray(solid.face_ids).reshape(-1)
        mine = np.asarray(solid.indices).reshape(-1, 3)[ids == face]
        if not mine.size:
            continue
        p = np.asarray(solid.positions, dtype=np.float64).reshape(-1, 3)
        turned = np.cross(p[mine[:, 1]] - p[mine[:, 0]], p[mine[:, 2]] - p[mine[:, 0]])
        total = float(np.linalg.norm(turned, axis=1).sum())
        return total > 0 and float(np.linalg.norm(turned.sum(axis=0))) > (1 - 1e-6) * total
    return False


def follow(project: Project, part: Node, mesh: PartMesh, how: SolidTags) -> list[Event]:
    """Put the faces each tag held on the rebuilt ``part`` back into it. Like the tags a run carries
    from its inputs, a model edit outside the undo stack: it follows the run, and undoing the change
    of dimension runs the operation again."""
    from stokes.geometry.carry import _members, _set_member
    from stokes.geometry.selection import Member, merge

    basis = str(part.params.get("basis") or "") or None
    events: list[Event] = []
    for tag_id, faces in how.find(mesh).items():
        tag = project.find(tag_id)
        held = (_members(tag) or ()) if tag is not None else ()
        # What the run carried from its inputs is newer than what the output held before.
        carried = any(m.part == part.id and m.basis == basis for m in held)
        if tag is not None and not carried:
            member = Member(part.id, merge((f, f) for f in sorted(faces)), basis)
            events.extend(_set_member(project, tag, part.id, member))
    return events

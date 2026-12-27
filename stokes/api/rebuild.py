"""A model run again with other dimensions, and its boundary tags found again on what came out.

Three things change a dimension and need the inlet to stay the inlet: a design study's point
(ADR-0058), ``cad.update`` (ADR-0065) and an applied optimum (ADR-0037). A rebuilt surface may
number its faces another way, so each tag is remembered by what its faces are before the change and
looked up after it:

- an implicit part's by plane, with one tag for the rest of it (:mod:`stokes.geometry.retag`);
- a solid's by number, or by plane when its faces changed (:mod:`stokes.geometry.tagfollow`).

Import rule: the geometry store and numpy inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from stokes.errors import StokesError

if TYPE_CHECKING:
    from stokes.api.session import Session

Check = Callable[[], None]
Remembered = dict[str, Any]  # Any: SolidTags or retag.Rule list, by part id


def remember_tags(session: Session) -> Remembered:
    """How each body an operation makes finds its boundary tags again, from the model as it is."""
    from stokes.api.commands.shape_apply import _rules
    from stokes.geometry.model import rebuilt_by
    from stokes.geometry.store import GeometryStore
    from stokes.geometry.tagfollow import tags_on

    store = GeometryStore.of(session)
    project = session.require_project()
    found: Remembered = {}
    for node in project.nodes():
        if node.type != "part" or not rebuilt_by(project, node):
            continue
        if node.params.get("family") == "implicit":
            rules = _rules(session, node.id)
            if rules:
                found[node.id] = rules
        elif (tags := tags_on(project, store.mesh(node.id), node)) is not None:
            found[node.id] = tags
    return found


def rebuild_all(session: Session, check: Check) -> None:
    """Run every operation that makes a part again, in tree order."""
    from stokes.api.commands.shape_apply import _rebuild
    from stokes.geometry.model import OPERATIONS_PATH, is_rebuildable

    group = session.require_project().find(OPERATIONS_PATH)
    for op in [n.id for n in group.walk() if is_rebuildable(n.type)] if group else []:
        check()
        _rebuild(session, [op])


def restore_tags(session: Session, remembered: Remembered, check: Check) -> dict[str, int]:
    """Find each remembered tag's faces on the bodies as they are now and write them back; the
    number of faces by tag name."""
    from stokes.geometry.retag import apply_rules
    from stokes.geometry.store import GeometryStore
    from stokes.geometry.tagfollow import SolidTags

    counts: dict[str, int] = {}
    for part, how in remembered.items():
        check()
        mesh = GeometryStore.of(session).mesh(part)
        if mesh is None:
            raise StokesError("the rebuilt part has no mesh", code="study.not_ready")
        found = how.find(mesh) if isinstance(how, SolidTags) else apply_rules(mesh, how, moved=True)
        for tag, faces in found.items():
            session.execute("tag.rematch", tag=tag, result=[{"part": part, "faces": faces}])
            counts[str(session.require_project().get(tag).name)] = len(faces)
    return counts

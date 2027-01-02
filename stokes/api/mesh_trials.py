"""Several mesh set-ups tried side by side (`mesh.try`), for a caller that steers the mesh.

Built on the mesh study: each variant is a private copy of the project under
`<project>/mesh-trials/<trial>/`, meshed one after the other by the same commands and queues as the
button. The live project is not touched until `mesh.try_use` makes one variant's changes in it.

A variant is what to change from the project as it is: a scale for every cell size, settings of
`mesh.configure`, and other calls of a short list (`ALSO`), such as a wall's own layers or a
refinement. One that cannot be meshed is noted, and the next one runs.

Headless: the API and the mesh service; no Qt, VTK or OCP here.
"""

from __future__ import annotations

import shutil
from typing import Any

from stokes.api.mesh_study import _SIZED, MeshStudies, MeshStudyError
from stokes.api.private_runs import make_mesh
from stokes.api.session import Session
from stokes.errors import StokesError
from stokes.log import get_logger
from stokes.model.project import Project

log = get_logger(__name__)

#: The other calls a variant may make: they change how the project is meshed and nothing else.
ALSO = (
    "parameter.set",
    "mesh.refine_add",
    "mesh.refine_set",
    "mesh.refine_remove",
    "mesh.edit_add",
    "mesh.edit_remove",
    "mesh.body_role",
    "mesh.entry_set",
    "mesh.entry_reset",
)
MOST = 12
#: The project as it is, tried with the others unless it is left out.
AS_SET = "as_set"


def change(session: Session, variant: dict[str, Any]) -> None:  # Any: JSON
    """Make a variant's changes in a session's project, with the commands anyone uses."""
    factor = float(variant.get("scale") or 1.0)
    if factor != 1.0:
        scale(session, factor)
    values, mesher = dict(variant.get("values") or {}), variant.get("mesher")
    if values or mesher:
        named = {"mesher": str(mesher)} if mesher else {}
        session.execute("mesh.configure", values=values, **named)
    for call in variant.get("also") or []:
        session.execute(str(call["command"]), **dict(call.get("params") or {}))


def scale(session: Session, factor: float) -> int:
    """Every cell size in the model times ``factor``, through commands. Returns how many."""
    changed = 0
    for node in list(session.require_project().nodes()):
        for name in _SIZED.get(node.type, ()):
            value = getattr(node.params.get(name), "value", node.params.get(name))
            if isinstance(value, int | float) and value > 0.0:
                size = f"{float(value) * factor:.6g} [m]"
                session.execute("parameter.set", node=str(node.id), name=name, value=size)
                changed += 1
    return changed


class MeshTrials(MeshStudies):
    """The session's trials: the records on disk, and the one under way."""

    KEY = "mesh_trials"
    FOLDER = "mesh-trials"
    EVENT = "mesh_trial"
    STEPS = ("mesh", "check")
    ENDS_AT_FAILURE = False
    NONE_YET = "nothing was tried yet; start with mesh.try"

    def _named_right(self, names: list[Any]) -> bool:  # Any: JSON
        return bool(names) and all(isinstance(name, str) for name in names)

    def prepare(self, record: dict[str, Any], project: Project) -> None:  # Any: JSON
        """Write each variant's own project. **A change that is refused is refused here**, before
        anything is meshed, with the variant's name."""
        from stokes.api.mesh_study import level_project
        from stokes.model.persist import save_project

        folder = self.folder(str(record["id"]))
        try:
            for level in record["levels"]:
                place = folder / f"{level['name']}.stokes"
                save_project(level_project(project, 1.0), place)
                session = Session()
                session.private = True
                session.execute("project.open", path=str(place))
                try:
                    change(session, level["variant"])
                except StokesError as exc:
                    raise MeshStudyError(
                        f"{level['name']}: {exc.message}",
                        code="mesh.try_invalid",
                        details={"variant": level["name"], "cause": exc.code},
                    ) from exc
                session.execute("project.save")
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def _mesh(self, record: dict[str, Any], level: dict[str, Any], session: Session) -> None:
        self._check()

        def noted(job: str, host: str) -> None:
            self._step(record, level, "mesh", mesh_job=job, host=host)

        made = make_mesh(session, force=True, noted=noted, check=self._check)
        self._step(record, level, "check", cells=int(made["cells"]), mesh_ok=bool(made["ok"]))
        found = session.execute("mesh.quality")
        quality = {**dict(found.get("checkmesh") or {}), "cells": int(made["cells"])}
        with self._lock:
            level.update(quality=quality, next=list(found.get("next") or []))

    def _solve(self, record: dict[str, Any], level: dict[str, Any], session: Session) -> None:
        """A trial is of meshes: nothing is solved."""

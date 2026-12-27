"""Going on from a preview: the mesher starts at the step it stopped after (ADR-0070 addendum 4).

A preview (`stop_after`) leaves its cells, and a note of the steps they have been through, in the
job. A new job takes a copy of both, and the cfMesh programs skip those steps. The finished mesh is
the one a whole run makes: measured on a duct, hexahedra to the last digit, tetrahedra and polyhedra
within 3 micrometres, which is the rounding of the files between. **Only what comes
after the stop may have changed**: layers, the repair, the cell shapes, the changes to the mesh.
`start_digest` is the fingerprint of everything before it, kept with the preview; a mesh whose
beginning would differ is refused, since its cells would answer to settings nobody can see.

Standard library only.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, cast

from stokes.mesh.controls import STOPS
from stokes.mesh.errors import MeshInvalid

#: The types that can: one run of one program that keeps the steps. The poly-hexcore type goes on
#: from a tetrahedral mesh, and the swept and structured types do not take these steps.
MESHERS = ("cfmesh", "cfmesh_tet", "cfmesh_poly")
#: Where the polyhedral mesher does not: from the first cells on it made 50 points more in 21,892.
_APART = (("cfmesh_poly", "sizes"),)
#: What the agent copies: the cells and the note beside them.
PATHS = ("constant/polyMesh",)
#: The settings of `stokes.mesh.controls` read only after the last place a preview stops.
_FINISHING = frozenset(
    {
        "stop_after",
        "improve_mesh",
        "join_bad_cells",
        "cell_finish",
        "core_rows",
        "edits",
        "periodic",
        "strict_features",
        "layer_smoothing",
    }
)
_LAYERS = frozenset(
    {
        "layer_mode",
        "total_layer_thickness",
        "layer_aspect_ratio",
        "outer_layers",
        "outer_ratio",
        "layer_fit",
        "max_layer_step",
        "layer_exit_angle",
        "wall_layers",
        "layered_tetrahedra",
    }
)


def start_digest(snap: Any, stop: str) -> str:  # Any: a mesh snapshot
    """The fingerprint of what decides the mesh up to ``stop``."""
    from stokes.mesh.basis import mesh_basis_parts

    later = _FINISHING if stop == "layers" else _FINISHING | _LAYERS
    controls = dict(getattr(snap, "controls", {}) or {})
    # Without the controls the parts say the rest; the controls go in beside them, less the later
    parts = mesh_basis_parts(cast("Any", _Without(snap)), "", "")
    held = {name: parts.get(name) for name in ("geometry", "surface", "sizing", "mesher")}
    if stop == "layers":
        held["layers"] = parts.get("layers")
    before = {name: value for name, value in controls.items() if name not in later}
    text = json.dumps([held, before], sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class _Without:
    """A snapshot seen without its finer settings."""

    def __init__(self, snap: Any) -> None:
        self._snap = snap

    def __getattr__(self, name: str) -> Any:
        return {} if name == "controls" else getattr(self._snap, name)


def refuse(why: str) -> MeshInvalid:
    """The refusal to go on, with what to do instead."""
    return MeshInvalid(
        f"{why}. Generate the mesh from the start instead", details={"code": "mesh.no_preview"}
    )


def going_on(snap: Any, result: Any, host: str) -> dict[str, Any]:  # Any: snapshot, Node, JSON
    """What the agent copies to go on from ``result``, or a `MeshInvalid` that says why not."""
    if str(snap.mesher) not in MESHERS or getattr(snap, "apart", None):
        raise refuse("only a hex-dominant, tetrahedral or polyhedral mesh of one piece goes on")
    if getattr(snap, "placed", ()):
        raise refuse("a mesh with bodies placed in it does not go on from a preview")
    stop = str(result.meta.get("preview") or "") if result is not None else ""
    if result is None or not stop or result.params.get("state") != "done":
        raise refuse("there is no finished preview of this mesh type to go on from")
    if (str(snap.mesher), stop) in _APART:
        raise refuse("a polyhedral mesh does not go on from the preview of its cell sizes")
    if str(result.params.get("host") or "") != host:
        raise refuse("the preview was made on another host")
    steps = [*STOPS, "finished"]
    wanted = str(getattr(snap, "controls", {}).get("stop_after") or "finished")
    if steps.index(wanted) <= steps.index(stop):
        raise MeshInvalid(
            "set Preview to a later step or to the finished mesh first (stop_after)",
            details={"code": "mesh.no_preview", "parameter": "stop_after"},
        )
    if result.meta.get("preview_start") != start_digest(snap, stop):
        raise refuse("the part, its sizes or its surface settings changed after the preview")
    return {"job": str(result.params.get("job") or ""), "paths": list(PATHS)}

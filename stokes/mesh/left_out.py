"""The bodies that take part in the simulation and that a mesh leaves out.

snappyHexMesh meshes every body the regions hold. The other meshers mesh the domain's body alone
unless they are told to take them all, and a plate somebody gave a material and a temperature was
then missing from the mesh without a word. This says so, in one place for the mesh's own warnings,
the check before it and the app.

Import rule: headless; the model and the mesh package only.
"""

from __future__ import annotations

from typing import Any

#: The setting that makes a mesher take every body; a mesher in neither has none.
SWITCHES: dict[str, str] = {
    **dict.fromkeys(("cfmesh", "cfmesh_tet", "cfmesh_poly", "polyhex", "swept"), "separate_bodies"),
    "filled": "shared_faces",
}


def left_out(project: Any) -> list[Any]:  # Any: Project, part nodes
    """The part nodes the regions hold that the project's mesh settings leave out of the mesh."""
    from stokes.mesh.conjugate import is_multi_region, region_bodies
    from stokes.mesh.model import SETTINGS_PATH

    parts = [part for _node, _kind, held, _name in region_bodies(project) for part in held]
    if len(parts) < 2 or is_multi_region(project):
        return []
    settings = project.find(SETTINGS_PATH)
    if settings is not None and settings.params.get("domain") == "box":
        return []  # a box round the bodies: they are what the flow goes round
    chosen = str((settings.params.get("domain_part") if settings is not None else "") or "")
    if chosen not in {str(part.id) for part in parts}:
        chosen = str(parts[0].id)
    return [part for part in parts if str(part.id) != chosen]


def said(project: Any, mesher: str) -> str:  # Any: Project
    """What a person should know about it, or empty: who is left out, and the way on."""
    names = [str(part.name) for part in left_out(project)]
    if not names:
        return ""
    one = len(names) == 1
    start = (
        f"{', '.join(names)} {'has' if one else 'have'} a material but {'is' if one else 'are'} "
        "not in this mesh, so the run leaves "
        f"{'it' if one else 'them'} out"
    )
    switch = SWITCHES.get(mesher)
    if switch is None:
        return f"{start}: this mesher takes one body; snappyHexMesh and the cfMesh types take all"
    return f"{start}: switch on Mesh every body ({switch})"

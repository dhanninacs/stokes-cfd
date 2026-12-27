"""What to do about a finished mesh, as steps a person or an agent can take (ADR-0071).

checkMesh's numbers say how bad a mesh is; `stokes.mesh.grade` says it in three words. This says
what to change: one entry per problem, with the reason and the command that acts on it. An empty
list means the mesh is fit to solve on.

Standard library only; it reads the result and the settings nodes and changes nothing.
"""

from __future__ import annotations

from typing import Any

from stokes.mesh.grade import POOR, grades


def what_next(result: Any, settings: Any) -> list[dict[str, Any]]:  # Any: Node
    """The steps, most important first: ``[{problem, why, do?}]``."""
    if str(result.params.get("state") or "") != "done":
        return []
    quality = dict(result.params.get("quality") or {})
    set_now = dict(settings.params) if settings is not None else {}
    steps: list[dict[str, Any]] = []

    def change(**values: Any) -> dict[str, Any]:
        return {"command": "mesh.configure", "params": {"values": values}}

    share = result.meta.get("volume_share")
    if isinstance(share, int | float):
        steps.append(
            {
                "problem": f"the mesh fills {share:.0f} % of the part",
                "why": "a passage narrower than a cell was closed and what lies behind it left "
                "out; the rest would be solved as if it were the whole",
                "do": change(gap_cells=5, keep_thin_passages=True),
            }
        )
    if quality.get("negative_volume_cells"):
        steps.append(
            {
                "problem": f"{quality['negative_volume_cells']} cells are inside out",
                "why": "no solver can run on them",
                "do": change(improve_mesh=True),
            }
        )
    poor = [m for m in grades(quality).get("metrics", []) if m.get("grade") == POOR]
    if poor and not quality.get("negative_volume_cells"):
        worst = ", ".join(f"{m['label'].lower()} {m['value']:.3g}" for m in poor if m.get("value"))
        improved = set_now.get("improve_mesh") is True
        place = next((p["do"] for p in result.meta.get("problems") or [] if p.get("do")), None)
        steps.append(
            {
                "problem": f"quality is poor: {worst}",
                "why": "the solver may be unstable or inaccurate at those cells",
                # First all of it, then the one place that is left, then finer cells
                "do": (place or change(curvature_angle=15.0, gap_cells=5))
                if improved
                else change(improve_mesh=True),
            }
        )
    for name in ("unassigned",):
        if name in (result.meta.get("patch_types") or {}) and not set_now.get("accept_unassigned"):
            steps.append(
                {
                    "problem": "some faces belong to no boundary",
                    "why": "they are solved as walls",
                    "do": {"command": "boundary.uncovered", "params": {}},
                }
            )
    return steps

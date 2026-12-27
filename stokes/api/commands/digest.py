"""project.digest: the whole case in one compact reply, for an assistant (ADR-0056).

**Why**: an agent starting on a project, or recovering after a failed call, read the state with
eight to ten calls (project.info, geometry.list, tag.list, boundary.list, region.list,
material.list, mesh.status, solve.check, run.status, setup.check, boundary.uncovered) - each a full
model call on a local GPU. This runs the same read-only commands and returns their replies,
trimmed: long lists keep their first items and say how many there were, long text is cut. A part
that fails reports its error code in place, so one broken area does not hide the rest.

Read-only and not journaled; it adds nothing the listed commands do not already say.
"""

from __future__ import annotations

from typing import Any

from stokes.api.registry import CommandContext, ParamDef, command
from stokes.errors import StokesError

#: The read-only commands the digest is made of, by the key each reply goes under.
SECTIONS = (
    ("project", "project.info"),
    ("parts", "geometry.list"),
    ("regions", "region.list"),
    ("materials", "material.list"),
    ("boundaries", "boundary.list"),
    ("uncovered", "boundary.uncovered"),
    ("checks", "setup.check"),
    ("mesh", "mesh.status"),
    # Before the run: whether the case can run, and the comparison that marks a finished run out
    # of date, so `run.stale` is true here when the set-up moved since (false before any check).
    ("solve", "solve.check"),
    ("run", "run.status"),
)
MAX_ITEMS = 25
MAX_TEXT = 240
MAX_DEPTH = 6


def compact(value: Any, items: int = MAX_ITEMS, depth: int = 0) -> Any:  # Any: JSON in and out
    """``value`` with lists cut to ``items`` (and a note of the rest), long text cut, deep
    nesting summarised, and per-face id lists (``faces``) replaced by their counts."""
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "..."
    if isinstance(value, dict):
        if depth >= MAX_DEPTH:
            return {"keys": sorted(value)[:items]}
        out: dict[str, Any] = {}  # Any: JSON
        for key, item in value.items():
            if key in ("faces", "ids", "triangles") and isinstance(item, list) and len(item) > 8:
                out[f"{key}_count"] = len(item)
                continue
            out[key] = compact(item, items, depth + 1)
        return out
    if isinstance(value, list):
        head = [compact(v, items, depth + 1) for v in value[:items]]
        if len(value) > items:
            head.append({"more": len(value) - items})
        return head
    return value


@command(
    "project.digest",
    primary=True,  # a step a case is built from
    params=(
        ParamDef(
            "items",
            "integer",
            required=False,
            default=MAX_ITEMS,
            description="At most this many items in each list (1 to 200).",
        ),
    ),
    mutates=False,
)
def project_digest(ctx: CommandContext, items: int = MAX_ITEMS) -> dict[str, Any]:  # Any: JSON
    """Project, parts, regions, materials, boundaries, uncovered faces, set-up checks, mesh, whether
    it can run, and run state in one reply (each the trimmed reply of the command it names in
    `sources`)."""
    limit = max(1, min(int(items), 200))
    out: dict[str, Any] = {"sources": dict(SECTIONS)}  # Any: JSON
    for key, name in SECTIONS:
        try:
            out[key] = compact(ctx.session.execute(name), limit)
        except StokesError as exc:
            out[key] = {"error": {"code": exc.code, "message": str(exc)[:MAX_TEXT]}}
    return out

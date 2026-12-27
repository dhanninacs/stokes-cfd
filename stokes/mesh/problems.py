"""What the mesher's own tool says of a finished mesh, as records of the result (ADR-0070).

`stokesmesh advise` reads the mesh whichever mesher made it: what is wrong with it and **where**,
and how many layers each wall really has. Only a host that says it can (`mesh_advice` in its record)
is asked. Standard library only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from stokes.mesh.controls import CHECK_STEP, TOOL, number_text

ADVICE_STEP = "adviseMesh"
LEAK_STEP = "findLeak"
#: Fewer cells than this in trouble is one place, worth mending by itself.
ONE_PLACE = 200
#: A first layer this much higher or lower than asked is worth a warning: y+ goes with it.
FIRST_OFF = 0.25


def with_advice(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The steps with the tool asked about the finished mesh, right after its check, and about ways
    out of a surface before it is wrapped."""
    out: list[dict[str, Any]] = []
    for step in steps:
        argv = step["argv"]
        if argv[:2] == [TOOL, "surface-wrap"]:
            size, inside = argv[argv.index("--size") + 1], argv[argv.index("--inside") + 1]
            out.append(
                {
                    "name": LEAK_STEP,
                    "argv": [TOOL, "surface-leak", argv[2], "--size", size, "--inside", inside],
                    "timeout_s": 1800,
                    "parse": "surfaceLeak",
                }
            )
        out.append(step)
        if step["name"] in ("checkMesh", CHECK_STEP):
            out.append(
                {
                    "name": ADVICE_STEP,
                    "argv": [TOOL, "advise", ".", "--json"],
                    "timeout_s": 3600,
                    "parse": "meshAdvice",
                }
            )
    return out


def advice_of(status: Mapping[str, Any]) -> dict[str, Any]:
    """The tool's report of a finished job, or an empty dict."""
    found = (status.get("reports") or {}).get(ADVICE_STEP)
    return found if isinstance(found, dict) and "problems" in found else {}


def layers_asked(snap: Any) -> dict[str, dict[str, float]]:  # Any: MeshSnapshot
    """What each patch that is to have layers was asked for: their ``count``, and the ``first``
    one's height in metres where that is what the settings give."""
    counts = dict(getattr(snap, "layer_counts", None) or {})
    for body in getattr(snap, "apart", ()):
        counts.update(getattr(body, "layer_counts", None) or {})
    settings = dict(getattr(snap, "layer_settings", None) or {})
    by_height = settings.get("mode") in ("first_height", "first_and_total")
    first = float(settings.get("first_layer_height") or 0.0) if by_height else 0.0
    walls = (getattr(snap, "controls", None) or {}).get("wall_layers") or {}
    out: dict[str, dict[str, float]] = {}
    for name, count in sorted(counts.items()):
        if int(count) <= 0:
            continue
        height = float(walls.get(name, {}).get("first") or first)
        out[str(name)] = {"count": int(count), **({"first": height} if height > 0.0 else {})}
    return out


def first_layer_note(row: Mapping[str, Any]) -> str:
    """A sentence when a wall's first layer is not as high as it was to be, or ""."""
    wanted, found = float(row.get("first_asked") or 0.0), float(row.get("first") or 0.0)
    if wanted <= 0.0 or found <= 0.0 or abs(found / wanted - 1.0) <= FIRST_OFF:
        return ""
    return (
        f"walls: the first layer on {row['patch']} is {1000.0 * found:.3g} mm high, not the "
        f"{1000.0 * wanted:.3g} mm asked for; its y+ is {found / wanted:.2g} of the one wanted"
    )


def layer_table(advice: Mapping[str, Any], asked: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The walls that were to have layers, or have some, in the form of snappyHexMesh's table.

    ``asked`` is `layers_asked`'s answer. Lengths in metres.
    """
    table = []
    for row in advice.get("walls") or []:
        name, share = str(row["wall"]), 100.0 * float(row["covered"])
        wish = asked.get(name) or {}
        wanted = int(wish.get("count") or 0)
        if wanted <= 0 and share < 5.0:
            continue
        table.append(
            {
                "patch": name,
                "faces": int(row["faces"]),
                "layers_mean": row["layers"],
                "thickness_mean": row["total"],
                "coverage_percent": round(share, 2),
                "asked": wanted,
                "fewest": int(row["fewest"]),
                "most": int(row["most"]),
                "first": row["first"],
                "first_asked": wish.get("first"),
                "bare_at": row.get("bare_at"),
                "measured": True,
            }
        )
    return table


def mend(problem: Mapping[str, Any]) -> dict[str, Any]:
    """The call that makes the cells round a problem anew."""
    return {
        "command": "mesh.edit_add",
        "params": {"kind": "mend", "centre": [f"{number_text(x)} [m]" for x in problem["at"]]},
    }


def with_calls(problems: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The problems, each that sits in one place with the call that mends it."""
    return [
        {**p, "do": mend(p)} if p["fails_check"] and p["count"] <= ONE_PLACE else dict(p)
        for p in problems
    ]


def leak_note(status: Mapping[str, Any], gap: float) -> str:
    """A sentence on the widest way out of the surface that was wrapped, or "" when it was closed.

    ``gap`` is the widest opening the wrap was to cover, in metres.
    """
    found = (status.get("reports") or {}).get(LEAK_STEP)
    if not isinstance(found, dict) or found.get("open") is not True or "width" not in found:
        return ""
    width = float(found["width"])
    place = ", ".join(f"{1000.0 * float(x):.4g}" for x in found["at"])
    where = f"the surface has an opening {1000.0 * width:.3g} mm wide at ({place}) mm"
    if width > gap:
        return f"{where}, wider than the {1000.0 * gap:.3g} mm that wrapping covers: raise wrap_gap"
    return f"{where}; wrapping covered it"

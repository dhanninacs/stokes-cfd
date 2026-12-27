"""``setup.readiness``: what this computer can do, and what to install for the rest.

**Why**: an agent that starts ``stokes-mcp`` on a new computer learnt what was missing one failed
command at a time (no OpenFOAM, no CAD kernel, no mesher program). This answers it in one call,
before any project exists, and the MCP server puts its summary in its first reply (the
``initialize`` instructions, :func:`stokes.mcp.server.build_server`).

Installing is the user's: an engine is set up by ``host.foamwin_install`` and ``compute.*``, which
no agent may run, so the answer says what to ask the user for, and the exact command where
one exists.

Import rule: the standard library, the registry and ``stokes.mesh.catalogue`` (standard library
only) at module level; the probe goes through ``host.probe``.
"""

from __future__ import annotations

import importlib.util
import sys
from typing import Any

from stokes.api.registry import CommandContext, command

#: How to get each missing piece, per platform (``sys.platform`` prefix), or for every platform.
INSTALL: dict[str, dict[str, str]] = {
    "openfoam": {
        "win32": "Ask the user to get FoamWin in Stokes: Settings > Compute > Download "
        "FoamWin. Installing an engine is the user's job, not an assistant's.",
        "linux": "Install OpenFOAM 14 from https://openfoam.org/download/ ; if Stokes does not "
        "find it, set STOKES_OPENFOAM_BASHRC to its etc/bashrc.",
        "darwin": "OpenFOAM has no macOS build that Stokes drives: run Stokes on a Linux or "
        "Windows computer, or have the user add one as a remote host (Settings > Compute).",
    },
    "cad": {"any": 'pip install "stokes-cfd[cad]"'},
    "extract": {"any": 'pip install "stokes-cfd[extract]"'},
    "implicit_mesher": {
        "any": "Build native/implicit-mesh as its README says (Rust), or set "
        "STOKES_IMPLICIT_MESHER to the built program.",
    },
}


def _how(item: str) -> str:
    ways = INSTALL[item]
    if "any" in ways:
        return ways["any"]
    for prefix, way in ways.items():
        if sys.platform.startswith(prefix):
            return way
    return ways["linux"]


def _installed(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _implicit_mesher() -> bool:
    from stokes.implicit.errors import MesherMissing
    from stokes.implicit.runner import find_mesher

    try:
        find_mesher()
    except MesherMissing:
        return False
    return True


def _programs(record: dict[str, Any]) -> set[str]:  # Any: the probe's JSON record
    """The programs the host can launch: its default install's utilities and the tools found."""
    found = {name for name, path in (record.get("tools") or {}).items() if path}
    default = record.get("default_install_id")
    for install in record.get("installs") or []:
        if install.get("id") == default or default is None:
            found |= set(install.get("utilities") or {})
    return found


@command(
    "setup.readiness",
    params=(),
    requires_project=False,
    mutates=False,
    primary=True,  # the first call on a new computer
)
def setup_readiness(ctx: CommandContext) -> dict[str, Any]:  # Any: JSON
    """What this computer can do (solve with OpenFOAM, which meshers, a GPU, CAD import, results
    extraction, sketch and shape geometry) and, for what it cannot, how to get it: ``{ready,
    computer, openfoam, meshers, geometry, results, install, projects_folder, next}``.
    ``ready`` is true when a case can be built, meshed and solved here. Nothing is installed or
    changed; the first call probes the computer (a few seconds), later ones reuse the answer."""
    from stokes.mesh.catalogue import MESHERS, mesher_needs

    probe = ctx.session.execute("host.probe")
    record: dict[str, Any] = probe.get("record") or {}  # Any: the probe's JSON record
    openfoam = bool(probe.get("available")) and bool(record.get("default_install"))
    programs = _programs(record) if openfoam else set()
    meshers = {m.id: openfoam and all(p in programs for p in mesher_needs(m.id)) for m in MESHERS}
    cad, extract, implicit = _installed("OCP"), _installed("vtkmodules"), _implicit_mesher()
    install: list[dict[str, str]] = []
    if not openfoam:
        reason = str(probe.get("why") or record.get("why") or "no OpenFOAM install was found")
        install.append({"item": "openfoam", "for": "meshing and solving", "why": reason})
    if not cad:
        install.append({"item": "cad", "for": "STEP import and box, cylinder and pipe shapes"})
    if not extract:
        install.append({"item": "extract", "for": "reading results (fields, plots, reports)"})
    if not implicit:
        install.append({"item": "implicit_mesher", "for": "sketches and implicit shapes"})
    for entry in install:
        entry["how"] = _how(entry["item"])
    defaults = ctx.session.execute("project.defaults", name="case")
    ready = openfoam and (cad or implicit)
    return {
        "ready": ready,
        "computer": {
            "system": record.get("system") or sys.platform,
            "cores": record.get("cpu_count"),
            "memory_gb": round(int(record.get("memory_bytes") or 0) / 2**30, 1) or None,
            "gpus": record.get("gpus") or [],
        },
        "openfoam": {"found": openfoam, "install": record.get("default_install") or None},
        "meshers": sorted(m for m, ok in meshers.items() if ok),
        "meshers_missing": sorted(m for m, ok in meshers.items() if not ok),
        "geometry": {"cad": cad, "implicit": implicit},
        "results": {"extract": extract},
        "install": install,
        "projects_folder": defaults.get("folder"),
        "next": "project.new(name) to start a case"
        if ready
        else "ask the user to install what `install` lists; until then a case can be set up "
        "but not meshed or solved",
    }


def summary(answer: dict[str, Any]) -> str:  # Any: setup.readiness's JSON
    """A few lines of ``setup.readiness`` for the MCP server's first reply."""
    computer = answer["computer"]
    gpus = computer.get("gpus") or []
    lines = [
        f"This computer: {computer.get('system')}, {computer.get('cores')} cores, "
        f"{computer.get('memory_gb')} GB, {len(gpus)} GPU(s). "
        f"OpenFOAM {'found' if answer['openfoam']['found'] else 'NOT found'}; meshers: "
        f"{', '.join(answer['meshers']) or 'none'}. "
        f"CAD import {'yes' if answer['geometry']['cad'] else 'no'}, results extraction "
        f"{'yes' if answer['results']['extract'] else 'no'}. "
        f"New projects go to {answer['projects_folder']}."
    ]
    for entry in answer["install"]:
        lines.append(f"Missing {entry['item']} (for {entry['for']}): {entry['how']}")
    lines.append(
        "Ready to mesh and solve." if answer["ready"] else "Not ready to mesh and solve yet."
    )
    return "\n".join(lines)

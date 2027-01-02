"""Which solvers this host has, and their versions where one can be read (ADR-0062).

`agent.info` reports this so a client (or an assistant setting a host up) can tell "the agent is
there but the GPU programs are not" from "nothing answers", without starting a job to find out.

**Nothing is executed and nothing is imported from a solver.** OpenFOAM's version is the one the
install's own environment names (`engine_env`), and a program is looked for on that captured
`PATH`. The GPU programs print no version and carry none in their file, so a version is read from
a **sidecar**: `<program>.version` beside the executable, one line, written by whoever built it
(for example `git rev-parse HEAD`). No sidecar is the ordinary case and reads as ``None``.

Import rule: the standard library and `stokes_agent.engine_env`. No OpenFOAM libraries.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from stokes_agent.engine_env import EngineEnvError, engine_id, get_env, resolve_utility, supports

#: The programs whose presence decides which GPU and coupled engines a host can run. Each GPU
#: program is an engine's (ADR-0054, ADR-0061, ADR-0062 M4 and M4b) and is on the agent's
#: allow-list (`engine_env.UTILITIES`, `jobs.ALLOWED_UTILITIES`). **Every name here is in
#: `UTILITIES`**, which a test pins, so this list and the probe's cannot name different
#: programs.
PROGRAMS: tuple[str, ...] = (
    "gpuSimpleFoam",
    "gpuPimpleFoam",
    "gpuFluidFoam",
    "gpuVoFFoam",
    "gpuSpeciesFoam",
    "gpuAdjointFoam",
    "coupledSimpleFoam",
    "coupledSimpleFoamAmgX",
)
#: What a sidecar is called: `<program>.version` in the executable's folder.
VERSION_SUFFIX = ".version"
#: The most of a sidecar that is read. A commit id is 40 characters; a tag a few more.
MAX_VERSION_BYTES = 256
#: What a version line may be: a commit id, a tag, `git describe` output. The file is on the
#: agent's own disk but is still input, and its text goes to a client and into a log.
_VERSION_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._+/:-]{0,119}\Z")


def read_version(executable: str | Path) -> str | None:
    """The version in a program's sidecar, or None when there is none or it is not one line of
    plain text."""
    path = Path(executable)
    sidecar = path.with_name(path.stem + VERSION_SUFFIX)
    try:
        if not sidecar.is_file():
            return None
        with sidecar.open("rb") as handle:
            raw = handle.read(MAX_VERSION_BYTES)
    except OSError:
        return None
    lines = raw.decode("utf-8", errors="replace").splitlines()
    text = lines[0].strip() if lines else ""
    return text if _VERSION_RE.match(text) else None


def _absent() -> dict[str, dict[str, str | None]]:
    return {name: {"path": None, "version": None} for name in PROGRAMS}


def solver_versions() -> dict[str, Any]:
    """`{"openfoam": {...} | None, "why": str, "programs": {name: {"path", "version"}}}`.

    **A host with no usable OpenFOAM answers, it does not raise**: ``openfoam`` is None, ``why``
    says so in the install probe's own words, and every program is absent. Slow the first time (it
    sources the install's bashrc), so the server calls it off the event loop.
    """
    try:
        env = get_env(None)
    except (EngineEnvError, OSError) as exc:
        return {"openfoam": None, "why": str(exc), "programs": _absent()}
    programs = _absent()
    for name in PROGRAMS:
        found = resolve_utility(env, name)
        if found is not None:
            programs[name] = {"path": found, "version": read_version(found)}
    return {
        "openfoam": {
            "install": engine_id(env.bashrc),
            "project": env.project,
            "version": env.version,
            "flavour": env.flavour,
            "supported": supports(env.flavour, env.version),
        },
        "why": "",
        "programs": programs,
    }

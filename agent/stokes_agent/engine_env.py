"""Capture an OpenFOAM install's environment once, and report what a host has (ADR-0024, T-140).

## Why the environment is captured rather than sourced per call

An OpenFOAM utility only runs after the install's ``etc/bashrc`` was sourced. Sourcing it for
every call would mean a shell string per call, and `docs/engineering/security.md` forbids that:
argv lists only, no ``shell=True``, a minimal explicit environment. So the bashrc is sourced
**once**, the resulting environment is kept as a dict, and every utility afterwards is launched as
an argv list with that dict as ``env``.

## What is filtered, and why it matters

``bashrc`` exports a great deal, including things the utilities do not need and the agent must not
keep. Only keys in `ENV_KEYS` and keys starting with a prefix in `ENV_PREFIXES` survive, so the
environment crossing into a subprocess is the one OpenFOAM needs and nothing more.

**Measured on the mesh host:** the filtered set is enough for `blockMesh -help` and
`foamRun -help` to run, both exit 0. Sourcing **only** `etc/bashrc`, without the env script's MPI
prefixes, makes `blockMesh -help` fail with exit 127 (``libmpi.so.40`` not found) — so on this
install the capture has to come from a file that exports the MPI paths, which is what
``STOKES_OPENFOAM_BASHRC`` names.

## The argv, and why the path travels as an argument

    bash --noprofile --norc -c 'source "$1" >/dev/null 2>&1; env -0' stokes-env <bashrc>

The script is a **constant**; the bashrc path arrives as ``$1``, so a path containing a space, a
quote or a semicolon cannot change what runs. ``env -0`` gives NUL-separated entries, the only
delimiter that survives a value containing a newline.

Standard library only, and nothing is written to disk: the agent writes only under
``~/.stokes/jobs/<id>``.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from stokes.errors import StokesError
from stokes.log import fields, get_logger

from .bundled import BUNDLED, bundled_tool
from .probe import install_inventory, openfoam_candidates, probe_host

log = get_logger(__name__)

# The utilities the mesh slice drives, in the order the brief lists them. A name that does not exist
# on
# the host is reported as null rather than omitted, so a caller can tell "absent" from "not asked
# about".
UTILITIES: tuple[str, ...] = (
    "blockMesh",
    "checkMesh",
    "snappyHexMesh",
    "surfaceFeatures",
    "surfaceFeatureExtract",
    "foamRun",
    # ADR-0038: Foundation 14's adjoint, for the wall sensitivity of the pressure loss.
    "adjointShapeOptimisationFoam",
    # ADR-0041: the open-source adjoint (of14-adjoint), for the flow split; beside the solvers or,
    # failing that, bundled with Stokes (`bundled.py`), so the probe reports it or null.
    "adjointFoam",
    "foamPostProcess",
    "foamToVTK",
    "decomposePar",
    "reconstructPar",
    "topoSet",
    # ADR-0042: a multi-region conjugate case is split by cell zone and solved region by region.
    "splitMeshRegions",
    # Numbers a finished mesh's cells for the solver (`stokes.mesh.numbering`).
    "renumberMesh",
    "foamMultiRun",
    # ADR-0057 addendum: a rotor's edge cut and coupled again, for a sliding mesh.
    "createBaffles",
    "splitBaffles",
    "createNonConformalCouples",
    "cartesianMesh",
    "cartesian2DMesh",
    "tetMesh",
    "pMesh",
    "generateBoundaryLayers",
    "polyDualMesh",
    # The polyhedral type's symmetry planes (`stokes.mesh.drivers.cfmesh`): flatten, set back.
    "improveSymmetryPlanes",
    "foamDictionary",
    # ADR-0070: StokesMesh, the open-source fork of cfMesh, and its tool for finished meshes.
    "surfaceFeatureEdges",
    "stokesmesh",
    "meshToFPMA",  # a finished mesh as AVL FIRE's file, for an export
    "gmsh",
    "gmshToFoam",
    # ADR-0044: built into the user's OpenFOAM tree (`FOAM_USER_APPBIN`, on the captured PATH).
    "coupledSimpleFoam",
    # ADR-0049: its AmgX (GPU) build, under its own name; FoamWin's is `bin/amgx` (native_env).
    "coupledSimpleFoamAmgX",
    # ADR-0054: gpuSimpleFoam, the incompressible SIMPLE iteration on the GPU; FoamWin's is
    # `bin/amgx` (native_env), a Linux build is in the user's OpenFOAM tree.
    "gpuSimpleFoam",
    # ADR-0061: gpuPimpleFoam, its transient (PISO) build, found the same way.
    "gpuPimpleFoam",
    # ADR-0062: the same repository's buoyant and two-phase builds (`foamRun -solver fluid` and
    # `-solver incompressibleVoF` on the GPU), the `gpu.fluid` and `gpu.vof` engines'. Listed so a
    # host's probe says whether it has them and the engine list can mark them unavailable.
    "gpuFluidFoam",
    "gpuVoFFoam",
    # ADR-0062 M4b: its species and adjoint builds (`foamRun -solver multicomponentFluid` for
    # inert species, and `adjointShapeOptimisationFoam`, on the GPU). Experimental there.
    "gpuSpeciesFoam",
    "gpuAdjointFoam",
    # ADR-0052: the species engine's first step turns the staged CHEMKIN mechanism into
    # `constant/reactions` and `constant/thermo`.
    "chemkinToFoam",
    # ADR-0022 addendum 2026-12-15: what a solve starts from.
    "potentialFoam",
    "mapFieldsPar",
    # ADR-0059: the fill of a free-surface case.
    "setFields",
)

# The ordinary environment a process needs, and nothing else.
ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "LD_LIBRARY_PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "LANG",
    "LC_ALL",
    "TMPDIR",
)

# The prefixes OpenFOAM and MPI use. **`PMIX_` and `PRTE_` are in the list because this install
# needs
# them**: the brief's version carried only `MPI_`/`OPAL_`/`OMPI_`, and the env script exports
# `PMIX_PREFIX`/`PRTE_PREFIX`/`PRTE_PKGDATADIR` as well.
ENV_PREFIXES: tuple[str, ...] = ("WM_", "FOAM_", "MPI_", "OPAL_", "OMPI_", "PMIX_", "PRTE_")

# A captured environment is a few tens of kilobytes; a megabyte means something went wrong.
MAX_CAPTURE_BYTES = 1024 * 1024

# The licence-free shell script. A constant: no data is ever interpolated into it.
_SOURCE_SCRIPT = 'source "$1" >/dev/null 2>&1; env -0'

_cache: dict[str, EngineEnv] = {}
_cache_lock = threading.Lock()


class EngineEnvError(StokesError):
    """A bashrc could not be sourced, or the host has no usable engine."""

    code = "agent.engine_env"


class UnknownEngine(EngineEnvError):
    """The client named an engine this agent's own probe did not find.

    `agent.bad_params`, because the request is wrong, not the host.
    """

    code = "agent.bad_params"


#: An engine id on the wire. It names an install the agent itself found; it is never a path.
ENGINE_ID_RE = re.compile(r"^e_[0-9a-f]{12}$")


def engine_id(bashrc: str | Path) -> str:
    """The wire id of an install: a short digest of its bashrc path.

    **A client sends this, never the path.** The id carries no information a client could aim at a
    file: the agent maps it back through its own probe (`resolve_engine`), so naming a path that
    the agent did not find gets nothing. Deterministic, so an id survives an agent restart.
    """
    return "e_" + hashlib.sha256(str(bashrc).encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class EngineEnv:
    """One install's captured environment."""

    bashrc: str
    """The absolute path that was sourced."""
    env: dict[str, str]
    """The filtered environment: `ENV_KEYS` plus every key starting with an `ENV_PREFIXES` entry."""
    project: str
    """``$WM_PROJECT``, e.g. ``OpenFOAM``."""
    version: str
    """``$WM_PROJECT_VERSION``, e.g. ``14``."""
    flavour: str
    """``org`` (Foundation), ``com`` (ESI) or ``unknown``."""
    seconds: float
    """Wall time the capture took."""
    native_tools: dict[str, str] = field(default_factory=dict)
    mpi_executable: str | None = None
    mpi_count_flag: str = "-np"


#: How each discovered bashrc was found, keyed by its path. **Populated as a side effect of the
#: scan**, because the source of a match is knowledge the scan has and nothing else does - a caller
#: could only re-derive it by repeating the search and guessing.
FOUND_BY: dict[Path, str] = {}


def bashrc_candidates() -> list[Path]:
    """Files that could be an OpenFOAM bashrc, in the order they should be tried.

    `STOKES_OPENFOAM_BASHRC` first when it names a regular file — it is how the dispatcher points
    the agent at an install whose environment script is not called ``bashrc`` (on the mesh host it
    is ``openfoam14-env.sh``, which exports the MPI prefixes before sourcing ``etc/bashrc``). Then
    ``<candidate>/etc/bashrc`` for every directory `openfoam_candidates` finds.
    """
    if platform.system() == "Windows":
        from .native_env import candidates

        found_native = candidates()
        configured = os.environ.get("STOKES_FOAMWIN_ENV")
        for path in found_native:
            FOUND_BY[path] = (
                "STOKES_FOAMWIN_ENV"
                if configured and path == Path(configured).resolve()
                else "standard-prefix"
            )
        return found_native
    found: list[Path] = []
    named = os.environ.get("STOKES_OPENFOAM_BASHRC")
    if named:
        path = Path(named)
        # **Absolute and a regular file only.** A relative path would resolve against whatever the
        # agent's cwd happens to be, and a directory would be sourced as the empty string.
        if path.is_absolute() and path.is_file():
            found.append(path)
            FOUND_BY[path] = "STOKES_OPENFOAM_BASHRC"
    for candidate in openfoam_candidates():
        path = Path(candidate) / "etc" / "bashrc"
        if path.is_file() and path not in found:
            found.append(path)
            FOUND_BY[path] = _scan_source(candidate)
    return found


def _scan_source(candidate: str) -> str:
    """Which scan found ``candidate``: `home-scan` or `standard-prefix`.

    **Two values rather than one**, because they mean different things to a user reading the list
    (claude-win2's 1330 answer): a system prefix was put there by an administrator, a home folder by
    the user - and the one under `~` is the one they may not remember installing. `HOME_GLOBS` in
    `probe.py` names the patterns that search the home folder, so the answer comes from the pattern
    rather than from a second guess about what a path looks like.
    """
    from .probe import HOME_GLOBS

    home = Path.home().as_posix()
    normalised = Path(candidate).as_posix()
    for pattern in HOME_GLOBS:
        # The pattern that produced this directory, compared as the expanded prefix it matched.
        prefix = Path(pattern).expanduser().as_posix().rstrip("*")
        if normalised.startswith(prefix) or normalised.startswith(home + "/opt/openfoam"):
            return "home-scan"
    return "standard-prefix"


def found_by(bashrc: str) -> str:
    """How an install was discovered, for the Settings list to show (the Settings spec §2).

    **A user adding a custom path needs to see whether it took.** `STOKES_OPENFOAM_BASHRC` is the
    override the launcher sets; `standard-prefix` is one of the globs under `/opt`, the home folder
    and the platform's own locations; `user-added` is a path the user typed in Settings, which this
    does not know about - the store marks that one itself.
    """
    return FOUND_BY.get(Path(bashrc), "standard-prefix")


def flavour_of(version: str) -> str:
    """``org``, ``com`` or ``unknown`` from a ``WM_PROJECT_VERSION``.

    Foundation versions are all digits or ``dev``; ESI's carry a leading ``v`` (``v2512``).
    Anything else is ``unknown`` rather than a guess, because the flavour decides whether the
    install is offered at all.
    """
    text = version.strip()
    if not text:
        return "unknown"
    if text.startswith("v") and text[1:].isdigit():
        return "com"
    if text.isdigit() or text == "dev":
        return "org"
    return "unknown"


def supports(flavour: str, version: str) -> bool:
    """Whether Stokes can drive this install. Only OpenFOAM Foundation 14 (ADR-0024)."""
    return flavour == "org" and version == "14"


def _sourcing_environment() -> dict[str, str]:
    """The sourcing shell's environment: PATH, HOME, and the account's name.

    **USER and LOGNAME matter.** OpenFOAM's bashrc puts the user's own builds at
    ``$HOME/OpenFOAM/$USER-14`` (``WM_PROJECT_USER_DIR``). With no ``USER`` that directory became
    ``~/OpenFOAM/-14``, so programs built there (the cfMesh meshers, on the WSL host) were not on
    the captured PATH and a mesh job was refused with "cartesianMesh is not on the engine's PATH"
    (measured 2026-11-18). The name is the account's own, never an OpenFOAM variable, so the
    capture still reports what the bashrc set.
    """
    import getpass

    try:
        name = os.environ.get("USER") or os.environ.get("LOGNAME") or getpass.getuser()
    except (KeyError, OSError):  # no passwd entry for the uid (a bare container)
        name = ""
    # **The caller's PATH and MPI runtime are kept** (measured on the Linux host, 2026-11-21):
    # OpenFOAM's bashrc assumes a shell that already has the MPI runtime on its library path, and
    # sourcing it from a bare one left `blockMesh -help` failing on `libmpi.so.40` (exit 127). So
    # the caller's PATH, LD_LIBRARY_PATH and the OpenMPI relocation prefixes a user-space build
    # needs pass through, and nothing else: no BASH_ENV, no WM_*/FOAM_* of another install.
    environment = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin", "HOME": str(Path.home())}
    if name:
        environment["USER"] = environment["LOGNAME"] = name
    for key in _INHERITED_RUNTIME:
        value = os.environ.get(key)
        if value:
            environment[key] = value
    return environment


#: What the sourcing shell inherits besides PATH, HOME and the account name
#: (`_sourcing_environment`).
_INHERITED_RUNTIME = (
    "LD_LIBRARY_PATH",
    "OPAL_PREFIX",
    "PMIX_PREFIX",
    "PRTE_PREFIX",
    "PRTE_PKGDATADIR",
)


def capture_env(bashrc: Path, timeout: float = 30.0) -> EngineEnv:
    """Source ``bashrc`` once and return the filtered environment it produced.

    Raises `EngineEnvError` when the path is not an absolute regular file, when the capture times
    out or exits non-zero, when ``WM_PROJECT_DIR`` is absent afterwards, or when the output is
    implausibly large.
    """
    if platform.system() == "Windows":
        from .native_env import capture

        return capture(bashrc, timeout)
    if not bashrc.is_absolute():
        raise EngineEnvError(
            f"the bashrc must be an absolute path; got {bashrc}",
            details={"bashrc": str(bashrc)},
        )
    if bashrc.is_dir():
        raise EngineEnvError(
            f"{bashrc} is a directory, not a file to source",
            details={"bashrc": str(bashrc)},
        )
    if not bashrc.is_file():
        raise EngineEnvError(f"{bashrc} is not a file", details={"bashrc": str(bashrc)})
    # A named bashrc may be called anything (the mesh host's is `openfoam14-env.sh`); the NAME rule
    # from
    # the brief applies to the globbed `etc/bashrc` entries, which `bashrc_candidates` already
    # enforces.
    argv = ["bash", "--noprofile", "--norc", "-c", _SOURCE_SCRIPT, "stokes-env", str(bashrc)]
    # A minimal environment for the sourcing shell itself: PATH to find bash, HOME for the profile
    # lookups a bashrc may do. No inherited OpenFOAM variables, so `env -0` reports what the bashrc
    # set.
    started = time.monotonic()
    try:
        completed = subprocess.run(  # noqa: S603 - argv list, no shell, no data in the script
            argv,
            capture_output=True,
            timeout=timeout,
            check=False,
            env=_sourcing_environment(),
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise EngineEnvError(
            f"sourcing {bashrc} timed out after {timeout:g}s",
            details={"bashrc": str(bashrc), "timeout": timeout, "stderr": _tail(exc.stderr)},
        ) from exc
    except OSError as exc:
        raise EngineEnvError(
            f"could not run bash to source {bashrc}: {exc}",
            details={"bashrc": str(bashrc), "error": str(exc)},
        ) from exc
    seconds = time.monotonic() - started
    if completed.returncode != 0:
        raise EngineEnvError(
            f"sourcing {bashrc} exited {completed.returncode}",
            details={
                "bashrc": str(bashrc),
                "returncode": completed.returncode,
                "stderr": _tail(completed.stderr),
            },
        )
    if len(completed.stdout) > MAX_CAPTURE_BYTES:
        raise EngineEnvError(
            f"sourcing {bashrc} produced {len(completed.stdout)} bytes, over the "
            f"{MAX_CAPTURE_BYTES}-byte limit",
            details={"bashrc": str(bashrc), "bytes": len(completed.stdout)},
        )
    env = _parse(completed.stdout)
    # **`WM_PROJECT_DIR` is the test that the source worked**, not the exit code: `bashrc` can exit
    # 0
    # having found nothing, and every later call would then fail one at a time instead of here.
    if "WM_PROJECT_DIR" not in env:
        raise EngineEnvError(
            f"sourcing {bashrc} left no WM_PROJECT_DIR: the file is not an OpenFOAM bashrc",
            details={"bashrc": str(bashrc), "stderr": _tail(completed.stderr), "keys": len(env)},
        )
    project = env.get("WM_PROJECT", "")
    version = env.get("WM_PROJECT_VERSION", "")
    return EngineEnv(
        bashrc=str(bashrc),
        env=env,
        project=project,
        version=version,
        flavour=flavour_of(version),
        seconds=seconds,
    )


def _tail(raw: bytes | None, limit: int = 2048) -> str:
    """The last ``limit`` bytes of a captured stream, decoded for a human to read."""
    if not raw:
        return ""
    return raw[-limit:].decode("utf-8", errors="replace")


def _parse(stdout: bytes) -> dict[str, str]:
    """The filtered environment from ``env -0`` output.

    Split on NUL rather than on newlines: a value containing a newline is legal in an environment
    and would otherwise become two entries, the second of which is not a key at all.
    """
    env: dict[str, str] = {}
    for chunk in stdout.split(b"\0"):
        if not chunk:
            continue
        key_raw, sep, value_raw = chunk.partition(b"=")
        if not sep:
            continue
        key = key_raw.decode("utf-8", errors="replace")
        if key in ENV_KEYS or key.startswith(ENV_PREFIXES):
            env[key] = value_raw.decode("utf-8", errors="replace")
    return env


def utilities(env: EngineEnv) -> dict[str, str | None]:
    """Every name in `UTILITIES` mapped to its absolute path on this install, or None.

    ``shutil.which`` against the **captured** PATH, not this process's: the whole point of the
    capture is that the utilities are only reachable through it.

    A program Stokes bundles (`bundled.BUNDLED`, the open-source adjoint) is looked for beside the
    install's solvers first and in the bundled folder second (ADR-0041).
    """
    if env.native_tools:
        found = {name: env.native_tools.get(name) for name in UTILITIES}
    else:
        path = env.env.get("PATH", "")
        found = {name: shutil.which(name, path=path) for name in UTILITIES}
    for name in BUNDLED:
        if name in found and found[name] is None:
            found[name] = bundled_tool(name)
    return found


#: How long `stokesmesh --help` may take. It prints a page and ends.
HELP_TIMEOUT_S = 10.0
#: A line of that page that names a command (`  check       [--cores n] ...`).
_COMMAND_LINE = re.compile(rb"^ {2}([a-z][a-z-]{1,30})\s", re.MULTILINE)


#: An option it names, for what an older release of the same command cannot do yet.
_OPTION = re.compile(rb"--[a-z][a-z-]{1,30}")


@lru_cache(maxsize=16)
def _commands_of(
    program: str, _written: int, variables: tuple[tuple[str, str], ...]
) -> frozenset[str]:
    """The commands and options the program's own help names. ``_written`` is the file's time, so
    that a program replaced while the agent runs is asked again."""
    try:
        asked = subprocess.run(  # noqa: S603 - the install's own program, fixed arguments
            [program, "--help"],
            capture_output=True,
            timeout=HELP_TIMEOUT_S,
            check=False,
            env=dict(variables),
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("could not ask stokesmesh what it does", extra=fields(error=str(exc)[:200]))
        return frozenset()
    named = {*_COMMAND_LINE.findall(asked.stdout), *_OPTION.findall(asked.stdout)}
    return frozenset(name.decode() for name in named)


def stokesmesh_commands(env: EngineEnv) -> frozenset[str]:
    """What this install's StokesMesh can do, in its own words; empty without one.

    **Asked of the program, not read off its version**: releases with fewer commands carry the
    same number.
    """
    program = resolve_utility(env, "stokesmesh")
    if program is None:
        return frozenset()
    try:
        written = Path(program).stat().st_mtime_ns
    except OSError:
        return frozenset()
    return _commands_of(program, written, tuple(sorted(env.env.items())))


def has_mesh_check(env: EngineEnv) -> bool:
    """Whether this install's StokesMesh checks a mesh (`stokesmesh check`). Without it a mesh is
    checked with OpenFOAM's `checkMesh`."""
    return "check" in stokesmesh_commands(env)


def has_mesh_advice(env: EngineEnv) -> bool:
    """Whether it says what is wrong with a mesh and where, with the layers each wall has."""
    return {"advise", "layers-seen", "surface-leak"} <= stokesmesh_commands(env)


def has_mesh_fill(env: EngineEnv) -> bool:
    """Whether it fills a volume from a surface mesh (`stokesmesh fill`, ADR-0072)."""
    return "fill" in stokesmesh_commands(env)


def has_mesh_fill_bodies(env: EngineEnv) -> bool:
    """Whether it fills several bodies with the same faces between them (`fill-bodies`)."""
    return "fill-bodies" in stokesmesh_commands(env)


def has_mesh_insert(env: EngineEnv) -> bool:
    """Whether it puts a body's own mesh into another one (`stokesmesh insert`)."""
    return "insert" in stokesmesh_commands(env)


def has_mesh_split(env: EngineEnv) -> bool:
    """Whether it divides every cell of a mesh at its corners (`stokesmesh multiply`)."""
    return "multiply" in stokesmesh_commands(env)


def has_mesh_fill_square(env: EngineEnv) -> bool:
    """Whether its cubes go right up to a square outer box (`fill --square`)."""
    return {"fill", "--square"} <= stokesmesh_commands(env)


def has_mesh_finer(env: EngineEnv) -> bool:
    """Whether its fill takes places with smaller cells (`fill --finer`)."""
    return {"fill", "--finer"} <= stokesmesh_commands(env)


def has_mesh_filler(env: EngineEnv) -> bool:
    """Whether it makes the tetrahedra itself where Gmsh cannot (`fill --filler`)."""
    return {"fill", "--filler"} <= stokesmesh_commands(env)


def resolve_utility(env: EngineEnv, name: str) -> str | None:
    """Native tools come only from the captured install, never the job's directory; a bundled
    program (ADR-0041) falls back to Stokes' own folder for it."""
    if env.native_tools:
        path = env.native_tools.get(name)
        found = path if path and Path(path).is_file() else None
    else:
        found = shutil.which(name, path=env.env.get("PATH", ""))
    if found is None and name in BUNDLED:
        return bundled_tool(name)
    return found


def coupled_has_petsc(env: EngineEnv) -> bool:
    """Whether this install's coupledSimpleFoam can run over MPI (its PETSc backend).

    On FoamWin only the build in `bin/msmpi` has PETSc (`native_env` resolves it when Microsoft
    MPI is present); the serial build in `bin` is Eigen only. A POSIX install is trusted as
    before: the solver's PETSc backend is how coupledSimpleFoam is built on Linux.
    """
    if not env.native_tools:
        return True
    path = env.native_tools.get("coupledSimpleFoam")
    if not path:
        return False
    tool = Path(path)
    return tool.parent.name.lower() == "msmpi" and tool.is_file()


def mpi_launcher(env: EngineEnv) -> str | None:
    """Only a captured native launcher or MPI on the captured POSIX PATH is eligible."""
    if env.native_tools:
        path = env.mpi_executable
        return path if path and Path(path).is_file() else None
    return shutil.which("mpiexec", path=env.env.get("PATH", ""))


def mpi_flags(env: EngineEnv) -> tuple[str, ...]:
    """Extra arguments the captured MPI launcher needs, from the install's own environment.

    **OpenMPI 5 / PRRTE counts physical cores, not `nproc`.** Measured on this four-thread host:
    `nproc` is 4 but `mpiexec -n 4` refuses with "not enough slots", while
    `mpiexec --oversubscribe -n 4` launches four ranks. The flag is safe when slots are
    sufficient, and the `OMPI_*` variables the install's env exports are what identifies OpenMPI
    without running `--version`; MS-MPI and MPICH get no extra argument.
    """
    if env.native_tools:
        return ()
    # The `OMPI_*` variables are one marker; OpenFOAM's own `WM_MPLIB`/`FOAM_MPI` are the other,
    # and they are present on a stock install whose bashrc sets no `OMPI_*` at all.
    mpi = (env.env.get("WM_MPLIB", "") + env.env.get("FOAM_MPI", "")).upper()
    if any(key.startswith("OMPI_") for key in env.env) or "OPENMPI" in mpi:
        return ("--oversubscribe",)
    return ()


#: The programs a normal install may lack, and what to do: (on FoamWin, on another host).
_MISSING: dict[str, tuple[str, str]] = {
    "potentialFoam": (
        "potentialFoam is not in this FoamWin install; start from the inlets, from values or at "
        "rest instead.",
        "potentialFoam is not installed on this host; start from the inlets, from values or at "
        "rest instead.",
    ),
    "mapFieldsPar": (
        "mapFieldsPar is not in this FoamWin install, so a run cannot start from one on another "
        "mesh; start it from the settings' starting fields instead.",
        "mapFieldsPar is not installed on this host, so a run cannot start from one on another "
        "mesh; start it from the settings' starting fields instead.",
    ),
    "stokesmesh": (
        "These mesh settings need StokesMesh, which is not in this FoamWin install. Get the latest "
        "FoamWin in Settings > Compute, or switch off the settings under Automatic sizes, Surface "
        "preparation and Finishing, and the added layer settings.",
        "These mesh settings need StokesMesh, which is not installed on this host. Build it from "
        "github.com/dhanninacs/StokesMesh, or switch off the settings under Automatic sizes, "
        "Surface preparation and Finishing, and the added layer settings.",
    ),
    "coupledSimpleFoam": (
        "coupledSimpleFoam is not in this FoamWin install (FoamWin releases before "
        "v14.0.0-win.6 do not include it). Install a newer FoamWin, build it into this "
        "one with FoamWin's scripts/build-coupled.sh, or run this case on a WSL or Linux "
        "host where it is installed. Or choose another engine.",
        "coupledSimpleFoam is not installed on this host. Build it from "
        "github.com/dhanninacs/coupledSimpleFoam (./Allwmake with OpenFOAM 14 and Eigen), "
        "then restart Stokes. Or choose another engine.",
    ),
    "coupledSimpleFoamAmgX": (
        "The GPU build of coupledSimpleFoam is not in this FoamWin install (bin/amgx). "
        "Build it with coupledSimpleFoam's tools/build-foamwin-amgx.sh, or choose the "
        "coupled engine (CPU).",
        "coupledSimpleFoamAmgX (the GPU build of coupledSimpleFoam) is not installed on this "
        "host. Build it with NVIDIA AmgX as coupledSimpleFoam's doc/GPU-AMGX.md says, or "
        "choose the coupled engine (CPU).",
    ),
    # ADR-0051: FoamWin's AmgX library for foamRun's pressure.
    "libamgxSolvers": (
        "The GPU pressure solver (AmgX) needs FoamWin v14.0.0-win.9 or later, whose "
        "bin/amgx has libamgxSolvers.dll, and the CUDA 12 runtime (CUDA_PATH, "
        "FOAMWIN_CUDA_BIN or the nvidia-*-cu12 pip wheels). Install them, or set the "
        "pressure solver to CPU.",
        "The GPU pressure solver (AmgX) is available on native Windows with FoamWin only; "
        "set the pressure solver to CPU on this host.",
    ),
    # ADR-0051 addendum (2026-12-11): FoamWin's own gpuAMG library.
    "libgpuAMGSolvers": (
        "The gpuAMG pressure solver needs FoamWin v14.0.0-win.17 or later, whose bin/amgx has "
        "libgpuAMGSolvers.dll, and the CUDA 12 runtime (CUDA_PATH, FOAMWIN_CUDA_BIN or the "
        "nvidia-*-cu12 pip wheels). Install them, or choose another pressure solver.",
        "The gpuAMG pressure solver is available on native Windows with FoamWin only; choose "
        "another pressure solver on this host.",
    ),
    # ADR-0054: gpuSimpleFoam.
    "gpuSimpleFoam": (
        "gpuSimpleFoam is not in this FoamWin install (bin/amgx), or the CUDA 12 runtime was not "
        "found: it needs FoamWin v14.0.0-win.13 or later and CUDA_PATH, FOAMWIN_CUDA_BIN or the "
        "nvidia-*-cu12 pip wheels. Install them, or choose the OpenFOAM 14 incompressible engine.",
        "gpuSimpleFoam is not installed on this host. Build it from "
        "github.com/dhanninacs/gpuSimpleFoam (./Allwmake with OpenFOAM 14, CUDA 12 and AmgX), "
        "then restart Stokes. Or choose the OpenFOAM 14 incompressible engine.",
    ),
    # ADR-0061: gpuPimpleFoam.
    "gpuPimpleFoam": (
        "gpuPimpleFoam is not in this FoamWin install (bin/amgx), or the CUDA 12 runtime was not "
        "found: it needs a FoamWin that ships bin/amgx/gpuPimpleFoam.exe and CUDA_PATH, "
        "FOAMWIN_CUDA_BIN or the nvidia-*-cu12 pip wheels. Install them, or choose the OpenFOAM "
        "14 incompressible engine.",
        "gpuPimpleFoam is not installed on this host. Build it from "
        "github.com/dhanninacs/gpuSimpleFoam (./Allwmake with OpenFOAM 14, CUDA 12 and AmgX "
        "builds gpuSimpleFoam and gpuPimpleFoam), then restart Stokes. Or choose the OpenFOAM 14 "
        "incompressible engine.",
    ),
    # ADR-0062: gpuFluidFoam and gpuVoFFoam, built by the same repository.
    "gpuFluidFoam": (
        "gpuFluidFoam is not in this FoamWin install (bin/amgx), or the CUDA 12 runtime was not "
        "found: it needs a FoamWin that ships bin/amgx/gpuFluidFoam.exe and CUDA_PATH, "
        "FOAMWIN_CUDA_BIN or the nvidia-*-cu12 pip wheels. Install them, or choose the OpenFOAM "
        "14 thermal engine.",
        "gpuFluidFoam is not installed on this host. Build it from "
        "github.com/dhanninacs/gpuSimpleFoam (./Allwmake with OpenFOAM 14, CUDA 12 and AmgX "
        "builds it beside gpuSimpleFoam), then restart Stokes. Or choose the OpenFOAM 14 thermal "
        "engine.",
    ),
    "gpuVoFFoam": (
        "gpuVoFFoam is not in this FoamWin install (bin/amgx), or the CUDA 12 runtime was not "
        "found: it needs a FoamWin that ships bin/amgx/gpuVoFFoam.exe and CUDA_PATH, "
        "FOAMWIN_CUDA_BIN or the nvidia-*-cu12 pip wheels. Install them, or choose the OpenFOAM "
        "14 free-surface engine.",
        "gpuVoFFoam is not installed on this host. Build it from "
        "github.com/dhanninacs/gpuSimpleFoam (./Allwmake with OpenFOAM 14, CUDA 12 and AmgX "
        "builds it beside gpuSimpleFoam), then restart Stokes. Or choose the OpenFOAM 14 "
        "free-surface engine.",
    ),
    # ADR-0062 M4b: gpuSpeciesFoam and gpuAdjointFoam, built by the same repository.
    "gpuSpeciesFoam": (
        "gpuSpeciesFoam is not in this FoamWin install (bin/amgx), or the CUDA 12 runtime was not "
        "found: it needs a FoamWin that ships bin/amgx/gpuSpeciesFoam.exe and CUDA_PATH, "
        "FOAMWIN_CUDA_BIN or the nvidia-*-cu12 pip wheels. Install them, or choose the OpenFOAM "
        "14 species engine.",
        "gpuSpeciesFoam is not installed on this host. Build it from "
        "github.com/dhanninacs/gpuSimpleFoam (./Allwmake with OpenFOAM 14, CUDA 12 and AmgX "
        "builds it beside gpuSimpleFoam), then restart Stokes. Or choose the OpenFOAM 14 species "
        "engine.",
    ),
    "gpuAdjointFoam": (
        "gpuAdjointFoam is not in this FoamWin install (bin/amgx), or the CUDA 12 runtime was not "
        "found: it needs a FoamWin that ships bin/amgx/gpuAdjointFoam.exe and CUDA_PATH, "
        "FOAMWIN_CUDA_BIN or the nvidia-*-cu12 pip wheels. Install them, or choose the OpenFOAM "
        "14 adjoint engine.",
        "gpuAdjointFoam is not installed on this host. Build it from "
        "github.com/dhanninacs/gpuSimpleFoam (./Allwmake with OpenFOAM 14, CUDA 12 and AmgX "
        "builds it beside gpuSimpleFoam), then restart Stokes. Or choose the OpenFOAM 14 adjoint "
        "engine.",
    ),
    # ADR-0053: coupledSimpleFoam's GPU chemistry model for the species engine.
    "libgpuChemistry": (
        "The GPU chemistry solver needs coupledSimpleFoam's libgpuChemistry.dll and gpuchem.dll "
        "in this FoamWin install's bin/amgx (its src/gpuChemistry builds them) and an NVIDIA "
        "GPU. Install them, or set the chemistry solver to CPU.",
        "The GPU chemistry solver is available on native Windows with FoamWin only; set the "
        "chemistry solver to CPU on this host.",
    ),
}


def missing_utility_reason(env: EngineEnv, name: str) -> str:
    """Why a program cannot run, and what to do: plain words for one a user installs.

    **coupledSimpleFoam is the one a normal install lacks** (ADR-0044): FoamWin releases before
    v14.0.0-win.6 do not ship it, and a Linux OpenFOAM install never does; its GPU build and
    FoamWin's AmgX library (ADR-0049, ADR-0051) likewise. Every other program keeps the plain
    "not on the engine's PATH".
    """
    found = _MISSING.get(name)
    if found is None:
        return f"{name} is not on the engine's PATH"
    return found[0] if env.native_tools else found[1]


def mpi_unavailable_reason(env: EngineEnv) -> str:
    """An actionable platform-specific refusal, also suitable for the settings UI."""
    if env.native_tools:
        return (
            "Parallel runs require Microsoft MPI and an MPI-enabled FoamWin install. "
            "Install the Microsoft MPI runtime (msmpisetup.exe) from "
            "https://www.microsoft.com/en-us/download/details.aspx?id=105289, "
            "then restart Stokes."
        )
    return "MPI is unavailable: install an MPI runtime compatible with this OpenFOAM install."


def vtk_version() -> str | None:
    """The installed VTK version, or None. Imported here so the agent starts without VTK loaded."""
    try:
        from vtkmodules.vtkCommonCore import vtkVersion

        return str(vtkVersion.GetVTKVersion())
    except Exception:
        return None


def cached_env(bashrc: str) -> EngineEnv:
    """The captured `EngineEnv` for one bashrc, capturing it once and remembering it.

    Guarded by a lock because `host.probe` runs on a worker thread and two concurrent probes must
    not source the same file twice.
    """
    with _cache_lock:
        found = _cache.get(bashrc)
    if found is not None:
        return found
    captured = capture_env(Path(bashrc))
    with _cache_lock:
        _cache.setdefault(bashrc, captured)
        return _cache[bashrc]


def clear_cache() -> None:
    """Forget every captured environment. For tests and for `host_record(refresh=True)`."""
    with _cache_lock:
        _cache.clear()


def resolve_engine(engine: str | None = None) -> EngineEnv:
    """The environment for an ENGINE ID from the wire, or for the default install when None.

    **The only way a request reaches a bashrc.** The id is looked up among the installs this
    agent's own probe finds (`bashrc_candidates`); an id that is malformed, unknown or names an
    install Stokes cannot drive is refused with `agent.bad_params`. A path is never accepted: a
    client that could name a path could make the agent `source` any file it can read or write.
    """
    if engine is None:
        return get_env(None)
    if not isinstance(engine, str) or not ENGINE_ID_RE.match(engine):
        raise UnknownEngine(
            f"{str(engine)[:64]!r} is not an engine id; send an id from host.probe, never a path",
            details={"engine": str(engine)[:64]},
        )
    known: list[str] = []
    for path in bashrc_candidates():
        found = engine_id(path)
        known.append(found)
        if found != engine:
            continue
        env = cached_env(str(path))
        if not supports(env.flavour, env.version):
            raise UnknownEngine(
                f"engine {engine} is {_unsupported_why(env)}",
                details={"engine": engine},
            )
        return env
    raise UnknownEngine(
        f"no engine {engine} on this host; known: {', '.join(known) or 'none'}",
        details={"engine": engine, "known": known},
    )


def get_env(bashrc: str | None = None) -> EngineEnv:
    """The environment for ``bashrc``, or for the default install when None.

    **Internal: a PATH must never come from the wire.** The job supervisor calls
    `resolve_engine`, which maps a client's engine id onto the installs the agent found itself.

    T-144a calls this before launching a utility. Raises `EngineEnvError` with code
    ``agent.no_engine`` when the host has nothing to drive, so the caller can report "no engine on
    this host" rather than failing later with a missing-binary error.
    """
    if bashrc is not None:
        return cached_env(bashrc)
    default = default_bashrc()
    if default is None:
        raise EngineEnvError(
            "no supported OpenFOAM install on this host",
            details={
                "code": "agent.no_engine",
                "candidates": [str(p) for p in bashrc_candidates()],
            },
        )
    return cached_env(str(default))


def default_bashrc() -> Path | None:
    """The first supported install's bashrc, or None."""
    for path in bashrc_candidates():
        try:
            env = cached_env(str(path))
        except EngineEnvError:
            continue
        if supports(env.flavour, env.version):
            return path
    return None


def _install_record(bashrc: Path, refresh: bool) -> dict[str, Any]:
    """One entry of ``installs``. **A failed capture is an entry, not an exception**."""
    try:
        env = capture_env(bashrc) if refresh else cached_env(str(bashrc))
    except EngineEnvError as exc:
        return {
            "id": engine_id(bashrc),
            "bashrc": str(bashrc),
            "project": "",
            "version": "",
            "flavour": "unknown",
            "supported": False,
            "why": exc.message,
            "seconds": 0.0,
            "utilities": {},
        }
    ok = supports(env.flavour, env.version)
    return {
        "id": engine_id(env.bashrc),
        "bashrc": env.bashrc,
        "project": env.project,
        "version": env.version,
        "flavour": env.flavour,
        "supported": ok,
        # **How it was found** (the Settings spec §2): "standard prefix / `STOKES_OPENFOAM_BASHRC` /
        # user-added". A user looking at a list of auto-detected installs needs to know whether one
        # came from the environment the launcher set or from a scan - the first is configuration
        # somebody chose, the second happened to be on the disk.
        "found_by": found_by(env.bashrc),
        "why": "" if ok else _unsupported_why(env),
        "seconds": round(env.seconds, 3),
        "utilities": utilities(env),
        "mesh_check": has_mesh_check(env),
        "mesh_advice": has_mesh_advice(env),
        "mesh_fill": has_mesh_fill(env),
        "mesh_fill_bodies": has_mesh_fill_bodies(env),
        "mesh_fill_square": has_mesh_fill_square(env),
        "mesh_finer": has_mesh_finer(env),
        "mesh_filler": has_mesh_filler(env),
        "mesh_insert": has_mesh_insert(env),
        "mesh_split": has_mesh_split(env),
        # That this agent lets a mesh job run it, and the install has it.
        "mesh_renumber": resolve_utility(env, "renumberMesh") is not None,
        # What the install can run (ADR-0029, T-304): solver modules, applications, libraries and
        # etc files, listed from its captured FOAM_* folders. Nested so it does not collide with
        # `utilities` above, which maps the allow-listed tools to their paths.
        "inventory": install_inventory(env.env),
        "parallel": {
            "available": mpi_launcher(env) is not None,
            "backend": "msmpi" if env.native_tools else "mpi",
            "max_ranks": 256,
        },
    }


def _unsupported_why(env: EngineEnv) -> str:
    """One sentence saying why an install cannot be driven."""
    if env.flavour == "com":
        return f"OpenFOAM {env.version} (ESI) found; Stokes supports OpenFOAM Foundation 14"
    if env.flavour == "org" and env.version != "14":
        return f"OpenFOAM Foundation {env.version or 'unknown'} found; Stokes supports version 14"
    return f"OpenFOAM {env.version or 'unknown'} found; Stokes supports OpenFOAM Foundation 14"


def host_record(refresh: bool = False) -> dict[str, Any]:
    """What this machine has: the base probe plus every OpenFOAM install it can drive (ADR-0024).

    ``installs`` is never empty-but-silent: an install whose capture failed is still listed with
    ``supported: false`` and the reason, because "found something I cannot use" and "found
    nothing" are different answers and the desktop shows the difference.
    """
    if refresh:
        clear_cache()
    record: dict[str, Any] = dict(probe_host())
    # **The VTK version, which the base probe does not report.** It is here rather than in
    # `probe_host` because that function's shape is relied on by `tests/test_agent.py` (T-140: keep
    # it
    # unchanged), and because the import is a heavy one the agent should not do at module load.
    # Measured: this host has VTK **9.6.2**, so a `None` here means the import failed, not that VTK
    # is
    # absent — which is the difference between a client hiding its field display and showing it.
    record["vtk"] = vtk_version()
    # The agent's own name and version, which the schema asks for. Taken from `server.AGENT_NAME` so
    # there is one spelling of it: a second literal here would drift from the handshake's.
    from .server import AGENT_NAME

    record["agent"] = AGENT_NAME
    installs = [_install_record(path, refresh) for path in bashrc_candidates()]
    supported = [entry for entry in installs if entry["supported"]]
    record["installs"] = installs
    record["default_install"] = supported[0]["bashrc"] if supported else None
    # **What a client sends as `install`.** An id, never the path above, which is for display.
    record["default_install_id"] = supported[0]["id"] if supported else None
    record["why"] = "" if supported else _record_why(installs)
    # **The default install's inventory at the top level** (T-304): `solver_modules`, `utilities`,
    # `libraries`, `etc_functions`, `etc_case_dicts` and `tutorials_root`. With no supported
    # install, the agent's own FOAM_* environment is listed instead (empty when it has none), so the
    # keys are always present and a client never has to tell "absent" from "empty".
    inventory = supported[0].get("inventory") if supported else None
    record.update(inventory if isinstance(inventory, dict) else install_inventory(os.environ))
    return record


def _record_why(installs: list[dict[str, Any]]) -> str:
    """One sentence for a host with no supported install, saying which case it is."""
    if not installs:
        return (
            "No OpenFOAM install found on this host; mesh on a host that has one (Settings → Hosts)"
        )
    return str(installs[0]["why"]) or "No supported OpenFOAM install on this host"

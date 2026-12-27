"""Discover FoamWin's local JSON handshake; never accept an executable path from RPC.

The administrator/user selects a trusted install through STOKES_FOAMWIN_ENV or a
standard installation directory. PowerShell runs that install's fixed handshake once;
subsequent utilities run directly with a filtered environment and absolute tool paths.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .engine_env import EngineEnv


def candidates() -> list[Path]:
    """Explicit configuration first, then standard FoamWin installation locations."""
    paths: list[Path] = []
    configured = os.environ.get("STOKES_FOAMWIN_ENV", "")
    if configured:
        paths.append(Path(configured))
    for variable in ("ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(variable)
        if base:
            paths.extend(
                (
                    # FoamWin's own default (`setup-openfoam14.ps1 -InstallDir`): without it a
                    # default install was never found unless STOKES_FOAMWIN_ENV was set.
                    Path(base) / "OpenFOAM-14-win" / "of14-env.ps1",
                    Path(base) / "FoamWin" / "of14-env.ps1",
                    Path(base) / "Programs" / "FoamWin" / "of14-env.ps1",
                )
            )
    root = os.environ.get("WM_PROJECT_DIR")
    if root:
        paths.extend((Path(root) / "of14-env.ps1", Path(root).parent / "of14-env.ps1"))
    return list(
        dict.fromkeys(path.resolve() for path in paths if path.is_absolute() and path.is_file())
    )


#: Where FoamWin keeps the Gmsh it bundles, relative to the folder holding `of14-env.ps1`.
GMSH_FOLDER = "gmsh"


def gmsh_tool(root: Path, listed: object) -> str | None:
    """FoamWin's bundled `gmsh.exe`, or None (ADR-0043).

    **Gmsh is not an OpenFOAM application**, so it is not in `FOAM_APPBIN` where every other tool
    is looked up: FoamWin ships it in `<install>/gmsh/` and its handshake lists it under `tools`.
    The handshake's path is taken only when it names a regular file called `gmsh.exe` inside the
    install's own folder (the one holding the env script), and the standard folder is the
    fallback - so neither a handshake nor a link can point the agent at another program.
    """
    candidates: list[Path] = []
    if isinstance(listed, dict) and isinstance(listed.get("gmsh"), str):
        candidates.append(Path(listed["gmsh"]))
    candidates.append(root / GMSH_FOLDER / "gmsh.exe")
    try:
        top = root.resolve(strict=True)
    except OSError:
        return None
    for candidate in candidates:
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            continue
        if (
            candidate.is_absolute()
            and resolved.is_file()
            and resolved.name.lower() == "gmsh.exe"
            and resolved.is_relative_to(top)
        ):
            return str(resolved)
    return None


def _mpi_builds(appbin: Path) -> dict[str, str]:
    """The tools built against Microsoft MPI, which replace the serial ones while MPI is present.

    **coupledSimpleFoam's PETSc build** (FoamWin's `scripts/build-coupled.sh`) lives in
    `bin/msmpi` because it imports msmpi.dll; the serial build in `bin` needs no MPI. With
    Microsoft MPI present the PETSc build is the one used, as FoamWin's own shell does, and its
    folder is what `engine_env.coupled_has_petsc` reads (ADR-0044 decision 10). Only a file
    directly in that folder counts.
    """
    folder = appbin / "msmpi"
    petsc = folder / "coupledSimpleFoam.exe"
    if petsc.is_file() and petsc.resolve().parent == folder.resolve():
        return {"coupledSimpleFoam": str(petsc)}
    return {}


#: The CUDA 12 runtime DLLs AmgX imports; a folder set is usable only when all of them are found.
CUDA_REQUIRED = ("cublas64_12.dll", "cusparse64_12.dll", "cusolver64_11.dll")
#: The DLL name prefixes of the CUDA runtime pieces AmgX loads (cusparse also needs nvJitLink).
_CUDA_PREFIXES = ("cublas", "cusparse", "cusolver", "nvjitlink", "cudart")


def cuda_folders(listed: object = None) -> list[str]:
    """The folders that hold the CUDA 12 runtime AmgX loads, or [] when one of `CUDA_REQUIRED` is
    missing from all of them (ADR-0049; FoamWin #5).

    Looked for, in order: the FoamWin handshake's `gpu.cudaBin` list (win.10 and later), then
    `FOAMWIN_CUDA_BIN` (folders separated by `;`, such as the bin folders of the nvidia-*-cu12 pip
    wheels, which need no administrator), then `CUDA_PATH` (the toolkit's folder or its bin, as the
    installer or some machines set it). Every existing absolute folder holding a CUDA runtime DLL is
    returned once, in that order.
    """
    candidates: list[str] = []
    if isinstance(listed, dict) and isinstance(listed.get("cudaBin"), list):
        candidates += [c for c in listed["cudaBin"] if isinstance(c, str)]
    candidates += [c for c in os.environ.get("FOAMWIN_CUDA_BIN", "").split(";") if c.strip()]
    cuda = os.environ.get("CUDA_PATH", "")
    if cuda:
        candidates += [str(Path(cuda) / "bin"), cuda]
    folders: list[str] = []
    names: set[str] = set()
    for candidate in candidates:
        folder = Path(candidate.strip())
        if not (folder.is_absolute() and folder.is_dir()):
            continue
        dlls = {
            d.name.lower()
            for d in folder.glob("*.dll")
            if d.name.lower().startswith(_CUDA_PREFIXES)
        }
        if not dlls:
            continue
        resolved = str(folder.resolve())
        if resolved not in folders:
            folders.append(resolved)
            names |= dlls
    return folders if all(name in names for name in CUDA_REQUIRED) else []


#: The tool name the agent gives FoamWin's AmgX solver library (ADR-0051): never run, only loaded
#: into a serial foamRun through `-libs` (`jobs._launch_libs`).
AMGX_LIBRARY = "libamgxSolvers"
#: The tool name of coupledSimpleFoam's GPU chemistry model (ADR-0053), loaded the same way. Its
#: gpuchem.dll links the CUDA runtime statically: it needs the NVIDIA driver, not CUDA_PATH.
GPU_CHEMISTRY_LIBRARY = "libgpuChemistry"
#: FoamWin's gpuAMG solver library (win.17; ADR-0051 addendum 2026-12-11), loaded like AmgX's. Its
#: presence also marks an install whose AmgX library runs under `-parallel` (win.16+).
GPU_AMG_LIBRARY = "libgpuAMGSolvers"
#: gpuSimpleFoam (FoamWin win.13+, ADR-0054), beside its gpuSimple.dll.
GPU_SIMPLE = "gpuSimpleFoam"
#: gpuPimpleFoam (ADR-0061), its transient build, beside the same gpuSimple.dll.
GPU_PIMPLE = "gpuPimpleFoam"
#: gpuFluidFoam and gpuVoFFoam (ADR-0062), the buoyant and two-phase builds, beside the same
#: gpuSimple.dll. No FoamWin release is known to ship them; they are found when one does.
#: gpuSpeciesFoam and gpuAdjointFoam (ADR-0062 M4b) are found the same way.
GPU_SIBLINGS = ("gpuFluidFoam", "gpuVoFFoam", "gpuSpeciesFoam", "gpuAdjointFoam")


def _gpu_build(appbin: Path, tools: dict[str, str], listed: object = None) -> list[str]:
    """Add the AmgX (GPU) build of coupledSimpleFoam to ``tools``; the folders it loads from
    (ADR-0049).

    FoamWin installs it as `bin/amgx/coupledSimpleFoam.exe` beside `amgxsh.dll`. AmgX imports the
    CUDA 12 runtime, which the run's PATH would otherwise lack (it holds only the install's own
    folders): `cuda_folders` finds it, from the handshake's `gpu` block, `FOAMWIN_CUDA_BIN` or
    `CUDA_PATH`. Only a file directly in `bin/amgx` counts.
    """
    folder = appbin / "amgx"
    exe = folder / "coupledSimpleFoam.exe"
    has_exe = exe.is_file() and exe.resolve().parent == folder.resolve()
    if has_exe:
        tools["coupledSimpleFoamAmgX"] = str(exe)
    # **AmgX for any solver** (FoamWin v14.0.0-win.9+, ADR-0051): `bin/amgx/libamgxSolvers.dll`
    # gives foamRun `solver AmgX;`. Named as a tool only with the CUDA runtime found, so a run
    # without it is refused with the reason instead of failing inside the solver.
    library = folder / "libamgxSolvers.dll"
    cuda = cuda_folders(listed)
    has_amgx = bool(cuda) and _directly_in(library, folder)
    if has_amgx:
        tools[AMGX_LIBRARY] = str(library)
    # **gpuAMG for any solver** (win.17): the same CUDA runtime as AmgX.
    gpu_amg = folder / "libgpuAMGSolvers.dll"
    has_gpu_amg = bool(cuda) and _directly_in(gpu_amg, folder)
    if has_gpu_amg:
        tools[GPU_AMG_LIBRARY] = str(gpu_amg)
    # **gpuSimpleFoam** (win.13+, ADR-0054): the program and the library it calls.
    simple = folder / "gpuSimpleFoam.exe"
    has_simple = (
        bool(cuda)
        and _directly_in(simple, folder)
        and _directly_in(folder / "gpuSimple.dll", folder)
    )
    if has_simple:
        tools[GPU_SIMPLE] = str(simple)
    # **gpuPimpleFoam** (ADR-0061): the transient build, calling the same library.
    pimple = folder / "gpuPimpleFoam.exe"
    has_pimple = (
        bool(cuda)
        and _directly_in(pimple, folder)
        and _directly_in(folder / "gpuSimple.dll", folder)
    )
    if has_pimple:
        tools[GPU_PIMPLE] = str(pimple)
    # **gpuFluidFoam and gpuVoFFoam** (ADR-0062): found the same way, beside the same library.
    has_sibling = False
    for name in GPU_SIBLINGS:
        program = folder / f"{name}.exe"
        if (
            bool(cuda)
            and _directly_in(program, folder)
            and _directly_in(folder / "gpuSimple.dll", folder)
        ):
            tools[name] = str(program)
            has_sibling = True
    # **GPU chemistry for the species engine** (ADR-0053): libgpuChemistry.dll beside gpuchem.dll.
    chemistry = folder / "libgpuChemistry.dll"
    has_chemistry = _directly_in(chemistry, folder) and _directly_in(folder / "gpuchem.dll", folder)
    if has_chemistry:
        tools[GPU_CHEMISTRY_LIBRARY] = str(chemistry)
    if not (
        has_exe
        or has_amgx
        or has_gpu_amg
        or has_simple
        or has_pimple
        or has_sibling
        or has_chemistry
    ):
        return []
    return [str(folder), *cuda]


def _directly_in(path: Path, folder: Path) -> bool:
    """A regular file whose real place is `folder` itself (not a link out of it)."""
    return path.is_file() and path.resolve().parent == folder.resolve()


def capture(path: Path, timeout: float) -> EngineEnv:
    """Return EngineEnv from a validated FoamWin handshake (lazy import avoids a cycle)."""
    from .engine_env import UTILITIES, EngineEnv, EngineEnvError

    if not path.is_absolute() or not path.is_file():
        raise EngineEnvError("FoamWin handshake must be an absolute regular file")
    shell = (
        Path(os.environ.get("SYSTEMROOT", "C:/Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    started = time.monotonic()
    try:
        result = subprocess.run(  # noqa: S603 - fixed executable, host-configured script, no shell
            [
                str(shell),
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(path),
            ],
            capture_output=True,
            timeout=timeout,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EngineEnvError(f"cannot query FoamWin: {exc}") from exc
    if result.returncode or len(result.stdout) > 1024 * 1024:
        raise EngineEnvError(
            "FoamWin handshake failed: " + result.stderr.decode("utf-8", errors="replace")[:1000]
        )
    try:
        data = json.loads(result.stdout.decode("utf-8-sig"))
        if data.get("schemaVersion") != 1 or data.get("distribution") != "FoamWin":
            raise ValueError("unsupported handshake")
        if (
            data.get("openfoam", {}).get("flavour") != "org"
            or str(data.get("openfoam", {}).get("version")) != "14"
        ):
            raise ValueError("OpenFOAM Foundation 14 is required")
        raw = data["environment"]
        appbin = Path(raw["FOAM_APPBIN"]).resolve(strict=True)
        libbin = Path(raw["FOAM_LIBBIN"]).resolve(strict=True)
        # **The external profile's programs too** (ADR-0029): an imported tutorial runs `icoFoam`,
        # `topoSet`, `foamMultiRun` and others. Only a name on one of the two closed lists is ever
        # looked up, and only as an `.exe` directly in the install's own `FOAM_APPBIN`.
        from .flags_external import EXTERNAL_UTILITIES

        tools: dict[str, str] = {}
        for name in (*UTILITIES, "reconstructParMesh", *sorted(EXTERNAL_UTILITIES)):
            tool = appbin / f"{name}.exe"
            if tool.is_file() and tool.resolve().parent == appbin:
                tools[name] = str(tool)
        if not all(name in tools for name in ("blockMesh", "checkMesh", "foamRun")):
            raise ValueError("required native tools are absent")
        found_gmsh = gmsh_tool(path.parent, data.get("tools"))
        if found_gmsh is not None:
            tools["gmsh"] = found_gmsh
        env = {
            key: value
            for key, value in raw.items()
            if isinstance(key, str)
            and isinstance(value, str)
            and (
                key.startswith(("WM_", "FOAM_", "MPI_"))
                or key
                in {
                    "SystemRoot",
                    "WINDIR",
                    "TEMP",
                    "TMP",
                    "USERPROFILE",
                    "APPDATA",
                    "LOCALAPPDATA",
                    "PATHEXT",
                }
            )
        }
        parallel = data.get("parallel") or {}
        launcher = None
        search = [str(appbin), str(libbin)]
        if parallel.get("available") is True:
            executable = Path(parallel.get("executable", ""))
            if (
                parallel.get("backend") != "msmpi"
                or parallel.get("countFlag") != "-n"
                or not executable.is_absolute()
                or not executable.is_file()
                or executable.name.lower() != "mpiexec.exe"
            ):
                raise ValueError("invalid Microsoft MPI launcher")
            if not (libbin / "msmpi/libPstream.dll").is_file():
                raise ValueError("MPI-enabled Pstream is absent")
            launcher = str(executable.resolve())
            search.extend((str(libbin / "msmpi"), str(executable.parent)))
            tools.update(_mpi_builds(appbin))
        search.extend(_gpu_build(appbin, tools, data.get("gpu")))
        search.extend((str(libbin / "dummy"), str(shell.parents[2])))
        env["PATH"] = os.pathsep.join(search)
        return EngineEnv(
            str(path),
            env,
            "OpenFOAM",
            "14",
            "org",
            time.monotonic() - started,
            native_tools=tools,
            mpi_executable=launcher,
            mpi_count_flag="-n",
        )
    except (KeyError, TypeError, ValueError, OSError, AttributeError) as exc:
        raise EngineEnvError(f"invalid FoamWin handshake: {exc}") from exc

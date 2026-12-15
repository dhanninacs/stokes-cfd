"""How Stokes starts its own helper programs, from source and from a compiled build (ADR-0009).

Run from source, a helper is ``python -m <module>``. A compiled build has no Python interpreter to
start: the application is one program, and it runs a helper itself when its first argument is
:data:`FLAG` (:func:`run_if_asked`, called before anything else in ``stokes.app.__main__``).

**Only the modules in** :data:`MODULES` **can be started this way**, so the flag is not a way to run
arbitrary code through a signed program.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Sequence
from pathlib import Path

FLAG = "--stokes-module"
PROGRAM = "Stokes"
#: The folder of a compiled build that holds the agent's sources, for a Linux Python to run in WSL.
REMOTE_AGENT = "remote-agent"

#: The helper programs. Each has a ``main``; the value says whether it takes its arguments.
MODULES: dict[str, bool] = {
    "stokes.geometry.helpers": False,
    "stokes.fast.confirm_solver": True,
    "stokes.mcp.server": False,
}


def install_folder() -> Path | None:
    """The folder of the compiled application, or None when Stokes runs from source."""
    compiled = globals().get("__compiled__")  # Nuitka defines it in every compiled module
    if compiled is None:
        return None
    return Path(str(compiled.containing_dir))


def module_command(module: str) -> list[str]:
    """The argv that starts ``module``, one of :data:`MODULES`, with this build of Stokes."""
    if module not in MODULES:
        raise ValueError(f"{module} is not one of Stokes' helper programs")
    folder = install_folder()
    if folder is None:
        return [sys.executable, "-m", module]
    return [str(folder / (PROGRAM + (".exe" if sys.platform == "win32" else ""))), FLAG, module]


def run_if_asked(argv: Sequence[str]) -> int | None:
    """Run the helper ``argv`` (without the program's name) asks for and return its exit code;
    None when it asks for none, and the application starts as usual."""
    if not argv or argv[0] != FLAG:
        return None
    module = argv[1] if len(argv) > 1 else ""
    if module not in MODULES:
        return 2
    main = importlib.import_module(module).main
    code = main(list(argv[2:])) if MODULES[module] else main()
    return int(code or 0)

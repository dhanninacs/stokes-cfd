"""Build the Windows application folder and its installer (ADR-0009; see README.md here).

``python installer/build.py`` compiles Stokes with Nuitka into ``build/installer/Stokes``, adds the
files that are not Python, and packs the folder with Inno Setup. It needs MSVC, Nuitka, Inno Setup,
``web/dist`` and the shape mesher already built. Nuitka also needs Dependency Walker, which it
downloads itself, only when ``--allow-downloads`` is given. The result is **unsigned** and says so
in its name.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "build" / "installer"
APP = OUT / "Stokes"
MESHER = ROOT / "native" / "implicit-mesh" / "bin" / "stokes-implicit-mesh.exe"

#: Imported by name at run time, so the compiler cannot see them in the code.
PACKAGES = (
    "stokes",
    "stokes_agent",
    "uvicorn",
    "websockets",
    "OCP",
    "CoolProp",
    "cantera",
    "wgpu",
    "pymoo",
    "SALib",
    "vtkmodules",
)
#: Packages that read data files of their own.
PACKAGE_DATA = ("stokes", "cantera", "CoolProp", "wgpu", "pint", "pymoo", "SALib")
#: Never needed by the application.
LEFT_OUT = (
    "tkinter",
    "pytest",
    "hypothesis",
    "mypy",
    "ruff",
    "IPython",
    "pip",
    "setuptools",
    "vtkmodules.test",
)
#: What a Linux Python needs to run the agent in WSL: no compiled module is any use to it.
REMOTE_AGENT = ("stokes/__init__.py", "stokes/errors.py", "stokes/log.py")


def version() -> str:
    text = (ROOT / "stokes" / "__init__.py").read_text(encoding="utf-8")
    found = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if found is None:
        raise SystemExit("stokes/__init__.py has no __version__")
    return found.group(1)


def windows_version(text: str) -> str:
    """``0.0.1.dev0`` as the four numbers Windows takes."""
    numbers = re.match(r"\d+(?:\.\d+)*", text)
    parts = (numbers.group(0).split(".") if numbers else []) + ["0"] * 4
    return ".".join(parts[:4])


def nuitka_command(downloads: bool = False) -> list[str]:
    number = windows_version(version())
    return [
        sys.executable,
        "-m",
        "nuitka",
        "--standalone",
        "--msvc=latest",
        *(["--assume-yes-for-downloads"] if downloads else []),
        f"--output-dir={OUT}",
        "--output-filename=Stokes.exe",
        "--windows-console-mode=disable",
        f"--windows-icon-from-ico={ROOT / 'stokes' / 'app' / 'assets' / 'stokes.ico'}",
        "--product-name=Stokes",
        "--file-description=Stokes CFD workbench",
        f"--product-version={number}",
        f"--file-version={number}",
        "--enable-plugin=pyside6",
        *(f"--include-package={name}" for name in PACKAGES),
        *(f"--include-package-data={name}" for name in PACKAGE_DATA),
        *(f"--nofollow-import-to={name}" for name in LEFT_OUT),
        f"--include-data-dir={ROOT / 'web' / 'dist'}=web/dist",
        # A script for the user's own GPU Python, so it stays a source file (stokes.fast.confirm).
        f"--include-data-files={ROOT / 'stokes' / 'fast' / 'confirm_solver.py'}"
        "=stokes/fast/confirm_solver.py",
        f"--report={OUT / 'nuitka-report.xml'}",
        str(ROOT / "installer" / "stokes_main.py"),
    ]


def copy_licences(target: Path) -> list[str]:
    """Each installed package's licence files into ``target``; returns the packages with none."""
    without: list[str] = []
    for dist in sorted(metadata.distributions(), key=lambda d: str(d.metadata["Name"]).lower()):
        name = str(dist.metadata["Name"])
        texts = [
            file
            for file in dist.files or ()
            if re.match(r"(licen[cs]e|copying|notice|authors)", file.name, re.IGNORECASE)
            and file.suffix.lower() in ("", ".txt", ".md", ".rst")
        ]
        for index, file in enumerate(texts):
            source = Path(str(dist.locate_file(file)))
            if source.is_file():
                folder = target / name
                folder.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, folder / (f"{index}-{file.name}" if index else file.name))
        if not texts:
            without.append(name)
    return without


def add_files(app: Path) -> None:
    """What is not Python: the shape mesher, the notices, the licences and the agent for WSL."""
    mesher = app / "stokes" / "implicit" / "bin"
    mesher.mkdir(parents=True, exist_ok=True)
    for file in MESHER.parent.iterdir():
        if file.suffix.lower() in (".exe", ".dll"):
            shutil.copy2(file, mesher / file.name)
    notices = app / "stokes" / "app" / "assets" / "THIRD-PARTY-NOTICES.md"
    notices.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "THIRD-PARTY-NOTICES.md", notices)
    for name in ("LICENSE", "NOTICE"):
        shutil.copyfile(ROOT / name, app / f"{name}.txt")
    without = copy_licences(app / "licenses")
    if without:
        sys.stdout.write("no licence file in: " + ", ".join(without) + "\n")
    remote = app / "remote-agent"
    shutil.copytree(
        ROOT / "agent" / "stokes_agent",
        remote / "stokes_agent",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    for name in REMOTE_AGENT:
        target = remote / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iscc", default="iscc", help="Inno Setup's command-line compiler")
    parser.add_argument("--no-setup", action="store_true", help="stop at the application folder")
    parser.add_argument(
        "--allow-downloads", action="store_true", help="let Nuitka download the tools it needs"
    )
    args = parser.parse_args()
    for needed, how in (
        (ROOT / "web" / "dist" / "index.html", "npm run build in web/"),
        (MESHER, "cargo build in native/implicit-mesh"),
    ):
        if not needed.is_file():
            raise SystemExit(f"{needed} is missing: {how}")
    OUT.mkdir(parents=True, exist_ok=True)
    if APP.exists():
        raise SystemExit(f"{APP} exists: remove it first")
    command = nuitka_command(args.allow_downloads)
    subprocess.run(command, check=True, cwd=ROOT)  # noqa: S603 - argv list, no shell
    (OUT / "stokes_main.dist").rename(APP)
    add_files(APP)
    if args.no_setup:
        return 0
    name = f"Stokes-{version()}-windows-x64-unsigned"
    subprocess.run(  # noqa: S603 - argv list, no shell
        [
            args.iscc,
            f"/DAppVersion={version()}",
            f"/DNumbers={windows_version(version())}",
            f"/DSource={APP}",
            f"/O{OUT}",
            f"/F{name}",
            str(ROOT / "installer" / "stokes.iss"),
        ],
        check=True,
    )
    setup = OUT / f"{name}.exe"
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    (OUT / f"{name}.exe.sha256").write_text(f"{digest}  {setup.name}\n", encoding="utf-8")
    sys.stdout.write(f"{setup}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Check a compiled Stokes folder: its files, its helper programs and a start with no window.

``python installer/check.py build/installer/Stokes``. It proves the program starts and answers; it
does not run an engine or show a window, which a person checks on a clean machine (README.md).
"""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

FILES = (
    "Stokes.exe",
    "web/dist/index.html",
    "stokes/units/grammar.lark",
    "stokes/license/public_key.pem",
    "stokes/app/assets/stokes.ico",
    "stokes/app/assets/THIRD-PARTY-NOTICES.md",
    "stokes/fast/confirm_solver.py",
    "stokes/implicit/bin/stokes-implicit-mesh.exe",
    "remote-agent/stokes_agent/__main__.py",
    "remote-agent/stokes/errors.py",
    "LICENSE.txt",
)
CALLS = (
    {"method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}},
    {"method": "tools/list", "params": {}},
)


def mcp_answers(program: Path) -> list[str]:
    """The MCP server's answers: the whole command registry loads, with no window."""
    lines = [json.dumps({"jsonrpc": "2.0", "id": i, **call}) for i, call in enumerate(CALLS)]
    done = subprocess.run(  # noqa: S603 - the program this script is given
        [str(program), "--stokes-module", "stokes.mcp.server"],
        input="\n".join(lines) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=180,
        check=False,
    )
    answers = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
    good = [a for a in answers if "result" in a]
    if len(good) != len(CALLS):
        return [f"the MCP server gave {len(good)} of {len(CALLS)} answers: {done.stderr[-2000:]}"]
    return []


def geometry_helper_starts(program: Path) -> list[str]:
    """The geometry helper loads OCCT and says it is ready."""
    done = subprocess.run(  # noqa: S603 - the program this script is given
        [str(program), "--stokes-module", "stokes.geometry.helpers"],
        input=b"",
        capture_output=True,
        timeout=180,
        check=False,
    )
    size = struct.calcsize("<Q")
    if len(done.stdout) > size:
        length = struct.unpack("<Q", done.stdout[:size])[0]
        if json.loads(done.stdout[size : size + length]).get("type") == "ready":
            return []
    return [f"the geometry helper did not start: {done.stdout[:500]!r} {done.stderr[-2000:]!r}"]


def main(argv: list[str]) -> int:
    app = Path(argv[0]).resolve()
    problems = [f"missing: {name}" for name in FILES if not (app / name).is_file()]
    if not problems:
        program = app / "Stokes.exe"
        problems = mcp_answers(program) + geometry_helper_starts(program)
    sys.stdout.write("\n".join(problems or ["the compiled application answers"]) + "\n")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

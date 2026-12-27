"""Gate: no installed package has a known vulnerability, but for the exceptions that say why
(ADR-0067).

Runs ``pip-audit`` for the current interpreter. An advisory passes only when
``tools/vulnerability_exceptions.toml`` names it for that package **and** no fixed version exists:
the day a fix is published, or the installed version no longer has the flaw, the exception itself
fails the gate until it is removed. Exit 1 lists what is wrong.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

EXCEPTIONS = Path(__file__).resolve().parent / "vulnerability_exceptions.toml"
REQUIRED = ("package", "id", "adr", "reason")
Json = dict[str, Any]  # Any: pip-audit's JSON and the TOML's values


def report() -> list[Json]:
    """What pip-audit found, one entry a package. It exits 1 when it finds something, which is an
    answer; anything it cannot say as JSON is a failure of the audit, never a pass."""
    completed = subprocess.run(
        [sys.executable, "-m", "pip_audit", "--progress-spinner", "off", "--format", "json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=600,
    )
    try:
        found: list[Json] = json.loads(completed.stdout)["dependencies"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise SystemExit(f"pip-audit gave no report: {completed.stderr.strip()[-2000:]}") from exc
    return found


def load_exceptions(path: Path = EXCEPTIONS) -> list[Json]:
    held: list[Json] = tomllib.loads(path.read_text(encoding="utf-8")).get("exception", [])
    for entry in held:
        missing = [key for key in REQUIRED if not str(entry.get(key) or "").strip()]
        if missing:
            raise SystemExit(f"{path.name}: an exception needs {', '.join(missing)}: {entry}")
    return held


def _names(vulnerability: Json) -> set[str]:
    return {str(vulnerability["id"]), *(str(a) for a in vulnerability.get("aliases") or [])}


def judge(found: list[Json], exceptions: list[Json]) -> tuple[list[str], list[str]]:
    """The problems, and the advisories an exception covers."""
    problems: list[str] = []
    accepted: list[str] = []
    met: set[int] = set()
    for package in found:
        name, version = str(package["name"]).lower(), str(package.get("version", ""))
        for vulnerability in package.get("vulns") or []:
            label = f"{name} {version}: {vulnerability['id']}"
            fixes = ", ".join(str(v) for v in vulnerability.get("fix_versions") or [])
            match = next(
                (
                    i
                    for i, e in enumerate(exceptions)
                    if str(e["package"]).lower() == name and str(e["id"]) in _names(vulnerability)
                ),
                None,
            )
            if match is None:
                problems.append(f"{label} ({f'fixed in {fixes}' if fixes else 'no fix yet'})")
                continue
            met.add(match)
            if fixes:
                problems.append(f"{label} is fixed in {fixes}: update it and remove its exception")
            else:
                accepted.append(f"{label}, no fix yet ({exceptions[match]['adr']})")
    installed = {str(p["name"]).lower() for p in found}
    for index, entry in enumerate(exceptions):
        if index not in met and str(entry["package"]).lower() in installed:
            problems.append(
                f"{entry['package']}: {entry['id']} is no longer reported: remove its exception"
            )
    return problems, accepted


def main() -> int:
    problems, accepted = judge(report(), load_exceptions())
    for line in accepted:
        sys.stdout.write(f"accepted: {line}\n")
    for line in problems:
        sys.stdout.write(f"VULNERABLE: {line}\n")
    if problems:
        return 1
    sys.stdout.write("vulnerabilities: none beyond the exceptions\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

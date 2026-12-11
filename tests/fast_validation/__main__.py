"""Run one validation case, a sweep, or print a sweep's table.

    python -m tests.fast_validation run --shape pipe --re 5000 --fidelity 2 --out r.jsonl
    python -m tests.fast_validation sweep --out r.jsonl [--only pipe] [--fidelity 2]
    python -m tests.fast_validation report r.jsonl

Each ``run`` appends one JSON line; ``sweep`` runs every case in its own process (a hung or failed
run cannot take the rest with it) and skips cases already in the file.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tests.fast_validation.harness import Spec

CLOSURES = ("auto", "shear_improved", "wale", "vreman")
KEYS = (
    "shape", "reynolds", "closure", "fidelity", "fluid", "length", "thermal", "wall_model",
    "solve_model",
)  # fmt: skip


def sweep_specs(
    only: str | None = None,
    fidelity: int | None = None,
    wall_model: str = "off",
    closures: tuple[str, ...] | None = None,
    water: bool = True,
    solve_model: str = "",
) -> list[Spec]:
    """The baseline sweep (docs/plans/FAST-TURB-1-VALIDATION.md): the pipe and the square duct,
    air, every closure at fidelity 2 and the lattice's own closure at the finer ones, then water.
    It is the baseline **with the wall model off** (the plan-1 table, before the wall function
    existed); ``wall_model`` asks for another, and ``closures`` for a chosen list of closures at
    every fidelity (as plan 3's table does: ``auto`` and ``spalart_allmaras``)."""
    specs: list[Spec] = []
    for shape in ("pipe", "duct"):
        for reynolds, fidelities in ((5000.0, (2, 4)), (10000.0, (4,))):
            for fid in fidelities:
                chosen = closures or (CLOSURES if fid == 2 else ("auto",))
                for closure in chosen:
                    specs.append(
                        _spec(shape, reynolds, closure, fid, "air", wall_model, solve_model)
                    )
        if water:
            specs.append(_spec(shape, 5000.0, "auto", 2, "water", wall_model))
    for shape in ("pipe", "duct") if water else ():
        specs.append(_spec(shape, 10000.0, "auto", 4, "water", wall_model))
    specs.sort(key=lambda s: s.fidelity)
    return [
        s
        for s in specs
        if (only is None or s.shape == only) and (fidelity is None or s.fidelity == fidelity)
    ]


def _spec(
    shape: str,
    reynolds: float,
    closure: str,
    fidelity: int,
    fluid: str,
    wall_model: str = "off",
    solve_model: str = "",
) -> Spec:
    """A sweep case: a fine lattice starts warm (as the product's) and is read for less. A flow
    that needs the fine cells from the start (Re 10,000) has no coarse pass to settle it, so it
    gets a longer warm-up."""
    fine = fidelity >= 4
    return Spec(
        shape, reynolds, closure, fidelity, fluid, wall_model, solve_model=solve_model,
        warm=2.0 if fine and reynolds > 5000.0 else 1.0 if fine else 2.0,
        window=1.0 if fine else 1.5,
        warm_start=fine,
    )  # fmt: skip


#: What a row written before the wall model and the solve's model were columns meant: the plan-1
#: baseline had no wall function, and no solve.
OLD_ROW_DEFAULTS = {"wall_model": "off", "solve_model": ""}


def _key(row: dict[str, Any]) -> tuple[Any, ...]:  # Any: JSON
    return tuple(
        row.get(k, OLD_ROW_DEFAULTS.get(k)) if k in OLD_ROW_DEFAULTS else row[k] for k in KEYS
    )


def _run(spec: Spec, out: Path | None, lift: bool) -> dict[str, Any]:  # Any: JSON
    if lift:
        from stokes.fast import lattice

        lattice.RE_CELL_MAX = 1e9
    from tests.fast_validation.harness import measure

    row = measure(spec)
    row["lifted_cell_limit"] = lift
    if out is not None:
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
    return row


def _line(row: dict[str, Any]) -> str:  # Any: JSON
    head = f"{row['shape']} {row['fluid']} Re {row['reynolds']:g} {row['closure']}"
    if "error" in row:
        return f"{head} fidelity {row['fidelity']} ERROR {row['error']}"
    text = (
        f"{head}->{row['closure_used']} fidelity {row['fidelity']}->{row['fidelity_used']} "
        f"cell Re {row['cell_reynolds']:.0f}: f {row['f']:.4f} "
        f"({row['f_error_petukhov_pct']:+.1f} % Petukhov)"
    )
    if "nu" in row:
        text += f" Nu {row['nu']:.1f} ({row['nu_error_pct']:+.1f} % Gnielinski)"
    return f"{text} {row['seconds']:.0f} s"


def _closures(row: dict[str, Any]) -> str:  # Any: JSON
    asked = row["closure"] + (f" of {row['solve_model']}" if row.get("solve_model") else "")
    end = row.get("closure_final", row["closure_used"])
    return f"{asked} ({row['closure_used']}{'' if end == row['closure_used'] else f' -> {end}'})"


def _walls(row: dict[str, Any]) -> str:  # Any: JSON
    end = row.get("wall_final", row.get("wall_used", "off"))
    start = row.get("wall_used", "off")
    return f"{row.get('wall_model', 'off')} ({start}{'' if end == start else f' -> {end}'})"


def _pct(row: dict[str, Any], key: str) -> str:  # Any: JSON
    return f"{row[key]:+.1f} %" if key in row else ""


#: The report's columns: a heading and what a (successful) row gives under it.
COLUMNS: tuple[tuple[str, Callable[[dict[str, Any]], str]], ...] = (  # Any: JSON
    ("Shape", lambda r: str(r["shape"])),
    ("Fluid", lambda r: f"{r['fluid']} (Pr {r['prandtl']:.2f})"),
    ("Re", lambda r: f"{r['reynolds']:g}"),
    ("Closure (used, at the end)", _closures),
    ("Wall model (used, at the end)", _walls),
    ("Fidelity (used)", lambda r: f"{r['fidelity']} ({r['fidelity_used']})"),
    ("Cell Re", lambda r: f"{r['cell_reynolds']:.0f}"),
    ("y+ first cell", lambda r: f"{r['y_plus']:.1f}"),
    ("f", lambda r: f"{r['f']:.4f}"),
    ("f vs Petukhov", lambda r: f"{r['f_error_petukhov_pct']:+.1f} %"),
    ("f vs Blasius", lambda r: f"{r['f_error_blasius_pct']:+.1f} %"),
    ("f halves differ", lambda r: f"{r['f_halves_differ_pct']:.1f} %"),
    ("Nu", lambda r: f"{r['nu']:.1f}" if "nu" in r else ""),
    ("Nu vs Gnielinski", lambda r: f"{r['nu_error_pct']:+.1f} %" if "nu" in r else ""),
    ("Nu halves differ", lambda r: f"{r['nu_halves_differ_pct']:.1f} %" if "nu" in r else ""),
    ("Nu mean vs Gnielinski", lambda r: _pct(r, "nu_mean_error_pct")),
    ("s", lambda r: f"{r['seconds']:.0f}"),
)  # fmt: skip


def report(path: Path) -> str:
    """The sweep's rows as a Markdown table."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    lines = [
        "| " + " | ".join(name for name, _ in COLUMNS) + " |",
        "|" + "---|" * len(COLUMNS),
    ]
    for r in rows:
        if "error" in r:
            code = r["error"].get("code")
            lines.append(
                f"| {r['shape']} | {r['fluid']} | {r['reynolds']:g} | {r['closure']} "
                f"| {r['fidelity']} | refused or lost: {code} |" + " |" * (len(COLUMNS) - 6)
            )
        else:
            lines.append("| " + " | ".join(cell(r) for _, cell in COLUMNS) + " |")
    return chr(10).join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.fast_validation")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("run")
    one.add_argument("--shape", default="pipe", choices=("pipe", "duct"))
    one.add_argument("--re", type=float, default=5000.0)
    one.add_argument("--closure", default="auto")
    one.add_argument("--fidelity", type=int, default=2)
    one.add_argument(
        "--wall-model",
        default="off",
        choices=("auto", "off", "spalding"),
        help="default off: the plan-1 table is reproducible (the harness's Spec defaults to auto, "
        "the product's)",
    )
    one.add_argument("--solve-model", default="", help="the solve's model, for --closure auto")
    one.add_argument("--fluid", default="air", choices=("air", "water"))
    one.add_argument("--length", type=float, default=40.0)
    one.add_argument("--warm", type=float, default=2.0)
    one.add_argument("--window", type=float, default=1.5)
    one.add_argument("--no-thermal", action="store_true")
    one.add_argument("--warm-start", action="store_true")
    one.add_argument("--lift-cell-limit", action="store_true")
    one.add_argument("--out", type=Path)
    many = sub.add_parser("sweep")
    many.add_argument("--out", type=Path, required=True)
    many.add_argument("--only", choices=("pipe", "duct"))
    many.add_argument("--fidelity", type=int)
    many.add_argument("--wall-model", default="off", choices=("auto", "off", "spalding"))
    many.add_argument("--closures", help="comma-separated closures, run at every fidelity")
    many.add_argument("--no-water", action="store_true")
    many.add_argument("--solve-model", default="", help="the solve's model, for closure auto")
    table = sub.add_parser("report")
    table.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    if args.command == "report":
        sys.stdout.write(report(args.file) + "\n")
        return 0
    if args.command == "run":
        spec = Spec(
            args.shape, args.re, args.closure, args.fidelity, args.fluid, args.wall_model,
            length=args.length,
            thermal=not args.no_thermal, warm=args.warm, window=args.window,
            solve_model=args.solve_model,
            warm_start=args.warm_start,
        )  # fmt: skip
        sys.stdout.write(_line(_run(spec, args.out, args.lift_cell_limit)) + "\n")
        return 0
    done = set()
    if args.out.exists():
        done = {_key(json.loads(line)) for line in args.out.read_text("utf-8").splitlines() if line}
    chosen = tuple(args.closures.split(",")) if args.closures else None
    for spec in sweep_specs(
        args.only, args.fidelity, args.wall_model, chosen, not args.no_water, args.solve_model
    ):
        if (
            spec.shape,
            spec.reynolds,
            spec.closure,
            spec.fidelity,
            spec.fluid,
            spec.length,
            spec.thermal,
            spec.wall_model,
            spec.solve_model,
        ) in done:
            continue
        command = [
            sys.executable, "-m", "tests.fast_validation", "run", "--shape", spec.shape,
            "--re", str(spec.reynolds), "--closure", spec.closure, "--fidelity", str(spec.fidelity),
            "--fluid", spec.fluid, "--wall-model", spec.wall_model,
            "--solve-model", spec.solve_model,
            "--out", str(args.out), "--warm", str(spec.warm),
            "--window", str(spec.window),
        ]  # fmt: skip
        if spec.warm_start:
            command.append("--warm-start")
        try:
            subprocess.run(command, check=False, timeout=spec.timeout + 900)
        except subprocess.TimeoutExpired:
            row = {k: getattr(spec, k) for k in KEYS}
            row["error"] = {"code": "timeout", "message": "the run's process was killed"}
            with args.out.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""What a results report contains, as a plain record the renderer turns into a file.

**Why the content is separate from the file**: a report is a set of FACTS - the run, its fields,
its residuals, its monitors - and a writer is one way to print them. Keeping the facts here means a
test can assert what a report says without parsing a document, and a second format needs no second
mapping.

**The order is a reader's**: what was run, the set-up and the mesh, the pictures, then the numbers
and the plots. The pictures are the caller's (the front end draws the saved views and the plots) and
are carried through with their captions, so the report can name them without knowing how they were
made.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ReportField:
    """One field of the run, as a report prints it."""

    name: str
    units: str
    min: float
    max: float


@dataclass(frozen=True)
class ReportImage:
    """A picture for the report, with the sentence that goes under it."""

    caption: str
    #: PNG bytes, exactly as the caller made them.
    data: bytes
    #: `view` (the model) or `plot`: which part of the report it is printed in.
    kind: str = "view"


@dataclass(frozen=True)
class ReportSection:
    """One table of the report. `heads` is empty for a table of names and values."""

    title: str
    heads: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    note: str = ""


@dataclass(frozen=True)
class Report:
    """Everything a results report says, before any file is written."""

    title: str
    project: str
    run: str
    #: The run's state - `done`, `done_unconverged`, or whatever it was.
    state: str
    #: The solver's iterations, and whether it met its target.
    iterations: int
    converged: bool
    fields: tuple[ReportField, ...] = ()
    #: One row per monitor series: the name and its final value, with units.
    monitors: tuple[tuple[str, str], ...] = ()
    images: tuple[ReportImage, ...] = ()
    #: Anything the caller wants printed under the title - a note about the set-up, an author.
    notes: str = ""
    #: Extra key/value lines, in the order given, for facts this record does not name.
    facts: tuple[tuple[str, str], ...] = field(default_factory=tuple)
    #: The set-up, the mesh and the run's numbers, in reading order; an empty one is not printed.
    sections: tuple[ReportSection, ...] = ()


def report_from_run(
    *,
    project: str,
    run_id: str,
    record: Any,
    fields: dict[str, Any],
    residuals: dict[str, Any],
    images: tuple[ReportImage, ...] = (),
    notes: str = "",
) -> Report:
    """Build the report's facts from what the store already answers.

    **Every input is a dict the API already returns**, so a report cannot disagree with the panel:
    the fields come from `run.fields`, the residuals and iterations from `run.residuals`, and the
    state from the run's own record. A report that recomputed any of them would be a second answer
    to a question already answered.
    """
    report_fields = tuple(
        ReportField(
            name=str(f.get("name") or ""),
            units=str(f.get("units") or ""),
            min=float(f.get("min") or 0.0),
            max=float(f.get("max") or 0.0),
        )
        for f in (fields.get("fields") or [])
    )
    # **The count comes from the RUN, not from the residual log.** Measured: the audit's run has 64
    # iterations on its record and an EMPTY residual history, so counting the log's entries reported
    # "Iterations 0" beside a tree saying "converged, 64 iterations". The log says what the residual
    # plot drew; the record says what the solver did.
    counted = getattr(record, "iterations", None)
    from_log = len(residuals.get("iterations") or [])
    iterations = int(counted) if isinstance(counted, int) else from_log
    state = str(getattr(record, "state", "") or "")
    return Report(
        title=f"Results - {run_id}",
        project=project,
        run=run_id,
        state=state,
        iterations=iterations,
        converged=state == "done",
        fields=report_fields,
        monitors=monitor_lines(record),
        images=images,
        notes=notes,
    )


def monitor_lines(record: Any) -> tuple[tuple[str, str], ...]:  # Any: RunRecord
    """The user's monitors of a run as report lines: what it is, its last value and average, and
    which of them ended the run."""
    ended = set(getattr(record, "converged_on", None) or [])
    lines = []
    for m in getattr(record, "user_monitors", None) or []:
        value, average, unit = m.get("value"), m.get("average"), str(m.get("unit") or "")
        if value is None:
            text = "not measured"
        else:
            text = f"{value:.6g} {unit}".strip()
            if average is not None and int(m.get("averaged") or 0) > 1:
                text += f"; average of the last {m['averaged']}: {average:.6g} {unit}".rstrip()
        if m["name"] in ended:
            text += "; the run converged on it"
        lines.append((f"{m['name']} ({m.get('label') or m.get('kind')})", text))
    return tuple(lines)


#: The sections printed before the pictures: what was asked of the solver. The rest is what it gave.
SETUP_SECTIONS = ("Set-up", "Materials", "Boundaries", "Mesh")


def _section(section: ReportSection) -> str:
    """One section as a heading and a table, every cell escaped."""
    from html import escape

    heads = "".join(f"<th>{escape(h)}</th>" for h in section.heads)
    rows = "".join(
        "<tr>"
        + (
            "".join(f"<td>{escape(c)}</td>" for c in r)
            if section.heads
            else f"<th>{escape(r[0])}</th>" + "".join(f"<td>{escape(c)}</td>" for c in r[1:])
        )
        + "</tr>"
        for r in section.rows
    )
    note = f'<p class="note">{escape(section.note)}</p>' if section.note else ""
    head = f"<tr>{heads}</tr>" if heads else ""
    return f"<h2>{escape(section.title)}</h2>{note}<table>{head}{rows}</table>"


def _figures(report: Report, kind: str, title: str) -> list[str]:
    """The report's pictures of one kind under a heading; nothing when there are none."""
    from base64 import b64encode
    from html import escape

    found = [image for image in report.images if image.kind == kind]
    out = [f"<h2>{escape(title)}</h2>"] if found else []
    for image in found:
        encoded = b64encode(image.data).decode("ascii")
        out.append(
            f'<figure><img alt="{escape(image.caption)}" '
            f'src="data:image/png;base64,{encoded}" />'
            f"<figcaption>{escape(image.caption)}</figcaption></figure>"
        )
    return out


def report_html(report: Report) -> str:
    """The report as **one self-contained HTML file**, images inlined as base64.

    **HTML, not PDF**: a PDF needs a renderer dependency the allow-list does not carry, and rule 2
    says a new dependency is a decision rather than an implementation detail. An HTML file opens in
    every browser, prints to PDF from the print dialog, and carries its own images - so it is a
    report a user can send without the project folder.

    **Every value is escaped**, because a project name and a field name are user text, and a report
    is read by people.
    """
    from html import escape

    def row(label: str, value: str) -> str:
        return f"<tr><th>{escape(label)}</th><td>{escape(value)}</td></tr>"

    facts = "".join(
        row(label, value)
        for label, value in (
            ("Project", report.project),
            ("Run", report.run),
            ("State", report.state),
            ("Iterations", str(report.iterations)),
            ("Converged", "yes" if report.converged else "no"),
        )
    )
    body = [f"<h1>{escape(report.title)}</h1>", f"<table>{facts}</table>"]
    if report.notes:
        body.append(f"<p>{escape(report.notes)}</p>")
    body += [_section(s) for s in report.sections if s.rows and s.title in SETUP_SECTIONS]
    body += _figures(report, "view", "Views")
    if report.fields:
        rows = "".join(
            "<tr>"
            f"<td>{escape(f.name)}</td><td>{escape(f.units)}</td>"
            f"<td>{f.min:.6g}</td><td>{f.max:.6g}</td>"
            "</tr>"
            for f in report.fields
        )
        body.append(
            "<h2>Fields</h2><table><tr><th>Field</th><th>Units</th><th>Min</th><th>Max</th></tr>"
            f"{rows}</table>"
        )
    if report.monitors:
        rows = "".join(row(name, value) for name, value in report.monitors)
        body.append(f"<h2>Monitors</h2><table>{rows}</table>")
    body += [_section(s) for s in report.sections if s.rows and s.title not in SETUP_SECTIONS]
    body += _figures(report, "plot", "Plots")
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8" />'
        f"<title>{escape(report.title)}</title>"
        "<style>body{font:14px/1.5 system-ui,sans-serif;margin:2rem auto;"
        "max-width:52rem;color:#111}"
        "table{border-collapse:collapse;margin:1rem 0}th,td{border:1px solid #ccc;padding:4px 8px;"
        "text-align:left}th{background:#f4f4f4}img{max-width:100%}figure{margin:1rem 0}"
        # On paper: a table row and a figure are not cut by a page's end, and a heading stays with
        # what it heads. Backgrounds are left to the browser's own print setting.
        "figcaption{color:#444;margin-top:4px}.note{font-style:italic}"
        "@page{margin:16mm}@media print{body{margin:0;max-width:none}"
        "tr,figure{break-inside:avoid}h2{break-after:avoid}}</style>"
        f"</head><body>{''.join(body)}</body></html>"
    )

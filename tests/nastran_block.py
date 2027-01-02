"""A Nastran bulk data file of a box of hexahedra, written straight from the published entries, in
any of the three ways a line can be written and with any of the comments that carry names."""

from __future__ import annotations

from pathlib import Path


def line(style: str, name: str, *values: object) -> str:
    """One entry in ``small`` or ``large`` fields, or ``free`` (with commas)."""
    words = [f"{v:.6G}" if isinstance(v, float) else str(v) for v in values]
    if style == "free":
        rows = [words[at : at + 8] for at in range(0, len(words), 8)]
        return "\n".join(",".join([name if not n else "+", *row]) for n, row in enumerate(rows))
    width, most = (8, 8) if style == "small" else (16, 4)
    mark = "" if style == "small" else "*"
    rows = [words[at : at + most] for at in range(0, len(words), most)]
    return "\n".join(
        (name + mark if not n else mark).ljust(8) + "".join(w.rjust(width) for w in row)
        for n, row in enumerate(rows)
    )


def comment(tool: str, number: int, card: str, name: str) -> str:
    return {
        "ansa": f"$ANSA_NAME_COMMENT;{number};{card};{name};;NO;NO;NO;NO;",
        "hypermesh": f'$HMNAME COMP{number:>20}"{name}" {number} "{card}" 4',
        "femap": f"$ Femap with NX Nastran Property {number} : {name}",
        "patran": f"$ Elements and Element Properties for region : {name}",
        "": "$",
    }[tool]


def write_block(
    path: Path,
    cells: tuple[int, int, int],
    size: tuple[float, float, float],
    *,
    style: str = "small",
    tool: str = "ansa",
    solid_from: int | None = None,
    prisms: bool = False,
) -> None:
    """``inlet`` at x = 0, ``outlet`` at the other end, ``walls`` round it. Rows from ``solid_from``
    up are ``steel``, with MAT1 where the flow has MAT10. ``prisms`` cuts every cell in two."""
    nx, ny, nz = cells

    def node(i: int, j: int, k: int) -> int:
        return 10 * (1 + i + (nx + 1) * (j + (ny + 1) * k))  # numbered with gaps, as real files are

    out = ["SOL 101", "TITLE = a block, with a title longer than one field", "BEGIN BULK"]
    properties = [(1, "PSOLID", "water", 10), (3, "PSHELL", "inlet", 0)]
    properties += [(4, "PSHELL", "outlet", 0), (5, "PSHELL", "walls", 0)]
    if solid_from is not None:
        properties.insert(1, (2, "PSOLID", "steel", 11))
        out += [line(style, "MAT10", 10, "", 1000.0, 1400.0), line(style, "MAT1", 11, 2.1e11)]
    for number, card, name, material in properties:
        out += [comment(tool, number, card, name), line(style, card, number, material)]
    for k in range(nz + 1):
        for j in range(ny + 1):
            for i in range(nx + 1):
                at = (i * size[0] / nx, j * size[1] / ny, k * size[2] / nz)
                out.append(line(style, "GRID", node(i, j, k), "", *at))
    count = 0

    def element(name: str, owner: int, *ring: int) -> None:
        nonlocal count
        count += 1
        out.append(line(style, name, count, owner, *ring))

    for k in range(nz):
        body = 2 if solid_from is not None and k >= solid_from else 1
        for j in range(ny):
            for i in range(nx):
                low = [node(i, j, k), node(i + 1, j, k), node(i + 1, j + 1, k), node(i, j + 1, k)]
                top = [n + node(0, 0, 1) - node(0, 0, 0) for n in low]
                if prisms:
                    for a, b, c in ((0, 1, 2), (0, 2, 3)):
                        element("CPENTA", body, low[a], low[b], low[c], top[a], top[b], top[c])
                else:
                    element("CHEXA", body, *low, *top)
    for k in range(nz):
        for j in range(ny):
            for i, owner in ((0, 3), (nx, 4)):
                ring = (node(i, j, k), node(i, j + 1, k), node(i, j + 1, k + 1), node(i, j, k + 1))
                element("CQUAD4", owner, *ring)
        for i in range(nx):
            for j in (0, ny):
                ring = (node(i, j, k), node(i + 1, j, k), node(i + 1, j, k + 1), node(i, j, k + 1))
                element("CQUAD4", 5, *ring)
    for j in range(ny):
        for i in range(nx):
            for k in (0, nz):
                ring = (node(i, j, k), node(i + 1, j, k), node(i + 1, j + 1, k), node(i, j + 1, k))
                if prisms:
                    element("CTRIA3", 5, *ring[:3])
                    element("CTRIA3", 5, ring[0], ring[2], ring[3])
                else:
                    element("CQUAD4", 5, *ring)
    path.write_text("\n".join([*out, "ENDDATA"]) + "\n", encoding="ascii")

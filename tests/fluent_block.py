"""A Fluent mesh file of a box of hexahedra, written straight from the published format, so that the
reader is not only tested on files Stokes wrote."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path


def write_block(
    path: Path,
    cells: tuple[int, int, int],
    size: tuple[float, float, float],
    *,
    solid_from: int | None = None,
    shadow: bool = False,
    second_fluid: int | None = None,
) -> None:
    """``inlet`` at x = 0, ``outlet`` at the other end, ``sides`` round it. The rows of cells from
    ``solid_from`` up are the solid ``steel_plate``, on the wall ``contact`` (as two zones, a wall
    and its shadow, with ``shadow``). ``second_fluid`` splits the flow along x into two zones."""
    nx, ny, nz = cells
    low = nz if solid_from is None else solid_from

    def node(i: int, j: int, k: int) -> int:
        return 1 + i + (nx + 1) * (j + (ny + 1) * k)

    def domain(i: int, k: int) -> int:
        if k >= low:
            return 2
        return 1 if second_fluid is not None and i >= second_fluid else 0

    order = sorted(
        ((i, j, k) for k in range(nz) for j in range(ny) for i in range(nx)),
        key=lambda c: domain(c[0], c[2]),
    )
    number = {cell: at + 1 for at, cell in enumerate(order)}
    faces: dict[tuple[str, str], list[tuple[list[int], int, int]]] = defaultdict(list)

    def add(corners: list[int], back: tuple[int, int, int], front: tuple[int, int, int]) -> None:
        """``corners`` turn towards ``front``."""
        a, b = number.get(back, 0), number.get(front, 0)
        if a and b:
            if domain(back[0], back[2]) == domain(front[0], front[2]) or (
                domain(back[0], back[2]) < 2 and domain(front[0], front[2]) < 2
            ):
                faces["interior", "interior-1"].append((corners, b, a))
            elif shadow:
                faces["wall", "contact"].append((corners[::-1], a, 0))
                faces["shadow", "contact-shadow"].append((corners, b, 0))
            else:
                faces["wall", "contact"].append((corners, b, a))
            return
        cell = back if a else front
        zone = ("wall", "sides")
        if back[0] != front[0]:
            if domain(cell[0], cell[2]) < 2:
                zone = ("velocity-inlet", "inlet") if b else ("pressure-outlet", "outlet")
        elif domain(cell[0], cell[2]) == 2 and front[2] == nz:
            zone = ("wall", "heated top")
        # The right hand's thumb points to c0, the cell inside
        faces[zone].append((corners, b, 0) if b else (corners[::-1], a, 0))

    for k in range(nz):
        for j in range(ny):
            for i in range(nx + 1):
                ring = [node(i, j, k), node(i, j + 1, k), node(i, j + 1, k + 1), node(i, j, k + 1)]
                add(ring, (i - 1, j, k), (i, j, k))
    for k in range(nz):
        for j in range(ny + 1):
            for i in range(nx):
                ring = [node(i, j, k), node(i, j, k + 1), node(i + 1, j, k + 1), node(i + 1, j, k)]
                add(ring, (i, j - 1, k), (i, j, k))
    for k in range(nz + 1):
        for j in range(ny):
            for i in range(nx):
                ring = [node(i, j, k), node(i + 1, j, k), node(i + 1, j + 1, k), node(i, j + 1, k)]
                add(ring, (i, j, k - 1), (i, j, k))

    total = sum(len(held) for held in faces.values())
    points = (nx + 1) * (ny + 1) * (nz + 1)
    out = ['(0 "A block (for a test)")', "(2 3)", f"(10 (0 1 {points:x} 0 3))"]
    out.append(f"(10 (1 1 {points:x} 1 3)(")
    for k in range(nz + 1):
        for j in range(ny + 1):
            for i in range(nx + 1):
                at = (i * size[0] / nx, j * size[1] / ny, k * size[2] / nz)
                out.append(" ".join(f"{x:.9e}" for x in at))
    out += ["))", f"(12 (0 1 {len(order):x} 0))"]
    names = [("fluid", "water"), ("fluid", "wake"), ("solid", "steel_plate")]
    begin = 1
    listed = []
    for index, (kind, name) in enumerate(names):
        held = sum(domain(c[0], c[2]) == index for c in order)
        if held:
            out.append(f"(12 ({index + 2} {begin:x} {begin + held - 1:x} 1 4))")
            listed.append(f"(45 ({index + 2} {kind} {name})())")
            begin += held
    out.append(f"(13 (0 1 {total:x} 0))")
    types = {"interior": 2, "wall": 3, "shadow": 8, "velocity-inlet": 10, "pressure-outlet": 5}
    begin = 1
    for zone, ((kind, name), held) in enumerate(faces.items(), start=10):
        out.append(f"(13 ({zone:x} {begin:x} {begin + len(held) - 1:x} {types[kind]:x} 4)(")
        out += [" ".join(f"{x:x}" for x in (*ring, c0, c1)) for ring, c0, c1 in held]
        out.append("))")
        listed.append(f"(45 ({zone} {kind} {name.replace(' ', '-')})())")
        begin += len(held)
    path.write_text("\n".join([*out, *listed]) + "\n", encoding="ascii")

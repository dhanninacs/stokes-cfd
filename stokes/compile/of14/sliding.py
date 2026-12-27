"""A rotor whose mesh turns (ADR-0057 addendum): the case of a `sliding` rotating zone.

The zone's cells turn as one solid body, and its edge slides on the cells round it. OpenFOAM 14
does this with non-conformal coupling (its tutorials `incompressibleFluid/mixerVessel2D` and
`propeller`, from which the files and keywords are taken):

1. `createBaffles` makes the faces at the zone's edge, a face zone of the mesh, into two patches;
2. `splitBaffles` gives each side points of its own, so that one can move;
3. `createNonConformalCouples` couples the two patches wherever they overlap, again at every step.

The three run in the solve's own copy of the mesh, before any decomposition: the mesh Stokes keeps
is not changed, so the same one serves the frozen rotor. What is left of a side that nothing lies
over (a facet's sliver, on a round edge) is a slip wall that moves with its side.

The mesh turns by `constant/dynamicMeshDict`. Its library is loaded by the agent, as every library
is (`stokes_agent.jobs.wants_moving_mesh`); a case file that names one is refused.

Pure functions of the snapshot.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from stokes.compile.errors import CompileInvalid, CompileUnsupported
from stokes.compile.foam import Dict, Entry, Raw, Word, render_file
from stokes.compile.snapshot import PatchCondition, SolveSnapshot
from stokes.compile.zone_case import ZoneCase
from stokes.physics.zones.support import sliding_refusal

#: The patches made of the two sides of the zone's edge.
SIDES = ("slide_inside", "slide_outside")
#: What `createNonConformalCouples` adds, by the group every patch of a constraint type is in.
COUPLED = ("nonConformalCyclic", "nonConformalError")


def zones_of(snap: SolveSnapshot) -> tuple[ZoneCase, ...]:
    return tuple(zone for zone in snap.zones if zone.sliding)


def validate(snap: SolveSnapshot) -> None:
    """Refuse a sliding zone this writer has no case for."""
    fluids = [snap, *(r.fluid for r in snap.regions if r.fluid is not None)]
    found = [zone for fluid in fluids for zone in zones_of(fluid)]
    if not found:
        return

    def refuse(why: str) -> CompileUnsupported:
        return CompileUnsupported(
            f"the zone {found[0].name!r} {why}",
            details={"code": "compile.unsupported", "zone": found[0].name},
        )

    if why := sliding_refusal(snap.engine, transient=snap.transient, several=bool(snap.regions)):
        raise refuse(why)
    if len(found) > 1:
        raise refuse(f"and {found[1].name!r} both slide, and one mesh can turn one of them")
    taken = {p.name for p in snap.patches} & {*SIDES, *COUPLED}
    if taken:
        name = min(taken)
        raise CompileInvalid(
            f"a boundary is called {name!r}, a name the sliding mesh needs: rename it",
            details={"code": "compile.invalid", "patch": name},
        )


def with_sides(snap: SolveSnapshot) -> SolveSnapshot:
    """``snap`` with the patches the coupling makes, so that every field has a value there."""
    if not zones_of(snap):
        return snap
    made = [
        *(
            PatchCondition(name=name, kind="slip_wall", patch_type="patch", moves=True)
            for name in SIDES
        ),
        *(PatchCondition(name=name, kind="cyclic", patch_type=name) for name in COUPLED),
    ]
    return replace(snap, patches=(*snap.patches, *made))


def files(snap: SolveSnapshot) -> dict[str, str]:
    """How the zone turns, and the baffles at its edge."""
    if not (found := zones_of(snap)):
        return {}
    zone = found[0]
    motion = Dict(
        (
            Entry("type", Word("rotatingMotion")),
            Entry("origin", _vector(zone.origin or (0.0, 0.0, 0.0))),
            Entry("axis", _vector(zone.axis or (0.0, 0.0, 1.0))),
            Entry("omega", Raw(f"{float(zone.speed or 0.0)!r} [rad/s]")),
        )
    )
    mover = Dict(
        (
            Entry("type", Word("solidBody")),
            Entry("cellZone", Word(zone.cell_zone)),
            Entry("solidBodyMotionFunction", motion),
        )
    )
    sides = Dict(
        tuple(
            Entry(side, Dict((Entry("name", Word(name)), Entry("type", Word("patch")))))
            for side, name in zip(("owner", "neighbour"), SIDES, strict=True)
        )
    )
    baffles = Dict(
        (
            Entry("type", Word("faceZone")),
            Entry("zoneName", Word(zone.cell_zone)),
            Entry("patches", sides),
        )
    )
    return {
        "constant/dynamicMeshDict": render_file(
            "dynamicMeshDict", Dict((Entry("mover", mover),)), location="constant"
        ),
        "system/createBafflesDict": render_file(
            "createBafflesDict",
            Dict(
                (
                    Entry("internalFacesOnly", Word("true")),
                    Entry("baffles", Dict((Entry("slide", baffles),))),
                )
            ),
            location="system",
        ),
    }


def _vector(values: tuple[float, float, float]) -> Raw:
    return Raw("(" + " ".join(f"{v:.12g}" for v in values) + ")")


def first_steps(snap: SolveSnapshot) -> list[dict[str, Any]]:
    """What cuts the mesh at the zone's edge and couples it again, before anything else."""
    if not zones_of(snap):
        return []
    return [
        {"name": "cutEdge", "argv": ["createBaffles"], "timeout_s": 1800},
        {"name": "splitEdge", "argv": ["splitBaffles"], "timeout_s": 1800},
        {
            "name": "coupleEdge",
            "argv": ["createNonConformalCouples", *SIDES],
            "timeout_s": 1800,
        },
    ]


def solution(base: Dict, snap: SolveSnapshot) -> Dict:
    """`fvSolution` with what a moving mesh needs: the mesh's own flux made to conserve, and the
    fluxes corrected after each move, with their solvers as the tutorials have them."""
    if not zones_of(snap):
        return base
    loose = Dict(
        (
            Entry("solver", Word("GAMG")),
            Entry("smoother", Word("GaussSeidel")),
            Entry("cacheAgglomeration", Word("no")),
            Entry("tolerance", 1e-2),
            Entry("relTol", 0),
        )
    )  # for MeshPhi too, where the tutorials' smoother took 676 sweeps a step and this 5 cycles
    yes, no = Word("yes"), Word("no")

    def fresh(item: Any) -> Any:  # Any: a dictionary entry
        """The pressure's solver; the coupling changes with every step, so it may keep nothing."""
        if isinstance(item, Entry) and item.key in ("p", "pFinal") and isinstance(item.value, Dict):
            return Entry(item.key, Dict((*item.value.items, Entry("cacheAgglomeration", no))))
        return item

    def changed(item: Any) -> Any:  # Any: a dictionary entry
        if not isinstance(item, Entry) or not isinstance(item.value, Dict):
            return item
        held = item.value.items
        if item.key == "solvers":
            more = (Entry('"pcorr.*"', loose), Entry("MeshPhi", loose))
            return Entry(item.key, Dict((*(fresh(i) for i in held), *more)))
        if item.key == "PIMPLE":
            more = (Entry("correctPhi", yes), Entry("correctMeshPhi", yes))
            return Entry(item.key, Dict((*held, *more)))
        return item

    return Dict(tuple(changed(item) for item in base.items))


def moving_wall() -> Dict:
    """A no-slip wall in the zone: it moves as its mesh does."""
    return Dict((Entry("type", Word("movingWallVelocity")), Entry("value", _ZERO)))


def moving_slip() -> Dict:
    """A side of the zone's edge where nothing lies over it."""
    return Dict((Entry("type", Word("movingWallSlipVelocity")), Entry("value", _ZERO)))


_ZERO = Raw("uniform (0 0 0)")

"""The flag allow-list: what may appear after a utility's name (ADR-0024 §1.2, T-202b).

## Why flags need their own list

`ALLOWED_UTILITIES` says *which program* may run. This says **which arguments** it may be given,
and the
distinction matters because an OpenFOAM utility's flags are not switches: several of
them redirect the
run. `-case` points the utility at another directory (so a job could read or write outside its
folder),
`-roots`/`-hostRoots` do the same for the file handler, `-fileHandler` changes how every path in
the case
is interpreted, `-libs` loads a shared library into the process, and `-parallel` starts MPI.
**Each is a
door out of the sandbox**, so they are refused for every utility.

The list is **built from the install's own `-help` output**, captured under
`tests/fixtures/of14/help/`,
not from memory. That is why it is short: the skeleton drives these utilities through a case
directory, so
it needs very few arguments, and a flag that is not needed is a flag that should not be allowed.

## The rule for an argv item after the program name

Every item must be either a listed flag, or the value of a one-argument flag immediately before
it. An unrecognised item is `agent.bad_params` rather than being passed through — so the
boundary is a **closed** list, and a new flag has to be added here deliberately with its reason.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Flags refused for EVERY utility. Each one is a way out of the job folder or into the process.
#:
#: * `-case` — run against a directory the job does not own.
#: * `-roots`, `-hostRoots` — the same for the file handler, and less obviously.
#: * `-fileHandler` — changes how every path in the case is read, which can move the case root.
#: * `-libs` — loads a shared library into the process. Arbitrary code execution by another name.
#: * `-parallel` — starts MPI, which spawns processes the supervisor's group kill must then chase.
FORBIDDEN_FLAGS = frozenset(
    {
        "-case",
        "-libs",
        "-fileHandler",
        "-roots",
        "-hostRoots",
        "-parallel",
    }
)


#: The one positional argument a utility may be given, as a full-match pattern.
#:
#: **Only `polyDualMesh`, and only a number of degrees.** Its usage is
#: `polyDualMesh [OPTIONS] <featureAngle [0-180]>` (the install's `-help`), so the angle cannot be
#: a flag. The pattern admits 0 to 180 with up to three decimals and nothing else - no sign, no
#: exponent, no path - so the positional slot cannot carry anything a flag could not.
POSITIONAL: dict[str, str] = {
    "polyDualMesh": r"(180(\.0{1,3})?|1[0-7][0-9](\.[0-9]{1,3})?|[1-9]?[0-9](\.[0-9]{1,3})?)",
    # **`foamDictionary` edits one file, the boundary list** (the polyhedral mesher's symmetry
    # planes, `stokes.mesh.drivers.cfmesh`): no other path can be named.
    "foamDictionary": r"constant/polyMesh/boundary",
    # **Gmsh runs the case's one script and the converter reads the one mesh it saves** (ADR-0043):
    # both paths are fixed, so neither program can be pointed at another file.
    "gmsh": r"system/domain\.geo",
    "gmshToFoam": r"constant/domain\.msh",
}

#: Utilities whose whole argument list is fixed: the job gives exactly these, in this order, or is
#: refused. **`chemkinToFoam` (ADR-0052)** takes five paths and no flags: the case's three CHEMKIN
#: inputs and the two dictionaries it writes, all inside `constant/`, so it can be pointed at no
#: other file.
PINNED_ARGV: dict[str, tuple[str, ...]] = {
    "chemkinToFoam": (
        "constant/chemkin/chem.inp",
        "constant/chemkin/therm.dat",
        "constant/chemkin/transport",
        "constant/reactions",
        "constant/thermo",
    ),
    # ADR-0022 addendum 2026-12-15: the potential flow a solve starts from, with the inlets'
    # conditions evaluated first; it reads only the case.
    "potentialFoam": ("-initialiseUBCs",),
    # ADR-0059: where each of two fluids is at the start. It reads only the case's own
    # `system/setFieldsDict`, so it is given nothing (`-dict` and `-region` name other files).
    "setFields": (),
    # ADR-0057 addendum: each reads the case's mesh, the first its own dictionary as well.
    "createBaffles": (),
    "splitBaffles": (),
}


_NUM = r"[0-9]{1,9}(\.[0-9]{1,9})?"
_SIGNED = rf"-?{_NUM}"
_NAME = r"[A-Za-z][A-Za-z0-9_]{0,63}"
_SURFACE = r"constant/geometry/domain\.stl"
_NAMES = rf"{_NAME}(,{_NAME}){{0,199}}"
_FILLED = r"constant/geometry/filled\.stl"
#: A boundary of one of several bodies: `body/boundary`.
_OF_BODY = rf"{_NAME}/{_NAME}"
_OF_BODIES = rf"{_OF_BODY}(,{_OF_BODY}){{0,999}}"
#: How a volume is filled (ADR-0072).
_FILL_WITH = (
    r"--with (tetrahedra|hexcore|polyhedra|poly-hexcore|hexahedra)"
    rf"( --layers [0-9]{{1,3}} --first {_NUM} --ratio {_NUM}( --thickness {_NUM})?"
)
_FILL_SIZES = (
    rf" --largest {_NUM} --growth {_NUM} --rows [0-9]{{1,2}} "
    rf"--cores [0-9]{{1,3}} --non-orthogonality {_NUM} --skewness {_NUM}( --filler (gmsh|own))?"
)
_ZONE = rf"{_NAME}=constant/geometry/{_NAME}\.stl"
_POINT = rf"{_SIGNED},{_SIGNED},{_SIGNED}"
_AXIS = r"(1,0,0|0,1,0|0,0,1)"
#: Places with smaller cells, each with its size (#103).
_FINER = (
    rf"( --finer (box:{_POINT},{_POINT}|ball:{_POINT},{_NUM}|cylinder:{_POINT},{_POINT},{_NUM}"
    rf"|near:{_NAME},{_NUM}) {_NUM}){{0,200}}"
)

#: Utilities whose whole argument list must match one of these patterns, joined by single spaces.
#:
#: **StokesMesh's own programs (ADR-0070)**: every path is the job's own case (`.`) or its one
#: joined surface, every other value a plain number or the name of a patch, so neither program can
#: be pointed at another file. The commands that take other cases or write exports are left out.
ARGV_PATTERNS: dict[str, tuple[str, ...]] = {
    # ADR-0022 addendum 2026-12-15: a finished run's fields onto another mesh. The source is the
    # folder the `start_fields` action staged inside this job (`start_fields.SOURCE`), never
    # another path. `nearest` gives each cell the value of the closest one.
    "mapFieldsPar": (r"startFrom -sourceTime latestTime -noLagrangian( -mapMethod nearest)?",),
    # ADR-0057 addendum: the two patches at a rotor's edge, by name.
    "createNonConformalCouples": (rf"{_NAME} {_NAME}",),
    "stokesmesh": (
        r"--version",
        # The mesh check on all cores, in checkMesh's words. It reads the mesh and writes nothing.
        r"check \.( --cores [0-9]{1,3})?( --regions-apart)?",
        # What is wrong with the mesh and where, and ways out of a surface. Both only read.
        r"advise \. --json",
        rf"surface-leak {_SURFACE} --size {_NUM} --inside {_SIGNED},{_SIGNED},{_SIGNED}",
        rf"refill \. --around {_POINT} --radius {_NUM}",
        rf"morph \. --patch {_NAME}( --by {_POINT})?( --scale {_NUM})?( --turn {_AXIS} {_SIGNED})?"
        rf"( --about {_POINT})?",
        rf"split-patch \. --patch {_NAME} --box {_POINT} {_POINT} --name {_NAME}",
        rf"merge-(cells|points) \. --near {_POINT}",
        rf"move-point \. --near {_POINT} --by {_POINT}",
        rf"improve \. --non-orthogonality {_NUM} --skewness {_NUM}( --join)?",
        r"convert \. --(standard-shapes|tetrahedra|all-hex)",
        rf"convert \. --hex-core --walls {_NAME}(,{_NAME}){{0,199}} "
        r"--rows [0-9]{1,2} --layers [0-9]{1,2}",
        rf"sweep-prepare {_SURFACE} -o constant/geometry/ribbon\.stl --size {_NUM}( --thin)?"
        r"( --direction (1,0,0|0,1,0|0,0,1))?",
        rf"sweep-finish \. --surface {_SURFACE} (--layers [0-9]{{1,5}}|--size {_NUM}) "
        rf"--ratio {_NUM} --both-ends( --walls {_NAME}(,{_NAME}){{0,199}})?( --flat {_NAME})?",
        rf"blocks \. --surface {_SURFACE} --size {_NUM}( --first {_NUM} --ratio {_NUM})?"
        rf"( --along {_NUM})?( --walls {_NAME}(,{_NAME}){{0,199}})?"
        rf"( --symmetry {_NAME}(,{_NAME}){{0,199}})?"
        rf"( --zones {_ZONE}(,{_ZONE}){{0,199}})? --most [0-9]{{1,12}}",
        rf"cut-plane \. --point {_POINT} --normal {_AXIS} --box {_POINT} {_POINT} "
        rf"--(wall|name) {_NAME}",
        rf"zone-from-patch \. --patch {_NAME} --name {_NAME}",
        rf"open-faces \. --zone {_NAME} --patches {_NAME} --type wall",
        rf"repeat \. --count [0-9]{{1,3}}( --by {_POINT})?"
        rf"( --turn {_AXIS} {_SIGNED} --about {_POINT})?",
        rf"insert \. --mesh {_NAME} --region --outer {_NAME}"
        rf"( --turn {_AXIS} {_SIGNED} --about {_POINT})?( --by {_POINT})?",
        r"multiply \. --levels [1-3] --ascii",
        rf"reflect \. --normal {_AXIS} --about {_POINT}",
        rf"extrude \. --patch {_NAME} --thickness {_NUM} --layers [0-9]{{1,4}} --ratio {_NUM}",
        rf"fit-check \. --surface {_SURFACE} --angle {_NUM} --within {_NUM}( --stop)?",
        rf"pair-sides \. --patches {_NAME},{_NAME}",
        rf"(region-(start|store)|layers-(start|finish)) \. --name {_NAME}",
        rf"surface-pinch {_SURFACE} -o {_SURFACE} --size {_NUM} --angle {_NUM}",
        rf"surface-clean {_SURFACE} -o {_SURFACE} --merge {_NUM}( --holes {_NUM})?"
        rf"( --pieces {_NUM})?",
        rf"surface-align {_SURFACE} -o constant/geometry/aligned\.stl --patch {_NAME}",
        r"align-back \. --surface constant/geometry/aligned\.stl",
        rf"bodies \.( --body {_NAME} (cartesianMesh|tetMesh|pMesh)){{2,64}} --cores [0-9]{{1,3}}"
        rf"( --mark {_NUM})?( --improve {_NUM} {_NUM})?",
        rf"share \. --regions {_NAME}(,{_NAME}){{1,63}} --angle {_NUM} "
        rf"--non-orthogonality {_NUM} --skewness {_NUM}",
        rf"couple \. --regions {_NAME}(,{_NAME}){{1,63}}",
        rf"surface-remesh {_SURFACE} -o {_SURFACE} --length {_NUM} --angle {_NUM}",
        # ADR-0072: a surface mesh made of it, and the volume filled from that.
        rf"surface-remesh {_SURFACE} -o {_FILLED} --length {_NUM} --angle {_NUM}"
        rf"( --bend {_NUM} --shortest {_NUM})?"
        rf"( --growth {_NUM}( --on {_NAME} {_NUM}){{0,200}}{_FINER})?",
        rf"surface-remesh {_SURFACE} -o {_FILLED} --length {_NUM} --angle {_NUM} --quads",
        rf"surface-check {_FILLED}",
        rf"fill \. --surface {_FILLED}( --walls {_NAMES})?( --symmetry {_NAMES})?"
        rf"( --cover unassigned)?( --only-surface| {_FILL_WITH}( --bare {_NAMES})?)?"
        rf"( --square {_NAMES})?{_FINER}{_FILL_SIZES})",
        # The same for bodies that share their faces.
        rf"fill-bodies \. --regions {_NAME}(,{_NAME}){{1,63}} --length {_NUM} --angle {_NUM}"
        rf"( --bend {_NUM} --shortest {_NUM})?"
        rf"( --growth {_NUM}( --on {_OF_BODY} {_NUM}){{0,999}}{_FINER})?"
        rf"( --walls {_OF_BODIES})?( --symmetry {_OF_BODIES})?"
        rf"( --only-surface| {_FILL_WITH}( --bare {_OF_BODIES})?)?{_FILL_SIZES})",
        rf"surface-wrap {_SURFACE} -o {_SURFACE} --size {_NUM} --gap {_NUM} "
        rf"--inside {_SIGNED},{_SIGNED},{_SIGNED}( --box {_POINT} {_POINT})?",
    ),
    "surfaceFeatureEdges": (
        rf"({_SURFACE} constant/geometry/domain|constant/geometry/aligned\.stl "
        rf"constant/geometry/domain|constant/geometry/ribbon\.stl "
        rf"constant/geometry/ribbon)\.fms -angle {_NUM}"
        rf"( -smooth {_NAME}(,{_NAME}){{0,199}})?( -shortest {_NUM})?",
    ),
}


@dataclass(frozen=True)
class FlagSpec:
    """One permitted flag.

    ``arity`` is 0 for a switch and 1 for a flag that takes a value. ``pattern`` restricts that
    value: a flag whose value names a program, a solver or a path is only safe if the value is
    checked too — an allow-listed flag with an unchecked value is a hole with a polite name.
    """

    arity: int
    pattern: str | None = None
    why: str = ""


#: What each utility may be given, after its name.
#:
#: **Short on purpose.** The skeleton passes a utility nothing, or one `-solver`, because the case
#: directory is the interface: `cwd` selects the case and the dictionaries say the rest. Every
#: entry here
#: is a thing the e2e plan actually runs — checked against
#: `tests/fixtures/of14/help/<utility>.txt`, which
#: is the install's own output.
ALLOWED_FLAGS: dict[str, dict[str, FlagSpec]] = {
    "decomposePar": {
        "-noFields": FlagSpec(0, why="decompose background mesh before snappy"),
        "-allRegions": FlagSpec(
            0, why="decompose every region of a multi-region case for the coupled solver"
        ),
    },
    "reconstructPar": {
        "-constant": FlagSpec(0, why="reconstruct snappy's constant mesh"),
        "-noFields": FlagSpec(0, why="reconstruct geometry without solution fields"),
        "-allRegions": FlagSpec(0, why="reconstruct every region of a multi-region case"),
    },
    # `blockMesh` needs no arguments: it reads `system/blockMeshDict` from the working directory.
    "blockMesh": {},
    # `checkMesh` likewise, and T-200's inventory shows the skeleton uses none of its quality
    # switches —
    # it parses the log instead (T-208), which is why the thresholds are NOT passed as flags.
    "checkMesh": {},
    # snappy needs `-overwrite` for a re-run that must not stop to ask, which is the one flag
    # the mesh
    # service passes (T-150).
    "snappyHexMesh": {
        "-overwrite": FlagSpec(0, why="replace the mesh instead of refusing to overwrite it"),
    },
    # `surfaceFeatures` reads `system/surfaceFeaturesDict`; no flags.
    "surfaceFeatures": {},
    # The 2D snappy recipe (ADR-0031): reads `system/extrudeMeshDict` and overwrites
    # `constant/polyMesh` by default in OF14, so it needs no flag.
    "extrudeMesh": {},
    # **The cfMesh family reads `system/meshDict` and nothing else** (ADR-0032): measured with
    # `cartesianMesh`, `tetMesh` and `pMesh` on the FoamWin build, none needs an argument.
    "cartesianMesh": {},
    "cartesian2DMesh": {},
    "tetMesh": {},
    "pMesh": {},
    "generateBoundaryLayers": {},
    # `polyDualMesh <featureAngle>`: its one argument is positional (`POSITIONAL` below), and
    # `-overwrite` is "Deprecated option, this is now default behaviour" in the install's `-help`.
    "polyDualMesh": {},
    # cfMesh's `improveSymmetryPlanes` reads `constant/polyMesh` and flattens the `symmetryPlane`
    # patches in place; it needs no argument.
    "improveSymmetryPlanes": {},
    # `renumberMesh` orders the cells for the solver (`stokes.mesh.numbering`); it overwrites
    # `constant/polyMesh` by default, and a mesh job has no fields to carry over.
    "renumberMesh": {"-noFields": FlagSpec(0, why="a mesh job has no fields")},
    # The adjoint of ADR-0038 reads the case it is run in and takes no flag.
    "adjointShapeOptimisationFoam": {},
    # ADR-0041: the open-source adjoint reads the case and its system/adjointDict; no flag.
    "adjointFoam": {},
    # **`foamDictionary` may only set a boundary patch's type to `symmetry` or `wall`**: the file is
    # pinned by `POSITIONAL`, the entry to `entry0/<patch>/type` and the value to the two words.
    # That is the whole of what the polyhedral mesher needs after flattening
    # (`cfmesh.RESTORE_STEP`) and what Gmsh's conversion needs, since `gmshToFoam` writes every
    # patch as `patch` (`gmsh.TYPE_STEP`); any other edit of any other dictionary is refused here.
    "foamDictionary": {
        "-entry": FlagSpec(
            1,
            pattern=r"^entry0/[A-Za-z][A-Za-z0-9_]{0,63}/type$",
            why="the type of one patch in constant/polyMesh/boundary",
        ),
        "-set": FlagSpec(
            1,
            pattern=r"^(symmetry|wall)$",
            why="set a patch to symmetry after flattening, or to wall after gmshToFoam",
        ),
    },
    # **Gmsh** (ADR-0043): `-nopopup` keeps a script error from waiting on a dialog, and `-` means
    # "run the script, then exit". The script is the one positional (`POSITIONAL`).
    "gmsh": {
        "-nopopup": FlagSpec(0, why="never wait on a dialog"),
        "-": FlagSpec(0, why="run the script, then exit"),
    },
    # `gmshToFoam <mesh>`: the mesh file is its one positional, and it needs no flag.
    "gmshToFoam": {},
    # **Multi-region conjugate cases** (ADR-0042). `topoSet` reads `system/topoSetDict` and takes
    # no argument. `splitMeshRegions` is given the two it needs and no other: every cell zone
    # becomes a region, and the cells in none belong to the named one (a plain word, so it
    # cannot be a path).
    # ADR-0057 adds the one region of a multi-region case whose cells it names, a plain word too.
    "topoSet": {
        "-region": FlagSpec(
            1,
            pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$",
            why="the fluid region whose every cell becomes one cell zone (a porous region)",
        ),
    },
    "splitMeshRegions": {
        "-cellZones": FlagSpec(1, pattern=r"^all$", why="one region per cell zone"),
        "-defaultRegion": FlagSpec(
            1,
            pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$",
            why="the region of the cells in no zone: the solid between the fluids",
        ),
    },
    # `foamMultiRun` reads `regionSolvers` from the case's `controlDict`; it needs no argument.
    "foamMultiRun": {},
    # **coupledSimpleFoam takes nothing** (ADR-0044): the case directory is its whole input, and a
    # parallel run (`-parallel`) is a later step with its own reason.
    "coupledSimpleFoam": {},
    # ADR-0049: the GPU build takes one region at most: a conjugate case is solved on its fluid
    # region (`-region <fluid>`), whose `COUPLED/solidRegions` names the solids. A plain word, so
    # it cannot be a path.
    "coupledSimpleFoamAmgX": {
        "-region": FlagSpec(
            1,
            pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$",
            why="the fluid region of a conjugate case",
        ),
    },
    # ADR-0054: gpuSimpleFoam takes nothing; the case directory is its whole input, its coupled
    # mode (`COUPLED` in fvSolution) and a foamMultiRun case included (ADR-0055).
    "gpuSimpleFoam": {},
    # ADR-0061: gpuPimpleFoam, the same: no argument.
    "gpuPimpleFoam": {},
    # ADR-0062: gpuFluidFoam and gpuVoFFoam, the same: no argument.
    "gpuFluidFoam": {},
    "gpuVoFFoam": {},
    # ADR-0062 M4b: gpuSpeciesFoam and gpuAdjointFoam, the same: no argument.
    "gpuSpeciesFoam": {},
    "gpuAdjointFoam": {},
    # **Only the final fields**: the coupled run's monitors are the `controlDict` functions,
    # evaluated once on the last time (`-func`/`-funcs` would let a job name any function object).
    "foamPostProcess": {
        "-latestTime": FlagSpec(0, why="evaluate the monitors on the final fields only"),
        "-region": FlagSpec(
            1,
            pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$",
            why="a conjugate case's monitors are on its fluid region (ADR-0049)",
        ),
        # A force needs the viscous stress, so the solver's own models: one solver name, pinned.
        "-solver": FlagSpec(
            1,
            pattern=r"^incompressibleFluid$",
            why="the forces on walls after a run of an incompressible solver",
        ),
        # ADR-0055: a coupled multi-region case keeps each fluid's monitors in its own file,
        # evaluated after the solve. Only that one file name, in a region's system folder.
        "-dict": FlagSpec(
            1,
            pattern=r"^system/(?:[A-Za-z][A-Za-z0-9_]{0,63}/monitors"
            r"|(?:[A-Za-z][A-Za-z0-9_]{0,63}/)?user_(?:monitors|forces))$",
            why="a fluid region's monitors in a coupled multi-region case (ADR-0055), and the "
            "user's monitors where the solver cannot evaluate them while solving",
        ),
    },
    # **The one flag with a value**, and its value is pinned: `foamRun` cannot run without a
    # solver name, and any solver other than the ones Stokes writes a case for would need a
    # different case. `fluid` is the energy-capable solver of `of14.fluid` (ADR-0027 step 4).
    "foamRun": {
        "-solver": FlagSpec(
            1,
            pattern=r"^(incompressibleFluid|fluid|multicomponentFluid|incompressibleVoF)$",
            why="the solvers Stokes writes a case for (incompressibleFluid, fluid, "
            "multicomponentFluid, incompressibleVoF)",
        ),
    },
}

"""The external-case utility and flag allow-lists (ADR-0029, amending ADR-0024 §1.2; T-305)."""

from __future__ import annotations

import pytest

from stokes_agent import jobs
from stokes_agent.flags import ALLOWED_FLAGS, FORBIDDEN_FLAGS
from stokes_agent.flags_external import (
    EXTERNAL_FLAGS,
    EXTERNAL_UTILITIES,
    ExternalFlagRefused,
    check_external_argv,
)
from stokes_agent.lint_external import ProbedInstall

INSTALL = ProbedInstall.from_lists(
    solver_modules=["incompressibleFluid", "fluid", "multicomponentFluid"],
    utilities=sorted(EXTERNAL_UTILITIES - {"mdFoam"}),
    etc_functions=["patchAverage", "residuals"],
)

ALLOWED = (
    ["foamRun", "-solver", "multicomponentFluid"],
    ["foamRun"],
    ["foamMultiRun"],
    ["foamPostProcess", "-func", "residuals", "-latestTime"],
    ["foamPostProcess", "-func", "patchAverage(patch=inlet, fields=(p U))", "-time", "0:1,5"],
    ["foamPostProcess", "-solver", "fluid", "-region", "fluid_1"],
    ["blockMesh", "-dict", "system/blockMeshDict.extra"],
    ["topoSet", "-dict", "system/topoSetDict.1", "-region", "solid"],
    ["checkMesh", "-allGeometry", "-allTopology", "-writeSets", "-latestTime"],
    ["decomposePar", "-allRegions", "-copyZero", "-force"],
    ["reconstructPar", "-latestTime", "-fields", "(U p alpha.water)"],
    ["reconstructPar", "-noLagrangian"],
    ["reconstructPar", "-newTimes"],
    ["subsetMesh", "c0", "-patch", "hole", "-overwrite"],
    ["subsetMesh", "-noFields"],
    ["transformPoints", "translate=(1 0 0), scale=(2 2 2)"],
    ["foamDictionary", "system/controlDict", "-entry", "startTime", "-value"],
    ["foamDictionary", "constant/physicalProperties", "-entry", "mixture/nu", "-value"],
    ["stitchMesh", "-perfect", "left", "right", "-overwrite"],
    ["icoFoam"],
    ["potentialFoam", "-writep", "-writePhi"],
    ["setFields", "-dict", "system/setFieldsDict"],
    ["setWaves", "-alpha", "alpha.water", "-U", "U", "-gas"],
    ["boxTurb"],
    ["dsmcInitialise"],
    ["mdInitialise"],
)


@pytest.mark.parametrize("argv", ALLOWED, ids=lambda argv: " ".join(argv)[:40])
def test_allowed(argv: list[str]) -> None:
    check_external_argv(argv, INSTALL)


REFUSED = (
    ["foamRun", "-solver", "notInThisInstall"],
    ["foamRun", "-solver", "fluid;x"],
    ["foamRun", "-solver"],
    ["foamRun", "-solver", "../fluid"],
    ["foamPostProcess", "-func", "notInThisInstall"],
    ["foamPostProcess", "-func", "patchAverage(file=/etc/passwd)"],
    ["foamPostProcess", "-func", "patchAverage(x=$HOME)"],
    ["foamPostProcess", "-func", "patchAverage(x=1; #codeStream{})"],
    ["blockMesh", "-dict", "/etc/passwd"],
    ["blockMesh", "-dict", "../outside"],
    ["blockMesh", "-dict", "C:/x"],
    ["blockMesh", "-dict", "constant/geometry/part.obj"],
    ["blockMesh", "-dict", "-case"],
    ["topoSet", "-region", ".."],
    ["setFields", "-dict", "../outside"],
    ["setWaves", "-alpha", "../outside"],
    ["topoSet", "-region", "a/b"],
    ["checkMesh", "-time", "latest;rm"],
    ["subsetMesh", "c0", "extra"],
    ["subsetMesh", "../c0"],
    ["transformPoints", "translate=(1 0 0); x"],
    ["foamDictionary", "system/controlDict", "-set", "startTime=1"],
    ["foamDictionary", "../../etc/passwd", "-value"],
    ["icoFoam", "-foo"],
    ["mdFoam"],  # allow-listed but not in this install
    ["bash", "-c", "x"],
    ["foamToVTK"],
    [],
)


@pytest.mark.parametrize("argv", REFUSED, ids=lambda argv: " ".join(argv)[:40] or "empty")
def test_refused(argv: list[str]) -> None:
    with pytest.raises(ExternalFlagRefused) as caught:
        check_external_argv(argv, INSTALL)
    assert caught.value.code == "agent.bad_params"


@pytest.mark.parametrize("flag", sorted(FORBIDDEN_FLAGS))
@pytest.mark.parametrize("utility", ["foamRun", "snappyHexMesh", "foamPostProcess", "topoSet"])
def test_forbidden_flags_refused_for_every_external_utility(utility: str, flag: str) -> None:
    with pytest.raises(ExternalFlagRefused):
        check_external_argv([utility, flag, "x"], INSTALL)


def test_no_external_flag_list_names_a_forbidden_flag() -> None:
    for utility, flags in EXTERNAL_FLAGS.items():
        assert not set(flags) & FORBIDDEN_FLAGS, utility


def test_current_profile_lists_are_unchanged() -> None:
    current = {
        "blockMesh",
        "checkMesh",
        "snappyHexMesh",
        "surfaceFeatures",
        "foamRun",
        "decomposePar",
        "reconstructPar",
        "extrudeMesh",  # ADR-0031: the 2D snappy recipe
        # ADR-0032: the cfMesh volume fills and the polyhedral dual.
        "cartesianMesh",
        "cartesian2DMesh",  # ADR-0070: a swept body's outline
        "tetMesh",
        "pMesh",
        "polyDualMesh",
        # The polyhedral type's symmetry planes: flatten, then set back to `symmetry`
        # (`foamDictionary` is pinned to that one edit by `flags.py`).
        "improveSymmetryPlanes",
        "foamDictionary",
        "renumberMesh",  # a finished mesh's cells, numbered for the solver; -noFields only
        # ADR-0070: StokesMesh; whole argument lists are matched (`flags.ARGV_PATTERNS`).
        "surfaceFeatureEdges",
        "stokesmesh",
        "generateBoundaryLayers",  # layers in a flow whose walls are shared; no arguments
        # ADR-0038: Foundation 14's adjoint, on a case Stokes wrote; no flags.
        "adjointShapeOptimisationFoam",
        # ADR-0041: the open-source adjoint, for the flow split; no flags.
        "adjointFoam",
        # ADR-0042: a multi-region conjugate case; the split's two arguments are pinned.
        "topoSet",
        "splitMeshRegions",
        "foamMultiRun",
        # ADR-0057 addendum: a sliding mesh; the first two take nothing, the third two patch names.
        "createBaffles",
        "splitBaffles",
        "createNonConformalCouples",
        # ADR-0043: Gmsh on the case's own script and its conversion, each with one pinned path.
        "gmsh",
        "gmshToFoam",
        # ADR-0044: the coupled solver (no arguments) and the monitors after it (-latestTime).
        "coupledSimpleFoam",
        # ADR-0049: its AmgX (GPU) build, also without arguments.
        "coupledSimpleFoamAmgX",
        # ADR-0054: gpuSimpleFoam, the incompressible case on one GPU; no arguments.
        "gpuSimpleFoam",
        # ADR-0061: gpuPimpleFoam, its transient build; no arguments.
        "gpuPimpleFoam",
        # ADR-0062: gpuFluidFoam and gpuVoFFoam, the buoyant and two-phase builds; no arguments.
        "gpuFluidFoam",
        "gpuVoFFoam",
        # ADR-0062 M4b: gpuSpeciesFoam and gpuAdjointFoam, the species and adjoint builds.
        "gpuSpeciesFoam",
        "gpuAdjointFoam",
        "foamPostProcess",
        "chemkinToFoam",  # ADR-0052: the species engine's mechanism conversion
        "potentialFoam",  # ADR-0022 addendum 2026-12-15: a solve's start; arguments pinned
        "mapFieldsPar",
        "setFields",  # ADR-0059: where each of two fluids starts; it takes no argument
    }
    assert current == jobs.ALLOWED_UTILITIES
    solvers = r"^(incompressibleFluid|fluid|multicomponentFluid|incompressibleVoF)$"
    assert ALLOWED_FLAGS["foamRun"]["-solver"].pattern == solvers
    assert ALLOWED_FLAGS["blockMesh"] == {}
    # ADR-0042: `topoSet` runs on a Stokes case too now; ADR-0057 lets it name one region, a word.
    assert set(ALLOWED_FLAGS["topoSet"]) == {"-region"}
    assert ALLOWED_FLAGS["topoSet"]["-region"].pattern == r"^[A-Za-z][A-Za-z0-9_]{0,63}$"
    assert set(ALLOWED_FLAGS["splitMeshRegions"]) == {"-cellZones", "-defaultRegion"}
    assert ALLOWED_FLAGS["splitMeshRegions"]["-cellZones"].pattern == r"^all$"
    assert "-dict" not in ALLOWED_FLAGS["blockMesh"]


@pytest.mark.parametrize(
    "argv",
    [
        ["decomposePar", "-fields", "-copyZero"],
        ["decomposePar", "-cellProc"],
        ["splitMeshRegions", "-cellZones", "all", "-overwrite"],
        ["splitMeshRegions", "-cellZones", "gas solid"],
        ["splitMeshRegions", "-cellZones", "all", "-defaultRegion", "fluid"],
    ],
)
def test_the_forms_the_tutorials_use_are_allowed(argv: list[str]) -> None:
    """Found by the T-317 sweep: OpenFOAM 14's decomposePar -fields is a switch, and
    splitMeshRegions -cellZones takes `all` or zone names."""
    check_external_argv(argv, INSTALL)


@pytest.mark.parametrize(
    "argv",
    [
        ["splitMeshRegions", "-cellZones", "../etc"],
        ["splitMeshRegions", "-cellZones", "$ZONES"],
        ["splitMeshRegions", "-defaultRegion", "a/b"],
    ],
)
def test_zone_and_region_values_stay_plain_names(argv: list[str]) -> None:
    with pytest.raises(ExternalFlagRefused):
        check_external_argv(argv, INSTALL)

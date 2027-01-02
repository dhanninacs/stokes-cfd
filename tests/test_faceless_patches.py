"""Values a sliding mesh's solver leaves for patches without faces, cleared before the read."""

from __future__ import annotations

from pathlib import Path

from stokes_agent.faceless import clear_faceless, faceless_patches

BOUNDARY = """
4
(
    wall { type wall; inGroups List<word> 1(wall); nFaces 2; startFace 10; }
    slide_inside { type patch; nFaces 2; startFace 12; }
    nonConformalCyclic_on_slide_inside
    {
        type            nonConformalCyclic;
        inGroups        List<word> 1(nonConformalCyclic);
        nFaces          0;
        startFace       14;
    }
    nonConformalError_on_slide_inside
    {
        type            nonConformalError;
        nFaces          0;
        startFace       14;
    }
)
"""
FIELD = """FoamFile
{{
    class       {kind};
}}
internalField   nonuniform List<vector>
1
(
(1 2 3)
)
;

boundaryField
{{
    wall
    {{
        type            movingWallVelocity;
        value           nonuniform List<vector>
2
(
(7 7 7)
(8 8 8)
)
;
    }}
    nonConformalError_on_slide_inside
    {{
        type            movingWallSlipVelocity;
        patchType       nonConformalError;
        value           nonuniform List<vector>
3
(
(1 1 1)
(2 2 2)
(3 3 3)
)
;
    }}
}}
"""


def _case(root: Path, *, kind: str = "volVectorField") -> Path:
    (root / "constant" / "polyMesh").mkdir(parents=True)
    (root / "constant" / "polyMesh" / "boundary").write_text(BOUNDARY, encoding="utf-8")
    (root / "0.5").mkdir()
    (root / "0.5" / "U").write_text(FIELD.format(kind=kind), encoding="utf-8")
    return root


def test_only_the_lists_of_patches_without_faces_go(tmp_path: Path) -> None:
    case = _case(tmp_path)
    field = case / "0.5" / "U"
    before, held = field.stat(), field.read_text(encoding="utf-8")
    assert faceless_patches(case) == [
        "nonConformalCyclic_on_slide_inside",
        "nonConformalError_on_slide_inside",
    ]
    assert clear_faceless(case) == 1
    after, text = field.stat(), field.read_text(encoding="utf-8")
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    assert "(3 3 3)" not in text and "value           uniform (0 0 0)" in text
    at = held.index("nonConformalError_on_slide_inside")
    assert text[:at] == held[:at]  # the cells' and the wall's values are not touched
    assert text.rstrip().endswith("}") and text.count(";") == held.count(";")
    assert clear_faceless(case) == 0  # once is enough


def test_a_face_field_and_a_mesh_that_does_not_slide_are_left(tmp_path: Path) -> None:
    fluxes = _case(tmp_path / "a", kind="surfaceVectorField")
    assert clear_faceless(fluxes) == 0
    still = _case(tmp_path / "b")
    boundary = still / "constant" / "polyMesh" / "boundary"
    boundary.write_text(BOUNDARY.replace("nonConformal", "plain"), encoding="utf-8")
    assert clear_faceless(still) == 0
    assert "(3 3 3)" in (still / "0.5" / "U").read_text(encoding="utf-8")

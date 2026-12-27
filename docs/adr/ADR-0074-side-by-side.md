# ADR-0074: Two meshes or two runs side by side, in the app and as a page

**Status:** proposed · 2026-12-27 · (builds on ADR-0026 cuts, ADR-0034 one mesh per mesher, ADR-0056 agents)

## Context

Stokes keeps a mesh of each mesher and every run, and `run.compare` puts their numbers in one table. Seeing why two
numbers differ took switching between them and remembering. The owner asked for the kind of viewer StokesMesh's comparison
pages have, for meshes and for results: two flat cuts, dragged and zoomed together.

## Decision

1. **Flat cuts, not two 3D views.** What a mesh does at a wall and what a field does behind a body are read on a plane, and
   two planes at one scale can be compared point by point. The 3D viewport stays the place for shape.
2. **`compare.cut` gives one form for both**: points on the plane, triangles, the cells' own edges, one value a point. A
   mesh is cut by `mesh.cut` and a run by the slices the Results stage has, so nothing is cut or cached twice.
3. **Never on the session thread.** A cut that is not held answers `cutting`, as `mesh.section` does; the caller asks again.
4. **One colour scale for both sides**, from the values on the two cuts. Two runs whose field has different units are not
   offered that field, and `compare.page` refuses it.
5. **`compare.page` writes one HTML file** for up to eight sources. It loads nothing (its content policy forbids it), so it
   opens without Stokes and without a connection. Names reach it as text only. It is downloaded, never shown on the app's
   own origin, like the report.
6. **One drawing.** `stokes/post/side_by_side.js` is plain WebGL 2 with no library. The front end bundles it and the page
   carries its text, so the two cannot come to differ. Its types are in the `.d.ts` beside it.

## Alternatives

- **Two linked 3D viewports**: twice the scene's memory, and occlusion hides what is compared.
- **Pictures**: nothing can be read from them, and the interesting place is always just outside.
- **The front end's three.js layer for the page**: the page would carry 700 kB of library for two flat pictures.

## Consequences

- A field's difference is read at a place, not drawn as a map: the two meshes share no points. A map would need one of them
  resampled, which adds its own error; it can come later with that error stated.
- The page holds the geometry of the cut. Sending it to somebody sends that.
- A run is shown at its last time, and a mesh of several regions is coloured by region.
- Up to 400,000 cells on a plane, the limit `mesh.cut` already has.

## Addendum, 2026-12-28: cells coloured by what they are

Asked for by the owner, after the pictures on the website. Where a section cuts a mesh, and in Side by side, a mesh of one
region was one flat colour. Now each cell has the colour of its kind: boundary layers red to amber from the wall up, hexahedra
blue, polyhedra green, tetrahedra violet, prisms and pyramids rose; darker or lighter with its size in the Mesh stage. A
legend gives the whole mesh's count of each. Section > Cells changes between kinds and regions; a mesh of several regions
opens with its region colours, and keeps them in Side by side.

- **Worked out by the mesh's host** (`stokes_agent.cell_kinds`), once for each mesh, when first asked (`by_type`): about 25 s for
  two million cells, most of it reading. The plain cut is drawn meanwhile, and stays if the host cannot say the kinds:
  an older agent, or a mesh written in binary.
- **A layer is found by walking off the walls**, since no OpenFOAM file says which cells are in one: prisms, flat against the
  wall, each up to twice as high as the one below. On four meshes with layers it found the layers asked for. Layers whose
  cells are as high as they are wide are not told from the cells above them.

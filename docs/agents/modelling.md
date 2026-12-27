# Modelling a part and running it, for an agent

One call makes a parametric solid with its boundaries. One more changes it. A study solves it over its
dimensions. Commands are run with `stokes_run`; `cad.features` lists every feature type and
`cad.features {"type": "hole"}` the parameters of one.

## 1. Build it

```json
{"command": "cad.build", "params": {
  "parameters": {"L": "200 [mm]", "D": "40 [mm]", "bend": "1.5 * D"},
  "features": [
    {"name": "elbow", "type": "pipe",
     "params": {"path": [[0, 0, 0], ["L", 0, 0], ["L", "L", 0]], "diameter": "D", "bend_radius": "bend"}}
  ],
  "tags": {"inlet": {"at": "x_min"}, "outlet": {"at": "y_max"}, "walls": "rest"}
}}
```

- **Lengths** take a unit in brackets (`"40 [mm]"`), an expression of the parameters (`"D / 2"`), or a
  number in metres.
- **Features run in order.** `on` names the feature a feature works on; left out, it is the one before.
  A sketch (`box`, `cylinder`, `extrude`, `revolve`, ...) works on a body when its params say
  `"combine": "join"`, `"cut"` or `"intersect"`.
- **Faces and edges are picked by rule** in `where`, never by number: `{"at": "z_max"}`,
  `{"at": "z_max", "curve": "circle"}`, `{"along": [0, 0, 1]}`, `{"surface": "cylinder", "largest": 1}`,
  `{"between": [{"at": "x_max"}, {"at": "z_max"}]}`. The rule is looked up again at every rebuild.
- **Tags** hold the boundaries of the finished body; `"rest"` is every face no other tag has.
- `"type": "patch"` marks a profile on a flat face (a heater, a jet, a small inlet) without changing the
  body; tag it with `{"at": ..., "smallest": 1}`.
- `split` with `"keep": "above"` leaves half a model for a symmetry plane; `grid_pattern` with
  `"staggered": true` makes a tube bank; `wing` takes a NACA number.

- **Small features** that only cost cells go in one step: `"type": "remove_faces"` with `"where": {"surface": "cylinder",
  "area_max": "150 [mm^2]"}` takes away every small hole and fillet and closes the faces round them.
- **Small details of a CAD file:** `geometry.details {"part": ..., "limits": {"holes": "2 [mm]", "fillets": "1 [mm]"}}` lists the
  holes, pockets, studs, fillets, chamfers, strips, short edges, hollows and loose bodies with size and place, and the
  sharp places where boundary layers end. Its `do` removes the ones up to those sizes and spares any with a boundary on
  it; add faces to `keep` to spare more. As a feature: `"type": "clean_up"` with the same sizes. What cannot be removed is
  in the report's `left`. Leave `limits` out and one size is suggested from the mesh's cells. Look at what a detail does
  to the flow before it goes: a fillet at an inlet lip or a bleed hole can matter.
- **A sheet without thickness** (an imported mid-surface, a vane): `"type": "thicken"` with `thickness`, and `side`: `both`
  (half on each side, the default), `front` or `back`.
- **A DXF drawing:** `geometry.read_drawing` reads its outline and answers with `next`, the `cad.build` call that pulls it
  into a solid. When the outline does not close, `problem` says where.
- **The fluid inside a part:** `"type": "fluid_volume"` after the last feature fills the space between the
  part's openings. Left out, `where` is every hole in a flat face; give it to choose (`{"at": "z_max",
  "curve": "circle"}`). It tags `opening_1`, `opening_2`, ... and `walls`, and makes the volume the fluid.
  `enclosure` is the air around a part; `remove_faces` takes away a fillet, a hole or a boss.
- **Implicit features** work in the same list: `blend` joins bodies with a rounded seam and `lattice`
  fills one. A filleted or push-pulled body cannot take them, and nothing exact (`fillet`, `hole`) can
  follow them; the error says which.

The answer has `ok`, each feature's bodies with volume and box in SI, and the faces each tag holds.
When a feature fails, `failed` names it, `error` says why, and the ones before it are kept: send the rest
again, corrected. In the app's own server the call answers `started`; `stokes_wait` then waits for
`cad.done` or `cad.failed`.

## 2. Check it, change it

`cad.recipe` reads the model back as the document above. `cad.update` changes it:

```json
{"command": "cad.update", "params": {"parameters": {"D": "50 [mm]"}}}
```

Everything that follows `D` is rebuilt and the tags stay on their faces. If a tagged face no longer
exists, `ok` is false and the error names the tag.

## 3. Its material

`material.library_search` finds one; `material.create` makes your own in one call. Each property is a
quantity, a law, or measured points to fit:

```json
{"command": "material.create", "params": {"name": "gear_oil", "properties": {
  "density": "870 [kg/m**3]",
  "viscosity": {"x": [20, 40, 60, 80, 100], "values": [640, 196, 76, 36.5, 20.3],
                "units": {"x": "degC", "values": "mPa*s"}, "source": "data sheet"}}}}
```

`material.compare_fits` shows how well each form follows the points without changing anything;
`material.fit_data` applies one. Compare `cross_rel_err`, the error on points left out of the fit. **A run
holds each property at the material's `T_ref`** (shear-rate laws are followed), so set `T_ref` near the
temperature the flow runs at.

## 4. Set up and solve

`region.assign` gives the body its fluid, `boundary.assign` each tag its condition (target
`/geometry/tags/inlet`), `mesh.advise` picks the mesher and the cell sizes and says why (`docs/agents/meshing.md`), then `setup.check`,
`mesh.generate`, `run.start` and `results.streams`.

## 5. Sweep it

`study.create {"name": "sweep", "engine": "run"}`, `study.add_variable` with a parameter's name (`"D"`),
`study.add_response` with an expression `study.measures` lists (`"run.pressure_drop"`), `study.generate`,
`study.update`. Each point is a rebuilt body, meshed and solved in a copy; the project is not touched.

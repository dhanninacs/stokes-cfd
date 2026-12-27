# ADR-0073: Small details of a body: found by kind and size, and taken away

**Status:** proposed · 2026-12-27 · (builds on ADR-0021 repairs, ADR-0065 pick rules, ADR-0070 StokesMesh)

## Context

The smallest hole, strip or edge of a CAD model sets the size of the cells round it, and a mesh of a model as it was
drawn can cost ten times what the flow needs. Stokes could heal, sew, unify, drop slivers and remove faces somebody had
picked. It could not say **what there is to remove**, so a person had to find each hole by eye and an agent could not
find it at all.

The public manuals of seven CAD and meshing tools were read on 2026-12-27; none of the tools was run. They agree: **one kind
at a time, up to a size, seen before it goes, with a list to keep.**

## Decision

1. **Finding is a pure function** (`stokes/geometry/details.py`) of what is known of each face and edge. The API, the app
   and the operation use the same one, so what is shown is what goes. The kinds and what their size measures are in its
   docstring. The B-rep check's job reads the facts (`operations/detail_facts.py`), so a body is searched once.
2. **`geometry.details`** answers with the kinds, their counts, sizes and places, and `do`, the call that removes those up
   to the sizes asked about. Without sizes it suggests the mesh's cell size, a tenth of it for what is merged into its
   neighbours, and nothing for hollows and loose bodies.
3. **`clean_up` is an operation** with a size for each kind, 0 being off. It is a step of the model: it runs again when the
   model changes, is undone, and is a `cad.build` feature.
4. **A boundary spares what it is on.** A 2 mm inlet is a small hole too. `do` keeps those faces; `keep` and the rule
   `keep_where` keep others.
5. **One detail that will not go does not stop the rest.** A kind is removed all at once; if that fails or the body comes
   out unsound, in halves, down to one. What is left is reported with its place.
6. **A result is checked, not believed**: valid, as closed as before, as many solids, and a volume that changed by no more
   than the boxes round what went.
7. **Sharp places are told, never removed**: a corner or an edge under 20 degrees is where layers end, and only another
   shape cures it.
8. **Triangle surfaces are cleaned by StokesMesh** (`surface-details`, `surface-clean`; `surface_step: clean`), at the mesh
   step, since such a body has no faces of its own.

## Consequences

- Fillets of free-form surfaces (`other`) are not recognised; those of cylinders, tori and balls are.
- A detail that OCCT cannot close stays. Neighbouring fillets of a variable radius are the usual case.
- Nothing says what a detail does to the flow. The suggested size is about cells, not about physics.
- A body of more than 20,000 faces is not searched.

## Checked

A 100 x 60 x 20 mm plate with one of everything (`tests/test_geometry_details.py`): each kind's removal changes the volume
by the hand-worked figure, and removing them all gives back the plain block, six faces and 120,000 mm³.

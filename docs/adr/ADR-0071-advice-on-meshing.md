# ADR-0071 · Stokes says how to mesh a part

**Status:** proposed · 2026-12-25 · (builds on ADR-0070 and ADR-0032's catalogue)

## Context

ADR-0070 brought the mesh settings to about sixty and the meshers to eight. That is what a commercial mesher offers, and it
is no use to most of the people and agents Stokes is for: they would have to know which of them matter for this part.
The owner asked to keep the essence of Stokes and to design for agents.

## Decision

1. **One command to start from: `mesh.advise`.** It measures the part's own triangles (closed or not, one outline all the
   way through, width of the passages, tightest bend), and answers with a mesher, the few settings that differ from the
   defaults, a sentence for each, the runner-up, and the exact `mesh.configure` call. With `apply` it runs that call.
2. **Each sentence says what was measured and what follows.** A person or an agent can disagree with it, and an agent can
   pass it on.
3. **It never suggests what the host cannot do**, and says what would be better with a program that is missing.
4. **`mesh.quality` ends with `next`**: what to change before solving, why, and the call. Empty means go on.
5. **A mesh that is not the whole part is a warning**, even when every quality check passes. A passage narrower than a cell
   can cut a part in two, and a mesher keeps one piece.
6. **The same two answers are one button each in the app**: Suggest a mesh, and Fix beside a problem. The settings stay under
   Advanced, off.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Better defaults instead of advice | No default suits a lattice and a duct, and a changed default makes stored meshes stale. |
| Let the language model choose the settings | It has not seen the part. Measuring it is cheap, repeatable and the same for a person. |
| Apply the advice without asking | It changes the project; the user or the agent decides. |

## Consequences

- The rules of thumb (14 cells across a passage at medium detail, 15 degrees per cell) are practice, not theorems, and need a
  second person's check. A mesh study says whether a mesh is fine enough; the advice does not claim to.
- Checked on native Windows with a development build of StokesMesh: advise, generate and check gave a mesh that needed
  nothing more for the pipe sample, a duct and a bent pipe. Not checked on a lattice, a leaky part or several bodies.
- `cells` is an order of magnitude: the tests hold it within a factor of eight.

## Addendum (2026-12-27): the finished mesh is asked

`stokesmesh advise` runs right after the mesh check on a host whose agent says it can (`mesh_advice` in its record), whichever
mesher made the mesh and whichever program checked it. The agent reads its JSON; the result keeps two records.

- `meta.problems`: what is wrong, how many, the worst value and its limit, the place and the nearest boundary. One that fails the
  check and sits in one place (200 cells or fewer) carries the call that mends it: `mesh.edit_add` with `mend`, which takes the
  cells round a point out and fills the pocket again (`stokesmesh refill`), before the rest is improved.
- `meta.layers`: the layers of each wall, measured. snappyHexMesh's own table stays where it has one. The heights asked for are
  kept with it, and a first layer over 25 % off is a warning, because y+ goes with it. Found this way on the first try: with 0.1 mm
  asked for in a 10 mm pipe, cfMesh's grid meshers gave 0.079, 0.047 and 0.045 mm; the surface-first mesher gave 0.100.

**Cost**: 7 s for 1.8 million cells on four cores. **Before a wrap**, `surface-leak` names the widest way out of the surface. The
inside point is then the deepest one by true distance, because gaps are covered by a ball of their width that needs room there.

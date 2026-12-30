# ADR-0075: Results are read in a process of their own, and gradients are Stokes' own

**Status:** proposed · 2026-12-30 · (builds on ADR-0014 the geometry worker, ADR-0018 the materials worker, ADR-0026 results)

## Context

After a run on 245,554 poly-hexcore cells the local server answered nobody for about five minutes. The local agent lives in
the server's process and read the results with VTK on a thread. VTK's Python wrappers hold the interpreter's lock for the
whole of a call, so no other thread ran. Measured on a 102,315-cell mesh of the same pipe (VTK 9.6.2):

| Call | Time | Lock held |
|---|---|---|
| open the case | 1.9 s | 1.4 s at once |
| read the latest time | 0.3 s | all of it |
| `vtkGradientFilter` on `U` | 236 s | all of it |

The filter takes 2.6 ms for each polyhedron and 0.008 ms for each hexahedron. It is also wrong on polyhedra: for a field that
is linear in space the median error was about 90 %, and on hexahedra it is exact.

## Decision

1. **Every read of a finished job that needs VTK runs in a reader process** (`stokes_agent.reader_process`; the reads are in
   `stokes_agent.reads`): surfaces, fields, plane and iso cuts, streamlines, vectors, the mesh section, fidelity and exports.
   The agent's own process opens no case with VTK, and a test holds it to that (it loads one VTK module, to say its version).
2. The pattern is the geometry worker's: spawned, frames over a pipe with a size limit, nothing pickled after the start. A
   crash in VTK is the error `agent.reader`, not the end of the agent.
3. **At most two readers**, so a plane can be cut while fields are read. A reader stays for the next read and ends after five
   minutes without one.
4. The agent still checks what a client asks before a reader starts, and still records the artifacts a reader wrote.
5. **Gradients are computed by `stokes_agent.gradient`**, by least squares over the mesh's edges, for every cell shape. It is
   exact for a linear field on any of them and agrees with VTK's on hexahedra.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Only the faster gradient | Opening a case still stops the server for seconds, and longer on larger meshes |
| Only the other process | Vorticity and Q would stay wrong on polyhedra, and results would still take minutes |
| VTK's filter where the mesh has no polyhedra | Two methods for one figure, with a step between them, for no gain in time |
| A Gauss gradient on the cells | Needs the faces and their neighbours put together first, and is not exact on skewed cells |
| The whole local agent in its own process | Larger: jobs, events and shutdown all cross it; the reads are what hold the lock |

## Consequences

- The same job now reads in 22 s with `run.status` answered in 3 to 5 ms (at most 50 ms) meanwhile.
- **Vorticity and Q change on meshes with polyhedra**, where they were wrong. y+ and wall shear stress do not: they come from
  the cells on the wall. A run read earlier keeps its old figures until its fields are read again.
- The first read after a while waits about a second for VTK to load.
- New reads that need VTK go in `stokes_agent.reads`.

"""Body zones (ADR-0057): a heat source, a porous resistance or a rotating frame in one body.

`model` has the node types, `resistance` the two ways to a porous zone's coefficients from data,
`support` which engine and mesher takes which zone, `placement` which body of the tree a zone is
on and whether it is a whole mesh region or a volume inside one. The case they become is written
by `stokes.compile.of14.zones`; the commands are `stokes.api.commands.zones`.

Import rule: the standard library and `stokes.model` at module level, numpy inside functions.
"""

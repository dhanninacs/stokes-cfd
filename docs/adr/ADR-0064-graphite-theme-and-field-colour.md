# ADR-0064 · The dark look is graphite, and a field is coloured per pixel

**Status:** accepted for the palette (the owner's request of 2026-12-22), proposed for the rest · 2026-12-22 ·
replaces the "dark is not re-coloured" rule of `web/DESIGN.md` §2; relies on ADR-0013, ADR-0015 §6


## Context

The owner found the dark appearance dull and generic: near-black navy, translucent panels, a mint gradient with a
glow. `web/DESIGN.md` had frozen it. In the same review, fields were found to be coloured per vertex with the
colours blended over each triangle, so a coarse mesh showed colours the map does not have and bands had saw-tooth
edges; streamlines were paler than the legend; arrows were drawn black; iso-surfaces had no shading.

## Decision

1. **Dark is neutral graphite**: page `#1a1b1d`, panels `#2a2c30` and opaque, wells below the panel they are on,
   one flat accent, the cyan of the logo (`#2cb5dc`; light `#0c87ac`). No gradient, glow or blur on controls.
   The viewport is a lighter studio grey, so dark parts and the dark end of a colour map stay visible.
2. **Colour in the chrome has a job.** Each stage has a hue for its tree icons (`--tone-*`); plots have eight
   series colours. Both are tokens of the public contract (`theme-tokens.md`), added without a version change.
3. **A field's place in the range is interpolated, not its colour.** The tint attribute carries a 16-bit place and
   a table row, marked by alpha 254; the fragment shader reads the colour from one table (`state/fieldLut.ts`),
   whose rows are made by the functions the legend uses.
4. **A lit surface keeps the map's hue**: the colour is only darkened by how far the surface turns from the eye.
5. **With no map chosen, a field gets the map of its quantity** (`autoMap`). A choice holds for every field.
   Saved views and exports record `auto`; an older record without a map stays viridis.
6. **Stokes' own maps are spaced evenly in OKLab** and tested for it: Aurora, Ember, Ocean, Ice-burn, Eclipse.
7. **A smooth legend is labelled at round values** between its exact ends; a banded one at its band edges.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep dark, add a theme | The default is what a new user sees, and it is what the owner asked to change. |
| A float attribute for the field | Every part, batch and face-hiding path carries the RGBA8 tint already; a second attribute costs memory on each vertex of parts that have no field. |
| One material per field | Materials are shared by batches; a uniform per part would break them up. |
| Published diverging maps with a dark middle | Their licence terms were not checked; Eclipse is ours. |

## Consequences

- Values more than half a range outside the colours are held at that distance before they are interpolated, so
  inside one triangle a clipped edge can sit slightly off. The per-vertex colours were clamped at the end itself.
- At most 128 looks are held at once; the one unused for longest is replaced.
- Figures made before this look different: the default map for speed was viridis. Choosing Viridis gives it back.
- A custom theme based on dark keeps its own tokens and takes the new ones for the rest.

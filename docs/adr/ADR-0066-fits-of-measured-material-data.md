# ADR-0066 · A material's properties from a person's own measurements

**Status:** proposed · 2026-12-22 · extends ADR-0018 (materials); relies on ADR-0016 (scipy only in
`stokes.explore`)

## Context

A material could follow a library (CoolProp, Cantera, REFPROP) with a fit, or take values typed by
hand. Measured points could only be entered as a table: nothing fitted a data sheet's viscosities or a
rheometer's flow curve, and no window made a material from scratch. The library fit cannot be reused as
it is: it judges a form by its largest deviation on a dense grid the library fills, and measured points
are few, uneven and scattered. On ten points with 1 % scatter a quartic lies closer to the points than
the straight line they came from.

## Decision

1. **A form is judged on points it was not shown.** Each form is fitted by least squares in relative
   residuals, and again with a tenth of the points left out in turn; the error on those left out ranks
   it (`cross_rel_err`). With few points each is left out alone.
2. **The simplest form that does well is suggested:** the fewest free parameters among those within the
   tolerance (2 %), or within 1.2 times the best. Every other form is listed with its error and can be
   chosen. A fit is never refused for its error; above 5 % the reply says the points deserve a look.
3. **The forms are the catalogue's own laws**, so whatever is fitted can be run: against temperature,
   constants, polynomials, log-polynomials, Sutherland, power laws, Vogel's form of Andrade's law, the
   rational and ideal-gas densities; against shear rate, power law, Casson, Herschel-Bulkley, Cross and
   Carreau. A table through the points is offered and never suggested: it has no error to judge it by.
4. **Nothing is claimed beyond the measurements.** The measured temperatures become the fit's range, so
   the material's check warns outside it, and a law with no limit of its own (a shear power law) is held
   at the ends of the measured rates.
5. **Data are taken as they are printed:** any unit of the property, a kinematic viscosity (the
   material's density turns it into a dynamic one), and a flow curve as shear stresses.
6. **The points stay with the property** (`meta.data`, SI, with where they are from), are drawn on the
   curve, and the deviation shown is always the present method's.
7. **Two commands**, `material.compare_fits` (changes nothing) and `material.fit_data` (one undo step),
   and `material.create` takes every property at once: a value, a law, or points.
8. **The built-in solids state their range.** Constants measured near 300 K are trusted from 273 K to
   373 K; before, a steel wall at 1000 K raised no word. Seven fluids are added by
   `tools/add_fluid_records.py`, which fits CoolProp as the first eleven were.

## Alternatives considered

| Alternative | Why not |
|---|---|
| The highest R² or the smallest residual | Always the form with the most coefficients. |
| An information criterion (AIC, BIC) | Needs a noise model; the error on unseen points reads as a percentage. |
| Reuse the library fit's grid by interpolating the points | Judges the interpolation, and scatter with it. |
| `scipy.optimize` in the materials package | ADR-0016 keeps scipy in `stokes.explore`; the solver is there (`least_squares.py`). |

## Consequences

- A flow curve takes about a second to compare, temperature data less.
- A run still holds each property at `T_ref`, as the material's check says; a fit against temperature
  sets that value and the plots, and laws of the shear rate are followed by the solver.
- An exported material holds the fitted law and not the points.
- To be done: points against temperature and shear rate together, and uncertainties on the points.

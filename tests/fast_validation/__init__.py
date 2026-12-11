"""Fast mode's turbulent preview against published correlations (the plan:
docs/plans/FAST-TURB-1-VALIDATION.md).

``references`` holds the correlations, ``harness`` builds a public pipe or square duct, runs
it through the runner and reduces friction and Nusselt number from cross-sections averaged over a
window, and ``python -m tests.fast_validation`` runs and reports a sweep. Test code only: it
changes nothing in the solver.
"""

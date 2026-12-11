"""Species and reaction mechanisms (ADR-0052): what a reacting gas is made of.

``mechanism`` holds the converted mechanism (species, molar masses, the CHEMKIN text the engine's
``chemkinToFoam`` reads, and the per-species transport) and loads it through the materials worker,
the one process that imports Cantera. ``composition`` parses and checks the text a user types for a
mixture ("CH4: 1" or "O2: 0.233, N2: 0.767") and turns it into mass fractions.

Import rule: the standard library and ``stokes.errors``; ``mechanism`` reaches the worker through
``stokes.physics.materials.worker`` inside its functions. Nothing here imports Cantera.
"""

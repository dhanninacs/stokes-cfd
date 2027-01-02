"""Stokes Cloud as the app sees it: sign in, credit, one machine at a time (ADR-0078).

This is the **client** of `docs/protocol/service-contract.md` and holds nothing of the service
itself. Nothing in it can pay, and nothing in it is secret: anyone may read and change this code, so
every limit is the service's to enforce. Headless; stdlib only; never imports `stokes.api`.
"""

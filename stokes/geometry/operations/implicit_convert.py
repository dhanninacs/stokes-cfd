"""The ``implicit_convert`` operation (ADR-0065 decision 10): a solid as an implicit body.

It is built from a recipe by the worker's implicit job; the builder is in
:mod:`stokes.geometry.operations.implicit`. This module exists so the operation framework finds the
type built (``operations.is_built``)."""

from __future__ import annotations

from stokes.geometry.operations.implicit import run

__all__ = ["run"]

"""The ``to_solid`` operation: a body made with the implicit tools as an exact solid of its own.

Every solid feature converts an implicit body it is given
(:mod:`stokes.geometry.operations.exact_of`); this one does only that, for a pick: an implicit body
has no edges to click, and its solid has. A body that is a solid already comes out as it is.
"""

from __future__ import annotations

from stokes.geometry.errors import OperationInvalid
from stokes.geometry.operations.base import OpContext, OpOutput, OpResult
from stokes.geometry.operations.transform import copy_history


def run(ctx: OpContext) -> OpResult:
    """Each input as a solid; the job has converted them by now."""
    if not ctx.inputs:
        raise OperationInvalid("pick the body to convert")
    outputs = []
    for item in ctx.inputs:
        after = ctx.check(item.shape)
        history = None if item.family == "implicit" else copy_history(item.shape, item.shape)
        outputs.append(OpOutput(item.name, item.shape, history, report={"check_after": after}))
    ctx.progress("solid", 1.0, "converted")
    return OpResult(outputs, report={"check_before": []})

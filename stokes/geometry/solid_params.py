"""The parameters of the solid-modelling operations (ADR-0065), as ``stokes.geometry.model`` puts
them on their node types. A module of their own so that file does not grow with every feature.

Import rule: the standard library and the model schema; ``model`` hands in what it owns (the
sketch's parameters, the validators), so nothing here imports it back.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from stokes.errors import ValidationError

if TYPE_CHECKING:
    from stokes.model.nodes import Node
    from stokes.model.schema import ParamSpec

FULL_TURN = 6.283185307179586
MAX_PATH_POINTS = 200
MEMBERS = '[{"part": <input id>, "faces": [[first, last], ...]}]'

_RULE_HELP = {
    "FACE_TESTS": "An object, or a list of them for several: at (x_min ... z_max, a flat face at "
    "that end), normal [x,y,z] with angle_deg, surface (plane, cylinder, cone, sphere, torus), "
    "radius, area_min, area_max, box {min, max}, largest or smallest n, near [x,y,z] with count, "
    "all. Example: {'at': 'z_max'}.",
    "EDGE_TESTS": "An object, or a list of them for several: at (x_min ... z_max), curve (line, "
    "circle, ellipse, spline), along [x,y,z], radius, length_min, length_max, box {min, max}, "
    "longest or shortest n, near [x,y,z] with count, on (a face rule: edges round those faces), "
    "between (two face rules: edges where they meet), all. Example: {'at': 'z_max', 'curve': "
    "'circle'}.",
}

Validator = Callable[["Node", Any], Any]  # Any: JSON


def validate_path(node: Node, value: Any) -> Any:  # Any: JSON
    """A pipe's ``path`` when written: a list of points, each three numbers (metres) or texts, a
    quantity or an expression of the pipe's own ``dimensions``."""
    good = isinstance(value, list) and len(value) <= MAX_PATH_POINTS
    for point in value if good else ():
        good = (
            good
            and isinstance(point, list | tuple)
            and len(point) == 3
            and all(isinstance(v, int | float | str) and not isinstance(v, bool) for v in point)
        )
    if not good:
        raise ValidationError(
            f"the path of {node.path} must be a list of at most {MAX_PATH_POINTS} points, each "
            "[x, y, z] in metres, or texts that name the pipe's dimensions"
        )
    return value


def _rule_validator(kind: str) -> Validator:
    from stokes.geometry.pick_rules import validate_rule

    def validate(node: Node, value: Any) -> Any:  # Any: JSON
        return validate_rule(value, kind)

    return validate


def solid_specs(
    sketch: tuple[ParamSpec, ...],
    members: Validator,
    members_bytes: int,
    axes: tuple[str, ...],
    directions: tuple[str, ...],
) -> dict[str, tuple[ParamSpec, ...]]:
    """Each operation's own parameters. ``sketch`` is ``implicit_sketch``'s, which a solid sketch
    shares so that the sketcher and the pull handle serve both."""
    from stokes.model.schema import ParamSpec

    def length(name: str, label: str, default: float, doc: str) -> ParamSpec:
        return ParamSpec(
            name, "quantity", label=label, dimension="length", default=default, doc=doc
        )

    def angle(name: str, label: str, default: float, doc: str) -> ParamSpec:
        return ParamSpec(name, "quantity", label=label, dimension="angle", default=default, doc=doc)

    def switch(name: str, label: str, default: bool, doc: str) -> ParamSpec:
        return ParamSpec(name, "bool", label=label, default=default, doc=doc)

    def choice(
        name: str, label: str, choices: tuple[str, ...], doc: str, default: str | None = None
    ) -> ParamSpec:
        first = choices[0] if default is None else default
        return ParamSpec(name, "enum", label=label, choices=choices, default=first, doc=doc)

    def vec(name: str, label: str, doc: str) -> ParamSpec:
        zero = (0.0, 0.0, 0.0)
        return ParamSpec(name, "vector", label=label, dimension="length", default=zero, doc=doc)

    def picked(name: str, label: str, doc: str) -> ParamSpec:
        return ParamSpec(
            name,
            "json",
            label=label,
            default=[],
            max_bytes=members_bytes,
            validate=members,
            doc=doc,
        )

    def by_rule(kind: str) -> ParamSpec:
        help_text = _RULE_HELP["EDGE_TESTS" if kind == "edges" else "FACE_TESTS"]
        words = "faces or edges" if kind == "either" else kind
        return ParamSpec(
            "where",
            "json",
            label="Pick rule",
            default=[],
            max_bytes=64 * 1024,
            validate=_rule_validator(kind),
            doc=f"Which {words}, by what they are instead of by number, looked up again at every "
            f"rebuild; it wins over the list. {help_text}",
        )

    dimensions = next(p for p in sketch if p.name == "dimensions")
    sections = ("circle", "rectangle")
    drawn = tuple(
        ParamSpec(
            p.name,
            p.kind,
            label=p.label,
            choices=(*p.choices, "airfoil"),
            default=p.default,
            doc=p.doc + " airfoil is a NACA four-digit section, its quarter chord at the origin.",
        )
        if p.name == "profile"
        else p
        for p in sketch
    )
    return {
        "solid_sketch": (
            choice(
                "combine",
                "Result",
                ("new", "join", "cut", "intersect", "imprint"),
                "new makes a body of its own; join adds it to the picked bodies; cut takes it "
                "away from them; intersect keeps what of them is inside it; imprint only marks "
                "the profile on the flat face it lies on, a patch for an inlet or a heater.",
            ),
            *drawn,
            ParamSpec(
                "naca",
                "string",
                label="NACA section",
                default="0012",
                doc="Airfoil: the four digits, 0012 (symmetric, 12 % thick) or 2412 (cambered).",
            ),
            length("chord", "Chord", 0.1, "Airfoil: its length from nose to tail."),
            angle("attack", "Angle of attack", 0.0, "Airfoil: how far its nose is raised."),
        ),
        "pipe": (
            ParamSpec(
                "path",
                "json",
                label="Path",
                default=[[0.0, 0.0, 0.0], [0.0, 0.0, 0.1]],
                max_bytes=64 * 1024,
                validate=validate_path,
                doc="The points the centre line runs through, metres: [[x, y, z], ...]. It turns "
                "at each one between the ends. A coordinate may be a text that names one of the "
                "dimensions ('L / 2').",
            ),
            ParamSpec(
                "dimensions",
                dimensions.kind,
                label=dimensions.label,
                doc="The path's driving dimensions, by name (L = 80 mm), each of which may be an "
                "expression of the project's parameters.",
            ),
            length(
                "bend_radius",
                "Bend radius",
                0.0,
                "The centre line's radius at each corner; 0 is a mitred corner.",
            ),
            choice("section", "Section", sections, "circle or rectangle."),
            length("diameter", "Outside diameter", 0.01, "Circle: the outside diameter."),
            length("width", "Width", 0.01, "Rectangle: the outside width."),
            length("height", "Height", 0.01, "Rectangle: the outside height."),
            length("wall", "Wall", 0.0, "The wall thickness of a tube; 0 is solid (the flow)."),
        ),
        "flow_volume": (
            picked(
                "openings",
                "Openings",
                "The openings the fluid passes, as members: flat faces with a hole in them "
                f"({MEMBERS}) or the edges round each one. Empty finds every hole in a flat face.",
            ),
            by_rule("either"),
            switch(
                "all_volumes",
                "Every volume",
                False,
                "Keep each separate space the openings enclose, not only the largest.",
            ),
        ),
        "defeature": (
            picked("faces", "Faces", f"The faces to remove, as members: {MEMBERS}."),
            by_rule("faces"),
            switch("unify", "Unify faces", True, "Unify the faces of the result."),
        ),
        "clean_up": (
            length("holes", "Holes up to", 0.0, "Round holes up to this diameter. 0 is off."),
            length("pockets", "Pockets up to", 0.0, "Recesses in a flat face, across. 0 is off."),
            length("bosses", "Studs up to", 0.0, "What stands on a flat face, across its foot."),
            length("fillets", "Fillets up to", 0.0, "Rounds up to this radius."),
            length("chamfers", "Chamfers up to", 0.0, "Slanted strips up to this width."),
            length("narrow_faces", "Strips up to", 0.0, "Narrow faces up to this width."),
            length("small_faces", "Small faces up to", 0.0, "Faces up to this size across."),
            length("short_edges", "Short edges up to", 0.0, "Edges up to this length."),
            length("voids", "Hollows up to", 0.0, "Closed hollows up to this size across."),
            length("small_bodies", "Loose bodies up to", 0.0, "Solids up to this size across."),
            picked("keep", "Keep", f"Details with one of these faces stay, as members: {MEMBERS}."),
            ParamSpec(
                "keep_where",
                "json",
                label="Keep by rule",
                default=[],
                validate=_rule_validator("faces"),
                doc="Details with a face that this rule picks stay. " + _RULE_HELP["FACE_TESTS"],
            ),
            switch("unify", "Unify faces", True, "Unify the faces of the result."),
        ),
        "coil": (
            length("radius", "Coil radius", 0.02, "The radius of the centre line."),
            length("pitch", "Pitch", 0.01, "How far one turn climbs."),
            ParamSpec(
                "turns",
                "quantity",
                label="Turns",
                dimension="dimensionless",
                default=5.0,
                doc="How many turns; a part of one counts.",
            ),
            length("diameter", "Pipe diameter", 0.005, "The outside diameter of the pipe."),
            length("wall", "Wall", 0.0, "The wall thickness of a tube; 0 is solid (the flow)."),
            choice("axis", "Axis", ("z", "x", "y"), "The axis it winds about."),
            vec("position", "Position", "The centre of its start, on the axis."),
        ),
        "transition": (
            choice("start_section", "Start", sections, "The section it starts with."),
            length("start_width", "Start width", 0.02, "Its diameter, or its width."),
            length("start_height", "Start height", 0.02, "Rectangle: its height."),
            choice("end_section", "End", sections, "The section it ends with.", "rectangle"),
            length("end_width", "End width", 0.03, "Its diameter, or its width."),
            length("end_height", "End height", 0.03, "Rectangle: its height."),
            length("length", "Length", 0.05, "The distance between the two sections."),
            choice("direction", "Direction", directions, "Which way it runs.", "+z"),
            vec("position", "Position", "The centre of the start."),
            vec("shift", "Shift", "How far the end is moved sideways."),
            length("wall", "Wall", 0.0, "The wall thickness; 0 is solid (the flow)."),
        ),
        "edge_blend": (
            choice("kind", "Kind", ("fillet", "chamfer"), "fillet rounds, chamfer bevels."),
            picked(
                "edges",
                "Edges",
                'The edges, as members: [{"part": <input id>, "edges": [[first, last], ...]}].',
            ),
            by_rule("edges"),
            length("size", "Size", 0.001, "Fillet: the radius. Chamfer: the distance cut back."),
        ),
        "hollow": (
            picked("faces", "Open faces", f"The faces left open, as members: {MEMBERS}."),
            by_rule("faces"),
            length("thickness", "Wall", 0.002, "The thickness of the wall."),
            switch("outward", "Wall outside", False, "Put the wall outside the surface."),
        ),
        "thicken": (
            length("thickness", "Thickness", 0.001, "How thick the sheet becomes."),
            choice(
                "side",
                "Side",
                ("both", "front", "back"),
                "both: half on each side; front: where its faces point; back: the other side.",
            ),
        ),
        "push_pull": (
            picked("faces", "Faces", f"The faces to move, as members: {MEMBERS}."),
            by_rule("faces"),
            length(
                "distance",
                "Distance",
                0.001,
                "Along each face's normal: above 0 adds material, below 0 takes it away.",
            ),
        ),
        "hole": (
            choice(
                "kind",
                "Kind",
                ("simple", "counterbore", "countersink"),
                "simple, counterbore (a flat-bottomed recess) or countersink (a conical one).",
            ),
            picked("faces", "Face", f"The one flat face it goes into, as members: {MEMBERS}."),
            by_rule("faces"),
            length("diameter", "Diameter", 0.005, "The diameter of the hole."),
            switch("through", "Through all", True, "Go through everything behind the face."),
            length("depth", "Depth", 0.01, "How deep, when it does not go through."),
            vec("offset", "Offset", "From the centre of the face, along it."),
            length("head_diameter", "Head diameter", 0.01, "The recess at the surface."),
            length("head_depth", "Head depth", 0.003, "Counterbore: how deep the recess is."),
            angle("head_angle", "Head angle", FULL_TURN / 4, "Countersink: the cone's full angle."),
        ),
        "split_solid": (
            choice("normal", "Plane normal", directions, "The normal of the cutting plane.", "+z"),
            vec("position", "Point on plane", "A point the plane goes through."),
            choice(
                "keep",
                "Keep",
                ("both", "below", "above"),
                "both sides as bodies, or one: the half of a case with a symmetry plane.",
            ),
        ),
        "pattern_solid": (
            choice(
                "kind",
                "Kind",
                ("linear", "polar", "grid"),
                "linear along an axis, polar about one, or grid: rows of copies.",
            ),
            choice(
                "axis", "Axis", axes, "The direction of the copies, or the axis they turn about."
            ),
            ParamSpec(
                "count",
                "quantity",
                label="Count",
                dimension="dimensionless",
                default=3,
                integer=True,
                doc="How many copies, the original among them (2 to 200).",
            ),
            length("pitch", "Pitch", 0.02, "Linear and grid: the distance between copies."),
            ParamSpec(
                "rows",
                "quantity",
                label="Rows",
                dimension="dimensionless",
                default=3,
                integer=True,
                doc="Grid: how many rows; count is then the copies in each.",
            ),
            choice("row_axis", "Row direction", ("y", "x", "z"), "Grid: from one row to the next."),
            length("row_pitch", "Row pitch", 0.02, "Grid: the distance between rows."),
            switch("staggered", "Staggered", False, "Grid: move every other row by half a pitch."),
            vec("centre", "Centre", "Polar: a point on the axis."),
            angle("angle", "Angle", FULL_TURN, "Polar: a full turn spaces the copies equally."),
            switch("merge", "One body", False, "Join the copies into one body (they must touch)."),
        ),
    }


_READS: dict[str, tuple[tuple[str, str, dict[str, frozenset[str]]], ...]] = {
    # Each type: (the choice, its default, what each value of it reads)
    "solid_sketch": (
        (
            "profile",
            "rectangle",
            {
                "rectangle": frozenset({"width", "height"}),
                "rounded_rectangle": frozenset({"width", "height", "corner_radius"}),
                "circle": frozenset({"radius"}),
                "slot": frozenset({"radius", "slot_length"}),
                "polygon": frozenset({"radius", "sides"}),
                "custom": frozenset({"dimensions"}),
                "airfoil": frozenset({"chord", "attack"}),
            },
        ),
        (
            "method",
            "extrude",
            {"extrude": frozenset({"depth"}), "revolve": frozenset({"angle", "axis_distance"})},
        ),
        (
            "combine",
            "new",
            {
                "imprint": frozenset(),
                **dict.fromkeys(
                    ("new", "join", "cut", "intersect"),
                    frozenset({"depth", "angle", "axis_distance"}),
                ),
            },
        ),
    ),
    "pipe": (
        (
            "section",
            "circle",
            {"circle": frozenset({"diameter"}), "rectangle": frozenset({"width", "height"})},
        ),
    ),
    "transition": (
        (
            "start_section",
            "circle",
            {"circle": frozenset(), "rectangle": frozenset({"start_height"})},
        ),
        (
            "end_section",
            "rectangle",
            {"circle": frozenset(), "rectangle": frozenset({"end_height"})},
        ),
    ),
    "hole": (
        (
            "kind",
            "simple",
            {
                "simple": frozenset(),
                "counterbore": frozenset({"head_diameter", "head_depth"}),
                "countersink": frozenset({"head_diameter", "head_angle"}),
            },
        ),
        ("through", "True", {"True": frozenset(), "False": frozenset({"depth"})}),
    ),
    "pattern_solid": (
        (
            "kind",
            "linear",
            {
                "linear": frozenset({"pitch"}),
                "polar": frozenset({"centre", "angle"}),
                "grid": frozenset({"pitch", "rows", "row_pitch"}),
            },
        ),
    ),
    "transform": (
        (
            "kind",
            "translate",
            {
                "translate": frozenset({"offset"}),
                "rotate": frozenset({"angle", "centre"}),
                "mirror": frozenset({"centre"}),
                "scale": frozenset({"factor", "centre"}),
            },
        ),
    ),
}


def unread(op_type: str, params: Any) -> frozenset[str]:  # Any: a node's parameter map
    """The dimensions a solid operation holds but does not read as it is set: a circle has no width,
    a through hole no depth. A study is not offered them. Empty for any other type."""
    out: set[str] = set()
    for name, default, kinds in _READS.get(op_type, ()):
        value = params.get(name)
        chosen = kinds.get(default if value is None else str(value))
        if chosen is not None:
            out |= frozenset().union(*kinds.values()) - chosen
    return frozenset(out)

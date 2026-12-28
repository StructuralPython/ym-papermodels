"""
From a `_papermodels` block to a built (and traced) papermodels graph, and from
that to the data the block outputs: the LoadedElement models, the rundown and
the member summary.
"""

from __future__ import annotations

import fnmatch
import json
import pathlib
import re
import warnings
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Optional

from .model import PapermodelsBlock, length, model_units, scale_factor


# --- ymdraw drawings ------------------------------------------------------------------


def _decimal(value, places: int = 4) -> Decimal:
    return Decimal(str(round(float(value), places)))


def drawing_annotations(shapes) -> list:
    """
    papermodels Annotations from ymdraw shapes (ymprint Drawing objects): each
    shape is one annotation, and its Properties ("Legend", "Type: Beam",
    "Rank: 1") are its text, one "Key: value" per line.
    """
    from papermodels.datatypes.annotation import Annotation

    def rgb(color):
        return tuple(_decimal(v) for v in (color or (0, 0, 0)))

    annotations = []
    for i, shape in enumerate(shapes):
        geometry = shape.geometry
        polygon = geometry.geom_type == "Polygon"
        coords = geometry.exterior.coords if polygon else geometry.coords
        text = "\n".join(f"{k.title()}: {v}" if v else k.title() for k, v in shape.properties.items())
        annotations.append(Annotation(
            page=0, object_type="Polygon" if polygon else "Line", text=text,
            vertices=tuple(_decimal(v, 3) for xy in coords for v in xy),
            line_color=rgb(shape.line_color), fill_color=rgb(shape.fill_color),
            line_type=shape.line_type, line_weight=_decimal(shape.line_weight or 0),
            line_opacity=_decimal(shape.line_opacity or 1), fill_opacity=_decimal(shape.fill_opacity or 0),
            matrix=(Decimal(1), Decimal(0), Decimal(0), Decimal(1), Decimal(0), Decimal(0)), local_id=i))
    return annotations


# --- the build ------------------------------------------------------------------------


@dataclass
class Built:
    """A built graph, its loaded elements and, with a rundown, the tracer."""

    graph: Any
    elements: dict  # tag -> LoadedElement (every joist of every array)
    tracer: Any = None
    rundown: dict = field(default_factory=dict)  # tag -> beamz9000 beam / analysis model
    errors: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)  # files read, for live mode


def source_path(block: PapermodelsBlock, base_dir: pathlib.Path) -> Optional[pathlib.Path]:
    name = block.source if isinstance(block.source, str) and not block.source.strip().startswith("$") else None
    return None if name is None else (base_dir / name).resolve()


def occupancies(block: PapermodelsBlock) -> dict[str, dict[str, float]]:
    """
    The pressure of each occupancy per load case, as numbers in force/length²:
    quantities (15 psf, 2.4 kPa, or forallpeople values from a yaml+units file)
    are converted; plain numbers are taken as they are.
    """
    units = model_units(block.units)
    out = {}
    for name, loads in block.loads.items():
        if not isinstance(loads, dict):
            raise ValueError(f"loads.{name} must be a mapping of load case to pressure, e.g. {{D: 15 psf, L: 40 psf}}")
        try:
            converted = units.parse_tree(dict(loads))
        except ValueError as err:
            raise ValueError(f"loads.{name}: {err}") from None
        pressure = f"{block.units.force}/{block.units.length}**2"
        for case, value in dict(loads).items():
            if isinstance(value, str) or type(value).__name__ == "Physical":
                # A quantity must be a pressure, not a line load or a length.
                try:
                    units.number(value, expect=pressure)
                except ValueError:
                    raise ValueError(f"loads.{name}: {case}: {str(value)!r} is not a pressure; "
                                     "write e.g. 15 psf or 0.72 kPa") from None
        out[name] = {case: float(v) for case, v in converted.items()}
    return out


def check_occupancies(graph, loads: dict) -> None:
    """Every occupancy drawn needs loads: without them loadtracer would skip each member it reaches."""
    drawn = sorted({g.occupancy for g in graph.loading_geometries if g.occupancy})
    missing = [o for o in drawn if o not in loads]
    if missing:
        given = ", ".join(sorted(loads)) or "none"
        raise ValueError(
            f"the drawing has occupancy {', '.join(repr(o) for o in missing)}, which `loads` doesn't give "
            f"(it gives {given}); add e.g. loads: {{{missing[0]}: {{D: 15 psf, L: 40 psf}}}}")


def build(block: PapermodelsBlock, base_dir: pathlib.Path) -> Built:
    """Builds the graph from the block's source, spreads the joists, and traces the loads."""
    from papermodels.datatypes.element import create_element_filter
    from papermodels.datatypes.geometry_graph import GeometryGraph
    from papermodels.datatypes.joist_models import JoistArrayModel

    units = block.units
    mu = model_units(units)
    path = source_path(block, base_dir)
    if path is not None and not path.exists():
        raise ValueError(f"the source was not found: {path}")
    loads = occupancies(block) if block.rundown_options is not None else {}
    # papermodels reads quantities itself once it knows the model's units.
    tolerance = block.cantilever_tolerance
    length(tolerance, units.length, units.force)  # a clear error for one that isn't a length
    for i, joists in enumerate(block.joist_settings):
        where = "joists" if len(block.joist_settings) == 1 else f"joists[{i}]"
        for key in ("spacing", "initial_offset"):
            value = getattr(joists, key)
            if _bare_number(value) not in (None, 0):
                raise ValueError(f"{where}.{key}: {value!r} has no unit; write e.g. 16 in, 1.33 ft or 400 mm")
            try:
                number = length(value, units.length, units.force)
            except ValueError:
                raise ValueError(f"{where}.{key}: {value!r} is not a length; write e.g. 16 in, 1.33 ft or 400 mm") from None
            if key == "spacing" and number <= 0:
                raise ValueError(f"{where}.spacing must be more than 0, got {value!r}")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if block.kind == "pdf":
            if block.scale is None:
                raise ValueError("a .pdf source needs `scale`, the drawing's scale on the sheet: "
                                 "e.g. scale: 1/4 in = 1 ft, or scale: 1:50")
            scale = scale_factor(block.scale, "pt", units.length)
            graph = GeometryGraph.from_pdf_file(
                path, block.legend, scale=scale, cantilever_abs_tol=tolerance, suppress_warnings=True, units=mu)
        elif block.kind == "dxf":
            scale = scale_factor(block.scale, units.drawing, units.length)
            layers = {k: {a: str(v) for a, v in attrs.items()} for k, attrs in block.layers.items()}
            graph = GeometryGraph.from_dxf_file(
                path, layers, scale=scale, cantilever_abs_tol=tolerance, suppress_warnings=True, units=mu)
        else:
            if path is not None:
                from ymprint.drawing_geometry import drawing_geometry

                shapes = drawing_geometry(path)
            else:
                shapes = list(block.source)
            scale = scale_factor(block.scale, units.drawing, units.length)
            graph = GeometryGraph.from_annotations(
                drawing_annotations(shapes), block.legend, scale=scale, cantilever_abs_tol=tolerance, units=mu)

        for joists in block.joist_settings:
            prefixes = [m for m in joists.members or [] if not re.search(r"\d", m)]
            tags = [m for m in joists.members or [] if re.search(r"\d", m)]
            graph.assign_collector_behaviour(
                JoistArrayModel,
                create_element_filter(
                    element_types=prefixes or None, tags=tags or None,
                    exclude_tags=[m for m in joists.exclude if re.search(r"\d", m)] or None,
                    exclude_element_types=[m for m in joists.exclude if not re.search(r"\d", m)] or None),
                spacing=joists.spacing, initial_offset=joists.initial_offset,
                joist_at_start=joists.at_start, joist_at_end=joists.at_end,
                min_bearing=joists.min_bearing, suppress_warnings=True)

        if not block.joist_settings:
            # assign_collector_behaviour fills these in; without joists, the graph is used as drawn.
            graph.add_intersection_indexes_below()
            graph.add_intersection_indexes_above()
        elements = graph.create_loaded_elements()
        built = Built(graph=graph, elements=elements, sources=[path] if path else [])

        options = block.rundown_options
        if options is not None:
            check_occupancies(graph, loads)
            from loadtracer.load_tracer import LoadTracer

            tracer = LoadTracer(
                geometry_graph=graph, occupancies=loads, joist_loads=options.joist_loads,
                frame_backend=options.backend, on_error=options.on_error, show_progress=False)
            tracer.execute_analyses()
            built.tracer = tracer
            built.rundown = _plain(tracer.export_models())
            built.errors = {k: str(v) for k, v in (tracer.errors or {}).items()}
    return built


# --- outputs --------------------------------------------------------------------------


def array_of(tag: str) -> str:
    """The joist array a joist belongs to: J0.1-12 -> J0.1 (other tags unchanged)."""
    return tag.rsplit("-", 1)[0] if re.search(r"-\d+$", tag) else tag


def kind(element) -> str:
    """joist, beam, wall or column, from the element's shape and role."""
    if element.geometry.geom_type == "Polygon":
        return "wall" if element.reaction_type == "linear" else "column"
    return "joist" if element.element_type == "collector" else "beam"


def matches(tag: str, patterns: Optional[list[str]]) -> bool:
    return patterns is None or any(fnmatch.fnmatchcase(tag, p) or array_of(tag) == p for p in patterns)


def totals(beam: dict) -> dict[str, float]:
    """The total uniform (or peak) line load per load case of a beamz9000 beam."""
    out: dict[str, float] = {}
    for load in beam.get("loads", []):
        dist = load.get("dist")
        if not dist:
            continue
        w = dist.get("w", max(dist.get("mag1", 0), dist.get("mag2", 0)))
        case = dist.get("case") or "factored"
        out[case] = out.get(case, 0.0) + float(w)
    return out


def representatives(built: Built) -> dict[str, str]:
    """The joist that stands for each array: the most loaded one (the largest trib area without a rundown)."""
    best: dict[str, tuple[float, str]] = {}
    for tag, element in built.elements.items():
        array = array_of(tag)
        if array == tag:
            continue
        if built.rundown.get(tag):
            weight = sum(totals(built.rundown[tag]).values())
        else:
            weight = element.trib_area.area if element.trib_area is not None else 0.0
        if array not in best or weight > best[array][0]:
            best[array] = (weight, tag)
    return {array: tag for array, (_, tag) in best.items()}


def output_members(block: PapermodelsBlock, built: Built) -> dict[str, str]:
    """Output name -> element tag, in graph order, per output.members and output.joists."""
    reps = representatives(built)
    chosen: dict[str, str] = {}
    for tag in built.elements:
        array = array_of(tag)
        if array != tag:  # a joist of an array
            if block.output.joists == "none":
                continue
            if block.output.joists == "representative":
                if reps.get(array) != tag:
                    continue
                name = array
            else:
                name = tag
        else:
            name = tag
        if matches(name, block.output.members) or matches(tag, block.output.members):
            chosen[name] = tag
    return chosen


def _plain(value):
    return json.loads(json.dumps(value, default=float))


def summary_rows(block: PapermodelsBlock, built: Built, members: dict[str, str]) -> list[dict]:
    units = block.units
    rows = []
    for name, tag in members.items():
        element = built.elements[tag]
        model = element.model(block.output.precision)
        attrs = model["element_attributes"]
        below = [array_of(t) for t in attrs["horz_intersects_below"] + attrs["vert_correspondent_below"]]
        above = list(dict.fromkeys(array_of(t) for t in attrs["horz_intersects_above"] + attrs["vert_correspondent_above"]))
        row = {
            "Member": name,
            "Type": kind(element).title(),
            f"Length ({units.length})": attrs["length"] if attrs["length"] != {} else None,
            "Bears on": ", ".join(dict.fromkeys(below)) or "-",
            "Carries": ", ".join(above) or "-",
        }
        beam = built.rundown.get(tag)
        if beam and "spans" in beam:
            row[f"Spans ({units.length})"] = " / ".join(f"{s:.2f}" for s in beam["spans"])
            for case, w in totals(beam).items():
                row[f"{case} ({units.line_load()})"] = round(w, 1)
        rows.append(row)
    return rows


def results(block: PapermodelsBlock, built: Built) -> dict:
    """What the block puts in the document's variables (and, without the objects, in `save`)."""
    members = output_members(block, built)
    precision = block.output.precision
    data = {
        "units": {**block.units.model_dump(), "line_load": block.units.line_load(),
                  "pressure": block.units.pressure()},
        "members": list(members),
        "models": {name: _plain(built.elements[tag].model(precision)) for name, tag in members.items()},
        "summary": summary_rows(block, built, members),
        "representatives": {a: t for a, t in representatives(built).items() if a in members},
    }
    if built.tracer is not None:
        data["rundown"] = {name: built.rundown[tag] for name, tag in members.items() if tag in built.rundown}
        data["errors"] = built.errors
    return data


def _bare_number(value) -> Optional[float]:
    """The number, if 'value' is a number with no unit (16, "16"), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    try:
        return float(str(value).strip())
    except ValueError:
        return None


def save(data: dict, path: pathlib.Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, default=float) + "\n")

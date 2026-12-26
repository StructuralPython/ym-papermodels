"""
The `_papermodels` block for ymprint documents (https://ymprint.structuralpython.com).

    Floor framing:
      - _papermodels_floor:
          drawing: _drawings/floor-framing-01.svg
          joists: {spacing: 16 in}
          loads: {residential: $loads.floor}
          rundown: true
          output: {namespace: floor, save: ../build/floor-models.json}
          show:
            - plot: framing
            - plot: trib_areas
            - table: members
            - beam: FB0.0

The block builds a papermodels GeometryGraph from the drawing, spreads the
drawn joists into arrays, traces the loads down with loadtracer (`rundown`),
puts the LoadedElement models in the variable `floor` (and in the JSON file),
and shows what `show` lists, in order. `_help: _papermodels` lists every key.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import re
from typing import Any, Union

from pydantic import ValidationError
from reportlab.platypus import Spacer
from ymprint.blocks import content_box
from ymprint.errors import BlockError

from . import build as b
from .model import BeamItem, PapermodelsBlock, PlotItem, TableItem

BLOCK_CODE = "_papermodels"

_POINTS = {"pt": 1.0, "in": 72.0, "mm": 72 / 25.4, "cm": 72 / 2.54}
_LENGTH = re.compile(r"^\s*([0-9]*\.?[0-9]+)\s*(pt|in|mm|cm)?\s*$")

# The last build per block, so live mode re-renders a changed caption without rebuilding.
_CACHE: dict[str, tuple[str, b.Built]] = {}


def to_points(value: Union[int, float, str]) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    match = _LENGTH.match(str(value))
    if not match:
        raise ValueError(f"{value!r} is not a length; write e.g. 90 mm, 3.5 in, or a number of points")
    return float(match.group(1)) * _POINTS[match.group(2) or "pt"]


def _fingerprint(block: PapermodelsBlock, base_dir: pathlib.Path) -> str:
    """What the build depends on: the source (and its file's time), units, joists, loads and rundown."""
    path = b.source_path(block, base_dir)
    source = [str(path), path.stat().st_mtime_ns if path and path.exists() else None]
    if path is None:
        source = [repr([(s.geometry.wkt, s.properties) for s in block.drawing])]
    keys = block.model_dump(include={"legend", "units", "scale", "cantilever_tolerance", "joists", "loads", "rundown", "layers"})
    return hashlib.sha1(json.dumps([source, keys], default=str, sort_keys=True).encode()).hexdigest()


def _built(block: PapermodelsBlock, block_key: str, base_dir: pathlib.Path) -> b.Built:
    key = f"{base_dir}:{block_key}"
    fingerprint = _fingerprint(block, base_dir)
    cached = _CACHE.get(key)
    if cached and cached[0] == fingerprint:
        return cached[1]
    built = b.build(block, base_dir)
    _CACHE[key] = (fingerprint, built)
    return built


def papermodels_block(block_key: str, block_value: Any, context: dict) -> list:
    """
    A framing plan, built into papermodels LoadedElement models, with its
    load rundown, plots and tables.

    The block's keys are listed after this text by `_help: _papermodels`.

    SOURCE   One of:
      drawing: a ymdraw drawing (.svg) or a _drawing namespace ($framing)
      pdf:     a PDF with framing markup;  scale: 1/4 in = 1 ft
      dxf:     a DXF;  layers: {S-JOIST: {Type: Joist, Rank: 0}}

    RESULTS IN THE DOCUMENT   In the variable `output.namespace` (default:
    the block's id): units, members, models (each member's
    LoadedElement.model()), summary (the rows of `table: members`),
    representatives, and with a rundown: rundown (each member as a
    beamz9000 beam with its traced loads) and errors. Also graph,
    elements and tracer, the papermodels and loadtracer objects. e.g.
    {{ floor.rundown["FB0.0"].spans }}, {{ floor.summary }} in a _table.

    SHOW   A list; each item is one of:
      - plot: framing | trib_areas | loads
      - table: members | load_path
      - beam: FB0.0
    """
    try:
        block = PapermodelsBlock.model_validate(block_value or {})
        base_dir = pathlib.Path(context.get("base_dir", "."))
        path = b.source_path(block, base_dir)
        if path is not None and "data" in context:
            context["data"].record_file(path)  # live mode re-renders when the drawing changes
        built = _built(block, block_key, base_dir)
        data = b.results(block, built)
        if block.output.save:
            b.save(data, base_dir / block.output.save)
        if block.output.tagged_pdf:
            built.graph.export_tagged_pdf(base_dir / block.output.tagged_pdf)
        namespace = block.output.namespace or _block_id(block_key) or "papermodels"
        if "vars" in context:
            context["vars"][namespace] = {**data, "graph": built.graph, "elements": built.elements, "tracer": built.tracer}
        story: list = []
        for i, item in enumerate(block.show):
            if i:
                story.append(Spacer(1, 10))
            story += _show(item, block, built, data, block_key, namespace, context)
        return story
    except BlockError:
        raise
    except (ValidationError, ValueError, TypeError, KeyError) as err:
        raise BlockError(block_key, f"Block {block_key!r}: {_message(err)}") from err


papermodels_block.ym_schema = PapermodelsBlock


def _show(item, block: PapermodelsBlock, built: b.Built, data: dict, block_key: str, namespace: str, context: dict) -> list:
    from ymprint.blocks.matplotfig_block import convert_matplotfig_block
    from ymprint.blocks.models import FigureParams, TableParams
    from ymprint.blocks.table_block import convert_table_block

    box = content_box(context)
    if isinstance(item, PlotItem):
        from .plots import framing_figure

        fig = framing_figure(built, item, block.units, box["width"] / 72, box["height"] * 0.5 / 72)
        return convert_matplotfig_block(
            block_key, FigureParams(fig=fig, caption=item.caption or "", scale_ratio=item.width_ratio), context)

    if isinstance(item, TableItem):
        if item.table == "members":
            rows = data["summary"]
            if item.members is not None:
                rows = [r for r in rows if b.matches(r["Member"], item.members)]
            # Spans say more than the length once there is a rundown; what a member carries is in load_path.
            default = [c for c in rows[0] if c != "Carries" and not (c.startswith("Length") and any(k.startswith("Spans") for k in rows[0]))] if rows else None
            columns = item.columns or default
        else:
            rows = [{"Member": r["Member"], "Type": r["Type"], "Carries": r["Carries"], "Bears on": r["Bears on"]}
                    for r in data["summary"] if item.members is None or b.matches(r["Member"], item.members)]
            columns = item.columns
        number = re.compile(r"\((plf|klf|psf|ft|m|in|mm|lb|kip|kN.*)\)$")
        formats = {c: "{:,.1f}" if "plf" in c or "klf" in c else "{:,.2f}" for c in (columns or []) if number.search(c) and not c.startswith("Spans")}
        story = convert_table_block(
            block_key, TableParams(data=rows, columns=columns, format=formats, caption=item.caption), context)
        return [_fit(f, box["width"] * item.width_ratio) for f in story]

    if isinstance(item, BeamItem):
        from beamz9000.ymprint import beam_block

        tag = data["representatives"].get(item.beam, item.beam)
        if tag not in built.elements:
            raise ValueError(f"show: no member {item.beam!r}; the members are {', '.join(data['members'])}")
        use_rundown = item.loads == "rundown" or (item.loads == "auto" and built.tracer is not None)
        if use_rundown:
            if built.tracer is None:
                raise ValueError(f"show: beam {item.beam}: loads: rundown needs `rundown: true`")
            beam = built.tracer.to_beamz(tag, source_labels=True)
            if item.results:
                beam["results"] = {"diagrams": [r for r in item.results if r != "reactions"],
                                   "reactions": "reactions" in item.results}
        else:
            beam = built.elements[tag].to_beamz()
        beam = json.loads(json.dumps(beam, default=float))
        value = {"beam": {"id": item.beam, **beam}, "width_ratio": item.width_ratio,
                 "namespace": f"{namespace}_{re.sub(r'[^A-Za-z0-9]', '_', item.beam)}"}
        if item.caption:
            value["caption"] = item.caption
        if item.height is not None:
            value["height"] = item.height
        return beam_block(f"_beam_{item.beam}", value, context)
    return []


def _fit(flowable, width: float):
    """A table no wider than 'width': its columns share it in proportion to their natural widths."""
    from reportlab.platypus import Table

    if isinstance(flowable, Table):
        natural, _ = flowable.wrap(10_000, 10_000)
        if natural > width:
            widths = [w * width / natural for w in flowable._colWidths]
            flowable._argW = flowable._colWidths = widths
    return flowable


def register(app, code: str = BLOCK_CODE, *, override: bool = False) -> None:
    """Adds the `_papermodels` block (or 'code') to a ymprint application."""
    app.register_block(code, papermodels_block, override=override)


def _block_id(block_key: str):
    from ymprint import parse_block_key

    parsed = parse_block_key(block_key)
    return parsed[1] if parsed else None


def _message(err: Exception) -> str:
    if isinstance(err, ValidationError):
        return "; ".join(
            (f"{'.'.join(str(p) for p in e['loc'])}: " if e["loc"] else "") + e["msg"].removeprefix("Value error, ")
            for e in err.errors())
    return str(err)

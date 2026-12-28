"""
The `_papermodels` block for ymprint documents (https://ymprint.structuralpython.com).

    Floor framing:
      - _papermodels_floor:
          source: _drawings/floor-framing-01.svg
          joists: {spacing: 16 in}
          loads: {residential: {D: 15 psf, L: 40 psf}}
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
        source = [repr([(s.geometry.wkt, s.properties) for s in block.source])]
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


def _warn_outside(block_key: str, key: str, target: pathlib.Path, context: dict) -> None:
    """Warns the author when 'target' is outside the project folder."""
    from ymprint.blocks import warn_author
    root = pathlib.Path(context.get("project_root") or context.get("base_dir", ".")).resolve()
    if not target.resolve().is_relative_to(root):
        warn_author(context, f"{block_key}: {key} writes {target.resolve()}, outside the project "
                    f"folder {root}; the document won't carry it if the project is moved or shared")


def papermodels_block(block_key: str, block_value: Any, context: dict) -> list:
    """
    A framing plan, built into papermodels LoadedElement models, with its
    load rundown, plots and tables.

    The block's keys are listed after this text by `_help: _papermodels`.

    SOURCE   source: the framing plan; its kind is read from the extension:
      .svg  a ymdraw drawing (or a _drawing namespace, $framing)
      .pdf  framing markup;  scale: 1/4 in = 1 ft
      .dxf  framing on layers;  layers: {S-JOIST: {Type: Joist, Rank: 0}}

    UNITS   Lengths and loads may carry units (16 in, 1 1/2 in, 15 psf,
      2.4 kPa), read with forallpeople by papermodels.units.

    RESULTS IN THE DOCUMENT   In the variable `output.namespace` (default:
    the block's id): units, members, models (each member's
    LoadedElement.model()), summary (the rows of `table: members`),
    representatives, and with a rundown: rundown (each member as a
    beamz9000 beam with its traced loads) and errors. Also graph,
    elements and tracer, the papermodels and loadtracer objects. e.g.
    {{ floor.rundown["FB0.0"].spans }}, {{ floor.summary }} in a _table.

    SHOW   A list; each item is one of:
      - plot: framing | trib_areas | loads;  pages: [1, 2, 4:8]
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
            target = base_dir / block.output.save
            _warn_outside(block_key, "output.save", target, context)
            b.save(data, target)
        if block.output.tagged_pdf:
            built.graph.export_tagged_pdf(base_dir / block.output.tagged_pdf)
        namespace = block.output.namespace or _block_id(block_key) or "papermodels"
        if "vars" in context:
            context["vars"][namespace] = {**data, "graph": built.graph, "elements": built.elements, "tracer": built.tracer}
        story: list = []
        if built.errors:
            story += _errors_note(block_key, built.errors, context)
        for i, item in enumerate(block.show):
            if i or built.errors:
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
        from .model import page_numbers
        from .plots import framing_figure, page_count, planes, sheet_figure

        path = b.source_path(block, pathlib.Path(context.get("base_dir", ".")))
        has_pages = planes(built)
        count = page_count(path) if block.kind == "pdf" else max(
            (p + 1 for p in has_pages if isinstance(p, int)), default=1)
        pages = page_numbers(item.pages, count) or [p + 1 for p in has_pages if isinstance(p, int)]
        on_sheet = item.sheet if item.sheet is not None else (block.kind == "pdf" and item.plot == "framing")
        if on_sheet and item.plot != "framing":
            raise ValueError("show: sheet: true draws the framing over the PDF page; it can't show "
                             f"{item.plot} (the plan of them is drawn without the sheet)")
        width, height = box["width"] * item.width_ratio / 72, box["height"] * 0.5 / 72
        story: list = []
        for n, page in enumerate(pages):
            caption = item.caption or ""
            if len(pages) > 1:
                caption = f"{caption} (page {page})" if caption else f"Page {page}"
            if n:
                story.append(Spacer(1, 8))
            if on_sheet:
                fig, view, legend_frac = sheet_figure(built, item, path, page, width, height)
                story += _on_sheet(block_key, fig, view, legend_frac, path, page, caption, context)
            else:
                fig = framing_figure(built, item, block.units, width, height, plane=page - 1)
                story += convert_matplotfig_block(
                    block_key, FigureParams(fig=fig, caption=caption, scale_ratio=1.0), context)
        return story

    if isinstance(item, TableItem):
        if item.table == "members":
            rows = data["summary"]
            if item.members is not None:
                rows = [r for r in rows if b.matches(r["Member"], item.members)]
            # Every column any row has (a member that carries nothing has no load columns).
            keys = list(dict.fromkeys(k for r in rows for k in r))
            rows = [{k: r.get(k, "-") for k in keys} for r in rows]
            # Spans say more than the length once there is a rundown; what a member carries is in load_path.
            default = [c for c in keys if c != "Carries" and not (c.startswith("Length") and any(k.startswith("Spans") for k in keys))] if rows else None
            columns = item.columns or default
        else:
            rows = [{"Member": r["Member"], "Type": r["Type"], "Carries": r["Carries"], "Bears on": r["Bears on"]}
                    for r in data["summary"] if item.members is None or b.matches(r["Member"], item.members)]
            columns = item.columns
        number = re.compile(r"\((plf|klf|psf|ft|m|in|mm|lb|kip|kN.*)\)$")
        formats = {c: "{:,.1f}" if "plf" in c or "klf" in c else "{:,.2f}" for c in (columns or []) if number.search(c) and not c.startswith("Spans")}
        # Numbers formatted here, so a member without a value can show "-".
        rows = [{k: formats[k].format(v) if k in formats and isinstance(v, (int, float)) else v for k, v in r.items()}
                for r in rows]
        story = convert_table_block(
            block_key, TableParams(data=rows, columns=columns, caption=item.caption), context)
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


def _errors_note(block_key: str, errors: dict, context: dict) -> list:
    """
    With `on_error: collect`, the members loadtracer couldn't analyse, printed
    above the block's output: their loads are missing from it, so the page says so.
    """
    from html import escape

    from reportlab.lib.colors import HexColor
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from ymprint.blocks import blockstyles, warn_author

    members = sorted({re.sub(r"-\d+$", "", m) for m in errors})
    first = next(iter(errors.values()))
    text = (f"Rundown incomplete: loadtracer could not analyse {len(errors)} member(s) "
            f"({', '.join(members)}); their loads, and the loads they pass on, are missing below. "
            f"First error: {first}")
    warn_author(context, f"{block_key}: {text}")
    body = blockstyles.get_text_styles(blockstyles.block_scale(context))["admonition_danger_body"]
    style = ParagraphStyle("pm_error", parent=body, textColor=HexColor("#a61b1b"), borderColor=HexColor("#a61b1b"),
                           borderWidth=0.75, borderPadding=5, backColor=HexColor("#fdf0f0"))
    return [Spacer(1, 4), Paragraph(escape(text), style=style), Spacer(1, 4)]


def _on_sheet(block_key: str, fig, view, legend_frac: float, pdf, page: int, caption: str, context: dict) -> list:
    """
    'fig' (the markup and tags, transparent) over 'view' of the PDF's page,
    printed as vectors: the page is placed under the figure once the document
    is built, the way a ymdraw drawing's PDF underlay is.
    """
    from reportlab.platypus import Flowable, Paragraph, Table
    from ymprint.blocks import blockstyles
    from ymprint.blocks.image_block import _underlaid
    from ymprint.blocks.matplotfig_block import figure_drawing, figure_svg
    from ymprint.pdf_underlay import Underlay

    drawing, why = figure_drawing(figure_svg(fig))
    if drawing is None:
        raise ValueError(f"the plan of page {page} can't be drawn as vectors: {why}")
    w_in, h_in = fig.get_size_inches()
    width, height = w_in * 72, h_in * 72
    drawing.scale(width / drawing.width, height / drawing.height)
    drawing.width, drawing.height = width, height
    plan_h = height * (1 - legend_frac)

    class Plan(Flowable):
        """The part of the figure over the page: its rect is where the page view goes."""

        def __init__(self):
            super().__init__()
            self.width, self.height = width, plan_h

        def wrap(self, aW, aH):
            return self.width, self.height

        def drawOn(self, canv, x, y, _sW=0):
            # The whole figure (legend under the plan) is drawn from below the plan.
            drawing.drawOn(canv, x, y - (height - plan_h))

    if "data" in context:
        context["data"].record_file(pdf)
    plan = _underlaid(Plan(), Underlay(pdf=pathlib.Path(pdf), page=page, view=tuple(view)), context)
    legend = Spacer(1, height - plan_h)
    style = blockstyles.get_text_styles(blockstyles.block_scale(context)).get("image_caption")
    rows = [[plan], [legend]] + ([[Paragraph(caption, style=style)]] if caption else [])
    table = Table(rows, colWidths=[width])
    table.setStyle([("LEFTPADDING", (0, 0), (-1, 1), 0), ("RIGHTPADDING", (0, 0), (-1, 1), 0),
                    ("TOPPADDING", (0, 0), (-1, 1), 0), ("BOTTOMPADDING", (0, 0), (-1, 1), 0)])
    return [table]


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

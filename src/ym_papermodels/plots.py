"""
Framing plans for the page: members by type, tags, trib areas and area loads,
drawn with matplotlib in the document's own quiet style rather than papermodels'
exploratory plot.
"""

from __future__ import annotations

from typing import Optional

from matplotlib.figure import Figure
from matplotlib.patches import Patch, Polygon as MplPolygon
from matplotlib.lines import Line2D
from shapely.geometry import LineString, Polygon
from shapely.ops import substring, unary_union

from .build import Built, array_of, kind, matches
from .model import PlotItem, Units

INK = "#1d2730"
WALL = "#c9cdd1"
COLUMN = "#3b4650"
BEAM = "#1f5f99"
JOIST = "#8a949c"
ACCENT = "#d9822b"
LOAD = "#5b8c5a"
# Trib areas, one colour per member: distinct at low opacity on white.
TRIB = ["#1f5f99", "#d9822b", "#5b8c5a", "#8e5ea2", "#c0504d", "#4b9fa8"]


def _polygon(ax, geom, **kw):
    for g in getattr(geom, "geoms", [geom]):
        if g.geom_type == "Polygon" and not g.is_empty:
            ax.add_patch(MplPolygon(list(g.exterior.coords), closed=True, **kw))


def _line(ax, geom, **kw):
    for g in getattr(geom, "geoms", [geom]):
        if g.geom_type == "LineString":
            x, y = g.xy
            ax.plot(x, y, solid_capstyle="butt", **kw)


def member_trib(built: Built, tag: str) -> Optional[Polygon]:
    """
    The area a member carries: its own trib area, or for a member the joists
    bear on, the part of each joist's trib strip between the member and
    halfway to the joist's next support (or the joist's end).
    """
    element = built.elements.get(tag)
    if element is not None and element.trib_area is not None:
        return element.trib_area
    pieces = []
    for joist_tag, joist in built.elements.items():
        if joist.trib_area is None or joist.geometry.geom_type != "LineString":
            continue
        supports = {}
        for inter in joist.intersections_below or []:
            supports[inter.other_tag] = joist.geometry.project(inter.intersecting_region.centroid)
        if tag not in supports:
            continue
        stations = sorted(supports.values())
        here = supports[tag]
        i = stations.index(here)
        start = (stations[i - 1] + here) / 2 if i > 0 else 0.0
        end = (here + stations[i + 1]) / 2 if i < len(stations) - 1 else joist.geometry.length
        if end - start <= 0:
            continue
        band = substring(joist.geometry, start, end).buffer(1e4, cap_style="flat")
        pieces.append(joist.trib_area.intersection(band))
    return unary_union(pieces) if pieces else None


def framing_figure(built: Built, item: PlotItem, units: Units, width_in: float, max_height_in: float) -> Figure:
    elements = [e for e in built.elements.values() if e.plane_id == item.plane]
    drawn = {}  # one element per drawn member (joist arrays collapse to the drawn joist)
    for node in built.graph.nodes:
        element = built.graph.nodes[node]["element"]
        if element.plane_id == item.plane:
            drawn[node] = element
    bounds = unary_union([e.geometry for e in drawn.values()]).bounds
    w, h = bounds[2] - bounds[0], bounds[3] - bounds[1]
    pad = 0.04 * max(w, h)
    legend_in = 0.35 if item.legend else 0.0
    plan_height = min(width_in * (h + 2 * pad) / (w + 2 * pad), max_height_in - legend_in)
    if item.height is not None:
        from .block import to_points

        plan_height = to_points(item.height) / 72 - legend_in
    fig = Figure(figsize=(width_in, plan_height + legend_in))
    ax = fig.add_axes((0, legend_in / (plan_height + legend_in), 1, plan_height / (plan_height + legend_in)))
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.set_xlim(bounds[0] - pad, bounds[2] + pad)
    ax.set_ylim(bounds[1] - pad, bounds[3] + pad)
    highlight = set(item.highlight)
    keys = []

    if item.plot == "loads":
        for i, lg in enumerate(built.graph.loading_geometries or []):
            if lg.plane_id != item.plane:
                continue
            _polygon(ax, lg.geometry, facecolor=LOAD, alpha=0.12, edgecolor=LOAD, lw=0.8, zorder=0)
            c = lg.geometry.representative_point()
            ax.text(c.x, c.y, str(lg.occupancy).title(), color=LOAD, fontsize=7, ha="center", va="center",
                    zorder=6, bbox=dict(boxstyle="round,pad=0.25", fc="white", ec="none", alpha=0.85))
        keys.append(Patch(facecolor=LOAD, alpha=0.25, edgecolor=LOAD, label="Area load"))

    if item.plot == "trib_areas":
        names = [n for n in drawn if kind(drawn[n]) == "beam"] if item.members is None else [
            t for t in list(dict.fromkeys([array_of(t) for t in built.elements] + list(drawn)))
            if matches(t, item.members)]
        for i, name in enumerate(names):
            tag = name
            if tag not in built.elements:  # an array: its representative joist, drawn in the accent colour
                from .build import representatives

                tag = representatives(built).get(name, name)
                if tag in built.elements:
                    _line(ax, built.elements[tag].geometry, color=ACCENT, lw=1.4, zorder=6)
            area = member_trib(built, tag)
            if area is None:
                continue
            colour = TRIB[i % len(TRIB)]
            _polygon(ax, area, facecolor=colour, alpha=0.22, edgecolor=colour, lw=0.9, zorder=1)
            keys.append(Patch(facecolor=colour, alpha=0.35, edgecolor=colour,
                              label=f"{name}: {area.area:,.0f} {units.length}²"))

    # Walls and columns
    for tag, e in drawn.items():
        k = kind(e)
        if k == "wall":
            _polygon(ax, e.geometry, facecolor=WALL, edgecolor=INK, lw=0.5, zorder=2)
        elif k == "column":
            _polygon(ax, e.geometry, facecolor=ACCENT if tag in highlight else COLUMN, edgecolor=INK, lw=0.5, zorder=5)
    # Joists
    for tag, e in drawn.items():
        if kind(e) != "joist":
            continue
        lines = [s.geometry for s in (e.subelements or [])] if item.joists == "all" and e.subelements else [e.geometry]
        colour = ACCENT if tag in highlight else JOIST
        for g in lines:
            _line(ax, g, color=colour, lw=0.5, zorder=3)
        if item.joists == "all" and e.subelements:
            _line(ax, e.geometry, color=colour, lw=1.1, zorder=3)  # the joist as drawn
    # Beams
    for tag, e in drawn.items():
        if kind(e) == "beam":
            _line(ax, e.geometry, color=ACCENT if tag in highlight else BEAM, lw=2.4, zorder=4)

    if item.tags:
        for tag, e in drawn.items():
            if item.tags is not True and tag not in item.tags:
                continue
            k = kind(e)
            if k == "wall":
                p = e.geometry.centroid
            elif k == "column":
                c = e.geometry.centroid
                p = type(c)(c.x + 0.012 * w, c.y + 0.012 * w)
            else:
                p = e.geometry.interpolate(0.5 if k == "joist" else 0.62, normalized=True)
            ha = "left" if k == "column" else "center"
            ax.text(p.x, p.y, tag, fontsize=6.5 if k == "column" else 7, ha=ha, va="bottom" if k == "column" else "center",
                    color=ACCENT if tag in highlight else BEAM if k == "beam" else INK, fontweight="bold" if k in ("beam", "joist") else "normal",
                    zorder=7, bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.9))

    if item.legend:
        present = {kind(e) for e in drawn.values()}
        base = [
            ("beam", Line2D([], [], color=BEAM, lw=2.4, label="Beam")),
            ("joist", Line2D([], [], color=JOIST, lw=0.8, label=f"Joist array ({'every joist' if item.joists == 'all' else 'as drawn'})")),
            ("wall", Patch(facecolor=WALL, edgecolor=INK, lw=0.5, label="Bearing wall")),
            ("column", Patch(facecolor=COLUMN, edgecolor=INK, lw=0.5, label="Column")),
        ]
        handles = [h for k, h in base if k in present] + keys
        fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0), ncol=min(len(handles), 3),
                   frameon=False, fontsize=7, handlelength=1.6, columnspacing=1.4, borderaxespad=0.1)
    return fig

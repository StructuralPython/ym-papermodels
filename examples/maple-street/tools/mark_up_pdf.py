"""
Marks up the architect's A-101 with the framing from the ymdraw drawing that
was traced over it (notes/_drawings/floor-framing-01.svg), as PDF annotations
papermodels reads: each shape becomes a Line or Polygon markup, its legend
properties ("Legend", "Type: Floor Beam", "Rank: 1") as the markup's text.

    python tools/mark_up_pdf.py   # writes drawings/A-101 Framing Markup.pdf

The drawing is at 1:64 in inches (1.5 SVG px per inch) and its underlay image
covers the page view [78.92, 124.89, 962.31, 743.26] (points, top-left
origin) at 0.75 pt per px; the first shape (the outline, 0,0 to 384,432 in)
is at SVG (8, 8).
"""

import pathlib

import pymupdf as mu
from ymprint.drawing_geometry import read_geometry

HERE = pathlib.Path(__file__).resolve().parent.parent
SVG = HERE / "notes" / "_drawings" / "floor-framing-01.svg"
PDF = HERE / "drawings" / "A-101 Main Floor Plan.pdf"
OUT = HERE / "drawings" / "A-101 Framing Markup.pdf"

PX_PER_IN = 1.5
ORIGIN_SVG = (8.0, 8.0)  # the outline's top-left corner, world (0, 432)
TOP_IN = 432.0
IMAGE_XY = (-113.43923076923073, -30.810256410256414)
VIEW_XY = (78.92, 124.89)
PT_PER_PX = (962.31 - 78.92) / 1177.8519685039369


def to_page(x: float, y: float) -> mu.Point:
    """World inches (y up) to page points (top-left origin)."""
    sx = ORIGIN_SVG[0] + PX_PER_IN * x
    sy = ORIGIN_SVG[1] + PX_PER_IN * (TOP_IN - y)
    return mu.Point(VIEW_XY[0] + (sx - IMAGE_XY[0]) * PT_PER_PX, VIEW_XY[1] + (sy - IMAGE_XY[1]) * PT_PER_PX)


def rgb(hex_colour):
    if not hex_colour or hex_colour == "transparent":
        return None
    h = hex_colour.lstrip("#")
    return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))


def main() -> None:
    shapes = read_geometry(SVG)["shapes"]
    doc = mu.open(PDF)
    page = doc[0]
    count = 0
    for s in shapes:
        props = s.get("properties") or {}  # legend entries have them; members match one by look
        text = "\n".join(f"{k.title()}: {v}" if v else k.title() for k, v in props.items())
        pts = [to_page(x, y) for x, y in s["points"]]
        closed = s["type"] == "polygon"
        # papermodels reads a markup's kind from its subject, as Bluebeam writes it.
        if closed:
            annot, subject = page.add_polygon_annot(pts), "Polygon"
        elif len(pts) == 2:
            annot, subject = page.add_line_annot(pts[0], pts[1]), "Line"
        else:
            annot, subject = page.add_polyline_annot(pts), "PolyLine"
        annot.set_colors(stroke=rgb(s.get("line_color")) or (0, 0, 0), fill=rgb(s.get("fill_color")) if closed else None)
        annot.set_border(width=float(s.get("line_weight") or 0.35) * 72 / 25.4)
        annot.set_opacity(float(s.get("opacity") or 1))
        annot.set_info(content=text, title="ym-papermodels example", subject=subject)
        annot.update()
        count += 1
    doc.save(OUT, garbage=3, deflate=True)
    print(f"{count} markups -> {OUT.relative_to(HERE)}")


if __name__ == "__main__":
    main()

"""
The YAML datamodel of the `_papermodels` block (a prototype).

A block reads a framing plan, builds a papermodels GeometryGraph from it,
lays out the joist arrays, optionally traces the loads down with loadtracer,
and then:

- puts the LoadedElement models (and the rundown) in a document variable,
- saves them to a JSON file, if asked,
- shows any of: a framing plan, a trib-area plan, a member table and the
  beam diagram of a member, in the order listed under `show`.

    _papermodels_floor:
      drawing: _drawings/floor-framing-01.svg
      joists: {spacing: 16 in}
      loads: {residential: $loads.floor}
      rundown: true
      output: {namespace: floor, save: ../build/floor-models.json}
      show:
        - plot: framing
        - table: members
        - beam: FB0.0
"""

from __future__ import annotations

import re
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, field_validator, model_validator

# --- lengths ---------------------------------------------------------------------------

#: Inches per unit.
INCHES = {"pt": Fraction(1, 72), "in": Fraction(1), "ft": Fraction(12),
          "mm": Fraction(10, 254), "cm": Fraction(100, 254), "m": Fraction(10000, 254)}
LengthUnit = Literal["pt", "in", "ft", "mm", "cm", "m"]

_NUMBER = r"[0-9]*\.?[0-9]+(?:/[0-9]+)?"
_LENGTH = re.compile(rf"^\s*({_NUMBER})\s*(pt|in|ft|mm|cm|m)?\s*$")
# "1/4 in = 1 ft", "3/16in=1ft", "1:50", "1 : 96"
_SCALE_EQ = re.compile(rf"^\s*({_NUMBER})\s*(pt|in|mm|cm)\s*=\s*({_NUMBER})\s*(in|ft|mm|cm|m)\s*$")
_SCALE_RATIO = re.compile(rf"^\s*1\s*:\s*({_NUMBER})\s*$")

LENGTH_SCHEMA = {
    "type": ["number", "string"],
    "pattern": _LENGTH.pattern,
    "patternErrorMessage": "A length: e.g. 16 in, 1.33 ft, 400 mm, or a number in the model's length unit.",
}


def length(value: Union[int, float, str], unit: str) -> float:
    """'value' in 'unit': a plain number is already in it; or "16 in", "400 mm", "1/2 in"."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    match = _LENGTH.match(str(value))
    if not match:
        raise ValueError(f"{value!r} is not a length; write e.g. 16 in, 1.33 ft or 400 mm")
    number = Fraction(match.group(1))
    return float(number * INCHES[match.group(2) or unit] / INCHES[unit])


def scale_factor(scale: Union[int, float, str, None], drawing: str, model: str) -> Decimal:
    """
    The factor from drawing units to model units.

    - None: the drawing is to scale (ymdraw drawings are, in `drawing` units);
    - a number: the factor itself;
    - "1/4 in = 1 ft": a paper scale (the drawing is a PDF, in points);
    - "1:50": a ratio (the drawing is a PDF, in points).
    """
    unit = INCHES[drawing] / INCHES[model]
    if scale is None:
        return Decimal(unit.numerator) / Decimal(unit.denominator)
    if isinstance(scale, (int, float)) and not isinstance(scale, bool):
        return Decimal(str(scale))
    if (m := _SCALE_EQ.match(scale)):
        paper = Fraction(m.group(1)) * INCHES[m.group(2)]
        real = Fraction(m.group(3)) * INCHES[m.group(4)]
        factor = unit * real / paper
    elif (m := _SCALE_RATIO.match(scale)):
        factor = unit * Fraction(m.group(1))
    else:
        raise ValueError(f"{scale!r} is not a scale; write e.g. 1/4 in = 1 ft, 1:50, or a number")
    return Decimal(factor.numerator) / Decimal(factor.denominator)


# --- the parts of a block --------------------------------------------------------------


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)


class Units(_Model):
    """Units of the drawing, and of the numbers the block reads and writes."""

    drawing: LengthUnit = Field(
        "in", description="The drawing's unit: in for a ymdraw drawing (drawn to scale in inches), "
        "pt for a PDF or DXF read with a paper `scale`.")
    length: LengthUnit = Field("ft", description="Lengths in the models, the plots and the tables.")
    force: str = Field(
        "lb", description="The force unit the loads are in. A label only: loads are plain numbers, "
        "taken as given, so pressures are force/length² and line loads force/length.")

    def line_load(self) -> str:
        return {("lb", "ft"): "plf", ("kip", "ft"): "klf"}.get((self.force, self.length), f"{self.force}/{self.length}")

    def pressure(self) -> str:
        return {("lb", "ft"): "psf", ("kip", "ft"): "ksf", ("kN", "m"): "kPa"}.get(
            (self.force, self.length), f"{self.force}/{self.length}²")


class Joists(_Model):
    """
    How a drawn joist becomes an array of joists (papermodels' JoistArrayModel):
    every collector the filter takes is spread at `spacing` across the region
    its supports share.
    """

    members: Optional[list[str]] = Field(
        None, description="The collectors to spread, by tag prefix (J) or tag (J0.1). Default: all.")
    exclude: list[str] = Field(default_factory=list, description="Collectors to leave as drawn, by tag prefix or tag.")
    spacing: Annotated[Union[float, str], WithJsonSchema(LENGTH_SCHEMA)] = Field(
        description="Centre to centre, e.g. 16 in or 400 mm.")
    initial_offset: Annotated[Union[float, str], WithJsonSchema(LENGTH_SCHEMA)] = Field(
        0, description="From the start of the array to the first joist.")
    at_start: bool = Field(True, description="A joist at the start of the array.")
    at_end: bool = Field(True, description="A joist at the end of the array.")
    min_bearing: Annotated[Union[float, str], WithJsonSchema(LENGTH_SCHEMA)] = Field(
        0.001, description="A joist bears on a support it overlaps by at least this.")


class Rundown(_Model):
    """Options for tracing the loads down through the members, with loadtracer."""

    joist_loads: Literal["distributed", "point"] = Field(
        "distributed", description="distributed: each joist array loads its supports as one line load "
        "(uniform, or a polyline that follows the joist reactions). point: one point load per joist.")
    backend: Literal["pynite", "pycba"] = Field("pynite", description="The library that analyses each member.")
    on_error: Literal["raise", "collect"] = Field(
        "collect", description="collect: a member that can't be analysed is listed in the results' "
        "`errors` and the rundown goes on. raise: the block fails.")


class Output(_Model):
    """Where the models go."""

    namespace: Optional[str] = Field(
        None, description="The document variable the results go in. Default: the block's id "
        "(floor for _papermodels_floor), else `papermodels`.")
    save: Optional[str] = Field(
        None, description="A JSON file for the models, relative to the document, e.g. "
        "../build/floor-models.json. Written on every render.")
    members: Optional[list[str]] = Field(
        None, description="The members to output, as tags or patterns: [FB*, J0.1-*]. Default: all.")
    joists: Literal["all", "representative", "none"] = Field(
        "representative", description="all: every joist of every array. representative: the "
        "most heavily loaded joist of each array, named after the array (J0.1). none: no joists.")
    precision: int = Field(3, ge=0, le=8, description="Decimal places in the models.")
    tagged_pdf: Optional[str] = Field(
        None, description="With `pdf`: a copy of the PDF with each member's tag added to its markup.")


# --- what to show ----------------------------------------------------------------------

Tags = Union[bool, list[str]]


class _Shown(_Model):
    caption: Optional[str] = Field(None, description="Text under it.")
    width_ratio: float = Field(1.0, gt=0, le=1, description="Its width, as a fraction of the content width.")


class PlotItem(_Shown):
    """A plan of the framing, drawn from the graph."""

    plot: Literal["framing", "trib_areas", "loads"] = Field(
        description="framing: the members and their tags. trib_areas: the framing, with the trib area "
        "of each member in `members`. loads: the framing over the area loads.")
    plane: int = Field(0, description="The plane (page of the drawing) to plot.")
    tags: Tags = Field(True, description="Label the members: true, false, or the tags to label.")
    members: Optional[list[str]] = Field(
        None, description="trib_areas: the members whose trib areas to fill, as tags or patterns. "
        "Default: every transfer member (beams, girders).")
    highlight: list[str] = Field(default_factory=list, description="Members to draw in the accent colour.")
    joists: Literal["all", "drawn"] = Field(
        "all", description="all: every joist of each array. drawn: only the joist as drawn.")
    legend: bool = Field(True, description="A key to the member types under the plan.")
    height: Optional[Annotated[Union[float, str], WithJsonSchema({"type": ["number", "string"]})]] = Field(
        None, description="e.g. 90 mm or 3.5 in. Default: the plan's shape, at most half the page.")


class TableItem(_Shown):
    """A table of the members."""

    table: Literal["members", "load_path"] = Field(
        description="members: one row per output member: type, length, spans, supports and, with a "
        "rundown, the total line load per load case. load_path: what each member carries and bears on.")
    columns: Optional[list[str]] = Field(None, description="The columns to show, in order.")
    members: Optional[list[str]] = Field(None, description="The members to list, as tags or patterns. Default: the output members.")


class BeamItem(_Shown):
    """A member as a beamz9000 beam diagram (needs beamz9000)."""

    beam: str = Field(description="The member's tag, e.g. FB0.0 (or J0.1 for an array's representative joist).")
    loads: Literal["auto", "rundown", "sources"] = Field(
        "auto", description="rundown: the traced loads, at their magnitudes. sources: each load labelled "
        "with the member or area it comes from, no magnitudes. auto: rundown when there is one.")
    results: list[Literal["forces", "shear", "moment", "deflection", "reactions"]] = Field(
        default_factory=list, description="With rundown loads: diagrams to add under the beam.")
    height: Optional[Annotated[Union[float, str], WithJsonSchema({"type": ["number", "string"]})]] = Field(
        None, description="e.g. 60 mm. Passed to the _beam block.")


ShowItem = Union[PlotItem, TableItem, BeamItem]


# --- the block -------------------------------------------------------------------------


class PapermodelsBlock(_Model):
    """The value of a `_papermodels` block."""

    # Exactly one source.
    drawing: Annotated[Any, WithJsonSchema({"type": "string"})] = Field(
        None, description="A ymdraw drawing: its .svg file relative to the document, or a _drawing "
        "block's namespace as $var. Shapes with a legend entry become members.")
    pdf: Optional[str] = Field(None, description="A PDF with framing markup (Bluebeam, Acrobat), relative to the document.")
    dxf: Optional[str] = Field(None, description="A DXF with framing on layers, relative to the document.")

    layers: Optional[dict[str, dict[str, Union[str, int]]]] = Field(
        None, description="With `dxf`: the legend entry of each layer, e.g. "
        "S-JOIST: {Type: Joist, Rank: 0}, S-BEAM: {Type: Floor Beam, Rank: 1}.")
    legend: str = Field("legend", description="The text that marks a legend entry.")
    units: Units = Field(default_factory=Units)
    scale: Optional[Annotated[Union[float, str], WithJsonSchema({"type": ["number", "string"]})]] = Field(
        None, description='A PDF or DXF: the paper scale ("1/4 in = 1 ft", "1:50"), or a number '
        "that turns drawing units into model units. Not needed for a ymdraw drawing.")
    cantilever_tolerance: Annotated[Union[float, str], WithJsonSchema(LENGTH_SCHEMA)] = Field(
        0.02, description="A member end within this of a support bears on it rather than cantilevers.")

    joists: Union[Joists, list[Joists], None] = Field(
        None, description="Spread drawn joists into arrays: one setting, or a list with `members` "
        "to set arrays apart. Without it, each collector is the member drawn.")
    loads: dict[str, Annotated[Any, WithJsonSchema({
        "anyOf": [{"type": "string"}, {"type": "object", "additionalProperties": {"type": "number"}}]})]] = Field(
        default_factory=dict, description="Each occupancy in the drawing's area loads: its pressure per "
        "load case, e.g. residential: {D: 15, L: 40}, or a $var holding that mapping.")
    rundown: Union[bool, Rundown] = Field(
        False, description="Trace the loads down through the members (needs loadtracer and `loads`).")

    output: Output = Field(default_factory=Output)
    show: list[ShowItem] = Field(default_factory=list, description="What to put on the page, in order.")

    @model_validator(mode="after")
    def _one_source(self):
        given = [k for k in ("drawing", "pdf", "dxf") if getattr(self, k) is not None]
        if len(given) != 1:
            raise ValueError("give one of drawing, pdf or dxf" if not given else f"give only one of {given}")
        if self.rundown and not self.loads:
            raise ValueError("rundown needs `loads`: the pressures of each occupancy in the drawing")
        if self.dxf and not self.layers:
            raise ValueError("a dxf needs `layers`: the legend entry of each layer")
        if self.output.tagged_pdf and not self.pdf:
            raise ValueError("output.tagged_pdf needs a `pdf` source")
        return self

    @field_validator("loads")
    @classmethod
    def _loads(cls, value: dict) -> dict:
        # Occupancy names are matched without case: "Occupancy: Residential" in the drawing.
        return {str(k).lower(): v for k, v in value.items()}

    @property
    def joist_settings(self) -> list[Joists]:
        if self.joists is None:
            return []
        return self.joists if isinstance(self.joists, list) else [self.joists]

    @property
    def rundown_options(self) -> Optional[Rundown]:
        if self.rundown is False:
            return None
        return Rundown() if self.rundown is True else self.rundown

# ym-papermodels

A `_papermodels` block for [ymprint](https://ymprint.structuralpython.com) and YmStudio: build [papermodels](https://github.com/StructuralPython/papermodels) framing models from a drawing by describing them in YAML, the way beamz9000's `_beam` block describes a beam.

The block reads a framing plan (a ymdraw drawing, a PDF with markup, or a DXF) and:

1. builds the papermodels `GeometryGraph`;
2. spreads each drawn joist into a joist array;
3. optionally traces the loads down with [loadtracer](https://github.com/StructuralPython/loadtracer);
4. puts the `LoadedElement` models in a document variable and, if asked, in a JSON file;
5. shows plans, tables and beam diagrams on the page.

> **Status: prototype.** The datamodel is the proposal to review. The block works end to end on the example project; the [open questions](#open-questions) are still to settle.

```yaml
Floor framing:
  - _papermodels_floor:
      source: _drawings/floor-framing-01.svg   # or a marked-up .pdf, or a .dxf
      joists: {spacing: 16 in}
      loads: {residential: {D: 15 psf, L: 40 psf}}
      rundown: true
      output: {namespace: floor, save: ../build/floor-models.json}
      show:
        - plot: framing
        - plot: trib_areas
        - table: members
        - beam: FB0.0
```

Install it next to ymprint: `uv add "ym-papermodels[all]"` (or `pip install "ym-papermodels[all]"`). It needs papermodels 0.24.0 (quantities with units and design spans; [papermodels#152](https://github.com/StructuralPython/papermodels/pull/152)). The block is found through the `ymprint.blocks` entry point, so `ym convert` and YmStudio pick it up with no other set-up.

## The datamodel

Every key, with its default. Most blocks need only `source`, `joists`, `loads` and `show`. The pydantic models are in [`src/ym_papermodels/model.py`](src/ym_papermodels/model.py), and the JSON schema YmStudio reads is in [`docs/schema.json`](docs/schema.json).

```yaml
_papermodels_floor:              # the id (floor) names the results variable

  # SOURCE (required): the framing plan; the extension says what it is
  source: _drawings/floor-framing-01.svg    # .svg: a ymdraw drawing, or $framing (a _drawing namespace)
  # source: drawings/S-201.pdf              # .pdf: framing markup (Bluebeam, Acrobat)
  # source: drawings/S-201.dxf              # .dxf: framing on layers, with `layers` below
  layers:                                   # dxf only: each layer's legend entry
    S-JOIST: {Type: Joist, Rank: 0}
    S-BEAM:  {Type: Floor Beam, Rank: 1}

  legend: legend                 # the text that marks a legend entry
  units:
    drawing: in                  # ymdraw drawings are to scale in inches; a PDF is pt
    length: ft                   # lengths in the models, plots and tables
    force: lb                    # the models' and tables' force unit
  scale: 1/4 in = 1 ft           # PDF/DXF only: "1/4 in = 1 ft", "1:50", or a number
  cantilever_tolerance: 6 in     # design spans: an end inside a drawn wall or post, or past
                                 # a beam line by less than this, bears on it (no cantilever)

  # JOISTS: spread each drawn joist into an array (papermodels JoistArrayModel)
  joists:
    spacing: 16 in               # required; any length unit (1 1/2 in, 400 mm)
    members: [J]                 # tag prefixes or tags; default every collector
    exclude: [J0.3]
    initial_offset: 0
    at_start: true
    at_end: true
    min_bearing: 0.001
  # or a list, to set arrays apart:
  # joists: [{members: [J], spacing: 16 in}, {members: [RJ], spacing: 24 in}]

  # LOADS: each occupancy in the drawing's area loads, as pressures per load case
  loads:
    residential: {D: 15 psf, L: 1.9 kPa}   # any units forallpeople reads; plain numbers
                                           # are force/length² in `units`. Or $loads.floor

  # RUNDOWN: trace the loads down with loadtracer (true, or options)
  rundown:
    joist_loads: distributed     # distributed | point
    backend: pynite              # pynite | pycba
    on_error: collect            # collect | raise

  output:
    namespace: floor             # default: the block's id
    save: ../build/floor-models.json
    members: [FB*, J*]           # tags or patterns; default all
    joists: representative       # representative | all | none
    precision: 3
    tagged_pdf: build/S-201-tagged.pdf   # .pdf only: the markup with tags added

  show:                          # what goes on the page, in order
    - plot: framing              # framing | trib_areas | loads
      pages: [1, 2, "4:8"]       # one plan per page: numbers and ranges (4:8, 3:); default every page
      sheet: true                # .pdf: draw over the PDF page itself (default for framing)
      tags: true                 # true | false | [FB0.0, W0.1]
      highlight: [FB0.0]
      joists: all                # all | drawn
      members: [FB*]             # trib_areas: whose areas to fill
      legend: true
      height: 90 mm
      width_ratio: 1.0
      caption: ...
    - table: members             # members | load_path
      columns: [Member, Spans (ft), D (plf), L (plf)]
      members: [FB*]
      caption: ...
    - beam: FB0.0                # a beamz9000 diagram of one member
      loads: auto                # auto | rundown | sources
      results: [forces, reactions]
      height: 60 mm
      caption: ...
```

### Units

Lengths and loads can be written with units: `16 in`, `1 1/2 in`, `400 mm`, `15 psf`, `2.4 kPa`. papermodels converts them to the model's units with [forallpeople](https://github.com/connorferster/forallpeople)'s parser, the one its `yaml+units` loader uses (`papermodels.units`, new in 0.24.0), so a `_data` file read with `loader: yaml+units` works too. A load must be a pressure: `D: 15 plf` is an error. Plain numbers are taken as already in `units`.

### Design spans

Members span centre to centre of their supports, or to the end of a cantilever. A joist drawn past its support's centreline to bear on it isn't given a short end span: an end inside a wall or post drawn as a polygon bears on it, and so does one past a beam line by less than `cantilever_tolerance`. On the Maple Street floor this turns the joists' old 0.17 / 12.00 / 0.17 ft spans into one 12.00 ft span. It also drops the load that sat on those 2 in. overhangs, so the girders' loads now match their trib areas exactly.

### Pages of a PDF

With a `.pdf` source, `plot: framing` draws each page in `pages` as the PDF page itself, printed as vectors the way a ymdraw drawing's PDF underlay is, with the members marked up on it and each member's tag. `trib_areas` and `loads` plots are drawn in plan, one per page. Page 1 of the PDF is papermodels' plane 0, so tags on page 3 start with `2` (`FB2.0`).

### What it puts in the document

The results go in the `output.namespace` variable (`floor` above). Use them in later blocks or text, or `_export` them for other documents.

| Key | What it holds |
| --- | --- |
| `units` | The block's units, with `line_load` (plf) and `pressure` (psf) labels. |
| `members` | The output member names, in load-path order. |
| `models` | Each member's `LoadedElement.model()`: attributes, geometry (WKT), supports and loads. |
| `summary` | The rows of `table: members`, ready for a `_table`. |
| `representatives` | Each joist array's representative joist, e.g. `J0.1: J0.1-12`. |
| `rundown` | With a rundown: each member as a beamz9000 beam carrying its traced loads. |
| `errors` | With a rundown: members loadtracer couldn't analyse. |
| `graph`, `elements`, `tracer` | The papermodels and loadtracer objects, for a `_py` block. |

For example, `{{ floor.rundown['FB0.0'].spans }}` in text, `data: $floor.summary` in a `_table`, or `floor.models` in a `_py` block that sizes members. `save` writes the same data, without the objects, as JSON for member checks in other documents (like the demo's `for_each` over the rundown).

A **representative joist** stands for its array. By default the output has one joist per array, the most heavily loaded, named after the array (`J0.1`): the demo's "one joist per bay" convention. `output.joists: all` gives every joist.

## Examples

The [Maple Street example](examples/maple-street) is the demo video's floor: a 32 × 36 ft plan with two three-span girders on posts, and joists bearing on the walls and girders. Render a note with `ym convert notes/03-rundown.yml`. The [four-levels example](examples/four-levels) is papermodels' own four-page test drawing.

### 1. The least it needs ([01-minimal.yml](examples/maple-street/notes/01-minimal.yml))

```yaml
- _papermodels_framing:
    source: _drawings/floor-framing-01.svg
    show:
      - plot: framing
        joists: drawn
- "{{ framing.members | length }} members: {{ framing.members | join(', ') }}."
```

<img src="docs/images/page-01-minimal-1.png" width="420" alt="A framing plan with walls, posts, two girders and three drawn joists, each labelled with its papermodels tag, and a sentence listing the 17 members">

### 2. Plans to check the model ([02-plans.yml](examples/maple-street/notes/02-plans.yml))

Every joist at 16 in., the girders' trib areas, and the area a representative joist carries.

<img src="docs/images/page-02-plans-1.png" width="270" alt="The framing with every joist at 16 inches and FB0.0 highlighted in orange"> <img src="docs/images/page-02-plans-2.png" width="270" alt="The trib areas of FB0.0 and FB0.1, 375 square feet each, shaded blue and orange"> <img src="docs/images/page-02-plans-3.png" width="270" alt="The trib strip of J0.1's representative joist, 16 square feet">

### 3. The rundown ([03-rundown.yml](examples/maple-street/notes/03-rundown.yml))

The area loads (`$loads.floor`, written `D: 15 psf`), the member table from loadtracer, and FB0.0's loads by source, drawn with beamz9000. FB0.0 spans 10.61 / 10.44 / 10.61 ft and carries D 177 plf and L 473 plf: 15 and 40 psf over its 375 ft² trib area. The demo video's 182 and 486 plf included the load on the joists' overhangs, which are bearing under [design spans](#design-spans). Each joist has one span: 11.67 ft wall to girder, 12.00 ft girder to girder.

<img src="docs/images/page-03-rundown-1.png" width="400" alt="The floor plan over the residential area load, then a table of J0.0 to FB0.1 with spans and D and L line loads"> <img src="docs/images/page-03-rundown-2.png" width="400" alt="FB0.0 as a beamz9000 diagram: four line loads labelled by source joist array over three spans">

### 4. The architect's PDF, marked up ([04-pdf-sheet.yml](examples/maple-street/notes/04-pdf-sheet.yml))

The same floor, read from A-101 with framing markup on it. [`tools/mark_up_pdf.py`](examples/maple-street/tools/mark_up_pdf.py) placed the markup from the drawing, as Bluebeam-style polygon and line markups with the legend text. The plan is the sheet itself, with each member's tag over it. The members and loads match the drawing. Its girder spans (10.44 / 10.45 / 10.44 ft) differ a little because papermodels' PDF path aligns beam ends to post centres.

```yaml
- _papermodels_a101:
    source: ../drawings/A-101 Framing Markup.pdf
    scale: 3/16 in = 1 ft
    joists: {spacing: 16 in}
    loads: {residential: $loads.floor}
    rundown: true
    show:
      - plot: framing
        pages: 1
        highlight: [FB0.0]
      - table: members
```

<img src="docs/images/page-04-pdf-sheet-1.png" width="420" alt="A-101 with its rooms, walls and stair, with the beams, joists, walls and posts marked up over it and each labelled with its tag, FB0.0 in orange, and a member table below">

### 5. Pages and ranges ([four-levels/04-pdf-pages.yml](examples/four-levels/notes/04-pdf-pages.yml))

Four levels marked up on four pages of one PDF. `pages: [1, 2, "3:4"]` draws a tagged plan of each, then level 3's trib areas and a beam table. The roof's snow load is written `S: 1.9 kPa` beside `D: 15 psf`. This test drawing's pages are blank apart from the markup, so no sheet shows under the tags.

<img src="docs/images/page-05-pdf-pages-1.png" width="200" alt="Pages 1 and 2 as tagged framing plans"> <img src="docs/images/page-05-pdf-pages-2.png" width="200" alt="Pages 3 and 4 as tagged framing plans"> <img src="docs/images/page-05-pdf-pages-3.png" width="200" alt="Level 3's trib areas, then a beam table with design spans and D, S and L line loads">

### In YmStudio

The block is a card like any other, with `source` as its main field. The first render builds the model (2.4 s for the A-101 note here); after that the build is cached until the source file or the model keys change, so editing a caption re-renders in about 0.3 s.

YmStudio edits a field named `source` as Python unless the block's schema marks it `"format": "path"`, which `_papermodels` does. YmStudio 0.8.3 and later read it that way, so the card shows `source` as a path field.

![YmStudio with the A-101 note: the _papermodels_a101 card with its Source field, and the rendered page with the tagged sheet and the member table](docs/images/studio-pdf.png)

The Variables panel shows what the block made: `a101.rundown`, `a101.models` and the rest, here with FB0.0's spans, supports and loads.

![The Variables panel with a101 expanded, showing units, members, models, summary, representatives and rundown, and FB0.0's spans and supports](docs/images/studio-vars.png)

## Open questions

- **The drawing converter.** `drawing_annotations` (ymdraw shapes to papermodels Annotations) lives here for now. Should it move into papermodels as `GeometryGraph.from_drawing()`?
- **Representative joists.** Picked by the largest total line load, or the largest trib area without a rundown. Should the rule be a choice (longest span, worst reaction)?
- **Connectivity.** papermodels' `plot_connectivity` needs GraphViz. `table: load_path` covers it in text; a drawn load-path diagram could be added without GraphViz.
- **Sheet plots of trib areas.** Over the PDF page, only the markup and tags are drawn. Trib areas and joist arrays are in model coordinates (scaled, and aligned to the page origin); drawing them on the sheet needs that transform back.
- **The default cantilever tolerance** is 6 in., for joists drawn to a beam's far face. Should it come from the beam's width, where the legend gives one?

## Development

```
uv venv -p 3.14 && uv pip install -e ".[all]" pytest
.venv/bin/python -m pytest
```

The tests cover the datamodel (sources, page ranges, units), builds of the example from the drawing and from the marked-up PDF (design spans, loads), and a render of each example note.

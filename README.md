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
```

Install it next to ymprint (`uv add "ym-papermodels[all]"` once published). The block is found through the `ymprint.blocks` entry point, so `ym convert` and YmStudio pick it up with no other set-up.

## The datamodel

Every key, with its default. Most blocks need only `drawing`, `joists`, `loads` and `show`. The pydantic models are in [`src/ym_papermodels/model.py`](src/ym_papermodels/model.py), and the JSON schema YmStudio reads is in [`docs/schema.json`](docs/schema.json).

```yaml
_papermodels_floor:              # the id (floor) names the results variable

  # SOURCE: exactly one of
  drawing: _drawings/floor-framing-01.svg   # a ymdraw drawing, or $framing (a _drawing namespace)
  pdf: drawings/S-201.pdf                   # a PDF with framing markup (Bluebeam, Acrobat)
  dxf: drawings/S-201.dxf                   # a DXF, with `layers` below
  layers:                                   # dxf only: each layer's legend entry
    S-JOIST: {Type: Joist, Rank: 0}
    S-BEAM:  {Type: Floor Beam, Rank: 1}

  legend: legend                 # the text that marks a legend entry
  units:
    drawing: in                  # ymdraw drawings are to scale in inches; a PDF is pt
    length: ft                   # lengths in the models, plots and tables
    force: lb                    # a label: loads are plain numbers (psf, plf)
  scale: 1/4 in = 1 ft           # PDF/DXF only: "1/4 in = 1 ft", "1:50", or a number
  cantilever_tolerance: 0.02     # an end this close to a support bears on it

  # JOISTS: spread each drawn joist into an array (papermodels JoistArrayModel)
  joists:
    spacing: 16 in               # required; any length unit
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
    residential: {D: 15, L: 40}  # or $loads.floor from a _data file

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
    tagged_pdf: build/S-201-tagged.pdf   # pdf only: the markup with tags added

  show:                          # what goes on the page, in order
    - plot: framing              # framing | trib_areas | loads
      plane: 0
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

The [Maple Street example](examples/maple-street) is the demo video's floor: a 32 × 36 ft plan with two three-span girders on posts, and joists bearing on the walls and girders. Render a note with `ym convert notes/03-rundown.yml`.

### 1. The least it needs ([01-minimal.yml](examples/maple-street/notes/01-minimal.yml))

```yaml
- _papermodels_framing:
    drawing: _drawings/floor-framing-01.svg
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

The area loads, the member table from loadtracer, and FB0.0's loads by source, drawn with beamz9000. The numbers match the demo video: FB0.0 spans 10.61 / 10.44 / 10.61 ft and carries D 182 plf and L 486 plf.

<img src="docs/images/page-03-rundown-1.png" width="400" alt="The floor plan over the residential area load, then a table of J0.0 to FB0.1 with spans and D and L line loads"> <img src="docs/images/page-03-rundown-2.png" width="400" alt="FB0.0 as a beamz9000 diagram: four line loads labelled by source joist array over three spans">

### In YmStudio

The block is a card like any other. The first render builds the model (2.6 s here); after that the build is cached until the drawing or the model keys change, so editing a caption re-renders in about 0.3 s.

![YmStudio with the rundown note: the _papermodels_floor card in the editor and the rendered page with the plan and the member table](docs/images/studio-pdf.png)

The Variables panel shows what the block made: `floor.rundown`, `floor.models` and the rest, here with FB0.0's spans, supports and loads.

![The Variables panel with floor expanded, showing units, members, models, summary, representatives and rundown, and FB0.0's spans and supports](docs/images/studio-vars.png)

## Open questions

- **The card in YmStudio.** It shows "No main field" because `drawing`, `pdf` and `dxf` are alternatives, so none is required. Options: one `source:` key that tells the kind by its extension (YmStudio would need to stop treating `source` as Python for this block), or a YmStudio card for `_papermodels` that shows the source and the `show` list.
- **Units.** Loads are plain numbers in the force and length units given, as loadtracer takes them. Should the block accept forallpeople quantities (`D: 15 psf`) and convert them, as `_beam` does?
- **The drawing converter.** `drawing_annotations` (ymdraw shapes to papermodels Annotations) lives here for now. Should it move into papermodels as `GeometryGraph.from_drawing()`?
- **Representative joists.** Picked by the largest total line load, or the largest trib area without a rundown. Should the rule be a choice (longest span, worst reaction)?
- **Joist spans.** loadtracer models a joist with short end spans over the bearing widths (0.17 / 11.67 / 0.17 ft). Should the table show the clear span instead?
- **Connectivity.** papermodels' `plot_connectivity` needs GraphViz. `table: load_path` covers it in text; a drawn load-path diagram could be added without GraphViz.
- **More than one plane.** The plots take `plane`, but a multi-storey rundown hasn't been tried yet.

## Development

```
uv venv -p 3.14 && uv pip install -e ".[all]" pytest
.venv/bin/python -m pytest
```

The tests cover the datamodel, a build of the example (FB0.0's spans and loads match the demo), and a render of each example note.

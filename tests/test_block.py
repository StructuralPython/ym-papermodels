"""The block end to end, on the Maple Street example drawing."""

import json
import pathlib
import subprocess
import sys

import pytest

EXAMPLE = pathlib.Path(__file__).parent.parent / "examples" / "maple-street"


@pytest.fixture(scope="module")
def built():
    from ym_papermodels import build as b
    from ym_papermodels.model import PapermodelsBlock

    block = PapermodelsBlock.model_validate({
        "source": "_drawings/floor-framing-01.svg",
        "joists": {"spacing": "16 in"},
        "loads": {"residential": {"D": "15 psf", "L": "40 psf"}},
        "rundown": True,
        "output": {"members": ["FB*", "J*"]},
    })
    built = b.build(block, EXAMPLE / "notes")
    return block, built, b.results(block, built)


def test_members_and_representative_joists(built):
    _, _, data = built
    assert data["members"] == ["J0.0", "J0.1", "J0.2", "FB0.0", "FB0.1"]
    assert set(data["representatives"]) == {"J0.0", "J0.1", "J0.2"}


def test_girder_rundown(built):
    _, _, data = built
    fb = data["rundown"]["FB0.0"]
    assert fb["spans"] == pytest.approx([10.611, 10.444, 10.611])
    row = next(r for r in data["summary"] if r["Member"] == "FB0.0")
    # 15 and 40 psf over its 375 ft² trib area, along 31.67 ft (design spans:
    # the joists' 2 in overhangs past the beam lines are bearing, not load).
    assert row["D (plf)"] == pytest.approx(177.4, abs=0.1)
    assert row["L (plf)"] == pytest.approx(473.1, abs=0.1)


def test_joists_span_design_spans(built):
    _, _, data = built
    # Centre of wall or beam to centre of beam: one span, no short end spans.
    assert data["rundown"]["J0.0"]["spans"] == pytest.approx([11.666])
    assert data["rundown"]["J0.1"]["spans"] == pytest.approx([12.0])
    assert data["rundown"]["J0.1"]["supports"] == ["pin", "roller"]


def test_models_are_loaded_element_models(built):
    _, _, data = built
    model = data["models"]["FB0.0"]
    assert set(model) == {"element_attributes", "element_geometry", "loads"}
    json.dumps(data)  # plain data, ready to save


def test_trib_area_of_a_girder(built):
    from ym_papermodels.plots import member_trib

    _, b, _ = built
    # Half the joist spans either side of FB0.0, across the 31.67 ft floor.
    assert member_trib(b, "FB0.0").area == pytest.approx(375, rel=0.02)


def _no_outputs(directory, names):
    """Leave out what a render writes: build/ and the PDFs made from the notes."""
    return [n for n in names if n == "build" or (pathlib.Path(directory).name == "notes" and n.endswith(".pdf"))]


@pytest.mark.parametrize("project, note", [
    ("maple-street", "01-minimal"),
    ("maple-street", "02-plans"),
    ("maple-street", "03-rundown"),
    ("maple-street", "04-pdf-sheet"),
    ("four-levels", "04-pdf-pages"),
])
def test_examples_render(project, note, tmp_path):
    import shutil

    folder = tmp_path / project
    shutil.copytree(EXAMPLE.parent / project, folder, ignore=_no_outputs)
    ym = pathlib.Path(sys.executable).with_name("ym")
    run = subprocess.run([str(ym), "convert", f"notes/{note}.yml"], cwd=folder, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert (folder / "notes" / f"{note}.pdf").exists()
    assert "⚠" not in run.stdout


def test_pdf_sheet_has_the_page_under_the_tags(tmp_path):
    import shutil

    import pymupdf as mu

    folder = tmp_path / "maple-street"
    shutil.copytree(EXAMPLE, folder, ignore=_no_outputs)
    ym = pathlib.Path(sys.executable).with_name("ym")
    subprocess.run([str(ym), "convert", "notes/04-pdf-sheet.yml"], cwd=folder, check=True, capture_output=True)
    with mu.open(folder / "notes" / "04-pdf-sheet.pdf") as doc:
        text = doc[0].get_text()
    # The architect's room names (from the PDF page placed under the plan) and the tags (drawn over it).
    assert "KITCHEN" in text and "BEDROOM 1" in text


def test_pdf_source_gives_the_drawings_members():
    from ym_papermodels import build as b
    from ym_papermodels.model import PapermodelsBlock

    block = PapermodelsBlock.model_validate({
        "source": "../drawings/A-101 Framing Markup.pdf", "scale": "3/16 in = 1 ft",
        "joists": {"spacing": "16 in"}, "loads": {"residential": {"D": "0.72 kPa", "L": "40 psf"}},
        "rundown": True, "output": {"members": ["FB*", "J*"]},
    })
    built = b.build(block, EXAMPLE / "notes")
    data = b.results(block, built)
    assert data["members"] == ["J0.0", "J0.1", "J0.2", "FB0.0", "FB0.1"]
    row = next(r for r in data["summary"] if r["Member"] == "FB0.0")
    assert row["D (plf)"] == pytest.approx(177.4 * 0.72 * 20.885 / 15, rel=0.01)  # 0.72 kPa = 15.04 psf
    assert row["L (plf)"] == pytest.approx(473.2, abs=0.2)


def test_loads_must_be_pressures():
    from ym_papermodels import build as b
    from ym_papermodels.model import PapermodelsBlock

    block = PapermodelsBlock.model_validate({
        "source": "_drawings/floor-framing-01.svg", "loads": {"residential": {"D": "15 plf"}}, "rundown": True})
    with pytest.raises(ValueError, match="residential"):
        b.occupancies(block)


def _block(**keys):
    from ym_papermodels.model import PapermodelsBlock

    return PapermodelsBlock.model_validate({"source": "_drawings/floor-framing-01.svg", **keys})


def test_a_word_for_a_length_is_a_clear_error():
    from ym_papermodels import build as b

    with pytest.raises(ValueError, match=r"joists.spacing: 'sixteen inches' is not a length"):
        b.build(_block(joists={"spacing": "sixteen inches"}), EXAMPLE / "notes")


def test_an_occupancy_without_loads_is_an_error():
    from ym_papermodels import build as b

    block = _block(joists={"spacing": "16 in"}, loads={"office": {"D": "15 psf", "L": "50 psf"}}, rundown=True)
    with pytest.raises(ValueError, match=r"occupancy 'residential', which `loads` doesn't give \(it gives office\)"):
        b.build(block, EXAMPLE / "notes")


def test_collected_errors_are_printed_on_the_page(monkeypatch):
    from ymprint.blocks import blockstyles

    from ym_papermodels.block import _errors_note

    monkeypatch.setattr(blockstyles, "block_scale", lambda context: 1.0)

    errors = {"J0.0-0": "Member J0.0-0: no supports", "J0.0-1": "Member J0.0-1: no supports"}
    story = _errors_note("_papermodels_floor", errors, {})
    text = story[1].text
    assert text.startswith("Rundown incomplete: loadtracer could not analyse 2 member(s) (J0.0)")
    assert "First error: Member J0.0-0: no supports" in text


def test_a_pdf_without_a_scale_is_an_error():
    from ym_papermodels import build as b
    from ym_papermodels.model import PapermodelsBlock

    block = PapermodelsBlock.model_validate({"source": "../drawings/A-101 Framing Markup.pdf"})
    with pytest.raises(ValueError, match=r"a .pdf source needs `scale`"):
        b.build(block, EXAMPLE / "notes")


@pytest.mark.parametrize("spacing", ["0 in", "-16 in"])
def test_spacing_must_be_positive(spacing):
    from ym_papermodels import build as b

    with pytest.raises(ValueError, match=rf"joists.spacing must be more than 0, got '{spacing}'"):
        b.build(_block(joists={"spacing": spacing}), EXAMPLE / "notes")


def test_a_load_that_is_not_a_pressure_names_its_key():
    from ym_papermodels import build as b

    block = _block(joists={"spacing": "16 in"}, loads={"residential": {"D": "15 psf", "L": "40 ft"}}, rundown=True)
    with pytest.raises(ValueError, match=r"loads.residential: L: '40 ft' is not a pressure"):
        b.build(block, EXAMPLE / "notes")



@pytest.mark.parametrize("spacing", [16, 1.33, "16"])
def test_a_spacing_without_a_unit_is_an_error(spacing):
    from ym_papermodels import build as b

    with pytest.raises(ValueError, match=r"joists.spacing: '?[0-9.]+'? has no unit"):
        b.build(_block(joists={"spacing": spacing}), EXAMPLE / "notes")


def test_a_save_path_outside_the_project_warns(tmp_path):
    from ym_papermodels.block import _warn_outside

    project = tmp_path / "project"
    context = {"project_root": project, "base_dir": project / "notes"}
    _warn_outside("_papermodels", "output.save", project / "build" / "m.json", context)  # inside: quiet
    with pytest.warns(UserWarning, match=r"output.save writes .*m.json, outside the project folder"):
        _warn_outside("_papermodels", "output.save", tmp_path / "elsewhere" / "m.json", context)

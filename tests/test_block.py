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
        "drawing": "_drawings/floor-framing-01.svg",
        "joists": {"spacing": "16 in"},
        "loads": {"residential": {"D": 15, "L": 40}},
        "rundown": True,
        "output": {"members": ["FB*", "J*"]},
    })
    built = b.build(block, EXAMPLE / "notes")
    return block, built, b.results(block, built)


def test_members_and_representative_joists(built):
    _, _, data = built
    assert data["members"] == ["J0.0", "J0.1", "J0.2", "FB0.0", "FB0.1"]
    assert set(data["representatives"]) == {"J0.0", "J0.1", "J0.2"}


def test_girder_rundown_matches_the_demo(built):
    _, _, data = built
    fb = data["rundown"]["FB0.0"]
    assert fb["spans"] == pytest.approx([10.611, 10.444, 10.611])
    row = next(r for r in data["summary"] if r["Member"] == "FB0.0")
    assert row["D (plf)"] == pytest.approx(182.1, abs=0.1)
    assert row["L (plf)"] == pytest.approx(485.5, abs=0.1)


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


@pytest.mark.parametrize("note", ["01-minimal", "02-plans", "03-rundown"])
def test_examples_render(note, tmp_path):
    import shutil

    project = tmp_path / "maple-street"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns("*.pdf", "build"))
    ym = pathlib.Path(sys.executable).with_name("ym")
    run = subprocess.run([str(ym), "convert", f"notes/{note}.yml"], cwd=project, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert (project / "notes" / f"{note}.pdf").exists()
    assert "⚠" not in run.stdout

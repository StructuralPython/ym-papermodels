"""The YAML datamodel: lengths, scales and what a block must give."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from ym_papermodels.model import PapermodelsBlock, length, scale_factor


def test_lengths_convert_to_the_model_unit():
    assert length("16 in", "ft") == pytest.approx(16 / 12)
    assert length("400 mm", "m") == pytest.approx(0.4)
    assert length(1.25, "ft") == 1.25
    assert length("1/2 in", "in") == 0.5
    with pytest.raises(ValueError):
        length("sixteen", "ft")


def test_scales():
    assert scale_factor(None, "in", "ft") == Decimal(1) / Decimal(12)
    # A PDF at 1/4" = 1'-0": one point is 1/72 in of paper, 1/18 ft of building.
    assert float(scale_factor("1/4 in = 1 ft", "pt", "ft")) == pytest.approx(1 / 18)
    assert float(scale_factor("1:50", "pt", "mm")) == pytest.approx(50 * 25.4 / 72)
    assert scale_factor(0.5, "pt", "ft") == Decimal("0.5")


def test_one_source():
    with pytest.raises(ValidationError, match="give one of drawing, pdf or dxf"):
        PapermodelsBlock.model_validate({})
    with pytest.raises(ValidationError, match="only one"):
        PapermodelsBlock.model_validate({"drawing": "a.svg", "pdf": "a.pdf"})
    with pytest.raises(ValidationError, match="layers"):
        PapermodelsBlock.model_validate({"dxf": "a.dxf"})


def test_rundown_needs_loads():
    with pytest.raises(ValidationError, match="rundown needs"):
        PapermodelsBlock.model_validate({"drawing": "a.svg", "rundown": True})


def test_show_items_are_told_apart():
    block = PapermodelsBlock.model_validate({
        "drawing": "a.svg",
        "loads": {"Residential": {"D": 15, "L": 40}},
        "show": [{"plot": "trib_areas", "members": ["FB*"]}, {"table": "members"}, {"beam": "FB0.0"}],
    })
    assert [type(i).__name__ for i in block.show] == ["PlotItem", "TableItem", "BeamItem"]
    assert "residential" in block.loads  # matched without case


def test_unknown_keys_are_errors():
    with pytest.raises(ValidationError):
        PapermodelsBlock.model_validate({"drawing": "a.svg", "show": [{"plot": "framing", "colour": "red"}]})

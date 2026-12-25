"""Layout vs auto-dimension split, compact LLM review payload, and candidate actions."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.config_manager import DrawingConfig
from core.models import ConversionResult, FeatureSummary3D, LoadedStepModel, PlacedView2D
from core.result_json import result_to_json_dict
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_generator import ensure_builtin_example_step_models


def _sample_model() -> LoadedStepModel:
    return LoadedStepModel(
        file_path="dummy.stp",
        drawing_no="GB-0001",
        part_name="测试件",
        material="45钢",
        shape=None,
        bbox_3d=(0.0, 0.0, 0.0, 80.0, 40.0, 20.0),
        bom_items=[],
        total_weight_kg=1.2,
    )


def _placed(name: str, x: float, y: float, w: float = 40.0, h: float = 20.0) -> PlacedView2D:
    return PlacedView2D(
        view_name=name,  # type: ignore[arg-type]
        offset_x=x,
        offset_y=y,
        bbox_sheet=(x, y, x + w, y + h),
        view_scale=1.0,
        model_width=w,
        model_height=h,
        visible_segments=[],
    )


def _result_with_dims(tmp: Path, huge_dxf: bool = False) -> ConversionResult:
    dim = {
        "blockName": "*D1",
        "dimType": "LINEAR",
        "text": "80",
        "measurement": 80.0,
        "textMidPoint": {"x": 50.0, "y": 30.0},
    }
    dxf_path = tmp / "sample.dxf"
    if huge_dxf:
        body = "0\nSECTION\n2\nENTITIES\n" + ("0\nLINE\n8\nVISIBLE\n10\n0\n20\n0\n11\n1\n21\n1\n" * 8000)
        body += "0\nDIMENSION\n8\nDIMENSION\n1\n80\n0\nENDSEC\n0\nEOF\n"
    else:
        body = (
            "0\nSECTION\n2\nENTITIES\n"
            "0\nDIMENSION\n8\nDIMENSION\n1\n80\n"
            "0\nTEXT\n8\nDIMENSION\n1\nFRONT\n"
            "0\nENDSEC\n0\nEOF\n"
        )
    dxf_path.write_text(body, encoding="utf-8")
    return ConversionResult(
        step_file="dummy.stp",
        dxf_file=str(dxf_path),
        preview_png=None,
        model=_sample_model(),
        features_3d=FeatureSummary3D(),
        sheet_width_mm=420.0,
        sheet_height_mm=297.0,
        entities=[],
        dimension_blocks=[dim],
        dxf_content=body if not huge_dxf else ("PADDING" * 1000),
        stats={"visible_lines": 12, "hidden_lines": 2, "dimensions": 1},
        placed_views={
            "FRONT": _placed("FRONT", 40.0, 40.0),
            "TOP": _placed("TOP", 40.0, 80.0),
        },
        raw_views={},
        forbidden_zones=[(300.0, 0.0, 420.0, 40.0)],
        has_dimensions=True,
        dim_mode="PART",
        scale_label="1:1",
    )


class TestLayoutRefreshClearsDimensions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_builtin_example_step_models("projects/samples")

    def test_refresh_without_dims_clears_then_restore(self) -> None:
        cfg = DrawingConfig()
        cfg.export_pdf_on_convert = False
        cfg.generate_subpart_drawings = False
        pipe = StepToDxfPipeline(cfg)
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dxf = Path(tmpdir) / "layout_split.dxf"
            first = pipe.convert(
                step_path="projects/samples/GB-101_法兰密封端盖.stp",
                output_dxf_path=out_dxf,
                include_dimensions=True,
                generate_subparts=False,
            )
            self.assertTrue(first.has_dimensions)
            self.assertGreater(len(first.dimension_blocks), 0)

            cleared = pipe.refresh_frame_and_layout(first, include_dimensions=False)
            self.assertFalse(cleared.has_dimensions)
            self.assertFalse(cleared.dimension_blocks)
            self.assertEqual(cleared.stats.get("dimensions", 0), 0)

            restored = pipe.refresh_frame_and_layout(cleared, include_dimensions=True)
            self.assertTrue(restored.has_dimensions)
            self.assertGreater(len(restored.dimension_blocks), 0)

if __name__ == "__main__":
    unittest.main()

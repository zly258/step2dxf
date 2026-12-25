import sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

"""
Unit Test Suite (`tests/test_step2dxf.py`) verifying:
  1. Standalone DXF Frame Templates (`templates/frames/*.dxf`) with embedded paper sizes and
     `TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK` block definitions (`ATTDEF`) & instances (`INSERT` + `ATTRIB`).
  2. Assembly vs. Sub-Part Automatic Decomposition:
     - Assembly sheet uses `dim_mode="ASSEMBLY"` (Assembly positioning dimensions only, no drill diameter leaders).
     - Each constituent part (`GB-0001-1` .. `GB-0001-4`) is automatically decomposed into its own `.dxf` sheet
       with `dim_mode="PART"` (full manufacturing dimensions including `4×Φ16` and `Φ28` hole diameter leaders).
  3. Standard 4-View Projection (`FRONT`, `TOP`, `LEFT`, `ISO`) & Dual-Layer HLR Cache.
  4. Pure Headless AI-Callable CLI (`inspect --json`, `convert --json`, `templates --list --json`, `schema`).
"""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

from cli.runner_cli import main as cli_main
from core.config_manager import DrawingConfig
from core.i18n import tr
from core.models import Arc2D
from dxf.auto_dimension import format_dim_value
from dxf.layer_dxf_writer import GbDxfDocumentAdapter
from dxf.template_manager import ensure_builtin_dxf_templates, parse_dxf_frame_template
from engine.hlr_projector import _merge_coaxial_arcs_into_circles, clear_hlr_cache
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_generator import write_valid_ap214_step_file


class TestStep2DxfSystem(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        clear_hlr_cache()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_dxf_frame_templates_and_three_blocks(self) -> None:
        tpl_paths = ensure_builtin_dxf_templates(self.tmp_path / "templates")
        self.assertGreaterEqual(len(tpl_paths), 6)

        a3_path = [p for p in tpl_paths if "A3" in p.name][0]
        meta = parse_dxf_frame_template(a3_path)
        self.assertEqual(meta.paper_format, "A3")
        self.assertAlmostEqual(meta.paper_width_mm, 420.0, places=1)
        self.assertAlmostEqual(meta.paper_height_mm, 297.0, places=1)
        self.assertIn("DRAWING_NO", meta.title_attrs)
        self.assertIn("REV_1_MARK", meta.revision_attrs)
        self.assertIn("SIGN_1_DEPT", meta.sign_attrs)

        cfg = DrawingConfig()
        cfg.dxf_template_file = str(a3_path)
        pipeline = StepToDxfPipeline(cfg)
        out_dxf = self.tmp_path / "frame_only.dxf"
        res = pipeline.generate_frame_only(output_dxf_path=out_dxf)

        self.assertTrue(out_dxf.exists())
        self.assertFalse(res.has_dimensions)
        self.assertGreater(res.layer_counts["BORDER_TITLE"], 20)

    def test_seam_split_arcs_merged_into_full_circles(self) -> None:
        half_arcs = [
            Arc2D(cx=55.0, cy=22.0, radius=9.25, start_angle_deg=0.0, end_angle_deg=180.0),
            Arc2D(cx=55.0, cy=22.0, radius=9.25, start_angle_deg=180.0, end_angle_deg=360.0),
            Arc2D(cx=250.0, cy=230.0, radius=30.0, start_angle_deg=180.0, end_angle_deg=270.0),
        ]
        circles, rem_arcs = _merge_coaxial_arcs_into_circles([], half_arcs)
        self.assertEqual(len(circles), 1)
        self.assertAlmostEqual(circles[0].radius, 9.25, places=2)
        self.assertEqual(len(rem_arcs), 1)
        self.assertAlmostEqual(rem_arcs[0].radius, 30.0, places=2)

    def test_assembly_positioning_dims_and_subpart_detail_drawings(self) -> None:
        """
        Verify that a multi-solid STEP assembly:
          1. Uses `dim_mode == 'ASSEMBLY'` on the main assembly sheet (positioning & overall dims only, no drill diameter leaders).
          2. Automatically generates 4 standalone part detail DXFs (`part_drawings`), each with `dim_mode == 'PART'`
             and full manufacturing dimensions (including `4×%%c16` on Part 1 and `%%c28` on Part 2).
        """
        stp_file = write_valid_ap214_step_file(
            self.tmp_path / "GB-0001_示例支座.stp",
            part_name="示例支座",
            drawing_no="GB-0001",
        )
        cfg = DrawingConfig()
        pipeline = StepToDxfPipeline(cfg)

        out_asm_dxf = self.tmp_path / "GB-0001_示例支座.dxf"
        res = pipeline.convert(stp_file, out_asm_dxf, include_dimensions=True, generate_subparts=True)

        self.assertTrue(res.model.is_assembly)
        self.assertEqual(res.dim_mode, "ASSEMBLY")
        self.assertEqual(len(res.part_drawings), 4)

        # Assembly drawing has linear positioning & overall dims, but NO single-part hole diameter leaders
        asm_dim_types = {b["dimType"] for b in res.dimension_blocks}
        self.assertIn("LINEAR_H", asm_dim_types)
        self.assertIn("LINEAR_V", asm_dim_types)
        self.assertNotIn("DIAMETER_LEADER", asm_dim_types)

        # Part 1 (Base plate with 4xΦ16 holes) has full PART manufacturing dims including DIAMETER_LEADER "4×%%c16"
        p1 = res.part_drawings[0]
        self.assertEqual(p1.dim_mode, "PART")
        self.assertTrue(Path(p1.dxf_file).exists())
        p1_texts = {b["text"] for b in p1.dimension_blocks}
        self.assertIn("160", p1_texts)
        self.assertIn("4×%%c16", p1_texts)

        # Part 2 (Left upright with Φ28 hole) has DIAMETER_LEADER "%%c28"
        p2 = res.part_drawings[1]
        self.assertEqual(p2.dim_mode, "PART")
        self.assertTrue(Path(p2.dxf_file).exists())
        p2_texts = {b["text"] for b in p2.dimension_blocks}
        self.assertIn("%%c28", p2_texts)

    def test_headless_ai_cli_inspect_convert_and_schema(self) -> None:
        """Verify headless CLI subcommands (`schema`, `inspect --json`, `convert --json`) emit pure valid JSON."""
        stp_file = write_valid_ap214_step_file(
            self.tmp_path / "GB-0001_示例支座.stp",
            part_name="示例支座",
            drawing_no="GB-0001",
        )

        # 1. Test `schema`
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["schema"])
        self.assertEqual(code, 0)
        schema_data = json.loads(buf.getvalue())
        self.assertEqual(schema_data["tool_name"], "step2dxf_cli")

        # 2. Test `inspect --json`
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main(["inspect", str(stp_file), "--json"])
        self.assertEqual(code, 0)
        ins_data = json.loads(buf.getvalue())
        self.assertEqual(ins_data["status"], "ok")
        self.assertTrue(ins_data["is_assembly"])
        self.assertEqual(ins_data["solid_count"], 4)

        # 3. Test `convert --json`
        out_dir = self.tmp_path / "cli_out"
        manifest_path = self.tmp_path / "manifest.json"
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cli_main([
                "convert",
                str(stp_file),
                "--out-dir", str(out_dir),
                "--title-attr", "DRAWING_NO=GB-9000",
                "--json",
                "--json-out", str(manifest_path),
            ])
        self.assertEqual(code, 0)
        conv_data = json.loads(buf.getvalue())
        self.assertEqual(conv_data["status"], "ok")
        self.assertEqual(conv_data["total_generated_dxf_count"], 5)  # 1 assembly + 4 part drawings
        self.assertTrue(manifest_path.exists())

    def test_precision_and_i18n(self) -> None:
        cfg = DrawingConfig(linear_precision=2, strip_trailing_zeros=False)
        self.assertEqual(format_dim_value(160.0, cfg), "160.00")
        cfg.strip_trailing_zeros = True
        self.assertEqual(format_dim_value(160.0, cfg), "160")
        self.assertEqual(tr("ok", "zh_CN"), "确定")
        self.assertEqual(tr("cancel", "zh_CN"), "取消")

    def test_native_ezdxf_api_compatibility(self) -> None:
        mock_doc = MagicMock()
        mock_doc.styles = MagicMock()
        mock_doc.styles.__contains__.return_value = False
        mock_doc.layers = MagicMock()
        mock_doc.layers.__contains__.return_value = False
        mock_doc.linetypes = {"CONTINUOUS", "DASHED", "CENTER"}
        mock_doc.dimstyles = MagicMock()
        mock_doc.dimstyles.__contains__.return_value = False

        with patch("dxf.layer_dxf_writer.HAS_NATIVE_EZDXF", True), \
             patch("dxf.layer_dxf_writer.ezdxf", create=True) as mock_ezdxf:
            mock_ezdxf.new.return_value = mock_doc
            cfg = DrawingConfig()
            adapter = GbDxfDocumentAdapter(cfg)
            self.assertGreaterEqual(mock_doc.styles.new.call_count, 1)
            self.assertEqual(mock_doc.layers.new.call_count, 7)
            adapter.add_text("测试文本", 10.0, 20.0, height=3.5, layer="BORDER_TITLE")
            mock_doc.modelspace().add_text.assert_called_once()


if __name__ == "__main__":
    unittest.main()

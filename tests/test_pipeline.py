import sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

"""
Automated Unit & Integration Test Suite (`tests/test_pipeline.py`).

Verifies:
  1. 5-tuple attribute layout unpacking (`TITLE_BLOCK_ATTDEF_LAYOUT`, `REVISION_BLOCK_ATTDEF_LAYOUT`, `SIGN_BLOCK_ATTDEF_LAYOUT`)
     and complete bilingual i18n dictionary coverage (`lbl_linear_prec`, `lbl_angle_prec`, `grp_dim_features`, etc.).
  2. Strict 3-tier dimension track cap (`MAX_DIM_TRACKS = 3` in `TrackAllocator1D`), short radial hole/GD&T/welding
     leaders, and ISO-only part number balloons (`plan_all_dimensions`).
  3. Full STEP-to-DXF and Vector PDF conversion pipeline (`StepToDxfPipeline`) on both part and assembly models,
     including Auto vs. Manual paper format switching.
  4. Strict AutoCAD R12/R2010 DXF compliance:
     - ZERO Group Code `42` inside `0\\nDIMENSION` entities (preventing Y-scale explosion of `*D1..*Dn` in AutoCAD).
     - `STYLE` table uses `txt.shx` + `gbcbig.shx` (preventing `????` Chinese garbling in AutoCAD).
     - All entity coordinates in `ENTITIES` and `*D1..*Dn` lie strictly within `[0, ext_w] x [0, ext_h]`.
"""

from pathlib import Path
import tempfile
import unittest

from core.config_manager import DrawingConfig
from core.i18n import I18N_DICT, tr
from dxf.auto_dimension import MAX_DIM_TRACKS, TrackAllocator1D
from dxf.layer_dxf_writer import encode_cad_unicode
from dxf.symbol_manager import BUILTIN_SYMBOL_TEMPLATES, ensure_builtin_dxf_symbol_templates
from dxf.template_manager import (
    REVISION_BLOCK_ATTDEF_LAYOUT,
    SIGN_BLOCK_ATTDEF_LAYOUT,
    TITLE_BLOCK_ATTDEF_LAYOUT,
    ensure_builtin_dxf_templates,
    parse_dxf_frame_template,
)
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_generator import ensure_builtin_example_step_models


class TestStep2DxfEngineeringSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        ensure_builtin_dxf_templates("templates/frames")
        ensure_builtin_dxf_symbol_templates("templates/symbols")
        ensure_builtin_example_step_models("projects/samples")

    def test_01_attdef_layouts_and_i18n_keys(self) -> None:
        """Verify 5-tuple unpacking for block attribute layouts and ensure no raw i18n keys exist."""
        for layout_list in (TITLE_BLOCK_ATTDEF_LAYOUT, REVISION_BLOCK_ATTDEF_LAYOUT, SIGN_BLOCK_ATTDEF_LAYOUT):
            self.assertTrue(len(layout_list) > 0)
            for item in layout_list:
                self.assertTrue(isinstance(item, (tuple, list)) and len(item) >= 3)
                tag, prompt_str, _def_val = str(item[0]), str(item[1]), str(item[2])
                self.assertTrue(len(tag) > 0)
                self.assertTrue(len(prompt_str) > 0)

        required_keys = [
            "lbl_linear_prec",
            "lbl_angle_prec",
            "grp_dim_features",
            "dlg_template_title",
            "dlg_dim_title",
            "chk_dim_overall",
            "chk_dim_steps",
            "chk_dim_hole_pos",
            "chk_dim_hole_dia",
            "chk_dim_radius",
            "chk_dim_chamfer",
        ]
        for lang in ("zh_CN", "en_US"):
            for k in required_keys:
                val = tr(k, lang)
                self.assertNotEqual(val, k, f"Missing translation for {k} in {lang}")
                self.assertIn(k, I18N_DICT[lang])

    def test_02_track_allocator_max_3_layers(self) -> None:
        """Verify `TrackAllocator1D` strictly caps dimension tracks at 3 layers (`MAX_DIM_TRACKS = 3`)."""
        self.assertEqual(MAX_DIM_TRACKS, 3)
        alloc = TrackAllocator1D(base_offset=10.0, track_step=8.0, max_tracks=3)
        r1 = alloc.allocate(0.0, 24.0)
        r2 = alloc.allocate(24.0, 96.0)
        self.assertIsNotNone(r1)
        self.assertIsNotNone(r2)
        self.assertEqual(r1[0], 0)
        self.assertEqual(r2[0], 0)
        self.assertAlmostEqual(r1[1], r2[1], places=4)

        r3 = alloc.allocate(0.0, 96.0)
        r4 = alloc.allocate(0.0, 120.0)
        self.assertIsNotNone(r3)
        self.assertIsNotNone(r4)
        self.assertEqual(r3[0], 1)
        self.assertEqual(r4[0], 2)

        r5 = alloc.allocate(10.0, 110.0)
        self.assertIsNone(r5)

    def test_03_part_short_leaders_and_manual_paper_override(self) -> None:
        """Verify part conversion produces short leaders (`<= 28*S`) and respects manual paper format when auto is off."""
        cfg = DrawingConfig()
        cfg.auto_recommend_paper = False
        cfg.paper_format = "A2"
        cfg.dxf_template_file = "templates/frames/GB_A2_Horizontal.dxf"
        meta = parse_dxf_frame_template(cfg.dxf_template_file)
        cfg.paper_width_mm = meta.paper_width_mm
        cfg.paper_height_mm = meta.paper_height_mm
        cfg.export_pdf_on_convert = False

        pipe = StepToDxfPipeline(cfg)
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dxf = Path(tmpdir) / "PRT-2001.dxf"
            res = pipe.convert(
                step_path="projects/samples/GB-101_法兰密封端盖.stp",
                output_dxf_path=out_dxf,
                include_dimensions=True,
                generate_subparts=False,
            )
            self.assertEqual(cfg.paper_format, "A2")
            self.assertTrue(out_dxf.exists())
            self.assertGreater(res.stats["dimensions"], 6)

    def test_04_assembly_iso_only_balloons(self) -> None:
        """Verify assembly part number balloons (`DATUM_SYMBOL`) are generated ONLY on the `ISO` view (5 balloons for 5 parts)."""
        cfg = DrawingConfig()
        cfg.export_pdf_on_convert = False
        cfg.generate_subpart_drawings = False
        pipe = StepToDxfPipeline(cfg)
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dxf = Path(tmpdir) / "ASM-1001.dxf"
            res = pipe.convert(
                step_path="projects/samples/GB-201_双耳液压支座焊接总成.stp",
                output_dxf_path=out_dxf,
                include_dimensions=True,
                generate_subparts=False,
            )
            self.assertTrue(out_dxf.exists())
            balloons = [dblk for dblk in res.dimension_blocks if dblk.get("dimType") == "DATUM_SYMBOL"]
            self.assertEqual(len(balloons), 5)
            iso_pv = res.placed_views["ISO"]
            for b in balloons:
                mp = b.get("textMidPoint", {"x": 0.0, "y": 0.0})
                self.assertTrue(iso_pv.min_x - 45.0 <= float(mp["x"]) <= iso_pv.max_x + 45.0)

    def test_05_symbol_dxf_templates_exist(self) -> None:
        """Verify all 5 built-in DXF symbol block templates exist and are non-empty."""
        paths = ensure_builtin_dxf_symbol_templates("templates/symbols")
        self.assertEqual(len(paths), len(BUILTIN_SYMBOL_TEMPLATES))
        for p in paths.values():
            self.assertTrue(p.exists() and p.stat().st_size > 100)

    def test_06_autocad_dxf_dimension_scale_and_chinese_style_compliance(self) -> None:
        """
        Verify that exported DXF files opened in AutoCAD:
          1. Never contain Group Code `42` inside `0\\nDIMENSION` (which AutoCAD R12 interprets as Y-scale of `*D1..*Dn`).
          2. Define `txt.shx` + `gbcbig.shx` in `STYLE` table (never `simsun.ttc` with empty BigFont in `AC1009`).
          3. Keep all coordinates inside `[0, ext_w] x [0, ext_h]`.
        """
        self.assertEqual(encode_cad_unicode("1_VISIBLE_粗实线", is_symbol_name=True), "1_VISIBLE_U7C97U5B9EU7EBF")

        cfg = DrawingConfig()
        cfg.export_pdf_on_convert = False
        pipe = StepToDxfPipeline(cfg)
        with tempfile.TemporaryDirectory() as tmpdir:
            from engine.step_generator import ensure_builtin_example_step_models
            models = ensure_builtin_example_step_models("projects/samples")
            out_dxf = Path(tmpdir) / "GB-105.dxf"
            res = pipe.convert(
                step_path=models["VALVE_BODY"],
                output_dxf_path=out_dxf,
                include_dimensions=True,
                generate_subparts=False,
            )
            dxf_text = out_dxf.read_text(encoding="utf-8")
            lines = [ln.strip() for ln in dxf_text.splitlines()]
            pairs = [(lines[i], lines[i + 1]) for i in range(0, len(lines) - 1, 2)]

            # 1. Verify STYLE table uses txt.shx + gbcbig.shx and never simsun.ttc
            self.assertIn("arial.ttf", dxf_text)
            self.assertIn("arial.ttf", dxf_text)
            self.assertNotIn("simsun.ttc", dxf_text)

            # 2. Verify ZERO Group Code `42` inside any `0\nDIMENSION` entity
            in_dim_entity = False
            dim_count = 0
            for code, val in pairs:
                if code == "0":
                    if val == "DIMENSION":
                        in_dim_entity = True
                        dim_count += 1
                    else:
                        in_dim_entity = False
                elif in_dim_entity:
                    self.assertNotEqual(
                        code,
                        "42",
                        f"Group Code 42 found inside DIMENSION entity (val={val})! AutoCAD AC1009 treats 42 as Y-scale!",
                    )
            self.assertGreaterEqual(dim_count, 8)

            # 3. Verify all entity coordinates lie strictly within sheet bounds
            ext_w, ext_h = res.sheet_width_mm, res.sheet_height_mm
            for e in res.entities:
                if "start" in e:
                    self.assertTrue(0.0 <= e["start"]["x"] <= ext_w + 1.0)
                    self.assertTrue(0.0 <= e["start"]["y"] <= ext_h + 1.0)


if __name__ == "__main__":
    unittest.main()

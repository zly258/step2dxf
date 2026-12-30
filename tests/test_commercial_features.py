from pathlib import Path
"""
Commercial-Grade 3-Stage Upgrade Regression Suite (`tests/test_commercial_features.py`).

Verifies:
  - Stage 1: Enterprise SHX+BigFont (`gbenor.shx` + `gbcbig.shx`), native `DIMSTYLE` table,
             `$DIMEXO` sync for TOUCH (0.0) vs GAP (1.5), and `DimensionSettingsDialog` controls.
  - Stage 2: GB/T 4458.1 Broken View (horizontal 2400mm beam & vertical 1800mm column with true
             unshortened dimension values & zero false chamfer on break zigzag), auto PCD pitch
             circle synthesis (`PCD Φ210` + `6×Φ18 均布`), and Coordinate Hole Table (`坐标孔表`).
  - Stage 3: Interactive 2-click manual dimensioning on PySide6 2D canvas with geometry snapping,
             persistence into `config.manual_dimensions`, DXF export, and Undo support.
"""

import math
import os
import tempfile
import unittest

from core.config_manager import DrawingConfig
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_generator import write_valid_ap214_step_file


class TestCommercialFeatures(unittest.TestCase):
    def test_01_enterprise_shx_bigfont_dimstyle_and_dimexo_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            cfg.dxf_font_preset = "GB_SHX_BIGFONT"
            cfg.dim_ext_line_mode = "TOUCH"
            dxf_touch = os.path.join(td, "touch.dxf")
            StepToDxfPipeline(cfg).convert(
                "projects/samples/GB-101_法兰密封端盖.stp",
                output_dxf_path=dxf_touch,
                force_recalculate_hlr=True,
            )
            txt = open(dxf_touch, encoding="utf-8").read()
            import re
            self.assertIn("gbenor.shx", txt)
            self.assertIn("gbcbig.shx", txt)
            self.assertIn("DIMSTYLE", txt)
            self.assertIn("GB_DIM_STYLE", txt)
            # 兼容 R2010 (ezdxf) 与 R12 两种头变量格式校验 $DIMEXO == 0.0
            self.assertRegex(txt, r"\$DIMEXO\s+40\s+0\.0+")

            cfg_gap = DrawingConfig()
            cfg_gap.projects_root_dir = td
            cfg_gap.dim_ext_line_mode = "GAP"
            dxf_gap = os.path.join(td, "gap.dxf")
            StepToDxfPipeline(cfg_gap).convert(
                "projects/samples/GB-101_法兰密封端盖.stp",
                output_dxf_path=dxf_gap,
                force_recalculate_hlr=True,
            )
            txt_gap = open(dxf_gap, encoding="utf-8").read()
            self.assertRegex(txt_gap, r"\$DIMEXO\s+40\s+1\.50*")

    def test_02_broken_view_horizontal_and_vertical_true_dimensions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # Horizontal 2400mm slender beam
            stp_h = write_valid_ap214_step_file(
                os.path.join(td, "BRK-H.stp"), "连铸导轨超细长梁", "BRK-H",
                boxes=[(0, 0, 0, 2400, 40, 35)],
                holes=[
                    {"center": (60, 20, 17.5), "axis": (0, 0, 1), "radius": 8, "depth": 35},
                    {"center": (2340, 20, 17.5), "axis": (0, 0, 1), "radius": 8, "depth": 35},
                ],
                single_solid=True,
            )
            cfg_h = DrawingConfig()
            cfg_h.projects_root_dir = td
            res_h = StepToDxfPipeline(cfg_h).convert(stp_h, output_dxf_path=os.path.join(td, "h.dxf"), force_recalculate_hlr=True)
            fv_h = res_h.placed_views["FRONT"]
            self.assertIsNotNone(fv_h.break_info)
            self.assertEqual(fv_h.break_info["axis"], "X")
            txts_h = [d.get("displayText", d.get("text", "")) for d in res_h.dimension_blocks]
            self.assertIn("2400", txts_h)
            self.assertIn("2280", txts_h)
            self.assertFalse(any("45°" in t for t in txts_h))

            # Vertical 1800mm slender column
            stp_v = write_valid_ap214_step_file(
                os.path.join(td, "BRK-V.stp"), "轧机立柱细长轴", "BRK-V",
                boxes=[(0, 0, 0, 140, 120, 1800)],
                holes=[{"center": (70, 60, 120), "axis": (0, 1, 0), "radius": 18, "depth": 120}],
                single_solid=True,
            )
            cfg_v = DrawingConfig()
            cfg_v.projects_root_dir = td
            res_v = StepToDxfPipeline(cfg_v).convert(stp_v, output_dxf_path=os.path.join(td, "v.dxf"), force_recalculate_hlr=True)
            fv_v = res_v.placed_views["FRONT"]
            self.assertIsNotNone(fv_v.break_info)
            self.assertEqual(fv_v.break_info["axis"], "Y")
            txts_v = [d.get("displayText", d.get("text", "")) for d in res_v.dimension_blocks]
            self.assertIn("1800", txts_v)

    def test_03_auto_pcd_synthesis_and_coordinate_hole_table(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            holes = [{"center": (150, 150, 18), "axis": (0, 0, 1), "radius": 45, "depth": 36}]
            for i in range(6):
                ang = math.radians(i * 60.0)
                holes.append({
                    "center": (150 + 105 * math.cos(ang), 150 + 105 * math.sin(ang), 18),
                    "axis": (0, 0, 1),
                    "radius": 9.0,
                    "depth": 36,
                })
            stp = write_valid_ap214_step_file(
                os.path.join(td, "FLG-PCD.stp"), "冶金高压管道多孔法兰", "FLG-PCD",
                boxes=[(0, 0, 0, 300, 300, 36)],
                holes=holes,
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "flg.dxf"), force_recalculate_hlr=True)
            txts = [d.get("displayText", d.get("text", "")) for d in res.dimension_blocks]
            self.assertTrue(any("PCD" in t and "210" in t for t in txts), f"Missing PCD callout: {txts}")
            self.assertTrue(any("6×Φ18" in t for t in txts), f"Missing 6x18 EQS callout: {txts}")
            self.assertTrue(any("坐标孔表" in str(e.get("text", "")) for e in res.entities))
            self.assertTrue(any("O(0,0)" in str(e.get("text", "")) for e in res.entities))

    def test_04_autocad_r12_integrity_merged_dxf_and_ui_polish(self) -> None:
        """Verify strict AutoCAD R12 DXF integrity, horizontal multi-sheet merged DXF, unified YaHei font,
        removal of manual dimensioning, and drag-lock (no auto-relayout on manual drag)."""
        from dxf.layer_dxf_writer import validate_r12_dxf_integrity
        from gui.convert_worker import perform_export_all_dxf

        with tempfile.TemporaryDirectory() as td:
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg.projects_root_dir = td
            cfg.dxf_font_preset = "GB_SHX_BIGFONT"
            res_asm = StepToDxfPipeline(cfg).convert(
                "projects/samples/GB-201_双耳液压支座焊接总成.stp",
                output_dxf_path=os.path.join(td, "asm.dxf"),
                force_recalculate_hlr=True,
            )
            # 1. 校验 R12 兜底路径严格合规，同时校验实际生成的 R2010/R12 DXF 可被 ezdxf 无错加载
            import io
            import ezdxf
            from dxf.layer_dxf_writer import serialize_gb_dxf_document
            r12_txt = serialize_gb_dxf_document(
                res_asm.entities, res_asm.dimension_blocks, cfg,
                block_defs=res_asm.block_defs, block_inserts=res_asm.block_inserts,
            )
            errs = validate_r12_dxf_integrity(r12_txt)
            self.assertEqual(errs, [], f"AutoCAD R12 DXF errors: {errs}")
            self.assertTrue(all(ord(c) < 128 for c in r12_txt))
            doc_asm = ezdxf.read(io.StringIO(res_asm.dxf_content))
            self.assertFalse(doc_asm.audit().has_errors)

            # 2. Merged single-DXF horizontal export of assembly + all parts
            out_dir = Path(td) / "merged_out"
            out_dir.mkdir(parents=True, exist_ok=True)
            files, _master, _cache = perform_export_all_dxf(
                cfg, out_dir, res_asm, {}, merge_single_dxf=True
            )
            self.assertEqual(len(files), 1)
            self.assertTrue(files[0].name.endswith("_全部合并.dxf"))
            merged_txt = files[0].read_text(encoding="utf-8")
            if "AC1009" in merged_txt[:200]:
                m_errs = validate_r12_dxf_integrity(merged_txt)
                self.assertEqual(m_errs, [], f"Merged DXF AutoCAD R12 errors: {m_errs}")
            else:
                doc_merged = ezdxf.read(io.StringIO(merged_txt))
                self.assertFalse(doc_merged.audit().has_errors)
            # Must contain multiple horizontally offset sheet title blocks (S1_TITLE_BLOCK, S2_TITLE_BLOCK...)
            self.assertIn("S1_TITLE_BLOCK", merged_txt)
            self.assertIn("S2_TITLE_BLOCK", merged_txt)

        # 3. Verify manual dimensioning removed, Microsoft YaHei unified, and drag-lock present
        gui_src = Path("src/gui/pyside_app.py").read_text(encoding="utf-8")
        self.assertNotIn("act_manual_dim", gui_src)
        self.assertNotIn("PICK_MANUAL_DIM", gui_src)
        self.assertIn("Microsoft YaHei", gui_src)
        self.assertIn("PingFang SC", gui_src)
        self.assertIn("Noto Sans CJK SC", gui_src)
        self.assertIn("_pin_all_current_view_positions", gui_src)
        self.assertIn("lock_sheet_layout=True", gui_src)

    def test_05_strict_integer_scales_only(self) -> None:
        import re
        from core.config_manager import STANDARD_SCALES
        from dxf.view_layout import CANDIDATE_SCALES_LADDER

        pat = re.compile(r"^(\d+:1|1:\d+)$")
        for lbl in STANDARD_SCALES:
            self.assertRegex(lbl, pat, f"Decimal scale not allowed in STANDARD_SCALES: {lbl}")
        for lbl, _v in CANDIDATE_SCALES_LADDER:
            self.assertRegex(lbl, pat, f"Decimal scale not allowed in CANDIDATE_SCALES_LADDER: {lbl}")


    def test_06_native_ui_streamlined_menus_and_desensitized_samples(self):
        """Verify 100% native UI (no custom QSS), streamlined 4-menu shortcuts, no LLM review, no manual symbol placement, and no GB-102/103."""
        gui_src = Path("src/gui/pyside_app.py").read_text(encoding="utf-8")
        self.assertNotIn("INDUSTRIAL_WORKBENCH_QSS", gui_src)
        self.assertNotIn("setStyleSheet(", gui_src)
        self.assertNotIn("LlmReviewDialog", gui_src)
        self.assertNotIn("btn_place_manual_sym", gui_src)
        self.assertNotIn("grp_manual_sym", gui_src)
        self.assertNotIn("menu_dirs", gui_src)
        self.assertIn('QKeySequence("Ctrl+Shift+S")', gui_src)
        self.assertIn('QKeySequence("F5")', gui_src)
        self.assertIn('QKeySequence("Ctrl+G")', gui_src)
        self.assertNotIn("GB-102", gui_src)
        self.assertNotIn("GB-103", gui_src)

    def test_07_tech_reqs_fixed_above_title_block_and_iso_planar_hlr(self):
        """Verify Technical Requirements default strictly above Title Block and ISO planar-face HLR keeps outer contours."""
        with tempfile.TemporaryDirectory() as td:
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg.projects_root_dir = td
            cfg.tech_reqs_custom_xy = []
            res = StepToDxfPipeline(cfg).convert(
                "projects/samples/GB-105_高压化工三通法兰截止阀体.stp",
                output_dxf_path=os.path.join(td, "gb105.dxf"),
                force_recalculate_hlr=True,
            )
            S = cfg.effective_annot_scale()
            S_paper = cfg.dimscale if cfg.dimscale > 0 else 1.0
            tb_x = res.sheet_width_mm - cfg.paper_margin_other_mm * S_paper - min(180.0 * S, res.sheet_width_mm)
            tb_top = cfg.paper_margin_other_mm * S_paper + 36.0 * S
            tr_ents = [e for e in res.entities if e.get("custom_tag") == "TECH_REQS" and e.get("kind") == "TEXT"]
            self.assertTrue(len(tr_ents) >= 2)
            for e in tr_ents:
                self.assertGreaterEqual(e["position"]["x"], tb_x - 1.0, "Tech reqs drifted left of Title Block")
                self.assertGreaterEqual(e["position"]["y"], tb_top - 1.0, "Tech reqs overlapped Title Block")
            # ISO view should retain complete planar + cylindrical contour segments
            self.assertIn("ISO", res.placed_views)
            self.assertGreaterEqual(len(res.placed_views["ISO"].visible_segments), 60)


    def test_08_right_bottom_log_flexible_paper_scale_ezdxf_and_docs(self):
        """Verify right-bottom log panel, custom paper & editable scale, native ezdxf R2010 writer, and docs."""
        gui_src = Path("src/gui/pyside_app.py").read_text(encoding="utf-8")
        self.assertIn("self.right_splitter = QSplitter(Qt.Vertical", gui_src)
        self.assertIn("self.txt_run_log = QPlainTextEdit", gui_src)
        self.assertIn("def append_log(", gui_src)
        self.assertIn("self.spn_paper_w = QDoubleSpinBox()", gui_src)
        self.assertIn("self.chk_auto_scale = QCheckBox(", gui_src)
        self.assertIn("self.cmb_scale_mode.setEditable(True)", gui_src)
        self.assertIn("def parse_custom_scale_input(", gui_src)

        dxf_src = Path("src/dxf/layer_dxf_writer.py").read_text(encoding="utf-8")
        self.assertIn("def serialize_gb_dxf_via_ezdxf(", dxf_src)
        self.assertIn('doc = ezdxf.new("R2010", setup=False)', dxf_src)
        self.assertIn("msp.add_linear_dim(", dxf_src)
        self.assertIn('"2", "VIEW"', dxf_src)
        self.assertIn('"2", "UCS"', dxf_src)

        for doc_p in ("docs/使用手册.md", "docs/项目架构文档.md", "README.md"):
            self.assertTrue(Path(doc_p).is_file() and Path(doc_p).stat().st_size > 1000, f"Missing/empty doc: {doc_p}")


    def test_09_serialize_gb_dxf_via_ezdxf_full_execution(self):
        """Execute every branch of serialize_gb_dxf_via_ezdxf with a strict mock ezdxf to catch any NameError/TypeError."""
        import dxf.layer_dxf_writer as ldw
        from types import SimpleNamespace

        class _MockDxf:
            def __init__(self, **kw):
                self.__dict__.update(kw)

        class _MockEnt:
            def __init__(self):
                self.dxf = _MockDxf()
            def add_attrib(self, **kw):
                return _MockEnt()

        class _MockLayout:
            def __init__(self):
                self.items = []
            def add_line(self, a, b, dxfattribs=None):
                self.items.append(("LINE", a, b, dxfattribs)); return _MockEnt()
            def add_circle(self, c, radius, dxfattribs=None):
                self.items.append(("CIRCLE", c, radius, dxfattribs)); return _MockEnt()
            def add_arc(self, c, radius, start_angle, end_angle, dxfattribs=None):
                self.items.append(("ARC", c, radius, start_angle, end_angle)); return _MockEnt()
            def add_solid(self, pts, dxfattribs=None):
                self.items.append(("SOLID", pts)); return _MockEnt()
            def add_text(self, txt, height=3.5, rotation=0.0, dxfattribs=None):
                self.items.append(("TEXT", txt, height)); return _MockEnt()
            def add_attdef(self, **kw):
                self.items.append(("ATTDEF", kw)); return _MockEnt()
            def add_blockref(self, name, insert, dxfattribs=None):
                e = _MockEnt(); self.items.append(("INSERT", name, insert)); return e
            def add_linear_dim(self, **kw):
                self.items.append(("DIMENSION", kw))
                return SimpleNamespace(render=lambda: None)

        class _MockTable(dict):
            def new(self, name, dxfattribs=None):
                obj = _MockLayout() if self._is_blocks else _MockEnt()
                self[name] = obj
                return obj
            def add(self, name, **kw):
                obj = _MockEnt(); self[name] = obj; return obj
            def __init__(self, is_blocks=False):
                super().__init__()
                self._is_blocks = is_blocks

        class _MockDoc:
            def __init__(self):
                self.units = 4
                self.header = {}
                self.styles = _MockTable()
                self.layers = _MockTable()
                self.linetypes = _MockTable()
                self.dimstyles = _MockTable()
                self.blocks = _MockTable(is_blocks=True)
                self._msp = _MockLayout()
            def modelspace(self):
                return self._msp
            def set_modelspace_vport(self, height, center):
                pass
            def audit(self):
                return SimpleNamespace(has_errors=False, fix_all=lambda: None)
            def write(self, buf):
                buf.write("0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n")

        mock_ez = SimpleNamespace(new=lambda ver, setup=True: _MockDoc(), units=SimpleNamespace(MM=4))
        orig_ez = ldw.ezdxf
        try:
            ldw.ezdxf = mock_ez
            with tempfile.TemporaryDirectory() as td:
                cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
                cfg.projects_root_dir = td
                res = StepToDxfPipeline(cfg).convert(
                    "projects/samples/GB-202_大型辊道传动轴承座总成.stp",
                    os.path.join(td, "gb202.dxf"),
                    force_recalculate_hlr=True,
                )
                out_str = ldw.serialize_gb_dxf_via_ezdxf(
                    res.entities, res.dimension_blocks, cfg,
                    block_defs=res.block_defs, block_inserts=res.block_inserts,
                )
                self.assertIn("EOF", out_str)
        finally:
            ldw.ezdxf = orig_ez


    def test_10_custom_scale_merged_pdf_and_statusbar_lang_toggle(self):
        """Verify custom manual scale (e.g. 1:15) is honored by layout engine, merged multi-page PDF has all sheets,
        symbol previews are corrected, and bottom-right status bar language toggle exists."""
        from gui.convert_worker import perform_export_all_pdf
        from pypdf import PdfReader

        with tempfile.TemporaryDirectory() as td:
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg.projects_root_dir = td
            cfg.auto_view_scale = False
            cfg.auto_dimscale = False
            cfg.auto_recommend_paper = False
            cfg.scale_label = "1:15"
            cfg.dimscale = 15.0
            res_custom = StepToDxfPipeline(cfg).convert(
                "projects/samples/GB-105_高压化工三通法兰截止阀体.stp",
                os.path.join(td, "custom15.dxf"),
                force_recalculate_hlr=True,
            )
            self.assertEqual(res_custom.scale_label, "1:15")
            self.assertAlmostEqual(cfg.dimscale, 15.0, places=2)

            cfg2 = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg2.projects_root_dir = td
            res_asm = StepToDxfPipeline(cfg2).convert(
                "projects/samples/GB-201_双耳液压支座焊接总成.stp",
                os.path.join(td, "asm.dxf"),
                force_recalculate_hlr=True,
            )
            merged_pdf = Path(td) / "GB-201_全部合并.pdf"
            out_p, _m, _c, page_cnt = perform_export_all_pdf(cfg2, merged_pdf, res_asm, {}, color_mode="COLOR")
            self.assertTrue(out_p.is_file() and out_p.stat().st_size > 2000)
            self.assertEqual(page_cnt, 6)
            reader = PdfReader(str(out_p))
            self.assertEqual(len(reader.pages), 6)

        gui_src = Path("src/gui/pyside_app.py").read_text(encoding="utf-8")
        self.assertIn("self.btn_lang_toggle = QPushButton(", gui_src)
        self.assertIn("def on_toggle_language_quick(", gui_src)
        self.assertIn("self.m_export_all_pdf", gui_src)
        dp_src = Path("src/gui/dialog_previews.py").read_text(encoding="utf-8")
        self.assertIn("Ra3.2", dp_src)
        self.assertIn("def _draw_filled_arrow(", dp_src)
        self.assertIn("def _draw_oblique_tick(", dp_src)


    def test_11_3d_viewer_drills_holes_on_builtin_parametric_steps(self):
        """Verify occ_3d_viewer does not short-circuit built-in parametric STEP samples to un-pierced box shells."""
        v3d_src = Path("src/gui/occ_3d_viewer.py").read_text(encoding="utf-8")
        self.assertIn("is_step2dxf_sample", v3d_src)
        self.assertIn("if not (is_step2dxf_sample and has_parsed_cyls):", v3d_src)
        self.assertIn("BRepAlgoAPI_Cut(solid, cyl_s)", v3d_src)
        self.assertIn("cut_len = span + 2.0", v3d_src)


    def test_12_authentic_equipment_drawing_no_fabricated_symbols_by_default(self):
        """Verify default drawings never fabricate GD&T, welding, or random local Ra symbols while keeping real dims + top-right Ra 6.3."""
        with tempfile.TemporaryDirectory() as td:
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg.projects_root_dir = td
            self.assertFalse(cfg.enable_gdt_annotations)
            self.assertFalse(cfg.enable_welding_symbols)
            self.assertFalse(cfg.enable_local_roughness_guesses)
            self.assertEqual(cfg.text_height_mm, 4.8)
            res = StepToDxfPipeline(cfg).convert(
                "projects/samples/GB-105_高压化工三通法兰截止阀体.stp",
                os.path.join(td, "gb105_clean.dxf"),
                force_recalculate_hlr=True,
            )
            dim_types = {d.get("dimType") for d in res.dimension_blocks}
            self.assertNotIn("GDT_FRAME", dim_types)
            self.assertNotIn("DATUM_TARGET", dim_types)
            self.assertNotIn("WELDING_SYMBOL", dim_types)
            self.assertNotIn("SURFACE_FINISH", dim_types)
            gen_ra = [e for e in res.entities if e.get("custom_tag") == "GEN_ROUGHNESS"]
            self.assertTrue(len(gen_ra) > 0)


    def test_13_dimension_dimscale_matches_sheet_scale_and_aligned_text(self):
        """Verify native DIMENSION entities receive exact DIMSCALE matching scale_label (e.g. 1:2 -> 2.0)
        and preserve the planner-selected native text midpoint without changing measurement."""
        import dxf.layer_dxf_writer as ldw
        from types import SimpleNamespace

        recorded_dims = []
        class _MDxf:
            def __init__(self, **kw): self.__dict__.update(kw)
        class _MEnt:
            def __init__(self): self.dxf = _MDxf()
            def add_attrib(self, **kw): return _MEnt()
        class _MLayout:
            def add_line(self, *a, **kw): return _MEnt()
            def add_circle(self, *a, **kw): return _MEnt()
            def add_arc(self, *a, **kw): return _MEnt()
            def add_solid(self, *a, **kw): return _MEnt()
            def add_text(self, *a, **kw): return _MEnt()
            def add_attdef(self, **kw): return _MEnt()
            def add_blockref(self, *a, **kw): return _MEnt()
            def add_linear_dim(self, **kw):
                recorded_dims.append(kw)
                return SimpleNamespace(render=lambda: None)
        class _MTbl(dict):
            def __init__(self, is_b=False): super().__init__(); self._b = is_b
            def new(self, name, dxfattribs=None): o = _MLayout() if self._b else _MEnt(); self[name] = o; return o
            def add(self, n, **kw): o = _MEnt(); self[n] = o; return o
        class _MDoc:
            def __init__(self):
                self.units = 4; self.header = {}; self.styles = _MTbl(); self.layers = _MTbl()
                self.linetypes = _MTbl(); self.dimstyles = _MTbl(); self.blocks = _MTbl(True)
                self._msp = _MLayout()
            def modelspace(self): return self._msp
            def set_modelspace_vport(self, **kw): pass
            def audit(self): return SimpleNamespace(has_errors=False, fix_all=lambda: None)
            def write(self, buf): buf.write("0\nEOF\n")

        orig_ez = ldw.ezdxf
        try:
            ldw.ezdxf = SimpleNamespace(new=lambda ver, setup=False: _MDoc(), units=SimpleNamespace(MM=4))
            with tempfile.TemporaryDirectory() as td:
                cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
                cfg.projects_root_dir = td
                res = StepToDxfPipeline(cfg).convert(
                    "projects/samples/GB-106_五级重型圆柱齿轮传动轴.stp",
                    os.path.join(td, "gb106.dxf"),
                    force_recalculate_hlr=True,
                )
                # 清空 convert() 期间记录，仅验证 stale_cfg 同步至 1:2 (dimscale=2.0) 后的写出行为
                recorded_dims.clear()
                stale_cfg = DrawingConfig()
                stale_cfg.scale_label = "1:2"
                stale_cfg.dimscale = 1.0
                ldw.serialize_gb_dxf_via_ezdxf(
                    res.entities, res.dimension_blocks, stale_cfg,
                    block_defs=res.block_defs, block_inserts=res.block_inserts,
                )
                self.assertTrue(len(recorded_dims) >= 5)
                for dk in recorded_dims:
                    self.assertAlmostEqual(dk["override"]["dimscale"], 2.0, places=3)
                # Preserve the exact planned position, including small collision-
                # avoidance shifts, rather than silently recentering on export.
                planned = {(round(float(d["defPoint1"]["x"]),4), round(float(d["defPoint1"]["y"]),4),
                            round(float(d["defPoint2"]["x"]),4), round(float(d["defPoint2"]["y"]),4)):
                           (float(d["textMidPoint"]["x"]),float(d["textMidPoint"]["y"]))
                           for d in res.dimension_blocks if d.get("dimType") in ("LINEAR_H","LINEAR_V")}
                for dk in recorded_dims:
                    p1,p2=dk["p1"],dk["p2"]
                    self.assertEqual(dk["location"],planned[tuple(round(float(v),4) for v in (*p1,*p2))])
        finally:
            ldw.ezdxf = orig_ez

if __name__ == "__main__":
    unittest.main()

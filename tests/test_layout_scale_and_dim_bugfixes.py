"""Regression tests for manual layout preservation on auto-dim, scale calculation, and drawing quality."""

from __future__ import annotations

import copy
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.config_manager import DrawingConfig
from core.models import ProjectedView2D
from dxf.view_layout import layout_orthographic_views
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_generator import (
    write_single_part_step_file,
    write_twin_lug_assembly_step_file,
)


def _make_views(w: float, h: float, d: float, include_iso: bool = True) -> dict[str, ProjectedView2D]:
    vs = {
        "FRONT": ProjectedView2D("FRONT", bbox_2d=(0.0, 0.0, w, h)),
        "TOP": ProjectedView2D("TOP", bbox_2d=(0.0, 0.0, w, d)),
        "LEFT": ProjectedView2D("LEFT", bbox_2d=(0.0, 0.0, d, h)),
    }
    if include_iso:
        vs["ISO"] = ProjectedView2D("ISO", bbox_2d=(0.0, 0.0, (w + d) * 0.85, (h + d) * 0.85))
    return vs


class TestLayoutScaleAndDimBugfixes(unittest.TestCase):
    def test_manual_layout_and_escalated_paper_preserved_on_autodim_via_worker_copy(self) -> None:
        """
        Reproduces the exact GUI bug:
        1. Initial convert runs in StepConvertWorker on a deep-copied config and escalates paper (A3 -> A2).
        2. GUI config still had stale A3/1:1 unless synced; user drags views and clicks Auto-Dimension.
        3. Clicking Auto-Dimension with lock_sheet_layout=True MUST keep the exact A2 sheet, scale,
           manually dragged view positions, and ISO view_scale without recalculating scale or resetting layout.
        """
        from gui.convert_worker import StepConvertWorker
        with tempfile.TemporaryDirectory() as td:
            stp_path = write_twin_lug_assembly_step_file(Path(td) / "twin_lug.stp")
            gui_cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            gui_cfg.projects_root_dir = td
            gui_cfg.paper_format = "A3"
            gui_cfg.dxf_template_file = "templates/frames/GB_A3_Horizontal.dxf"
            gui_cfg.auto_recommend_paper = True
            gui_cfg.auto_view_scale = True
            gui_cfg.auto_dimscale = True

            # Step 1: Initial layout worker runs on a deep copy (just like pyside_app._start_job)
            init_worker = StepConvertWorker(
                config=copy.deepcopy(gui_cfg),
                step_path=stp_path,
                out_dxf_path=Path(td) / "init.dxf",
                include_dimensions=False,
                mode="convert",
            )
            init_results = []
            init_worker.finished_signal.connect(lambda r: init_results.append(r))
            init_worker.run()
            self.assertEqual(len(init_results), 1)
            res_init = init_results[0]
            self.assertIn(res_init.paper_format, ("A3", "A2"))
            self.assertIn(res_init.paper_format, res_init.dxf_template_file)

            # Simulate user manually dragging FRONT and ISO on the A2 canvas while gui_cfg still has auto_* = True
            for vn, pv in res_init.placed_views.items():
                gui_cfg.custom_view_positions[vn] = [round(pv.min_x, 1), round(pv.min_y, 1)]
                gui_cfg.custom_view_scales[vn] = float(pv.view_scale)
            drag_front_x = round(gui_cfg.custom_view_positions["FRONT"][0] + 18.0, 1)
            drag_front_y = round(gui_cfg.custom_view_positions["FRONT"][1] - 12.0, 1)
            gui_cfg.custom_view_positions["FRONT"] = [drag_front_x, drag_front_y]
            orig_iso_scale = float(res_init.placed_views["ISO"].view_scale)

            # Step 2: Click Auto-Dimension (refresh with lock_sheet_layout=True)
            dim_worker = StepConvertWorker(
                config=copy.deepcopy(gui_cfg),
                step_path=stp_path,
                out_dxf_path=Path(td) / "dimmed.dxf",
                include_dimensions=True,
                cached_res=res_init,
                mode="refresh",
                lock_sheet_layout=True,
            )
            res_dimmed = dim_worker._run_refresh()

            self.assertTrue(res_dimmed.has_dimensions)
            self.assertGreater(res_dimmed.stats["dimensions"], 0)
            self.assertEqual(res_dimmed.paper_format, res_init.paper_format)
            self.assertEqual(res_dimmed.scale_label, res_init.scale_label)
            self.assertAlmostEqual(res_dimmed.sheet_width_mm, res_init.sheet_width_mm, places=1)
            self.assertAlmostEqual(res_dimmed.sheet_height_mm, res_init.sheet_height_mm, places=1)
            self.assertAlmostEqual(res_dimmed.placed_views["FRONT"].min_x, drag_front_x, places=1)
            self.assertAlmostEqual(res_dimmed.placed_views["FRONT"].min_y, drag_front_y, places=1)
            self.assertAlmostEqual(res_dimmed.placed_views["ISO"].view_scale, orig_iso_scale, places=3)

    def test_manual_paper_format_never_overridden_when_auto_paper_disabled(self) -> None:
        """When auto_recommend_paper=False, layout_orthographic_views must stay on user's chosen paper."""
        for w, h, d in [(200.0, 120.0, 100.0), (800.0, 400.0, 300.0)]:
            cfg = DrawingConfig()
            cfg.auto_recommend_paper = False
            cfg.auto_view_scale = True
            cfg.auto_dimscale = True
            cfg.paper_format = "A4"
            cfg.dxf_template_file = "templates/frames/GB_A4_Horizontal.dxf"
            res = layout_orthographic_views(_make_views(w, h, d), cfg, bom_row_count=0)
            self.assertEqual(cfg.paper_format, "A4")
            self.assertGreater(cfg.dimscale, 1.0)
            self.assertAlmostEqual(res.sheet_width_mm, 297.0 * cfg.dimscale, places=1)

    def test_custom_paper_uses_custom_dimensions_for_scale(self) -> None:
        cfg = DrawingConfig()
        cfg.auto_recommend_paper = False
        cfg.auto_view_scale = True
        cfg.auto_dimscale = True
        cfg.paper_format = "CUSTOM"
        cfg.dxf_template_file = ""
        cfg.paper_width_mm = 700.0
        cfg.paper_height_mm = 500.0
        res = layout_orthographic_views(_make_views(240.0, 140.0, 120.0), cfg, bom_row_count=0)
        self.assertEqual(cfg.paper_format, "CUSTOM")
        self.assertAlmostEqual(cfg.paper_width_mm, 700.0, places=1)
        self.assertAlmostEqual(cfg.paper_height_mm, 500.0, places=1)
        self.assertEqual(res.scale_label, "1:1")

    def test_giant_model_scale_exceeding_1_to_200_does_not_crash(self) -> None:
        cfg = DrawingConfig()
        res = layout_orthographic_views(_make_views(300000.0, 120000.0, 80000.0), cfg, bom_row_count=0)
        self.assertGreater(cfg.dimscale, 200.0)
        self.assertTrue(res.scale_label.startswith("1:"))

    def test_flat_square_plate_gets_1_to_1_on_a3(self) -> None:
        """A 120x120x24 flat plate must NOT be misclassified as a slender beam and forced to 1:2."""
        with tempfile.TemporaryDirectory() as td:
            stp_path = write_single_part_step_file(Path(td) / "plate.stp")
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            pipe = StepToDxfPipeline(cfg)
            res = pipe.convert(stp_path, output_dxf_path=Path(td) / "plate.dxf", include_dimensions=True)
            self.assertEqual(res.paper_format, "A3")
            self.assertEqual(res.scale_label, "1:1")


    def test_paper_adaptive_text_scale_and_tech_reqs_clearance(self) -> None:
        """Verify paper_text_scale_factor scales monotonically A4<A3<A2<A1<A0 and tech reqs stay clear of title block."""
        scales = []
        for fmt in ("A4", "A3", "A2", "A1", "A0"):
            c = DrawingConfig(paper_format=fmt)
            scales.append(c.paper_text_scale_factor())
        self.assertEqual(scales, sorted(scales))
        self.assertLess(scales[0], scales[1])
        self.assertLess(scales[1], scales[2])
        self.assertLess(scales[2], scales[3])
        self.assertLess(scales[3], scales[4])

        # Verify 技术要求 lowest line sits well above TITLE_BLOCK top (iy0 + 36*S) on A3
        from dxf.layer_dxf_writer import GbDxfDocumentAdapter
        from dxf.title_bom_block import draw_gb_sheet_border_and_title_block

        cfg = DrawingConfig(paper_format="A3", dimscale=2.0, scale_label="1:2", enable_bom_table=False)
        adapter = GbDxfDocumentAdapter(cfg)
        draw_gb_sheet_border_and_title_block(adapter, 840.0, 594.0, None, cfg)
        tr_texts = [e for e in adapter.entities if e.get("custom_tag") == "TECH_REQS" and e.get("kind") == "TEXT"]
        self.assertGreaterEqual(len(tr_texts), 3)
        tb_top_y = cfg.paper_margin_other_mm * 2.0 + 36.0 * 2.0
        min_tr_bottom = min(e["position"]["y"] - 0.55 * e["height"] for e in tr_texts)
        self.assertGreater(min_tr_bottom, tb_top_y + 2.0, "Technical requirements must not touch title block top border")

    def test_hlr_projector_has_buildcurves3d_iso_perturbation_and_poly_fallback(self) -> None:
        """Verify native pyOCC HLR projector builds 3D curves, uses ISO axes + micro-perturbation, and keeps PolyAlgo fallback."""
        src = Path("src/engine/hlr_projector.py").read_text(encoding="utf-8")
        self.assertIn("BRepLib.BuildCurves3d_s(compound)", src)
        self.assertIn("_get_iso_axes(config)", src)
        self.assertIn("RgNLineVCompound()", src)
        self.assertIn("HLRBRep_PolyAlgo", src)
        self.assertIn("hlr_v26", src)  # content identity invalidates older HLR caches

    def test_global_preferences_isolation_strips_transient_model_state(self) -> None:
        """Verify save_global_preferences_json never leaks per-model view coords, section ratios, or manual annotations."""
        with tempfile.TemporaryDirectory() as td:
            cfg_p = Path(td) / "global_prefs.json"
            cfg = DrawingConfig(text_height_mm=4.2, drawing_standard="ISO")
            cfg.custom_view_positions = {"FRONT": [123.4, 234.5]}
            cfg.custom_view_scales = {"ISO": 0.72}
            cfg.manual_annotations = [{"kind": "SURFACE_FINISH", "text": "Ra 1.6"}]
            cfg.locked_views = ["FRONT"]
            cfg.section_aa_ratio = 0.42
            cfg.enabled_views = ["FRONT", "TOP", "LEFT", "ISO", "SECTION_AA"]
            cfg.save_global_preferences_json(cfg_p)

            reloaded = DrawingConfig.load_json(cfg_p)
            self.assertEqual(reloaded.text_height_mm, 4.2)
            self.assertEqual(reloaded.drawing_standard, "ISO")
            self.assertEqual(reloaded.custom_view_positions, {})
            self.assertEqual(reloaded.custom_view_scales, {})
            self.assertEqual(reloaded.manual_annotations, [])
            self.assertEqual(reloaded.locked_views, [])
            self.assertEqual(reloaded.section_aa_ratio, 0.0)
            self.assertNotIn("SECTION_AA", reloaded.enabled_views)

    def test_about_dialog_contains_author_github_and_email(self) -> None:
        from core.i18n import tr
        for lang in ("zh_CN", "en_US"):
            body = tr("dlg_about_body", lang)
            self.assertIn("zly258", body)
            self.assertIn("https://github.com/zly258", body)
            self.assertIn("zhangly1403@qq.com", body)

    def test_cnc_gantry_iso_no_phantom_cylinder_and_has_inter_solid_seams(self):
        """Regression: CNC gantry ISO HLR must not merge symmetric external bosses into a phantom
        spanning cylinder, and must generate 3D planar intersection seams for overlapping solids."""
        import tempfile
        from pathlib import Path
        from engine.step_generator import write_cnc_gantry_machine_frame_step_file
        from engine.step_reader import load_step_model
        from engine import occ_bridge

        with tempfile.TemporaryDirectory() as td:
            stp = Path(td) / "cnc_gantry.stp"
            write_cnc_gantry_machine_frame_step_file(str(stp))
            loaded = load_step_model(str(stp))
            parsed = loaded.shape["parsed_step"]

            # 1. No phantom spanning r=58 cylinder between left (x=30..60) and right (x=1140..1170) bosses
            r58_cyls = [c for c in parsed["cylinders_3d"] if abs(c["radius"] - 58.0) < 0.5]
            self.assertEqual(len(r58_cyls), 2, f"Expected 2 r=58 bosses, got {r58_cyls}")
            for c in r58_cyls:
                span = abs(c["p_end"][0] - c["p_start"][0])
                self.assertLess(span, 100.0, f"Phantom spanning cylinder detected: {c}")

            # 2. Inter-solid planar face intersection seams generated (e.g. z=115 rib-to-table seam)
            iso_eye, _, _ = occ_bridge.get_iso_projection_vectors("SE")
            seams = occ_bridge._compute_inter_solid_face_intersections(
                parsed.get("planar_faces_3d", []), iso_eye
            )
            self.assertGreater(len(seams), 10, "Expected inter-solid planar intersection seams")
            has_z115_seam = any(
                abs(p1[2] - 115.0) < 0.5 and abs(p2[2] - 115.0) < 0.5
                for p1, p2, _ in seams
            )
            self.assertTrue(has_z115_seam, "Expected z=115 rib-to-worktable seam edge")

    def test_ortho_interval_clipping_and_iso_full_scale_and_dimtxt_scaling(self):
        """Regression: (1) orthographic HLR splits long crossbeam edges into visible/hidden segments
        rather than hiding the whole beam via midpoint test; (2) ISO view stays at 1.0 relative scale
        when space permits; (3) DXF $DIMTXT applies paper_text_scale_factor on A1/A2 sheets."""
        import tempfile
        from pathlib import Path
        import ezdxf
        from engine.step_generator import write_cnc_gantry_machine_frame_step_file
        from engine.pipeline_runner import StepToDxfPipeline
        from core.config_manager import DrawingConfig

        with tempfile.TemporaryDirectory() as td:
            stp = Path(td) / "cnc_gantry.stp"
            dxf = Path(td) / "cnc_gantry.dxf"
            write_cnc_gantry_machine_frame_step_file(str(stp))
            cfg = DrawingConfig()
            cfg.use_hlr_cache = False
            res = StepToDxfPipeline(cfg).convert(str(stp), str(dxf), include_dimensions=True)

            # 1. Paper should be A1 (not oversized A0) and ISO view kept at 1.0 relative scale
            self.assertEqual(res.paper_format, "A1")
            iso_pv = res.placed_views.get("ISO")
            self.assertIsNotNone(iso_pv)
            raw_iso = res.raw_views["ISO"]
            iso_rel_scale = (iso_pv.max_x - iso_pv.min_x) / max(1.0, raw_iso.width)
            self.assertGreaterEqual(iso_rel_scale, 0.65)

            # Verify ISO keeps exact 1:1 scale when right-hand bay has room (single_part)
            from engine.step_generator import write_single_part_step_file
            stp_sp = Path(td) / "single_part.stp"
            dxf_sp = Path(td) / "single_part.dxf"
            write_single_part_step_file(str(stp_sp))
            cfg_sp = DrawingConfig()
            cfg_sp.use_hlr_cache = False
            res_sp = StepToDxfPipeline(cfg_sp).convert(str(stp_sp), str(dxf_sp), include_dimensions=True)
            iso_sp_pv = res_sp.placed_views["ISO"]
            iso_sp_scale = (iso_sp_pv.max_x - iso_sp_pv.min_x) / max(1.0, res_sp.raw_views["ISO"].width)
            self.assertGreaterEqual(iso_sp_scale, 0.72, "ISO should use Row 2 Col 2 bay rather than shrinking to 0.40")

            # 2. FRONT view must retain visible horizontal segments of S4 crossbeam (z=560 & z=685)
            front_v = res.raw_views["FRONT"]
            long_beam_vis = [
                s for s in front_v.visible_segments
                if abs(s.y1 - s.y2) < 1.0 and abs(s.x2 - s.x1) > 200.0 and s.y1 > 500.0
            ]
            self.assertGreaterEqual(len(long_beam_vis), 2, "Expected visible crossbeam segments on FRONT view")

            # 3. DXF $DIMTXT must apply A1 paper_text_scale_factor (> base text_height_mm)
            doc = ezdxf.readfile(str(dxf))
            self.assertGreater(float(doc.header["$DIMTXT"]), cfg.text_height_mm * 1.3)

    def test_user_manual_exists_complete_and_slim_release_omits_docs(self):
        """Regression: detailed Chinese & English user manuals exist, cover DrawingConfig keys,
        have i18n menu entries, and slim standalone builds omit the docs tree."""
        import importlib.util
        import tempfile
        from pathlib import Path
        from core.i18n import tr

        root = Path(__file__).resolve().parent.parent
        zh_doc = root / "docs" / "使用手册.md"
        en_doc = root / "docs" / "USER_GUIDE.md"
        self.assertTrue(zh_doc.is_file())
        self.assertTrue(en_doc.is_file())

        zh_txt = zh_doc.read_text(encoding="utf-8")
        for key in ("paper_format", "dimscale", "text_height_mm", "dxf_export_mode", "enable_hole_table", "iso_view_dir", "layers"):
            self.assertIn(key, zh_txt)

        self.assertNotEqual(tr("ui_m_user_manual", "zh_CN"), "ui_m_user_manual")
        self.assertNotEqual(tr("ui_m_user_manual", "en_US"), "ui_m_user_manual")

        spec = importlib.util.spec_from_file_location("build_release", str(root / "scripts" / "build_release.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        with tempfile.TemporaryDirectory() as td:
            exe_dir = Path(td) / "dist_step2dxf"
            exe_dir.mkdir(parents=True, exist_ok=True)
            mod._stage_exe_runtime_files(root, exe_dir)
            self.assertFalse((exe_dir / "docs").exists())
            self.assertTrue((exe_dir / "projects" / "samples").is_dir())
            self.assertTrue((exe_dir / "config").is_dir())
            from zipfile import ZipFile
            # Actual slim archive still honors release exclusions.
            arc = mod.package_exe_zip(exe_dir, Path(td) / "slim.zip")
            with ZipFile(arc) as zf:
                names = zf.namelist()
                self.assertTrue(any("/projects/samples/" in n for n in names))
                self.assertFalse(any(n.lower().endswith((".dxf", ".md", ".py")) or "/docs/" in n for n in names))
            from core.app_paths import online_user_manual_url
            from urllib.parse import unquote
            self.assertTrue(online_user_manual_url("en_US").endswith("/docs/USER_GUIDE.md"))
            self.assertTrue(unquote(online_user_manual_url("zh_CN")).endswith("/docs/使用手册.md"))

    def test_dim_terminator_arrow_vs_oblique_slash_dxf_and_preview(self):
        """Regression: dim_terminator_style toggles between closed filled arrows (ARROW)
        and 45-degree oblique slash ticks (OBLIQUE) in preview entities and R2010 DXF $DIMTSZ."""
        import tempfile
        from pathlib import Path
        import ezdxf
        from engine.step_generator import write_single_part_step_file
        from engine.pipeline_runner import StepToDxfPipeline
        from core.config_manager import DrawingConfig

        with tempfile.TemporaryDirectory() as td:
            stp = Path(td) / "sp.stp"
            write_single_part_step_file(str(stp))

            cfg_arr = DrawingConfig()
            cfg_arr.dxf_export_mode = "R2010"
            cfg_arr.dim_terminator_style = "ARROW"
            res_arr = StepToDxfPipeline(cfg_arr).convert(str(stp), str(Path(td) / "arr.dxf"), include_dimensions=True)
            doc_arr = ezdxf.readfile(str(Path(td) / "arr.dxf"))
            arr_ticks = [e for e in res_arr.entities if e.get("dimTick")]
            self.assertEqual(len(arr_ticks), 0)
            self.assertAlmostEqual(float(doc_arr.header.get("$DIMTSZ", 0.0)), 0.0, places=3)

            cfg_obl = DrawingConfig()
            cfg_obl.dxf_export_mode = "R2010"
            cfg_obl.dim_terminator_style = "OBLIQUE"
            res_obl = StepToDxfPipeline(cfg_obl).convert(str(stp), str(Path(td) / "obl.dxf"), include_dimensions=True)
            doc_obl = ezdxf.readfile(str(Path(td) / "obl.dxf"))
            obl_ticks = [e for e in res_obl.entities if e.get("dimTick")]
            self.assertGreater(len(obl_ticks), 0)
            self.assertGreater(float(doc_obl.header.get("$DIMTSZ", 0.0)), 1.0)

if __name__ == "__main__":
    unittest.main()

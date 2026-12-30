import sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

"""
Dedicated Assembly Decomposition, Section View (`SECTION_AA`), Multi-Pattern Hatching (`ANSI31`/`ANSI32`/`ANSI37`/`ANSI33`),
Circular Detail View (`DETAIL_B`), 8-Column BOM (`BILL-CT`), ISO-Only Part Balloons, Per-File Project Workspace (`projects/<stem>/`),
Color/Monochrome Vector PDF Export, Multi-Standard Internationalization (`GB`/`ISO`/`ASME`/`DIN`), 10 DXF Symbol Templates,
and Performance Test Suite (`tests/test_assembly_and_perf.py`).
"""

import json
import tempfile
import time
import unittest
from pathlib import Path

from core.config_manager import DrawingConfig
from core.project_workspace import init_model_workspace
from core.standards_registry import get_cad_standard
from dxf.symbol_manager import ensure_builtin_dxf_symbol_templates
from engine.hlr_projector import clear_hlr_cache
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_generator import (
    write_single_part_step_file,
    write_twin_lug_assembly_step_file,
    write_valid_ap214_step_file,
)


class TestAssemblyAndPerformance(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp_dir.name)
        clear_hlr_cache()

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def test_five_part_twin_lug_assembly_full_decomposition(self) -> None:
        """Test 5-part Twin-Lug Bearing Bracket assembly (`ASM-1001`) decomposition into 1 assembly + 5 part sheets."""
        asm_stp = write_twin_lug_assembly_step_file(self.tmp_path / "ASM-1001_双耳轴承支座总成.stp")
        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        pipeline = StepToDxfPipeline(cfg)

        out_dxf = self.tmp_path / "ASM-1001_双耳轴承支座总成.dxf"
        res = pipeline.convert(asm_stp, out_dxf, include_dimensions=True, generate_subparts=True)

        self.assertTrue(res.model.is_assembly)
        self.assertEqual(len(res.model.bom_items), 5)
        self.assertEqual(res.dim_mode, "ASSEMBLY")
        self.assertEqual(len(res.part_drawings), 5)

        bom_names = [it.name for it in res.model.bom_items]
        self.assertTrue(any("底板" in n for n in bom_names))
        self.assertTrue(any("左耳板" in n for n in bom_names))
        self.assertTrue(any("右耳板" in n for n in bom_names))
        self.assertTrue(any("加强横梁" in n for n in bom_names))
        self.assertTrue(any("背部挡板" in n for n in bom_names))

        base_plate_bom = res.model.bom_items[0]
        from engine.step_reader import get_occ_shape
        if get_occ_shape(res.model.shape) is not None:
            # GProp volume of the generated solid (20×110×180 mm, 7.85e-6 kg/mm³)
            # is 3.11 kg. The sample's hole cylinders are not boolean voids in the
            # B-Rep, so this is the exact solid mass rather than the old
            # text-bridge bbox-minus-hole fudge (~2.99 kg, band 2.95–3.05).
            self.assertAlmostEqual(base_plate_bom.unit_weight_kg, 3.11, places=2)
        else:
            self.assertLess(base_plate_bom.unit_weight_kg, 3.05)
            self.assertGreater(base_plate_bom.unit_weight_kg, 2.95)

        asm_dim_types = {d["dimType"] for d in res.dimension_blocks}
        self.assertNotIn("DIAMETER_LEADER", asm_dim_types)
        self.assertIn("LINEAR_H", asm_dim_types)
        self.assertIn("LINEAR_V", asm_dim_types)
        self.assertIn("DATUM_SYMBOL", asm_dim_types)

        balloon_labels = {d["text"] for d in res.dimension_blocks if d["dimType"] == "DATUM_SYMBOL"}
        self.assertEqual(balloon_labels, {"1", "2", "3", "4", "5"})

        p1_texts = {d["text"] for d in res.part_drawings[0].dimension_blocks}
        self.assertIn("4×%%c16", p1_texts)
        self.assertIn("180", p1_texts)

        p2_texts = {d["text"] for d in res.part_drawings[1].dimension_blocks}
        p3_texts = {d["text"] for d in res.part_drawings[2].dimension_blocks}
        self.assertIn("%%c32", p2_texts)
        self.assertIn("%%c32", p3_texts)

        p4_texts = {d["text"] for d in res.part_drawings[3].dimension_blocks}
        self.assertIn("%%c18", p4_texts)

    def test_section_view_aa_and_multi_pattern_hatching_and_detail_b(self) -> None:
        """Verify true 3D section slicing (`SECTION_AA`), 4 industrial hatch patterns, `A-A` cutting symbol, and `DETAIL_B`."""
        asm_stp = write_twin_lug_assembly_step_file(self.tmp_path / "ASM-1001_双耳轴承支座总成.stp")

        hatch_counts = {}
        for pat in ("ANSI31", "ANSI32", "ANSI37", "ANSI33"):
            clear_hlr_cache()
            cfg = DrawingConfig()
            cfg.projects_root_dir = str(self.tmp_path / f"projects_{pat}")
            cfg.enabled_views = ["SECTION_AA", "TOP", "LEFT", "ISO", "DETAIL_B"]
            cfg.hatch_pattern = pat
            pipeline = StepToDxfPipeline(cfg)
            out_dxf = self.tmp_path / f"asm_{pat}.dxf"
            res = pipeline.convert(asm_stp, out_dxf, include_dimensions=True, generate_subparts=False)

            self.assertIn("SECTION_AA", res.placed_views)
            self.assertIn("DETAIL_B", res.placed_views)
            sec_v = res.placed_views["SECTION_AA"]
            det_v = res.placed_views["DETAIL_B"]
            self.assertGreater(len(sec_v.hatch_segments), 20, f"Pattern {pat} must generate section hatch lines")
            self.assertGreaterEqual(len(det_v.visible_segments) + len(det_v.circles), 2)
            hatch_counts[pat] = len(sec_v.hatch_segments)

            sec_syms = [d for d in res.dimension_blocks if d["dimType"] == "SECTION_SYMBOL"]
            self.assertGreaterEqual(len(sec_syms), 2)
            sym_texts = {d["text"] for d in sec_syms}
            self.assertIn("A - A", sym_texts)
            self.assertIn("B (2:1)", sym_texts)

        self.assertGreater(hatch_counts["ANSI37"], hatch_counts["ANSI31"])
        self.assertGreater(hatch_counts["ANSI32"], hatch_counts["ANSI31"])

        # Also test VERTICAL and HALF/OFFSET manual section modes
        for s_dir, s_mode in [("VERTICAL", "FULL"), ("HORIZONTAL", "HALF"), ("HORIZONTAL", "OFFSET")]:
            clear_hlr_cache()
            cfg_m = DrawingConfig(
                use_project_workspace=False,
                enabled_views=["FRONT", "TOP", "SECTION_AA"],
                section_aa_dir=s_dir,
                section_aa_mode=s_mode,
                section_aa_ratio=0.45,
                export_pdf_on_convert=False,
            )
            res_m = StepToDxfPipeline(cfg_m).convert(asm_stp, self.tmp_path / f"asm_{s_dir}_{s_mode}.dxf", generate_subparts=False)
            self.assertIn("SECTION_AA", res_m.placed_views)
            self.assertGreater(len(res_m.placed_views["SECTION_AA"].hatch_segments), 10)

    def test_inventor_8_column_bom_table_in_dxf(self) -> None:
        """Verify that the 8-column `BILL-CT` BOM table and summary row are written into the DXF."""
        asm_stp = write_twin_lug_assembly_step_file(self.tmp_path / "ASM-1001_双耳轴承支座总成.stp")
        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        pipeline = StepToDxfPipeline(cfg)
        out_dxf = self.tmp_path / "asm_bom.dxf"
        res = pipeline.convert(asm_stp, out_dxf, include_dimensions=True, generate_subparts=False)

        dxf_txt = res.dxf_content
        self.assertTrue("单重(kg)" in dxf_txt or "\\U+5355\\U+91CD(kg)" in dxf_txt)
        self.assertTrue("总重(kg)" in dxf_txt or "\\U+603B\\U+91CD(kg)" in dxf_txt)
        self.assertTrue("明  细  表" in dxf_txt or "\\U+660E  \\U+7EC6  \\U+8868" in dxf_txt)
        self.assertTrue("总 质 量:" in dxf_txt or "\\U+603B \\U+8D28 \\U+91CF:" in dxf_txt)

    def test_single_part_flanged_cap_mode(self) -> None:
        """Verify that a single-solid STEP file uses `dim_mode == 'PART'` directly and generates 0 redundant sub-part sheets."""
        prt_stp = write_single_part_step_file(self.tmp_path / "PRT-2001_法兰端盖零件.stp")
        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        pipeline = StepToDxfPipeline(cfg)

        out_dxf = self.tmp_path / "PRT-2001_法兰端盖零件.dxf"
        res = pipeline.convert(prt_stp, out_dxf, include_dimensions=True, generate_subparts=True)

        self.assertFalse(res.model.is_assembly)
        self.assertEqual(res.dim_mode, "PART")
        self.assertEqual(len(res.part_drawings), 0)
        dim_texts = {d["text"] for d in res.dimension_blocks}
        self.assertIn("%%c36", dim_texts)
        # The four source holes are equally spaced at (24/96,24/96),
        # so the verified pitch-circle qualifier is a legitimate addition.
        self.assertTrue(any(t in ("4×%%c12", "4×%%c12 均布", "4×%%c12 EQS") for t in dim_texts))

    def test_true_3d_isometric_hlr_eliminates_wireframe_back_edges(self) -> None:
        """Verify that the `ISO` view performs true 3D HLR (zero hidden lines, and back-occluded box edges are removed)."""
        prt_stp = write_single_part_step_file(self.tmp_path / "PRT-2001_法兰端盖零件.stp")
        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        pipeline = StepToDxfPipeline(cfg)
        res = pipeline.convert(prt_stp, self.tmp_path / "out.dxf", include_dimensions=False)

        iso_view = res.placed_views["ISO"]
        self.assertEqual(len(iso_view.hidden_segments), 0)
        self.assertEqual(len(iso_view.center_segments), 0)
        self.assertGreater(len(iso_view.visible_segments), 8)

    def test_per_file_project_workspace_and_color_bw_pdf_export(self) -> None:
        """Verify per-file `projects/<stem>/` workspace creation, HLR cache files, and Color + B&W Vector PDF generation."""
        prt_stp = write_single_part_step_file(self.tmp_path / "PRT-2001_法兰端盖零件.stp")
        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        cfg.use_project_workspace = True
        pipeline = StepToDxfPipeline(cfg)

        res = pipeline.convert(prt_stp, export_color_pdf=True, export_bw_pdf=True)
        ws_dir = Path(res.workspace_dir)
        self.assertTrue(ws_dir.is_dir())
        self.assertTrue((ws_dir / "source" / prt_stp.name).is_file())
        self.assertTrue((ws_dir / "config" / "drawing_config.json").is_file())
        self.assertTrue((ws_dir / "config" / "bom_items.json").is_file())
        self.assertGreaterEqual(len(list((ws_dir / "cache_hlr").glob("*.json"))), 4)
        self.assertIsNotNone(res.color_pdf_file)
        self.assertIsNotNone(res.bw_pdf_file)
        for pdf_p in (res.color_pdf_file, res.bw_pdf_file):
            p = Path(pdf_p)
            self.assertTrue(p.is_file())
            self.assertGreater(p.stat().st_size, 2000)
            with p.open("rb") as f:
                self.assertTrue(f.read(8).startswith(b"%PDF-"))

    def test_force_recalculate_hlr_and_warm_cache(self) -> None:
        """Verify HLR cache hit on second run and cache bypass when `force_recalculate_hlr=True`."""
        prt_stp = write_single_part_step_file(self.tmp_path / "PRT-2001_法兰端盖零件.stp")
        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        cfg.use_project_workspace = True
        pipeline = StepToDxfPipeline(cfg)

        res1 = pipeline.convert(prt_stp)
        self.assertFalse(res1.hlr_cache_hit)

        res2 = pipeline.convert(prt_stp, force_recalculate_hlr=False)
        self.assertTrue(res2.hlr_cache_hit)

        res3 = pipeline.convert(prt_stp, force_recalculate_hlr=True)
        self.assertFalse(res3.hlr_cache_hit)

    def test_multi_standard_internationalization_gb_iso_asme_din(self) -> None:
        """Verify GB, ISO, ASME (Third-Angle projection), and DIN standards switching."""
        prt_stp = write_single_part_step_file(self.tmp_path / "PRT-2001_法兰端盖零件.stp")
        for std_code in ("GB", "ISO", "ASME", "DIN"):
            spec = get_cad_standard(std_code)
            cfg = DrawingConfig()
            cfg.projects_root_dir = str(self.tmp_path / f"projects_{std_code}")
            cfg.apply_drawing_standard(std_code)
            pipeline = StepToDxfPipeline(cfg)
            res = pipeline.convert(prt_stp, self.tmp_path / f"prt_{std_code}.dxf")

            front_cy = 0.5 * (res.placed_views["FRONT"].min_y + res.placed_views["FRONT"].max_y)
            top_cy = 0.5 * (res.placed_views["TOP"].min_y + res.placed_views["TOP"].max_y)
            if spec.projection_angle == "THIRD_ANGLE":
                self.assertGreater(top_cy, front_cy, "ASME Third-Angle must place TOP view ABOVE FRONT view")
            else:
                self.assertLess(top_cy, front_cy, "First-Angle (GB/ISO/DIN) must place TOP view BELOW FRONT view")

    def test_dxf_symbol_templates_and_bom_json(self) -> None:
        """Verify all 10 standalone DXF symbol templates (`SYM_*.dxf`), manual symbols, and custom BOM JSON import."""
        sym_map = ensure_builtin_dxf_symbol_templates(self.tmp_path / "symbols")
        expected_syms = {
            "SYM_SURFACE_ROUGHNESS.dxf",
            "SYM_WELDING.dxf",
            "SYM_GDT_FRAME.dxf",
            "SYM_DATUM_TARGET.dxf",
            "SYM_PART_BALLOON.dxf",
            "SYM_COUNTERBORE.dxf",
            "SYM_COUNTERSINK.dxf",
            "SYM_DEPTH.dxf",
            "SYM_THEORETICAL_BOX.dxf",
            "SYM_TAPER_SLOPE.dxf",
        }
        self.assertEqual({p.name for p in sym_map.values()}, expected_syms)

        prt_stp = write_single_part_step_file(self.tmp_path / "PRT-2001_法兰端盖零件.stp")
        init_model_workspace(prt_stp, self.tmp_path / "projects")

        custom_bom_path = self.tmp_path / "custom_bom.json"
        custom_bom_path.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "seq": 1,
                            "code": "CUSTOM-999",
                            "name": "定制钛合金法兰盘",
                            "qty": 2,
                            "material": "TC4",
                            "unit_weight_kg": 1.85,
                            "total_weight_kg": 3.70,
                            "remark": "航标件",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        cfg.enable_local_roughness_guesses = True
        cfg.manual_annotations = [
            {"kind": "COUNTERBORE_SYMBOL", "view_name": "FRONT", "text": "Φ20↧12", "sub_text": "Φ12", "x": 120.0, "y": 230.0},
            {"kind": "COUNTERSINK_SYMBOL", "view_name": "FRONT", "text": "Φ16×90°", "sub_text": "Φ8", "x": 140.0, "y": 230.0},
            {"kind": "DEPTH_SYMBOL", "view_name": "FRONT", "text": "16", "sub_text": "EQS", "x": 160.0, "y": 230.0},
            {"kind": "THEORETICAL_BOX", "view_name": "FRONT", "text": "210", "x": 180.0, "y": 230.0},
            {"kind": "TAPER_SLOPE_SYMBOL", "view_name": "FRONT", "text": "1:10", "x": 200.0, "y": 230.0},
            {"kind": "GDT_FRAME", "view_name": "FRONT", "text": "◎|%%c0.02|A", "gdt_cells": ["◎", "%%c0.02", "A"], "x": 220.0, "y": 230.0},
        ]
        pipeline = StepToDxfPipeline(cfg)
        res = pipeline.convert(prt_stp, custom_bom_json=custom_bom_path)

        self.assertEqual(res.model.bom_items[0].code, "CUSTOM-999")
        self.assertAlmostEqual(res.model.bom_items[0].total_weight_kg, 3.70, places=2)
        dim_types = {d["dimType"] for d in res.dimension_blocks}
        self.assertIn("SURFACE_FINISH", dim_types)
        self.assertIn("GDT_FRAME", dim_types)
        self.assertIn("COUNTERBORE_SYMBOL", dim_types)
        self.assertIn("COUNTERSINK_SYMBOL", dim_types)
        self.assertIn("DEPTH_SYMBOL", dim_types)
        self.assertIn("THEORETICAL_BOX", dim_types)
        self.assertIn("TAPER_SLOPE_SYMBOL", dim_types)

    def test_large_assembly_parsing_and_hlr_cache_performance(self) -> None:
        """Benchmark a 16-solid, 16-hole large assembly STEP model and verify HLR cache speedup."""
        boxes = [
            (float(i * 40), float(j * 40), 0.0, float(i * 40 + 35), float(j * 40 + 35), 25.0)
            for i in range(4)
            for j in range(4)
        ]
        holes = [
            {"center": (float(i * 40 + 17.5), float(j * 40 + 17.5), 12.5), "axis": (0.0, 0.0, 1.0), "radius": 6.0, "depth": 25.0}
            for i in range(4)
            for j in range(4)
        ]
        large_stp = write_valid_ap214_step_file(
            self.tmp_path / "LARGE-16_大型阵列总成.stp",
            part_name="大型阵列总成",
            drawing_no="LARGE-16",
            boxes=boxes,
            holes=holes,
        )
        cfg = DrawingConfig()
        cfg.projects_root_dir = str(self.tmp_path / "projects")
        pipeline = StepToDxfPipeline(cfg)

        t0 = time.perf_counter()
        res_cold = pipeline.convert(large_stp, self.tmp_path / "large_cold.dxf", include_dimensions=True, generate_subparts=False)
        cold_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        res_warm = pipeline.convert(large_stp, self.tmp_path / "large_warm.dxf", include_dimensions=True, generate_subparts=False)
        warm_ms = (time.perf_counter() - t1) * 1000.0

        self.assertEqual(len(res_cold.model.bom_items), 16)
        self.assertTrue(res_warm.hlr_cache_hit)
        self.assertLess(warm_ms, cold_ms)
        self.assertLess(cold_ms, 8000.0)

    def test_dynamic_dxf_block_parsing_and_bom_merging_and_iso_dirs_and_on_demand_subpart(self) -> None:
        """Verify dynamic BLOCK/ATTDEF parsing from .dxf template, identical-part BOM merging, ISO directions (SE/SW/NE/NW), adjustable A-A/B, and on-demand single sub-part HLR caching."""
        from dxf.template_manager import parse_dxf_frame_template
        from dxf.title_bom_block import merge_identical_bom_rows

        meta = parse_dxf_frame_template("templates/frames/GB_A3_Horizontal.dxf")
        self.assertIn("TITLE_BLOCK", meta.parsed_blocks)
        self.assertIn("REVISION_BLOCK", meta.parsed_blocks)
        self.assertIn("SIGN_BLOCK", meta.parsed_blocks)
        self.assertGreaterEqual(len(meta.parsed_blocks["TITLE_BLOCK"].attdef_specs), 10)
        self.assertGreaterEqual(len(meta.parsed_blocks["TITLE_BLOCK"].local_lines), 10)

        raw_rows = [
            {"seq": str(i), "code": f"P-{i}", "name": "钢板 25×35×35", "qty": "1", "material": "45钢", "unit_w": "0.24", "total_w": "0.24", "remark": ""}
            for i in range(1, 17)
        ]
        merged = merge_identical_bom_rows(raw_rows, merge_enabled=True)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["qty"], "16")
        self.assertEqual(merged[0]["total_w"], "3.84")

        prt_stp = write_single_part_step_file(self.tmp_path / "PRT-2001_法兰端盖零件.stp")
        for iso_d in ("SE", "SW", "NE", "NW"):
            cfg = DrawingConfig()
            cfg.projects_root_dir = str(self.tmp_path / f"projects_iso_{iso_d}")
            cfg.iso_view_dir = iso_d
            cfg.enabled_views = ["SECTION_AA", "TOP", "ISO", "DETAIL_B"]
            cfg.section_aa_ratio = 0.35
            cfg.detail_b_scale = 3.0
            pipe = StepToDxfPipeline(cfg)
            res = pipe.convert(prt_stp, self.tmp_path / f"prt_{iso_d}.dxf")
            self.assertGreater(len(res.placed_views["ISO"].visible_segments), 6)
            sec_texts = {d["text"] for d in res.dimension_blocks if d["dimType"] == "SECTION_SYMBOL"}
            self.assertIn("B (3:1)", sec_texts)

        asm_stp = write_twin_lug_assembly_step_file(self.tmp_path / "ASM-1001_双耳轴承支座总成.stp")
        asm_cfg = DrawingConfig()
        asm_cfg.projects_root_dir = str(self.tmp_path / "projects_ondemand")
        asm_pipe = StepToDxfPipeline(asm_cfg)
        asm_res = asm_pipe.convert(asm_stp, self.tmp_path / "asm_only.dxf", generate_subparts=False)
        self.assertEqual(len(asm_res.part_drawings), 0)

        sub1_cold = asm_pipe.convert_single_subpart(asm_res.model, part_seq=1)
        self.assertEqual(sub1_cold.dim_mode, "PART")
        self.assertFalse(sub1_cold.hlr_cache_hit)

        sub1_warm = asm_pipe.convert_single_subpart(asm_res.model, part_seq=1)
        self.assertTrue(sub1_warm.hlr_cache_hit)

    def test_auto_recommend_paper_and_iso_only_balloons_and_cli_batch_gui_reuse(self) -> None:
        """Verify complexity paper recommendation (A1/A2/A3), ISO-exclusive part balloons (5 parts on ISO), auto-integrated symbols, complex sheet splitting, and CLI batch directory mode reusing GUI config."""
        from cli.runner_cli import main as cli_main

        in_dir = self.tmp_path / "batch_in"
        out_dir = self.tmp_path / "batch_out"
        in_dir.mkdir(parents=True, exist_ok=True)

        asm_stp = write_twin_lug_assembly_step_file(in_dir / "ASM-1001_双耳轴承支座总成.stp")
        prt_stp = write_single_part_step_file(in_dir / "PRT-2001_法兰端盖零件.stp")

        gui_cfg_path = self.tmp_path / "gui_drawing_config.json"
        gui_cfg = DrawingConfig()
        gui_cfg.projects_root_dir = str(self.tmp_path / "projects_batch")
        gui_cfg.auto_recommend_paper = True
        gui_cfg.auto_split_complex_sheets = True
        gui_cfg.generate_subpart_drawings = True
        gui_cfg.enable_roughness_symbols = True
        gui_cfg.enable_gdt_annotations = True
        gui_cfg.enable_welding_symbols = True
        gui_cfg.enable_local_roughness_guesses = True
        gui_cfg.enable_bom_balloons = True
        gui_cfg.save_json(gui_cfg_path)

        rc = cli_main([str(in_dir), "--out-dir", str(out_dir), "--config", str(gui_cfg_path), "--json"])
        self.assertEqual(rc, 0)

        dxf_files = sorted(out_dir.glob("*.dxf"))
        self.assertEqual(len(dxf_files), 7)

        # Verify ISO-exclusive part number balloons (5 parts pulled out on ISO view ONLY) and auto symbols
        pipe = StepToDxfPipeline(gui_cfg)
        asm_res = pipe.convert(asm_stp, self.tmp_path / "asm_check.dxf")
        balloon_blocks = [b for b in asm_res.dimension_blocks if b["dimType"] == "DATUM_SYMBOL"]
        self.assertEqual(len(balloon_blocks), 5)
        self.assertIn("WELDING_SYMBOL", {b["dimType"] for b in asm_res.dimension_blocks})

        sub_p1 = asm_res.part_drawings[0]
        p1_types = {b["dimType"] for b in sub_p1.dimension_blocks}
        self.assertIn("SURFACE_FINISH", p1_types)
        self.assertIn("DATUM_TARGET", p1_types)
        self.assertIn("GDT_FRAME", p1_types)

        # Verify default auto_split_complex_sheets is False (standard views + ISO only unless explicitly enabled)
        default_cfg = DrawingConfig()
        self.assertFalse(default_cfg.auto_split_complex_sheets)
        self.assertEqual(default_cfg.enabled_views, ["FRONT", "TOP", "LEFT", "ISO"])

        split_cfg = DrawingConfig()
        split_cfg.projects_root_dir = str(self.tmp_path / "projects_split")
        split_cfg.auto_split_complex_sheets = True
        split_cfg.enabled_views = ["FRONT", "TOP", "LEFT", "ISO", "SECTION_AA", "DETAIL_B"]
        split_pipe = StepToDxfPipeline(split_cfg)
        split_res = split_pipe.convert(prt_stp, self.tmp_path / "prt_split.dxf")
        self.assertEqual(len(split_res.part_drawings), 1)
        self.assertTrue(Path(split_res.part_drawings[0].dxf_file).name.endswith("_02_剖视与局部详图.dxf"))

    def test_four_builtin_models_and_unified_tech_fonts_and_pdf_delivery_modes(self) -> None:
        """Verify all built-in showcase STEP models, unified technical note font height, enlarged title block fonts, and GUI-to-CLI PDF delivery config."""
        from engine.step_generator import ensure_builtin_example_step_models

        models = ensure_builtin_example_step_models(self.tmp_path / "models")
        self.assertTrue({"SIMPLE_PART", "SIMPLE_ASM", "SLENDER_ODD", "COMPLEX_HEAVY", "LARGE_MULTI_ASM"}.issubset(set(models.keys())))

        cfg_slender = DrawingConfig()
        cfg_slender.projects_root_dir = str(self.tmp_path / "projects_slender")
        cfg_slender.title_text_height_mm = 4.8
        cfg_slender.tech_text_height_mm = 4.8
        cfg_slender.export_pdf_on_convert = True
        cfg_slender.pdf_export_mode = "COLOR"
        pipe_slender = StepToDxfPipeline(cfg_slender)
        res_slender = pipe_slender.convert(models["SLENDER_ODD"], self.tmp_path / "slender.dxf")

        self.assertFalse(res_slender.model.is_assembly)
        self.assertEqual(res_slender.dim_mode, "PART")
        self.assertIsNotNone(res_slender.color_pdf_file)
        self.assertIsNone(res_slender.bw_pdf_file)
        self.assertTrue(Path(res_slender.color_pdf_file).is_file())

        S = cfg_slender.effective_annot_scale()
        expected_tech_h = round(4.8 * cfg_slender.paper_text_scale_factor() * S, 2)
        tech_texts = [
            e for e in res_slender.entities
            if e.get("kind") == "TEXT" and e.get("layer") == "BORDER_TITLE"
            and e.get("text", "").startswith(("技 术 要 求", "技术要求", "1. ", "2. ", "3. "))
        ]
        self.assertEqual(len(tech_texts), 4)
        for te in tech_texts:
            self.assertAlmostEqual(float(te["height"]), expected_tech_h, places=1)

        cfg_heavy = DrawingConfig()
        cfg_heavy.projects_root_dir = str(self.tmp_path / "projects_heavy")
        cfg_heavy.export_pdf_on_convert = True
        cfg_heavy.pdf_export_mode = "BOTH"
        pipe_heavy = StepToDxfPipeline(cfg_heavy)
        res_heavy = pipe_heavy.convert(models["COMPLEX_HEAVY"], self.tmp_path / "heavy.dxf", generate_subparts=True)

        self.assertTrue(res_heavy.model.is_assembly)
        self.assertIn(cfg_heavy.paper_format, ("A2", "A1"))
        self.assertEqual(len(res_heavy.model.bom_items), 10)
        # With auto_split_complex_sheets=False by default, only the 10 sub-parts are generated automatically
        self.assertEqual(len(res_heavy.part_drawings), 10)
        self.assertIsNotNone(res_heavy.color_pdf_file)
        self.assertIsNotNone(res_heavy.bw_pdf_file)

    def test_10_real_industrial_step_models_and_large_multi_sheet_assembly(self) -> None:
        from engine.step_generator import ensure_builtin_example_step_models

        models = ensure_builtin_example_step_models("projects/samples")
        self.assertIn("LARGE_MULTI_ASM", models)

        cfg_large = DrawingConfig(
            use_project_workspace=False,
            auto_recommend_paper=True,
            auto_split_complex_sheets=True,
            generate_subpart_drawings=True,
            export_pdf_on_convert=False,
        )
        pipe_large = StepToDxfPipeline(cfg_large)
        res_large = pipe_large.convert(models["LARGE_MULTI_ASM"], self.tmp_path / "large_asm.dxf", generate_subparts=True)
        self.assertTrue(res_large.model.is_assembly)
        self.assertEqual(len(res_large.model.bom_items), 8)
        self.assertEqual(len(res_large.part_drawings), 9)
        self.assertIn("_02_剖视与局部详图.dxf", res_large.part_drawings[0].dxf_file)

        self.assertEqual(len(models), 16)
        cfg_v = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
        res_v = StepToDxfPipeline(cfg_v).convert(models["VALVE_BODY"], self.tmp_path / "valve_body.dxf")
        dim_texts_v = {d.get("text") for d in res_v.dimension_blocks}
        self.assertTrue(len(dim_texts_v) >= 4)

        cfg_s = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
        res_s = StepToDxfPipeline(cfg_s).convert(models["STEPPED_GEAR_SHAFT"], self.tmp_path / "stepped_shaft.dxf")
        dim_texts_s = {d.get("text") for d in res_s.dimension_blocks}
        self.assertTrue(len(dim_texts_s) >= 4)

        cfg_v = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
        res_v = StepToDxfPipeline(cfg_v).convert(models["VALVE_BODY"], self.tmp_path / "valve.dxf")
        self.assertGreaterEqual(len(res_v.dimension_blocks), 8)

        cfg_g = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
        res_g = StepToDxfPipeline(cfg_g).convert(models["STEPPED_GEAR_SHAFT"], self.tmp_path / "gear_shaft.dxf")
        dim_texts_g = {d.get("text") for d in res_g.dimension_blocks}
        self.assertIn("360", dim_texts_g)
        self.assertIn("%%c68", dim_texts_g)
        self.assertTrue(any("6×%%c14" in t for t in dim_texts_g))
        self.assertTrue(any("%%c96" in t for t in dim_texts_g))

        cfg_p = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
        res_p = StepToDxfPipeline(cfg_p).convert(models["PUMP_STATION_ASM"], self.tmp_path / "pump_asm.dxf", generate_subparts=False)
        self.assertTrue(res_p.model.is_assembly)
        self.assertEqual(len(res_p.model.bom_items), 12)

        for gui_file in ("src/gui/pyside_app.py", "src/gui/frame_dialog.py"):
            content = Path(gui_file).read_text(encoding="utf-8")
            self.assertNotIn("PySide2", content)


if __name__ == "__main__":
    unittest.main()

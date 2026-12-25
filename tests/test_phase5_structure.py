"""Phase 5: single DXF write path, template seed copies, manifests, and dialog shims."""

from __future__ import annotations

import inspect
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    import PySide6  # noqa: F401
except ImportError:
    try:
        from tests.test_gui_dialogs import _install_headless_pyside6_shim_if_needed
    except ImportError:
        from test_gui_dialogs import _install_headless_pyside6_shim_if_needed
    _install_headless_pyside6_shim_if_needed()

from core.app_paths import APP_ROOT_DIR, FRAMES_TEMPLATES_DIR
from core.config_manager import DrawingConfig
from core.models import ConversionResult, FeatureSummary3D, LoadedStepModel, PlannedDimension
from core.project_workspace import copy_missing_template_files, ensure_project_root_structure
from dxf.layer_dxf_writer import GbDxfDocumentAdapter, write_gb_dxf_document
from engine.pipeline_runner import StepToDxfPipeline
from gui.frame_dialog import (
    BatchConvertDialog,
    BatchConvertWorker,
    BomCustomizeDialog,
    DimensionSettingsDialog,
    FrameCustomizeDialog,
    FrameTemplateAndBlockDialog,
    LayerConfigDialog,
)
from gui.convert_worker import perform_export_all_dxf


PUBLIC_DIALOG_NAMES = {
    "FrameTemplateAndBlockDialog": FrameTemplateAndBlockDialog,
    "FrameCustomizeDialog": FrameCustomizeDialog,
    "DimensionSettingsDialog": DimensionSettingsDialog,
    "LayerConfigDialog": LayerConfigDialog,
    "BomCustomizeDialog": BomCustomizeDialog,
    "BatchConvertDialog": BatchConvertDialog,
    "BatchConvertWorker": BatchConvertWorker,
}


class TestPhase5Structure(unittest.TestCase):
    def test_write_helper_used_by_save_dxf_and_export_all(self) -> None:
        save_src = inspect.getsource(GbDxfDocumentAdapter.save_dxf)
        export_src = inspect.getsource(perform_export_all_dxf)
        self.assertIn("write_gb_dxf_document", save_src)
        self.assertIn("write_gb_dxf_document", export_src)
        self.assertNotIn("serialize_gb_dxf_document", save_src)
        self.assertNotIn("serialize_gb_dxf_document", export_src)
        self.assertNotIn("write_text", save_src)
        self.assertNotIn("write_text", export_src)

        cfg = DrawingConfig()
        adapter = GbDxfDocumentAdapter(cfg)
        adapter.add_line(10.0, 10.0, 80.0, 10.0, layer="VISIBLE")

        with tempfile.TemporaryDirectory() as tmpdir:
            out_save = Path(tmpdir) / "from_save.dxf"
            calls: list[Path] = []

            def _spy_writer(output_path, *args, **kwargs):
                calls.append(Path(output_path))
                return write_gb_dxf_document(output_path, *args, **kwargs)

            with patch("dxf.layer_dxf_writer.write_gb_dxf_document", _spy_writer):
                returned = adapter.save_dxf(out_save)
            self.assertEqual(calls, [out_save])
            self.assertTrue(out_save.exists())
            self.assertIn("LINE", returned)

            master = ConversionResult(
                step_file="",
                dxf_file=str(out_save),
                preview_png=None,
                model=LoadedStepModel(
                    file_path="",
                    drawing_no="GB-0001",
                    part_name="示例图框",
                    material="45钢",
                    shape=None,
                    bbox_3d=(0.0, 0.0, 0.0, 10.0, 10.0, 10.0),
                    bom_items=[],
                    total_weight_kg=0.0,
                ),
                features_3d=FeatureSummary3D(),
                sheet_width_mm=420.0,
                sheet_height_mm=297.0,
                entities=list(adapter.entities),
                dimension_blocks=list(adapter.dimension_blocks),
                dxf_content=returned,
                stats={},
                block_defs=dict(adapter.block_defs),
                block_inserts=list(adapter.block_inserts),
                has_dimensions=True,
            )
            export_calls: list[Path] = []

            def _spy_export(output_path, *args, **kwargs):
                export_calls.append(Path(output_path))
                return write_gb_dxf_document(output_path, *args, **kwargs)

            export_dir = Path(tmpdir) / "export_all"
            with patch("gui.convert_worker.write_gb_dxf_document", _spy_export):
                files, _master, _cache = perform_export_all_dxf(cfg, export_dir, master, {})
            self.assertGreaterEqual(len(export_calls), 1)
            self.assertTrue(all(p.exists() for p in files))
            self.assertTrue(export_calls[0].exists())

    def test_written_dxf_keeps_dimension_text_and_layers(self) -> None:
        cfg = DrawingConfig()
        cfg.export_pdf_on_convert = False
        adapter = GbDxfDocumentAdapter(cfg)
        adapter.add_line(10.0, 10.0, 38.0, 10.0, layer="VISIBLE")
        dim = PlannedDimension(
            block_name="*D1",
            view_name="FRONT",
            kind="LINEAR_H",
            text="%%c28",
            measurement=28.0,
            x1=10.0,
            y1=10.0,
            x2=38.0,
            y2=10.0,
            dim_line_coord=20.0,
            text_pos=(24.0, 22.0),
        )
        adapter.add_dimension_entity(dim, [])

        with tempfile.TemporaryDirectory() as tmpdir:
            tiny = Path(tmpdir) / "tiny_dim.dxf"
            adapter.save_dxf(tiny)
            dxf_text = tiny.read_text(encoding="utf-8")
            visible_layer = adapter._dxf_layer_name("VISIBLE")
            dim_layer = adapter._dxf_layer_name("DIMENSION")
            self.assertIn(visible_layer, dxf_text)
            self.assertIn(dim_layer, dxf_text)
            self.assertIn("0\nDIMENSION", dxf_text.replace("\r\n", "\n"))
            self.assertTrue(
                ("%%c28" in dxf_text) or ("\\U+03A628" in dxf_text) or ("Φ28" in dxf_text),
                "written DXF should keep the diameter dimension text",
            )
            lines = [ln.strip() for ln in dxf_text.splitlines()]
            pairs = [(lines[i], lines[i + 1]) for i in range(0, len(lines) - 1, 2)]
            in_dim = False
            dim_count = 0
            for code, _val in pairs:
                if code == "0":
                    in_dim = _val == "DIMENSION"
                    if in_dim:
                        dim_count += 1
                elif in_dim:
                    self.assertNotEqual(code, "42")
            self.assertGreaterEqual(dim_count, 1)

            frame_dxf = Path(tmpdir) / "frame_only.dxf"
            res = StepToDxfPipeline(cfg).generate_frame_only(output_dxf_path=frame_dxf)
            self.assertTrue(frame_dxf.exists())
            frame_text = frame_dxf.read_text(encoding="utf-8")
            border_layer = adapter._dxf_layer_name("BORDER_TITLE")
            self.assertIn(border_layer, frame_text)
            self.assertGreater(res.layer_counts.get("BORDER_TITLE", 0), 20)

    def test_ensure_project_root_structure_copies_seed_without_overwrite(self) -> None:
        seed_frame = FRAMES_TEMPLATES_DIR / "GB_A3_Horizontal.dxf"
        seed_missing = FRAMES_TEMPLATES_DIR / "GB_A4_Horizontal.dxf"
        self.assertTrue(seed_frame.exists())
        self.assertTrue(seed_missing.exists())

        with tempfile.TemporaryDirectory() as tmpdir:
            projects_root = Path(tmpdir) / "projects"
            ensure_project_root_structure(projects_root)
            shared_frames = projects_root / "_project_templates" / "frames"
            shared_symbols = projects_root / "_project_templates" / "symbols"
            copied = shared_frames / "GB_A3_Horizontal.dxf"
            self.assertTrue(copied.exists())
            self.assertEqual(copied.read_bytes(), seed_frame.read_bytes())
            self.assertTrue(any(shared_symbols.glob("*.dxf")))

            copied.write_text("USER-MODIFIED", encoding="utf-8")
            ensure_project_root_structure(projects_root)
            self.assertEqual(copied.read_text(encoding="utf-8"), "USER-MODIFIED")

            target = shared_frames / "GB_A4_Horizontal.dxf"
            if target.exists():
                target.unlink()
            ensure_project_root_structure(projects_root)
            self.assertTrue(target.exists())
            self.assertEqual(target.read_bytes(), seed_missing.read_bytes())
            self.assertEqual(copied.read_text(encoding="utf-8"), "USER-MODIFIED")

            seeder_calls: list[Path] = []
            orig = __import__("dxf.template_manager", fromlist=["ensure_builtin_dxf_templates"]).ensure_builtin_dxf_templates

            def _record(templates_dir, *args, **kwargs):
                seeder_calls.append(Path(templates_dir).resolve())
                return orig(templates_dir, *args, **kwargs)

            with patch("dxf.template_manager.ensure_builtin_dxf_templates", _record):
                ensure_project_root_structure(projects_root)
            self.assertTrue(seeder_calls)
            self.assertTrue(all(p == FRAMES_TEMPLATES_DIR.resolve() for p in seeder_calls))
            self.assertNotIn((projects_root / "_project_templates" / "frames").resolve(), seeder_calls)

    def test_copy_missing_template_files_skips_existing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            seed = Path(tmpdir) / "seed"
            dest = Path(tmpdir) / "dest"
            seed.mkdir()
            (seed / "a.dxf").write_text("SEED-A", encoding="utf-8")
            (seed / "b.dxf").write_text("SEED-B", encoding="utf-8")
            dest.mkdir()
            (dest / "a.dxf").write_text("USER-A", encoding="utf-8")
            copied = copy_missing_template_files(seed, dest)
            self.assertEqual([p.name for p in copied], ["b.dxf"])
            self.assertEqual((dest / "a.dxf").read_text(encoding="utf-8"), "USER-A")
            self.assertEqual((dest / "b.dxf").read_text(encoding="utf-8"), "SEED-B")

    def test_frame_dialog_reexports_public_classes(self) -> None:
        import gui.frame_dialog as shim

        for name, cls in PUBLIC_DIALOG_NAMES.items():
            self.assertTrue(hasattr(shim, name), name)
            self.assertIs(getattr(shim, name), cls)
        self.assertIs(shim.FrameCustomizeDialog, shim.FrameTemplateAndBlockDialog)
        self.assertTrue(hasattr(shim, "_create_frame_template_preview_pixmap"))
        self.assertTrue(hasattr(shim, "_create_dim_symbol_preview_pixmap"))

    def test_manifests_declare_optional_occ_and_matplotlib(self) -> None:
        pyproject = tomllib.loads((APP_ROOT_DIR / "pyproject.toml").read_text(encoding="utf-8"))
        hard_deps = list(pyproject["project"]["dependencies"])
        self.assertFalse(
            any("pythonocc-core" in dep for dep in hard_deps),
            "pythonocc-core must not be a hard pip dependency",
        )
        extras = pyproject["project"]["optional-dependencies"]
        self.assertIn("occ", extras)
        self.assertTrue(any("pythonocc-core" in dep for dep in extras["occ"]))
        self.assertIn("dev", extras)
        self.assertTrue(any(dep.startswith("pytest") for dep in extras["dev"]))
        preview_or_dev = list(extras.get("preview") or []) + list(extras["dev"])
        self.assertTrue(
            any("matplotlib" in dep for dep in preview_or_dev),
            "matplotlib should be declared as an optional extra",
        )

        requirements = (APP_ROOT_DIR / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("conda", requirements.lower())
        self.assertIn("pythonocc-core", requirements)
        self.assertIn("matplotlib", requirements.lower())
        req_install_lines = [
            ln.strip()
            for ln in requirements.splitlines()
            if ln.strip() and not ln.strip().startswith("#")
        ]
        self.assertFalse(any(ln.startswith("pythonocc-core") for ln in req_install_lines))
        self.assertFalse(any(ln.startswith("matplotlib") for ln in req_install_lines))

        env_yml = (APP_ROOT_DIR / "environment.yml").read_text(encoding="utf-8")
        self.assertIn("pythonocc-core", env_yml)
        self.assertIn("matplotlib", env_yml.lower())

    def test_canvas_items_split_and_reexport(self) -> None:
        """验证画布交互图元已拆分至 gui.cad_canvas_items，且 pyside_app 保持向后兼容重导出。"""
        from gui import cad_canvas_items, pyside_app

        for name in (
            "DraggableViewRectItem",
            "DraggableSectionCutHandleItem",
            "DraggableDetailCircleHandleItem",
            "DraggableCanvasElementItem",
            "NativeCadGraphicsView",
        ):
            self.assertIs(getattr(pyside_app, name), getattr(cad_canvas_items, name))

    def test_spatial_envelope_index_matches_linear_scan(self) -> None:
        """验证 SpatialEnvelopeIndex2D 的 STRtree 空间索引查询结果与线性扫描完全等价。"""
        from engine.occ_bridge import SpatialEnvelopeIndex2D

        envelopes = [
            (f"face_{i}", (float(i * 10), float(i * 5), float(i * 10 + 18), float(i * 5 + 12)), float(i * 2.0))
            for i in range(40)
        ]
        idx_tree = SpatialEnvelopeIndex2D(envelopes, tree_threshold=10)
        idx_linear = SpatialEnvelopeIndex2D(envelopes, tree_threshold=1000)

        res_tree = set(idx_tree.query(45.0, 20.0, 95.0, 55.0, w_seg_min=10.0, pad=0.1))
        res_linear = set(idx_linear.query(45.0, 20.0, 95.0, 55.0, w_seg_min=10.0, pad=0.1))
        self.assertTrue(len(res_tree) > 0)
        self.assertEqual(res_tree, res_linear)

    def test_closed_dimension_chain_detection_and_auto_ref(self) -> None:
        """验证 GB/T 4458.4 封闭尺寸链检测与自动标记参考尺寸 (xx)。"""
        from core.models import PlannedDimension
        from dxf.dimension_rules import detect_closed_dimension_chains, resolve_closed_dimension_chains

        dims = [
            PlannedDimension(block_name="*D1", kind="LINEAR_H", view_name="FRONT", measurement=100.0, text="100", x1=0.0, y1=0.0, x2=100.0, y2=0.0),
            PlannedDimension(block_name="*D2", kind="LINEAR_H", view_name="FRONT", measurement=30.0, text="30", x1=0.0, y1=0.0, x2=30.0, y2=0.0),
            PlannedDimension(block_name="*D3", kind="LINEAR_H", view_name="FRONT", measurement=50.0, text="50", x1=30.0, y1=0.0, x2=80.0, y2=0.0),
            PlannedDimension(block_name="*D4", kind="LINEAR_H", view_name="FRONT", measurement=20.0, text="20", x1=80.0, y1=0.0, x2=100.0, y2=0.0),
        ]
        found = detect_closed_dimension_chains(dims)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].overall_text, "100")

        resolved = resolve_closed_dimension_chains(dims, auto_mark_ref=True)
        self.assertEqual(len(resolved), 1)
        # 最大分段 50 应被自动转为参考尺寸 (50)
        self.assertEqual(dims[2].text, "(50)")
        # 解闭后再次检测不应再存在封闭尺寸链
        self.assertEqual(detect_closed_dimension_chains(dims), [])

    def test_gb_fit_tolerance_lookup_and_apply(self) -> None:
        """验证 GB/T 1800.2 常用配合公差查表与单个精密孔径自动标注。"""
        from core.models import PlannedDimension
        from dxf.dimension_rules import (
            apply_fit_tolerances_to_planned_dims,
            lookup_fit_deviation_um,
            recommend_fit_tolerance,
        )

        self.assertEqual(lookup_fit_deviation_um(50.0, "H7"), (25, 0))
        self.assertEqual(lookup_fit_deviation_um(50.0, "g6"), (-9, -25))
        self.assertEqual(recommend_fit_tolerance(50.0, "HOLE", include_deviations=True), "H7(+0.025/0)")

        dims = [
            PlannedDimension(block_name="*D1", kind="DIAMETER_LEADER", view_name="FRONT", measurement=50.0, text="%%c50"),
            PlannedDimension(block_name="*D2", kind="DIAMETER_LEADER", view_name="FRONT", measurement=12.0, text="4-%%c12"),
            PlannedDimension(block_name="*D3", kind="DIAMETER_LEADER", view_name="FRONT", measurement=16.0, text="M16"),
        ]
        n_applied = apply_fit_tolerances_to_planned_dims(dims, include_deviations=True)
        self.assertEqual(n_applied, 1)
        self.assertEqual(dims[0].text, "%%c50H7(+0.025/0)")
        self.assertEqual(dims[1].text, "4-%%c12")
        self.assertEqual(dims[2].text, "M16")

    def test_paper_space_viewport_dxf_export(self) -> None:
        """验证开启 dxf_enable_paper_space_viewport 后 R2010 DXF 包含标准图纸空间 Layout1 视口。"""
        import io
        import ezdxf
        from core.config_manager import DrawingConfig
        from dxf.layer_dxf_writer import serialize_gb_dxf_via_ezdxf

        cfg = DrawingConfig()
        cfg.paper_format = "A3"
        cfg.paper_width_mm = 420.0
        cfg.paper_height_mm = 297.0
        cfg.scale_label = "1:2"
        cfg.dimscale = 2.0
        cfg.dxf_enable_paper_space_viewport = True

        ents = [
            {"kind": "LINE", "layer": "BORDER_TITLE", "start": {"x": 0.0, "y": 0.0}, "end": {"x": 840.0, "y": 0.0}},
            {"kind": "LINE", "layer": "BORDER_TITLE", "start": {"x": 840.0, "y": 0.0}, "end": {"x": 840.0, "y": 594.0}},
            {"kind": "LINE", "layer": "VISIBLE", "start": {"x": 100.0, "y": 100.0}, "end": {"x": 300.0, "y": 200.0}},
        ]
        dxf_txt = serialize_gb_dxf_via_ezdxf(ents, [], cfg)
        doc = ezdxf.read(io.StringIO(dxf_txt))
        psp = doc.layout("Layout1")
        vports = [e for e in psp if e.dxftype() == "VIEWPORT"]
        # ezdxf Layout1 默认含 1 个主图纸视口 + 本次新增的模型空间关联视口
        self.assertGreaterEqual(len(vports), 2)

    def test_manual_view_layout_preserved_when_generating_dimensions(self) -> None:
        """验证手动调整视图位置后点击生成标注，图幅、比例与手动视图坐标完全保持不被破坏。"""
        from core.config_manager import DrawingConfig
        from engine.pipeline_runner import StepToDxfPipeline
        from gui.convert_worker import StepConvertWorker

        with tempfile.TemporaryDirectory() as td:
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg.projects_root_dir = td
            cfg.auto_recommend_paper = True
            cfg.auto_view_scale = True
            cfg.auto_dimscale = True
            pipe = StepToDxfPipeline(cfg)
            res_init = pipe.convert(
                "projects/samples/GB-101_法兰密封端盖.stp",
                output_dxf_path=str(Path(td) / "init.dxf"),
                include_dimensions=False,
                force_recalculate_hlr=False,
            )
            orig_w = res_init.sheet_width_mm
            orig_h = res_init.sheet_height_mm
            orig_scale = res_init.scale_label

            # 模拟用户锁定所有视图并将 FRONT 手动拖至靠近左边缘的位置
            for vn, pv in res_init.placed_views.items():
                cfg.custom_view_positions[vn] = [round(pv.min_x, 1), round(pv.min_y, 1)]
            S = cfg.dimscale if cfg.dimscale > 0 else 1.0
            manual_front_x = round(cfg.paper_margin_left_mm * S + 3.0 * S, 1)
            manual_front_y = round(cfg.custom_view_positions["FRONT"][1] + 5.0 * S, 1)
            cfg.custom_view_positions["FRONT"] = [manual_front_x, manual_front_y]

            # 模拟界面点击“生成标注”（即使 auto_* 标志仍为 True，lock_sheet_layout=True 必须保住布局）
            cfg.auto_recommend_paper = True
            cfg.auto_view_scale = True
            cfg.auto_dimscale = True
            worker = StepConvertWorker(
                config=cfg,
                step_path=res_init.step_file,
                out_dxf_path=str(Path(td) / "dimmed.dxf"),
                include_dimensions=True,
                cached_res=res_init,
                mode="refresh",
                lock_sheet_layout=True,
            )
            res_dimmed = worker._run_refresh()
            self.assertTrue(res_dimmed.has_dimensions)
            self.assertAlmostEqual(res_dimmed.sheet_width_mm, orig_w, places=1)
            self.assertAlmostEqual(res_dimmed.sheet_height_mm, orig_h, places=1)
            self.assertEqual(res_dimmed.scale_label, orig_scale)
            self.assertAlmostEqual(res_dimmed.placed_views["FRONT"].min_x, manual_front_x, places=1)
            self.assertAlmostEqual(res_dimmed.placed_views["FRONT"].min_y, manual_front_y, places=1)

    def test_tech_reqs_width_adapts_to_text_content(self) -> None:
        """验证技术要求区域宽度与禁排区宽度根据文字内容动态计算。"""
        from core.config_manager import DrawingConfig
        from dxf.title_bom_block import compute_tech_reqs_box_size
        from dxf.view_layout import compute_sheet_forbidden_zones

        cfg_short = DrawingConfig()
        cfg_short.dimscale = 1.0
        cfg_short.enable_tech_reqs = True
        cfg_short.technical_requirements = ["1. 去毛刺。"]
        w_short, _h_short = compute_tech_reqs_box_size(cfg_short, S=1.0)
        zones_short = compute_sheet_forbidden_zones(cfg_short, bom_row_count=0)
        # 技术要求单独成为禁排区 zones[1]，且宽度显著小于 180mm 标题栏
        self.assertGreaterEqual(len(zones_short), 2)
        tr_zone_short = zones_short[1]
        self.assertLess(w_short, 80.0)
        self.assertAlmostEqual(tr_zone_short[2] - tr_zone_short[0], w_short, delta=2.0)

        cfg_long = DrawingConfig()
        cfg_long.dimscale = 1.0
        cfg_long.enable_tech_reqs = True
        cfg_long.technical_requirements = [
            "1. 所有未注加工表面均需进行严格磁粉探伤检验并出具第三方无损检测报告。"
        ]
        w_long, _h_long = compute_tech_reqs_box_size(cfg_long, S=1.0)
        self.assertGreater(w_long, w_short * 2.2)


if __name__ == "__main__":
    unittest.main()

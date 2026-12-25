"""
Extreme Edge-Case Stress Test Suite (`tests/test_extreme_edge_cases.py`).

Covers 7 brutal industrial boundary scenarios:
  1. Ultra-slender beam (2400 x 40 x 35 mm, aspect ratio ~60:1)
  2. Ultra-tall column (180 x 160 x 1800 mm, height-to-width 10:1)
  3. Ultra-thin sheet metal plate (400 x 300 x 3 mm)
  4. Micro precision sensor block (18 x 12 x 8 mm -> auto GB/T 14690 enlargement scale 5:1 / 2:1)
  5. Massive heavy furnace frame (6000 x 3200 x 2800 mm -> large reduction scale)
  6. Ultra-dense 24-part assembly (N-column paginated BOM + 24 zero-crossing ISO balloons)
  7. ASME Third-Angle projection with SECTION_AA + DETAIL_B
"""

import os
import tempfile
import unittest

from core.config_manager import DrawingConfig
from dxf.auto_dimension import _segments_intersect_2d
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_generator import write_valid_ap214_step_file


class TestExtremeEdgeCases(unittest.TestCase):
    def _assert_clean_drawing(self, res, cfg: DrawingConfig) -> None:
        S = cfg.dimscale if cfg.dimscale > 0 else 1.0
        ml, mc = cfg.paper_margin_left_mm * S, cfg.paper_margin_other_mm * S
        fx0, fy0, fx1, fy1 = ml, mc, res.sheet_width_mm - mc, res.sheet_height_mm - mc

        # 1. Zero out-of-frame views
        for vn, pv in res.placed_views.items():
            self.assertGreaterEqual(pv.min_x, fx0 - 1.5, f"{vn} left OOB")
            self.assertLessEqual(pv.max_x, fx1 + 1.5, f"{vn} right OOB")
            self.assertGreaterEqual(pv.min_y, fy0 - 1.5, f"{vn} bottom OOB")
            self.assertLessEqual(pv.max_y, fy1 + 1.5, f"{vn} top OOB")

        # 2. Zero view-to-view overlaps
        pvs = list(res.placed_views.items())
        for i in range(len(pvs)):
            for j in range(i + 1, len(pvs)):
                n1, a = pvs[i]
                n2, b = pvs[j]
                overlaps = (a.min_x < b.max_x and a.max_x > b.min_x and a.min_y < b.max_y and a.max_y > b.min_y)
                self.assertFalse(overlaps, f"View overlap: {n1} vs {n2}")

        # 3. Zero balloon leader crossings
        bals = [b for b in res.dimension_blocks if b.get("dimType") == "DATUM_SYMBOL"]
        for i in range(len(bals)):
            p1, k1 = bals[i].get("defPoint1", {}), bals[i].get("defPoint2", {})
            if not p1 or not k1:
                continue
            s1 = (p1["x"], p1["y"], k1["x"], k1["y"])
            for j in range(i + 1, len(bals)):
                p2, k2 = bals[j].get("defPoint1", {}), bals[j].get("defPoint2", {})
                if not p2 or not k2:
                    continue
                s2 = (p2["x"], p2["y"], k2["x"], k2["y"])
                self.assertFalse(_segments_intersect_2d(s1, s2, tol=0.1), f"Balloon crossing #{i} vs #{j}")

    def test_01_ultra_slender_beam_60_to_1(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-01.stp"), "超细长导轨梁", "EXT-01",
                boxes=[(0, 0, 0, 2400, 40, 35)],
                holes=[{"center": (x, 20, 17.5), "axis": (0, 0, 1), "radius": 6, "depth": 35} for x in (80, 1200, 2320)],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)
            self.assertGreaterEqual(len(res.dimension_blocks), 8)

    def test_02_ultra_tall_column_10_to_1(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-02.stp"), "超高立柱", "EXT-02",
                boxes=[(0, 0, 0, 180, 160, 40), (30, 25, 40, 150, 135, 1760), (0, 0, 1760, 180, 160, 1800)],
                holes=[{"center": (90, 80, 900), "axis": (0, 1, 0), "radius": 24, "depth": 110}],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)

    def test_03_ultra_thin_3mm_sheet_metal(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-03.stp"), "超薄钣金盖板", "EXT-03",
                boxes=[(0, 0, 0, 400, 300, 3)],
                holes=[{"center": (x, y, 1.5), "axis": (0, 0, 1), "radius": 5, "depth": 3} for x in (25, 375) for y in (25, 275)],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)

    def test_04_micro_precision_part_enlargement_scale(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-04.stp"), "微型精密传感器座", "EXT-04",
                boxes=[(0, 0, 0, 18, 12, 8)],
                holes=[{"center": (4, 6, 4), "axis": (0, 0, 1), "radius": 1.25, "depth": 8}, {"center": (14, 6, 4), "axis": (0, 0, 1), "radius": 1.25, "depth": 8}],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)
            self.assertIn(res.scale_label, ("5:1", "2:1"))
            self.assertLess(cfg.dimscale, 1.0)

    def test_05_massive_6000mm_heavy_furnace(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-05.stp"), "特大型冶金炉体框架", "EXT-05",
                boxes=[(0, 0, 0, 6000, 3200, 400), (400, 400, 400, 5600, 2800, 2800)],
                holes=[{"center": (3000, 1600, 1600), "axis": (1, 0, 0), "radius": 650, "depth": 5200}],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)
            self.assertGreaterEqual(cfg.dimscale, 8.0)

    def test_06_ultra_dense_24_part_assembly_and_multicolumn_bom(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            b24 = [(0, 0, 0, 1200, 600, 40)]
            n24 = ["主底板"]
            for i in range(23):
                col, row = i % 6, i // 6
                x0, y0 = 40 + col * 185, 40 + row * 130
                b24.append((x0, y0, 40, x0 + 140, y0 + 95, 160 + (i % 4) * 45))
                n24.append(f"模块组件-{i + 1:02d}")
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-06.stp"), "24件超密工业模组总成", "EXT-06",
                boxes=b24, box_names=n24, single_solid=False,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)
            self.assertEqual(len(res.model.bom_items), 24)

    def test_07_asme_third_angle_with_section_and_detail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            cfg.drawing_standard = "ASME"
            cfg.projection_angle = "THIRD"
            cfg.enabled_views = ["FRONT", "TOP", "RIGHT", "SECTION_AA", "DETAIL_B", "ISO"]
            res = StepToDxfPipeline(cfg).convert(
                "projects/samples/GB-105_高压化工三通法兰截止阀体.stp",
                output_dxf_path=os.path.join(td, "out.dxf"),
                force_recalculate_hlr=True,
            )
            self._assert_clean_drawing(res, cfg)


    def test_08_negative_coordinate_offset_model(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-08.stp"), "全负坐标偏置锻件座", "EXT-08",
                boxes=[
                    (-500, -300, -200, -180, -80, -140),
                    (-440, -250, -140, -240, -130, -40),
                ],
                holes=[
                    {"center": (-340, -190, -90), "axis": (0, 0, 1), "radius": 28, "depth": 160},
                    {"center": (-470, -270, -170), "axis": (0, 0, 1), "radius": 9, "depth": 60},
                    {"center": (-210, -110, -170), "axis": (0, 0, 1), "radius": 9, "depth": 60},
                ],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)
            self.assertGreaterEqual(len(res.placed_views), 4)

    def test_09_zero_hole_raw_forging_billet(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-09.stp"), "无孔阶梯锻坯毛坯块", "EXT-09",
                boxes=[
                    (0, 0, 0, 320, 180, 50),
                    (50, 30, 50, 270, 150, 120),
                    (100, 55, 120, 220, 125, 170),
                ],
                holes=[],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)
            self.assertGreaterEqual(len(res.dimension_blocks), 4)

    def test_10_micro_iso_ellipse_completeness(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            stp = write_valid_ap214_step_file(
                os.path.join(td, "EXT-04-ISO.stp"), "微型精密传感器座", "EXT-04",
                boxes=[(0, 0, 0, 18, 12, 8)],
                holes=[
                    {"center": (4, 6, 4), "axis": (0, 0, 1), "radius": 1.25, "depth": 8},
                    {"center": (14, 6, 4), "axis": (0, 0, 1), "radius": 1.25, "depth": 8},
                ],
                single_solid=True,
            )
            cfg = DrawingConfig()
            cfg.projects_root_dir = td
            res = StepToDxfPipeline(cfg).convert(stp, output_dxf_path=os.path.join(td, "out.dxf"), force_recalculate_hlr=True)
            self._assert_clean_drawing(res, cfg)
            iso_view = res.placed_views.get("ISO")
            self.assertIsNotNone(iso_view)
            # Two full Ø2.5 ellipses on ISO + box edges should have ample continuous segments
            self.assertGreaterEqual(len(iso_view.visible_segments), 48)

if __name__ == "__main__":
    unittest.main()

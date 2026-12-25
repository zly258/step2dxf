"""
Phase 7 Unit Tests: Pre-flight Drawing Checker, Checker Panel, and Manual Dimension Controller
(`tests/test_phase7_checker_and_manual_dim.py`).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import unittest

_ROOT = Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.models import Circle2D, PlannedDimension
from dxf.drawing_checker import (
    CheckIssue,
    CheckSeverity,
    issues_to_json_dict,
    run_drawing_checks,
)
from gui.manual_dim_controller import (
    ManualDimController,
    ManualDimMode,
    ManualDimensionRecord,
    equalize_parallel_spacing,
)


def _make_clean_sheet():
    view_boxes = {
        "FRONT": (50.0, 100.0, 150.0, 160.0),  # 100 x 60
        "ISO": (220.0, 100.0, 310.0, 170.0),
    }
    frame_bounds = (25.0, 10.0, 410.0, 287.0)
    dims = [
        PlannedDimension(
            block_name="DIM_OV_H",
            view_name="FRONT",
            kind="LINEAR_H",
            text="100",
            measurement=100.0,
            x1=50.0,
            y1=100.0,
            x2=150.0,
            y2=100.0,
            dim_line_coord=85.0,
            text_pos=(100.0, 82.0),
        ),
        PlannedDimension(
            block_name="DIM_OV_V",
            view_name="FRONT",
            kind="LINEAR_V",
            text="60",
            measurement=60.0,
            x1=150.0,
            y1=100.0,
            x2=150.0,
            y2=160.0,
            dim_line_coord=168.0,
            text_pos=(172.0, 130.0),
            text_rotation_deg=90.0,
        ),
    ]
    title_block = {
        "drawing_no": "S2D-2026-001",
        "part_name": "安装法兰座",
        "material": "45钢",
        "scale": "1:1",
    }
    return dims, view_boxes, frame_bounds, title_block


class TestDrawingChecker(unittest.TestCase):
    def test_clean_drawing_has_zero_issues(self):
        dims, view_boxes, frame_bounds, title_block = _make_clean_sheet()
        issues = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block)
        self.assertEqual(issues, [])
        payload = issues_to_json_dict(issues)
        self.assertTrue(payload["passed"])
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["summary"], {"ERROR": 0, "WARNING": 0, "INFO": 0})

    def test_rule_a_missing_overall_dimensions_on_primary_view(self):
        _, view_boxes, frame_bounds, title_block = _make_clean_sheet()
        # Only a small local segment, missing both 100 and 60 overall dims
        dims = [
            PlannedDimension(
                block_name="DIM_SEG",
                view_name="FRONT",
                kind="LINEAR_H",
                text="30",
                measurement=30.0,
                x1=50.0,
                y1=100.0,
                x2=80.0,
                y2=100.0,
                dim_line_coord=85.0,
                text_pos=(65.0, 82.0),
            )
        ]
        issues = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block)
        codes = [i.code for i in issues]
        self.assertIn("MISSING_OVERALL_DIM", codes)
        ov_issue = next(i for i in issues if i.code == "MISSING_OVERALL_DIM")
        self.assertEqual(ov_issue.view_name, "FRONT")
        self.assertEqual(ov_issue.severity, CheckSeverity.WARNING)

    def test_rule_b_undimensioned_holes_detected_and_cleared(self):
        dims, view_boxes, frame_bounds, title_block = _make_clean_sheet()
        holes = [
            {"view_name": "FRONT", "cx": 80.0, "cy": 130.0, "radius": 6.0},
            {"view_name": "FRONT", "cx": 120.0, "cy": 130.0, "radius": 6.0},
        ]
        issues = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block, holes=holes)
        hole_issues = [i for i in issues if i.code == "UNDIMENSIONED_HOLE"]
        self.assertEqual(len(hole_issues), 2)

        # Add a multi-hole callout covering both Φ12 holes
        dims.append(
            PlannedDimension(
                block_name="DIM_HOLE",
                view_name="FRONT",
                kind="DIAMETER",
                text="2×Φ12",
                measurement=12.0,
                center_point=(80.0, 130.0),
                arrow_tip=(86.0, 130.0),
                leader_knee=(95.0, 175.0),
                shelf_end=(110.0, 175.0),
                text_pos=(105.0, 178.0),
            )
        )
        issues_after = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block, holes=holes)
        self.assertEqual([i for i in issues_after if i.code == "UNDIMENSIONED_HOLE"], [])

        # Also test Circle2D input
        circle_holes = {"FRONT": [Circle2D(cx=100.0, cy=145.0, radius=4.0, is_hole=True)]}
        issues_circle = run_drawing_checks(
            dims, view_boxes, frame_bounds, title_block_meta=title_block, holes=circle_holes
        )
        self.assertEqual(len([i for i in issues_circle if i.code == "UNDIMENSIONED_HOLE"]), 1)

    def test_rule_c_text_to_text_and_text_to_outline_overlaps(self):
        dims, view_boxes, frame_bounds, title_block = _make_clean_sheet()
        # Overlapping text with DIM_OV_H at (100, 82)
        dims.append(
            PlannedDimension(
                block_name="DIM_CLASH_TEXT",
                view_name="FRONT",
                kind="LINEAR_H",
                text="40",
                measurement=40.0,
                x1=50.0,
                y1=100.0,
                x2=90.0,
                y2=100.0,
                dim_line_coord=84.0,
                text_pos=(101.0, 82.5),
            )
        )
        # Text placed directly inside FRONT view outline (50..150, 100..160)
        dims.append(
            PlannedDimension(
                block_name="DIM_CLASH_OUTLINE",
                view_name="FRONT",
                kind="LINEAR_H",
                text="25",
                measurement=25.0,
                x1=90.0,
                y1=100.0,
                x2=115.0,
                y2=100.0,
                dim_line_coord=125.0,
                text_pos=(102.0, 125.0),
            )
        )
        issues = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block)
        codes = {i.code for i in issues}
        self.assertIn("DIM_TEXT_OVERLAP", codes)
        self.assertIn("DIM_TEXT_OUTLINE_OVERLAP", codes)

    def test_rule_d_frame_border_overflow(self):
        dims, view_boxes, frame_bounds, title_block = _make_clean_sheet()
        dims.append(
            PlannedDimension(
                block_name="DIM_OOB",
                view_name="FRONT",
                kind="LEADER_NOTE",
                text="OUTSIDE",
                measurement=0.0,
                arrow_tip=(150.0, 160.0),
                leader_knee=(400.0, 285.0),
                shelf_end=(425.0, 295.0),
                text_pos=(420.0, 295.0),
            )
        )
        issues = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block)
        oob = [i for i in issues if i.code == "FRAME_BORDER_OVERFLOW"]
        self.assertEqual(len(oob), 1)
        self.assertEqual(oob[0].severity, CheckSeverity.ERROR)
        self.assertEqual(oob[0].dim_id, "DIM_OOB")

    def test_rule_e_closed_linear_dimension_chain(self):
        dims, view_boxes, frame_bounds, title_block = _make_clean_sheet()
        # Overall H is 50..150 (100). Add two segments 50..90 (40) and 90..150 (60) -> closed chain!
        dims.extend(
            [
                PlannedDimension(
                    block_name="DIM_SEG1",
                    view_name="FRONT",
                    kind="LINEAR_H",
                    text="40",
                    measurement=40.0,
                    x1=50.0,
                    y1=100.0,
                    x2=90.0,
                    y2=100.0,
                    dim_line_coord=74.0,
                    text_pos=(70.0, 71.0),
                ),
                PlannedDimension(
                    block_name="DIM_SEG2",
                    view_name="FRONT",
                    kind="LINEAR_H",
                    text="60",
                    measurement=60.0,
                    x1=90.0,
                    y1=100.0,
                    x2=150.0,
                    y2=100.0,
                    dim_line_coord=74.0,
                    text_pos=(120.0, 71.0),
                ),
            ]
        )
        issues = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block)
        chains = [i for i in issues if i.code == "CLOSED_DIM_CHAIN"]
        self.assertEqual(len(chains), 1)
        self.assertEqual(chains[0].severity, CheckSeverity.ERROR)

        # Marking one segment as reference "(60)" breaks the closed chain
        dims[-1].text = "(60)"
        issues_resolved = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=title_block)
        self.assertEqual([i for i in issues_resolved if i.code == "CLOSED_DIM_CHAIN"], [])

    def test_rule_f_missing_title_block_fields_and_json_export(self):
        dims, view_boxes, frame_bounds, _ = _make_clean_sheet()
        incomplete_tb = {
            "drawing_no": "DWG-100",
            "part_name": "",
            "material": "TBD",
            "scale": None,
        }
        issues = run_drawing_checks(dims, view_boxes, frame_bounds, title_block_meta=incomplete_tb)
        tb_issues = [i for i in issues if i.code == "MISSING_TITLE_BLOCK_FIELD"]
        self.assertEqual({i.dim_id for i in tb_issues}, {"part_name", "material", "scale"})

        payload = issues_to_json_dict(issues)
        # Verify strict JSON serializability
        encoded = json.dumps(payload, ensure_ascii=False)
        decoded = json.loads(encoded)
        self.assertFalse(decoded["passed"])
        self.assertEqual(decoded["total"], 3)
        self.assertEqual(decoded["summary"]["ERROR"], 3)
        self.assertEqual(len(decoded["issues"]), 3)


class TestDrawingCheckerPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls._app = QApplication.instance() or QApplication([])

    def test_no_inline_stylesheet_or_hardcoded_font_sizes(self):
        src_path = _SRC / "gui" / "checker_panel.py"
        text = src_path.read_text(encoding="utf-8")
        self.assertNotIn("setStyleSheet(", text)
        self.assertNotIn("setPointSize(", text)
        self.assertNotIn("setPixelSize(", text)

    def test_panel_instantiation_filtering_recheck_and_signal(self):
        from gui.checker_panel import DrawingCheckerPanel

        recheck_calls = []
        sample_issues = [
            CheckIssue("FRAME_BORDER_OVERFLOW", CheckSeverity.ERROR, "越界", "超出图框", "FRONT", 420.0, 290.0, "D1"),
            CheckIssue("UNDIMENSIONED_HOLE", CheckSeverity.WARNING, "未标注孔", "Φ10 孔", "TOP", 100.0, 180.0, "H1"),
            CheckIssue("INFO_NOTE", CheckSeverity.INFO, "提示项", "建议补充倒角", "LEFT", 210.0, 120.0, "I1"),
        ]

        panel = DrawingCheckerPanel(recheck_callback=lambda: (recheck_calls.append(1) or sample_issues))
        self.assertEqual(
            [panel.filter_combo.itemText(i) for i in range(panel.filter_combo.count())],
            ["全部", "错误", "警告", "提示"],
        )
        self.assertEqual(panel.recheck_button.text(), "重新检查")

        # Click "重新检查" button -> emits recheckRequested & populates issues via callback
        recheck_signals = []
        panel.recheckRequested.connect(lambda: recheck_signals.append(True))
        panel.recheck_button.click()
        self.assertEqual(len(recheck_signals), 1)
        self.assertEqual(len(recheck_calls), 1)
        self.assertEqual(panel.issue_tree.topLevelItemCount(), 3)

        # Filter by 错误 / 警告 / 提示 / 全部
        panel.set_severity_filter("错误")
        self.assertEqual(panel.issue_tree.topLevelItemCount(), 1)
        self.assertEqual(panel.visible_issues()[0].code, "FRAME_BORDER_OVERFLOW")

        panel.set_severity_filter("警告")
        self.assertEqual(panel.issue_tree.topLevelItemCount(), 1)
        self.assertEqual(panel.visible_issues()[0].code, "UNDIMENSIONED_HOLE")

        panel.set_severity_filter("提示")
        self.assertEqual(panel.issue_tree.topLevelItemCount(), 1)
        self.assertEqual(panel.visible_issues()[0].code, "INFO_NOTE")

        panel.set_severity_filter("全部")
        self.assertEqual(panel.issue_tree.topLevelItemCount(), 3)

        # Clicking & double-clicking emit issueActivated(paper_x, paper_y, view_name)
        activated = []
        panel.issueActivated.connect(lambda x, y, v: activated.append((x, y, v)))
        second_item = panel.issue_tree.topLevelItem(1)
        panel.issue_tree.itemClicked.emit(second_item, 0)
        panel.issue_tree.itemDoubleClicked.emit(second_item, 0)
        self.assertEqual(activated, [(100.0, 180.0, "TOP"), (100.0, 180.0, "TOP")])


class TestManualDimController(unittest.TestCase):
    def test_click_state_transitions_for_all_modes(self):
        ctrl = ManualDimController()

        # NONE mode ignores clicks
        self.assertIsNone(ctrl.handle_click(10.0, 20.0, "FRONT"))

        # LINEAR: 2-point
        ctrl.set_mode(ManualDimMode.LINEAR)
        self.assertIsNone(ctrl.handle_click(50.0, 100.0, "FRONT"))
        self.assertEqual(len(ctrl.pending_points), 1)
        lin = ctrl.handle_click(150.0, 100.0, "FRONT")
        self.assertIsNotNone(lin)
        self.assertEqual(lin.mode, ManualDimMode.LINEAR)
        self.assertEqual(lin.text_override, "100")
        self.assertEqual(len(ctrl.pending_points), 0)

        # DIAMETER: center + rim
        ctrl.set_mode(ManualDimMode.DIAMETER)
        self.assertIsNone(ctrl.handle_click(80.0, 130.0, "FRONT"))
        dia = ctrl.handle_click(90.0, 130.0, "FRONT")
        self.assertIsNotNone(dia)
        self.assertEqual(dia.mode, ManualDimMode.DIAMETER)
        self.assertEqual(dia.text_override, "Φ20")
        self.assertIsNotNone(dia.elbow_pos)

        # ANGLE: 3-point (vertex + two orthogonal rays -> 90°)
        ctrl.set_mode(ManualDimMode.ANGLE)
        self.assertIsNone(ctrl.handle_click(0.0, 0.0, "FRONT"))
        self.assertIsNone(ctrl.handle_click(20.0, 0.0, "FRONT"))
        ang = ctrl.handle_click(0.0, 20.0, "FRONT")
        self.assertIsNotNone(ang)
        self.assertEqual(ang.mode, ManualDimMode.ANGLE)
        self.assertEqual(ang.text_override, "90°")
        self.assertEqual(ang.p3, (0.0, 20.0))

        # 1-point modes: CHAMFER, ROUGHNESS, GDT, LEADER_NOTE
        for mode, custom_text in (
            (ManualDimMode.CHAMFER, "C2"),
            (ManualDimMode.ROUGHNESS, "Ra 1.6"),
            (ManualDimMode.GDT, "◎ Φ0.02 A"),
            (ManualDimMode.LEADER_NOTE, "热处理 HRC45"),
        ):
            ctrl.set_mode(mode)
            rec = ctrl.handle_click(120.0, 140.0, "FRONT", text_override=custom_text)
            self.assertIsNotNone(rec)
            self.assertEqual(rec.mode, mode)
            self.assertEqual(rec.text_override, custom_text)
            self.assertIsNotNone(rec.elbow_pos)

        self.assertEqual(len(ctrl.records), 7)

    def test_drag_hide_delete_and_undo_redo(self):
        ctrl = ManualDimController()
        ctrl.set_mode(ManualDimMode.DIAMETER)
        ctrl.handle_click(10.0, 10.0, "FRONT")
        rec = ctrl.handle_click(20.0, 10.0, "FRONT")
        assert rec is not None
        orig_text_pos = rec.text_pos
        orig_elbow = rec.elbow_pos

        ctrl.move_dim_text(rec.dim_id, 55.0, 65.0)
        self.assertEqual(ctrl.get_dim(rec.dim_id).text_pos, (55.0, 65.0))

        ctrl.move_leader_elbow(rec.dim_id, 38.0, 42.0)
        self.assertEqual(ctrl.get_dim(rec.dim_id).elbow_pos, (38.0, 42.0))

        hidden_state = ctrl.toggle_hide_dim(rec.dim_id)
        self.assertTrue(hidden_state)
        self.assertTrue(ctrl.get_dim(rec.dim_id).hidden)

        self.assertTrue(ctrl.delete_dim(rec.dim_id))
        self.assertIsNone(ctrl.get_dim(rec.dim_id))
        self.assertFalse(ctrl.delete_dim("NON_EXISTENT"))

        # Undo delete -> restored (still hidden)
        self.assertTrue(ctrl.undo())
        self.assertIsNotNone(ctrl.get_dim(rec.dim_id))
        self.assertTrue(ctrl.get_dim(rec.dim_id).hidden)

        # Undo hide -> visible again
        self.assertTrue(ctrl.undo())
        self.assertFalse(ctrl.get_dim(rec.dim_id).hidden)

        # Undo elbow move -> original elbow
        self.assertTrue(ctrl.undo())
        self.assertEqual(ctrl.get_dim(rec.dim_id).elbow_pos, orig_elbow)

        # Undo text move -> original text_pos
        self.assertTrue(ctrl.undo())
        self.assertEqual(ctrl.get_dim(rec.dim_id).text_pos, orig_text_pos)

        # Redo text move & elbow move
        self.assertTrue(ctrl.redo())
        self.assertEqual(ctrl.get_dim(rec.dim_id).text_pos, (55.0, 65.0))
        self.assertTrue(ctrl.redo())
        self.assertEqual(ctrl.get_dim(rec.dim_id).elbow_pos, (38.0, 42.0))

    def test_equalize_parallel_spacing_and_serialization(self):
        ctrl = ManualDimController()
        # Add 3 horizontal parallel dims with uneven Y offsets and 2 vertical with uneven X offsets
        h1 = ManualDimensionRecord("MDIM_001", ManualDimMode.LINEAR, "FRONT", (0, 0), (40, 0), (20, 10.0), "40")
        h2 = ManualDimensionRecord("MDIM_002", ManualDimMode.LINEAR, "FRONT", (0, 0), (80, 0), (40, 13.5), "80")
        h3 = ManualDimensionRecord("MDIM_003", ManualDimMode.LINEAR, "FRONT", (0, 0), (120, 0), (60, 34.0), "120")
        v1 = ManualDimensionRecord("MDIM_004", ManualDimMode.LINEAR, "FRONT", (0, 0), (0, 50), (130.0, 25.0), "50")
        v2 = ManualDimensionRecord("MDIM_005", ManualDimMode.LINEAR, "FRONT", (0, 0), (0, 90), (155.0, 45.0), "90")
        for r in (h1, h2, h3, v1, v2):
            ctrl.add_record(r)

        ctrl.equalize_parallel_spacing(spacing_mm=9.0)
        ys = [ctrl.get_dim(i).text_pos[1] for i in ("MDIM_001", "MDIM_002", "MDIM_003")]
        self.assertEqual(ys, [10.0, 19.0, 28.0])
        xs = [ctrl.get_dim(i).text_pos[0] for i in ("MDIM_004", "MDIM_005")]
        self.assertEqual(xs, [130.0, 139.0])

        # Standalone function check
        standalone = [
            ManualDimensionRecord("S1", ManualDimMode.LINEAR, "TOP", (0, 0), (50, 0), (25, 20.0), "50"),
            ManualDimensionRecord("S2", ManualDimMode.LINEAR, "TOP", (0, 0), (100, 0), (50, 45.0), "100"),
        ]
        equalize_parallel_spacing(standalone, spacing_mm=12.0)
        self.assertEqual([r.text_pos[1] for r in standalone], [20.0, 32.0])

        # Undo restores original uneven spacing
        self.assertTrue(ctrl.undo())
        self.assertAlmostEqual(ctrl.get_dim("MDIM_002").text_pos[1], 13.5)

        # Round-trip to_dict / from_dict through JSON
        ctrl.set_mode(ManualDimMode.CHAMFER)
        serialized = json.dumps(ctrl.to_dict(), ensure_ascii=False)
        restored = ManualDimController.from_dict(json.loads(serialized))
        self.assertEqual(restored.mode, ManualDimMode.CHAMFER)
        self.assertEqual(len(restored.records), 5)
        self.assertEqual(restored.get_dim("MDIM_003").text_override, "120")
        self.assertEqual(restored.get_dim("MDIM_005").p2, (0.0, 90.0))


if __name__ == "__main__":
    unittest.main()

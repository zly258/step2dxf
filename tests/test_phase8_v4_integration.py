import os
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from core.config_manager import DrawingConfig
from core.font_resolver import estimate_shx_text_width_mm
from core.profile_packager import export_enterprise_profile, import_enterprise_profile
from dxf.drawing_checker import run_drawing_checks, issues_to_json_dict


class TestPhase8V4Integration(unittest.TestCase):
    def test_v4_config_defaults_and_profile_roundtrip(self):
        cfg = DrawingConfig()
        self.assertTrue(cfg.enable_cross_view_dedup)
        self.assertTrue(cfg.enable_metric_thread_recognition)
        self.assertTrue(cfg.enable_pmi_extraction)
        self.assertTrue(cfg.enable_parallel_hlr)
        self.assertTrue(cfg.enable_revision_associativity)
        self.assertTrue(cfg.enable_magnetic_balloon_align)
        self.assertEqual(cfg.section_mode, "FULL")
        self.assertEqual(cfg.shx_font_name, "gbcbig.shx")

        with tempfile.TemporaryDirectory() as td:
            out_p = Path(td) / "std.s2dprofile"
            export_enterprise_profile(out_p, asdict(cfg), profile_name="GB-Std")
            loaded = import_enterprise_profile(out_p)
            self.assertEqual(loaded["manifest"]["profile_name"], "GB-Std")
            self.assertEqual(loaded["config"]["shx_font_name"], "gbcbig.shx")

    def test_font_resolver_shx_calibration(self):
        w_cn = estimate_shx_text_width_mm("技术要求", 3.5, 0.8, "gbcbig.shx")
        w_en = estimate_shx_text_width_mm("4×M10-6H", 3.5, 0.8, "simplex.shx")
        self.assertGreater(w_cn, 8.0)
        self.assertGreater(w_en, 10.0)

    def test_gui_v4_checker_dock_and_manual_dim_controller(self):
        from PySide6.QtWidgets import QApplication
        from gui.pyside_app import Step2DxfPySideWindow
        from gui.manual_dim_controller import ManualDimMode

        app = QApplication.instance() or QApplication([])
        win = Step2DxfPySideWindow()
        self.assertTrue(hasattr(win, "checker_dock"))
        self.assertTrue(hasattr(win, "checker_panel"))
        self.assertTrue(hasattr(win, "manual_dim_controller"))

        issues = win.on_run_drawing_checker()
        self.assertIsInstance(issues, list)
        rep = issues_to_json_dict(issues)
        self.assertIn("summary", rep)

        # Verify manual dim controller works on window
        win.manual_dim_controller.set_mode(ManualDimMode.LINEAR)
        win.manual_dim_controller.handle_click(10.0, 20.0, "FRONT")
        rec = win.manual_dim_controller.handle_click(60.0, 20.0, "FRONT")
        self.assertIsNotNone(rec)
        win.close()

    def test_bom_dialog_standard_part_grouping(self):
        from PySide6.QtWidgets import QApplication
        from gui.bom_customize_dialog import BomCustomizeDialog

        app = QApplication.instance() or QApplication([])
        from types import SimpleNamespace
        from dxf.assembly_enhancements import group_standard_parts_bom
        items = [
            SimpleNamespace(note='', seq=1, code="GB/T 5782", name="六角头螺栓 M10×30", qty=4, material="8.8级", unit_weight_kg=0.03, total_weight_kg=0.12),
            SimpleNamespace(note='', seq=2, code="GB/T 5782", name="六角头螺栓 M10×30", qty=2, material="8.8级", unit_weight_kg=0.03, total_weight_kg=0.06),
            SimpleNamespace(note='', seq=3, code="PRT-01", name="底座", qty=1, material="Q235B", unit_weight_kg=5.2, total_weight_kg=5.2),
        ]
        dlg = BomCustomizeDialog(DrawingConfig(), items)
        self.assertEqual(dlg.table.rowCount(), 3)
        grouped = group_standard_parts_bom([
            {"item_no": it.seq, "code": it.code, "name": it.name, "qty": it.qty, "material": it.material, "weight": it.unit_weight_kg}
            for it in items
        ])
        self.assertEqual(len(grouped), 2)
        dlg.close()


if __name__ == "__main__":
    unittest.main()

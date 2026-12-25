"""
Phase 7 Unit Tests:
- Model Revision Associativity & Dangling-Dimension Detection (`core.associativity_engine`)
- Multi-Core Parallel HLR Dispatcher & Content-Hash Disk Cache (`engine.parallel_hlr`)
- Enterprise `.s2dprofile` Bundle & AutoCAD SHX Width Calibration (`core.profile_packager`)
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time
import unittest
import zipfile

from core.associativity_engine import (
    FeatureFingerprint,
    RevisionSyncReport,
    compute_feature_fingerprint,
    reconcile_model_revision,
)
from core.models import CylinderFeature3D
from core.profile_packager import (
    SHX_WIDTH_CALIBRATION,
    ProfileIntegrityError,
    ProfileSecurityError,
    estimate_shx_text_width_mm,
    export_enterprise_profile,
    import_enterprise_profile,
)
from engine.parallel_hlr import (
    DiskHlrCache,
    compute_geometry_hash,
    run_parallel_hlr_jobs,
)


def _picklable_hlr_worker(job: dict) -> dict:
    """Top-level picklable worker for ProcessPoolExecutor testing."""
    return {
        "view": job["view"],
        "segments": job["idx"] * 10 + 1,
    }


class TestAssociativityEngine(unittest.TestCase):
    def test_fingerprint_canonicalization_and_3d_model_support(self) -> None:
        fp_pos = compute_feature_fingerprint(
            {
                "kind": "hole",
                "view_name": "front",
                "nominal_mm": 12.0,
                "center": (50.0, 25.0),
                "view_bbox": (0.0, 0.0, 100.0, 100.0),
                "axis": (0.0, 0.0, 5.0),
            }
        )
        fp_neg = compute_feature_fingerprint(
            {
                "kind": "HOLE",
                "view_name": "FRONT",
                "nominal_mm": 12.0,
                "center_norm": (0.5, 0.25),
                "axis": (0.0, 0.0, -2.0),
            }
        )
        self.assertEqual(fp_pos, fp_neg)
        self.assertEqual(fp_pos.center_norm, (0.5, 0.25))
        self.assertEqual(fp_pos.axis, (0.0, 0.0, 1.0))

        # Supports existing CylinderFeature3D dataclass seamlessly
        cyl = CylinderFeature3D(
            center=(10.0, 20.0, 0.0),
            axis=(0.0, 0.0, -1.0),
            radius=6.0,
            u_span_rad=6.283185,
            bbox=(4.0, 14.0, 0.0, 16.0, 26.0, 10.0),
            is_full_hole=True,
        )
        fp_cyl = compute_feature_fingerprint(cyl)
        self.assertEqual(fp_cyl.kind, "HOLE")
        self.assertAlmostEqual(fp_cyl.nominal_mm, 12.0, places=3)
        self.assertEqual(fp_cyl.axis, (0.0, 0.0, 1.0))

    def test_reconcile_preserves_layout_updates_hole_and_flags_dangling(self) -> None:
        old_snapshot = {
            "view_positions": {"FRONT": (120.0, 160.0), "TOP": (120.0, 70.0), "ISO": (300.0, 160.0)},
            "scale": "1:2",
            "paper_format": "A3",
            "section_planes": [{"name": "A-A", "axis": "X", "offset_mm": 40.0}],
            "title_block_meta": {"drawing_no": "DWG-2026-001", "material": "45钢", "author": "Engineer A"},
            "manual_dims": [{"id": "m1", "text": "R5", "view_name": "FRONT", "x": 140.0, "y": 175.0}],
            "dimensions": [
                {
                    "id": "d_len",
                    "kind": "LINEAR_H",
                    "view_name": "FRONT",
                    "measurement": 100.0,
                    "text": "100",
                    "center_norm": (0.50, 0.10),
                    "axis": (1.0, 0.0, 0.0),
                },
                {
                    "id": "d_hole_a",
                    "kind": "DIAMETER",
                    "view_name": "FRONT",
                    "measurement": 12.0,
                    "text": "Φ12",
                    "center_norm": (0.25, 0.50),
                    "axis": (0.0, 0.0, 1.0),
                },
                {
                    "id": "d_hole_removed",
                    "kind": "DIAMETER",
                    "view_name": "FRONT",
                    "measurement": 8.0,
                    "text": "Φ8",
                    "center_norm": (0.80, 0.75),
                    "axis": (0.0, 0.0, 1.0),
                },
            ],
        }

        new_features = [
            # Unchanged overall length
            {
                "id": "f_len",
                "kind": "LINEAR_H",
                "view_name": "FRONT",
                "nominal_mm": 100.0,
                "center_norm": (0.505, 0.102),
                "axis": (1.0, 0.0, 0.0),
            },
            # Hole A resized from Φ12 -> Φ14 and slightly shifted within tol_pos_norm
            {
                "id": "f_hole_a_rev2",
                "kind": "HOLE",
                "view_name": "FRONT",
                "nominal_mm": 14.0,
                "center_norm": (0.26, 0.51),
                "axis": (0.0, 0.0, -1.0),
            },
            # Brand-new feature in rev2 (should increment new_features_count)
            {
                "id": "f_new_slot",
                "kind": "LINEAR_V",
                "view_name": "TOP",
                "nominal_mm": 24.0,
                "center_norm": (0.60, 0.40),
                "axis": (0.0, 1.0, 0.0),
            },
        ]

        report = reconcile_model_revision(old_snapshot, new_features)
        self.assertIsInstance(report, RevisionSyncReport)

        # User layout & metadata preserved verbatim (and isolated from mutation)
        self.assertEqual(report.preserved_view_positions, old_snapshot["view_positions"])
        self.assertEqual(report.preserved_scale, "1:2")
        self.assertEqual(report.preserved_paper_format, "A3")
        self.assertEqual(report.preserved_section_planes, old_snapshot["section_planes"])
        self.assertEqual(report.preserved_title_block_meta, old_snapshot["title_block_meta"])
        self.assertEqual(report.preserved_manual_dims, old_snapshot["manual_dims"])

        report.preserved_view_positions["FRONT"] = (0.0, 0.0)
        self.assertEqual(old_snapshot["view_positions"]["FRONT"], (120.0, 160.0))

        # Rebound & updated counts
        self.assertEqual(len(report.rebound_dims), 2)
        self.assertEqual(len(report.updated_dims), 1)
        self.assertEqual(len(report.dangling_dims), 1)
        self.assertEqual(report.new_features_count, 1)

        # Verify updated hole dimension details
        upd = report.updated_dims[0]
        self.assertEqual(upd["id"], "d_hole_a")
        self.assertTrue(upd["updated"])
        self.assertFalse(upd["dangling"])
        self.assertEqual(upd["status"], "UPDATED")
        self.assertAlmostEqual(upd["old_measurement"], 12.0)
        self.assertAlmostEqual(upd["measurement"], 14.0)
        self.assertAlmostEqual(upd["delta_mm"], 2.0)
        self.assertEqual(upd["text"], "Φ14")
        self.assertEqual(upd["matched_feature_id"], "f_hole_a_rev2")

        # Verify dangling dimension preserved and clearly flagged
        dang = report.dangling_dims[0]
        self.assertEqual(dang["id"], "d_hole_removed")
        self.assertTrue(dang["dangling"])
        self.assertFalse(dang["updated"])
        self.assertEqual(dang["status"], "DANGLING")
        self.assertEqual(dang["text"], "Φ8")

    def test_one_to_one_assignment_avoids_double_binding(self) -> None:
        snapshot = {
            "dimensions": [
                {"id": "d1", "kind": "HOLE", "view_name": "FRONT", "measurement": 10.0, "center_norm": (0.30, 0.50)},
                {"id": "d2", "kind": "HOLE", "view_name": "FRONT", "measurement": 10.0, "center_norm": (0.32, 0.50)},
            ]
        }
        # Only one hole remains at (0.30, 0.50); d1 should claim it, d2 must become DANGLING
        new_feats = [
            {"id": "f1", "kind": "HOLE", "view_name": "FRONT", "nominal_mm": 10.0, "center_norm": (0.30, 0.50)}
        ]
        report = reconcile_model_revision(snapshot, new_feats, tol_pos_norm=0.08)
        self.assertEqual(len(report.rebound_dims), 1)
        self.assertEqual(report.rebound_dims[0]["id"], "d1")
        self.assertEqual(len(report.dangling_dims), 1)
        self.assertEqual(report.dangling_dims[0]["id"], "d2")
        self.assertEqual(report.dangling_dims[0]["status"], "DANGLING")


class TestParallelHlrAndDiskCache(unittest.TestCase):
    def test_compute_geometry_hash_deterministic_and_sensitive(self) -> None:
        step_data = b"ISO-10303-21;HEADER;ENDSEC;DATA;#1=CARTESIAN_POINT('',(0.,0.,0.));ENDSEC;END-ISO-10303-21;"
        with tempfile.TemporaryDirectory() as td:
            step_file = Path(td) / "part.stp"
            step_file.write_bytes(step_data)

            h_bytes = compute_geometry_hash(step_data, ["TOP", "FRONT"], {"scale": 1.0, "hidden": True})
            h_path = compute_geometry_hash(step_file, ["front", "top"], {"hidden": True, "scale": 1.0})
            self.assertEqual(h_bytes, h_path)
            self.assertEqual(len(h_bytes), 64)

            h_diff_cfg = compute_geometry_hash(step_data, ["FRONT", "TOP"], {"hidden": False, "scale": 1.0})
            h_diff_view = compute_geometry_hash(step_data, ["FRONT", "ISO"], {"hidden": True, "scale": 1.0})
            h_diff_geo = compute_geometry_hash(step_data + b" ", ["FRONT", "TOP"], {"hidden": True, "scale": 1.0})
            self.assertNotEqual(h_bytes, h_diff_cfg)
            self.assertNotEqual(h_bytes, h_diff_view)
            self.assertNotEqual(h_bytes, h_diff_geo)

    def test_disk_hlr_cache_hit_miss_lru_eviction_and_corrupt_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache = DiskHlrCache(td, max_entries=3)
            self.assertIsNone(cache.get("missing_key"))

            cache.put("k1", {"view": "FRONT", "segs": [1, 2]})
            cache.put("k2", {"view": "TOP", "segs": [3, 4]})
            cache.put("k3", {"view": "LEFT", "segs": [5, 6]})
            self.assertEqual(len(cache), 3)

            # Touch k1 so k2 becomes the least-recently-used entry
            self.assertEqual(cache.get("k1"), {"view": "FRONT", "segs": [1, 2]})

            # Insert k4 -> must evict k2 (LRU), keeping k1, k3, k4
            cache.put("k4", {"view": "ISO", "segs": [7, 8]})
            self.assertEqual(len(cache), 3)
            self.assertIsNone(cache.get("k2"))
            self.assertIsNotNone(cache.get("k1"))
            self.assertIsNotNone(cache.get("k3"))
            self.assertIsNotNone(cache.get("k4"))

            stats = cache.stats()
            self.assertEqual(stats["evictions"], 1)
            self.assertGreaterEqual(stats["hits"], 4)
            self.assertGreaterEqual(stats["misses"], 2)

            # Corrupt an entry on disk -> cache recovers gracefully as miss
            corrupt_path = Path(td) / "k3.json.gz"
            corrupt_path.write_bytes(b"not-valid-gzip-data")
            self.assertIsNone(cache.get("k3"))
            self.assertFalse(corrupt_path.exists())

            # Persistence across a fresh cache instance
            cache2 = DiskHlrCache(td, max_entries=3)
            self.assertEqual(cache2.get("k4"), {"view": "ISO", "segs": [7, 8]})

    def test_parallel_hlr_ordering_cache_integration_and_fallbacks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache = DiskHlrCache(td, max_entries=50)
            call_count = {"n": 0}

            def slow_reverse_worker(job: dict) -> dict:
                # Later jobs finish faster to verify deterministic output ordering
                call_count["n"] += 1
                time.sleep(0.015 * (4 - job["idx"]))
                return {"view": job["view"], "idx": job["idx"]}

            jobs = [
                {"view": "FRONT", "idx": 0, "cache_key": "hlr_front"},
                {"view": "TOP", "idx": 1, "cache_key": "hlr_top"},
                {"view": "LEFT", "idx": 2, "cache_key": "hlr_left"},
                {"view": "ISO", "idx": 3, "cache_key": "hlr_iso"},
            ]

            run1 = run_parallel_hlr_jobs(jobs, slow_reverse_worker, max_workers=4, disk_cache=cache)
            self.assertEqual([r["view"] for r in run1.results], ["FRONT", "TOP", "LEFT", "ISO"])
            self.assertEqual(run1.telemetry["executor"], "thread")
            self.assertEqual(run1.telemetry["cache_hits"], 0)
            self.assertEqual(run1.telemetry["cache_misses"], 4)
            self.assertEqual(call_count["n"], 4)

            # Second run should hit disk cache 100% with zero worker executions
            run2 = run_parallel_hlr_jobs(jobs, slow_reverse_worker, max_workers=4, disk_cache=cache)
            self.assertEqual([r["view"] for r in run2.results], ["FRONT", "TOP", "LEFT", "ISO"])
            self.assertEqual(run2.telemetry["executor"], "cache_only")
            self.assertEqual(run2.telemetry["cache_hits"], 4)
            self.assertEqual(run2.telemetry["cache_hit_rate"], 1.0)
            self.assertEqual(call_count["n"], 4)

            # Single-job sequential fallback
            single = run_parallel_hlr_jobs([jobs[0]], lambda j: j["view"])
            self.assertEqual(single.results, ["FRONT"])
            self.assertEqual(single.telemetry["executor"], "sequential")

            # ProcessPoolExecutor with non-picklable lambda falls back safely to sequential
            non_picklable = run_parallel_hlr_jobs(
                jobs[:3],
                lambda j: j["idx"] * 2,
                max_workers=2,
                prefer_processes=True,
            )
            self.assertEqual(non_picklable.results, [0, 2, 4])
            self.assertEqual(non_picklable.telemetry["executor"], "sequential")
            self.assertEqual(non_picklable.telemetry["fallback_reason"], "non_picklable_worker_or_job")

            # ProcessPoolExecutor with top-level picklable worker succeeds in deterministic order
            proc_res = run_parallel_hlr_jobs(
                jobs[:3],
                _picklable_hlr_worker,
                max_workers=2,
                prefer_processes=True,
            )
            self.assertEqual([r["view"] for r in proc_res.results], ["FRONT", "TOP", "LEFT"])
            self.assertEqual([r["segments"] for r in proc_res.results], [1, 11, 21])
            self.assertEqual(proc_res.telemetry["executor"], "process")


class TestProfilePackagerAndShxCalibration(unittest.TestCase):
    def test_s2dprofile_export_import_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            tpl_a3 = td_path / "GB_A3_Frame.dxf"
            tpl_a4 = td_path / "GB_A4_Frame.dxf"
            tpl_a3.write_text("0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n", encoding="utf-8")
            tpl_a4.write_text("0\nSECTION\n2\nENTITIES\n0\nENDSEC\n0\nEOF\n", encoding="utf-8")

            profile_file = td_path / "acme_corp.s2dprofile"
            config = {
                "standard": "GB/T",
                "paper_format": "A3",
                "shx_font": "gbcbig.shx",
                "width_factor": 0.8,
            }
            tech_reqs = "1. 未注倒角C1。\n2. 去毛刺锐边倒钝。"
            bom_cols = [
                {"key": "seq", "label": "序号", "width_mm": 10.0},
                {"key": "code", "label": "图号", "width_mm": 35.0},
                {"key": "name", "label": "名称", "width_mm": 40.0},
            ]

            out = export_enterprise_profile(
                profile_file,
                config_dict=config,
                template_paths=[tpl_a3, tpl_a4],
                tech_reqs_text=tech_reqs,
                bom_columns=bom_cols,
                profile_name="ACME Precision GB/T",
            )
            self.assertEqual(out, profile_file)
            self.assertTrue(profile_file.is_file())

            extract_dir = td_path / "imported_templates"
            loaded = import_enterprise_profile(profile_file, target_template_dir=extract_dir)

            self.assertEqual(loaded["profile_name"], "ACME Precision GB/T")
            self.assertEqual(loaded["config"], config)
            self.assertEqual(loaded["tech_requirements"], tech_reqs)
            self.assertEqual(loaded["bom_columns"], bom_cols)
            self.assertEqual(sorted(loaded["template_names"]), ["GB_A3_Frame.dxf", "GB_A4_Frame.dxf"])
            self.assertEqual(len(loaded["extracted_templates"]), 2)
            self.assertTrue((extract_dir / "GB_A3_Frame.dxf").is_file())
            self.assertEqual((extract_dir / "GB_A3_Frame.dxf").read_text(encoding="utf-8"), tpl_a3.read_text(encoding="utf-8"))

    def test_zip_slip_path_traversal_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            malicious_cases = [
                "../escaped.dxf",
                "templates/../../pwned.txt",
                "/etc/passwd",
                "C:/Windows/win.ini",
            ]
            for idx, bad_name in enumerate(malicious_cases):
                bad_zip = td_path / f"bad_{idx}.s2dprofile"
                with zipfile.ZipFile(bad_zip, "w") as zf:
                    zf.writestr("manifest.json", json.dumps({"format": "s2dprofile", "files": {}}))
                    zf.writestr(bad_name, "malicious payload")

                with self.assertRaises(ProfileSecurityError, msg=f"Failed to reject {bad_name!r}"):
                    import_enterprise_profile(bad_zip, target_template_dir=td_path / "out")

    def test_manifest_tampering_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            good_zip = td_path / "good.s2dprofile"
            export_enterprise_profile(good_zip, config_dict={"standard": "GB/T"})

            tampered_zip = td_path / "tampered.s2dprofile"
            with zipfile.ZipFile(good_zip, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
                for item in zin.infolist():
                    data = zin.read(item.filename)
                    if item.filename == "drawing_config.json":
                        data = b'{"standard": "TAMPERED"}'
                    zout.writestr(item, data)

            with self.assertRaises(ProfileIntegrityError):
                import_enterprise_profile(tampered_zip)

    def test_shx_width_calibration_math(self) -> None:
        self.assertIn("gbcbig.shx", SHX_WIDTH_CALIBRATION)
        self.assertIn("simplex.shx", SHX_WIDTH_CALIBRATION)

        # Empty / non-positive guards
        self.assertEqual(estimate_shx_text_width_mm("", 3.5), 0.0)
        self.assertEqual(estimate_shx_text_width_mm("ABC", 0.0), 0.0)
        self.assertEqual(estimate_shx_text_width_mm("ABC", 3.5, width_factor=0.0), 0.0)

        # CJK glyphs are wider than ASCII digits/lowercase at same height
        w_cjk = estimate_shx_text_width_mm("技术要求", 3.5, width_factor=0.8, shx_font="gbcbig.shx")
        w_ascii = estimate_shx_text_width_mm("abcd", 3.5, width_factor=0.8, shx_font="gbcbig.shx")
        w_narrow = estimate_shx_text_width_mm("1111", 3.5, width_factor=0.8, shx_font="gbcbig.shx")
        w_wide = estimate_shx_text_width_mm("WWWW", 3.5, width_factor=0.8, shx_font="gbcbig.shx")
        self.assertGreater(w_cjk, w_ascii)
        self.assertGreater(w_wide, w_narrow)

        # Linear scaling with text height and width factor
        w_h5 = estimate_shx_text_width_mm("Φ20±0.05", 5.0, width_factor=0.8)
        w_h10 = estimate_shx_text_width_mm("Φ20±0.05", 10.0, width_factor=0.8)
        self.assertAlmostEqual(w_h10, w_h5 * 2.0, places=3)

        w_wf1 = estimate_shx_text_width_mm("Φ20±0.05", 5.0, width_factor=1.0)
        self.assertAlmostEqual(w_h5, w_wf1 * 0.8, places=3)

        # AutoCAD control codes %%c / %%p / %%d match Unicode Φ / ± / °
        w_unicode = estimate_shx_text_width_mm("4×Φ12±0.1 45°", 3.5, width_factor=0.8)
        w_codes = estimate_shx_text_width_mm("4×%%c12%%p0.1 45%%d", 3.5, width_factor=0.8)
        self.assertAlmostEqual(w_unicode, w_codes, places=4)

        # Multi-line text returns the width of the widest line
        w_single_long = estimate_shx_text_width_mm("未注公差按GB/T 1804-m", 3.5)
        w_multiline = estimate_shx_text_width_mm("注:\n未注公差按GB/T 1804-m\\P去毛刺", 3.5)
        self.assertAlmostEqual(w_multiline, w_single_long, places=4)


if __name__ == "__main__":
    unittest.main()

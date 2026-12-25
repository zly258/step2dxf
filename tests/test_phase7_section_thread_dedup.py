"""
Phase 7 Unit Tests (`tests/test_phase7_section_thread_dedup.py`):
  1. Stepped section geometry, half-section splitting, and GB/T 4458.6 hatch rules.
  2. ISO/GB M3-M36 metric thread recognition and GB/T 4459.1 3/4 thread circle geometry.
  3. Cross-view feature deduplication and GB/T ordinate datum baseline dimensioning with jogs.
"""

import unittest

from core.models import Circle2D, Segment2D
from dxf.ordinate_and_dedup import (
    CrossViewDeduplicator,
    DimensionCandidate,
    generate_ordinate_dimensions,
)
from engine.advanced_section import (
    SteppedSectionPlane,
    assign_assembly_hatch_patterns,
    compute_half_section_view,
    compute_stepped_section_geometry,
    should_skip_hatch_gbt4458_6,
)
from engine.thread_recognizer import (
    METRIC_THREAD_BY_NOMINAL,
    METRIC_THREAD_TABLE,
    build_gbt4459_1_thread_circles,
    recognize_metric_threads,
)


class TestAdvancedSectionAndHatchRules(unittest.TestCase):
    def test_stepped_section_plane_and_geometry(self) -> None:
        # Orthogonal stepped path jogging from Y=20 up to Y=70 at X=50
        cut_path = [(0.0, 20.0), (50.0, 20.0), (50.0, 70.0), (120.0, 70.0)]
        plane = SteppedSectionPlane(cut_path=cut_path, cut_label="A-A")
        self.assertTrue(plane.is_orthogonal())
        self.assertEqual(plane.jog_points, [(50.0, 20.0), (50.0, 70.0)])

        solids = [
            {
                "part_id": "housing",
                "bbox": (0.0, 0.0, 0.0, 120.0, 90.0, 40.0),
                "holes": [
                    {"center": (25.0, 20.0), "diameter": 12.0},
                    {"center": (90.0, 70.0), "diameter": 16.0},
                ],
            },
            {
                "part_id": "bolt_m10",
                "bbox": (20.0, 15.0, 0.0, 30.0, 25.0, 40.0),
                "part_meta": {"part_type": "bolt"},
            },
        ]

        res = compute_stepped_section_geometry(solids, plane, axis="Z")
        self.assertEqual(res.cut_label, "A-A")
        self.assertEqual(res.axis, "Z")
        self.assertGreater(len(res.projected_segments), 0)
        # 2 end dashes + 2 jog corners * 2 legs = 6 step-jog markers
        self.assertEqual(len(res.step_jog_markers), 6)
        self.assertEqual(res.jog_points, [(50.0, 20.0), (50.0, 70.0)])
        self.assertGreater(len(res.hatch_segments), 0)

        # Verify fastener (bolt) region was skipped for hatching while housing was hatched
        bolt_regions = [r for r in res.hatch_regions if r.part_id == "bolt_m10"]
        housing_regions = [r for r in res.hatch_regions if r.part_id == "housing"]
        self.assertTrue(len(bolt_regions) >= 1)
        self.assertTrue(all(r.skipped and len(r.hatch_segments) == 0 for r in bolt_regions))
        self.assertTrue(len(housing_regions) >= 1)
        self.assertTrue(any((not r.skipped) and len(r.hatch_segments) > 0 for r in housing_regions))

    def test_stepped_section_y_axis_tuple_boxes(self) -> None:
        boxes = [(0.0, 0.0, 0.0, 60.0, 30.0, 80.0)]
        cut_path = [(0.0, 20.0), (30.0, 20.0), (30.0, 60.0), (60.0, 60.0)]
        res = compute_stepped_section_geometry(boxes, cut_path, axis="Y")
        self.assertEqual(res.axis, "Y")
        self.assertGreater(len(res.projected_segments), 0)
        self.assertGreater(len(res.hatch_segments), 0)

    def test_half_section_view_right_and_left(self) -> None:
        vis = [
            Segment2D(0.0, 0.0, 100.0, 0.0, layer="VISIBLE"),
            Segment2D(0.0, 60.0, 100.0, 60.0, layer="VISIBLE"),
            Segment2D(0.0, 0.0, 0.0, 60.0, layer="VISIBLE"),
            Segment2D(100.0, 0.0, 100.0, 60.0, layer="VISIBLE"),
        ]
        hid = [
            Segment2D(30.0, 10.0, 70.0, 10.0, layer="HIDDEN"),
            Segment2D(30.0, 10.0, 30.0, 50.0, layer="HIDDEN"),
            Segment2D(70.0, 10.0, 70.0, 50.0, layer="HIDDEN"),
        ]
        hat = [
            Segment2D(10.0, 0.0, 40.0, 30.0, layer="SECTION_HATCH"),
            Segment2D(40.0, 0.0, 70.0, 30.0, layer="SECTION_HATCH"),
            Segment2D(60.0, 0.0, 90.0, 30.0, layer="SECTION_HATCH"),
        ]

        res_r = compute_half_section_view(vis, hid, hat, symmetry_axis_x=50.0, keep_section_side="right")
        # No redundant hidden lines remain
        self.assertEqual(res_r.hidden_lines, [])
        # All hatch lines strictly on x >= 50.0
        self.assertGreater(len(res_r.hatch_lines), 0)
        for seg in res_r.hatch_lines:
            self.assertGreaterEqual(min(seg.x1, seg.x2), 50.0 - 1e-6)
        # Exterior visible lines strictly on x <= 50.0
        for seg in res_r.exterior_visible_lines:
            self.assertLessEqual(max(seg.x1, seg.x2), 50.0 + 1e-6)
        # Sectioned visible lines strictly on x >= 50.0
        for seg in res_r.section_visible_lines:
            self.assertGreaterEqual(min(seg.x1, seg.x2), 50.0 - 1e-6)
        # Centerline lies along x = 50.0 on CENTER layer
        self.assertEqual(res_r.centerline.layer, "CENTER")
        self.assertAlmostEqual(res_r.centerline.x1, 50.0)
        self.assertAlmostEqual(res_r.centerline.x2, 50.0)

        # Left-side section check
        res_l = compute_half_section_view(vis, hid, hat, symmetry_axis_x=50.0, keep_section_side="left")
        self.assertEqual(res_l.hidden_lines, [])
        self.assertGreater(len(res_l.hatch_lines), 0)
        for seg in res_l.hatch_lines:
            self.assertLessEqual(max(seg.x1, seg.x2), 50.0 + 1e-6)

    def test_gbt4458_6_hatch_skipping_rules(self) -> None:
        # Fasteners -> True
        for ftype in ("bolt", "nut", "screw", "pin", "washer", "key", "螺栓", "螺母", "垫圈"):
            self.assertTrue(should_skip_hatch_gbt4458_6({"part_type": ftype}), f"Failed for {ftype}")
        self.assertTrue(should_skip_hatch_gbt4458_6({"is_fastener": True}))

        # Solid shaft longitudinal -> True; transverse -> False
        self.assertTrue(should_skip_hatch_gbt4458_6({"is_solid_shaft": True}))
        self.assertFalse(should_skip_hatch_gbt4458_6({"is_solid_shaft": True, "cut_transverse": True}))

        # Rib parallel -> True; rib perpendicular -> False
        self.assertTrue(should_skip_hatch_gbt4458_6({"is_rib": True, "cut_parallel_to_rib": True}))
        self.assertFalse(should_skip_hatch_gbt4458_6({"is_rib": True, "cut_parallel_to_rib": False}))

        # Normal structural part -> False
        self.assertFalse(should_skip_hatch_gbt4458_6({"part_type": "housing", "name": "gearbox_cover"}))
        self.assertFalse(should_skip_hatch_gbt4458_6(None))

    def test_assign_assembly_hatch_patterns(self) -> None:
        parts = ["p1", "p2", "p3", "p4", "p5", "p6"]
        patterns = assign_assembly_hatch_patterns(parts)
        self.assertEqual(len(patterns), 6)

        # Adjacent parts alternate 45° and 135°
        for i in range(len(parts) - 1):
            self.assertNotEqual(patterns[parts[i]].angle_deg, patterns[parts[i + 1]].angle_deg)
            self.assertIn(patterns[parts[i]].angle_deg, (45.0, 135.0))
            self.assertIn(patterns[parts[i]].spacing_mm, (2.5, 3.5, 4.5))

        # All 6 parts have distinct (angle, spacing) combinations
        combos = {(patterns[p].angle_deg, patterns[p].spacing_mm) for p in parts}
        self.assertEqual(len(combos), 6)


class TestThreadRecognizerAndGBT4459(unittest.TestCase):
    def test_metric_thread_table_m3_to_m36(self) -> None:
        self.assertEqual(METRIC_THREAD_TABLE[0].nominal, "M3")
        self.assertEqual(METRIC_THREAD_TABLE[-1].nominal, "M36")
        for nom in ("M3", "M4", "M5", "M6", "M8", "M10", "M12", "M16", "M20", "M24", "M30", "M36"):
            self.assertIn(nom, METRIC_THREAD_BY_NOMINAL)
            spec = METRIC_THREAD_BY_NOMINAL[nom]
            self.assertLess(spec.tap_drill_min, spec.tap_drill_max)
            self.assertLessEqual(spec.tap_drill_min, spec.nominal_tap_drill)
            self.assertLessEqual(spec.nominal_tap_drill, spec.tap_drill_max)
            self.assertLess(spec.tap_drill_max, spec.major_d)

    def test_recognize_metric_threads_grouping_and_filtering(self) -> None:
        holes = [
            # Four blind M10 tap-drill holes (8.5 mm, depth 20)
            {"diameter": 8.5, "depth_mm": 20.0, "is_through": False, "center": (10.0, 10.0)},
            {"diameter": 8.5, "depth_mm": 20.0, "is_through": False, "center": (90.0, 10.0)},
            {"diameter": 8.5, "depth_mm": 20.0, "is_through": False, "center": (10.0, 90.0)},
            {"diameter": 8.5, "depth_mm": 20.0, "is_through": False, "center": (90.0, 90.0)},
            # One through M12 tap-drill hole (10.2 mm) with no chamfer
            {"diameter": 10.2, "is_through": True, "has_chamfer": False, "center": (50.0, 50.0)},
            # One through M6 tap-drill hole (5.0 mm) with chamfer
            {"diameter": 5.0, "is_through": True, "has_chamfer": True, "center": (50.0, 25.0)},
            # Non-thread clearance hole (11.0 mm falls outside all tap-drill bands)
            {"diameter": 11.0, "is_through": True, "center": (25.0, 50.0)},
        ]

        all_threads = recognize_metric_threads(holes, require_chamfer_or_blind=False)
        self.assertEqual(len(all_threads), 3)
        by_nom = {t.nominal: t for t in all_threads}
        self.assertEqual(by_nom["M10"].count, 4)
        self.assertEqual(by_nom["M10"].callout_text, "4×M10-6H 深 20")
        self.assertFalse(by_nom["M10"].is_through)
        self.assertEqual(by_nom["M12"].count, 1)
        self.assertEqual(by_nom["M12"].callout_text, "M12-6H 通孔")
        self.assertTrue(by_nom["M12"].is_through)
        self.assertEqual(by_nom["M6"].callout_text, "M6-6H 通孔")

        # With require_chamfer_or_blind=True, unchamfered through-hole M12 is excluded
        strict_threads = recognize_metric_threads(holes, require_chamfer_or_blind=True)
        strict_noms = {t.nominal for t in strict_threads}
        self.assertEqual(strict_noms, {"M10", "M6"})

        # Circle2D object support (M36 tap drill = 32.0 mm -> radius = 16.0 mm)
        c36 = recognize_metric_threads([Circle2D(0.0, 0.0, 16.0)])
        self.assertEqual(len(c36), 1)
        self.assertEqual(c36[0].nominal, "M36")

    def test_build_gbt4459_1_thread_circles(self) -> None:
        # Internal M10 thread: full thick inner circle (minor_d=8.376), 3/4 thin outer arc (major_d=10.0)
        internal = build_gbt4459_1_thread_circles(20.0, 30.0, major_d=10.0, minor_d=8.376, is_internal=True)
        self.assertEqual(internal.full_circle.layer, "VISIBLE")
        self.assertTrue(internal.full_circle.is_hole)
        self.assertAlmostEqual(internal.full_circle.radius, 8.376 / 2.0)
        self.assertEqual(internal.thread_arc.layer, "THIN")
        self.assertAlmostEqual(internal.thread_arc.radius, 5.0)
        self.assertAlmostEqual(internal.thread_arc.end_angle_deg - internal.thread_arc.start_angle_deg, 270.0)
        self.assertAlmostEqual(internal.thread_arc.start_angle_deg, 90.0)
        self.assertAlmostEqual(internal.thread_arc.end_angle_deg, 360.0)

        # External M10 thread: full thick outer circle (major_d=10.0), 3/4 thin inner arc (minor_d=8.376)
        external = build_gbt4459_1_thread_circles(20.0, 30.0, major_d=10.0, minor_d=8.376, is_internal=False)
        self.assertEqual(external.full_circle.layer, "VISIBLE")
        self.assertFalse(external.full_circle.is_hole)
        self.assertAlmostEqual(external.full_circle.radius, 5.0)
        self.assertEqual(external.thread_arc.layer, "THIN")
        self.assertAlmostEqual(external.thread_arc.radius, 8.376 / 2.0)
        self.assertAlmostEqual(external.thread_arc.end_angle_deg - external.thread_arc.start_angle_deg, 270.0)


class TestCrossViewDedupAndOrdinateDims(unittest.TestCase):
    def test_cross_view_deduplicator(self) -> None:
        dedup = CrossViewDeduplicator()
        candidates = [
            # Same hole Ø20 shown as hidden lines on FRONT, true circle on TOP, hidden on LEFT
            DimensionCandidate(
                view_name="FRONT",
                kind="DIAMETER",
                nominal_val=20.0,
                axis="Z",
                center_3d=(50.0, 40.0, 10.0),
                is_true_shape=False,
                is_hidden=True,
                dim_id="d_front_hole",
            ),
            DimensionCandidate(
                view_name="TOP",
                kind="DIAMETER",
                nominal_val=20.0,
                axis="Z",
                center_3d=(50.0, 40.0, 10.0),
                is_true_shape=True,
                is_hidden=False,
                dim_id="d_top_hole",
            ),
            DimensionCandidate(
                view_name="LEFT",
                kind="DIAMETER",
                nominal_val=20.02,
                axis="Z",
                center_3d=(50.2, 40.1, 10.0),
                is_true_shape=False,
                is_hidden=True,
                dim_id="d_left_hole",
            ),
            # Overall length 120 shown visibly on both FRONT and TOP -> FRONT wins
            DimensionCandidate(
                view_name="TOP",
                kind="LINEAR",
                nominal_val=120.0,
                axis="X",
                center_3d=(60.0, 0.0, 0.0),
                dim_id="d_top_len",
            ),
            DimensionCandidate(
                view_name="FRONT",
                kind="LINEAR",
                nominal_val=120.0,
                axis="X",
                center_3d=(60.0, 0.0, 0.0),
                dim_id="d_front_len",
            ),
            # Unique height 45 on LEFT -> must be kept
            DimensionCandidate(
                view_name="LEFT",
                kind="LINEAR",
                nominal_val=45.0,
                axis="Z",
                center_3d=(0.0, 40.0, 22.5),
                dim_id="d_left_height",
            ),
        ]

        res = dedup.deduplicate(candidates)
        kept_ids = {c.dim_id for c in res.kept}
        suppressed_ids = {c.dim_id for c in res.suppressed}

        self.assertEqual(kept_ids, {"d_top_hole", "d_front_len", "d_left_height"})
        self.assertEqual(suppressed_ids, {"d_front_hole", "d_left_hole", "d_top_len"})
        self.assertEqual(len(res.suppression_reasons), 3)

    def test_ordinate_dimensions_min_holes_threshold(self) -> None:
        res = generate_ordinate_dimensions(
            origin_xy=(0.0, 0.0),
            hole_centers=[(10.0, 10.0), (50.0, 10.0), (50.0, 50.0)],
            view_bbox=(0.0, 0.0, 100.0, 80.0),
            axis="BOTH",
            min_holes=4,
        )
        self.assertFalse(res.enabled)
        self.assertEqual(res.all_dimensions, [])

    def test_ordinate_dimensions_with_jog_avoidance(self) -> None:
        # Closely spaced X coordinates (10, 12, 14) must trigger leader jogs
        holes = [
            (10.0, 15.0),
            (12.0, 40.0),
            (14.0, 42.0),
            (80.0, 65.0),
        ]
        min_gap = 6.0
        res = generate_ordinate_dimensions(
            origin_xy=(0.0, 0.0),
            hole_centers=holes,
            view_bbox=(0.0, 0.0, 100.0, 80.0),
            axis="BOTH",
            min_holes=4,
            min_text_gap_mm=min_gap,
        )
        self.assertTrue(res.enabled)

        # Datum "0" must exist on both X and Y axes
        self.assertEqual(res.x_dimensions[0].text, "0")
        self.assertTrue(res.x_dimensions[0].is_datum)
        self.assertEqual(res.y_dimensions[0].text, "0")
        self.assertTrue(res.y_dimensions[0].is_datum)

        # Verify expected coordinate texts
        self.assertEqual([d.text for d in res.x_dimensions], ["0", "10", "12", "14", "80"])
        self.assertEqual([d.text for d in res.y_dimensions], ["0", "15", "40", "42", "65"])

        # Verify non-overlapping label spacing >= min_gap on both X and Y
        x_text_coords = [d.text_pos[0] for d in res.x_dimensions]
        for i in range(len(x_text_coords) - 1):
            self.assertGreaterEqual(x_text_coords[i + 1] - x_text_coords[i], min_gap - 1e-6)

        y_text_coords = [d.text_pos[1] for d in res.y_dimensions]
        for i in range(len(y_text_coords) - 1):
            self.assertGreaterEqual(y_text_coords[i + 1] - y_text_coords[i], min_gap - 1e-6)

        # Verify jogged leaders have 4 polyline vertices while straight leaders have 2
        jogged_x = [d for d in res.x_dimensions if d.has_jog]
        self.assertGreater(len(jogged_x), 0)
        for d in res.all_dimensions:
            if d.has_jog:
                self.assertEqual(len(d.leader_points), 4)
            else:
                self.assertEqual(len(d.leader_points), 2)


if __name__ == "__main__":
    unittest.main()

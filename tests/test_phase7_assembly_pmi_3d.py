"""
Phase 7 Unit Tests:
  1. `dxf.assembly_enhancements` (axial exploded view, magnetic-line balloon
     aligner with zero-crossing proof, GB/T BOM grouping & CSV/XLSX round-trip).
  2. `engine.pmi_reader` (STEP AP242 ISO-10303-21 PMI extraction, OCCT fallback,
     and 2D orthographic view mapping).
  3. `gui.viewer_3d_tools` (3D point distance, 3-point hole diameter, plane
     angle, and Liang-Barsky 3D clipping box).
"""

import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dxf import assembly_enhancements as ae
from dxf.assembly_enhancements import (
    align_balloons_magnetic_line,
    compute_axial_exploded_offsets,
    count_leader_crossings,
    export_bom_csv,
    export_bom_xlsx,
    group_standard_parts_bom,
    import_bom_csv,
    import_bom_xlsx,
    segments_intersect,
)
from engine.pmi_reader import (
    PmiAnnotation,
    extract_step_pmi,
    map_pmi_to_2d_view,
)
from gui.viewer_3d_tools import ClippingBoxState, Measure3DEngine


def _aabb_overlaps_3d(a, b, tol=1e-6):
    ox = min(a[3], b[3]) - max(a[0], b[0])
    oy = min(a[4], b[4]) - max(a[1], b[1])
    oz = min(a[5], b[5]) - max(a[2], b[2])
    return (ox > tol) and (oy > tol) and (oz > tol)


class TestAxialExplodedView(unittest.TestCase):
    def test_overlapping_assembly_separates_with_zero_interpenetration(self):
        # Concentric shaft + housing + two end covers + 4 bolts overlapping in assembled state
        parts = {
            "shaft": (-100.0, -15.0, -15.0, 100.0, 15.0, 15.0),
            "housing": (-60.0, -50.0, -50.0, 60.0, 50.0, 50.0),
            "cover_left": (-75.0, -45.0, -45.0, -55.0, 45.0, 45.0),
            "cover_right": (55.0, -45.0, -45.0, 75.0, 45.0, 45.0),
            "bolt_1": (-80.0, 30.0, 30.0, -55.0, 40.0, 40.0),
            "bolt_2": (-80.0, -40.0, -40.0, -55.0, -30.0, -30.0),
            "bolt_3": (55.0, 30.0, -40.0, 80.0, 40.0, -30.0),
            "bolt_4": (55.0, -40.0, 30.0, 80.0, -30.0, 40.0),
        }

        offsets = compute_axial_exploded_offsets(parts, explode_factor=0.45, primary_axis="AUTO")
        self.assertEqual(set(offsets.keys()), set(parts.keys()))

        # Determinism check
        offsets_2 = compute_axial_exploded_offsets(parts, explode_factor=0.45, primary_axis="AUTO")
        self.assertEqual(offsets, offsets_2)

        # Verify strict zero 3D AABB interpenetration across all pairs
        shifted = {}
        for k, bb in parts.items():
            dx, dy, dz = offsets[k]
            shifted[k] = (bb[0] + dx, bb[1] + dy, bb[2] + dz, bb[3] + dx, bb[4] + dy, bb[5] + dz)

        keys = list(shifted.keys())
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                self.assertFalse(
                    _aabb_overlaps_3d(shifted[keys[i]], shifted[keys[j]]),
                    f"Parts {keys[i]} and {keys[j]} still overlap: {shifted[keys[i]]} vs {shifted[keys[j]]}",
                )

        # Left cover should move further negative in X than right cover moves positive
        self.assertLess(offsets["cover_left"][0], offsets["cover_right"][0])

    def test_list_input_and_zero_factor_and_explicit_axes(self):
        bboxes = [
            (0.0, 0.0, 0.0, 20.0, 20.0, 20.0),
            (0.0, 0.0, 10.0, 20.0, 20.0, 40.0),
            (0.0, 0.0, 30.0, 20.0, 20.0, 60.0),
        ]
        zero_offsets = compute_axial_exploded_offsets(bboxes, explode_factor=0.0, primary_axis="Z")
        self.assertEqual(zero_offsets, [(0.0, 0.0, 0.0)] * 3)

        z_offsets = compute_axial_exploded_offsets(bboxes, explode_factor=0.5, primary_axis="Z")
        self.assertEqual(len(z_offsets), 3)
        shifted = [
            (b[0] + o[0], b[1] + o[1], b[2] + o[2], b[3] + o[0], b[4] + o[1], b[5] + o[2])
            for b, o in zip(bboxes, z_offsets)
        ]
        for i in range(3):
            for j in range(i + 1, 3):
                self.assertFalse(_aabb_overlaps_3d(shifted[i], shifted[j]))


class TestMagneticLineBalloonAligner(unittest.TestCase):
    def test_rectangular_layout_zero_leader_crossings_and_min_gap(self):
        view_bbox = (0.0, 0.0, 200.0, 120.0)
        # Deliberately dense, scrambled, and multi-depth anchors that would cross naively
        anchors = [
            {"item_no": 1, "x": 180.0, "y": 110.0},
            {"item_no": 2, "x": 30.0, "y": 105.0},
            {"item_no": 3, "x": 35.0, "y": 95.0},
            {"item_no": 4, "x": 40.0, "y": 80.0},
            {"item_no": 5, "x": 100.0, "y": 115.0},
            {"item_no": 6, "x": 105.0, "y": 65.0},
            {"item_no": 7, "x": 20.0, "y": 15.0},
            {"item_no": 8, "x": 170.0, "y": 10.0},
            {"item_no": 9, "x": 95.0, "y": 25.0},
            {"item_no": 10, "x": 10.0, "y": 60.0},
            {"item_no": 11, "x": 15.0, "y": 55.0},
            {"item_no": 12, "x": 190.0, "y": 62.0},
            {"item_no": 13, "x": 185.0, "y": 58.0},
        ]
        min_gap = 10.0
        placed = align_balloons_magnetic_line(
            anchors, view_bbox, layout="RECTANGULAR", min_gap_mm=min_gap
        )
        self.assertEqual(len(placed), len(anchors))

        # Mathematical proof: 0 crossing leader segments across ALL pairs
        self.assertEqual(count_leader_crossings(placed), 0)
        for i in range(len(placed)):
            for j in range(i + 1, len(placed)):
                self.assertFalse(
                    segments_intersect(
                        placed[i]["leader_start"],
                        placed[i]["leader_end"],
                        placed[j]["leader_start"],
                        placed[j]["leader_end"],
                    ),
                    f"Leaders {placed[i]['item_no']} and {placed[j]['item_no']} crossed!",
                )

        # Verify magnetic-line alignment and min_gap_mm along each edge
        by_edge = {"TOP": [], "BOTTOM": [], "LEFT": [], "RIGHT": []}
        for p in placed:
            by_edge[p["edge"]].append(p)

        for edge, items in by_edge.items():
            if not items:
                continue
            if edge in ("TOP", "BOTTOM"):
                ys = {round(it["balloon_y"], 4) for it in items}
                self.assertEqual(len(ys), 1, f"{edge} balloons not aligned on a single magnetic line")
                xs = sorted(it["balloon_x"] for it in items)
                for a, b in zip(xs, xs[1:]):
                    self.assertGreaterEqual(b - a, min_gap - 1e-4)
            else:
                xs = {round(it["balloon_x"], 4) for it in items}
                self.assertEqual(len(xs), 1, f"{edge} balloons not aligned on a single magnetic line")
                ys = sorted(it["balloon_y"] for it in items)
                for a, b in zip(ys, ys[1:]):
                    self.assertGreaterEqual(b - a, min_gap - 1e-4)

    def test_single_edge_top_layout_zero_crossings(self):
        view_bbox = (0.0, 0.0, 100.0, 100.0)
        anchors = [
            (1, 50.0, 10.0),
            (2, 52.0, 90.0),
            (3, 54.0, 20.0),
            (4, 56.0, 85.0),
            (5, 58.0, 50.0),
        ]
        placed = align_balloons_magnetic_line(anchors, view_bbox, layout="TOP", min_gap_mm=12.0)
        self.assertTrue(all(p["edge"] == "TOP" for p in placed))
        self.assertEqual(count_leader_crossings(placed), 0)


class TestBomGroupingAndIO(unittest.TestCase):
    def test_group_standard_parts_and_csv_xlsx_roundtrip(self):
        raw_bom = [
            {"part_no": "GB/T 5783", "name": "六角头螺栓", "spec": "M10x30", "standard": "GB/T 5783-2016", "qty": 4, "material": "8.8级", "unit_mass": 0.025},
            {"part_no": "GB/T 5783", "name": "六角头螺栓", "spec": "M10x30", "standard": "GB/T 5783-2016", "qty": 2, "material": "8.8级", "unit_mass": 0.025},
            {"part_no": "GB/T 6170", "name": "六角螺母", "spec": "M10", "standard": "GB/T 6170-2015", "qty": 6, "material": "8级", "unit_mass": 0.011},
            {"part_no": "GB/T 97.1", "name": "平垫圈", "spec": "10", "standard": "GB/T 97.1-2002", "qty": 6, "material": "Q235", "unit_mass": 0.004},
            {"part_no": "GB/T 276", "name": "深沟球轴承", "spec": "6205", "standard": "GB/T 276-2013", "qty": 2, "material": "GCr15", "unit_mass": 0.13},
            {"part_no": "GB/T 119.1", "name": "圆柱销", "spec": "6x24", "standard": "GB/T 119.1-2000", "qty": 2, "material": "45钢", "unit_mass": 0.006},
            {"part_no": "ASM-001", "name": "减速器箱体", "spec": "", "standard": "", "qty": 1, "material": "HT200", "unit_mass": 12.5},
        ]

        grouped = group_standard_parts_bom(raw_bom)
        # 2 identical bolt rows merged into 1 -> total 6 unique items
        self.assertEqual(len(grouped), 6)
        self.assertEqual([r["item_no"] for r in grouped], [1, 2, 3, 4, 5, 6])

        # Custom part comes first, then BOLT, NUT, WASHER, BEARING, PIN
        self.assertEqual(
            [r["category"] for r in grouped],
            ["CUSTOM", "BOLT", "NUT", "WASHER", "BEARING", "PIN"],
        )
        bolt_row = next(r for r in grouped if r["category"] == "BOLT")
        self.assertEqual(bolt_row["qty"], 6)
        self.assertAlmostEqual(bolt_row["total_mass"], 0.15, places=6)

        with tempfile.TemporaryDirectory() as tmpdir:
            csv_path = Path(tmpdir) / "bom.csv"
            export_bom_csv(grouped, csv_path)
            csv_loaded = import_bom_csv(csv_path)
            self.assertEqual(len(csv_loaded), len(grouped))
            self.assertEqual(csv_loaded[0]["name"], "减速器箱体")
            self.assertEqual(csv_loaded[1]["qty"], 6)
            self.assertAlmostEqual(csv_loaded[1]["total_mass"], 0.15, places=6)

            xlsx_path = Path(tmpdir) / "bom.xlsx"
            export_bom_xlsx(grouped, xlsx_path)
            xlsx_loaded = import_bom_xlsx(xlsx_path)
            self.assertEqual(len(xlsx_loaded), len(grouped))
            self.assertEqual(xlsx_loaded[0]["name"], "减速器箱体")
            self.assertEqual(xlsx_loaded[1]["qty"], 6)
            self.assertAlmostEqual(xlsx_loaded[4]["unit_mass"], 0.13, places=6)

            # Test clean fallback when openpyxl is unavailable
            fallback_path = Path(tmpdir) / "bom_fallback.xlsx"
            with mock.patch.object(ae, "_HAS_OPENPYXL", False):
                export_bom_xlsx(grouped, fallback_path)
                fb_loaded = import_bom_xlsx(fallback_path)
            self.assertEqual(len(fb_loaded), len(grouped))
            self.assertEqual(fb_loaded[1]["qty"], 6)


class TestStepPmiReader(unittest.TestCase):
    SYNTHETIC_AP242_STEP = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('Synthetic AP242 PMI test'),'2;1');
FILE_NAME('pmi_test.stp','2026-12-01T10:00:00',('Engineer'),('Org'),'','','');
FILE_SCHEMA(('AP242_MANAGED_MODEL_BASED_3D_ENGINEERING_MIM_LF'));
ENDSEC;
DATA;
#10 = CARTESIAN_POINT('pos_front', (25.0, 10.0, 40.0));
#11 = CARTESIAN_POINT('pos_top', (50.0, 60.0, 5.0));
#12 = CARTESIAN_POINT('pos_left', (0.0, 30.0, 75.0));
#20 = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.05), #99);
#21 = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.02), #99);
#22 = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.10), #99);
#23 = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.03), #99);
#24 = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(-0.05), #99);
#25 = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.05), #99);
#30 = DATUM_FEATURE('DATUM A', 'Primary datum plane FRONT', #10, .T.);
#31 = DATUM_FEATURE('B', 'Secondary datum TOP', #11, .T.);
#32 = DATUM('A', 'Datum A', #30, .T., 'A');
#33 = DATUM('B', 'Datum B', #31, .T., 'B');
#34 = DATUM_REFERENCE(1, #32);
#35 = DATUM_REFERENCE(2, #33);
/* Multi-line flatness tolerance */
#40 = FLATNESS_TOLERANCE(
    'Flatness TOP',
    'Top face flatness',
    #20,
    #11
);
#41 = PERPENDICULARITY_TOLERANCE(
    'Perp FRONT',
    'Side wall perpendicularity',
    #21,
    #10,
    (#34)
);
#42 = POSITION_TOLERANCE(
    'Hole Position TOP',
    'Bore true position',
    #22,
    #11,
    (#34, #35)
);
#43 = CONCENTRICITY_TOLERANCE(
    'Shaft Concentricity LEFT',
    'Coaxiality',
    #23,
    #12,
    (#34)
);
#44 = GEOMETRIC_TOLERANCE('General GDT', 'Generic tolerance', #21, #10);
#50 = DIMENSIONAL_SIZE(#10, 'Ø20.0 FRONT');
#51 = TOLERANCE_VALUE(#24, #25);
#52 = PLUS_MINUS_TOLERANCE(#51, #50);
#53 = DIMENSIONAL_SIZE(#12, 'L=80 LEFT');
#60 = DESCRIPTIVE_REPRESENTATION_ITEM('roughness', 'Ra 1.6');
#61 = SURFACE_TEXTURE_REPRESENTATION('Top Surface Roughness TOP', (#60), #11);
ENDSEC;
END-ISO-10303-21;
"""

    def test_extract_step_pmi_and_2d_view_mapping(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            stp = Path(tmpdir) / "synthetic_ap242.stp"
            stp.write_text(self.SYNTHETIC_AP242_STEP, encoding="utf-8")

            pmis = extract_step_pmi(stp, use_occt=True)
            self.assertGreaterEqual(len(pmis), 9)

            by_type = {}
            for p in pmis:
                by_type.setdefault(p.pmi_type, []).append(p)

            self.assertIn("GD&T", by_type)
            self.assertIn("SIZE_TOL", by_type)
            self.assertIn("DATUM", by_type)
            self.assertIn("ROUGHNESS", by_type)

            gdt_symbols = {p.symbol for p in by_type["GD&T"]}
            self.assertTrue(
                {"FLATNESS", "PERPENDICULARITY", "POSITION", "CONCENTRICITY", "GDT"}.issubset(gdt_symbols)
            )

            pos_tol = next(p for p in by_type["GD&T"] if p.symbol == "POSITION")
            self.assertEqual(pos_tol.value_text, "0.10")
            self.assertEqual(pos_tol.datum_refs, ["A", "B"])
            self.assertEqual(pos_tol.position_3d, (50.0, 60.0, 5.0))
            self.assertEqual(pos_tol.target_view_hint, "TOP")

            pm_tol = next(p for p in by_type["SIZE_TOL"] if p.symbol == "±")
            self.assertIn("±0.05", pm_tol.value_text)
            self.assertIn("Ø20.0", pm_tol.value_text)

            rough = by_type["ROUGHNESS"][0]
            self.assertEqual(rough.value_text, "Ra 1.6")

            # Verify 2D orthographic view projections
            front_items = map_pmi_to_2d_view(pmis, "FRONT")
            top_items = map_pmi_to_2d_view(pmis, "TOP")
            left_items = map_pmi_to_2d_view(pmis, "LEFT")

            self.assertTrue(any(it["symbol"] == "PERPENDICULARITY" and it["pos_2d"] == (25.0, 40.0) for it in front_items))
            self.assertTrue(any(it["symbol"] == "POSITION" and it["pos_2d"] == (50.0, 60.0) for it in top_items))
            self.assertTrue(any(it["symbol"] == "CONCENTRICITY" and it["pos_2d"] == (30.0, 75.0) for it in left_items))

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            extract_step_pmi("/nonexistent/path/model.stp")


class TestViewer3DTools(unittest.TestCase):
    def test_measure_point_distance(self):
        engine = Measure3DEngine()
        res = engine.measure_point_distance((1.0, 2.0, 3.0), (4.0, 6.0, 15.0))
        self.assertAlmostEqual(res["dx"], 3.0, places=6)
        self.assertAlmostEqual(res["dy"], 4.0, places=6)
        self.assertAlmostEqual(res["dz"], 12.0, places=6)
        self.assertAlmostEqual(res["distance_mm"], 13.0, places=6)

    def test_measure_hole_diameter_tilted_3d_circle(self):
        # Construct 3 points on a tilted 3D circle of radius R = 12.5 (D = 25.0)
        # centered at C = (10, -20, 30) in plane with orthonormal basis u, v
        center = (10.0, -20.0, 30.0)
        r = 12.5
        u = (1.0 / math.sqrt(2.0), 1.0 / math.sqrt(2.0), 0.0)
        v = (-1.0 / math.sqrt(6.0), 1.0 / math.sqrt(6.0), 2.0 / math.sqrt(6.0))

        def pt(theta):
            return (
                center[0] + r * (math.cos(theta) * u[0] + math.sin(theta) * v[0]),
                center[1] + r * (math.cos(theta) * u[1] + math.sin(theta) * v[1]),
                center[2] + r * (math.cos(theta) * u[2] + math.sin(theta) * v[2]),
            )

        res = Measure3DEngine.measure_hole_diameter(pt(0.2), pt(2.1), pt(4.5))
        self.assertAlmostEqual(res["radius_mm"], 12.5, places=6)
        self.assertAlmostEqual(res["diameter_mm"], 25.0, places=6)
        for c_got, c_exp in zip(res["center_3d"], center):
            self.assertAlmostEqual(c_got, c_exp, places=6)

        with self.assertRaises(ValueError):
            Measure3DEngine.measure_hole_diameter((0, 0, 0), (1, 1, 1), (2, 2, 2))

    def test_measure_plane_angle(self):
        r90 = Measure3DEngine.measure_plane_angle((1, 0, 0), (0, 1, 0))
        self.assertAlmostEqual(r90["angle_deg"], 90.0, places=6)
        self.assertAlmostEqual(r90["supplementary_deg"], 90.0, places=6)

        r60 = Measure3DEngine.measure_plane_angle((1, 0, 0), (0.5, math.sqrt(3) / 2, 0))
        self.assertAlmostEqual(r60["angle_deg"], 60.0, places=6)
        self.assertAlmostEqual(r60["supplementary_deg"], 120.0, places=6)

        with self.assertRaises(ValueError):
            Measure3DEngine.measure_plane_angle((0, 0, 0), (0, 0, 1))

    def test_clipping_box_state(self):
        box = ClippingBoxState(bounds=(0.0, 0.0, 0.0, 100.0, 100.0, 100.0))
        segments = [
            ((10.0, 50.0, 50.0), (90.0, 50.0, 50.0)),   # crosses X clip planes
            ((30.0, 50.0, 50.0), (60.0, 50.0, 50.0)),   # fully inside [20, 80]
            ((85.0, 50.0, 50.0), (95.0, 50.0, 50.0)),   # fully outside [20, 80]
        ]

        # Disabled -> all segments returned unmodified
        self.assertEqual(len(box.filter_segments_3d(segments)), 3)

        # Enable and clip X to [20, 80]
        box.enabled = True
        box.set_ratio("X", 0.2, 0.8)
        self.assertAlmostEqual(box.x_min, 20.0, places=6)
        self.assertAlmostEqual(box.x_max, 80.0, places=6)

        clipped = box.filter_segments_3d(segments)
        self.assertEqual(len(clipped), 2)
        self.assertAlmostEqual(clipped[0][0][0], 20.0, places=6)
        self.assertAlmostEqual(clipped[0][1][0], 80.0, places=6)
        self.assertEqual(clipped[1], ((30.0, 50.0, 50.0), (60.0, 50.0, 50.0)))

        # Reset restores bounds and disables clipping
        box.reset()
        self.assertFalse(box.enabled)
        self.assertAlmostEqual(box.x_min, 0.0, places=6)
        self.assertAlmostEqual(box.x_max, 100.0, places=6)
        self.assertEqual(len(box.filter_segments_3d(segments)), 3)


if __name__ == "__main__":
    unittest.main()

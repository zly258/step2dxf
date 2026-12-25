import math
import unittest

from core.models import Arc2D
from engine.hlr_projector import (
    _arc_world_ccw_angles_deg,
    _merge_angle_intervals_deg,
    _merge_coaxial_arcs_into_circles,
)


class TestArcOrientationRegression(unittest.TestCase):
    def test_four_corner_fillets_ccw_and_cw(self):
        cx, cy, r = 10.0, 20.0, 14.0
        cases = [
            # (start_deg, mid_deg, end_deg, expected_start, expected_end)
            (0.0, 45.0, 90.0, 0.0, 90.0),      # TR CCW
            (90.0, 45.0, 0.0, 0.0, 90.0),      # TR CW
            (90.0, 135.0, 180.0, 90.0, 180.0), # TL CCW
            (180.0, 135.0, 90.0, 90.0, 180.0), # TL CW
            (180.0, 225.0, 270.0, 180.0, 270.0), # BL CCW
            (270.0, 225.0, 180.0, 180.0, 270.0), # BL CW
            (270.0, 315.0, 360.0, 270.0, 0.0), # BR CCW
            (360.0, 315.0, 270.0, 270.0, 0.0), # BR CW
        ]
        for s_deg, m_deg, e_deg, exp_s, exp_e in cases:
            p0 = (cx + r * math.cos(math.radians(s_deg)), cy + r * math.sin(math.radians(s_deg)))
            pm = (cx + r * math.cos(math.radians(m_deg)), cy + r * math.sin(math.radians(m_deg)))
            p1 = (cx + r * math.cos(math.radians(e_deg)), cy + r * math.sin(math.radians(e_deg)))
            a0, a1 = _arc_world_ccw_angles_deg(cx, cy, p0, pm, p1)
            self.assertAlmostEqual(a0, exp_s, places=3)
            self.assertAlmostEqual(a1, exp_e, places=3)

    def test_stacked_identical_corner_arcs_do_not_merge_to_circle(self):
        # Four identical stacked 90-deg corner arcs must stay a single 90-deg arc, NOT a 360-deg circle
        arcs = [Arc2D(14.0, 106.0, 14.0, 90.0, 180.0, "VISIBLE") for _ in range(4)]
        circles, rem_arcs = _merge_coaxial_arcs_into_circles([], arcs)
        self.assertEqual(len(circles), 0)
        self.assertEqual(len(rem_arcs), 1)
        self.assertAlmostEqual(rem_arcs[0].start_angle_deg, 90.0, places=3)
        self.assertAlmostEqual(rem_arcs[0].end_angle_deg, 180.0, places=3)

    def test_complementary_arcs_merge_to_circle_and_wraparound(self):
        arcs = [
            Arc2D(50.0, 50.0, 10.0, 0.0, 90.0, "VISIBLE"),
            Arc2D(50.0, 50.0, 10.0, 90.0, 180.0, "VISIBLE"),
            Arc2D(50.0, 50.0, 10.0, 180.0, 270.0, "VISIBLE"),
            Arc2D(50.0, 50.0, 10.0, 270.0, 360.0, "VISIBLE"),
        ]
        circles, rem_arcs = _merge_coaxial_arcs_into_circles([], arcs)
        self.assertEqual(len(circles), 1)
        self.assertEqual(len(rem_arcs), 0)

        # Wraparound union: (340->10) U (5->40) -> single (340->400)
        merged = _merge_angle_intervals_deg([(340.0, 10.0), (5.0, 40.0)])
        self.assertEqual(len(merged), 1)
        self.assertAlmostEqual(merged[0][0], 340.0, places=3)
        self.assertAlmostEqual(merged[0][1], 400.0, places=3)


if __name__ == "__main__":
    unittest.main()

"""
3D Engineering Measurement & Interactive Clipping Box Logic (`gui/viewer_3d_tools.py`).

Pure-Python / headless-safe geometry tools for the 3D CAD viewer:
  1. `Measure3DEngine`:
     - `measure_point_distance(p1, p2)` -> exact Euclidean distance and axis deltas.
     - `measure_hole_diameter(p1, p2, p3)` -> exact 3-point 3D circumcircle diameter,
       radius, center, and plane normal.
     - `measure_plane_angle(n1, n2)` -> exact dihedral angle and supplementary angle.
  2. `ClippingBoxState`:
     - Interactive 6-plane AABB clipping state with normalized `[0, 1]` ratio sliders,
       exact Liang-Barsky 3D segment clipping (`filter_segments_3d`), and `reset()`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

Point3D = Tuple[float, float, float]
Bounds3D = Tuple[float, float, float, float, float, float]


def _vec_sub(a: Sequence[float], b: Sequence[float]) -> Point3D:
    return (float(a[0]) - float(b[0]), float(a[1]) - float(b[1]), float(a[2]) - float(b[2]))


def _vec_dot(a: Point3D, b: Point3D) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _vec_cross(a: Point3D, b: Point3D) -> Point3D:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _vec_norm(a: Point3D) -> float:
    return math.sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2])


class Measure3DEngine:
    """Stateless 3D engineering measurement engine for point, hole, and plane queries."""

    @staticmethod
    def measure_point_distance(p1: Sequence[float], p2: Sequence[float]) -> Dict[str, float]:
        """
        Compute exact 3D Euclidean distance and signed axis deltas from `p1` to `p2`.

        Returns:
            `{"distance_mm": float, "dx": float, "dy": float, "dz": float}`
        """
        dx = float(p2[0]) - float(p1[0])
        dy = float(p2[1]) - float(p1[1])
        dz = float(p2[2]) - float(p1[2])
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        return {
            "distance_mm": dist,
            "dx": dx,
            "dy": dy,
            "dz": dz,
        }

    @staticmethod
    def measure_hole_diameter(
        p1: Sequence[float],
        p2: Sequence[float],
        p3: Sequence[float],
    ) -> Dict[str, Any]:
        """
        Compute the exact 3D circumcircle passing through 3 non-collinear points
        `p1`, `p2`, `p3`.

        Returns:
            `{"diameter_mm": float, "radius_mm": float, "diameter": float,
              "radius": float, "center_3d": (cx, cy, cz), "normal": (nx, ny, nz)}`
        """
        a = _vec_sub(p2, p1)
        b = _vec_sub(p3, p1)
        cross = _vec_cross(a, b)
        cross_sq = _vec_dot(cross, cross)
        if cross_sq <= 1e-18:
            raise ValueError("The three points are collinear or coincident; cannot fit a circle.")

        a_sq = _vec_dot(a, a)
        b_sq = _vec_dot(b, b)
        b_x_cross = _vec_cross(b, cross)
        cross_x_a = _vec_cross(cross, a)

        denom = 2.0 * cross_sq
        ux = (a_sq * b_x_cross[0] + b_sq * cross_x_a[0]) / denom
        uy = (a_sq * b_x_cross[1] + b_sq * cross_x_a[1]) / denom
        uz = (a_sq * b_x_cross[2] + b_sq * cross_x_a[2]) / denom

        center = (float(p1[0]) + ux, float(p1[1]) + uy, float(p1[2]) + uz)
        radius = math.sqrt(ux * ux + uy * uy + uz * uz)
        diameter = 2.0 * radius
        cross_len = math.sqrt(cross_sq)
        normal = (cross[0] / cross_len, cross[1] / cross_len, cross[2] / cross_len)

        return {
            "diameter_mm": diameter,
            "radius_mm": radius,
            "diameter": diameter,
            "radius": radius,
            "center_3d": center,
            "normal": normal,
        }

    @staticmethod
    def measure_plane_angle(n1: Sequence[float], n2: Sequence[float]) -> Dict[str, float]:
        """
        Compute the exact angle (in degrees) between two 3D plane normal vectors
        and its supplementary angle.

        Returns:
            `{"angle_deg": float, "supplementary_deg": float}`
        """
        v1 = (float(n1[0]), float(n1[1]), float(n1[2]))
        v2 = (float(n2[0]), float(n2[1]), float(n2[2]))
        len1 = _vec_norm(v1)
        len2 = _vec_norm(v2)
        if len1 <= 1e-12 or len2 <= 1e-12:
            raise ValueError("Plane normal vectors must be non-zero.")

        cos_theta = _vec_dot(v1, v2) / (len1 * len2)
        cos_theta = max(-1.0, min(1.0, cos_theta))
        angle_deg = math.degrees(math.acos(cos_theta))
        return {
            "angle_deg": angle_deg,
            "supplementary_deg": 180.0 - angle_deg,
        }


@dataclass
class ClippingBoxState:
    """
    Axis-aligned 3D clipping box state with normalized ratio controls and
    exact Liang-Barsky 3D segment clipping.

    `bounds` follows `(xmin, ymin, zmin, xmax, ymax, zmax)` order.
    """

    enabled: bool = False
    x_min: Optional[float] = None
    x_max: Optional[float] = None
    y_min: Optional[float] = None
    y_max: Optional[float] = None
    z_min: Optional[float] = None
    z_max: Optional[float] = None
    bounds: Bounds3D = (-100.0, -100.0, -100.0, 100.0, 100.0, 100.0)

    def __post_init__(self) -> None:
        bx0, by0, bz0, bx1, by1, bz1 = (float(v) for v in self.bounds)
        self.bounds = (
            min(bx0, bx1), min(by0, by1), min(bz0, bz1),
            max(bx0, bx1), max(by0, by1), max(bz0, bz1),
        )
        if self.x_min is None:
            self.x_min = self.bounds[0]
        if self.y_min is None:
            self.y_min = self.bounds[1]
        if self.z_min is None:
            self.z_min = self.bounds[2]
        if self.x_max is None:
            self.x_max = self.bounds[3]
        if self.y_max is None:
            self.y_max = self.bounds[4]
        if self.z_max is None:
            self.z_max = self.bounds[5]

    def set_ratio(self, axis: str, low_ratio: float, high_ratio: float) -> None:
        """
        Update the clipping planes along `axis` (`"X"`, `"Y"`, or `"Z"`) using
        normalized ratios in `[0.0, 1.0]` relative to `self.bounds`.
        """
        lo = max(0.0, min(1.0, float(low_ratio)))
        hi = max(0.0, min(1.0, float(high_ratio)))
        if lo > hi:
            lo, hi = hi, lo

        ax = str(axis).strip().upper()
        if ax == "X":
            b0, b1 = self.bounds[0], self.bounds[3]
            self.x_min = b0 + lo * (b1 - b0)
            self.x_max = b0 + hi * (b1 - b0)
        elif ax == "Y":
            b0, b1 = self.bounds[1], self.bounds[4]
            self.y_min = b0 + lo * (b1 - b0)
            self.y_max = b0 + hi * (b1 - b0)
        elif ax == "Z":
            b0, b1 = self.bounds[2], self.bounds[5]
            self.z_min = b0 + lo * (b1 - b0)
            self.z_max = b0 + hi * (b1 - b0)
        else:
            raise ValueError(f"Unsupported axis '{axis}'; expected X, Y, or Z.")

    def _clip_segment_liang_barsky(
        self,
        p1: Sequence[float],
        p2: Sequence[float],
    ) -> Optional[Tuple[Point3D, Point3D]]:
        x1, y1, z1 = float(p1[0]), float(p1[1]), float(p1[2])
        x2, y2, z2 = float(p2[0]), float(p2[1]), float(p2[2])
        dx, dy, dz = x2 - x1, y2 - y1, z2 - z1

        xmin = float(self.x_min) if self.x_min is not None else self.bounds[0]
        xmax = float(self.x_max) if self.x_max is not None else self.bounds[3]
        ymin = float(self.y_min) if self.y_min is not None else self.bounds[1]
        ymax = float(self.y_max) if self.y_max is not None else self.bounds[4]
        zmin = float(self.z_min) if self.z_min is not None else self.bounds[2]
        zmax = float(self.z_max) if self.z_max is not None else self.bounds[5]

        t0 = 0.0
        t1 = 1.0
        checks = (
            (-dx, x1 - xmin),
            (dx, xmax - x1),
            (-dy, y1 - ymin),
            (dy, ymax - y1),
            (-dz, z1 - zmin),
            (dz, zmax - z1),
        )
        for p, q in checks:
            if abs(p) <= 1e-12:
                if q < -1e-12:
                    return None
            else:
                r = q / p
                if p < 0.0:
                    if r > t1 + 1e-12:
                        return None
                    if r > t0:
                        t0 = r
                else:
                    if r < t0 - 1e-12:
                        return None
                    if r < t1:
                        t1 = r

        if t0 > t1 + 1e-12:
            return None

        c1 = (x1 + t0 * dx, y1 + t0 * dy, z1 + t0 * dz)
        c2 = (x1 + t1 * dx, y1 + t1 * dy, z1 + t1 * dz)
        return (c1, c2)

    def filter_segments_3d(self, segments: Sequence[Any]) -> List[Any]:
        """
        Clip and filter 3D line segments against the active clipping box.

        When `self.enabled` is False, returns all segments unchanged.
        Supports tuple segments `((x1, y1, z1), (x2, y2, z2))` and dict
        segments `{"p1": ..., "p2": ...}`.
        """
        if not self.enabled:
            return list(segments)

        kept: List[Any] = []
        for seg in segments:
            if isinstance(seg, Mapping):
                p1 = seg["p1"]
                p2 = seg["p2"]
                clipped = self._clip_segment_liang_barsky(p1, p2)
                if clipped is not None:
                    new_seg = dict(seg)
                    new_seg["p1"] = clipped[0]
                    new_seg["p2"] = clipped[1]
                    kept.append(new_seg)
            else:
                p1, p2 = seg[0], seg[1]
                clipped = self._clip_segment_liang_barsky(p1, p2)
                if clipped is not None:
                    kept.append(clipped)
        return kept

    def reset(self) -> None:
        """Disable clipping and restore all 6 planes to `self.bounds`."""
        self.enabled = False
        self.x_min = self.bounds[0]
        self.y_min = self.bounds[1]
        self.z_min = self.bounds[2]
        self.x_max = self.bounds[3]
        self.y_max = self.bounds[4]
        self.z_max = self.bounds[5]

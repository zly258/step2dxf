"""
ISO / GB Metric Thread Recognition & GB/T 4459.1 Representation (`engine/thread_recognizer.py`).

Implements:
  1. Complete GB/T 196-2003 & GB/T 197-2018 metric coarse thread tap-drill table
     from M3 through M36 (`major_d`, `pitch`, `minor_d`, `tap_drill_min`,
     `tap_drill_max`, `nominal_tap_drill`).
  2. `recognize_metric_threads` classifying circular hole features into grouped
     `RecognizedThread` entries with standardized GB/T callouts (e.g.
     `"4×M10-6H 深 20"` or `"M12-6H 通孔"`).
  3. `build_gbt4459_1_thread_circles` generating exact GB/T 4459.1 end-view
     thread representation (full thick circle + 3/4 thin 270° arc with open
     top-right quadrant).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from core.models import Arc2D, Circle2D


@dataclass(frozen=True)
class MetricThreadSpec:
    """Standard GB/T 196 & GB/T 197 (6H) metric coarse thread tap-drill specification."""

    nominal: str
    major_d: float
    pitch: float
    minor_d: float
    tap_drill_min: float
    tap_drill_max: float
    nominal_tap_drill: float


# Full GB/T 196 & GB/T 197 (6H internal minor diameter D1 tolerance & shop tap-drill)
# coarse pitch series from M3 through M36.
METRIC_THREAD_TABLE: Tuple[MetricThreadSpec, ...] = (
    MetricThreadSpec("M3",   3.0,  0.50,  2.459,  2.46,  2.60,  2.5),
    MetricThreadSpec("M3.5", 3.5,  0.60,  2.850,  2.85,  3.01,  2.9),
    MetricThreadSpec("M4",   4.0,  0.70,  3.242,  3.24,  3.42,  3.3),
    MetricThreadSpec("M5",   5.0,  0.80,  4.134,  4.13,  4.33,  4.2),
    MetricThreadSpec("M6",   6.0,  1.00,  4.917,  4.92,  5.15,  5.0),
    MetricThreadSpec("M8",   8.0,  1.25,  6.647,  6.65,  6.91,  6.8),
    MetricThreadSpec("M10", 10.0,  1.50,  8.376,  8.38,  8.68,  8.5),
    MetricThreadSpec("M12", 12.0,  1.75, 10.106, 10.11, 10.44, 10.2),
    MetricThreadSpec("M14", 14.0,  2.00, 11.835, 11.84, 12.21, 12.0),
    MetricThreadSpec("M16", 16.0,  2.00, 13.835, 13.84, 14.21, 14.0),
    MetricThreadSpec("M18", 18.0,  2.50, 15.294, 15.29, 15.74, 15.5),
    MetricThreadSpec("M20", 20.0,  2.50, 17.294, 17.29, 17.74, 17.5),
    MetricThreadSpec("M22", 22.0,  2.50, 19.294, 19.29, 19.74, 19.5),
    MetricThreadSpec("M24", 24.0,  3.00, 20.752, 20.75, 21.25, 21.0),
    MetricThreadSpec("M27", 27.0,  3.00, 23.752, 23.75, 24.25, 24.0),
    MetricThreadSpec("M30", 30.0,  3.50, 26.211, 26.21, 26.77, 26.5),
    MetricThreadSpec("M33", 33.0,  3.50, 29.211, 29.21, 29.77, 29.5),
    MetricThreadSpec("M36", 36.0,  4.00, 31.670, 31.67, 32.27, 32.0),
)

METRIC_THREAD_BY_NOMINAL: Dict[str, MetricThreadSpec] = {
    spec.nominal: spec for spec in METRIC_THREAD_TABLE
}


@dataclass
class RecognizedThread:
    """Grouped metric thread recognition result with GB/T callout text."""

    nominal: str
    major_d: float
    minor_d: float
    pitch: float
    depth_mm: Optional[float]
    is_through: bool
    tolerance_class: str = "6H"
    count: int = 1
    callout_text: str = ""
    centers: List[Tuple[float, ...]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.callout_text:
            self.callout_text = format_thread_callout(
                nominal=self.nominal,
                tolerance_class=self.tolerance_class,
                depth_mm=self.depth_mm,
                is_through=self.is_through,
                count=self.count,
            )


@dataclass(frozen=True)
class ThreadCircleGeometry:
    """
    GB/T 4459.1 end-view thread representation consisting of one full thick
    circle (`VISIBLE`) and one 3/4 thin 270° arc (`THIN`) with an open 90° gap
    in the top-right quadrant (`0°` to `90°`).
    """

    full_circle: Circle2D
    thread_arc: Arc2D
    is_internal: bool
    major_d: float
    minor_d: float


def _format_number(val: float) -> str:
    rounded = round(float(val), 2)
    if abs(rounded - round(rounded)) < 1e-6:
        return str(int(round(rounded)))
    return f"{rounded:g}"


def format_thread_callout(
    nominal: str,
    tolerance_class: str = "6H",
    depth_mm: Optional[float] = None,
    is_through: bool = True,
    count: int = 1,
) -> str:
    """
    Format a GB/T metric thread callout string, e.g.:
      - `"4×M10-6H 深 20"`
      - `"M12-6H 通孔"`
    """
    prefix = f"{int(count)}×" if int(count) > 1 else ""
    base = f"{prefix}{nominal}-{tolerance_class}" if tolerance_class else f"{prefix}{nominal}"
    if is_through:
        return f"{base} 通孔"
    if depth_mm is not None and depth_mm > 0.0:
        return f"{base} 深 {_format_number(depth_mm)}"
    return base


def match_metric_thread_spec(
    diameter_mm: float,
    extra_tolerance_mm: float = 0.0,
) -> Optional[MetricThreadSpec]:
    """
    Match a hole diameter (in mm) to the closest GB/T 196/197 metric tap-drill
    entry whose `[tap_drill_min - tol, tap_drill_max + tol]` contains `diameter_mm`.
    """
    d = float(diameter_mm)
    if d <= 0.0:
        return None
    tol = max(0.0, float(extra_tolerance_mm))
    best: Optional[MetricThreadSpec] = None
    best_err = float("inf")
    for spec in METRIC_THREAD_TABLE:
        if (spec.tap_drill_min - tol) <= d <= (spec.tap_drill_max + tol):
            err = abs(d - spec.nominal_tap_drill)
            if err < best_err:
                best_err = err
                best = spec
    return best


def _extract_hole_attrs(hole: Any) -> Dict[str, Any]:
    """Normalize dict, `Circle2D`, or `CylinderFeature3D` hole descriptor."""
    if isinstance(hole, dict):
        if "diameter" in hole and hole["diameter"] is not None:
            diam = float(hole["diameter"])
        elif "radius" in hole and hole["radius"] is not None:
            diam = float(hole["radius"]) * 2.0
        else:
            diam = 0.0
        depth = hole.get("depth_mm", hole.get("depth", None))
        depth_val = float(depth) if depth is not None else None
        if "is_through" in hole and hole["is_through"] is not None:
            is_through = bool(hole["is_through"])
        else:
            is_through = depth_val is None or depth_val <= 0.0
        has_chamfer = bool(hole.get("has_chamfer", False))
        tol_class = str(hole.get("tolerance_class", "6H") or "6H")
        center = hole.get("center")
        if center is None and "cx" in hole and "cy" in hole:
            center = (float(hole["cx"]), float(hole["cy"]))
        elif center is not None:
            center = tuple(float(v) for v in center)
        return {
            "diameter": diam,
            "depth_mm": depth_val,
            "is_through": is_through,
            "has_chamfer": has_chamfer,
            "tolerance_class": tol_class,
            "center": center,
        }

    # Dataclass / object support (Circle2D, CylinderFeature3D, etc.)
    if hasattr(hole, "diameter"):
        diam = float(hole.diameter)
    elif hasattr(hole, "radius"):
        diam = float(hole.radius) * 2.0
    else:
        diam = 0.0

    depth = getattr(hole, "depth_mm", getattr(hole, "depth", None))
    depth_val = float(depth) if depth is not None else None
    is_through_attr = getattr(hole, "is_through", None)
    if is_through_attr is not None:
        is_through = bool(is_through_attr)
    else:
        is_through = depth_val is None or depth_val <= 0.0
    has_chamfer = bool(getattr(hole, "has_chamfer", False))
    tol_class = str(getattr(hole, "tolerance_class", "6H") or "6H")
    center = getattr(hole, "center", None)
    if center is None and hasattr(hole, "cx") and hasattr(hole, "cy"):
        center = (float(hole.cx), float(hole.cy))
    elif center is not None:
        center = tuple(float(v) for v in center)
    return {
        "diameter": diam,
        "depth_mm": depth_val,
        "is_through": is_through,
        "has_chamfer": has_chamfer,
        "tolerance_class": tol_class,
        "center": center,
    }


def recognize_metric_threads(
    holes: Sequence[Any],
    require_chamfer_or_blind: bool = False,
) -> List[RecognizedThread]:
    """
    Classify circular hole features into grouped `RecognizedThread` items using
    the GB/T 196 & GB/T 197 metric coarse tap-drill table (`M3`..`M36`).

    Parameters:
      - `holes`: sequence of hole dicts (`{"diameter": 8.5, "depth_mm": 20, "is_through": False, "has_chamfer": True, "center": (x, y)}`),
        `Circle2D`, or `CylinderFeature3D` objects.
      - `require_chamfer_or_blind`: when `True`, through-holes without a lead-in
        chamfer (`is_through=True` and `has_chamfer=False`) are excluded to avoid
        false positives on plain clearance bores.
    """
    grouped: Dict[Tuple[str, bool, Optional[float], str], Dict[str, Any]] = {}
    order: List[Tuple[str, bool, Optional[float], str]] = []

    for h in holes:
        attrs = _extract_hole_attrs(h)
        spec = match_metric_thread_spec(attrs["diameter"])
        if spec is None:
            continue

        is_through = attrs["is_through"]
        has_chamfer = attrs["has_chamfer"]
        if require_chamfer_or_blind and is_through and not has_chamfer:
            continue

        depth_key = None if is_through else (
            round(attrs["depth_mm"], 1) if attrs["depth_mm"] is not None else None
        )
        tol_class = attrs["tolerance_class"]
        key = (spec.nominal, is_through, depth_key, tol_class)

        if key not in grouped:
            grouped[key] = {
                "spec": spec,
                "is_through": is_through,
                "depth_mm": depth_key,
                "tolerance_class": tol_class,
                "count": 0,
                "centers": [],
            }
            order.append(key)

        grouped[key]["count"] += 1
        if attrs["center"] is not None:
            grouped[key]["centers"].append(attrs["center"])

    results: List[RecognizedThread] = []
    for key in order:
        entry = grouped[key]
        spec: MetricThreadSpec = entry["spec"]
        results.append(
            RecognizedThread(
                nominal=spec.nominal,
                major_d=spec.major_d,
                minor_d=spec.minor_d,
                pitch=spec.pitch,
                depth_mm=entry["depth_mm"],
                is_through=entry["is_through"],
                tolerance_class=entry["tolerance_class"],
                count=entry["count"],
                callout_text=format_thread_callout(
                    nominal=spec.nominal,
                    tolerance_class=entry["tolerance_class"],
                    depth_mm=entry["depth_mm"],
                    is_through=entry["is_through"],
                    count=entry["count"],
                ),
                centers=entry["centers"],
            )
        )

    return results


def build_gbt4459_1_thread_circles(
    cx: float,
    cy: float,
    major_d: float,
    minor_d: float,
    is_internal: bool = True,
) -> ThreadCircleGeometry:
    """
    Build exact GB/T 4459.1-1995 end-view thread geometry:
      - Internal thread (`is_internal=True`):
          * Full thick inner circle (`layer="VISIBLE"`, diameter = `minor_d`, `is_hole=True`).
          * 3/4 thin outer arc (`layer="THIN"`, diameter = `major_d`, 270° span from
            `90°` to `360°`, leaving the top-right quadrant `0°..90°` open).
      - External thread (`is_internal=False`):
          * Full thick outer circle (`layer="VISIBLE"`, diameter = `major_d`, `is_hole=False`).
          * 3/4 thin inner arc (`layer="THIN"`, diameter = `minor_d`, 270° span from
            `90°` to `360°`, leaving the top-right quadrant `0°..90°` open).
    """
    maj = float(major_d)
    min_d = float(minor_d)
    if maj <= 0.0 or min_d <= 0.0:
        raise ValueError("major_d and minor_d must be positive.")
    if min_d >= maj:
        raise ValueError(f"minor_d ({min_d}) must be strictly less than major_d ({maj}).")

    x = float(cx)
    y = float(cy)

    if is_internal:
        full_circle = Circle2D(cx=x, cy=y, radius=min_d * 0.5, layer="VISIBLE", is_hole=True)
        thread_arc = Arc2D(
            cx=x,
            cy=y,
            radius=maj * 0.5,
            start_angle_deg=90.0,
            end_angle_deg=360.0,
            layer="THIN",
        )
    else:
        full_circle = Circle2D(cx=x, cy=y, radius=maj * 0.5, layer="VISIBLE", is_hole=False)
        thread_arc = Arc2D(
            cx=x,
            cy=y,
            radius=min_d * 0.5,
            start_angle_deg=90.0,
            end_angle_deg=360.0,
            layer="THIN",
        )

    return ThreadCircleGeometry(
        full_circle=full_circle,
        thread_arc=thread_arc,
        is_internal=bool(is_internal),
        major_d=maj,
        minor_d=min_d,
    )

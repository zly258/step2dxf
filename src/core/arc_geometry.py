"""Shared counter-clockwise circular-arc geometry for HLR, dimensioning and QA."""
from __future__ import annotations

import math
from typing import Iterable


def ccw_arc_span_deg(start: float, end: float) -> float:
    """CCW sweep in [0, 360], preserving explicit complete revolutions."""
    delta = float(end) - float(start)
    span = delta % 360.0
    return 360.0 if abs(span) < 1e-9 and abs(delta) >= 359.999999 else span


def angle_on_ccw_arc(angle: float, start: float, end: float, tol: float = 1e-7) -> bool:
    """Whether the world-space angle is within the actual trimmed arc."""
    span = ccw_arc_span_deg(start, end)
    delta = (float(angle) - float(start)) % 360.0
    return delta <= span + tol or 360.0 - delta <= tol


def ccw_arc_extrema(
    cx: float, cy: float, radius: float, start: float, end: float
) -> tuple[float, float, float, float]:
    """Exact AABB of the trimmed arc: its endpoints and included cardinal extrema."""
    angles = [start, end] + [a for a in (0., 90., 180., 270.) if angle_on_ccw_arc(a, start, end)]
    xs = [cx + radius * math.cos(math.radians(a)) for a in angles]
    ys = [cy + radius * math.sin(math.radians(a)) for a in angles]
    return min(xs), min(ys), max(xs), max(ys)


def arc_candidate_angles(start: float, end: float, presets: Iterable[float]) -> list[float]:
    """Candidate arrows must lie on the actual visible arc, not its supporting circle."""
    span = ccw_arc_span_deg(start, end)
    if span <= 1e-8:
        return []
    # Keep standard diagonal exits where possible; add interior samples to
    # ensure a short, narrow or wrapped arc still has a legitimate anchor.
    candidates = [a for a in presets if angle_on_ccw_arc(a, start, end)]
    candidates.extend(start + span * f for f in (0.5, 0.25, 0.75, 0.10, 0.90))
    return list(dict.fromkeys(round(a % 360.0, 9) for a in candidates))

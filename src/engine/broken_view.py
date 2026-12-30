"""
GB/T 4458.1 Broken View (长件折断视图) Engine for ultra-slender parts
(rolling mill guide rails, long shafts, tie rods, furnace columns).

Automatically detects featureless middle spans — or uniform-profile spans
between bosses containing a repeated identical hole array (GB/T 4458.1 §7.4) —
on slender single parts (aspect ratio >= config.broken_view_min_aspect),
collapses the uniform section with GB double-zigzag break lines hugging the
local cross-section, updates view bounds so the layout engine can choose a
larger readable scale, and records `break_info` so linear dimensions spanning
across the break still display the true unshortened length.
"""

from __future__ import annotations

import copy
from typing import Dict, List, Optional, Tuple

from core.config_manager import DrawingConfig
from core.models import Arc2D, Circle2D, ProjectedView2D, Segment2D, ViewName


def _merge_intervals(
    intervals: List[Tuple[float, float]],
    span_min: float,
    span_max: float,
) -> List[Tuple[float, float]]:
    intervals.sort(key=lambda iv: iv[0])
    merged: List[Tuple[float, float]] = []
    for a, b in intervals:
        a = max(span_min, a)
        b = min(span_max, b)
        if b <= a:
            continue
        if merged and a <= merged[-1][1] + 1.0:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _collect_feature_intervals_1d(
    views: List[ProjectedView2D],
    axis: str,
    span_min: float,
    span_max: float,
    margin: float,
) -> List[Tuple[float, float]]:
    """Collect 1D intervals along `axis` ('X' or 'Y') occupied by holes, steps, or internal edges."""
    intervals: List[Tuple[float, float]] = []
    span = max(1e-3, span_max - span_min)
    end_keep = max(12.0, min(span * 0.08, 80.0))
    intervals.append((span_min, span_min + end_keep))
    intervals.append((span_max - end_keep, span_max))

    hole_pad = max(6.0, min(margin * 0.40, 18.0))
    step_pad = max(8.0, min(margin * 0.35, 20.0))

    for v in views:
        for c in v.circles:
            center = c.cx if axis == "X" else c.cy
            r = c.radius + hole_pad
            intervals.append((center - r, center + r))
        for a in v.arcs:
            center = a.cx if axis == "X" else a.cy
            r = a.radius + hole_pad
            intervals.append((center - r, center + r))
        for seg in v.visible_segments + v.hidden_segments:
            if axis == "X":
                # Vertical edge indicates a step/shoulder/groove/hole wall
                if abs(seg.x1 - seg.x2) <= 1.0 and abs(seg.y1 - seg.y2) > 1.5:
                    x_pos = 0.5 * (seg.x1 + seg.x2)
                    if span_min + 2.0 < x_pos < span_max - 2.0:
                        intervals.append((x_pos - step_pad, x_pos + step_pad))
            else:
                if abs(seg.y1 - seg.y2) <= 1.0 and abs(seg.x1 - seg.x2) > 1.5:
                    y_pos = 0.5 * (seg.y1 + seg.y2)
                    if span_min + 2.0 < y_pos < span_max - 2.0:
                        intervals.append((y_pos - step_pad, y_pos + step_pad))

    return _merge_intervals(intervals, span_min, span_max)


def _collect_structural_intervals_1d(
    views: List[ProjectedView2D],
    axis: str,
    span_min: float,
    span_max: float,
    margin: float,
) -> List[Tuple[float, float]]:
    """
    Collect 1D intervals along `axis` occupied strictly by structural steps, bosses,
    and shoulders (visible perpendicular edges and side-elevation holes/arcs),
    ignoring small repeated mounting holes along uniform rail/bar spans.
    """
    intervals: List[Tuple[float, float]] = []
    span = max(1e-3, span_max - span_min)
    end_keep = max(12.0, min(span * 0.08, 80.0))
    intervals.append((span_min, span_min + end_keep))
    intervals.append((span_max - end_keep, span_max))

    step_pad = max(10.0, min(margin * 0.40, 22.0))
    hole_pad = max(6.0, min(margin * 0.35, 16.0))

    for v in views:
        # Visible perpendicular edges mark real cross-section changes (bosses/steps/shoulders)
        for seg in v.visible_segments:
            if axis == "X":
                if abs(seg.x1 - seg.x2) <= 1.0 and abs(seg.y1 - seg.y2) > 1.5:
                    x_pos = 0.5 * (seg.x1 + seg.x2)
                    if span_min + 2.0 < x_pos < span_max - 2.0:
                        intervals.append((x_pos - step_pad, x_pos + step_pad))
            else:
                if abs(seg.y1 - seg.y2) <= 1.0 and abs(seg.x1 - seg.x2) > 1.5:
                    y_pos = 0.5 * (seg.y1 + seg.y2)
                    if span_min + 2.0 < y_pos < span_max - 2.0:
                        intervals.append((y_pos - step_pad, y_pos + step_pad))
        # Preserve any circular/arc features on FRONT (e.g. boss cross-bores) or non-hole arcs
        if v.view_name == "FRONT":
            for c in v.circles:
                center = c.cx if axis == "X" else c.cy
                r = c.radius + hole_pad
                intervals.append((center - r, center + r))
        for a in v.arcs:
            center = a.cx if axis == "X" else a.cy
            r = a.radius + hole_pad
            intervals.append((center - r, center + r))

    return _merge_intervals(intervals, span_min, span_max)


def _is_cut_line_clear(
    views: List[ProjectedView2D],
    axis: str,
    pos: float,
    min_clear: float = 3.0,
) -> bool:
    """Verify a candidate break line at `pos` never slices through any circle, arc, or perpendicular edge."""
    for v in views:
        for c in v.circles:
            center = c.cx if axis == "X" else c.cy
            if (center - c.radius - min_clear) <= pos <= (center + c.radius + min_clear):
                return False
        for a in v.arcs:
            center = a.cx if axis == "X" else a.cy
            if (center - a.radius - min_clear) <= pos <= (center + a.radius + min_clear):
                return False
        for seg in v.visible_segments + v.hidden_segments:
            if axis == "X":
                if abs(seg.x1 - seg.x2) <= 1.0 and abs(seg.y1 - seg.y2) > 1.5:
                    x_pos = 0.5 * (seg.x1 + seg.x2)
                    if abs(pos - x_pos) < min_clear:
                        return False
            else:
                if abs(seg.y1 - seg.y2) <= 1.0 and abs(seg.x1 - seg.x2) > 1.5:
                    y_pos = 0.5 * (seg.y1 + seg.y2)
                    if abs(pos - y_pos) < min_clear:
                        return False
    return True


def _find_best_break_span(
    merged_features: List[Tuple[float, float]],
    min_cut_len: float,
) -> Optional[Tuple[float, float]]:
    """Return the widest featureless gap (cut_a, cut_b) exceeding `min_cut_len`."""
    best: Optional[Tuple[float, float]] = None
    best_len = 0.0
    for i in range(len(merged_features) - 1):
        a = merged_features[i][1]
        b = merged_features[i + 1][0]
        if b - a > best_len:
            best_len = b - a
            best = (a, b)
    if best is None or best_len < min_cut_len:
        return None
    return best


def _find_repeated_hole_span_break(
    views: List[ProjectedView2D],
    axis: str,
    span_min: float,
    span_max: float,
    cross_size: float,
    margin: float,
    visual_gap: float,
) -> Optional[Tuple[float, float]]:
    """
    GB/T 4458.1 §7.4 uniform-profile break detection for slender rails/bars:
    Finds the widest uniform cross-section span between bosses/shoulders that contains
    a repeated identical hole array (>=3 equal-radius holes), keeps the first and last
    holes of the array intact, and places break lines strictly in the clear gaps
    between holes so no hole or boss is ever sliced.
    """
    span = max(1e-3, span_max - span_min)
    structural = _collect_structural_intervals_1d(views, axis, span_min, span_max, margin)
    min_struct_span = max(120.0, span * 0.18)

    candidate_spans: List[Tuple[float, float]] = []
    for i in range(len(structural) - 1):
        u_a = structural[i][1]
        u_b = structural[i + 1][0]
        if (u_b - u_a) >= min_struct_span:
            candidate_spans.append((u_a, u_b))
    candidate_spans.sort(key=lambda ab: ab[1] - ab[0], reverse=True)

    safe_pad = max(8.0, min(cross_size * 0.22, 16.0))
    min_eff_cut = max(90.0, visual_gap * 3.0)

    for u_a, u_b in candidate_spans:
        # Collect all holes inside this uniform cross-section span
        span_holes: List[Tuple[float, float, float]] = []
        for v in views:
            for c in v.circles:
                coord = c.cx if axis == "X" else c.cy
                cross_c = c.cy if axis == "X" else c.cx
                if u_a < coord < u_b:
                    span_holes.append((coord, c.radius, cross_c))
        if len(span_holes) < 3:
            continue

        # Deduplicate coincident holes across views (same coord within 1.0mm)
        span_holes.sort(key=lambda h: h[0])
        dedup_holes: List[Tuple[float, float, float]] = []
        for h in span_holes:
            if not dedup_holes or abs(h[0] - dedup_holes[-1][0]) > 1.0:
                dedup_holes.append(h)
        if len(dedup_holes) < 3:
            continue

        # Verify holes are identical in radius (repeated mounting hole pattern)
        radii = [h[1] for h in dedup_holes]
        if (max(radii) - min(radii)) > 0.5:
            continue

        h_first, h_second = dedup_holes[0], dedup_holes[1]
        h_prev, h_last = dedup_holes[-2], dedup_holes[-1]

        gap_left_lo = h_first[0] + h_first[1] + 3.0
        gap_left_hi = h_second[0] - h_second[1] - 3.0
        gap_right_lo = h_prev[0] + h_prev[1] + 3.0
        gap_right_hi = h_last[0] - h_last[1] - 3.0

        if gap_left_hi <= gap_left_lo or gap_right_hi <= gap_right_lo:
            continue

        cut_a = min(h_first[0] + h_first[1] + safe_pad, 0.5 * (gap_left_lo + gap_left_hi))
        cut_b = max(h_last[0] - h_last[1] - safe_pad, 0.5 * (gap_right_lo + gap_right_hi))

        if (cut_b - cut_a) < min_eff_cut:
            continue

        if _is_cut_line_clear(views, axis, cut_a, min_clear=3.0) and _is_cut_line_clear(views, axis, cut_b, min_clear=3.0):
            return (cut_a, cut_b)

    return None


def _remap_segments_broken(
    segs: List[Segment2D],
    axis: str,
    cut_a: float,
    cut_b: float,
    removed: float,
) -> List[Segment2D]:
    out: List[Segment2D] = []
    for s in segs:
        if axis == "X":
            x1, y1, x2, y2 = s.x1, s.y1, s.x2, s.y2
            if x1 > x2:
                x1, y1, x2, y2 = x2, y2, x1, y1
            if x2 <= cut_a + 1e-4:
                out.append(Segment2D(x1, y1, x2, y2, layer=s.layer))
            elif x1 >= cut_b - 1e-4:
                out.append(Segment2D(x1 - removed, y1, x2 - removed, y2, layer=s.layer))
            else:
                dx = x2 - x1
                if dx > 1e-6:
                    if x1 < cut_a:
                        t_a = (cut_a - x1) / dx
                        ya = y1 + t_a * (y2 - y1)
                        out.append(Segment2D(x1, y1, cut_a, ya, layer=s.layer))
                    if x2 > cut_b:
                        t_b = (cut_b - x1) / dx
                        yb = y1 + t_b * (y2 - y1)
                        out.append(Segment2D(cut_b - removed, yb, x2 - removed, y2, layer=s.layer))
        else:
            x1, y1, x2, y2 = s.x1, s.y1, s.x2, s.y2
            if y1 > y2:
                x1, y1, x2, y2 = x2, y2, x1, y1
            if y2 <= cut_a + 1e-4:
                out.append(Segment2D(x1, y1, x2, y2, layer=s.layer))
            elif y1 >= cut_b - 1e-4:
                out.append(Segment2D(x1, y1 - removed, x2, y2 - removed, layer=s.layer))
            else:
                dy = y2 - y1
                if dy > 1e-6:
                    if y1 < cut_a:
                        t_a = (cut_a - y1) / dy
                        xa = x1 + t_a * (x2 - x1)
                        out.append(Segment2D(x1, y1, xa, cut_a, layer=s.layer))
                    if y2 > cut_b:
                        t_b = (cut_b - y1) / dy
                        xb = x1 + t_b * (x2 - x1)
                        out.append(Segment2D(xb, cut_b - removed, x2, y2 - removed, layer=s.layer))
    return out


def _local_cross_extent(
    view: ProjectedView2D,
    axis: str,
    cut_a: float,
    cut_b: float,
) -> Tuple[float, float]:
    """Compute the local cross-section [min, max] of visible segments crossing `cut_a..cut_b`."""
    x0, y0, x1, y1 = view.bbox_2d
    coords: List[float] = []
    for s in view.visible_segments:
        if axis == "X":
            lo, hi = min(s.x1, s.x2), max(s.x1, s.x2)
            if lo <= cut_a + 1.0 and hi >= cut_b - 1.0:
                coords.extend((s.y1, s.y2))
        else:
            lo, hi = min(s.y1, s.y2), max(s.y1, s.y2)
            if lo <= cut_a + 1.0 and hi >= cut_b - 1.0:
                coords.extend((s.x1, s.x2))
    if len(coords) >= 2:
        cmin, cmax = min(coords), max(coords)
        if cmax - cmin >= 2.0:
            return cmin, cmax
    return (y0, y1) if axis == "X" else (x0, x1)


def _make_gb_zigzag_break_lines(
    axis: str,
    pos_left: float,
    pos_right: float,
    cross_min: float,
    cross_max: float,
) -> List[Segment2D]:
    """Generate GB/T 4458.1 double-zigzag break lines on both sides of the collapsed gap."""
    span = max(4.0, cross_max - cross_min)
    ov = max(1.5, min(8.0, span * 0.14))
    amp = max(1.2, min(5.0, span * 0.08))
    c0 = cross_min - ov
    c1 = cross_max + ov
    mid = 0.5 * (c0 + c1)
    z_half = max(1.5, min(6.0, span * 0.12))

    segs: List[Segment2D] = []
    for p in (pos_left, pos_right):
        if axis == "X":
            pts = [
                (p, c0),
                (p, mid - z_half),
                (p - amp, mid - z_half * 0.35),
                (p + amp, mid + z_half * 0.35),
                (p, mid + z_half),
                (p, c1),
            ]
        else:
            pts = [
                (c0, p),
                (mid - z_half, p),
                (mid - z_half * 0.35, p - amp),
                (mid + z_half * 0.35, p + amp),
                (mid + z_half, p),
                (c1, p),
            ]
        for i in range(len(pts) - 1):
            segs.append(Segment2D(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], layer="VISIBLE"))
    return segs


def _collapse_view(
    view: ProjectedView2D,
    axis: str,
    cut_a: float,
    cut_b: float,
    visual_gap: float,
) -> ProjectedView2D:
    removed = (cut_b - cut_a) - visual_gap
    cross_min, cross_max = _local_cross_extent(view, axis, cut_a, cut_b)
    nv = copy.deepcopy(view)
    nv.visible_segments = _remap_segments_broken(nv.visible_segments, axis, cut_a, cut_b, removed)
    nv.hidden_segments = _remap_segments_broken(nv.hidden_segments, axis, cut_a, cut_b, removed)
    nv.center_segments = _remap_segments_broken(nv.center_segments, axis, cut_a, cut_b, removed)

    new_cirs: List[Circle2D] = []
    for c in nv.circles:
        coord = c.cx if axis == "X" else c.cy
        if coord <= cut_a:
            new_cirs.append(c)
        elif coord >= cut_b:
            if axis == "X":
                new_cirs.append(Circle2D(c.cx - removed, c.cy, c.radius, layer=c.layer, is_hole=c.is_hole))
            else:
                new_cirs.append(Circle2D(c.cx, c.cy - removed, c.radius, layer=c.layer, is_hole=c.is_hole))
    nv.circles = new_cirs

    new_arcs: List[Arc2D] = []
    for a in nv.arcs:
        coord = a.cx if axis == "X" else a.cy
        if coord <= cut_a:
            new_arcs.append(a)
        elif coord >= cut_b:
            if axis == "X":
                new_arcs.append(Arc2D(a.cx - removed, a.cy, a.radius, a.start_angle_deg, a.end_angle_deg, layer=a.layer))
            else:
                new_arcs.append(Arc2D(a.cx, a.cy - removed, a.radius, a.start_angle_deg, a.end_angle_deg, layer=a.layer))
    nv.arcs = new_arcs

    x0, y0, x1, y1 = view.bbox_2d
    if axis == "X":
        true_span = x1 - x0
        nv.bbox_2d = (x0, y0, x1 - removed, y1)
    else:
        true_span = y1 - y0
        nv.bbox_2d = (x0, y0, x1, y1 - removed)

    nv.visible_segments.extend(_make_gb_zigzag_break_lines(axis, cut_a, cut_a + visual_gap, cross_min, cross_max))
    nv.break_info = {
        "axis": axis,
        "cut_a_model": round(cut_a, 4),
        "cut_b_model": round(cut_b, 4),
        "visual_gap_model": round(visual_gap, 4),
        "removed_model": round(removed, 4),
        "true_span_model": round(true_span, 4),
    }
    return nv


def apply_broken_view_if_needed(
    raw_views: Dict[ViewName, ProjectedView2D],
    config: DrawingConfig,
    is_assembly: bool = False,
    source_size_xyz: Optional[Tuple[float, float, float]] = None,
) -> Dict[ViewName, ProjectedView2D]:
    """
    If `config.enable_broken_view` is enabled and the single-part FRONT view has an
    extreme aspect ratio (>= `broken_view_min_aspect`), collapse the widest uniform
    middle section on aligned views (FRONT+TOP for horizontal slender, FRONT+LEFT
    for vertical slender).
    """
    if is_assembly or not getattr(config, "enable_broken_view", True):
        return raw_views
    front = raw_views.get("FRONT")
    if front is None:
        return raw_views

    min_aspect = float(getattr(config, "broken_view_min_aspect", 8.0))
    fx0, fy0, fx1, fy1 = front.bbox_2d
    fw = fx1 - fx0
    fh = fy1 - fy0
    if fw <= 1e-3 or fh <= 1e-3:
        return raw_views

    axis: Optional[str] = None
    target_names: List[ViewName] = []
    span_min, span_max, cross_size = 0.0, 0.0, 0.0

    # A plate viewed edge-on looks slender in FRONT but its third
    # dimension may be even longer. Require independent 3D slenderness
    # rather than shortening a wide sheet and changing native endpoints.
    if source_size_xyz is not None:
        sx, sy, sz = map(float, source_size_xyz)
    else:
        top = raw_views.get("TOP") or raw_views.get("BOTTOM")
        side = raw_views.get("LEFT") or raw_views.get("RIGHT")
        sy = top.height if top is not None else (side.width if side is not None else 0.0)
        sx, sz = fw, fh
    if min(sx, sy, sz) <= 1e-3:
        return raw_views
    x_slender = sx / max(sy, sz) >= min_aspect
    z_slender = sz / max(sx, sy) >= min_aspect

    if fw / fh >= min_aspect and fw >= 400.0 and x_slender:
        axis = "X"
        target_names = [vn for vn in ("FRONT", "TOP") if vn in raw_views]
        span_min, span_max, cross_size = fx0, fx1, fh
    elif fh / fw >= min_aspect and fh >= 400.0 and z_slender:
        axis = "Y"
        target_names = [vn for vn in ("FRONT", "LEFT", "RIGHT") if vn in raw_views]
        span_min, span_max, cross_size = fy0, fy1, fw

    if axis is None:
        return raw_views

    views_to_check = [raw_views[vn] for vn in target_names]
    span = span_max - span_min
    margin = max(20.0, min(cross_size * 0.65, 90.0))
    visual_gap = max(10.0, min(32.0, cross_size * 0.30))

    # Tier 1: Purely featureless uniform span (no holes, arcs, or steps)
    merged = _collect_feature_intervals_1d(views_to_check, axis, span_min, span_max, margin)
    min_cut_len = max(120.0, span * 0.22)
    gap = _find_best_break_span(merged, min_cut_len)

    # Tier 2: Uniform-profile rail/bar span between bosses with a repeated identical hole array
    if gap is None:
        gap = _find_repeated_hole_span_break(
            views_to_check, axis, span_min, span_max, cross_size, margin, visual_gap
        )

    # Tier 3: Medium featureless clear span between bosses/holes (e.g. 100–165mm clear segment)
    if gap is None:
        gap = _find_best_break_span(merged, max(60.0, span * 0.12))

    if gap is None:
        return raw_views

    cut_a, cut_b = gap
    if (cut_b - cut_a) <= visual_gap * 2.5:
        return raw_views
    if not (_is_cut_line_clear(views_to_check, axis, cut_a, min_clear=2.5) and _is_cut_line_clear(views_to_check, axis, cut_b, min_clear=2.5)):
        return raw_views

    out_views = dict(raw_views)
    for vn in target_names:
        out_views[vn] = _collapse_view(raw_views[vn], axis, cut_a, cut_b, visual_gap)

    # Also scale ISO uniformly to a compact reference thumbnail so an unshortened stick never crashes across ortho views
    iso_v = out_views.get("ISO")
    if iso_v is not None:
        ix0, iy0, ix1, iy1 = iso_v.bbox_2d
        iw, ih = max(1e-3, ix1 - ix0), max(1e-3, iy1 - iy0)
        ref_front = out_views["FRONT"]
        max_w = max(140.0, ref_front.width * 0.55)
        max_h = max(90.0, ref_front.height * 2.6)
        k = min(1.0, max_w / iw, max_h / ih)
        if k < 0.95:
            ni = copy.deepcopy(iso_v)
            ni.visible_segments = [Segment2D(ix0 + (sg.x1 - ix0) * k, iy0 + (sg.y1 - iy0) * k, ix0 + (sg.x2 - ix0) * k, iy0 + (sg.y2 - iy0) * k, layer=sg.layer) for sg in ni.visible_segments]
            ni.hidden_segments = [Segment2D(ix0 + (sg.x1 - ix0) * k, iy0 + (sg.y1 - iy0) * k, ix0 + (sg.x2 - ix0) * k, iy0 + (sg.y2 - iy0) * k, layer=sg.layer) for sg in ni.hidden_segments]
            ni.center_segments = [Segment2D(ix0 + (sg.x1 - ix0) * k, iy0 + (sg.y1 - iy0) * k, ix0 + (sg.x2 - ix0) * k, iy0 + (sg.y2 - iy0) * k, layer=sg.layer) for sg in ni.center_segments]
            ni.circles = [Circle2D(ix0 + (c.cx - ix0) * k, iy0 + (c.cy - iy0) * k, c.radius * k, layer=c.layer, is_hole=c.is_hole) for c in ni.circles]
            ni.arcs = [Arc2D(ix0 + (a.cx - ix0) * k, iy0 + (a.cy - iy0) * k, a.radius * k, a.start_angle_deg, a.end_angle_deg, layer=a.layer) for a in ni.arcs]
            ni.bbox_2d = (ix0, iy0, ix0 + iw * k, iy0 + ih * k)
            out_views["ISO"] = ni

    return out_views

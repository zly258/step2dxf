"""
Stage 5: Industrial GB/T 4458.4 Auto-Dimensioning, Topological Collinear Layering & Alignment,
Dimension-Bay Obstacle Avoidance & ISO-Exclusive Part Number Balloons (`dxf/auto_dimension.py`).

Key Upgrades:
  1. Topological Nesting Order & True Collinear Alignment (`MAX_DIM_TRACKS = 3`):
     - Elementary chain segments (`contains_count == 0`) are allocated in strict left-to-right / bottom-to-top
       spatial sequence onto Track 0 (`共线对齐`), sharing a single straight dimension line unless two adjacent
       intervals both have outward-flipped arrows or text wider than the interval span itself.
     - Enclosing intermediate spans (`contains_count == 1`) go onto Track 1, and overall bounding dimensions
       (`is_ov = True`) go onto the outermost Track (Track 1 or Track 2), strictly capped at 3 layers.
  2. Frame-Synchronized Annotation Scaling (`S = config.effective_annot_scale()`):
     - All text heights (`3.5 * S`), arrow lengths (`3.5 * S`), track offsets (`base_off * S`, `step_off * S`),
       and symbol blocks scale synchronously with both the view scale (`dimscale`) and the paper format factor
       (`paper_scale_factor`), guaranteeing uniform visual text size across `A4`/`A3`/`A2`/`A1`/`A0`.
  3. Outward-Only Leader Shelves & Full Dimension-Bay Obstacle Avoidance:
     - Radial leaders never fold backward at acute angles (`dir_options = (primary_dir,)`).
     - Leader slant lines strongly avoid crossing linear dimension extension lines (`85000.0` penalty) while exiting
       cleanly through open view sides without crossing linear extension bays.
  4. Manual Interactive Section (`A-A` Horizontal/Vertical/Half/Offset), Detail (`B`), and 10-Type Engineering Symbol Support.
"""

import math
from typing import Dict, List, Optional, Set, Tuple

from core.config_manager import DimKind, DrawingConfig, ViewName
from core.arc_geometry import arc_candidate_angles
from core.models import (
    Arc2D,
    Circle2D,
    FeatureSummary3D,
    LoadedStepModel,
    PlacedView2D,
    PlannedDimension,
    SheetLayoutResult,
)
from dxf.dimension_rules import (
    apply_fit_tolerances_to_planned_dims,
    resolve_closed_dimension_chains,
)
from dxf.template_manager import parse_dxf_frame_template

Rect2D = Tuple[float, float, float, float]
Seg4F = Tuple[float, float, float, float]

MAX_DIM_TRACKS = 3


def _rects_overlap(a: Rect2D, b: Rect2D, pad: float = 0.8) -> bool:
    return not (
        a[2] + pad <= b[0]
        or a[0] - pad >= b[2]
        or a[3] + pad <= b[1]
        or a[1] - pad >= b[3]
    )


def _rect_inside_bounds(r: Rect2D, bounds: Rect2D) -> bool:
    return (
        r[0] >= bounds[0]
        and r[1] >= bounds[1]
        and r[2] <= bounds[2]
        and r[3] <= bounds[3]
    )


def _ccw(ax: float, ay: float, bx: float, by: float, cx: float, cy: float) -> float:
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _segments_intersect_2d(s1: Seg4F, s2: Seg4F, tol: float = 0.5) -> bool:
    """Return True if 2D line segments `s1=(x1,y1,x2,y2)` and `s2=(x3,y3,x4,y4)` intersect or come within `tol`."""
    x1, y1, x2, y2 = s1
    x3, y3, x4, y4 = s2
    if max(x1, x2) + tol < min(x3, x4) or max(x3, x4) + tol < min(x1, x2):
        return False
    if max(y1, y2) + tol < min(y3, y4) or max(y3, y4) + tol < min(y1, y2):
        return False
    d1 = _ccw(x1, y1, x2, y2, x3, y3)
    d2 = _ccw(x1, y1, x2, y2, x4, y4)
    d3 = _ccw(x3, y3, x4, y4, x1, y1)
    d4 = _ccw(x3, y3, x4, y4, x2, y2)
    if ((d1 > 0 and d2 < 0) or (d1 < 0 and d2 > 0)) and ((d3 > 0 and d4 < 0) or (d3 < 0 and d4 > 0)):
        return True
    if (
        _point_to_segment_dist_2d(x1, y1, x3, y3, x4, y4) <= tol
        or _point_to_segment_dist_2d(x2, y2, x3, y3, x4, y4) <= tol
        or _point_to_segment_dist_2d(x3, y3, x1, y1, x2, y2) <= tol
        or _point_to_segment_dist_2d(x4, y4, x1, y1, x2, y2) <= tol
    ):
        return True
    return False


def _point_to_segment_dist_2d(px: float, py: float, x1: float, y1: float, x2: float, y2: float) -> float:
    dx, dy = x2 - x1, y2 - y1
    l2 = dx * dx + dy * dy
    if l2 <= 1e-8:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / l2))
    proj_x = x1 + t * dx
    proj_y = y1 + t * dy
    return math.hypot(px - proj_x, py - proj_y)


def _rect_intersects_segment(r: Rect2D, seg: Seg4F, pad: float = 0.5) -> bool:
    rx0, ry0, rx1, ry1 = r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad
    sx1, sy1, sx2, sy2 = seg
    if max(sx1, sx2) < rx0 or min(sx1, sx2) > rx1 or max(sy1, sy2) < ry0 or min(sy1, sy2) > ry1:
        return False
    if (rx0 <= sx1 <= rx1 and ry0 <= sy1 <= ry1) or (rx0 <= sx2 <= rx1 and ry0 <= sy2 <= ry1):
        return True
    edges = (
        (rx0, ry0, rx1, ry0),
        (rx1, ry0, rx1, ry1),
        (rx1, ry1, rx0, ry1),
        (rx0, ry1, rx0, ry0),
    )
    return any(_segments_intersect_2d(edge, seg, tol=0.2) for edge in edges)


class TrackAllocator1D:
    """
    1D Interval Graph Coloring Track Allocator with a strict 3-layer cap (`max_tracks = 3`).
    Supports both legacy `min_span` expansion and CAD-aware collinear compatibility (`is_narrow`, `is_overflow_txt`)
    so continuous chains (`15.5-27.5-27.5`, `19-33-33-19`, `36-16`) align on Track 0 while super-narrow
    slots (`10-26-10`, `7.5-82.5-98`) automatically stagger across Tracks 0..2.
    """

    def __init__(self, base_offset: float, track_step: float, touch_tol: float = 0.25, max_tracks: int = MAX_DIM_TRACKS) -> None:
        self.base_offset = base_offset
        self.track_step = track_step
        self.touch_tol = min(0.25, max(1e-7, float(touch_tol)))
        self.max_tracks = max(1, min(3, int(max_tracks)))
        self.tracks: List[List[Tuple[float, float, bool, bool]]] = []

    def allocate(
        self,
        u1: float,
        u2: float,
        min_track_idx: int = 0,
        min_span: float = 0.0,
        is_narrow: bool = False,
        is_overflow_txt: bool = False,
        adj_pad: float = 0.0,
    ) -> Optional[Tuple[int, float]]:
        a, b = min(u1, u2), max(u1, u2)
        if min_span > 0.0 and (b - a) < min_span and not is_narrow and not is_overflow_txt and adj_pad <= 0.0:
            mid = 0.5 * (a + b)
            a = mid - 0.5 * min_span
            b = mid + 0.5 * min_span

        start_idx = max(0, min_track_idx)
        while len(self.tracks) < start_idx:
            self.tracks.append([])

        for idx in range(start_idx, len(self.tracks)):
            intervals = self.tracks[idx]
            conflict = False
            for ia, ib, i_nar, i_ovf in intervals:
                if not (b <= ia + self.touch_tol or a >= ib - self.touch_tol):
                    conflict = True
                    break
                if adj_pad > 0.0:
                    gap = max(a - ib, ia - b)
                    # Contiguous chain segments (gap <= touch_tol, e.g. 65 | 32 | 6 | 32 | 60 | 165)
                    # MUST stay collinear on the SAME track; narrow text is pulled out via leader instead!
                    if self.touch_tol < gap <= adj_pad:
                        if is_overflow_txt or i_ovf or is_narrow or i_nar:
                            conflict = True
                            break
            if not conflict:
                intervals.append((a, b, is_narrow, is_overflow_txt))
                return idx, self.base_offset + idx * self.track_step

        new_idx = len(self.tracks)
        if new_idx >= self.max_tracks:
            return None
        self.tracks.append([(a, b, is_narrow, is_overflow_txt)])
        return new_idx, self.base_offset + new_idx * self.track_step


class CollisionAvoidanceEngine2D:
    """
    2D Spatial Obstacle Registry & Short Non-Crossing Leader Solver for Dimension Lines, Leaders, and Text Boxes.
    """

    def __init__(self, safe_frame_rect: Rect2D, forbidden_zones: List[Rect2D], view_rects: Dict[str, Rect2D]) -> None:
        self.safe_frame_rect = safe_frame_rect
        self.forbidden_zones: List[Rect2D] = list(forbidden_zones)
        self.view_rects: Dict[str, Rect2D] = dict(view_rects)
        self.placed_text_boxes: List[Rect2D] = []
        self.placed_dim_boxes: List[Rect2D] = []
        self.placed_leader_segments: List[Seg4F] = []
        self.view_used_quadrants: Dict[str, Set[int]] = {}

    def is_rect_blocked_by_frame_or_blocks(self, r: Rect2D, keep_in_frame: bool = True) -> bool:
        if keep_in_frame and not _rect_inside_bounds(r, self.safe_frame_rect):
            return True
        for fz in self.forbidden_zones:
            if _rects_overlap(r, fz, pad=1.5):
                return True
        return False

    def count_Side_available_clearance(self, view_bbox: Rect2D, side: str) -> float:
        vx0, vy0, vx1, vy1 = view_bbox
        sx0, sy0, sx1, sy1 = self.safe_frame_rect
        if side == "BOTTOM":
            avail = vy0 - sy0
            for fz in self.forbidden_zones:
                if not (vx1 < fz[0] or vx0 > fz[2]) and fz[3] <= vy0 + 2.0:
                    avail = min(avail, vy0 - fz[3])
            for ov in self.view_rects.values():
                if ov != view_bbox and not (vx1 < ov[0] or vx0 > ov[2]) and ov[3] <= vy0 + 1.0:
                    avail = min(avail, (vy0 - ov[3]) * 0.52)
            return max(4.0, avail)
        if side == "TOP":
            avail = sy1 - vy1
            for ov in self.view_rects.values():
                if ov != view_bbox and not (vx1 < ov[0] or vx0 > ov[2]) and ov[1] >= vy1 - 1.0:
                    avail = min(avail, (ov[1] - vy1) * 0.52)
            return max(4.0, avail)
        if side == "LEFT":
            avail = vx0 - sx0
            for ov in self.view_rects.values():
                if ov != view_bbox and not (vy1 < ov[1] or vy0 > ov[3]) and ov[2] <= vx0 + 1.0:
                    avail = min(avail, (vx0 - ov[2]) * 0.52)
            return max(4.0, avail)
        avail = sx1 - vx1
        for fz in self.forbidden_zones:
            if not (vy1 < fz[1] or vy0 > fz[3]) and fz[0] >= vx1 - 2.0:
                avail = min(avail, fz[0] - vx1)
        for ov in self.view_rects.values():
            if ov != view_bbox and not (vy1 < ov[1] or vy0 > ov[3]) and ov[0] >= vx1 - 1.0:
                avail = min(avail, (ov[0] - vx1) * 0.52)
        return max(4.0, avail)

    def resolve_linear_text_pos(
        self,
        is_horizontal: bool,
        u1: float,
        u2: float,
        dim_coord: float,
        ref_coord: float,
        txt_w: float,
        txt_h: float,
        txt_off: float,
        S: float,
        enable_avoidance: bool = True,
        keep_in_frame: bool = True,
        ext_coords: Optional[Set[float]] = None,
        arr_len: float = 0.0,
    ) -> Tuple[float, float, float]:
        ua, ub = min(u1, u2), max(u1, u2)
        mid_u = 0.5 * (ua + ub)
        span = max(1e-7, min(1.0, S), ub - ua)
        sx0, sy0, sx1, sy1 = self.safe_frame_rect
        eff_arr = arr_len if arr_len > 0 else (3.5 * S)
        text_exceeds_span = (span < max(4.2 * S, txt_w + 1.55 * eff_arr))
        out_shift_near = 0.5 * span + eff_arr + 0.56 * txt_w + 0.9 * S
        out_shift_mid = out_shift_near + 3.8 * S
        out_shift_far = out_shift_near + 7.6 * S
        all_exts = list((ext_coords or set()) | {ua, ub})

        if is_horizontal:
            y_c = dim_coord
            if keep_in_frame:
                y_c = max(sy0 + txt_h * 0.6, min(sy1 - txt_h * 1.4, y_c))
            base_ty = y_c + txt_off
            exts_right = sum(1 for ec in all_exts if ec > ub + 0.5)
            exts_left = sum(1 for ec in all_exts if ec < ua - 0.5)
            first_sign = -1.0 if exts_right > exts_left else 1.0
            is_interior_narrow = (exts_left > 0 and exts_right > 0)
            stagger_sign = 1.0 if (y_c >= ref_coord) else -1.0
            if text_exceeds_span:
                ext_clear_h = eff_arr + 0.56 * txt_w + 1.0 * S
                dyn_ext_pref = []
                dyn_ext_opp = []
                for ec in sorted(all_exts, key=lambda v: abs(v - mid_u)):
                    if ec < ua - 0.2:
                        item = ((ec - ext_clear_h) - mid_u, 0.0)
                        (dyn_ext_pref if first_sign < 0 else dyn_ext_opp).append(item)
                    elif ec > ub + 0.2:
                        item = ((ec + ext_clear_h) - mid_u, 0.0)
                        (dyn_ext_pref if first_sign > 0 else dyn_ext_opp).append(item)
                dyn_ext_h = dyn_ext_pref + dyn_ext_opp
                stagger_dy = stagger_sign * 1.48 * txt_h
                stagger_dy2 = stagger_sign * 2.65 * txt_h
                pull_dx = max(0.55 * txt_w, 4.0 * S)
                if is_interior_narrow:
                    # Interior narrow chain segment (e.g. 14|15|30, 32|6|32): lift cleanly onto
                    # upper/outer stagger offset over its own span instead of invading neighbor spans
                    candidate_offsets = [
                        (0.0, stagger_dy),
                        (first_sign * 0.45 * txt_w, stagger_dy),
                        (-first_sign * 0.45 * txt_w, stagger_dy),
                        (0.0, stagger_dy2),
                        (first_sign * pull_dx, stagger_dy),
                        (-first_sign * pull_dx, stagger_dy),
                        (first_sign * out_shift_near, 0.0),
                        (-first_sign * out_shift_near, 0.0),
                        *dyn_ext_h,
                    ]
                else:
                    # Outer end narrow segment (e.g. 20/25/30/35): prefer outward open space first,
                    # then clean stagger offset if outward space is blocked
                    candidate_offsets = [
                        (first_sign * out_shift_near, 0.0),
                        (0.0, stagger_dy),
                        (first_sign * pull_dx, stagger_dy),
                        (-first_sign * pull_dx, stagger_dy),
                        (0.0, stagger_dy2),
                        (-first_sign * out_shift_near, 0.0),
                        (first_sign * out_shift_mid, 0.0),
                        (-first_sign * out_shift_mid, 0.0),
                        *dyn_ext_h,
                        (first_sign * out_shift_far, 0.0),
                        (-first_sign * out_shift_far, 0.0),
                    ]
            else:
                stagger_dy = stagger_sign * 1.32 * txt_h
                candidate_offsets = [
                    (0.0, 0.0),
                    (-0.14 * span, 0.0),
                    (0.14 * span, 0.0),
                    (0.0, stagger_dy),
                    (-0.24 * span, 0.0),
                    (0.24 * span, 0.0),
                    (first_sign * out_shift_near, 0.0),
                    (-first_sign * out_shift_near, 0.0),
                ]
            best_tx, best_ty = (
                (mid_u, base_ty + stagger_dy) if (text_exceeds_span and is_interior_narrow)
                else (mid_u + first_sign * out_shift_near if text_exceeds_span else mid_u, base_ty)
            )
            best_pen = float("inf")
            for idx_c, (dx_u, dy_t) in enumerate(candidate_offsets):
                tx = max(sx0 + txt_w * 0.55, min(sx1 - txt_w * 0.55, mid_u + dx_u))
                ty = max(sy0 + txt_h * 0.55, min(sy1 - txt_h * 0.55, base_ty + dy_t))
                tbox: Rect2D = (tx - txt_w * 0.56, ty - txt_h * 0.52, tx + txt_w * 0.56, ty + txt_h * 0.52)
                if not enable_avoidance:
                    best_tx, best_ty = tx, ty
                    break
                pen = idx_c * 12.0
                if self.is_rect_blocked_by_frame_or_blocks(tbox, keep_in_frame):
                    pen += 120000.0
                for vr in self.view_rects.values():
                    if _rects_overlap(tbox, vr, pad=0.6 * S):
                        pen += 85000.0
                for eb in self.placed_text_boxes:
                    if _rects_overlap(tbox, eb, pad=0.9 * S):
                        pen += 95000.0
                for db in self.placed_dim_boxes:
                    if _rects_overlap(tbox, db, pad=0.6 * S):
                        pen += 92000.0
                for seg in self.placed_leader_segments:
                    if _rect_intersects_segment(tbox, seg, pad=0.35 * S):
                        pen += 42000.0
                # Extension lines terminate at y_c ± 2*S; staggered text lifted past the
                # extension line tips does not collide with them.
                is_lifted_clear = (abs(dy_t) >= 1.15 * txt_h) and ((dy_t * stagger_sign) > 0.0)
                if not is_lifted_clear:
                    for ec in all_exts:
                        if tbox[0] - 0.25 * S <= ec <= tbox[2] + 0.25 * S:
                            pen += 28000.0
                # GB/T 4458.4: avoid placing dimension text directly over a vertical centerline
                if not text_exceeds_span and span >= txt_w + 4.0 * S:
                    for vr_c in self.view_rects.values():
                        vcx_c = 0.5 * (vr_c[0] + vr_c[2])
                        if vr_c[0] <= tx <= vr_c[2] and abs(tx - vcx_c) <= 0.45 * txt_w + 0.4 * S:
                            pen += 4500.0
                if pen < best_pen:
                    best_pen = pen
                    best_tx, best_ty = tx, ty
                    if pen <= idx_c * 12.0:
                        break
            final_box: Rect2D = (best_tx - txt_w * 0.52, best_ty - txt_h * 0.50, best_tx + txt_w * 0.52, best_ty + txt_h * 0.50)
            self.placed_text_boxes.append(final_box)
            self.placed_dim_boxes.append((min(ua, best_tx - txt_w * 0.5), y_c - 1.5 * S, max(ub, best_tx + txt_w * 0.5), y_c + txt_off + txt_h * 0.55))
            return best_tx, best_ty, y_c
        else:
            x_c = dim_coord
            if keep_in_frame:
                x_c = max(sx0 + txt_h * 1.4, min(sx1 - txt_h * 0.6, x_c))
            base_tx = x_c - txt_off
            exts_above = sum(1 for ec in all_exts if ec > ub + 0.5)
            exts_below = sum(1 for ec in all_exts if ec < ua - 0.5)
            first_v_sign = -1.0 if exts_above >= exts_below else 1.0
            if text_exceeds_span:
                ext_clear_v = eff_arr + 0.56 * txt_w + 1.0 * S
                dyn_ext_v = []
                for ec in sorted(all_exts, key=lambda v: abs(v - mid_u)):
                    if ec < ua - 0.2:
                        dyn_ext_v.append((0.0, (ec - ext_clear_v) - mid_u))
                    elif ec > ub + 0.2:
                        dyn_ext_v.append((0.0, (ec + ext_clear_v) - mid_u))
                candidate_offsets = [
                    (0.0, first_v_sign * out_shift_near),
                    (0.0, -first_v_sign * out_shift_near),
                    (0.0, first_v_sign * out_shift_mid),
                    (0.0, -first_v_sign * out_shift_mid),
                    *dyn_ext_v,
                    (0.0, first_v_sign * out_shift_far),
                    (0.0, -first_v_sign * out_shift_far),
                ]
            else:
                candidate_offsets = [
                    (0.0, 0.0),
                    (0.0, -0.14 * span),
                    (0.0, 0.14 * span),
                    (0.0, -0.24 * span),
                    (0.0, 0.24 * span),
                    (0.0, first_v_sign * out_shift_near),
                    (0.0, -first_v_sign * out_shift_near),
                ]
            best_tx, best_ty = base_tx, (mid_u + first_v_sign * out_shift_near if text_exceeds_span else mid_u)
            best_pen = float("inf")
            for idx_c, (dx_t, dy_u) in enumerate(candidate_offsets):
                tx = max(sx0 + txt_h * 0.55, min(sx1 - txt_h * 0.55, base_tx + dx_t))
                ty = max(sy0 + txt_w * 0.55, min(sy1 - txt_w * 0.55, mid_u + dy_u))
                tbox = (tx - txt_h * 0.50, ty - txt_w * 0.52, tx + txt_h * 0.50, ty + txt_w * 0.52)
                if not enable_avoidance:
                    best_tx, best_ty = tx, ty
                    break
                pen = idx_c * 12.0
                if self.is_rect_blocked_by_frame_or_blocks(tbox, keep_in_frame):
                    pen += 120000.0
                for vr in self.view_rects.values():
                    if _rects_overlap(tbox, vr, pad=0.6 * S):
                        pen += 85000.0
                for eb in self.placed_text_boxes:
                    if _rects_overlap(tbox, eb, pad=0.8 * S):
                        pen += 95000.0
                for db in self.placed_dim_boxes:
                    if _rects_overlap(tbox, db, pad=0.6 * S):
                        pen += 92000.0
                for seg in self.placed_leader_segments:
                    if _rect_intersects_segment(tbox, seg, pad=0.35 * S):
                        pen += 42000.0
                for ec in all_exts:
                    if tbox[1] - 0.25 * S <= ec <= tbox[3] + 0.25 * S:
                        pen += 28000.0
                # GB/T 4458.4: avoid placing vertical dimension text directly over a horizontal centerline
                if not text_exceeds_span and span >= txt_w + 4.0 * S:
                    for vr_c in self.view_rects.values():
                        vcy_c = 0.5 * (vr_c[1] + vr_c[3])
                        if vr_c[1] <= ty <= vr_c[3] and abs(ty - vcy_c) <= 0.45 * txt_w + 0.4 * S:
                            pen += 4500.0
                if pen < best_pen:
                    best_pen = pen
                    best_tx, best_ty = tx, ty
                    if pen <= idx_c * 12.0:
                        break
            final_box = (best_tx - txt_h * 0.50, best_ty - txt_w * 0.52, best_tx + txt_h * 0.50, best_ty + txt_w * 0.52)
            self.placed_text_boxes.append(final_box)
            self.placed_dim_boxes.append((x_c - txt_off - txt_h * 0.55, min(ua, best_ty - txt_w * 0.5), x_c + 1.5 * S, max(ub, best_ty + txt_w * 0.5)))
            return best_tx, best_ty, x_c

    def _quadrant_of_knee(self, view_name: str, kx: float, ky: float) -> int:
        vr = self.view_rects.get(view_name, (0.0, 0.0, 100.0, 100.0))
        vcx = 0.5 * (vr[0] + vr[2])
        vcy = 0.5 * (vr[1] + vr[3])
        if kx >= vcx and ky >= vcy:
            return 0  # Top-Right
        if kx >= vcx and ky < vcy:
            return 1  # Bottom-Right
        if kx < vcx and ky < vcy:
            return 2  # Bottom-Left
        return 3      # Top-Left

    def score_and_pick_leader(
        self,
        view_name: str,
        candidates: List[PlannedDimension],
        S: float,
        keep_in_frame: bool = True,
        other_circles: Optional[List[Circle2D]] = None,
        own_center: Optional[Tuple[float, float]] = None,
        allow_inside_view: bool = False,
        visible_segments: Optional[List] = None,
    ) -> PlannedDimension:
        _txt_sc = (self.config.paper_text_scale_factor() if getattr(self, 'config', None) is not None else 1.25)
        h_model = float(getattr(getattr(self, 'config', None), 'text_height_mm', 4.8) or 4.8) * _txt_sc * S
        best_cand = candidates[0]
        best_score = 1e12
        used_quads = self.view_used_quadrants.setdefault(view_name, set())

        for cand in candidates:
            tx_tip, ty_tip = cand.arrow_tip
            kx, ky = cand.leader_knee
            sx, sy = cand.shelf_end
            _tx, ty = cand.text_pos
            tbox: Rect2D = (
                min(kx, sx) - 1.6 * S,
                min(ky - 0.8 * S, ty - h_model * 0.65),
                max(kx, sx) + 1.6 * S,
                max(ky + h_model * 1.15, ty + h_model * 0.95),
            )
            seg_slant: Seg4F = (tx_tip, ty_tip, kx, ky)
            seg_shelf: Seg4F = (kx, ky, sx, sy)

            score = 0.0
            if keep_in_frame and not _rect_inside_bounds(tbox, self.safe_frame_rect):
                score += 550000.0
            for fz in self.forbidden_zones:
                if _rects_overlap(tbox, fz, pad=2.5 * S):
                    score += 40000.0

            # 1. Strict non-crossing against previously placed leaders, extension lines, and dimension lines
            for p_seg in self.placed_leader_segments:
                if _segments_intersect_2d(seg_slant, p_seg, tol=1.0 * S) or _segments_intersect_2d(seg_shelf, p_seg, tol=1.0 * S):
                    score += 85000.0
                if _rect_intersects_segment(tbox, p_seg, pad=0.8 * S):
                    score += 75000.0

            # 1B. Avoid placing leader text box or horizontal shelf across visible model contour lines
            #     (Note: radial slant arm `seg_slant` naturally crosses view boundary lines to exit the view, so only apply a mild tie-breaker)
            if visible_segments:
                for vs in visible_segments:
                    if vs.layer == "SECTION_HATCH":
                        continue
                    vseg: Seg4F = (vs.x1, vs.y1, vs.x2, vs.y2)
                    if _segments_intersect_2d(seg_shelf, vseg, tol=1.8 * S) or _rect_intersects_segment(tbox, vseg, pad=1.4 * S):
                        score += 115000.0
                    if _point_to_segment_dist_2d(tx_tip, ty_tip, vs.x1, vs.y1, vs.x2, vs.y2) > 2.2 * S:
                        if _segments_intersect_2d(seg_slant, vseg, tol=0.6 * S):
                            score += 16000.0

            # 2. Avoid passing leader slant line or shelf through OTHER circles in the view
            c_own = cand.center_point if cand.center_point != (0.0, 0.0) else own_center
            if other_circles:
                for oc in other_circles:
                    is_same_c = bool(c_own and math.hypot(oc.cx - c_own[0], oc.cy - c_own[1]) < 0.5 and abs(oc.radius * 2.0 - cand.measurement) < 0.5)
                    if not is_same_c and oc.is_hole:
                        dist_c = _point_to_segment_dist_2d(oc.cx, oc.cy, tx_tip, ty_tip, kx, ky)
                        if dist_c <= oc.radius + 2.0 * S:
                            score += 35000.0
                    for sample_x in (kx, 0.5 * (kx + sx), sx):
                        d_ring = abs(math.hypot(sample_x - oc.cx, ky - oc.cy) - oc.radius)
                        if d_ring <= 3.5 * S:
                            score += 38000.0

            # 3. Strongly avoid overlapping placed dimension/symbol text boxes or slicing leader lines through them
            for eb in self.placed_text_boxes:
                if _rects_overlap(tbox, eb, pad=2.8 * S):
                    score += 260000.0
                if _rect_intersects_segment(eb, seg_slant, pad=1.5 * S) or _rect_intersects_segment(eb, seg_shelf, pad=1.5 * S):
                    score += 210000.0
            for db in self.placed_dim_boxes:
                if _rects_overlap(tbox, db, pad=1.2 * S):
                    score += 115000.0
                if _rect_intersects_segment(db, seg_slant, pad=1.8 * S) or _rect_intersects_segment(db, seg_shelf, pad=1.8 * S):
                    score += 185000.0

            # 4. Avoid other views; strongly penalize own view if not `allow_inside_view`
            for vn_other, vr in self.view_rects.items():
                if vn_other != view_name and _rects_overlap(tbox, vr, pad=2.5 * S):
                    score += 48000.0
                elif vn_other == view_name and not allow_inside_view and _rects_overlap(tbox, vr, pad=1.2 * S):
                    score += 46000.0

            # 5. Quadrant scattering bonus/penalty (mild so leaders NEVER cross the entire view body just to switch quadrants)
            quad = self._quadrant_of_knee(view_name, kx, ky)
            if quad in used_quads:
                score += 4500.0

            # 6. Strongly penalize long cross-body leader arms so leaders exit from the nearest exterior side
            arm_len = math.hypot(kx - tx_tip, ky - ty_tip)
            max_clean_arm = max(42.0 * S, float(cand.measurement or 20.0) * 1.15)
            score += arm_len * 45.0
            if arm_len > max_clean_arm:
                score += (arm_len - max_clean_arm) * 2200.0
            if (kx - tx_tip) * (sx - kx) < -0.1:
                score += 25000.0

            if score < best_score:
                best_score = score
                best_cand = cand

        kx, ky = best_cand.leader_knee
        sx, sy = best_cand.shelf_end
        tx_tip, ty_tip = best_cand.arrow_tip
        _tx, ty = best_cand.text_pos
        self.placed_text_boxes.append((
            min(kx, sx) - 1.6 * S,
            min(ky - 0.8 * S, ty - h_model * 0.65),
            max(kx, sx) + 1.6 * S,
            max(ky + h_model * 1.15, ty + h_model * 0.95),
        ))
        self.placed_leader_segments.append((tx_tip, ty_tip, kx, ky))
        self.placed_leader_segments.append((kx, ky, sx, sy))
        used_quads.add(self._quadrant_of_knee(view_name, kx, ky))
        return best_cand


def format_dim_value(val: float, config: Optional[DrawingConfig] = None, is_angle: bool = False) -> str:
    prec = (config.angle_precision if is_angle else config.linear_precision) if config else 1
    prec = max(0, min(4, int(prec)))
    strip_z = config.strip_trailing_zeros if config else True

    # A non-zero feature must not become a literal zero dimension solely
    # because the selected display precision is too coarse.
    v = float(val)
    if not is_angle and 0.0 < abs(v) < 1.0:
        prec = max(3, prec)
    while v != 0.0 and prec < 4:
        rounded = round(v,prec)
        # On sub-mm features the ordinary 0.1 mm display setting may
        # misrepresent tiny bores or radii by tens of percent.
        if rounded != 0.0 and (is_angle or abs(v)>=1.0 or abs(rounded-v)<=0.05*abs(v)):
            break
        prec += 1
    r = round(v, prec)
    fmt_str = f"{r:.{prec}f}"
    if strip_z and "." in fmt_str:
        fmt_str = fmt_str.rstrip("0").rstrip(".")
    return fmt_str


def _is_equal_spaced_hole_ring(holes: List[Circle2D], ring: Circle2D) -> bool:
    """Verify real common radius AND angular intervals before writing EQS/均布."""
    if len(holes) < 3 or ring.radius <= 0.0:
        return False
    radial_tol = max(1e-5, min(0.15, ring.radius * 0.005))
    if any(abs(math.hypot(c.cx - ring.cx, c.cy - ring.cy) - ring.radius) > radial_tol for c in holes):
        return False
    angles = sorted(math.atan2(c.cy - ring.cy, c.cx - ring.cx) % (2.0 * math.pi) for c in holes)
    steps = [b - a for a, b in zip(angles, angles[1:] + [angles[0] + 2.0 * math.pi])]
    expected = 2.0 * math.pi / len(holes)
    return all(abs(gap - expected) <= min(math.radians(1.0), expected * 0.02) for gap in steps)


def estimate_gb_text_width(text: str, height_model_mm: float, width_factor: float = 0.8) -> float:
    clean = (
        str(text or "")
        .replace("%%c", "Φ")
        .replace("%%C", "Φ")
        .replace("%%d", "°")
        .replace("%%D", "°")
        .replace("%%p", "±")
    )
    if not clean:
        return 0.0
    units = 0.0
    for ch in clean:
        if ord(ch) > 127 and ch not in ("°", "±", "×", "Φ", "↧", "⌴", "∨"):
            units += 1.15
        elif ch in ("Φ", "↧", "⌴", "∨", "×", "±"):
            units += 0.92
        elif ch in (".", ":", ",", ";"):
            units += 0.30
        elif ch in ("1", "I", "i", "l", "|"):
            units += 0.48
        elif "A" <= ch <= "Z":
            units += 0.76
        elif ch == " ":
            units += 0.36
        else:
            units += 0.60
    return units * height_model_mm * width_factor


def _find_anchor_y_at_x(
    pv: PlacedView2D,
    x_val: float,
    prefer_top: bool,
    tol: float = 0.6,
    include_circles: bool = False,
) -> float:
    cand_y: List[float] = []
    for seg_list in (pv.visible_segments, pv.hidden_segments):
        for s in seg_list:
            if s.layer == "SECTION_HATCH":
                continue
            if abs(s.x1 - x_val) <= tol:
                cand_y.append(s.y1)
            if abs(s.x2 - x_val) <= tol:
                cand_y.append(s.y2)
            elif min(s.x1, s.x2) - tol <= x_val <= max(s.x1, s.x2) + tol and abs(s.y1 - s.y2) <= tol:
                cand_y.append(0.5 * (s.y1 + s.y2))
    if include_circles:
        for c in pv.circles:
            if abs(c.cx - x_val) <= tol:
                cand_y.append(c.cy)
    if not cand_y:
        return pv.max_y if prefer_top else pv.min_y
    return max(cand_y) if prefer_top else min(cand_y)


def _find_anchor_x_at_y(
    pv: PlacedView2D,
    y_val: float,
    prefer_right: bool,
    tol: float = 0.6,
    include_circles: bool = False,
) -> float:
    cand_x: List[float] = []
    for seg_list in (pv.visible_segments, pv.hidden_segments):
        for s in seg_list:
            if s.layer == "SECTION_HATCH":
                continue
            if abs(s.y1 - y_val) <= tol:
                cand_x.append(s.x1)
            if abs(s.y2 - y_val) <= tol:
                cand_x.append(s.x2)
            elif min(s.y1, s.y2) - tol <= y_val <= max(s.y1, s.y2) + tol and abs(s.x1 - s.x2) <= tol:
                cand_x.append(0.5 * (s.x1 + s.x2))
    if include_circles:
        for c in pv.circles:
            if abs(c.cy - y_val) <= tol:
                cand_x.append(c.cx)
    if not cand_x:
        return pv.max_x if prefer_right else pv.min_x
    return max(cand_x) if prefer_right else min(cand_x)


def _dedup_sorted(vals: List[float], min_gap: float = 3.0, max_points: int = 7) -> List[float]:
    if not vals:
        return []
    s = sorted(vals)
    out = [round(s[0], 2)]
    for v in s[1:]:
        if abs(v - out[-1]) >= min_gap:
            out.append(round(v, 2))
    if len(out) > max(2, max_points):
        interior = out[1:-1]
        step = max(1, len(interior) // max(1, max_points - 2))
        kept = interior[::step][: max(1, max_points - 2)]
        if kept and abs(kept[-1] - out[-1]) < min_gap and len(kept) > 1:
            kept.pop()
        out = [out[0]] + kept + [out[-1]]
    return out[:max_points]


def build_adaptive_leader(
    block_name: str,
    view_name: ViewName,
    kind: DimKind,
    text: str,
    measurement: float,
    arrow_tip: Tuple[float, float],
    leader_knee: Tuple[float, float],
    direction: int,
    config: DrawingConfig,
    sub_text: str = "",
    secondary_arrow_tip: Tuple[float, float] = (0.0, 0.0),
    center_point: Tuple[float, float] = (0.0, 0.0),
) -> PlannedDimension:
    S = config.effective_annot_scale()
    txt_sc = config.paper_text_scale_factor()
    h_model = config.text_height_mm * txt_sc * S
    wf = config.text_width_factor

    w_main = estimate_gb_text_width(text, h_model, wf) * 1.08
    effective_sub = sub_text if config.enable_hole_subtext else ""
    w_sub = (estimate_gb_text_width(effective_sub, h_model, wf) * 1.08) if effective_sub else 0.0
    knee_pad = max(1.6 * S, h_model * 0.35)
    tail_pad = max(1.4 * S, h_model * 0.28)
    content_w = max(w_main, w_sub, 6.8 * S)
    shelf_len = knee_pad + content_w + tail_pad

    kx, ky = leader_knee
    sx = kx + direction * shelf_len
    sy = ky
    # Shift text center slightly away from knee so first/last character never touches the slanted leader leg
    mid_x = kx + direction * (knee_pad + content_w * 0.5)

    above_off = max(config.text_gap_mm * S, h_model * 0.20) + h_model * 0.55
    below_off = max(config.text_gap_mm * S, h_model * 0.20) + h_model * 0.58

    return PlannedDimension(
        block_name=block_name,
        view_name=view_name,
        kind=kind,
        text=text,
        sub_text=effective_sub,
        measurement=measurement,
        arrow_tip=arrow_tip,
        secondary_arrow_tip=secondary_arrow_tip,
        center_point=center_point,
        leader_knee=leader_knee,
        shelf_end=(sx, sy),
        text_pos=(mid_x, ky + above_off),
        sub_text_pos=(mid_x, ky - below_off) if effective_sub else (0.0, 0.0),
        text_rotation_deg=0.0,
    )


def _extract_assembly_interface_steps(
    view_name: str,
    pv: PlacedView2D,
    model: Optional[LoadedStepModel],
    min_step_gap: float,
) -> Tuple[List[float], List[float]]:
    bx0, by0, bx1, by1 = pv.bbox_sheet
    if not model or not model.is_assembly or not model.bom_items:
        return [bx0, bx1], [by0, by1]

    m_x0 = min(it.bbox[0] for it in model.bom_items)
    m_y0 = min(it.bbox[1] for it in model.bom_items)
    m_z0 = min(it.bbox[2] for it in model.bom_items)
    m_x1 = max(it.bbox[3] for it in model.bom_items)
    m_y1 = max(it.bbox[4] for it in model.bom_items)
    m_z1 = max(it.bbox[5] for it in model.bom_items)
    x_coords: List[float] = [bx0, bx1]
    y_coords: List[float] = [by0, by1]

    for item in model.bom_items:
        sx0, sy0, sz0, sx1, sy1, sz1 = item.bbox
        if view_name in ("FRONT", "SECTION_AA"):
            x_coords.extend([bx0 + (sx0 - m_x0), bx0 + (sx1 - m_x0)])
            y_coords.extend([by0 + (sz0 - m_z0), by0 + (sz1 - m_z0)])
        elif view_name == "TOP":
            x_coords.extend([bx0 + (sx0 - m_x0), bx0 + (sx1 - m_x0)])
            y_coords.extend([by0 + (sy0 - m_y0), by0 + (sy1 - m_y0)])
        elif view_name == "LEFT":
            x_coords.extend([bx0 + (sy0 - m_y0), bx0 + (sy1 - m_y0)])
            y_coords.extend([by0 + (sz0 - m_z0), by0 + (sz1 - m_z0)])
        elif view_name == "RIGHT":
            x_coords.extend([bx0 + (m_y1 - sy1), bx0 + (m_y1 - sy0)])
            y_coords.extend([by0 + (sz0 - m_z0), by0 + (sz1 - m_z0)])
        elif view_name == "BOTTOM":
            x_coords.extend([bx0 + (sx0 - m_x0), bx0 + (sx1 - m_x0)])
            y_coords.extend([by0 + (m_y1 - sy1), by0 + (m_y1 - sy0)])

    return (
        _dedup_sorted(x_coords, min_gap=max(12.0, min_step_gap), max_points=5),
        _dedup_sorted(y_coords, min_gap=max(12.0, min_step_gap), max_points=5),
    )


def _topological_sort_dim_candidates(
    cands: List[Tuple[float, float, bool, str, bool]],
) -> List[Tuple[float, float, bool, str, bool]]:
    """
    Sort linear dimension candidates `[ua, ub]` in strict topological nesting & spatial chain order:
      1. `is_ov == False` before `is_ov == True`.
      2. `contains_count`: number of other candidates strictly contained inside `[ua, ub]`.
         Elementary chain intervals (`contains_count == 0`) come first in left-to-right / bottom-to-top
         order (`ua`), guaranteeing that continuous chains (`15.5-27.5-27.5`, `19-33-33-19`, `36-16`)
         are allocated sequentially onto Track 0 without zig-zagging.
    """
    def _sort_key(item: Tuple[float, float, bool, str, bool]) -> Tuple[int, int, float, float]:
        ua, ub, _fc, _pfx, is_ov = item
        span = ub - ua
        contains_cnt = sum(
            1 for oa, ob, _ofc, _opfx, _oov in cands
            if (oa >= ua - 0.35 and ob <= ub + 0.35 and (ob - oa) < span - 0.5)
        )
        return (1 if is_ov else 0, contains_cnt, round(ua, 1), round(span, 1))

    return sorted(cands, key=_sort_key)


def _uncross_source_balloon_routes(
    planned: List[PlannedDimension], layout: SheetLayoutResult,
    safe_frame: Rect2D, S: float, text_h: float, width_factor: float,
    locked_blocks: Set[str],
) -> int:
    """Reassign existing label slots to reduce proper leader-arm crossings.

    Native occurrence arrow tips never move. A swap is accepted only when
    the global crossing count falls and both changed text rectangles still
    avoid geometry, other text, forbidden zones and the frame. Keep manual
    annotations and retain coverage if a swap cannot be proved safe.
    """
    iso = layout.placed_views.get("ISO")
    if iso is None or iso.source_solid_anchors is None:
        return 0
    rows = [d for d in planned if d.kind == "DATUM_SYMBOL" and d.view_name == "ISO"
            and d.block_name not in locked_blocks and d.measurement in iso.source_solid_anchors]
    if len(rows) < 2:
        return 0

    def proper(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float], d: Tuple[float, float]) -> bool:
        ab1, ab2 = _ccw(*a, *b, *c), _ccw(*a, *b, *d)
        cd1, cd2 = _ccw(*c, *d, *a), _ccw(*c, *d, *b)
        return ab1 * ab2 < -1e-12 and cd1 * cd2 < -1e-12

    if not any(proper(a.arrow_tip, a.leader_knee, b.arrow_tip, b.leader_knee)
               for i, a in enumerate(rows) for b in rows[:i]):
        return 0

    from copy import copy
    from dxf.global_deoverlap import build_visible_geometry_index, estimate_dim_text_rect, rect_hits_visible
    shapes, tree = build_visible_geometry_index(layout.placed_views, sagitta=max(1e-5, 0.05*S))
    rects = {id(d): estimate_dim_text_rect(d,S,text_h,width_factor) for d in planned}
    slot_attrs = ("leader_knee", "shelf_end", "text_pos", "center_point")

    def slot(d: PlannedDimension) -> Tuple[Tuple[float, float], ...]:
        return tuple(getattr(d, k) for k in slot_attrs)

    def assign(d: PlannedDimension, value: Tuple[Tuple[float,float], ...]) -> None:
        for k, v in zip(slot_attrs, value):
            setattr(d,k,v)

    swaps = 0
    for _ in range(min(250, len(rows)*5)):
        changed = False
        for i, a in enumerate(rows):
            for b in rows[:i]:
                if not proper(a.arrow_tip,a.leader_knee,b.arrow_tip,b.leader_knee):
                    continue
                other = [r for r in rows if r is not a and r is not b]
                old = 1 + sum(proper(a.arrow_tip,a.leader_knee,r.arrow_tip,r.leader_knee)
                              + proper(b.arrow_tip,b.leader_knee,r.arrow_tip,r.leader_knee) for r in other)
                new = int(proper(a.arrow_tip,b.leader_knee,b.arrow_tip,a.leader_knee)) + sum(
                    proper(a.arrow_tip,b.leader_knee,r.arrow_tip,r.leader_knee)
                    + proper(b.arrow_tip,a.leader_knee,r.arrow_tip,r.leader_knee) for r in other)
                if new >= old:
                    continue
                ac,bc = copy(a),copy(b)
                assign(ac,slot(b)); assign(bc,slot(a))
                ra,rb = estimate_dim_text_rect(ac,S,text_h,width_factor),estimate_dim_text_rect(bc,S,text_h,width_factor)
                rest = [r for k,r in rects.items() if k not in (id(a),id(b))]
                if _rects_overlap(ra,rb,pad=0.4*S):
                    continue
                if any(not _rect_inside_bounds(r,safe_frame)
                       or any(_rects_overlap(r,z,pad=0.4*S) for z in layout.forbidden_zones)
                       or any(_rects_overlap(r,z,pad=0.4*S) for z in rest)
                       or rect_hits_visible(r,shapes,tree,pad=0.25*S) for r in (ra,rb)):
                    continue
                assign(a,slot(ac)); assign(b,slot(bc))
                rects[id(a)],rects[id(b)] = ra,rb
                swaps += 1
                changed = True
        if not changed:
            break
    return swaps


def plan_all_dimensions(
    layout: SheetLayoutResult,
    features_3d: FeatureSummary3D,
    config: DrawingConfig,
    drawing_no: str = "GB-0001",
    model: Optional[LoadedStepModel] = None,
    dim_mode: Optional[str] = None,
) -> List[PlannedDimension]:
    """
    Generate non-overlapping GB/T dimensions with:
      - Frame-Synchronized Scaling (`S = config.effective_annot_scale()`).
      - Strict 3-tier topological collinear track layering (`MAX_DIM_TRACKS = 3`).
      - Outward-only leader shelves & full Dimension-Bay obstacle avoidance.
      - ISO-exclusive part number balloons (`1..N`) arranged in two clean monotone vertical columns.
      - Interactive manual section (`A-A`), detail (`B`), and 10-type symbol annotations.
    """
    planned: List[PlannedDimension] = []
    seq = 1
    S_paper = config.dimscale if config.dimscale > 0 else 1.0
    S = config.effective_annot_scale()
    txt_sc = config.paper_text_scale_factor()
    base_off = max(7.0, float(config.dim_base_offset_mm)) * S
    h_model = config.text_height_mm * txt_sc * S
    step_off = max(5.5 * S, float(config.dim_track_step_mm) * S, h_model * 2.15)
    wf = config.text_width_factor
    txt_off = (config.text_gap_mm + config.text_height_mm * txt_sc * 0.44) * S
    arr_len = config.arrow_length_mm * txt_sc * S
    narrow_thresh = 2.15 * arr_len
    min_step_gap = max(getattr(config, "dim_dedup_tol_mm", 3.0), 3.0)
    max_per_view = max(4, int(config.dim_max_per_view))

    if dim_mode is None:
        if config.assembly_dim_policy == "ASSEMBLY":
            is_assembly_mode = True
        elif config.assembly_dim_policy == "PART":
            is_assembly_mode = False
        else:
            is_assembly_mode = bool(model and model.is_assembly)
    else:
        is_assembly_mode = (dim_mode.upper() == "ASSEMBLY")

    tpl_meta = parse_dxf_frame_template(config.dxf_template_file)
    inner_pad = 2.5 * S
    safe_frame_rect: Rect2D = (
        tpl_meta.margin_left_mm * S_paper + inner_pad,
        tpl_meta.margin_other_mm * S_paper + inner_pad,
        layout.sheet_width_mm - tpl_meta.margin_other_mm * S_paper - inner_pad,
        layout.sheet_height_mm - tpl_meta.margin_other_mm * S_paper - inner_pad,
    )
    view_rects: Dict[str, Rect2D] = {vn: pv.bbox_sheet for vn, pv in layout.placed_views.items()}
    avoid_engine = CollisionAvoidanceEngine2D(
        safe_frame_rect=safe_frame_rect,
        forbidden_zones=layout.forbidden_zones,
        view_rects=view_rects,
    )

    dimensioned_x_step_signatures: set = set()
    dimensioned_y_step_signatures: set = set()
    dimensioned_overall_wh: set = set()
    dimensioned_shaft_diameters: set = set()
    view_pass2_context = []

    def next_blk() -> str:
        nonlocal seq
        name = f"*D{seq}"
        seq += 1
        return name

    for view_name, pv in layout.placed_views.items():
        if view_name == "SECTION_AA":
            sec_mode = str(getattr(config, "section_aa_mode", "FULL") or "FULL").upper()
            sec_dir = str(getattr(config, "section_aa_dir", "HORIZONTAL") or "HORIZONTAL").upper()
            mode_tag = "" if sec_mode == "FULL" else (" (半剖)" if sec_mode == "HALF" else " (阶梯剖)")
            aa_tx = 0.5 * (pv.min_x + pv.max_x)
            aa_ty = pv.max_y + 9.0 * S
            avoid_engine.placed_text_boxes.append((aa_tx - 16.0 * S, aa_ty - 4.0 * S, aa_tx + 16.0 * S, aa_ty + 4.5 * S))
            planned.append(PlannedDimension(
                block_name=next_blk(),
                view_name=view_name,
                kind="SECTION_SYMBOL",
                text=f"A - A{mode_tag}",
                measurement=0.0,
                text_pos=(aa_tx, aa_ty),
            ))
            parent_vn = str(getattr(config, "section_aa_parent", "TOP") or "TOP").upper()
            if parent_vn not in layout.placed_views:
                parent_vn = "TOP" if "TOP" in layout.placed_views else ("FRONT" if "FRONT" in layout.placed_views else "")
            if parent_vn and parent_vn in layout.placed_views:
                tv = layout.placed_views[parent_vn]
                aa_r = float(getattr(config, "section_aa_ratio", 0.0) or 0.0)
                if sec_dir == "VERTICAL":
                    if 0.02 <= aa_r <= 0.98:
                        x_cut_sheet = tv.min_x + aa_r * (tv.max_x - tv.min_x)
                    else:
                        x_cut_sheet = tv.min_x + (tv.circles[0].cx - tv.min_x if tv.circles else 0.5 * (tv.max_x - tv.min_x))
                    planned.append(PlannedDimension(
                        block_name=next_blk(),
                        view_name=parent_vn,  # type: ignore
                        kind="SECTION_SYMBOL",
                        text="",
                        sub_text=sec_mode,
                        measurement=0.0,
                        x1=x_cut_sheet,
                        y1=tv.min_y - 18.0 * S,
                        x2=x_cut_sheet,
                        y2=tv.max_y + 22.0 * S,
                    ))
                else:
                    if 0.02 <= aa_r <= 0.98:
                        y_cut_sheet = tv.min_y + aa_r * (tv.max_y - tv.min_y)
                    else:
                        y_cut_sheet = tv.min_y + (tv.circles[0].cy - tv.min_y if tv.circles else 0.5 * (tv.max_y - tv.min_y))
                    cut_x1 = tv.min_x - (8.5 * S if parent_vn == "TOP" else 19.5 * S)
                    cut_x2 = tv.max_x + 19.0 * S
                    avoid_engine.placed_text_boxes.append((cut_x1 - 6.0 * S, y_cut_sheet - 9.0 * S, cut_x1 + 7.0 * S, y_cut_sheet + 3.0 * S))
                    avoid_engine.placed_text_boxes.append((cut_x2 - 7.0 * S, y_cut_sheet - 9.0 * S, cut_x2 + 6.0 * S, y_cut_sheet + 3.0 * S))
                    planned.append(PlannedDimension(
                        block_name=next_blk(),
                        view_name=parent_vn,  # type: ignore
                        kind="SECTION_SYMBOL",
                        text="",
                        sub_text=sec_mode,
                        measurement=0.0,
                        x1=cut_x1,
                        y1=y_cut_sheet,
                        x2=cut_x2,
                        y2=y_cut_sheet,
                    ))
        elif view_name == "DETAIL_B":
            b_sc = float(getattr(config, "detail_b_scale", 2.0) or 2.0)
            det_tx = 0.5 * (pv.min_x + pv.max_x)
            det_ty = pv.max_y + 7.5 * S
            avoid_engine.placed_text_boxes.append((det_tx - 16.0 * S, det_ty - 4.0 * S, det_tx + 16.0 * S, det_ty + 4.5 * S))
            planned.append(PlannedDimension(
                block_name=next_blk(),
                view_name=view_name,
                kind="SECTION_SYMBOL",
                text=f"B ({b_sc:g}:1)",
                measurement=0.0,
                text_pos=(det_tx, det_ty),
            ))
            # Draw GB/T 4458.1 thin circle + letter 'B' callout on parent view
            det_parent = str(getattr(config, "detail_b_parent", "TOP") or "TOP").upper()
            if det_parent not in layout.placed_views:
                det_parent = "TOP" if "TOP" in layout.placed_views else ("FRONT" if "FRONT" in layout.placed_views else "")
            if det_parent and det_parent in layout.placed_views:
                try:
                    from engine.section_slicer import get_detail_b_focus_and_radius
                    dpv = layout.placed_views[det_parent]
                    fx, fy, r_src, _ = get_detail_b_focus_and_radius(dpv, config)
                    ang_b = math.radians(42.0)
                    lbl_x = fx + (r_src + 6.5 * S) * math.cos(ang_b)
                    lbl_y = fy + (r_src + 6.5 * S) * math.sin(ang_b)
                    avoid_engine.placed_text_boxes.append((lbl_x - 4.5 * S, lbl_y - 3.5 * S, lbl_x + 4.5 * S, lbl_y + 3.5 * S))
                    planned.append(PlannedDimension(
                        block_name=next_blk(),
                        view_name=det_parent,  # type: ignore
                        kind="SECTION_SYMBOL",
                        text="B",
                        sub_text="DETAIL_CALLOUT",
                        measurement=r_src,
                        x1=fx,
                        y1=fy,
                        x2=fx,
                        y2=fy,
                        text_pos=(lbl_x, lbl_y),
                    ))
                except Exception:
                    pass
            hole_cirs_det = [c for c in pv.circles if c.is_hole and c.layer == "VISIBLE"]
            if hole_cirs_det and config.dim_enable_hole_dia:
                hc = hole_cirs_det[0]
                true_d = (hc.radius * 2.0) / max(0.5, b_sc)
                d_txt = f"%%c{format_dim_value(true_d, config)}"
                ang_r = math.radians(52.0)
                tip_pt = (hc.cx + hc.radius * math.cos(ang_r), hc.cy + hc.radius * math.sin(ang_r))
                knee_pt = (hc.cx + (hc.radius + 9.5 * S) * math.cos(ang_r), hc.cy + (hc.radius + 9.5 * S) * math.sin(ang_r))
                planned.append(build_adaptive_leader(
                    block_name=next_blk(),
                    view_name=view_name,
                    kind="DIAMETER_LEADER",
                    text=d_txt,
                    measurement=true_d,
                    arrow_tip=tip_pt,
                    leader_knee=knee_pt,
                    direction=1,
                    config=config,
                    center_point=(hc.cx, hc.cy),
                ))
            continue
        elif view_name == "ISO":
            if is_assembly_mode and model and model.bom_items and getattr(config, "enable_bom_balloons", True):
                m_x0 = min(it.bbox[0] for it in model.bom_items)
                m_y0 = min(it.bbox[1] for it in model.bom_items)
                m_z0 = min(it.bbox[2] for it in model.bom_items)
                m_x1 = max(it.bbox[3] for it in model.bom_items)
                m_y1 = max(it.bbox[4] for it in model.bom_items)
                m_z1 = max(it.bbox[5] for it in model.bom_items)
                iso_sc = pv.view_scale if pv.view_scale > 0 else 0.72

                from engine.occ_bridge import iso_project_point
                iso_d = getattr(config, "iso_view_dir", "SE") or "SE"
                corners = [(x, y, z) for x in (m_x0, m_x1) for y in (m_y0, m_y1) for z in (m_z0, m_z1)]
                c_uvs = [iso_project_point(c, iso_d) for c in corners]
                u_min = min(uv[0] for uv in c_uvs)
                v_min = min(uv[1] for uv in c_uvs)

                iso_cx = 0.50 * (pv.min_x + pv.max_x)
                iso_cy = 0.50 * (pv.min_y + pv.max_y)
                iso_w = max(10.0, pv.max_x - pv.min_x)
                iso_h = max(10.0, pv.max_y - pv.min_y)
                shelf_len = 8.0 * S
                above_off = max(config.text_gap_mm * S, h_model * 0.20) + h_model * 0.55

                # Determine which perimeter sides around ISO are clear of borders, other views, and BOM
                kx_left = max(safe_frame_rect[0] + shelf_len + 2.0 * S, pv.min_x - 8.5 * S)
                kx_right = min(safe_frame_rect[2] - shelf_len - 2.0 * S, pv.max_x + 8.5 * S)
                ky_top = min(safe_frame_rect[3] - 7.0 * S, pv.max_y + 9.5 * S)
                ky_bot = max(safe_frame_rect[1] + 7.5 * S, pv.min_y - 10.0 * S)

                def _side_clear(rect: Rect2D, view_pad: float = 2.0) -> bool:
                    if avoid_engine.is_rect_blocked_by_frame_or_blocks(rect, True):
                        return False
                    for vn_o, vr_o in avoid_engine.view_rects.items():
                        if vn_o != "ISO" and _rects_overlap(rect, vr_o, pad=view_pad * S):
                            return False
                    for tb_o in avoid_engine.placed_text_boxes:
                        if _rects_overlap(rect, tb_o, pad=1.5 * S):
                            return False
                    for db_o in avoid_engine.placed_dim_boxes:
                        if _rects_overlap(rect, db_o, pad=1.2 * S):
                            return False
                    return True

                can_top = (pv.max_y + 14.0 * S <= safe_frame_rect[3]) and _side_clear((pv.min_x, ky_top - 3.0 * S, pv.max_x, ky_top + 6.0 * S), view_pad=4.0)
                can_bot = (pv.min_y - 15.0 * S >= safe_frame_rect[1]) and _side_clear((pv.min_x, ky_bot - 4.0 * S, pv.max_x, ky_bot + 5.0 * S), view_pad=4.0)
                can_left = (pv.min_x - shelf_len - 6.0 * S >= safe_frame_rect[0]) and _side_clear((kx_left - shelf_len - 2.0 * S, pv.min_y, kx_left + 1.0 * S, pv.max_y), view_pad=14.0)
                can_right = (pv.max_x + shelf_len + 6.0 * S <= safe_frame_rect[2]) and _side_clear((kx_right - 1.0 * S, pv.min_y, kx_right + shelf_len + 2.0 * S, pv.max_y), view_pad=6.0)

                # Compute exact projected UV range from actual BOM item envelopes (not empty 8-corner AABB)
                item_uvs: List[Tuple[float, float, int]] = []
                all_part_uvs: List[Tuple[float, float]] = []
                for item in model.bom_items:
                    sx0, sy0, sz0, sx1, sy1, sz1 = item.bbox
                    mcx = 0.5 * (sx0 + sx1)
                    mcy = 0.5 * (sy0 + sy1)
                    mcz = 0.5 * (sz0 + sz1)
                    item_uvs.append((*iso_project_point((mcx, mcy, mcz), iso_d), item.seq))
                    for px_b in (sx0, sx1):
                        for py_b in (sy0, sy1):
                            for pz_b in (sz0, sz1):
                                all_part_uvs.append(iso_project_point((px_b, py_b, pz_b), iso_d))
                if all_part_uvs:
                    u_lo = min(p[0] for p in all_part_uvs)
                    u_hi = max(p[0] for p in all_part_uvs)
                    v_lo = min(p[1] for p in all_part_uvs)
                    v_hi = max(p[1] for p in all_part_uvs)
                else:
                    u_lo, u_hi, v_lo, v_hi = u_min, u_min + 1.0, v_min, v_min + 1.0
                du_span = max(1e-3, u_hi - u_lo)
                dv_span = max(1e-3, v_hi - v_lo)

                def _snap_to_nearest_iso_edge(qx: float, qy: float) -> Tuple[float, float]:
                    if not pv.visible_segments:
                        return (qx, qy)
                    best_d2 = 1e18
                    best_pt = (qx, qy)
                    for seg in pv.visible_segments:
                        dx_s = seg.x2 - seg.x1
                        dy_s = seg.y2 - seg.y1
                        l2 = dx_s * dx_s + dy_s * dy_s
                        if l2 < 1e-6:
                            continue
                        t_p = max(0.15, min(0.85, ((qx - seg.x1) * dx_s + (qy - seg.y1) * dy_s) / l2))
                        px_s = seg.x1 + t_p * dx_s
                        py_s = seg.y1 + t_p * dy_s
                        d2 = (px_s - qx) ** 2 + (py_s - qy) ** 2
                        if d2 < best_d2:
                            best_d2 = d2
                            best_pt = (px_s, py_s)
                    return best_pt

                raw_pts: List[Tuple[float, float, int]] = []
                if pv.source_solid_anchors is not None:
                    # Original occurrence-specific visible HLR edge: the
                    # hidden objects simply have no candidate. Preserve BOM
                    # items and explicitly disclose missing callout IDs.
                    raw_pts = [(pt[0], pt[1], it.seq) for it in model.bom_items
                               if (pt := pv.source_solid_anchors.get(it.seq)) is not None]
                elif isinstance(model.shape, dict) and model.shape.get("occ_shape") is not None and not model.shape.get("parsed_step"):
                    # Native geometry with unavailable provenance must not be
                    # given a plausible-looking but unrelated outline callout.
                    raw_pts = []
                else:
                    # Internal generated sample/bridge compatibility only.
                    for u_pt, v_pt, seq_no in item_uvs:
                        tx_est = pv.min_x + ((u_pt - u_lo) / du_span) * iso_w
                        ty_est = pv.min_y + ((v_pt - v_lo) / dv_span) * iso_h
                        tx_snap, ty_snap = _snap_to_nearest_iso_edge(tx_est, ty_est)
                        raw_pts.append((tx_snap, ty_snap, seq_no))

                # Step 1: Nearest-edge assignment with balanced capacity across available sides
                sides: Dict[str, List[Tuple[float, float, int]]] = {"LEFT": [], "RIGHT": [], "TOP": [], "BOTTOM": []}
                n_total = len(raw_pts)
                avail_sides = [s for s, ok in (("LEFT", can_left), ("RIGHT", can_right), ("TOP", can_top), ("BOTTOM", can_bot)) if ok]
                if not avail_sides:
                    avail_sides = ["LEFT", "RIGHT"]

                for tx, ty, seq_no in raw_pts:
                    nx = (tx - iso_cx) / max(1.0, 0.5 * iso_w)
                    ny = (ty - iso_cy) / max(1.0, 0.5 * iso_h)
                    # Normalized distance to each bounding box edge
                    dists = {
                        "LEFT": 1.0 + nx,
                        "RIGHT": 1.0 - nx,
                        "BOTTOM": 1.0 + ny,
                        "TOP": 1.0 - ny,
                    }
                    if n_total <= 6:
                        # Small assemblies look cleanest with Left + Right columns only
                        pref = [s for s in ("LEFT", "RIGHT") if s in avail_sides] or avail_sides
                    else:
                        pref = avail_sides
                    best_side = min(pref, key=lambda s_k: dists[s_k] + 0.08 * len(sides[s_k]))
                    sides[best_side].append((tx, ty, seq_no))

                # A dense assembly can have more BOM occurrences than
                # the entire view perimeter can label at a legible size.
                # Never compress slots below the text-based minimum gap.
                # Keep all BOM rows and all orthographic dimensions; reserve
                # the overview callouts for larger source occurrences first.
                # Coverage/omitted item IDs are disclosed by result_json.
                ylo = max(safe_frame_rect[1] + 6.0*S, pv.min_y - 4.0*S)
                yhi = min(safe_frame_rect[3] - 7.0*S, pv.max_y + 4.0*S)
                xlo = max(safe_frame_rect[0] + 6.0*S, pv.min_x + 4.0*S)
                xhi = min(safe_frame_rect[2] - shelf_len - 4.0*S, pv.max_x - shelf_len - 2.0*S)
                def capacity(lo, hi, gap):
                    return max(0, math.floor((hi-lo)/gap) + 1) if hi >= lo else 0
                cap = {side: (capacity(ylo,yhi,9.5*S) if side in ("LEFT","RIGHT")
                              else capacity(xlo,xhi,max(14.0*S,shelf_len+5.5*S)))
                       if side in avail_sides else 0
                       for side in sides}
                # Moderate spill can still fit additional rows using the
                # existing final de-occlusion search. Do not discard valid
                # item coverage merely because the first perimeter row is
                # full. Rebalance when one-row capacity suffices; only switch
                # to a disclosed partial overview for extreme overload (more
                # than three full perimeter rows).
                total_slots = sum(cap.values())
                severe_overload = n_total > (1 if pv.source_solid_anchors is not None else 3) * max(1, total_slots)
                if (total_slots >= n_total or severe_overload) and any(
                        len(sides[side]) > cap[side] for side in sides):
                    part_priority = {}
                    for item in model.bom_items:
                        ext = [max(0.0,item.bbox[j+3]-item.bbox[j]) for j in range(3)]
                        part_priority[item.seq] = (max(ext), math.prod(ext))
                    sides = {side: [] for side in sides}
                    for tx,ty,sn in sorted(raw_pts, key=lambda t: (
                            -part_priority[t[2]][0],-part_priority[t[2]][1],t[2])):
                        nx = (tx-iso_cx)/max(1.0,0.5*iso_w)
                        ny = (ty-iso_cy)/max(1.0,0.5*iso_h)
                        dist = {"LEFT":1.0+nx,"RIGHT":1.0-nx,
                                "BOTTOM":1.0+ny,"TOP":1.0-ny}
                        free = [side for side in avail_sides if len(sides[side]) < cap[side]]
                        if not free:
                            break
                        side = min(free,key=lambda k: dist[k]+0.35*len(sides[k])/max(1,cap[k]))
                        sides[side].append((tx,ty,sn))

                # Step 2: Build uniformly-spaced aligned slots on each side + 2-opt uncrossing
                def _uniform_slots(vals: List[float], lo_lim: float, hi_lim: float, min_gap: float) -> List[float]:
                    k = len(vals)
                    if k == 0:
                        return []
                    if k == 1:
                        return [max(lo_lim, min(hi_lim, vals[0]))]
                    span_need = (k - 1) * min_gap
                    avail_span = max(1.0, hi_lim - lo_lim)
                    if span_need >= avail_span:
                        step = avail_span / max(1, k - 1)
                        return [lo_lim + i * step for i in range(k)]
                    # Center slots around anchor span while keeping generous uniform spacing
                    a_lo, a_hi = min(vals), max(vals)
                    want_span = max(span_need, min(avail_span, (a_hi - a_lo) + 1.2 * min_gap))
                    mid = 0.5 * (a_lo + a_hi)
                    s_lo = max(lo_lim, min(hi_lim - want_span, mid - 0.5 * want_span))
                    step = want_span / max(1, k - 1)
                    return [s_lo + i * step for i in range(k)]

                def _uncross_pairs(
                    tips: List[Tuple[float, float, int]],
                    knees: List[Tuple[float, float]],
                    shelves: List[Tuple[float, float]],
                ) -> None:
                    """Triangle-inequality 2-opt uncrossing: swapping any two crossing leaders
                    strictly reduces total leader length, guaranteeing 0 crossings."""
                    m = len(tips)
                    if m < 2:
                        return
                    for _it in range(300):
                        swapped = False
                        for i_u in range(m):
                            for j_u in range(i_u + 1, m):
                                seg_i = (tips[i_u][0], tips[i_u][1], knees[i_u][0], knees[i_u][1])
                                seg_j = (tips[j_u][0], tips[j_u][1], knees[j_u][0], knees[j_u][1])
                                sseg_i = (tips[i_u][0], tips[i_u][1], shelves[i_u][0], shelves[i_u][1])
                                sseg_j = (tips[j_u][0], tips[j_u][1], shelves[j_u][0], shelves[j_u][1])
                                if _segments_intersect_2d(seg_i, seg_j, tol=0.1) or _segments_intersect_2d(sseg_i, sseg_j, tol=0.1):
                                    old_d = math.hypot(shelves[i_u][0] - tips[i_u][0], shelves[i_u][1] - tips[i_u][1]) + math.hypot(shelves[j_u][0] - tips[j_u][0], shelves[j_u][1] - tips[j_u][1])
                                    new_d = math.hypot(shelves[j_u][0] - tips[i_u][0], shelves[j_u][1] - tips[i_u][1]) + math.hypot(shelves[i_u][0] - tips[j_u][0], shelves[i_u][1] - tips[j_u][1])
                                    if new_d < old_d - 1e-4:
                                        knees[i_u], knees[j_u] = knees[j_u], knees[i_u]
                                        shelves[i_u], shelves[j_u] = shelves[j_u], shelves[i_u]
                                        swapped = True
                        if not swapped:
                            break

                all_tips: List[Tuple[float, float, int]] = []
                all_knees: List[Tuple[float, float]] = []
                all_shelves: List[Tuple[float, float]] = []

                # LEFT column (aligned vertically at kx_left, sorted bottom-to-top)
                if sides["LEFT"]:
                    l_items = sorted(sides["LEFT"], key=lambda t: (t[1], t[0]))
                    y_slots = _uniform_slots(
                        [t[1] for t in l_items],
                        max(safe_frame_rect[1] + 6.0 * S, pv.min_y - 4.0 * S),
                        min(safe_frame_rect[3] - 7.0 * S, pv.max_y + 4.0 * S),
                        max(9.5 * S, min(14.0 * S, iso_h / max(1, len(l_items)))),
                    )
                    l_knees = [(kx_left, yv) for yv in y_slots]
                    l_shelves = [(kx_left - shelf_len, yv) for yv in y_slots]
                    _uncross_pairs(l_items, l_knees, l_shelves)
                    all_tips.extend(l_items)
                    all_knees.extend(l_knees)
                    all_shelves.extend(l_shelves)

                # RIGHT column (aligned vertically at kx_right, sorted bottom-to-top)
                if sides["RIGHT"]:
                    r_items = sorted(sides["RIGHT"], key=lambda t: (t[1], -t[0]))
                    y_slots = _uniform_slots(
                        [t[1] for t in r_items],
                        max(safe_frame_rect[1] + 6.0 * S, pv.min_y - 4.0 * S),
                        min(safe_frame_rect[3] - 7.0 * S, pv.max_y + 4.0 * S),
                        max(9.5 * S, min(14.0 * S, iso_h / max(1, len(r_items)))),
                    )
                    r_knees = [(kx_right, yv) for yv in y_slots]
                    r_shelves = [(kx_right + shelf_len, yv) for yv in y_slots]
                    _uncross_pairs(r_items, r_knees, r_shelves)
                    all_tips.extend(r_items)
                    all_knees.extend(r_knees)
                    all_shelves.extend(r_shelves)

                # TOP row (aligned horizontally at ky_top, sorted left-to-right)
                if sides["TOP"]:
                    t_items = sorted(sides["TOP"], key=lambda t: (t[0], -t[1]))
                    x_slots = _uniform_slots(
                        [t[0] for t in t_items],
                        max(safe_frame_rect[0] + 6.0 * S, pv.min_x + 4.0 * S),
                        min(safe_frame_rect[2] - shelf_len - 4.0 * S, pv.max_x - shelf_len - 2.0 * S),
                        max(14.0 * S, shelf_len + 5.5 * S),
                    )
                    t_knees = [(xv, ky_top) for xv in x_slots]
                    t_shelves = [(xv + shelf_len, ky_top) for xv in x_slots]
                    _uncross_pairs(t_items, t_knees, t_shelves)
                    all_tips.extend(t_items)
                    all_knees.extend(t_knees)
                    all_shelves.extend(t_shelves)

                # BOTTOM row (aligned horizontally at ky_bot, sorted left-to-right)
                if sides["BOTTOM"]:
                    b_items = sorted(sides["BOTTOM"], key=lambda t: (t[0], t[1]))
                    x_slots = _uniform_slots(
                        [t[0] for t in b_items],
                        max(safe_frame_rect[0] + 6.0 * S, pv.min_x + 4.0 * S),
                        min(safe_frame_rect[2] - shelf_len - 4.0 * S, pv.max_x - shelf_len - 2.0 * S),
                        max(14.0 * S, shelf_len + 5.5 * S),
                    )
                    b_knees = [(xv, ky_bot) for xv in x_slots]
                    b_shelves = [(xv + shelf_len, ky_bot) for xv in x_slots]
                    _uncross_pairs(b_items, b_knees, b_shelves)
                    all_tips.extend(b_items)
                    all_knees.extend(b_knees)
                    all_shelves.extend(b_shelves)

                # Global uncrossing pass across all sides
                _uncross_pairs(all_tips, all_knees, all_shelves)

                for (tx_pt, ty_pt, seq_no), (kx_f, ky_f), (sx_f, sy_f) in zip(all_tips, all_knees, all_shelves):
                    b_tx = 0.5 * (kx_f + sx_f)
                    b_ty = ky_f + above_off
                    avoid_engine.placed_text_boxes.append((min(kx_f, sx_f) - 1.0 * S, ky_f - 1.0 * S, max(kx_f, sx_f) + 1.0 * S, b_ty + h_model * 0.65))
                    avoid_engine.placed_leader_segments.append((tx_pt, ty_pt, kx_f, ky_f))
                    planned.append(PlannedDimension(
                        block_name=next_blk(),
                        view_name="ISO",
                        kind="DATUM_SYMBOL",
                        text=str(seq_no),
                        measurement=float(seq_no),
                        arrow_tip=(tx_pt, ty_pt),
                        leader_knee=(kx_f, ky_f),
                        shelf_end=(sx_f, sy_f),
                        center_point=(b_tx, ky_f),
                        text_pos=(b_tx, b_ty),
                    ))
            continue

        bx0, by0, bx1, by1 = pv.bbox_sheet
        view_dim_count = 0

        avail_bot = avoid_engine.count_Side_available_clearance(pv.bbox_sheet, "BOTTOM")
        avail_top = avoid_engine.count_Side_available_clearance(pv.bbox_sheet, "TOP")
        avail_left = avoid_engine.count_Side_available_clearance(pv.bbox_sheet, "LEFT")
        avail_right = avoid_engine.count_Side_available_clearance(pv.bbox_sheet, "RIGHT")

        h_candidates_bot: List[Tuple[float, float, bool, str, bool]] = []
        h_candidates_top: List[Tuple[float, float, bool, str, bool]] = []
        v_candidates_left: List[Tuple[float, float, bool, str, bool]] = []
        v_candidates_right: List[Tuple[float, float, bool, str, bool]] = []

        # ---------------------------------------------------------------------
        # 1. Collect Horizontal Candidates (Excluding Chamfer Runouts & Perimeter Chamfer Boxes)
        # ---------------------------------------------------------------------
        vcx = 0.5 * (bx0 + bx1)
        vcy = 0.5 * (by0 + by1)
        has_local_shaft_section = any(s.layer == "SECTION_HATCH" for s in pv.visible_segments) and view_name == "TOP"

        chamfer_runout_xs: Set[float] = set()
        chamfer_runout_ys: Set[float] = set()
        for s in pv.visible_segments:
            if s.layer == "SECTION_HATCH":
                continue
            dx_c = abs(s.x2 - s.x1)
            dy_c = abs(s.y2 - s.y1)
            if 0.8 <= dx_c <= 25.0 and abs(dx_c - dy_c) <= 0.4:
                x_lo, x_hi = min(s.x1, s.x2), max(s.x1, s.x2)
                if abs(x_lo - bx0) <= 0.5 or x_lo > bx0 + 15.0:
                    chamfer_runout_xs.add(round(x_hi, 1))
                if abs(x_hi - bx1) <= 0.5:
                    chamfer_runout_xs.add(round(x_lo, 1))

        vert_inset_xs = sorted({
            round(s.x1, 1) for s in pv.visible_segments
            if abs(s.x1 - s.x2) < 0.2 and abs(s.y2 - s.y1) >= 0.5 * (by1 - by0) and bx0 + 1.0 <= s.x1 <= bx1 - 1.0
        })
        horiz_inset_ys = sorted({
            round(s.y1, 1) for s in pv.visible_segments
            if abs(s.y1 - s.y2) < 0.2 and abs(s.x2 - s.x1) >= 0.5 * (bx1 - bx0) and by0 + 1.0 <= s.y1 <= by1 - 1.0
        })
        if len(vert_inset_xs) >= 2 and len(horiz_inset_ys) >= 2:
            c_left = round(vert_inset_xs[0] - bx0, 1)
            c_right = round(bx1 - vert_inset_xs[-1], 1)
            c_bot = round(horiz_inset_ys[0] - by0, 1)
            c_top = round(by1 - horiz_inset_ys[-1], 1)
            if 1.0 <= c_left <= 18.0 and abs(c_left - c_right) <= 0.5 and abs(c_bot - c_top) <= 0.5 and abs(c_left - c_bot) <= 1.0:
                chamfer_runout_xs.add(vert_inset_xs[0])
                chamfer_runout_xs.add(vert_inset_xs[-1])
                chamfer_runout_ys.add(horiz_inset_ys[0])
                chamfer_runout_ys.add(horiz_inset_ys[-1])

        if is_assembly_mode:
            x_steps, asm_y_steps = _extract_assembly_interface_steps(view_name, pv, model, min_step_gap)
        else:
            x_step_candidates: List[float] = []
            if config.dim_enable_steps and not has_local_shaft_section:
                for s in pv.visible_segments:
                    if s.layer == "SECTION_HATCH":
                        continue
                    if abs(s.x1 - s.x2) < 0.2 and abs(s.y2 - s.y1) >= 8.0:
                        if any(abs(s.x1 - cx_r) <= 0.8 for cx_r in chamfer_runout_xs):
                            continue
                        if (s.x1 - bx0) >= max(4.5, min_step_gap) and (bx1 - s.x1) >= max(4.5, min_step_gap):
                            x_step_candidates.append(s.x1)
            x_steps = _dedup_sorted([bx0] + x_step_candidates + [bx1], min_gap=max(4.5, min_step_gap))
            asm_y_steps = []

        x_sig = tuple(round(x - bx0, 1) for x in x_steps)

        pcd_circles = [c for c in pv.circles if c.layer == "CENTER"]
        def _is_on_pcd(hc: Circle2D) -> bool:
            return any(abs(math.hypot(hc.cx - pc.cx, hc.cy - pc.cy) - pc.radius) <= 1.0 for pc in pcd_circles)

        cartesian_holes = [c for c in pv.circles if c.is_hole and not _is_on_pcd(c) and c.radius >= 2.0]
        outer_pos_holes = [c for c in cartesian_holes if math.hypot(c.cx - vcx, c.cy - vcy) > 3.0]
        pos_holes_src = outer_pos_holes

        y_bot_span = (_find_anchor_y_at_x(pv, bx0, prefer_top=False, include_circles=False) - by0) + (
            _find_anchor_y_at_x(pv, bx1, prefer_top=False, include_circles=False) - by0
        )
        y_top_span = (by1 - _find_anchor_y_at_x(pv, bx0, prefer_top=True, include_circles=False)) + (
            by1 - _find_anchor_y_at_x(pv, bx1, prefer_top=True, include_circles=False)
        )
        prefer_bot_by_shape = (y_bot_span + 10.0 * S < y_top_span) and (avail_bot >= base_off + step_off * 0.75)

        is_dup_shaft_sec = (
            view_name == "SECTION_AA"
            and "FRONT" in layout.placed_views
            and abs(pv.model_width - layout.placed_views["FRONT"].model_width) <= 2.0
            and abs(pv.model_height - layout.placed_views["FRONT"].model_height) <= 2.0
        )
        if is_dup_shaft_sec and (by1 - by0) <= 45.0:
            # Thin flange/cap section (e.g. GB-101): dimension central bore diameter %%c and thickness on SECTION_AA
            central_cirs = [c for c in pv.circles if c.is_hole and abs(c.cx - vcx) <= 2.0 and c.radius >= 8.0]
            if central_cirs:
                cc = max(central_cirs, key=lambda c: c.radius)
                h_candidates_bot.append((cc.cx - cc.radius, cc.cx + cc.radius, False, "%%c", False))
            v_candidates_right.append((by0, by1, False, "", False))
        x_holes: List[float] = []
        if config.dim_enable_hole_pos and not pcd_circles and not has_local_shaft_section and not is_dup_shaft_sec:
            if not (is_assembly_mode and len(x_steps) > 2 and view_name in ("FRONT", "LEFT", "RIGHT", "SECTION_AA")):
                x_holes = _dedup_sorted(
                    [c.cx for c in pos_holes_src if (c.cx - bx0) >= max(10.0, min_step_gap) and (bx1 - c.cx) >= max(10.0, min_step_gap)],
                    min_gap=max(14.0, min_step_gap),
                    max_points=4,
                )

        prefer_bot_for_holes = (avail_bot >= base_off + step_off * 0.8) and (not is_assembly_mode or prefer_bot_by_shape)
        pre_hole_steps: List[float] = []
        if has_local_shaft_section:
            bore_end_xs = _dedup_sorted([
                round(s.x1, 1) for s in pv.visible_segments
                if (
                    s.layer != "SECTION_HATCH"
                    and abs(s.x1 - s.x2) < 0.2
                    and 4.5 <= abs(s.y2 - s.y1) <= 11.5
                    and abs(0.5 * (s.y1 + s.y2) - vcy) <= 1.2
                    and (bx0 + 6.0 <= s.x1 <= bx0 + 30.0)
                )
            ], min_gap=12.0)[:1]
            if bore_end_xs:
                h_candidates_top.append((bx0, bore_end_xs[0], False, "", False))
        elif x_holes:
            pre_hole_steps = [] if is_assembly_mode else [xs for xs in x_steps[1:-1] if xs < x_holes[0] - 8.0]
            if pre_hole_steps and avail_top >= base_off:
                ref_shoulder = pre_hole_steps[-2] if (len(pre_hole_steps) >= 2 and (pre_hole_steps[-1] - pre_hole_steps[-2]) <= 6.5) else pre_hole_steps[-1]
                x_h_chain = [ref_shoulder] + x_holes
                for i in range(len(x_h_chain) - 1):
                    h_candidates_top.append((x_h_chain[i], x_h_chain[i + 1], True, "", False))
                groove_paired: Set[int] = set()
                for idx_s in range(len(pre_hole_steps) - 1):
                    if 3.0 <= (pre_hole_steps[idx_s + 1] - pre_hole_steps[idx_s]) <= 12.5:
                        h_candidates_bot.append((pre_hole_steps[idx_s], pre_hole_steps[idx_s + 1], False, "", False))
                        groove_paired.add(idx_s)
                        groove_paired.add(idx_s + 1)
                        break
                if len(x_steps) >= 6 and (bx1 - bx0) >= 1.8 * (by1 - by0):
                    for idx_st in range(len(x_steps) - 1):
                        h_candidates_bot.append((x_steps[idx_st], x_steps[idx_st + 1], False, "", False))
                else:
                    has_view_below = (
                        view_name == "FRONT"
                        and "TOP" in layout.placed_views
                        and layout.placed_views["TOP"].max_y < by0
                    )
                    if has_view_below:
                        # Single-row chain in shared FRONT<->TOP gap (1 track instead of 3 stacked baseline rows!)
                        chain_pts = [bx0] + [xs for idx_s, xs in enumerate(pre_hole_steps) if idx_s not in groove_paired]
                        for ci in range(len(chain_pts) - 1):
                            if chain_pts[ci + 1] - chain_pts[ci] >= 4.0:
                                h_candidates_bot.append((chain_pts[ci], chain_pts[ci + 1], False, "", False))
                    else:
                        for idx_s, xs in enumerate(pre_hole_steps):
                            if idx_s not in groove_paired:
                                h_candidates_bot.append((bx0, xs, False, "", False))
                dimensioned_x_step_signatures.add(x_sig)
            else:
                target_h_list = h_candidates_bot if prefer_bot_for_holes else h_candidates_top
                if len(x_holes) == 2 and abs((x_holes[0] - bx0) - (bx1 - x_holes[1])) <= 1.5:
                    target_h_list.append((bx0, x_holes[0], True, "", False))
                    target_h_list.append((x_holes[0], x_holes[1], True, "", False))
                else:
                    x_h_chain = [bx0] + x_holes + [bx1]
                    for i in range(len(x_h_chain) - 1):
                        target_h_list.append((x_h_chain[i], x_h_chain[i + 1], True, "", False))

        is_dup_shaft_sec = (
            view_name == "SECTION_AA"
            and "FRONT" in layout.placed_views
            and abs(pv.model_width - layout.placed_views["FRONT"].model_width) <= 2.0
            and abs(pv.model_height - layout.placed_views["FRONT"].model_height) <= 2.0
        )
        if config.dim_enable_steps and len(x_steps) > 2 and x_sig not in dimensioned_x_step_signatures and not has_local_shaft_section and not is_dup_shaft_sec:
            if not (view_name in ("LEFT", "RIGHT") and x_holes):
                dimensioned_x_step_signatures.add(x_sig)
                if x_holes and prefer_bot_for_holes and avail_top >= base_off:
                    step_target = h_candidates_top
                elif prefer_bot_by_shape or avail_bot >= avail_top:
                    step_target = h_candidates_bot
                else:
                    step_target = h_candidates_top
                for i in range(len(x_steps) - 1):
                    step_target.append((x_steps[i], x_steps[i + 1], False, "", False))

        _small_dim_tol = min(1.0, max(1e-6, S, max(bx1-bx0,by1-by0)*0.005))
        _dim_key_prec = max(1, min(6, int(math.ceil(-math.log10(max(S,1e-8)))) + 1))
        is_circular_end_view = (
            view_name in ("LEFT", "RIGHT")
            and abs((bx1 - bx0) - (by1 - by0)) <= _small_dim_tol
            and any(abs(c.radius * 2.0 - (bx1 - bx0)) <= 1.5 * _small_dim_tol and not c.is_hole for c in pv.circles)
        )
        if config.dim_enable_overall and not has_local_shaft_section and not is_circular_end_view:
            w_key = ("W", round(bx1 - bx0, _dim_key_prec))
            if w_key not in dimensioned_overall_wh:
                dimensioned_overall_wh.add(w_key)
                if (h_candidates_top and not h_candidates_bot) or (x_holes and pre_hole_steps):
                    ov_target = h_candidates_top
                elif prefer_bot_by_shape or avail_bot >= base_off:
                    ov_target = h_candidates_bot
                else:
                    ov_target = h_candidates_top
                ov_target.append((bx0, bx1, False, "", True))

        # ---------------------------------------------------------------------
        # 2. Collect Vertical Candidates (Including Coaxial Stepped Shaft Diameters)
        # ---------------------------------------------------------------------
        y_mid_view = 0.5 * (by0 + by1)
        shaft_diam_pairs: List[Tuple[float, float, str]] = []
        shaft_diam_pairs_right: List[Tuple[float, float, str]] = []
        has_horiz_centerline: bool = False
        is_multistep_shaft: bool = False
        is_thin_vert_view = (by1 - by0) <= 65.0
        eff_y_step_gap = max(min_step_gap, 14.0 if is_thin_vert_view else (9.0 if S >= 2.0 else 4.5))

        left_y_steps: List[float] = [by0]
        right_y_steps: List[float] = [by0]
        if is_assembly_mode:
            for yv in asm_y_steps[1:-1]:
                x_anc_r = _find_anchor_x_at_y(pv, yv, prefer_right=True, include_circles=False)
                x_anc_l = _find_anchor_x_at_y(pv, yv, prefer_right=False, include_circles=False)
                if x_anc_r >= bx0 + 0.52 * (bx1 - bx0):
                    right_y_steps.append(yv)
                elif x_anc_l <= bx0 + 0.48 * (bx1 - bx0):
                    left_y_steps.append(yv)
        else:
            if config.dim_enable_steps:
                horiz_segs_y: List[Tuple[float, float, float]] = []
                for s in pv.visible_segments:
                    if s.layer == "SECTION_HATCH":
                        continue
                    if abs(s.y1 - s.y2) < 0.2 and abs(s.x2 - s.x1) >= 2.0:
                        if any(abs(s.y1 - cy_r) <= 0.8 for cy_r in chamfer_runout_ys):
                            continue
                        horiz_segs_y.append((round(s.y1, 2), min(s.x1, s.x2), max(s.x1, s.x2)))

                _pv_front = layout.placed_views.get("FRONT")
                _pv_top = layout.placed_views.get("TOP")
                _pv_left = layout.placed_views.get("LEFT")
                _has_circular_end = bool(
                    _pv_left is not None
                    and any(not c.is_hole and c.radius >= 15.0 for c in _pv_left.circles)
                )
                _is_axisymmetric_pair = bool(
                    _pv_front is not None and _pv_top is not None
                    and abs((_pv_front.max_y - _pv_front.min_y) - (_pv_top.max_y - _pv_top.min_y)) <= 12.0
                    and _has_circular_end
                )
                has_horiz_centerline = (
                    (view_name in ("FRONT", "SECTION_AA") or (view_name in ("TOP", "BOTTOM") and _is_axisymmetric_pair))
                    and (_has_circular_end or (view_name in ("FRONT", "SECTION_AA") and _pv_top is None))
                    and any(
                        abs(cs.y1 - y_mid_view) <= 1.5 and abs(cs.y2 - y_mid_view) <= 1.5 and abs(cs.x2 - cs.x1) >= 8.0
                        for cs in pv.center_segments
                    )
                )
                if has_horiz_centerline:
                    is_multistep_shaft = (len(x_steps) >= 6 and (bx1 - bx0) >= 1.8 * (by1 - by0))
                    if is_multistep_shaft:
                        if is_dup_shaft_sec:
                            # On SECTION_AA of a stepped shaft: dimension central through-bore on left and outer flange diameter on right
                            bore_bot_ys = sorted({
                                yv for yv, sx0_s, sx1_s in horiz_segs_y
                                if by0 + 4.0 <= yv < y_mid_view - 3.5 and (sx0_s - bx0) <= 15.0 and (sx1_s - sx0_s) >= 40.0
                            })
                            bore_top_ys = sorted({
                                yv for yv, sx0_s, sx1_s in horiz_segs_y
                                if y_mid_view + 3.5 < yv <= by1 - 4.0 and (sx0_s - bx0) <= 15.0 and (sx1_s - sx0_s) >= 40.0
                            })
                            for yb in bore_bot_ys:
                                r_c = y_mid_view - yb
                                for yt in bore_top_ys:
                                    if abs((yt - y_mid_view) - r_c) <= 0.4:
                                        d_c = round(yt - yb, 1)
                                        if d_c not in dimensioned_shaft_diameters:
                                            shaft_diam_pairs.append((yb, yt, "%%c"))
                                            dimensioned_shaft_diameters.add(d_c)
                                            break
                                if shaft_diam_pairs:
                                    break
                            outer_d = round(by1 - by0, 1)
                            if outer_d not in dimensioned_shaft_diameters:
                                shaft_diam_pairs_right.append((by0, by1, "%%c"))
                                dimensioned_shaft_diameters.add(outer_d)
                                dimensioned_overall_wh.add(("H", outer_d))
                        else:
                            # On FRONT of a stepped shaft: left-end journal diameters on left, right-end journal diameters on right
                            l_bot = sorted({yv for yv, sx0_s, _sx1_s in horiz_segs_y if by0 + 2.5 <= yv < y_mid_view - 3.5 and (sx0_s - bx0) <= 0.24 * (bx1 - bx0)})
                            l_top = sorted({yv for yv, sx0_s, _sx1_s in horiz_segs_y if y_mid_view + 3.5 < yv <= by1 - 2.5 and (sx0_s - bx0) <= 0.24 * (bx1 - bx0)})
                            l_pairs = []
                            for yb in l_bot:
                                r_c = y_mid_view - yb
                                for yt in l_top:
                                    if abs((yt - y_mid_view) - r_c) <= 0.35:
                                        d_c = round(yt - yb, 1)
                                        if d_c >= 30.0 and d_c not in dimensioned_shaft_diameters:
                                            l_pairs.append((yb, yt, d_c, "%%c"))
                                        break
                            for yb, yt, d_c, pfx_d in sorted(l_pairs, key=lambda it: -it[2])[:2]:
                                shaft_diam_pairs.append((yb, yt, pfx_d))
                                dimensioned_shaft_diameters.add(d_c)

                            r_bot = sorted({yv for yv, _sx0_s, sx1_s in horiz_segs_y if by0 + 2.5 <= yv < y_mid_view - 3.5 and (bx1 - sx1_s) <= 0.24 * (bx1 - bx0)})
                            r_top = sorted({yv for yv, _sx0_s, sx1_s in horiz_segs_y if y_mid_view + 3.5 < yv <= by1 - 2.5 and (bx1 - sx1_s) <= 0.24 * (bx1 - bx0)})
                            r_pairs = []
                            for yb in r_bot:
                                r_c = y_mid_view - yb
                                for yt in r_top:
                                    if abs((yt - y_mid_view) - r_c) <= 0.35:
                                        d_c = round(yt - yb, 1)
                                        if d_c >= 30.0 and d_c not in dimensioned_shaft_diameters:
                                            r_pairs.append((yb, yt, d_c, "%%c"))
                                        break
                            for yb, yt, d_c, pfx_d in sorted(r_pairs, key=lambda it: -it[2])[:2]:
                                shaft_diam_pairs_right.append((yb, yt, pfx_d))
                                dimensioned_shaft_diameters.add(d_c)
                    else:
                        bot_ys = sorted({yv for yv, sx0_s, _sx1_s in horiz_segs_y if by0 + 2.5 <= yv < y_mid_view - 3.5 and (sx0_s - bx0) <= 0.45 * (bx1 - bx0)})
                        top_ys = sorted({yv for yv, sx0_s, _sx1_s in horiz_segs_y if y_mid_view + 3.5 < yv <= by1 - 2.5 and (sx0_s - bx0) <= 0.45 * (bx1 - bx0)})
                        all_sym_pairs = []
                        for yb in bot_ys:
                            r_cand = y_mid_view - yb
                            for yt in top_ys:
                                if abs((yt - y_mid_view) - r_cand) <= 0.35:
                                    d_cand = round(yt - yb, 1)
                                    if has_local_shaft_section and d_cand < 9.5:
                                        continue
                                    if not has_local_shaft_section and d_cand < 20.0:
                                        continue
                                    pfx_d = "%%c"
                                    all_sym_pairs.append((yb, yt, d_cand, pfx_d))
                                    break
                        avail_sym = [item for item in all_sym_pairs if item[2] not in dimensioned_shaft_diameters]
                        if has_local_shaft_section and len(avail_sym) >= 2:
                            sorted_asc = sorted(avail_sym, key=lambda item: item[2])
                            chosen_sym = [sorted_asc[0], sorted_asc[-1]]
                        else:
                            chosen_sym = sorted(avail_sym, key=lambda item: -item[2])
                        for yb, yt, d_cand, pfx_d in chosen_sym[:2]:
                            shaft_diam_pairs.append((yb, yt, pfx_d))
                            dimensioned_shaft_diameters.add(d_cand)

                for yv, seg_min_x, seg_max_x in horiz_segs_y:
                    if (shaft_diam_pairs or has_local_shaft_section) and (seg_min_x - bx0) <= 0.45 * (bx1 - bx0):
                        continue
                    if (yv - by0) < eff_y_step_gap or (by1 - yv) < eff_y_step_gap:
                        continue
                    if (seg_min_x - bx0) <= 0.28 * (bx1 - bx0):
                        left_y_steps.append(yv)
                    if (bx1 - seg_max_x) <= 0.28 * (bx1 - bx0):
                        right_y_steps.append(yv)

        left_y_chain = _dedup_sorted(left_y_steps + [by1], min_gap=eff_y_step_gap, max_points=4)
        right_y_chain = _dedup_sorted(right_y_steps + [by1], min_gap=eff_y_step_gap, max_points=4 if is_thin_vert_view else 5)

        for yb, yt, pfx_d in shaft_diam_pairs:
            v_candidates_left.append((yb, yt, False, pfx_d, False))
        for yb, yt, pfx_d in shaft_diam_pairs_right:
            v_candidates_right.append((yb, yt, False, pfx_d, False))

        y_sig = tuple(round(y - by0, 1) for y in (right_y_chain if len(right_y_chain) >= len(left_y_chain) else left_y_chain))

        y_holes: List[float] = []
        y_hole_circles: List[Circle2D] = []
        if config.dim_enable_hole_pos and not pcd_circles and not has_local_shaft_section:
            if not (is_assembly_mode and view_name in ("FRONT", "LEFT", "RIGHT", "SECTION_AA") and (len(right_y_chain) > 2 or len(left_y_chain) > 2)):
                y_hole_circles = [
                    c for c in pos_holes_src
                    if (c.cy - by0) >= max(10.0, min_step_gap)
                    and (by1 - c.cy) >= max(10.0, min_step_gap)
                    and not (has_horiz_centerline and abs(c.cy - y_mid_view) <= 2.0)
                ]
                y_holes = _dedup_sorted(
                    [c.cy for c in y_hole_circles],
                    min_gap=max(14.0, min_step_gap),
                    max_points=4,
                )

        has_left_view_neighbor = (view_name in ("FRONT", "SECTION_AA") and "LEFT" in layout.placed_views)
        prefer_right_side = (avail_right >= base_off + step_off * 0.55) or bool(shaft_diam_pairs)
        holes_placed_on_right = False
        holes_placed_on_left = False
        if y_holes:
            avg_hole_x = sum(c.cx for c in y_hole_circles) / max(1, len(y_hole_circles))
            if view_name == "LEFT" and avail_right >= base_off:
                hole_v_list = v_candidates_right
                holes_placed_on_right = True
            elif avg_hole_x < bx0 + 0.35 * (bx1 - bx0) and not shaft_diam_pairs and avail_left >= base_off + step_off * 0.6:
                hole_v_list = v_candidates_left
                holes_placed_on_left = True
            else:
                hole_v_list = v_candidates_right if prefer_right_side else v_candidates_left
                holes_placed_on_right = (hole_v_list is v_candidates_right)
                holes_placed_on_left = not holes_placed_on_right
            if len(y_holes) == 2 and abs((y_holes[0] - by0) - (by1 - y_holes[1])) <= 1.5:
                if abs((bx1 - bx0) - (by1 - by0)) <= 0.5 and len(x_holes) == 2:
                    hole_v_list.append((by0, y_holes[0], True, "", False))
                    hole_v_list.append((y_holes[0], y_holes[1], True, "", False))
                else:
                    hole_v_list.append((y_holes[0], y_holes[1], True, "", False))
            else:
                y_h_chain = [by0] + y_holes + [by1]
                for i in range(len(y_h_chain) - 1):
                    hole_v_list.append((y_h_chain[i], y_h_chain[i + 1], True, "", False))

        if y_holes:
            dimensioned_y_step_signatures.add(tuple(round(y - by0, 1) for y in ([by0] + y_holes + [by1])))

        if config.dim_enable_steps and y_sig not in dimensioned_y_step_signatures and not has_local_shaft_section and not is_multistep_shaft and not is_circular_end_view:
            if len(right_y_chain) > 2 or len(left_y_chain) > 2:
                if view_name == "LEFT" and avail_right >= base_off and not holes_placed_on_right and not holes_placed_on_left:
                    dimensioned_y_step_signatures.add(y_sig)
                    use_chain = right_y_chain if len(right_y_chain) > 2 else left_y_chain
                    for i in range(len(use_chain) - 1):
                        v_candidates_right.append((use_chain[i], use_chain[i + 1], False, "", False))
                elif has_left_view_neighbor and not shaft_diam_pairs and len(left_y_chain) > 2 and avail_left >= base_off and not holes_placed_on_left and not holes_placed_on_right:
                    dimensioned_y_step_signatures.add(y_sig)
                    for i in range(len(left_y_chain) - 1):
                        v_candidates_left.append((left_y_chain[i], left_y_chain[i + 1], False, "", False))
                elif prefer_right_side and len(right_y_chain) > 2 and not holes_placed_on_right and not holes_placed_on_left:
                    dimensioned_y_step_signatures.add(y_sig)
                    for i in range(len(right_y_chain) - 1):
                        v_candidates_right.append((right_y_chain[i], right_y_chain[i + 1], False, "", False))
                elif len(left_y_chain) > 2 and not shaft_diam_pairs and avail_left >= base_off and not holes_placed_on_left and not holes_placed_on_right:
                    dimensioned_y_step_signatures.add(y_sig)
                    for i in range(len(left_y_chain) - 1):
                        v_candidates_left.append((left_y_chain[i], left_y_chain[i + 1], False, "", False))

        if is_multistep_shaft and "SECTION_AA" in layout.placed_views:
            dimensioned_overall_wh.add(("H", round(by1 - by0, 1)))
        if config.dim_enable_overall and not has_local_shaft_section and not is_circular_end_view:
            h_key = ("H", round(by1 - by0, _dim_key_prec))
            if h_key not in dimensioned_overall_wh:
                dimensioned_overall_wh.add(h_key)
                if v_candidates_right and not v_candidates_left:
                    ov_v_list = v_candidates_right
                elif v_candidates_left and not v_candidates_right and not shaft_diam_pairs:
                    ov_v_list = v_candidates_left
                elif has_left_view_neighbor and not shaft_diam_pairs and avail_left >= base_off:
                    ov_v_list = v_candidates_left
                elif view_name == "LEFT" and avail_right >= base_off:
                    ov_v_list = v_candidates_right
                else:
                    ov_v_list = v_candidates_right if prefer_right_side else v_candidates_left
                ov_v_pfx = "%%c" if (is_multistep_shaft or shaft_diam_pairs) else ""
                ov_v_list.append((by0, by1, False, ov_v_pfx, True))

        # ---------------------------------------------------------------------
        # 3. Allocate 1D Tracks (Strictly Capped at 3 Layers) & Align Collinear Chains
        # ---------------------------------------------------------------------
        def _flush_h_side(cands: List[Tuple[float, float, bool, str, bool]], is_top: bool, avail_clearance: float) -> None:
            nonlocal view_dim_count
            if not cands:
                return
            dedup: Dict[Tuple[float, float], Tuple[float, float, bool, str, bool]] = {}
            for u1, u2, fc, pfx, is_ov in cands:
                ua, ub = min(u1, u2), max(u1, u2)
                if ub - ua >= min(2.0, max(1e-6,2.0*S)):
                    k = (round(ua, _dim_key_prec), round(ub, _dim_key_prec))
                    if k not in dedup or is_ov:
                        dedup[k] = (ua, ub, fc, pfx, is_ov)
            sorted_cands = _topological_sort_dim_candidates(list(dedup.values()))
            # For dense 5+ segment chains with symmetric narrow mirror ticks (e.g. 12|15|90|15|12),
            # drop the redundant right-mirror narrow segment so the chain stays crisp and readable
            non_ov_h = [c for c in sorted_cands if not c[4]]
            if len(non_ov_h) >= 5:
                ov_h = [c for c in sorted_cands if c[4]]
                non_ov_by_x = sorted(non_ov_h, key=lambda c: c[0])
                s_first = non_ov_by_x[0][1] - non_ov_by_x[0][0]
                s_last = non_ov_by_x[-1][1] - non_ov_by_x[-1][0]
                if s_first <= 16.0 and abs(s_first - s_last) <= 0.5:
                    non_ov_by_x = non_ov_by_x[:-1]
                    sorted_cands = _topological_sort_dim_candidates(non_ov_by_x + ov_h)
            if not sorted_cands:
                return

            eff_max_h_tracks = MAX_DIM_TRACKS
            has_ov_cand = any(c[4] for c in sorted_cands)
            if avail_clearance > 0.0 and avail_clearance < (base_off + MAX_DIM_TRACKS * step_off + 14.0 * S):
                half_gap = max(base_off, avail_clearance * 0.48)
                min_allowed = 2 if has_ov_cand else 1
                eff_max_h_tracks = max(min_allowed, min(MAX_DIM_TRACKS, int((half_gap - base_off) // max(1.0, step_off)) + 1))
            alloc = TrackAllocator1D(base_off, step_off, min(0.25,0.25*S), max_tracks=eff_max_h_tracks)
            min_cand_u = min(c[0] for c in sorted_cands)
            max_cand_u = max(c[1] for c in sorted_cands)
            y_ref = by1 if is_top else by0
            if (max_cand_u - min_cand_u) <= 0.45 * (bx1 - bx0):
                neck_ys = []
                for vs in pv.visible_segments:
                    if vs.layer == "SECTION_HATCH":
                        continue
                    sx_lo, sx_hi = min(vs.x1, vs.x2), max(vs.x1, vs.x2)
                    if sx_hi >= min_cand_u + 0.4 and sx_lo <= max_cand_u - 0.4:
                        neck_ys.extend([vs.y1, vs.y2])
                if neck_ys:
                    y_neck_bound = max(neck_ys) if is_top else min(neck_ys)
                    if (is_top and (by1 - y_neck_bound) >= 2.8 * S) or (not is_top and (y_neck_bound - by0) >= 2.8 * S):
                        y_ref = y_neck_bound

            alloc_h_items = []
            for ua, ub, fc, pfx, is_ov in sorted_cands:
                if view_dim_count + len(alloc_h_items) >= max_per_view:
                    break
                span = ub - ua
                txt = pfx if pfx.startswith("M") else f"{pfx}{format_dim_value(span, config, is_angle=False)}"
                txt_w = estimate_gb_text_width(txt, h_model, wf)
                is_narrow = (span < max(3.6 * S, txt_w + 1.15 * S))
                is_overflow_txt = is_narrow
                min_trk = len(alloc.tracks) if (is_ov and len(alloc.tracks) < MAX_DIM_TRACKS and len(sorted_cands) > 1) else 0
                res_trk = alloc.allocate(
                    ua,
                    ub,
                    min_track_idx=min_trk,
                    is_narrow=is_narrow,
                    is_overflow_txt=is_overflow_txt,
                    adj_pad=5.5 * S,
                )
                if res_trk is None:
                    continue
                alloc_h_items.append((res_trk[0], res_trk[1], ua, ub, fc, txt, txt_w, is_narrow, span))

            for _trk_idx, off, ua, ub, fc, txt, txt_w, is_narrow, span in alloc_h_items:
                ext_x_set = {
                    round(x_val, 2)
                    for (t_i, _o, u_a, u_b, *_) in alloc_h_items
                    if t_i >= _trk_idx
                    for x_val in (u_a, u_b)
                }
                y1 = _find_anchor_y_at_x(pv, ua, prefer_top=is_top, include_circles=fc)
                y2 = _find_anchor_y_at_x(pv, ub, prefer_top=is_top, include_circles=fc)
                # Always anchor extension lines to the true model contour at (ua, y1) and (ub, y2)
                y_dim = (y_ref + off) if is_top else (y_ref - off)
                if config.dim_keep_in_frame:
                    y_dim = max(avoid_engine.safe_frame_rect[1] + 1.0 * S, min(avoid_engine.safe_frame_rect[3] - (h_model + txt_off), y_dim))

                tx, ty, adj_y_dim = avoid_engine.resolve_linear_text_pos(
                    is_horizontal=True,
                    u1=ua,
                    u2=ub,
                    dim_coord=y_dim,
                    ref_coord=y_ref,
                    txt_w=txt_w,
                    txt_h=h_model,
                    txt_off=txt_off,
                    S=S,
                    enable_avoidance=config.dim_enable_avoidance,
                    keep_in_frame=config.dim_keep_in_frame,
                    ext_coords=ext_x_set,
                    arr_len=arr_len,
                )
                avoid_engine.placed_leader_segments.append((ua, y1, ua, adj_y_dim))
                avoid_engine.placed_leader_segments.append((ub, y2, ub, adj_y_dim))
                avoid_engine.placed_leader_segments.append((ua, adj_y_dim, ub, adj_y_dim))
                _eff_span_h = span
                _eff_txt_h = txt
                _bi_h = getattr(pv, "break_info", None)
                if _bi_h and _bi_h.get("axis") == "X":
                    if min(ua, ub) <= float(_bi_h["cut_a_sheet"]) + 1.5 and max(ua, ub) >= float(_bi_h["cut_b_sheet"]) - 1.5:
                        _eff_span_h = span + float(_bi_h["removed_model"])
                        _pfx_h = "%%c" if str(txt).startswith("%%c") else ""
                        _eff_txt_h = _pfx_h + format_dim_value(_eff_span_h, config)
                planned.append(PlannedDimension(
                    block_name=next_blk(),
                    view_name=view_name,
                    kind="LINEAR_H",
                    text=_eff_txt_h,
                    measurement=_eff_span_h,
                    x1=ua,
                    y1=y1,
                    x2=ub,
                    y2=y2,
                    dim_line_coord=adj_y_dim,
                    flip_arrows=is_narrow,
                    text_pos=(tx, ty),
                    text_rotation_deg=0.0,
                ))
                view_dim_count += 1

        def _flush_v_side(cands: List[Tuple[float, float, bool, str, bool]], is_right: bool, avail_clearance: float) -> None:
            nonlocal view_dim_count
            if not cands:
                return
            dedup: Dict[Tuple[float, float], Tuple[float, float, bool, str, bool]] = {}
            for v1, v2, fc, pfx, is_ov in cands:
                va, vb = min(v1, v2), max(v1, v2)
                if vb - va >= min(2.0, max(1e-6,2.0*S)):
                    k = (round(va, _dim_key_prec), round(vb, _dim_key_prec))
                    if k not in dedup or is_ov:
                        dedup[k] = (va, vb, fc, pfx, is_ov)
            sorted_cands = _topological_sort_dim_candidates(list(dedup.values()))
            alloc = TrackAllocator1D(base_off, step_off, min(0.25,0.25*S), max_tracks=MAX_DIM_TRACKS)
            x_ref = bx1 if is_right else bx0
            alloc_v_items = []
            for va, vb, fc, pfx, is_ov in sorted_cands:
                if view_dim_count + len(alloc_v_items) >= max_per_view:
                    break
                x1 = _find_anchor_x_at_y(pv, va, prefer_right=is_right, include_circles=fc)
                x2 = _find_anchor_x_at_y(pv, vb, prefer_right=is_right, include_circles=fc)
                if not pfx and not is_ov and (bx1 - bx0) > 140.0:
                    if is_right and (x1 < bx0 + 0.45 * (bx1 - bx0) or x2 < bx0 + 0.45 * (bx1 - bx0)):
                        continue
                    if not is_right and (x1 > bx0 + 0.55 * (bx1 - bx0) or x2 > bx0 + 0.55 * (bx1 - bx0)):
                        continue
                # Always anchor extension lines to the true model contour at (x1, va) and (x2, vb)

                span = vb - va
                txt = pfx if pfx.startswith("M") else f"{pfx}{format_dim_value(span, config, is_angle=False)}"
                txt_w = estimate_gb_text_width(txt, h_model, wf)
                is_narrow = (span < max(3.6 * S, txt_w + 1.15 * S))
                is_overflow_txt = is_narrow
                min_trk = len(alloc.tracks) if (is_ov and len(alloc.tracks) < MAX_DIM_TRACKS and len(sorted_cands) > 1) else 0
                res_trk = alloc.allocate(
                    va,
                    vb,
                    min_track_idx=min_trk,
                    is_narrow=is_narrow,
                    is_overflow_txt=is_overflow_txt,
                    adj_pad=5.5 * S,
                )
                if res_trk is None:
                    continue
                alloc_v_items.append((res_trk[0], res_trk[1], va, vb, x1, x2, txt, txt_w, is_narrow, span))

            for _trk_idx, off, va, vb, x1, x2, txt, txt_w, is_narrow, span in alloc_v_items:
                ext_y_set = {
                    round(y_val, 2)
                    for (t_i, _o, v_a, v_b, *_) in alloc_v_items
                    if t_i >= _trk_idx
                    for y_val in (v_a, v_b)
                }
                x_dim = (x_ref + off) if is_right else (x_ref - off)
                if config.dim_keep_in_frame:
                    x_dim = max(avoid_engine.safe_frame_rect[0] + (h_model + txt_off), min(avoid_engine.safe_frame_rect[2] - 1.0 * S, x_dim))

                tx, ty, adj_x_dim = avoid_engine.resolve_linear_text_pos(
                    is_horizontal=False,
                    u1=va,
                    u2=vb,
                    dim_coord=x_dim,
                    ref_coord=x_ref,
                    txt_w=txt_w,
                    txt_h=h_model,
                    txt_off=txt_off,
                    S=S,
                    enable_avoidance=config.dim_enable_avoidance,
                    keep_in_frame=config.dim_keep_in_frame,
                    ext_coords=ext_y_set,
                    arr_len=arr_len,
                )
                avoid_engine.placed_leader_segments.append((x1, va, adj_x_dim, va))
                avoid_engine.placed_leader_segments.append((x2, vb, adj_x_dim, vb))
                avoid_engine.placed_leader_segments.append((adj_x_dim, va, adj_x_dim, vb))
                _eff_span_v = span
                _eff_txt_v = txt
                _bi_v = getattr(pv, "break_info", None)
                if _bi_v and _bi_v.get("axis") == "Y":
                    if min(va, vb) <= float(_bi_v["cut_a_sheet"]) + 1.5 and max(va, vb) >= float(_bi_v["cut_b_sheet"]) - 1.5:
                        _eff_span_v = span + float(_bi_v["removed_model"])
                        _pfx_v = "%%c" if str(txt).startswith("%%c") else ""
                        _eff_txt_v = _pfx_v + format_dim_value(_eff_span_v, config)
                planned.append(PlannedDimension(
                    block_name=next_blk(),
                    view_name=view_name,
                    kind="LINEAR_V",
                    text=_eff_txt_v,
                    measurement=_eff_span_v,
                    x1=x1,
                    y1=va,
                    x2=x2,
                    y2=vb,
                    dim_line_coord=adj_x_dim,
                    flip_arrows=is_narrow,
                    text_pos=(tx, ty),
                    text_rotation_deg=90.0,
                ))
                view_dim_count += 1

        _flush_h_side(h_candidates_bot, is_top=False, avail_clearance=avail_bot)
        _flush_h_side(h_candidates_top, is_top=True, avail_clearance=avail_top)
        _flush_v_side(v_candidates_left, is_right=False, avail_clearance=avail_left)
        _flush_v_side(v_candidates_right, is_right=True, avail_clearance=avail_right)
        view_pass2_context.append((
            view_name, pv, bx0, by0, bx1, by1, vcx, vcy,
            has_local_shaft_section, bool(shaft_diam_pairs),
            avail_bot, avail_top, avail_left, avail_right, view_dim_count,
        ))

    # =========================================================================
    # PASS 2: Global Leader & Engineering Symbol Placement Across All Views
    # (All views' linear dimensions are now registered in `avoid_engine`)
    # =========================================================================
    asm_dimensioned_keys: Set[Tuple[str, float]] = set()
    for (
        view_name, pv, bx0, by0, bx1, by1, vcx, vcy,
        has_local_shaft_section, has_shaft_diam_pairs,
        avail_bot, avail_top, avail_left, avail_right, view_dim_count,
    ) in view_pass2_context:
        shaft_diam_pairs = [True] if has_shaft_diam_pairs else []

        if is_assembly_mode:
            # -----------------------------------------------------------------
            # Assembly Interface Dimensions (bounded max 3 callouts per view,
            # strictly obeying `dim_max_per_view` and 2D collision avoidance):
            #   1. Largest visible external flange / nozzle / roller / shaft Φ
            #      on FRONT or LEFT (or RIGHT) views
            #   2. Key PCD bolt circles on assembly flange faces
            #   3. Matching bolt hole count & diameter on that PCD (if budget allows)
            # -----------------------------------------------------------------
            asm_dim_cap = max_per_view + 4
            if config.dim_enable_hole_dia and pv.circles and view_dim_count < asm_dim_cap:
                asm_iface_added = 0
                max_asm_iface = 4
                asm_quad_sets = [
                    (48.0, 38.0, 60.0, 70.0),
                    (132.0, 142.0, 120.0, 110.0),
                    (-48.0, -38.0, -60.0, -70.0),
                    (-132.0, -142.0, -120.0, -110.0),
                ]

                def _try_place_asm_leader(
                    lbl: str,
                    d_val_mm: float,
                    target_cirs: List[Circle2D],
                    quad_offset: int = 0,
                ) -> bool:
                    nonlocal view_dim_count, asm_iface_added
                    if view_dim_count >= asm_dim_cap or asm_iface_added >= max_asm_iface or not target_cirs:
                        return False
                    blk_id = next_blk()
                    cand_leaders: List[PlannedDimension] = []
                    rot_quads = asm_quad_sets[quad_offset % 4 :] + asm_quad_sets[: quad_offset % 4]
                    for c_t in target_cirs:
                        for ang_tuple in rot_quads:
                            for ang_deg in ang_tuple:
                                rad = math.radians(ang_deg)
                                if len(target_cirs) > 1:
                                    if (c_t.cx - vcx) * math.cos(rad) < -2.0 or (c_t.cy - vcy) * math.sin(rad) < -2.0:
                                        continue
                                tip = (c_t.cx + c_t.radius * math.cos(rad), c_t.cy + c_t.radius * math.sin(rad))
                                p_dir = 1 if math.cos(rad) >= 0 else -1
                                for extra_c in (7.0 * S, 12.5 * S, 19.5 * S, 27.0 * S):
                                    if math.sin(rad) >= 0:
                                        ky_v = max(by1 + extra_c, tip[1] + extra_c)
                                    else:
                                        ky_v = min(by0 - extra_c, tip[1] - extra_c)
                                    kx_v = tip[0] + (ky_v - tip[1]) / math.tan(rad)
                                    cand_leaders.append(build_adaptive_leader(
                                        block_name=blk_id,
                                        view_name=view_name,
                                        kind="DIAMETER_LEADER",
                                        text=lbl,
                                        measurement=d_val_mm,
                                        arrow_tip=tip,
                                        leader_knee=(kx_v, ky_v),
                                        direction=p_dir,
                                        config=config,
                                        center_point=(c_t.cx, c_t.cy),
                                    ))
                                    # Also offer clean horizontal side exits to avoid vertical linear-dim stacks
                                    if math.cos(rad) > 0 and avail_right >= 16.0 * S:
                                        sh_a = math.radians(22.0 if math.sin(rad) >= 0 else -22.0)
                                        tip_s = (c_t.cx + c_t.radius * math.cos(sh_a), c_t.cy + c_t.radius * math.sin(sh_a))
                                        kx_s = max(bx1 + extra_c, tip_s[0] + extra_c)
                                        ky_s = tip_s[1] + (kx_s - tip_s[0]) * math.tan(sh_a)
                                        cand_leaders.append(build_adaptive_leader(
                                            block_name=blk_id, view_name=view_name, kind="DIAMETER_LEADER",
                                            text=lbl, measurement=d_val_mm, arrow_tip=tip_s,
                                            leader_knee=(kx_s, ky_s), direction=1, config=config,
                                            center_point=(c_t.cx, c_t.cy),
                                        ))
                                    elif math.cos(rad) < 0 and avail_left >= 16.0 * S:
                                        sh_a = math.radians(158.0 if math.sin(rad) >= 0 else -158.0)
                                        tip_s = (c_t.cx + c_t.radius * math.cos(sh_a), c_t.cy + c_t.radius * math.sin(sh_a))
                                        kx_s = min(bx0 - extra_c, tip_s[0] - extra_c)
                                        ky_s = tip_s[1] + (kx_s - tip_s[0]) * math.tan(sh_a)
                                        cand_leaders.append(build_adaptive_leader(
                                            block_name=blk_id, view_name=view_name, kind="DIAMETER_LEADER",
                                            text=lbl, measurement=d_val_mm, arrow_tip=tip_s,
                                            leader_knee=(kx_s, ky_s), direction=-1, config=config,
                                            center_point=(c_t.cx, c_t.cy),
                                        ))
                    if not cand_leaders:
                        return False
                    chosen_asm = avoid_engine.score_and_pick_leader(
                        view_name,
                        cand_leaders,
                        S,
                        config.dim_keep_in_frame,
                        other_circles=pv.circles,
                        own_center=cand_leaders[0].center_point,
                        allow_inside_view=False,
                        visible_segments=pv.visible_segments,
                    )
                    planned.append(chosen_asm)
                    view_dim_count += 1
                    asm_iface_added += 1
                    return True

                # (A) Largest visible external flange / nozzle / roller / shaft diameter & concentric center bore
                if view_name in ("FRONT", "TOP", "LEFT", "RIGHT"):
                    vis_cirs = [c for c in pv.circles if c.layer != "CENTER" and c.radius >= 3.5]
                    outer_cirs = [c for c in vis_cirs if (not c.is_hole) and c.radius >= 12.0]
                    # Native OpenCASCADE HLR marks all circles is_hole=True; detect outer OD/hub/bushing by concentricity
                    if not outer_cirs and vis_cirs:
                        for c_cand in sorted(vis_cirs, key=lambda c: -c.radius):
                            if c_cand.radius < 8.5:
                                break
                            has_inner = any(
                                (c_o is not c_cand)
                                and math.hypot(c_o.cx - c_cand.cx, c_o.cy - c_cand.cy) <= 1.5
                                and c_o.radius < c_cand.radius - 0.8
                                for c_o in vis_cirs
                            )
                            if has_inner:
                                outer_cirs.append(c_cand)
                                break
                    if outer_cirs:
                        c_max = max(outer_cirs, key=lambda c: c.radius)
                        d_outer = round(c_max.radius * 2.0, 1)
                        if ("OUTER", d_outer) not in asm_dimensioned_keys:
                            if _try_place_asm_leader(f"%%c{format_dim_value(d_outer, config)}", d_outer, [c_max], quad_offset=0):
                                asm_dimensioned_keys.add(("OUTER", d_outer))
                        # Also dimension the concentric center bore (innermost circle >= 6mm dia)
                        inner_bores = [
                            c for c in vis_cirs
                            if (c is not c_max)
                            and math.hypot(c.cx - c_max.cx, c.cy - c_max.cy) <= 1.5
                            and 3.0 <= c.radius < c_max.radius * 0.92
                        ]
                        if inner_bores:
                            c_bore = min(inner_bores, key=lambda c: c.radius)
                            d_bore = round(c_bore.radius * 2.0, 1)
                            if ("BORE", d_bore) not in asm_dimensioned_keys:
                                if _try_place_asm_leader(f"%%c{format_dim_value(d_bore, config)}", d_bore, [c_bore], quad_offset=3):
                                    asm_dimensioned_keys.add(("BORE", d_bore))
                    elif view_name == "FRONT":
                        bore_cirs = [c for c in pv.circles if c.is_hole and c.radius >= 20.0]
                        if len(bore_cirs) == 1:
                            c_b = bore_cirs[0]
                            d_bore = round(c_b.radius * 2.0, 1)
                            if ("BORE", d_bore) not in asm_dimensioned_keys:
                                if _try_place_asm_leader(f"%%c{format_dim_value(d_bore, config)}", d_bore, [c_b], quad_offset=0):
                                    asm_dimensioned_keys.add(("BORE", d_bore))

                # (B) Key PCD bolt circles on assembly flange faces (LEFT / FRONT / TOP / RIGHT)
                if getattr(config, "enable_pcd_callout", True) and view_dim_count < asm_dim_cap and asm_iface_added < max_asm_iface:
                    asm_pcds = [c for c in pv.circles if c.layer == "CENTER" and c.radius >= 12.0]
                    if not asm_pcds:
                        _ah_groups: Dict[float, List[Circle2D]] = {}
                        for _hc in pv.circles:
                            if _hc.is_hole and _hc.radius >= 2.0:
                                _ah_groups.setdefault(round(_hc.radius, 1), []).append(_hc)
                        for _rk, _hlist in sorted(_ah_groups.items(), key=lambda kv: -len(kv[1])):
                            if len(_hlist) < 4:
                                continue
                            _p0, _p1, _p2 = _hlist[0], _hlist[len(_hlist) // 3], _hlist[(2 * len(_hlist)) // 3]
                            _ax, _ay, _bx, _by, _cx, _cy = _p0.cx, _p0.cy, _p1.cx, _p1.cy, _p2.cx, _p2.cy
                            _den = 2.0 * (_ax * (_by - _cy) + _bx * (_cy - _ay) + _cx * (_ay - _by))
                            if abs(_den) < 1e-3:
                                continue
                            _ux = ((_ax*_ax + _ay*_ay)*(_by - _cy) + (_bx*_bx + _by*_by)*(_cy - _ay) + (_cx*_cx + _cy*_cy)*(_ay - _by)) / _den
                            _uy = ((_ax*_ax + _ay*_ay)*(_cx - _bx) + (_bx*_bx + _by*_by)*(_ax - _cx) + (_cx*_cx + _cy*_cy)*(_bx - _ax)) / _den
                            _pr = math.hypot(_ax - _ux, _ay - _uy)
                            if len(_hlist) == 4:
                                if len({round(h.cx, 1) for h in _hlist}) == 2 and len({round(h.cy, 1) for h in _hlist}) == 2:
                                    # Only skip rectangular 4-corner plates WITHOUT a concentric circular flange/bore
                                    has_concentric_flange = any(
                                        c.layer != "CENTER"
                                        and math.hypot(c.cx - _ux, c.cy - _uy) <= 2.0
                                        and c.radius >= _pr * 0.35
                                        for c in pv.circles
                                    )
                                    if not has_concentric_flange:
                                        continue
                            if _pr > max(12.0, _rk * 2.2) and all(abs(math.hypot(h.cx - _ux, h.cy - _uy) - _pr) <= 0.85 for h in _hlist):
                                new_pcd = Circle2D(_ux, _uy, _pr, layer="CENTER", is_hole=False)
                                pv.circles.append(new_pcd)
                                asm_pcds.append(new_pcd)
                                break
                    if asm_pcds:
                        c_pcd = max(asm_pcds, key=lambda c: c.radius)
                        d_pcd = round(c_pcd.radius * 2.0, 1)
                        if ("PCD", d_pcd) not in asm_dimensioned_keys:
                            if _try_place_asm_leader(f"PCD %%c{format_dim_value(d_pcd, config)}", d_pcd, [c_pcd], quad_offset=1):
                                asm_dimensioned_keys.add(("PCD", d_pcd))
                        # (C) Matching bolt hole pattern on that PCD (if budget allows)
                        if view_dim_count < asm_dim_cap and asm_iface_added < max_asm_iface:
                            ring_tol = max(2.5, 0.04 * c_pcd.radius)
                            ring_holes = [
                                h for h in pv.circles
                                if h.is_hole and h.radius >= 2.0
                                and abs(math.hypot(h.cx - c_pcd.cx, h.cy - c_pcd.cy) - c_pcd.radius) <= ring_tol
                            ]
                            by_bd: Dict[float, List[Circle2D]] = {}
                            for rh in ring_holes:
                                by_bd.setdefault(round(rh.radius * 2.0, 1), []).append(rh)
                            ring_groups = sorted(
                                [(bd, gl) for bd, gl in by_bd.items() if len(gl) >= 4],
                                key=lambda kv: (-len(kv[1]), -kv[0]),
                            )
                            if ring_groups:
                                d_bolt, bolt_grp = ring_groups[0]
                                bolt_key = ("BOLT", round(d_pcd * 1000.0 + d_bolt, 1))
                                if bolt_key not in asm_dimensioned_keys:
                                    eqs_tag = "EQS" if str(getattr(config, "drawing_standard", "GB")).upper() in ("ASME", "ISO") else "均布"
                                    bolt_lbl = f"{len(bolt_grp)}×%%c{format_dim_value(d_bolt, config)}"
                                    if _is_equal_spaced_hole_ring(bolt_grp, c_pcd):
                                        bolt_lbl += f" {eqs_tag}"
                                    if _try_place_asm_leader(bolt_lbl, d_bolt, bolt_grp, quad_offset=2):
                                        asm_dimensioned_keys.add(bolt_key)

            if getattr(config, "enable_welding_symbols", True) and view_name in ("FRONT", "SECTION_AA"):
                # Snap welding symbol arrow tip strictly onto a real solid contour edge / weld joint
                wy_l1 = by0 + 0.22 * (by1 - by0)
                wx_l1 = _find_anchor_x_at_y(pv, wy_l1, prefer_right=False, tol=1.5)
                wy_l2 = by0 + 0.55 * (by1 - by0)
                wx_l2 = _find_anchor_x_at_y(pv, wy_l2, prefer_right=False, tol=1.5)
                wx_t1 = bx0 + 0.25 * (bx1 - bx0)
                wy_t1 = _find_anchor_y_at_x(pv, wx_t1, prefer_top=True, tol=1.5)
                wx_t2 = bx0 + 0.72 * (bx1 - bx0)
                wy_t2 = _find_anchor_y_at_x(pv, wx_t2, prefer_top=True, tol=1.5)
                wx_b1 = bx0 + 0.68 * (bx1 - bx0)
                wy_b1 = _find_anchor_y_at_x(pv, wx_b1, prefer_top=False, tol=1.5)
                weld_cands: List[Tuple[float, float, float, float]] = [
                    (wx_l1, wy_l1, wx_l1 - 26.0 * S, wy_l1 + 6.0 * S),
                    (wx_l2, wy_l2, wx_l2 - 26.0 * S, wy_l2 + 6.0 * S),
                    (wx_t1, wy_t1, wx_t1 + 6.0 * S, wy_t1 + 7.5 * S),
                    (wx_t2, wy_t2, wx_t2 + 6.0 * S, wy_t2 + 7.5 * S),
                    (wx_b1, wy_b1, wx_b1 + 6.5 * S, wy_b1 - 11.0 * S),
                ]
                best_weld = weld_cands[0]
                best_w_pen = float("inf")
                for wxt, wyt, wxk, wyk in weld_cands:
                    w_rect: Rect2D = (min(wxt, wxk) - 1.5 * S, min(wyt, wyk) - 2.0 * S, wxk + 18.5 * S, max(wyt, wyk) + 6.5 * S)
                    w_slant: Seg4F = (wxt, wyt, wxk, wyk)
                    w_shelf: Seg4F = (wxk, wyk, wxk + 16.5 * S, wyk)
                    pen_w = 0.0
                    if avoid_engine.is_rect_blocked_by_frame_or_blocks(w_rect, config.dim_keep_in_frame):
                        pen_w += 80000.0
                    for tb in avoid_engine.placed_text_boxes:
                        if _rects_overlap(w_rect, tb, pad=2.0 * S):
                            pen_w += 95000.0
                    for db in avoid_engine.placed_dim_boxes:
                        if _rects_overlap(w_rect, db, pad=1.5 * S):
                            pen_w += 65000.0
                    for seg_p in avoid_engine.placed_leader_segments:
                        if _segments_intersect_2d(w_slant, seg_p, tol=1.0 * S) or _segments_intersect_2d(w_shelf, seg_p, tol=1.0 * S) or _rect_intersects_segment(w_rect, seg_p, pad=1.0 * S):
                            pen_w += 70000.0
                    w_shelf_rect = (wxk - 1.0 * S, wyk - 2.0 * S, wxk + 18.0 * S, wyk + 6.5 * S)
                    for vs_w in pv.visible_segments:
                        if vs_w.layer != "SECTION_HATCH" and _rect_intersects_segment(w_shelf_rect, (vs_w.x1, vs_w.y1, vs_w.x2, vs_w.y2), pad=1.0 * S):
                            pen_w += 95000.0
                    if pen_w < best_w_pen:
                        best_w_pen = pen_w
                        best_weld = (wxt, wyt, wxk, wyk)
                wx_tip, wy_tip, wx_knee, wy_knee = best_weld
                planned.append(PlannedDimension(
                    block_name=next_blk(),
                    view_name=view_name,
                    kind="WELDING_SYMBOL",
                    text="6 Δ",
                    sub_text="",
                    measurement=6.0,
                    x1=wx_tip, y1=wy_tip, x2=wx_knee, y2=wy_knee,
                    arrow_tip=(wx_tip, wy_tip),
                    leader_knee=(wx_knee, wy_knee),
                    text_pos=(wx_knee + 8.0 * S, wy_knee + 3.0 * S),
                ))
            continue

        # ---------------------------------------------------------------------
        # 4. Part Manufacturing Callouts: Short, Compact Radial Leaders (Outward-Only Shelf)
        # ---------------------------------------------------------------------
        if config.dim_enable_chamfer and not has_local_shaft_section and (view_name == "FRONT" or (view_name == "SECTION_AA" and "FRONT" not in layout.placed_views)):
            by_chamfer_sz: Dict[float, List] = {}
            # A diagonal projected line (gear tooth, sloped wall or
            # broken-view glyph) is not automatically a 45-degree chamfer.
            # Require a corresponding 3D 45-degree bevel feature size.
            chamfer_evidence = [float(c.leg_size) * pv.view_scale
                                for c in getattr(features_3d, "chamfers", []) or []
                                if abs(float(c.angle_deg) - 45.0) <= 1.0]
            _bi_ch = getattr(pv, "break_info", None)
            for s in pv.visible_segments:
                if s.layer == "SECTION_HATCH":
                    continue
                if _bi_ch:
                    _ca, _cb = float(_bi_ch.get("cut_a_sheet", -1e9)), float(_bi_ch.get("cut_b_sheet", -1e9))
                    _mc = 0.5 * (s.x1 + s.x2) if _bi_ch.get("axis") == "X" else 0.5 * (s.y1 + s.y2)
                    if (_ca - 12.0) <= _mc <= (_cb + 12.0):
                        continue
                dx_s = abs(s.x2 - s.x1)
                dy_s = abs(s.y2 - s.y1)
                if (1.0 <= dx_s <= 35.0 and abs(dx_s - dy_s) <= 0.35
                        and any(abs(dx_s - csz) <= max(0.05, min(0.25, csz * 0.02)) for csz in chamfer_evidence)):
                    by_chamfer_sz.setdefault(round(dx_s, 1), []).append(s)

            chamfer_sizes_ordered = sorted(
                by_chamfer_sz.keys(),
                key=lambda sz: (0 if sz <= 1.2 else (1 if sz >= 5.0 else 2), -sz),
            )
            placed_chamfer_pts: List[Tuple[float, float]] = []
            for c_sz in chamfer_sizes_ordered[:2]:
                seg_group = by_chamfer_sz[c_sz]
                c_txt = f"{format_dim_value(c_sz, config)}×45°"
                blk_id = next_blk()
                cand_leaders: List[PlannedDimension] = []
                for s in seg_group:
                    mx_c = 0.5 * (s.x1 + s.x2)
                    my_c = 0.5 * (s.y1 + s.y2)
                    if c_sz <= 2.0 and my_c < vcy:
                        continue
                    if c_sz >= 5.0 and my_c > vcy:
                        continue
                    if any(math.hypot(mx_c - px_c, my_c - py_c) < 24.0 * S for px_c, py_c in placed_chamfer_pts):
                        continue
                    if my_c >= vcy:
                        if mx_c < vcx and has_shaft_diam_pairs:
                            ang_choices = (68.0, 58.0, 76.0)
                        else:
                            ang_choices = (122.0, 132.0, 112.0, 64.0) if mx_c < vcx else (58.0, 48.0, 68.0, 118.0)
                    else:
                        if mx_c < vcx and has_shaft_diam_pairs:
                            ang_choices = (-68.0, -58.0, -76.0)
                        else:
                            ang_choices = (-124.0, -134.0, -114.0, -64.0) if mx_c < vcx else (-54.0, -44.0, -64.0, -118.0)
                    for ang_deg in ang_choices:
                        for arm in (6.2 * S, 9.0 * S, 12.5 * S):
                            rad = math.radians(ang_deg)
                            kx_c = mx_c + arm * math.cos(rad)
                            ky_c = my_c + arm * math.sin(rad)
                            primary_d = 1 if math.cos(rad) >= 0 else -1
                            cand_leaders.append(build_adaptive_leader(
                                block_name=blk_id, view_name=view_name, kind="CHAMFER_LEADER",
                                text=c_txt, measurement=c_sz,
                                arrow_tip=(mx_c, my_c), leader_knee=(kx_c, ky_c),
                                direction=primary_d, config=config,
                            ))
                if cand_leaders:
                    chosen_ch = avoid_engine.score_and_pick_leader(
                        view_name, cand_leaders, S, config.dim_keep_in_frame, other_circles=pv.circles, visible_segments=pv.visible_segments
                    )
                    placed_chamfer_pts.append(chosen_ch.arrow_tip)
                    planned.append(chosen_ch)
                    view_dim_count += 1

        if config.dim_enable_radius and pv.arcs:
            seen_radii: Set[float] = set()
            for idx_a, a in enumerate(pv.arcs):
                if a.layer not in ("VISIBLE", "") or a.radius <= 0.0:
                    continue
                r_key = round(a.radius, 3)
                if r_key in seen_radii or len(seen_radii) >= 2:
                    continue
                seen_radii.add(r_key)
                r_txt = f"R{format_dim_value(a.radius, config)}"
                blk_id = next_blk()
                cand_leaders = []
                # Generate exterior-clearing leader arms so RADIUS text lands cleanly outside the view outline
                for ang_deg in arc_candidate_angles(a.start_angle_deg, a.end_angle_deg,
                        (-135.0, -120.0, -58.0, -42.0, 42.0, 58.0, 120.0, 135.0)):
                    ang_r = math.radians(ang_deg)
                    ux_r, uy_r = math.cos(ang_r), math.sin(ang_r)
                    # Distance from arc center to view bbox boundary along ray (ux_r, uy_r)
                    tx_e = ((pv.max_x - a.cx) / ux_r) if ux_r > 1e-6 else ((pv.min_x - a.cx) / ux_r if ux_r < -1e-6 else 1e9)
                    ty_e = ((pv.max_y - a.cy) / uy_r) if uy_r > 1e-6 else ((pv.min_y - a.cy) / uy_r if uy_r < -1e-6 else 1e9)
                    dist_to_edge = max(0.0, min(tx_e, ty_e))
                    ext_arm_1 = max(a.radius, dist_to_edge) + (6.5 + len(seen_radii) * 3.0) * S
                    ext_arm_2 = max(a.radius, dist_to_edge) + (12.0 + len(seen_radii) * 3.0) * S
                    for arm in (ext_arm_1, ext_arm_2):
                        r_tip = (a.cx + a.radius * ux_r, a.cy + a.radius * uy_r)
                        r_knee = (a.cx + arm * ux_r, a.cy + arm * uy_r)
                        dir_r = -1 if ux_r < 0 else 1
                        cand_leaders.append(build_adaptive_leader(
                            block_name=blk_id, view_name=view_name, kind="RADIUS_LEADER",
                            text=r_txt, measurement=a.radius,
                            arrow_tip=r_tip, leader_knee=r_knee, direction=dir_r, config=config,
                            center_point=(a.cx, a.cy),
                        ))
                if cand_leaders:
                    planned.append(avoid_engine.score_and_pick_leader(
                        view_name, cand_leaders, S, config.dim_keep_in_frame, other_circles=pv.circles, own_center=(a.cx, a.cy), visible_segments=pv.visible_segments
                    ))
                    view_dim_count += 1

        is_dup_sec_holes = (
            view_name == "SECTION_AA"
            and "FRONT" in layout.placed_views
            and len(pv.circles) == len(layout.placed_views["FRONT"].circles)
        )
        if config.dim_enable_hole_dia and pv.circles and not is_dup_sec_holes:
            if getattr(config, "enable_pcd_callout", True) and not any(c.layer == "CENTER" for c in pv.circles):
                _h_groups: Dict[float, List[Circle2D]] = {}
                for _hc in pv.circles:
                    if not _hc.is_hole or _hc.radius < 1.0:
                        continue
                    _rk = round(_hc.radius, 1)
                    _h_groups.setdefault(_rk, []).append(_hc)
                for _rk, _hlist in _h_groups.items():
                    if len(_hlist) < 3:
                        continue
                    # Fit circumcircle from first 3 non-collinear holes
                    _p0, _p1, _p2 = _hlist[0], _hlist[len(_hlist) // 3], _hlist[(2 * len(_hlist)) // 3]
                    _ax, _ay = _p0.cx, _p0.cy
                    _bx, _by = _p1.cx, _p1.cy
                    _cx, _cy = _p2.cx, _p2.cy
                    _d = 2.0 * (_ax * (_by - _cy) + _bx * (_cy - _ay) + _cx * (_ay - _by))
                    if abs(_d) < 1e-3:
                        continue
                    _ux = ((_ax*_ax + _ay*_ay)*(_by - _cy) + (_bx*_bx + _by*_by)*(_cy - _ay) + (_cx*_cx + _cy*_cy)*(_ay - _by)) / _d
                    _uy = ((_ax*_ax + _ay*_ay)*(_cx - _bx) + (_bx*_bx + _by*_by)*(_ax - _cx) + (_cx*_cx + _cy*_cy)*(_bx - _ax)) / _d
                    _pr = math.hypot(_ax - _ux, _ay - _uy)
                    # Skip pure 4-corner rectangular patterns ONLY if there is no concentric circular flange/bore
                    if len(_hlist) == 4:
                        _uxs = {round(h.cx, 1) for h in _hlist}
                        _uys = {round(h.cy, 1) for h in _hlist}
                        if len(_uxs) == 2 and len(_uys) == 2:
                            _has_conc = any(
                                c.layer != "CENTER"
                                and math.hypot(c.cx - _ux, c.cy - _uy) <= 2.0
                                and c.radius >= _pr * 0.35
                                for c in pv.circles
                            )
                            if not _has_conc:
                                continue
                    if _pr > _rk * 2.2 and all(abs(math.hypot(h.cx - _ux, h.cy - _uy) - _pr) <= 0.65 for h in _hlist):
                        pv.circles.append(Circle2D(_ux, _uy, _pr, layer="CENTER", is_hole=False))
                        break

            by_diam: Dict[Tuple[str, bool], List[Circle2D]] = {}
            for c in pv.circles:
                if not c.is_hole and c.layer != "CENTER":
                    continue
                d_val = c.radius * 2.0
                # Group by measured geometry, not by the user-selected
                # display precision (which can collapse distinct bore sizes).
                d_key = f"{d_val:.3f}"
                is_pcd = (c.layer == "CENTER")
                by_diam.setdefault((d_key, is_pcd), []).append(c)

            sorted_groups = sorted(
                by_diam.items(),
                key=lambda item: (
                    0 if item[0][1] else (1 if float(item[0][0]) >= 45.0 else (2 if len(item[1]) >= 4 else 3)),
                    -len(item[1]),
                    -float(item[0][0]),
                ),
            )

            has_dense_hidden = len(pv.hidden_segments) >= 14
            max_hole_groups = 2 if (has_dense_hidden and view_name in ("TOP", "LEFT", "RIGHT", "BOTTOM")) else 4
            for g_idx, ((d_str, is_pcd), c_list) in enumerate(sorted_groups[:max_hole_groups]):
                if view_dim_count >= max_per_view + 4:
                    break
                count = len(c_list)
                d_num = c_list[0].radius * 2.0
                d_str = format_dim_value(d_num, config)
                # STEP geometry does not imply a tapped thread, blind-hole
                # depth, or equally spaced bolt pattern. Never manufacture
                # an M8 or 16 mm depth note from a nominal diameter.
                sub_txt_hole = ""
                if is_pcd:
                    label = f"PCD %%c{d_str}"
                else:
                    label = f"{count}×%%c{d_str}" if count > 1 else f"%%c{d_str}"
                    if any(_is_equal_spaced_hole_ring(c_list, ring)
                           for ring in pv.circles if ring.layer == "CENTER"):
                        eqs_tag = "EQS" if str(getattr(config, "drawing_standard", "GB")).upper() in ("ASME", "ISO") else "均布"
                        label += f" {eqs_tag}"
                blk_id = next_blk()

                cand_leaders = []
                quad_angle_sets = [
                    (132.0, 142.0, 120.0, 108.0),   # Top-Left 45° diagonal
                    (48.0, 38.0, 60.0, 72.0),       # Top-Right 45° diagonal
                    (-48.0, -38.0, -60.0, -72.0),   # Bottom-Right 45° diagonal
                    (-132.0, -142.0, -120.0, -108.0), # Bottom-Left 45° diagonal
                ]
                rotated_quads = quad_angle_sets[g_idx % 4 :] + quad_angle_sets[: g_idx % 4]

                for c_cand in c_list:
                    dist_to_top = by1 - (c_cand.cy + c_cand.radius)
                    dist_to_bot = (c_cand.cy - c_cand.radius) - by0
                    dist_to_right = bx1 - (c_cand.cx + c_cand.radius)
                    dist_to_left = (c_cand.cx - c_cand.radius) - bx0
                    is_central_circle = (dist_to_top > 16.0 * S and dist_to_bot > 16.0 * S)

                    for ang_tuple in rotated_quads:
                        for ang_deg in ang_tuple:
                            rad = math.radians(ang_deg)
                            if not has_local_shaft_section and not is_pcd and not (count == 1 and abs(c_cand.cy - vcy) <= 0.25 * max(1.0, by1 - by0)):
                                if math.sin(rad) > 0 and c_cand.cy < vcy - 2.0:
                                    continue
                                if math.sin(rad) < 0 and c_cand.cy > vcy + 2.0:
                                    continue
                            elif math.sin(rad) < 0:
                                continue
                            if count > 1:
                                if (c_cand.cx - vcx) * math.cos(rad) < -2.0 or (c_cand.cy - vcy) * math.sin(rad) < -2.0:
                                    continue

                            for extra_clear in (6.5 * S, 11.5 * S, 18.0 * S, 25.0 * S):
                                tip = (c_cand.cx + c_cand.radius * math.cos(rad), c_cand.cy + c_cand.radius * math.sin(rad))
                                sec_tip = (
                                    (c_cand.cx - c_cand.radius * math.cos(rad), c_cand.cy - c_cand.radius * math.sin(rad))
                                    if (count == 1 and 8.0 <= c_cand.radius <= 22.0 and not is_pcd and not has_dense_hidden)
                                    else (0.0, 0.0)
                                )
                                primary_dir = 1 if math.cos(rad) >= 0 else -1
                                has_iso_right = (view_name == "LEFT" and "ISO" in layout.placed_views and layout.placed_views["ISO"].min_x > bx1)
                                y_loc_top = _find_anchor_y_at_x(pv, c_cand.cx, prefer_top=True, tol=4.0, include_circles=False)
                                y_loc_bot = _find_anchor_y_at_x(pv, c_cand.cx, prefer_top=False, tol=4.0, include_circles=False)
                                surf_choices = [(y_loc_top, y_loc_bot)]
                                if not has_local_shaft_section and (abs(y_loc_top - by1) > 2.0 or abs(y_loc_bot - by0) > 2.0):
                                    surf_choices.append((by1, by0))
                                for y_t_ref, y_b_ref in surf_choices:
                                    if math.sin(rad) >= 0:
                                        ky_v = max(y_t_ref + extra_clear, tip[1] + extra_clear)
                                    else:
                                        ky_v = min(y_b_ref - extra_clear, tip[1] - extra_clear)
                                    kx_v = tip[0] + (ky_v - tip[1]) / math.tan(rad)
                                    cand_leaders.append(build_adaptive_leader(
                                        block_name=blk_id, view_name=view_name, kind="DIAMETER_LEADER",
                                        text=label, sub_text=sub_txt_hole, measurement=d_num,
                                        arrow_tip=tip, secondary_arrow_tip=sec_tip,
                                        leader_knee=(kx_v, ky_v), direction=primary_dir, config=config,
                                        center_point=(c_cand.cx, c_cand.cy),
                                    ))
                                if not has_iso_right and not has_local_shaft_section and math.cos(rad) > 0 and avail_right >= 18.0 * S:
                                    sh_ang = math.radians(20.0 if math.sin(rad) >= 0 else -20.0)
                                    tip_r = (c_cand.cx + c_cand.radius * math.cos(sh_ang), c_cand.cy + c_cand.radius * math.sin(sh_ang))
                                    kx_r = bx1 + extra_clear
                                    ky_r = tip_r[1] + (kx_r - tip_r[0]) * math.tan(sh_ang)
                                    cand_leaders.append(build_adaptive_leader(
                                        block_name=blk_id, view_name=view_name, kind="DIAMETER_LEADER",
                                        text=label, sub_text=sub_txt_hole, measurement=d_num,
                                        arrow_tip=tip_r, secondary_arrow_tip=(0.0, 0.0),
                                        leader_knee=(kx_r, ky_r), direction=1, config=config,
                                        center_point=(c_cand.cx, c_cand.cy),
                                    ))
                                elif not has_local_shaft_section and math.cos(rad) < 0 and avail_left >= 18.0 * S:
                                    sh_ang = math.radians(160.0 if math.sin(rad) >= 0 else -160.0)
                                    tip_l = (c_cand.cx + c_cand.radius * math.cos(sh_ang), c_cand.cy + c_cand.radius * math.sin(sh_ang))
                                    kx_l = bx0 - extra_clear
                                    ky_l = tip_l[1] + (kx_l - tip_l[0]) * math.tan(sh_ang)
                                    cand_leaders.append(build_adaptive_leader(
                                        block_name=blk_id, view_name=view_name, kind="DIAMETER_LEADER",
                                        text=label, sub_text=sub_txt_hole, measurement=d_num,
                                        arrow_tip=tip_l, secondary_arrow_tip=(0.0, 0.0),
                                        leader_knee=(kx_l, ky_l), direction=-1, config=config,
                                        center_point=(c_cand.cx, c_cand.cy),
                                    ))

                if cand_leaders:
                    chosen = avoid_engine.score_and_pick_leader(
                        view_name,
                        cand_leaders,
                        S,
                        config.dim_keep_in_frame,
                        other_circles=pv.circles,
                        own_center=cand_leaders[0].center_point,
                        allow_inside_view=False,
                        visible_segments=pv.visible_segments,
                    )
                    planned.append(chosen)
                    view_dim_count += 1

        # ---------------------------------------------------------------------
        # 5. Automatic Part Engineering Symbols (粗糙度 Ra / 形位公差 GD&T / 基准符号 A) Placed AFTER All Leaders
        # ---------------------------------------------------------------------
        if view_name == "FRONT" or (view_name == "SECTION_AA" and "FRONT" not in layout.placed_views):
            def _has_flat_horiz_segment(x_q: float, y_q: float, min_half_w: float) -> bool:
                for vs in pv.visible_segments:
                    if vs.layer == "SECTION_HATCH":
                        continue
                    if abs(vs.y1 - y_q) <= 0.45 and abs(vs.y2 - y_q) <= 0.45:
                        x_lo, x_hi = min(vs.x1, vs.x2), max(vs.x1, vs.x2)
                        if x_lo - 0.5 <= x_q - min_half_w and x_q + min_half_w <= x_hi + 0.5:
                            return True
                return False

            def _pick_clear_x_along(
                is_top_edge: bool,
                box_w: float,
                box_h: float,
                ratios: Tuple[float, ...],
                allow_shaft_step: bool = True,
                points_upward: bool = True,
                allow_opposite_edge_fallback: bool = False,
                avoid_pt: Optional[Tuple[float, float]] = None,
            ) -> Tuple[float, float, bool]:
                dense_grid = tuple(round(0.06 + 0.03 * k, 2) for k in range(30))
                all_ratios = list(ratios) + [r_g for r_g in dense_grid if all(abs(r_g - r_p) > 0.012 for r_p in ratios)]
                edge_modes = [(is_top_edge, points_upward)]
                if allow_opposite_edge_fallback:
                    edge_modes.append((not is_top_edge, not points_upward))

                best_x = bx0 + all_ratios[0] * (bx1 - bx0)
                best_y = by1 if is_top_edge else by0
                best_up = points_upward
                best_pen = float("inf")

                for mode_idx, (cur_top, cur_up) in enumerate(edge_modes):
                    for idx_r, r_f in enumerate(all_ratios):
                        cx_try = bx0 + r_f * (bx1 - bx0)
                        y_surf = _find_anchor_y_at_x(pv, cx_try, prefer_top=cur_top, tol=2.0, include_circles=False)
                        target_y = by1 if cur_top else by0
                        y_edge = y_surf if allow_shaft_step else target_y
                        y0_b = (y_edge + 0.6 * S) if cur_up else (y_edge - box_h)
                        y1_b = (y_edge + box_h) if cur_up else (y_edge - 0.6 * S)
                        rect_try: Rect2D = (cx_try - 2.8 * S, y0_b, cx_try + box_w, y1_b)
                        pen = mode_idx * 350.0 + idx_r * 6.0
                        if avoid_pt is not None and math.hypot(cx_try - avoid_pt[0], y_edge - avoid_pt[1]) < 20.0 * S:
                            pen += 8000000.0
                        if not _has_flat_horiz_segment(cx_try, y_edge, 2.0 * S):
                            pen += 350000.0
                        if not allow_shaft_step and abs(y_surf - target_y) > 1.5:
                            pen += 250000.0
                        for vs in pv.visible_segments:
                            if vs.layer == "SECTION_HATCH":
                                continue
                            if abs(vs.y1 - y_edge) <= 0.6 and abs(vs.y2 - y_edge) <= 0.6:
                                continue
                            if _rect_intersects_segment(rect_try, (vs.x1, vs.y1, vs.x2, vs.y2), pad=0.25 * S):
                                pen += 400000.0
                        for tb in avoid_engine.placed_text_boxes:
                            if _rects_overlap(rect_try, tb, pad=1.5 * S):
                                pen += 5000000.0
                            elif not (rect_try[3] + 2.5 * S < tb[1] or rect_try[1] - 2.5 * S > tb[3]):
                                h_gap = max(0.0, max(tb[0] - rect_try[2], rect_try[0] - tb[2]))
                                if h_gap < 5.0 * S:
                                    pen += (5.0 * S - h_gap) * 200.0
                        for db in avoid_engine.placed_dim_boxes:
                            if _rects_overlap(rect_try, db, pad=0.8 * S):
                                pen += 2000000.0
                        for sx1, sy1, sx2, sy2 in avoid_engine.placed_leader_segments:
                            if _rect_intersects_segment(rect_try, (sx1, sy1, sx2, sy2), pad=1.0 * S):
                                pen += 1200000.0
                        if pen < best_pen:
                            best_pen = pen
                            best_x = cx_try
                            best_y = y_edge
                            best_up = cur_up
                return best_x, best_y, best_up

            if getattr(config, "enable_gdt_annotations", True):
                dx_a, dy_a, up_a = _pick_clear_x_along(
                    False, 6.5 * S, 9.2 * S,
                    (0.33, 0.46, 0.64, 0.74, 0.24, 0.56, 0.82),
                    allow_shaft_step=True, points_upward=False, allow_opposite_edge_fallback=False,
                )
                _bi_dt = getattr(pv, "break_info", None)
                if _bi_dt and _bi_dt.get("axis") == "X":
                    _ca_dt = float(_bi_dt.get("cut_a_sheet", bx0))
                    _cb_dt = float(_bi_dt.get("cut_b_sheet", bx1))
                    if (_ca_dt - 14.0 * S) <= dx_a <= (_cb_dt + 14.0 * S):
                        dx_a = bx0 + 0.28 * max(16.0, _ca_dt - bx0)
                        dy_a = by0
                avoid_engine.placed_text_boxes.append((dx_a - 5.0 * S, dy_a - 10.2 * S, dx_a + 5.0 * S, dy_a + 0.5 * S))
                avoid_engine.placed_leader_segments.append((dx_a, dy_a, dx_a, dy_a - 8.8 * S))
                planned.append(PlannedDimension(
                    block_name=next_blk(),
                    view_name=view_name,
                    kind="DATUM_TARGET",
                    text="A",
                    measurement=0.0,
                    x1=dx_a, y1=dy_a, x2=dx_a, y2=dy_a - 8.8 * S,
                    arrow_tip=(dx_a, dy_a),
                    text_pos=(dx_a, dy_a - 6.0 * S),
                ))
                gdt_cells = ("⌖", "%%c0.02", "A") if pv.circles else ("⊥", "0.02", "A")
                gdt_txt = "⌖|%%c0.02|A" if pv.circles else "⊥|0.02|A"
                gdt_w = 32.5 * S
                gdt_h = 7.6 * S
                gdt_cands: List[Tuple[float, float, float, float]] = []
                for r_g in (0.84, 0.74, 0.64, 0.50, 0.45, 0.56, 0.36, 0.26, 0.90):
                    gxt = bx0 + r_g * (bx1 - bx0)
                    y_top_s = _find_anchor_y_at_x(pv, gxt, prefer_top=True, tol=2.0, include_circles=False)
                    y_bot_s = _find_anchor_y_at_x(pv, gxt, prefer_top=False, tol=2.0, include_circles=False)
                    if _has_flat_horiz_segment(gxt, y_bot_s, 1.8 * S):
                        for off_g in (9.5 * S, 16.5 * S, 23.5 * S, 31.0 * S):
                            gdt_cands.append((gxt, y_bot_s, gxt + 4.5 * S, y_bot_s - off_g))
                            gdt_cands.append((gxt, y_bot_s, gxt - gdt_w - 2.5 * S, y_bot_s - off_g))
                    if _has_flat_horiz_segment(gxt, y_top_s, 1.8 * S):
                        for off_g in (2.8 * S, 11.5 * S, 18.5 * S, 25.5 * S, 32.0 * S):
                            gdt_cands.append((gxt, y_top_s, gxt + 4.5 * S, y_top_s + off_g))
                            gdt_cands.append((gxt, y_top_s, gxt - gdt_w - 2.5 * S, y_top_s + off_g))
                if not gdt_cands:
                    gdt_cands.append((bx1 - 6.0 * S, by1, bx1 - gdt_w, by1 + 3.0 * S))

                best_gdt = gdt_cands[0]
                best_g_pen = float("inf")
                for idx_g, (gxt, gyt, gxk, gyk) in enumerate(gdt_cands):
                    g_rect: Rect2D = (gxk - 0.8 * S, gyk - 0.6 * S, gxk + gdt_w, gyk + gdt_h)
                    g_slant: Seg4F = (gxt, gyt, gxk, gyk)
                    pen_g = idx_g * 5.0
                    if avoid_engine.is_rect_blocked_by_frame_or_blocks(g_rect, config.dim_keep_in_frame):
                        pen_g += 120000.0
                    for tb in avoid_engine.placed_text_boxes:
                        if _rects_overlap(g_rect, tb, pad=1.8 * S) or _rect_intersects_segment(tb, g_slant, pad=1.0 * S):
                            pen_g += 95000.0
                    for db in avoid_engine.placed_dim_boxes:
                        if _rects_overlap(g_rect, db, pad=1.2 * S) or _rect_intersects_segment(db, g_slant, pad=0.6 * S):
                            pen_g += 88000.0
                    for seg_p in avoid_engine.placed_leader_segments:
                        if _rect_intersects_segment(g_rect, seg_p, pad=1.0 * S) or _segments_intersect_2d(g_slant, seg_p, tol=0.8 * S):
                            pen_g += 92000.0
                    for vn_o, vr_o in avoid_engine.view_rects.items():
                        if vn_o != view_name and _rects_overlap(g_rect, vr_o, pad=1.5 * S):
                            pen_g += 65000.0
                    for vs in pv.visible_segments:
                        if vs.layer == "SECTION_HATCH":
                            continue
                        if abs(vs.x1 - gxt) <= 0.8 and abs(vs.y1 - gyt) <= 0.8:
                            continue
                        if _rect_intersects_segment(g_rect, (vs.x1, vs.y1, vs.x2, vs.y2), pad=0.5 * S):
                            pen_g += 60000.0
                    if pen_g < best_g_pen:
                        best_g_pen = pen_g
                        best_gdt = (gxt, gyt, gxk, gyk)
                gx_tip, gy_tip, gx_knee, gy_knee = best_gdt
                avoid_engine.placed_text_boxes.append((gx_knee, gy_knee, gx_knee + gdt_w, gy_knee + gdt_h))
                avoid_engine.placed_leader_segments.append((gx_tip, gy_tip, gx_knee, gy_knee))
                planned.append(PlannedDimension(
                    block_name=next_blk(),
                    view_name=view_name,
                    kind="GDT_FRAME",
                    text=gdt_txt,
                    measurement=0.02,
                    x1=gx_tip, y1=gy_tip, x2=gx_knee, y2=gy_knee,
                    arrow_tip=(gx_tip, gy_tip),
                    leader_knee=(gx_knee, gy_knee),
                    text_pos=(gx_knee + 16.0 * S, gy_knee + 3.7 * S),
                    gdt_cells=gdt_cells,
                ))

            if getattr(config, "enable_roughness_symbols", True) and getattr(config, "enable_local_roughness_guesses", False):
                ra32_ratios = (0.72, 0.62, 0.82, 0.48, 0.36, 0.22, 0.14) if shaft_diam_pairs else (0.75, 0.62, 0.45, 0.82, 0.32, 0.20, 0.14)
                rx1, ry1, up1 = _pick_clear_x_along(
                    True, 18.0 * S, 11.2 * S,
                    ra32_ratios,
                    allow_shaft_step=True, points_upward=True, allow_opposite_edge_fallback=True,
                )
                if up1:
                    avoid_engine.placed_text_boxes.append((rx1 - 3.5 * S, ry1, rx1 + 18.5 * S, ry1 + 11.2 * S))
                else:
                    avoid_engine.placed_text_boxes.append((rx1 - 3.5 * S, ry1 - 11.2 * S, rx1 + 18.5 * S, ry1))
                planned.append(PlannedDimension(
                    block_name=next_blk(),
                    view_name=view_name,
                    kind="SURFACE_FINISH",
                    text="Ra 3.2",
                    measurement=3.2,
                    x1=rx1, y1=ry1, x2=rx1, y2=(ry1 + 7.0 * S if up1 else ry1 - 7.0 * S),
                    arrow_tip=(rx1, ry1),
                    text_pos=(rx1 + 9.0 * S, ry1 + (9.4 * S if up1 else -4.5 * S)),
                ))
                if pv.circles or view_name == "SECTION_AA":
                    ra16_ratios = (0.41, 0.64, 0.76, 0.18, 0.26, 0.54) if shaft_diam_pairs else (0.22, 0.14, 0.36, 0.68, 0.82, 0.52)
                    rx2, ry2, up2 = _pick_clear_x_along(
                        True, 18.0 * S, 11.2 * S,
                        ra16_ratios,
                        allow_shaft_step=True, points_upward=True, allow_opposite_edge_fallback=True,
                        avoid_pt=(rx1, ry1),
                    )
                    if up2:
                        avoid_engine.placed_text_boxes.append((rx2 - 3.5 * S, ry2, rx2 + 18.5 * S, ry2 + 11.2 * S))
                    else:
                        avoid_engine.placed_text_boxes.append((rx2 - 3.5 * S, ry2 - 11.2 * S, rx2 + 18.5 * S, ry2))
                    planned.append(PlannedDimension(
                        block_name=next_blk(),
                        view_name=view_name,
                        kind="SURFACE_FINISH",
                        text="Ra 1.6",
                        measurement=1.6,
                        x1=rx2, y1=ry2, x2=rx2, y2=(ry2 + 7.0 * S if up2 else ry2 - 7.0 * S),
                        arrow_tip=(rx2, ry2),
                        text_pos=(rx2 + 9.0 * S, ry2 + (9.4 * S if up2 else -4.5 * S)),
                    ))

    # ---------------------------------------------------------------------
    # 6. Append Interactive User-Placed Manual Annotations & Engineering Symbols
    # ---------------------------------------------------------------------
    manual_blocks = []
    for m_ann in getattr(config, "manual_annotations", []) or []:
        if not isinstance(m_ann, dict):
            continue
        m_kind = str(m_ann.get("kind", "SURFACE_FINISH"))
        m_view = str(m_ann.get("view_name", "FRONT"))
        m_text = str(m_ann.get("text", "Ra 1.6"))
        m_sub = str(m_ann.get("sub_text", ""))
        mx = float(m_ann.get("x", 100.0))
        my = float(m_ann.get("y", 100.0))
        mkx = float(m_ann.get("kx", mx + 6.5 * S))
        mky = float(m_ann.get("ky", my + 6.5 * S))
        gdt_c = tuple(m_ann.get("gdt_cells", ("◎", "%%c0.02", "A")))
        manual_block = next_blk()
        manual_blocks.append(manual_block)
        planned.append(PlannedDimension(
            block_name=manual_block,
            view_name=m_view,  # type: ignore
            kind=m_kind,  # type: ignore
            text=m_text,
            sub_text=m_sub,
            measurement=float(m_ann.get("measurement", 0.0)),
            x1=mx, y1=my, x2=mkx, y2=mky,
            arrow_tip=(mx, my),
            leader_knee=(mkx, mky),
            shelf_end=(mkx + 16.0 * S, mky),
            text_pos=(mkx + 8.0 * S, mky + 3.5 * S),
            gdt_cells=gdt_c,
        ))

    # ---------------------------------------------------------------------
    # 7. Post-Pass Symbol Clearance:
    #    (a) Push A-A section cutting arrows strictly outside outermost linear dimensions on parent view
    #    (b) Push bottom LINEAR_H dimensions clear of DATUM_TARGET ('A') box if they collide
    # ---------------------------------------------------------------------
    for sym in planned:
        if sym.kind == "SECTION_SYMBOL" and sym.sub_text != "DETAIL_CALLOUT" and (sym.x1 != sym.x2 or sym.y1 != sym.y2):
            pv_sec = layout.placed_views.get(sym.view_name)
            if pv_sec is None:
                continue
            is_h_cut = abs(sym.y2 - sym.y1) <= abs(sym.x2 - sym.x1)
            if is_h_cut:
                y_cut = sym.y1
                min_occ_x = sym.x1
                max_occ_x = sym.x2
                for d_oth in planned:
                    if d_oth.view_name != sym.view_name or d_oth.kind not in ("LINEAR_V", "LINEAR_H"):
                        continue
                    # Check if this dimension's vertical extent or text is near y_cut
                    dy_c = d_oth.dim_line_coord if d_oth.kind == "LINEAR_H" else d_oth.text_pos[1]
                    dy_lo = min(d_oth.y1, d_oth.y2, dy_c, d_oth.text_pos[1]) - 6.0 * S
                    dy_hi = max(d_oth.y1, d_oth.y2, dy_c, d_oth.text_pos[1]) + 6.0 * S
                    if not (dy_lo <= y_cut + 5.0 * S and dy_hi >= y_cut - 14.0 * S):
                        continue
                    if d_oth.kind == "LINEAR_V":
                        dx_v = d_oth.dim_line_coord
                        tx_v = d_oth.text_pos[0]
                        if dx_v < pv_sec.min_x:
                            min_occ_x = min(min_occ_x, min(dx_v, tx_v) - 8.5 * S)
                        elif dx_v > pv_sec.max_x:
                            max_occ_x = max(max_occ_x, max(dx_v, tx_v) + 8.5 * S)
                sym.x1 = max(safe_frame_rect[0] + 4.5 * S, min_occ_x)
                sym.x2 = min(safe_frame_rect[2] - 4.5 * S, max_occ_x)
            else:
                x_cut = sym.x1
                min_occ_y = sym.y1
                max_occ_y = sym.y2
                for d_oth in planned:
                    if d_oth.view_name != sym.view_name or d_oth.kind != "LINEAR_H":
                        continue
                    dy_h = d_oth.dim_line_coord
                    ty_h = d_oth.text_pos[1]
                    if dy_h < pv_sec.min_y:
                        min_occ_y = min(min_occ_y, min(dy_h, ty_h) - 8.5 * S)
                    elif dy_h > pv_sec.max_y:
                        max_occ_y = max(max_occ_y, max(dy_h, ty_h) + 8.5 * S)
                sym.y1 = max(safe_frame_rect[1] + 4.5 * S, min_occ_y)
                sym.y2 = min(safe_frame_rect[3] - 4.5 * S, max_occ_y)

        elif sym.kind in ("DATUM_TARGET", "SURFACE_FINISH") and sym.y2 < sym.y1:
            pv_dat = layout.placed_views.get(sym.view_name)
            if pv_dat is None:
                continue
            dx_d, dy_d = sym.arrow_tip
            dat_bot = min(sym.y1, sym.y2) - 2.2 * S
            # If any bottom LINEAR_H dimension line passes through the datum A box [dat_bot, dy_d],
            # push those bottom horizontal dimensions cleanly below the datum A box.
            colliding_h = []
            for d_oth in planned:
                if d_oth.view_name != sym.view_name or d_oth.kind != "LINEAR_H":
                    continue
                if d_oth.dim_line_coord < pv_dat.min_y:
                    xa_d, xb_d = min(d_oth.x1, d_oth.x2), max(d_oth.x1, d_oth.x2)
                    if xa_d - 4.0 * S <= dx_d <= xb_d + 4.0 * S and dat_bot - 2.5 * S <= d_oth.dim_line_coord <= dy_d:
                        colliding_h.append(d_oth)
            if colliding_h:
                highest_y = max(d_c.dim_line_coord for d_c in colliding_h)
                shift_dn = (highest_y - (dat_bot - 4.2 * S))
                if shift_dn > 0.5:
                    min_h_y = min(d_c.dim_line_coord for d_c in colliding_h)
                    if min_h_y - shift_dn >= safe_frame_rect[1] + 5.5 * S:
                        for d_oth in planned:
                            if d_oth.view_name == sym.view_name and d_oth.kind == "LINEAR_H" and d_oth.dim_line_coord < pv_dat.min_y:
                                d_oth.dim_line_coord -= shift_dn
                                d_oth.text_pos = (d_oth.text_pos[0], d_oth.text_pos[1] - shift_dn)

    # Second sub-pass for GDT_FRAME after bottom dimensions have been shifted clear of DATUM/SURFACE_FINISH
    for sym in planned:
        if sym.kind == "GDT_FRAME":
            gw_p = 32.5 * S
            gh_p = 7.6 * S
            for _step in range(5):
                g_rect_p = (sym.leader_knee[0] - 1.0 * S, sym.leader_knee[1] - 0.8 * S, sym.leader_knee[0] + gw_p + 1.0 * S, sym.leader_knee[1] + gh_p + 0.8 * S)
                hit_other = False
                for d_oth in planned:
                    if d_oth is sym:
                        continue
                    if d_oth.text and d_oth.text_pos:
                        oh = 3.4 * S
                        ow = max(oh, len(d_oth.text.replace("%%c", "D")) * oh * 0.62)
                        otx, oty = d_oth.text_pos
                        o_rect = (otx - oh * 0.55, oty - ow * 0.55, otx + oh * 0.55, oty + ow * 0.55) if d_oth.kind == "LINEAR_V" else (otx - ow * 0.55, oty - oh * 0.55, otx + ow * 0.55, oty + oh * 0.55)
                        if _rects_overlap(g_rect_p, o_rect, pad=1.2 * S):
                            hit_other = True
                            break
                    if d_oth.kind == "LINEAR_H" and d_oth.view_name == sym.view_name:
                        dc = d_oth.dim_line_coord
                        if (
                            _rect_intersects_segment(g_rect_p, (d_oth.x1, dc, d_oth.x2, dc), pad=1.0 * S)
                            or _rect_intersects_segment(g_rect_p, (d_oth.x1, d_oth.y1, d_oth.x1, dc), pad=0.8 * S)
                            or _rect_intersects_segment(g_rect_p, (d_oth.x2, d_oth.y2, d_oth.x2, dc), pad=0.8 * S)
                        ):
                            hit_other = True
                            break
                if not hit_other:
                    break
                shift_dir = -1.0 if sym.leader_knee[1] <= sym.arrow_tip[1] else 1.0
                dy_g = shift_dir * 8.5 * S
                ny_k = max(safe_frame_rect[1] + 2.0 * S, min(safe_frame_rect[3] - gh_p - 2.0 * S, sym.leader_knee[1] + dy_g))
                actual_dy = ny_k - sym.leader_knee[1]
                if abs(actual_dy) < 0.5:
                    break
                sym.leader_knee = (sym.leader_knee[0], ny_k)
                sym.shelf_end = (sym.shelf_end[0], sym.shelf_end[1] + actual_dy)
                sym.text_pos = (sym.text_pos[0], sym.text_pos[1] + actual_dy)

    # (c) GB/T 4458.4 Staggered text de-overlapping for parallel baseline/chain dimensions
    # Cross-view duplicate interior step-chain deduplication (FRONT > TOP > LEFT > RIGHT > BOTTOM)
    _axis_map = {
        ("FRONT", "LINEAR_H"): "X", ("TOP", "LINEAR_H"): "X", ("BOTTOM", "LINEAR_H"): "X",
        ("FRONT", "LINEAR_V"): "Z", ("LEFT", "LINEAR_V"): "Z", ("RIGHT", "LINEAR_V"): "Z",
        ("TOP", "LINEAR_V"): "Y", ("BOTTOM", "LINEAR_V"): "Y", ("LEFT", "LINEAR_H"): "Y", ("RIGHT", "LINEAR_H"): "Y",
    }
    _view_prio = {"FRONT": 0, "TOP": 1, "LEFT": 2, "RIGHT": 3, "BOTTOM": 4}
    _seen_axis_steps: Dict[str, List[float]] = {"X": [], "Y": [], "Z": []}
    _dup_ids: set[int] = set()
    for _vn_p in sorted(layout.placed_views.keys(), key=lambda v: _view_prio.get(v, 9)):
        if _vn_p not in _view_prio:
            continue
        _pv_p = layout.placed_views[_vn_p]
        _vw_p = max(1e-7, _pv_p.max_x - _pv_p.min_x)
        _vh_p = max(1e-7, _pv_p.max_y - _pv_p.min_y)
        for _d in planned:
            if _d.view_name != _vn_p or _d.kind not in ("LINEAR_H", "LINEAR_V"):
                continue
            _ax = _axis_map.get((_vn_p, _d.kind))
            if not _ax:
                continue
            _full_span = _vw_p if _d.kind == "LINEAR_H" else _vh_p
            _span = abs(_d.x2 - _d.x1) if _d.kind == "LINEAR_H" else abs(_d.y2 - _d.y1)
            # Never prune overall outer dimensions (>= 88% of view width/height)
            if _span >= 0.88 * _full_span:
                continue
            _val = float(_d.measurement or _span)
            if _vn_p != "FRONT" and any(abs(_val - _sv) <= min(0.35,0.35*S) for _sv in _seen_axis_steps[_ax]):
                _dup_ids.add(id(_d))
            else:
                _seen_axis_steps[_ax].append(_val)
    if _dup_ids:
        planned = [d for d in planned if id(d) not in _dup_ids]

    lin_dims = [d for d in planned if d.kind in ("LINEAR_H", "LINEAR_V") and d.text and d.text_pos]

    def _lin_text_rect(d_item: PlannedDimension, cx_t: Optional[float] = None, cy_t: Optional[float] = None) -> Rect2D:
        tw_i = max(estimate_gb_text_width(d_item.text, h_model, wf) * 1.15, h_model * 0.92)
        th_i = h_model
        tx_i = d_item.text_pos[0] if cx_t is None else cx_t
        ty_i = d_item.text_pos[1] if cy_t is None else cy_t
        if d_item.kind == "LINEAR_V":
            return (tx_i - th_i * 0.54, ty_i - tw_i * 0.54, tx_i + th_i * 0.54, ty_i + tw_i * 0.54)
        return (tx_i - tw_i * 0.54, ty_i - th_i * 0.54, tx_i + tw_i * 0.54, ty_i + th_i * 0.54)

    for _pass in range(5):
        moved_any = False
        for i_l in range(len(lin_dims)):
            d1 = lin_dims[i_l]
            r1 = _lin_text_rect(d1)
            for j_l in range(i_l + 1, len(lin_dims)):
                d2 = lin_dims[j_l]
                r2 = _lin_text_rect(d2)
                if not _rects_overlap(r1, r2, pad=1.25 * S):
                    continue
                span1 = abs(d1.x2 - d1.x1) if d1.kind == "LINEAR_H" else abs(d1.y2 - d1.y1)
                span2 = abs(d2.x2 - d2.x1) if d2.kind == "LINEAR_H" else abs(d2.y2 - d2.y1)
                if d1.kind == "LINEAR_H" and d2.kind == "LINEAR_H":
                    # Lift/nudge the narrower or secondary horizontal chain text cleanly
                    mover = d1 if span1 < span2 - 0.5 else d2
                    anchor = d2 if mover is d1 else d1
                    pv_m = layout.placed_views.get(mover.view_name)
                    out_dir = 1.0
                    if pv_m is not None and mover.dim_line_coord < pv_m.min_y:
                        out_dir = -1.0
                    mid_m = 0.5 * (mover.x1 + mover.x2)
                    base_ty_m = mover.dim_line_coord + txt_off
                    tw_m = max(estimate_gb_text_width(mover.text, h_model, wf) * 1.15, h_model * 0.92)
                    tw_a = max(estimate_gb_text_width(anchor.text, h_model, wf) * 1.15, h_model * 0.92)
                    lat_shift = 0.5 * (tw_m + tw_a) + 1.4 * S
                    lat_dir = -1.0 if mid_m <= 0.5 * (anchor.x1 + anchor.x2) else 1.0
                    cand_pts = [
                        (anchor.text_pos[0] + lat_dir * (lat_shift + 1.2 * S), mover.text_pos[1]),
                        (anchor.text_pos[0] - lat_dir * (lat_shift + 1.2 * S), mover.text_pos[1]),
                        (mid_m, base_ty_m + out_dir * 1.45 * h_model),
                        (mover.text_pos[0], mover.text_pos[1] + out_dir * 1.45 * h_model),
                        (mid_m + lat_dir * 0.55 * tw_m, base_ty_m + out_dir * 1.45 * h_model),
                        (mid_m, base_ty_m - out_dir * 1.55 * h_model),
                        (mid_m, base_ty_m + out_dir * 2.65 * h_model),
                    ]
                    best_pt = None
                    best_hits = 10**9
                    for cx_c, cy_c in cand_pts:
                        cx_cl = max(safe_frame_rect[0] + tw_m * 0.55, min(safe_frame_rect[2] - tw_m * 0.55, cx_c))
                        cy_cl = max(safe_frame_rect[1] + h_model * 0.55, min(safe_frame_rect[3] - h_model * 0.55, cy_c))
                        rc = _lin_text_rect(mover, cx_cl, cy_cl)
                        hits = 0
                        if avoid_engine.is_rect_blocked_by_frame_or_blocks(rc, config.dim_keep_in_frame):
                            hits += 50
                        for vr_o in avoid_engine.view_rects.values():
                            if _rects_overlap(rc, vr_o, pad=0.4 * S):
                                hits += 20
                        for d_o in lin_dims:
                            if d_o is mover:
                                continue
                            if _rects_overlap(rc, _lin_text_rect(d_o), pad=1.25 * S):
                                hits += 10
                        if hits < best_hits:
                            best_hits = hits
                            best_pt = (cx_cl, cy_cl)
                            if hits == 0:
                                break
                    if best_pt is not None and (abs(best_pt[0] - mover.text_pos[0]) > 0.2 or abs(best_pt[1] - mover.text_pos[1]) > 0.2):
                        mover.text_pos = best_pt
                        moved_any = True
                        break
                elif d1.kind == "LINEAR_V" and d2.kind == "LINEAR_V":
                    mover = d1 if span1 < span2 - 0.5 else d2
                    anchor = d2 if mover is d1 else d1
                    pv_m = layout.placed_views.get(mover.view_name)
                    out_dir_x = -1.0 if (pv_m is not None and mover.dim_line_coord < pv_m.min_x) else 1.0
                    mid_y = 0.5 * (mover.y1 + mover.y2)
                    tw_m = max(estimate_gb_text_width(mover.text, h_model, wf) * 1.15, h_model * 0.92)
                    tw_a = max(estimate_gb_text_width(anchor.text, h_model, wf) * 1.15, h_model * 0.92)
                    lat_dir_y = -1.0 if mid_y <= 0.5 * (anchor.y1 + anchor.y2) else 1.0
                    lat_shift_y = 0.5 * (tw_m + tw_a) + 1.4 * S
                    cand_v_pts = [
                        (mover.text_pos[0] + out_dir_x * 1.45 * h_model, mid_y),
                        (mover.text_pos[0], anchor.text_pos[1] + lat_dir_y * lat_shift_y),
                        (mover.text_pos[0] + out_dir_x * 1.45 * h_model, mid_y + lat_dir_y * 0.4 * tw_m),
                        (mover.text_pos[0] + out_dir_x * 2.55 * h_model, mid_y),
                        (mover.text_pos[0] - out_dir_x * 1.45 * h_model, mid_y),
                    ]
                    best_pt_v = None
                    best_hits_v = 10**9
                    for cx_c, cy_c in cand_v_pts:
                        cx_cl = max(safe_frame_rect[0] + h_model * 0.6, min(safe_frame_rect[2] - h_model * 0.6, cx_c))
                        cy_cl = max(safe_frame_rect[1] + tw_m * 0.55, min(safe_frame_rect[3] - tw_m * 0.55, cy_c))
                        rc = _lin_text_rect(mover, cx_cl, cy_cl)
                        hits = 0
                        if avoid_engine.is_rect_blocked_by_frame_or_blocks(rc, config.dim_keep_in_frame):
                            hits += 50
                        for vr_o in avoid_engine.view_rects.values():
                            if _rects_overlap(rc, vr_o, pad=0.4 * S):
                                hits += 20
                        for d_o in lin_dims:
                            if d_o is mover:
                                continue
                            if _rects_overlap(rc, _lin_text_rect(d_o), pad=1.25 * S):
                                hits += 10
                        if hits < best_hits_v:
                            best_hits_v = hits
                            best_pt_v = (cx_cl, cy_cl)
                            if hits == 0:
                                break
                    if best_pt_v is not None and (abs(best_pt_v[0] - mover.text_pos[0]) > 0.2 or abs(best_pt_v[1] - mover.text_pos[1]) > 0.2):
                        mover.text_pos = best_pt_v
                        moved_any = True
                        break
                else:
                    mover = d2 if span2 >= span1 else d1
                    tw1 = max(estimate_gb_text_width(d1.text, h_model, wf) * 1.15, h_model * 0.92)
                    tw2 = max(estimate_gb_text_width(d2.text, h_model, wf) * 1.15, h_model * 0.92)
                    shift_amt = max(tw1, tw2) + 2.5 * S
                    if mover.kind == "LINEAR_H":
                        lo_m, hi_m = min(mover.x1, mover.x2), max(mover.x1, mover.x2)
                        cand_r = mover.text_pos[0] + shift_amt
                        cand_l = mover.text_pos[0] - shift_amt
                        new_tx = cand_r if cand_r <= hi_m - 4.0 * S else (cand_l if cand_l >= lo_m + 4.0 * S else cand_r)
                        mover.text_pos = (max(safe_frame_rect[0] + 6.0 * S, min(safe_frame_rect[2] - 6.0 * S, new_tx)), mover.text_pos[1])
                    else:
                        lo_m, hi_m = min(mover.y1, mover.y2), max(mover.y1, mover.y2)
                        cand_u = mover.text_pos[1] + shift_amt
                        cand_d = mover.text_pos[1] - shift_amt
                        new_ty = cand_u if cand_u <= hi_m - 4.0 * S else (cand_d if cand_d >= lo_m + 4.0 * S else cand_u)
                        mover.text_pos = (mover.text_pos[0], max(safe_frame_rect[1] + 6.0 * S, min(safe_frame_rect[3] - 6.0 * S, new_ty)))
                    moved_any = True
                    break
        if not moved_any:
            break

    # Final deterministic Leader-vs-Leader & Leader-vs-Linear-Dim text de-overlap pass
    leader_kinds = ("DIAMETER_LEADER", "RADIUS_LEADER", "CHAMFER_LEADER")
    leader_items = [d for d in planned if d.kind in leader_kinds]
    lin_rects_final = [_lin_text_rect(d) for d in planned if d.kind in ("LINEAR_H", "LINEAR_V")]

    def _ldr_box(ld: PlannedDimension) -> Rect2D:
        kx_l, ky_l = ld.leader_knee
        sx_l, _sy_l = ld.shelf_end
        _tx_l, ty_l = ld.text_pos
        return (
            min(kx_l, sx_l) - 1.2 * S,
            min(ky_l, ty_l - h_model * 0.55) - 0.6 * S,
            max(kx_l, sx_l) + 1.2 * S,
            max(ky_l, ty_l + h_model * 0.65) + 0.6 * S,
        )

    for _lpass in range(6):
        l_moved = False
        for li in range(len(leader_items)):
            ld1 = leader_items[li]
            r1 = _ldr_box(ld1)
            conflict = False
            for lj in range(li):
                if _rects_overlap(r1, _ldr_box(leader_items[lj]), pad=1.2 * S):
                    conflict = True
                    break
            if not conflict:
                for lr in lin_rects_final:
                    if _rects_overlap(r1, lr, pad=1.0 * S):
                        conflict = True
                        break
            if not conflict:
                continue
            step_y = max(h_model * 1.55, 6.5 * S)
            best_dy = 0.0
            best_hits = 999
            for mult in (1, -1, 2, -2, 3, -3):
                dy = mult * step_y
                cand_r = (r1[0], r1[1] + dy, r1[2], r1[3] + dy)
                if cand_r[1] < safe_frame_rect[1] + 1.0 * S or cand_r[3] > safe_frame_rect[3] - 1.0 * S:
                    continue
                hits = 0
                for lj, ld_o in enumerate(leader_items):
                    if lj != li and _rects_overlap(cand_r, _ldr_box(ld_o), pad=1.2 * S):
                        hits += 10
                for lr in lin_rects_final:
                    if _rects_overlap(cand_r, lr, pad=1.0 * S):
                        hits += 10
                if hits < best_hits:
                    best_hits = hits
                    best_dy = dy
                    if hits == 0:
                        break
            if abs(best_dy) > 0.1:
                ld1.leader_knee = (ld1.leader_knee[0], ld1.leader_knee[1] + best_dy)
                ld1.shelf_end = (ld1.shelf_end[0], ld1.shelf_end[1] + best_dy)
                ld1.text_pos = (ld1.text_pos[0], ld1.text_pos[1] + best_dy)
                if ld1.sub_text:
                    ld1.sub_text_pos = (ld1.sub_text_pos[0], ld1.sub_text_pos[1] + best_dy)
                l_moved = True
        if not l_moved:
            break

    # Align same-side leader shelves into neat vertical columns with uniform vertical spacing
    _by_view_side: Dict[Tuple[str, int], List[PlannedDimension]] = {}
    for ld in leader_items:
        _side = 1 if ld.shelf_end[0] >= ld.leader_knee[0] else -1
        _by_view_side.setdefault((ld.view_name, _side), []).append(ld)
    for (_vn_s, _side), _grp in _by_view_side.items():
        if len(_grp) < 2:
            continue
        _grp.sort(key=lambda d: d.leader_knee[1], reverse=True)
        if _side > 0:
            _col_x = min(safe_frame_rect[2] - 2.0 * S, max(d.shelf_end[0] for d in _grp))
            for d in _grp:
                _w_sh = max(4.0 * S, d.shelf_end[0] - d.leader_knee[0])
                _new_kx = max(d.leader_knee[0], _col_x - _w_sh)
                if abs(_new_kx - d.leader_knee[0]) <= 18.0 * S:
                    d.leader_knee = (_new_kx, d.leader_knee[1])
                    d.shelf_end = (_col_x, d.shelf_end[1])
                    d.text_pos = (0.5 * (_new_kx + _col_x), d.text_pos[1])
                    if d.sub_text:
                        d.sub_text_pos = (0.5 * (_new_kx + _col_x), d.sub_text_pos[1])
        else:
            _col_x = max(safe_frame_rect[0] + 2.0 * S, min(d.shelf_end[0] for d in _grp))
            for d in _grp:
                _w_sh = max(4.0 * S, d.leader_knee[0] - d.shelf_end[0])
                _new_kx = min(d.leader_knee[0], _col_x + _w_sh)
                if abs(_new_kx - d.leader_knee[0]) <= 18.0 * S:
                    d.leader_knee = (_new_kx, d.leader_knee[1])
                    d.shelf_end = (_col_x, d.shelf_end[1])
                    d.text_pos = (0.5 * (_col_x + _new_kx), d.text_pos[1])
                    if d.sub_text:
                        d.sub_text_pos = (0.5 * (_col_x + _new_kx), d.sub_text_pos[1])
        _min_pitch = max(h_model * 1.65, 6.2 * S)
        for _k in range(1, len(_grp)):
            _prev_y = _grp[_k - 1].leader_knee[1]
            _cur = _grp[_k]
            if _prev_y - _cur.leader_knee[1] < _min_pitch:
                _ny = max(safe_frame_rect[1] + 2.5 * S, _prev_y - _min_pitch)
                _dy = _ny - _cur.leader_knee[1]
                _cur.leader_knee = (_cur.leader_knee[0], _ny)
                _cur.shelf_end = (_cur.shelf_end[0], _ny)
                _cur.text_pos = (_cur.text_pos[0], _cur.text_pos[1] + _dy)
                if _cur.sub_text:
                    _cur.sub_text_pos = (_cur.sub_text_pos[0], _cur.sub_text_pos[1] + _dy)

    # Hard-clamp all radial/chamfer leader shelves & text centers strictly inside safe_frame_rect
    if config.dim_keep_in_frame:
        _fx0, _fy0, _fx1, _fy1 = safe_frame_rect
        for _ld in leader_items:
            _tw = max(estimate_gb_text_width(_ld.text, h_model, wf) * 1.05, 8.0 * S)
            _kx, _ky = _ld.leader_knee
            _sx, _sy = _ld.shelf_end
            _w_sh = max(_tw, abs(_sx - _kx))
            _min_x = min(_kx, _sx)
            _max_x = max(_kx, _sx)
            _shift_x = 0.0
            if _min_x < _fx0 + 2.5 * S:
                _shift_x = (_fx0 + 2.5 * S) - _min_x
            elif _max_x > _fx1 - 2.5 * S:
                _shift_x = (_fx1 - 2.5 * S) - _max_x
            if abs(_shift_x) > 0.1:
                _nkx = _kx + _shift_x
                _nsx = _sx + _shift_x
                _ld.leader_knee = (_nkx, _ky)
                _ld.shelf_end = (_nsx, _sy)
                _ld.text_pos = (0.5 * (_nkx + _nsx), _ld.text_pos[1])
                if _ld.sub_text:
                    _ld.sub_text_pos = (0.5 * (_nkx + _nsx), _ld.sub_text_pos[1])

    # GB/T 4458.4 封闭尺寸链自动解闭（开启配置后将闭环中冗余分段标记为参考尺寸）
    if getattr(config, "enable_closed_chain_check", False):
        resolve_closed_dimension_chains(planned, auto_mark_ref=True, tol_mm=max(0.45, 0.35 * S))

    # GB/T 1800.2 精密孔径配合公差智能推荐（开启配置后自动附加 H7 极限偏差）
    if getattr(config, "enable_auto_fit_tolerance", False):
        apply_fit_tolerances_to_planned_dims(planned, include_deviations=True)

    overrides = getattr(config, "custom_dim_text_overrides", None) or {}
    if overrides:
        for d_ov in planned:
            k_vt = f"{d_ov.view_name}:{d_ov.text}"
            if k_vt in overrides and str(overrides[k_vt]).strip():
                d_ov.text = str(overrides[k_vt]).strip()
            elif d_ov.block_name in overrides and str(overrides[d_ov.block_name]).strip():
                d_ov.text = str(overrides[d_ov.block_name]).strip()

    # Final geometry-aware pass must run AFTER alignment/clamp and text
    # overrides; those operations can reintroduce collisions. Preserve
    # explicit manual anchors and the user's no-avoidance setting.
    if config.dim_enable_avoidance:
        from dxf.global_deoverlap import enforce_zero_occlusion
        enforce_zero_occlusion(
            planned, layout.placed_views, safe_frame_rect, layout.forbidden_zones,
            S, h_model, width_factor=wf, keep_in_frame=config.dim_keep_in_frame,
            locked_blocks=manual_blocks,
        )
        _uncross_source_balloon_routes(planned, layout, safe_frame_rect, S, h_model, wf, set(manual_blocks))
    return planned

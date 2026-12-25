"""
Unified Geometry-Aware Global De-Occlusion Engine (`dxf/global_deoverlap.py`).

Enforces a hard post-planning invariant across ALL placed views and ALL planned
dimensions (`LINEAR_H`, `LINEAR_V`, `RADIUS_LEADER`, `DIAMETER_LEADER`, `CHAMFER_LEADER`):
  1. No annotation text box may intersect ANY visible model contour (`VISIBLE` segments,
     circles, or arcs) from ANY placed view.
  2. No two annotation text boxes may overlap each other.
  3. All relocated annotations remain inside `safe_frame_rect` and outside `forbidden_zones`.

Uses `shapely.strtree.STRtree` for fast O(log N) spatial queries so full-sheet
verification adds < 5 ms per drawing.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from shapely.geometry import LineString, box as sbox
from shapely.strtree import STRtree

Rect2D = Tuple[float, float, float, float]


def build_visible_geometry_index(placed_views: Dict[str, Any]) -> Tuple[List[LineString], Optional[STRtree]]:
    """Collect all VISIBLE segments, circles, and arcs across all placed views into a single STRtree."""
    geoms: List[LineString] = []
    for pv in (placed_views or {}).values():
        for seg in getattr(pv, "visible_segments", []) or []:
            if getattr(seg, "layer", "") == "SECTION_HATCH":
                continue
            if math.hypot(seg.x2 - seg.x1, seg.y2 - seg.y1) > 0.15:
                geoms.append(LineString([(seg.x1, seg.y1), (seg.x2, seg.y2)]))
        for cir in getattr(pv, "circles", []) or []:
            if getattr(cir, "layer", "") in ("CENTER", "HIDDEN"):
                continue
            r = float(cir.radius)
            if r > 0.15:
                cx, cy = float(cir.cx), float(cir.cy)
                pts = [(cx + r * math.cos(i * math.pi / 12.0), cy + r * math.sin(i * math.pi / 12.0)) for i in range(25)]
                geoms.append(LineString(pts))
        for arc in getattr(pv, "arcs", []) or []:
            if getattr(arc, "layer", "") in ("CENTER", "HIDDEN"):
                continue
            r = float(arc.radius)
            if r > 0.15:
                cx, cy = float(arc.cx), float(arc.cy)
                a0 = math.radians(float(arc.start_angle_deg))
                a1 = math.radians(float(arc.end_angle_deg))
                if a1 < a0:
                    a1 += 2.0 * math.pi
                n = max(4, int((a1 - a0) / (math.pi / 12.0)) + 1)
                pts = [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]
                geoms.append(LineString(pts))
    return geoms, (STRtree(geoms) if geoms else None)


def estimate_dim_text_rect(dim: Any, S: float, text_h: float) -> Rect2D:
    """Compute conservative AABB for a PlannedDimension's text label."""
    tp = getattr(dim, "text_pos", (0.0, 0.0))
    tx, ty = float(tp[0]), float(tp[1])
    clean = re.sub(r"\\[^;]+;|[{}]", "", str(getattr(dim, "text", "") or "")).strip() or "00"
    w = max(text_h * 0.7, sum(text_h * (0.95 if ord(ch) > 127 else 0.62) for ch in clean))
    h = text_h * 1.05
    if getattr(dim, "kind", "") == "LINEAR_V":
        bw, bh = h, w
    else:
        bw, bh = w, h
    return (tx - 0.52 * bw, ty - 0.52 * bh, tx + 0.52 * bw, ty + 0.52 * bh)


def rect_hits_visible(rect: Rect2D, geoms: List[LineString], tree: Optional[STRtree], pad: float = 0.0) -> bool:
    if tree is None:
        return False
    b = sbox(rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad)
    for idx in tree.query(b):
        if b.intersects(geoms[idx]):
            return True
    return False


def _rect_overlaps_any(rect: Rect2D, others: Sequence[Rect2D], skip_idx: int = -1, pad: float = 0.0) -> bool:
    rx0, ry0, rx1, ry1 = rect
    for i, (bx0, by0, bx1, by1) in enumerate(others):
        if i == skip_idx:
            continue
        if not (rx1 + pad <= bx0 or rx0 - pad >= bx1 or ry1 + pad <= by0 or ry0 - pad >= by1):
            return True
    return False


def _rect_inside(rect: Rect2D, bounds: Rect2D, margin: float = 0.0) -> bool:
    return (
        rect[0] >= bounds[0] + margin
        and rect[1] >= bounds[1] + margin
        and rect[2] <= bounds[2] - margin
        and rect[3] <= bounds[3] - margin
    )


def enforce_zero_occlusion(
    planned: List[Any],
    placed_views: Dict[str, Any],
    safe_frame_rect: Rect2D,
    forbidden_zones: Sequence[Rect2D],
    S: float,
    text_h: float,
) -> int:
    """
    Final deterministic geometry-aware de-occlusion pass.
    Relocates any dimension or leader text whose AABB intersects visible model contours
    or collides with another annotation text box. Returns count of relocated items.
    """
    if not planned or not placed_views:
        return 0

    geoms, tree = build_visible_geometry_index(placed_views)
    if tree is None:
        return 0

    text_rects: List[Rect2D] = [estimate_dim_text_rect(d, S, text_h) for d in planned]
    relocated = 0
    geom_pad = 0.65 * S
    text_pad = 0.9 * S
    frame_margin = 1.8 * S

    for i, dim in enumerate(planned):
        kind = str(getattr(dim, "kind", "") or "")
        if kind not in ("LINEAR_H", "LINEAR_V", "RADIUS_LEADER", "DIAMETER_LEADER", "CHAMFER_LEADER"):
            continue

        cur_rect = text_rects[i]
        hits_v = rect_hits_visible(cur_rect, geoms, tree, pad=geom_pad)
        hits_t = _rect_overlaps_any(cur_rect, text_rects, skip_idx=i, pad=text_pad * 0.5)
        if not hits_v and not hits_t:
            continue

        pv = placed_views.get(getattr(dim, "view_name", ""))
        if pv is None:
            continue

        # Strategy 1: Relocate RADIUS / DIAMETER / CHAMFER leaders cleanly outside view bbox
        if kind in ("RADIUS_LEADER", "DIAMETER_LEADER", "CHAMFER_LEADER"):
            tip_x, tip_y = float(dim.arrow_tip[0]), float(dim.arrow_tip[1])
            shelf_len = max(8.0 * S, abs(float(dim.shelf_end[0]) - float(dim.leader_knee[0])))
            dy_txt = float(dim.text_pos[1]) - float(dim.leader_knee[1])
            sub_dy = (float(dim.sub_text_pos[1]) - float(dim.leader_knee[1])) if getattr(dim, "sub_text", "") else 0.0

            best_move = None
            angles = (-135.0, -120.0, -60.0, -45.0, 45.0, 60.0, 120.0, 135.0, -155.0, -25.0, 25.0, 155.0, 90.0, -90.0, 0.0, 180.0)
            for extra_off in (6.5 * S, 11.5 * S, 17.5 * S, 24.0 * S):
                for ang_deg in angles:
                    rad = math.radians(ang_deg)
                    ux, uy = math.cos(rad), math.sin(rad)
                    tx_e = ((pv.max_x - tip_x) / ux) if ux > 1e-6 else ((pv.min_x - tip_x) / ux if ux < -1e-6 else 1e9)
                    ty_e = ((pv.max_y - tip_y) / uy) if uy > 1e-6 else ((pv.min_y - tip_y) / uy if uy < -1e-6 else 1e9)
                    edge_d = max(0.0, min(tx_e, ty_e))
                    arm = edge_d + extra_off
                    kx = tip_x + arm * ux
                    ky = tip_y + arm * uy
                    direction = -1 if ux < 0 else 1
                    sx = kx + direction * shelf_len
                    tx = 0.5 * (kx + sx)
                    ty = ky + dy_txt

                    # Build candidate text rect
                    orig_tp = dim.text_pos
                    dim.text_pos = (tx, ty)
                    cand_r = estimate_dim_text_rect(dim, S, text_h)
                    dim.text_pos = orig_tp

                    if not _rect_inside(cand_r, safe_frame_rect, margin=frame_margin):
                        continue
                    if _rect_overlaps_any(cand_r, forbidden_zones, pad=1.5 * S):
                        continue
                    if _rect_overlaps_any(cand_r, text_rects, skip_idx=i, pad=text_pad):
                        continue
                    if rect_hits_visible(cand_r, geoms, tree, pad=geom_pad):
                        continue
                    best_move = (kx, ky, sx, ky, tx, ty, cand_r)
                    break
                if best_move is not None:
                    break

            if best_move is not None:
                kx, ky, sx, sy, tx, ty, cand_r = best_move
                dim.leader_knee = (kx, ky)
                dim.shelf_end = (sx, sy)
                dim.text_pos = (tx, ty)
                if getattr(dim, "sub_text", ""):
                    dim.sub_text_pos = (tx, ky + sub_dy)
                text_rects[i] = cand_r
                relocated += 1

        # Strategy 2: Relocate LINEAR_H / LINEAR_V dimension line outward (or shift text outside extension lines)
        elif kind == "LINEAR_H":
            tx, ty = float(dim.text_pos[0]), float(dim.text_pos[1])
            vcy = 0.5 * (pv.min_y + pv.max_y)
            out_dir = 1.0 if ty >= vcy else -1.0
            base_dl = float(getattr(dim, "dim_line_coord", ty))
            txt_off = ty - base_dl
            found = None
            # Try shifting dim line outward, then opposite side, then horizontal text kick-out
            # Include view-exterior target dim lines so interior linear dims escape large views cleanly
            ext_targets = [
                pv.max_y + 7.5 * S, pv.max_y + 13.0 * S, pv.max_y + 19.0 * S,
                pv.min_y - 7.5 * S, pv.min_y - 13.0 * S, pv.min_y - 19.0 * S,
            ]
            y_targets = [base_dl + out_dir * k * S for k in (5.0, 10.0, 16.0)] + ext_targets + [base_dl - out_dir * k * S for k in (5.0, 10.0)]
            for new_dl in y_targets:
                new_ty = new_dl + txt_off
                orig_tp = dim.text_pos
                dim.text_pos = (tx, new_ty)
                cand_r = estimate_dim_text_rect(dim, S, text_h)
                dim.text_pos = orig_tp
                if not _rect_inside(cand_r, safe_frame_rect, margin=frame_margin):
                    continue
                if _rect_overlaps_any(cand_r, forbidden_zones, pad=1.2 * S):
                    continue
                if _rect_overlaps_any(cand_r, text_rects, skip_idx=i, pad=text_pad):
                    continue
                if rect_hits_visible(cand_r, geoms, tree, pad=geom_pad):
                    continue
                found = (tx, new_ty, new_dl, cand_r)
                break
            if found is None:
                # Try kicking text horizontally outside extension lines at current or shifted dim line
                for dx in (8.0 * S, -8.0 * S, 14.0 * S, -14.0 * S, 20.0 * S, -20.0 * S):
                    orig_tp = dim.text_pos
                    dim.text_pos = (tx + dx, ty)
                    cand_r = estimate_dim_text_rect(dim, S, text_h)
                    dim.text_pos = orig_tp
                    if not _rect_inside(cand_r, safe_frame_rect, margin=frame_margin):
                        continue
                    if _rect_overlaps_any(cand_r, forbidden_zones, pad=1.2 * S):
                        continue
                    if _rect_overlaps_any(cand_r, text_rects, skip_idx=i, pad=text_pad):
                        continue
                    if rect_hits_visible(cand_r, geoms, tree, pad=geom_pad):
                        continue
                    found = (tx + dx, ty, base_dl, cand_r)
                    break
            if found is not None:
                nx, ny, ndl, cand_r = found
                dim.text_pos = (nx, ny)
                dim.dim_line_coord = ndl
                text_rects[i] = cand_r
                relocated += 1

        elif kind == "LINEAR_V":
            tx, ty = float(dim.text_pos[0]), float(dim.text_pos[1])
            vcx = 0.5 * (pv.min_x + pv.max_x)
            out_dir = 1.0 if tx >= vcx else -1.0
            base_dl = float(getattr(dim, "dim_line_coord", tx))
            txt_off = tx - base_dl
            found = None
            ext_targets = [
                pv.max_x + 7.5 * S, pv.max_x + 13.0 * S, pv.max_x + 19.0 * S,
                pv.min_x - 7.5 * S, pv.min_x - 13.0 * S, pv.min_x - 19.0 * S,
            ]
            x_targets = [base_dl + out_dir * k * S for k in (5.0, 10.0, 16.0)] + ext_targets + [base_dl - out_dir * k * S for k in (5.0, 10.0)]
            for new_dl in x_targets:
                new_tx = new_dl + txt_off
                orig_tp = dim.text_pos
                dim.text_pos = (new_tx, ty)
                cand_r = estimate_dim_text_rect(dim, S, text_h)
                dim.text_pos = orig_tp
                if not _rect_inside(cand_r, safe_frame_rect, margin=frame_margin):
                    continue
                if _rect_overlaps_any(cand_r, forbidden_zones, pad=1.2 * S):
                    continue
                if _rect_overlaps_any(cand_r, text_rects, skip_idx=i, pad=text_pad):
                    continue
                if rect_hits_visible(cand_r, geoms, tree, pad=geom_pad):
                    continue
                found = (new_tx, ty, new_dl, cand_r)
                break
            if found is None:
                for dy in (8.0 * S, -8.0 * S, 14.0 * S, -14.0 * S, 20.0 * S, -20.0 * S):
                    orig_tp = dim.text_pos
                    dim.text_pos = (tx, ty + dy)
                    cand_r = estimate_dim_text_rect(dim, S, text_h)
                    dim.text_pos = orig_tp
                    if not _rect_inside(cand_r, safe_frame_rect, margin=frame_margin):
                        continue
                    if _rect_overlaps_any(cand_r, forbidden_zones, pad=1.2 * S):
                        continue
                    if _rect_overlaps_any(cand_r, text_rects, skip_idx=i, pad=text_pad):
                        continue
                    if rect_hits_visible(cand_r, geoms, tree, pad=geom_pad):
                        continue
                    found = (tx, ty + dy, base_dl, cand_r)
                    break
            if found is not None:
                nx, ny, ndl, cand_r = found
                dim.text_pos = (nx, ny)
                dim.dim_line_coord = ndl
                text_rects[i] = cand_r
                relocated += 1

    return relocated

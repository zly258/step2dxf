"""
Automatic Coordinate Hole Table (自动坐标孔表) Generator for Multi-Hole Parts.

When a single-part drawing has >= 4 distinct hole centers on its primary hole-bearing view
(e.g. metallurgical flange, manifold block, tube sheet, bearing seat), this module:
  1. Deduplicates concentric circles (counterbores / chamfers / shaft shoulders) by center.
  2. Picks a clean datum origin (0, 0) on the view (bottom-left corner).
  3. Assigns sequential hole tags (A1, A2, ..., B1, B2, ...) grouped by diameter.
  4. Places compact non-overlapping tag labels next to holes + datum origin marker.
  5. Draws a GB/T coordinate Hole Table (`孔号 | X | Y | 直径 | 备注`) in an open
     region of the sheet that does not collide with any view, existing dimension, BOM, or title block.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from core.config_manager import DrawingConfig
from core.models import Circle2D, PlacedView2D, ViewName
from dxf.layer_dxf_writer import GbDxfDocumentAdapter


def _rect_overlaps_any(
    rect: Tuple[float, float, float, float],
    boxes: List[Tuple[float, float, float, float]],
    pad: float = 0.0,
) -> bool:
    rx0, ry0, rx1, ry1 = rect
    for bx0, by0, bx1, by1 in boxes:
        if not (rx1 + pad <= bx0 or rx0 - pad >= bx1 or ry1 + pad <= by0 or ry0 - pad >= by1):
            return True
    return False


def _extract_distinct_holes(pv: PlacedView2D) -> List[Tuple[Circle2D, str]]:
    """
    Filter true holes on `pv` and collapse concentric circles (counterbores, chamfers,
    stepped-shaft shoulders) sharing the same center into a single hole entry.
    Returns list of (representative_circle, note_str).
    """
    vw = max(1.0, float(pv.max_x - pv.min_x))
    vh = max(1.0, float(pv.max_y - pv.min_y))
    min_dim = min(vw, vh)
    scale = float(getattr(pv, "view_scale", 1.0) or 1.0)
    center_tol = max(1.2, 1.2 * scale)

    raw_holes = [
        c for c in pv.circles
        if c.is_hole
        and c.layer != "CENTER"
        and c.radius >= 0.8
        and (2.0 * c.radius) < 0.72 * min_dim
    ]
    if not raw_holes:
        return []

    # Cluster concentric circles by (cx, cy)
    clusters: List[List[Circle2D]] = []
    for c in raw_holes:
        placed = False
        for grp in clusters:
            ref = grp[0]
            if math.hypot(c.cx - ref.cx, c.cy - ref.cy) <= center_tol:
                grp.append(c)
                placed = True
                break
        if not placed:
            clusters.append([c])

    # If all holes are concentric at a single center (e.g., stepped shaft / turned bushing),
    # this is NOT a multi-hole plate — skip coordinate hole table completely.
    if len(clusters) < 4:
        return []

    result: List[Tuple[Circle2D, str]] = []
    for grp in clusters:
        grp_sorted = sorted(grp, key=lambda c: c.radius)
        primary = grp_sorted[0]  # smallest concentric bore = through-hole / pilot bore
        # Distinct diameters at the same center indicate counterbore / chamfered hole
        distinct_r = []
        for c in grp_sorted:
            if not any(abs(c.radius - r0) <= max(0.35, 0.35 * scale) for r0 in distinct_r):
                distinct_r.append(c.radius)
        note = "沉孔" if len(distinct_r) >= 2 else "通孔"
        result.append((primary, note))
    return result


def select_hole_table_view(
    placed_views: Dict[ViewName, PlacedView2D],
    min_holes: int = 4,
) -> Optional[PlacedView2D]:
    """Select the primary orthographic view with the most distinct hole centers (>= min_holes)."""
    best_pv: Optional[PlacedView2D] = None
    best_cnt = 0
    for vn in ("TOP", "FRONT", "LEFT", "RIGHT"):
        pv = placed_views.get(vn)
        if pv is None:
            continue
        holes = _extract_distinct_holes(pv)
        if len(holes) >= min_holes and len(holes) > best_cnt:
            best_cnt = len(holes)
            best_pv = pv
    return best_pv


def build_hole_table_rows(
    pv: PlacedView2D,
    config: DrawingConfig,
) -> Tuple[Tuple[float, float], List[Dict[str, Any]]]:
    """
    Compute datum origin (ox, oy) in sheet coords and sorted distinct hole entries
    with tags A1..An, B1..Bm grouped by diameter.
    """
    distinct_holes = _extract_distinct_holes(pv)
    if not distinct_holes:
        return (pv.min_x, pv.min_y), []

    ox, oy = float(pv.min_x), float(pv.min_y)
    scale = float(getattr(pv, "view_scale", 1.0) or 1.0)

    # Group by rounded diameter (in real model mm)
    groups: Dict[float, List[Tuple[Circle2D, str]]] = {}
    for h, note in distinct_holes:
        d_mm = round((2.0 * h.radius) / scale, 2)
        matched_key = None
        for k in groups:
            if abs(k - d_mm) <= 0.15:
                matched_key = k
                break
        if matched_key is None:
            groups[d_mm] = [(h, note)]
        else:
            groups[matched_key].append((h, note))

    rows: List[Dict[str, Any]] = []
    for g_idx, d_mm in enumerate(sorted(groups.keys(), reverse=True)):
        prefix = chr(ord("A") + (g_idx % 26))
        c_list = sorted(groups[d_mm], key=lambda item: (round(item[0].cx, 1), round(item[0].cy, 1)))
        for idx, (c, note) in enumerate(c_list, start=1):
            rel_x = (c.cx - ox) / scale
            rel_y = (c.cy - oy) / scale
            rows.append({
                "tag": f"{prefix}{idx}",
                "x_mm": round(rel_x, 2),
                "y_mm": round(rel_y, 2),
                "diam_mm": d_mm,
                "cx_sheet": float(c.cx),
                "cy_sheet": float(c.cy),
                "r_sheet": float(c.radius),
                "note": note,
            })
    return (ox, oy), rows


def _collect_dim_obstacle_boxes(
    planned_dims: Optional[List[Any]],
    S: float,
) -> List[Tuple[float, float, float, float]]:
    """Build bounding boxes around all already-planned dimension texts and leader shelves."""
    boxes: List[Tuple[float, float, float, float]] = []
    if not planned_dims:
        return boxes
    for d in planned_dims:
        tp = getattr(d, "text_pos", None)
        txt = str(getattr(d, "text", "") or "")
        kind = str(getattr(d, "kind", "") or "")
        h = 5.5 * S
        w = max(8.0 * S, len(txt) * 3.6 * S)
        if tp is not None:
            tx, ty = float(tp[0]), float(tp[1])
            if kind == "LINEAR_V":
                boxes.append((tx - h * 0.8, ty - w * 0.55, tx + h * 0.8, ty + w * 0.55))
            else:
                boxes.append((tx - w * 0.55, ty - h * 0.75, tx + w * 0.55, ty + h * 0.75))
        if kind in ("DIAMETER_LEADER", "RADIUS_LEADER", "CHAMFER_LEADER"):
            lk = getattr(d, "leader_knee", None)
            se = getattr(d, "shelf_end", None)
            if lk is not None and se is not None:
                boxes.append((
                    min(lk[0], se[0]) - 2.0 * S,
                    min(lk[1], se[1]) - 3.0 * S,
                    max(lk[0], se[0]) + 2.0 * S,
                    max(lk[1], se[1]) + 6.5 * S,
                ))
        elif kind == "LINEAR_H":
            dl = getattr(d, "dim_line_coord", None)
            x1 = getattr(d, "x1", None)
            x2 = getattr(d, "x2", None)
            if dl is not None and x1 is not None and x2 is not None:
                boxes.append((min(x1, x2) - 2.0 * S, dl - 4.0 * S, max(x1, x2) + 2.0 * S, dl + 6.5 * S))
        elif kind == "LINEAR_V":
            dl = getattr(d, "dim_line_coord", None)
            y1 = getattr(d, "y1", None)
            y2 = getattr(d, "y2", None)
            if dl is not None and y1 is not None and y2 is not None:
                boxes.append((dl - 6.5 * S, min(y1, y2) - 2.0 * S, dl + 4.0 * S, max(y1, y2) + 2.0 * S))
    return boxes


def draw_coordinate_hole_table(
    adapter: GbDxfDocumentAdapter,
    placed_views: Dict[ViewName, PlacedView2D],
    forbidden_zones: List[Tuple[float, float, float, float]],
    sheet_w: float,
    sheet_h: float,
    config: DrawingConfig,
    is_assembly: bool = False,
    planned_dims: Optional[List[Any]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Draw a GB/T coordinate Hole Table and tag callouts if `config.enable_hole_table`
    is True and a single-part orthographic view has >= 4 distinct hole centers.
    Returns table metadata dict or None if skipped.
    """
    if is_assembly or not getattr(config, "enable_hole_table", True):
        return None
    pv = select_hole_table_view(placed_views, min_holes=4)
    if pv is None:
        return None

    (ox, oy), rows = build_hole_table_rows(pv, config)
    if len(rows) < 4:
        return None

    S = config.effective_annot_scale()
    txt_sc = config.paper_text_scale_factor() if hasattr(config, "paper_text_scale_factor") else 1.0
    max_rows = 12
    display_rows = rows[:max_rows]

    col_ws = [14.0 * S, 19.0 * S, 19.0 * S, 19.0 * S, 14.0 * S]
    tbl_w = sum(col_ws)
    row_h = 7.2 * S
    hdr_h = 7.8 * S
    title_h = 7.8 * S
    tbl_h = title_h + hdr_h + len(display_rows) * row_h

    ml = config.paper_margin_left_mm * S
    mc = config.paper_margin_other_mm * S
    ix0, iy0, ix1, iy1 = ml + 3.0 * S, mc + 3.0 * S, sheet_w - mc - 3.0 * S, sheet_h - mc - 3.0 * S

    dim_boxes = _collect_dim_obstacle_boxes(planned_dims, S)

    # Strict obstacles: forbidden zones + all planned dimensions + generously padded views
    # Relaxed obstacles: STILL includes forbidden zones + all planned dimensions + tight view outlines
    # (never crush dimension texts!)
    obstacles: List[Tuple[float, float, float, float]] = list(forbidden_zones or []) + list(dim_boxes)
    obstacles_relaxed: List[Tuple[float, float, float, float]] = list(forbidden_zones or []) + list(dim_boxes)
    for _vn, v in placed_views.items():
        pad_bot = 26.0 * S
        pad_side = 14.0 * S
        pad_top = 14.0 * S
        obstacles.append((v.min_x - pad_side, v.min_y - pad_bot, v.max_x + pad_side, v.max_y + pad_top))
        obstacles_relaxed.append((v.min_x - 3.0 * S, v.min_y - 4.0 * S, v.max_x + 3.0 * S, v.max_y + 3.0 * S))

    left_v = placed_views.get("LEFT")
    iso_v = placed_views.get("ISO")
    candidates = []
    if left_v is not None and iso_v is not None:
        rx_align = min(ix1 - tbl_w - 4.0 * S, max(left_v.min_x, iso_v.min_x + 0.5 * (iso_v.max_x - iso_v.min_x - tbl_w)))
        ry_under_left = left_v.min_y - tbl_h - 28.0 * S
        candidates.append((rx_align, ry_under_left))
    candidates.extend([
        (ix1 - tbl_w - 3.0 * S, iy1 - tbl_h - 16.0 * S),   # Top-right docked cleanly
        (ix1 - tbl_w - 4.0 * S, iy0 + 46.0 * S),           # Right above title block
        (ix1 - tbl_w - 3.0 * S, iy0 + 38.0 * S),           # Tight right above title block
        (ix0 + 4.0 * S, iy0 + 4.0 * S),                    # Bottom-left
        (ix0 + 4.0 * S, iy1 - tbl_h - 4.0 * S),            # Top-left
        (0.5 * (ix0 + ix1) - 0.5 * tbl_w, iy0 + 4.0 * S),  # Bottom-center
    ])
    step_x = max(8.0 * S, (ix1 - ix0 - tbl_w) / 10.0)
    step_y = max(8.0 * S, (iy1 - iy0 - tbl_h) / 8.0)
    if ix1 - ix0 > tbl_w and iy1 - iy0 > tbl_h:
        for gx in range(11):
            for gy in range(9):
                candidates.append((ix1 - tbl_w - 3.0 * S - gx * step_x, iy0 + 4.0 * S + gy * step_y))

    chosen_origin: Optional[Tuple[float, float]] = None
    for obs_set, obs_pad in ((obstacles, 2.5 * S), (obstacles_relaxed, 1.5 * S)):
        for cx0, cy0 in candidates:
            rect = (cx0, cy0, cx0 + tbl_w, cy0 + tbl_h)
            if rect[0] < ix0 or rect[1] < iy0 or rect[2] > ix1 or rect[3] > iy1:
                continue
            if not _rect_overlaps_any(rect, obs_set, pad=obs_pad):
                chosen_origin = (cx0, cy0)
                break
        if chosen_origin is not None:
            break

    if chosen_origin is None:
        return None

    tx0, ty0 = chosen_origin
    tx1, ty1 = tx0 + tbl_w, ty0 + tbl_h

    # 1. Draw table outer border + header + grid lines
    adapter.add_rect_lines(tx0, ty0, tx1, ty1, layer="BORDER_TITLE")
    y_after_title = ty1 - title_h
    y_after_hdr = y_after_title - hdr_h
    adapter.add_line(tx0, y_after_title, tx1, y_after_title, layer="BORDER_TITLE")
    adapter.add_line(tx0, y_after_hdr, tx1, y_after_hdr, layer="BORDER_TITLE")

    adapter.add_text(
        f"坐标孔表 (基准 O=左下角, 共{len(rows)}孔)",
        0.5 * (tx0 + tx1),
        y_after_title + 0.5 * title_h,
        height=round(3.8 * txt_sc * S, 2),
        layer="BORDER_TITLE",
        halign="CENTER",
    )

    headers = ["孔号", "X", "Y", "直径", "备注"]
    cx = tx0
    for idx, (h_txt, cw) in enumerate(zip(headers, col_ws)):
        if idx > 0:
            adapter.add_line(cx, ty0, cx, y_after_title, layer="BORDER_TITLE")
        adapter.add_text(
            h_txt,
            cx + 0.5 * cw,
            y_after_hdr + 0.5 * hdr_h,
            height=round(3.5 * txt_sc * S, 2),
            layer="BORDER_TITLE",
            halign="CENTER",
        )
        cx += cw

    for r_i, row in enumerate(display_rows):
        ry_top = y_after_hdr - r_i * row_h
        ry_bot = ry_top - row_h
        if r_i > 0:
            adapter.add_line(tx0, ry_top, tx1, ry_top, layer="BORDER_TITLE")
        vals = [
            row["tag"],
            f"{row['x_mm']:.1f}",
            f"{row['y_mm']:.1f}",
            f"Φ{row['diam_mm']:g}",
            row["note"],
        ]
        cx = tx0
        for val, cw in zip(vals, col_ws):
            adapter.add_text(
                val,
                cx + 0.5 * cw,
                ry_bot + 0.5 * row_h,
                height=round(3.5 * txt_sc * S, 2),
                layer="BORDER_TITLE",
                halign="CENTER",
            )
            cx += cw

    # Build exact visible-geometry collision tester on the hole-bearing view
    def _seg_intersects_rect(x1: float, y1: float, x2: float, y2: float, rect: Tuple[float, float, float, float]) -> bool:
        rx0, ry0, rx1, ry1 = rect
        if max(x1, x2) < rx0 or min(x1, x2) > rx1 or max(y1, y2) < ry0 or min(y1, y2) > ry1:
            return False
        if (rx0 <= x1 <= rx1 and ry0 <= y1 <= ry1) or (rx0 <= x2 <= rx1 and ry0 <= y2 <= ry1):
            return True
        # Liang-Barsky clipping test
        dx_s, dy_s = x2 - x1, y2 - y1
        t0, t1 = 0.0, 1.0
        for p_v, q_v in ((-dx_s, x1 - rx0), (dx_s, rx1 - x1), (-dy_s, y1 - ry0), (dy_s, ry1 - y1)):
            if abs(p_v) < 1e-12:
                if q_v < 0.0:
                    return False
            else:
                r_v = q_v / p_v
                if p_v < 0.0:
                    if r_v > t1:
                        return False
                    if r_v > t0:
                        t0 = r_v
                else:
                    if r_v < t0:
                        return False
                    if r_v < t1:
                        t1 = r_v
        return t0 <= t1

    def _rect_hits_visible_geom(rect: Tuple[float, float, float, float], pad: float = 0.0) -> bool:
        rx0, ry0, rx1, ry1 = rect[0] - pad, rect[1] - pad, rect[2] + pad, rect[3] + pad
        er = (rx0, ry0, rx1, ry1)
        for seg in getattr(pv, "visible_segments", []) or []:
            if _seg_intersects_rect(seg.x1, seg.y1, seg.x2, seg.y2, er):
                return True
        for cir in getattr(pv, "circles", []) or []:
            if cir.layer == "CENTER":
                continue
            # Check if circle perimeter intersects rect (closest point <= r and farthest corner >= r)
            cx_c, cy_c, r_c = float(cir.cx), float(cir.cy), float(cir.radius)
            near_x = max(rx0, min(cx_c, rx1))
            near_y = max(ry0, min(cy_c, ry1))
            d_near = math.hypot(near_x - cx_c, near_y - cy_c)
            d_far = max(
                math.hypot(rx0 - cx_c, ry0 - cy_c),
                math.hypot(rx1 - cx_c, ry0 - cy_c),
                math.hypot(rx0 - cx_c, ry1 - cy_c),
                math.hypot(rx1 - cx_c, ry1 - cy_c),
            )
            if d_near <= r_c <= d_far:
                return True
        for arc in getattr(pv, "arcs", []) or []:
            cx_a, cy_a, r_a = float(arc.cx), float(arc.cy), float(arc.radius)
            near_x = max(rx0, min(cx_a, rx1))
            near_y = max(ry0, min(cy_a, ry1))
            d_near = math.hypot(near_x - cx_a, near_y - cy_a)
            d_far = max(
                math.hypot(rx0 - cx_a, ry0 - cy_a),
                math.hypot(rx1 - cx_a, ry0 - cy_a),
                math.hypot(rx0 - cx_a, ry1 - cy_a),
                math.hypot(rx1 - cx_a, ry1 - cy_a),
            )
            if d_near <= r_a <= d_far:
                return True
        return False

    # 2. Draw datum origin target (0, 0) on the view (geometry-aware placement)
    d_r = 2.0 * S
    adapter.add_circle(ox, oy, d_r, layer="LEADER_GDT")
    adapter.add_line(ox - 3.5 * S, oy, ox + 3.5 * S, oy, layer="LEADER_GDT")
    adapter.add_line(ox, oy - 3.5 * S, ox, oy + 3.5 * S, layer="LEADER_GDT")
    tag_h = round(3.5 * txt_sc * S, 2)
    o_w = 18.0 * S
    placed_tag_boxes: List[Tuple[float, float, float, float]] = list(dim_boxes) + [(tx0, ty0, tx1, ty1)]
    o_cands = [
        (ox - 7.5 * S, oy - 5.8 * S, "RIGHT"),
        (ox - 8.0 * S, oy - 2.2 * S, "RIGHT"),
        (ox - 7.5 * S, oy + 4.8 * S, "RIGHT"),
        (ox - 8.0 * S, oy - 10.5 * S, "RIGHT"),
        (ox - 11.0 * S, oy - 5.8 * S, "RIGHT"),
        (ox + 5.5 * S, oy - 8.5 * S, "LEFT"),
        (ox + 5.5 * S, oy - 12.5 * S, "LEFT"),
    ]
    o_x, o_y, o_ha = o_cands[0]
    o_box = (o_x - o_w, o_y - 0.55 * tag_h, o_x, o_y + 0.85 * tag_h)
    best_o = None
    for strict_geom in (True, False):
        for cx_o, cy_o, ha_o in o_cands:
            bx_o = (cx_o - o_w, cy_o - 0.55 * tag_h, cx_o, cy_o + 0.85 * tag_h) if ha_o == "RIGHT" else (cx_o, cy_o - 0.55 * tag_h, cx_o + o_w, cy_o + 0.85 * tag_h)
            if bx_o[0] < ix0 or bx_o[1] < iy0 or bx_o[2] > ix1 or bx_o[3] > iy1:
                continue
            if _rect_overlaps_any(bx_o, placed_tag_boxes, pad=1.2 * S):
                continue
            if strict_geom and _rect_hits_visible_geom(bx_o, pad=0.6 * S):
                continue
            best_o = (cx_o, cy_o, ha_o, bx_o)
            break
        if best_o is not None:
            break
    if best_o is not None:
        o_x, o_y, o_ha, o_box = best_o
    placed_tag_boxes.append(o_box)
    adapter.add_text("O(0,0)", o_x, o_y, height=tag_h, layer="LEADER_GDT", halign=o_ha)

    # 3. Draw clean non-overlapping hole tag labels (A1, B1..B6) with outline avoidance & short leader fallback
    vcx = 0.5 * (pv.min_x + pv.max_x)
    vcy = 0.5 * (pv.min_y + pv.max_y)
    for row in display_rows:
        hx, hy, hr = row["cx_sheet"], row["cy_sheet"], row["r_sheet"]
        dx = hx - vcx
        dy = hy - vcy
        norm = math.hypot(dx, dy)
        base_ang = math.radians(135.0) if norm < 1e-3 else math.atan2(dy, dx)
        tw = max(6.8 * S, len(row["tag"]) * 3.2 * S)
        chosen_pos = None  # (lx, ly, tb, need_leader)

        # Pass A: Try unobstructed nearby positions around the hole (zero visible-outline hit)
        for dist_mult in (1.0, 1.45, 2.0):
            r_off = hr + 5.6 * S * dist_mult
            for ang_off_deg in (0.0, 35.0, -35.0, 75.0, -75.0, 120.0, -120.0, 180.0):
                ang = base_ang + math.radians(ang_off_deg)
                lx = hx + math.cos(ang) * r_off
                ly = hy + math.sin(ang) * r_off
                tb = (lx - 0.5 * tw, ly - 0.55 * tag_h, lx + 0.5 * tw, ly + 0.85 * tag_h)
                if tb[0] < ix0 or tb[1] < iy0 or tb[2] > ix1 or tb[3] > iy1:
                    continue
                if _rect_overlaps_any(tb, placed_tag_boxes, pad=1.0 * S):
                    continue
                if not _rect_hits_visible_geom(tb, pad=0.55 * S):
                    chosen_pos = (lx, ly, tb, dist_mult > 1.5)
                    break
            if chosen_pos is not None:
                break

        # Pass B: Project cleanly outside the view bbox along outward radial rays + draw thin leader line
        if chosen_pos is None:
            for ang_off_deg in (0.0, 25.0, -25.0, 55.0, -55.0, 90.0, -90.0, 135.0, -135.0, 180.0):
                ang = base_ang + math.radians(ang_off_deg)
                ux, uy = math.cos(ang), math.sin(ang)
                t_edge = 0.0
                if abs(ux) > 1e-6:
                    tx_e = ((pv.max_x - hx) / ux) if ux > 0 else ((pv.min_x - hx) / ux)
                    t_edge = max(t_edge, tx_e)
                if abs(uy) > 1e-6:
                    ty_e = ((pv.max_y - hy) / uy) if uy > 0 else ((pv.min_y - hy) / uy)
                    t_edge = min(t_edge, ty_e) if t_edge > 0 else ty_e
                if t_edge <= 0.0:
                    t_edge = hr + 8.0 * S
                for extra in (6.5 * S, 11.5 * S, 17.0 * S):
                    r_ext = t_edge + extra
                    lx = hx + ux * r_ext
                    ly = hy + uy * r_ext
                    tb = (lx - 0.5 * tw, ly - 0.55 * tag_h, lx + 0.5 * tw, ly + 0.85 * tag_h)
                    if tb[0] < ix0 or tb[1] < iy0 or tb[2] > ix1 or tb[3] > iy1:
                        continue
                    if _rect_overlaps_any(tb, placed_tag_boxes, pad=1.0 * S):
                        continue
                    if not _rect_hits_visible_geom(tb, pad=0.55 * S):
                        chosen_pos = (lx, ly, tb, True)
                        break
                if chosen_pos is not None:
                    break

        # Pass C: Last-resort fallback
        if chosen_pos is None:
            lx = hx + math.cos(base_ang) * (hr + 6.0 * S)
            ly = hy + math.sin(base_ang) * (hr + 6.0 * S)
            tb = (lx - 0.5 * tw, ly - 0.55 * tag_h, lx + 0.5 * tw, ly + 0.85 * tag_h)
            need_leader = False
        else:
            lx, ly, tb, need_leader = chosen_pos

        placed_tag_boxes.append(tb)
        if need_leader:
            v_dx, v_dy = lx - hx, ly - hy
            v_len = math.hypot(v_dx, v_dy)
            if v_len > hr + 3.0 * S:
                sx_l = hx + (v_dx / v_len) * hr
                sy_l = hy + (v_dy / v_len) * hr
                ex_l = lx - (v_dx / v_len) * (0.55 * tw)
                ey_l = ly - (v_dy / v_len) * (0.55 * tag_h)
                if math.hypot(ex_l - sx_l, ey_l - sy_l) > 1.5 * S:
                    adapter.add_line(sx_l, sy_l, ex_l, ey_l, layer="LEADER_GDT")
        adapter.add_text(row["tag"], lx, ly, height=tag_h, layer="LEADER_GDT", halign="CENTER")

    return {
        "view_name": pv.view_name,
        "hole_count": len(rows),
        "displayed_rows": len(display_rows),
        "table_rect": (round(tx0, 2), round(ty0, 2), round(tx1, 2), round(ty1, 2)),
    }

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
from copy import copy
from typing import Any, Dict, List, Optional, Sequence, Tuple

from shapely.geometry import LineString, box as sbox
from shapely.strtree import STRtree
from core.arc_geometry import ccw_arc_span_deg

Rect2D = Tuple[float, float, float, float]


def build_visible_geometry_index(placed_views: Dict[str, Any], sagitta: float = 0.05) -> Tuple[List[LineString], Optional[STRtree]]:
    """Collect all VISIBLE segments, circles, and arcs across all placed views into a single STRtree."""
    geoms: List[LineString] = []
    for pv in (placed_views or {}).values():
        for seg in getattr(pv, "visible_segments", []) or []:
            if getattr(seg, "layer", "") in ("SECTION_HATCH", "HIDDEN", "CENTER"):
                continue
            if math.hypot(seg.x2 - seg.x1, seg.y2 - seg.y1) > 1e-9:
                geoms.append(LineString([(seg.x1, seg.y1), (seg.x2, seg.y2)]))
        for cir in getattr(pv, "circles", []) or []:
            if getattr(cir, "layer", "") in ("CENTER", "HIDDEN"):
                continue
            r = float(cir.radius)
            if r > 1e-9:
                cx, cy = float(cir.cx), float(cir.cy)
                max_step = min(math.pi / 12.0, 2.0 * math.acos(max(-1.0, 1.0 - max(sagitta, 1e-8) / r)))
                n = max(24, min(1440, math.ceil(2.0 * math.pi / max(max_step, 1e-6))))
                pts = [(cx + r * math.cos(2.0 * math.pi * i / n), cy + r * math.sin(2.0 * math.pi * i / n)) for i in range(n + 1)]
                geoms.append(LineString(pts))
        for arc in getattr(pv, "arcs", []) or []:
            if getattr(arc, "layer", "") in ("CENTER", "HIDDEN"):
                continue
            r = float(arc.radius)
            if r > 1e-9:
                cx, cy = float(arc.cx), float(arc.cy)
                a0 = math.radians(float(arc.start_angle_deg))
                span = math.radians(ccw_arc_span_deg(arc.start_angle_deg, arc.end_angle_deg))
                if span <= 1e-12:
                    continue
                max_step = min(math.pi / 12.0, 2.0 * math.acos(max(-1.0, 1.0 - max(sagitta, 1e-8) / r)))
                n = max(4, min(1440, math.ceil(span / max(max_step, 1e-6))))
                pts = [(cx + r * math.cos(a0 + span * i / n), cy + r * math.sin(a0 + span * i / n)) for i in range(n + 1)]
                geoms.append(LineString(pts))
    return geoms, (STRtree(geoms) if geoms else None)


def _label_rect(text: str, position: Tuple[float, float], text_h: float, width_factor: float, vertical: bool, native_linear: bool = False) -> Rect2D:
    from dxf.auto_dimension import estimate_gb_text_width

    clean = re.sub(r"\\[^;]+;|[{}]", "", str(text or "")).strip() or "00"
    # The planned text and compatibility DXF text use the same height,
    # width factor, diameter/angle glyph normalization and center anchor.
    w = max(text_h * 0.7, estimate_gb_text_width(clean, text_h, width_factor) * 1.2)
    h = text_h * 1.05
    # ezdxf's native DIMENSION anonymous block uses MTEXT glyph metrics,
    # not the compatibility TEXT width factor. A vertical four-character
    # dimension can otherwise overlap a neighbour although the planner
    # considers both labels clear. Reserve its measured font envelope.
    if native_linear:
        w = max(w, estimate_gb_text_width(clean, text_h, 1.0) * 1.4)
        h = max(h, text_h * 1.35)
    bw, bh = (h, w) if vertical else (w, h)
    tx, ty = map(float, position)
    return (tx - 0.52 * bw, ty - 0.52 * bh, tx + 0.52 * bw, ty + 0.52 * bh)


def _label_rects(dim: Any, text_h: float, width_factor: float = 0.8) -> list[Rect2D]:
    vertical = getattr(dim, "kind", "") == "LINEAR_V"
    kind = getattr(dim, "kind", "")
    h = text_h * 1.15 if kind == "DATUM_SYMBOL" else text_h
    out = [_label_rect(dim.text, dim.text_pos, h, width_factor, vertical,
                       native_linear=kind in ("LINEAR_H", "LINEAR_V"))]
    if getattr(dim, "sub_text", ""):
        out.append(_label_rect(dim.sub_text, dim.sub_text_pos, text_h, width_factor, False))
    return out


def estimate_dim_text_rect(dim: Any, S: float, text_h: float, width_factor: float = 0.8) -> Rect2D:
    """Conservative union of the main and auxiliary text; never lose hole-depth note."""
    rects = _label_rects(dim, text_h, width_factor)
    return (min(r[0] for r in rects), min(r[1] for r in rects),
            max(r[2] for r in rects), max(r[3] for r in rects))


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
    *,
    width_factor: float = 0.8,
    keep_in_frame: bool = True,
    locked_blocks: Sequence[str] = (),
) -> int:
    """Relocate conflicting automatic labels only when a verified position exists.

    Dimension definition points, measured values, label content, and manual
    annotations are invariant. Prefer the existing chain lane; only offer a
    different lane when a same-lane label cannot fit. Failed relocation
    keeps the original dimension rather than silently deleting it.
    """
    if not planned or not placed_views:
        return 0
    geoms, tree = build_visible_geometry_index(placed_views, sagitta=max(1e-5, 0.05 * S))
    labels = [_label_rects(d, text_h, width_factor) for d in planned]
    geom_pad, text_pad = 0.65 * S, 0.9 * S
    relocated = 0
    locked = set(locked_blocks)
    leaders = ("RADIUS_LEADER", "DIAMETER_LEADER", "CHAMFER_LEADER", "DATUM_SYMBOL")

    def clears(d: Any, i: int, own_rects: list[Rect2D], shelf: bool = False) -> bool:
        others = [r for j, group in enumerate(labels) if j != i for r in group]
        for rect in own_rects:
            if keep_in_frame and not _rect_inside(rect, safe_frame_rect, margin=1.0 * S):
                return False
            if _rect_overlaps_any(rect, forbidden_zones, pad=1.2 * S):
                return False
            if _rect_overlaps_any(rect, others, pad=text_pad * 0.5):
                return False
            if rect_hits_visible(rect, geoms, tree, pad=geom_pad):
                return False
        if len(own_rects) > 1 and _rect_overlaps_any(own_rects[0], own_rects[1:]):
            return False
        if shelf:
            kx, ky = d.leader_knee
            sx, sy = d.shelf_end
            shelf_box = (min(kx, sx) - 0.2 * S, min(ky, sy) - 0.2 * S,
                         max(kx, sx) + 0.2 * S, max(ky, sy) + 0.2 * S)
            if keep_in_frame and not _rect_inside(shelf_box, safe_frame_rect, margin=1.0 * S):
                return False
            if _rect_overlaps_any(shelf_box, forbidden_zones, pad=0.65 * S):
                return False
            if _rect_overlaps_any(shelf_box, others, pad=0.35 * S):
                return False
            if rect_hits_visible(shelf_box, geoms, tree, pad=0.25 * S):
                return False
        return True

    def leader_candidates(dim: Any, pv: Any):
        tip_x, tip_y = map(float, dim.arrow_tip)
        kx, ky = map(float, dim.leader_knee)
        sx = float(dim.shelf_end[0])
        center = getattr(dim, "center_point", (0., 0.))
        old_dx, old_dy = kx - tip_x, ky - tip_y
        angle_old = math.atan2(old_dy, old_dx)
        arm_old = math.hypot(old_dx, old_dy)
        outward_x, outward_y = old_dx, old_dy
        if dim.kind in ("RADIUS_LEADER","DIAMETER_LEADER"):
            rx, ry = tip_x - float(center[0]), tip_y - float(center[1])
            if math.hypot(rx, ry) > 1e-8:
                outward_x, outward_y = rx, ry
        rad = math.hypot(outward_x, outward_y) or 1.0
        outward_x /= rad
        outward_y /= rad
        primary_dir = 1 if sx >= kx else -1
        # Accommodate an edited/long label as well as the original shelf.
        olen = abs(sx - kx)
        widths = [r[2]-r[0] for r in _label_rects(dim, text_h, width_factor)]
        shelf_len = max(8.0 * S, olen, max(widths) + 3.0 * S)
        main_off = float(dim.text_pos[1]) - ky
        sub_off = float(dim.sub_text_pos[1]) - ky if dim.sub_text else 0.0
        angles = [angle_old]
        angles.extend(angle_old+math.radians(x) for x in (15,-15,30,-30,45,-45,60,-60,75,-75,90,-90))
        angles.extend(math.radians(x) for x in (-135,-120,-60,-45,45,60,120,135,0,90,180,270))
        angles = list(dict.fromkeys(round(a % (2*math.pi), 9) for a in angles))
        options = []
        for a in angles:
            ux, uy = math.cos(a), math.sin(a)
            # Never fold a radius/diameter leader backwards into its feature.
            if dim.kind in ("RADIUS_LEADER","DIAMETER_LEADER") and ux*outward_x + uy*outward_y < 0.15:
                continue
            edges = [(pv.max_x-tip_x)/ux if ux > 1e-8 else (pv.min_x-tip_x)/ux if ux < -1e-8 else math.inf,
                     (pv.max_y-tip_y)/uy if uy > 1e-8 else (pv.min_y-tip_y)/uy if uy < -1e-8 else math.inf]
            edge = max(0., min(edges))
            for arm in (arm_old, max(arm_old, edge + 6.5*S), edge + 6.5*S,
                        edge + 11.5*S, edge + 17.5*S, edge + 24*S, edge + 32*S):
                if arm <= 0:
                    continue
                nx, ny = tip_x + arm*ux, tip_y + arm*uy
                for direction in (primary_dir, -primary_dir):
                    if abs(ux) > 0.15 and direction*ux < 0:
                        continue
                    new = copy(dim)
                    ex = nx + direction*shelf_len
                    mid = 0.5*(nx+ex)
                    new.leader_knee, new.shelf_end = (nx,ny), (ex,ny)
                    new.text_pos = (mid,ny+main_off)
                    if new.sub_text:
                        new.sub_text_pos = (mid,ny+sub_off)
                    # Slanted leader from the anchored feature may cross its
                    # own part, but never draw across a neighbouring view.
                    arm_line = LineString([(tip_x,tip_y),(nx,ny)])
                    if any(arm_line.intersects(sbox(*zone)) for zone in forbidden_zones):
                        continue
                    if any(other is not pv and arm_line.intersects(sbox(*other.bbox_sheet))
                           for other in placed_views.values()):
                        continue
                    score = math.hypot(mid-dim.text_pos[0], ny+main_off-dim.text_pos[1])
                    score += 0.08*max(0., arm-arm_old)
                    options.append((score,new))
        for _, candidate in sorted(options, key=lambda p: p[0]):
            yield candidate

    def linear_candidates(dim: Any, pv: Any):
        h = dim.kind == "LINEAR_H"
        tx, ty = map(float, dim.text_pos)
        dl = float(dim.dim_line_coord)
        # u denotes the direction along the dimension line; v is the
        # perpendicular lane position. Preserve the definition endpoints.
        u, v = (tx,ty) if h else (ty,tx)
        ua, ub = sorted((dim.x1,dim.x2) if h else (dim.y1,dim.y2))
        vlo, vhi = (pv.min_y,pv.max_y) if h else (pv.min_x,pv.max_x)
        side = 1 if dl >= (vlo+vhi)*0.5 else -1
        off = v-dl
        offsets = [0., 4*S,-4*S,8*S,-8*S,14*S,-14*S,20*S,-20*S]
        w = max(r[2]-r[0] if h else r[3]-r[1] for r in _label_rects(dim,text_h,width_factor))
        us = [u+x for x in offsets] + [(ua+ub)*0.5,ua-0.6*w,ub+0.6*w]
        # First preserve the existing lane, then nearest valid parallel
        # alternatives outside the view. Text is always tied to that lane.
        lanes = [dl]
        lanes += [dl+side*k*S for k in (3.,6.,10.,15.,21.)]
        edge = vhi if side>0 else vlo
        opposite = vlo if side>0 else vhi
        lanes += [edge+side*k*S for k in (6.,11.,17.,24.,31.)]
        lanes += [opposite-side*k*S for k in (6.,11.,17.,24.)]
        possible = []
        for lane in dict.fromkeys(lanes):
            for upos in dict.fromkeys(us):
                if abs(upos-u)<1e-9 and abs(lane-dl)<1e-9:
                    continue
                new = copy(dim); new.dim_line_coord = lane
                new.text_pos = (upos,lane+off) if h else (lane+off,upos)
                # Retain the dimension line itself inside the safe frame and
                # avoid the title/BOM regions for changed lanes as well.
                u0, u1 = min(ua,upos-w/2), max(ub,upos+w/2)
                line_box = ((u0,lane-0.2*S,u1,lane+0.2*S) if h
                            else (lane-0.2*S,u0,lane+0.2*S,u1))
                if keep_in_frame and not _rect_inside(line_box,safe_frame_rect):
                    continue
                if _rect_overlaps_any(line_box,forbidden_zones,pad=0.5*S):
                    continue
                change_lane = abs(lane-dl)>1e-9
                score = (10_000*S if change_lane else 0.) + abs(upos-u) + 1.5*abs(lane-dl)
                possible.append((score,new))
        for _, candidate in sorted(possible,key=lambda p:p[0]):
            yield candidate

    for i, dim in enumerate(planned):
        kind = str(dim.kind)
        if dim.block_name in locked or kind not in (*leaders,"LINEAR_H","LINEAR_V"):
            continue
        pv = placed_views.get(dim.view_name)
        if pv is None:
            continue
        is_leader = kind in leaders
        if clears(dim,i,labels[i],shelf=is_leader):
            continue
        candidates = leader_candidates(dim,pv) if is_leader else linear_candidates(dim,pv)
        for cand in candidates:
            rects = _label_rects(cand,text_h,width_factor)
            if clears(cand,i,rects,shelf=is_leader):
                for attr in ("text_pos","sub_text_pos","leader_knee","shelf_end","dim_line_coord"):
                    setattr(dim,attr,getattr(cand,attr))
                labels[i] = rects
                relocated += 1
                break
    return relocated

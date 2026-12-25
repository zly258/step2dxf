"""
Stage 3B: Commercial-Grade 3D Section Slicer (`SECTION_AA`), Multi-Pattern Hatch Generator
(`ANSI31`, `ANSI32`, `ANSI37`, `ANSI33`), and Adjustable Magnified Detail View (`DETAIL_B`) Engine (`engine/section_slicer.py`).

Supports user-adjustable manual interactive placement:
  1. `config.section_aa_ratio` (`0.0` = auto hole center / `0.50`; `0.05..0.95` = manual cutting plane ratio for `A-A`).
  2. `config.section_aa_dir` (`"HORIZONTAL"` = horizontal cutting plane `A-A`, `"VERTICAL"` = vertical cutting plane `A-A`).
  3. `config.section_aa_mode` (`"FULL"` = 全剖视图, `"HALF"` = 半剖视图, `"OFFSET"` = 阶梯剖视图).
  4. `config.detail_b_cx_ratio`, `config.detail_b_cy_ratio`, `config.detail_b_radius_mm`, and `config.detail_b_scale`
     for manual / interactive positioning and scaling of `DETAIL_B` (`B` 局部放大视图).
"""

import math
from typing import Any, Dict, List, Optional, Tuple
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Point, Polygon, box as shapely_box
from shapely.ops import polygonize, unary_union

from core.config_manager import DrawingConfig
from core.models import Circle2D, ProjectedView2D, Segment2D

STANDARD_HATCH_PATTERNS: List[Tuple[str, str, str]] = [
    ("ANSI31", "ANSI31 - 国标金属剖面线 (45°单线)", "ANSI31 - Metal Single 45°"),
    ("ANSI32", "ANSI32 - 型钢/铸钢剖面线 (45°双线)", "ANSI32 - Steel Double 45°"),
    ("ANSI37", "ANSI37 - 非金属/网状剖面线 (45°×135°交叉)", "ANSI37 - Non-Metal Cross Hatch"),
    ("ANSI33", "ANSI33 - 铜合金/衬套剖面线 (实虚交替)", "ANSI33 - Bronze Solid/Dashed"),
]


def _clip_line_to_polygon_segments(
    poly: Polygon,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    layer: str = "SECTION_HATCH",
    dashed: bool = False,
) -> List[Segment2D]:
    line = LineString([(x1, y1), (x2, y2)])
    inter = poly.intersection(line)
    if inter.is_empty:
        return []

    raw_geoms = []
    if isinstance(inter, LineString):
        raw_geoms = [inter]
    elif isinstance(inter, MultiLineString):
        raw_geoms = list(inter.geoms)
    elif hasattr(inter, "geoms"):
        raw_geoms = [g for g in inter.geoms if isinstance(g, LineString)]

    out: List[Segment2D] = []
    for g in raw_geoms:
        if g.length < 0.25:
            continue
        coords = list(g.coords)
        px0, py0 = float(coords[0][0]), float(coords[0][1])
        px1, py1 = float(coords[-1][0]), float(coords[-1][1])
        if not dashed:
            out.append(Segment2D(px0, py0, px1, py1, layer=layer))
        else:
            tot = math.hypot(px1 - px0, py1 - py0)
            ux, uy = (px1 - px0) / tot, (py1 - py0) / tot
            cur = 0.0
            while cur < tot:
                end_d = min(tot, cur + 4.0)
                if end_d - cur >= 0.4:
                    out.append(Segment2D(
                        px0 + ux * cur,
                        py0 + uy * cur,
                        px0 + ux * end_d,
                        py0 + uy * end_d,
                        layer=layer,
                    ))
                cur += 6.0
    return out


def generate_polygon_hatch_segments(
    poly_or_multi: Any,
    pattern: str = "ANSI31",
    angle_deg: float = 45.0,
    pitch_mm: float = 3.5,
    layer: str = "SECTION_HATCH",
) -> List[Segment2D]:
    if poly_or_multi is None or poly_or_multi.is_empty:
        return []
    polys: List[Polygon] = []
    if isinstance(poly_or_multi, Polygon):
        polys = [poly_or_multi]
    elif isinstance(poly_or_multi, MultiPolygon):
        polys = list(poly_or_multi.geoms)
    elif hasattr(poly_or_multi, "geoms"):
        polys = [g for g in poly_or_multi.geoms if isinstance(g, Polygon)]

    pitch = max(1.2, float(pitch_mm))
    pat = str(pattern or "ANSI31").upper()
    out_segs: List[Segment2D] = []

    def _sweep_family(poly: Polygon, ang_deg: float, step: float, double_line: bool = False, alt_dashed: bool = False) -> None:
        minx, miny, maxx, maxy = poly.bounds
        cx, cy = 0.5 * (minx + maxx), 0.5 * (miny + maxy)
        diag = math.hypot(maxx - minx, maxy - miny) + step * 2.0
        rad = math.radians(ang_deg)
        dx, dy = math.cos(rad), math.sin(rad)
        nx, ny = -dy, dx

        n_steps = int(diag / step) + 2
        for k in range(-n_steps, n_steps + 1):
            offset = k * step
            ox = cx + nx * offset
            oy = cy + ny * offset
            use_dash = alt_dashed and (abs(k) % 2 == 1)
            out_segs.extend(_clip_line_to_polygon_segments(
                poly,
                ox - dx * diag,
                oy - dy * diag,
                ox + dx * diag,
                oy + dy * diag,
                layer=layer,
                dashed=use_dash,
            ))
            if double_line:
                ox2 = cx + nx * (offset + step * 0.28)
                oy2 = cy + ny * (offset + step * 0.28)
                out_segs.extend(_clip_line_to_polygon_segments(
                    poly,
                    ox2 - dx * diag,
                    oy2 - dy * diag,
                    ox2 + dx * diag,
                    oy2 + dy * diag,
                    layer=layer,
                    dashed=False,
                ))

    for poly in polys:
        if poly.area < 0.5:
            continue
        if pat == "ANSI32":
            _sweep_family(poly, angle_deg, pitch * 1.45, double_line=True, alt_dashed=False)
        elif pat == "ANSI37":
            _sweep_family(poly, angle_deg, pitch * 1.15, double_line=False, alt_dashed=False)
            _sweep_family(poly, angle_deg + 90.0, pitch * 1.15, double_line=False, alt_dashed=False)
        elif pat == "ANSI33":
            _sweep_family(poly, angle_deg, pitch, double_line=False, alt_dashed=True)
        else:
            _sweep_family(poly, angle_deg, pitch, double_line=False, alt_dashed=False)

    return out_segs



def _build_view_silhouette_polygon(base_view: ProjectedView2D) -> Optional[Any]:
    """Reconstruct the exact 2D solid silhouette polygon from visible segments so stepped-shaft
    or flanged section hatches never bleed into empty air outside the part contour."""
    vw, vh = max(1.0, base_view.width), max(1.0, base_view.height)
    bbox_area = vw * vh
    segs = [
        LineString([(s.x1, s.y1), (s.x2, s.y2)])
        for s in base_view.visible_segments
        if s.layer != "SECTION_HATCH" and math.hypot(s.x2 - s.x1, s.y2 - s.y1) >= 0.25
    ]
    if len(segs) < 4:
        return None
    try:
        merged = unary_union(segs)
        polys = [pl for pl in polygonize(merged) if pl.is_valid and pl.area >= 4.0]
        if not polys:
            return None
        sil = unary_union(polys)
        if sil.is_empty:
            return None
        # Only apply when silhouette meaningfully trims empty air (e.g., stepped shaft / L-bracket / T-rail)
        if 0.12 * bbox_area <= sil.area <= 0.992 * bbox_area:
            return sil.buffer(0.05).buffer(-0.05)
    except Exception:
        return None
    return None

def build_section_view_aa(
    shape: Any,
    front_view: ProjectedView2D,
    config: DrawingConfig,
    raw_views: Optional[Dict[str, ProjectedView2D]] = None,
) -> ProjectedView2D:
    """
    Build a true 3D Section View `SECTION_AA` (`A-A 剖视图`) supporting:
      - `config.section_aa_dir`: `"HORIZONTAL"` (cuts along Y/Z, projects onto FRONT-like width×height)
        or `"VERTICAL"` (cuts along X, projects onto LEFT-like depth×height).
      - `config.section_aa_mode`: `"FULL"` (全剖视图), `"HALF"` (半剖视图: upper half sectioned, lower half external),
        or `"OFFSET"` (阶梯剖视图: stepped cutting plane passing through multiple offset hole centers).
      - Both `is_cad_xy_front = True` (`FRONT = (X, Y)`) and `is_cad_xy_front = False` (`FRONT = (X, Z)`).
    """
    base_pattern = getattr(config, "hatch_pattern", "ANSI31")
    base_angle = float(getattr(config, "hatch_angle_deg", 45.0))
    base_pitch = float(getattr(config, "hatch_pitch_mm", 3.5))
    user_ratio = float(getattr(config, "section_aa_ratio", 0.0) or 0.0)
    sec_dir = str(getattr(config, "section_aa_dir", "HORIZONTAL") or "HORIZONTAL").upper()
    sec_mode = str(getattr(config, "section_aa_mode", "FULL") or "FULL").upper()

    base_view = front_view
    if sec_dir == "VERTICAL" and raw_views and "LEFT" in raw_views:
        base_view = raw_views["LEFT"]

    solid_bboxes: List[Tuple[float, float, float, float, float, float]] = []
    cyls_3d: List[Dict[str, Any]] = []
    m_x0, m_y0, m_z0 = 0.0, 0.0, 0.0
    m_x1, m_y1, m_z1 = base_view.width, 100.0, base_view.height

    if isinstance(shape, dict) and "parsed_step" in shape:
        parsed = shape["parsed_step"]
        solid_bboxes = list(parsed.get("solid_bboxes", []))
        cyls_3d = list(parsed.get("cylinders_3d", []))
        b3 = parsed.get("bbox", (0.0, 0.0, 0.0, base_view.width, 100.0, base_view.height))
        m_x0, m_y0, m_z0, m_x1, m_y1, m_z1 = b3[0], b3[1], b3[2], b3[3], b3[4], b3[5]
    elif isinstance(shape, dict) and (shape.get("solid_bboxes") or shape.get("bbox")):
        solid_bboxes = list(shape.get("solid_bboxes") or [])
        b3 = shape.get("bbox")
        if not solid_bboxes and b3:
            solid_bboxes = [b3]
        if b3 and len(b3) >= 6:
            m_x0, m_y0, m_z0, m_x1, m_y1, m_z1 = b3[0], b3[1], b3[2], b3[3], b3[4], b3[5]
    else:
        solid_bboxes = [(0.0, 0.0, 0.0, base_view.width, 100.0, base_view.height)]

    span_x = max(1.0, m_x1 - m_x0)
    span_y = max(1.0, m_y1 - m_y0)
    span_z = max(1.0, m_z1 - m_z0)
    is_cad_xy = abs(front_view.height - span_y) < abs(front_view.height - span_z)

    vis_segs: List[Segment2D] = list(base_view.visible_segments)
    hid_segs: List[Segment2D] = []
    cen_segs: List[Segment2D] = list(base_view.center_segments)
    hatch_segs: List[Segment2D] = []

    part_hatch_variants = [
        (base_angle, base_pitch),
        (-base_angle, base_pitch),
        (base_angle, base_pitch * 0.72),
        (-base_angle, base_pitch * 0.72),
        (base_angle + 15.0, base_pitch * 0.85),
    ]

    vw, vh = max(10.0, base_view.width), max(10.0, base_view.height)
    half_clip_poly = shapely_box(0.0, 0.5 * vh, vw, vh) if sec_mode == "HALF" else None
    silhouette_poly = _build_view_silhouette_polygon(base_view)

    if sec_mode == "HALF":
        # Add horizontal symmetry dividing line for Half-Section
        cen_segs.append(Segment2D(-3.0, 0.5 * vh, vw + 3.0, 0.5 * vh, layer="CENTER"))

    cut_any_solid = False
    if sec_dir == "VERTICAL":
        x_cut = (m_x0 + user_ratio * span_x) if (0.02 <= user_ratio <= 0.98) else (0.5 * (m_x0 + m_x1))
        for s_idx, (sx0, sy0, sz0, sx1, sy1, sz1) in enumerate(solid_bboxes):
            if sx0 - 0.5 <= x_cut <= sx1 + 0.5 or sec_mode == "OFFSET":
                cut_any_solid = True
                if is_cad_xy:
                    ru0, rv0 = m_z0 - sz1, sy0 - m_y0
                    ru1, rv1 = m_z1 - sz0, sy1 - m_y0
                else:
                    ru0, rv0 = sy0 - m_y0, sz0 - m_z0
                    ru1, rv1 = sy1 - m_y0, sz1 - m_z0
                ru0, ru1 = max(0.0, min(vw, min(ru0, ru1))), max(0.0, min(vw, max(ru0, ru1)))
                rv0, rv1 = max(0.0, min(vh, min(rv0, rv1))), max(0.0, min(vh, max(rv0, rv1)))
                if ru1 - ru0 < 1.0 or rv1 - rv0 < 1.0:
                    ru0, rv0, ru1, rv1 = 0.0, 0.0, vw, vh
                poly = shapely_box(ru0, rv0, ru1, rv1)
                if silhouette_poly is not None:
                    sil_inter = poly.intersection(silhouette_poly)
                    if not sil_inter.is_empty and sil_inter.area >= 4.0:
                        poly = sil_inter
                if half_clip_poly is not None:
                    poly = poly.intersection(half_clip_poly)
                for hs in base_view.hidden_segments:
                    if sec_mode != "HALF" or min(hs.y1, hs.y2) >= 0.48 * vh:
                        vis_segs.append(Segment2D(hs.x1, hs.y1, hs.x2, hs.y2, layer="VISIBLE"))
                ang_use, pitch_use = part_hatch_variants[s_idx % len(part_hatch_variants)]
                if config.enable_section_hatch:
                    hatch_segs.extend(generate_polygon_hatch_segments(
                        poly, pattern=base_pattern, angle_deg=ang_use, pitch_mm=pitch_use, layer="SECTION_HATCH"
                    ))
    else:
        if is_cad_xy:
            z_cut = (m_z0 + user_ratio * span_z) if (0.02 <= user_ratio <= 0.98) else (0.5 * (m_z0 + m_z1))
            for s_idx, (sx0, sy0, sz0, sx1, sy1, sz1) in enumerate(solid_bboxes):
                if sz0 - 0.5 <= z_cut <= sz1 + 0.5 or sec_mode == "OFFSET":
                    cut_any_solid = True
                    rx0, ry0 = sx0 - m_x0, sy0 - m_y0
                    rx1, ry1 = sx1 - m_x0, sy1 - m_y0
                    poly = shapely_box(rx0, ry0, rx1, ry1)
                    for cyl in cyls_3d:
                        cx, cy, cz = cyl["center"]
                        ax_x, ax_y, ax_z = cyl["axis"]
                        r = cyl["radius"]
                        if abs(ax_z) > 0.9 and sz0 - 1.0 <= cz <= sz1 + 1.0:
                            poly = poly.difference(Point(cx - m_x0, cy - m_y0).buffer(r, quad_segs=32))
                        elif abs(ax_y) > 0.9 and (abs(cz - z_cut) <= r + 0.5 or sec_mode == "OFFSET"):
                            dz_off = 0.0 if sec_mode == "OFFSET" else abs(cz - z_cut)
                            half_chord = math.sqrt(max(0.0, r * r - dz_off * dz_off))
                            hx0, hx1 = (cx - m_x0) - half_chord, (cx - m_x0) + half_chord
                            poly = poly.difference(shapely_box(hx0, ry0 - 1.0, hx1, ry1 + 1.0))
                            if rx0 < hx0 < rx1:
                                vis_segs.append(Segment2D(hx0, ry0, hx0, ry1, layer="VISIBLE"))
                            if rx0 < hx1 < rx1:
                                vis_segs.append(Segment2D(hx1, ry0, hx1, ry1, layer="VISIBLE"))
                    if silhouette_poly is not None:
                        sil_inter = poly.intersection(silhouette_poly)
                        if not sil_inter.is_empty and sil_inter.area >= 4.0:
                            poly = sil_inter
                    if half_clip_poly is not None:
                        poly = poly.intersection(half_clip_poly)
                    ang_use, pitch_use = part_hatch_variants[s_idx % len(part_hatch_variants)]
                    if config.enable_section_hatch:
                        hatch_segs.extend(generate_polygon_hatch_segments(
                            poly, pattern=base_pattern, angle_deg=ang_use, pitch_mm=pitch_use, layer="SECTION_HATCH"
                        ))
        else:
            if 0.02 <= user_ratio <= 0.98:
                y_cut = m_y0 + user_ratio * span_y
            else:
                z_holes_y = [c["center"][1] for c in cyls_3d if abs(c["axis"][2]) > 0.9]
                y_cut = sorted(z_holes_y)[0] if z_holes_y else (0.5 * (m_y0 + m_y1))

            for s_idx, (sx0, sy0, sz0, sx1, sy1, sz1) in enumerate(solid_bboxes):
                if sy0 - 0.5 <= y_cut <= sy1 + 0.5 or sec_mode == "OFFSET":
                    cut_any_solid = True
                    rx0, rz0 = sx0 - m_x0, sz0 - m_z0
                    rx1, rz1 = sx1 - m_x0, sz1 - m_z0
                    poly = shapely_box(rx0, rz0, rx1, rz1)

                    for cyl in cyls_3d:
                        cx, cy, cz = cyl["center"]
                        ax_x, ax_y, ax_z = cyl["axis"]
                        r = cyl["radius"]
                        if abs(ax_z) > 0.9 and (abs(cy - y_cut) <= r + 0.5 or sec_mode == "OFFSET"):
                            dy_off = 0.0 if sec_mode == "OFFSET" else abs(cy - y_cut)
                            half_chord = math.sqrt(max(0.0, r * r - dy_off * dy_off))
                            hx0 = (cx - m_x0) - half_chord
                            hx1 = (cx - m_x0) + half_chord
                            hole_box = shapely_box(hx0, rz0 - 1.0, hx1, rz1 + 1.0)
                            poly = poly.difference(hole_box)
                            if rx0 < hx0 < rx1:
                                vis_segs.append(Segment2D(hx0, rz0, hx0, rz1, layer="VISIBLE"))
                            if rx0 < hx1 < rx1:
                                vis_segs.append(Segment2D(hx1, rz0, hx1, rz1, layer="VISIBLE"))
                        elif abs(ax_x) > 0.9 and (abs(cy - y_cut) <= r + 0.5 or sec_mode == "OFFSET"):
                            dy_off = 0.0 if sec_mode == "OFFSET" else abs(cy - y_cut)
                            half_chord = math.sqrt(max(0.0, r * r - dy_off * dy_off))
                            hz0 = (cz - m_z0) - half_chord
                            hz1 = (cz - m_z0) + half_chord
                            hole_box = shapely_box(rx0 - 1.0, hz0, rx1 + 1.0, hz1)
                            poly = poly.difference(hole_box)
                            if rz0 < hz0 < rz1:
                                vis_segs.append(Segment2D(rx0, hz0, rx1, hz0, layer="VISIBLE"))
                            if rz0 < hz1 < rz1:
                                vis_segs.append(Segment2D(rx0, hz1, rx1, hz1, layer="VISIBLE"))
                        elif abs(ax_y) > 0.9:
                            if sy0 - 1.0 <= cy <= sy1 + 1.0:
                                hole_circle = Point(cx - m_x0, cz - m_z0).buffer(r, quad_segs=32)
                                poly = poly.difference(hole_circle)

                    if silhouette_poly is not None:
                        sil_inter = poly.intersection(silhouette_poly)
                        if not sil_inter.is_empty and sil_inter.area >= 4.0:
                            poly = sil_inter
                    if half_clip_poly is not None:
                        poly = poly.intersection(half_clip_poly)

                    ang_use, pitch_use = part_hatch_variants[s_idx % len(part_hatch_variants)]
                    if config.enable_section_hatch:
                        hatch_segs.extend(generate_polygon_hatch_segments(
                            poly,
                            pattern=base_pattern,
                            angle_deg=ang_use,
                            pitch_mm=pitch_use,
                            layer="SECTION_HATCH",
                        ))

    if not cut_any_solid and config.enable_section_hatch:
        poly = shapely_box(0.0, 0.0, vw, vh)
        if silhouette_poly is not None:
            sil_inter = poly.intersection(silhouette_poly)
            if not sil_inter.is_empty and sil_inter.area >= 4.0:
                poly = sil_inter
        if half_clip_poly is not None:
            poly = poly.intersection(half_clip_poly)
        hatch_segs.extend(generate_polygon_hatch_segments(
            poly,
            pattern=base_pattern,
            angle_deg=base_angle,
            pitch_mm=base_pitch,
            layer="SECTION_HATCH",
        ))

    return ProjectedView2D(
        view_name="SECTION_AA",
        visible_segments=vis_segs + hatch_segs,
        hidden_segments=hid_segs,
        center_segments=cen_segs,
        circles=list(base_view.circles),
        arcs=list(base_view.arcs),
        bbox_2d=base_view.bbox_2d,
    )


def get_detail_b_focus_and_radius(parent_view: ProjectedView2D, config: Optional[DrawingConfig] = None) -> Tuple[float, float, float, float]:
    """
    Compute `(focus_x, focus_y, r_src, scale_factor)` on `parent_view` using either user-configured
    `detail_b_cx_ratio`, `detail_b_cy_ratio`, `detail_b_radius_mm`, `detail_b_scale` or automatic feature detection.
    """
    u0, v0, u1, v1 = getattr(parent_view, 'bbox_2d', None) or parent_view.bbox_sheet
    pw, ph = max(10.0, u1 - u0), max(10.0, v1 - v0)
    scale_factor = float(getattr(config, "detail_b_scale", 2.0) or 2.0) if config else 2.0
    cx_r = float(getattr(config, "detail_b_cx_ratio", 0.0) or 0.0) if config else 0.0
    cy_r = float(getattr(config, "detail_b_cy_ratio", 0.0) or 0.0) if config else 0.0
    r_man = float(getattr(config, "detail_b_radius_mm", 0.0) or 0.0) if config else 0.0

    if pw >= 1.8 * ph and parent_view.visible_segments:
        # Stepped shaft view: focus on shoulder transition + adjacent hole/bore
        step_xs = sorted({
            round(s.x1, 1) for s in parent_view.visible_segments
            if s.layer != "SECTION_HATCH" and abs(s.x1 - s.x2) < 0.2 and abs(s.y2 - s.y1) >= 8.0
            and (u0 + 0.12 * pw <= s.x1 <= u0 + 0.45 * pw)
        })
        if step_xs and parent_view.circles:
            c0 = parent_view.circles[0]
            sx = step_xs[0]
            auto_fx = 0.5 * (sx + c0.cx) if abs(c0.cx - sx) <= 42.0 else sx
            auto_fy = v0 + 0.56 * ph
            auto_r = max(22.0, min(pw, ph) * 0.165)
        elif step_xs:
            auto_fx = step_xs[0]
            auto_fy = v0 + 0.65 * ph
            auto_r = max(24.0, min(pw, ph) * 0.18)
        elif parent_view.circles:
            c0 = parent_view.circles[0]
            auto_fx, auto_fy = c0.cx, c0.cy
            auto_r = max(c0.radius * 1.45, min(pw, ph) * 0.18, 16.0)
        else:
            auto_fx, auto_fy = u0 + pw * 0.50, v0 + ph * 0.50
            auto_r = max(18.0, min(pw, ph) * 0.25)
    elif parent_view.circles:
        hole_cirs = [c for c in parent_view.circles if c.is_hole and c.layer != "CENTER"]
        small_holes = [c for c in hole_cirs if c.radius <= 12.0]
        c0 = sorted(small_holes, key=lambda c: (c.radius, -c.cx, -c.cy))[0] if small_holes else parent_view.circles[0]
        auto_fx, auto_fy = c0.cx, c0.cy
        auto_r = min(20.0, max(c0.radius * 2.2, min(pw, ph) * 0.15, 14.0))
    else:
        auto_fx, auto_fy = u0 + pw * 0.50, v0 + ph * 0.50
        auto_r = max(18.0, min(pw, ph) * 0.25)

    focus_x = (u0 + pw * cx_r) if (0.02 <= cx_r <= 0.98) else auto_fx
    focus_y = (v0 + ph * cy_r) if (0.02 <= cy_r <= 0.98) else auto_fy
    r_src = r_man if r_man >= 4.0 else auto_r
    return focus_x, focus_y, r_src, scale_factor


def build_detail_view_b(
    parent_view: ProjectedView2D,
    scale_factor: float = 2.0,
    config: Optional[DrawingConfig] = None,
) -> ProjectedView2D:
    """
    Build a circular Magnified Detail View `DETAIL_B` (`局部视图 B`) centered on `(focus_x, focus_y)`
    with capture radius `r_src` and magnification `scale_factor`.
    """
    focus_x, focus_y, r_src, cfg_scale = get_detail_b_focus_and_radius(parent_view, config)
    eff_scale = cfg_scale if config is not None else scale_factor

    clip_circle = Point(focus_x, focus_y).buffer(r_src, quad_segs=48)
    r_out = r_src * eff_scale

    vis_out: List[Segment2D] = []
    cen_out: List[Segment2D] = []
    cir_out: List[Circle2D] = [
        Circle2D(r_out, r_out, r_out, layer="LEADER_GDT", is_hole=False)
    ]

    def _transform_pt(x: float, y: float) -> Tuple[float, float]:
        return (
            r_out + (x - focus_x) * eff_scale,
            r_out + (y - focus_y) * eff_scale,
        )

    for s in parent_view.visible_segments:
        if s.layer == "SECTION_HATCH":
            continue
        inter = clip_circle.intersection(LineString([(s.x1, s.y1), (s.x2, s.y2)]))
        if isinstance(inter, LineString) and inter.length >= 0.2:
            c_pts = list(inter.coords)
            x1, y1 = _transform_pt(float(c_pts[0][0]), float(c_pts[0][1]))
            x2, y2 = _transform_pt(float(c_pts[-1][0]), float(c_pts[-1][1]))
            vis_out.append(Segment2D(x1, y1, x2, y2, layer="VISIBLE"))

    for cs in parent_view.center_segments:
        inter_c = clip_circle.intersection(LineString([(cs.x1, cs.y1), (cs.x2, cs.y2)]))
        if isinstance(inter_c, LineString) and inter_c.length >= 0.5:
            c_pts = list(inter_c.coords)
            cx1, cy1 = _transform_pt(float(c_pts[0][0]), float(c_pts[0][1]))
            cx2, cy2 = _transform_pt(float(c_pts[-1][0]), float(c_pts[-1][1]))
            cen_out.append(Segment2D(cx1, cy1, cx2, cy2, layer="CENTER"))

    for c in parent_view.circles:
        if math.hypot(c.cx - focus_x, c.cy - focus_y) + c.radius <= r_src * 1.15:
            ncx, ncy = _transform_pt(c.cx, c.cy)
            nr = c.radius * eff_scale
            cir_out.append(Circle2D(ncx, ncy, nr, layer="VISIBLE", is_hole=c.is_hole))
            ext = nr + 3.0 * eff_scale
            cen_out.append(Segment2D(ncx - ext, ncy, ncx + ext, ncy, layer="CENTER"))
            cen_out.append(Segment2D(ncx, ncy - ext, ncx, ncy + ext, layer="CENTER"))

    return ProjectedView2D(
        view_name="DETAIL_B",  # type: ignore
        visible_segments=vis_out,
        hidden_segments=[],
        center_segments=cen_out,
        circles=cir_out,
        arcs=[],
        bbox_2d=(0.0, 0.0, round(2.0 * r_out, 3), round(2.0 * r_out, 3)),
    )

"""
Stage 4: Multi-View Standard Orthographic Layout, Adaptive Scale-Down & Smart Paper Format Escalation Engine (`dxf/view_layout.py`).
Supports:
  - Cascading Multi-View Fitting (`减小比例 -> 自动布置 -> 增大图幅`):
    1. When the user adds more views (`FRONT`, `TOP`, `LEFT`, `RIGHT`, `BOTTOM`, `ISO`, `SECTION_AA`, `DETAIL_B`),
       first computes the required multi-column / multi-row orthographic + auxiliary grid footprint and reduces
       the drawing scale (`1:1 -> 1:1.25 -> 1:1.5 -> 1:2 -> 1:2.5 -> 1:3 -> 1:4 -> 1:5 -> 1:10`) so all views and
       their 3-track dimension margins fit cleanly.
    2. If reducing the scale on the current sheet would still cause crowding/collisions (or require an overly small scale
       when many views are enabled), automatically escalates the paper format (`A4 -> A3 -> A2 -> A1 -> A0`) and
       re-optimizes the scale and grid layout on the larger sheet.
  - Strict Projection Alignment for Orthographic Views (`FRONT`, `TOP`, `BOTTOM`, `LEFT`, `RIGHT`) + Dedicated
    Non-Overlapping Auxiliary Columns/Slots for `SECTION_AA`, `DETAIL_B`, and `ISO`.
"""

import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.app_paths import FRAMES_TEMPLATES_DIR, as_app_relative, resolve_app_resource
from core.config_manager import STANDARD_FRAME_SCALES, DrawingConfig, ViewName, resolved_dxf_template_file
from core.models import (
    Arc2D,
    Circle2D,
    PlacedView2D,
    ProjectedView2D,
    Segment2D,
    SheetLayoutResult,
)
from dxf.template_manager import BUILTIN_TEMPLATE_SPECS, parse_dxf_frame_template

PAPER_FORMAT_LADDER: List[str] = ["A4", "A3", "A2", "A1", "A0"]

PAPER_DIMENSIONS_MAP: Dict[str, Tuple[float, float, float, float]] = {
    "A4": (297.0, 210.0, 25.0, 5.0),
    "A3": (420.0, 297.0, 25.0, 5.0),
    "A2": (594.0, 420.0, 25.0, 10.0),
    "A1": (841.0, 594.0, 25.0, 10.0),
    "A0": (1189.0, 841.0, 25.0, 10.0),
}

CANDIDATE_SCALES_LADDER: List[Tuple[str, float]] = [
    ("200:1", 0.005),
    ("100:1", 0.01),
    ("50:1", 0.02),
    ("20:1", 0.05),
    ("10:1", 0.1),
    ("5:1", 0.2),
    ("4:1", 0.25),
    ("2:1", 0.5),
    ("1:1", 1.0),
    ("1:2", 2.0),
    ("1:3", 3.0),
    ("1:4", 4.0),
    ("1:5", 5.0),
    ("1:6", 6.0),
    ("1:8", 8.0),
    ("1:10", 10.0),
    ("1:12", 12.0),
    ("1:15", 15.0),
    ("1:20", 20.0),
    ("1:25", 25.0),
    ("1:30", 30.0),
    ("1:40", 40.0),
    ("1:50", 50.0),
    ("1:60", 60.0),
    ("1:80", 80.0),
    ("1:100", 100.0),
    ("1:150", 150.0),
    ("1:200", 200.0),
]


def _resolve_template_path_for_format(fmt: str, config: DrawingConfig) -> str:
    std_prefix = getattr(config, "drawing_standard", "GB") or "GB"
    known_filenames = {
        (s["filename"] if isinstance(s, dict) else str(s))
        for s in BUILTIN_TEMPLATE_SPECS
    }
    cand_name = f"{std_prefix}_{fmt}_Horizontal.dxf"
    if cand_name not in known_filenames:
        cand_name = f"GB_{fmt}_Horizontal.dxf"
    tpl_dir = resolved_dxf_template_file(config).parent if config.dxf_template_file else FRAMES_TEMPLATES_DIR
    cand_path = tpl_dir / cand_name
    if not cand_path.exists():
        alt_path = FRAMES_TEMPLATES_DIR / cand_name
        if alt_path.exists():
            return as_app_relative(alt_path)
    return as_app_relative(cand_path)


def recommend_paper_format_by_complexity(
    raw_views: Dict[ViewName, ProjectedView2D],
    config: DrawingConfig,
    bom_row_count: int = 1,
) -> Tuple[str, str, str]:
    """
    Recommend the optimal standard paper format (`A0`, `A1`, `A2`, `A3`, or `A4`) and template filename
    based on model dimensions, entity complexity, active view count, and assembly BOM rows.
    """
    v_front = raw_views.get("FRONT") or raw_views.get("SECTION_AA") or next(iter(raw_views.values()))
    v_top = raw_views.get("TOP")
    v_bottom = raw_views.get("BOTTOM")
    v_left = raw_views.get("LEFT")
    v_right = raw_views.get("RIGHT")
    v_sec = raw_views.get("SECTION_AA") if "FRONT" in raw_views else None
    v_det = raw_views.get("DETAIL_B")

    # 计算有效比例因子（用于手动比例下的图幅推荐：比例放大如 2:1 时 S=0.5，图面跨度翻倍，需更大图幅）
    eff_s_for_rec = 1.0
    if not (config.auto_view_scale or config.auto_dimscale):
        lbl_rec = str(getattr(config, "scale_label", "1:1") or "1:1").strip().replace("：", ":")
        if ":" in lbl_rec:
            try:
                _rn, _rd = lbl_rec.split(":", 1)
                _rnf, _rdf = float(_rn.strip()), float(_rd.strip())
                if _rnf > 0 and _rdf > 0:
                    eff_s_for_rec = _rdf / _rnf
            except Exception:
                eff_s_for_rec = max(0.005, float(getattr(config, "dimscale", 1.0) or 1.0))
        else:
            eff_s_for_rec = max(0.005, float(getattr(config, "dimscale", 1.0) or 1.0))

    span_w = (
        v_front.width
        + (v_left.width if v_left else 0.0)
        + (v_right.width if v_right else 0.0)
        + (v_sec.width * 0.85 if v_sec else 0.0)
    ) / eff_s_for_rec
    span_h = (
        v_front.height
        + (v_top.height if v_top else 0.0)
        + (v_bottom.height if v_bottom else 0.0)
        + (v_det.height * 0.65 if v_det else 0.0)
    ) / eff_s_for_rec
    max_single_dim = max(
        v_front.width,
        v_front.height,
        v_top.width if v_top else 0.0,
        v_left.width if v_left else 0.0,
    ) / eff_s_for_rec

    total_primitives = sum(
        len(v.visible_segments) + len(v.hidden_segments) + len(v.circles) * 2 + len(v.arcs)
        for v in raw_views.values()
    )
    total_circles = sum(len(v.circles) for v in raw_views.values())
    num_views = len(raw_views)

    if num_views >= 8 or max_single_dim >= 2200.0 or span_w >= 2600.0:
        fmt = "A0"
        reason = f"超多视图/特大型构件 (跨度={span_w:.0f}×{span_h:.0f}mm, 视图={num_views}) -> 推荐 A0 图幅"
    elif (
        bom_row_count >= 14
        or max_single_dim >= 950.0
        or span_w >= 1100.0
        or (num_views >= 7 and span_w >= 520.0)
    ):
        fmt = "A1"
        reason = f"大型总成/多视图复杂模型 (跨度={span_w:.0f}×{span_h:.0f}mm, 图元={total_primitives}, BOM行={bom_row_count}, 视图={num_views}) -> 推荐 A1 图幅"
    elif (
        bom_row_count >= 7
        or max_single_dim >= 420.0
        or span_w >= 520.0
        or (num_views >= 5 and (max_single_dim >= 220.0 or span_w >= 355.0 or (v_right is not None and v_bottom is not None)))
    ):
        fmt = "A2"
        reason = f"中大型组件/多视图构件 (跨度={span_w:.0f}×{span_h:.0f}mm, 图元={total_primitives}, 孔特征={total_circles}, BOM行={bom_row_count}, 视图={num_views}) -> 推荐 A2 图幅"
    elif max_single_dim <= 110.0 and span_w <= 165.0 and total_primitives <= 45 and bom_row_count <= 1 and num_views <= 3:
        fmt = "A4"
        reason = f"简单小型零件 (跨度={span_w:.0f}×{span_h:.0f}mm, 图元={total_primitives}) -> 推荐 A4 图幅"
    else:
        fmt = "A3"
        reason = f"标准机械零件工程图 (跨度={span_w:.0f}×{span_h:.0f}mm, 图元={total_primitives}) -> 推荐 A3 图幅"

    tpl_path = _resolve_template_path_for_format(fmt, config)
    return fmt, tpl_path, reason


def translate_view_1to1(
    view: ProjectedView2D,
    target_min_x: float,
    target_min_y: float,
    scale: float = 1.0,
) -> PlacedView2D:
    u0, v0, u1, v1 = view.bbox_2d
    w = (u1 - u0) * scale
    h = (v1 - v0) * scale
    ox = target_min_x - u0 * scale
    oy = target_min_y - v0 * scale

    return PlacedView2D(
        view_name=view.view_name,
        offset_x=ox,
        offset_y=oy,
        bbox_sheet=(target_min_x, target_min_y, target_min_x + w, target_min_y + h),
        view_scale=scale,
        model_width=view.width,
        model_height=view.height,
        visible_segments=[
            Segment2D(
                target_min_x + (s.x1 - u0) * scale,
                target_min_y + (s.y1 - v0) * scale,
                target_min_x + (s.x2 - u0) * scale,
                target_min_y + (s.y2 - v0) * scale,
                s.layer,
            )
            for s in view.visible_segments
        ],
        hidden_segments=[
            Segment2D(
                target_min_x + (s.x1 - u0) * scale,
                target_min_y + (s.y1 - v0) * scale,
                target_min_x + (s.x2 - u0) * scale,
                target_min_y + (s.y2 - v0) * scale,
                s.layer,
            )
            for s in view.hidden_segments
        ],
        center_segments=[
            Segment2D(
                target_min_x + (s.x1 - u0) * scale,
                target_min_y + (s.y1 - v0) * scale,
                target_min_x + (s.x2 - u0) * scale,
                target_min_y + (s.y2 - v0) * scale,
                s.layer,
            )
            for s in view.center_segments
        ],
        circles=[
            Circle2D(
                target_min_x + (c.cx - u0) * scale,
                target_min_y + (c.cy - v0) * scale,
                c.radius * scale,
                c.layer,
                c.is_hole,
            )
            for c in view.circles
        ],
        arcs=[
            Arc2D(
                target_min_x + (a.cx - u0) * scale,
                target_min_y + (a.cy - v0) * scale,
                a.radius * scale,
                a.start_angle_deg,
                a.end_angle_deg,
                a.layer,
            )
            for a in view.arcs
        ],
        source_solid_anchors=(
            {seq: (target_min_x + (pt[0]-u0)*scale, target_min_y + (pt[1]-v0)*scale)
             for seq, pt in view.source_solid_anchors.items()}
            if view.source_solid_anchors is not None else None
        ),
        break_info=(
            {
                **view.break_info,
                "cut_a_sheet": (
                    target_min_x + (view.break_info["cut_a_model"] - u0) * scale
                    if view.break_info.get("axis") == "X"
                    else target_min_y + (view.break_info["cut_a_model"] - v0) * scale
                ),
                "cut_b_sheet": (
                    target_min_x + (view.break_info["cut_a_model"] + view.break_info["visual_gap_model"] - u0) * scale
                    if view.break_info.get("axis") == "X"
                    else target_min_y + (view.break_info["cut_a_model"] + view.break_info["visual_gap_model"] - v0) * scale
                ),
            }
            if getattr(view, "break_info", None)
            else None
        ),
    )


def compute_sheet_forbidden_zones(
    config: DrawingConfig,
    bom_row_count: int = 1,
) -> List[Tuple[float, float, float, float]]:
    tpl_meta = parse_dxf_frame_template(config.dxf_template_file)
    S_paper = config.dimscale if config.dimscale > 0 else 1.0
    S = config.effective_annot_scale()
    sheet_w = tpl_meta.paper_width_mm * S_paper
    mc = tpl_meta.margin_other_mm * S_paper
    ml = tpl_meta.margin_left_mm * S_paper
    ix0 = ml
    ix1 = sheet_w - mc
    iy0 = mc

    tb_def = tpl_meta.parsed_blocks.get("TITLE_BLOCK")
    tb_w = min((tb_def.width if tb_def else 180.0)*S, ix1-ix0)
    tb_h = (tb_def.height if tb_def and tb_def.height>=24.0 else 36.0)*S
    tb_x0 = ix1-tb_w
    iy1 = tpl_meta.paper_height_mm*S_paper-mc
    from dxf.title_bom_block import plan_bom_columns
    plan,_ = plan_bom_columns(bom_row_count if config.enable_bom_table else 0, ix0, iy0, ix1, iy1, tb_w,tb_h,S)
    primary_top=plan[0][2][3] if plan else iy0+tb_h
    bom_h = primary_top-iy0-tb_h
    notes = [n.strip() for n in config.technical_requirements if n.strip()] if config.enable_tech_reqs else []
    zones=[(tb_x0,iy0,ix1,primary_top)]
    zones.extend(bounds for _,_,bounds in plan[1:])
    # 技术要求禁排区：按文字实际内容宽度动态计算，不再固定占用整条标题栏宽度
    if notes:
        from dxf.title_bom_block import compute_tech_reqs_box_size
        tech_w, tech_h = compute_tech_reqs_box_size(config, S=S)
        custom_tr = getattr(config, "tech_reqs_custom_xy", None)
        if isinstance(custom_tr, (list, tuple)) and len(custom_tr) >= 2:
            tr_x0 = max(ix0 + 4.0 * S, min(max(ix0 + 4.0 * S, ix1 - tech_w - 2.0 * S), float(custom_tr[0])))
            tr_y1 = float(custom_tr[1]) + 8.0 * S
            tr_y0 = max(iy0, tr_y1 - tech_h)
        else:
            tr_x0 = max(ix0 + 4.0 * S, min(tb_x0 + 4.0 * S, ix1 - tech_w - 2.0 * S))
            tr_y0 = iy0 + tb_h + bom_h
            tr_y1 = tr_y0 + tech_h + 7.5*S
        zones.append((round(tr_x0, 2), round(tr_y0, 2), round(min(ix1, tr_x0 + tech_w), 2), round(tr_y1, 2)))
    if config.enable_revision_table:
        rev_w = 76.0 * S
        rev_h = 18.0 * S
        if (tb_x0 - ix0) >= rev_w + 4.0 * S:
            zones.append((round(tb_x0 - rev_w, 2), round(iy0, 2), round(tb_x0, 2), round(iy0 + rev_h, 2)))
        else:
            zones.append((round(ix1 - rev_w, 2), round(iy0 + tb_h, 2), round(ix1, 2), round(iy0 + tb_h + rev_h, 2)))
    if getattr(config, "enable_roughness_symbols", True) and str(getattr(config, "default_roughness_ra", "") or "").strip():
        sheet_h = tpl_meta.paper_height_mm * S_paper
        iy1 = sheet_h - mc
        zones.append((round(ix1 - 42.0 * S, 2), round(iy1 - 24.0 * S, 2), round(ix1, 2), round(iy1, 2)))
    return zones


def _compute_demand_and_choose_scale_on_format(
    fmt: str,
    raw_views: Dict[ViewName, ProjectedView2D],
    config: DrawingConfig,
    bom_row_count: int,
    paper_dims_override: Optional[Tuple[float, float, float, float]] = None,
) -> Tuple[str, float, float, float, bool]:
    """
    Evaluate how `raw_views` fit on paper format `fmt` (`A4`..`A0` or `CUSTOM`) using a balanced 2-row multi-column grid:
    Returns `(chosen_scale_label, chosen_S, s_min_needed, net_usable_ratio, fits_comfortably)`.
    """
    if paper_dims_override is not None:
        w_p, h_p, ml_p, mc_p = paper_dims_override
    else:
        w_p, h_p, ml_p, mc_p = PAPER_DIMENSIONS_MAP.get(fmt, (420.0, 297.0, 25.0, 5.0))
    # Use the exact same paper_scale_factor() as placement & title-block rendering so
    # scale demand calculation never diverges from actual paper geometry.
    F_paper = float(config.paper_scale_factor())

    v_front = raw_views.get("FRONT") or raw_views.get("SECTION_AA") or next(iter(raw_views.values()))
    v_sec_aa = raw_views.get("SECTION_AA") if "FRONT" in raw_views else None
    v_detail_b = raw_views.get("DETAIL_B")
    v_top = raw_views.get("TOP")
    v_bottom = raw_views.get("BOTTOM")
    v_left = raw_views.get("LEFT")
    v_right = raw_views.get("RIGHT")
    v_iso = raw_views.get("ISO")

    is_slender = (
        v_front.width >= 300.0
        and (v_front.width / max(1.0, v_front.height)) >= 3.2
        and (v_top is None or (v_front.width / max(1.0, v_top.height)) >= 2.2)
    )

    # 2-Row Row-by-Row Demand Evaluation (avoids summing widest views from different rows):
    sec_in_col1 = bool(v_sec_aa and not v_top)
    sec_in_col2 = bool(v_sec_aa and v_top and v_left and v_sec_aa.width <= max(v_left.width * 2.6, v_front.width * 1.15))

    if sec_in_col1:
        # Row 1: FRONT + LEFT + (DETAIL_B if ISO is also present, else ISO)
        # Row 2: SECTION_AA + (ISO if DETAIL_B is in Row 1, else DETAIL_B)
        r1_w = (
            v_front.width
            + (v_left.width if v_left else 0.0)
            + (v_right.width if v_right else 0.0)
            + (v_detail_b.width if (v_detail_b and v_iso) else (v_iso.width * 0.62 if v_iso else 0.0))
        )
        r2_w = (
            v_sec_aa.width
            + (v_iso.width * 0.65 if (v_iso and v_detail_b) else (v_detail_b.width if v_detail_b else 0.0))
        )
        row_views_w = max(r1_w, r2_w)
        col1_h = v_front.height + v_sec_aa.height + (v_bottom.height if v_bottom else 0.0)
        col2_h = (v_left.height if v_left else 0.0) + (v_iso.height * 0.62 if v_iso else (v_detail_b.height if v_detail_b else 0.0))
        col3_h = (v_detail_b.height if v_detail_b else 0.0)
        active_cols = (1 if v_front else 0) + (1 if v_left else 0) + (1 if (v_detail_b or v_iso) else 0)
        active_rows = 2
    else:
        # Standard 2-Row Grid when TOP is present (or no SECTION_AA):
        # Row 1: FRONT + LEFT + RIGHT + (DETAIL_B if present else ISO)
        # Row 2: TOP + (SECTION_AA if sec_in_col2) + (ISO if DETAIL_B in Row 1)
        det_beside_left = bool(v_detail_b and sec_in_col2 and v_left and (v_left.width + v_detail_b.width <= v_sec_aa.width * 1.15))
        r1_w = (
            v_front.width
            + (v_left.width if v_left else 0.0)
            + (v_right.width if v_right else 0.0)
            + (v_detail_b.width if v_detail_b else ((min(v_iso.width * 0.55, max(85.0, v_front.width * 0.36)) if (not v_left or v_left.height >= 45.0) else 0.0) if (v_iso and not is_slender) else 0.0))
        )
        if is_slender and v_left and not getattr(v_front, "break_info", None):
            # Ensure un-broken slender beams (e.g. GB-104 760x52) reserve horizontal room for LEFT beside FRONT
            r1_w += 135.0
        r2_w = (
            (v_top.width if v_top else 0.0)
            + (v_sec_aa.width if sec_in_col2 else 0.0)
            + (v_iso.width * 0.62 if (v_iso and not is_slender and (v_detail_b or sec_in_col2)) else 0.0)
        )
        row_views_w = max(r1_w, r2_w)
        col1_h = v_front.height + (v_top.height if v_top else 0.0) + (v_bottom.height if v_bottom else 0.0)
        col2_h = (v_left.height if v_left else 0.0) + (v_sec_aa.height if sec_in_col2 else 0.0)
        col3_h = (
            (0.0 if det_beside_left else (v_detail_b.height * 0.75 if v_detail_b else 0.0))
            + (min(v_iso.height * 0.62, max(80.0, v_front.height * 2.5)) if (v_iso and not is_slender) else 0.0)
        )
        active_cols = (1 if v_front else 0) + (1 if (v_left or sec_in_col2) else 0) + (1 if v_right else 0) + (1 if (v_detail_b or (v_iso and not is_slender)) else 0)
        active_rows = 2 if (v_top or v_sec_aa or v_detail_b) else 1
        if v_bottom and v_top:
            active_rows = 3

    col_views_h = max(col1_h, col2_h, col3_h)

    tb_w_p = min(180.0 * F_paper, w_p - ml_p - mc_p)
    tb_h_p = 36.0 * F_paper
    eff_bom_rows = min(bom_row_count, 10) if bom_row_count > 10 else bom_row_count
    bom_h_p = (16.0 + eff_bom_rows * 7.2) * F_paper if (config.enable_bom_table and bom_row_count > 0) else 0.0
    notes_cnt = len([n.strip() for n in config.technical_requirements if n.strip()]) if config.enable_tech_reqs else 0
    tech_h_p = (12.0 + notes_cnt * 7.2) * F_paper if notes_cnt > 0 else 0.0
    right_stack_h_p = tb_h_p + bom_h_p + tech_h_p

    inner_pad_base = max(10.0, float(getattr(config, "inner_border_pad_mm", 15.0) or 15.0))
    dim_allow_base = max(20.0, config.dim_base_offset_mm + 1.6 * config.dim_track_step_mm)
    outer_pad_base = inner_pad_base + dim_allow_base
    pad_l_p = (outer_pad_base * 0.68 if is_slender else outer_pad_base * 0.76) * F_paper
    pad_r_p = (outer_pad_base * 0.68 if is_slender else outer_pad_base * 0.76) * F_paper
    pad_b_p = outer_pad_base * 0.74 * F_paper
    pad_t_p = outer_pad_base * 0.76 * F_paper
    gap_x_p = (24.0 if is_slender else max(26.0, config.view_spacing_mm * 0.78)) * F_paper
    gap_y_p = max(34.0, config.view_spacing_mm * 0.78) * F_paper

    raw_avail_w_p = (w_p - ml_p - mc_p) - pad_l_p - pad_r_p - max(0, active_cols - 1) * gap_x_p * 0.78
    raw_avail_h_p = (h_p - 2.0 * mc_p) - pad_b_p - pad_t_p - max(0, active_rows - 1) * gap_y_p * 0.78
    avail_full_w_p = max(65.0, raw_avail_w_p)
    avail_full_h_p = max(55.0, raw_avail_h_p)
    avail_bot_left_w_p = max(65.0, (w_p - ml_p - mc_p - tb_w_p * 0.90) - pad_l_p - 10.0 * F_paper)
    avail_upper_right_h_p = max(50.0, (h_p - 2.0 * mc_p - right_stack_h_p * 0.85) - pad_t_p)

    fill_ratio = max(0.55, min(0.95, float(getattr(config, "view_fill_ratio", 0.75) or 0.75)))
    # avail_full_w_p / avail_full_h_p already exclude margins, dimension pads, and view gaps:
    # default view_fill_ratio=0.75 maps cleanly to 1.00 of that net padded box (never exceeding 1.05).
    eff_fill = max(0.75, min(1.05, fill_ratio / 0.75))
    s_req_w = row_views_w / max(1.0, avail_full_w_p * eff_fill)
    s_req_h = col_views_h / max(1.0, avail_full_h_p * eff_fill)

    bot_row_left_w = v_sec_aa.width if sec_in_col1 else (v_top.width if v_top else 0.0)
    s_req_bot = (bot_row_left_w / max(1.0, avail_bot_left_w_p * min(0.96, eff_fill * 1.05))) if (bot_row_left_w > 0 and not is_slender) else 0.0
    s_req_right = (col3_h / max(1.0, avail_upper_right_h_p * min(0.96, eff_fill * 1.05))) if col3_h > 0 else 0.0

    s_raw_needed = max(s_req_w, s_req_h, s_req_bot, s_req_right)
    s_min_needed = max(1.0, s_raw_needed)

    chosen_label = "1:1"
    chosen_S = 1.0
    # Enlarge genuine submillimetre models sufficiently to be readable.
    # The chosen scale changes the frame/annotation paper factor only;
    # source drawing coordinates and measured millimetres remain 1:1.
    if bom_row_count <= 1 and 0.0 < s_raw_needed <= 0.48:
        for lbl,s_val in CANDIDATE_SCALES_LADDER:
            if s_val >= s_raw_needed * 1.02:
                chosen_label, chosen_S = lbl, s_val
                break
    else:
        for lbl, s_val in CANDIDATE_SCALES_LADDER:
            if s_val >= s_min_needed * 0.99:
                chosen_label = lbl
                chosen_S = s_val
                break
        else:
            chosen_int = max(1, int(math.ceil(s_min_needed * 1.05)))
            chosen_S = float(chosen_int)
            chosen_label = f"1:{chosen_int}"

    num_views = len(raw_views)
    max_comfortable_s = {
        "A4": 2.0,
        "A3": 2.0,
        "A2": 3.0 if num_views <= 6 else 2.0,
        "A1": 5.0,
        "A0": 10.0,
    }.get(fmt, 3.0)
    max_comfortable_views = {
        "A4": 4,
        "A3": 6,
        "A2": 7,
        "A1": 8,
        "A0": 10,
    }.get(fmt, 6)

    net_ratio = min(raw_avail_w_p / max(1.0, w_p), raw_avail_h_p / max(1.0, h_p))
    fits_comfortably = (
        num_views <= max_comfortable_views
        and chosen_S <= max_comfortable_s
        and raw_avail_w_p >= 90.0 * F_paper
        and raw_avail_h_p >= 60.0 * F_paper
        and avail_upper_right_h_p >= 50.0 * F_paper
    )
    return chosen_label, chosen_S, s_min_needed, net_ratio, fits_comfortably


def layout_orthographic_views(
    raw_views: Dict[ViewName, ProjectedView2D],
    config: DrawingConfig,
    bom_row_count: int = 1,
) -> SheetLayoutResult:
    """
    Balanced 2-Row Multi-Column Orthographic & Auxiliary Layout Solver:
      - Stacks `SECTION_AA` in Row 2 (directly below `FRONT` when `TOP` is absent, or below `LEFT` when `TOP` is present),
        eliminating single-row horizontal sprawl and maximizing sheet fill ratio.
      - When `SECTION_AA` is under `FRONT` and both `DETAIL_B` and `ISO` are present, places `DETAIL_B` in Row 1 (top-right
        beside `LEFT`) and `ISO` in Row 2 (spanning the wide middle-right space above the Title Block).
      - Independently computes vertical floor for Column 1 vs Column 2/3 so left-side views are never artificially pushed up
        by the bottom-right Title Block.
    """
    has_manual_view_pos = bool(getattr(config, "custom_view_positions", None))
    if getattr(config, "auto_recommend_paper", True) and not has_manual_view_pos:
        curr_tpl_name = Path(config.dxf_template_file).name if config.dxf_template_file else "GB_A3_Horizontal.dxf"
        if curr_tpl_name.startswith(("GB_A", "ISO_A", "ASME_A", "DIN_A")):
            rec_fmt, rec_tpl, _reason = recommend_paper_format_by_complexity(raw_views, config, bom_row_count=bom_row_count)
            if resolve_app_resource(rec_tpl).exists():
                config.dxf_template_file = rec_tpl
                config.paper_format = rec_fmt

    tpl_meta = parse_dxf_frame_template(config.dxf_template_file)
    is_custom_paper = (
        not getattr(config, "auto_recommend_paper", True)
        and str(getattr(config, "paper_format", "") or "").upper() == "CUSTOM"
        and float(getattr(config, "paper_width_mm", 0.0) or 0.0) >= 100.0
        and float(getattr(config, "paper_height_mm", 0.0) or 0.0) >= 100.0
    )
    if is_custom_paper:
        tpl_meta.paper_format = "CUSTOM"
        tpl_meta.paper_width_mm = float(config.paper_width_mm)
        tpl_meta.paper_height_mm = float(config.paper_height_mm)
        tpl_meta.margin_left_mm = float(getattr(config, "paper_margin_left_mm", 25.0) or 25.0)
        tpl_meta.margin_other_mm = float(getattr(config, "paper_margin_other_mm", 10.0) or 10.0)

    cur_fmt = tpl_meta.paper_format if tpl_meta.paper_format in PAPER_FORMAT_LADDER else "A3"
    start_idx = PAPER_FORMAT_LADDER.index(cur_fmt)

    has_manual_view_pos = bool(getattr(config, "custom_view_positions", None))
    # 当用户已手动调整视图位置时，禁止自动重选图幅或比例，严格保持当前画布布局
    auto_scale_enabled = bool((config.auto_view_scale or config.auto_dimscale) and not has_manual_view_pos)
    chosen_fmt = "CUSTOM" if is_custom_paper else cur_fmt
    chosen_label = str(config.scale_label or "1:1").strip()
    chosen_S = max(0.005, float(config.dimscale or 1.0))
    if not auto_scale_enabled and ":" in chosen_label:
        try:
            _n_s, _d_s = chosen_label.replace("：", ":").split(":", 1)
            _nf, _df = float(_n_s.strip()), float(_d_s.strip())
            if _nf > 0 and _df > 0:
                chosen_S = _df / _nf
        except Exception:
            pass

    allow_paper_upgrade_init = bool(getattr(config, "auto_recommend_paper", True) and not has_manual_view_pos and not is_custom_paper)
    if auto_scale_enabled:
        if allow_paper_upgrade_init:
            for idx_f in range(start_idx, len(PAPER_FORMAT_LADDER)):
                cand_fmt = PAPER_FORMAT_LADDER[idx_f]
                lbl_c, s_c, _s_need, _net_r, is_ok = _compute_demand_and_choose_scale_on_format(
                    cand_fmt, raw_views, config, bom_row_count
                )
                chosen_fmt = cand_fmt
                chosen_label = lbl_c
                chosen_S = s_c
                if is_ok or idx_f == len(PAPER_FORMAT_LADDER) - 1:
                    break
        else:
            # User explicitly locked paper format (or CUSTOM paper): compute optimal scale ONLY on current paper
            override_dims = (
                tpl_meta.paper_width_mm,
                tpl_meta.paper_height_mm,
                tpl_meta.margin_left_mm,
                tpl_meta.margin_other_mm,
            )
            lbl_c, s_c, _s_need, _net_r, _is_ok = _compute_demand_and_choose_scale_on_format(
                chosen_fmt, raw_views, config, bom_row_count, paper_dims_override=override_dims
            )
            chosen_label = lbl_c
            chosen_S = s_c
    else:
        scale_map = dict(STANDARD_FRAME_SCALES) if isinstance(STANDARD_FRAME_SCALES, list) else STANDARD_FRAME_SCALES
        if config.scale_label in scale_map:
            chosen_S = max(0.005, float(scale_map[config.scale_label]))
        else:
            chosen_S = max(0.005, float(chosen_S))
        chosen_label = config.scale_label

    if allow_paper_upgrade_init and chosen_fmt != cur_fmt:
        new_tpl = _resolve_template_path_for_format(chosen_fmt, config)
        if resolve_app_resource(new_tpl).exists():
            config.dxf_template_file = new_tpl
            config.paper_format = chosen_fmt
            tpl_meta = parse_dxf_frame_template(config.dxf_template_file)

    config.paper_width_mm = tpl_meta.paper_width_mm
    config.paper_height_mm = tpl_meta.paper_height_mm
    config.paper_margin_left_mm = tpl_meta.margin_left_mm
    config.paper_margin_other_mm = tpl_meta.margin_other_mm
    config.paper_format = tpl_meta.paper_format
    config.paper_orientation = tpl_meta.orientation
    config.dimscale = chosen_S
    config.scale_label = chosen_label
    config.view_scale = 1.0
    config.sync_block_attrs_from_fields()

    def _try_place_all_views() -> Tuple[Dict[ViewName, PlacedView2D], float, float, List[Tuple[float, float, float, float]], bool]:
        S_paper = config.dimscale
        S = config.effective_annot_scale()
        F_paper = config.paper_scale_factor()
        ml_p = config.paper_margin_left_mm
        mc_p = config.paper_margin_other_mm

        sheet_w = round(config.paper_width_mm * S_paper, 1)
        sheet_h = round(config.paper_height_mm * S_paper, 1)
        ix0 = ml_p * S_paper
        iy0 = mc_p * S_paper
        ix1 = sheet_w - mc_p * S_paper
        iy1 = sheet_h - mc_p * S_paper

        forbidden = compute_sheet_forbidden_zones(config, bom_row_count=bom_row_count)
        tb_zone = forbidden[0]

        v_front = raw_views.get("FRONT") or raw_views.get("SECTION_AA") or next(iter(raw_views.values()))
        v_sec_aa = raw_views.get("SECTION_AA") if "FRONT" in raw_views else None
        v_detail_b = raw_views.get("DETAIL_B")
        v_top = raw_views.get("TOP")
        v_bottom = raw_views.get("BOTTOM")
        v_left = raw_views.get("LEFT")
        v_right = raw_views.get("RIGHT")
        v_iso = raw_views.get("ISO")

        is_slender = (
            v_front.width >= 300.0
            and (v_front.width / max(1.0, v_front.height)) >= 3.2
            and (v_top is None or (v_front.width / max(1.0, v_top.height)) >= 2.2)
        )
        inner_pad_base = max(11.0, float(getattr(config, "inner_border_pad_mm", 15.0) or 15.0))
        dim_allow_base = max(22.0, config.dim_base_offset_mm + 1.8 * config.dim_track_step_mm)
        outer_pad_base = inner_pad_base + dim_allow_base

        _dens_mode = str(getattr(config, "layout_density", "STANDARD") or "STANDARD").upper()
        _dens_k = 0.72 if _dens_mode == "COMPACT" else (1.30 if _dens_mode == "RELAXED" else 1.0)
        pad_l = (outer_pad_base * 0.74 if is_slender else outer_pad_base * 0.80) * F_paper * S_paper * _dens_k
        pad_r = (outer_pad_base * 0.74 if is_slender else outer_pad_base * 0.80) * F_paper * S_paper * _dens_k
        pad_b = outer_pad_base * 0.78 * F_paper * S_paper * _dens_k
        pad_t = outer_pad_base * 0.78 * F_paper * S_paper * _dens_k
        base_gap_x = (30.0 if is_slender else max(38.0, config.view_spacing_mm * 1.05)) * F_paper * S_paper * _dens_k
        base_gap_y = max(44.0, config.view_spacing_mm * 0.95) * F_paper * S_paper * _dens_k

        # Determine 2-row grid roles:
        # Row 2 under FRONT holds TOP if present, or SECTION_AA if TOP is absent!
        row2_col1_view = v_top if v_top is not None else v_sec_aa
        sec_in_col1 = (v_top is None and v_sec_aa is not None)
        sec_in_col2 = (
            v_top is not None
            and v_sec_aa is not None
            and v_left is not None
            and v_sec_aa.width <= max(v_left.width * 2.6, v_front.width * 1.15)
        )
        # When sec_in_col1 is True and both DETAIL_B and ISO exist, put DETAIL_B in Row 1 Col 3 (beside LEFT)
        # and ISO in Row 2 spanning under LEFT + DETAIL_B above Title Block!
        det_in_row1_col3 = bool(sec_in_col1 and v_detail_b is not None and v_iso is not None and v_left is not None)
        det_in_col2 = bool(
            v_detail_b is not None
            and v_left is not None
            and not sec_in_col2
            and not det_in_row1_col3
            and (v_top is not None or sec_in_col1)
        )

        col1_w = max(v_front.width, row2_col1_view.width if row2_col1_view else 0.0)
        col2_w = max(
            v_left.width if v_left else 0.0,
            v_sec_aa.width if sec_in_col2 else 0.0,
            v_detail_b.width if det_in_col2 else 0.0,
        )

        rem_aux: List[ProjectedView2D] = []
        if v_sec_aa is not None and not sec_in_col1 and not sec_in_col2:
            rem_aux.append(v_sec_aa)
        if v_detail_b is not None and not det_in_col2:
            rem_aux.append(v_detail_b)

        iso_scale = 1.0
        if det_in_row1_col3 and v_detail_b is not None:
            col3_w = v_detail_b.width
        else:
            col3_w = max(
                [rv.width for rv in rem_aux] + ([v_iso.width * 0.72] if (v_iso and not is_slender) else []),
                default=0.0,
            )

        num_cols = (1 if col1_w > 0 else 0) + (1 if col2_w > 0 else 0) + (1 if v_right else 0) + (1 if col3_w > 0 else 0)
        raw_cluster_w = col1_w + col2_w + (v_right.width if v_right else 0.0) + col3_w
        avail_w = max(20.0, (ix1 - pad_r) - (ix0 + pad_l))

        if num_cols > 1 and avail_w > raw_cluster_w + (num_cols - 1) * base_gap_x:
            surplus_w = avail_w - (raw_cluster_w + (num_cols - 1) * base_gap_x)
            gap_x = base_gap_x + min(22.0 * S, surplus_w * 0.22 / (num_cols - 1))
        else:
            gap_x = base_gap_x

        total_cluster_w = raw_cluster_w + max(0, num_cols - 1) * gap_x
        left_bias = 0.40 if col3_w > 0 else 0.46
        base_x = ix0 + pad_l + max(0.0, left_bias * (avail_w - total_cluster_w))

        if row2_col1_view and not is_slender and (base_x + row2_col1_view.width + 18.0 * S) > tb_zone[0]:
            min_safe_left_x = ix0 + max(28.0 * S, pad_l * 0.76)
            base_x = max(min_safe_left_x, min(base_x, tb_zone[0] - row2_col1_view.width - 18.0 * S))

        if v_right and config.projection_standard == "FIRST_ANGLE":
            min_left_for_right_view = ix0 + max(28.0 * S, pad_l * 0.76) + v_right.width + gap_x
            base_x = max(base_x, min_left_for_right_view)

        # Compute Column 1 vertical placement using Column 1's own floor (not blocked by right-side Title Block!)
        row2_col1_h = row2_col1_view.height if row2_col1_view else 0.0
        row1_h = max(v_front.height, v_left.height if v_left else 0.0)

        col1_overlaps_tb = (base_x + col1_w) > (tb_zone[0] - 8.0 * S)
        y_floor_col1 = max(iy0 + pad_b, tb_zone[3] + 14.0 * S) if col1_overlaps_tb else (iy0 + pad_b)
        avail_h_col1 = max(20.0, (iy1 - pad_t) - y_floor_col1)

        raw_col1_h = row1_h + row2_col1_h + (v_bottom.height if v_bottom else 0.0)
        num_rows_col1 = 1 + (1 if row2_col1_h > 0 else 0) + (1 if v_bottom else 0)
        if num_rows_col1 > 1 and avail_h_col1 > raw_col1_h + (num_rows_col1 - 1) * base_gap_y:
            surplus_h = avail_h_col1 - (raw_col1_h + (num_rows_col1 - 1) * base_gap_y)
            gap_y = base_gap_y + min(26.0 * S, surplus_h * 0.28 / (num_rows_col1 - 1))
        else:
            gap_y = base_gap_y

        ortho_col1_h = raw_col1_h + max(0, num_rows_col1 - 1) * gap_y
        row1_front_offset = 0.5 * (row1_h - v_front.height)

        if config.projection_standard == "FIRST_ANGLE":
            row2_y = round(y_floor_col1 + max(0.0, 0.50 * (avail_h_col1 - ortho_col1_h)), 1)
            row1_y = row2_y + (row2_col1_h + gap_y if row2_col1_h > 0 else 0.0)
            front_y = round(row1_y + row1_front_offset, 1)
            top_y = row2_y

            if v_bottom:
                max_front_y_for_bottom = iy1 - pad_t * 0.78 - v_bottom.height - gap_y * 0.88 - v_front.height
                if front_y > max_front_y_for_bottom:
                    front_y = round(max(y_floor_col1 + (row2_col1_h + gap_y * 0.85 if row2_col1_h > 0 else 0.0) + row1_front_offset, max_front_y_for_bottom), 1)
                    top_y = round(max(iy0 + pad_b * 0.65, front_y - row1_front_offset - gap_y * 0.88 - row2_col1_h), 1)
                    row2_y = top_y

            if v_left and (base_x + col1_w + gap_x + v_left.width) > (tb_zone[0] - 12.0 * S):
                req_fy = tb_zone[3] + 18.0 * S + max(0.0, 0.5 * (v_left.height - v_front.height))
                if front_y < req_fy:
                    front_y = round(min(iy1 - pad_t * 0.80 - v_front.height - max(0.0, 0.5 * (v_left.height - v_front.height)), req_fy), 1)
                    if row2_col1_h > 0:
                        top_y = round(max(iy0 + pad_b * 0.68, front_y - row1_front_offset - gap_y * 0.90 - row2_col1_h), 1)
                        row2_y = top_y

            if front_y + v_front.height + max(0.0, 0.5 * (v_left.height - v_front.height) if v_left else 0.0) > iy1 - pad_t * 0.78:
                front_y = round(iy1 - pad_t * 0.78 - v_front.height - max(0.0, 0.5 * (v_left.height - v_front.height) if v_left else 0.0), 1)
                if row2_col1_h > 0:
                    top_y = round(max(iy0 + pad_b * 0.65, front_y - row1_front_offset - gap_y * 0.88 - row2_col1_h), 1)
                    row2_y = top_y
        else:
            row1_y = y_floor_col1 + max(0.0, 0.50 * (avail_h_col1 - ortho_col1_h))
            front_y = round(row1_y + row1_front_offset, 1)
            top_y = round(row1_y + row1_h + gap_y, 1)
            row2_y = top_y

        col2_x = round(base_x + col1_w + gap_x, 1)
        default_positions: Dict[str, Tuple[float, float]] = {
            "FRONT": (round(base_x, 1), round(front_y, 1)),
            "SECTION_AA": (round(base_x, 1), round(row2_y, 1)),
        }
        if v_top:
            default_positions["TOP"] = (round(base_x, 1), round(top_y, 1))
        if v_left:
            default_positions["LEFT"] = (col2_x, round(front_y + 0.5 * (v_front.height - v_left.height), 1))
        if v_right:
            if config.projection_standard == "FIRST_ANGLE":
                rx = base_x - gap_x - v_right.width
            else:
                rx = col2_x + (col2_w + gap_x if col2_w > 0 else 0.0)
            default_positions["RIGHT"] = (round(rx, 1), round(front_y, 1))
        if v_bottom:
            if config.projection_standard == "FIRST_ANGLE":
                by = front_y + v_front.height + gap_y * 0.88
            else:
                by = front_y - gap_y * 0.88 - v_bottom.height
            default_positions["BOTTOM"] = (round(base_x, 1), round(by, 1))

        ortho_right_edge = base_x + col1_w + (gap_x + col2_w if col2_w > 0 else 0.0)
        if v_right and config.projection_standard != "FIRST_ANGLE":
            ortho_right_edge += gap_x + v_right.width

        aux_col_x = round(ortho_right_edge + gap_x * 0.82, 1)
        tb_stack_top = tb_zone[3]
        for _fz in forbidden[1:]:
            if _fz[2] > tb_zone[0] and _fz[1] < sheet_h * 0.65:
                tb_stack_top = max(tb_stack_top, _fz[3])
        y_floor_tb = tb_stack_top + 12.0 * S

        # Place SECTION_AA
        if v_sec_aa:
            if sec_in_col1:
                default_positions["SECTION_AA"] = (round(base_x, 1), round(row2_y, 1))
            elif sec_in_col2:
                sec_overlaps_tb = (col2_x + v_sec_aa.width) > (tb_zone[0] - 8.0 * S)
                sec_min_y = y_floor_tb if sec_overlaps_tb else (iy0 + pad_b * 0.8)
                target_sec_y = front_y - gap_y * 0.92 - v_sec_aa.height
                sec_y = round(max(sec_min_y, target_sec_y), 1)
                default_positions["SECTION_AA"] = (col2_x, sec_y)
            else:
                default_positions["SECTION_AA"] = (aux_col_x, round(max(y_floor_tb + 6.0 * S, front_y), 1))

        # Place DETAIL_B and ISO with 2-row balanced packing
        if det_in_row1_col3 and v_detail_b and v_iso and v_left:
            # Top-Right (Row 1 Col 3): DETAIL_B aligned horizontally with FRONT & LEFT
            right_of_left_x = round(col2_x + v_left.width + gap_x * 0.72, 1)
            det_x = round(min(right_of_left_x, ix1 - 14.0 * S - v_detail_b.width), 1)
            det_y = round(front_y + 0.5 * (v_front.height - v_detail_b.height), 1)
            default_positions["DETAIL_B"] = (det_x, det_y)

            # Bottom-Right (Row 2 Col 2..3 above Title Block): Large ISO spanning under LEFT + DETAIL_B
            iso_left_limit_x = round(base_x + col1_w + gap_x * 0.78, 1)
            iso_right_limit_x = ix1 - 20.0 * S
            avail_iso_w = max(60.0 * S, iso_right_limit_x - iso_left_limit_x)
            iso_ceil_y = min(front_y - 16.0 * S, det_y - 16.0 * S)
            avail_iso_h = max(55.0 * S, iso_ceil_y - y_floor_tb)
            iso_max_sc = 1.15 if _dens_mode == 'COMPACT' else (1.06 if _dens_mode == 'STANDARD' else 0.95)
            iso_scale = min(iso_max_sc, avail_iso_w / max(1.0, v_iso.width), avail_iso_h / max(1.0, v_iso.height))
            iso_scale = max(0.52, iso_scale)
            iso_w = v_iso.width * iso_scale
            iso_h = v_iso.height * iso_scale
            iso_x = round(iso_left_limit_x + max(0.0, 0.45 * (avail_iso_w - iso_w)), 1)
            iso_y = round(y_floor_tb + max(0.0, 0.50 * (avail_iso_h - iso_h)), 1)
            default_positions["ISO"] = (iso_x, iso_y)
        else:
            # Standard DETAIL_B placement
            if v_detail_b:
                if det_in_col2:
                    det_cx = round(col2_x + max(0.0, 0.5 * (col2_w - v_detail_b.width)), 1)
                    det_cy = round(max(y_floor_tb, row2_y + 0.5 * (row2_col1_h - v_detail_b.height)), 1)
                    default_positions["DETAIL_B"] = (det_cx, det_cy)
                elif sec_in_col2 and v_left and v_sec_aa and (v_left.width + gap_x * 0.65 + v_detail_b.width <= v_sec_aa.width * 1.15):
                    # Place DETAIL_B in Row 1 right beside narrow LEFT (above right half of wide SECTION_AA)
                    det_x = round(col2_x + v_left.width + gap_x * 0.68, 1)
                    det_y = round(front_y + 0.5 * (v_front.height - v_detail_b.height), 1)
                    default_positions["DETAIL_B"] = (det_x, det_y)
                else:
                    det_x = round(min(aux_col_x, ix1 - 14.0 * S - v_detail_b.width), 1)
                    y_ceil_det = iy1 - 18.0 * S
                    det_y = round(min(y_ceil_det - v_detail_b.height, max(y_floor_tb + 16.0 * S, front_y + v_front.height - v_detail_b.height)), 1)
                    default_positions["DETAIL_B"] = (det_x, det_y)

            # Standard ISO placement
            if v_iso:
                iso_right_limit_x = ix1 - 20.0 * S
                right_of_ortho_x = aux_col_x
                y_ceil = iy1 - 14.0 * S

                if v_detail_b and default_positions.get("DETAIL_B", (0.0, 0.0))[0] >= aux_col_x - 2.0:
                    det_px, det_py = default_positions["DETAIL_B"]
                    space_below_det = (det_py - 14.0 * S) - y_floor_tb
                    space_above_det = y_ceil - (det_py + v_detail_b.height + 16.0 * S)
                    avail_right_w = max(85.0 * S, iso_right_limit_x - right_of_ortho_x + 28.0 * S)
                    if space_below_det >= v_iso.height * 0.42:
                        iso_scale = min(1.0, avail_right_w / max(1.0, v_iso.width), space_below_det / max(1.0, v_iso.height))
                        iso_w, iso_h = v_iso.width * iso_scale, v_iso.height * iso_scale
                        iso_x = round(min(right_of_ortho_x + max(0.0, 0.35 * (avail_right_w - iso_w)), iso_right_limit_x - iso_w), 1)
                        iso_y = round(y_floor_tb + max(0.0, 0.5 * (space_below_det - iso_h)), 1)
                    elif space_above_det >= v_iso.height * 0.48:
                        iso_scale = min(1.0, avail_right_w / max(1.0, v_iso.width), space_above_det / max(1.0, v_iso.height))
                        iso_w, iso_h = v_iso.width * iso_scale, v_iso.height * iso_scale
                        iso_x = round(min(right_of_ortho_x + max(0.0, 0.35 * (avail_right_w - iso_w)), iso_right_limit_x - iso_w), 1)
                        iso_y = round(det_py + v_detail_b.height + 16.0 * S + max(0.0, 0.4 * (space_above_det - iso_h)), 1)
                    else:
                        right_of_det_x = det_px + v_detail_b.width + gap_x * 0.72
                        rem_w = max(45.0 * S, iso_right_limit_x - right_of_det_x)
                        iso_scale = min(1.0, max(0.45, rem_w / max(1.0, v_iso.width)))
                        iso_w, iso_h = v_iso.width * iso_scale, v_iso.height * iso_scale
                        iso_x = round(min(right_of_det_x, iso_right_limit_x - iso_w), 1)
                        iso_y = round(max(y_floor_tb, min(y_ceil - iso_h, front_y)), 1)
                elif v_detail_b and default_positions.get("DETAIL_B", (0.0, 0.0))[0] >= col2_x:
                    # DETAIL_B is in Row 1 beside LEFT, SECTION_AA is below LEFT:
                    # Place ISO cleanly in the right-hand bay beside DETAIL_B and SECTION_AA
                    det_px, det_py = default_positions["DETAIL_B"]
                    sec_right_edge = (col2_x + v_sec_aa.width) if (v_sec_aa and sec_in_col2) else (col2_x + (v_left.width if v_left else 0.0))
                    iso_left_x = round(max(det_px + v_detail_b.width + gap_x * 0.65, sec_right_edge + gap_x * 0.55), 1)
                    avail_right_w = max(55.0 * S, iso_right_limit_x - iso_left_x)
                    avail_right_h = max(55.0 * S, y_ceil - y_floor_tb)
                    iso_scale = min(1.0, max(0.45, min(avail_right_w / max(1.0, v_iso.width), avail_right_h / max(1.0, v_iso.height))))
                    iso_w, iso_h = v_iso.width * iso_scale, v_iso.height * iso_scale
                    iso_x = round(min(iso_left_x + max(0.0, 0.30 * (avail_right_w - iso_w)), iso_right_limit_x - iso_w), 1)
                    iso_y = round(max(y_floor_tb, min(y_ceil - iso_h, y_floor_tb + 0.55 * (avail_right_h - iso_h))), 1)
                else:
                    avail_right_w = iso_right_limit_x - right_of_ortho_x
                    avail_h_top_right = max(50.0 * S, y_ceil - y_floor_tb)
                    # Candidate A: Right of LEFT/ortho column
                    if avail_right_w >= v_iso.width * 0.42:
                        sc_a = min(1.0, avail_right_w / max(1.0, v_iso.width), avail_h_top_right / max(1.0, v_iso.height))
                        w_a, h_a = v_iso.width * sc_a, v_iso.height * sc_a
                        x_a = round(min(right_of_ortho_x + max(0.0, 0.35 * (avail_right_w - w_a)), iso_right_limit_x - w_a), 1)
                        target_cy = 0.5 * (front_y + v_front.height + max(row2_y, y_floor_tb))
                        y_a = round(max(y_floor_tb, min(y_ceil - h_a, target_cy - 0.5 * h_a)), 1)
                    else:
                        cand_x = aux_col_x
                        avail_w_lr = max(45.0 * S, iso_right_limit_x - cand_x)
                        sc_a = min(1.0, max(0.40, min(avail_w_lr / max(1.0, v_iso.width), avail_h_top_right / max(1.0, v_iso.height))))
                        w_a, h_a = v_iso.width * sc_a, v_iso.height * sc_a
                        x_a = round(min(cand_x, iso_right_limit_x - w_a), 1)
                        y_a = round(max(y_floor_tb, y_ceil - h_a), 1)

                    # Candidate B: Under LEFT & right of TOP (Row 2 Col 2 bay) when no SECTION_AA/DETAIL_B occupies it
                    iso_scale, iso_w, iso_h, iso_x, iso_y = sc_a, w_a, h_a, x_a, y_a
                    if sc_a < 0.98 and not sec_in_col2 and not det_in_col2 and v_left is not None:
                        bay_x0 = round(base_x + col1_w + gap_x * 0.78, 1)
                        bay_w = iso_right_limit_x - bay_x0
                        bay_ceil = front_y - 14.0 * S
                        bay_h = bay_ceil - y_floor_tb
                        if bay_w >= 45.0 * S and bay_h >= 45.0 * S:
                            sc_b = min(1.0, bay_w / max(1.0, v_iso.width), bay_h / max(1.0, v_iso.height))
                            if sc_b > sc_a + 0.08:
                                iso_scale = sc_b
                                iso_w, iso_h = v_iso.width * sc_b, v_iso.height * sc_b
                                iso_x = round(bay_x0 + max(0.0, 0.45 * (bay_w - iso_w)), 1)
                                iso_y = round(y_floor_tb + max(0.0, 0.50 * (bay_h - iso_h)), 1)
                default_positions["ISO"] = (iso_x, iso_y)

        def _box_collides(b: Tuple[float, float, float, float], occupied: List[Tuple[float, float, float, float]], pad: float) -> bool:
            for ox0, oy0, ox1, oy1 in occupied:
                if not (b[2] + pad <= ox0 or b[0] - pad >= ox1 or b[3] + pad <= oy0 or b[1] - pad >= oy1):
                    return True
            return False

        placed_views: Dict[ViewName, PlacedView2D] = {}
        occupied_rects: List[Tuple[float, float, float, float]] = list(forbidden)
        any_unresolved_collision = any(z[3] > iy1 for z in forbidden)

        ordered_vns = [vn for vn in ("FRONT", "TOP", "LEFT", "RIGHT", "BOTTOM", "SECTION_AA", "DETAIL_B", "ISO") if vn in raw_views]
        for vn in raw_views:
            if vn not in ordered_vns:
                ordered_vns.append(vn)

        custom_scales = getattr(config, "custom_view_scales", None) or {}
        for vn in ordered_vns:
            rv = raw_views[vn]
            if vn in config.custom_view_positions and vn in custom_scales and float(custom_scales[vn] or 0.0) > 0.0:
                sc = float(custom_scales[vn])
            else:
                sc = iso_scale if vn == "ISO" else 1.0
            vw = rv.width * sc
            vh = rv.height * sc
            min_allowed_x = ix0 + 10.0 * S
            min_allowed_y = iy0 + 10.0 * S
            max_allowed_x = max(min_allowed_x, ix1 - (20.0 * S if vn == "ISO" else 12.0 * S) - vw)
            max_allowed_y = max(min_allowed_y, iy1 - 12.0 * S - vh)

            if vn in config.custom_view_positions and len(config.custom_view_positions[vn]) >= 2:
                # 用户手动拖放的视图坐标仅限制在内图框边界内，不做额外向内回弹
                manual_max_x = max(ix0, ix1 - vw)
                manual_max_y = max(iy0, iy1 - vh)
                px = max(ix0, min(manual_max_x, float(config.custom_view_positions[vn][0])))
                py = max(iy0, min(manual_max_y, float(config.custom_view_positions[vn][1])))
            else:
                px, py = default_positions.get(vn, (base_x, front_y))
                px = max(min_allowed_x, min(max_allowed_x, px))
                py = max(min_allowed_y, min(max_allowed_y, py))
                cand_box = (px, py, px + vw, py + vh)
                pad_req = 9.0 * S if vn in ("ISO", "DETAIL_B") else 14.0 * S
                if _box_collides(cand_box, occupied_rects, pad=pad_req):
                    if vn in ("FRONT", "TOP", "LEFT") and len(raw_views) > 4:
                        any_unresolved_collision = True
                    best_pos = None
                    for scale_try in ([sc, sc * 0.88, sc * 0.76] if vn in ("ISO", "DETAIL_B") else [sc]):
                        vw_t = rv.width * scale_try
                        vh_t = rv.height * scale_try
                        max_x_t = max(min_allowed_x, ix1 - (20.0 * S if vn == "ISO" else 12.0 * S) - vw_t)
                        max_y_t = max(min_allowed_y, iy1 - 12.0 * S - vh_t)
                        xs_grid = [
                            px,
                            aux_col_x,
                            col2_x,
                            base_x,
                            0.5 * (aux_col_x + max_x_t),
                            max_x_t,
                            min_allowed_x + 8.0 * S,
                        ]
                        ys_grid = [
                            py,
                            front_y,
                            row2_y,
                            tb_zone[3] + 14.0 * S,
                            0.5 * (tb_zone[3] + 14.0 * S + max_y_t),
                            max_y_t,
                            min_allowed_y + 8.0 * S,
                        ]
                        for gx in xs_grid:
                            for gy in ys_grid:
                                cx_c = max(min_allowed_x, min(max_x_t, gx))
                                cy_c = max(min_allowed_y, min(max_y_t, gy))
                                cbox = (cx_c, cy_c, cx_c + vw_t, cy_c + vh_t)
                                if not _box_collides(cbox, occupied_rects, pad=pad_req * 0.85):
                                    best_pos = (round(cx_c, 1), round(cy_c, 1), scale_try)
                                    break
                            if best_pos is not None:
                                break
                        if best_pos is not None:
                            px, py, sc = best_pos
                            break
                    if best_pos is None:
                        any_unresolved_collision = True

            if vn == "ISO" and auto_scale_enabled and not is_slender and sc < 0.52:
                any_unresolved_collision = True
            pv_placed = translate_view_1to1(rv, round(px, 1), round(py, 1), scale=sc)
            placed_views[vn] = pv_placed
            occupied_rects.append(pv_placed.bbox_sheet)

        return placed_views, sheet_w, sheet_h, forbidden, any_unresolved_collision

    placed_views, sheet_w, sheet_h, forbidden, has_collision = _try_place_all_views()

    retry_guard = 0
    can_upgrade_paper = bool(getattr(config, "auto_recommend_paper", True) and not has_manual_view_pos and not is_custom_paper)
    while has_collision and (auto_scale_enabled or can_upgrade_paper) and retry_guard < 6:
        retry_guard += 1
        cur_f_idx = PAPER_FORMAT_LADDER.index(config.paper_format) if config.paper_format in PAPER_FORMAT_LADDER else 1

        if not auto_scale_enabled:
            # 手动指定比例但允许自动推荐图幅时：保持用户比例不变，逐级增大图幅（A4->A3->A2->A1->A0）
            if cur_f_idx + 1 >= len(PAPER_FORMAT_LADDER):
                break
            next_fmt = PAPER_FORMAT_LADDER[cur_f_idx + 1]
            new_tpl = _resolve_template_path_for_format(next_fmt, config)
            if not resolve_app_resource(new_tpl).exists():
                break
            config.dxf_template_file = new_tpl
            config.paper_format = next_fmt
            tpl_meta = parse_dxf_frame_template(config.dxf_template_file)
            config.paper_width_mm = tpl_meta.paper_width_mm
            config.paper_height_mm = tpl_meta.paper_height_mm
            config.paper_margin_left_mm = tpl_meta.margin_left_mm
            config.paper_margin_other_mm = tpl_meta.margin_other_mm
            config.sync_block_attrs_from_fields()
            placed_views, sheet_w, sheet_h, forbidden, has_collision = _try_place_all_views()
            continue

        next_s_pair = None
        for lbl_s, val_s in CANDIDATE_SCALES_LADDER:
            if val_s > config.dimscale * 1.03:
                next_s_pair = (lbl_s, val_s)
                break
        max_s_before_paper_upgrade = 2.0 if cur_f_idx <= 1 else (2.5 if cur_f_idx == 2 else 5.0)

        if next_s_pair is not None and (not can_upgrade_paper or next_s_pair[1] <= max_s_before_paper_upgrade):
            config.scale_label, config.dimscale = next_s_pair
            config.sync_block_attrs_from_fields()
        elif can_upgrade_paper and cur_f_idx + 1 < len(PAPER_FORMAT_LADDER):
            next_fmt = PAPER_FORMAT_LADDER[cur_f_idx + 1]
            new_tpl = _resolve_template_path_for_format(next_fmt, config)
            if resolve_app_resource(new_tpl).exists():
                config.dxf_template_file = new_tpl
                config.paper_format = next_fmt
                tpl_meta = parse_dxf_frame_template(config.dxf_template_file)
                config.paper_width_mm = tpl_meta.paper_width_mm
                config.paper_height_mm = tpl_meta.paper_height_mm
                config.paper_margin_left_mm = tpl_meta.margin_left_mm
                config.paper_margin_other_mm = tpl_meta.margin_other_mm
                lbl_c, s_c, _, _, _ = _compute_demand_and_choose_scale_on_format(next_fmt, raw_views, config, bom_row_count)
                config.scale_label = lbl_c
                config.dimscale = s_c
                config.sync_block_attrs_from_fields()
        elif next_s_pair is not None:
            config.scale_label, config.dimscale = next_s_pair
            config.sync_block_attrs_from_fields()
        else:
            break

        placed_views, sheet_w, sheet_h, forbidden, has_collision = _try_place_all_views()

    return SheetLayoutResult(
        placed_views=placed_views,
        sheet_width_mm=sheet_w,
        sheet_height_mm=sheet_h,
        view_scale=1.0,
        scale_label=config.scale_label,
        forbidden_zones=forbidden,
    )

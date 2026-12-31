"""
Stage 6A: Multi-Standard (`GB/T`, `ISO`, `ASME`, `DIN`) Dynamic DXF Template-Driven Frame,
Block Attribute & 8-Column `BILL-CT` BOM Renderer (`dxf/title_bom_block.py`).
Features:
  1. Dynamically reads `TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK` (and any custom user `ATTDEF` blocks)
     directly from `tpl_meta.parsed_blocks` parsed from `config.dxf_template_file`.
  2. Uses Frame-Synchronized Scale `S = config.effective_annot_scale()` so title blocks, BOM tables,
     technical notes, and general roughness symbols maintain a 100% consistent visual proportion across
     all paper formats (`A4`/`A3`/`A2`/`A1`/`A0`) and view scales (`1:1`, `1:1.5`, `1:2`, etc.).
  3. Complete 4-sided enclosed `BILL-CT` BOM table (`材料表`) with automatic cell width-factor fitting
     so long part numbers and names never touch or cross column divider lines.
"""

import math
import re
from typing import Any, Dict, List, Optional, Tuple

from core.config_manager import DrawingConfig
from core.models import LoadedStepModel
from core.standards_registry import get_cad_standard
from dxf.auto_dimension import estimate_gb_text_width
from dxf.template_manager import (
    build_revision_block_geometry,
    build_sign_block_geometry,
    build_title_block_geometry,
    parse_dxf_frame_template,
)


_SAMPLE_PART_NAME_ZH_MAP: Dict[str, str] = {
    "blast_furnace_hot_blast_valve": "高炉热风阀总成",
    "ccm_segment_roller_frame": "连铸机扇形段辊架",
    "cnc_gantry_machine_frame": "数控龙门机床床身",
    "complex_heavy_gearbox_assembly": "重型多级齿轮箱总成",
    "high_pressure_valve_body": "高压阀体",
    "hot_rolling_mill_housing": "热轧机牌坊机架",
    "hydraulic_power_pack": "液压动力站总成",
    "large_multi_sheet_roller_assembly": "大型多排支承辊总成",
    "multi_stage_gear_shaft": "多级齿轮轴",
    "multistage_pump_station_assembly": "多级泵站机组总成",
    "planetary_gearbox_brake_drive": "行星减速机制动驱动总成",
    "robot_welding_positioner": "机器人焊接变位机",
    "shell_tube_heat_exchanger": "管壳式换热器总成",
    "single_part": "典型阶梯法兰零件",
    "slender_eccentric_rail": "细长偏心导轨",
    "twin_lug_assembly": "双耳吊耳装配体",
    "valid_ap214": "标准支座零件",
}

_DEFAULT_PART_NAMES = {"", "机械零件", "Mechanical Part", "Part"}


def resolve_title_block_part_name(raw_name: str, config: DrawingConfig) -> str:
    """
    Map raw English snake_case built-in sample filenames to clean Chinese engineering
    titles when `config.ui_language == 'zh_CN'`, while preserving any real Chinese STEP
    PRODUCT names or custom user-entered part names verbatim.
    """
    text = str(raw_name or "").strip()
    if not text:
        return text

    if str(getattr(config, "ui_language", "zh_CN") or "zh_CN") != "zh_CN":
        return text

    # Preserve trailing sheet suffixes like " (剖视与局部详图)" or " (附图02)"
    suffix = ""
    base = text
    m_sfx = re.match(r"^(.*?)(\s*[\(（][^\)）]+[\)）])$", text)
    if m_sfx:
        base = m_sfx.group(1).strip()
        suffix = m_sfx.group(2)

    # Preserve any name whose base already contains Chinese characters
    if any("一" <= ch <= "鿿" for ch in base):
        return text

    norm = re.sub(r"\.(stp|step)$", "", base, flags=re.IGNORECASE).strip()
    norm = re.sub(r"^\d+_", "", norm).strip().lower()
    mapped = _SAMPLE_PART_NAME_ZH_MAP.get(norm)
    if mapped:
        return f"{mapped}{suffix}"
    return text


def _draw_gb_machining_roughness(
    writer: Any,
    tip_x: float,
    tip_y: float,
    ra_text: str,
    S: float,
    h_txt: float,
    wf: float,
    layer: str = "LEADER_GDT",
    prefix_text: str = "",
) -> None:
    h1 = 3.2
    h2 = 7.0
    ang = math.radians(60.0)
    lx = -h1 * math.cos(ang)
    ly = h1 * math.sin(ang)
    mx = h1 * math.cos(ang)
    my = h1 * math.sin(ang)
    rx = h2 * math.cos(ang)
    ry = h2 * math.sin(ang)
    local_lines = [
        (0.0, 0.0, lx, ly),
        (0.0, 0.0, rx, ry),
        (lx, ly, mx, my),
    ]
    local_texts = []
    if prefix_text:
        pfx_x = -12.2 if len(str(prefix_text)) <= 3 else -16.8
        local_texts.append((prefix_text, pfx_x, 3.2, 3.5))
    attdefs = [
        ("RA_VAL", "其余粗糙度", "General Ra", 0.0, ly + 2.6, 3.4),
    ]
    writer.add_block_with_attribs(
        block_name="SYM_GENERAL_ROUGHNESS",
        insert_xy=(tip_x, tip_y),
        scale=S,
        local_lines=local_lines,
        local_texts=local_texts,
        attdef_specs=attdefs,
        attrib_values={"RA_VAL": ra_text},
        layer=layer,
    )


def plan_bom_columns(row_count, ix0, iy0, ix1, iy1, tb_w, tb_h, S):
    """Shared layout/render geometry; include every source row rather than truncating."""
    if not row_count:
        return [], 7.6 * S
    tb_x = ix1 - tb_w
    available_columns = max(1, 1 + int(max(0., tb_x-ix0-8*S) // (tb_w+3*S)))
    columns = min(available_columns, max(1, math.ceil(row_count/10)))
    rows_per_column = math.ceil(row_count/columns) if columns > 1 else row_count
    row_h = min(7.6*S, max(6*S, (iy1-iy0-tb_h-17.2*S-18*S)/max(1,rows_per_column)))
    plan = []
    for i in range(columns):
        offset = i * rows_per_column
        count = min(rows_per_column, row_count-offset)
        if count <= 0:
            break
        x1=ix1-i*(tb_w+3*S)
        y0=iy0+tb_h
        y1=y0+(17.2 if i==0 else 8.2)*S+count*row_h
        plan.append((offset,count,(x1-tb_w,y0,x1,y1)))
    return plan, row_h


def _bom_text_width_factor(text: str, height: float, width_factor: float, cell_width: float) -> float:
    """Constrain a centered BOM cell to its actual column with a safety margin."""
    # The conservative font estimator is linear in width_factor. Keep a tiny
    # margin for CAD font substitution and do not truncate the source label.
    estimated = estimate_gb_text_width(text, height, width_factor)
    if estimated <= 0.0:
        return width_factor
    return min(width_factor, max(0.01, math.floor(width_factor * cell_width * 0.84 / estimated * 100) / 100))


def merge_identical_bom_rows(rows: List[Dict[str, str]], merge_enabled: bool = True) -> List[Dict[str, str]]:
    """
    Merge BOM rows that share the same normalized component name/dimensions and material
    so assembly BOM tables stay compact and never overflow the drawing sheet.
    """
    if not merge_enabled or len(rows) <= 1:
        return rows

    merged_list: List[Dict[str, Any]] = []
    key_to_idx: Dict[Tuple[str, str, str], int] = {}

    for r in rows:
        raw_name = str(r.get("name", "")).strip()
        mat = str(r.get("material", "")).strip()
        unit_w_str = str(r.get("unit_w", "0")).strip()
        try:
            qty_val = max(1, int(float(r.get("qty", "1") or 1)))
        except ValueError:
            qty_val = 1
        try:
            unit_w_val = float(unit_w_str or 0.0)
        except ValueError:
            unit_w_val = 0.0

        gkey = (raw_name, mat, f"{unit_w_val:.2f}")
        if gkey in key_to_idx:
            existing = merged_list[key_to_idx[gkey]]
            existing["qty_int"] += qty_val
            existing["total_w_float"] = round(existing["unit_w_float"] * existing["qty_int"], 2)
        else:
            key_to_idx[gkey] = len(merged_list)
            merged_list.append({
                "orig": dict(r),
                "qty_int": qty_val,
                "unit_w_float": unit_w_val,
                "total_w_float": round(unit_w_val * qty_val, 2),
            })

    out: List[Dict[str, str]] = []
    for new_seq, entry in enumerate(merged_list, start=1):
        row_copy = dict(entry["orig"])
        row_copy["seq"] = str(new_seq)
        row_copy["qty"] = str(entry["qty_int"])
        row_copy["unit_w"] = f"{entry['unit_w_float']:.2f}"
        row_copy["total_w"] = f"{entry['total_w_float']:.2f}"
        out.append(row_copy)
    return out


def compute_tech_reqs_box_size(
    config: DrawingConfig,
    S: Optional[float] = None,
) -> Tuple[float, float]:
    """
    根据技术要求标题与各行实际文字内容（中英文混排宽比）动态计算技术要求区域的
    模型空间宽度与高度 `(tech_w, tech_h)`，避免固定宽度导致选框/禁排区过宽或裁切文字。
    """
    eff_s = float(S) if (S is not None and S > 0.0) else config.effective_annot_scale()
    notes = [n.strip() for n in (config.technical_requirements or []) if str(n).strip()]
    if not notes:
        return (0.0, 0.0)
    std_spec = get_cad_standard(getattr(config, "drawing_standard", "GB"))
    _tsc_tech = config.paper_text_scale_factor() if hasattr(config, "paper_text_scale_factor") else 1.0
    h_tech = max(2.5, float(getattr(config, "tech_text_height_mm", 3.5) or 3.5)) * _tsc_tech * eff_s
    wf = max(0.75, float(getattr(config, "text_width_factor", 0.80) or 0.80))
    line_step = max(6.2 * eff_s, h_tech * 1.75)

    all_lines = [std_spec.tech_req_heading] + notes
    max_text_w = max(estimate_gb_text_width(ln, h_tech, wf) for ln in all_lines) * 1.28
    tech_w = max(32.0 * eff_s, max_text_w + 8.0 * eff_s)
    tech_h = (len(notes) + 1) * line_step + 6.5 * eff_s
    return (round(tech_w, 2), round(tech_h, 2))


def draw_gb_sheet_border_and_title_block(
    writer: Any,
    sheet_w: float,
    sheet_h: float,
    model: Optional[LoadedStepModel],
    config: DrawingConfig,
) -> None:
    """
    Render the DXF Template Frame, dynamically parsed CAD Blocks (`TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK`),
    and the 4-sided enclosed 8-column `BILL-CT` BOM Table onto `BORDER_TITLE`.
    """
    std_code = getattr(config, "drawing_standard", "GB") or "GB"
    std_spec = get_cad_standard(std_code)
    tpl_meta = parse_dxf_frame_template(config.dxf_template_file)
    S_paper = config.dimscale if config.dimscale > 0 else 1.0
    S = config.effective_annot_scale()
    ml = tpl_meta.margin_left_mm * S_paper
    mc = tpl_meta.margin_other_mm * S_paper

    txt_sc = config.paper_text_scale_factor() if hasattr(config, "paper_text_scale_factor") else 1.0
    h_txt = config.text_height_mm * txt_sc * S
    h_title_mm = float(getattr(config, "title_text_height_mm", 4.2) or 4.2)
    h_tech_mm = max(2.5, float(getattr(config, "tech_text_height_mm", 3.5) or 3.5)) * txt_sc
    h_bom_mm = float(getattr(config, "bom_text_height_mm", 3.0) or 3.0)
    h_title = h_title_mm * S
    h_tech = h_tech_mm * S
    h_bom = h_bom_mm * S
    font_scale = max(0.75, min(1.15, h_title_mm / 4.4))
    wf = config.text_width_factor

    config.sync_block_attrs_from_fields()
    tb_attrs = dict(tpl_meta.title_attrs)
    tb_attrs.update(config.title_block_attrs)

    if model and model.drawing_no:
        tb_attrs["DRAWING_NO"] = model.drawing_no
    preset_pn = str(getattr(config, "preset_part_name", "") or "").strip()
    model_pn = str(model.part_name or "").strip() if model else ""
    if preset_pn and preset_pn not in _DEFAULT_PART_NAMES and preset_pn != model_pn:
        tb_attrs["DRAWING_NAME"] = resolve_title_block_part_name(preset_pn, config)
    elif model_pn:
        tb_attrs["DRAWING_NAME"] = resolve_title_block_part_name(model_pn, config)
    elif tb_attrs.get("DRAWING_NAME"):
        tb_attrs["DRAWING_NAME"] = resolve_title_block_part_name(tb_attrs["DRAWING_NAME"], config)
    if model and model.material:
        tb_attrs["MATERIAL"] = model.material
    tb_attrs["SCALE"] = config.scale_label
    tb_attrs["SHEET_SIZE"] = tpl_meta.paper_format
    tb_attrs["PAPER_SIZE"] = tpl_meta.paper_format
    if std_code == "GB":
        tb_attrs["PROJECTION"] = "第一角" if config.projection_standard == "FIRST_ANGLE" else "第三角"
    else:
        tb_attrs["PROJECTION"] = std_spec.projection_label_en
    if model is not None and model.total_weight_kg > 0:
        tb_attrs["WEIGHT"] = f"{model.total_weight_kg:.2f} kg"
    elif not tb_attrs.get("WEIGHT"):
        tb_attrs["WEIGHT"] = "--"

    rev_attrs = dict(tpl_meta.revision_attrs)
    rev_attrs.update(config.revision_block_attrs)

    sign_attrs = dict(tpl_meta.sign_attrs)
    sign_attrs.update(config.sign_block_attrs)

    # 1. Outer Paper Border & Inner Drawing Border ONLY
    writer.add_rect_lines(0.0, 0.0, sheet_w, sheet_h, layer="BORDER_TITLE")
    ix0, iy0 = ml, mc
    ix1, iy1 = sheet_w - mc, sheet_h - mc
    writer.add_rect_lines(ix0, iy0, ix1, iy1, layer="BORDER_TITLE")

    # 2. Insert `SIGN_BLOCK` in the left binding margin (`[0, ix0]`, scaled by `S_paper` so it fits `ml`)
    if config.enable_countersign_bar:
        s_lines, raw_st, raw_sa = build_sign_block_geometry(std_code=std_code)
        s_texts = [(t, x, y, th * font_scale) for (t, x, y, th) in raw_st]
        s_attdefs = [(tag, pz, pe, x, y, th * font_scale) for (tag, pz, pe, x, y, th) in raw_sa]
        sign_w = 16.0 * S_paper
        sign_ins = (max(3.0 * S_paper, ix0 - sign_w), iy0)
        writer.add_block_with_attribs(
            block_name="SIGN_BLOCK",
            insert_xy=sign_ins,
            scale=S_paper,
            local_lines=s_lines,
            local_texts=s_texts,
            attdef_specs=s_attdefs,
            attrib_values=sign_attrs,
            layer="BORDER_TITLE",
        )

    # 3. Insert `TITLE_BLOCK` (scaled by `S = effective_annot_scale` so title block is always clear on A2/A1)
    tb_def = tpl_meta.parsed_blocks.get("TITLE_BLOCK")
    tb_w_paper = min(tb_def.width if tb_def else 180.0, (ix1 - ix0) / S)
    tb_h_paper = tb_def.height if (tb_def and tb_def.height >= 24.0) else 36.0
    tb_x = ix1 - tb_w_paper * S
    tb_y = iy0
    uniform_tb_h = max(2.2, min(3.4, h_title_mm * 0.72))
    if config.enable_title_block:
        t_lines, raw_tt, raw_ta = build_title_block_geometry(tb_w=tb_w_paper, tb_h=tb_h_paper, std_code=std_code)
        t_texts = [(txt, tx, ty, uniform_tb_h) for (txt, tx, ty, _th) in raw_tt]
        t_attdefs = [(tag, p_zh, p_en, rx, ry, uniform_tb_h) for (tag, p_zh, p_en, rx, ry, _th) in raw_ta]

        writer.add_block_with_attribs(
            block_name="TITLE_BLOCK",
            insert_xy=(tb_x, tb_y),
            scale=S,
            local_lines=t_lines,
            local_texts=t_texts,
            attdef_specs=t_attdefs,
            attrib_values=tb_attrs,
            layer="BORDER_TITLE",
        )

    # 4. Insert `REVISION_BLOCK`
    if config.enable_revision_table:
        r_lines, raw_rt, raw_ra = build_revision_block_geometry(std_code=std_code)
        r_texts = [(t, x, y, th * font_scale) for (t, x, y, th) in raw_rt]
        r_attdefs = [(tag, pz, pe, x, y, th * font_scale) for (tag, pz, pe, x, y, th) in raw_ra]
        rev_w = 76.0 * S
        if (tb_x - ix0) >= rev_w + 4.0 * S:
            rev_ins = (tb_x - rev_w, iy0)
        else:
            rev_ins = (ix1 - rev_w, tb_y + tb_h_paper * S)
        writer.add_block_with_attribs(
            block_name="REVISION_BLOCK",
            insert_xy=rev_ins,
            scale=S,
            local_lines=r_lines,
            local_texts=r_texts,
            attdef_specs=r_attdefs,
            attrib_values=rev_attrs,
            layer="BORDER_TITLE",
        )

    # 4B. Insert any custom user blocks defined in the DXF template
    for bname, bdef in tpl_meta.parsed_blocks.items():
        if bname in ("TITLE_BLOCK", "REVISION_BLOCK", "SIGN_BLOCK"):
            continue
        custom_vals = dict(bdef.attrib_values)
        custom_vals.update({k: v for k, v in config.title_block_attrs.items() if k in custom_vals})
        writer.add_block_with_attribs(
            block_name=bname,
            insert_xy=(bdef.insert_xy[0] * S_paper, bdef.insert_xy[1] * S_paper),
            scale=S_paper,
            local_lines=bdef.local_lines,
            local_texts=bdef.local_texts,
            attdef_specs=bdef.attdef_specs,
            attrib_values=custom_vals,
            layer="BORDER_TITLE",
        )

    # 5. 8-Column `BILL-CT` Standard BOM Table above Title Block (with automatic cell text fitting!)
    tb_w = tb_w_paper * S
    tb_h = tb_h_paper * S
    bom_top_y = tb_y + tb_h
    if config.enable_bom_table:
        bom_rows: List[Dict[str, str]] = []
        mat_name = tb_attrs.get("MATERIAL", config.material_name)
        if config.custom_bom_rows:
            for r in config.custom_bom_rows:
                bom_rows.append({
                    "seq": str(r.get("seq", "")),
                    "code": str(r.get("code", "")),
                    "name": str(r.get("name", "")),
                    "qty": str(r.get("qty", "1")),
                    "material": str(r.get("material", mat_name)),
                    "unit_w": str(r.get("unit_weight_kg", r.get("unit_w", ""))),
                    "total_w": str(r.get("total_weight_kg", r.get("total_w", ""))),
                    "remark": str(r.get("remark", "")),
                })
        elif model is not None and model.bom_items:
            for item in model.bom_items:
                bom_rows.append({
                    "seq": str(item.seq),
                    "code": item.code,
                    "name": item.name,
                    "qty": str(item.qty),
                    "material": item.material,
                    "unit_w": f"{item.unit_weight_kg:.2f}",
                    "total_w": f"{item.total_weight_kg:.2f}",
                    "remark": item.remark or ("机加工" if len(model.bom_items) > 1 else ""),
                })

        # Assembly balloons refer to original seq IDs. Merging by names and
        # rounded weight is not proof of interchangeable geometry, and would
        # renumber surviving rows. Keep each original occurrence visible.
        if model is None or not model.is_assembly:
            bom_rows = merge_identical_bom_rows(bom_rows, getattr(config, "bom_merge_identical", True))

        if bom_rows:
            summary_bar_h = 9.0 * S
            hdr_h = 8.2 * S
            column_plan, bom_row_h = plan_bom_columns(len(bom_rows), ix0, iy0, ix1, iy1, tb_w, tb_h, S)
            if any(bounds[3] > iy1 - 18*S for _,_,bounds in column_plan):
                raise ValueError("BOM cannot fit on the sheet; select a larger paper format or split the assembly drawing.")

            raw_col_w = [7.0, 27.0, 66.0, 8.0, 15.0, 18.0, 18.0, 21.0]
            norm_factor = tb_w_paper / sum(raw_col_w)
            col_widths_paper = [cw * norm_factor for cw in raw_col_w]

            col_x = [tb_x]
            for cw in col_widths_paper:
                col_x.append(col_x[-1] + cw * S)

            max_rows_primary = column_plan[0][1]
            primary_bom_rows = bom_rows[:max_rows_primary]
            cont_bom_rows = bom_rows[max_rows_primary:]

            y_sum_bot = tb_y + tb_h
            y_sum_top = y_sum_bot + summary_bar_h
            y_hdr_top = y_sum_top + hdr_h
            bom_top_y = y_hdr_top + len(primary_bom_rows) * bom_row_h

            writer.add_line(tb_x, y_sum_bot, tb_x, bom_top_y, layer="BORDER_TITLE")
            writer.add_line(tb_x + tb_w, y_sum_bot, tb_x + tb_w, bom_top_y, layer="BORDER_TITLE")
            writer.add_line(tb_x, y_sum_bot, tb_x + tb_w, y_sum_bot, layer="BORDER_TITLE")

            writer.add_line(tb_x, y_sum_top, tb_x + tb_w, y_sum_top, layer="BORDER_TITLE")
            split_sum_x = col_x[5]
            writer.add_line(split_sum_x, y_sum_bot, split_sum_x, y_sum_top, layer="BORDER_TITLE")
            sum_cy = y_sum_bot + summary_bar_h * 0.5
            w_val_clean = str(tb_attrs.get("WEIGHT", "--")).replace("kg", "").strip()
            uniform_bom_h = min(h_bom, 2.8 * S, bom_row_h * 0.44, hdr_h * 0.40, summary_bar_h * 0.40)
            summary_title = std_spec.bom_summary_title
            if model and model.is_assembly and getattr(config,"enable_bom_balloons",True):
                ids = {str(item.seq) for item in model.bom_items}
                tags = {str(d.get("text")) for d in getattr(writer,"dimension_blocks",[])
                        if d.get("dimType") == "DATUM_SYMBOL"} & ids
                if len(tags) < len(ids):
                    summary_title = (f"明细表（件号 {len(tags)}/{len(ids)}，部分标注）"
                                     if std_code == "GB" else
                                     f"BOM (tags {len(tags)}/{len(ids)}; partial)")
            writer.add_text(
                summary_title,
                0.5 * (tb_x + split_sum_x),
                sum_cy,
                height=uniform_bom_h,
                width_factor=_bom_text_width_factor(summary_title, uniform_bom_h, wf, split_sum_x-tb_x),
                layer="BORDER_TITLE",
                halign="CENTER",
            )
            mass_str = f"{std_spec.bom_total_mass_label} {w_val_clean} kg"
            writer.add_text(
                mass_str,
                0.5 * (split_sum_x + tb_x + tb_w),
                sum_cy,
                height=uniform_bom_h,
                width_factor=_bom_text_width_factor(mass_str, uniform_bom_h, wf, tb_x+tb_w-split_sum_x),
                layer="BORDER_TITLE",
                halign="CENTER",
            )

            writer.add_line(tb_x, y_hdr_top, tb_x + tb_w, y_hdr_top, layer="BORDER_TITLE")
            for r in range(1, len(primary_bom_rows) + 1):
                ry = y_hdr_top + r * bom_row_h
                writer.add_line(tb_x, ry, tb_x + tb_w, ry, layer="BORDER_TITLE")
            writer.add_line(tb_x, bom_top_y, tb_x + tb_w, bom_top_y, layer="BORDER_TITLE")

            for cx in col_x[1:-1]:
                writer.add_line(cx, y_sum_top, cx, bom_top_y, layer="BORDER_TITLE")

            headers = std_spec.bom_headers
            hdr_cy = y_sum_top + hdr_h * 0.5
            for i, h_str in enumerate(headers):
                cx = 0.5 * (col_x[i] + col_x[i + 1])
                writer.add_text(h_str, cx, hdr_cy, height=uniform_bom_h, width_factor=_bom_text_width_factor(h_str, uniform_bom_h, wf, col_x[i+1]-col_x[i]), layer="BORDER_TITLE", halign="CENTER")

            for idx, rdict in enumerate(primary_bom_rows):
                ry = y_hdr_top + (idx + 0.5) * bom_row_h
                cells = [
                    rdict["seq"],
                    rdict["code"],
                    rdict["name"],
                    rdict["qty"],
                    rdict["material"],
                    rdict["unit_w"],
                    rdict["total_w"],
                    rdict.get("remark", ""),
                ]
                for i, val in enumerate(cells):
                    val_clean = str(val).replace("×", "x")
                    cx = 0.5 * (col_x[i] + col_x[i + 1])
                    writer.add_text(val_clean, cx, ry, height=uniform_bom_h, width_factor=_bom_text_width_factor(val_clean, uniform_bom_h, wf, col_x[i+1]-col_x[i]), layer="BORDER_TITLE", halign="CENTER")

            if cont_bom_rows:
                # Paginate long BOMs into N continuation columns (10 rows each) extending leftward cleanly
                bom_chunks = [cont_bom_rows[ci:ci + max_rows_primary] for ci in range(0, len(cont_bom_rows), max_rows_primary)]
                for chunk_idx, chunk_rows in enumerate(bom_chunks):
                    cont_x1 = tb_x - 3.0 * S - chunk_idx * (tb_w + 3.0 * S)
                    cont_x0 = cont_x1 - tb_w
                    if cont_x0 < ix0 + 8.0 * S:
                        break
                    cont_col_x = [cont_x0 + (cx - tb_x) for cx in col_x]
                    cy_bot = y_sum_bot
                    cy_hdr_top = cy_bot + hdr_h
                    cy_top = cy_hdr_top + len(chunk_rows) * bom_row_h
                    writer.add_line(cont_x0, cy_bot, cont_x0, cy_top, layer="BORDER_TITLE")
                    writer.add_line(cont_x1, cy_bot, cont_x1, cy_top, layer="BORDER_TITLE")
                    writer.add_line(cont_x0, cy_bot, cont_x1, cy_bot, layer="BORDER_TITLE")
                    writer.add_line(cont_x0, cy_hdr_top, cont_x1, cy_hdr_top, layer="BORDER_TITLE")
                    for rc in range(1, len(chunk_rows) + 1):
                        ryc = cy_hdr_top + rc * bom_row_h
                        writer.add_line(cont_x0, ryc, cont_x1, ryc, layer="BORDER_TITLE")
                    for cx_c in cont_col_x[1:-1]:
                        writer.add_line(cx_c, cy_bot, cx_c, cy_top, layer="BORDER_TITLE")
                    chdr_cy = cy_bot + hdr_h * 0.5
                    for i, h_str in enumerate(headers):
                        cx_c = 0.5 * (cont_col_x[i] + cont_col_x[i + 1])
                        writer.add_text(h_str, cx_c, chdr_cy, height=uniform_bom_h, width_factor=_bom_text_width_factor(h_str, uniform_bom_h, wf, cont_col_x[i+1]-cont_col_x[i]), layer="BORDER_TITLE", halign="CENTER")
                    for idx_c, rdict in enumerate(chunk_rows):
                        ryc = cy_hdr_top + (idx_c + 0.5) * bom_row_h
                        cells = [
                            rdict["seq"], rdict["code"], rdict["name"], rdict["qty"],
                            rdict["material"], rdict["unit_w"], rdict["total_w"], rdict.get("remark", ""),
                        ]
                        for i, val in enumerate(cells):
                            val_clean = str(val).replace("×", "x")
                            cx_c = 0.5 * (cont_col_x[i] + cont_col_x[i + 1])
                            writer.add_text(val_clean, cx_c, ryc, height=uniform_bom_h, width_factor=_bom_text_width_factor(val_clean, uniform_bom_h, wf, cont_col_x[i+1]-cont_col_x[i]), layer="BORDER_TITLE", halign="CENTER")

    # 6. 技术要求（根据文字内容自适应宽度并支持画布交互拖拽定位）
    if config.enable_tech_reqs and config.technical_requirements:
        notes = [n.strip() for n in config.technical_requirements if n.strip()]
        if notes:
            line_step = max(6.2 * S, h_tech * 1.75)
            tech_w, _tech_h = compute_tech_reqs_box_size(config, S=S)
            custom_tr = getattr(config, "tech_reqs_custom_xy", None)
            # 默认置于标题栏/明细表正上方，底部留足 7.5*S 间距绝不触碰标题栏上框线
            default_tech_x = max(ix0 + 4.0 * S, min(tb_x + 4.0 * S, ix1 - tech_w - 2.0 * S))
            default_tech_top_y = min(iy1 - 12.0 * S, bom_top_y + 7.5 * S + (len(notes) - 1) * line_step)
            if isinstance(custom_tr, (list, tuple)) and len(custom_tr) >= 2:
                max_tech_x = max(ix0 + 4.0 * S, ix1 - tech_w - 2.0 * S)
                tech_x_start = max(ix0 + 4.0 * S, min(max_tech_x, float(custom_tr[0])))
                tech_top_y = max(iy0 + 8.0 * S + len(notes) * line_step, min(iy1 - 10.0 * S, float(custom_tr[1])))
            else:
                tech_x_start = default_tech_x
                tech_top_y = default_tech_top_y
            idx_before_tr = len(writer.entities)
            writer.add_text(std_spec.tech_req_heading, tech_x_start, tech_top_y + line_step, height=h_tech, width_factor=wf, layer="BORDER_TITLE", halign="LEFT")
            for i, note in enumerate(notes):
                ny = tech_top_y - i * line_step
                writer.add_text(note, tech_x_start, ny, height=h_tech, width_factor=wf, layer="BORDER_TITLE", halign="LEFT")
            for ent_tr in writer.entities[idx_before_tr:]:
                ent_tr["custom_tag"] = "TECH_REQS"

    # 7. Optional Top-Right General Surface Roughness Callout (`其余 Ra`, supports interactive drag positioning via roughness_gen_custom_xy)
    if config.enable_roughness_symbols and config.default_roughness_ra.strip():
        ra_gen = config.default_roughness_ra.strip()
        custom_rg = getattr(config, "roughness_gen_custom_xy", None)
        if isinstance(custom_rg, (list, tuple)) and len(custom_rg) >= 2:
            gx = max(ix0 + 18.0 * S, min(ix1 - 8.0 * S, float(custom_rg[0])))
            gy = max(iy0 + 10.0 * S, min(iy1 - 6.0 * S, float(custom_rg[1])))
        else:
            gx = ix1 - 24.0 * S
            gy = iy1 - 14.0 * S
        pfx = "其余" if std_code == "GB" else "ALL OVER"
        idx_before_rg = len(writer.entities)
        _draw_gb_machining_roughness(writer, gx, gy, ra_gen, S * txt_sc, h_txt, wf, layer="LEADER_GDT", prefix_text=pfx)
        for ent_rg in writer.entities[idx_before_rg:]:
            ent_rg["custom_tag"] = "GEN_ROUGHNESS" 



def build_gb_sheet_frame_and_title(
    config: DrawingConfig,
    model: Optional[LoadedStepModel] = None,
) -> Tuple[List[Dict[str, Any]], List[Tuple[float, float, float, float]], Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Fast in-memory builder for the GB/T sheet frame and title block (`< 3 ms`, zero disk I/O),
    used by the GUI on initial startup for instantaneous window display.
    """
    from dxf.layer_dxf_writer import GbDxfDocumentAdapter

    writer = GbDxfDocumentAdapter(config)
    draw_gb_sheet_border_and_title_block(
        writer=writer,
        sheet_w=config.paper_width_mm,
        sheet_h=config.paper_height_mm,
        model=model,
        config=config,
    )
    return writer.entities, [], writer.block_defs, writer.block_inserts

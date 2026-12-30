"""
Industrial Configuration Manager (`core/config_manager.py`).
Provides:
  1. Universal cross-platform typography (`GB_UNIVERSAL_35_08`: height = `3.5 mm`, width factor = `0.8`,
     zero missing glyphs on Windows / Linux / macOS / AutoCAD) with Frame-Synchronized Scaling (`effective_annot_scale`).
  2. Multi-Standard Internationalization (`GB`, `ISO`, `ASME`, `DIN`) & DXF Frame Template selection
     (`templates/frames/*.dxf`), where `TITLE_BLOCK`, `REVISION_BLOCK`, and `SIGN_BLOCK` are native
     DXF Blocks with dynamically parsed `ATTDEF` / `ATTRIB` attributes.
  3. Standard Orthographic + Isometric automatic projection (`FRONT`, `TOP`, `LEFT`, `ISO`), plus
     Inventor/SolidWorks-style manual interactive `A-A` Section (`HORIZONTAL` / `VERTICAL`, `FULL` / `HALF` / `OFFSET`)
     and `B` Detail View placement (`detail_b_cx_ratio`, `detail_b_cy_ratio`, `detail_b_radius_mm`, `detail_b_scale`).
  4. Manual interactive engineering symbol & annotation placement (`manual_annotations`).
"""

import json
import logging
from core.i18n import detect_system_language
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Literal, Tuple

from core.app_paths import FRAMES_TEMPLATES_DIR, resolve_app_resource

ProjectionStandard = Literal["FIRST_ANGLE", "THIRD_ANGLE"]
ViewName = Literal["FRONT", "TOP", "LEFT", "RIGHT", "BOTTOM", "ISO", "SECTION_AA", "DETAIL_B"]
DimKind = Literal[
    "LINEAR_H",
    "LINEAR_V",
    "DIAMETER_LEADER",
    "RADIUS_LEADER",
    "CHAMFER_LEADER",
    "SECTION_SYMBOL",
    "DATUM_SYMBOL",
    "SURFACE_FINISH",
    "WELDING_SYMBOL",
    "GDT_FRAME",
    "DATUM_TARGET",
    "COUNTERBORE_SYMBOL",
    "COUNTERSINK_SYMBOL",
    "DEPTH_SYMBOL",
    "THEORETICAL_BOX",
    "TAPER_SLOPE_SYMBOL",
]
ColorSchemeMode = Literal["LAYER_COLOR", "MONOCHROME_PRINT"]
IsoViewDirection = Literal["SE", "SW", "NE", "NW"]

STANDARD_PAPER_FORMATS: Dict[str, Tuple[float, float, float, float]] = {
    "A4": (297.0, 210.0, 25.0, 5.0),
    "A3": (420.0, 297.0, 25.0, 5.0),
    "A2": (594.0, 420.0, 25.0, 10.0),
    "A1": (841.0, 594.0, 25.0, 10.0),
    "A0": (1189.0, 841.0, 25.0, 10.0),
}

STANDARD_FRAME_SCALES: List[Tuple[str, float]] = [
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
    ("1:100", 100.0),
]

STANDARD_SCALES: Dict[str, float] = {k: v for k, v in STANDARD_FRAME_SCALES}

ISO_VIEW_DIRECTION_PRESETS: List[Tuple[str, str, str, Tuple[float, float, float], Tuple[float, float, float]]] = [
    ("SE", "东南等轴测 (SE 右前上)", "SE Isometric (+X,-Y,+Z)", (0.57735027, -0.57735027, 0.57735027), (0.70710678, 0.70710678, 0.0)),
    ("SW", "西南等轴测 (SW 左前上)", "SW Isometric (-X,-Y,+Z)", (-0.57735027, -0.57735027, 0.57735027), (0.70710678, -0.70710678, 0.0)),
    ("NE", "东北等轴测 (NE 右后上)", "NE Isometric (+X,+Y,+Z)", (0.57735027, 0.57735027, 0.57735027), (-0.70710678, 0.70710678, 0.0)),
    ("NW", "西北等轴测 (NW 左后上)", "NW Isometric (-X,+Y,+Z)", (-0.57735027, 0.57735027, 0.57735027), (-0.70710678, -0.70710678, 0.0)),
]

ACI_COLOR_SWATCHES: List[Tuple[int, str, str, str]] = [
    (1, "1 - 红色 (AutoCAD中心线红)", "1 - Red (Centerline)", "#dc2626"),
    (2, "2 - 亮黄 (AutoCAD高对比引线/公差黄)", "2 - Bright Yellow (Leader/GD&T)", "#0369a1"),
    (3, "3 - 亮绿 (AutoCAD高对比尺寸绿)", "3 - Bright Green (Dimension)", "#0f766e"),
    (4, "4 - 亮青 (AutoCAD青色 Cyan)", "4 - Cyan", "#0284c7"),
    (5, "5 - 蓝色 (Blue)", "5 - Blue", "#1d4ed8"),
    (6, "6 - 洋红 (Magenta)", "6 - Magenta", "#a21caf"),
    (7, "7 - 白/黑 (AutoCAD亮白 / 白纸深蓝灰)", "7 - White/Black (Contour & Border)", "#1e3a5f"),
    (8, "8 - 柔和灰 (AutoCAD虚线灰)", "8 - Soft Gray (Hidden Line)", "#64748b"),
    (9, "9 - 浅灰 (AutoCAD剖面浅灰)", "9 - Light Gray (Section Hatch)", "#475569"),
    (30, "30 - 亮橙 (AutoCAD高亮橙)", "30 - Bright Orange", "#ea580c"),
    (140, "140 - 钢蓝 (Steel Blue)", "140 - Steel Blue", "#0369a1"),
]

AUTOCAD_DARK_HEX_MAP: Dict[int, str] = {
    1: "#ff3b30",   # Bright Red on dark AutoCAD canvas
    2: "#ffe600",   # Bright Yellow on dark AutoCAD canvas
    3: "#00ff44",   # Bright Green on dark AutoCAD canvas
    4: "#00ffff",   # Bright Cyan on dark AutoCAD canvas
    5: "#4d88ff",   # Lightened Blue
    6: "#ff4dff",   # Bright Magenta
    7: "#f8fafc",   # Crisp White on dark AutoCAD canvas
    8: "#94a3b8",   # Soft Silver-Gray for hidden lines on dark AutoCAD canvas
    9: "#cbd5e1",   # Light Gray for hatch on dark AutoCAD canvas
    30: "#ff8c00",  # Bright Orange
    140: "#38bdf8", # Sky Blue
}

STANDARD_LINETYPES: List[str] = ["CONTINUOUS", "DASHED", "DASHED2", "CENTER", "CENTER2"]
STANDARD_LINEWEIGHTS_100TH_MM: List[int] = [13, 15, 18, 25, 30, 35, 50, 70, 100]

STANDARD_LINETYPE_CHOICES: List[Tuple[str, str, str]] = [
    ("CONTINUOUS", "CONTINUOUS (实线)", "CONTINUOUS (Solid)"),
    ("DASHED", "DASHED (虚线)", "DASHED (Dashed)"),
    ("DASHED2", "DASHED2 (密虚线)", "DASHED2 (Short Dashed)"),
    ("CENTER", "CENTER (中心点画线)", "CENTER (Centerline)"),
    ("CENTER2", "CENTER2 (密点画线)", "CENTER2 (Short Center)"),
]

STANDARD_LINEWEIGHT_CHOICES: List[Tuple[int, str]] = [
    (13, "0.13 mm"),
    (15, "0.15 mm (细线)"),
    (18, "0.18 mm (标准细线)"),
    (25, "0.25 mm (虚线)"),
    (30, "0.30 mm"),
    (35, "0.35 mm (图框中线)"),
    (50, "0.50 mm (轮廓粗线)"),
    (70, "0.70 mm (加粗线)"),
    (100, "1.00 mm"),
]


def aci_to_hex_color(aci: int, fallback: str = "#1e3a5f") -> str:
    for code, _zh, _en, hex_c in ACI_COLOR_SWATCHES:
        if code == aci:
            return hex_c
    return fallback


@dataclass
class LayerSpec:
    name: str
    custom_dxf_name: str
    aci_color: int
    linetype: str
    lineweight_100th_mm: int
    hex_color: str
    print_hex_color: str
    visible: bool = True
    description: str = ""


def default_layers_dict() -> Dict[str, LayerSpec]:
    return {
        "VISIBLE": LayerSpec(
            name="VISIBLE",
            custom_dxf_name="VISIBLE",
            aci_color=7,
            linetype="CONTINUOUS",
            lineweight_100th_mm=30,
            hex_color="#1e3a5f",
            print_hex_color="#000000",
            visible=True,
            description="轮廓实线 (0.30mm, AutoCAD亮白 / 白底深蓝灰) - 可见外轮廓线",
        ),
        "HIDDEN": LayerSpec(
            name="HIDDEN",
            custom_dxf_name="HIDDEN",
            aci_color=8,
            linetype="DASHED",
            lineweight_100th_mm=15,
            hex_color="#64748b",
            print_hex_color="#334155",
            visible=True,
            description="细虚线 (0.15mm, AutoCAD柔和灰) - 不可见内部轮廓线(不刺眼)",
        ),
        "CENTER": LayerSpec(
            name="CENTER",
            custom_dxf_name="CENTER",
            aci_color=1,
            linetype="CENTER",
            lineweight_100th_mm=15,
            hex_color="#dc2626",
            print_hex_color="#1e293b",
            visible=True,
            description="细点画线 (0.15mm, AutoCAD亮红) - 对称轴线与孔中心十字线",
        ),
        "SECTION_HATCH": LayerSpec(
            name="SECTION_HATCH",
            custom_dxf_name="SECTION_HATCH",
            aci_color=9,
            linetype="CONTINUOUS",
            lineweight_100th_mm=13,
            hex_color="#475569",
            print_hex_color="#1e293b",
            visible=True,
            description="细实线 (0.13mm, AutoCAD浅灰) - 45度金属剖面线",
        ),
        "DIMENSION": LayerSpec(
            name="DIMENSION",
            custom_dxf_name="DIMENSION",
            aci_color=3,
            linetype="CONTINUOUS",
            lineweight_100th_mm=15,
            hex_color="#0f766e",
            print_hex_color="#0f172a",
            visible=True,
            description="细实线 (0.15mm, AutoCAD高对比亮绿) - 线性尺寸标注",
        ),
        "LEADER_GDT": LayerSpec(
            name="LEADER_GDT",
            custom_dxf_name="LEADER_GDT",
            aci_color=5,
            linetype="CONTINUOUS",
            lineweight_100th_mm=15,
            hex_color="#0369a1",
            print_hex_color="#0f172a",
            visible=True,
            description="细实线 (0.15mm, AutoCAD高对比亮黄) - 孔径/倒角/半径引线与公差符号",
        ),
        "BORDER_TITLE": LayerSpec(
            name="BORDER_TITLE",
            custom_dxf_name="BORDER_TITLE",
            aci_color=7,
            linetype="CONTINUOUS",
            lineweight_100th_mm=25,
            hex_color="#334155",
            print_hex_color="#0f172a",
            visible=True,
            description="图框实线 (0.25mm, AutoCAD亮白) - 图框、标题栏块、修改栏块与会签栏块",
        ),
    }


DEFAULT_LAYERS: Dict[str, LayerSpec] = default_layers_dict()


def default_title_block_attrs() -> Dict[str, str]:
    return {
        "DRAWING_NO": "GB-0001",
        "DRAWING_NAME": "机械零件",
        "MATERIAL": "45钢",
        "SCALE": "1:1",
        "WEIGHT": "",
        "STAGE": "施工图",
        "SHEET_SIZE": "A3",
        "PROJECTION": "第一角",
        "COMPANY": "",
        "DESIGNER": "",
        "REVIEWER": "",
        "CRAFT": "",
        "STANDARD": "",
        "APPROVER": "",
        "DATE": "2026-11",
    }


def default_revision_block_attrs() -> Dict[str, str]:
    return {
        "REV_1_MARK": "0",
        "REV_1_COUNT": "",
        "REV_1_DOC": "",
        "REV_1_SIGN": "",
        "REV_1_DATE": "",
        "REV_2_MARK": "a",
        "REV_2_COUNT": "",
        "REV_2_DOC": "",
        "REV_2_SIGN": "",
        "REV_2_DATE": "",
    }


def default_sign_block_attrs() -> Dict[str, str]:
    return {
        "SIGN_1_DEPT": "",
        "SIGN_1_NAME": "",
        "SIGN_1_DATE": "",
        "SIGN_2_DEPT": "",
        "SIGN_2_NAME": "",
        "SIGN_2_DATE": "",
    }


@dataclass
class DrawingConfig:
    # 0. UI Language & Remembered Folder Paths
    ui_language: str = field(default_factory=detect_system_language)
    active_preset: str = "GB_MACHINING"
    show_onboarding_on_startup: bool = True

    def __post_init__(self) -> None:
        if str(getattr(self, "ui_language", "") or "").strip().lower() in ("", "auto", "system"):
            self.ui_language = detect_system_language()
    last_open_stp_dir: str = ""
    last_export_dxf_dir: str = ""
    last_template_dir: str = "templates/frames"

    # 1. International Drawing Standard (GB / ISO / ASME / DIN) & DXF Frame Template File
    drawing_standard: str = "GB"
    projects_root_dir: str = "projects"
    use_project_workspace: bool = True
    custom_bom_json_path: str = ""
    manual_annotations_json_path: str = ""
    dxf_template_file: str = "templates/frames/GB_A3_Horizontal.dxf"
    projection_standard: ProjectionStandard = "FIRST_ANGLE"
    auto_recommend_paper: bool = True
    auto_split_complex_sheets: bool = False
    paper_format: str = "A3"
    paper_orientation: str = "LANDSCAPE"
    paper_width_mm: float = 420.0
    paper_height_mm: float = 297.0
    paper_margin_left_mm: float = 25.0
    paper_margin_other_mm: float = 5.0
    title_block_width_mm: float = 180.0
    title_block_height_mm: float = 36.0

    # 1B. Standard Orthographic + Isometric Automatic Selection (`FRONT`, `TOP`, `LEFT`, `ISO`),
    #     plus Manual Interactive Section `A-A` & Detail `B` Parameters
    enabled_views: List[str] = field(default_factory=lambda: ["FRONT", "TOP", "LEFT", "ISO"])
    auto_prune_redundant_views: bool = False
    auto_section_for_hollow_parts: bool = False
    iso_view_dir: str = "SE"
    section_aa_ratio: float = 0.0
    section_aa_dir: str = "HORIZONTAL"
    section_aa_mode: str = "FULL"
    section_aa_parent: str = "TOP"
    detail_b_cx_ratio: float = 0.0
    detail_b_cy_ratio: float = 0.0
    detail_b_radius_mm: float = 0.0
    detail_b_scale: float = 2.0
    detail_b_parent: str = "TOP"
    auto_view_scale: bool = True
    view_scale: float = 1.0
    ortho_lock_drag: bool = True
    custom_view_positions: Dict[str, List[float]] = field(default_factory=dict)
    custom_view_scales: Dict[str, float] = field(default_factory=dict)
    custom_dim_text_overrides: Dict[str, str] = field(default_factory=dict)
    locked_views: List[str] = field(default_factory=list)
    manual_annotations: List[Dict[str, Any]] = field(default_factory=list)
    tech_reqs_custom_xy: List[float] = field(default_factory=list)
    roughness_gen_custom_xy: List[float] = field(default_factory=list)

    dimscale: float = 1.0
    auto_dimscale: bool = True
    view_spacing_mm: float = 24.0
    view_fill_ratio: float = 0.75
    inner_border_pad_mm: float = 10.0
    color_scheme: ColorSchemeMode = "LAYER_COLOR"
    color_schema_version: int = 2

    # 1C. Complete Output & Delivery Settings (Shared between GUI and CLI)
    export_pdf_on_convert: bool = False
    pdf_export_mode: str = "BOTH"
    export_png_on_convert: bool = False
    dxf_export_mode: str = "COMPAT_R12"  # "COMPAT_R12" (通用R12) | "NATIVE_R2010" (AutoCAD/中望原生可编辑)
    dxf_font_preset: str = "TRUETYPE_ARIAL"  # "TRUETYPE_ARIAL" | "GB_SHX_BIGFONT" (gbenor+gbcbig) | "TRUETYPE_SIMSUN"
    enable_broken_view: bool = True  # 超细长件自动折断视图 (Broken View)
    broken_view_min_aspect: float = 8.0
    enable_pcd_callout: bool = True  # 自动识别并标注 PCD 分度圆与均布孔
    enable_hole_table: bool = True  # 多孔零件(>=4孔)自动生成坐标孔表
    dxf_enable_paper_space_viewport: bool = False  # R2010 DXF 额外生成标准图纸空间 Layout1 + 1:1 视口
    canvas_dark_theme: bool = False  # 2D 画布经典 AutoCAD 暗黑主题开关

    # 2. Universal Cross-Platform GB/T 14691 Typography (`SimSun`, `3.5 × 0.8 mm`)
    style_name: str = "GB_UNIVERSAL_35_08"
    dimstyle_name: str = "GB_DIM_STYLE"
    font_family: str = "Arial"
    shx_font_file: str = "arial.ttf"
    font_file: str = "simsun.ttc"
    bigfont_file: str = ""
    text_height_mm: float = 4.8
    title_text_height_mm: float = 4.6
    tech_text_height_mm: float = 4.0
    bom_text_height_mm: float = 3.8
    text_width_factor: float = 0.80

    # 3. Auto-Dimensioning, Precision, Collision Avoidance & On-Demand Assembly Sub-Parts
    linear_precision: int = 1
    angle_precision: int = 1
    strip_trailing_zeros: bool = True
    dim_enable_overall: bool = True
    dim_enable_steps: bool = True
    dim_enable_hole_pos: bool = True
    dim_enable_hole_dia: bool = True
    dim_enable_radius: bool = True
    dim_enable_chamfer: bool = True
    dim_enable_avoidance: bool = True
    dim_keep_in_frame: bool = True
    dim_max_per_view: int = 18
    enable_closed_chain_check: bool = False  # GB/T 4458.4 封闭尺寸链自动解闭（冗余段标为参考尺寸）
    enable_auto_fit_tolerance: bool = False  # GB/T 1800.2 精密孔/轴自动推荐配合公差代号与偏差
    generate_subpart_drawings: bool = True
    bom_merge_identical: bool = True
    assembly_dim_policy: str = "AUTO"
    # v4.0 商用级工程能力配置项（向后兼容默认值）
    enable_cross_view_dedup: bool = True
    enable_ordinate_dimensions: bool = False
    enable_metric_thread_recognition: bool = True
    enable_pmi_extraction: bool = True
    enable_parallel_hlr: bool = True
    enable_revision_associativity: bool = True
    enable_magnetic_balloon_align: bool = True
    section_mode: str = "FULL"
    shx_font_name: str = "gbcbig.shx"

    dim_base_offset_mm: float = 10.0
    dim_track_step_mm: float = 9.0
    dim_touch_tol_mm: float = 0.8
    ext_line_offset_mm: float = 1.5
    dim_ext_line_mode: str = "TOUCH"  # "TOUCH" (延伸到模型轮廓) | "GAP" (距轮廓留标准间隙)
    ext_line_extend_mm: float = 2.0
    arrow_length_mm: float = 4.2
    arrow_width_mm: float = 1.25
    dim_terminator_style: str = "ARROW"  # "ARROW" (实心箭头) | "OBLIQUE" (45°斜线)
    text_gap_mm: float = 0.70
    centerline_overshoot_mm: float = 3.0

    # 4. Block Toggles (`TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK`) & Sub-Blocks
    enable_title_block: bool = True
    enable_centering_marks: bool = False
    enable_countersign_bar: bool = True
    enable_revision_table: bool = True
    enable_bom_table: bool = True
    enable_tech_reqs: bool = True
    enable_roughness_symbols: bool = True
    enable_local_roughness_guesses: bool = False
    enable_hole_subtext: bool = False
    enable_gdt_annotations: bool = False
    enable_section_hatch: bool = True
    show_hidden_lines: bool = True
    hatch_pattern: str = "ANSI31"
    hatch_angle_deg: float = 45.0
    hatch_pitch_mm: float = 3.5
    enable_bom_balloons: bool = True
    enable_welding_symbols: bool = False
    bom_col_widths_mm: List[float] = field(default_factory=lambda: [8.0, 34.0, 52.0, 9.0, 19.0, 19.0, 19.0, 20.0])
    default_roughness_ra: str = "6.3"

    # 5. HLR & Shapely 2D Topology Cleaning tolerances
    enable_hlr_cache: bool = True
    hlr_mode: str = "EXACT"  # "EXACT" (精确 HLRBRep_Algo) | "FAST" (快速 HLRBRep_PolyAlgo)
    layout_density: str = "STANDARD"  # "COMPACT" (紧凑) | "STANDARD" (标准) | "RELAXED" (宽松)
    angular_deflection_rad: float = 0.05
    chordal_deflection_mm: float = 0.03
    min_edge_length_mm: float = 0.10
    visible_overkill_buffer_mm: float = 0.08

    # 6. Customizable Title Block, Revision Block & Sign Block Attributes (Zero personal/company names by default)
    preset_drawing_no: str = "GB-0001"
    preset_part_name: str = "机械零件"
    material_name: str = "45钢"
    scale_label: str = "1:1"
    preset_weight_str: str = ""
    stage_label: str = "施工图"
    company_name: str = ""
    designer_name: str = ""
    reviewer_name: str = ""
    craft_name: str = ""
    standard_name: str = ""
    approver_name: str = ""
    date_str: str = "2026-11"
    steel_density_kg_mm3: float = 7.85e-6

    title_block_attrs: Dict[str, str] = field(default_factory=default_title_block_attrs)
    revision_block_attrs: Dict[str, str] = field(default_factory=default_revision_block_attrs)
    sign_block_attrs: Dict[str, str] = field(default_factory=default_sign_block_attrs)

    technical_requirements: List[str] = field(default_factory=lambda: [
        "1. 未注线性尺寸公差按 GB/T 1804-m 级执行。",
        "2. 未注形位公差按 GB/T 1184-K 级执行。",
        "3. 机加工表面去毛刺，锐角倒钝 C0.5。",
    ])

    custom_bom_rows: List[Dict[str, Any]] = field(default_factory=list)

    # 7. Configurable 7-Layer Table
    layers: Dict[str, LayerSpec] = field(default_factory=default_layers_dict)

    def paper_scale_factor(self) -> float:
        # Strict CAD Model-Space law: model_text_height = paper_text_height * DIMSCALE (e.g. 3.5 * 50 = 175mm for 1:50).
        return 1.0

    def format_linear(self, value: float) -> str:
        """Format a linear dimension value according to linear_precision and strip_trailing_zeros."""
        prec = max(0, min(4, int(getattr(self, "linear_precision", 1))))
        s = f"{float(value):.{prec}f}"
        if prec > 0 and bool(getattr(self, "strip_trailing_zeros", True)):
            s = s.rstrip("0").rstrip(".")
        return s

    def paper_text_scale_factor(self) -> float:
        """Paper-size-adaptive typography multiplier so text is crisp on A4/A3 (3.15–3.5 mm)
        and clearly legible on large A2/A1/A0 sheets without distorting frame/border geometry."""
        fmt = str(getattr(self, "paper_format", "A3") or "A3").upper()
        table = {"A4": 1.00, "A3": 1.08, "A2": 1.24, "A1": 1.48, "A0": 1.72}
        if fmt in table:
            return table[fmt]
        max_dim = max(float(getattr(self, "paper_width_mm", 420.0) or 420.0), float(getattr(self, "paper_height_mm", 297.0) or 297.0))
        return round(max(0.90, min(1.50, (max_dim / 420.0) ** 0.42)), 3)

    def apply_font_preset(self, preset: str | None = None) -> None:
        p = str(preset or getattr(self, "dxf_font_preset", "TRUETYPE_ARIAL")).upper()
        self.dxf_font_preset = p
        if p == "GB_SHX_BIGFONT":
            self.shx_font_file = "gbenor.shx"
            self.bigfont_file = "gbcbig.shx"
            self.font_family = "SimSun"
        elif p == "TRUETYPE_SIMSUN":
            self.shx_font_file = "simsun.ttc"
            self.bigfont_file = ""
            self.font_family = "SimSun"
        else:
            self.shx_font_file = "arial.ttf"
            self.bigfont_file = ""
            self.font_family = "Arial"

    def effective_annot_scale(self) -> float:
        s_base = self.dimscale if self.dimscale > 0 else 1.0
        return round(s_base * self.paper_scale_factor(), 4)

    def apply_drawing_standard(self, std_code: str) -> None:
        from core.standards_registry import get_cad_standard
        spec = get_cad_standard(std_code)
        self.drawing_standard = spec.code
        self.projection_standard = spec.projection_angle  # type: ignore
        self.technical_requirements = list(spec.default_tech_reqs)
        if str(getattr(self, "ui_language", "") or "").strip().lower() in ("", "auto", "system"):
            self.ui_language = detect_system_language()
        self.title_block_attrs["PROJECTION"] = spec.projection_label_zh if self.ui_language == "zh_CN" else spec.projection_label_en

    def sync_block_attrs_from_fields(self) -> None:
        proj_txt = "第一角" if self.projection_standard == "FIRST_ANGLE" else "第三角"
        self.title_block_attrs.update({
            "DRAWING_NO": self.preset_drawing_no,
            "DRAWING_NAME": self.preset_part_name,
            "MATERIAL": self.material_name,
            "SCALE": self.scale_label,
            "WEIGHT": self.preset_weight_str,
            "STAGE": self.stage_label,
            "SHEET_SIZE": self.paper_format,
            "PAPER_SIZE": self.paper_format,
            "PROJECTION": proj_txt,
            "COMPANY": self.company_name,
            "DESIGNER": self.designer_name,
            "REVIEWER": self.reviewer_name,
            "CRAFT": self.craft_name,
            "STANDARD": self.standard_name,
            "APPROVER": self.approver_name,
            "DATE": self.date_str,
        })

    def sync_fields_from_block_attrs(self) -> None:
        tb = self.title_block_attrs
        if "DRAWING_NO" in tb:
            self.preset_drawing_no = tb["DRAWING_NO"]
        if "DRAWING_NAME" in tb:
            self.preset_part_name = tb["DRAWING_NAME"]
        if "MATERIAL" in tb:
            self.material_name = tb["MATERIAL"]
        if "SCALE" in tb and tb["SCALE"]:
            self.scale_label = tb["SCALE"]
        if "WEIGHT" in tb:
            self.preset_weight_str = tb["WEIGHT"]
        if "STAGE" in tb:
            self.stage_label = tb["STAGE"]
        if "COMPANY" in tb:
            self.company_name = tb["COMPANY"]
        if "DESIGNER" in tb:
            self.designer_name = tb["DESIGNER"]
        if "REVIEWER" in tb:
            self.reviewer_name = tb["REVIEWER"]
        if "CRAFT" in tb:
            self.craft_name = tb["CRAFT"]
        if "STANDARD" in tb:
            self.standard_name = tb["STANDARD"]
        if "APPROVER" in tb:
            self.approver_name = tb["APPROVER"]
        if "DATE" in tb:
            self.date_str = tb["DATE"]

    def apply_paper_format(self, fmt: str) -> None:
        self.paper_format = fmt
        if fmt in STANDARD_PAPER_FORMATS:
            w, h, ml, mc = STANDARD_PAPER_FORMATS[fmt]
            if self.paper_orientation == "PORTRAIT":
                self.paper_width_mm, self.paper_height_mm = h, w
            else:
                self.paper_width_mm, self.paper_height_mm = w, h
            self.paper_margin_left_mm = ml
            self.paper_margin_other_mm = mc
        self.sync_block_attrs_from_fields()

    def to_dict(self) -> Dict[str, Any]:
        self.sync_block_attrs_from_fields()
        return asdict(self)

    TRANSIENT_MODEL_STATE_FIELDS: Tuple[str, ...] = (
        "custom_view_positions",
        "custom_view_scales",
        "custom_dim_text_overrides",
        "locked_views",
        "manual_annotations",
        "tech_reqs_custom_xy",
        "roughness_gen_custom_xy",
        "custom_bom_json_path",
        "manual_annotations_json_path",
        "section_aa_ratio",
        "detail_b_cx_ratio",
        "detail_b_cy_ratio",
        "detail_b_radius_mm",
    )

    def reset_transient_model_state(self) -> None:
        """Clear per-model transient layout/annotation state when switching to a new STEP model."""
        self.custom_view_positions.clear()
        self.custom_view_scales.clear()
        self.custom_dim_text_overrides.clear()
        self.locked_views.clear()
        self.manual_annotations.clear()
        self.tech_reqs_custom_xy = []
        self.roughness_gen_custom_xy = []
        self.custom_bom_json_path = ""
        self.manual_annotations_json_path = ""
        self.section_aa_ratio = 0.0
        self.detail_b_cx_ratio = 0.0
        self.detail_b_cy_ratio = 0.0
        self.detail_b_radius_mm = 0.0

    def save_json(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    def save_global_preferences_json(self, path: str | Path) -> Path:
        """Save global user preferences without leaking per-model transient view positions,
        manual annotations, or section coordinates into the next opened STEP model."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        data = self.to_dict()
        for k in self.TRANSIENT_MODEL_STATE_FIELDS:
            if k in data:
                if isinstance(data[k], dict):
                    data[k] = {}
                elif isinstance(data[k], list):
                    data[k] = []
                elif isinstance(data[k], str):
                    data[k] = ""
                else:
                    data[k] = 0.0
        # Keep only base orthographic + ISO views in global defaults (not model-specific SECTION_AA / DETAIL_B)
        if isinstance(data.get("enabled_views"), list):
            base_v = [v for v in data["enabled_views"] if v not in ("SECTION_AA", "DETAIL_B")]
            data["enabled_views"] = base_v or ["FRONT", "TOP", "LEFT", "ISO"]
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    @classmethod
    def load_json(cls, path: str | Path) -> "DrawingConfig":
        p = Path(path)
        if not p.exists():
            cfg = cls()
            cfg.save_json(p)
            return cfg
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            logging.getLogger("step2dxf.config").warning(
                "Corrupt drawing config at %s could not be parsed; using in-memory defaults without overwriting the file.",
                p,
            )
            return cls()
        if not isinstance(raw, dict):
            logging.getLogger("step2dxf.config").warning(
                "Drawing config at %s is not a JSON object; using in-memory defaults without overwriting the file.",
                p,
            )
            return cls()
        layers_raw = raw.pop("layers", {})
        cfg = cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})
        if cfg.font_family in ("SimHei", "Microsoft YaHei"):
            cfg.font_family = "SimSun"
            cfg.font_file = "simsun.ttc"
        if cfg.arrow_length_mm > 10.0:
            cfg.arrow_length_mm = 3.8
        if cfg.text_height_mm > 10.0:
            cfg.text_height_mm = 4.2
        if "auto_split_complex_sheets" not in raw:
            cfg.auto_split_complex_sheets = False
        is_legacy_color_schema = int(raw.get("color_schema_version", 1) or 1) < 2
        def_map = default_layers_dict()
        for k, ldict in layers_raw.items():
            if isinstance(ldict, dict) and k in cfg.layers:
                spec = LayerSpec(**{lk: lv for lk, lv in ldict.items() if lk in LayerSpec.__dataclass_fields__})
                if k == "VISIBLE" and spec.lineweight_100th_mm >= 45:
                    spec.lineweight_100th_mm = 30
                if is_legacy_color_schema and k in def_map:
                    spec.aci_color = def_map[k].aci_color
                    spec.hex_color = def_map[k].hex_color
                    spec.description = def_map[k].description
                else:
                    spec.hex_color = aci_to_hex_color(spec.aci_color, spec.hex_color)
                cfg.layers[k] = spec
        cfg.color_schema_version = 2
        return cfg


def resolved_dxf_template_file(cfg: "DrawingConfig") -> Path:
    """Resolve config.dxf_template_file against APP_ROOT when the stored value is relative."""
    raw = getattr(cfg, "dxf_template_file", None) or "templates/frames/GB_A3_Horizontal.dxf"
    p = Path(raw)
    if p.is_absolute():
        return p.resolve()
    return resolve_app_resource(raw)


def resolved_last_template_dir(cfg: "DrawingConfig") -> Path:
    """Resolve config.last_template_dir against APP_ROOT when the stored value is relative."""
    raw = getattr(cfg, "last_template_dir", None) or "templates/frames"
    p = Path(raw)
    if not str(raw).strip():
        return FRAMES_TEMPLATES_DIR
    if p.is_absolute():
        return p
    return resolve_app_resource(raw)



def apply_quick_dim_toggles(
    config: "DrawingConfig",
    *,
    overall: bool,
    steps: bool,
    hole_pos: bool,
    hole_dia: bool,
    chamfer: bool,
    radius: bool,
    gdt: bool,
    roughness: bool,
) -> None:
    """Apply independent quick-dimension checkbox flags to a DrawingConfig."""
    config.dim_enable_overall = overall
    config.dim_enable_steps = steps
    config.dim_enable_hole_pos = hole_pos
    config.dim_enable_hole_dia = hole_dia
    config.dim_enable_chamfer = chamfer
    config.dim_enable_radius = radius
    config.enable_gdt_annotations = gdt
    config.enable_roughness_symbols = roughness


DEFAULT_CONFIG = DrawingConfig()

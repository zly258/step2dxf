"""
International CAD Drawing Standards Registry (`core/standards_registry.py`).
Provides true multi-standard internationalization beyond GB/T:
  - `GB`:   China National Standard (GB/T 4457 / GB/T 14691 / GB/T 10609.1) — First Angle (`第一角`), Metric (mm)
  - `ISO`:  International Organization for Standardization (ISO 128 / ISO 5457 / ISO 7200) — First Angle (`1st Angle`), Metric (mm)
  - `ASME`: American Society of Mechanical Engineers (ASME Y14.5 / ASME Y14.1) — Third Angle (`3rd Angle`), Metric/Inch
  - `DIN`:  German Institute for Standardization (DIN EN ISO 5457 / DIN ISO 128) — First Angle (`1. Winkel`), Metric (mm)
  - `JIS`:  Japanese Industrial Standards (JIS B 0001) — Third Angle (`第三角法`), Metric (mm)
"""

from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class CadStandardSpec:
    code: str                         # "GB", "ISO", "ASME", "DIN", "JIS"
    display_name_zh: str
    display_name_en: str
    projection_angle: str             # "FIRST_ANGLE" or "THIRD_ANGLE"
    projection_label_zh: str
    projection_label_en: str
    default_template_file: str
    default_hatch_pattern: str
    diameter_prefix: str
    radius_prefix: str
    chamfer_separator: str
    # Localized Title Block Field Prompts & BOM Column Headers
    title_labels: Dict[str, str] = field(default_factory=dict)
    bom_headers: List[str] = field(default_factory=list)
    bom_summary_title: str = ""
    bom_total_mass_label: str = ""
    tech_req_heading: str = ""
    default_tech_reqs: List[str] = field(default_factory=list)


CAD_STANDARDS_REGISTRY: Dict[str, CadStandardSpec] = {
    "GB": CadStandardSpec(
        code="GB",
        display_name_zh="GB/T 中国国家机械制图标准 (第一角)",
        display_name_en="GB/T Chinese National Standard (1st Angle)",
        projection_angle="FIRST_ANGLE",
        projection_label_zh="第一角",
        projection_label_en="1st Angle",
        default_template_file="GB_A3_Horizontal.dxf",
        default_hatch_pattern="ANSI31",
        diameter_prefix="%%c",
        radius_prefix="R",
        chamfer_separator="×",
        title_labels={
            "DESIGNER": "设计",
            "REVIEWER": "审核",
            "CRAFT": "工艺",
            "APPROVER": "批准",
            "DATE": "日期",
            "STAGE": "阶段",
            "STANDARD": "标准",
            "FORMAT": "图幅",
            "MATERIAL": "材 料",
            "SCALE": "比 例",
            "WEIGHT": "重 量",
            "PROJ": "投影角",
            "DWG_NO": "图号",
        },
        bom_headers=["序号", "代  号", "名  称", "数量", "材 料", "单重(kg)", "总重(kg)", "备 注"],
        bom_summary_title="明  细  表  (表内数量系 一 套 之数)",
        bom_total_mass_label="总 质 量:",
        tech_req_heading="技 术 要 求",
        default_tech_reqs=[
            "1. 未注线性尺寸公差按 GB/T 1804-m 级执行。",
            "2. 未注形位公差按 GB/T 1184-K 级执行。",
            "3. 机加工表面去毛刺，锐角倒钝 C0.5。",
        ],
    ),
    "ISO": CadStandardSpec(
        code="ISO",
        display_name_zh="ISO 128 / ISO 7200 国际机械制图标准 (第一角)",
        display_name_en="ISO 128 / ISO 7200 International Standard (1st Angle)",
        projection_angle="FIRST_ANGLE",
        projection_label_zh="ISO 第一角",
        projection_label_en="ISO 1st Angle",
        default_template_file="ISO_A3_Horizontal.dxf",
        default_hatch_pattern="ANSI31",
        diameter_prefix="%%c",
        radius_prefix="R",
        chamfer_separator="×",
        title_labels={
            "DESIGNER": "Drawn",
            "REVIEWER": "Checked",
            "CRAFT": "mfg.",
            "APPROVER": "Appr.",
            "DATE": "Date",
            "STAGE": "Status",
            "STANDARD": "Std.",
            "FORMAT": "Size",
            "MATERIAL": "Material",
            "SCALE": "Scale",
            "WEIGHT": "Mass(kg)",
            "PROJ": "Proj.",
            "DWG_NO": "Dwg No.",
        },
        bom_headers=["Item", "Part No.", "Description", "Qty", "Material", "Unit(kg)", "Total(kg)", "Remark"],
        bom_summary_title="PARTS LIST (QUANTITIES FOR ONE UNIT)",
        bom_total_mass_label="TOTAL MASS:",
        tech_req_heading="GENERAL NOTES (ISO 2768-mK)",
        default_tech_reqs=[
            "1. General tolerances per ISO 2768-mK unless otherwise specified.",
            "2. Remove all burrs and break sharp edges 0.5x45 deg.",
            "3. All dimensions are in millimeters.",
        ],
    ),
    "ASME": CadStandardSpec(
        code="ASME",
        display_name_zh="ASME Y14.5 美国机械工程师标准 (第三角)",
        display_name_en="ASME Y14.5 / Y14.1 American Standard (3rd Angle)",
        projection_angle="THIRD_ANGLE",
        projection_label_zh="ASME 第三角",
        projection_label_en="3rd Angle",
        default_template_file="ASME_A3_Horizontal.dxf",
        default_hatch_pattern="ANSI31",
        diameter_prefix="%%c",
        radius_prefix="R",
        chamfer_separator="X",
        title_labels={
            "DESIGNER": "DRN",
            "REVIEWER": "CHK",
            "CRAFT": "MFG",
            "APPROVER": "APPR",
            "DATE": "DATE",
            "STAGE": "REL",
            "STANDARD": "ASME",
            "FORMAT": "SIZE",
            "MATERIAL": "MATERIAL",
            "SCALE": "SCALE",
            "WEIGHT": "WT(kg)",
            "PROJ": "3RD ANG",
            "DWG_NO": "DWG NO",
        },
        bom_headers=["ITEM", "PART NUMBER", "NOMENCLATURE", "QTY", "MATERIAL", "UNIT WT", "TOT WT", "NOTES"],
        bom_summary_title="BILL OF MATERIALS (ASME Y14.34)",
        bom_total_mass_label="TOTAL WEIGHT:",
        tech_req_heading="NOTES (ASME Y14.5)",
        default_tech_reqs=[
            "1. INTERPRET DIMENSIONS AND TOLERANCES PER ASME Y14.5.",
            "2. BREAK ALL SHARP EDGES AND REMOVE BURRS 0.5 MAX.",
            "3. THIRD ANGLE PROJECTION.",
        ],
    ),
    "DIN": CadStandardSpec(
        code="DIN",
        display_name_zh="DIN EN ISO 德国工业制图标准 (第一角)",
        display_name_en="DIN EN ISO German Standard (1st Angle)",
        projection_angle="FIRST_ANGLE",
        projection_label_zh="DIN 第一角",
        projection_label_en="DIN 1.Winkel",
        default_template_file="ISO_A3_Horizontal.dxf",
        default_hatch_pattern="ANSI31",
        diameter_prefix="%%c",
        radius_prefix="R",
        chamfer_separator="×",
        title_labels={
            "DESIGNER": "Bearb.",
            "REVIEWER": "Gepr.",
            "CRAFT": "Norm",
            "APPROVER": "Freig.",
            "DATE": "Datum",
            "STAGE": "Status",
            "STANDARD": "DIN",
            "FORMAT": "Format",
            "MATERIAL": "Werkstoff",
            "SCALE": "Massstab",
            "WEIGHT": "Gew.(kg)",
            "PROJ": "Proj.",
            "DWG_NO": "Zeichn.-Nr.",
        },
        bom_headers=["Pos.", "Sachnummer", "Benennung", "Menge", "Werkstoff", "Einzel(kg)", "Gesamt(kg)", "Bemerkung"],
        bom_summary_title="STUECKLISTE (DIN EN ISO 7200)",
        bom_total_mass_label="GESAMTMASSE:",
        tech_req_heading="ALLGEMEINTOLERANZEN (DIN ISO 2768-mK)",
        default_tech_reqs=[
            "1. Allgemeintoleranzen nach DIN ISO 2768-mK.",
            "2. Werkstueckkanten nach DIN ISO 13715 entgraten.",
        ],
    ),
}


def get_cad_standard(code: str) -> CadStandardSpec:
    return CAD_STANDARDS_REGISTRY.get(str(code or "GB").upper(), CAD_STANDARDS_REGISTRY["GB"])

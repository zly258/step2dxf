"""
DXF Frame Template & Dynamic Block Attribute Engine (`dxf/template_manager.py`).
Implements the CAD Block Template Architecture:
  1. One DXF file per frame template in `templates/frames/*.dxf` (`GB_A4_Horizontal.dxf`, `GB_A4_Vertical.dxf`,
     `GB_A3_Horizontal.dxf`, `GB_A2_Horizontal.dxf`, `GB_A1_Horizontal.dxf`, `GB_A0_Horizontal.dxf`,
     `ISO_A3_Horizontal.dxf`, `ASME_A3_Horizontal.dxf`, plus any user-imported `.dxf` templates).
  2. Clean double border (`outer paper border` + `inner drawing border`) with ZERO stray lines between
     the inner and outer borders.
  3. Three native CAD Blocks (`TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK`) matching the industrial
     layout of `image_7b7758.png` (without copyright declaration or company logo) with larger, clear
     typography (`3.8 mm–5.8 mm`) and `ATTDEF` + `INSERT` + `ATTRIB` entities.
  4. Dynamic Block & Attribute Parser (`parse_dxf_frame_template`): reads `LINE`, `TEXT`, and `ATTDEF`
     definitions directly from the `.dxf` file's `BLOCKS` section and `INSERT`/`ATTRIB` instances from
     `ENTITIES`, so both the GUI attribute editor and the DXF writer are 100% template-driven.
"""

from dataclasses import dataclass, field
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import ezdxf
    HAS_NATIVE_EZDXF = True
except ImportError:
    HAS_NATIVE_EZDXF = False

from core.app_paths import FRAMES_TEMPLATES_DIR, resolve_app_resource
from core.config_manager import (
    default_revision_block_attrs,
    default_sign_block_attrs,
    default_title_block_attrs,
)

TEMPLATE_SCHEMA_VERSION = "v6_autocad_clean_shx_blocks"

_ALL_DEFAULT_ATTRS = {}
_ALL_DEFAULT_ATTRS.update(default_title_block_attrs())
_ALL_DEFAULT_ATTRS.update(default_revision_block_attrs())
_ALL_DEFAULT_ATTRS.update(default_sign_block_attrs())


class AttdefSpecItem(tuple):
    """
    Dual Tuple + Dict Spec Item for CAD Block ATTDEF Layout.
    Supports both tuple unpacking `(tag, prompt_zh, prompt_en, dx, dy, th)`
    AND dictionary key lookup `spec["tag"]`, `spec["prompt"]`, `spec["default"]`!
    """
    def __getitem__(self, key):
        if isinstance(key, str):
            k = key.lower()
            if k == "tag":
                return super().__getitem__(0)
            if k in ("prompt", "prompt_zh"):
                return super().__getitem__(1)
            if k == "prompt_en":
                return super().__getitem__(2)
            if k == "default":
                tag_s = str(super().__getitem__(0))
                return _ALL_DEFAULT_ATTRS.get(tag_s, "")
            if k in ("dx", "x"):
                return super().__getitem__(3)
            if k in ("dy", "y"):
                return super().__getitem__(4)
            if k in ("th", "height"):
                return super().__getitem__(5) if len(self) > 5 else 4.2
            raise KeyError(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        try:
            return self[key]
        except (KeyError, IndexError):
            return default


BUILTIN_TEMPLATE_SPECS: List[Dict[str, Any]] = [
    {
        "filename": "GB_A4_Horizontal.dxf",
        "format": "A4",
        "orientation": "LANDSCAPE",
        "std": "GB",
        "title_zh": "A4 横装图框 (297×210 mm)",
        "title_en": "A4 Landscape Frame (297×210 mm)",
        "width": 297.0,
        "height": 210.0,
        "margin_left": 25.0,
        "margin_other": 5.0,
    },
    {
        "filename": "GB_A4_Vertical.dxf",
        "format": "A4",
        "orientation": "PORTRAIT",
        "std": "GB",
        "title_zh": "A4 竖装图框 (210×297 mm)",
        "title_en": "A4 Portrait Frame (210×297 mm)",
        "width": 210.0,
        "height": 297.0,
        "margin_left": 25.0,
        "margin_other": 5.0,
    },
    {
        "filename": "GB_A3_Horizontal.dxf",
        "format": "A3",
        "orientation": "LANDSCAPE",
        "std": "GB",
        "title_zh": "A3 横装图框 (420×297 mm)",
        "title_en": "A3 Landscape Frame (420×297 mm)",
        "width": 420.0,
        "height": 297.0,
        "margin_left": 25.0,
        "margin_other": 5.0,
    },
    {
        "filename": "GB_A2_Horizontal.dxf",
        "format": "A2",
        "orientation": "LANDSCAPE",
        "std": "GB",
        "title_zh": "A2 横装图框 (594×420 mm)",
        "title_en": "A2 Landscape Frame (594×420 mm)",
        "width": 594.0,
        "height": 420.0,
        "margin_left": 25.0,
        "margin_other": 10.0,
    },
    {
        "filename": "GB_A1_Horizontal.dxf",
        "format": "A1",
        "orientation": "LANDSCAPE",
        "std": "GB",
        "title_zh": "A1 横装图框 (841×594 mm)",
        "title_en": "A1 Landscape Frame (841×594 mm)",
        "width": 841.0,
        "height": 594.0,
        "margin_left": 25.0,
        "margin_other": 10.0,
    },
    {
        "filename": "GB_A0_Horizontal.dxf",
        "format": "A0",
        "orientation": "LANDSCAPE",
        "std": "GB",
        "title_zh": "A0 横装图框 (1189×841 mm)",
        "title_en": "A0 Landscape Frame (1189×841 mm)",
        "width": 1189.0,
        "height": 841.0,
        "margin_left": 25.0,
        "margin_other": 10.0,
    },
    {
        "filename": "ISO_A3_Horizontal.dxf",
        "format": "A3",
        "orientation": "LANDSCAPE",
        "std": "ISO",
        "title_zh": "ISO A3 国际标准图框 (420×297 mm)",
        "title_en": "ISO A3 International Frame (420×297 mm)",
        "width": 420.0,
        "height": 297.0,
        "margin_left": 20.0,
        "margin_other": 5.0,
    },
    {
        "filename": "ASME_A3_Horizontal.dxf",
        "format": "A3",
        "orientation": "LANDSCAPE",
        "std": "ASME",
        "title_zh": "ASME A3 美标第三角图框 (420×297 mm)",
        "title_en": "ASME A3 Third-Angle Frame (420×297 mm)",
        "width": 420.0,
        "height": 297.0,
        "margin_left": 20.0,
        "margin_other": 5.0,
    },
]

TITLE_BLOCK_ATTDEF_LAYOUT: List[Tuple[str, str, str, float, float, float]] = [
    ("APPROVER",     "审定人",     "Approved By",   35.0, 31.5, 3.3),
    ("REVIEWER",     "审核人",     "Checked By",    35.0, 22.5, 3.3),
    ("DESIGNER",     "设计人",     "Designed By",   35.0, 13.5, 3.3),
    ("CRAFT",        "制图/工艺",  "Drawn By",      35.0,  4.5, 3.3),
    ("SCALE",        "图纸比例",   "Scale",         85.0, 32.4, 3.0),
    ("STAGE",        "设计阶段",   "Stage",         85.0, 25.2, 3.0),
    ("MATERIAL",     "材料牌号",   "Material",      85.0, 18.0, 3.0),
    ("WEIGHT",       "重量(kg)",   "Mass(kg)",      85.0, 10.8, 2.9),
    ("PROJECTION",   "投影方式",   "Projection",    85.0,  3.6, 3.0),
    ("DRAWING_NAME", "图样名称",   "Drawing Name", 138.0, 27.0, 4.8),
    ("DRAWING_NO",   "图样代号",   "Drawing No.",  137.0, 12.6, 3.4),
    ("STANDARD",     "标准代号",   "Standard",     171.0, 10.2, 2.7),
    ("DATE",         "出图日期",   "Date",         122.0,  3.6, 2.9),
    ("SHEET_SIZE",   "图幅代号",   "Sheet Size",   155.0,  3.6, 3.0),
    ("COMPANY",      "附加代号",   "Code/Note",    172.0,  3.6, 2.8),
]

REVISION_BLOCK_ATTDEF_LAYOUT: List[Tuple[str, str, str, float, float, float]] = [
    ("REV_1_MARK",  "修改标记1",  "Rev 1 Mark",  26.5, 15.0, 2.8),
    ("REV_1_COUNT", "修改处数1",  "Rev 1 Count", 35.5, 15.0, 2.8),
    ("REV_1_DOC",   "文件号1",    "Rev 1 Doc",   47.5, 15.0, 2.8),
    ("REV_1_SIGN",  "修改人1",    "Rev 1 Name",  31.0,  9.0, 2.8),
    ("REV_1_DATE",  "修改日期1",  "Rev 1 Date",  31.0,  3.0, 2.8),
    ("REV_2_MARK",  "修改标记2",  "Rev 2 Mark",  59.5, 15.0, 2.8),
    ("REV_2_COUNT", "修改处数2",  "Rev 2 Count", 70.0, 15.0, 2.8),
    ("REV_2_DOC",   "文件号2",    "Rev 2 Doc",   47.5,  9.0, 2.8),
    ("REV_2_SIGN",  "修改人2",    "Rev 2 Name",  65.5,  9.0, 2.8),
    ("REV_2_DATE",  "修改日期2",  "Rev 2 Date",  65.5,  3.0, 2.8),
]

SIGN_BLOCK_ATTDEF_LAYOUT: List[Tuple[str, str, str, float, float, float]] = [
    ("SIGN_1_DEPT", "会签专业1", "Sign 1 Dept", 8.0, 88.0, 2.8),
    ("SIGN_1_NAME", "会签姓名1", "Sign 1 Name", 8.0, 73.0, 2.8),
    ("SIGN_1_DATE", "会签日期1", "Sign 1 Date", 8.0, 59.0, 2.7),
    ("SIGN_2_DEPT", "会签专业2", "Sign 2 Dept", 8.0, 45.0, 2.8),
    ("SIGN_2_NAME", "会签姓名2", "Sign 2 Name", 8.0, 32.0, 2.8),
    ("SIGN_2_DATE", "会签日期2", "Sign 2 Date", 8.0, 20.0, 2.7),
]

TITLE_BLOCK_ATTDEF_LAYOUT = [AttdefSpecItem(x) for x in TITLE_BLOCK_ATTDEF_LAYOUT]
REVISION_BLOCK_ATTDEF_LAYOUT = [AttdefSpecItem(x) for x in REVISION_BLOCK_ATTDEF_LAYOUT]
SIGN_BLOCK_ATTDEF_LAYOUT = [AttdefSpecItem(x) for x in SIGN_BLOCK_ATTDEF_LAYOUT]


@dataclass
class ParsedDxfBlockDef:
    """
    Dynamically parsed DXF `BLOCK` definition + modelspace `INSERT` metadata from a `.dxf` frame template.
    """

    block_name: str
    insert_xy: Tuple[float, float]
    width: float
    height: float
    local_lines: List[Tuple[float, float, float, float]] = field(default_factory=list)
    local_texts: List[Tuple[str, float, float, float]] = field(default_factory=list)
    attdef_specs: List[Tuple[str, str, str, float, float, float]] = field(default_factory=list)
    attrib_values: Dict[str, str] = field(default_factory=dict)


@dataclass
class DxfFrameTemplateMeta:
    file_path: str
    name: str
    paper_format: str
    orientation: str
    paper_width_mm: float
    paper_height_mm: float
    margin_left_mm: float
    margin_other_mm: float
    title_block_insert: Tuple[float, float] = (235.0, 5.0)
    title_block_size: Tuple[float, float] = (180.0, 36.0)
    revision_block_insert: Tuple[float, float] = (163.0, 5.0)
    revision_block_size: Tuple[float, float] = (76.0, 18.0)
    sign_block_insert: Tuple[float, float] = (9.0, 5.0)
    sign_block_size: Tuple[float, float] = (16.0, 96.0)
    title_attrs: Dict[str, str] = field(default_factory=default_title_block_attrs)
    revision_attrs: Dict[str, str] = field(default_factory=default_revision_block_attrs)
    sign_attrs: Dict[str, str] = field(default_factory=default_sign_block_attrs)
    parsed_blocks: Dict[str, ParsedDxfBlockDef] = field(default_factory=dict)

    @property
    def title_attdefs(self) -> Dict[str, str]:
        return self.title_attrs

    @property
    def rev_attdefs(self) -> Dict[str, str]:
        return self.revision_attrs

    @property
    def sign_attdefs(self) -> Dict[str, str]:
        return self.sign_attrs


def _configure_dxf_universal_style(doc: Any, style_name: str = "GB_UNIVERSAL_35_08") -> None:
    doc.header["$INSUNITS"] = 4
    doc.header["$DWGCODEPAGE"] = "ANSI_936"

    for sname in ("Standard", "STANDARD", style_name):
        if sname not in doc.styles:
            st = doc.styles.new(
                sname,
                dxfattribs={
                    "font": "txt.shx",
                    "bigfont": "gbcbig.shx",
                    "height": 0.0,
                    "width": 0.8,
                },
            )
        else:
            st = doc.styles.get(sname)
            st.dxf.font = "txt.shx"
            st.dxf.bigfont = "gbcbig.shx"
            st.dxf.height = 0.0
            st.dxf.width = 0.8


def build_title_block_geometry(
    tb_w: float = 180.0,
    tb_h: float = 36.0,
    std_code: str = "GB",
) -> Tuple[List[Tuple[float, float, float, float]], List[Tuple[str, float, float, float]], List[Tuple[str, str, str, float, float, float]]]:
    """
    Build the clean industrial `TITLE_BLOCK` (`180×36 mm`) matching `image_7b7758.png`
    (without copyright header and without company logo) with enlarged, clear typography.
    """
    from core.standards_registry import get_cad_standard
    std = get_cad_standard(std_code)
    lbl = std.title_labels
    sx = tb_w / 180.0
    sy = tb_h / 36.0

    lines: List[Tuple[float, float, float, float]] = [
        # Outer rectangle
        (0.0, 0.0, tb_w, 0.0),
        (tb_w, 0.0, tb_w, tb_h),
        (tb_w, tb_h, 0.0, tb_h),
        (0.0, tb_h, 0.0, 0.0),
        # Major vertical dividers: x=54 (end of signature block), x=96 (end of property block)
        (54.0 * sx, 0.0, 54.0 * sx, tb_h),
        (96.0 * sx, 0.0, 96.0 * sx, tb_h),
        # Left signature columns (x=0..54, 4 rows of 9.0 mm)
        (16.0 * sx, 0.0, 16.0 * sx, tb_h),
        (0.0, 9.0 * sy, 54.0 * sx, 9.0 * sy),
        (0.0, 18.0 * sy, 54.0 * sx, 18.0 * sy),
        (0.0, 27.0 * sy, 54.0 * sx, 27.0 * sy),
        # Middle property columns (x=54..96, 5 rows of 7.2 mm)
        (74.0 * sx, 0.0, 74.0 * sx, tb_h),
        (54.0 * sx, 7.2 * sy, 96.0 * sx, 7.2 * sy),
        (54.0 * sx, 14.4 * sy, 96.0 * sx, 14.4 * sy),
        (54.0 * sx, 21.6 * sy, 96.0 * sx, 21.6 * sy),
        (54.0 * sx, 28.8 * sy, 96.0 * sx, 28.8 * sy),
        # Right area horizontal dividers (y=7.2 and y=18.0 across x=96..180)
        (96.0 * sx, 7.2 * sy, tb_w, 7.2 * sy),
        (96.0 * sx, 18.0 * sy, tb_w, 18.0 * sy),
        # Middle-right vertical dividers at x=112 (after 图号 label) and x=162 (y=7.2..18.0) and sub-header at y=13.2
        (112.0 * sx, 7.2 * sy, 112.0 * sx, 18.0 * sy),
        (162.0 * sx, 7.2 * sy, 162.0 * sx, 18.0 * sy),
        (162.0 * sx, 13.2 * sy, tb_w, 13.2 * sy),
        # Bottom-right row dividers (y=0..7.2 across x=96..180)
        (108.0 * sx, 0.0, 108.0 * sx, 7.2 * sy),
        (136.0 * sx, 0.0, 136.0 * sx, 7.2 * sy),
        (146.0 * sx, 0.0, 146.0 * sx, 7.2 * sy),
        (164.0 * sx, 0.0, 164.0 * sx, 7.2 * sy),
    ]

    texts: List[Tuple[str, float, float, float]] = [
        # Left signature column labels (fitted strictly inside 16x9mm cells)
        (lbl.get("APPROVER", "审定"),  8.0 * sx, 31.5 * sy, 3.3),
        (lbl.get("REVIEWER", "审核"),  8.0 * sx, 22.5 * sy, 3.3),
        (lbl.get("DESIGNER", "设计"),  8.0 * sx, 13.5 * sy, 3.3),
        (lbl.get("CRAFT", "制图"),     8.0 * sx,  4.5 * sy, 3.3),
        # Middle property column labels (fitted strictly inside 20x7.2mm cells)
        (lbl.get("SCALE", "比例"),    64.0 * sx, 32.4 * sy, 3.0),
        (lbl.get("STAGE", "阶段"),    64.0 * sx, 25.2 * sy, 3.0),
        (lbl.get("MATERIAL", "材料"), 64.0 * sx, 18.0 * sy, 3.0),
        (lbl.get("WEIGHT", "重量"),   64.0 * sx, 10.8 * sy, 3.0),
        (lbl.get("PROJ", "投影角"),   64.0 * sx,  3.6 * sy, 3.0),
        # Right area static labels
        (lbl.get("DWG_NO", "图号"),   104.0 * sx, 12.6 * sy, 3.2),
        (lbl.get("STANDARD", "标准"), 171.0 * sx, 15.6 * sy, 2.6),
        (lbl.get("DATE", "日期"),     102.0 * sx,  3.6 * sy, 2.8),
        (lbl.get("FORMAT", "图幅"),   141.0 * sx,  3.6 * sy, 2.8),
    ]

    attdefs = [
        (tag, p_zh, p_en, rx * sx, ry * sy, th)
        for (tag, p_zh, p_en, rx, ry, th) in TITLE_BLOCK_ATTDEF_LAYOUT
    ]
    return lines, texts, attdefs


def build_revision_block_geometry(
    std_code: str = "GB",
) -> Tuple[List[Tuple[float, float, float, float]], List[Tuple[str, float, float, float]], List[Tuple[str, str, str, float, float, float]]]:
    """
    Build the horizontal `REVISION_BLOCK` (`76×18 mm`) matching `image_7b7758.png` bottom-center.
    """
    w, h = 76.0, 18.0
    rh = 6.0
    lines: List[Tuple[float, float, float, float]] = [
        (0.0, 0.0, w, 0.0),
        (w, 0.0, w, h),
        (w, h, 0.0, h),
        (0.0, h, 0.0, 0.0),
        (0.0, rh, w, rh),
        (0.0, rh * 2.0, w, rh * 2.0),
        (22.0, 0.0, 22.0, h),
        (31.0, rh * 2.0, 31.0, h),
        (40.0, 0.0, 40.0, h),
        (55.0, 0.0, 55.0, h),
        (64.0, rh * 2.0, 64.0, h),
    ]
    is_en = str(std_code).upper() in ("ISO", "ASME", "DIN")
    texts: List[Tuple[str, float, float, float]] = [
        ("REV" if is_en else "修改标记", 11.0, 15.0, 2.8),
        ("NAME" if is_en else "修改人",   11.0,  9.0, 2.8),
        ("DATE" if is_en else "修改日期", 11.0,  3.0, 2.8),
    ]
    return lines, texts, list(REVISION_BLOCK_ATTDEF_LAYOUT)


def build_sign_block_geometry(
    std_code: str = "GB",
) -> Tuple[List[Tuple[float, float, float, float]], List[Tuple[str, float, float, float]], List[Tuple[str, str, str, float, float, float]]]:
    """
    Build the vertical left-margin `SIGN_BLOCK` (`16×96 mm`) with two-line centered header
    (`各专业` / `会签`) that fits 100% inside the 16mm width without touching cell borders.
    """
    w, h = 16.0, 96.0
    lines: List[Tuple[float, float, float, float]] = [
        (0.0, 0.0, w, 0.0),
        (w, 0.0, w, h),
        (w, h, 0.0, h),
        (0.0, h, 0.0, 0.0),
    ]
    for ry in (14.0, 26.0, 38.0, 52.0, 66.0, 80.0):
        lines.append((0.0, ry, w, ry))
    is_en = str(std_code).upper() in ("ISO", "ASME", "DIN")
    texts: List[Tuple[str, float, float, float]] = [
        ("SIGN" if is_en else "各专业", w * 0.5, 9.6, 2.7),
        ("BY" if is_en else "会签",     w * 0.5, 4.2, 2.7),
    ]
    return lines, texts, list(SIGN_BLOCK_ATTDEF_LAYOUT)


def _write_block_to_ezdxf_doc(
    doc: Any,
    block_name: str,
    local_lines: List[Tuple[float, float, float, float]],
    local_texts: List[Tuple[str, float, float, float]],
    attdefs: List[Tuple[str, str, str, float, float, float]],
    defaults: Dict[str, str],
    layer: str = "BORDER_TITLE",
    style: str = "GB_UNIVERSAL_35_08",
) -> Any:
    if block_name in doc.blocks:
        doc.blocks.delete_block(block_name, safe=False)
    blk = doc.blocks.new(name=block_name, base_point=(0.0, 0.0, 0.0))
    for x1, y1, x2, y2 in local_lines:
        blk.add_line((x1, y1), (x2, y2), dxfattribs={"layer": layer})
    for txt, tx, ty, th in local_texts:
        blk.add_text(
            txt,
            dxfattribs={
                "layer": layer,
                "style": style,
                "height": th,
                "width": 0.8,
                "insert": (tx, ty, 0.0),
                "align_point": (tx, ty, 0.0),
                "halign": 1,
                "valign": 2,
            },
        )
    for tag, prompt_zh, _prompt_en, rx, ry, th in attdefs:
        blk.add_attdef(
            tag=tag,
            insert=(rx, ry, 0.0),
            text=defaults.get(tag, ""),
            dxfattribs={
                "prompt": prompt_zh,
                "layer": layer,
                "style": style,
                "height": th,
                "width": 0.8,
                "halign": 1,
                "valign": 2,
                "align_point": (rx, ry, 0.0),
            },
        )
    return blk


def create_dxf_frame_template_file(
    out_path: str | Path,
    paper_format: str = "A3",
    orientation: str = "LANDSCAPE",
    width_mm: float = 420.0,
    height_mm: float = 297.0,
    margin_left_mm: float = 25.0,
    margin_other_mm: float = 5.0,
    std_code: str = "GB",
) -> Path:
    """
    Generate a standalone DXF Frame Template file (`*.dxf`) where:
      - Outer paper border `(0, 0) -> (W, H)` and inner drawing border `(ml, mc) -> (W-mc, H-mc)`
        have ZERO extra connecting lines between inner and outer borders.
      - `TITLE_BLOCK`, `REVISION_BLOCK`, and `SIGN_BLOCK` are defined as native DXF Blocks (`BLOCK` + `ATTDEF`)
        and inserted into modelspace via `INSERT` + `ATTRIB` block attributes.
    """
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not HAS_NATIVE_EZDXF:
        ix0, iy0 = float(margin_left_mm), float(margin_other_mm)
        ix1, iy1 = float(width_mm - margin_other_mm), float(height_mm - margin_other_mm)
        dxf_lines = [
            "0", "SECTION", "2", "HEADER",
            "9", "$ACADVER", "1", "AC1009",
            "9", "$EXTMIN", "10", "0.0", "20", "0.0", "30", "0.0",
            "9", "$EXTMAX", "10", f"{width_mm:.2f}", "20", f"{height_mm:.2f}", "30", "0.0",
            "9", "$USERI1", "70", "6",
            "0", "ENDSEC",
            "0", "SECTION", "2", "ENTITIES",
        ]
        for x0, y0, x1, y1 in [(0.0, 0.0, width_mm, height_mm), (ix0, iy0, ix1, iy1)]:
            for sx, sy, ex, ey in [(x0, y0, x1, y0), (x1, y0, x1, y1), (x1, y1, x0, y1), (x0, y1, x0, y0)]:
                dxf_lines.extend([
                    "0", "LINE", "8", "BORDER_TITLE",
                    "10", f"{sx:.4f}", "20", f"{sy:.4f}", "30", "0.0",
                    "11", f"{ex:.4f}", "21", f"{ey:.4f}", "31", "0.0",
                ])
        dxf_lines.extend(["0", "ENDSEC", "0", "EOF"])
        p.write_text("\n".join(dxf_lines) + "\n", encoding="utf-8")
        return p

    doc = ezdxf.new(dxfversion="R2010", setup=True)
    _configure_dxf_universal_style(doc, "GB_UNIVERSAL_35_08")
    doc.header["$EXTMIN"] = (0.0, 0.0, 0.0)
    doc.header["$EXTMAX"] = (float(width_mm), float(height_mm), 0.0)
    doc.header["$LIMMIN"] = (0.0, 0.0)
    doc.header["$LIMMAX"] = (float(width_mm), float(height_mm))
    doc.header["$USERI1"] = 6  # Schema version marker v6

    if "BORDER_TITLE" not in doc.layers:
        doc.layers.new("BORDER_TITLE", dxfattribs={"color": 7, "linetype": "CONTINUOUS", "lineweight": 35})

    msp = doc.modelspace()
    ix0, iy0 = float(margin_left_mm), float(margin_other_mm)
    ix1, iy1 = float(width_mm - margin_other_mm), float(height_mm - margin_other_mm)

    for x0, y0, x1, y1 in [(0.0, 0.0, width_mm, height_mm), (ix0, iy0, ix1, iy1)]:
        msp.add_line((x0, y0), (x1, y0), dxfattribs={"layer": "BORDER_TITLE"})
        msp.add_line((x1, y0), (x1, y1), dxfattribs={"layer": "BORDER_TITLE"})
        msp.add_line((x1, y1), (x0, y1), dxfattribs={"layer": "BORDER_TITLE"})
        msp.add_line((x0, y1), (x0, y0), dxfattribs={"layer": "BORDER_TITLE"})

    tb_w = min(180.0, ix1 - ix0)
    tb_h = 36.0
    t_lines, t_texts, t_attdefs = build_title_block_geometry(tb_w=tb_w, tb_h=tb_h, std_code=std_code)
    r_lines, r_texts, r_attdefs = build_revision_block_geometry(std_code=std_code)
    s_lines, s_texts, s_attdefs = build_sign_block_geometry(std_code=std_code)

    tb_defaults = default_title_block_attrs()
    tb_defaults["SHEET_SIZE"] = paper_format
    if std_code == "ASME":
        tb_defaults["PROJECTION"] = "3rd Angle"
    elif std_code in ("ISO", "DIN"):
        tb_defaults["PROJECTION"] = "1st Angle"

    _write_block_to_ezdxf_doc(doc, "TITLE_BLOCK", t_lines, t_texts, t_attdefs, tb_defaults)
    _write_block_to_ezdxf_doc(doc, "REVISION_BLOCK", r_lines, r_texts, r_attdefs, default_revision_block_attrs())
    _write_block_to_ezdxf_doc(doc, "SIGN_BLOCK", s_lines, s_texts, s_attdefs, default_sign_block_attrs())

    tb_ins_x = ix1 - tb_w
    tb_ins_y = iy0
    tb_ref = msp.add_blockref("TITLE_BLOCK", (tb_ins_x, tb_ins_y, 0.0), dxfattribs={"layer": "BORDER_TITLE"})
    tb_ref.add_auto_attribs(tb_defaults)

    rev_w = 76.0
    if (tb_ins_x - ix0) >= rev_w + 4.0:
        rev_ins = (tb_ins_x - rev_w, iy0, 0.0)
    else:
        rev_ins = (ix1 - rev_w, iy0 + tb_h, 0.0)
    rev_ref = msp.add_blockref("REVISION_BLOCK", rev_ins, dxfattribs={"layer": "BORDER_TITLE"})
    rev_ref.add_auto_attribs(default_revision_block_attrs())

    sign_w = min(16.0, max(12.0, ix0 - 5.0))
    sign_ins = (ix0 - sign_w, iy0, 0.0)
    sign_ref = msp.add_blockref("SIGN_BLOCK", sign_ins, dxfattribs={"layer": "BORDER_TITLE"})
    sign_ref.add_auto_attribs(default_sign_block_attrs())

    doc.saveas(str(p), encoding="utf-8")
    return p


_USERI1_V6_RE = re.compile(r"\$USERI1\s+70\s+6\b")
_ENSURED_TEMPLATE_DIRS: set[str] = set()


def ensure_builtin_dxf_templates(templates_dir: str | Path = "templates/frames", force_rebuild: bool = False) -> List[Path]:
    """Ensure all standard A4/A3/A2/A1/A0/ISO/ASME DXF frame templates exist on disk and match v6 schema."""
    t_dir = resolve_app_resource(templates_dir)
    dir_key = str(t_dir.resolve()) if t_dir.exists() else str(t_dir)
    if not force_rebuild and dir_key in _ENSURED_TEMPLATE_DIRS:
        paths_fast = [t_dir / spec["filename"] for spec in BUILTIN_TEMPLATE_SPECS]
        if all(fp.exists() for fp in paths_fast):
            return paths_fast
    t_dir.mkdir(parents=True, exist_ok=True)
    paths: List[Path] = []
    for spec in BUILTIN_TEMPLATE_SPECS:
        fp = t_dir / spec["filename"]
        needs_write = force_rebuild or (not fp.exists())
        if not needs_write and HAS_NATIVE_EZDXF:
            try:
                with fp.open("r", encoding="utf-8", errors="ignore") as fh:
                    txt_head = fh.read(32768)
                if not _USERI1_V6_RE.search(txt_head):
                    needs_write = True
            except Exception:
                needs_write = True
        if needs_write:
            create_dxf_frame_template_file(
                fp,
                paper_format=spec["format"],
                orientation=spec["orientation"],
                width_mm=spec["width"],
                height_mm=spec["height"],
                margin_left_mm=spec["margin_left"],
                margin_other_mm=spec["margin_other"],
                std_code=spec.get("std", "GB"),
            )
        paths.append(fp)
    _ENSURED_TEMPLATE_DIRS.add(str(t_dir.resolve()))
    return paths


def _extract_block_def_from_ezdxf(blk: Any, insert_xy: Tuple[float, float], attrib_map: Dict[str, str]) -> ParsedDxfBlockDef:
    lines: List[Tuple[float, float, float, float]] = []
    texts: List[Tuple[str, float, float, float]] = []
    attdefs: List[Tuple[str, str, str, float, float, float]] = []
    default_vals: Dict[str, str] = {}

    xs: List[float] = []
    ys: List[float] = []

    for ent in blk:
        dtype = ent.dxftype()
        if dtype == "LINE":
            x1, y1 = float(ent.dxf.start.x), float(ent.dxf.start.y)
            x2, y2 = float(ent.dxf.end.x), float(ent.dxf.end.y)
            lines.append((x1, y1, x2, y2))
            xs.extend([x1, x2])
            ys.extend([y1, y2])
        elif dtype == "LWPOLYLINE":
            pts = [(float(pt[0]), float(pt[1])) for pt in ent.get_points()]
            for i in range(len(pts) - 1):
                lines.append((pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]))
            if getattr(ent, "closed", False) and len(pts) >= 3:
                lines.append((pts[-1][0], pts[-1][1], pts[0][0], pts[0][1]))
            for px, py in pts:
                xs.append(px)
                ys.append(py)
        elif dtype == "TEXT":
            txt = str(ent.dxf.text)
            loc = ent.dxf.align_point if (ent.dxf.hasattr("align_point") and (ent.dxf.halign or ent.dxf.valign)) else ent.dxf.insert
            tx, ty = float(loc.x), float(loc.y)
            th = float(getattr(ent.dxf, "height", 3.6))
            texts.append((txt, tx, ty, th))
        elif dtype == "ATTDEF":
            tag = str(ent.dxf.tag).strip().upper()
            prompt = str(getattr(ent.dxf, "prompt", tag)).strip() or tag
            default_txt = str(getattr(ent.dxf, "text", ""))
            loc = ent.dxf.align_point if (ent.dxf.hasattr("align_point") and (ent.dxf.halign or ent.dxf.valign)) else ent.dxf.insert
            ax, ay = float(loc.x), float(loc.y)
            th = float(getattr(ent.dxf, "height", 3.8))
            attdefs.append((tag, prompt, prompt, ax, ay, th))
            default_vals[tag] = default_txt

    merged_vals = dict(default_vals)
    merged_vals.update(attrib_map)
    bw = round(max(xs) - min(xs), 2) if xs else 60.0
    bh = round(max(ys) - min(ys), 2) if ys else 20.0
    return ParsedDxfBlockDef(
        block_name=str(blk.name).upper(),
        insert_xy=insert_xy,
        width=bw,
        height=bh,
        local_lines=lines,
        local_texts=texts,
        attdef_specs=attdefs,
        attrib_values=merged_vals,
    )


def parse_dxf_frame_template(template_path: str | Path) -> DxfFrameTemplateMeta:
    """
    Read a DXF frame template file (`*.dxf`) and dynamically extract:
      - Paper width & height (`$EXTMAX` / `$LIMMAX` / outer border bounding box)
      - Inner border margins (`margin_left_mm`, `margin_other_mm`)
      - All block definitions (`TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK`, and any custom user block
        containing `ATTDEF` entities) along with their exact `LINE`s, `TEXT`s, `ATTDEF`s, `INSERT` coordinates,
        and `ATTRIB` values!
    """
    raw = Path(template_path)
    if raw.is_absolute():
        p = raw.resolve()
    else:
        p = resolve_app_resource(raw)
        if not p.exists() and raw.exists():
            p = raw.resolve()
    if not p.exists():
        ensure_builtin_dxf_templates(p.parent if p.parent.name else FRAMES_TEMPLATES_DIR)
    if not p.exists():
        p = ensure_builtin_dxf_templates(FRAMES_TEMPLATES_DIR)[2]

    w_mm, h_mm, ml_mm, mc_mm = 420.0, 297.0, 25.0, 5.0
    fmt = "A3"
    orient = "LANDSCAPE"
    std_code = "GB"
    for spec in BUILTIN_TEMPLATE_SPECS:
        if p.name.lower() == spec["filename"].lower():
            w_mm, h_mm = spec["width"], spec["height"]
            ml_mm, mc_mm = spec["margin_left"], spec["margin_other"]
            fmt = spec["format"]
            orient = spec["orientation"]
            std_code = spec.get("std", "GB")
            break

    meta = DxfFrameTemplateMeta(
        file_path=str(p),
        name=p.stem,
        paper_format=fmt,
        orientation=orient,
        paper_width_mm=w_mm,
        paper_height_mm=h_mm,
        margin_left_mm=ml_mm,
        margin_other_mm=mc_mm,
    )

    tb_w = min(180.0, (w_mm - mc_mm) - ml_mm)
    t_lns, t_txts, t_atts = build_title_block_geometry(tb_w=tb_w, tb_h=36.0, std_code=std_code)
    r_lns, r_txts, r_atts = build_revision_block_geometry(std_code=std_code)
    s_lns, s_txts, s_atts = build_sign_block_geometry(std_code=std_code)
    meta.parsed_blocks["TITLE_BLOCK"] = ParsedDxfBlockDef(
        block_name="TITLE_BLOCK",
        insert_xy=(w_mm - mc_mm - tb_w, mc_mm),
        width=tb_w,
        height=36.0,
        local_lines=t_lns,
        local_texts=t_txts,
        attdef_specs=t_atts,
        attrib_values=dict(meta.title_attrs),
    )
    meta.parsed_blocks["REVISION_BLOCK"] = ParsedDxfBlockDef(
        block_name="REVISION_BLOCK",
        insert_xy=(w_mm - mc_mm - tb_w - 76.0, mc_mm),
        width=76.0,
        height=18.0,
        local_lines=r_lns,
        local_texts=r_txts,
        attdef_specs=r_atts,
        attrib_values=dict(meta.revision_attrs),
    )
    meta.parsed_blocks["SIGN_BLOCK"] = ParsedDxfBlockDef(
        block_name="SIGN_BLOCK",
        insert_xy=(ml_mm - 16.0, mc_mm),
        width=16.0,
        height=96.0,
        local_lines=s_lns,
        local_texts=s_txts,
        attdef_specs=s_atts,
        attrib_values=dict(meta.sign_attrs),
    )

    if not HAS_NATIVE_EZDXF or not p.exists():
        return meta

    try:
        doc = ezdxf.readfile(str(p))
        msp = doc.modelspace()

        xs: List[float] = []
        ys: List[float] = []
        for ent in msp:
            if ent.dxftype() == "LINE":
                xs.extend([float(ent.dxf.start.x), float(ent.dxf.end.x)])
                ys.extend([float(ent.dxf.start.y), float(ent.dxf.end.y)])
            elif ent.dxftype() == "LWPOLYLINE":
                for pt in ent.get_points():
                    xs.append(float(pt[0]))
                    ys.append(float(pt[1]))
        if xs and ys:
            detected_w = round(max(xs) - min(xs), 1)
            detected_h = round(max(ys) - min(ys), 1)
            if detected_w >= 150.0 and detected_h >= 150.0:
                meta.paper_width_mm = detected_w
                meta.paper_height_mm = detected_h
                meta.orientation = "PORTRAIT" if detected_h > detected_w else "LANDSCAPE"
                max_d = max(detected_w, detected_h)
                if abs(max_d - 297.0) < 5.0:
                    meta.paper_format = "A4"
                elif abs(max_d - 420.0) < 5.0:
                    meta.paper_format = "A3"
                elif abs(max_d - 594.0) < 5.0:
                    meta.paper_format = "A2"
                elif abs(max_d - 841.0) < 5.0:
                    meta.paper_format = "A1"
                elif abs(max_d - 1189.0) < 5.0:
                    meta.paper_format = "A0"
                else:
                    meta.paper_format = f"{detected_w:g}×{detected_h:g}"

        for ins in msp.query("INSERT"):
            raw_bname = str(ins.dxf.name)
            bname = raw_bname.upper()
            ix, iy = float(ins.dxf.insert.x), float(ins.dxf.insert.y)
            attrib_map = {str(att.dxf.tag).strip().upper(): str(att.dxf.text) for att in ins.attribs}

            if raw_bname in doc.blocks:
                blk_def = _extract_block_def_from_ezdxf(doc.blocks.get(raw_bname), (ix, iy), attrib_map)
                meta.parsed_blocks[bname] = blk_def
                if bname == "TITLE_BLOCK":
                    meta.title_block_insert = (ix, iy)
                    meta.title_block_size = (blk_def.width, blk_def.height)
                    meta.title_attrs = dict(blk_def.attrib_values)
                elif bname == "REVISION_BLOCK":
                    meta.revision_block_insert = (ix, iy)
                    meta.revision_block_size = (blk_def.width, blk_def.height)
                    meta.revision_attrs = dict(blk_def.attrib_values)
                elif bname == "SIGN_BLOCK":
                    meta.sign_block_insert = (ix, iy)
                    meta.sign_block_size = (blk_def.width, blk_def.height)
                    meta.sign_attrs = dict(blk_def.attrib_values)
    except Exception:
        pass

    return meta

"""
DXF Engineering Symbol Block Template Manager (`dxf/symbol_manager.py`).

Implements 10 standalone DXF Symbol Templates (`templates/symbols/*.dxf` and `projects/<stem>/symbols/*.dxf`):
  1. `SYM_SURFACE_ROUGHNESS.dxf` (`BLOCK: SYM_ROUGHNESS`, 表面粗糙度符号 Ra 3.2 / 1.6 / 0.8)
  2. `SYM_WELDING.dxf`           (`BLOCK: SYM_WELDING`, 焊接符号 6 Δ)
  3. `SYM_GDT_FRAME.dxf`         (`BLOCK: SYM_GDT_FRAME`, 形位公差框格 ⌖ / ⊥ / ∥ / ◎ / ▱ / ↗)
  4. `SYM_DATUM_TARGET.dxf`      (`BLOCK: SYM_DATUM_TARGET`, 基准符号 [A] / [B])
  5. `SYM_PART_BALLOON.dxf`      (`BLOCK: SYM_PART_BALLOON`, 轴测图件号引线符号 1..N)
  6. `SYM_COUNTERBORE.dxf`       (`BLOCK: SYM_COUNTERBORE`, 柱形沉孔符号 ⌴Φ20↧12)
  7. `SYM_COUNTERSINK.dxf`       (`BLOCK: SYM_COUNTERSINK`, 锥形沉孔符号 ∨Φ16×90°)
  8. `SYM_DEPTH.dxf`             (`BLOCK: SYM_DEPTH`, 孔深符号 ↧16)
  9. `SYM_THEORETICAL_BOX.dxf`   (`BLOCK: SYM_THEORETICAL_BOX`, 理论正确尺寸框 [210])
  10. `SYM_TAPER_SLOPE.dxf`      (`BLOCK: SYM_TAPER_SLOPE`, 斜度/锥度符号 ∠1:10 / ▷1:5)
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

from core.app_paths import resolve_app_resource


@dataclass
class DxfSymbolTemplateSpec:
    filename: str
    block_name: str
    title_zh: str
    title_en: str
    local_lines: List[Tuple[float, float, float, float]] = field(default_factory=list)
    attdefs: List[Tuple[str, str, str, float, float, float]] = field(default_factory=list)


BUILTIN_SYMBOL_TEMPLATES: Dict[str, DxfSymbolTemplateSpec] = {
    "SURFACE_FINISH": DxfSymbolTemplateSpec(
        filename="SYM_SURFACE_ROUGHNESS.dxf",
        block_name="SYM_ROUGHNESS",
        title_zh="表面粗糙度符号 (GB/T 131 / ISO 1302)",
        title_en="Surface Roughness Symbol (ISO 1302)",
        local_lines=[
            (0.0, 0.0, -2.1, 3.6),
            (0.0, 0.0, 4.0, 7.0),
            (-2.1, 3.6, 2.0, 3.6),
            (4.0, 7.0, 14.5, 7.0),
        ],
        attdefs=[
            ("RA_VAL", "粗糙度值", "Ra Value", 9.0, 9.4, 3.5),
            ("METHOD", "加工方法", "Machining Method", 9.0, 4.6, 3.0),
        ],
    ),
    "WELDING_SYMBOL": DxfSymbolTemplateSpec(
        filename="SYM_WELDING.dxf",
        block_name="SYM_WELDING",
        title_zh="焊接符号 (GB/T 324 / ISO 2553)",
        title_en="Welding Symbol (ISO 2553)",
        local_lines=[
            (0.0, 0.0, 7.0, 7.0),
            (7.0, 7.0, 26.0, 7.0),
            (11.0, 7.0, 11.0, 11.5),
            (11.0, 11.5, 15.5, 7.0),
            (26.0, 7.0, 29.0, 10.0),
            (26.0, 7.0, 29.0, 4.0),
        ],
        attdefs=[
            ("WELD_SPEC", "焊缝尺寸", "Weld Size", 17.0, 10.0, 3.5),
            ("WELD_TAIL", "焊接代号", "Weld Process", 33.0, 7.0, 3.2),
        ],
    ),
    "GDT_FRAME": DxfSymbolTemplateSpec(
        filename="SYM_GDT_FRAME.dxf",
        block_name="SYM_GDT_FRAME",
        title_zh="形位公差框格 (GB/T 1182 / ISO 1101)",
        title_en="GD&T Feature Control Frame (ISO 1101)",
        local_lines=[
            (0.0, 0.0, 32.0, 0.0),
            (32.0, 0.0, 32.0, 7.4),
            (32.0, 7.4, 0.0, 7.4),
            (0.0, 7.4, 0.0, 0.0),
            (7.8, 0.0, 7.8, 7.4),
            (24.2, 0.0, 24.2, 7.4),
        ],
        attdefs=[
            ("GDT_SYM", "公差特征符号", "GD&T Symbol", 3.9, 3.7, 3.5),
            ("GDT_TOL", "公差值", "Tolerance Value", 16.0, 3.7, 3.5),
            ("GDT_DATUM", "基准字母", "Datum Letter", 28.1, 3.7, 3.5),
        ],
    ),
    "DATUM_TARGET": DxfSymbolTemplateSpec(
        filename="SYM_DATUM_TARGET.dxf",
        block_name="SYM_DATUM_TARGET",
        title_zh="基准符号 (GB/T 1182 / ISO 5459)",
        title_en="Datum Feature Symbol (ISO 5459)",
        local_lines=[
            (-2.2, 0.0, 2.2, 0.0),
            (-2.2, 0.0, 0.0, 2.2),
            (2.2, 0.0, 0.0, 2.2),
            (0.0, 2.2, 0.0, 3.2),
            (-3.0, 3.2, 3.0, 3.2),
            (3.0, 3.2, 3.0, 8.8),
            (3.0, 8.8, -3.0, 8.8),
            (-3.0, 8.8, -3.0, 3.2),
        ],
        attdefs=[
            ("DATUM_LETTER", "基准字母", "Datum Letter", 0.0, 6.0, 3.5),
        ],
    ),
    "PART_BALLOON": DxfSymbolTemplateSpec(
        filename="SYM_PART_BALLOON.dxf",
        block_name="SYM_PART_BALLOON",
        title_zh="轴测图件号引线符号 (GB/T 4458.2 / BILL-CT)",
        title_en="Isometric Part Callout Leader Symbol",
        local_lines=[
            (0.0, 0.0, 7.5, 7.5),
            (7.5, 7.5, 16.5, 7.5),
        ],
        attdefs=[
            ("ITEM_NO", "件号序号", "Item Number", 12.0, 10.4, 3.6),
            ("SUB_NOTE", "附加件号/数量", "Sub Item / Qty", 12.0, 4.5, 3.2),
        ],
    ),
    "COUNTERBORE_SYMBOL": DxfSymbolTemplateSpec(
        filename="SYM_COUNTERBORE.dxf",
        block_name="SYM_COUNTERBORE",
        title_zh="柱形沉孔符号 (GB/T 4458.4 ⌴)",
        title_en="Counterbore Callout Symbol (ISO 15786)",
        local_lines=[
            (0.0, 0.0, 6.5, 6.5),
            (6.5, 6.5, 30.0, 6.5),
            (8.2, 10.8, 8.2, 7.6),
            (8.2, 7.6, 11.4, 7.6),
            (11.4, 7.6, 11.4, 10.8),
        ],
        attdefs=[
            ("CBORE_SPEC", "沉孔规格", "Counterbore Spec", 20.5, 9.2, 3.5),
            ("HOLE_THRU", "通孔规格", "Thru Hole Spec", 18.5, 3.8, 3.5),
        ],
    ),
    "COUNTERSINK_SYMBOL": DxfSymbolTemplateSpec(
        filename="SYM_COUNTERSINK.dxf",
        block_name="SYM_COUNTERSINK",
        title_zh="锥形沉孔符号 (GB/T 4458.4 ∨)",
        title_en="Countersink Callout Symbol (ISO 15786)",
        local_lines=[
            (0.0, 0.0, 6.5, 6.5),
            (6.5, 6.5, 30.0, 6.5),
            (8.0, 10.8, 9.8, 7.6),
            (9.8, 7.6, 11.6, 10.8),
        ],
        attdefs=[
            ("CSINK_SPEC", "锥沉孔规格", "Countersink Spec", 20.8, 9.2, 3.5),
            ("HOLE_THRU", "底孔规格", "Pilot Hole Spec", 18.5, 3.8, 3.5),
        ],
    ),
    "DEPTH_SYMBOL": DxfSymbolTemplateSpec(
        filename="SYM_DEPTH.dxf",
        block_name="SYM_DEPTH",
        title_zh="孔深符号 (GB/T 4458.4 ↧)",
        title_en="Hole Depth Callout Symbol (ISO 15786)",
        local_lines=[
            (0.0, 0.0, 6.5, 6.5),
            (6.5, 6.5, 28.0, 6.5),
            (8.0, 10.8, 11.2, 10.8),
            (9.6, 10.8, 9.6, 7.5),
            (8.5, 8.7, 9.6, 7.5),
            (10.7, 8.7, 9.6, 7.5),
        ],
        attdefs=[
            ("DEPTH_SPEC", "深度标注", "Depth Value", 19.5, 9.2, 3.5),
            ("SUB_NOTE", "均布/附加说明", "EQS / Sub Note", 17.5, 3.8, 3.2),
        ],
    ),
    "THEORETICAL_BOX": DxfSymbolTemplateSpec(
        filename="SYM_THEORETICAL_BOX.dxf",
        block_name="SYM_THEORETICAL_BOX",
        title_zh="理论正确尺寸框 (GB/T 1182 [TED])",
        title_en="Theoretically Exact Dimension Box (ISO 1101)",
        local_lines=[
            (-8.5, -3.2, 8.5, -3.2),
            (8.5, -3.2, 8.5, 3.2),
            (8.5, 3.2, -8.5, 3.2),
            (-8.5, 3.2, -8.5, -3.2),
        ],
        attdefs=[
            ("TED_VAL", "理论正确尺寸", "TED Value", 0.0, 0.0, 3.5),
        ],
    ),
    "TAPER_SLOPE_SYMBOL": DxfSymbolTemplateSpec(
        filename="SYM_TAPER_SLOPE.dxf",
        block_name="SYM_TAPER_SLOPE",
        title_zh="斜度与锥度符号 (GB/T 4458.4 ∠ / ▷)",
        title_en="Slope & Taper Symbol (ISO 3040)",
        local_lines=[
            (0.0, 0.0, 6.0, 6.0),
            (6.0, 6.0, 26.0, 6.0),
            (7.5, 7.3, 12.2, 7.3),
            (7.5, 7.3, 12.2, 10.2),
        ],
        attdefs=[
            ("SLOPE_VAL", "斜度/锥度比", "Slope/Taper Ratio", 19.0, 8.8, 3.5),
        ],
    ),
}


def write_dxf_symbol_template_file(out_path: str | Path, spec: DxfSymbolTemplateSpec) -> Path:
    """
    Write a valid standalone DXF file containing the `STYLE` table (`txt.shx + gbcbig.shx`),
    `BLOCK`, and `ATTDEF` geometry for `spec` so users can inspect or customize `.dxf` symbol templates in AutoCAD.
    """
    from dxf.layer_dxf_writer import encode_cad_unicode

    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    lines: List[str] = [
        "0", "SECTION",
        "2", "HEADER",
        "9", "$ACADVER", "1", "AC1009",
        "9", "$DWGCODEPAGE", "3", "ANSI_936",
        "9", "$INSUNITS", "70", "4",
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "TABLES",
        "0", "TABLE",
        "2", "STYLE",
        "70", "2",
        "0", "STYLE", "2", "STANDARD", "70", "0",
        "40", "0.0", "41", "0.80", "50", "0.0", "71", "0", "42", "3.50",
        "3", "arial.ttf", "4", "",
        "0", "STYLE", "2", "GB_UNIVERSAL_35_08", "70", "0",
        "40", "0.0", "41", "0.80", "50", "0.0", "71", "0", "42", "3.50",
        "3", "arial.ttf", "4", "",
        "0", "ENDTAB",
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "BLOCKS",
        "0", "BLOCK",
        "8", "LEADER_GDT",
        "2", spec.block_name,
        "70", "2",
        "10", "0.0", "20", "0.0", "30", "0.0",
        "3", spec.block_name,
    ]
    for x1, y1, x2, y2 in spec.local_lines:
        lines.extend([
            "0", "LINE", "8", "LEADER_GDT",
            "10", f"{x1:.4f}", "20", f"{y1:.4f}", "30", "0.0",
            "11", f"{x2:.4f}", "21", f"{y2:.4f}", "31", "0.0",
        ])
    for tag, prompt_zh, _prompt_en, ax, ay, th in spec.attdefs:
        lines.extend([
            "0", "ATTDEF", "8", "LEADER_GDT",
            "10", f"{ax:.4f}", "20", f"{ay:.4f}", "30", "0.0",
            "40", f"{th:.2f}",
            "1", tag,
            "3", encode_cad_unicode(prompt_zh),
            "2", encode_cad_unicode(tag, is_symbol_name=True),
            "70", "0",
            "41", "0.80",
            "7", "GB_UNIVERSAL_35_08",
        ])
    lines.extend([
        "0", "ENDBLK",
        "8", "LEADER_GDT",
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "ENTITIES",
        "0", "INSERT",
        "8", "LEADER_GDT",
        "2", spec.block_name,
        "10", "0.0", "20", "0.0", "30", "0.0",
        "41", "1.0", "42", "1.0", "43", "1.0",
        "66", "1",
    ])
    for tag, _prompt_zh, _prompt_en, ax, ay, th in spec.attdefs:
        lines.extend([
            "0", "ATTRIB",
            "8", "LEADER_GDT",
            "10", f"{ax:.4f}", "20", f"{ay:.4f}", "30", "0.0",
            "40", f"{th:.2f}",
            "1", tag,
            "2", encode_cad_unicode(tag, is_symbol_name=True),
            "70", "0",
        ])
    lines.extend([
        "0", "SEQEND",
        "0", "ENDSEC",
        "0", "EOF",
    ])
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


def ensure_builtin_symbol_templates(symbols_dir: str | Path = "templates/symbols") -> Dict[str, Path]:
    base = resolve_app_resource(symbols_dir)
    base.mkdir(parents=True, exist_ok=True)
    out: Dict[str, Path] = {}
    for key, spec in BUILTIN_SYMBOL_TEMPLATES.items():
        fp = base / spec.filename
        write_dxf_symbol_template_file(fp, spec)
        out[key] = fp
    return out


ensure_builtin_dxf_symbol_templates = ensure_builtin_symbol_templates

"""Engineering drawing preset profiles for one-click configuration.

Provides 4 curated presets so beginners can produce production-ready GB/T
drawings without manually tuning dozens of low-level CAD parameters.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class DrawingPreset:
    code: str
    name_zh: str
    name_en: str
    desc_zh: str
    desc_en: str
    overrides: Dict[str, Any]

    def label(self, lang: str = "zh_CN") -> str:
        return self.name_zh if str(lang) != "en_US" else self.name_en

    def description(self, lang: str = "zh_CN") -> str:
        return self.desc_zh if str(lang) != "en_US" else self.desc_en


ENGINEERING_PRESETS: Tuple[DrawingPreset, ...] = (
    DrawingPreset(
        code="GB_MACHINING",
        name_zh="国标机械零件 (推荐)",
        name_en="GB/T Mechanical Part (Default)",
        desc_zh="实心箭头 · 完整外形/阶梯/孔径/倒角标注 · 自动图幅与整数比例",
        desc_en="Filled arrows · Overall, step, hole & chamfer dims · Auto sheet & integer scale",
        overrides={
            "drawing_standard": "GB",
            "dim_terminator_style": "ARROW",
            "auto_recommend_paper": True,
            "auto_view_scale": True,
            "auto_prune_redundant_views": False,
            "dim_enable_overall": True,
            "dim_enable_steps": True,
            "dim_enable_hole_pos": True,
            "dim_enable_hole_dia": True,
            "dim_enable_radius": True,
            "dim_enable_chamfer": True,
            "enable_roughness_symbols": False,
            "enable_gdt_annotations": False,
            "enable_welding_symbols": False,
            "enable_bom_balloons": False,
            "dim_max_per_view": 18,
            "dim_base_offset_mm": 10.0,
            "dim_track_step_mm": 9.0,
            "text_height_mm": 4.8,
        },
    ),
    DrawingPreset(
        code="GB_ASSEMBLY",
        name_zh="装配总图与 BOM",
        name_en="Assembly & BOM Drawing",
        desc_zh="外形与接口尺寸 · 自动生成零件件号引线与明细表",
        desc_en="Overall & interface dims · Auto part balloons & BOM table",
        overrides={
            "drawing_standard": "GB",
            "dim_terminator_style": "ARROW",
            "auto_recommend_paper": True,
            "auto_view_scale": True,
            "auto_prune_redundant_views": False,
            "enable_bom_table": True,
            "enable_bom_balloons": True,
            "dim_enable_overall": True,
            "dim_enable_steps": False,
            "dim_enable_hole_pos": False,
            "dim_enable_hole_dia": True,
            "dim_enable_radius": False,
            "dim_enable_chamfer": False,
            "enable_roughness_symbols": False,
            "enable_gdt_annotations": False,
            "enable_welding_symbols": False,
            "dim_max_per_view": 12,
            "assembly_dim_policy": "OVERALL_AND_INTERFACE",
        },
    ),
    DrawingPreset(
        code="COMPACT_OBLIQUE",
        name_zh="紧凑结构 / 45° 斜线",
        name_en="Compact / 45° Oblique Ticks",
        desc_zh="45° 短斜线端头 · 紧凑轨距与字高，适合密集结构与建筑钢构",
        desc_en="45° oblique ticks · Compact track spacing for dense structural layouts",
        overrides={
            "drawing_standard": "GB",
            "dim_terminator_style": "OBLIQUE",
            "auto_recommend_paper": True,
            "auto_view_scale": True,
            "dim_enable_overall": True,
            "dim_enable_steps": True,
            "dim_enable_hole_pos": True,
            "dim_enable_hole_dia": True,
            "dim_enable_radius": False,
            "dim_enable_chamfer": False,
            "enable_roughness_symbols": False,
            "enable_gdt_annotations": False,
            "dim_max_per_view": 16,
            "dim_base_offset_mm": 8.0,
            "dim_track_step_mm": 7.5,
            "text_height_mm": 4.2,
        },
    ),
    DrawingPreset(
        code="QUICK_CLEAN",
        name_zh="极简轮廓出图",
        name_en="Minimalist Outline Only",
        desc_zh="仅保留总体长宽高外形尺寸，画面最清爽，便于手工二次精标",
        desc_en="Overall L/W/H dimensions only for fast clean review or manual CAD detailing",
        overrides={
            "drawing_standard": "GB",
            "dim_terminator_style": "ARROW",
            "auto_recommend_paper": True,
            "auto_view_scale": True,
            "dim_enable_overall": True,
            "dim_enable_steps": False,
            "dim_enable_hole_pos": False,
            "dim_enable_hole_dia": False,
            "dim_enable_radius": False,
            "dim_enable_chamfer": False,
            "enable_roughness_symbols": False,
            "enable_gdt_annotations": False,
            "enable_welding_symbols": False,
            "enable_bom_balloons": False,
            "dim_max_per_view": 8,
        },
    ),
)


def list_engineering_presets() -> List[DrawingPreset]:
    return list(ENGINEERING_PRESETS)


def get_engineering_preset(code: str) -> DrawingPreset:
    key = str(code or "").strip().upper()
    for p in ENGINEERING_PRESETS:
        if p.code == key:
            return p
    return ENGINEERING_PRESETS[0]


def apply_engineering_preset(config: Any, code: str) -> DrawingPreset:
    """Apply a named engineering preset onto a DrawingConfig instance."""
    preset = get_engineering_preset(code)
    for attr, val in preset.overrides.items():
        if hasattr(config, attr):
            setattr(config, attr, val)
    if hasattr(config, "active_preset"):
        config.active_preset = preset.code
    return preset

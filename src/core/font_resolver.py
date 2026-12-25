"""
Universal Cross-Platform Chinese Font & Encoding Resolver (`core/font_resolver.py`).
  1. Desktop PySide6 UI Font: Defaults to `Microsoft YaHei` (`微软雅黑`) for crisp modern UI display.
  2. Engineering Drawing CAD Font: Defaults to `SimSun` (`宋体`, `4.0×0.8`) for standard GB/T CAD drawings.
"""

import os
import re
from pathlib import Path
from typing import Any, List, Optional

UI_CJK_FONT_FAMILIES: List[str] = [
    "Microsoft YaHei",
    "微软雅黑",
    "Microsoft YaHei UI",
    "PingFang SC",
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "思源黑体 CN",
    "WenQuanYi Micro Hei",
    "文泉驿微米黑",
    "SimHei",
    "黑体",
    "SimSun",
    "宋体",
    "Droid Sans Fallback",
    "Arial Unicode MS",
    "sans-serif",
]

UNIVERSAL_CJK_FONT_FAMILIES: List[str] = [
    "Arial",
    "Microsoft YaHei",
    "微软雅黑",
    "Microsoft YaHei UI",
    "Noto Sans CJK SC",
    "Source Han Sans SC",
    "思源黑体 CN",
    "PingFang SC",
    "SimHei",
    "黑体",
    "WenQuanYi Micro Hei",
    "文泉驿微米黑",
    "WenQuanYi Zen Hei",
    "Arial Unicode MS",
    "Droid Sans Fallback",
    "SimSun",
    "宋体",
    "sans-serif",
]

UNIVERSAL_CJK_FONT_FILES: List[str] = [
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyh.ttf",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/simsun.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
]

_CACHED_FONT_PATH: Optional[str] = None
_CACHED_QT_UI_FAMILY: Optional[str] = None
_CACHED_QT_CAD_FAMILY: Optional[str] = None


def find_universal_cjk_font_path() -> Optional[str]:
    global _CACHED_FONT_PATH
    if _CACHED_FONT_PATH and Path(_CACHED_FONT_PATH).exists():
        return _CACHED_FONT_PATH

    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if windir:
        win_fonts = Path(windir) / "Fonts"
        for fname in ("msyh.ttc", "msyh.ttf", "simhei.ttf", "simsun.ttc", "simsun.ttf"):
            candidate = win_fonts / fname
            if candidate.exists():
                _CACHED_FONT_PATH = str(candidate)
                return _CACHED_FONT_PATH

    for p_str in UNIVERSAL_CJK_FONT_FILES:
        if Path(p_str).exists():
            _CACHED_FONT_PATH = p_str
            return _CACHED_FONT_PATH

    try:
        from matplotlib import font_manager
        lower_targets = {f.lower() for f in UNIVERSAL_CJK_FONT_FAMILIES if f != "sans-serif"}
        for entry in font_manager.fontManager.ttflist:
            if entry.name.lower() in lower_targets and Path(entry.fname).exists():
                _CACHED_FONT_PATH = str(entry.fname)
                return _CACHED_FONT_PATH
        keywords = ("simsun", "song", "yahei", "simhei", "pingfang", "heiti", "cjk", "wqy", "droidsansfallback")
        for entry in font_manager.fontManager.ttflist:
            combined = f"{entry.name} {Path(entry.fname).name}".lower()
            if any(k in combined for k in keywords) and Path(entry.fname).exists():
                _CACHED_FONT_PATH = str(entry.fname)
                return _CACHED_FONT_PATH
    except Exception:
        pass

    return None


def decode_step_hex_strings(text: str) -> str:
    def _replace_x2(match: re.Match) -> str:
        hex_str = re.sub(r"\s+", "", match.group(1))
        try:
            return bytes.fromhex(hex_str).decode("utf-16-be", errors="ignore")
        except Exception:
            return match.group(0)

    def _replace_x4(match: re.Match) -> str:
        hex_str = re.sub(r"\s+", "", match.group(1))
        try:
            return bytes.fromhex(hex_str).decode("utf-32-be", errors="ignore")
        except Exception:
            return match.group(0)

    out = re.sub(r"\\X2\\([0-9A-Fa-f\s]+?)\\X0\\", _replace_x2, text)
    if "\\X4\\" in out:
        out = re.sub(r"\\X4\\([0-9A-Fa-f\s]+?)\\X0\\", _replace_x4, out)
    return out


def read_text_universal(path: str | Path) -> str:
    p = Path(path)
    raw = p.read_bytes()
    decoded: Optional[str] = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            decoded = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if decoded is None:
        decoded = raw.decode("utf-8", errors="replace")

    if "\\X2\\" in decoded or "\\X4\\" in decoded:
        decoded = decode_step_hex_strings(decoded)
    return decoded


def resolve_installed_qt_cjk_family(prefer_ui: bool = True) -> str:
    global _CACHED_QT_UI_FAMILY, _CACHED_QT_CAD_FAMILY
    if prefer_ui and _CACHED_QT_UI_FAMILY:
        return _CACHED_QT_UI_FAMILY
    if not prefer_ui and _CACHED_QT_CAD_FAMILY:
        return _CACHED_QT_CAD_FAMILY

    candidate_list = UI_CJK_FONT_FAMILIES if prefer_ui else UNIVERSAL_CJK_FONT_FAMILIES
    try:
        from PySide6.QtGui import QFontDatabase

        avail_list = QFontDatabase.families() if isinstance(getattr(QFontDatabase, "families", None), staticmethod) or hasattr(QFontDatabase, "families") else []
        if callable(avail_list):
            avail_list = avail_list()
        avail_set = set(avail_list)
        avail_lower = {f.lower(): f for f in avail_list}

        for candidate in candidate_list:
            if candidate == "sans-serif":
                continue
            if candidate in avail_set:
                if prefer_ui:
                    _CACHED_QT_UI_FAMILY = candidate
                else:
                    _CACHED_QT_CAD_FAMILY = candidate
                return candidate
            if candidate.lower() in avail_lower:
                resolved = avail_lower[candidate.lower()]
                if prefer_ui:
                    _CACHED_QT_UI_FAMILY = resolved
                else:
                    _CACHED_QT_CAD_FAMILY = resolved
                return resolved

        fpath = find_universal_cjk_font_path()
        if fpath and Path(fpath).exists():
            font_id = QFontDatabase.addApplicationFont(fpath)
            if font_id >= 0:
                loaded_fams = QFontDatabase.applicationFontFamilies(font_id)
                if loaded_fams:
                    resolved = str(loaded_fams[0])
                    if prefer_ui:
                        _CACHED_QT_UI_FAMILY = resolved
                    else:
                        _CACHED_QT_CAD_FAMILY = resolved
                    return resolved
    except Exception:
        pass

    return "Microsoft YaHei" if prefer_ui else "SimSun"


def create_universal_qfont(preferred_family: str = "Microsoft YaHei", point_size: int = 9) -> Any:
    """
    Create a QFont:
      - When `preferred_family` is empty or `"Microsoft YaHei"` / `"微软雅黑"`, prioritizes `Microsoft YaHei` (`微软雅黑`) for UI.
      - When `preferred_family` is `"SimSun"` / `"宋体"`, prioritizes `SimSun` for CAD sheet preview text.
    """
    from PySide6.QtGui import QFont

    pref_clean = str(preferred_family or "Microsoft YaHei").strip()
    is_cad_song = pref_clean.lower() in ("simsun", "宋体", "nsimsun", "新宋体", "songti sc")
    installed_primary = resolve_installed_qt_cjk_family(prefer_ui=not is_cad_song)
    font = QFont(installed_primary, point_size)
    font.setFamily(installed_primary)
    font.setPointSize(point_size)

    base_list = UNIVERSAL_CJK_FONT_FAMILIES if is_cad_song else UI_CJK_FONT_FAMILIES
    families = [installed_primary] + [f for f in base_list if f != installed_primary]
    if hasattr(font, "setFamilies"):
        font.setFamilies(families)

    font.setStyleStrategy(QFont.PreferAntialias)
    return font


def estimate_shx_text_width_mm(
    text: str,
    text_height_mm: float = 3.5,
    width_factor: float = 0.8,
    shx_font: str = "gbcbig.shx",
) -> float:
    """Estimate AutoCAD SHX text width in mm via calibrated profile_packager table."""
    from core.profile_packager import estimate_shx_text_width_mm as _est
    return _est(text, text_height_mm, width_factor=width_factor, shx_font=shx_font)

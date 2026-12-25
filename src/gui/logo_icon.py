"""
Minimalist Full-Bleed Industrial Application Icon Generator & Loader (`gui/logo_icon.py`).
Generates and loads `assets/icons/step2dxf_logo.ico` (multi-size 16..256 px Windows EXE icon),
`step2dxf_logo.png`, and `step2dxf_logo.svg` with a minimalist, large-silhouette (94% canvas fill)
isometric 3D-to-2D geometric emblem.
"""

from pathlib import Path
from typing import Any, Dict, Optional

from core.app_paths import ICONS_DIR, LOGO_ICO_PATH, LOGO_PNG_PATH

_CACHED_APP_ICON: Any = None

# Minimalist, large-silhouette (94% fill, 8..248 in 256x256) isometric CAD cube + 2D L-frame SVG
_MINIMALIST_LARGE_LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <!-- Full-bleed large isometric hexagon silhouette (spans x=18..238, y=10..246) -->
  <!-- Top Isometric Face (Bright Ice Cyan) -->
  <polygon points="128,10 238,72 128,134 18,72" fill="#38bdf8" stroke="#0f172a" stroke-width="8" stroke-linejoin="round"/>
  <!-- Left Isometric Face (Royal CAD Blue) -->
  <polygon points="18,72 128,134 128,246 18,184" fill="#2563eb" stroke="#0f172a" stroke-width="8" stroke-linejoin="round"/>
  <!-- Right Isometric Face (Deep Industrial Navy) -->
  <polygon points="128,134 238,72 238,184 128,246" fill="#1e3a8a" stroke="#0f172a" stroke-width="8" stroke-linejoin="round"/>
  <!-- Crisp White Inner Y-Edges & 2D L-Corner Projection Accent -->
  <polyline points="18,72 128,134 238,72" fill="none" stroke="#ffffff" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>
  <line x1="128" y1="134" x2="128" y2="246" stroke="#ffffff" stroke-width="9" stroke-linecap="round"/>
  <!-- Outer High-Contrast Perimeter Rim -->
  <polygon points="128,10 238,72 238,184 128,246 18,184 18,72" fill="none" stroke="#e0f2fe" stroke-width="6" stroke-linejoin="round"/>
</svg>
"""


def _render_minimalist_large_logo_pil(size: int = 256):
    """Render the minimalist full-bleed isometric cube logo at supersampled resolution using Pillow."""
    from PIL import Image, ImageDraw

    ss = 4
    W = size * ss
    img = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    def pt(x256: float, y256: float):
        return (int(round(x256 * W / 256.0)), int(round(y256 * W / 256.0)))

    p_top = pt(128, 8)
    p_right_top = pt(242, 71)
    p_right_bot = pt(242, 185)
    p_bot = pt(128, 248)
    p_left_bot = pt(14, 185)
    p_left_top = pt(14, 71)
    p_center = pt(128, 132)

    # 1. Dark Navy outer backing silhouette for crisp contrast on both light and dark Windows taskbars
    w_outer = max(2, int(round(12 * W / 256.0)))
    draw.polygon([p_top, p_right_top, p_right_bot, p_bot, p_left_bot, p_left_top], fill=(15, 23, 42, 255))

    # 2. Three bold isometric faces filling 94% of the icon canvas
    draw.polygon([p_top, p_right_top, p_center, p_left_top], fill=(56, 189, 248, 255))      # Top: #38bdf8
    draw.polygon([p_left_top, p_center, p_bot, p_left_bot], fill=(37, 99, 235, 255))        # Left: #2563eb
    draw.polygon([p_center, p_right_top, p_right_bot, p_bot], fill=(30, 58, 138, 255))      # Right: #1e3a8a

    # 3. Bold white internal Y-ribs (2D/3D projection axes)
    w_rib = max(2, int(round(11 * W / 256.0)))
    draw.line([p_left_top, p_center, p_right_top], fill=(255, 255, 255, 255), width=w_rib, joint="curve")
    draw.line([p_center, p_bot], fill=(255, 255, 255, 255), width=w_rib)

    # 4. Crisp outer perimeter stroke
    w_rim = max(2, int(round(7 * W / 256.0)))
    outer_ring = [p_top, p_right_top, p_right_bot, p_bot, p_left_bot, p_left_top, p_top]
    draw.line(outer_ring, fill=(15, 23, 42, 255), width=w_outer, joint="curve")
    draw.line(outer_ring, fill=(224, 242, 254, 255), width=w_rim, joint="curve")

    resample_filter = getattr(Image, "Resampling", Image).LANCZOS
    return img.resize((size, size), resample=resample_filter)


def ensure_logo_assets(icons_dir: Optional[Path | str] = None, force_rebuild: bool = False) -> Dict[str, Path]:
    """Ensure `step2dxf_logo.ico`, `step2dxf_logo.png`, and `step2dxf_logo.svg` exist in `assets/icons/`."""
    global _CACHED_APP_ICON
    target_dir = Path(icons_dir) if icons_dir else ICONS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    ico_p = target_dir / "step2dxf_logo.ico"
    png_p = target_dir / "step2dxf_logo.png"
    svg_p = target_dir / "step2dxf_logo.svg"

    needs_build = force_rebuild or (not png_p.exists()) or (not ico_p.exists())
    if not svg_p.exists():
        svg_p.write_text(_MINIMALIST_LARGE_LOGO_SVG, encoding="utf-8")

    if needs_build:
        svg_p.write_text(_MINIMALIST_LARGE_LOGO_SVG, encoding="utf-8")
        try:
            base_img = _render_minimalist_large_logo_pil(256)
            base_img.save(png_p, format="PNG")
            icon_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
            base_img.save(ico_p, format="ICO", sizes=icon_sizes)
            _CACHED_APP_ICON = None
        except Exception:
            if LOGO_PNG_PATH.exists() and png_p != LOGO_PNG_PATH:
                import shutil
                shutil.copy2(LOGO_PNG_PATH, png_p)
                if LOGO_ICO_PATH.exists():
                    shutil.copy2(LOGO_ICO_PATH, ico_p)

    return {"ico": ico_p, "png": png_p, "svg": svg_p}


def get_app_icon() -> Any:
    """Return the QIcon loaded from `assets/icons/step2dxf_logo.ico` or `.png`."""
    global _CACHED_APP_ICON
    if _CACHED_APP_ICON is not None:
        return _CACHED_APP_ICON
    try:
        ensure_logo_assets()
        from PySide6.QtGui import QIcon, QPixmap

        if LOGO_PNG_PATH.is_file():
            ico = QIcon(str(LOGO_PNG_PATH))
            if hasattr(ico, "addFile") and LOGO_ICO_PATH.is_file():
                ico.addFile(str(LOGO_ICO_PATH))
            _CACHED_APP_ICON = ico
            return ico
        if LOGO_ICO_PATH.is_file():
            _CACHED_APP_ICON = QIcon(str(LOGO_ICO_PATH))
            return _CACHED_APP_ICON

        _CACHED_APP_ICON = QIcon(QPixmap(64, 64))
        return _CACHED_APP_ICON
    except Exception:
        return None

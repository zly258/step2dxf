"""
Stage 7A: Universal Cross-Platform Vector Glyph 7-Layer Engineering Drawing Renderer (`dxf/vector_renderer.py`).
Lazy-imports `matplotlib` on first render call so GUI startup (`python main.py`) is instantaneous!
"""

from pathlib import Path
from typing import Any, Dict, List

from core.config_manager import AUTOCAD_DARK_HEX_MAP, DrawingConfig
from core.font_resolver import UNIVERSAL_CJK_FONT_FAMILIES, find_universal_cjk_font_path

_CACHED_FONT_PROP = None
_CACHED_CAP_EM_MULT: float = 1.32
_MPL_INITIALIZED: bool = False


def _ensure_matplotlib():
    global _MPL_INITIALIZED
    import matplotlib
    if not _MPL_INITIALIZED:
        matplotlib.use("Agg")
        matplotlib.rcParams["font.sans-serif"] = UNIVERSAL_CJK_FONT_FAMILIES
        matplotlib.rcParams["axes.unicode_minus"] = False
        _MPL_INITIALIZED = True
    import matplotlib.pyplot as plt
    import matplotlib.patches as patches
    from matplotlib import font_manager
    from matplotlib.textpath import TextPath
    from matplotlib.transforms import Affine2D
    return plt, patches, font_manager, TextPath, Affine2D


def _get_universal_font_prop() -> Any:
    global _CACHED_FONT_PROP, _CACHED_CAP_EM_MULT
    if _CACHED_FONT_PROP is not None:
        return _CACHED_FONT_PROP
    _plt, _patches, font_manager, TextPath, _Affine2D = _ensure_matplotlib()
    font_path = find_universal_cjk_font_path()
    if font_path and Path(font_path).exists():
        _CACHED_FONT_PROP = font_manager.FontProperties(fname=font_path)
    else:
        _CACHED_FONT_PROP = font_manager.FontProperties(family=UNIVERSAL_CJK_FONT_FAMILIES)
    try:
        ref_tp = TextPath((0.0, 0.0), "08H", size=100.0, prop=_CACHED_FONT_PROP)
        ref_h = ref_tp.get_extents().height
        if 40.0 <= ref_h <= 95.0:
            _CACHED_CAP_EM_MULT = round(100.0 / ref_h, 4)
    except Exception:
        _CACHED_CAP_EM_MULT = 1.32
    return _CACHED_FONT_PROP


def _format_cad_symbols(text: str) -> str:
    return (
        str(text)
        .replace("%%c", "Φ")
        .replace("%%C", "Φ")
        .replace("%%d", "°")
        .replace("%%D", "°")
        .replace("%%p", "±")
    )


def _draw_depth_symbol_vector(ax: Any, cx: float, cy: float, h_mm: float, wf: float, color: str) -> None:
    half_w = 0.42 * h_mm * wf
    top_y = cy + 0.44 * h_mm
    bot_y = cy - 0.44 * h_mm
    lw = 0.85
    ax.plot([cx - half_w, cx + half_w], [top_y, top_y], color=color, linewidth=lw, zorder=7)
    ax.plot([cx, cx], [top_y, bot_y], color=color, linewidth=lw, zorder=7)
    aw = half_w * 0.72
    ah = 0.36 * h_mm
    ax.plot([cx - aw, cx, cx + aw], [bot_y + ah, bot_y, bot_y + ah], color=color, linewidth=lw, zorder=7)


def _draw_vector_gb_text(
    ax: Any,
    text: str,
    x: float,
    y: float,
    height_mm: float,
    width_factor: float,
    rotation_deg: float,
    halign: str,
    color: str,
    font_prop: Any,
) -> None:
    clean = _format_cad_symbols(text).strip()
    if not clean:
        return

    _plt, patches, _fm, TextPath, Affine2D = _ensure_matplotlib()
    has_only_cjk = all(ord(ch) > 127 and ch not in ("Φ", "°", "±", "×", "↧") for ch in clean if not ch.isspace())
    em_mult = (_CACHED_CAP_EM_MULT * 0.90) if has_only_cjk else _CACHED_CAP_EM_MULT

    if "↧" in clean and abs(rotation_deg) < 1e-3:
        left_part, right_part = clean.split("↧", 1)
        left_part = left_part.strip()
        right_part = right_part.strip()

        tp_l = TextPath((0.0, 0.0), left_part, size=height_mm * em_mult, prop=font_prop) if left_part else None
        tp_r = TextPath((0.0, 0.0), right_part, size=height_mm * em_mult, prop=font_prop) if right_part else None

        w_l = (tp_l.get_extents().width * width_factor) if tp_l else 0.0
        w_sym = height_mm * width_factor * 1.05
        w_r = (tp_r.get_extents().width * width_factor) if tp_r else 0.0
        gap = height_mm * width_factor * 0.28
        total_w = w_l + (gap if w_l else 0.0) + w_sym + (gap if w_r else 0.0) + w_r

        start_x = x - 0.5 * total_w if halign == "CENTER" else (x if halign == "LEFT" else x - total_w)
        curr_x = start_x
        if left_part:
            _draw_vector_gb_text(ax, left_part, curr_x, y, height_mm, width_factor, 0.0, "LEFT", color, font_prop)
            curr_x += w_l + gap
        _draw_depth_symbol_vector(ax, curr_x + 0.5 * w_sym, y, height_mm, width_factor, color)
        curr_x += w_sym + gap
        if right_part:
            _draw_vector_gb_text(ax, right_part, curr_x, y, height_mm, width_factor, 0.0, "LEFT", color, font_prop)
        return

    tp = TextPath((0.0, 0.0), clean, size=height_mm * em_mult, prop=font_prop)
    bb = tp.get_extents()
    if bb.width <= 0 or bb.height <= 0:
        return

    y_mid = 0.5 * (bb.ymin + bb.ymax)
    if halign == "LEFT":
        x_anchor = bb.xmin
    elif halign == "RIGHT":
        x_anchor = bb.xmax
    else:
        x_anchor = 0.5 * (bb.xmin + bb.xmax)

    transform = (
        Affine2D()
        .translate(-x_anchor, -y_mid)
        .scale(width_factor, 1.0)
        .rotate_deg(rotation_deg)
        .translate(x, y)
    )
    patch = patches.PathPatch(
        transform.transform_path(tp),
        facecolor=color,
        edgecolor="none",
        lw=0.0,
        zorder=6,
    )
    ax.add_patch(patch)


def render_dxf_preview_image(
    entities: List[Dict[str, Any]],
    sheet_w: float,
    sheet_h: float,
    output_png_path: str | Path,
    config: DrawingConfig,
    ezdxf_doc: Any = None,
    dpi: int = 260,
    dark_background: bool = False,
) -> Path:
    plt, patches, _fm, _TextPath, _Affine2D = _ensure_matplotlib()
    out_path = Path(output_png_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    bg_hex = "#212830" if dark_background else "#ffffff"
    fig_w_in = 16.54
    fig_h_in = fig_w_in * (sheet_h / max(1.0, sheet_w))
    fig, ax = plt.subplots(figsize=(fig_w_in, fig_h_in), dpi=dpi)
    fig.patch.set_facecolor(bg_hex)
    ax.set_facecolor(bg_hex)
    pad = 4.0 * config.effective_annot_scale()
    ax.set_xlim(-pad, sheet_w + pad)
    ax.set_ylim(-pad, sheet_h + pad)
    ax.set_aspect("equal")
    ax.axis("off")

    font_prop = _get_universal_font_prop()

    use_layer_colors = (config.color_scheme == "LAYER_COLOR")
    layer_order = (
        "BORDER_TITLE",
        "SECTION_HATCH",
        "HIDDEN",
        "CENTER",
        "DIMENSION",
        "LEADER_GDT",
        "VISIBLE",
    )

    for idx_z, layer_name in enumerate(layer_order, start=2):
        lspec = config.layers.get(layer_name)
        if lspec and not lspec.visible:
            continue
        if dark_background and lspec:
            c_hex = AUTOCAD_DARK_HEX_MAP.get(int(lspec.aci_color), "#f8fafc")
        else:
            c_hex = (lspec.hex_color if use_layer_colors else lspec.print_hex_color) if lspec else "#1e3a5f"
        lw_val = (
            1.28 if layer_name == "VISIBLE"
            else (
                0.90 if layer_name == "BORDER_TITLE"
                else (
                    0.45 if layer_name == "SECTION_HATCH"
                    else (0.55 if layer_name in ("HIDDEN", "CENTER") else 0.62)
                )
            )
        )
        ls_val = "-"
        if lspec and "DASH" in lspec.linetype.upper():
            ls_val = (0, (5.5, 2.8))
        elif lspec and "CENTER" in lspec.linetype.upper():
            ls_val = (0, (11, 2.5, 2, 2.5))
        st = {"color": c_hex, "lw": lw_val, "ls": ls_val, "z": idx_z}
        for e in entities:
            if e.get("layer") != layer_name:
                continue
            kind = e["kind"]
            if kind == "LINE":
                is_tick = bool(e.get("dimTick", False))
                ax.plot(
                    [e["start"]["x"], e["end"]["x"]],
                    [e["start"]["y"], e["end"]["y"]],
                    color=st["color"],
                    linewidth=(max(1.10, st["lw"] * 1.85) if is_tick else st["lw"]),
                    linestyle=("-" if is_tick else st["ls"]),
                    solid_capstyle="round",
                    zorder=(st["z"] + 1 if is_tick else st["z"]),
                )
            elif kind == "SOLID":
                poly = patches.Polygon(
                    [
                        (e["p1"]["x"], e["p1"]["y"]),
                        (e["p2"]["x"], e["p2"]["y"]),
                        (e["p3"]["x"], e["p3"]["y"]),
                    ],
                    closed=True,
                    facecolor=st["color"],
                    edgecolor=st["color"],
                    linewidth=0.3,
                    zorder=st["z"] + 1,
                )
                ax.add_patch(poly)
            elif kind == "CIRCLE":
                circ = patches.Circle(
                    (e["center"]["x"], e["center"]["y"]),
                    e["radius"],
                    fill=False,
                    edgecolor=st["color"],
                    linewidth=st["lw"],
                    linestyle=st["ls"],
                    zorder=st["z"],
                )
                ax.add_patch(circ)
            elif kind == "ARC":
                arc = patches.Arc(
                    (e["center"]["x"], e["center"]["y"]),
                    e["radius"] * 2.0,
                    e["radius"] * 2.0,
                    angle=0.0,
                    theta1=float(e.get("startAngleDeg", e.get("start_angle_deg", e.get("start_angle", 0.0)))),
                    theta2=float(e.get("endAngleDeg", e.get("end_angle_deg", e.get("end_angle", 360.0)))),
                    edgecolor=st["color"],
                    linewidth=st["lw"],
                    linestyle=st["ls"],
                    zorder=st["z"],
                )
                ax.add_patch(arc)
            elif kind == "TEXT":
                _draw_vector_gb_text(
                    ax=ax,
                    text=e["text"],
                    x=e["position"]["x"],
                    y=e["position"]["y"],
                    height_mm=float(e.get("height", 4.0)),
                    width_factor=float(e.get("widthFactor", e.get("width_factor", 0.8))),
                    rotation_deg=float(e.get("rotationDeg", e.get("rotation", 0.0))),
                    halign=str(e.get("hAlign", e.get("halign", "CENTER"))),
                    color=st["color"],
                    font_prop=font_prop,
                )

    plt.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
    fig.savefig(out_path, dpi=dpi, bbox_inches="tight", pad_inches=0.08, facecolor=fig.get_facecolor())
    plt.close(fig)
    return out_path

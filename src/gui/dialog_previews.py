"""Authentic GB/T 4458 & ISO 128 technical CAD vector schematics and symbol previews.

Renders crisp, 2x supersampled high-DPI monochrome engineering linework on clean white:
- True CAD lineweight hierarchy: 1.35px visible contours, 0.70px dimension/extension/leader lines,
  0.65px custom long-dash-dot centerlines ([10, 3, 2, 3]), 0.60px fine hatch lines
- Slender GB/T 4458.4 closed arrowheads (3.5:1 length-to-width ratio) and 45-degree oblique ticks
- Zero cartoon fills, zero rainbow colors, zero bloated labels
"""

from __future__ import annotations

import math
from typing import Any, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QLabel


_INK_PURE = QColor("#000000")
_INK = QColor("#1A1A1A")
_INK_MID = QColor("#4A5568")
_BORDER = QColor("#CBD5E1")
_WHITE = QColor("#FFFFFF")


def _resolve_ui_font_family() -> str:
    try:
        from gui.fluent_theme import get_global_ui_font_family
        return get_global_ui_font_family()
    except Exception:
        return "Microsoft YaHei UI"


def _qt_align(name: str) -> int:
    if hasattr(Qt, "AlignmentFlag") and hasattr(Qt.AlignmentFlag, name):
        return getattr(Qt.AlignmentFlag, name)
    return getattr(Qt, name, 0)


def _safe_aa(p: QPainter) -> None:
    if hasattr(p, "setRenderHint"):
        if hasattr(QPainter, "Antialiasing"):
            p.setRenderHint(QPainter.Antialiasing, True)
        if hasattr(QPainter, "TextAntialiasing"):
            p.setRenderHint(QPainter.TextAntialiasing, True)


def _safe_call(obj: Any, method: str, *args) -> None:
    fn = getattr(obj, method, None)
    if callable(fn):
        fn(*args)


def _make_hidpi_canvas(width: int, height: int, fill_color: QColor = _WHITE) -> Tuple[QPixmap, QPainter]:
    """Create a 2x supersampled QPixmap + QPainter (gracefully degrades on headless test stubs)."""
    dpr = 2.0
    pix = QPixmap(int(width * dpr), int(height * dpr))
    if hasattr(pix, "setDevicePixelRatio"):
        pix.setDevicePixelRatio(dpr)
    else:
        pix = QPixmap(int(width), int(height))
    pix.fill(fill_color)
    p = QPainter(pix)
    _safe_aa(p)
    return pix, p


def _make_centerline_pen(width: float = 0.65, color: QColor = _INK) -> QPen:
    """Authentic GB/T 17450 long-dash-dot centerline pen."""
    pen = QPen(color, width)
    if hasattr(pen, "setDashPattern"):
        pen.setDashPattern([11.0, 3.0, 2.0, 3.0])
    else:
        pen = QPen(color, width, Qt.DashDotLine)
    return pen


def _make_hidden_pen(width: float = 0.70, color: QColor = _INK_MID) -> QPen:
    """Authentic GB/T 17450 hidden-edge dashed pen."""
    pen = QPen(color, width)
    if hasattr(pen, "setDashPattern"):
        pen.setDashPattern([4.5, 2.5])
    else:
        pen = QPen(color, width, Qt.DashLine)
    return pen


def _draw_filled_arrow(
    p: QPainter,
    tip_x: float,
    tip_y: float,
    dx: float,
    dy: float,
    length: float = 8.0,
    width: float = 2.2,
) -> None:
    """Draw a slender GB/T 4458.4 closed filled arrowhead (~16 deg, ~3.5:1 ratio)."""
    mag = math.hypot(dx, dy)
    if mag < 1e-6:
        return
    ux, uy = dx / mag, dy / mag
    px, py = -uy, ux
    # Enforce slender CAD proportion (never chunky cartoon triangles)
    eff_w = min(width, length / 3.2)
    bx = tip_x - ux * length
    by = tip_y - uy * length
    hw = eff_w * 0.5
    poly = QPolygonF(
        [
            QPointF(tip_x, tip_y),
            QPointF(bx + px * hw, by + py * hw),
            QPointF(bx - px * hw, by - py * hw),
        ]
    )
    _safe_call(p, "save")
    p.setPen(QPen(_INK_PURE, 0.4))
    p.setBrush(QBrush(_INK_PURE))
    p.drawPolygon(poly)
    _safe_call(p, "restore")


def _draw_oblique_tick(
    p: QPainter,
    cx: float,
    cy: float,
    length: float = 6.5,
) -> None:
    """Draw a crisp GB/T 45-degree oblique slash tick centered at (cx, cy)."""
    r = length * 0.5 * 0.7071
    _safe_call(p, "save")
    p.setPen(QPen(_INK_PURE, 1.35))
    p.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))
    _safe_call(p, "restore")


def _create_toolbar_action_icon(kind: str, size: int = 16) -> QIcon:
    """Create crisp technical CAD hairline vector icon for toolbar actions."""
    pix, p = _make_hidpi_canvas(size, size, QColor(0, 0, 0, 0))
    s = float(size)
    pen = QPen(QColor("#334155"), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen_thin = QPen(QColor("#334155"), 1.5)
    pen_thin.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen_thin.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if kind == "open":
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(s * 0.14, s * 0.26),
                    QPointF(s * 0.42, s * 0.26),
                    QPointF(s * 0.50, s * 0.36),
                    QPointF(s * 0.86, s * 0.36),
                    QPointF(s * 0.86, s * 0.78),
                    QPointF(s * 0.14, s * 0.78),
                ]
            )
        )
    elif kind == "folder":
        p.drawRect(QRectF(s * 0.14, s * 0.30, s * 0.72, s * 0.48))
        p.drawLine(QPointF(s * 0.14, s * 0.44), QPointF(s * 0.86, s * 0.44))
    elif kind == "undo":
        p.drawLine(QPointF(s * 0.26, s * 0.42), QPointF(s * 0.68, s * 0.42))
        p.drawLine(QPointF(s * 0.68, s * 0.42), QPointF(s * 0.76, s * 0.58))
        p.drawLine(QPointF(s * 0.76, s * 0.58), QPointF(s * 0.62, s * 0.74))
        p.drawLine(QPointF(s * 0.40, s * 0.28), QPointF(s * 0.24, s * 0.42))
        p.drawLine(QPointF(s * 0.40, s * 0.56), QPointF(s * 0.24, s * 0.42))
    elif kind == "redo":
        p.drawLine(QPointF(s * 0.74, s * 0.42), QPointF(s * 0.32, s * 0.42))
        p.drawLine(QPointF(s * 0.32, s * 0.42), QPointF(s * 0.24, s * 0.58))
        p.drawLine(QPointF(s * 0.24, s * 0.58), QPointF(s * 0.38, s * 0.74))
        p.drawLine(QPointF(s * 0.60, s * 0.28), QPointF(s * 0.76, s * 0.42))
        p.drawLine(QPointF(s * 0.60, s * 0.56), QPointF(s * 0.76, s * 0.42))
    elif kind == "autodim":
        p.setPen(pen_thin)
        p.drawLine(QPointF(s * 0.16, s * 0.22), QPointF(s * 0.16, s * 0.78))
        p.drawLine(QPointF(s * 0.84, s * 0.22), QPointF(s * 0.84, s * 0.78))
        p.drawLine(QPointF(s * 0.17, s * 0.50), QPointF(s * 0.83, s * 0.50))
        _draw_filled_arrow(p, s * 0.17, s * 0.50, -1, 0, 4.2, 1.8)
        _draw_filled_arrow(p, s * 0.83, s * 0.50, 1, 0, 4.2, 1.8)
    elif kind == "cleardim":
        p.drawLine(QPointF(s * 0.24, s * 0.24), QPointF(s * 0.76, s * 0.76))
        p.drawLine(QPointF(s * 0.76, s * 0.24), QPointF(s * 0.24, s * 0.76))
    elif kind == "section":
        p.drawLine(QPointF(s * 0.50, s * 0.14), QPointF(s * 0.50, s * 0.86))
        p.drawLine(QPointF(s * 0.50, s * 0.24), QPointF(s * 0.76, s * 0.24))
        p.drawLine(QPointF(s * 0.50, s * 0.76), QPointF(s * 0.76, s * 0.76))
    elif kind == "detail":
        p.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.46, s * 0.46))
        p.drawLine(QPointF(s * 0.57, s * 0.57), QPointF(s * 0.84, s * 0.84))
    elif kind == "grid":
        p.setPen(pen_thin)
        for t in (0.28, 0.50, 0.72):
            p.drawLine(QPointF(s * t, s * 0.16), QPointF(s * t, s * 0.84))
            p.drawLine(QPointF(s * 0.16, s * t), QPointF(s * 0.84, s * t))
    elif kind == "snap":
        p.drawLine(QPointF(s * 0.22, s * 0.76), QPointF(s * 0.22, s * 0.24))
        p.drawLine(QPointF(s * 0.22, s * 0.76), QPointF(s * 0.76, s * 0.76))
        p.drawRect(QRectF(s * 0.22, s * 0.56, s * 0.20, s * 0.20))
    elif kind == "view3d":
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(s * 0.50, s * 0.14),
                    QPointF(s * 0.84, s * 0.34),
                    QPointF(s * 0.84, s * 0.68),
                    QPointF(s * 0.50, s * 0.86),
                    QPointF(s * 0.16, s * 0.68),
                    QPointF(s * 0.16, s * 0.34),
                ]
            )
        )
        p.drawLine(QPointF(s * 0.50, s * 0.50), QPointF(s * 0.50, s * 0.86))
        p.drawLine(QPointF(s * 0.50, s * 0.50), QPointF(s * 0.16, s * 0.34))
        p.drawLine(QPointF(s * 0.50, s * 0.50), QPointF(s * 0.84, s * 0.34))
    elif kind == "fit":
        p.drawRect(QRectF(s * 0.28, s * 0.28, s * 0.44, s * 0.44))
        for cx, cy, dx, dy in [
            (0.14, 0.14, 0.14, 0.0), (0.14, 0.14, 0.0, 0.14),
            (0.86, 0.14, -0.14, 0.0), (0.86, 0.14, 0.0, 0.14),
            (0.14, 0.86, 0.14, 0.0), (0.14, 0.86, 0.0, -0.14),
            (0.86, 0.86, -0.14, 0.0), (0.86, 0.86, 0.0, -0.14),
        ]:
            p.drawLine(QPointF(s * cx, s * cy), QPointF(s * (cx + dx), s * (cy + dy)))
    elif kind == "export_dxf":
        p.drawLine(QPointF(s * 0.50, s * 0.18), QPointF(s * 0.50, s * 0.64))
        p.drawLine(QPointF(s * 0.32, s * 0.48), QPointF(s * 0.50, s * 0.66))
        p.drawLine(QPointF(s * 0.68, s * 0.48), QPointF(s * 0.50, s * 0.66))
        p.drawLine(QPointF(s * 0.18, s * 0.80), QPointF(s * 0.82, s * 0.80))
    else:
        p.drawRect(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))

    p.end()
    return QIcon(pix)


def _create_color_swatch_icon(hex_color: str) -> QIcon:
    pix = QPixmap(14, 14)
    pix.fill(QColor(hex_color))
    p = QPainter(pix)
    p.setPen(QPen(QColor("#334155"), 1.0))
    p.drawRect(0, 0, 13, 13)
    p.end()
    return QIcon(pix)


def _unpack_attdef_item(item: Any, lang: str = "zh_CN") -> Tuple[str, str, str]:
    if isinstance(item, dict):
        tag = str(item.get("tag", ""))
        prompt = str(item.get("prompt_zh" if lang == "zh_CN" else "prompt_en", item.get("prompt", tag)))
        default_val = str(item.get("default", ""))
        return tag, prompt, default_val
    if isinstance(item, (list, tuple)):
        if len(item) >= 3:
            return str(item[0]), str(item[1]), str(item[2])
        if len(item) == 2:
            return str(item[0]), str(item[1]), ""
        if len(item) == 1:
            return str(item[0]), str(item[0]), ""
    return str(item), str(item), ""


def _create_frame_module_mini_icon(module_code: str, width: int = 56, height: int = 30) -> QPixmap:
    """Authentic CAD vector drafting-sheet module location thumbnail (fine linework, zero solid blobs)."""
    pix, p = _make_hidpi_canvas(width, height, _WHITE)
    w, h = float(width), float(height)

    # Paper trim + inner GB/T frame
    p.setPen(QPen(_BORDER, 0.7))
    p.drawRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0))
    p.setPen(QPen(_INK_MID, 0.7))
    p.drawRect(QRectF(6.5, 3.0, w - 9.5, h - 6.0))

    # Draw authentic technical table/linework for the highlighted module
    p.setPen(QPen(_INK_PURE, 1.0))
    p.setBrush(Qt.NoBrush)
    if module_code == "TITLE":
        r = QRectF(w - 23.0, h - 10.5, 20.0, 7.5)
        p.drawRect(r)
        p.setPen(QPen(_INK_PURE, 0.6))
        p.drawLine(QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y()))
        p.drawLine(QPointF(r.left() + 8.0, r.top()), QPointF(r.left() + 8.0, r.bottom()))
        p.drawLine(QPointF(r.left() + 14.0, r.top()), QPointF(r.left() + 14.0, r.bottom()))
    elif module_code == "REV":
        r = QRectF(w - 36.0, h - 9.0, 12.0, 6.0)
        p.drawRect(r)
        p.setPen(QPen(_INK_PURE, 0.55))
        p.drawLine(QPointF(r.left(), r.center().y()), QPointF(r.right(), r.center().y()))
        p.drawLine(QPointF(r.left() + 4.0, r.top()), QPointF(r.left() + 4.0, r.bottom()))
        p.drawLine(QPointF(r.left() + 8.0, r.top()), QPointF(r.left() + 8.0, r.bottom()))
    elif module_code == "SIGN":
        r = QRectF(1.8, h - 17.0, 3.6, 14.0)
        p.drawRect(r)
        p.setPen(QPen(_INK_PURE, 0.55))
        for k in range(1, 4):
            yy = r.top() + r.height() * k / 4.0
            p.drawLine(QPointF(r.left(), yy), QPointF(r.right(), yy))
    elif module_code == "TECH":
        p.setPen(QPen(_INK_PURE, 0.85))
        for k in range(3):
            y = h - 17.0 + k * 2.8
            p.drawLine(QPointF(w - 22.0, y), QPointF(w - (6.0 + k * 2.5), y))
    elif module_code == "BOM":
        r = QRectF(w - 23.0, h - 18.0, 20.0, 7.5)
        p.drawRect(r)
        p.setPen(QPen(_INK_PURE, 0.55))
        p.drawLine(QPointF(r.left(), r.top() + 2.5), QPointF(r.right(), r.top() + 2.5))
        p.drawLine(QPointF(r.left(), r.top() + 5.0), QPointF(r.right(), r.top() + 5.0))
        p.drawLine(QPointF(r.left() + 5.0, r.top()), QPointF(r.left() + 5.0, r.bottom()))
    elif module_code == "CENTER":
        p.setPen(QPen(_INK_PURE, 1.2))
        mx = 6.5 + (w - 9.5) * 0.5
        my = h * 0.5
        p.drawLine(QPointF(mx, 1.5), QPointF(mx, 6.0))
        p.drawLine(QPointF(mx, h - 6.0), QPointF(mx, h - 1.5))
        p.drawLine(QPointF(4.5, my), QPointF(9.5, my))
        p.drawLine(QPointF(w - 6.0, my), QPointF(w - 1.5, my))

    p.end()
    return pix


def _create_dimension_schematic_pixmap(
    terminator_style: str = "ARROW",
    text_height_mm: float = 4.8,
    arrow_length_mm: float = 3.5,
    arrow_width_mm: float = 1.15,
    ext_line_mode: str = "FROM_FEATURE",
    ext_line_offset_mm: float = 1.0,
    ext_line_extend_mm: float = 2.0,
    dim_base_offset_mm: float = 10.0,
    dim_track_step_mm: float = 8.0,
    centerline_overshoot_mm: float = 3.5,
    lang: str = "zh_CN",
    width: int = 336,
    height: int = 225,
) -> QPixmap:
    """Authentic GB/T 4458.4 mechanical CAD vector dimension schematic (stepped shaft + internal bore)."""
    pix, p = _make_hidpi_canvas(width, height, _WHITE)
    w, h = float(width), float(height)

    p.setPen(QPen(_BORDER, 0.75))
    p.setBrush(_WHITE)
    p.drawRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0))

    # Scaled technical parameters (slender CAD proportions)
    arr_len = max(5.5, min(12.5, float(arrow_length_mm) * 2.3))
    arr_wid = max(1.6, min(3.8, float(arrow_width_mm) * 2.0))
    ext_gap = max(1.0, min(6.5, float(ext_line_offset_mm) * 2.0))
    ext_ov = max(2.0, min(9.0, float(ext_line_extend_mm) * 2.0))
    base_off = max(15.0, min(30.0, float(dim_base_offset_mm) * 2.0))
    step_off = max(15.0, min(26.0, float(dim_track_step_mm) * 2.1))
    cl_ov = max(5.0, min(15.0, float(centerline_overshoot_mm) * 2.2))
    txt_pt = max(7, min(11, int(round(float(text_height_mm) * 1.85))))

    term = str(terminator_style or "ARROW").strip().upper()
    is_oblique = term == "OBLIQUE"
    is_fixed_ext = str(ext_line_mode or "FROM_FEATURE").strip().upper() == "FIXED_LENGTH"

    # Authentic stepped bearing shaft with internal through-bore (dashed) + flange cross-hole
    px0 = 40.0
    px_step = 132.0
    px1 = 228.0
    py_mid = h * 0.62
    r_small = 21.0
    r_large = 36.0
    r_bore = 9.0
    ch = 5.5

    # 1. Hidden internal axial bore (fine CAD dashed lines)
    p.setPen(_make_hidden_pen(0.65, _INK_MID))
    p.drawLine(QPointF(px0, py_mid - r_bore), QPointF(px1, py_mid - r_bore))
    p.drawLine(QPointF(px0, py_mid + r_bore), QPointF(px1, py_mid + r_bore))

    # 2. Stepped part outer contour (authentic 1.35px thick solid black)
    part_poly = QPolygonF(
        [
            QPointF(px0 + ch, py_mid - r_small),
            QPointF(px_step, py_mid - r_small),
            QPointF(px_step, py_mid - r_large),
            QPointF(px1, py_mid - r_large),
            QPointF(px1, py_mid + r_large),
            QPointF(px_step, py_mid + r_large),
            QPointF(px_step, py_mid + r_small),
            QPointF(px0 + ch, py_mid + r_small),
            QPointF(px0, py_mid + r_small - ch),
            QPointF(px0, py_mid - r_small + ch),
        ]
    )
    p.setPen(QPen(_INK_PURE, 1.35))
    p.setBrush(Qt.NoBrush)
    p.drawPolygon(part_poly)
    # Shoulder vertical seam + chamfer edge
    p.drawLine(QPointF(px_step, py_mid - r_small), QPointF(px_step, py_mid + r_small))
    p.drawLine(QPointF(px0 + ch, py_mid - r_small), QPointF(px0 + ch, py_mid + r_small))

    # Radial oil/pin hole on flange
    hx = (px_step + px1) * 0.5
    hr = 10.5
    p.setPen(QPen(_INK_PURE, 1.25))
    p.drawEllipse(QPointF(hx, py_mid), hr, hr)

    # 3. Authentic GB/T long-dash-dot centerlines
    p.setPen(_make_centerline_pen(0.65, _INK))
    p.drawLine(QPointF(px0 - cl_ov, py_mid), QPointF(px1 + cl_ov, py_mid))
    p.drawLine(QPointF(hx, py_mid - hr - cl_ov * 0.55), QPointF(hx, py_mid + hr + cl_ov * 0.55))

    # 4. Crisp 0.70px hairline dimension & extension lines
    pen_dim = QPen(_INK_PURE, 0.70)
    dim_font = QFont(_resolve_ui_font_family(), txt_pt)
    p.setFont(dim_font)

    def draw_h_dim(x_a: float, x_b: float, y_feat_a: float, y_feat_b: float, y_dim: float, label: str) -> None:
        p.setPen(pen_dim)
        ya0 = (y_dim + 11.0) if is_fixed_ext else (y_feat_a - ext_gap)
        yb0 = (y_dim + 11.0) if is_fixed_ext else (y_feat_b - ext_gap)
        p.drawLine(QPointF(x_a, ya0), QPointF(x_a, y_dim - ext_ov))
        p.drawLine(QPointF(x_b, yb0), QPointF(x_b, y_dim - ext_ov))
        over = 3.0 if is_oblique else 0.0
        p.drawLine(QPointF(x_a - over, y_dim), QPointF(x_b + over, y_dim))
        if is_oblique:
            _draw_oblique_tick(p, x_a, y_dim, max(5.5, arr_len * 0.8))
            _draw_oblique_tick(p, x_b, y_dim, max(5.5, arr_len * 0.8))
        else:
            _draw_filled_arrow(p, x_a, y_dim, -1.0, 0.0, arr_len, arr_wid)
            _draw_filled_arrow(p, x_b, y_dim, 1.0, 0.0, arr_len, arr_wid)
        p.setPen(QPen(_INK_PURE, 0.8))
        p.drawText(
            QRectF(x_a, y_dim - txt_pt * 1.65 - 1.5, x_b - x_a, txt_pt * 1.55),
            _qt_align("AlignHCenter") | _qt_align("AlignBottom"),
            label,
        )

    y_track1 = py_mid - r_large - base_off
    y_track2 = y_track1 - step_off
    y_track2 = max(22.0, y_track2)
    if y_track1 - y_track2 < 15.0:
        y_track1 = y_track2 + 17.0

    draw_h_dim(px0, px_step, py_mid - r_small, py_mid - r_large, y_track1, "45")
    draw_h_dim(px0, px1, py_mid - r_small, py_mid - r_large, y_track2, "120")

    # Right vertical diameter dimension: Φ48
    x_vdim = px1 + max(24.0, min(40.0, base_off * 1.25))
    y_top = py_mid - r_large
    y_bot = py_mid + r_large
    p.setPen(pen_dim)
    x_start = (x_vdim - 11.0) if is_fixed_ext else (px1 + ext_gap)
    p.drawLine(QPointF(x_start, y_top), QPointF(x_vdim + ext_ov, y_top))
    p.drawLine(QPointF(x_start, y_bot), QPointF(x_vdim + ext_ov, y_bot))
    over_v = 3.0 if is_oblique else 0.0
    p.drawLine(QPointF(x_vdim, y_top - over_v), QPointF(x_vdim, y_bot + over_v))
    if is_oblique:
        _draw_oblique_tick(p, x_vdim, y_top, max(5.5, arr_len * 0.8))
        _draw_oblique_tick(p, x_vdim, y_bot, max(5.5, arr_len * 0.8))
    else:
        _draw_filled_arrow(p, x_vdim, y_top, 0.0, -1.0, arr_len, arr_wid)
        _draw_filled_arrow(p, x_vdim, y_bot, 0.0, 1.0, arr_len, arr_wid)

    _safe_call(p, "save")
    _safe_call(p, "translate", x_vdim - 3.0, py_mid)
    _safe_call(p, "rotate", -90.0)
    p.setPen(QPen(_INK_PURE, 0.8))
    p.drawText(
        QRectF(-34.0, -txt_pt * 1.5, 68.0, txt_pt * 1.5),
        _qt_align("AlignHCenter") | _qt_align("AlignBottom"),
        "Φ48",
    )
    _safe_call(p, "restore")

    # Bottom-left chamfer leader: 2×45°
    ch_tip_x = px0 + ch * 0.5
    ch_tip_y = py_mid + r_small - ch * 0.5
    ch_knee_x = px0 + 17.0
    ch_knee_y = py_mid + r_small + 21.0
    p.setPen(pen_dim)
    p.drawLine(QPointF(ch_tip_x, ch_tip_y), QPointF(ch_knee_x, ch_knee_y))
    p.drawLine(QPointF(ch_knee_x, ch_knee_y), QPointF(ch_knee_x + 38.0, ch_knee_y))
    _draw_filled_arrow(
        p, ch_tip_x, ch_tip_y, ch_tip_x - ch_knee_x, ch_tip_y - ch_knee_y,
        min(7.0, arr_len), min(2.0, arr_wid),
    )
    p.setFont(QFont(_resolve_ui_font_family(), max(7, txt_pt - 1)))
    p.drawText(
        QRectF(ch_knee_x + 2.0, ch_knee_y - 14.0, 42.0, 13.0),
        _qt_align("AlignLeft") | _qt_align("AlignBottom"),
        "2×45°",
    )

    # Bottom-right hole diameter leader: Φ16
    hl_tip_x = hx + hr * 0.7071
    hl_tip_y = py_mid + hr * 0.7071
    hl_knee_x = hx + 22.0
    hl_knee_y = py_mid + r_large + 14.0
    p.setPen(pen_dim)
    p.drawLine(QPointF(hl_tip_x, hl_tip_y), QPointF(hl_knee_x, hl_knee_y))
    p.drawLine(QPointF(hl_knee_x, hl_knee_y), QPointF(hl_knee_x + 28.0, hl_knee_y))
    _draw_filled_arrow(
        p, hl_tip_x, hl_tip_y, hl_tip_x - hl_knee_x, hl_tip_y - hl_knee_y,
        min(6.5, arr_len), min(1.9, arr_wid),
    )
    p.drawText(
        QRectF(hl_knee_x + 2.0, hl_knee_y - 14.0, 32.0, 13.0),
        _qt_align("AlignLeft") | _qt_align("AlignBottom"),
        "Φ16",
    )

    p.end()
    return pix


class DimensionPreviewWidget(QLabel):
    """Live authentic CAD vector GB/T dimension schematic preview widget."""

    def __init__(self, width: int = 336, height: int = 225, lang: str = "zh_CN", parent=None):
        super().__init__(parent)
        self._w = int(width)
        self._h = int(height)
        self.lang = lang
        if hasattr(self, "setAlignment"):
            self.setAlignment(_qt_align("AlignCenter"))
        if hasattr(self, "setMinimumSize"):
            self.setMinimumSize(min(320, self._w), min(210, self._h))
        self.update_preview()

    def update_preview(
        self,
        terminator_style: str = "ARROW",
        text_height_mm: float = 4.8,
        arrow_length_mm: float = 3.5,
        arrow_width_mm: float = 1.15,
        ext_line_mode: str = "FROM_FEATURE",
        ext_line_offset_mm: float = 1.0,
        ext_line_extend_mm: float = 2.0,
        dim_base_offset_mm: float = 10.0,
        dim_track_step_mm: float = 8.0,
        centerline_overshoot_mm: float = 3.5,
        lang: Optional[str] = None,
    ) -> None:
        if lang:
            self.lang = lang
        pix = _create_dimension_schematic_pixmap(
            terminator_style=terminator_style,
            text_height_mm=text_height_mm,
            arrow_length_mm=arrow_length_mm,
            arrow_width_mm=arrow_width_mm,
            ext_line_mode=ext_line_mode,
            ext_line_offset_mm=ext_line_offset_mm,
            ext_line_extend_mm=ext_line_extend_mm,
            dim_base_offset_mm=dim_base_offset_mm,
            dim_track_step_mm=dim_track_step_mm,
            centerline_overshoot_mm=centerline_overshoot_mm,
            lang=self.lang,
            width=self._w,
            height=self._h,
        )
        if hasattr(self, "setPixmap"):
            self.setPixmap(pix)


def _create_frame_template_preview_pixmap(
    paper_format: str = "A3",
    paper_w: float = 420.0,
    paper_h: float = 297.0,
    margin_left: float = 25.0,
    margin_other: float = 10.0,
    show_title: bool = True,
    show_rev: bool = True,
    show_sign: bool = True,
    show_tech: bool = True,
    width: int = 342,
    height: int = 240,
    show_bom: bool = True,
    show_centering: bool = True,
    roughness_ra: str = "6.3",
    lang: str = "zh_CN",
) -> QPixmap:
    """Authentic GB/T 14689 engineering sheet layout vector with realistic 3-view flange shaft projection."""
    pix, p = _make_hidpi_canvas(width, height, _WHITE)
    cw, ch = float(width), float(height)

    p.setPen(QPen(_BORDER, 0.75))
    p.setBrush(_WHITE)
    p.drawRect(QRectF(0.5, 0.5, cw - 1.0, ch - 1.0))

    pw = max(100.0, float(paper_w))
    ph = max(100.0, float(paper_h))
    pad = 12.0
    scale = min((cw - 2 * pad) / pw, (ch - 2 * pad) / ph)
    sw = pw * scale
    sh = ph * scale
    sx = (cw - sw) * 0.5
    sy = (ch - sh) * 0.5

    # Outer paper trim border (fine 0.65px hairline)
    p.setPen(QPen(_INK_MID, 0.65))
    p.setBrush(_WHITE)
    p.drawRect(QRectF(sx, sy, sw, sh))

    # Inner drawing frame (authentic 1.25px thick solid black)
    ml = max(4.0, float(margin_left) * scale)
    mo = max(3.0, float(margin_other) * scale)
    fx = sx + ml
    fy = sy + mo
    fw = max(20.0, sw - ml - mo)
    fh = max(20.0, sh - 2 * mo)
    p.setPen(QPen(_INK_PURE, 1.25))
    p.setBrush(Qt.NoBrush)
    p.drawRect(QRectF(fx, fy, fw, fh))

    # Centering marks (GB/T 14689)
    if show_centering:
        p.setPen(QPen(_INK_PURE, 1.0))
        tick = 4.5
        mx = fx + fw * 0.5
        my = fy + fh * 0.5
        p.drawLine(QPointF(mx, fy - 1.8), QPointF(mx, fy + tick))
        p.drawLine(QPointF(mx, fy + fh - tick), QPointF(mx, fy + fh + 1.8))
        p.drawLine(QPointF(fx - 1.8, my), QPointF(fx + tick, my))
        p.drawLine(QPointF(fx + fw - tick, my), QPointF(fx + fw + 1.8, my))

    is_zh = str(lang) != "en_US"
    f_tiny = QFont(_resolve_ui_font_family(), 6)
    p.setFont(f_tiny)

    # Countersign box on left binding margin
    if show_sign:
        sign_w = max(5.0, min(ml - 2.5, 10.0))
        sign_h = min(fh * 0.48, 76.0)
        sign_x = sx + max(1.5, (ml - sign_w) * 0.5)
        sign_y = fy + fh - sign_h
        p.setPen(QPen(_INK_PURE, 0.75))
        p.drawRect(QRectF(sign_x, sign_y, sign_w, sign_h))
        p.setPen(QPen(_INK, 0.5))
        for k in range(1, 6):
            yy = sign_y + sign_h * k / 6.0
            p.drawLine(QPointF(sign_x, yy), QPointF(sign_x + sign_w, yy))

    # Title block (authentic GB/T 10609.1 multi-cell grid, bottom-right)
    tb_w = min(fw * 0.44, max(80.0, 180.0 * scale))
    tb_h = min(fh * 0.24, max(28.0, 56.0 * scale))
    tb_x = fx + fw - tb_w
    tb_y = fy + fh - tb_h
    if show_title:
        p.setPen(QPen(_INK_PURE, 1.0))
        p.drawRect(QRectF(tb_x, tb_y, tb_w, tb_h))
        p.setPen(QPen(_INK, 0.55))
        # Horizontal dividers
        for frac in (0.33, 0.66):
            p.drawLine(QPointF(tb_x, tb_y + tb_h * frac), QPointF(tb_x + tb_w * 0.52, tb_y + tb_h * frac))
        p.drawLine(QPointF(tb_x + tb_w * 0.52, tb_y + tb_h * 0.55), QPointF(tb_x + tb_w, tb_y + tb_h * 0.55))
        # Vertical dividers
        for frac in (0.16, 0.34, 0.52, 0.78):
            p.drawLine(QPointF(tb_x + tb_w * frac, tb_y), QPointF(tb_x + tb_w * frac, tb_y + tb_h))
        p.setPen(QPen(_INK_PURE, 0.8))
        p.drawText(
            QRectF(tb_x + tb_w * 0.52, tb_y, tb_w * 0.48, tb_h * 0.55),
            _qt_align("AlignCenter"),
            "标题栏" if is_zh else "Title",
        )

    # BOM table directly above Title Block
    bom_h = tb_h * 0.78 if show_bom else 0.0
    bom_y = tb_y - bom_h
    if show_bom and show_title:
        p.setPen(QPen(_INK_PURE, 0.85))
        p.drawRect(QRectF(tb_x, bom_y, tb_w, bom_h))
        p.setPen(QPen(_INK, 0.5))
        for k in range(1, 3):
            yy = bom_y + bom_h * k / 3.0
            p.drawLine(QPointF(tb_x, yy), QPointF(tb_x + tb_w, yy))
        for frac in (0.14, 0.42, 0.72):
            p.drawLine(QPointF(tb_x + tb_w * frac, bom_y), QPointF(tb_x + tb_w * frac, bom_y + bom_h))
        p.drawText(
            QRectF(tb_x, bom_y, tb_w, bom_h),
            _qt_align("AlignCenter"),
            "明细表" if is_zh else "BOM",
        )

    # Revision table to the left of Title Block
    if show_rev and show_title:
        rev_w = min(fw * 0.24, 54.0)
        rev_h = tb_h * 0.58
        rev_x = tb_x - rev_w - 4.0
        rev_y = fy + fh - rev_h
        if rev_x > fx + 6.0:
            p.setPen(QPen(_INK_PURE, 0.8))
            p.drawRect(QRectF(rev_x, rev_y, rev_w, rev_h))
            p.setPen(QPen(_INK, 0.5))
            p.drawLine(QPointF(rev_x, rev_y + rev_h * 0.5), QPointF(rev_x + rev_w, rev_y + rev_h * 0.5))
            for frac in (0.25, 0.55, 0.80):
                p.drawLine(QPointF(rev_x + rev_w * frac, rev_y), QPointF(rev_x + rev_w * frac, rev_y + rev_h))
            p.drawText(
                QRectF(rev_x, rev_y, rev_w, rev_h),
                _qt_align("AlignCenter"),
                "修改栏" if is_zh else "Rev",
            )

    # Tech notes block above BOM/Title
    if show_tech:
        tn_w = min(tb_w, 72.0)
        tn_h = 21.0
        tn_x = tb_x
        tn_y = (bom_y if (show_bom and show_title) else tb_y) - tn_h - 6.0
        if tn_y > fy + 24.0:
            p.setPen(QPen(_INK_PURE, 0.7))
            p.drawText(
                QRectF(tn_x + 1.0, tn_y, tn_w - 2.0, 10.0),
                _qt_align("AlignLeft") | _qt_align("AlignVCenter"),
                "技术要求" if is_zh else "Notes",
            )
            p.setPen(QPen(_INK_MID, 0.55))
            p.drawLine(QPointF(tn_x + 2.0, tn_y + 12.5), QPointF(tn_x + tn_w - 6.0, tn_y + 12.5))
            p.drawLine(QPointF(tn_x + 2.0, tn_y + 16.0), QPointF(tn_x + tn_w - 14.0, tn_y + 16.0))
            p.drawLine(QPointF(tn_x + 2.0, tn_y + 19.5), QPointF(tn_x + tn_w - 20.0, tn_y + 19.5))

    # Top-right general roughness symbol ("其余 6.3") — exact GB/T 131 geometry
    if str(roughness_ra or "").strip():
        rx = fx + fw - 44.0
        ry = fy + 20.0
        p.setPen(QPen(_INK_PURE, 0.75))
        p.drawText(QPointF(rx, ry), "其余" if is_zh else "All")
        vx = rx + 20.0
        # 60 deg equilateral triangle + extended right leg
        p.drawLine(QPointF(vx + 3.0, ry), QPointF(vx, ry - 5.2))
        p.drawLine(QPointF(vx + 3.0, ry), QPointF(vx + 8.5, ry - 9.6))
        p.drawLine(QPointF(vx, ry - 5.2), QPointF(vx + 6.0, ry - 5.2))
        p.drawText(QPointF(vx + 6.0, ry - 10.5), str(roughness_ra))

    # Authentic 3-view stepped flange orthographic projection inside view area
    vx0 = fx + 14.0
    vy0 = fy + 24.0
    fw_v = min(72.0, fw * 0.28)
    fh_v = min(38.0, fh * 0.24)
    cy_f = vy0 + fh_v * 0.5

    # Front view: stepped flange shaft with dashed axial bore + centerline
    p.setPen(QPen(_INK_PURE, 0.95))
    step_x = vx0 + fw_v * 0.56
    r1 = fh_v * 0.28
    r2 = fh_v * 0.48
    p.drawPolygon(
        QPolygonF(
            [
                QPointF(vx0, cy_f - r1),
                QPointF(step_x, cy_f - r1),
                QPointF(step_x, cy_f - r2),
                QPointF(vx0 + fw_v, cy_f - r2),
                QPointF(vx0 + fw_v, cy_f + r2),
                QPointF(step_x, cy_f + r2),
                QPointF(step_x, cy_f + r1),
                QPointF(vx0, cy_f + r1),
            ]
        )
    )
    p.drawLine(QPointF(step_x, cy_f - r1), QPointF(step_x, cy_f + r1))
    p.setPen(_make_hidden_pen(0.55, _INK_MID))
    p.drawLine(QPointF(vx0, cy_f - r1 * 0.45), QPointF(vx0 + fw_v, cy_f - r1 * 0.45))
    p.drawLine(QPointF(vx0, cy_f + r1 * 0.45), QPointF(vx0 + fw_v, cy_f + r1 * 0.45))
    p.setPen(_make_centerline_pen(0.55, _INK))
    p.drawLine(QPointF(vx0 - 4.0, cy_f), QPointF(vx0 + fw_v + 4.0, cy_f))

    # Left view: concentric flange + shaft + bore + 4 bolt holes + PCD circle
    lv_r = r2
    lv_cx = vx0 + fw_v + 16.0 + lv_r
    lv_cy = cy_f
    p.setPen(QPen(_INK_PURE, 0.95))
    p.drawEllipse(QPointF(lv_cx, lv_cy), lv_r, lv_r)
    p.drawEllipse(QPointF(lv_cx, lv_cy), r1, r1)
    p.drawEllipse(QPointF(lv_cx, lv_cy), r1 * 0.45, r1 * 0.45)
    pcd_r = (lv_r + r1) * 0.5
    p.setPen(_make_centerline_pen(0.5, _INK))
    p.drawEllipse(QPointF(lv_cx, lv_cy), pcd_r, pcd_r)
    p.drawLine(QPointF(lv_cx - lv_r - 4.0, lv_cy), QPointF(lv_cx + lv_r + 4.0, lv_cy))
    p.drawLine(QPointF(lv_cx, lv_cy - lv_r - 4.0), QPointF(lv_cx, lv_cy + lv_r + 4.0))
    p.setPen(QPen(_INK_PURE, 0.7))
    for ang_deg in (45, 135, 225, 315):
        rad = math.radians(ang_deg)
        p.drawEllipse(QPointF(lv_cx + pcd_r * math.cos(rad), lv_cy + pcd_r * math.sin(rad)), 1.8, 1.8)

    # Top view: vertically aligned projection below Front view
    ty0 = cy_f + r2 + 16.0
    cy_t = ty0 + r2
    if cy_t + r2 < fy + fh - 14.0:
        p.setPen(QPen(_INK_PURE, 0.95))
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(vx0, cy_t - r1),
                    QPointF(step_x, cy_t - r1),
                    QPointF(step_x, cy_t - r2),
                    QPointF(vx0 + fw_v, cy_t - r2),
                    QPointF(vx0 + fw_v, cy_t + r2),
                    QPointF(step_x, cy_t + r2),
                    QPointF(step_x, cy_t + r1),
                    QPointF(vx0, cy_t + r1),
                ]
            )
        )
        p.drawLine(QPointF(step_x, cy_t - r1), QPointF(step_x, cy_t + r1))
        p.setPen(_make_centerline_pen(0.55, _INK))
        p.drawLine(QPointF(vx0 - 4.0, cy_t), QPointF(vx0 + fw_v + 4.0, cy_t))

    # Minimal paper format label in top-left inside border
    p.setPen(QPen(_INK_PURE, 0.8))
    p.setFont(QFont(_resolve_ui_font_family(), 6))
    p.drawText(QPointF(fx + 5.0, fy + 10.0), f"{paper_format}  {int(round(pw))}×{int(round(ph))}")

    p.end()
    return pix


class FramePreviewWidget(QLabel):
    """Live authentic CAD vector GB/T sheet layout preview widget."""

    def __init__(self, width: int = 342, height: int = 240, lang: str = "zh_CN", parent=None):
        super().__init__(parent)
        self._w = int(width)
        self._h = int(height)
        self.lang = lang
        if hasattr(self, "setAlignment"):
            self.setAlignment(_qt_align("AlignCenter"))
        if hasattr(self, "setMinimumSize"):
            self.setMinimumSize(min(320, self._w), min(210, self._h))
        self.update_preview()

    def update_preview(
        self,
        paper_format: str = "A3",
        paper_w: float = 420.0,
        paper_h: float = 297.0,
        margin_left: float = 25.0,
        margin_other: float = 10.0,
        show_title: bool = True,
        show_rev: bool = True,
        show_sign: bool = True,
        show_tech: bool = True,
        show_bom: bool = True,
        show_centering: bool = True,
        roughness_ra: str = "6.3",
        lang: Optional[str] = None,
    ) -> None:
        if lang:
            self.lang = lang
        pix = _create_frame_template_preview_pixmap(
            paper_format=paper_format,
            paper_w=paper_w,
            paper_h=paper_h,
            margin_left=margin_left,
            margin_other=margin_other,
            show_title=show_title,
            show_rev=show_rev,
            show_sign=show_sign,
            show_tech=show_tech,
            width=self._w,
            height=self._h,
            show_bom=show_bom,
            show_centering=show_centering,
            roughness_ra=roughness_ra,
            lang=self.lang,
        )
        if hasattr(self, "setPixmap"):
            self.setPixmap(pix)


def _create_layer_swatch_pixmap(
    hex_color: str = "#111111",
    linetype: str = "Continuous",
    lineweight_100th_mm: int = 35,
    visible: bool = True,
    width: int = 110,
    height: int = 24,
) -> QPixmap:
    """CAD layer linetype and lineweight swatch on clean white background."""
    pix, p = _make_hidpi_canvas(width, height, _WHITE if visible else QColor("#F4F6FA"))
    w, h = float(width), float(height)

    p.setPen(QPen(_BORDER, 0.75))
    p.drawRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0))

    lt = str(linetype or "Continuous").upper()
    lw = max(0.8, min(3.2, float(lineweight_100th_mm) / 20.0))
    col = QColor(hex_color if visible else "#94A3B8")
    pen = QPen(col, lw)
    if hasattr(pen, "setDashPattern"):
        if "DASHED" in lt or "HIDDEN" in lt:
            pen.setDashPattern([5.0, 2.5])
        elif "CENTER" in lt or "DASHDOT" in lt:
            pen.setDashPattern([10.0, 2.5, 2.0, 2.5])
        elif "PHANTOM" in lt:
            pen.setDashPattern([10.0, 2.0, 2.0, 2.0, 2.0, 2.0])
        elif "DOT" in lt:
            pen.setDashPattern([1.5, 2.5])
    else:
        style = Qt.SolidLine
        if "DASHED" in lt or "HIDDEN" in lt:
            style = Qt.DashLine
        elif "CENTER" in lt or "DASHDOT" in lt:
            style = Qt.DashDotLine
        elif "PHANTOM" in lt:
            style = Qt.DashDotDotLine
        elif "DOT" in lt:
            style = Qt.DotLine
        pen = QPen(col, lw, style)

    p.setPen(pen)
    p.drawLine(QPointF(8.0, h * 0.5), QPointF(w - 8.0, h * 0.5))

    if not visible:
        p.setPen(QPen(_INK_MID, 0.9))
        p.drawLine(QPointF(w - 15.0, 5.0), QPointF(w - 6.0, h - 5.0))

    p.end()
    return pix


class LayerSwatchWidget(QLabel):
    """Live CAD layer linetype + lineweight swatch widget."""

    def __init__(
        self,
        hex_color: str = "#111111",
        linetype: str = "Continuous",
        lineweight_100th_mm: int = 35,
        visible: bool = True,
        width: int = 110,
        height: int = 24,
        parent=None,
    ):
        super().__init__(parent)
        self._w = int(width)
        self._h = int(height)
        if hasattr(self, "setAlignment"):
            self.setAlignment(_qt_align("AlignCenter"))
        self.update_swatch(hex_color, linetype, lineweight_100th_mm, visible)

    def update_swatch(
        self,
        hex_color: str = "#111111",
        linetype: str = "Continuous",
        lineweight_100th_mm: int = 35,
        visible: bool = True,
    ) -> None:
        pix = _create_layer_swatch_pixmap(
            hex_color=hex_color,
            linetype=linetype,
            lineweight_100th_mm=lineweight_100th_mm,
            visible=visible,
            width=self._w,
            height=self._h,
        )
        if hasattr(self, "setPixmap"):
            self.setPixmap(pix)


def _create_dim_symbol_preview_pixmap(kind_code: str, width: int = 76, height: int = 38) -> QPixmap:
    """Authentic 2x supersampled GB/T & ISO CAD engineering symbol vector thumbnail."""
    pix, p = _make_hidpi_canvas(width, height, _WHITE)
    w, h = float(width), float(height)

    p.setPen(QPen(_BORDER, 0.7))
    p.setBrush(_WHITE)
    p.drawRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0))

    pen_part = QPen(_INK_PURE, 1.2)
    pen_thin = QPen(_INK_PURE, 0.70)
    pen_cl = _make_centerline_pen(0.55, _INK)
    f_sm = QFont(_resolve_ui_font_family(), 6)
    p.setFont(f_sm)

    kc = str(kind_code or "").upper()

    if kc == "OVERALL":
        p.setPen(pen_part)
        p.drawRect(QRectF(12.0, 17.0, w - 24.0, 14.0))
        p.setPen(pen_thin)
        p.drawLine(QPointF(12.0, 15.5), QPointF(12.0, 5.5))
        p.drawLine(QPointF(w - 12.0, 15.5), QPointF(w - 12.0, 5.5))
        p.drawLine(QPointF(12.0, 8.5), QPointF(w - 12.0, 8.5))
        _draw_filled_arrow(p, 12.0, 8.5, -1, 0, 5.0, 1.6)
        _draw_filled_arrow(p, w - 12.0, 8.5, 1, 0, 5.0, 1.6)

    elif kc == "STEPS":
        p.setPen(pen_part)
        p.drawPolygon(
            QPolygonF(
                [
                    QPointF(10.0, 21.0),
                    QPointF(32.0, 21.0),
                    QPointF(32.0, 15.0),
                    QPointF(w - 10.0, 15.0),
                    QPointF(w - 10.0, 31.0),
                    QPointF(10.0, 31.0),
                ]
            )
        )
        p.setPen(pen_thin)
        p.drawLine(QPointF(10.0, 19.5), QPointF(10.0, 5.5))
        p.drawLine(QPointF(32.0, 13.5), QPointF(32.0, 5.5))
        p.drawLine(QPointF(10.0, 8.5), QPointF(32.0, 8.5))
        _draw_filled_arrow(p, 10.0, 8.5, -1, 0, 4.5, 1.5)
        _draw_filled_arrow(p, 32.0, 8.5, 1, 0, 4.5, 1.5)

    elif kc == "HOLE_POS":
        y0 = h * 0.65
        x1, x2 = 20.0, w - 20.0
        p.setPen(pen_part)
        p.drawEllipse(QPointF(x1, y0), 5.5, 5.5)
        p.drawEllipse(QPointF(x2, y0), 5.5, 5.5)
        p.setPen(pen_cl)
        p.drawLine(QPointF(x1 - 8.0, y0), QPointF(x2 + 8.0, y0))
        p.drawLine(QPointF(x1, y0 + 7.5), QPointF(x1, 5.5))
        p.drawLine(QPointF(x2, y0 + 7.5), QPointF(x2, 5.5))
        p.setPen(pen_thin)
        p.drawLine(QPointF(x1, 8.5), QPointF(x2, 8.5))
        _draw_filled_arrow(p, x1, 8.5, -1, 0, 4.5, 1.5)
        _draw_filled_arrow(p, x2, 8.5, 1, 0, 4.5, 1.5)

    elif kc == "HOLE_DIA":
        cx, cy, r = 22.0, h * 0.56, 8.5
        p.setPen(pen_part)
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.setPen(pen_cl)
        p.drawLine(QPointF(cx - r - 3.0, cy), QPointF(cx + r + 3.0, cy))
        p.drawLine(QPointF(cx, cy - r - 3.0), QPointF(cx, cy + r + 3.0))
        p.setPen(pen_thin)
        p.drawLine(QPointF(cx + r * 0.707, cy - r * 0.707), QPointF(39.0, 10.5))
        p.drawLine(QPointF(39.0, 10.5), QPointF(w - 7.0, 10.5))
        _draw_filled_arrow(p, cx + r * 0.707, cy - r * 0.707, -0.707, 0.707, 4.5, 1.5)
        p.drawText(QPointF(40.0, 21.0), "Φ12")

    elif kc == "RADIUS":
        p.setPen(pen_part)
        _safe_call(p, "drawArc", QRectF(8.0, 11.0, 28.0, 28.0), 0 * 16, 90 * 16)
        p.setPen(pen_thin)
        p.drawLine(QPointF(22.0, 25.0), QPointF(32.0, 15.0))
        _draw_filled_arrow(p, 32.0, 15.0, 0.707, -0.707, 4.8, 1.6)
        p.drawText(QPointF(38.0, 21.5), "R8")

    elif kc == "CHAMFER":
        p.setPen(pen_part)
        p.drawLine(QPointF(9.0, 11.0), QPointF(25.0, 11.0))
        p.drawLine(QPointF(25.0, 11.0), QPointF(34.0, 20.0))
        p.drawLine(QPointF(34.0, 20.0), QPointF(34.0, 31.0))
        p.setPen(pen_thin)
        p.drawLine(QPointF(29.5, 15.5), QPointF(40.0, 9.5))
        p.drawLine(QPointF(40.0, 9.5), QPointF(w - 6.0, 9.5))
        _draw_filled_arrow(p, 29.5, 15.5, -0.85, 0.52, 4.5, 1.5)
        p.drawText(QPointF(40.0, 20.5), "2×45°")

    elif kc == "ROUGHNESS":
        # Exact GB/T 131 material-removal roughness symbol (60 deg equilateral + 2x right leg + shelf)
        p.setPen(pen_thin)
        bx, by = 12.0, 27.0
        p.drawLine(QPointF(bx - 4.0, by), QPointF(w - 10.0, by))
        p.drawLine(QPointF(bx + 7.0, by), QPointF(bx + 2.0, by - 8.7))
        p.drawLine(QPointF(bx + 7.0, by), QPointF(bx + 17.0, by - 17.3))
        p.drawLine(QPointF(bx + 2.0, by - 8.7), QPointF(bx + 12.0, by - 8.7))
        p.drawLine(QPointF(bx + 17.0, by - 17.3), QPointF(w - 9.0, by - 17.3))
        p.drawText(QPointF(bx + 17.5, by - 8.0), "Ra3.2")

    elif kc == "GDT":
        # Exact GB/T 1182 feature control frame [⊥ | 0.02 | A]
        p.setPen(pen_thin)
        rx, ry, rw, rh = 7.0, 10.0, w - 14.0, 16.0
        p.drawRect(QRectF(rx, ry, rw, rh))
        c1 = rx + 15.0
        c2 = rx + rw - 15.0
        p.drawLine(QPointF(c1, ry), QPointF(c1, ry + rh))
        p.drawLine(QPointF(c2, ry), QPointF(c2, ry + rh))
        p.drawLine(QPointF(rx + 3.5, ry + rh - 3.5), QPointF(c1 - 3.5, ry + rh - 3.5))
        p.drawLine(QPointF(rx + 7.5, ry + 3.5), QPointF(rx + 7.5, ry + rh - 3.5))
        p.drawText(QRectF(c1, ry, c2 - c1, rh), _qt_align("AlignCenter"), "0.02")
        p.drawText(QRectF(c2, ry, 15.0, rh), _qt_align("AlignCenter"), "A")

    elif kc == "WELDING":
        # Exact GB/T 324 weld reference line (solid + dashed identification line) + fillet triangle
        p.setPen(pen_thin)
        p.drawLine(QPointF(9.0, 27.0), QPointF(22.0, 17.0))
        p.drawLine(QPointF(22.0, 17.0), QPointF(w - 8.0, 17.0))
        _draw_filled_arrow(p, 9.0, 27.0, -0.79, 0.61, 4.8, 1.6)
        p.setPen(_make_hidden_pen(0.6, _INK_MID))
        p.drawLine(QPointF(22.0, 20.0), QPointF(w - 8.0, 20.0))
        p.setPen(pen_thin)
        p.drawPolygon(QPolygonF([QPointF(33.0, 17.0), QPointF(33.0, 8.5), QPointF(42.0, 17.0)]))
        p.drawText(QPointF(44.0, 16.0), "K6")

    elif kc in ("BALLOON", "PART_BALLOON"):
        p.setPen(pen_thin)
        cx, cy, r = w - 21.0, 13.5, 8.0
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.drawText(QRectF(cx - r, cy - r, 2 * r, 2 * r), _qt_align("AlignCenter"), "1")
        p.drawLine(QPointF(14.0, 27.5), QPointF(cx - r * 0.72, cy + r * 0.68))
        p.setBrush(QBrush(_INK_PURE))
        p.drawEllipse(QPointF(14.0, 27.5), 1.6, 1.6)

    elif kc in ("DATUM_TARGET", "DATUM"):
        # Exact GB/T 1182 datum triangle + stem + square [A]
        p.setPen(pen_thin)
        p.drawLine(QPointF(12.0, 29.0), QPointF(w - 12.0, 29.0))
        mx = w * 0.5
        p.setBrush(QBrush(_INK_PURE))
        p.drawPolygon(QPolygonF([QPointF(mx - 4.2, 29.0), QPointF(mx + 4.2, 29.0), QPointF(mx, 23.0)]))
        p.setBrush(_WHITE)
        p.drawLine(QPointF(mx, 23.0), QPointF(mx, 18.0))
        p.drawRect(QRectF(mx - 6.5, 5.5, 13.0, 12.5))
        p.drawText(QRectF(mx - 6.5, 5.5, 13.0, 12.5), _qt_align("AlignCenter"), "A")

    elif kc in ("COUNTERBORE_SYMBOL", "CBORE"):
        p.setPen(pen_part)
        cx = w * 0.5
        p.drawLine(QPointF(cx - 10.0, 12.0), QPointF(cx - 10.0, 25.0))
        p.drawLine(QPointF(cx - 10.0, 25.0), QPointF(cx + 10.0, 25.0))
        p.drawLine(QPointF(cx + 10.0, 25.0), QPointF(cx + 10.0, 12.0))

    elif kc in ("COUNTERSINK_SYMBOL", "CSINK"):
        p.setPen(pen_part)
        cx = w * 0.5
        p.drawLine(QPointF(cx - 10.0, 12.0), QPointF(cx, 25.5))
        p.drawLine(QPointF(cx, 25.5), QPointF(cx + 10.0, 12.0))

    elif kc in ("DEPTH_SYMBOL", "DEPTH"):
        p.setPen(pen_part)
        cx = w * 0.5
        p.drawLine(QPointF(cx - 8.5, 11.0), QPointF(cx + 8.5, 11.0))
        p.drawLine(QPointF(cx, 11.0), QPointF(cx, 25.5))
        _draw_filled_arrow(p, cx, 26.5, 0, 1, 5.0, 2.2)

    elif kc in ("THEORETICAL_BOX", "TED"):
        p.setPen(pen_thin)
        p.drawRect(QRectF(17.0, 9.5, w - 34.0, 18.0))
        p.drawText(QRectF(17.0, 9.5, w - 34.0, 18.0), _qt_align("AlignCenter"), "50.0")

    elif kc in ("TAPER_SLOPE_SYMBOL", "SLOPE"):
        p.setPen(pen_thin)
        p.drawLine(QPointF(10.0, 19.0), QPointF(36.0, 19.0))
        p.setPen(pen_part)
        p.drawPolygon(QPolygonF([QPointF(13.0, 19.0), QPointF(31.0, 13.0), QPointF(31.0, 25.0)]))
        p.setPen(pen_thin)
        p.drawText(QPointF(38.0, 22.0), "1:5")

    else:
        p.setPen(pen_thin)
        p.drawLine(QPointF(12.0, h * 0.5), QPointF(w - 12.0, h * 0.5))
        _draw_filled_arrow(p, 12.0, h * 0.5, -1, 0, 5.0, 1.6)
        _draw_filled_arrow(p, w - 12.0, h * 0.5, 1, 0, 5.0, 1.6)

    p.end()
    return pix

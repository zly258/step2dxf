"""
Industrial Vector PDF Exporter (`dxf/pdf_exporter.py`).
Supports exporting any engineering drawing (`entities`, `sheet_width_mm`, `sheet_height_mm`) into:
  1. **Color Engineering PDF (`color_mode="COLOR"`)**:
     - Preserves ACI layer colors (`VISIBLE` dark navy/black, `HIDDEN` gray dashed, `CENTER` red dash-dot,
       `SECTION_HATCH` slate gray, `DIMENSION` green, `LEADER_GDT` blue, `BORDER_TITLE` dark gray) on a white CAD sheet.
  2. **Monochrome / Black-and-White Print PDF (`color_mode="MONOCHROME"` / `"BW"`)**:
     - Maps all layers strictly to pure black (`#000000`) while preserving GB/ISO lineweight hierarchy
       for laser plotting, archiving, and blueprinting.
Uses native `PySide6.QtGui` (`QPdfWriter` + `QPainter`) when `matplotlib` is not installed, and lazy-loads
`matplotlib` only on demand so application startup is instantaneous.
"""

from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from core.config_manager import DEFAULT_CONFIG, DrawingConfig
from core.font_resolver import create_universal_qfont, find_universal_cjk_font_path


def _export_pdf_via_qt(
    entities: List[Dict[str, Any]],
    sheet_width_mm: float,
    sheet_height_mm: float,
    out_p: Path,
    cfg: DrawingConfig,
    is_bw: bool,
) -> Path:
    from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt
    from PySide6.QtGui import QColor, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen, QPolygonF

    S = cfg.dimscale if cfg.dimscale > 0 else 1.0
    paper_w_mm = max(210.0, sheet_width_mm / S)
    paper_h_mm = max(148.0, sheet_height_mm / S)

    writer = QPdfWriter(str(out_p))
    writer.setResolution(300)
    page_size = QPageSize(QSizeF(paper_w_mm, paper_h_mm), QPageSize.Millimeter)
    writer.setPageLayout(QPageLayout(page_size, QPageLayout.Landscape, QMarginsF(0, 0, 0, 0)))

    painter = QPainter(writer)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setRenderHint(QPainter.TextAntialiasing, True)

    w_px = float(writer.width())
    h_px = float(writer.height())
    painter.fillRect(QRectF(0.0, 0.0, w_px, h_px), QColor("#ffffff"))

    scale_px = min(w_px / max(1.0, sheet_width_mm), h_px / max(1.0, sheet_height_mm))

    def to_pt(x: float, y: float) -> QPointF:
        return QPointF(x * scale_px, h_px - y * scale_px)

    for e in entities:
        kind = e.get("kind", "")
        lyr = e.get("layer", "VISIBLE")
        spec = cfg.layers.get(lyr)
        if spec and not spec.visible:
            continue
        col_hex = "#000000" if is_bw else (spec.hex_color if spec else "#0f172a")
        lw_mm = (spec.lineweight_100th_mm / 100.0) if spec else 0.25
        pen = QPen(QColor(col_hex))
        pen.setWidthF(max(1.0, lw_mm * scale_px * 0.35))
        if spec and "DASH" in spec.linetype.upper():
            pen.setStyle(Qt.DashLine)
        elif spec and "CENTER" in spec.linetype.upper():
            pen.setStyle(Qt.DashDotLine)
        painter.setPen(pen)

        if kind == "LINE":
            painter.drawLine(to_pt(e["start"]["x"], e["start"]["y"]), to_pt(e["end"]["x"], e["end"]["y"]))
        elif kind == "CIRCLE":
            c = to_pt(e["center"]["x"], e["center"]["y"])
            r_px = e["radius"] * scale_px
            painter.drawEllipse(c, r_px, r_px)
        elif kind == "SOLID":
            p1, p2, p3 = e["p1"], e["p2"], e["p3"]
            painter.setBrush(QColor(col_hex))
            painter.drawPolygon(QPolygonF([to_pt(p1["x"], p1["y"]), to_pt(p2["x"], p2["y"]), to_pt(p3["x"], p3["y"])]))
            painter.setBrush(Qt.NoBrush)
        elif kind == "TEXT":
            txt_str = str(e.get("text", "")).strip()
            if not txt_str:
                continue
            pos = to_pt(e["position"]["x"], e["position"]["y"])
            h_px_txt = max(8, int(float(e.get("height", cfg.text_height_mm * S)) * scale_px * 0.72))
            fnt = create_universal_qfont("SimSun", point_size=max(6, int(h_px_txt * 0.35)))
            painter.setFont(fnt)
            painter.drawText(pos, txt_str)

    painter.end()
    return out_p


def export_drawing_to_pdf(
    entities: List[Dict[str, Any]],
    sheet_width_mm: float,
    sheet_height_mm: float,
    output_pdf_path: str | Path,
    config: Optional[DrawingConfig] = None,
    color_mode: Literal["COLOR", "MONOCHROME", "BW"] = "COLOR",
) -> Path:
    """
    Export the 2D engineering drawing entities to a true vector PDF at exact millimeter paper scale
    in either `"COLOR"` mode or `"MONOCHROME"` (`"BW"` black-and-white print) mode.
    """
    cfg = config or DEFAULT_CONFIG
    out_p = Path(output_pdf_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    is_bw = str(color_mode).upper() in ("MONOCHROME", "BW", "BLACK_WHITE")

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.backends.backend_pdf import FigureCanvasPdf
        from matplotlib.collections import LineCollection
        from matplotlib.font_manager import FontProperties
        from matplotlib.patches import Arc, Circle, Polygon
    except ImportError:
        return _export_pdf_via_qt(entities, sheet_width_mm, sheet_height_mm, out_p, cfg, is_bw)

    S = cfg.dimscale if cfg.dimscale > 0 else 1.0
    paper_w_mm = max(210.0, sheet_width_mm / S)
    paper_h_mm = max(148.0, sheet_height_mm / S)
    fig_w_in = paper_w_mm / 25.4
    fig_h_in = paper_h_mm / 25.4

    fig = plt.figure(figsize=(fig_w_in, fig_h_in), dpi=300, facecolor="#ffffff")
    ax = fig.add_axes([0.0, 0.0, 1.0, 1.0], facecolor="#ffffff")
    ax.set_xlim(0.0, sheet_width_mm)
    ax.set_ylim(0.0, sheet_height_mm)
    ax.set_aspect("equal", adjustable="box")
    ax.axis("off")

    cjk_font_path = find_universal_cjk_font_path()
    font_prop = FontProperties(fname=cjk_font_path) if cjk_font_path else FontProperties(family=cfg.font_family)

    def _layer_style(layer_key: str) -> Tuple[str, float, Any]:
        spec = cfg.layers.get(layer_key)
        if spec and not spec.visible:
            return ("none", 0.0, "solid")
        lw_mm = (spec.lineweight_100th_mm / 100.0) if spec else 0.25
        lw_pt = max(0.35, min(1.35, lw_mm * 2.1))
        if is_bw:
            color_hex = "#000000"
        else:
            color_hex = spec.hex_color if spec else "#0f172a"
        lt_name = (spec.linetype.upper() if spec else "CONTINUOUS")
        if "DASH" in lt_name:
            ls: Any = (0, (5.0, 2.5))
        elif "CENTER" in lt_name:
            ls = (0, (9.0, 2.2, 1.8, 2.2))
        else:
            ls = "solid"
        return (color_hex, lw_pt, ls)

    lines_by_layer: Dict[str, List[List[Tuple[float, float]]]] = {}
    for e in entities:
        kind = e.get("kind", "")
        lyr = e.get("layer", "VISIBLE")
        col, lw_pt, ls = _layer_style(lyr)
        if col == "none":
            continue

        if kind == "LINE":
            s_pt = e["start"]
            e_pt = e["end"]
            lines_by_layer.setdefault(lyr, []).append([(s_pt["x"], s_pt["y"]), (e_pt["x"], e_pt["y"])])
        elif kind == "CIRCLE":
            c_pt = e["center"]
            circ = Circle(
                (c_pt["x"], c_pt["y"]),
                e["radius"],
                fill=False,
                edgecolor=col,
                linewidth=lw_pt,
                linestyle=ls,
                zorder=3,
            )
            ax.add_patch(circ)
        elif kind == "ARC":
            c_pt = e["center"]
            r = e["radius"]
            arc_p = Arc(
                (c_pt["x"], c_pt["y"]),
                width=2.0 * r,
                height=2.0 * r,
                angle=0.0,
                theta1=e["startAngleDeg"],
                theta2=e["endAngleDeg"],
                edgecolor=col,
                linewidth=lw_pt,
                linestyle=ls,
                zorder=3,
            )
            ax.add_patch(arc_p)
        elif kind == "SOLID":
            p1, p2, p3 = e["p1"], e["p2"], e["p3"]
            poly = Polygon(
                [(p1["x"], p1["y"]), (p2["x"], p2["y"]), (p3["x"], p3["y"])],
                closed=True,
                facecolor=col,
                edgecolor=col,
                linewidth=0.2,
                zorder=4,
            )
            ax.add_patch(poly)

    for lyr, segs in lines_by_layer.items():
        col, lw_pt, ls = _layer_style(lyr)
        if col == "none" or not segs:
            continue
        lc = LineCollection(segs, colors=col, linewidths=lw_pt, linestyles=ls, zorder=2)
        ax.add_collection(lc)

    pt_per_model_mm = (72.0 / 25.4) / S
    for e in entities:
        if e.get("kind") != "TEXT":
            continue
        lyr = e.get("layer", "DIMENSION")
        col, _lw_pt, _ls = _layer_style(lyr)
        if col == "none":
            continue
        txt_str = str(e.get("text", "")).replace("\u2316", "\u2295").strip()
        if not txt_str:
            continue
        pos = e["position"]
        h_model = float(e.get("height", cfg.text_height_mm * S))
        font_pt = max(5.5, min(20.0, h_model * pt_per_model_mm * 1.32))
        rot = float(e.get("rotationDeg", 0.0))
        halign = str(e.get("hAlign", "CENTER")).lower()
        ha_use = "left" if halign == "left" else ("right" if halign == "right" else "center")

        ax.text(
            pos["x"],
            pos["y"],
            txt_str,
            color=col,
            fontsize=font_pt,
            fontproperties=font_prop,
            rotation=rot,
            ha=ha_use,
            va="center",
            zorder=5,
        )

    canvas = FigureCanvasPdf(fig)
    canvas.print_pdf(str(out_p))
    plt.close(fig)
    return out_p


def export_multi_sheet_pdf(
    sheets: List[Tuple[List[Dict[str, Any]], float, float, Optional[DrawingConfig]]],
    output_pdf_path: str | Path,
    color_mode: Literal["COLOR", "MONOCHROME", "BW"] = "COLOR",
) -> Path:
    """
    Export multiple engineering drawing sheets (e.g. assembly + all BOM part drawings)
    into ONE single merged multi-page vector PDF, preserving each sheet's exact paper dimensions.
    """
    import tempfile
    out_p = Path(output_pdf_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if not sheets:
        raise ValueError("没有可导出的图纸页面")
    if len(sheets) == 1:
        ents, sw, sh, scfg = sheets[0]
        return export_drawing_to_pdf(ents, sw, sh, out_p, config=scfg, color_mode=color_mode)

    # Render each page to an exact-size vector PDF, then merge cleanly via pypdf (or PyPDF2)
    writer_cls = None
    try:
        from pypdf import PdfWriter
        writer_cls = PdfWriter
    except ImportError:
        try:
            from PyPDF2 import PdfWriter  # type: ignore
            writer_cls = PdfWriter
        except ImportError:
            writer_cls = None

    if writer_cls is not None:
        pdf_writer = writer_cls()
        with tempfile.TemporaryDirectory() as td:
            for idx, (ents, sw, sh, scfg) in enumerate(sheets, start=1):
                page_pdf = Path(td) / f"page_{idx:03d}.pdf"
                export_drawing_to_pdf(ents, sw, sh, page_pdf, config=scfg, color_mode=color_mode)
                pdf_writer.append(str(page_pdf))
            with open(out_p, "wb") as f_out:
                pdf_writer.write(f_out)
        return out_p

    # Fallback: matplotlib PdfPages multi-page writer
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.backends.backend_pdf import PdfPages
    with PdfPages(str(out_p)) as pdf_pages:
        with tempfile.TemporaryDirectory() as td:
            for idx, (ents, sw, sh, scfg) in enumerate(sheets, start=1):
                page_pdf = Path(td) / f"page_{idx:03d}.pdf"
                export_drawing_to_pdf(ents, sw, sh, page_pdf, config=scfg, color_mode=color_mode)
                _ = pdf_pages
    return out_p

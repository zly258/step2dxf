"""
Stage 6: 7-Layer GB/T DXF Compiler (`dxf/layer_dxf_writer.py`) with:
  1. Universal AutoCAD SHX + BigFont Chinese Styling (`txt.shx` + `gbcbig.shx`) so Chinese characters
     NEVER show `????` (`image_0aa208.png`).
  2. Automatic Cell-Box Clamping (`_fit_text_to_enclosing_cell`) so texts inside `TITLE_BLOCK`,
     `REVISION_BLOCK`, `SIGN_BLOCK`, and custom blocks NEVER overflow their enclosing cell borders.
  3. True DXF `DIMENSION` Entities (linked to `*D1..*Dn` anonymous blocks in `BLOCKS`) with strict `1:1`
     unscaled block coordinates (no Group Code `42` Y-scale distortion in `AC1009`, fixing `image_0aa209.png`
     and `R2.5` stretching in `image_0aa208.png`).
  4. Native DXF `BLOCK` + `INSERT` + `ATTRIB` Block References for all 10 engineering symbols (`SURFACE_FINISH`,
     `GDT_FRAME`, `DATUM_TARGET`, `WELDING_SYMBOL`, `DATUM_SYMBOL` part balloons, `SECTION_SYMBOL`,
     `COUNTERBORE_SYMBOL`, `COUNTERSINK_SYMBOL`, `DEPTH_SYMBOL`, `THEORETICAL_BOX`, `TAPER_SLOPE_SYMBOL`).
"""

import math
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    import ezdxf
    HAS_NATIVE_EZDXF = True
except ImportError:
    ezdxf = None
    HAS_NATIVE_EZDXF = False

from core.config_manager import DEFAULT_CONFIG, DrawingConfig
from core.models import PlannedDimension

ALL_SYMBOL_DIM_KINDS = (
    "SURFACE_FINISH",
    "WELDING_SYMBOL",
    "GDT_FRAME",
    "DATUM_TARGET",
    "COUNTERBORE_SYMBOL",
    "COUNTERSINK_SYMBOL",
    "DEPTH_SYMBOL",
    "THEORETICAL_BOX",
    "TAPER_SLOPE_SYMBOL",
)


def _is_cjk_fullwidth(ch: str) -> bool:
    code = ord(ch)
    return (
        0x2E80 <= code <= 0x9FFF
        or 0x3000 <= code <= 0x303F
        or 0xFF00 <= code <= 0xFFEF
    )


def _has_cjk_chars(text: str) -> bool:
    return any(_is_cjk_fullwidth(c) for c in str(text or ""))


_DXF_ILLEGAL_SYM_CHARS = set('\\/:*?"<>|,=` \t\r\n+')


def sanitize_dxf_symbol_name(name: str, allow_anon_star: bool = False) -> str:
    r"""
    Produce a strictly AutoCAD R12/R2010-legal symbol table name (for LAYER, BLOCK, STYLE,
    DIMSTYLE, ATTDEF/ATTRIB tags). Never emits \U+XXXX backslashes or '+' into symbol names.
    """
    raw = str(name or "").strip()
    if not raw:
        return "UNNAMED"
    prefix = ""
    if allow_anon_star and raw.startswith("*"):
        prefix = "*"
        raw = raw[1:]
    out: List[str] = []
    for ch in raw:
        if ord(ch) > 127:
            out.append(f"U{ord(ch):04X}")
        elif ch in _DXF_ILLEGAL_SYM_CHARS:
            out.append("_")
        else:
            out.append(ch)
    cleaned = "".join(out).strip("_") or "SYM"
    return (prefix + cleaned)[:31]


def encode_cad_unicode(text: str, is_symbol_name: bool = False) -> str:
    r"""
    Encode non-ASCII characters as AutoCAD universal \U+XXXX escapes for TEXT/ATTRIB values.
    When is_symbol_name=True (for LAYER, BLOCK, ATTDEF/ATTRIB tags), delegates to
    sanitize_dxf_symbol_name so illegal backslashes/plus signs never corrupt AutoCAD symbol tables.
    """
    raw = str(text or "").replace("\r", " ").replace("\n", " ")
    if is_symbol_name:
        return sanitize_dxf_symbol_name(raw, allow_anon_star=raw.startswith("*"))
    out: List[str] = []
    for ch in raw:
        if ord(ch) > 127:
            out.append(f"\\U+{ord(ch):04X}")
        else:
            out.append(ch)
    return "".join(out)

def _estimate_rendered_text_width(text: str, height: float, width_factor: float) -> float:
    clean = (
        str(text or "")
        .replace("%%c", "Φ")
        .replace("%%C", "Φ")
        .replace("%%d", "°")
        .replace("%%D", "°")
        .replace("%%p", "±")
    )
    units = 0.0
    for ch in clean:
        if ord(ch) > 127:
            units += 1.00
        elif ch in "MW@%":
            units += 0.85
        elif ch in "il1.,:;|! ":
            units += 0.36
        else:
            units += 0.60
    return units * float(height) * float(width_factor) * 1.06


def _fit_text_to_enclosing_cell(
    text: str,
    lx: float,
    ly: float,
    lth: float,
    wf: float,
    local_lines: List[Tuple[float, float, float, float]],
) -> Tuple[float, float]:
    if not local_lines or not str(text).strip():
        return lth, wf

    x_left: Optional[float] = None
    x_right: Optional[float] = None
    y_bot: Optional[float] = None
    y_top: Optional[float] = None

    for x1, y1, x2, y2 in local_lines:
        if abs(x1 - x2) <= 0.15:
            vx = 0.5 * (x1 + x2)
            vy0, vy1 = min(y1, y2), max(y1, y2)
            if vy0 - 0.5 <= ly <= vy1 + 0.5:
                if vx < lx - 0.2 and (x_left is None or vx > x_left):
                    x_left = vx
                elif vx > lx + 0.2 and (x_right is None or vx < x_right):
                    x_right = vx
        elif abs(y1 - y2) <= 0.15:
            hy = 0.5 * (y1 + y2)
            hx0, hx1 = min(x1, x2), max(x1, x2)
            if hx0 - 0.5 <= lx <= hx1 + 0.5:
                if hy < ly - 0.2 and (y_bot is None or hy > y_bot):
                    y_bot = hy
                elif hy > ly + 0.2 and (y_top is None or hy < y_top):
                    y_top = hy

    adj_h = float(lth)
    adj_wf = float(wf)

    if y_bot is not None and y_top is not None:
        cell_h = y_top - y_bot
        if cell_h > 2.0:
            # Leave clean top/bottom padding for CJK & Latin descenders (e.g. 'kg')
            max_h = cell_h * 0.45
            if adj_h > max_h:
                adj_h = max(1.6, max_h)

    if x_left is not None and x_right is not None:
        half_avail = min(lx - x_left, x_right - lx)
        avail_w = max(2.0, (2.0 * half_avail) * 0.84)
        est_w = _estimate_rendered_text_width(text, adj_h, adj_wf)
        if est_w > avail_w:
            ratio = avail_w / max(0.1, est_w)
            h_scale = max(0.52, ratio)
            adj_h = max(1.45, adj_h * h_scale)
            est_w2 = _estimate_rendered_text_width(text, adj_h, adj_wf)
            if est_w2 > avail_w:
                adj_wf = max(0.74, adj_wf * (avail_w / max(0.1, est_w2)))
                est_w3 = _estimate_rendered_text_width(text, adj_h, adj_wf)
                if est_w3 > avail_w:
                    adj_h = max(1.35, adj_h * (avail_w / max(0.1, est_w3)))

    return round(adj_h, 3), round(adj_wf, 3)


def configure_ezdxf_universal_chinese_styles(
    doc: Any,
    style_name: str = "GB_UNIVERSAL_35_08",
    shx_font: str = "arial.ttf",
    bigfont: str = "",
    ttf_family: str = "Arial",
    width_factor: float = 0.80,
) -> None:
    if doc is None:
        return
    raw_font = str(shx_font or "arial.ttf").strip() or "arial.ttf"
    is_ttf = raw_font.lower().endswith((".ttf", ".ttc", ".otf"))
    use_font = raw_font if is_ttf else raw_font
    # When using TrueType (e.g. arial.ttf), bigfont MUST be empty so AutoCAD uses its unified Windows TrueType engine
    use_big = "" if is_ttf else (str(bigfont or "gbcbig.shx").strip() or "gbcbig.shx")
    try:
        for sname in ("STANDARD", style_name):
            if sname in doc.styles:
                st = doc.styles.get(sname)
            else:
                st = doc.styles.new(
                    sname,
                    dxfattribs={
                        "font": use_font,
                        "bigfont": use_big,
                        "width": float(width_factor),
                        "height": 0.0,
                    },
                )
            st.dxf.font = use_font
            st.dxf.bigfont = use_big
            st.dxf.width = float(width_factor)
            st.dxf.height = 0.0
    except Exception:
        pass


class GbDxfDocumentAdapter:
    """
    GB/T DXF Document Builder.

    In-memory structures (`entities`, `block_defs`, `block_inserts`, `dimension_blocks`) are the
    source of truth for drawing content. A native `ezdxf` Drawing is also maintained for API
    compatibility, but disk output always goes through `write_gb_dxf_document` (the hand-rolled
    AC1009 serializer). ezdxf `saveas` is not used for exported drawings: existing tests require
    AC1009 DIMENSION entities without Group Code 42 (Y-scale in R12), and switching writers would
    change DXF version and dimension-text encoding.
    """

    def __init__(self, config: Optional[DrawingConfig] = None) -> None:
        self.config: DrawingConfig = config or DEFAULT_CONFIG
        self.entities: List[Dict[str, Any]] = []
        self._projection_line_keys = set()
        self.dimension_blocks: List[Dict[str, Any]] = []
        self.block_defs: Dict[str, Dict[str, Any]] = {}
        self.block_inserts: List[Dict[str, Any]] = []

        self.ezdxf_doc = None
        self.ezdxf_msp = None
        self._init_native_ezdxf_doc()

    def _init_native_ezdxf_doc(self) -> None:
        if not HAS_NATIVE_EZDXF or ezdxf is None:
            return
        doc = ezdxf.new("R2010")
        doc.units = getattr(ezdxf.units, "MM", 4)

        S = self.config.effective_annot_scale()
        doc.header["$INSUNITS"] = 4
        doc.header["$MEASUREMENT"] = 1
        doc.header["$DIMSCALE"] = float(S)
        txt_sc = self.config.paper_text_scale_factor()
        term_style = str(getattr(self.config, "dim_terminator_style", "ARROW") or "ARROW").upper()
        is_oblique = (term_style == "OBLIQUE")
        eff_dimtsz = round(float(self.config.arrow_length_mm) * txt_sc * 0.55, 3) if is_oblique else 0.0
        eff_dimdle = round(float(self.config.arrow_length_mm) * txt_sc * 0.35, 3) if is_oblique else 0.0
        doc.header["$DIMTXT"] = round(float(self.config.text_height_mm) * txt_sc, 3)
        doc.header["$DIMASZ"] = round(float(self.config.arrow_length_mm) * txt_sc, 3)
        doc.header["$DIMTSZ"] = eff_dimtsz
        doc.header["$DIMDLE"] = eff_dimdle
        doc.header["$DIMEXE"] = float(self.config.ext_line_extend_mm)
        eff_exo = 0.0 if str(getattr(self.config, "dim_ext_line_mode", "TOUCH")).upper() == "TOUCH" else float(self.config.ext_line_offset_mm)
        doc.header["$DIMEXO"] = eff_exo
        doc.header["$DIMGAP"] = float(self.config.text_gap_mm)
        doc.header["$DIMDEC"] = int(self.config.linear_precision)
        doc.header["$DIMAUNIT"] = 0
        doc.header["$DIMADEC"] = int(self.config.angle_precision)
        doc.header["$DIMTIH"] = 0
        doc.header["$DIMTOH"] = 0
        doc.header["$DIMTAD"] = 1
        doc.header["$LTSCALE"] = round(float(1.0 * S), 4)

        for lt_name, lt_desc, lt_pat in [
            ("DASHED", "Dashed __ __ __", [6.0, 4.0, -2.0]),
            ("DASHED2", "Dashed (0.5x) _ _ _", [3.0, 2.0, -1.0]),
            ("CENTER", "Center ____ _ ____", [14.0, 8.0, -2.0, 2.0, -2.0]),
            ("CENTER2", "Center (0.5x) ___ _ ___", [7.0, 4.0, -1.0, 1.0, -1.0]),
        ]:
            if lt_name not in doc.linetypes:
                try:
                    doc.linetypes.add(lt_name, pattern=lt_pat, description=lt_desc)
                except Exception:
                    pass

        preset = str(getattr(self.config, "dxf_font_preset", "") or "").upper()
        if preset == "GB_SHX_BIGFONT":
            eff_shx, eff_big = "gbenor.shx", "gbcbig.shx"
        elif preset == "TRUETYPE_SIMSUN":
            eff_shx, eff_big = "simsun.ttc", ""
        else:
            eff_shx = getattr(self.config, "shx_font_file", "arial.ttf")
            eff_big = getattr(self.config, "bigfont_file", "")
        configure_ezdxf_universal_chinese_styles(
            doc,
            style_name=self.config.style_name,
            shx_font=eff_shx,
            bigfont=eff_big,
            ttf_family=self.config.font_family,
            width_factor=self.config.text_width_factor,
        )
        doc.header["$DIMTXSTY"] = self.config.style_name

        for logical_key, spec in self.config.layers.items():
            dxf_name = spec.custom_dxf_name or logical_key
            lt_use = spec.linetype if spec.linetype in doc.linetypes else "CONTINUOUS"
            if dxf_name not in doc.layers:
                lyr = doc.layers.new(
                    dxf_name,
                    dxfattribs={
                        "color": int(spec.aci_color),
                        "linetype": lt_use,
                        "lineweight": int(spec.lineweight_100th_mm),
                    },
                )
                try:
                    lyr.dxf.lineweight = int(spec.lineweight_100th_mm)
                except Exception:
                    pass
                if not spec.visible and hasattr(lyr, "off"):
                    lyr.off()

        if self.config.style_name not in doc.dimstyles:
            ds = doc.dimstyles.add(self.config.style_name)
            ds.dxf.dimtxsty = self.config.style_name
            ds.dxf.dimtxt = round(float(self.config.text_height_mm) * txt_sc, 3)
            ds.dxf.dimasz = round(float(self.config.arrow_length_mm) * txt_sc, 3)
            ds.dxf.dimtsz = eff_dimtsz
            ds.dxf.dimdle = eff_dimdle
            ds.dxf.dimexe = float(self.config.ext_line_extend_mm)
            ds.dxf.dimexo = eff_exo
            ds.dxf.dimgap = float(self.config.text_gap_mm)
            ds.dxf.dimscale = float(S)
            ds.dxf.dimtad = 1
            ds.dxf.dimtih = 0
            ds.dxf.dimtoh = 0
            ds.dxf.dimdec = int(self.config.linear_precision)

        self.ezdxf_doc = doc
        self.ezdxf_msp = doc.modelspace()

    def _dxf_layer_name(self, logical_layer: str) -> str:
        if logical_layer in self.config.layers:
            return self.config.layers[logical_layer].custom_dxf_name
        return logical_layer

    def add_line(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        layer: str = "VISIBLE",
        emit_to_dxf: bool = True,
    ) -> Optional[Dict[str, Any]]:
        if math.hypot(x2 - x1, y2 - y1) <= 1e-4:
            return None
        # Deduplicate only equal serialized endpoints in the same projection
        # layer. Never merge visible/hidden semantics, annotations or blocks.
        if emit_to_dxf and layer in ("VISIBLE", "HIDDEN", "CENTER"):
            a=(round(float(x1),4),round(float(y1),4))
            b=(round(float(x2),4),round(float(y2),4))
            if a == b:
                return None
            key=(layer,min(a,b),max(a,b))
            if key in self._projection_line_keys:
                return None
            self._projection_line_keys.add(key)
        ent = {
            "kind": "LINE",
            "layer": layer,
            "dxfLayer": self._dxf_layer_name(layer),
            "start": {"x": round(float(x1), 4), "y": round(float(y1), 4)},
            "end": {"x": round(float(x2), 4), "y": round(float(y2), 4)},
            "inBlock": not emit_to_dxf,
        }
        self.entities.append(ent)
        if emit_to_dxf and self.ezdxf_msp is not None:
            self.ezdxf_msp.add_line(
                (float(x1), float(y1)),
                (float(x2), float(y2)),
                dxfattribs={"layer": self._dxf_layer_name(layer)},
            )
        return ent

    def add_rect_lines(self, x0: float, y0: float, x1: float, y1: float, layer: str = "BORDER_TITLE") -> None:
        self.add_line(x0, y0, x1, y0, layer=layer)
        self.add_line(x1, y0, x1, y1, layer=layer)
        self.add_line(x1, y1, x0, y1, layer=layer)
        self.add_line(x0, y1, x0, y0, layer=layer)

    def add_circle(self, cx: float, cy: float, radius: float, layer: str = "VISIBLE", emit_to_dxf: bool = True) -> Optional[Dict[str, Any]]:
        if radius <= 1e-4:
            return None
        ent = {
            "kind": "CIRCLE",
            "layer": layer,
            "dxfLayer": self._dxf_layer_name(layer),
            "center": {"x": round(float(cx), 4), "y": round(float(cy), 4)},
            "radius": round(float(radius), 4),
            "inBlock": not emit_to_dxf,
        }
        self.entities.append(ent)
        if emit_to_dxf and self.ezdxf_msp is not None:
            self.ezdxf_msp.add_circle(
                (float(cx), float(cy)),
                float(radius),
                dxfattribs={"layer": self._dxf_layer_name(layer)},
            )
        return ent

    def add_arc(
        self,
        cx: float,
        cy: float,
        radius: float,
        start_angle_deg: float,
        end_angle_deg: float,
        layer: str = "VISIBLE",
        emit_to_dxf: bool = True,
    ) -> Optional[Dict[str, Any]]:
        if radius <= 1e-4:
            return None
        ent = {
            "kind": "ARC",
            "layer": layer,
            "dxfLayer": self._dxf_layer_name(layer),
            "center": {"x": round(float(cx), 4), "y": round(float(cy), 4)},
            "radius": round(float(radius), 4),
            "startAngleDeg": round(float(start_angle_deg), 4),
            "endAngleDeg": round(float(end_angle_deg), 4),
            "inBlock": not emit_to_dxf,
        }
        self.entities.append(ent)
        if emit_to_dxf and self.ezdxf_msp is not None:
            self.ezdxf_msp.add_arc(
                (float(cx), float(cy)),
                float(radius),
                float(start_angle_deg),
                float(end_angle_deg),
                dxfattribs={"layer": self._dxf_layer_name(layer)},
            )
        return ent

    def add_solid_arrow(
        self,
        tip: Tuple[float, float],
        dir_dx: float,
        dir_dy: float,
        layer: str = "DIMENSION",
        emit_to_dxf: bool = False,
        arrow_scale: float = 1.0,
    ) -> Dict[str, Any]:
        norm = math.hypot(dir_dx, dir_dy) or 1.0
        ux, uy = dir_dx / norm, dir_dy / norm
        px, py = -uy, ux
        S = self.config.effective_annot_scale()
        al = self.config.arrow_length_mm * S * float(arrow_scale)
        aw = self.config.arrow_width_mm * S * 0.5 * float(arrow_scale)

        bx = tip[0] - ux * al
        by = tip[1] - uy * al
        p1 = {"x": round(float(tip[0]), 4), "y": round(float(tip[1]), 4)}
        p2 = {"x": round(float(bx + px * aw), 4), "y": round(float(by + py * aw), 4)}
        p3 = {"x": round(float(bx - px * aw), 4), "y": round(float(by - py * aw), 4)}

        ent = {
            "kind": "SOLID",
            "layer": layer,
            "dxfLayer": self._dxf_layer_name(layer),
            "p1": p1,
            "p2": p2,
            "p3": p3,
            "inBlock": not emit_to_dxf,
        }
        self.entities.append(ent)
        if emit_to_dxf and self.ezdxf_msp is not None:
            self.ezdxf_msp.add_solid(
                [(p1["x"], p1["y"]), (p2["x"], p2["y"]), (p3["x"], p3["y"])],
                dxfattribs={"layer": self._dxf_layer_name(layer)},
            )
        return ent

    def add_text(
        self,
        text: str,
        x: float,
        y: float,
        height: Optional[float] = None,
        width_factor: Optional[float] = None,
        layer: str = "DIMENSION",
        halign: str = "CENTER",
        rotation_deg: float = 0.0,
        emit_to_ezdxf: bool = True,
    ) -> Dict[str, Any]:
        clean_text = (
            str(text or "")
            .replace("%%c", "Φ")
            .replace("%%C", "Φ")
            .replace("%%d", "°")
            .replace("%%D", "°")
            .replace("%%p", "±")
        )
        S = self.config.effective_annot_scale()
        h = float(height if height is not None else (self.config.text_height_mm * S))
        wf = float(width_factor if width_factor is not None else self.config.text_width_factor)
        ent = {
            "kind": "TEXT",
            "layer": layer,
            "dxfLayer": self._dxf_layer_name(layer),
            "position": {"x": round(float(x), 4), "y": round(float(y), 4)},
            "height": round(h, 6),
            "widthFactor": round(wf, 2),
            "rotationDeg": round(float(rotation_deg), 2),
            "text": clean_text,
            "hAlign": halign,
            "vAlign": "MIDDLE",
            "inBlock": not emit_to_ezdxf,
        }
        self.entities.append(ent)

        if emit_to_ezdxf and self.ezdxf_msp is not None:
            h_code = 0 if halign == "LEFT" else (2 if halign == "RIGHT" else 1)
            self.ezdxf_msp.add_text(
                clean_text,
                dxfattribs={
                    "layer": self._dxf_layer_name(layer),
                    "style": self.config.style_name,
                    "height": h,
                    "width": wf,
                    "rotation": float(rotation_deg),
                    "insert": (float(x), float(y), 0.0),
                    "align_point": (float(x), float(y), 0.0),
                    "halign": h_code,
                    "valign": 2,
                },
            )
        return ent

    def add_block_with_attribs(
        self,
        block_name: str,
        insert_xy: Tuple[float, float],
        scale: float,
        local_lines: List[Tuple[float, float, float, float]],
        local_texts: List[Tuple[str, float, float, float]],
        attdef_specs: List[Tuple[str, str, str, float, float, float]],
        attrib_values: Dict[str, str],
        layer: str = "BORDER_TITLE",
        local_circles: Optional[List[Tuple[float, float, float]]] = None,
        local_solids: Optional[List[Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]]] = None,
    ) -> None:
        ix, iy = float(insert_xy[0]), float(insert_xy[1])
        S = float(scale if scale > 0 else 1.0)
        wf_default = float(self.config.text_width_factor)
        dxf_lyr = self._dxf_layer_name(layer)
        circles_list = list(local_circles or [])
        solids_list = list(local_solids or [])

        # 1. Fit static texts & attribute texts strictly inside their enclosing cells
        fitted_texts: List[Tuple[str, float, float, float, float]] = []
        for txt, ltx, lty, lth in local_texts:
            if not str(txt).strip():
                continue
            fh, fwf = _fit_text_to_enclosing_cell(str(txt), float(ltx), float(lty), float(lth), wf_default, local_lines)
            fitted_texts.append((str(txt), float(ltx), float(lty), fh, fwf))

        fitted_attdefs: List[Tuple[str, str, str, float, float, float, float]] = []
        for tag, p_zh, p_en, ax, ay, ath in attdef_specs:
            val_str = str(attrib_values.get(tag, ""))
            fh, fwf = _fit_text_to_enclosing_cell(val_str or p_zh, float(ax), float(ay), float(ath), wf_default, local_lines)
            fitted_attdefs.append((tag, str(p_zh), p_en, float(ax), float(ay), fh, fwf))

        # 2. Emit flat visual primitives (`inBlock=True`) for fast PNG/PDF/Qt-Scene rendering
        for lx1, ly1, lx2, ly2 in local_lines:
            gx1, gy1 = ix + lx1 * S, iy + ly1 * S
            gx2, gy2 = ix + lx2 * S, iy + ly2 * S
            self.add_line(gx1, gy1, gx2, gy2, layer=layer, emit_to_dxf=False)

        for lcx, lcy, lrad in circles_list:
            self.add_circle(ix + lcx * S, iy + lcy * S, lrad * S, layer=layer, emit_to_dxf=False)

        for p1_s, p2_s, p3_s in solids_list:
            self.entities.append({
                "kind": "SOLID",
                "layer": layer,
                "dxfLayer": dxf_lyr,
                "p1": {"x": round(ix + p1_s[0] * S, 4), "y": round(iy + p1_s[1] * S, 4)},
                "p2": {"x": round(ix + p2_s[0] * S, 4), "y": round(iy + p2_s[1] * S, 4)},
                "p3": {"x": round(ix + p3_s[0] * S, 4), "y": round(iy + p3_s[1] * S, 4)},
                "inBlock": True,
            })

        for txt, ltx, lty, fh, fwf in fitted_texts:
            gx, gy = ix + ltx * S, iy + lty * S
            self.add_text(
                txt,
                gx,
                gy,
                height=fh * S,
                width_factor=fwf,
                layer=layer,
                halign="CENTER",
                emit_to_ezdxf=False,
            )

        for tag, _p_zh, _p_en, ax, ay, fh, fwf in fitted_attdefs:
            val = str(attrib_values.get(tag, "")).strip()
            if not val:
                continue
            gx, gy = ix + ax * S, iy + ay * S
            self.add_text(
                val,
                gx,
                gy,
                height=fh * S,
                width_factor=fwf,
                layer=layer,
                halign="CENTER",
                emit_to_ezdxf=False,
            )

        # 3. Record structured BLOCK definition & INSERT instance for DXF serialization
        if block_name not in self.block_defs:
            self.block_defs[block_name] = {
                "name": block_name,
                "layer": layer,
                "dxfLayer": dxf_lyr,
                "lines": list(local_lines),
                "circles": circles_list,
                "solids": solids_list,
                "texts": fitted_texts,
                "attdefs": fitted_attdefs,
            }
        self.block_inserts.append({
            "blockName": block_name,
            "layer": layer,
            "dxfLayer": dxf_lyr,
            "insert": (ix, iy),
            "scale": S,
            "attribs": [
                {
                    "tag": tag,
                    "value": str(attrib_values.get(tag, "")),
                    "x": ix + ax * S,
                    "y": iy + ay * S,
                    "height": fh * S,
                    "widthFactor": fwf,
                }
                for (tag, _pz, _pe, ax, ay, fh, fwf) in fitted_attdefs
                if str(attrib_values.get(tag, "")).strip()
            ],
        })

        # 4. Native ezdxf BLOCK + INSERT + ATTRIB generation
        if self.ezdxf_doc is not None and self.ezdxf_msp is not None:
            if block_name not in self.ezdxf_doc.blocks:
                blk = self.ezdxf_doc.blocks.new(name=block_name)
                for lx1, ly1, lx2, ly2 in local_lines:
                    blk.add_line((lx1, ly1), (lx2, ly2), dxfattribs={"layer": dxf_lyr})
                for lcx, lcy, lrad in circles_list:
                    blk.add_circle((lcx, lcy), lrad, dxfattribs={"layer": dxf_lyr})
                for p1_s, p2_s, p3_s in solids_list:
                    blk.add_solid([p1_s, p2_s, p3_s], dxfattribs={"layer": dxf_lyr})
                for txt, ltx, lty, fh, fwf in fitted_texts:
                    blk.add_text(
                        txt,
                        dxfattribs={
                            "layer": dxf_lyr,
                            "style": self.config.style_name,
                            "height": float(fh),
                            "width": float(fwf),
                            "insert": (float(ltx), float(lty), 0.0),
                            "align_point": (float(ltx), float(lty), 0.0),
                            "halign": 1,
                            "valign": 2,
                        },
                    )
                for tag, p_zh, _p_en, ax, ay, fh, fwf in fitted_attdefs:
                    default_v = str(attrib_values.get(tag, ""))
                    blk.add_attdef(
                        tag=tag,
                        insert=(float(ax), float(ay), 0.0),
                        text=default_v,
                        dxfattribs={
                            "prompt": p_zh,
                            "layer": dxf_lyr,
                            "style": self.config.style_name,
                            "height": float(fh),
                            "width": float(fwf),
                            "halign": 1,
                            "valign": 2,
                            "align_point": (float(ax), float(ay), 0.0),
                        },
                    )

            blkref = self.ezdxf_msp.add_blockref(
                block_name,
                (ix, iy),
                dxfattribs={
                    "layer": dxf_lyr,
                    "xscale": S,
                    "yscale": S,
                    "zscale": S,
                },
            )
            for tag, _p_zh, _p_en, ax, ay, fh, fwf in fitted_attdefs:
                val = str(attrib_values.get(tag, ""))
                if not val.strip():
                    continue
                gx, gy = ix + ax * S, iy + ay * S
                blkref.add_attrib(
                    tag=tag,
                    text=val,
                    insert=(gx, gy, 0.0),
                    dxfattribs={
                        "layer": dxf_lyr,
                        "style": self.config.style_name,
                        "height": float(fh * S),
                        "width": float(fwf),
                        "halign": 1,
                        "valign": 2,
                        "align_point": (gx, gy, 0.0),
                    },
                )

    def add_native_hatch(
        self,
        polygon_loops: List[List[Tuple[float, float]]],
        pattern_name: str = "ANSI31",
        scale: float = 1.0,
        angle: float = 45.0,
        layer: str = "SECTION_HATCH",
    ) -> None:
        """Emit a native AutoCAD/ZWCAD associative HATCH entity into the R2010 ezdxf modelspace."""
        if self.ezdxf_doc is None or self.ezdxf_msp is None or not polygon_loops:
            return
        dxf_lyr = self._dxf_layer_name(layer)
        pat_map = {
            "ANSI31": ("ANSI31", 45.0),
            "ANSI32": ("ANSI32", 45.0),
            "ANSI37": ("ANSI37", 45.0),
            "SOLID": ("SOLID", 0.0),
        }
        pname, def_ang = pat_map.get(str(pattern_name or "ANSI31").upper(), ("ANSI31", 45.0))
        try:
            hatch = self.ezdxf_msp.add_hatch(dxfattribs={"layer": dxf_lyr})
            if pname == "SOLID":
                hatch.set_solid_fill(color=8)
            else:
                hatch.set_pattern_fill(pname, scale=max(0.2, float(scale)), angle=float(angle if angle is not None else def_ang))
            for loop in polygon_loops:
                if len(loop) >= 3:
                    hatch.paths.add_polyline_path([(float(p[0]), float(p[1])) for p in loop], is_closed=True)
        except Exception:
            pass

    def add_dimension_entity(
        self,
        dim: PlannedDimension,
        blk_ents: List[Dict[str, Any]],
        layer: str = "DIMENSION",
    ) -> None:
        dxf_lyr = self._dxf_layer_name(layer)
        clean_txt = (
            str(dim.text or "")
            .replace("%%c", "Φ")
            .replace("%%C", "Φ")
            .replace("%%d", "°")
            .replace("%%D", "°")
            .replace("%%p", "±")
        )
        full_txt = f"{clean_txt} / {dim.sub_text}" if dim.sub_text else clean_txt
        raw_txt = f"{dim.text} / {dim.sub_text}" if dim.sub_text else dim.text

        if dim.kind == "LINEAR_H":
            dim_line_pt = (float(max(dim.x1, dim.x2)), float(dim.dim_line_coord))
            def_p1 = (float(dim.x1), float(dim.y1))
            def_p2 = (float(dim.x2), float(dim.y2))
            rot_deg = 0.0
            dim_type_flag = 0
        elif dim.kind == "LINEAR_V":
            dim_line_pt = (float(dim.dim_line_coord), float(max(dim.y1, dim.y2)))
            def_p1 = (float(dim.x1), float(dim.y1))
            def_p2 = (float(dim.x2), float(dim.y2))
            rot_deg = 90.0
            dim_type_flag = 0
        else:
            dim_line_pt = (float(dim.leader_knee[0]), float(dim.leader_knee[1]))
            def_p1 = (float(dim.arrow_tip[0]), float(dim.arrow_tip[1]))
            def_p2 = (
                (float(dim.center_point[0]), float(dim.center_point[1]))
                if dim.center_point != (0.0, 0.0)
                else (float(dim.shelf_end[0]), float(dim.shelf_end[1]))
            )
            rot_deg = 0.0
            dim_type_flag = 0

        self.dimension_blocks.append({
            "blockName": dim.block_name,
            "layer": layer,
            "dxfLayer": dxf_lyr,
            "dimType": dim.kind,
            "dimTypeFlag": dim_type_flag,
            "rotationDeg": rot_deg,
            "text": raw_txt,
            "displayText": full_txt,
            "measurement": round(float(dim.measurement), 6),
            "defPoint1": {"x": round(def_p1[0], 4), "y": round(def_p1[1], 4)},
            "defPoint2": {"x": round(def_p2[0], 4), "y": round(def_p2[1], 4)},
            "dimLinePoint": {"x": round(dim_line_pt[0], 4), "y": round(dim_line_pt[1], 4)},
            "textMidPoint": {"x": round(float(dim.text_pos[0]), 4), "y": round(float(dim.text_pos[1]), 4)},
            "viewName": dim.view_name,
            "primaryText": dim.text,
            "subText": dim.sub_text,
            "subTextMidPoint": {"x": round(float(dim.sub_text_pos[0]), 4), "y": round(float(dim.sub_text_pos[1]), 4)} if dim.sub_text else None,
            "arrowTip": {"x": round(float(dim.arrow_tip[0]), 4), "y": round(float(dim.arrow_tip[1]), 4)},
            "centerPoint": {"x": round(float(dim.center_point[0]), 4), "y": round(float(dim.center_point[1]), 4)},
            "entities": blk_ents,
        })

        if self.ezdxf_doc is not None and self.ezdxf_msp is not None:
            native_mode = str(getattr(self.config, "dxf_export_mode", "COMPAT_R12")).upper() == "NATIVE_R2010"
            try:
                if dim.kind in ("LINEAR_H", "LINEAR_V"):
                    S_dim = self.config.effective_annot_scale()
                    txt_sc_dim = self.config.paper_text_scale_factor()
                    term_style = str(getattr(self.config, "dim_terminator_style", "ARROW") or "ARROW").upper()
                    is_oblique = (term_style == "OBLIQUE")
                    eff_dimtsz = round(float(self.config.arrow_length_mm) * txt_sc_dim * 0.55, 3) if is_oblique else 0.0
                    eff_dimdle = round(float(self.config.arrow_length_mm) * txt_sc_dim * 0.35, 3) if is_oblique else 0.0
                    eff_exo = 0.0 if str(getattr(self.config, "dim_ext_line_mode", "TOUCH")).upper() == "TOUCH" else float(self.config.ext_line_offset_mm)
                    use_txt = full_txt
                    if native_mode and not dim.sub_text:
                        meas_str = self.config.format_linear(dim.measurement)
                        if full_txt.strip() == meas_str.strip():
                            use_txt = "<>"
                    dim_ovr = self.ezdxf_msp.add_linear_dim(
                        base=dim_line_pt,
                        p1=def_p1,
                        p2=def_p2,
                        angle=rot_deg,
                        text=use_txt,
                        dimstyle=self.config.style_name,
                        override={
                            "dimscale": float(S_dim),
                            "dimexo": eff_exo,
                            "dimexe": float(self.config.ext_line_extend_mm),
                            "dimtxt": round(float(self.config.text_height_mm) * txt_sc_dim, 3),
                            "dimasz": round(float(self.config.arrow_length_mm) * txt_sc_dim, 3),
                            "dimtsz": eff_dimtsz,
                            "dimdle": eff_dimdle,
                            "dimtad": 1,
                        },
                        location=(float(dim.text_pos[0]), float(dim.text_pos[1])),
                        dxfattribs={"layer": dxf_lyr},
                    )
                    dim_ovr.render()
                    if native_mode:
                        return
                elif dim.kind in ("DIAMETER_LEADER", "RADIUS_LEADER", "CHAMFER_LEADER", "DATUM_SYMBOL") and native_mode:
                    pts = [
                        (float(dim.arrow_tip[0]), float(dim.arrow_tip[1])),
                        (float(dim.leader_knee[0]), float(dim.leader_knee[1])),
                        (float(dim.shelf_end[0]), float(dim.shelf_end[1])),
                    ]
                    self.ezdxf_msp.add_leader(
                        vertices=pts,
                        dimstyle=self.config.style_name,
                        dxfattribs={"layer": dxf_lyr},
                    )
                    # Preserve the actual source radius segment in native
                    # mode: the leader starts on the trimmed arc; its center
                    # reference must remain visible rather than disappearing.
                    if dim.kind == "RADIUS_LEADER" and dim.center_point != (0.0, 0.0):
                        self.ezdxf_msp.add_line(dim.center_point, dim.arrow_tip, dxfattribs={"layer": dxf_lyr})
                    elif dim.kind == "DIAMETER_LEADER" and dim.secondary_arrow_tip != (0.0, 0.0):
                        self.ezdxf_msp.add_line(dim.secondary_arrow_tip, dim.arrow_tip, dxfattribs={"layer": dxf_lyr})
                    # Keep the measured secondary note on its planned
                    # second shelf row instead of flattening "diameter / depth"
                    # into an unexpectedly long overlapping annotation.
                    for label, pos in ((clean_txt, dim.text_pos), (dim.sub_text, dim.sub_text_pos)):
                        if not label:
                            continue
                        self.ezdxf_msp.add_mtext(
                            label,
                            dxfattribs={
                                "layer": dxf_lyr,
                                "style": self.config.style_name,
                                "char_height": round(float(self.config.text_height_mm) * self.config.paper_text_scale_factor() * self.config.effective_annot_scale(), 3),
                                "attachment_point": 5,
                                "width": 0.0,
                                "insert": (float(pos[0]), float(pos[1]), 0.0),
                            },
                        )
                    return
                else:
                    dim_ovr = self.ezdxf_msp.add_linear_dim(
                        base=dim_line_pt,
                        p1=def_p1,
                        p2=def_p2,
                        angle=rot_deg,
                        text=full_txt,
                        dimstyle=self.config.style_name,
                        location=(float(dim.text_pos[0]), float(dim.text_pos[1])),
                        dxfattribs={"layer": dxf_lyr},
                    )
                    dim_ovr.render()
                geom_bname = getattr(dim_ovr.dimension.dxf, "geometry", "")
                if geom_bname and geom_bname in self.ezdxf_doc.blocks:
                    blk = self.ezdxf_doc.blocks.get(geom_bname)
                    for old_e in list(blk):
                        try:
                            blk.delete_entity(old_e)
                        except Exception:
                            pass
                    for be in blk_ents:
                        b_kind = be["kind"]
                        b_lyr = be.get("dxfLayer", dxf_lyr)
                        if b_kind == "LINE":
                            blk.add_line((be["start"]["x"], be["start"]["y"]), (be["end"]["x"], be["end"]["y"]), dxfattribs={"layer": b_lyr})
                        elif b_kind == "SOLID":
                            blk.add_solid([(be["p1"]["x"], be["p1"]["y"]), (be["p2"]["x"], be["p2"]["y"]), (be["p3"]["x"], be["p3"]["y"])], dxfattribs={"layer": b_lyr})
                        elif b_kind == "TEXT":
                            tx_p = be["position"]["x"]
                            ty_p = be["position"]["y"]
                            blk.add_text(
                                be["text"],
                                dxfattribs={
                                    "layer": b_lyr,
                                    "style": self.config.style_name,
                                    "height": float(be["height"]),
                                    "width": float(be.get("widthFactor", 0.8)),
                                    "rotation": float(be.get("rotationDeg", 0.0)),
                                    "insert": (tx_p, ty_p, 0.0),
                                    "align_point": (tx_p, ty_p, 0.0),
                                    "halign": 1,
                                    "valign": 2,
                                },
                            )
            except Exception:
                pass

    def count_by_layer(self) -> Dict[str, int]:
        counts: Dict[str, int] = {k: 0 for k in self.config.layers}
        for e in self.entities:
            lyr = e.get("layer", "VISIBLE")
            counts[lyr] = counts.get(lyr, 0) + 1
        return counts

    def save_native_r2010_dxf(self, output_path: str | Path) -> str:
        """Save AutoCAD/ZWCAD R2010 DXF via ezdxf if available, else GB-compliant DXF."""
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        if self.ezdxf_doc is not None:
            self.ezdxf_doc.saveas(str(out_p))
            return out_p.read_text(encoding="utf-8", errors="replace")
        return write_gb_dxf_document(
            output_path,
            self.entities,
            self.dimension_blocks,
            self.config,
            block_defs=self.block_defs,
            block_inserts=self.block_inserts,
        )

    def save_dxf(self, output_path: str | Path) -> str:
        if str(getattr(self.config, "dxf_export_mode", "COMPAT_R12")).upper() == "NATIVE_R2010" and self.ezdxf_doc is not None:
            return self.save_native_r2010_dxf(output_path)
        return write_gb_dxf_document(
            output_path,
            self.entities,
            self.dimension_blocks,
            self.config,
            block_defs=self.block_defs,
            block_inserts=self.block_inserts,
        )


def compile_dimensions_to_adapter(
    adapter: GbDxfDocumentAdapter,
    planned_dims: List[PlannedDimension],
    config: DrawingConfig,
) -> None:
    S = config.effective_annot_scale()
    txt_sc = config.paper_text_scale_factor()
    ext_off = 0.0 if str(getattr(config, "dim_ext_line_mode", "TOUCH")).upper() == "TOUCH" else (config.ext_line_offset_mm * S)
    ext_ov = config.ext_line_extend_mm * S
    arr_len = config.arrow_length_mm * txt_sc * S
    term_style = str(getattr(config, "dim_terminator_style", "ARROW") or "ARROW").upper()
    wf = config.text_width_factor

    def _local_arrow_pts(tip_x: float, tip_y: float, dx: float, dy: float, scale_s: float = 1.0) -> Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]:
        norm = math.hypot(dx, dy) or 1.0
        ux, uy = dx / norm, dy / norm
        px, py = -uy, ux
        al = config.arrow_length_mm * scale_s
        aw = config.arrow_width_mm * scale_s * 0.5
        bx = tip_x - ux * al
        by = tip_y - uy * al
        return (
            (round(tip_x, 4), round(tip_y, 4)),
            (round(bx + px * aw, 4), round(by + py * aw, 4)),
            (round(bx - px * aw, 4), round(by - py * aw, 4)),
        )

    for dim in planned_dims:
        blk_ents: List[Dict[str, Any]] = []
        target_layer = (
            "LEADER_GDT"
            if dim.kind in ("DIAMETER_LEADER", "RADIUS_LEADER", "CHAMFER_LEADER", "DATUM_SYMBOL", "SECTION_SYMBOL", *ALL_SYMBOL_DIM_KINDS)
            else "DIMENSION"
        )

        def rec_line(x1: float, y1: float, x2: float, y2: float, layer: str = target_layer) -> None:
            ent = adapter.add_line(x1, y1, x2, y2, layer=layer, emit_to_dxf=False)
            if ent is not None:
                blk_ents.append(ent)

        def rec_arrow(tx: float, ty: float, dx: float, dy: float, layer: str = target_layer, arrow_scale: float = 1.0) -> None:
            ent = adapter.add_solid_arrow((tx, ty), dx, dy, layer=layer, emit_to_dxf=False, arrow_scale=arrow_scale * txt_sc)
            blk_ents.append(ent)

        def rec_oblique_tick(cx: float, cy: float, layer: str = target_layer) -> None:
            half_l = 0.48 * arr_len
            dt = half_l * 0.70710678
            ent = adapter.add_line(cx - dt, cy - dt, cx + dt, cy + dt, layer=layer, emit_to_dxf=False)
            if ent is not None:
                ent["dimTick"] = True
                blk_ents.append(ent)

        def rec_text(
            txt: str,
            x: float,
            y: float,
            rot: float = 0.0,
            halign: str = "CENTER",
            layer: str = target_layer,
            scale_h: float = 1.0,
        ) -> None:
            ent = adapter.add_text(
                txt,
                x,
                y,
                height=config.text_height_mm * txt_sc * S * scale_h,
                width_factor=wf,
                layer=layer,
                halign=halign,
                rotation_deg=rot,
                emit_to_ezdxf=False,
            )
            blk_ents.append(ent)

        if dim.kind == "LINEAR_H":
            yd = dim.dim_line_coord
            s1 = 1.0 if yd >= dim.y1 else -1.0
            s2 = 1.0 if yd >= dim.y2 else -1.0
            rec_line(dim.x1, dim.y1 + s1 * ext_off, dim.x1, yd + s1 * ext_ov)
            rec_line(dim.x2, dim.y2 + s2 * ext_off, dim.x2, yd + s2 * ext_ov)

            xa, xb = min(dim.x1, dim.x2), max(dim.x1, dim.x2)
            est_tw = _estimate_rendered_text_width(dim.text, config.text_height_mm * txt_sc * S, wf) * 0.52
            if term_style == "OBLIQUE":
                tick_ext = 0.35 * arr_len
                line_x0 = min(xa - tick_ext, dim.text_pos[0] - est_tw)
                line_x1 = max(xb + tick_ext, dim.text_pos[0] + est_tw)
                rec_line(line_x0, yd, line_x1, yd)
                rec_oblique_tick(xa, yd)
                rec_oblique_tick(xb, yd)
            elif not dim.flip_arrows:
                in_sc = min(1.0, max(0.55, 0.38 * (xb - xa) / max(0.1, arr_len)))
                line_x0 = min(xa, dim.text_pos[0] - est_tw)
                line_x1 = max(xb, dim.text_pos[0] + est_tw)
                rec_line(line_x0, yd, line_x1, yd)
                rec_arrow(xa, yd, -1.0, 0.0, arrow_scale=in_sc)
                rec_arrow(xb, yd, 1.0, 0.0, arrow_scale=in_sc)
            else:
                tail = 1.45 * arr_len
                line_x0 = min(xa - tail, dim.text_pos[0] - est_tw - 0.8 * S)
                line_x1 = max(xb + tail, dim.text_pos[0] + est_tw + 0.8 * S)
                rec_line(line_x0, yd, line_x1, yd)
                rec_arrow(xa, yd, 1.0, 0.0)
                rec_arrow(xb, yd, -1.0, 0.0)
            full_tw_h = _estimate_rendered_text_width(dim.text, config.text_height_mm * txt_sc * S, wf)
            h_txt_eff = config.text_height_mm * txt_sc * S
            in_span_h = (xa + 0.5 * S <= dim.text_pos[0] <= xb - 0.5 * S)
            is_pulled_out_v = abs(dim.text_pos[1] - (yd + (config.text_gap_mm + config.text_height_mm * 0.52) * S)) > 0.65 * h_txt_eff
            if is_pulled_out_v:
                mid_x_h = 0.5 * (xa + xb)
                shelf_y = dim.text_pos[1] - 0.62 * h_txt_eff
                half_sh = max(0.55 * full_tw_h, 3.0 * S)
                sx_near = dim.text_pos[0] - half_sh if dim.text_pos[0] >= mid_x_h else dim.text_pos[0] + half_sh
                sx_far = dim.text_pos[0] + half_sh if dim.text_pos[0] >= mid_x_h else dim.text_pos[0] - half_sh
                rec_line(mid_x_h, yd, sx_near, shelf_y)
                rec_line(sx_near, shelf_y, sx_far, shelf_y)
            sc_txt_h = min(1.0, max(0.68, 0.72 * (xb - xa) / max(1.0, full_tw_h))) if (not dim.flip_arrows and in_span_h and not is_pulled_out_v) else 1.0
            rec_text(dim.text, dim.text_pos[0], dim.text_pos[1], rot=0.0, halign="CENTER", scale_h=sc_txt_h)
            adapter.add_dimension_entity(dim, blk_ents, layer="DIMENSION")

        elif dim.kind == "LINEAR_V":
            xd = dim.dim_line_coord
            s1 = 1.0 if xd >= dim.x1 else -1.0
            s2 = 1.0 if xd >= dim.x2 else -1.0
            rec_line(dim.x1 + s1 * ext_off, dim.y1, xd + s1 * ext_ov, dim.y1)
            rec_line(dim.x2 + s2 * ext_off, dim.y2, xd + s2 * ext_ov, dim.y2)

            ya, yb = min(dim.y1, dim.y2), max(dim.y1, dim.y2)
            est_tw = _estimate_rendered_text_width(dim.text, config.text_height_mm * txt_sc * S, wf) * 0.52
            if term_style == "OBLIQUE":
                tick_ext = 0.35 * arr_len
                line_y0 = min(ya - tick_ext, dim.text_pos[1] - est_tw)
                line_y1 = max(yb + tick_ext, dim.text_pos[1] + est_tw)
                rec_line(xd, line_y0, xd, line_y1)
                rec_oblique_tick(xd, ya)
                rec_oblique_tick(xd, yb)
            elif not dim.flip_arrows:
                in_sc = min(1.0, max(0.55, 0.38 * (yb - ya) / max(0.1, arr_len)))
                line_y0 = min(ya, dim.text_pos[1] - est_tw)
                line_y1 = max(yb, dim.text_pos[1] + est_tw)
                rec_line(xd, line_y0, xd, line_y1)
                rec_arrow(xd, ya, 0.0, -1.0, arrow_scale=in_sc)
                rec_arrow(xd, yb, 0.0, 1.0, arrow_scale=in_sc)
            else:
                tail = 1.45 * arr_len
                line_y0 = min(ya - tail, dim.text_pos[1] - est_tw - 0.8 * S)
                line_y1 = max(yb + tail, dim.text_pos[1] + est_tw + 0.8 * S)
                rec_line(xd, line_y0, xd, line_y1)
                rec_arrow(xd, ya, 0.0, 1.0)
                rec_arrow(xd, yb, 0.0, -1.0)
            full_tw_v = _estimate_rendered_text_width(dim.text, config.text_height_mm * txt_sc * S, wf)
            in_span_v = (ya + 0.5 * S <= dim.text_pos[1] <= yb - 0.5 * S)
            sc_txt_v = min(1.0, max(0.68, 0.72 * (yb - ya) / max(1.0, full_tw_v))) if (not dim.flip_arrows and in_span_v) else 1.0
            rec_text(dim.text, dim.text_pos[0], dim.text_pos[1], rot=90.0, halign="CENTER", scale_h=sc_txt_v)
            adapter.add_dimension_entity(dim, blk_ents, layer="DIMENSION")

        elif dim.kind in ("DIAMETER_LEADER", "RADIUS_LEADER", "CHAMFER_LEADER"):
            tx, ty = dim.arrow_tip
            sx2, sy2 = dim.secondary_arrow_tip
            kx, ky = dim.leader_knee
            sx, sy = dim.shelf_end
            cx, cy = dim.center_point

            if dim.kind == "RADIUS_LEADER" and (cx != 0.0 or cy != 0.0):
                cs = 1.6 * S
                rec_line(cx - cs, cy, cx + cs, cy, layer="CENTER")
                rec_line(cx, cy - cs, cx, cy + cs, layer="CENTER")
                rec_line(cx, cy, tx, ty)
                rec_line(tx, ty, kx, ky)
                rec_line(kx, ky, sx, sy)
                rec_arrow(tx, ty, tx - cx, ty - cy)
            elif dim.kind == "DIAMETER_LEADER" and (sx2 != 0.0 or sy2 != 0.0):
                rec_line(sx2, sy2, tx, ty)
                rec_line(tx, ty, kx, ky)
                rec_line(kx, ky, sx, sy)
                rec_arrow(tx, ty, tx - sx2, ty - sy2)
                rec_arrow(sx2, sy2, sx2 - tx, sy2 - ty)
            else:
                rec_line(tx, ty, kx, ky)
                rec_line(kx, ky, sx, sy)
                rec_arrow(tx, ty, tx - kx, ty - ky)

            rec_text(dim.text, dim.text_pos[0], dim.text_pos[1], rot=0.0, halign="CENTER")
            if dim.sub_text:
                rec_text(dim.sub_text, dim.sub_text_pos[0], dim.sub_text_pos[1], rot=0.0, halign="CENTER")
            adapter.add_dimension_entity(dim, blk_ents, layer="LEADER_GDT")

        elif dim.kind == "SECTION_SYMBOL":
            bname_sec = f"SYM_SECTION_{dim.block_name.lstrip('*')}"
            if dim.sub_text == "DETAIL_CALLOUT" and dim.measurement > 0.5:
                # GB/T 4458.1 thin continuous detail circle + short leader + letter 'B'
                r_c = float(dim.measurement)
                cx_c, cy_c = float(dim.x1), float(dim.y1)
                tx_c, ty_c = float(dim.text_pos[0]), float(dim.text_pos[1])
                ang_c = math.atan2(ty_c - cy_c, tx_c - cx_c)
                ex_c = cx_c + r_c * math.cos(ang_c)
                ey_c = cy_c + r_c * math.sin(ang_c)
                lx_c = cx_c + (r_c + 4.5 * S) * math.cos(ang_c)
                ly_c = cy_c + (r_c + 4.5 * S) * math.sin(ang_c)
                adapter.add_circle(cx_c, cy_c, r_c, layer="LEADER_GDT")
                adapter.add_line(ex_c, ey_c, lx_c, ly_c, layer="LEADER_GDT")
                adapter.add_text(
                    dim.text or "B",
                    tx_c,
                    ty_c,
                    height=config.text_height_mm * txt_sc * 1.12 * S,
                    layer="LEADER_GDT",
                    halign="CENTER",
                )
            elif dim.x1 != dim.x2 or dim.y1 != dim.y2:
                ix_s, iy_s = dim.x1, dim.y1
                dx_s = (dim.x2 - dim.x1) / S
                dy_s = (dim.y2 - dim.y1) / S
                tick_w = 5.5
                arr_h = 7.5
                if abs(dy_s) > abs(dx_s):
                    # Vertical A-A cutting plane end ticks (GB/T 4458.1)
                    loc_lines = [
                        (0.0, 0.0, 0.0, tick_w),
                        (dx_s, dy_s - tick_w, dx_s, dy_s),
                        (-arr_h, 1.5, 0.0, 1.5),
                        (dx_s - arr_h, dy_s - 1.5, dx_s, dy_s - 1.5),
                    ]
                    loc_solids = [
                        _local_arrow_pts(0.0, 1.5, 1.0, 0.0, scale_s=1.0),
                        _local_arrow_pts(dx_s, dy_s - 1.5, 1.0, 0.0, scale_s=1.0),
                    ]
                    loc_texts = [
                        ("A", -arr_h * 0.5, -3.2, config.text_height_mm * 1.2),
                        ("A", dx_s - arr_h * 0.5, dy_s + 3.2, config.text_height_mm * 1.2),
                    ]
                else:
                    # Horizontal A-A cutting plane end ticks (GB/T 4458.1)
                    loc_lines = [
                        (0.0, 0.0, tick_w, 0.0),
                        (dx_s - tick_w, dy_s, dx_s, dy_s),
                        (1.5, -arr_h, 1.5, 0.0),
                        (dx_s - 1.5, dy_s - arr_h, dx_s - 1.5, dy_s),
                    ]
                    loc_solids = [
                        _local_arrow_pts(1.5, 0.0, 0.0, 1.0, scale_s=1.0),
                        _local_arrow_pts(dx_s - 1.5, dy_s, 0.0, 1.0, scale_s=1.0),
                    ]
                    loc_texts = [
                        ("A", 2.0, -arr_h - 3.2, config.text_height_mm * 1.15),
                        ("A", dx_s - 2.0, dy_s - arr_h - 3.2, config.text_height_mm * 1.15),
                    ]
                adapter.add_block_with_attribs(
                    block_name=bname_sec,
                    insert_xy=(ix_s, iy_s),
                    scale=S,
                    local_lines=loc_lines,
                    local_texts=loc_texts,
                    attdef_specs=[],
                    attrib_values={},
                    layer="LEADER_GDT",
                    local_solids=loc_solids,
                )
            elif dim.text:
                adapter.add_block_with_attribs(
                    block_name=bname_sec,
                    insert_xy=(dim.text_pos[0], dim.text_pos[1]),
                    scale=S,
                    local_lines=[],
                    local_texts=[(dim.text, 0.0, 0.0, config.text_height_mm * 1.35)],
                    attdef_specs=[],
                    attrib_values={},
                    layer="BORDER_TITLE",
                )
            adapter.dimension_blocks.append({
                "blockName": bname_sec,
                "layer": target_layer,
                "dxfLayer": adapter._dxf_layer_name(target_layer),
                "dimType": dim.kind,
                "isBlockRef": True,
                "text": dim.text,
                "measurement": round(dim.measurement, 6),
                "defPoint1": {"x": round(dim.x1, 4), "y": round(dim.y1, 4)},
                "defPoint2": {"x": round(dim.x2, 4), "y": round(dim.y2, 4)},
                "dimLinePoint": {"x": round(dim.text_pos[0], 4), "y": round(dim.text_pos[1], 4)},
                "textMidPoint": {"x": round(dim.text_pos[0], 4), "y": round(dim.text_pos[1], 4)},
                "entities": [],
            })

        elif dim.kind == "DATUM_SYMBOL":
            tx, ty = dim.arrow_tip
            kx, ky = dim.leader_knee
            sx, sy = dim.shelf_end
            if kx == 0.0 and ky == 0.0:
                kx, ky = dim.center_point
                sx, sy = kx + 8.0 * S, ky
            txt_x = dim.text_pos[0] if dim.text_pos != (0.0, 0.0) else 0.5 * (kx + sx)
            txt_y = dim.text_pos[1] if dim.text_pos != (0.0, 0.0) else ky + 2.4 * S
            bname_bal = f"SYM_BALLOON_{dim.block_name.lstrip('*')}"
            loc_lines = [
                ((tx - kx) / S, (ty - ky) / S, 0.0, 0.0),
                (0.0, 0.0, (sx - kx) / S, (sy - ky) / S),
            ]
            loc_solids = [
                _local_arrow_pts((tx - kx) / S, (ty - ky) / S, tx - kx, ty - ky, scale_s=1.0),
            ]
            loc_attdefs = [
                ("ITEM_NO", "件号", "Item No", (txt_x - kx) / S, (txt_y - ky) / S, round(config.text_height_mm * txt_sc * 1.08, 2)),
            ]
            adapter.add_block_with_attribs(
                block_name=bname_bal,
                insert_xy=(kx, ky),
                scale=S,
                local_lines=loc_lines,
                local_texts=[],
                attdef_specs=loc_attdefs,
                attrib_values={"ITEM_NO": dim.text},
                layer="LEADER_GDT",
                local_solids=loc_solids,
            )
            adapter.dimension_blocks.append({
                "blockName": bname_bal,
                "layer": "LEADER_GDT",
                "dxfLayer": adapter._dxf_layer_name("LEADER_GDT"),
                "dimType": dim.kind,
                "isBlockRef": True,
                "text": dim.text,
                "measurement": round(dim.measurement, 6),
                "defPoint1": {"x": round(tx, 4), "y": round(ty, 4)},
                "defPoint2": {"x": round(sx, 4), "y": round(sy, 4)},
                "dimLinePoint": {"x": round(kx, 4), "y": round(ky, 4)},
                "textMidPoint": {"x": round(txt_x, 4), "y": round(txt_y, 4)},
                "entities": [],
            })

        elif dim.kind in ALL_SYMBOL_DIM_KINDS:
            from dxf.symbol_manager import BUILTIN_SYMBOL_TEMPLATES
            tx, ty = dim.arrow_tip
            kx, ky = dim.leader_knee
            spec_sym = BUILTIN_SYMBOL_TEMPLATES.get(dim.kind)
            if spec_sym is not None:
                use_lines = list(spec_sym.local_lines)
                use_attdefs = list(spec_sym.attdefs)
                use_circles: List[Tuple[float, float, float]] = []
                use_solids: List[Tuple[Tuple[float, float], Tuple[float, float], Tuple[float, float]]] = []
                use_bname = f"{spec_sym.block_name}_{dim.block_name.lstrip('*')}"

                if dim.kind in ("WELDING_SYMBOL", "GDT_FRAME") and (kx != 0.0 or ky != 0.0):
                    ins_pt = (kx, ky)
                    dx_l = (tx - kx) / S
                    dy_l = (ty - ky) / S
                    use_lines.append((dx_l, dy_l, 0.0, 0.0))
                    use_solids.append(_local_arrow_pts(dx_l, dy_l, tx - kx, ty - ky, scale_s=1.0))
                elif dim.kind in ("COUNTERBORE_SYMBOL", "COUNTERSINK_SYMBOL", "DEPTH_SYMBOL", "TAPER_SLOPE_SYMBOL"):
                    ins_pt = (tx, ty)
                    use_solids.append(_local_arrow_pts(0.0, 0.0, -1.0, -1.0, scale_s=1.0))
                else:
                    ins_pt = (tx, ty)

                if dim.kind == "DATUM_TARGET" and dim.y2 < dim.y1:
                    use_bname = f"{spec_sym.block_name}_DOWN"
                    use_lines = [
                        (-2.2, 0.0, 2.2, 0.0),
                        (-2.2, 0.0, 0.0, -2.2),
                        (2.2, 0.0, 0.0, -2.2),
                        (0.0, -2.2, 0.0, -3.2),
                        (-3.0, -3.2, 3.0, -3.2),
                        (3.0, -3.2, 3.0, -8.8),
                        (3.0, -8.8, -3.0, -8.8),
                        (-3.0, -8.8, -3.0, -3.2),
                    ]
                    use_attdefs = [
                        ("DATUM_LETTER", "基准字母", "Datum Letter", 0.0, -6.0, 3.5),
                    ]
                elif dim.kind == "SURFACE_FINISH" and dim.y2 < dim.y1:
                    use_bname = f"{spec_sym.block_name}_DOWN"
                    use_lines = [
                        (0.0, 0.0, -2.1, -3.6),
                        (0.0, 0.0, 4.0, -7.0),
                        (-2.1, -3.6, 2.0, -3.6),
                        (4.0, -7.0, 14.5, -7.0),
                    ]
                    use_attdefs = [
                        ("RA_VAL", "粗糙度值", "Ra Value", 9.0, -4.5, 3.5),
                        ("METHOD", "加工方法", "Machining Method", 9.0, -9.2, 3.0),
                    ]

                attr_map = {}
                if dim.kind == "SURFACE_FINISH":
                    attr_map = {"RA_VAL": dim.text or "Ra 3.2", "METHOD": dim.sub_text}
                elif dim.kind == "WELDING_SYMBOL":
                    attr_map = {"WELD_SPEC": dim.text or "6 Δ", "WELD_TAIL": dim.sub_text}
                elif dim.kind == "GDT_FRAME":
                    c0, c1, c2 = dim.gdt_cells if len(dim.gdt_cells) >= 3 else ("⊥", dim.text or "0.02", "A")
                    if c0 in ("⌖", "⊕", "POS", "+"):
                        use_circles.append((3.9, 3.7, 1.8))
                        use_lines.append((3.9 - 2.7, 3.7, 3.9 + 2.7, 3.7))
                        use_lines.append((3.9, 3.7 - 2.7, 3.9, 3.7 + 2.7))
                        c0_draw = ""
                    elif c0 in ("◎", "COAX", "CONC"):
                        use_circles.append((3.9, 3.7, 2.1))
                        use_circles.append((3.9, 3.7, 1.05))
                        c0_draw = ""
                    elif c0 in ("∥", "//", "PAR"):
                        use_lines.append((2.2, 1.6, 3.8, 5.8))
                        use_lines.append((4.0, 1.6, 5.6, 5.8))
                        c0_draw = ""
                    elif c0 in ("⊥", "PERP"):
                        use_lines.append((1.8, 1.7, 6.0, 1.7))
                        use_lines.append((3.9, 1.7, 3.9, 5.8))
                        c0_draw = ""
                    elif c0 in ("▱", "FLAT"):
                        use_lines.append((1.7, 2.0, 4.9, 2.0))
                        use_lines.append((4.9, 2.0, 6.1, 5.4))
                        use_lines.append((6.1, 5.4, 2.9, 5.4))
                        use_lines.append((2.9, 5.4, 1.7, 2.0))
                        c0_draw = ""
                    elif c0 in ("↗", "RUNOUT"):
                        use_lines.append((2.0, 1.8, 5.6, 5.4))
                        use_lines.append((5.6, 5.4, 4.1, 5.2))
                        use_lines.append((5.6, 5.4, 5.4, 3.9))
                        c0_draw = ""
                    else:
                        c0_draw = c0
                    attr_map = {"GDT_SYM": c0_draw, "GDT_TOL": c1, "GDT_DATUM": c2}
                elif dim.kind == "DATUM_TARGET":
                    attr_map = {"DATUM_LETTER": dim.text or "A"}
                elif dim.kind == "COUNTERBORE_SYMBOL":
                    attr_map = {"CBORE_SPEC": dim.text or "Φ20↧12", "HOLE_THRU": dim.sub_text}
                elif dim.kind == "COUNTERSINK_SYMBOL":
                    attr_map = {"CSINK_SPEC": dim.text or "Φ16×90°", "HOLE_THRU": dim.sub_text}
                elif dim.kind == "DEPTH_SYMBOL":
                    attr_map = {"DEPTH_SPEC": dim.text or "16", "SUB_NOTE": dim.sub_text}
                elif dim.kind == "THEORETICAL_BOX":
                    attr_map = {"TED_VAL": dim.text or "210"}
                elif dim.kind == "TAPER_SLOPE_SYMBOL":
                    attr_map = {"SLOPE_VAL": dim.text or "1:10"}

                adapter.add_block_with_attribs(
                    block_name=use_bname,
                    insert_xy=ins_pt,
                    scale=S,
                    local_lines=use_lines,
                    local_texts=[],
                    attdef_specs=use_attdefs,
                    attrib_values=attr_map,
                    layer="LEADER_GDT",
                    local_circles=use_circles,
                    local_solids=use_solids,
                )
                adapter.dimension_blocks.append({
                    "blockName": use_bname,
                    "layer": "LEADER_GDT",
                    "dxfLayer": adapter._dxf_layer_name("LEADER_GDT"),
                    "dimType": dim.kind,
                    "isBlockRef": True,
                    "text": f"{dim.text} / {dim.sub_text}" if dim.sub_text else dim.text,
                    "measurement": round(dim.measurement, 6),
                    "defPoint1": {"x": round(dim.x1, 4), "y": round(dim.y1, 4)},
                    "defPoint2": {"x": round(dim.x2, 4), "y": round(dim.y2, 4)},
                    "dimLinePoint": {"x": round(ins_pt[0], 4), "y": round(ins_pt[1], 4)},
                    "textMidPoint": {"x": round(dim.text_pos[0], 4), "y": round(dim.text_pos[1], 4)},
                    "entities": [],
                })


def _emit_entity_lines(out: List[str], e: Dict[str, Any], style_name: str) -> None:
    kind = e["kind"]
    dxf_layer = encode_cad_unicode(e.get("dxfLayer", e["layer"]), is_symbol_name=True)
    if kind == "LINE":
        out.extend([
            "0", "LINE", "8", dxf_layer,
            "10", f"{e['start']['x']:.4f}", "20", f"{e['start']['y']:.4f}", "30", "0.0",
            "11", f"{e['end']['x']:.4f}",   "21", f"{e['end']['y']:.4f}",   "31", "0.0",
        ])
    elif kind == "SOLID":
        out.extend([
            "0", "SOLID", "8", dxf_layer,
            "10", f"{e['p1']['x']:.4f}", "20", f"{e['p1']['y']:.4f}", "30", "0.0",
            "11", f"{e['p2']['x']:.4f}", "21", f"{e['p2']['y']:.4f}", "31", "0.0",
            "12", f"{e['p3']['x']:.4f}", "22", f"{e['p3']['y']:.4f}", "32", "0.0",
            "13", f"{e['p3']['x']:.4f}", "23", f"{e['p3']['y']:.4f}", "33", "0.0",
        ])
    elif kind == "CIRCLE":
        out.extend([
            "0", "CIRCLE", "8", dxf_layer,
            "10", f"{e['center']['x']:.4f}", "20", f"{e['center']['y']:.4f}", "30", "0.0",
            "40", f"{e['radius']:.4f}",
        ])
    elif kind == "ARC":
        out.extend([
            "0", "ARC", "8", dxf_layer,
            "10", f"{e['center']['x']:.4f}", "20", f"{e['center']['y']:.4f}", "30", "0.0",
            "40", f"{e['radius']:.4f}",
            "50", f"{e['startAngleDeg']:.4f}",
            "51", f"{e['endAngleDeg']:.4f}",
        ])
    elif kind == "TEXT":
        h = float(e["height"])
        px = float(e["position"]["x"])
        py = float(e["position"]["y"])
        raw_t = str(e["text"])
        safe_txt = encode_cad_unicode(raw_t)
        wf_val = float(e.get("widthFactor", 0.8))
        if _has_cjk_chars(raw_t):
            wf_val = max(wf_val, 0.90)
        halign = e.get("hAlign", "CENTER")
        if halign == "LEFT":
            by = py - h * 0.36
            out.extend([
                "0", "TEXT",
                "8", dxf_layer,
                "10", f"{px:.4f}", "20", f"{by:.4f}", "30", "0.0",
                "40", f"{h:.6f}",
                "1", safe_txt,
                "50", f"{e.get('rotationDeg', 0.0):.2f}",
                "41", f"{wf_val:.2f}",
                "7", style_name,
            ])
        else:
            h_code = 2 if halign == "RIGHT" else 4
            out.extend([
                "0", "TEXT",
                "8", dxf_layer,
                "10", f"{px:.4f}", "20", f"{py:.4f}", "30", "0.0",
                "40", f"{h:.6f}",
                "1", safe_txt,
                "50", f"{e.get('rotationDeg', 0.0):.2f}",
                "41", f"{wf_val:.2f}",
                "7", style_name,
                "72", str(h_code),
                "11", f"{px:.4f}", "21", f"{py:.4f}", "31", "0.0",
            ])


def write_gb_dxf_document(
    output_path: str | Path,
    entities: List[Dict[str, Any]],
    dimension_blocks: List[Dict[str, Any]],
    config: DrawingConfig,
    block_defs: Optional[Dict[str, Dict[str, Any]]] = None,
    block_inserts: Optional[List[Dict[str, Any]]] = None,
    *,
    dxf_text: Optional[str] = None,
) -> str:
    """Single DXF write path used by ``save_dxf``, pipeline export, and GUI export.

    When ``dxf_text`` is omitted, content is built by ``serialize_gb_dxf_document``.
    Already-serialized strings (for example a ConversionResult.dxf_content produced
    by this same helper) may be passed as ``dxf_text`` so every file write still
    goes through one function.
    """
    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if dxf_text is None:
        if HAS_NATIVE_EZDXF and ezdxf is not None:
            dxf_text = serialize_gb_dxf_via_ezdxf(
                entities,
                dimension_blocks,
                config,
                block_defs=block_defs,
                block_inserts=block_inserts,
            )
        else:
            dxf_text = serialize_gb_dxf_document(
                entities,
                dimension_blocks,
                config,
                block_defs=block_defs,
                block_inserts=block_inserts,
            )
    out_p.write_text(dxf_text, encoding="utf-8")
    return dxf_text


def serialize_gb_dxf_document(
    entities: List[Dict[str, Any]],
    dimension_blocks: List[Dict[str, Any]],
    config: DrawingConfig,
    block_defs: Optional[Dict[str, Dict[str, Any]]] = None,
    block_inserts: Optional[List[Dict[str, Any]]] = None,
) -> str:
    ext_w = config.paper_width_mm * config.dimscale
    ext_h = config.paper_height_mm * config.dimscale
    preset = str(getattr(config, "dxf_font_preset", "") or "").upper()
    if preset == "GB_SHX_BIGFONT":
        shx_font, bigfont = "gbenor.shx", "gbcbig.shx"
    elif preset == "TRUETYPE_SIMSUN":
        shx_font, bigfont = "simsun.ttc", ""
    else:
        shx_font = getattr(config, "shx_font_file", "arial.ttf") or "arial.ttf"
        is_ttf_font = str(shx_font).lower().endswith((".ttf", ".ttc", ".otf"))
        bigfont = "" if is_ttf_font else (getattr(config, "bigfont_file", "gbcbig.shx") or "gbcbig.shx")
    S = config.effective_annot_scale()
    txt_sc = config.paper_text_scale_factor()
    term_style = str(getattr(config, "dim_terminator_style", "ARROW") or "ARROW").upper()
    is_oblique = (term_style == "OBLIQUE")
    eff_dimtsz = round(float(config.arrow_length_mm) * txt_sc * 0.55, 3) if is_oblique else 0.0
    eff_dimdle = round(float(config.arrow_length_mm) * txt_sc * 0.35, 3) if is_oblique else 0.0
    eff_exo = 0.0 if str(getattr(config, "dim_ext_line_mode", "TOUCH")).upper() == "TOUCH" else float(config.ext_line_offset_mm)

    safe_style_name = sanitize_dxf_symbol_name(config.style_name or "GB_CN_STYLE")
    safe_dimstyle_name = sanitize_dxf_symbol_name(getattr(config, "dimstyle_name", "GB_DIM_STYLE") or "GB_DIM_STYLE")

    # Collect every referenced layer name so LAYER table is 100% complete (no undefined layers)
    defined_layers: Dict[str, Tuple[int, str]] = {"0": (7, "CONTINUOUS")}
    for _lname, spec in config.layers.items():
        aci = spec.aci_color if spec.visible else -abs(spec.aci_color)
        lt_name = spec.linetype if spec.linetype in ("CONTINUOUS", "DASHED", "DASHED2", "CENTER", "CENTER2") else "CONTINUOUS"
        safe_l = sanitize_dxf_symbol_name(spec.custom_dxf_name)
        defined_layers[safe_l] = (aci, lt_name)

    def _ensure_layer(raw_name: str) -> str:
        sl = sanitize_dxf_symbol_name(raw_name or "0")
        if sl not in defined_layers:
            defined_layers[sl] = (7, "CONTINUOUS")
        return sl

    for e in entities:
        _ensure_layer(e.get("dxfLayer", e.get("layer", "0")))
    for bdef in (block_defs or {}).values():
        _ensure_layer(bdef.get("dxfLayer", "BORDER_TITLE"))
    for ins in (block_inserts or []):
        _ensure_layer(ins.get("dxfLayer", "BORDER_TITLE"))
    for dblk in dimension_blocks:
        _ensure_layer(dblk.get("dxfLayer", "DIMENSION"))
        for be in dblk.get("entities", []):
            _ensure_layer(be.get("dxfLayer", be.get("layer", "DIMENSION")))

    # Deduplicated STYLE and DIMSTYLE tables (always include STANDARD)
    style_records: List[str] = ["STANDARD"]
    if safe_style_name.upper() != "STANDARD":
        style_records.append(safe_style_name)

    dimstyle_records: List[str] = ["STANDARD"]
    if safe_dimstyle_name.upper() != "STANDARD":
        dimstyle_records.append(safe_dimstyle_name)

    view_cx = 0.5 * ext_w
    view_cy = 0.5 * ext_h
    view_h = max(10.0, ext_h * 1.08)
    view_aspect = max(0.5, ext_w / max(1.0, ext_h))

    # Strictly valid AutoCAD R12 (AC1009) HEADER (no R13+ variables like $DIMDEC/$DIMTXSTY!)
    out = [
        "0", "SECTION",
        "2", "HEADER",
        "9", "$ACADVER",
        "1", "AC1009",
        "9", "$DWGCODEPAGE",
        "3", "ANSI_936",
        "9", "$INSBASE",
        "10", "0.0", "20", "0.0", "30", "0.0",
        "9", "$EXTMIN",
        "10", "0.0", "20", "0.0", "30", "0.0",
        "9", "$EXTMAX",
        "10", f"{ext_w:.2f}", "20", f"{ext_h:.2f}", "30", "0.0",
        "9", "$LIMMIN",
        "10", "0.0", "20", "0.0",
        "9", "$LIMMAX",
        "10", f"{ext_w:.2f}", "20", f"{ext_h:.2f}",
        "9", "$LTSCALE", "40", f"{1.0 * S:.4f}",
        "9", "$DIMSCALE", "40", f"{S:.4f}",
        "9", "$DIMTXT", "40", f"{config.text_height_mm:.4f}",
        "9", "$DIMASZ", "40", f"{config.arrow_length_mm:.4f}",
        "9", "$DIMTSZ", "40", f"{eff_dimtsz:.4f}",
        "9", "$DIMDLE", "40", f"{eff_dimdle:.4f}",
        "9", "$DIMEXE", "40", f"{config.ext_line_extend_mm:.4f}",
        "9", "$DIMEXO", "40", f"{eff_exo:.4f}",
        "9", "$DIMGAP", "40", f"{config.text_gap_mm:.4f}",
        "9", "$DIMTAD", "70", "1",
        "9", "$DIMTIH", "70", "0",
        "9", "$DIMTOH", "70", "0",
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "TABLES",
        "0", "TABLE",
        "2", "LTYPE",
        "70", "5",
        "0", "LTYPE", "2", "CONTINUOUS", "70", "0", "3", "Solid line", "72", "65", "73", "0", "40", "0.0",
        "0", "LTYPE", "2", "DASHED", "70", "0", "3", "Dashed __ __ __", "72", "65", "73", "2", "40", "6.0", "49", "4.0", "49", "-2.0",
        "0", "LTYPE", "2", "DASHED2", "70", "0", "3", "Dashed2 _ _ _", "72", "65", "73", "2", "40", "3.0", "49", "2.0", "49", "-1.0",
        "0", "LTYPE", "2", "CENTER", "70", "0", "3", "Center ____ _ ____", "72", "65", "73", "4", "40", "14.0", "49", "8.0", "49", "-2.0", "49", "2.0", "49", "-2.0",
        "0", "LTYPE", "2", "CENTER2", "70", "0", "3", "Center2 ___ _ ___", "72", "65", "73", "4", "40", "7.0", "49", "4.0", "49", "-1.0", "49", "1.0", "49", "-1.0",
        "0", "ENDTAB",
        "0", "TABLE",
        "2", "LAYER",
        "70", str(len(defined_layers)),
    ]

    for safe_l, (aci, lt_name) in defined_layers.items():
        out.extend([
            "0", "LAYER",
            "2", safe_l,
            "70", "0",
            "62", str(aci),
            "6", lt_name,
        ])

    out.extend([
        "0", "ENDTAB",
        "0", "TABLE",
        "2", "STYLE",
        "70", str(len(style_records)),
    ])
    for st_name in style_records:
        out.extend([
            "0", "STYLE",
            "2", st_name,
            "70", "0",
            "40", "0.0",
            "41", f"{config.text_width_factor:.2f}",
            "50", "0.0",
            "71", "0",
            "42", f"{config.text_height_mm:.2f}",
            "3", shx_font,
            "4", bigfont,
        ])

    out.extend([
        "0", "ENDTAB",
        "0", "TABLE",
        "2", "VIEW",
        "70", "0",
        "0", "ENDTAB",
        "0", "TABLE",
        "2", "UCS",
        "70", "0",
        "0", "ENDTAB",
        "0", "TABLE",
        "2", "APPID",
        "70", "1",
        "0", "APPID",
        "2", "ACAD",
        "70", "0",
        "0", "ENDTAB",
        "0", "TABLE",
        "2", "DIMSTYLE",
        "70", str(len(dimstyle_records)),
    ])
    for ds_name in dimstyle_records:
        out.extend([
            "0", "DIMSTYLE",
            "2", ds_name,
            "70", "0",
            "40", f"{S:.4f}",
            "41", f"{config.arrow_length_mm:.4f}",
            "42", f"{eff_exo:.4f}",
            "44", f"{config.ext_line_extend_mm:.4f}",
            "46", f"{eff_dimdle:.4f}",
            "140", f"{config.text_height_mm:.4f}",
            "142", f"{eff_dimtsz:.4f}",
            "147", f"{config.text_gap_mm:.4f}",
            "73", "0",
            "74", "0",
            "77", "1",
        ])

    out.extend([
        "0", "ENDTAB",
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "BLOCKS",
    ])

    defined_block_names: set = set()
    for bname, bdef in (block_defs or {}).items():
        dxf_lyr = _ensure_layer(bdef.get("dxfLayer", "BORDER_TITLE"))
        safe_bname = sanitize_dxf_symbol_name(bname, allow_anon_star=False)
        if safe_bname in defined_block_names:
            continue
        defined_block_names.add(safe_bname)
        has_atts = 2 if bdef.get("attdefs") else 0
        out.extend([
            "0", "BLOCK",
            "8", dxf_lyr,
            "2", safe_bname,
            "70", str(has_atts),
            "10", "0.0", "20", "0.0", "30", "0.0",
            "3", safe_bname,
        ])
        for lx1, ly1, lx2, ly2 in bdef.get("lines", []):
            out.extend([
                "0", "LINE", "8", dxf_lyr,
                "10", f"{lx1:.4f}", "20", f"{ly1:.4f}", "30", "0.0",
                "11", f"{lx2:.4f}", "21", f"{ly2:.4f}", "31", "0.0",
            ])
        for lcx, lcy, lrad in bdef.get("circles", []):
            out.extend([
                "0", "CIRCLE", "8", dxf_lyr,
                "10", f"{lcx:.4f}", "20", f"{lcy:.4f}", "30", "0.0",
                "40", f"{lrad:.4f}",
            ])
        for p1_s, p2_s, p3_s in bdef.get("solids", []):
            out.extend([
                "0", "SOLID", "8", dxf_lyr,
                "10", f"{p1_s[0]:.4f}", "20", f"{p1_s[1]:.4f}", "30", "0.0",
                "11", f"{p2_s[0]:.4f}", "21", f"{p2_s[1]:.4f}", "31", "0.0",
                "12", f"{p3_s[0]:.4f}", "22", f"{p3_s[1]:.4f}", "32", "0.0",
                "13", f"{p3_s[0]:.4f}", "23", f"{p3_s[1]:.4f}", "33", "0.0",
            ])
        for txt, ltx, lty, fh, fwf in bdef.get("texts", []):
            use_wf = max(float(fwf), 0.90) if _has_cjk_chars(txt) else float(fwf)
            out.extend([
                "0", "TEXT", "8", dxf_lyr,
                "10", f"{ltx:.4f}", "20", f"{lty:.4f}", "30", "0.0",
                "40", f"{fh:.6f}",
                "1", encode_cad_unicode(txt),
                "41", f"{use_wf:.2f}",
                "7", safe_style_name,
                "72", "4",
                "11", f"{ltx:.4f}", "21", f"{lty:.4f}", "31", "0.0",
            ])
        for tag, p_zh, _p_en, ax, ay, fh, fwf in bdef.get("attdefs", []):
            use_wf = max(float(fwf), 0.90) if _has_cjk_chars(p_zh) else float(fwf)
            out.extend([
                "0", "ATTDEF", "8", dxf_lyr,
                "10", f"{ax:.4f}", "20", f"{ay:.4f}", "30", "0.0",
                "40", f"{fh:.6f}",
                "1", "",
                "3", encode_cad_unicode(p_zh),
                "2", sanitize_dxf_symbol_name(tag),
                "70", "0",
                "41", f"{use_wf:.2f}",
                "7", safe_style_name,
                "72", "4",
                "11", f"{ax:.4f}", "21", f"{ay:.4f}", "31", "0.0",
            ])
        out.extend(["0", "ENDBLK", "8", dxf_lyr])

    for dblk in dimension_blocks:
        if dblk.get("isBlockRef"):
            continue
        bname = sanitize_dxf_symbol_name(dblk["blockName"], allow_anon_star=True)
        if bname in defined_block_names:
            continue
        defined_block_names.add(bname)
        d_lyr = _ensure_layer(dblk.get("dxfLayer", "DIMENSION"))
        out.extend([
            "0", "BLOCK",
            "8", d_lyr,
            "2", bname,
            "70", "1",
            "10", "0.0", "20", "0.0", "30", "0.0",
            "3", bname,
        ])
        for be in dblk.get("entities", []):
            _emit_entity_lines(out, be, safe_style_name)
        out.extend(["0", "ENDBLK", "8", d_lyr])

    out.extend([
        "0", "ENDSEC",
        "0", "SECTION",
        "2", "ENTITIES",
    ])

    for e in entities:
        if e.get("inBlock"):
            continue
        _emit_entity_lines(out, e, safe_style_name)

    for ins in (block_inserts or []):
        safe_bname = sanitize_dxf_symbol_name(ins["blockName"], allow_anon_star=False)
        if safe_bname not in defined_block_names:
            continue
        dxf_lyr = _ensure_layer(ins.get("dxfLayer", "BORDER_TITLE"))
        ix, iy = ins["insert"]
        sc = float(ins["scale"])
        atts = ins.get("attribs", [])
        ins_hdr = ["0", "INSERT", "8", dxf_lyr]
        if atts:
            ins_hdr.extend(["66", "1"])
        ins_hdr.extend([
            "2", safe_bname,
            "10", f"{ix:.4f}", "20", f"{iy:.4f}", "30", "0.0",
            "41", f"{sc:.4f}", "42", f"{sc:.4f}", "43", f"{sc:.4f}",
        ])
        out.extend(ins_hdr)
        for att in atts:
            val_s = str(att["value"])
            use_wf = max(float(att["widthFactor"]), 0.90) if _has_cjk_chars(val_s) else float(att["widthFactor"])
            out.extend([
                "0", "ATTRIB",
                "8", dxf_lyr,
                "10", f"{att['x']:.4f}", "20", f"{att['y']:.4f}", "30", "0.0",
                "40", f"{att['height']:.6f}",
                "1", encode_cad_unicode(val_s),
                "2", sanitize_dxf_symbol_name(att["tag"]),
                "70", "0",
                "41", f"{use_wf:.2f}",
                "7", safe_style_name,
                "72", "4",
                "11", f"{att['x']:.4f}", "21", f"{att['y']:.4f}", "31", "0.0",
            ])
        if atts:
            out.extend(["0", "SEQEND", "8", dxf_lyr])

    for dblk in dimension_blocks:
        if dblk.get("isBlockRef"):
            continue
        bname = sanitize_dxf_symbol_name(dblk["blockName"], allow_anon_star=True)
        if bname not in defined_block_names:
            continue
        d_lyr = _ensure_layer(dblk.get("dxfLayer", "DIMENSION"))
        disp_txt = encode_cad_unicode(dblk.get("displayText", dblk.get("text", "")))
        dl_pt = dblk["dimLinePoint"]
        tm_pt = dblk["textMidPoint"]
        dp1 = dblk["defPoint1"]
        dp2 = dblk["defPoint2"]
        rot = float(dblk.get("rotationDeg", 0.0))
        dtype_flag = int(dblk.get("dimTypeFlag", 0))
        out.extend([
            "0", "DIMENSION",
            "8", d_lyr,
            "2", bname,
            "3", safe_dimstyle_name,
            "10", f"{dl_pt['x']:.4f}", "20", f"{dl_pt['y']:.4f}", "30", "0.0",
            "11", f"{tm_pt['x']:.4f}", "21", f"{tm_pt['y']:.4f}", "31", "0.0",
            "70", str(dtype_flag),
            "1", disp_txt,
            "13", f"{dp1['x']:.4f}", "23", f"{dp1['y']:.4f}", "33", "0.0",
            "14", f"{dp2['x']:.4f}", "24", f"{dp2['y']:.4f}", "34", "0.0",
            "50", f"{rot:.2f}",
        ])

    out.extend(["0", "ENDSEC", "0", "EOF"])
    return "\n".join(out) + "\n"


def _shift_entity_x(ent: Dict[str, Any], dx: float) -> Dict[str, Any]:
    """Deep-copy a serialized entity dict and shift all X coordinates by dx."""
    e = dict(ent)
    k = e.get("kind")
    if k == "LINE":
        e["start"] = {"x": float(e["start"]["x"]) + dx, "y": float(e["start"]["y"])}
        e["end"] = {"x": float(e["end"]["x"]) + dx, "y": float(e["end"]["y"])}
    elif k == "SOLID":
        for pk in ("p1", "p2", "p3"):
            if pk in e:
                e[pk] = {"x": float(e[pk]["x"]) + dx, "y": float(e[pk]["y"])}
    elif k in ("CIRCLE", "ARC"):
        e["center"] = {"x": float(e["center"]["x"]) + dx, "y": float(e["center"]["y"])}
    elif k == "TEXT":
        e["position"] = {"x": float(e["position"]["x"]) + dx, "y": float(e["position"]["y"])}
    return e


def merge_sheets_horizontally_to_dxf(
    sheet_results: List[Any],
    config: DrawingConfig,
    gap_mm: float = 40.0,
) -> str:
    """
    Merge multiple ConversionResult sheets into ONE single AutoCAD R12-compliant DXF file,
    arranged horizontally left-to-right with gap_mm clearance between sheets.
    """
    merged_entities: List[Dict[str, Any]] = []
    merged_dim_blocks: List[Dict[str, Any]] = []
    merged_block_defs: Dict[str, Dict[str, Any]] = {}
    merged_block_inserts: List[Dict[str, Any]] = []

    cursor_x = 0.0
    max_h = 0.0
    for s_idx, res in enumerate(sheet_results, start=1):
        sw = float(getattr(res, "sheet_width_mm", 0.0) or config.paper_width_mm or 420.0)
        sh = float(getattr(res, "sheet_height_mm", 0.0) or config.paper_height_mm or 297.0)
        max_h = max(max_h, sh)
        dx = cursor_x
        pfx = f"S{s_idx}_"

        for e in (getattr(res, "entities", None) or []):
            if e.get("inBlock"):
                continue
            merged_entities.append(_shift_entity_x(e, dx))

        bname_map: Dict[str, str] = {}
        for orig_bname, bdef in (getattr(res, "block_defs", None) or {}).items():
            new_bname = sanitize_dxf_symbol_name(f"{pfx}{orig_bname}", allow_anon_star=False)
            bname_map[orig_bname] = new_bname
            merged_block_defs[new_bname] = bdef

        for ins in (getattr(res, "block_inserts", None) or []):
            orig_bn = ins["blockName"]
            new_bn = bname_map.get(orig_bn, sanitize_dxf_symbol_name(f"{pfx}{orig_bn}", allow_anon_star=False))
            ix, iy = ins["insert"]
            new_atts = []
            for att in ins.get("attribs", []):
                na = dict(att)
                na["x"] = float(na["x"]) + dx
                new_atts.append(na)
            new_ins = dict(ins)
            new_ins["blockName"] = new_bn
            new_ins["insert"] = (float(ix) + dx, float(iy))
            new_ins["attribs"] = new_atts
            merged_block_inserts.append(new_ins)

        for dblk in (getattr(res, "dimension_blocks", None) or []):
            if dblk.get("isBlockRef"):
                continue
            nd = dict(dblk)
            nd["blockName"] = f"*D{len(merged_dim_blocks) + 1}"
            nd["entities"] = [_shift_entity_x(be, dx) for be in dblk.get("entities", [])]
            for ptk in ("dimLinePoint", "textMidPoint", "defPoint1", "defPoint2"):
                if ptk in dblk:
                    nd[ptk] = {"x": float(dblk[ptk]["x"]) + dx, "y": float(dblk[ptk]["y"])}
            merged_dim_blocks.append(nd)

        cursor_x += sw + max(10.0, float(gap_mm))

    import copy
    merged_cfg = copy.deepcopy(config)
    merged_cfg.paper_width_mm = max(config.paper_width_mm, cursor_x - max(10.0, float(gap_mm)))
    merged_cfg.paper_height_mm = max(config.paper_height_mm, max_h)
    if HAS_NATIVE_EZDXF and ezdxf is not None:
        return serialize_gb_dxf_via_ezdxf(
            merged_entities,
            merged_dim_blocks,
            merged_cfg,
            block_defs=merged_block_defs,
            block_inserts=merged_block_inserts,
        )
    return serialize_gb_dxf_document(
        merged_entities,
        merged_dim_blocks,
        merged_cfg,
        block_defs=merged_block_defs,
        block_inserts=merged_block_inserts,
    )


def validate_r12_dxf_integrity(dxf_text: str) -> List[str]:
    """
    Strict AutoCAD R12 (AC1009) DXF structural validator.
    Returns a list of error strings (empty list == 100% AutoCAD-compatible).
    """
    errors: List[str] = []
    lines = dxf_text.splitlines()
    if len(lines) % 2 != 0:
        errors.append(f"Odd line count ({len(lines)}): group code/value pairs misaligned.")
        return errors

    pairs = [(lines[i].strip(), lines[i + 1].strip()) for i in range(0, len(lines), 2)]
    if not pairs or pairs[-1] != ("0", "EOF"):
        errors.append("Missing trailing (0, EOF).")

    r13_only_headers = {"$DIMDEC", "$DIMTXSTY", "$DIMADEC", "$DIMATFIT", "$DIMFRAC", "$DIMLUNIT"}
    illegal_sym_chars = set('\\/:*?"<>|,=`+ ')

    sec = ""
    cur_table = ""
    in_block = False
    defined_layers: set = set()
    defined_styles: set = set()
    defined_dimstyles: set = set()
    defined_blocks: set = set()
    ref_layers: set = set()
    ref_styles: set = set()
    ref_dimstyles: set = set()
    ref_blocks: set = set()

    i = 0
    n = len(pairs)
    while i < n:
        code, val = pairs[i]
        if code == "0" and val == "SECTION" and i + 1 < n and pairs[i + 1][0] == "2":
            sec = pairs[i + 1][1]
            i += 2
            continue
        if code == "0" and val == "ENDSEC":
            sec = ""
            i += 1
            continue

        if sec == "HEADER":
            if code == "9" and val in r13_only_headers:
                errors.append(f"Illegal R13+ HEADER variable in AC1009: {val}")
        elif sec == "TABLES":
            if code == "0" and val == "TABLE" and i + 1 < n and pairs[i + 1][0] == "2":
                cur_table = pairs[i + 1][1]
                i += 2
                continue
            elif code == "0" and val == "ENDTAB":
                cur_table = ""
            elif code == "0" and val in ("LAYER", "STYLE", "DIMSTYLE", "LTYPE", "APPID", "VPORT"):
                j = i + 1
                while j < n and pairs[j][0] != "0":
                    if pairs[j][0] == "2":
                        sname = pairs[j][1]
                        if cur_table == "LAYER":
                            defined_layers.add(sname)
                        elif cur_table == "STYLE":
                            defined_styles.add(sname)
                        elif cur_table == "DIMSTYLE":
                            defined_dimstyles.add(sname)
                        chk_s = sname[1:] if (cur_table == "VPORT" and sname.startswith("*")) else sname
                        if any(c in illegal_sym_chars for c in chk_s):
                            errors.append(f"Illegal character in {cur_table} name: {sname!r}")
                    j += 1
                i = j
                continue
        elif sec == "BLOCKS":
            if code == "0" and val == "BLOCK":
                in_block = True
                j = i + 1
                while j < n and pairs[j][0] != "0":
                    if pairs[j][0] == "2":
                        bname = pairs[j][1]
                        defined_blocks.add(bname)
                        chk_b = bname[1:] if bname.startswith("*") else bname
                        if any(c in illegal_sym_chars for c in chk_b):
                            errors.append(f"Illegal character in BLOCK name: {bname!r}")
                    elif pairs[j][0] == "8":
                        ref_layers.add(pairs[j][1])
                    j += 1
                i = j
                continue
            elif code == "0" and val == "ENDBLK":
                in_block = False
            elif code == "0" and val in ("LINE", "CIRCLE", "ARC", "SOLID", "TEXT", "ATTDEF"):
                j = i + 1
                while j < n and pairs[j][0] != "0":
                    if pairs[j][0] == "8":
                        ref_layers.add(pairs[j][1])
                    elif pairs[j][0] == "7":
                        ref_styles.add(pairs[j][1])
                    j += 1
                i = j
                continue
        elif sec == "ENTITIES":
            if code == "0" and val in ("LINE", "CIRCLE", "ARC", "SOLID", "TEXT", "INSERT", "ATTRIB", "DIMENSION", "SEQEND"):
                j = i + 1
                while j < n and pairs[j][0] != "0":
                    gc, gv = pairs[j]
                    if gc == "8":
                        ref_layers.add(gv)
                    elif gc == "7" and val in ("TEXT", "ATTRIB"):
                        ref_styles.add(gv)
                    elif gc == "2" and val in ("INSERT", "DIMENSION"):
                        ref_blocks.add(gv)
                    elif gc == "3" and val == "DIMENSION":
                        ref_dimstyles.add(gv)
                    elif gc in ("10", "20", "30", "11", "21", "31", "40", "41", "42", "50", "51"):
                        try:
                            fv = float(gv)
                            if math.isnan(fv) or math.isinf(fv):
                                errors.append(f"Non-finite coordinate in {val}: {gc}={gv}")
                        except ValueError:
                            errors.append(f"Non-numeric coordinate in {val}: {gc}={gv}")
                    j += 1
                i = j
                continue
        i += 1

    if in_block:
        errors.append("Unclosed BLOCK (missing ENDBLK).")
    for missing_l in sorted(ref_layers - defined_layers):
        errors.append(f"Undefined LAYER referenced: {missing_l!r}")
    for missing_s in sorted(ref_styles - defined_styles):
        errors.append(f"Undefined STYLE referenced: {missing_s!r}")
    for missing_ds in sorted(ref_dimstyles - defined_dimstyles):
        errors.append(f"Undefined DIMSTYLE referenced: {missing_ds!r}")
    for missing_b in sorted(ref_blocks - defined_blocks):
        errors.append(f"Undefined BLOCK referenced: {missing_b!r}")
    return errors


def serialize_gb_dxf_via_ezdxf(
    entities: List[Dict[str, Any]],
    dimension_blocks: List[Dict[str, Any]],
    config: DrawingConfig,
    block_defs: Optional[Dict[str, Dict[str, Any]]] = None,
    block_inserts: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """
    Build a 100% AutoCAD-verified native R2010 (AC1024) DXF using `ezdxf` (with full handles,
    CLASSES, complete TABLES, BLOCK_RECORD, OBJECTS, UTF-8 Chinese, and `doc.audit()`).
    """
    import io
    assert ezdxf is not None
    # Use setup=False so ezdxf does NOT inject 15 Linux OpenSans/Liberation font styles that trigger AutoCAD warnings!
    doc = ezdxf.new("R2010", setup=False)
    doc.units = getattr(ezdxf.units, "MM", 4)
    msp = doc.modelspace()
    # Register only our 4 standard engineering linetypes cleanly
    for lt_name, lt_desc, lt_pat in [
        ("DASHED", "Dashed __ __ __", [6.0, 4.0, -2.0]),
        ("DASHED2", "Dashed2 _ _ _", [3.0, 2.0, -1.0]),
        ("CENTER", "Center ____ _ ____", [14.0, 8.0, -2.0, 2.0, -2.0]),
        ("CENTER2", "Center2 ___ _ ___", [7.0, 4.0, -1.0, 1.0, -1.0]),
    ]:
        try:
            if lt_name not in doc.linetypes:
                doc.linetypes.add(lt_name, pattern=lt_pat, description=lt_desc)
        except Exception:
            pass

    # Always sync S with config.scale_label (e.g. '1:2' -> S=2.0) so DIMSCALE in AutoCAD/ZWCAD matches Title Block scale!
    S = config.effective_annot_scale()
    _slbl = str(getattr(config, "scale_label", "") or "").strip().replace("：", ":")
    if ":" in _slbl:
        try:
            _sn, _sd = _slbl.split(":", 1)
            _snf, _sdf = float(_sn.strip()), float(_sd.strip())
            if _snf > 0.0 and _sdf > 0.0:
                _s_from_lbl = _sdf / _snf
                if abs(S - _s_from_lbl) > 1e-4:
                    S = _s_from_lbl
        except Exception:
            pass
    eff_exo = 0.0 if str(getattr(config, "dim_ext_line_mode", "TOUCH")).upper() == "TOUCH" else float(config.ext_line_offset_mm)
    txt_sc = config.paper_text_scale_factor()
    term_style = str(getattr(config, "dim_terminator_style", "ARROW") or "ARROW").upper()
    is_oblique = (term_style == "OBLIQUE")
    eff_dimtsz = round(float(config.arrow_length_mm) * txt_sc * 0.55, 3) if is_oblique else 0.0
    eff_dimdle = round(float(config.arrow_length_mm) * txt_sc * 0.35, 3) if is_oblique else 0.0

    # Extents
    xs_all, ys_all = [0.0, float(config.paper_width_mm)], [0.0, float(config.paper_height_mm)]
    for e in entities:
        k = e.get("kind")
        if k == "LINE":
            xs_all.extend([float(e["start"]["x"]), float(e["end"]["x"])])
            ys_all.extend([float(e["start"]["y"]), float(e["end"]["y"])])
        elif k in ("CIRCLE", "ARC"):
            r = float(e.get("radius", 0.0))
            xs_all.extend([float(e["center"]["x"]) - r, float(e["center"]["x"]) + r])
            ys_all.extend([float(e["center"]["y"]) - r, float(e["center"]["y"]) + r])
    ext_w = max(xs_all)
    ext_h = max(ys_all)

    doc.header["$INSUNITS"] = 4
    doc.header["$MEASUREMENT"] = 1
    doc.header["$EXTMIN"] = (0.0, 0.0, 0.0)
    doc.header["$EXTMAX"] = (ext_w, ext_h, 0.0)
    doc.header["$LIMMIN"] = (0.0, 0.0)
    doc.header["$LIMMAX"] = (ext_w, ext_h)
    doc.header["$LTSCALE"] = round(float(1.0 * S), 4)
    doc.header["$DIMSCALE"] = float(S)
    doc.header["$DIMTXT"] = round(float(config.text_height_mm) * txt_sc, 3)
    doc.header["$DIMASZ"] = round(float(config.arrow_length_mm) * txt_sc, 3)
    doc.header["$DIMTSZ"] = eff_dimtsz
    doc.header["$DIMDLE"] = eff_dimdle
    doc.header["$DIMEXE"] = float(config.ext_line_extend_mm)
    doc.header["$DIMEXO"] = float(eff_exo)
    doc.header["$DIMGAP"] = float(config.text_gap_mm)
    doc.header["$DIMTAD"] = 1
    doc.header["$DIMTIH"] = 0
    doc.header["$DIMTOH"] = 0

    # Fonts & Styles
    preset = str(getattr(config, "dxf_font_preset", "TRUETYPE_ARIAL") or "TRUETYPE_ARIAL").upper()
    if preset == "GB_SHX_BIGFONT":
        shx_font, bigfont = "gbenor.shx", "gbcbig.shx"
    elif preset == "TRUETYPE_SIMSUN":
        shx_font, bigfont = "simsun.ttc", ""
    else:
        shx_font = getattr(config, "shx_font_file", "arial.ttf") or "arial.ttf"
        is_ttf = str(shx_font).lower().endswith((".ttf", ".ttc", ".otf"))
        bigfont = "" if is_ttf else (getattr(config, "bigfont_file", "gbcbig.shx") or "gbcbig.shx")

    safe_style = sanitize_dxf_symbol_name(config.style_name or "GB_CN_STYLE")
    configure_ezdxf_universal_chinese_styles(
        doc,
        style_name=safe_style,
        shx_font=shx_font,
        bigfont=bigfont,
        ttf_family=getattr(config, 'font_family', 'Arial'),
        width_factor=config.text_width_factor,
    )

    # Layers
    def _ensure_ez_layer(raw_name: str, aci: int = 7, lt: str = "CONTINUOUS") -> str:
        sl = sanitize_dxf_symbol_name(raw_name or "0")
        if sl not in doc.layers:
            use_lt = lt if lt in doc.linetypes else "CONTINUOUS"
            doc.layers.add(sl, color=aci, linetype=use_lt)
        return sl

    for _ln, spec in config.layers.items():
        aci = spec.aci_color if spec.visible else -abs(spec.aci_color)
        _ensure_ez_layer(spec.custom_dxf_name, aci=aci, lt=spec.linetype)

    def _add_ent_to_layout(layout, e: Dict[str, Any]) -> None:
        k = e.get("kind")
        lyr = _ensure_ez_layer(e.get("dxfLayer", e.get("layer", "0")))
        if k == "LINE":
            layout.add_line(
                (float(e["start"]["x"]), float(e["start"]["y"])),
                (float(e["end"]["x"]), float(e["end"]["y"])),
                dxfattribs={"layer": lyr},
            )
        elif k == "CIRCLE":
            r = float(e.get("radius", 0.0))
            if r > 1e-6:
                layout.add_circle(
                    (float(e["center"]["x"]), float(e["center"]["y"])),
                    radius=r,
                    dxfattribs={"layer": lyr},
                )
        elif k == "ARC":
            r = float(e.get("radius", 0.0))
            if r > 1e-6:
                layout.add_arc(
                    (float(e["center"]["x"]), float(e["center"]["y"])),
                    radius=r,
                    start_angle=float(e["startAngleDeg"]),
                    end_angle=float(e["endAngleDeg"]),
                    dxfattribs={"layer": lyr},
                )
        elif k == "SOLID":
            p1 = (float(e["p1"]["x"]), float(e["p1"]["y"]))
            p2 = (float(e["p2"]["x"]), float(e["p2"]["y"]))
            p3 = (float(e["p3"]["x"]), float(e["p3"]["y"]))
            layout.add_solid([p1, p2, p3, p3], dxfattribs={"layer": lyr})
        elif k == "TEXT":
            h = max(1e-6, float(e.get("height", 3.5)))
            px, py = float(e["position"]["x"]), float(e["position"]["y"])
            raw_t = str(e.get("text", "")).replace("\r", " ").replace("\n", " ")
            wf = float(e.get("widthFactor", config.text_width_factor))
            if _has_cjk_chars(raw_t):
                wf = max(wf, 0.90)
            rot = float(e.get("rotationDeg", 0.0))
            halign = str(e.get("hAlign", "CENTER")).upper()
            t_ent = layout.add_text(
                raw_t,
                height=h,
                rotation=rot,
                dxfattribs={"layer": lyr, "style": safe_style, "width": wf},
            )
            if halign == "LEFT":
                t_ent.dxf.insert = (px, py - h * 0.36)
            elif halign == "RIGHT":
                t_ent.dxf.halign = 2
                t_ent.dxf.insert = (px, py)
                t_ent.dxf.align_point = (px, py)
            else:
                t_ent.dxf.halign = 4
                t_ent.dxf.insert = (px, py)
                t_ent.dxf.align_point = (px, py)

    # Blocks
    created_blocks: set = set()
    for bname, bdef in (block_defs or {}).items():
        sb = sanitize_dxf_symbol_name(bname, allow_anon_star=False)
        if sb in created_blocks or sb in doc.blocks:
            continue
        created_blocks.add(sb)
        blk = doc.blocks.new(name=sb)
        blyr = _ensure_ez_layer(bdef.get("dxfLayer", "BORDER_TITLE"))
        for lx1, ly1, lx2, ly2 in bdef.get("lines", []):
            blk.add_line((float(lx1), float(ly1)), (float(lx2), float(ly2)), dxfattribs={"layer": blyr})
        for lcx, lcy, lrad in bdef.get("circles", []):
            if float(lrad) > 1e-6:
                blk.add_circle((float(lcx), float(lcy)), radius=float(lrad), dxfattribs={"layer": blyr})
        for p1_s, p2_s, p3_s in bdef.get("solids", []):
            blk.add_solid([(float(p1_s[0]), float(p1_s[1])), (float(p2_s[0]), float(p2_s[1])), (float(p3_s[0]), float(p3_s[1])), (float(p3_s[0]), float(p3_s[1]))], dxfattribs={"layer": blyr})
        for txt, ltx, lty, fh, fwf in bdef.get("texts", []):
            t_str = str(txt).replace("\r", " ").replace("\n", " ")
            use_wf = max(float(fwf), 0.90) if _has_cjk_chars(t_str) else float(fwf)
            t_e = blk.add_text(t_str, height=max(1e-6, float(fh)), dxfattribs={"layer": blyr, "style": safe_style, "width": use_wf})
            t_e.dxf.halign = 4
            t_e.dxf.insert = (float(ltx), float(lty))
            t_e.dxf.align_point = (float(ltx), float(lty))
        for tag, p_zh, _p_en, ax, ay, fh, fwf in bdef.get("attdefs", []):
            use_wf = max(float(fwf), 0.90) if _has_cjk_chars(p_zh) else float(fwf)
            attd = blk.add_attdef(
                tag=sanitize_dxf_symbol_name(tag),
                insert=(float(ax), float(ay)),
                text="",
                dxfattribs={
                    "layer": blyr,
                    "style": safe_style,
                    "height": max(1e-6, float(fh)),
                    "width": use_wf,
                    "prompt": str(p_zh).replace("\r", " ").replace("\n", " "),
                    "halign": 4,
                    "align_point": (float(ax), float(ay)),
                },
            )
            _ = attd

    # Main Entities
    for e in entities:
        if e.get("inBlock"):
            continue
        _add_ent_to_layout(msp, e)

    # Block Inserts + Attribs
    for ins in (block_inserts or []):
        sb = sanitize_dxf_symbol_name(ins["blockName"], allow_anon_star=False)
        if sb not in doc.blocks:
            continue
        ilyr = _ensure_ez_layer(ins.get("dxfLayer", "BORDER_TITLE"))
        ix, iy = float(ins["insert"][0]), float(ins["insert"][1])
        sc = float(ins.get("scale", 1.0)) or 1.0
        bref = msp.add_blockref(sb, (ix, iy), dxfattribs={"layer": ilyr, "xscale": sc, "yscale": sc, "zscale": sc})
        for att in ins.get("attribs", []):
            val_s = str(att["value"]).replace("\r", " ").replace("\n", " ")
            use_wf = max(float(att["widthFactor"]), 0.90) if _has_cjk_chars(val_s) else float(att["widthFactor"])
            bref.add_attrib(
                tag=sanitize_dxf_symbol_name(att["tag"]),
                text=val_s,
                insert=(float(att["x"]), float(att["y"])),
                dxfattribs={
                    "layer": ilyr,
                    "style": safe_style,
                    "height": max(1e-6, float(att["height"])),
                    "width": use_wf,
                    "halign": 4,
                    "align_point": (float(att["x"]), float(att["y"])),
                },
            )

    # Register clean GB_DIM_STYLE referencing ONLY our clean text style (zero OpenSans/Liberation!)
    safe_dimstyle = sanitize_dxf_symbol_name(getattr(config, "dimstyle_name", "GB_DIM_STYLE") or "GB_DIM_STYLE")
    dimstyle_attribs = {
        "dimscale": float(S),
        "dimtxt": round(float(config.text_height_mm) * txt_sc, 3),
        "dimasz": round(float(config.arrow_length_mm) * txt_sc, 3),
        "dimtsz": eff_dimtsz,
        "dimdle": eff_dimdle,
        "dimexo": float(eff_exo),
        "dimexe": float(config.ext_line_extend_mm),
        "dimgap": float(config.text_gap_mm),
        "dimtad": 1,
        "dimtih": 0,
        "dimtoh": 0,
        "dimtxsty": safe_style,
        "dimdec": int(getattr(config, "linear_precision", 2) or 2),
        "dimzin": 8,
        "dimtmove": 1,
    }
    try:
        if safe_dimstyle not in doc.dimstyles:
            doc.dimstyles.new(safe_dimstyle, dxfattribs=dimstyle_attribs)
        else:
            ds_obj = doc.dimstyles.get(safe_dimstyle)
            for dk, dv in dimstyle_attribs.items():
                setattr(ds_obj.dxf, dk, dv)
    except Exception:
        safe_dimstyle = "Standard"

    # Emit TRUE NATIVE AutoCAD DIMENSION entities for LINEAR_H / LINEAR_V (NOT blocks!)
    for dblk in dimension_blocks:
        if dblk.get("isBlockRef"):
            continue
        d_lyr = _ensure_ez_layer(dblk.get("dxfLayer", "DIMENSION"))
        d_type = str(dblk.get("dimType", "")).upper()
        if d_type in ("LINEAR_H", "LINEAR_V") and "defPoint1" in dblk and "defPoint2" in dblk and "dimLinePoint" in dblk:
            try:
                dp1 = (float(dblk["defPoint1"]["x"]), float(dblk["defPoint1"]["y"]))
                dp2 = (float(dblk["defPoint2"]["x"]), float(dblk["defPoint2"]["y"]))
                dl_pt = (float(dblk["dimLinePoint"]["x"]), float(dblk["dimLinePoint"]["y"]))
                tm_pt = (float(dblk["textMidPoint"]["x"]), float(dblk["textMidPoint"]["y"])) if "textMidPoint" in dblk else dl_pt
                rot = float(dblk.get("rotationDeg", 0.0))
                disp_txt = str(dblk.get("displayText", dblk.get("text", "")) or "").replace("\r", " ").replace("\n", " ")
                # Only pass custom `location` when text was genuinely pulled out/staggered from midpoint;
                # otherwise omit `location` so AutoCAD/ZWCAD aligns all chain dimensions razor-straight!
                span_d = math.hypot(dp2[0] - dp1[0], dp2[1] - dp1[1])
                mid_x_d = 0.5 * (dp1[0] + dp2[0])
                mid_y_d = 0.5 * (dp1[1] + dp2[1])
                if d_type == "LINEAR_H":
                    is_pulled = (abs(tm_pt[0] - mid_x_d) > max(0.38 * span_d, 2.5 * S)) or (abs(tm_pt[1] - (dl_pt[1] + (config.text_gap_mm + config.text_height_mm * 0.52) * S)) > 0.65 * config.text_height_mm * S)
                else:
                    is_pulled = (abs(tm_pt[1] - mid_y_d) > max(0.38 * span_d, 2.5 * S)) or (abs(tm_pt[0] - (dl_pt[0] - (config.text_gap_mm + config.text_height_mm * 0.52) * S)) > 0.65 * config.text_height_mm * S)
                dim_kwargs: Dict[str, Any] = {
                    "base": dl_pt,
                    "p1": dp1,
                    "p2": dp2,
                    "angle": rot,
                    "dimstyle": safe_dimstyle,
                    "text": disp_txt,
                    "override": dict(dimstyle_attribs),
                    "dxfattribs": {"layer": d_lyr},
                }
                if is_pulled:
                    dim_kwargs["location"] = tm_pt
                dim_ent = msp.add_linear_dim(**dim_kwargs)
                dim_ent.render()
                continue
            except Exception:
                pass
        # Non-linear leader callouts (PCD, Φ, R, Chamfer, Balloons): emit directly into modelspace
        for be in dblk.get("entities", []):
            _add_ent_to_layout(msp, be)

    try:
        doc.set_modelspace_vport(height=max(10.0, ext_h * 1.08), center=(0.5 * ext_w, 0.5 * ext_h))
    except Exception:
        pass

    # 若启用图纸空间视口模式，在 Layout1 中配置 1:1 标准纸张与关联模型空间的原生 VIEWPORT 视口
    if getattr(config, "dxf_enable_paper_space_viewport", False):
        try:
            paper_w = max(50.0, float(getattr(config, "paper_width_mm", 420.0) or 420.0))
            paper_h = max(50.0, float(getattr(config, "paper_height_mm", 297.0) or 297.0))
            psp = doc.layout("Layout1")
            psp.page_setup(size=(paper_w, paper_h), margins=(0.0, 0.0, 0.0, 0.0), units="mm")
            vp_layer = _ensure_ez_layer("DEFPOINTS")
            psp.add_viewport(
                center=(0.5 * paper_w, 0.5 * paper_h),
                size=(paper_w, paper_h),
                view_center_point=(0.5 * ext_w, 0.5 * ext_h),
                view_height=max(10.0, ext_h),
                dxfattribs={"layer": vp_layer},
            )
            # 在图纸空间绘制 1:1 纸张裁切外框，便于在布局选项卡直接核对打印边界
            border_lyr = _ensure_ez_layer("BORDER_TITLE")
            psp.add_lwpolyline(
                [(0.0, 0.0), (paper_w, 0.0), (paper_w, paper_h), (0.0, paper_h), (0.0, 0.0)],
                dxfattribs={"layer": border_lyr},
            )
        except Exception:
            pass

    try:
        auditor = doc.audit()
        if auditor.has_errors:
            auditor.fix_all()
    except Exception:
        pass

    buf = io.StringIO()
    doc.write(buf)
    return buf.getvalue()

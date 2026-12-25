"""
Pre-flight Engineering Drawing Checker (`dxf/drawing_checker.py`).

Validates 2D engineering drawing sheets before DXF/PDF export against six
industrial GB/T 4458.4 & drawing-hygiene rules:
  (a) Missing overall dimensions on primary views (`MISSING_OVERALL_DIM`);
  (b) Un-dimensioned detected holes (`UNDIMENSIONED_HOLE`);
  (c) Text-to-text and text-to-outline AABB overlaps (`DIM_TEXT_OVERLAP`, `DIM_TEXT_OUTLINE_OVERLAP`);
  (d) Dimensions or leaders overflowing outside the safe frame border (`FRAME_BORDER_OVERFLOW`);
  (e) Closed linear dimension chains (`CLOSED_DIM_CHAIN`);
  (f) Missing required title-block fields (`MISSING_TITLE_BLOCK_FIELD`).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


class CheckSeverity(str, Enum):
    """Severity levels for pre-flight drawing checks."""

    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


@dataclass
class CheckIssue:
    """Single pre-flight engineering drawing diagnostic finding."""

    code: str
    severity: CheckSeverity
    title: str
    detail: str
    view_name: str = ""
    paper_x: float = 0.0
    paper_y: float = 0.0
    dim_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity.value if isinstance(self.severity, CheckSeverity) else str(self.severity),
            "title": self.title,
            "detail": self.detail,
            "view_name": self.view_name,
            "paper_x": round(float(self.paper_x), 3),
            "paper_y": round(float(self.paper_y), 3),
            "dim_id": self.dim_id,
        }


REQUIRED_TITLE_BLOCK_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("drawing_no", "图号"),
    ("part_name", "零件名称"),
    ("material", "材料"),
    ("scale", "比例"),
)

_PLACEHOLDER_VALUES = {"", "-", "--", "n/a", "na", "none", "null", "tbd", "未填写", "待定"}
_NON_PRIMARY_VIEW_PREFIXES = ("ISO", "ISOMETRIC", "DETAIL", "SECTION", "AUX")


@dataclass
class _NormalizedDim:
    dim_id: str
    view_name: str
    kind: str
    text: str
    measurement: float
    x1: float
    y1: float
    x2: float
    y2: float
    dim_line_coord: Optional[float]
    text_pos: Optional[Tuple[float, float]]
    text_rotation_deg: float
    text_height: float
    text_bbox: Optional[Tuple[float, float, float, float]]
    extra_points: List[Tuple[float, float]]
    center_point: Optional[Tuple[float, float]]
    arrow_tip: Optional[Tuple[float, float]]
    hidden: bool


@dataclass
class _NormalizedHole:
    view_name: str
    cx: float
    cy: float
    radius: float


def _as_point(val: Any) -> Optional[Tuple[float, float]]:
    if val is None:
        return None
    if isinstance(val, (tuple, list)) and len(val) >= 2:
        try:
            return (float(val[0]), float(val[1]))
        except (TypeError, ValueError):
            return None
    if isinstance(val, dict) and "x" in val and "y" in val:
        try:
            return (float(val["x"]), float(val["y"]))
        except (TypeError, ValueError):
            return None
    return None


def _is_nonzero_point(pt: Optional[Tuple[float, float]]) -> bool:
    if pt is None:
        return False
    return abs(pt[0]) > 1e-9 or abs(pt[1]) > 1e-9


def _as_box(val: Any) -> Optional[Tuple[float, float, float, float]]:
    if val is None:
        return None
    if hasattr(val, "bbox_sheet"):
        val = getattr(val, "bbox_sheet")
    if isinstance(val, (tuple, list)) and len(val) >= 4:
        x0, y0, x1, y1 = float(val[0]), float(val[1]), float(val[2]), float(val[3])
        return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    if isinstance(val, dict):
        if all(k in val for k in ("x0", "y0", "x1", "y1")):
            x0, y0, x1, y1 = float(val["x0"]), float(val["y0"]), float(val["x1"]), float(val["y1"])
            return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        if all(k in val for k in ("min_x", "min_y", "max_x", "max_y")):
            x0, y0, x1, y1 = float(val["min_x"]), float(val["min_y"]), float(val["max_x"]), float(val["max_y"])
            return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        if all(k in val for k in ("left", "bottom", "right", "top")):
            x0, y0, x1, y1 = float(val["left"]), float(val["bottom"]), float(val["right"]), float(val["top"])
            return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        if "width" in val and "height" in val:
            return (0.0, 0.0, float(val["width"]), float(val["height"]))
    return None


def _get_attr(obj: Any, *names: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        for n in names:
            if n in obj and obj[n] is not None:
                return obj[n]
        return default
    for n in names:
        if hasattr(obj, n):
            val = getattr(obj, n)
            if val is not None:
                return val
    return default


def _infer_dim_kind(raw_kind: str, x1: float, y1: float, x2: float, y2: float) -> str:
    k = str(raw_kind or "").upper()
    if k in ("LINEAR_H", "HORIZONTAL", "DIM_H"):
        return "LINEAR_H"
    if k in ("LINEAR_V", "VERTICAL", "DIM_V"):
        return "LINEAR_V"
    if k == "LINEAR":
        return "LINEAR_H" if abs(x2 - x1) >= abs(y2 - y1) else "LINEAR_V"
    return k or "UNKNOWN"


def _normalize_dims(sheet_data_or_dims: Any) -> List[_NormalizedDim]:
    if sheet_data_or_dims is None:
        raw_list: Iterable[Any] = ()
    elif isinstance(sheet_data_or_dims, (list, tuple)):
        raw_list = sheet_data_or_dims
    elif isinstance(sheet_data_or_dims, dict):
        raw_list = (
            sheet_data_or_dims.get("dims")
            or sheet_data_or_dims.get("planned_dims")
            or sheet_data_or_dims.get("dimension_blocks")
            or sheet_data_or_dims.get("dimensions")
            or ()
        )
    else:
        raw_list = (
            _get_attr(sheet_data_or_dims, "dims", "planned_dims", "dimension_blocks", "dimensions", default=())
            or ()
        )

    result: List[_NormalizedDim] = []
    for idx, item in enumerate(raw_list):
        dim_id = str(_get_attr(item, "dim_id", "block_name", "id", default=f"DIM_{idx + 1}"))
        view_name = str(_get_attr(item, "view_name", "view", default="")).upper()
        p1 = _as_point(_get_attr(item, "p1"))
        p2 = _as_point(_get_attr(item, "p2"))
        x1 = float(_get_attr(item, "x1", default=p1[0] if p1 else 0.0))
        y1 = float(_get_attr(item, "y1", default=p1[1] if p1 else 0.0))
        x2 = float(_get_attr(item, "x2", default=p2[0] if p2 else x1))
        y2 = float(_get_attr(item, "y2", default=p2[1] if p2 else y1))

        raw_kind = _get_attr(item, "kind", "mode", "type", default="")
        if isinstance(raw_kind, Enum):
            raw_kind = raw_kind.value
        kind = _infer_dim_kind(str(raw_kind), x1, y1, x2, y2)

        text = str(_get_attr(item, "text", "text_override", default="") or "")
        meas_val = _get_attr(item, "measurement", default=None)
        if meas_val is None:
            if kind == "LINEAR_H":
                meas_val = abs(x2 - x1)
            elif kind == "LINEAR_V":
                meas_val = abs(y2 - y1)
            elif kind == "DIAMETER":
                meas_val = 2.0 * math.hypot(x2 - x1, y2 - y1)
            else:
                meas_val = math.hypot(x2 - x1, y2 - y1)
        measurement = float(meas_val)

        dim_line_raw = _get_attr(item, "dim_line_coord", default=None)
        dim_line_coord = float(dim_line_raw) if dim_line_raw is not None else None

        text_pos = _as_point(_get_attr(item, "text_pos"))
        if text_pos is not None and not _is_nonzero_point(text_pos) and _get_attr(item, "text_pos") == (0.0, 0.0):
            # Treat default (0,0) as unset when geometry is far from origin and text_bbox not given
            if (abs(x1) > 1.0 or abs(y1) > 1.0) and _get_attr(item, "text_bbox") is None:
                text_pos = None

        text_rotation_deg = float(_get_attr(item, "text_rotation_deg", default=0.0))
        text_height = float(_get_attr(item, "text_height", default=3.5))
        text_bbox = _as_box(_get_attr(item, "text_bbox"))

        center_point = _as_point(_get_attr(item, "center_point"))
        if not _is_nonzero_point(center_point) and kind in ("DIAMETER", "RADIUS") and p1 is not None:
            center_point = p1
        arrow_tip = _as_point(_get_attr(item, "arrow_tip"))
        if not _is_nonzero_point(arrow_tip) and kind in ("DIAMETER", "RADIUS") and p2 is not None:
            arrow_tip = p2

        extra_points: List[Tuple[float, float]] = []
        for field_name in ("arrow_tip", "secondary_arrow_tip", "leader_knee", "shelf_end", "elbow_pos", "p1", "p2", "p3"):
            pt = _as_point(_get_attr(item, field_name))
            if _is_nonzero_point(pt):
                extra_points.append(pt)  # type: ignore[arg-type]
        if kind in ("LINEAR_H", "LINEAR_V"):
            if abs(x1) > 1e-9 or abs(y1) > 1e-9:
                extra_points.append((x1, y1))
            if abs(x2) > 1e-9 or abs(y2) > 1e-9:
                extra_points.append((x2, y2))
            if dim_line_coord is not None and abs(dim_line_coord) > 1e-9:
                if kind == "LINEAR_H":
                    extra_points.append((x1, dim_line_coord))
                    extra_points.append((x2, dim_line_coord))
                else:
                    extra_points.append((dim_line_coord, y1))
                    extra_points.append((dim_line_coord, y2))

        hidden = bool(_get_attr(item, "hidden", default=False))
        result.append(
            _NormalizedDim(
                dim_id=dim_id,
                view_name=view_name,
                kind=kind,
                text=text,
                measurement=measurement,
                x1=x1,
                y1=y1,
                x2=x2,
                y2=y2,
                dim_line_coord=dim_line_coord,
                text_pos=text_pos,
                text_rotation_deg=text_rotation_deg,
                text_height=max(1.0, text_height),
                text_bbox=text_bbox,
                extra_points=extra_points,
                center_point=center_point if _is_nonzero_point(center_point) else None,
                arrow_tip=arrow_tip if _is_nonzero_point(arrow_tip) else None,
                hidden=hidden,
            )
        )
    return result


def _normalize_view_boxes(
    view_boxes: Any,
    sheet_data_or_dims: Any,
) -> Dict[str, Tuple[float, float, float, float]]:
    raw_boxes = view_boxes
    if not raw_boxes and sheet_data_or_dims is not None and not isinstance(sheet_data_or_dims, (list, tuple)):
        raw_boxes = _get_attr(sheet_data_or_dims, "view_boxes", "placed_views", default={}) or {}
    out: Dict[str, Tuple[float, float, float, float]] = {}
    if isinstance(raw_boxes, dict):
        for k, v in raw_boxes.items():
            box = _as_box(v)
            if box is not None:
                out[str(k).upper()] = box
    return out


def _normalize_holes(
    holes: Any,
    view_boxes: Any,
    sheet_data_or_dims: Any,
) -> List[_NormalizedHole]:
    out: List[_NormalizedHole] = []

    def _add_hole_item(item: Any, default_view: str = "") -> None:
        is_hole = _get_attr(item, "is_hole", default=True)
        if is_hole is False:
            return
        cx = _get_attr(item, "cx", "x", default=None)
        cy = _get_attr(item, "cy", "y", default=None)
        if cx is None or cy is None:
            center = _as_point(_get_attr(item, "center", "pos"))
            if center is not None:
                cx, cy = center
        if cx is None or cy is None:
            return
        radius = _get_attr(item, "radius", "r", default=None)
        if radius is None:
            diam = _get_attr(item, "diameter", "d", default=None)
            if diam is not None:
                radius = float(diam) * 0.5
        if radius is None or float(radius) <= 0.0:
            return
        vname = str(_get_attr(item, "view_name", "view", default=default_view) or "").upper()
        out.append(_NormalizedHole(view_name=vname, cx=float(cx), cy=float(cy), radius=float(radius)))

    source = holes
    if source is None and sheet_data_or_dims is not None and not isinstance(sheet_data_or_dims, (list, tuple)):
        source = _get_attr(sheet_data_or_dims, "holes", default=None)

    if isinstance(source, dict):
        for vname, items in source.items():
            if isinstance(items, (list, tuple)):
                for it in items:
                    _add_hole_item(it, str(vname))
            else:
                _add_hole_item(items, str(vname))
    elif isinstance(source, (list, tuple)):
        for it in source:
            _add_hole_item(it)
    elif source is None and isinstance(view_boxes, dict):
        # Extract hole circles from PlacedView2D instances if provided
        for vname, pv in view_boxes.items():
            circles = getattr(pv, "circles", None)
            if circles:
                for c in circles:
                    _add_hole_item(c, str(vname))

    return out


def _estimate_text_aabb(d: _NormalizedDim) -> Optional[Tuple[float, float, float, float]]:
    if d.text_bbox is not None:
        return d.text_bbox
    if d.text_pos is None or not d.text.strip():
        return None
    tx, ty = d.text_pos
    # Estimate width from character count (CJK glyphs slightly wider than ASCII)
    char_units = 0.0
    for ch in d.text.strip():
        char_units += 1.05 if ord(ch) > 127 else 0.65
    w = max(d.text_height * 1.2, char_units * d.text_height)
    h = d.text_height * 1.15
    rot = abs(d.text_rotation_deg) % 180.0
    if 45.0 <= rot <= 135.0:
        w, h = h, w
    return (tx - w * 0.5, ty - h * 0.5, tx + w * 0.5, ty + h * 0.5)


def _aabb_overlap_area(
    a: Tuple[float, float, float, float],
    b: Tuple[float, float, float, float],
    inset: float = 0.0,
) -> float:
    ox = min(a[2], b[2] - inset) - max(a[0], b[0] + inset)
    oy = min(a[3], b[3] - inset) - max(a[1], b[1] + inset)
    if ox <= 0.15 or oy <= 0.15:
        return 0.0
    return ox * oy


def _is_reference_dim_text(text: str) -> bool:
    s = str(text or "").strip()
    return len(s) >= 3 and s.startswith("(") and s.endswith(")")


def _check_missing_overall_dims(
    dims: List[_NormalizedDim],
    view_boxes: Dict[str, Tuple[float, float, float, float]],
) -> List[CheckIssue]:
    issues: List[CheckIssue] = []
    primary_views = {
        v: box
        for v, box in view_boxes.items()
        if not any(v.startswith(pref) for pref in _NON_PRIMARY_VIEW_PREFIXES)
    }
    if not primary_views:
        return issues

    def _view_has_overall(vname: str, box: Tuple[float, float, float, float]) -> Tuple[bool, bool]:
        vx0, vy0, vx1, vy1 = box
        vw = max(0.0, vx1 - vx0)
        vh = max(0.0, vy1 - vy0)
        tol_w = max(2.0, 0.08 * vw)
        tol_h = max(2.0, 0.08 * vh)
        has_w = vw <= 1e-3
        has_h = vh <= 1e-3
        is_circular_box = abs(vw - vh) <= max(1.5, 0.06 * max(vw, vh, 1.0))

        for d in dims:
            if d.hidden:
                continue
            if d.view_name and d.view_name != vname:
                continue
            if d.kind == "LINEAR_H":
                span = abs(d.x2 - d.x1)
                if abs(span - vw) <= tol_w or abs(d.measurement - vw) <= tol_w:
                    has_w = True
            elif d.kind == "LINEAR_V":
                span = abs(d.y2 - d.y1)
                if abs(span - vh) <= tol_h or abs(d.measurement - vh) <= tol_h:
                    has_h = True
            elif d.kind == "DIAMETER" and is_circular_box:
                if abs(d.measurement - vw) <= tol_w:
                    has_w = True
                    has_h = True
        return has_w, has_h

    coverage: Dict[str, Tuple[bool, bool]] = {
        v: _view_has_overall(v, box) for v, box in primary_views.items()
    }
    front_has_w, front_has_h = coverage.get("FRONT", (False, False))

    for vname, box in primary_views.items():
        has_w, has_h = coverage[vname]
        need_w = True
        need_h = True
        if vname in ("TOP", "BOTTOM") and "FRONT" in primary_views and front_has_w:
            need_w = False
        elif vname in ("LEFT", "RIGHT") and "FRONT" in primary_views and front_has_h:
            need_h = False

        missing_axes: List[str] = []
        if need_w and not has_w:
            missing_axes.append("水平总长")
        if need_h and not has_h:
            missing_axes.append("竖直总高")

        if missing_axes:
            cx = 0.5 * (box[0] + box[2])
            cy = 0.5 * (box[1] + box[3])
            issues.append(
                CheckIssue(
                    code="MISSING_OVERALL_DIM",
                    severity=CheckSeverity.WARNING,
                    title=f"主视图缺少外形总尺寸 ({vname})",
                    detail=f"视图 {vname} 缺少{'、'.join(missing_axes)}外形总尺寸标注。",
                    view_name=vname,
                    paper_x=cx,
                    paper_y=cy,
                    dim_id="",
                )
            )
    return issues


def _check_undimensioned_holes(
    dims: List[_NormalizedDim],
    holes: List[_NormalizedHole],
) -> List[CheckIssue]:
    issues: List[CheckIssue] = []
    if not holes:
        return issues

    visible_dims = [d for d in dims if not d.hidden]

    for idx, h in enumerate(holes):
        hole_diam = 2.0 * h.radius
        diam_tol = max(0.5, 0.06 * hole_diam)
        prox_tol = max(h.radius + 3.0, 2.2 * h.radius)
        covered = False

        for d in visible_dims:
            if h.view_name and d.view_name and d.view_name != h.view_name:
                continue
            if d.kind in ("DIAMETER", "RADIUS", "THREAD", "HOLE_NOTE", "LEADER_NOTE"):
                for pt in (d.center_point, d.arrow_tip):
                    if pt is not None and math.hypot(pt[0] - h.cx, pt[1] - h.cy) <= prox_tol:
                        covered = True
                        break
                if covered:
                    break
                # Multi-hole pattern callout e.g. "4×Φ10" / "2-M8" in same view
                txt = d.text.upper()
                has_mult = any(sep in txt for sep in ("×", "X", "-"))
                if has_mult and d.kind in ("DIAMETER", "THREAD"):
                    if abs(d.measurement - hole_diam) <= diam_tol:
                        covered = True
                        break
                if has_mult and d.kind == "RADIUS" and abs(d.measurement - h.radius) <= diam_tol * 0.5:
                    covered = True
                    break
            elif d.kind in ("LINEAR_H", "LINEAR_V"):
                mid_x = 0.5 * (d.x1 + d.x2)
                mid_y = 0.5 * (d.y1 + d.y2)
                span = abs(d.x2 - d.x1) if d.kind == "LINEAR_H" else abs(d.y2 - d.y1)
                if math.hypot(mid_x - h.cx, mid_y - h.cy) <= prox_tol and abs(span - hole_diam) <= diam_tol:
                    covered = True
                    break

        if not covered:
            issues.append(
                CheckIssue(
                    code="UNDIMENSIONED_HOLE",
                    severity=CheckSeverity.WARNING,
                    title=f"检测到未标注孔特征 (Φ{hole_diam:.1f})",
                    detail=(
                        f"视图 {h.view_name or 'UNKNOWN'} 中坐标 ({h.cx:.1f}, {h.cy:.1f}) 处 "
                        f"Φ{hole_diam:.1f} 孔缺少直径或引线标注。"
                    ),
                    view_name=h.view_name,
                    paper_x=h.cx,
                    paper_y=h.cy,
                    dim_id=f"HOLE_{idx + 1}",
                )
            )
    return issues


def _check_text_overlaps(
    dims: List[_NormalizedDim],
    view_boxes: Dict[str, Tuple[float, float, float, float]],
) -> List[CheckIssue]:
    issues: List[CheckIssue] = []
    text_entries: List[Tuple[_NormalizedDim, Tuple[float, float, float, float]]] = []
    for d in dims:
        if d.hidden:
            continue
        box = _estimate_text_aabb(d)
        if box is not None:
            text_entries.append((d, box))

    # 1. Text-to-text AABB overlaps
    n = len(text_entries)
    for i in range(n):
        d1, b1 = text_entries[i]
        for j in range(i + 1, n):
            d2, b2 = text_entries[j]
            if _aabb_overlap_area(b1, b2) > 0.0:
                cx = 0.5 * (max(b1[0], b2[0]) + min(b1[2], b2[2]))
                cy = 0.5 * (max(b1[1], b2[1]) + min(b1[3], b2[3]))
                issues.append(
                    CheckIssue(
                        code="DIM_TEXT_OVERLAP",
                        severity=CheckSeverity.WARNING,
                        title="尺寸文字相互重叠",
                        detail=f"尺寸 {d1.dim_id} ({d1.text}) 与 {d2.dim_id} ({d2.text}) 的文字外框发生重叠。",
                        view_name=d1.view_name or d2.view_name,
                        paper_x=cx,
                        paper_y=cy,
                        dim_id=d1.dim_id,
                    )
                )

    # 2. Text-to-outline AABB overlaps
    for d, tb in text_entries:
        for vname, vbox in view_boxes.items():
            if _aabb_overlap_area(tb, vbox, inset=0.2) > 0.0:
                cx = 0.5 * (tb[0] + tb[2])
                cy = 0.5 * (tb[1] + tb[3])
                issues.append(
                    CheckIssue(
                        code="DIM_TEXT_OUTLINE_OVERLAP",
                        severity=CheckSeverity.WARNING,
                        title="尺寸文字与视图轮廓重叠",
                        detail=f"尺寸 {d.dim_id} ({d.text}) 的文字压盖视图 {vname} 的轮廓区域。",
                        view_name=d.view_name or vname,
                        paper_x=cx,
                        paper_y=cy,
                        dim_id=d.dim_id,
                    )
                )
                break

    return issues


def _check_frame_overflow(
    dims: List[_NormalizedDim],
    frame_bounds: Optional[Tuple[float, float, float, float]],
) -> List[CheckIssue]:
    if frame_bounds is None:
        return []
    fx0, fy0, fx1, fy1 = frame_bounds
    tol = 0.1
    issues: List[CheckIssue] = []

    for d in dims:
        if d.hidden:
            continue
        breach_pt: Optional[Tuple[float, float]] = None
        breach_reason = ""

        tb = _estimate_text_aabb(d)
        if tb is not None:
            if tb[0] < fx0 - tol or tb[2] > fx1 + tol or tb[1] < fy0 - tol or tb[3] > fy1 + tol:
                breach_pt = (0.5 * (tb[0] + tb[2]), 0.5 * (tb[1] + tb[3]))
                breach_reason = "尺寸文字超出图框安全边界"

        if breach_pt is None:
            for px, py in d.extra_points:
                if px < fx0 - tol or px > fx1 + tol or py < fy0 - tol or py > fy1 + tol:
                    breach_pt = (px, py)
                    breach_reason = "尺寸线或引线超出图框安全边界"
                    break

        if breach_pt is not None:
            issues.append(
                CheckIssue(
                    code="FRAME_BORDER_OVERFLOW",
                    severity=CheckSeverity.ERROR,
                    title="尺寸/引线超出图框边界",
                    detail=(
                        f"尺寸 {d.dim_id} ({d.text or d.kind}) {breach_reason}，"
                        f"越界位置 ({breach_pt[0]:.1f}, {breach_pt[1]:.1f})。"
                    ),
                    view_name=d.view_name,
                    paper_x=breach_pt[0],
                    paper_y=breach_pt[1],
                    dim_id=d.dim_id,
                )
            )
    return issues


def _find_exact_covering_chain(
    target_lo: float,
    target_hi: float,
    segments: List[Tuple[int, float, float]],
    tol_mm: float = 0.45,
) -> Optional[List[int]]:
    ordered = sorted(segments, key=lambda it: (it[1], it[2]))
    n = len(ordered)

    def _dfs(cur_pos: float, start_idx: int, chosen: List[int]) -> Optional[List[int]]:
        if len(chosen) >= 2 and abs(cur_pos - target_hi) <= tol_mm:
            return list(chosen)
        if len(chosen) >= 8:
            return None
        for idx in range(start_idx, n):
            orig_i, seg_lo, seg_hi = ordered[idx]
            if seg_lo > cur_pos + tol_mm:
                break
            if abs(seg_lo - cur_pos) <= tol_mm and seg_hi <= target_hi + tol_mm and seg_hi > cur_pos + tol_mm:
                chosen.append(orig_i)
                res = _dfs(seg_hi, idx + 1, chosen)
                if res is not None:
                    return res
                chosen.pop()
        return None

    return _dfs(target_lo, 0, [])


def _check_closed_dimension_chains(
    dims: List[_NormalizedDim],
    tol_mm: float = 0.45,
) -> List[CheckIssue]:
    issues: List[CheckIssue] = []
    groups: Dict[Tuple[str, str], List[_NormalizedDim]] = {}
    for d in dims:
        if d.hidden:
            continue
        if d.kind in ("LINEAR_H", "LINEAR_V"):
            groups.setdefault((d.view_name, d.kind), []).append(d)

    for (vname, kind), group_dims in groups.items():
        if len(group_dims) < 3:
            continue
        intervals: List[Tuple[float, float]] = []
        for d in group_dims:
            if kind == "LINEAR_H":
                intervals.append((min(d.x1, d.x2), max(d.x1, d.x2)))
            else:
                intervals.append((min(d.y1, d.y2), max(d.y1, d.y2)))
        spans = [hi - lo for (lo, hi) in intervals]
        order_desc = sorted(range(len(group_dims)), key=lambda i: spans[i], reverse=True)

        reported_keys = set()
        for ov_idx in order_desc:
            ov_dim = group_dims[ov_idx]
            if _is_reference_dim_text(ov_dim.text):
                continue
            ov_lo, ov_hi = intervals[ov_idx]
            ov_span = spans[ov_idx]
            if ov_span <= 2.0 * tol_mm:
                continue

            sub_segs: List[Tuple[int, float, float]] = []
            for i, (s_lo, s_hi) in enumerate(intervals):
                if i == ov_idx:
                    continue
                if _is_reference_dim_text(group_dims[i].text):
                    continue
                if s_lo >= ov_lo - tol_mm and s_hi <= ov_hi + tol_mm and (s_hi - s_lo) < ov_span - tol_mm:
                    sub_segs.append((i, s_lo, s_hi))

            chain = _find_exact_covering_chain(ov_lo, ov_hi, sub_segs, tol_mm=tol_mm)
            if chain:
                key = (ov_idx, tuple(sorted(chain)))
                if key in reported_keys:
                    continue
                reported_keys.add(key)
                seg_labels = [group_dims[i].text or f"{spans[i]:.1f}" for i in chain]
                ov_label = ov_dim.text or f"{ov_span:.1f}"
                px, py = ov_dim.text_pos if ov_dim.text_pos else (0.5 * (ov_dim.x1 + ov_dim.x2), 0.5 * (ov_dim.y1 + ov_dim.y2))
                issues.append(
                    CheckIssue(
                        code="CLOSED_DIM_CHAIN",
                        severity=CheckSeverity.ERROR,
                        title="存在封闭尺寸链（过约束）",
                        detail=(
                            f"视图 {vname or 'UNKNOWN'} {kind} 方向总尺寸 {ov_label} "
                            f"与分段尺寸 [{' + '.join(seg_labels)}] 形成封闭链，建议将冗余段改为参考尺寸。"
                        ),
                        view_name=vname,
                        paper_x=px,
                        paper_y=py,
                        dim_id=ov_dim.dim_id,
                    )
                )
    return issues


def _check_title_block_fields(
    title_block_meta: Any,
    frame_bounds: Optional[Tuple[float, float, float, float]],
) -> List[CheckIssue]:
    if title_block_meta is None:
        return []
    issues: List[CheckIssue] = []
    tb_x = frame_bounds[2] - 40.0 if frame_bounds else 0.0
    tb_y = frame_bounds[1] + 20.0 if frame_bounds else 0.0

    for field_key, field_label in REQUIRED_TITLE_BLOCK_FIELDS:
        raw_val = _get_attr(title_block_meta, field_key, default=None)
        val_str = str(raw_val).strip() if raw_val is not None else ""
        if val_str.lower() in _PLACEHOLDER_VALUES:
            issues.append(
                CheckIssue(
                    code="MISSING_TITLE_BLOCK_FIELD",
                    severity=CheckSeverity.ERROR,
                    title=f"标题栏缺少必填项：{field_label}",
                    detail=f"标题栏字段 `{field_key}`（{field_label}）为空或未填写。",
                    view_name="TITLE_BLOCK",
                    paper_x=tb_x,
                    paper_y=tb_y,
                    dim_id=field_key,
                )
            )
    return issues


def run_drawing_checks(
    sheet_data_or_dims: Any,
    view_boxes: Any,
    frame_bounds: Any,
    title_block_meta: Optional[Any] = None,
    holes: Optional[Any] = None,
) -> List[CheckIssue]:
    """Run all 6 pre-flight engineering drawing checks and return structured issues.

    Parameters
    ----------
    sheet_data_or_dims:
        Sequence of `PlannedDimension` / `ManualDimensionRecord` / dicts, or a sheet
        dictionary / `ConversionResult`-like object containing dimensions.
    view_boxes:
        Mapping of `view_name -> (x0, y0, x1, y1)` or `view_name -> PlacedView2D`.
    frame_bounds:
        Safe inner frame border `(x0, y0, x1, y1)` (or dict with border bounds).
    title_block_meta:
        Optional dict or object containing required title-block fields
        (`drawing_no`, `part_name`, `material`, `scale`). If `None`, checks
        `sheet_data_or_dims["title_block_meta"]` when available, otherwise skips rule (f).
    holes:
        Optional sequence or per-view dict of detected holes (`Circle2D` or dicts).
    """
    dims = _normalize_dims(sheet_data_or_dims)
    norm_views = _normalize_view_boxes(view_boxes, sheet_data_or_dims)
    norm_frame = _as_box(frame_bounds)
    norm_holes = _normalize_holes(holes, view_boxes, sheet_data_or_dims)

    if title_block_meta is None and isinstance(sheet_data_or_dims, dict) and "title_block_meta" in sheet_data_or_dims:
        title_block_meta = sheet_data_or_dims["title_block_meta"]

    issues: List[CheckIssue] = []
    issues.extend(_check_missing_overall_dims(dims, norm_views))
    issues.extend(_check_undimensioned_holes(dims, norm_holes))
    issues.extend(_check_text_overlaps(dims, norm_views))
    issues.extend(_check_frame_overflow(dims, norm_frame))
    issues.extend(_check_closed_dimension_chains(dims))
    issues.extend(_check_title_block_fields(title_block_meta, norm_frame))
    return issues


def issues_to_json_dict(issues: Sequence[CheckIssue]) -> Dict[str, Any]:
    """Serialize a sequence of `CheckIssue` items into a CLI-ready JSON dictionary."""
    counts = {
        CheckSeverity.ERROR.value: 0,
        CheckSeverity.WARNING.value: 0,
        CheckSeverity.INFO.value: 0,
    }
    serialized: List[Dict[str, Any]] = []
    for issue in issues:
        d = issue.to_dict()
        sev = d["severity"]
        counts[sev] = counts.get(sev, 0) + 1
        serialized.append(d)
    return {
        "passed": counts[CheckSeverity.ERROR.value] == 0,
        "total": len(serialized),
        "summary": counts,
        "issues": serialized,
    }


__all__ = [
    "CheckSeverity",
    "CheckIssue",
    "REQUIRED_TITLE_BLOCK_FIELDS",
    "run_drawing_checks",
    "issues_to_json_dict",
]

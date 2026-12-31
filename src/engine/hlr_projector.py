"""
Stage 3: 3D-to-2D Hidden Line Removal (`HLRBRep_Algo`) & Shapely 2D Topology Cleaning (`engine/hlr_projector.py`).
Supports:
  1. Up to 6 Standard Orthographic Views (`FRONT`, `TOP`, `LEFT`, `RIGHT`, `BOTTOM`, `ISO`) + Adjustable Isometric Direction (`SE`, `SW`, `NE`, `NW`).
  2. Manual Interactive 3D Full/Half/Offset Section View `SECTION_AA` (`A-A 剖视图`) and Magnified Detail View `DETAIL_B` (`局部放大图 B`).
  3. Dual-layer HLR Caching (in-memory `_HLR_MEMORY_CACHE` + disk `projects/<stem>/cache_hlr/`).
"""

import hashlib
import json
import math
import threading
from copy import copy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge, unary_union

from core.app_paths import DEFAULT_HLR_CACHE_DIR, PROJECTS_DIR
from core.arc_geometry import ccw_arc_extrema
from core.config_manager import DEFAULT_CONFIG, ISO_VIEW_DIRECTION_PRESETS, DrawingConfig, ViewName
from core.locked_lru import LockedLRUCache
from core.models import Arc2D, Circle2D, FeatureSummary3D, ProjectedView2D, Segment2D
from engine.occ_guard import occ_locked

try:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepLib import BRepLib
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_BSplineCurve, GeomAbs_BezierCurve, GeomAbs_Circle, GeomAbs_Line
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    from OCP.HLRAlgo import HLRAlgo_Projector
    from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape, HLRBRep_PolyAlgo, HLRBRep_PolyHLRToShape
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    HAS_NATIVE_PYOCC = True
except ImportError:
    HAS_NATIVE_PYOCC = False


VIEW_AXES: Dict[str, Tuple[Tuple[float, float, float], Tuple[float, float, float]]] = {
    "FRONT": ((0.0, -1.0, 0.0), (1.0, 0.0, 0.0)),
    "TOP": ((0.0, 0.0, 1.0), (1.0, 0.0, 0.0)),
    "BOTTOM": ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0)),
    "LEFT": ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
    "RIGHT": ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
    "ISO": ((0.57735027, -0.57735027, 0.57735027), (0.70710678, 0.70710678, 0.0)),
}

# Cap of 64 is enough for a handful of models × 6 standard views, plus
# section/detail and a few sub-part views, without unbounded growth.
HLR_MEMORY_CACHE_MAX = 64
_HLR_CACHE_LOCK = threading.RLock()
_HLR_MEMORY_CACHE: LockedLRUCache[Tuple[str, str], ProjectedView2D] = LockedLRUCache(
    HLR_MEMORY_CACHE_MAX, lock=_HLR_CACHE_LOCK
)

def _get_iso_axes(config: DrawingConfig) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    iso_dir = getattr(config, "iso_view_dir", "SE") or "SE"
    for code, _zh, _en, normal, vx in ISO_VIEW_DIRECTION_PRESETS:
        if code == iso_dir:
            return normal, vx
    return VIEW_AXES["ISO"]


def _compute_step_file_signature(
    step_file_path: Optional[str | Path],
    config: DrawingConfig,
    solid_seq: int = 0,
    skip_hidden_lines: bool = False,
) -> str:
    h = hashlib.sha256()
    raw_str = str(step_file_path or "")
    base_file = raw_str.split("#")[0]
    sub_tag = raw_str.split("#")[1] if "#" in raw_str else f"seq_{solid_seq}"

    if base_file:
        p = Path(base_file)
        if p.exists() and p.is_file():
            st = p.stat()
            h.update(p.name.encode("utf-8"))
            h.update(f"::{st.st_size}::{st.st_mtime_ns}::{sub_tag}".encode("utf-8"))
        else:
            h.update(f"{Path(base_file).name}::{sub_tag}".encode("utf-8"))
    else:
        h.update(f"in_memory_shape::{sub_tag}".encode("utf-8"))

    iso_d = getattr(config, "iso_view_dir", "SE") or "SE"
    hlr_m = str(getattr(config, "hlr_mode", "EXACT") or "EXACT").upper()
    sec_r = float(getattr(config, "section_aa_ratio", 0.0) or 0.0)
    sec_dir = str(getattr(config, "section_aa_dir", "HORIZONTAL") or "HORIZONTAL")
    sec_mode = str(getattr(config, "section_aa_mode", "FULL") or "FULL")
    det_cx = float(getattr(config, "detail_b_cx_ratio", 0.0) or 0.0)
    det_cy = float(getattr(config, "detail_b_cy_ratio", 0.0) or 0.0)
    det_r = float(getattr(config, "detail_b_radius_mm", 0.0) or 0.0)
    det_s = float(getattr(config, "detail_b_scale", 2.0) or 2.0)
    h.update(
        f"::hlr_v25::{hlr_m}::{int(bool(skip_hidden_lines))}::{config.angular_deflection_rad:.4f}::{config.chordal_deflection_mm:.4f}::{config.min_edge_length_mm:.4f}"
        f"::{config.hatch_pattern}::{config.hatch_angle_deg:.1f}::{config.hatch_pitch_mm:.2f}"
        f"::{iso_d}::{sec_r:.3f}::{sec_dir}::{sec_mode}::{det_cx:.3f}::{det_cy:.3f}::{det_r:.1f}::{det_s:.2f}".encode("utf-8")
    )
    return h.hexdigest()[:24]


def _serialize_projected_view(pv: ProjectedView2D) -> Dict[str, Any]:
    return {
        "view_name": pv.view_name,
        "bbox_2d": list(pv.bbox_2d),
        "source_solid_anchors": pv.source_solid_anchors,
        "visible_segments": [[s.x1, s.y1, s.x2, s.y2, s.layer] for s in pv.visible_segments],
        "hidden_segments": [[s.x1, s.y1, s.x2, s.y2, s.layer] for s in pv.hidden_segments],
        "center_segments": [[s.x1, s.y1, s.x2, s.y2, s.layer] for s in pv.center_segments],
        "circles": [[c.cx, c.cy, c.radius, c.layer, c.is_hole] for c in pv.circles],
        "arcs": [[a.cx, a.cy, a.radius, a.start_angle_deg, a.end_angle_deg, a.layer] for a in pv.arcs],
    }


def _deserialize_projected_view(data: Dict[str, Any]) -> ProjectedView2D:
    return ProjectedView2D(
        view_name=data["view_name"],
        bbox_2d=tuple(data["bbox_2d"]),  # type: ignore
        source_solid_anchors={int(k): tuple(v) for k,v in data["source_solid_anchors"].items()} if data.get("source_solid_anchors") is not None else None,
        visible_segments=[Segment2D(float(x1), float(y1), float(x2), float(y2), str(lyr)) for x1, y1, x2, y2, lyr in data.get("visible_segments", [])],
        hidden_segments=[Segment2D(float(x1), float(y1), float(x2), float(y2), str(lyr)) for x1, y1, x2, y2, lyr in data.get("hidden_segments", [])],
        center_segments=[Segment2D(float(x1), float(y1), float(x2), float(y2), str(lyr)) for x1, y1, x2, y2, lyr in data.get("center_segments", [])],
        circles=[Circle2D(float(cx), float(cy), float(r), str(lyr), bool(ih)) for cx, cy, r, lyr, ih in data.get("circles", [])],
        arcs=[Arc2D(float(cx), float(cy), float(r), float(a0), float(a1), str(lyr)) for cx, cy, r, a0, a1, lyr in data.get("arcs", [])],
    )


def get_cached_hlr_view(
    file_sig: str,
    view_name: str,
    cache_dir: Optional[Path] = None,
    solid_seq: int = 0,
) -> Optional[ProjectedView2D]:
    key = (file_sig, view_name)
    hit = _HLR_MEMORY_CACHE.get(key)
    if hit is not None:
        return hit

    target_dir = cache_dir if cache_dir is not None else DEFAULT_HLR_CACHE_DIR
    prefix = f"part{solid_seq}_" if solid_seq > 0 else ""
    named_file = target_dir / f"{prefix}{view_name}.json"
    sig_file = target_dir / f"{file_sig}_{view_name}.json"

    for cand_file in (named_file, sig_file):
        if cand_file.exists():
            try:
                raw = json.loads(cand_file.read_text(encoding="utf-8"))
                if raw.get("file_sig") == file_sig:
                    pv = _deserialize_projected_view(raw)
                    _HLR_MEMORY_CACHE[key] = pv
                    return pv
                try:
                    cand_file.unlink()
                except Exception:
                    pass
            except Exception:
                pass
    return None


def save_cached_hlr_view(
    file_sig: str,
    view_name: str,
    pv: ProjectedView2D,
    cache_dir: Optional[Path] = None,
    solid_seq: int = 0,
) -> None:
    key = (file_sig, view_name)
    _HLR_MEMORY_CACHE[key] = pv
    try:
        target_dir = cache_dir if cache_dir is not None else DEFAULT_HLR_CACHE_DIR
        target_dir.mkdir(parents=True, exist_ok=True)
        payload = _serialize_projected_view(pv)
        payload["file_sig"] = file_sig
        prefix = f"part{solid_seq}_" if solid_seq > 0 else ""
        named_file = target_dir / f"{prefix}{view_name}.json"
        named_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _iter_workspace_hlr_cache_dirs() -> List[Path]:
    """Return every ``*/cache_hlr`` directory under the app-root projects folder."""
    dirs: List[Path] = []
    try:
        root = PROJECTS_DIR
        if root.exists():
            for d in root.glob("*/cache_hlr"):
                if d.is_dir():
                    dirs.append(d)
    except Exception:
        pass
    return dirs


def clear_hlr_cache(cache_dir: Optional[Path] = None) -> None:
    """Clear the in-memory HLR cache and matching on-disk JSON files.

    When ``cache_dir`` is omitted (the GUI / CLI no-arg path), delete ``*.json``
    under the default ``projects/.hlr_cache`` and every ``projects/*/cache_hlr/``
    workspace cache, resolved via ``app_paths.PROJECTS_DIR`` (not cwd).
    When ``cache_dir`` is passed, clear memory plus that directory only.
    """
    _HLR_MEMORY_CACHE.clear()
    dirs: List[Path] = []
    if cache_dir is not None:
        dirs.append(cache_dir)
    else:
        dirs.append(DEFAULT_HLR_CACHE_DIR)
        dirs.extend(_iter_workspace_hlr_cache_dirs())
    seen = set()
    for d in dirs:
        if not d:
            continue
        key = str(d.resolve()) if d.exists() else str(d)
        if key in seen:
            continue
        seen.add(key)
        if d.exists():
            for f in d.glob("*.json"):
                try:
                    f.unlink()
                except Exception:
                    pass


def _project_3d_point_to_view(pt: Tuple[float, float, float], view_name: str, config: Optional[DrawingConfig] = None) -> Tuple[float, float]:
    x, y, z = pt
    if view_name in VIEW_AXES and view_name != "ISO":
        normal, vx = VIEW_AXES[view_name]
    else:
        normal, vx = _get_iso_axes(config or DEFAULT_CONFIG)
    vy = (
        normal[1] * vx[2] - normal[2] * vx[1],
        normal[2] * vx[0] - normal[0] * vx[2],
        normal[0] * vx[1] - normal[1] * vx[0],
    )
    u = x * vx[0] + y * vx[1] + z * vx[2]
    v = x * vy[0] + y * vy[1] + z * vy[2]
    return (u, v)


def _arc_world_ccw_angles_deg(
    cx: float,
    cy: float,
    p_start: Tuple[float, float],
    p_mid: Tuple[float, float],
    p_end: Tuple[float, float],
) -> Tuple[float, float]:
    """Compute DXF/Qt world-space CCW (start_angle_deg, end_angle_deg) from 3 evaluated points."""
    def _norm_deg(x: float, y: float) -> float:
        ang = math.degrees(math.atan2(y - cy, x - cx)) % 360.0
        return 0.0 if ang >= 360.0 - 1e-9 or ang < 1e-9 else ang

    a0 = _norm_deg(p_start[0], p_start[1])
    am = _norm_deg(p_mid[0], p_mid[1])
    a1 = _norm_deg(p_end[0], p_end[1])
    ccw_01 = (a1 - a0) % 360.0
    ccw_0m = (am - a0) % 360.0
    if ccw_0m <= ccw_01 + 1e-6:
        return (a0, a1)
    return (a1, a0)


def _merge_angle_intervals_deg(
    spans: List[Tuple[float, float]],
    tol_deg: float = 1.5,
) -> List[Tuple[float, float]]:
    """Union CCW angular intervals on [0, 360) without double-counting overlapping arcs."""
    pieces: List[Tuple[float, float]] = []
    for raw_a0, raw_a1 in spans:
        a0 = float(raw_a0) % 360.0
        a1 = float(raw_a1) % 360.0
        span = (a1 - a0) % 360.0
        if span <= 1e-6:
            if abs(float(raw_a1) - float(raw_a0)) >= 359.5:
                pieces.append((0.0, 360.0))
            continue
        if a0 + span <= 360.0 + 1e-9:
            pieces.append((a0, min(360.0, a0 + span)))
        else:
            pieces.append((a0, 360.0))
            pieces.append((0.0, (a0 + span) - 360.0))
    if not pieces:
        return []
    pieces.sort(key=lambda iv: (iv[0], iv[1]))
    merged: List[List[float]] = [[pieces[0][0], pieces[0][1]]]
    for lo, hi in pieces[1:]:
        if lo <= merged[-1][1] + tol_deg:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    if len(merged) >= 2 and merged[0][0] <= tol_deg and (360.0 - merged[-1][1]) <= tol_deg:
        wrapped_lo = merged[-1][0]
        wrapped_hi = merged[0][1] + 360.0
        merged = merged[1:-1] + [[wrapped_lo, wrapped_hi]]
    return [(lo, hi) for lo, hi in merged]


def _merge_coaxial_arcs_into_circles(
    circles: List[Circle2D],
    arcs: List[Arc2D],
    tol_mm: float = 0.08,
) -> Tuple[List[Circle2D], List[Arc2D]]:
    merged_circles: List[Circle2D] = list(circles)
    remaining_arcs: List[Arc2D] = []

    groups: List[List[Arc2D]] = []
    for arc in arcs:
        placed = False
        for grp in groups:
            ref = grp[0]
            merge_tol = min(tol_mm, max(1e-7, min(arc.radius, ref.radius) * 1e-3))
            if math.hypot(arc.cx - ref.cx, arc.cy - ref.cy) <= merge_tol and abs(arc.radius - ref.radius) <= merge_tol:
                grp.append(arc)
                placed = True
                break
        if not placed:
            groups.append([arc])

    for grp in groups:
        ref = grp[0]
        merged_spans = _merge_angle_intervals_deg(
            [(a.start_angle_deg, a.end_angle_deg) for a in grp], tol_deg=1e-6
        )
        total_span = sum(hi - lo for lo, hi in merged_spans)
        if total_span >= 359.999999:
            if not any(math.hypot(c.cx - ref.cx, c.cy - ref.cy) <= min(tol_mm, max(1e-7, min(c.radius, ref.radius) * 1e-3)) and abs(c.radius - ref.radius) <= min(tol_mm, max(1e-7, min(c.radius, ref.radius) * 1e-3)) for c in merged_circles):
                merged_circles.append(Circle2D(cx=ref.cx, cy=ref.cy, radius=ref.radius, layer="VISIBLE", is_hole=True))
        else:
            for lo, hi in merged_spans:
                remaining_arcs.append(
                    Arc2D(
                        cx=ref.cx,
                        cy=ref.cy,
                        radius=ref.radius,
                        start_angle_deg=lo % 360.0,
                        end_angle_deg=hi % 360.0,
                        layer=ref.layer,
                    )
                )

    return merged_circles, remaining_arcs


def _geometry_config_for_extent(config: DrawingConfig, diagonal: float) -> DrawingConfig:
    """Keep source-space tolerances proportionate for physically tiny models.

    Fixed 0.1-mm filtering and 0.08-mm hidden-edge buffering can erase
    an entire submillimetre part. Preserve explicitly tighter settings
    and never mutate the user's drawing configuration or model units.
    """
    if not math.isfinite(diagonal) or diagonal <= 0.0:
        return config
    result = copy(config)
    result.min_edge_length_mm = min(config.min_edge_length_mm, max(1e-7, diagonal * 0.001))
    result.chordal_deflection_mm = min(config.chordal_deflection_mm, max(1e-7, diagonal * 0.0003))
    result.visible_overkill_buffer_mm = min(config.visible_overkill_buffer_mm, max(1e-7, diagonal * 0.0008))
    result.centerline_overshoot_mm = min(config.centerline_overshoot_mm, max(1e-7, diagonal * 0.025))
    return result


def _geometry_config_for_slender_poly_ortho(
    config: DrawingConfig, spans: Tuple[float, float, float],
) -> DrawingConfig:
    """Preserve fine *actual* silhouette edges on slender freeform parts.

    Their tiny transverse helical/curved facets are real visible geometry,
    not numerical noise scaled by the longest dimension. Keep the existing
    mesh and a bounded transverse-relative segment floor; callers use this
    only for exact-mode orthographic freeform Poly HLR, not general ISO.
    """
    positive = [x for x in spans if math.isfinite(x) and x > 1e-7]
    if len(positive) != 3 or max(positive)/min(positive) < 20.0:
        return config
    result = copy(config)
    result.min_edge_length_mm = min(config.min_edge_length_mm, max(1e-5, min(positive)*0.0006))
    return result


def clean_and_overkill_2d_lines(
    visible_lines: List[LineString],
    hidden_lines: List[LineString],
    config: DrawingConfig,
) -> Tuple[List[Segment2D], List[Segment2D]]:
    min_len = config.min_edge_length_mm
    quantization_mm = max(1e-9, min(0.01, min_len * 0.1))

    def _dedup_lines(lines: List[LineString]) -> List[LineString]:
        # Fast O(N) quantized endpoint dedup removes duplicate coincident HLR/PolyAlgo edges before unary_union.
        seen_seg = set()
        out_lns: List[LineString] = []
        for ln in lines:
            coords = ln.coords
            n_pts = len(coords)
            if n_pts < 2:
                continue
            if n_pts == 2:
                p1, p2 = coords[0], coords[1]
                if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < min_len:
                    continue
                k1 = (int(round(p1[0] / quantization_mm)), int(round(p1[1] / quantization_mm)))
                k2 = (int(round(p2[0] / quantization_mm)), int(round(p2[1] / quantization_mm)))
                key = (k1, k2) if k1 <= k2 else (k2, k1)
                if key in seen_seg:
                    continue
                seen_seg.add(key)
                out_lns.append(ln)
            else:
                if ln.length >= min_len:
                    out_lns.append(ln)
        return out_lns

    def _geom_to_segments(geom: Any, layer_name: str) -> List[Segment2D]:
        if geom is None or geom.is_empty:
            return []
        if isinstance(geom, MultiLineString):
            geom = linemerge(geom)
        geoms = [geom] if isinstance(geom, LineString) else list(getattr(geom, "geoms", []))
        out: List[Segment2D] = []
        for g in geoms:
            if not isinstance(g, LineString):
                continue
            coords = list(g.coords)
            if len(coords) < 2:
                continue
            for i in range(len(coords) - 1):
                p1, p2 = coords[i], coords[i + 1]
                if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) >= min_len:
                    out.append(Segment2D(p1[0], p1[1], p2[0], p2[1], layer=layer_name))
        return out

    def _lines_to_segments_direct(lines: List[LineString], layer_name: str) -> List[Segment2D]:
        out: List[Segment2D] = []
        for g in lines:
            coords = list(g.coords)
            if len(coords) < 2:
                continue
            for i in range(len(coords) - 1):
                p1, p2 = coords[i], coords[i + 1]
                if math.hypot(p2[0] - p1[0], p2[1] - p1[1]) >= min_len:
                    out.append(Segment2D(p1[0], p1[1], p2[0], p2[1], layer=layer_name))
        return out

    valid_vis = _dedup_lines(visible_lines)
    if not hidden_lines and len(valid_vis) > 4000:
        # Already O(N) quantized-deduped; skip expensive GEOS planar-graph noding on huge projections
        return _lines_to_segments_direct(valid_vis, "VISIBLE"), []
    vis_union = unary_union(valid_vis) if valid_vis else None
    vis_segs = _geom_to_segments(vis_union, "VISIBLE")
    if not hidden_lines:
        return vis_segs, []

    valid_hid = _dedup_lines(hidden_lines)
    if not valid_hid:
        return vis_segs, []

    hid_union = unary_union(valid_hid)
    if vis_union is not None and not vis_union.is_empty:
        # Compute visible overkill buffer ONCE (quad_segs=2 flat cap avoids 16-vertex round cap bloat)
        # and run a single GEOS spatial-indexed batch difference instead of N per-line buffers.
        vis_buf = vis_union.buffer(
            config.visible_overkill_buffer_mm,
            quad_segs=2,
            cap_style="flat",
            join_style="mitre",
        )
        hid_cleaned = hid_union.difference(vis_buf)
    else:
        hid_cleaned = hid_union

    hid_segs = _geom_to_segments(hid_cleaned, "HIDDEN")
    return vis_segs, hid_segs


def _extract_compound_edges_pyocc(
    compound: Any,
    config: DrawingConfig,
    discretize_circles: bool = False,
) -> Tuple[List[LineString], List[Circle2D], List[Arc2D]]:
    lines: List[LineString] = []
    circles: List[Circle2D] = []
    arcs: List[Arc2D] = []
    min_len = min(config.min_edge_length_mm, 0.03) if discretize_circles else config.min_edge_length_mm
    with occ_locked():
        if compound is None or compound.IsNull():
            return lines, circles, arcs

        # HLRBRep_HLRToShape returns 2D PCurve edges without 3D curves; BuildCurves3d MUST be called
        # so BRepAdaptor_Curve never fails silently and drops visible ISO/ortho edges.
        try:
            BRepLib.BuildCurves3d_s(compound)
        except Exception:
            pass

        exp = TopExp_Explorer(compound, TopAbs_EDGE)
        while exp.More():
            edge = TopoDS.Edge(exp.Current())
            try:
                adaptor = BRepAdaptor_Curve(edge)
                ctype = adaptor.GetType()
                first_u = adaptor.FirstParameter()
                last_u = adaptor.LastParameter()
                if not (math.isfinite(first_u) and math.isfinite(last_u)) or abs(last_u - first_u) <= 1e-9:
                    exp.Next()
                    continue

                if ctype == GeomAbs_Line:
                    p1 = adaptor.Value(first_u)
                    p2 = adaptor.Value(last_u)
                    x1, y1, x2, y2 = p1.X(), p1.Y(), p2.X(), p2.Y()
                    if math.hypot(x2 - x1, y2 - y1) >= min_len:
                        lines.append(LineString([(x1, y1), (x2, y2)]))
                elif ctype == GeomAbs_Circle and not discretize_circles:
                    circ = adaptor.Circle()
                    loc = circ.Location()
                    r = float(circ.Radius())
                    span_deg = math.degrees(abs(last_u - first_u))
                    if span_deg >= 359.999999:
                        circles.append(Circle2D(cx=loc.X(), cy=loc.Y(), radius=r, layer="VISIBLE"))
                    else:
                        p_start = adaptor.Value(first_u)
                        p_mid = adaptor.Value(0.5 * (first_u + last_u))
                        p_end = adaptor.Value(last_u)
                        a0_deg, a1_deg = _arc_world_ccw_angles_deg(
                            loc.X(),
                            loc.Y(),
                            (p_start.X(), p_start.Y()),
                            (p_mid.X(), p_mid.Y()),
                            (p_end.X(), p_end.Y()),
                        )
                        arcs.append(
                            Arc2D(
                                cx=loc.X(),
                                cy=loc.Y(),
                                radius=r,
                                start_angle_deg=a0_deg,
                                end_angle_deg=a1_deg,
                                layer="VISIBLE",
                            )
                        )
                else:
                    pts = []
                    try:
                        defl = GCPnts_QuasiUniformDeflection(adaptor, config.chordal_deflection_mm, first_u, last_u)
                        if defl.IsDone() and defl.NbPoints() >= 2:
                            pts = [
                                (deflated_pt.X(), deflated_pt.Y())
                                for deflated_pt in (defl.Value(i) for i in range(1, defl.NbPoints() + 1))
                            ]
                    except Exception:
                        pts = []
                    if len(pts) < 2:
                        # Uniform parameter sampling fallback so curved/clipped HLR edges are never dropped
                        n_samp = 24
                        pts = []
                        for si in range(n_samp + 1):
                            u_s = first_u + (last_u - first_u) * (si / n_samp)
                            ps = adaptor.Value(u_s)
                            pts.append((ps.X(), ps.Y()))
                    if len(pts) >= 2:
                        seg = LineString(pts)
                        if seg.length >= min_len:
                            lines.append(seg)
            except Exception:
                pass
            exp.Next()

    return lines, circles, arcs


def _native_visible_occurrence_anchors(hlr_output: Any, model: Any, config: DrawingConfig) -> Dict[int, Tuple[float, float]]:
    """Retrieve visible projected edges of each actual original solid from
    the *same* global native HLR calculation. An occluded solid returns no
    visible compound. Never fall back to the nearest unrelated outline.
    Caller holds the OCC lock.
    """
    from engine.step_reader import _extract_solids
    anchors: Dict[int, Tuple[float, float]] = {}
    if hlr_output is None:
        return anchors
    for seq, solid in enumerate(_extract_solids(model), start=1):
        best = None
        best_len = 0.0
        # Use one true nondegenerate projected source edge, not a bbox centre.
        for method in ("VCompound", "OutLineVCompound", "Rg1LineVCompound", "RgNLineVCompound"):
            fn = getattr(hlr_output, method, None)
            if fn is None:
                continue
            try:
                comp = fn(solid)
                if comp is None or comp.IsNull():
                    continue
                lines, _, _ = _extract_compound_edges_pyocc(comp, config, discretize_circles=True)
            except Exception:
                continue
            for line in lines:
                if line.length > best_len:
                    best_len = float(line.length)
                    pt = line.interpolate(0.5, normalized=True)
                    best = (float(pt.x), float(pt.y))
        if best is not None:
            anchors[seq] = best
    return anchors


def project_three_views(
    shape: Any,
    features_3d: FeatureSummary3D,
    config: DrawingConfig,
    step_file_path: Optional[str | Path] = None,
    cache_dir: Optional[Path] = None,
    force_recalculate: bool = False,
    skip_hidden_lines: bool = False,
) -> Tuple[Dict[ViewName, ProjectedView2D], bool]:
    """
    Project the 3D shape into all user-enabled views (`FRONT`, `TOP`, `LEFT`, `ISO`, `RIGHT`, `BOTTOM`)
    with dual-layer HLR caching (`(views_dict, all_from_cache)`).
    """
    all_supported = set(VIEW_AXES.keys()) | {"SECTION_AA", "DETAIL_B"}
    active_views = [v for v in config.enabled_views if v in all_supported] or ["FRONT", "TOP", "LEFT", "ISO"]
    base_ortho_needed = [v for v in active_views if v in VIEW_AXES]
    if ("SECTION_AA" in active_views or "DETAIL_B" in active_views) and "FRONT" not in base_ortho_needed:
        base_ortho_needed.insert(0, "FRONT")
    if "SECTION_AA" in active_views and getattr(config, "section_aa_dir", "HORIZONTAL") == "VERTICAL" and "LEFT" not in base_ortho_needed:
        base_ortho_needed.append("LEFT")
    eff_path = step_file_path
    solid_seq = 0
    if isinstance(shape, dict):
        if not eff_path:
            eff_path = shape.get("path", "")
        solid_seq = int(shape.get("solid_seq", 0))
    file_sig = _compute_step_file_signature(eff_path, config, solid_seq=solid_seq, skip_hidden_lines=skip_hidden_lines) if getattr(config, "enable_hlr_cache", True) else ""

    cached_views: Dict[ViewName, ProjectedView2D] = {}
    missing_views: List[str] = []
    for vn in base_ortho_needed:
        cv = get_cached_hlr_view(file_sig, vn, cache_dir=cache_dir, solid_seq=solid_seq) if (file_sig and not force_recalculate) else None
        if cv is not None:
            cached_views[vn] = cv  # type: ignore
        else:
            missing_views.append(vn)

    all_hit = (len(missing_views) == 0)

    from engine.step_reader import get_occ_shape, occ_has_cylindrical_faces, parsed_has_analytic_curves
    occ = get_occ_shape(shape)
    use_analytic = False
    if missing_views:
        if occ is None:
            use_analytic = True
        elif parsed_has_analytic_curves(shape) and not occ_has_cylindrical_faces(occ):
            # Generated samples store holes as CIRCLE records, not cylindrical faces.
            # Native HLR of the uncut solid would drop hole edges and dimensions.
            use_analytic = True
    if missing_views and use_analytic:
        from engine.occ_bridge import project_views_via_bridge
        computed = project_views_via_bridge(shape, features_3d, config, target_views=missing_views, skip_hidden_lines=skip_hidden_lines)
        for vn, pv in computed.items():
            cached_views[vn] = pv
            if file_sig:
                save_cached_hlr_view(file_sig, vn, pv, cache_dir=cache_dir, solid_seq=solid_seq)
        missing_views = []

    use_fast_hlr = str(getattr(config, "hlr_mode", "EXACT") or "EXACT").upper() == "FAST"
    # Pre-compute model bounding-box diagonal and face count ONCE before looping views
    # so meshing and PolyAlgo loading are never duplicated per view.
    _bbox_3d = None
    if isinstance(shape, dict):
        _bbox_3d = shape.get("bbox") or (shape.get("parsed_step") or {}).get("bbox")
    if _bbox_3d is None and occ is not None:
        try:
            from engine.step_reader import compute_exact_bbox_pyocc
            _bbox_3d = compute_exact_bbox_pyocc(occ)
        except Exception:
            _bbox_3d = None
    if _bbox_3d is None:
        _xp = getattr(features_3d, "x_planes", None) or [0.0, 100.0]
        _yp = getattr(features_3d, "y_planes", None) or [0.0, 100.0]
        _zp = getattr(features_3d, "z_planes", None) or [0.0, 100.0]
        _bbox_3d = (min(_xp), min(_yp), min(_zp), max(_xp), max(_yp), max(_zp))
    _bx0, _by0, _bz0, _bx1, _by1, _bz1 = _bbox_3d
    _source_diag = math.hypot(math.hypot(_bx1 - _bx0, _by1 - _by0), _bz1 - _bz0)
    _model_diag = max(10.0, _source_diag)
    geometry_config = _geometry_config_for_extent(config, _source_diag)
    _occ_face_count = 0
    _shared_poly_hlr = None
    _shared_poly_meshed = False

    def _ensure_poly_hlr(high_precision_iso: bool = False) -> Any:
        nonlocal _shared_poly_hlr, _shared_poly_meshed
        if _shared_poly_hlr is not None:
            return _shared_poly_hlr
        if high_precision_iso:
            defl_mesh = max(0.08, min(0.8, _model_diag * 0.0008))
            ang_defl = 0.25
        else:
            defl_mesh = max(0.15, min(1.5, _model_diag * 0.0015))
            ang_defl = 0.35
        # Orthographic Poly fallback serves dimensional drawings in
        # requested EXACT mode; sphere/helix cross-section precision must
        # not be based on the longest model diagonal. Bound tessellation
        # by the shortest nonzero *source* extent for compact components
        # and slender parts. Large assemblies and explicit FAST retain
        # their existing cost/quality contract.
        _positive_spans = [d for d in (_bx1-_bx0, _by1-_by0, _bz1-_bz0) if d > 1e-7]
        if not use_fast_hlr and not high_precision_iso and 0.0 < _source_diag <= 400 and 0 < _occ_face_count <= 200 and _positive_spans:
            shortest = min(_positive_spans)
            defl_mesh = min(defl_mesh, max(1e-7, min(0.02, shortest * 0.00035)))
            ang_defl = min(ang_defl, 0.15)
        # For micro CAD preserve precision even when FAST/ISO is explicitly chosen.
        if 0.0 < _source_diag < 10.0:
            defl_mesh = min(defl_mesh, max(1e-7, _source_diag * 0.0003))
        if not _shared_poly_meshed:
            try:
                BRepMesh_IncrementalMesh(occ, defl_mesh, False, ang_defl, True)
            except TypeError:
                BRepMesh_IncrementalMesh(occ, defl_mesh)
            _shared_poly_meshed = True
        poly_obj = HLRBRep_PolyAlgo()
        poly_obj.Load(occ)
        _shared_poly_hlr = poly_obj
        return _shared_poly_hlr

    _occ_cyl_count = 0
    _occ_bsp_surf_count = 0
    _occ_bsp_edge_count = 0
    if missing_views and occ is not None and not use_fast_hlr:
        with occ_locked():
            try:
                from OCP.TopAbs import TopAbs_FACE, TopAbs_EDGE
                from OCP.TopoDS import TopoDS
                from OCP.BRepAdaptor import BRepAdaptor_Surface, BRepAdaptor_Curve
                from OCP.GeomAbs import (
                    GeomAbs_Cylinder, GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_BSplineCurve,
                )
                _fexp = TopExp_Explorer(occ, TopAbs_FACE)
                while _fexp.More():
                    _occ_face_count += 1
                    try:
                        _st = BRepAdaptor_Surface(TopoDS.Face(_fexp.Current())).GetType()
                        if _st == GeomAbs_Cylinder:
                            _occ_cyl_count += 1
                        elif _st in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface):
                            _occ_bsp_surf_count += 1
                    except Exception:
                        pass
                    if _occ_face_count > 220 and _occ_bsp_surf_count > 0:
                        break
                    _fexp.Next()
                _eexp = TopExp_Explorer(occ, TopAbs_EDGE)
                _e_seen = 0
                while _eexp.More():
                    _e_seen += 1
                    try:
                        if BRepAdaptor_Curve(TopoDS.Edge(_eexp.Current())).GetType() == GeomAbs_BSplineCurve:
                            _occ_bsp_edge_count += 1
                    except Exception:
                        pass
                    if _occ_bsp_edge_count >= 40 or _e_seen > 1200:
                        break
                    _eexp.Next()
            except Exception:
                _occ_face_count = 0

    # Adaptive PolyHLR trigger for degenerate exact-HLR shapes:
    #  - Freeform/helical B-Spline surfaces (e.g. helical spring: 40.7s -> 0.3s)
    #  - Dense intersecting cross-drilled manifolds (bsp_e >= 36 & cyl >= 20, <200 faces: 28-34s -> <1s)
    _heavy_bspline_shape = (_occ_bsp_surf_count >= 1) or (
        _occ_bsp_edge_count >= 36 and _occ_cyl_count >= 20 and _occ_face_count <= 200
    )

    for view_name in missing_views:
        is_iso = (view_name == "ISO")
        normal, vx = _get_iso_axes(config) if is_iso else VIEW_AXES[view_name]
        vis_lines: List[LineString] = []
        raw_circles: List[Circle2D] = []
        raw_arcs: List[Arc2D] = []
        hid_lines: List[LineString] = []
        native_source_anchors = None
        # For complex curved assemblies (>120 faces), ISO is a visual-only 3D reference view
        # (no hidden lines, no dimensions); high-res PolyAlgo is 10-30x faster with virtually identical appearance.
        use_poly_for_this_view = (
            use_fast_hlr
            or (_heavy_bspline_shape and not (not is_iso and _source_diag < 30.0 and _occ_face_count <= 120))
            or (is_iso and (_occ_face_count > 120 or _occ_bsp_edge_count >= 20))
        )
        view_geometry_config = geometry_config
        if use_poly_for_this_view and _heavy_bspline_shape and not use_fast_hlr and not is_iso:
            view_geometry_config = _geometry_config_for_slender_poly_ortho(
                geometry_config, (_bx1-_bx0, _by1-_by0, _bz1-_bz0))
        with occ_locked():
            eff_normal = normal
            eff_vx = vx
            if is_iso:
                # Micro-perturb exact (1,-1,1) isometric camera by ~0.12 deg to prevent OpenCASCADE
                # HLRBRep_Algo coplanar touching-face / 45-deg diagonal degeneracy that drops visible edges.
                nx_p, ny_p, nz_p = normal[0] + 0.0021, normal[1] - 0.0013, normal[2] + 0.0017
                nl_p = math.hypot(nx_p, ny_p, nz_p) or 1.0
                eff_normal = (nx_p / nl_p, ny_p / nl_p, nz_p / nl_p)
                dot_nv = vx[0] * eff_normal[0] + vx[1] * eff_normal[1] + vx[2] * eff_normal[2]
                vx_p = (vx[0] - dot_nv * eff_normal[0], vx[1] - dot_nv * eff_normal[1], vx[2] - dot_nv * eff_normal[2])
                vl_p = math.hypot(*vx_p) or 1.0
                eff_vx = (vx_p[0] / vl_p, vx_p[1] / vl_p, vx_p[2] / vl_p)

            ax2 = gp_Ax2(gp_Pnt(0.0, 0.0, 0.0), gp_Dir(*eff_normal), gp_Dir(*eff_vx))
            hlr_shapes = None
            poly_shapes = None
            if not use_poly_for_this_view:
                try:
                    hlr = HLRBRep_Algo()
                    hlr.Add(occ)
                    hlr.Projector(HLRAlgo_Projector(ax2))
                    hlr.Update()
                    hlr.Hide()
                    hlr_shapes = HLRBRep_HLRToShape(hlr)
                    for comp in (
                        hlr_shapes.VCompound(),
                        hlr_shapes.OutLineVCompound(),
                        hlr_shapes.Rg1LineVCompound(),
                        hlr_shapes.RgNLineVCompound(),
                    ):
                        lns, crs, acs = _extract_compound_edges_pyocc(comp, view_geometry_config, discretize_circles=is_iso)
                        vis_lines.extend(lns)
                        raw_circles.extend(crs)
                        raw_arcs.extend(acs)
                except Exception:
                    vis_lines = []
                    raw_circles = []
                    raw_arcs = []
                    hlr_shapes = None

            failed_exact = not use_poly_for_this_view and not (vis_lines or raw_circles or raw_arcs)
            poly_used = use_poly_for_this_view or failed_exact or (is_iso and len(vis_lines) < 6)
            if poly_used:
                # Reuses single pre-meshed HLRBRep_PolyAlgo across views (FAST mode, complex ISO, or fallback)
                try:
                    poly_hlr = _ensure_poly_hlr(high_precision_iso=(not use_fast_hlr and is_iso))
                    poly_hlr.Projector(HLRAlgo_Projector(ax2))
                    poly_hlr.Update()
                    poly_shapes = HLRBRep_PolyHLRToShape()
                    poly_shapes.Update(poly_hlr)
                    for comp in (poly_shapes.VCompound(), poly_shapes.OutLineVCompound(), poly_shapes.Rg1LineVCompound()):
                        lns, crs, acs = _extract_compound_edges_pyocc(comp, view_geometry_config, discretize_circles=True)
                        vis_lines.extend(lns)
                    if not is_iso and not skip_hidden_lines:
                        for comp in (poly_shapes.HCompound(), poly_shapes.OutLineHCompound()):
                            lns, crs, _acs = _extract_compound_edges_pyocc(comp, view_geometry_config, discretize_circles=True)
                            hid_lines.extend(lns)
                    # Preserve analytical Circle2D features for dimensioning when PolyHLR runs on orthographic views
                    if not is_iso and not raw_circles and features_3d is not None and vis_lines:
                        from shapely.geometry import Point
                        from shapely.strtree import STRtree
                        visible_index = STRtree(vis_lines)
                        _vy = (
                            normal[1] * vx[2] - normal[2] * vx[1],
                            normal[2] * vx[0] - normal[0] * vx[2],
                            normal[0] * vx[1] - normal[1] * vx[0],
                        )
                        for _hf in getattr(features_3d, "holes", []) or []:
                            _ax = _hf.axis
                            if abs(_ax[0] * normal[0] + _ax[1] * normal[1] + _ax[2] * normal[2]) > 0.96:
                                _hc = _hf.center
                                _px = _hc[0] * vx[0] + _hc[1] * vx[1] + _hc[2] * vx[2]
                                _py = _hc[0] * _vy[0] + _hc[1] * _vy[1] + _hc[2] * _vy[2]
                                if _hf.radius >= 1.0:
                                    rr = float(_hf.radius)
                                    # Require a full ring of measured visible edges.  A
                                    # cylindrical feature can be completely hidden in
                                    # a complex assembly, so never insert it from the
                                    # 3D feature list alone. The radius-relative cap
                                    # prevents a neighbouring line from "proving" it.
                                    tol_v = min(rr * 0.025, max(view_geometry_config.chordal_deflection_mm * 2.0, min(0.01, view_geometry_config.min_edge_length_mm)))
                                    sample = [Point(_px + rr * math.cos(i * math.pi / 24.0),
                                                    _py + rr * math.sin(i * math.pi / 24.0)) for i in range(48)]
                                    if all(pt.distance(vis_lines[int(visible_index.nearest(pt))]) <= tol_v for pt in sample):
                                        raw_circles.append(Circle2D(cx=_px, cy=_py, radius=rr, is_hole=True))
                except Exception:
                    pass

            # PolyHLR may lose *all* visible edges on valid or partially
            # invalid assemblies. Retry true analytic HLR rather than the old
            # 100-mm placeholder or rejecting a recoverable projection.
            if poly_used and not (vis_lines or raw_circles or raw_arcs):
                try:
                    hlr = HLRBRep_Algo()
                    hlr.Add(occ)
                    hlr.Projector(HLRAlgo_Projector(ax2))
                    hlr.Update()
                    hlr.Hide()
                    hlr_shapes = HLRBRep_HLRToShape(hlr)
                    recovered_lines, recovered_circles, recovered_arcs = [], [], []
                    for comp in (
                        hlr_shapes.VCompound(), hlr_shapes.OutLineVCompound(),
                        hlr_shapes.Rg1LineVCompound(), hlr_shapes.RgNLineVCompound(),
                    ):
                        lns, crs, acs = _extract_compound_edges_pyocc(
                            comp, view_geometry_config, discretize_circles=is_iso)
                        recovered_lines.extend(lns)
                        recovered_circles.extend(crs)
                        recovered_arcs.extend(acs)
                    if recovered_lines or recovered_circles or recovered_arcs:
                        vis_lines = recovered_lines
                        raw_circles = recovered_circles
                        raw_arcs = recovered_arcs
                        hid_lines = []
                        poly_used = False
                except Exception:
                    pass

            if not poly_used and not is_iso and not skip_hidden_lines and hlr_shapes is not None:
                for comp in (hlr_shapes.HCompound(), hlr_shapes.OutLineHCompound()):
                    lns, crs, _acs = _extract_compound_edges_pyocc(comp, view_geometry_config, discretize_circles=True)
                    hid_lines.extend(lns)
                    for hc in crs:
                        pts = [
                            (hc.cx + hc.radius * math.cos(math.radians(k * 10)), hc.cy + hc.radius * math.sin(math.radians(k * 10)))
                            for k in range(37)
                        ]
                        hid_lines.append(LineString(pts))

            if is_iso and isinstance(shape, dict) and not shape.get("parsed_step") and len(shape.get("solid_bboxes", [])) > 1:
                # Exact-mode recovery may replace the Poly scene; choose the
                # same output actually used for the global drawing.
                evidence_shapes = poly_shapes if poly_used else hlr_shapes
                native_source_anchors = _native_visible_occurrence_anchors(evidence_shapes, occ, view_geometry_config)

        vis_circles, vis_arcs = ([], []) if is_iso else _merge_coaxial_arcs_into_circles(raw_circles, raw_arcs)
        vis_segs, hid_segs = clean_and_overkill_2d_lines(vis_lines, hid_lines, view_geometry_config)

        xs: List[float] = []
        ys: List[float] = []
        for s in vis_segs:
            xs.extend([s.x1, s.x2])
            ys.extend([s.y1, s.y2])
        for c in vis_circles:
            xs.extend([c.cx - c.radius, c.cx + c.radius])
            ys.extend([c.cy - c.radius, c.cy + c.radius])
        for a in vis_arcs:
            arc_x0, arc_y0, arc_x1, arc_y1 = ccw_arc_extrema(
                a.cx, a.cy, a.radius, a.start_angle_deg, a.end_angle_deg
            )
            xs.extend([arc_x0, arc_x1])
            ys.extend([arc_y0, arc_y1])

        # Exact HLR is the requested mode by default. Poly is an
        # optimization for complex curves; when its real silhouette span
        # disagrees with tight main-model BRep extents, bounded complexity
        # makes a second analytic projection worthwhile. Compare geometry
        # actually returned by OCCT, never fabricate a missing bound.
        if (poly_used and not use_fast_hlr and not is_iso and solid_seq == 0
                and _source_diag >= 30.0 and 0 < _occ_face_count <= 80 and xs and ys):
            dx,dy,dz=_bx1-_bx0,_by1-_by0,_bz1-_bz0
            expected = {"FRONT":(dx,dz),"TOP":(dx,dy),"BOTTOM":(dx,dy),
                        "LEFT":(dy,dz),"RIGHT":(dy,dz)}.get(view_name)
            if expected:
                current_delta=max(abs(max(xs)-min(xs)-expected[0]),
                                  abs(max(ys)-min(ys)-expected[1]))
                if current_delta > max(0.01,max(expected)*0.0001):
                    try:
                        with occ_locked():
                            exact=HLRBRep_Algo()
                            exact.Add(occ)
                            exact.Projector(HLRAlgo_Projector(ax2))
                            exact.Update()
                            exact.Hide()
                            exact_shapes=HLRBRep_HLRToShape(exact)
                            exact_v, exact_h, exact_c, exact_a = [],[],[],[]
                            for comp in (exact_shapes.VCompound(),exact_shapes.OutLineVCompound(),
                                         exact_shapes.Rg1LineVCompound(),exact_shapes.RgNLineVCompound()):
                                el,ec,ea=_extract_compound_edges_pyocc(comp,view_geometry_config)
                                exact_v.extend(el);exact_c.extend(ec);exact_a.extend(ea)
                            if not skip_hidden_lines:
                                for comp in (exact_shapes.HCompound(),exact_shapes.OutLineHCompound()):
                                    el,_,_=_extract_compound_edges_pyocc(comp,view_geometry_config,discretize_circles=True)
                                    exact_h.extend(el)
                        ec,ea=_merge_coaxial_arcs_into_circles(exact_c,exact_a)
                        ev,eh=clean_and_overkill_2d_lines(exact_v,exact_h,view_geometry_config)
                        ex=[q for seg in ev for q in (seg.x1,seg.x2)]
                        ey=[q for seg in ev for q in (seg.y1,seg.y2)]
                        for circle in ec:
                            ex.extend((circle.cx-circle.radius,circle.cx+circle.radius))
                            ey.extend((circle.cy-circle.radius,circle.cy+circle.radius))
                        for arc in ea:
                            x0,y0,x1,y1=ccw_arc_extrema(arc.cx,arc.cy,arc.radius,arc.start_angle_deg,arc.end_angle_deg)
                            ex.extend((x0,x1));ey.extend((y0,y1))
                        if ex and ey:
                            exact_delta=max(abs(max(ex)-min(ex)-expected[0]),abs(max(ey)-min(ey)-expected[1]))
                            if exact_delta < 0.8*current_delta:
                                vis_segs,hid_segs,vis_circles,vis_arcs=ev,eh,ec,ea
                                xs,ys=ex,ey
                    except Exception:
                        # Keep measured Poly geometry and expose its extent
                        # discrepancy instead of substituting a rectangle.
                        pass

        if not xs or not ys:
            raise RuntimeError(f"No visible geometry recovered for {view_name} (exact/Poly HLR)")
        min_x, min_y = min(xs), min(ys)
        max_x, max_y = max(xs), max(ys)

        vis_segs = [Segment2D(s.x1 - min_x, s.y1 - min_y, s.x2 - min_x, s.y2 - min_y, s.layer) for s in vis_segs]
        hid_segs = [Segment2D(s.x1 - min_x, s.y1 - min_y, s.x2 - min_x, s.y2 - min_y, s.layer) for s in hid_segs]
        vis_circles = [Circle2D(c.cx - min_x, c.cy - min_y, c.radius, c.layer, c.is_hole) for c in vis_circles]
        vis_arcs = [Arc2D(a.cx - min_x, a.cy - min_y, a.radius, a.start_angle_deg, a.end_angle_deg, a.layer) for a in vis_arcs]

        if native_source_anchors is not None:
            # An individual visible source edge might be removed by the global
            # line-cleaning tolerance. Only retain anchors proved on a visible
            # global drawing edge too; do not snap a hidden object onto it.
            from shapely.geometry import Point
            from shapely.strtree import STRtree
            global_lines = [LineString(((seg.x1, seg.y1), (seg.x2, seg.y2))) for seg in vis_segs]
            index = STRtree(global_lines)
            checked = {}
            tol = max(1e-5, min(0.02, view_geometry_config.min_edge_length_mm))
            for seq, (u, v) in native_source_anchors.items():
                pt = Point(u-min_x, v-min_y)
                idx = index.nearest(pt) if global_lines else None
                if idx is not None and pt.distance(global_lines[int(idx)]) <= tol:
                    checked[seq] = (float(pt.x), float(pt.y))
            native_source_anchors = checked

        center_segs: List[Segment2D] = []
        if not is_iso:
            for c in vis_circles:
                ext = c.radius + min(view_geometry_config.centerline_overshoot_mm, max(c.radius * 0.5, _source_diag * 0.005))
                center_segs.append(Segment2D(c.cx - ext, c.cy, c.cx + ext, c.cy, layer="CENTER"))
                center_segs.append(Segment2D(c.cx, c.cy - ext, c.cx, c.cy + ext, layer="CENTER"))

            # Hidden geometry disabled on dense assembly views: keep the
            # center crosses proved by actual visible circles, not long interior
            # axis lines derived from all solids (including occluded ones).
            suppress_hidden_axes = skip_hidden_lines and isinstance(shape, dict) and len(shape.get("solid_bboxes", [])) >= 10
            for h in (() if suppress_hidden_axes else features_3d.holes):
                dot_n = abs(h.axis[0] * normal[0] + h.axis[1] * normal[1] + h.axis[2] * normal[2])
                if dot_n < 0.15:
                    bx0_h, by0_h, bz0_h, bx1_h, by1_h, bz1_h = h.bbox
                    cx_h, cy_h, cz_h = h.center
                    ax_x, ax_y, ax_z = h.axis
                    half_len = 0.5 * abs((bx1_h - bx0_h) * abs(ax_x) + (by1_h - by0_h) * abs(ax_y) + (bz1_h - bz0_h) * abs(ax_z))
                    if half_len >= 1.0:
                        p_a = (cx_h - ax_x * half_len, cy_h - ax_y * half_len, cz_h - ax_z * half_len)
                        p_b = (cx_h + ax_x * half_len, cy_h + ax_y * half_len, cz_h + ax_z * half_len)
                        ua, va = _project_3d_point_to_view(p_a, view_name)
                        ub, vb = _project_3d_point_to_view(p_b, view_name)
                        ua, va = ua - min_x, va - min_y
                        ub, vb = ub - min_x, vb - min_y
                        ln_2d = math.hypot(ub - ua, vb - va)
                        if ln_2d >= 1.0:
                            ux_2d, uy_2d = (ub - ua) / ln_2d, (vb - va) / ln_2d
                            ov = view_geometry_config.centerline_overshoot_mm
                            vw_box = max_x - min_x
                            vh_box = max_y - min_y
                            cx_mid = 0.5 * (ua + ub)
                            cy_mid = 0.5 * (va + vb)
                            if (-ov - 1.0) <= cx_mid <= (vw_box + ov + 1.0) and (-ov - 1.0) <= cy_mid <= (vh_box + ov + 1.0):
                                center_segs.append(Segment2D(ua - ux_2d * ov, va - uy_2d * ov, ub + ux_2d * ov, vb + uy_2d * ov, layer="CENTER"))

        pv = ProjectedView2D(
            view_name=view_name,  # type: ignore
            visible_segments=vis_segs,
            hidden_segments=hid_segs,
            center_segments=center_segs,
            circles=vis_circles,
            arcs=vis_arcs,
            bbox_2d=(0.0, 0.0, round(max_x - min_x, 3), round(max_y - min_y, 3)),
            source_solid_anchors=native_source_anchors,
        )
        cached_views[view_name] = pv  # type: ignore
        if file_sig:
            save_cached_hlr_view(file_sig, view_name, pv, cache_dir=cache_dir, solid_seq=solid_seq)

    if "SECTION_AA" in active_views:
        from engine.section_slicer import build_section_view_aa
        front_v = cached_views.get("FRONT") or next(iter(cached_views.values()))
        sec_v = build_section_view_aa(shape, front_v, config, raw_views=cached_views)
        cached_views["SECTION_AA"] = sec_v  # type: ignore

    if "DETAIL_B" in active_views:
        from engine.section_slicer import build_detail_view_b
        p_key = str(getattr(config, "detail_b_parent", "TOP") or "TOP").upper()
        parent_v = cached_views.get(p_key) or cached_views.get("TOP") or cached_views.get("FRONT") or next(iter(cached_views.values()))
        det_v = build_detail_view_b(parent_v, scale_factor=getattr(config, "detail_b_scale", 2.0), config=config)
        cached_views["DETAIL_B"] = det_v  # type: ignore

    return {vn: cached_views[vn] for vn in active_views if vn in cached_views}, all_hit  # type: ignore

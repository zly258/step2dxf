"""
Advanced Section Views & GB/T 4458.6 Hatch Rules (`engine/advanced_section.py`).

Implements:
  1. `SteppedSectionPlane` and `compute_stepped_section_geometry` for orthogonal
     stepped section views (阶梯剖视图) with projected cut segments, step-jog
     markers, and per-part hatched regions.
  2. `compute_half_section_view` for symmetric half-section views (半剖视图)
     splitting exterior contour (without redundant hidden lines) from sectioned
     interior along the centerline.
  3. `should_skip_hatch_gbt4458_6` enforcing GB/T 4458.6 non-hatching rules for
     standard fasteners, solid shafts, and longitudinally cut ribs.
  4. `assign_assembly_hatch_patterns` assigning alternating angles (45°/135°)
     and staggered spacings (2.5/3.5/4.5 mm) across adjacent assembly parts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, Union

from shapely.geometry import Polygon, Point, box as shapely_box
from shapely.ops import unary_union

from core.models import Segment2D
from engine.section_slicer import generate_polygon_hatch_segments


FASTENER_KEYWORDS: Tuple[str, ...] = (
    "bolt",
    "nut",
    "screw",
    "pin",
    "washer",
    "key",
    "stud",
    "rivet",
    "fastener",
    "circlip",
    "retaining_ring",
    "螺栓",
    "螺母",
    "螺钉",
    "销",
    "垫圈",
    "键",
    "紧固件",
    "标准件",
    "铆钉",
    "挡圈",
)

ASSEMBLY_HATCH_ANGLES: Tuple[float, ...] = (45.0, 135.0)
ASSEMBLY_HATCH_SPACINGS_MM: Tuple[float, ...] = (2.5, 3.5, 4.5)


@dataclass(frozen=True)
class HatchPatternSpec:
    """Hatch angle and spacing assignment for a single assembly component."""

    part_id: Any
    angle_deg: float
    spacing_mm: float
    pattern: str = "ANSI31"

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)


@dataclass
class SteppedSectionPlane:
    """
    Orthogonal multi-segment cutting plane path for GB/T 4458.6 stepped sections (阶梯剖).

    `cut_path` is an ordered list of 2D points `[(x0, y0), (x1, y1), ...]` lying in
    the plane perpendicular to the projection/extrusion axis. Adjacent segments must
    be orthogonal (horizontal / vertical).
    """

    cut_path: List[Tuple[float, float]]
    cut_label: str = "A-A"
    view_direction: Tuple[float, float] = (0.0, 1.0)

    def __post_init__(self) -> None:
        if len(self.cut_path) < 2:
            raise ValueError("SteppedSectionPlane requires at least 2 points in cut_path.")
        self.cut_path = [(float(p[0]), float(p[1])) for p in self.cut_path]

    @property
    def segments(self) -> List[Tuple[Tuple[float, float], Tuple[float, float]]]:
        return [
            (self.cut_path[i], self.cut_path[i + 1])
            for i in range(len(self.cut_path) - 1)
        ]

    @property
    def jog_points(self) -> List[Tuple[float, float]]:
        """Interior bend vertices where the cutting plane makes a 90° step."""
        pts: List[Tuple[float, float]] = []
        for i in range(1, len(self.cut_path) - 1):
            p_prev = self.cut_path[i - 1]
            p_curr = self.cut_path[i]
            p_next = self.cut_path[i + 1]
            v1 = (p_curr[0] - p_prev[0], p_curr[1] - p_prev[1])
            v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
            l1 = math.hypot(*v1)
            l2 = math.hypot(*v2)
            if l1 < 1e-6 or l2 < 1e-6:
                continue
            cross = abs(v1[0] * v2[1] - v1[1] * v2[0]) / (l1 * l2)
            if cross > 0.5:
                pts.append(p_curr)
        return pts

    def is_orthogonal(self, tol: float = 1e-3) -> bool:
        """Return True if every segment in `cut_path` is strictly horizontal or vertical."""
        for (x0, y0), (x1, y1) in self.segments:
            dx = abs(x1 - x0)
            dy = abs(y1 - y0)
            if dx > tol and dy > tol:
                return False
        return True

    def primary_cut_orientation(self) -> str:
        """
        Determine whether the primary cutting planes are horizontal (`"H"`, spanning X)
        or vertical (`"V"`, spanning Y), based on net span of the cutting path.
        """
        xs = [p[0] for p in self.cut_path]
        ys = [p[1] for p in self.cut_path]
        span_x = max(xs) - min(xs)
        span_y = max(ys) - min(ys)
        return "H" if span_x >= span_y else "V"

    def build_step_jog_markers(self, marker_len: float = 6.0, layer: str = "LEADER_GDT") -> List[Segment2D]:
        """
        Generate GB/T 4458.6 thickened cutting-plane end dashes and 90° bend corner
        markers along `cut_path`.
        """
        markers: List[Segment2D] = []
        segs = self.segments
        if not segs:
            return markers

        def _unit(p0: Tuple[float, float], p1: Tuple[float, float]) -> Tuple[float, float, float]:
            dx, dy = p1[0] - p0[0], p1[1] - p0[1]
            d = math.hypot(dx, dy)
            if d < 1e-9:
                return 0.0, 0.0, 0.0
            return dx / d, dy / d, d

        # Start and end thick dashes
        ux0, uy0, d0 = _unit(segs[0][0], segs[0][1])
        if d0 > 1e-6:
            ml = min(marker_len, 0.45 * d0)
            p = segs[0][0]
            markers.append(Segment2D(p[0], p[1], p[0] + ux0 * ml, p[1] + uy0 * ml, layer=layer))

        uxn, uyn, dn = _unit(segs[-1][1], segs[-1][0])
        if dn > 1e-6:
            ml = min(marker_len, 0.45 * dn)
            p = segs[-1][1]
            markers.append(Segment2D(p[0], p[1], p[0] + uxn * ml, p[1] + uyn * ml, layer=layer))

        # 90° bend corner L-markers at each step jog
        for i in range(1, len(self.cut_path) - 1):
            p_prev = self.cut_path[i - 1]
            p_curr = self.cut_path[i]
            p_next = self.cut_path[i + 1]
            u1x, u1y, d1 = _unit(p_curr, p_prev)
            u2x, u2y, d2 = _unit(p_curr, p_next)
            if d1 < 1e-6 or d2 < 1e-6:
                continue
            cross = abs(u1x * u2y - u1y * u2x)
            if cross > 0.5:
                ml1 = min(marker_len * 0.8, 0.45 * d1)
                ml2 = min(marker_len * 0.8, 0.45 * d2)
                markers.append(Segment2D(p_curr[0], p_curr[1], p_curr[0] + u1x * ml1, p_curr[1] + u1y * ml1, layer=layer))
                markers.append(Segment2D(p_curr[0], p_curr[1], p_curr[0] + u2x * ml2, p_curr[1] + u2y * ml2, layer=layer))

        return markers


@dataclass
class HatchRegion:
    """Single hatched (or hatch-skipped) cut region in a stepped section view."""

    part_id: Any
    bbox: Tuple[float, float, float, float]
    polygon_coords: List[Tuple[float, float]]
    hatch_segments: List[Segment2D] = field(default_factory=list)
    angle_deg: float = 45.0
    spacing_mm: float = 3.5
    skipped: bool = False
    skip_reason: str = ""


@dataclass
class SteppedSectionResult:
    """Output of `compute_stepped_section_geometry`."""

    cut_label: str
    axis: str
    projected_segments: List[Segment2D]
    step_jog_markers: List[Segment2D]
    jog_points: List[Tuple[float, float]]
    hatch_regions: List[HatchRegion]
    hatch_segments: List[Segment2D]


@dataclass
class HalfSectionResult:
    """Output of `compute_half_section_view`."""

    visible_lines: List[Segment2D]
    hidden_lines: List[Segment2D]
    hatch_lines: List[Segment2D]
    exterior_visible_lines: List[Segment2D]
    section_visible_lines: List[Segment2D]
    centerline: Segment2D
    symmetry_axis_x: float
    keep_section_side: str


def should_skip_hatch_gbt4458_6(part_meta: Any) -> bool:
    """
    Determine whether hatching MUST be skipped per GB/T 4458.6-2008:
      1. Standard fasteners (bolt, nut, screw, pin, washer, key, rivet, stud)
         cut longitudinally.
      2. Solid shafts (`is_solid_shaft=True`) cut longitudinally.
      3. Ribs / webs / spokes (`is_rib=True`) when cut parallel to the rib
         plane (`cut_parallel_to_rib=True`).

    Returns `True` if hatching must be omitted, `False` if the part should be hatched.
    """
    if part_meta is None:
        return False

    def _get(key: str, default: Any = None) -> Any:
        if isinstance(part_meta, dict):
            return part_meta.get(key, default)
        return getattr(part_meta, key, default)

    # Transverse cut overrides longitudinal non-hatching rule for shafts/fasteners
    cut_orientation = str(_get("cut_orientation", "") or "").lower()
    is_transverse = bool(_get("cut_transverse", False)) or cut_orientation == "transverse"

    # Rule 1: Standard fasteners (bolt/nut/screw/pin/washer/key)
    if bool(_get("is_fastener", False)) or bool(_get("is_standard_fastener", False)):
        return not is_transverse

    text_fields = " ".join(
        str(_get(k, "") or "")
        for k in ("part_type", "category", "kind", "name", "standard_part", "role")
    ).lower()
    if text_fields.strip():
        tokens = set(
            text_fields.replace("-", " ").replace("_", " ").replace("/", " ").split()
        )
        for kw in FASTENER_KEYWORDS:
            if kw in tokens or (not kw.isascii() and kw in text_fields):
                return not is_transverse

    # Rule 2: Solid shafts cut longitudinally
    if bool(_get("is_solid_shaft", False)):
        return not is_transverse

    # Rule 3: Longitudinally cut ribs / webs
    if bool(_get("is_rib", False)) and bool(_get("cut_parallel_to_rib", False)):
        return True

    return False


def assign_assembly_hatch_patterns(part_ids: Sequence[Any]) -> Dict[Any, HatchPatternSpec]:
    """
    Assign GB/T 4458.6 assembly hatch patterns to an ordered sequence of `part_ids`.

    Adjacent parts receive alternating angles (`45°`, `135°`) and staggered spacings
    (`2.5 mm`, `3.5 mm`, `4.5 mm`) so contacting components remain visually distinct.
    Duplicate `part_ids` preserve their first assigned pattern.
    """
    result: Dict[Any, HatchPatternSpec] = {}
    unique_idx = 0
    for pid in part_ids:
        if pid in result:
            continue
        angle = ASSEMBLY_HATCH_ANGLES[unique_idx % len(ASSEMBLY_HATCH_ANGLES)]
        spacing = ASSEMBLY_HATCH_SPACINGS_MM[unique_idx % len(ASSEMBLY_HATCH_SPACINGS_MM)]
        result[pid] = HatchPatternSpec(
            part_id=pid,
            angle_deg=angle,
            spacing_mm=spacing,
            pattern="ANSI31",
        )
        unique_idx += 1
    return result


def _normalize_solid_item(
    item: Any, idx: int
) -> Tuple[Any, Tuple[float, float, float, float, float, float], Dict[str, Any], List[Dict[str, Any]]]:
    """Normalize a 6-tuple box, dict, or object-with-bbox into `(part_id, bbox, part_meta, holes)`."""
    if isinstance(item, (tuple, list)) and len(item) >= 6:
        b = tuple(float(v) for v in item[:6])
        return (
            f"part_{idx}",
            (min(b[0], b[3]), min(b[1], b[4]), min(b[2], b[5]), max(b[0], b[3]), max(b[1], b[4]), max(b[2], b[5])),
            {},
            [],
        )
    if isinstance(item, dict):
        part_id = item.get("part_id", item.get("id", item.get("name", f"part_{idx}")))
        if "bbox" in item and len(item["bbox"]) >= 6:
            b = tuple(float(v) for v in item["bbox"][:6])
        else:
            b = (
                float(item.get("x0", 0.0)),
                float(item.get("y0", 0.0)),
                float(item.get("z0", 0.0)),
                float(item.get("x1", 0.0)),
                float(item.get("y1", 0.0)),
                float(item.get("z1", 0.0)),
            )
        bbox = (min(b[0], b[3]), min(b[1], b[4]), min(b[2], b[5]), max(b[0], b[3]), max(b[1], b[4]), max(b[2], b[5]))
        meta = item.get("part_meta", item)
        holes = list(item.get("holes", []) or [])
        return part_id, bbox, meta, holes

    if hasattr(item, "bbox") and len(item.bbox) >= 6:
        b = tuple(float(v) for v in item.bbox[:6])
        bbox = (min(b[0], b[3]), min(b[1], b[4]), min(b[2], b[5]), max(b[0], b[3]), max(b[1], b[4]), max(b[2], b[5]))
        part_id = getattr(item, "part_id", getattr(item, "code", getattr(item, "name", f"part_{idx}")))
        meta = getattr(item, "part_meta", item)
        return part_id, bbox, meta, []

    raise TypeError(f"Unsupported solid/box specification at index {idx}: {type(item)!r}")


def _extract_polygon_outline_segments(poly: Any, layer: str = "VISIBLE") -> List[Segment2D]:
    """Convert exterior and interior hole rings of a Shapely Polygon/MultiPolygon to `Segment2D`."""
    if poly is None or poly.is_empty:
        return []
    polys: List[Polygon] = []
    if isinstance(poly, Polygon):
        polys = [poly]
    elif hasattr(poly, "geoms"):
        polys = [g for g in poly.geoms if isinstance(g, Polygon)]

    segs: List[Segment2D] = []
    for pl in polys:
        if pl.area < 1e-4:
            continue
        rings = [pl.exterior] + list(pl.interiors)
        for ring in rings:
            coords = list(ring.coords)
            for i in range(len(coords) - 1):
                x1, y1 = float(coords[i][0]), float(coords[i][1])
                x2, y2 = float(coords[i + 1][0]), float(coords[i + 1][1])
                if math.hypot(x2 - x1, y2 - y1) >= 1e-4:
                    segs.append(Segment2D(x1, y1, x2, y2, layer=layer))
    return segs


def compute_stepped_section_geometry(
    solids_or_boxes: Sequence[Any],
    cut_path: Union[SteppedSectionPlane, Sequence[Tuple[float, float]]],
    axis: str = "Z",
    cut_label: Optional[str] = None,
    pattern: str = "ANSI31",
) -> SteppedSectionResult:
    """
    Compute a GB/T 4458.6 orthogonal stepped section view (阶梯剖视图) from 3D
    solids/bounding boxes and a multi-segment cutting path.

    Coordinate convention:
      - `axis="Z"`: `cut_path` lies in `(X, Y)` and section height is along `Z`.
      - `axis="Y"`: `cut_path` lies in `(X, Z)` and section height is along `Y`.
      - `axis="X"`: `cut_path` lies in `(Y, Z)` and section height is along `X`.

    Only primary cutting segments (parallel to the dominant span of `cut_path`)
    slice the 3D solids; orthogonal step-jog segments do not create false solid
    edges in the projected section view, while their 90° corners are emitted as
    `step_jog_markers`.
    """
    plane = (
        cut_path
        if isinstance(cut_path, SteppedSectionPlane)
        else SteppedSectionPlane(list(cut_path), cut_label=cut_label or "A-A")
    )
    eff_label = cut_label or plane.cut_label
    ax = str(axis or "Z").upper()
    if ax not in ("X", "Y", "Z"):
        raise ValueError(f"axis must be 'X', 'Y', or 'Z', got {axis!r}")

    normalized = [_normalize_solid_item(item, i) for i, item in enumerate(solids_or_boxes)]
    part_ids = [item[0] for item in normalized]
    hatch_map = assign_assembly_hatch_patterns(part_ids)

    primary_orient = plane.primary_cut_orientation()  # "H" (along 1st plane coord) or "V" (along 2nd)
    step_jog_markers = plane.build_step_jog_markers()
    jog_points = plane.jog_points

    # Filter to primary cutting segments (skip perpendicular step-jog connectors)
    primary_segments: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
    for p0, p1 in plane.segments:
        dx = abs(p1[0] - p0[0])
        dy = abs(p1[1] - p0[1])
        if math.hypot(dx, dy) < 1e-6:
            continue
        if primary_orient == "H" and dx >= dy:
            primary_segments.append((p0, p1))
        elif primary_orient == "V" and dy > dx:
            primary_segments.append((p0, p1))
    if not primary_segments:
        primary_segments = plane.segments

    projected_segments: List[Segment2D] = []
    hatch_regions: List[HatchRegion] = []
    all_hatch_segments: List[Segment2D] = []

    for part_id, bbox, part_meta, holes in normalized:
        x0, y0, z0, x1, y1, z1 = bbox
        # Map 3D bbox onto cut-plane coordinates (c0_min..c0_max, c1_min..c1_max) and extrusion height (h0..h1)
        if ax == "Z":
            c0_min, c0_max = x0, x1
            c1_min, c1_max = y0, y1
            h0, h1 = z0, z1
        elif ax == "Y":
            c0_min, c0_max = x0, x1
            c1_min, c1_max = z0, z1
            h0, h1 = y0, y1
        else:  # "X"
            c0_min, c0_max = y0, y1
            c1_min, c1_max = z0, z1
            h0, h1 = x0, x1

        if h1 - h0 < 1e-6:
            continue

        part_polys: List[Polygon] = []
        for p0, p1 in primary_segments:
            if primary_orient == "H":
                # Segment runs horizontally at v_cut = 0.5*(p0[1] + p1[1]) from u_min to u_max
                v_cut = 0.5 * (p0[1] + p1[1])
                if not (c1_min - 1e-6 <= v_cut <= c1_max + 1e-6):
                    continue
                seg_u0, seg_u1 = min(p0[0], p1[0]), max(p0[0], p1[0])
                ov_u0 = max(seg_u0, c0_min)
                ov_u1 = min(seg_u1, c0_max)
            else:
                # Segment runs vertically at v_cut = 0.5*(p0[0] + p1[0]) from u_min to u_max
                v_cut = 0.5 * (p0[0] + p1[0])
                if not (c0_min - 1e-6 <= v_cut <= c0_max + 1e-6):
                    continue
                seg_u0, seg_u1 = min(p0[1], p1[1]), max(p0[1], p1[1])
                ov_u0 = max(seg_u0, c1_min)
                ov_u1 = min(seg_u1, c1_max)

            if ov_u1 - ov_u0 < 1e-4:
                continue

            slice_poly = shapely_box(ov_u0, h0, ov_u1, h1)

            # Subtract any holes parallel to `axis` intersected by this cutting plane
            for hole in holes:
                hc = hole.get("center", (0.0, 0.0))
                hr = float(hole.get("radius", float(hole.get("diameter", 0.0)) * 0.5))
                if hr <= 0.0:
                    continue
                hu = float(hc[0]) if primary_orient == "H" else float(hc[1])
                hv = float(hc[1]) if primary_orient == "H" else float(hc[0])
                dv = abs(hv - v_cut)
                if dv < hr:
                    half_chord = math.sqrt(max(0.0, hr * hr - dv * dv))
                    hz0 = float(hole.get("z0", h0))
                    hz1 = float(hole.get("z1", h1))
                    hole_rect = shapely_box(hu - half_chord, hz0, hu + half_chord, hz1)
                    slice_poly = slice_poly.difference(hole_rect)

            if not slice_poly.is_empty:
                if isinstance(slice_poly, Polygon):
                    part_polys.append(slice_poly)
                elif hasattr(slice_poly, "geoms"):
                    part_polys.extend(g for g in slice_poly.geoms if isinstance(g, Polygon))

        if not part_polys:
            continue

        merged_poly = unary_union(part_polys)
        projected_segments.extend(_extract_polygon_outline_segments(merged_poly, layer="VISIBLE"))

        skip_hatch = should_skip_hatch_gbt4458_6(part_meta)
        spec = hatch_map[part_id]
        part_hatch_segs: List[Segment2D] = []
        if not skip_hatch:
            part_hatch_segs = generate_polygon_hatch_segments(
                merged_poly,
                pattern=pattern,
                angle_deg=spec.angle_deg,
                pitch_mm=spec.spacing_mm,
                layer="SECTION_HATCH",
            )
            all_hatch_segments.extend(part_hatch_segs)

        polys_to_record = (
            [merged_poly]
            if isinstance(merged_poly, Polygon)
            else [g for g in getattr(merged_poly, "geoms", []) if isinstance(g, Polygon)]
        )
        for pl in polys_to_record:
            if pl.area < 1e-4:
                continue
            b = pl.bounds
            hatch_regions.append(
                HatchRegion(
                    part_id=part_id,
                    bbox=(float(b[0]), float(b[1]), float(b[2]), float(b[3])),
                    polygon_coords=[(float(x), float(y)) for x, y in pl.exterior.coords],
                    hatch_segments=part_hatch_segs if len(polys_to_record) == 1 else generate_polygon_hatch_segments(
                        pl,
                        pattern=pattern,
                        angle_deg=spec.angle_deg,
                        pitch_mm=spec.spacing_mm,
                        layer="SECTION_HATCH",
                    ) if not skip_hatch else [],
                    angle_deg=spec.angle_deg,
                    spacing_mm=spec.spacing_mm,
                    skipped=skip_hatch,
                    skip_reason="GB/T 4458.6 non-hatched element" if skip_hatch else "",
                )
            )

    return SteppedSectionResult(
        cut_label=eff_label,
        axis=ax,
        projected_segments=projected_segments,
        step_jog_markers=step_jog_markers,
        jog_points=jog_points,
        hatch_regions=hatch_regions,
        hatch_segments=all_hatch_segments,
    )


def _to_segment2d(seg: Union[Segment2D, Tuple[float, float, float, float]], default_layer: str) -> Segment2D:
    if isinstance(seg, Segment2D):
        return seg
    return Segment2D(float(seg[0]), float(seg[1]), float(seg[2]), float(seg[3]), layer=default_layer)


def _clip_segment_to_half_plane_x(
    seg: Segment2D,
    axis_x: float,
    keep_side: str,
    tol: float = 1e-6,
    override_layer: Optional[str] = None,
) -> Optional[Segment2D]:
    """
    Analytically clip `seg` to the half-plane `x >= axis_x` (`keep_side="right"`)
    or `x <= axis_x` (`keep_side="left"`). Returns `None` if completely outside or
    degenerate after clipping.
    """
    x1, y1, x2, y2 = seg.x1, seg.y1, seg.x2, seg.y2
    layer = override_layer if override_layer is not None else seg.layer

    if keep_side == "right":
        in1 = x1 >= axis_x - tol
        in2 = x2 >= axis_x - tol
    else:
        in1 = x1 <= axis_x + tol
        in2 = x2 <= axis_x + tol

    if not in1 and not in2:
        return None

    if in1 and in2:
        if math.hypot(x2 - x1, y2 - y1) < tol:
            return None
        return Segment2D(x1, y1, x2, y2, layer=layer)

    dx = x2 - x1
    if abs(dx) < 1e-12:
        return None
    t = (axis_x - x1) / dx
    t = max(0.0, min(1.0, t))
    ix = axis_x
    iy = y1 + t * (y2 - y1)

    if in1:
        nx1, ny1, nx2, ny2 = x1, y1, ix, iy
    else:
        nx1, ny1, nx2, ny2 = ix, iy, x2, y2

    if math.hypot(nx2 - nx1, ny2 - ny1) < 1e-4:
        return None
    return Segment2D(nx1, ny1, nx2, ny2, layer=layer)


def compute_half_section_view(
    visible_lines: Sequence[Union[Segment2D, Tuple[float, float, float, float]]],
    hidden_lines: Sequence[Union[Segment2D, Tuple[float, float, float, float]]],
    hatch_lines: Sequence[Union[Segment2D, Tuple[float, float, float, float]]],
    symmetry_axis_x: float,
    keep_section_side: str = "right",
    promote_section_hidden: bool = True,
    centerline_overhang_mm: float = 4.0,
) -> HalfSectionResult:
    """
    Split a symmetric 2D view cleanly along the vertical symmetry axis `x = symmetry_axis_x`
    into a GB/T 4458.6 half-section view (半剖视图):
      - Exterior half (`opposite` of `keep_section_side`): keeps visible contour lines,
        omits all redundant hidden lines and hatch lines.
      - Sectioned half (`keep_section_side`, `"right"` or `"left"`): keeps visible lines
        clipped to the sectioned half, promotes interior hidden features on the sectioned
        half to visible cut edges (when `promote_section_hidden=True`), and keeps hatch
        lines clipped strictly to the sectioned half.
      - Emits a thin chain centerline `Segment2D` along `x = symmetry_axis_x`.
    """
    side = str(keep_section_side or "right").lower()
    if side not in ("right", "left"):
        raise ValueError(f"keep_section_side must be 'right' or 'left', got {keep_section_side!r}")
    exterior_side = "left" if side == "right" else "right"
    axis_x = float(symmetry_axis_x)

    vis_norm = [_to_segment2d(s, "VISIBLE") for s in visible_lines]
    hid_norm = [_to_segment2d(s, "HIDDEN") for s in hidden_lines]
    hat_norm = [_to_segment2d(s, "SECTION_HATCH") for s in hatch_lines]

    exterior_visible: List[Segment2D] = []
    section_visible: List[Segment2D] = []
    section_hatch: List[Segment2D] = []

    for seg in vis_norm:
        ext_seg = _clip_segment_to_half_plane_x(seg, axis_x, exterior_side)
        if ext_seg is not None:
            exterior_visible.append(ext_seg)
        sec_seg = _clip_segment_to_half_plane_x(seg, axis_x, side)
        if sec_seg is not None:
            section_visible.append(sec_seg)

    if promote_section_hidden:
        for seg in hid_norm:
            sec_hid = _clip_segment_to_half_plane_x(seg, axis_x, side, override_layer="VISIBLE")
            if sec_hid is not None:
                section_visible.append(sec_hid)

    for seg in hat_norm:
        sec_hat = _clip_segment_to_half_plane_x(seg, axis_x, side, override_layer="SECTION_HATCH")
        if sec_hat is not None:
            section_hatch.append(sec_hat)

    all_y: List[float] = []
    for seg in exterior_visible + section_visible + section_hatch:
        all_y.extend([seg.y1, seg.y2])
    min_y = min(all_y) if all_y else 0.0
    max_y = max(all_y) if all_y else 10.0

    centerline = Segment2D(
        axis_x,
        min_y - centerline_overhang_mm,
        axis_x,
        max_y + centerline_overhang_mm,
        layer="CENTER",
    )

    return HalfSectionResult(
        visible_lines=exterior_visible + section_visible,
        hidden_lines=[],
        hatch_lines=section_hatch,
        exterior_visible_lines=exterior_visible,
        section_visible_lines=section_visible,
        centerline=centerline,
        symmetry_axis_x=axis_x,
        keep_section_side=side,
    )

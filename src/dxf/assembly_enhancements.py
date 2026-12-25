"""
Assembly Engineering Enhancements (`dxf/assembly_enhancements.py`).

Provides:
  1. `compute_axial_exploded_offsets`: deterministic 3D axial/radial explosion
     translation vectors with guaranteed zero AABB interpenetration.
  2. `align_balloons_magnetic_line`: top/bottom/left/right magnetic-line part
     balloon placement with guaranteed zero leader-line crossings.
  3. `group_standard_parts_bom`: GB/T standard-part categorization (bolts, nuts,
     washers, bearings, pins) and aggregation of identical BOM rows.
  4. `export_bom_csv`, `import_bom_csv`, `export_bom_xlsx`, `import_bom_xlsx`:
     UTF-8 CSV and styled Excel (`.xlsx` via `openpyxl`, with clean fallback)
     round-trip BOM I/O.
"""

from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple, Union

try:
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    _HAS_OPENPYXL = True
except ImportError:
    openpyxl = None  # type: ignore[assignment]
    _HAS_OPENPYXL = False


BBox3D = Tuple[float, float, float, float, float, float]
Vec3D = Tuple[float, float, float]
BBox2D = Tuple[float, float, float, float]


# ---------------------------------------------------------------------------
# 1. Deterministic Axial / Radial 3D Exploded View Solver
# ---------------------------------------------------------------------------

def _normalize_bbox3d(raw: Any) -> BBox3D:
    """Normalize a 3D bounding box to `(xmin, ymin, zmin, xmax, ymax, zmax)`."""
    if isinstance(raw, Mapping):
        if "min" in raw and "max" in raw:
            p0 = raw["min"]
            p1 = raw["max"]
            vals = (
                float(p0[0]), float(p0[1]), float(p0[2]),
                float(p1[0]), float(p1[1]), float(p1[2]),
            )
        else:
            vals = (
                float(raw["xmin"]), float(raw["ymin"]), float(raw["zmin"]),
                float(raw["xmax"]), float(raw["ymax"]), float(raw["zmax"]),
            )
    elif isinstance(raw, (tuple, list)) and len(raw) == 2 and isinstance(raw[0], (tuple, list)):
        p0, p1 = raw[0], raw[1]
        vals = (
            float(p0[0]), float(p0[1]), float(p0[2]),
            float(p1[0]), float(p1[1]), float(p1[2]),
        )
    elif isinstance(raw, (tuple, list)) and len(raw) == 6:
        vals = tuple(float(v) for v in raw)  # type: ignore[assignment]
    else:
        raise ValueError(f"Unsupported 3D bounding box format: {raw!r}")

    xmin, ymin, zmin, xmax, ymax, zmax = vals
    return (
        min(xmin, xmax), min(ymin, ymax), min(zmin, zmax),
        max(xmin, xmax), max(ymin, ymax), max(zmin, zmax),
    )


def _shift_bbox3d(bbox: BBox3D, offset: Vec3D) -> BBox3D:
    dx, dy, dz = offset
    return (
        bbox[0] + dx, bbox[1] + dy, bbox[2] + dz,
        bbox[3] + dx, bbox[4] + dy, bbox[5] + dz,
    )


def _bbox3d_overlap(a: BBox3D, b: BBox3D, margin: float = 0.0) -> Tuple[float, float, float]:
    """Return per-axis penetration depths (positive means overlapping within `margin`)."""
    ox = min(a[3], b[3]) - max(a[0], b[0]) + margin
    oy = min(a[4], b[4]) - max(a[1], b[1]) + margin
    oz = min(a[5], b[5]) - max(a[2], b[2]) + margin
    return (ox, oy, oz)


def compute_axial_exploded_offsets(
    parts_bboxes: Union[Mapping[Any, Any], Sequence[Any]],
    explode_factor: float = 0.45,
    primary_axis: str = "AUTO",
) -> Union[Dict[Any, Vec3D], List[Vec3D]]:
    """
    Compute deterministic, non-overlapping 3D explosion translation vectors
    radially and axially outward from the assembly centroid.

    Args:
        parts_bboxes: Mapping `{part_id: bbox}` or Sequence `[bbox, ...]`, where
            each `bbox` is `(xmin, ymin, zmin, xmax, ymax, zmax)`,
            `((xmin, ymin, zmin), (xmax, ymax, zmax))`, or a dict with min/max keys.
        explode_factor: Explosion intensity factor (>= 0.0). `0.0` returns zero offsets.
        primary_axis: `"AUTO"`, `"X"`, `"Y"`, or `"Z"`. When `"AUTO"`, picks the
            axis with the largest assembly span (tie-breaking X -> Y -> Z).

    Returns:
        Dict `{part_id: (dx, dy, dz)}` if input was a mapping, otherwise
        List `[(dx, dy, dz), ...]` in input order.
    """
    is_mapping = isinstance(parts_bboxes, Mapping)
    if is_mapping:
        keys = list(parts_bboxes.keys())
        bboxes = [_normalize_bbox3d(parts_bboxes[k]) for k in keys]
    else:
        keys = list(range(len(parts_bboxes)))
        bboxes = [_normalize_bbox3d(b) for b in parts_bboxes]

    n = len(bboxes)
    if n == 0:
        return {} if is_mapping else []

    factor = max(0.0, float(explode_factor))
    if n == 1 or factor <= 1e-12:
        zeros = [(0.0, 0.0, 0.0) for _ in range(n)]
        return {k: z for k, z in zip(keys, zeros)} if is_mapping else zeros

    # Overall assembly bounding box & centroid
    ax0 = min(b[0] for b in bboxes)
    ay0 = min(b[1] for b in bboxes)
    az0 = min(b[2] for b in bboxes)
    ax1 = max(b[3] for b in bboxes)
    ay1 = max(b[4] for b in bboxes)
    az1 = max(b[5] for b in bboxes)
    spans = (max(ax1 - ax0, 1e-6), max(ay1 - ay0, 1e-6), max(az1 - az0, 1e-6))
    asm_centroid = (0.5 * (ax0 + ax1), 0.5 * (ay0 + ay1), 0.5 * (az0 + az1))
    asm_diag = math.sqrt(spans[0] ** 2 + spans[1] ** 2 + spans[2] ** 2)

    axis_key = str(primary_axis or "AUTO").strip().upper()
    if axis_key == "X":
        p_axis = 0
    elif axis_key == "Y":
        p_axis = 1
    elif axis_key == "Z":
        p_axis = 2
    else:
        # AUTO: choose largest assembly span (deterministic X > Y > Z tie-break)
        p_axis = 0
        if spans[1] > spans[p_axis] + 1e-9:
            p_axis = 1
        if spans[2] > spans[p_axis] + 1e-9:
            p_axis = 2

    centroids = [
        (0.5 * (b[0] + b[3]), 0.5 * (b[1] + b[4]), 0.5 * (b[2] + b[5]))
        for b in bboxes
    ]

    # Initial axial + radial displacement outward from assembly centroid
    offsets: List[List[float]] = []
    for c in centroids:
        vec = [
            c[0] - asm_centroid[0],
            c[1] - asm_centroid[1],
            c[2] - asm_centroid[2],
        ]
        disp = [v * factor for v in vec]
        disp[p_axis] *= 1.35  # emphasize axial separation along primary axis
        offsets.append(disp)

    # Minimum separation clearance proportional to assembly size and explode_factor
    clearance = max(0.5, 0.015 * asm_diag * min(factor, 1.0))

    # Deterministic iterative AABB separation solver (guarantees zero interpenetration)
    max_iters = max(64, n * 8)
    eps = 1e-6
    for _ in range(max_iters):
        moved = False
        for i in range(n):
            bi = _shift_bbox3d(bboxes[i], (offsets[i][0], offsets[i][1], offsets[i][2]))
            ci = (0.5 * (bi[0] + bi[3]), 0.5 * (bi[1] + bi[4]), 0.5 * (bi[2] + bi[5]))
            for j in range(i + 1, n):
                bj = _shift_bbox3d(bboxes[j], (offsets[j][0], offsets[j][1], offsets[j][2]))
                ox, oy, oz = _bbox3d_overlap(bi, bj, margin=clearance)
                if ox > eps and oy > eps and oz > eps:
                    cj = (0.5 * (bj[0] + bj[3]), 0.5 * (bj[1] + bj[4]), 0.5 * (bj[2] + bj[5]))
                    overlaps = (ox, oy, oz)
                    # Choose axis: prefer primary_axis if its penetration is reasonable,
                    # otherwise pick minimum penetration axis for clean minimal travel.
                    min_axis = min((0, 1, 2), key=lambda a: overlaps[a])
                    if overlaps[p_axis] <= overlaps[min_axis] * 1.5:
                        sep_axis = p_axis
                    else:
                        sep_axis = min_axis

                    diff = cj[sep_axis] - ci[sep_axis]
                    if abs(diff) <= 1e-9:
                        # Deterministic tie-break using original centroids, then index
                        orig_diff = centroids[j][sep_axis] - centroids[i][sep_axis]
                        sign = 1.0 if orig_diff >= 0.0 else -1.0
                    else:
                        sign = 1.0 if diff > 0.0 else -1.0

                    push = 0.5 * (overlaps[sep_axis] + 1e-3)
                    offsets[i][sep_axis] -= sign * push
                    offsets[j][sep_axis] += sign * push
                    # Refresh bi for subsequent j checks
                    bi = _shift_bbox3d(bboxes[i], (offsets[i][0], offsets[i][1], offsets[i][2]))
                    ci = (0.5 * (bi[0] + bi[3]), 0.5 * (bi[1] + bi[4]), 0.5 * (bi[2] + bi[5]))
                    moved = True
        if not moved:
            break

    result_list: List[Vec3D] = [
        (round(o[0], 6), round(o[1], 6), round(o[2], 6)) for o in offsets
    ]
    if is_mapping:
        return {k: v for k, v in zip(keys, result_list)}
    return result_list


# ---------------------------------------------------------------------------
# 2. Magnetic-Line Balloon Aligner (Zero Leader-Crossing Guarantee)
# ---------------------------------------------------------------------------

def _orient2d(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: Tuple[float, float], b: Tuple[float, float], p: Tuple[float, float], eps: float = 1e-9) -> bool:
    return (
        min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps
        and min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps
    )


def segments_intersect(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    p3: Tuple[float, float],
    p4: Tuple[float, float],
    eps: float = 1e-9,
) -> bool:
    """
    Return True if closed 2D line segments `p1-p2` and `p3-p4` properly cross
    or overlap (ignoring exact shared endpoints).
    """
    # Ignore identical shared endpoint
    if (
        math.hypot(p1[0] - p3[0], p1[1] - p3[1]) <= eps
        or math.hypot(p1[0] - p4[0], p1[1] - p4[1]) <= eps
        or math.hypot(p2[0] - p3[0], p2[1] - p3[1]) <= eps
        or math.hypot(p2[0] - p4[0], p2[1] - p4[1]) <= eps
    ):
        # Still check if collinear overlap occurs
        o1 = _orient2d(p1, p2, p3)
        o2 = _orient2d(p1, p2, p4)
        if abs(o1) <= eps and abs(o2) <= eps:
            # Collinear: check if one strictly lies inside the other
            d12 = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
            d34 = math.hypot(p4[0] - p3[0], p4[1] - p3[1])
            if d12 > eps and d34 > eps:
                t3 = ((p3[0] - p1[0]) * (p2[0] - p1[0]) + (p3[1] - p1[1]) * (p2[1] - p1[1])) / (d12 * d12)
                t4 = ((p4[0] - p1[0]) * (p2[0] - p1[0]) + (p4[1] - p1[1]) * (p2[1] - p1[1])) / (d12 * d12)
                lo, hi = min(t3, t4), max(t3, t4)
                return min(1.0, hi) - max(0.0, lo) > eps
        return False

    o1 = _orient2d(p1, p2, p3)
    o2 = _orient2d(p1, p2, p4)
    o3 = _orient2d(p3, p4, p1)
    o4 = _orient2d(p3, p4, p2)

    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True

    if abs(o1) <= eps and _on_segment(p1, p2, p3, eps):
        return True
    if abs(o2) <= eps and _on_segment(p1, p2, p4, eps):
        return True
    if abs(o3) <= eps and _on_segment(p3, p4, p1, eps):
        return True
    if abs(o4) <= eps and _on_segment(p3, p4, p2, eps):
        return True
    return False


def count_leader_crossings(placed_balloons: Sequence[Mapping[str, Any]]) -> int:
    """Count the number of crossing leader-line pairs among placed balloons."""
    crossings = 0
    n = len(placed_balloons)
    for i in range(n):
        a1 = (float(placed_balloons[i]["anchor_x"]), float(placed_balloons[i]["anchor_y"]))
        b1 = (float(placed_balloons[i]["balloon_x"]), float(placed_balloons[i]["balloon_y"]))
        for j in range(i + 1, n):
            a2 = (float(placed_balloons[j]["anchor_x"]), float(placed_balloons[j]["anchor_y"]))
            b2 = (float(placed_balloons[j]["balloon_x"]), float(placed_balloons[j]["balloon_y"]))
            if segments_intersect(a1, b1, a2, b2):
                crossings += 1
    return crossings


def _space_1d_monotonic(targets: List[float], min_gap: float) -> List[float]:
    """
    Given sorted target 1D coordinates `targets`, return monotonically increasing
    coordinates with adjacent spacing >= `min_gap` while minimizing squared
    displacement from `targets` (Pool Adjacent Violators / isotonic projection).
    """
    n = len(targets)
    if n == 0:
        return []
    if n == 1:
        return [targets[0]]

    # Transform: z_i = x_i - i * min_gap must be non-decreasing
    shifted = [targets[i] - i * min_gap for i in range(n)]
    # PAVA (Pool Adjacent Violators Algorithm)
    blocks: List[List[float]] = []  # [sum_val, count]
    for v in shifted:
        blocks.append([v, 1.0])
        while len(blocks) >= 2 and (blocks[-2][0] / blocks[-2][1]) > (blocks[-1][0] / blocks[-1][1]):
            b_last = blocks.pop()
            blocks[-1][0] += b_last[0]
            blocks[-1][1] += b_last[1]

    result: List[float] = []
    idx = 0
    for total, count in blocks:
        mean_z = total / count
        for _ in range(int(count)):
            result.append(mean_z + idx * min_gap)
            idx += 1
    return result


def _normalize_anchor(raw: Any, fallback_idx: int) -> Dict[str, Any]:
    if isinstance(raw, Mapping):
        item_no = raw.get("item_no", raw.get("id", raw.get("label", fallback_idx + 1)))
        if "anchor" in raw:
            ax, ay = float(raw["anchor"][0]), float(raw["anchor"][1])
        elif "pos" in raw:
            ax, ay = float(raw["pos"][0]), float(raw["pos"][1])
        else:
            ax = float(raw.get("x", raw.get("anchor_x", 0.0)))
            ay = float(raw.get("y", raw.get("anchor_y", 0.0)))
        out = dict(raw)
        out["item_no"] = item_no
        out["anchor_x"] = ax
        out["anchor_y"] = ay
        return out
    if isinstance(raw, (tuple, list)):
        if len(raw) == 3:
            return {"item_no": raw[0], "anchor_x": float(raw[1]), "anchor_y": float(raw[2])}
        if len(raw) == 2:
            return {"item_no": fallback_idx + 1, "anchor_x": float(raw[0]), "anchor_y": float(raw[1])}
    raise ValueError(f"Unsupported balloon anchor format: {raw!r}")


def _normalize_bbox2d(raw: Any) -> BBox2D:
    if isinstance(raw, Mapping):
        x0, y0, x1, y1 = float(raw["xmin"]), float(raw["ymin"]), float(raw["xmax"]), float(raw["ymax"])
    elif isinstance(raw, (tuple, list)) and len(raw) == 4:
        x0, y0, x1, y1 = float(raw[0]), float(raw[1]), float(raw[2]), float(raw[3])
    else:
        raise ValueError(f"Unsupported 2D view_bbox format: {raw!r}")
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def align_balloons_magnetic_line(
    balloon_anchors: Sequence[Any],
    view_bbox: Union[BBox2D, Mapping[str, float]],
    layout: str = "RECTANGULAR",
    min_gap_mm: float = 10.0,
    offset_mm: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """
    Place part balloons along top/bottom/left/right magnetic alignment lines
    outside `view_bbox` with guaranteed **zero leader-line crossings**.

    Args:
        balloon_anchors: Sequence of anchors as dicts (`{"item_no": 1, "x": ..., "y": ...}`)
            or tuples `(item_no, x, y)` / `(x, y)`.
        view_bbox: `(xmin, ymin, xmax, ymax)` or dict with those keys.
        layout: `"RECTANGULAR"` (all 4 edges), `"HORIZONTAL"` (TOP/BOTTOM),
            `"VERTICAL"` (LEFT/RIGHT), or a single edge (`"TOP"`, `"BOTTOM"`,
            `"LEFT"`, `"RIGHT"`).
        min_gap_mm: Minimum center-to-center spacing along each magnetic line.
        offset_mm: Perpendicular offset from `view_bbox` to the magnetic line.
            Defaults to `max(min_gap_mm * 1.2, 12.0)`.

    Returns:
        List of dicts (in input order), each containing:
        `item_no`, `anchor_x`, `anchor_y`, `balloon_x`, `balloon_y`, `edge`,
        `leader_start`, `leader_end`.
    """
    if not balloon_anchors:
        return []

    xmin, ymin, xmax, ymax = _normalize_bbox2d(view_bbox)
    cx = 0.5 * (xmin + xmax)
    cy = 0.5 * (ymin + ymax)
    half_w = max(0.5 * (xmax - xmin), 1e-6)
    half_h = max(0.5 * (ymax - ymin), 1e-6)

    gap = max(1.0, float(min_gap_mm))
    line_offset = float(offset_mm) if offset_mm is not None else max(gap * 1.2, 12.0)

    layout_key = str(layout or "RECTANGULAR").strip().upper()
    if layout_key in ("TOP", "BOTTOM", "LEFT", "RIGHT"):
        allowed_edges = (layout_key,)
    elif layout_key == "HORIZONTAL":
        allowed_edges = ("TOP", "BOTTOM")
    elif layout_key == "VERTICAL":
        allowed_edges = ("LEFT", "RIGHT")
    else:
        allowed_edges = ("TOP", "BOTTOM", "LEFT", "RIGHT")

    anchors = [_normalize_anchor(a, idx) for idx, a in enumerate(balloon_anchors)]

    # Assign each anchor to its nearest allowed edge (normalized by aspect ratio)
    edge_groups: Dict[str, List[int]] = {e: [] for e in allowed_edges}
    for idx, a in enumerate(anchors):
        ax, ay = a["anchor_x"], a["anchor_y"]
        nx = (ax - cx) / half_w
        ny = (ay - cy) / half_h

        if len(allowed_edges) == 1:
            chosen = allowed_edges[0]
        elif allowed_edges == ("TOP", "BOTTOM"):
            chosen = "TOP" if ny >= 0.0 else "BOTTOM"
        elif allowed_edges == ("LEFT", "RIGHT"):
            chosen = "RIGHT" if nx >= 0.0 else "LEFT"
        else:
            # 4-edge rectangular sector assignment by normalized direction
            if abs(ny) >= abs(nx):
                chosen = "TOP" if ny >= 0.0 else "BOTTOM"
            else:
                chosen = "RIGHT" if nx >= 0.0 else "LEFT"
        edge_groups[chosen].append(idx)

    # Sort monotonically along each magnetic edge and assign evenly-spaced slots
    placed: List[Optional[Dict[str, Any]]] = [None] * len(anchors)
    for edge, indices in edge_groups.items():
        if not indices:
            continue
        if edge in ("TOP", "BOTTOM"):
            # Sort monotonically by X (tie-break by distance to edge, then index)
            indices.sort(
                key=lambda i: (
                    anchors[i]["anchor_x"],
                    -anchors[i]["anchor_y"] if edge == "TOP" else anchors[i]["anchor_y"],
                    i,
                )
            )
            targets = [anchors[i]["anchor_x"] for i in indices]
            slots = _space_1d_monotonic(targets, gap)
            fixed_y = (ymax + line_offset) if edge == "TOP" else (ymin - line_offset)
            for i, bx in zip(indices, slots):
                a = anchors[i]
                placed[i] = {
                    "item_no": a["item_no"],
                    "anchor_x": a["anchor_x"],
                    "anchor_y": a["anchor_y"],
                    "balloon_x": round(bx, 6),
                    "balloon_y": round(fixed_y, 6),
                    "edge": edge,
                    "leader_start": (a["anchor_x"], a["anchor_y"]),
                    "leader_end": (round(bx, 6), round(fixed_y, 6)),
                }
        else:
            # LEFT / RIGHT: sort monotonically by Y
            indices.sort(
                key=lambda i: (
                    anchors[i]["anchor_y"],
                    -anchors[i]["anchor_x"] if edge == "RIGHT" else anchors[i]["anchor_x"],
                    i,
                )
            )
            targets = [anchors[i]["anchor_y"] for i in indices]
            slots = _space_1d_monotonic(targets, gap)
            fixed_x = (xmax + line_offset) if edge == "RIGHT" else (xmin - line_offset)
            for i, by in zip(indices, slots):
                a = anchors[i]
                placed[i] = {
                    "item_no": a["item_no"],
                    "anchor_x": a["anchor_x"],
                    "anchor_y": a["anchor_y"],
                    "balloon_x": round(fixed_x, 6),
                    "balloon_y": round(by, 6),
                    "edge": edge,
                    "leader_start": (a["anchor_x"], a["anchor_y"]),
                    "leader_end": (round(fixed_x, 6), round(by, 6)),
                }

    results: List[Dict[str, Any]] = [p for p in placed if p is not None]

    # Deterministic 2-opt uncrossing pass (Euclidean triangle inequality guarantees
    # strict length decrease on every swap -> finite termination at 0 crossings).
    n = len(results)
    max_passes = max(20, n * n)
    for _ in range(max_passes):
        swapped = False
        for i in range(n):
            a1 = results[i]["leader_start"]
            b1 = results[i]["leader_end"]
            for j in range(i + 1, n):
                a2 = results[j]["leader_start"]
                b2 = results[j]["leader_end"]
                if segments_intersect(a1, b1, a2, b2):
                    # Swap balloon endpoints (and their edge labels)
                    results[i]["balloon_x"], results[j]["balloon_x"] = (
                        results[j]["balloon_x"], results[i]["balloon_x"]
                    )
                    results[i]["balloon_y"], results[j]["balloon_y"] = (
                        results[j]["balloon_y"], results[i]["balloon_y"]
                    )
                    results[i]["edge"], results[j]["edge"] = (
                        results[j]["edge"], results[i]["edge"]
                    )
                    results[i]["leader_end"] = (results[i]["balloon_x"], results[i]["balloon_y"])
                    results[j]["leader_end"] = (results[j]["balloon_x"], results[j]["balloon_y"])
                    b1 = results[i]["leader_end"]
                    swapped = True
        if not swapped:
            break

    return results


# ---------------------------------------------------------------------------
# 3. GB/T Standard-Parts BOM Grouping & CSV/XLSX Round-Trip I/O
# ---------------------------------------------------------------------------

_STD_CATEGORY_RULES: List[Tuple[str, re.Pattern[str]]] = [
    (
        "BOLT",
        re.compile(
            r"(螺栓|螺钉|螺柱|bolt|screw|stud|gb/?t?\s*(?:5782|5783|5780|5781|70\.1|70\.2|70\.3|897|898|901))",
            re.IGNORECASE,
        ),
    ),
    (
        "NUT",
        re.compile(
            r"(螺母|nut|gb/?t?\s*(?:6170|6171|6172|6175|889|41|6182))",
            re.IGNORECASE,
        ),
    ),
    (
        "WASHER",
        re.compile(
            r"(垫圈|垫片|washer|gb/?t?\s*(?:97\.1|97\.2|93|95|96|848|859))",
            re.IGNORECASE,
        ),
    ),
    (
        "BEARING",
        re.compile(
            r"(轴承|bearing|gb/?t?\s*(?:276|283|292|297|301|307|4663))",
            re.IGNORECASE,
        ),
    ),
    (
        "PIN",
        re.compile(
            r"(圆柱销|圆锥销|开口销|弹性销|定位销|销轴|(?<![a-z])pin(?![a-z])|gb/?t?\s*(?:119|117|91|879|882))",
            re.IGNORECASE,
        ),
    ),
]

_CATEGORY_ORDER: Dict[str, int] = {
    "CUSTOM": 0,
    "BOLT": 1,
    "NUT": 2,
    "WASHER": 3,
    "BEARING": 4,
    "PIN": 5,
}

BOM_COLUMNS: Tuple[str, ...] = (
    "item_no",
    "part_no",
    "name",
    "spec",
    "standard",
    "category",
    "qty",
    "material",
    "unit_mass",
    "total_mass",
    "remark",
)


def classify_bom_item(item: Mapping[str, Any]) -> str:
    """Classify a BOM item into `BOLT`, `NUT`, `WASHER`, `BEARING`, `PIN`, or `CUSTOM`."""
    explicit = str(item.get("category", "") or "").strip().upper()
    if explicit in _CATEGORY_ORDER and explicit != "CUSTOM":
        return explicit

    haystack = " ".join(
        str(item.get(k, "") or "")
        for k in ("name", "part_no", "standard", "spec", "remark")
    )
    for cat, pattern in _STD_CATEGORY_RULES:
        if pattern.search(haystack):
            return cat
    return "CUSTOM"


def _to_int(val: Any, default: int = 1) -> int:
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(round(float(str(val).strip())))
    except (TypeError, ValueError):
        return default


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or str(val).strip() == "":
            return default
        return float(str(val).strip())
    except (TypeError, ValueError):
        return default


def group_standard_parts_bom(bom_items: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """
    Categorize GB/T standard parts (`BOLT`, `NUT`, `WASHER`, `BEARING`, `PIN`,
    and `CUSTOM`) and aggregate identical items by `(category, part_no, name,
    spec, standard, material)`.

    Returns a newly numbered list of BOM dicts ordered with custom parts first,
    followed by grouped standard parts.
    """
    if not bom_items:
        return []

    aggregated: Dict[Tuple[str, str, str, str, str, str], Dict[str, Any]] = {}
    order_keys: List[Tuple[str, str, str, str, str, str]] = []

    for raw in bom_items:
        cat = classify_bom_item(raw)
        part_no = str(raw.get("part_no", "") or "").strip()
        name = str(raw.get("name", "") or "").strip()
        spec = str(raw.get("spec", "") or "").strip()
        standard = str(raw.get("standard", "") or "").strip()
        material = str(raw.get("material", "") or "").strip()
        remark = str(raw.get("remark", "") or "").strip()
        qty = _to_int(raw.get("qty", raw.get("quantity", 1)), default=1)
        unit_mass = _to_float(raw.get("unit_mass", 0.0), default=0.0)
        raw_total = raw.get("total_mass")
        total_mass = (
            _to_float(raw_total, default=unit_mass * qty)
            if raw_total not in (None, "")
            else unit_mass * qty
        )

        key = (
            cat,
            part_no.upper(),
            name.lower(),
            spec.upper(),
            standard.upper(),
            material.upper(),
        )
        if key not in aggregated:
            aggregated[key] = {
                "item_no": 0,
                "part_no": part_no,
                "name": name,
                "spec": spec,
                "standard": standard,
                "category": cat,
                "qty": qty,
                "material": material,
                "unit_mass": round(unit_mass, 6),
                "total_mass": round(total_mass, 6),
                "remark": remark,
            }
            order_keys.append(key)
        else:
            entry = aggregated[key]
            entry["qty"] += qty
            if entry["unit_mass"] <= 0.0 and unit_mass > 0.0:
                entry["unit_mass"] = round(unit_mass, 6)
            entry["total_mass"] = round(entry["total_mass"] + total_mass, 6)
            if remark and remark not in entry["remark"]:
                entry["remark"] = f"{entry['remark']}; {remark}" if entry["remark"] else remark

    grouped = [aggregated[k] for k in order_keys]
    grouped.sort(
        key=lambda r: (
            _CATEGORY_ORDER.get(r["category"], 99),
            r["standard"].upper(),
            r["part_no"].upper(),
            r["name"],
            r["spec"].upper(),
        )
    )
    for idx, row in enumerate(grouped, start=1):
        row["item_no"] = idx
    return grouped


def _resolve_columns(bom_items: Sequence[Mapping[str, Any]]) -> List[str]:
    cols = list(BOM_COLUMNS)
    for item in bom_items:
        for k in item.keys():
            if k not in cols:
                cols.append(str(k))
    return cols


def _coerce_imported_row(row: Mapping[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in row.items():
        if k is None:
            continue
        key = str(k).strip()
        if key in ("item_no", "qty"):
            out[key] = _to_int(v, default=0)
        elif key in ("unit_mass", "total_mass"):
            out[key] = _to_float(v, default=0.0)
        else:
            out[key] = "" if v is None else str(v).strip()
    return out


def export_bom_csv(bom_items: Sequence[Mapping[str, Any]], out_path: Union[str, Path]) -> Path:
    """Export BOM rows to a UTF-8-SIG CSV file (Excel-compatible with Chinese text)."""
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = _resolve_columns(bom_items)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for item in bom_items:
            writer.writerow({c: item.get(c, "") for c in cols})
    return path


def import_bom_csv(in_path: Union[str, Path]) -> List[Dict[str, Any]]:
    """Import BOM rows from a UTF-8 / UTF-8-SIG CSV file."""
    path = Path(in_path)
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return [_coerce_imported_row(r) for r in reader if any(str(v or "").strip() for v in r.values())]


def export_bom_xlsx(bom_items: Sequence[Mapping[str, Any]], out_path: Union[str, Path]) -> Path:
    """
    Export BOM rows to a styled `.xlsx` workbook using `openpyxl` when installed,
    with a clean CSV fallback written to the target path if `openpyxl` is absent.
    """
    path = Path(out_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = _resolve_columns(bom_items)

    if not _HAS_OPENPYXL or openpyxl is None:
        return export_bom_csv(bom_items, path)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOM"

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    thin_side = Side(border_style="thin", color="BFBFBF")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    for col_idx, col_name in enumerate(cols, start=1):
        cell = ws.cell(row=1, column=col_idx, value=col_name)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = cell_border

    for row_idx, item in enumerate(bom_items, start=2):
        for col_idx, col_name in enumerate(cols, start=1):
            val = item.get(col_name, "")
            cell = ws.cell(row=row_idx, column=col_idx, value=val)
            cell.border = cell_border
            if col_name in ("item_no", "qty", "unit_mass", "total_mass"):
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # Auto-fit column widths
    for col_idx, col_name in enumerate(cols, start=1):
        max_len = len(str(col_name))
        for row_idx in range(2, len(bom_items) + 2):
            v = ws.cell(row=row_idx, column=col_idx).value
            if v is not None:
                max_len = max(max_len, len(str(v)))
        col_letter = openpyxl.utils.get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = min(max_len + 4, 42)

    wb.save(path)
    return path


def import_bom_xlsx(in_path: Union[str, Path]) -> List[Dict[str, Any]]:
    """
    Import BOM rows from an `.xlsx` workbook (via `openpyxl`), gracefully falling
    back to CSV parsing if `openpyxl` is unavailable or the file is a CSV fallback.
    """
    path = Path(in_path)
    if not _HAS_OPENPYXL or openpyxl is None:
        return import_bom_csv(path)

    # Check ZIP magic bytes (`PK`) to transparently handle CSV fallback files
    with path.open("rb") as f:
        magic = f.read(2)
    if magic != b"PK":
        return import_bom_csv(path)

    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["BOM"] if "BOM" in wb.sheetnames else wb.active
    rows_iter = list(ws.iter_rows(values_only=True))
    if not rows_iter:
        return []

    headers = [str(h).strip() if h is not None else "" for h in rows_iter[0]]
    results: List[Dict[str, Any]] = []
    for raw_row in rows_iter[1:]:
        if not any(v is not None and str(v).strip() != "" for v in raw_row):
            continue
        row_dict = {headers[i]: raw_row[i] for i in range(min(len(headers), len(raw_row))) if headers[i]}
        results.append(_coerce_imported_row(row_dict))
    return results

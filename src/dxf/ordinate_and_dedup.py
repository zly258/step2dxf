"""
Cross-View Feature Deduplication & GB/T Ordinate Baseline Dimensioning (`dxf/ordinate_and_dedup.py`).

Implements:
  1. `CrossViewDeduplicator` matching dimension candidates across orthographic
     views (`FRONT`, `TOP`, `LEFT`, etc.) by 3D feature signature (`kind`,
     `nominal_val`, `axis`, `center_3d`) and suppressing redundant secondary-view
     duplicates while retaining the highest-clarity primary view dimension.
  2. `generate_ordinate_dimensions` producing GB/T datum ordinate baseline
     dimensions (`0`, `X1`, `X2`..., `Y1`, `Y2`...) with deterministic
     non-overlapping leader jogs when adjacent coordinates are too close.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union


DEFAULT_VIEW_PRIORITY: Dict[str, int] = {
    "FRONT": 30,
    "TOP": 25,
    "LEFT": 20,
    "RIGHT": 18,
    "SECTION_AA": 22,
    "DETAIL_B": 15,
    "BOTTOM": 12,
    "ISO": 5,
}


@dataclass
class DimensionCandidate:
    """Dimension candidate on a specific projected view with its 3D feature signature."""

    view_name: str
    kind: str
    nominal_val: float
    axis: str
    center_3d: Tuple[float, float, float]
    clarity_score: float = 0.0
    is_true_shape: bool = True
    is_hidden: bool = False
    dim_id: str = ""
    payload: Any = None

    def __post_init__(self) -> None:
        self.view_name = str(self.view_name).upper()
        self.kind = str(self.kind).upper()
        self.nominal_val = float(self.nominal_val)
        self.axis = str(self.axis).upper()
        if len(self.center_3d) != 3:
            raise ValueError("center_3d must be a 3-tuple (x, y, z).")
        self.center_3d = (
            float(self.center_3d[0]),
            float(self.center_3d[1]),
            float(self.center_3d[2]),
        )


@dataclass
class DeduplicationResult:
    """Result of cross-view feature deduplication."""

    kept: List[DimensionCandidate]
    suppressed: List[DimensionCandidate]
    groups: List[List[DimensionCandidate]]
    suppression_reasons: Dict[str, str] = field(default_factory=dict)


class CrossViewDeduplicator:
    """
    Deduplicates redundant dimensions across multiple orthographic views (`FRONT`,
    `TOP`, `LEFT`, etc.) that refer to the same 3D geometric feature.

    Clarity ranking prioritizes:
      1. Visible geometry over hidden-line geometry (`is_hidden=False` > `True`).
      2. True-shape projection over foreshortened/side projection (`is_true_shape=True` > `False`).
      3. Caller-supplied `clarity_score`.
      4. Standard view priority (`FRONT` > `TOP` > `LEFT` > ...).
    """

    def __init__(
        self,
        val_tol_mm: float = 0.1,
        pos_tol_mm: float = 1.0,
        view_priority: Optional[Dict[str, int]] = None,
    ) -> None:
        self.val_tol_mm = float(val_tol_mm)
        self.pos_tol_mm = float(pos_tol_mm)
        self.view_priority = dict(DEFAULT_VIEW_PRIORITY)
        if view_priority:
            for k, v in view_priority.items():
                self.view_priority[str(k).upper()] = int(v)

    @staticmethod
    def _normalize_candidate(
        item: Union[DimensionCandidate, Dict[str, Any]], idx: int
    ) -> DimensionCandidate:
        if isinstance(item, DimensionCandidate):
            if not item.dim_id:
                item.dim_id = f"dim_{idx}"
            return item
        if isinstance(item, dict):
            return DimensionCandidate(
                view_name=item["view_name"],
                kind=item["kind"],
                nominal_val=item["nominal_val"],
                axis=item["axis"],
                center_3d=tuple(item["center_3d"]),
                clarity_score=float(item.get("clarity_score", 0.0)),
                is_true_shape=bool(item.get("is_true_shape", True)),
                is_hidden=bool(item.get("is_hidden", False)),
                dim_id=str(item.get("dim_id", f"dim_{idx}")),
                payload=item.get("payload"),
            )
        raise TypeError(f"Unsupported candidate type at index {idx}: {type(item)!r}")

    def _same_feature(self, a: DimensionCandidate, b: DimensionCandidate) -> bool:
        if a.kind != b.kind:
            return False
        if a.axis != b.axis:
            return False
        if abs(a.nominal_val - b.nominal_val) > self.val_tol_mm:
            return False
        dist = math.sqrt(
            (a.center_3d[0] - b.center_3d[0]) ** 2
            + (a.center_3d[1] - b.center_3d[1]) ** 2
            + (a.center_3d[2] - b.center_3d[2]) ** 2
        )
        return dist <= self.pos_tol_mm

    def score_candidate(self, cand: DimensionCandidate) -> Tuple[int, int, float, int]:
        """Higher tuple value = higher clarity / preferred primary dimension."""
        visible_score = 0 if cand.is_hidden else 1
        true_shape_score = 1 if cand.is_true_shape else 0
        view_prio = self.view_priority.get(cand.view_name, 0)
        return (visible_score, true_shape_score, float(cand.clarity_score), view_prio)

    def deduplicate(
        self, candidates: Sequence[Union[DimensionCandidate, Dict[str, Any]]]
    ) -> DeduplicationResult:
        """
        Cluster candidates representing the same 3D feature across views, retain the
        single highest-clarity candidate per feature, and suppress redundant duplicates.
        """
        norm = [self._normalize_candidate(c, i) for i, c in enumerate(candidates)]
        groups: List[List[DimensionCandidate]] = []

        for cand in norm:
            placed = False
            for grp in groups:
                if self._same_feature(grp[0], cand):
                    grp.append(cand)
                    placed = True
                    break
            if not placed:
                groups.append([cand])

        kept: List[DimensionCandidate] = []
        suppressed: List[DimensionCandidate] = []
        reasons: Dict[str, str] = {}

        for grp in groups:
            if len(grp) == 1:
                kept.append(grp[0])
                continue
            ranked = sorted(grp, key=self.score_candidate, reverse=True)
            winner = ranked[0]
            kept.append(winner)
            for dup in ranked[1:]:
                suppressed.append(dup)
                reasons[dup.dim_id] = (
                    f"Duplicate of {winner.dim_id} on {winner.view_name} "
                    f"({winner.kind}={winner.nominal_val:g} along {winner.axis})"
                )

        return DeduplicationResult(
            kept=kept,
            suppressed=suppressed,
            groups=groups,
            suppression_reasons=reasons,
        )


@dataclass
class OrdinateDimItem:
    """Single GB/T ordinate datum baseline dimension with optional leader jog."""

    axis: str  # "X" or "Y"
    coord_val: float  # Coordinate relative to datum origin
    abs_coord: float  # Absolute coordinate in view/sheet space
    text: str
    feature_point: Tuple[float, float]
    text_pos: Tuple[float, float]
    leader_points: List[Tuple[float, float]]
    has_jog: bool = False
    is_datum: bool = False
    layer: str = "DIMENSION"


@dataclass
class OrdinateDimensionResult:
    """Complete ordinate baseline dimensioning result for a view."""

    enabled: bool
    origin_xy: Tuple[float, float]
    x_dimensions: List[OrdinateDimItem] = field(default_factory=list)
    y_dimensions: List[OrdinateDimItem] = field(default_factory=list)

    @property
    def all_dimensions(self) -> List[OrdinateDimItem]:
        return list(self.x_dimensions) + list(self.y_dimensions)


def _format_ordinate_val(val: float) -> str:
    if abs(val) < 1e-4:
        return "0"
    rounded = round(val, 2)
    if abs(rounded - round(rounded)) < 1e-6:
        return str(int(round(rounded)))
    return f"{rounded:g}"


def _resolve_1d_non_overlapping_positions(
    raw_positions: Sequence[float],
    min_gap: float,
) -> List[float]:
    """
    Deterministic 1D non-overlapping text-position solver (isotonic / pool-adjacent
    displacement) guaranteeing `out[i+1] - out[i] >= min_gap` for all adjacent
    sorted positions while minimizing total displacement from `raw_positions`.
    """
    n = len(raw_positions)
    if n <= 1:
        return [float(p) for p in raw_positions]

    # Transform to y_i = raw_i - i * min_gap; non-decreasing constraint on y_i
    # is mathematically equivalent to out_{i+1} - out_i >= min_gap!
    # Pool Adjacent Violators Algorithm (PAVA) finds the exact L2-optimal solution.
    blocks: List[Tuple[float, int]] = []  # (mean_y, count)
    for i, pos in enumerate(raw_positions):
        yi = float(pos) - i * min_gap
        blocks.append((yi, 1))
        while len(blocks) >= 2 and blocks[-2][0] > blocks[-1][0]:
            m1, c1 = blocks[-2]
            m2, c2 = blocks[-1]
            merged_mean = (m1 * c1 + m2 * c2) / (c1 + c2)
            blocks[-2] = (merged_mean, c1 + c2)
            blocks.pop()

    out: List[float] = []
    idx = 0
    for mean_y, count in blocks:
        for _ in range(count):
            out.append(mean_y + idx * min_gap)
            idx += 1
    return out


def _cluster_unique_coords(
    points: Sequence[Tuple[float, float]],
    origin: float,
    coord_index: int,
    merge_tol: float = 0.05,
) -> List[Tuple[float, Tuple[float, float]]]:
    """
    Collect unique sorted coordinates along `coord_index` (0 for X, 1 for Y),
    always ensuring the datum `origin` is included.
    Returns list of `(abs_coord, representative_feature_point)`.
    """
    items: List[Tuple[float, Tuple[float, float]]] = sorted(
        [(float(p[coord_index]), (float(p[0]), float(p[1]))) for p in points],
        key=lambda t: t[0],
    )
    clustered: List[Tuple[float, Tuple[float, float]]] = []
    for val, pt in items:
        if not clustered or abs(val - clustered[-1][0]) > merge_tol:
            clustered.append((val, pt))

    # Ensure datum origin is present
    has_origin = any(abs(val - origin) <= merge_tol for val, _ in clustered)
    if not has_origin:
        # Snap representative point for origin to the view origin
        rep_pt = (origin, clustered[0][1][1]) if coord_index == 0 and clustered else (
            (clustered[0][1][0], origin) if coord_index == 1 and clustered else (origin, origin)
        )
        clustered.append((origin, rep_pt))
        clustered.sort(key=lambda t: t[0])

    return clustered


def generate_ordinate_dimensions(
    origin_xy: Tuple[float, float],
    hole_centers: Sequence[Tuple[float, float]],
    view_bbox: Tuple[float, float, float, float],
    axis: str = "BOTH",
    min_holes: int = 4,
    min_text_gap_mm: float = 6.0,
    extension_offset_mm: float = 10.0,
    jog_zone_mm: float = 4.0,
) -> OrdinateDimensionResult:
    """
    Generate GB/T ordinate datum baseline dimensions (`0`, `X1`, `X2`..., `Y1`, `Y2`...)
    for hole-dense views (`len(hole_centers) >= min_holes`).

    When two adjacent ordinate coordinates are closer than `min_text_gap_mm`,
    the solver automatically shifts text positions to guarantee zero overlap and
    constructs clean 3-segment jogged leader polylines.

    Parameters:
      - `origin_xy`: `(ox, oy)` datum zero origin in view coordinates.
      - `hole_centers`: sequence of `(x, y)` hole center coordinates.
      - `view_bbox`: `(min_x, min_y, max_x, max_y)` bounding box of the view.
      - `axis`: `"X"`, `"Y"`, or `"BOTH"`.
      - `min_holes`: minimum hole count required to activate ordinate dimensioning.
      - `min_text_gap_mm`: minimum center-to-center spacing between adjacent labels.
      - `extension_offset_mm`: distance outside `view_bbox` where labels sit.
      - `jog_zone_mm`: length of the angled jog transition zone along the leader.
    """
    ox, oy = float(origin_xy[0]), float(origin_xy[1])
    ax = str(axis or "BOTH").upper()
    if ax not in ("X", "Y", "BOTH"):
        raise ValueError(f"axis must be 'X', 'Y', or 'BOTH', got {axis!r}")

    if len(hole_centers) < int(min_holes):
        return OrdinateDimensionResult(enabled=False, origin_xy=(ox, oy))

    min_x, min_y, max_x, max_y = (
        float(view_bbox[0]),
        float(view_bbox[1]),
        float(view_bbox[2]),
        float(view_bbox[3]),
    )
    pts = [(float(p[0]), float(p[1])) for p in hole_centers]
    x_dims: List[OrdinateDimItem] = []
    y_dims: List[OrdinateDimItem] = []

    if ax in ("X", "BOTH"):
        x_clusters = _cluster_unique_coords(pts, ox, coord_index=0)
        raw_xs = [c[0] for c in x_clusters]
        solved_xs = _resolve_1d_non_overlapping_positions(raw_xs, min_gap=float(min_text_gap_mm))

        y_base = min_y - float(extension_offset_mm)
        y_jog_start = min_y - max(2.0, float(extension_offset_mm) - float(jog_zone_mm) - 2.0)
        y_jog_end = y_base + 2.0

        for (abs_x, feat_pt), text_x in zip(x_clusters, solved_xs):
            rel_x = abs_x - ox
            is_datum = abs(rel_x) < 1e-4
            has_jog = abs(text_x - abs_x) > 0.15
            if has_jog:
                leader = [
                    (abs_x, min_y),
                    (abs_x, y_jog_start),
                    (text_x, y_jog_end),
                    (text_x, y_base),
                ]
            else:
                leader = [
                    (abs_x, min_y),
                    (abs_x, y_base),
                ]
            x_dims.append(
                OrdinateDimItem(
                    axis="X",
                    coord_val=round(rel_x, 3),
                    abs_coord=abs_x,
                    text=_format_ordinate_val(rel_x),
                    feature_point=feat_pt,
                    text_pos=(text_x, y_base),
                    leader_points=leader,
                    has_jog=has_jog,
                    is_datum=is_datum,
                    layer="DIMENSION",
                )
            )

    if ax in ("Y", "BOTH"):
        y_clusters = _cluster_unique_coords(pts, oy, coord_index=1)
        raw_ys = [c[0] for c in y_clusters]
        solved_ys = _resolve_1d_non_overlapping_positions(raw_ys, min_gap=float(min_text_gap_mm))

        x_base = min_x - float(extension_offset_mm)
        x_jog_start = min_x - max(2.0, float(extension_offset_mm) - float(jog_zone_mm) - 2.0)
        x_jog_end = x_base + 2.0

        for (abs_y, feat_pt), text_y in zip(y_clusters, solved_ys):
            rel_y = abs_y - oy
            is_datum = abs(rel_y) < 1e-4
            has_jog = abs(text_y - abs_y) > 0.15
            if has_jog:
                leader = [
                    (min_x, abs_y),
                    (x_jog_start, abs_y),
                    (x_jog_end, text_y),
                    (x_base, text_y),
                ]
            else:
                leader = [
                    (min_x, abs_y),
                    (x_base, abs_y),
                ]
            y_dims.append(
                OrdinateDimItem(
                    axis="Y",
                    coord_val=round(rel_y, 3),
                    abs_coord=abs_y,
                    text=_format_ordinate_val(rel_y),
                    feature_point=feat_pt,
                    text_pos=(x_base, text_y),
                    leader_points=leader,
                    has_jog=has_jog,
                    is_datum=is_datum,
                    layer="DIMENSION",
                )
            )

    return OrdinateDimensionResult(
        enabled=True,
        origin_xy=(ox, oy),
        x_dimensions=x_dims,
        y_dimensions=y_dims,
    )

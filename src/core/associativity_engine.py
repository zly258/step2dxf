"""
Model Revision Associativity & Dangling-Dimension Detection (`core/associativity_engine.py`).

Preserves user-adjusted drawing layout state (view positions, scale, paper format,
section planes, title-block metadata, and manual dimensions) across STEP model
revisions, rebinds existing dimensions to matching geometric features in the
revised model, flags changed nominal values as ``updated``, and marks dimensions
whose referenced geometry disappeared as ``dangling=True`` (``status="DANGLING"``)
rather than silently dropping them.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# Compatible dimension/feature kind families so e.g. a 3D HOLE feature can rebind
# a 2D DIAMETER dimension, or a 3D FILLET can rebind a RADIUS dimension.
_KIND_FAMILY_MAP: Dict[str, str] = {
    "HOLE": "DIAMETER",
    "DIAMETER": "DIAMETER",
    "DIA": "DIAMETER",
    "CYLINDER": "DIAMETER",
    "FILLET": "RADIUS",
    "RADIUS": "RADIUS",
    "ARC": "RADIUS",
    "CHAMFER": "CHAMFER",
    "LINEAR_H": "LINEAR_H",
    "HORIZONTAL": "LINEAR_H",
    "LINEAR_V": "LINEAR_V",
    "VERTICAL": "LINEAR_V",
    "LINEAR": "LINEAR",
    "LENGTH": "LINEAR",
    "DISTANCE": "LINEAR",
    "ANGLE": "ANGLE",
    "ANGULAR": "ANGLE",
    "THREAD": "THREAD",
}

_NUMERIC_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)")


def _normalize_kind(raw: Any) -> str:
    if raw is None:
        return "UNKNOWN"
    text = str(raw).strip().upper()
    return text or "UNKNOWN"


def _kind_family(kind: str) -> str:
    norm = _normalize_kind(kind)
    return _KIND_FAMILY_MAP.get(norm, norm)


def _kinds_compatible(kind_a: str, kind_b: str) -> bool:
    fam_a = _kind_family(kind_a)
    fam_b = _kind_family(kind_b)
    if fam_a == fam_b:
        return True
    # Generic LINEAR can match directional LINEAR_H / LINEAR_V
    if "LINEAR" in (fam_a, fam_b) and fam_a.startswith("LINEAR") and fam_b.startswith("LINEAR"):
        return True
    return False


def _normalize_axis(raw_axis: Any) -> Tuple[float, float, float]:
    """Normalize a 3D direction vector to unit length with canonical positive sign."""
    if raw_axis is None:
        return (0.0, 0.0, 1.0)
    if isinstance(raw_axis, (list, tuple)) and len(raw_axis) >= 3:
        ax, ay, az = float(raw_axis[0]), float(raw_axis[1]), float(raw_axis[2])
    elif isinstance(raw_axis, (list, tuple)) and len(raw_axis) == 2:
        ax, ay, az = float(raw_axis[0]), float(raw_axis[1]), 0.0
    else:
        return (0.0, 0.0, 1.0)
    norm = math.sqrt(ax * ax + ay * ay + az * az)
    if norm < 1e-12:
        return (0.0, 0.0, 1.0)
    ax, ay, az = ax / norm, ay / norm, az / norm
    # Canonicalize sign so +axis and -axis produce identical fingerprints
    for comp in (ax, ay, az):
        if abs(comp) > 1e-9:
            if comp < 0.0:
                ax, ay, az = -ax, -ay, -az
            break
    return (round(ax, 6), round(ay, 6), round(az, 6))


def _normalize_center(
    raw_center: Any,
    bbox: Optional[Sequence[float]] = None,
) -> Tuple[float, float]:
    """Extract a 2D normalized center tuple ``(u, v)``."""
    if raw_center is None:
        return (0.5, 0.5)
    if isinstance(raw_center, (list, tuple)) and len(raw_center) >= 2:
        cx, cy = float(raw_center[0]), float(raw_center[1])
    else:
        return (0.5, 0.5)

    if bbox is not None and len(bbox) >= 4:
        if len(bbox) == 6:
            min_x, min_y, _, max_x, max_y, _ = [float(v) for v in bbox]
        else:
            min_x, min_y, max_x, max_y = [float(v) for v in bbox[:4]]
        span_x = max_x - min_x
        span_y = max_y - min_y
        u = (cx - min_x) / span_x if span_x > 1e-9 else 0.5
        v = (cy - min_y) / span_y if span_y > 1e-9 else 0.5
        return (round(u, 6), round(v, 6))

    return (round(cx, 6), round(cy, 6))


def _get_attr_or_key(obj: Any, *names: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        for name in names:
            if name in obj and obj[name] is not None:
                return obj[name]
        return default
    for name in names:
        val = getattr(obj, name, None)
        if val is not None:
            return val
    return default


def _format_updated_dim_text(old_text: str, old_val: float, new_val: float) -> str:
    """Update the primary nominal number in a dimension label while preserving prefixes/suffixes."""
    formatted_new = f"{new_val:g}" if abs(new_val - round(new_val)) < 1e-4 else f"{new_val:.2f}".rstrip("0").rstrip(".")
    if not old_text:
        return formatted_new

    def _replace_match(match: re.Match[str]) -> str:
        try:
            token_val = float(match.group(1))
        except ValueError:
            return match.group(0)
        if abs(token_val - old_val) <= max(1e-2, abs(old_val) * 1e-3):
            return formatted_new
        return match.group(0)

    updated = _NUMERIC_TOKEN_RE.sub(_replace_match, old_text, count=1)
    if updated == old_text:
        # Try scanning all numeric tokens in case of prefix multiplier like "4×Φ10"
        replaced_once = False

        def _replace_any(match: re.Match[str]) -> str:
            nonlocal replaced_once
            if replaced_once:
                return match.group(0)
            try:
                token_val = float(match.group(1))
            except ValueError:
                return match.group(0)
            if abs(token_val - old_val) <= max(1e-2, abs(old_val) * 1e-3):
                replaced_once = True
                return formatted_new
            return match.group(0)

        updated = _NUMERIC_TOKEN_RE.sub(_replace_any, old_text)
    return updated


@dataclass(frozen=True)
class FeatureFingerprint:
    """Deterministic geometric signature for matching features across STEP revisions."""

    kind: str
    view_name: str
    nominal_mm: float
    center_norm: Tuple[float, float]
    axis: Tuple[float, float, float] = (0.0, 0.0, 1.0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "view_name": self.view_name,
            "nominal_mm": self.nominal_mm,
            "center_norm": list(self.center_norm),
            "axis": list(self.axis),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "FeatureFingerprint":
        center = data.get("center_norm", (0.5, 0.5))
        axis = data.get("axis", (0.0, 0.0, 1.0))
        return cls(
            kind=_normalize_kind(data.get("kind")),
            view_name=_normalize_kind(data.get("view_name", "FRONT")),
            nominal_mm=round(float(data.get("nominal_mm", 0.0)), 4),
            center_norm=(round(float(center[0]), 6), round(float(center[1]), 6)),
            axis=_normalize_axis(axis),
        )


@dataclass
class RevisionSyncReport:
    """Outcome of reconciling a saved drawing snapshot against a revised STEP model."""

    preserved_view_positions: Dict[str, Any]
    rebound_dims: List[Dict[str, Any]]
    updated_dims: List[Dict[str, Any]]
    dangling_dims: List[Dict[str, Any]]
    new_features_count: int
    preserved_scale: Any = None
    preserved_paper_format: Optional[str] = None
    preserved_section_planes: List[Any] = field(default_factory=list)
    preserved_title_block_meta: Dict[str, Any] = field(default_factory=dict)
    preserved_manual_dims: List[Any] = field(default_factory=list)
    all_dims: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compute_feature_fingerprint(feat: Any) -> FeatureFingerprint:
    """Compute a normalized ``FeatureFingerprint`` from a feature dict, dimension, or 3D feature object."""
    if isinstance(feat, FeatureFingerprint):
        return feat

    # If a dimension/feature already embeds a fingerprint dict or object, honor it
    existing_fp = _get_attr_or_key(feat, "fingerprint", "feature_fingerprint")
    if isinstance(existing_fp, FeatureFingerprint):
        return existing_fp
    if isinstance(existing_fp, dict) and "kind" in existing_fp and "nominal_mm" in existing_fp:
        return FeatureFingerprint.from_dict(existing_fp)

    # Infer kind
    raw_kind = _get_attr_or_key(feat, "kind", "dim_kind", "feature_kind", "type")
    if raw_kind is None:
        if _get_attr_or_key(feat, "is_full_hole") is not None:
            raw_kind = "HOLE" if _get_attr_or_key(feat, "is_full_hole") else "FILLET"
        elif _get_attr_or_key(feat, "leg_size") is not None:
            raw_kind = "CHAMFER"
        else:
            raw_kind = "UNKNOWN"
    kind = _normalize_kind(raw_kind)

    # Infer view name
    view_name = _normalize_kind(_get_attr_or_key(feat, "view_name", "view", default="FRONT"))

    # Infer nominal measurement in mm
    nominal = _get_attr_or_key(
        feat,
        "nominal_mm",
        "measurement",
        "diameter",
        "leg_size",
        "length",
        "value",
    )
    if nominal is None:
        radius = _get_attr_or_key(feat, "radius")
        if radius is not None:
            nominal = float(radius) * (2.0 if _kind_family(kind) == "DIAMETER" else 1.0)
        else:
            nominal = 0.0
    nominal_mm = round(float(nominal), 4)

    # Infer normalized center
    center_norm_raw = _get_attr_or_key(feat, "center_norm", "pos_norm")
    if center_norm_raw is not None:
        center_norm = _normalize_center(center_norm_raw)
    else:
        view_bbox = _get_attr_or_key(feat, "view_bbox", "bbox_sheet", "model_bbox")
        raw_center = _get_attr_or_key(feat, "center", "midpoint", "anchor", "text_pos")
        if raw_center is None:
            x1 = _get_attr_or_key(feat, "x1")
            y1 = _get_attr_or_key(feat, "y1")
            x2 = _get_attr_or_key(feat, "x2")
            y2 = _get_attr_or_key(feat, "y2")
            if None not in (x1, y1, x2, y2):
                raw_center = ((float(x1) + float(x2)) * 0.5, (float(y1) + float(y2)) * 0.5)
        center_norm = _normalize_center(raw_center, bbox=view_bbox)

    # Infer canonical unit axis
    raw_axis = _get_attr_or_key(feat, "axis", "plane_normal", "normal", "direction")
    axis = _normalize_axis(raw_axis)

    return FeatureFingerprint(
        kind=kind,
        view_name=view_name,
        nominal_mm=nominal_mm,
        center_norm=center_norm,
        axis=axis,
    )


def _axis_aligned(axis_a: Tuple[float, float, float], axis_b: Tuple[float, float, float], min_cos: float = 0.85) -> bool:
    dot = abs(axis_a[0] * axis_b[0] + axis_a[1] * axis_b[1] + axis_a[2] * axis_b[2])
    return dot >= min_cos


def _dim_to_dict(dim: Any) -> Dict[str, Any]:
    if isinstance(dim, dict):
        return deepcopy(dim)
    if hasattr(dim, "__dataclass_fields__"):
        return asdict(dim)
    return deepcopy(vars(dim))


def reconcile_model_revision(
    old_snapshot: Dict[str, Any],
    new_features: Sequence[Any],
    tol_pos_norm: float = 0.08,
    tol_val_ratio: float = 0.35,
) -> RevisionSyncReport:
    """Reconcile a saved drawing snapshot against features extracted from a revised STEP model.

    Parameters
    ----------
    old_snapshot:
        Dictionary containing persisted layout metadata (``view_positions``, ``scale``,
        ``paper_format``, ``section_planes``, ``title_block_meta``, ``manual_dims``)
        and existing model-bound dimensions under ``dimensions`` (or ``dims`` / ``planned_dims``).
    new_features:
        Sequence of feature dicts, ``FeatureFingerprint`` objects, or 3D/2D feature instances
        from the revised STEP model.
    tol_pos_norm:
        Maximum Euclidean distance in normalized view coordinates ``[0, 1]`` for a valid match.
    tol_val_ratio:
        Maximum relative nominal change ``|new - old| / max(|old|, 1e-6)`` allowed when rebinding.
    """
    snapshot = old_snapshot or {}

    # Preserve all user-adjusted layout & annotation metadata (deep-copied for isolation)
    preserved_view_positions = deepcopy(snapshot.get("view_positions", {}))
    preserved_scale = deepcopy(snapshot.get("scale"))
    preserved_paper_format = snapshot.get("paper_format")
    preserved_section_planes = deepcopy(snapshot.get("section_planes", []))
    preserved_title_block_meta = deepcopy(snapshot.get("title_block_meta", {}))
    preserved_manual_dims = deepcopy(snapshot.get("manual_dims", snapshot.get("manual_dimensions", [])))

    raw_dims: Iterable[Any] = (
        snapshot.get("dimensions")
        if snapshot.get("dimensions") is not None
        else snapshot.get("dims", snapshot.get("planned_dims", []))
    )
    old_dims = [_dim_to_dict(d) for d in raw_dims]
    old_fps = [compute_feature_fingerprint(d) for d in old_dims]

    new_feat_list = list(new_features or [])
    new_fps = [compute_feature_fingerprint(f) for f in new_feat_list]

    # Build candidate match pairs with normalized composite cost
    candidates: List[Tuple[float, int, int, float, float]] = []
    safe_pos_tol = max(float(tol_pos_norm), 1e-9)
    safe_val_tol = max(float(tol_val_ratio), 1e-9)

    for d_idx, old_fp in enumerate(old_fps):
        for f_idx, new_fp in enumerate(new_fps):
            if old_fp.view_name and new_fp.view_name and old_fp.view_name != new_fp.view_name:
                continue
            if not _kinds_compatible(old_fp.kind, new_fp.kind):
                continue
            if not _axis_aligned(old_fp.axis, new_fp.axis):
                continue

            dist_norm = math.hypot(
                new_fp.center_norm[0] - old_fp.center_norm[0],
                new_fp.center_norm[1] - old_fp.center_norm[1],
            )
            if dist_norm > tol_pos_norm + 1e-12:
                continue

            denom = max(abs(old_fp.nominal_mm), 1e-6)
            val_ratio = abs(new_fp.nominal_mm - old_fp.nominal_mm) / denom
            if val_ratio > tol_val_ratio + 1e-12:
                continue

            cost = 0.65 * (dist_norm / safe_pos_tol) + 0.35 * (val_ratio / safe_val_tol)
            candidates.append((cost, d_idx, f_idx, dist_norm, val_ratio))

    # Deterministic greedy one-to-one assignment by lowest cost
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))
    matched_dim_to_feat: Dict[int, Tuple[int, float, float]] = {}
    claimed_features: set[int] = set()

    for _cost, d_idx, f_idx, dist_norm, val_ratio in candidates:
        if d_idx in matched_dim_to_feat or f_idx in claimed_features:
            continue
        matched_dim_to_feat[d_idx] = (f_idx, dist_norm, val_ratio)
        claimed_features.add(f_idx)

    rebound_dims: List[Dict[str, Any]] = []
    updated_dims: List[Dict[str, Any]] = []
    dangling_dims: List[Dict[str, Any]] = []
    all_dims: List[Dict[str, Any]] = []

    for d_idx, dim in enumerate(old_dims):
        old_fp = old_fps[d_idx]
        if d_idx in matched_dim_to_feat:
            f_idx, dist_norm, _val_ratio = matched_dim_to_feat[d_idx]
            new_fp = new_fps[f_idx]
            new_feat = new_feat_list[f_idx]
            delta_mm = round(new_fp.nominal_mm - old_fp.nominal_mm, 4)
            value_changed = abs(delta_mm) > 1e-3

            dim["dangling"] = False
            dim["updated"] = value_changed
            dim["status"] = "UPDATED" if value_changed else "REBOUND"
            dim["old_measurement"] = old_fp.nominal_mm
            dim["measurement"] = new_fp.nominal_mm
            dim["nominal_mm"] = new_fp.nominal_mm
            dim["delta_mm"] = delta_mm
            dim["match_distance_norm"] = round(dist_norm, 6)
            dim["fingerprint"] = new_fp.to_dict()

            feat_id = _get_attr_or_key(new_feat, "id", "feature_id", "name")
            if feat_id is not None:
                dim["matched_feature_id"] = feat_id

            if value_changed and "text" in dim and isinstance(dim["text"], str):
                dim["old_text"] = dim["text"]
                dim["text"] = _format_updated_dim_text(dim["text"], old_fp.nominal_mm, new_fp.nominal_mm)

            rebound_dims.append(dim)
            if value_changed:
                updated_dims.append(dim)
            all_dims.append(dim)
        else:
            dim["dangling"] = True
            dim["updated"] = False
            dim["status"] = "DANGLING"
            dim["dangling_reason"] = "Referenced geometry no longer present in revised STEP model"
            dim["fingerprint"] = old_fp.to_dict()
            dangling_dims.append(dim)
            all_dims.append(dim)

    new_features_count = len(new_feat_list) - len(claimed_features)

    return RevisionSyncReport(
        preserved_view_positions=preserved_view_positions,
        rebound_dims=rebound_dims,
        updated_dims=updated_dims,
        dangling_dims=dangling_dims,
        new_features_count=new_features_count,
        preserved_scale=preserved_scale,
        preserved_paper_format=preserved_paper_format,
        preserved_section_planes=preserved_section_planes,
        preserved_title_block_meta=preserved_title_block_meta,
        preserved_manual_dims=preserved_manual_dims,
        all_dims=all_dims,
    )

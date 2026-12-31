"""
Stage 1: 3D STEP (.stp / .step) B-Rep Loader & Multi-Solid Assembly / Sub-Part Decomposer (`engine/step_reader.py`).
Uses OpenCASCADE `cadquery-ocp (OCP)` (`STEPControl_Reader`, `TopExp_Explorer`, `BRepBndLib`, `BRepGProp`)
with Windows non-ASCII/Chinese file path protection and structured B-Rep topological metadata extraction.

When `STEPControl_Reader` succeeds, the file is loaded once and the native `TopoDS_Shape` is stored as
`shape["occ_shape"]` (plus path / solid_seq metadata for HLR cache keys). Application-level lengths are
millimetres. The already-read STEP text is also scanned in memory for analytic CIRCLE / cylinder records
(used when the B-Rep has no cylindrical faces, as with this project's generated samples). The textual bridge is limited to explicitly identified internal generated samples.
External engineering files must have native geometry; no approximate textual fallback.
"""

from __future__ import annotations

import logging
import math
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.models import LoadedStepModel, SolidPartSpec
from engine.occ_guard import occ_locked

try:
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SOLID, TopAbs_FACE
    from OCP.TopoDS import TopoDS, TopoDS_Shape
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    from OCP.gp import gp_Pnt, gp_Trsf
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    HAS_NATIVE_PYOCC = True
except ImportError:
    HAS_NATIVE_PYOCC = False
    TopoDS_Shape = Any

_LOG = logging.getLogger("step2dxf.step_reader")


class NativeGeometryError(ValueError):
    """A real engineering STEP could not establish native BRep geometry."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def occ_backend_version() -> str | None:
    try:
        import OCP
        return str(getattr(OCP, "__version__", "unknown"))
    except (ImportError, OSError):
        return None


def _is_builtin_step_sample(step_text: str) -> bool:
    return ("STEP AP214 Generator" in step_text[:1200]) or ("'step2dxf'" in step_text[:1200])


_LENGTH_UNIT_ENTITY_RE = re.compile(
    r"#(\d+)\s*=\s*(\([^;]*?LENGTH_UNIT\s*\(\s*\)[^;]*?\)|[^;]*?LENGTH_UNIT[^;]*?)\s*;",
    re.IGNORECASE | re.DOTALL,
)
_GLOBAL_UNITS_RE = re.compile(
    r"GLOBAL_UNIT_ASSIGNED_CONTEXT\s*\(\s*\(\s*([^)]+)\)",
    re.IGNORECASE,
)
_SI_MILLI_METRE_RE = re.compile(
    r"SI_UNIT\s*\(\s*\.\s*MILLI\s*\.\s*,\s*\.\s*METRE\s*\.\s*\)",
    re.IGNORECASE,
)
_SI_OTHER_PREFIX_METRE_RE = re.compile(
    r"SI_UNIT\s*\(\s*\.\s*(?!MILLI\s*\.)([A-Z]+)\s*\.\s*,\s*\.\s*METRE\s*\.\s*\)",
    re.IGNORECASE,
)
_SI_METRE_RE = re.compile(
    r"SI_UNIT\s*\(\s*(?:\$\s*,\s*)?\.\s*METRE\s*\.\s*\)",
    re.IGNORECASE,
)
_CONV_UNIT_RE = re.compile(
    r"CONVERSION_BASED_UNIT\s*\(\s*'([^']+)'\s*,\s*#(\d+)",
    re.IGNORECASE,
)
_CARTESIAN_COORDS_RE = re.compile(
    r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(\s*([^)]+)\)",
    re.IGNORECASE | re.DOTALL,
)
_NUM_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_MSB_NAME_RE = re.compile(
    r"MANIFOLD_SOLID_BREP\s*\(\s*'([^']*)'",
    re.IGNORECASE,
)
_INCH_NAMES = frozenset({"INCH", "INCHES", "IN", "INCH_UNIT", "INCHES_UNIT"})


def parse_step_length_to_mm_factor(step_text: str) -> float:
    """Return the factor that converts STEP file length values into millimetres.

    - ``SI_UNIT(.MILLI., .METRE.)`` → ``1.0``
    - ``SI_UNIT($, .METRE.)`` / metre without milli → ``1000.0``
    - Common inch ``CONVERSION_BASED_UNIT`` (25.4 mm) → ``25.4``
    - Ambiguous or missing header → ``1.0`` (mm) and a warning.
    """
    if not step_text or not str(step_text).strip():
        _LOG.warning("STEP length unit is missing; defaulting to millimetres (factor=1.0)")
        return 1.0

    entities: dict[str, str] = {}
    for match in _LENGTH_UNIT_ENTITY_RE.finditer(step_text):
        entities[match.group(1)] = match.group(0)

    preferred_ids: List[str] = []
    ctx = _GLOBAL_UNITS_RE.search(step_text)
    if ctx:
        preferred_ids = re.findall(r"#(\d+)", ctx.group(1))

    candidates: List[str] = []
    for eid in preferred_ids:
        if eid in entities:
            candidates.append(entities[eid])
    if not candidates:
        candidates = list(entities.values())

    if not candidates:
        _LOG.warning("STEP length unit is missing or ambiguous; defaulting to millimetres (factor=1.0)")
        return 1.0

    factors: List[float] = []
    for block in candidates:
        parsed = _factor_from_length_unit_block(block, step_text)
        if parsed is not None:
            factors.append(parsed)

    unique = {round(f, 9) for f in factors}
    if len(unique) == 1:
        return factors[0]
    if not unique:
        _LOG.warning("STEP length unit is ambiguous; defaulting to millimetres (factor=1.0)")
        return 1.0
    _LOG.warning(
        "STEP length unit is ambiguous (%s); defaulting to millimetres (factor=1.0)",
        ", ".join(str(f) for f in factors),
    )
    return 1.0


def _is_inch_unit_name(name: str) -> bool:
    normalized = name.strip().upper().replace(" ", "_")
    return normalized in _INCH_NAMES


def _lookup_length_measure(step_text: str, entity_id: str) -> Optional[float]:
    pattern = re.compile(
        rf"#{entity_id}\s*=\s*LENGTH_MEASURE\s*\(\s*({_NUM_RE.pattern})\s*\)",
        re.IGNORECASE,
    )
    match = pattern.search(step_text)
    if not match:
        return None
    try:
        return float(match.group(1))
    except (TypeError, ValueError):
        return None


def _factor_from_length_unit_block(block: str, step_text: str) -> Optional[float]:
    conv = _CONV_UNIT_RE.search(block)
    if conv:
        name = conv.group(1)
        measure = _lookup_length_measure(step_text, conv.group(2))
        if _is_inch_unit_name(name):
            if measure is None:
                return 25.4
            if abs(measure - 25.4) <= 0.05 or abs(measure - 0.0254) <= 5e-5:
                return 25.4
            _LOG.warning(
                "STEP inch CONVERSION_BASED_UNIT has unexpected LENGTH_MEASURE(%s); defaulting to millimetres",
                measure,
            )
            return None
        _LOG.warning(
            "STEP CONVERSION_BASED_UNIT '%s' is not a common inch unit; not guessing a scale factor",
            name,
        )
        return None

    if _SI_MILLI_METRE_RE.search(block):
        return 1.0
    if _SI_OTHER_PREFIX_METRE_RE.search(block):
        return None
    if _SI_METRE_RE.search(block):
        return 1000.0
    return None


def _is_native_topods(obj: Any) -> bool:
    if obj is None or not HAS_NATIVE_PYOCC:
        return False
    try:
        return isinstance(obj, TopoDS_Shape) and (not obj.IsNull())
    except Exception:
        return False


def get_occ_shape(shape: Any) -> Any:
    """Extract a usable native ``TopoDS_Shape`` from a raw shape or a dict wrapper.

    A dict is never treated as “use the text bridge” just because it is a dict:
    if ``shape["occ_shape"]`` is a valid TopoDS, that is returned.
    """
    if _is_native_topods(shape):
        return shape
    if isinstance(shape, dict):
        occ = shape.get("occ_shape")
        if _is_native_topods(occ):
            return occ
    return None


def parsed_has_analytic_curves(shape: Any) -> bool:
    """True when a wrapper carries CIRCLE / cylinder / fillet records from the STEP text."""
    if not isinstance(shape, dict):
        return False
    parsed = shape.get("parsed_step") or {}
    if not isinstance(parsed, dict):
        return False
    return bool(
        parsed.get("cylinders_3d")
        or parsed.get("circles_3d")
        or parsed.get("fillet_arcs_3d")
    )


def occ_has_cylindrical_faces(shape: Any) -> bool:
    """True when the native B-Rep contains at least one cylindrical face."""
    occ = shape if _is_native_topods(shape) else get_occ_shape(shape)
    if occ is None or not HAS_NATIVE_PYOCC:
        return False
    with occ_locked():
        exp = TopExp_Explorer(occ, TopAbs_FACE)
        while exp.More():
            face = TopoDS.Face(exp.Current())
            surf = BRepAdaptor_Surface(face, True)
            if surf.GetType() == GeomAbs_Cylinder:
                return True
            exp.Next()
        return False


def _try_parse_analytic_geometry(step_text: str) -> Optional[Dict[str, Any]]:
    """Parse CIRCLE / cylinder records from already-loaded STEP text. Not a second file read."""
    if not step_text:
        return None
    try:
        from engine.occ_bridge import parse_raw_step_geometry
        parsed = parse_raw_step_geometry(step_text)
    except Exception:
        _LOG.debug("in-memory analytic STEP parse failed", exc_info=True)
        return None
    return parsed if isinstance(parsed, dict) else None


def _bboxes_compatible(
    a: Tuple[float, float, float, float, float, float],
    b: Tuple[float, float, float, float, float, float],
    rel: float = 0.15,
    abs_tol: float = 2.0,
) -> bool:
    sa = sorted((a[3] - a[0], a[4] - a[1], a[5] - a[2]))
    sb = sorted((b[3] - b[0], b[4] - b[1], b[5] - b[2]))
    return all(abs(x - y) <= max(abs_tol, rel * max(x, y, 1.0)) for x, y in zip(sa, sb))


def _parsed_step_for_solid(
    parsed: Dict[str, Any],
    solid_idx_0: int,
    occ_bbox: Tuple[float, float, float, float, float, float],
) -> Dict[str, Any]:
    records = list(parsed.get("solid_records") or [])
    rec = None
    if 0 <= solid_idx_0 < len(records) and _bboxes_compatible(records[solid_idx_0]["bbox"], occ_bbox):
        rec = records[solid_idx_0]
    elif records:
        for cand in records:
            if _bboxes_compatible(cand["bbox"], occ_bbox):
                rec = cand
                break
        if rec is None and 0 <= solid_idx_0 < len(records):
            rec = records[solid_idx_0]
    if rec is None:
        return parsed
    return {
        "bbox": rec["bbox"],
        "planar_bbox": parsed.get("planar_bbox") if len(records) == 1 else rec["bbox"],
        "is_cad_xy_front": parsed.get("is_cad_xy_front", False),
        "segments_3d": rec.get("segments_3d", []),
        "seg_normals_map": parsed.get("seg_normals_map", {}),
        "circles_3d": rec.get("circles_3d", []),
        "fillet_arcs_3d": parsed.get("fillet_arcs_3d", []),
        "cylinders_3d": rec.get("cylinders_3d", []),
        "solid_bboxes": rec.get("solid_bboxes", [rec["bbox"]]),
        "solid_records": [rec],
    }


def _refine_trimmed_surface_bounds(shape: Any, bounds: Tuple[float, ...]) -> Tuple[float, ...]:
    """Compute trimmed-BRep support points, not spline control-net bounds.

    OCCT AddOptimal is conservative for some trimmed spline/offset surfaces.
    In modest valid models only, six plane/shape distance queries provide
    independent source extrema. The planes lie well outside the existing
    AABB and cover its transverse range; require a full set of verified
    witness pairs and keep the conservative bounds on any failure.
    """
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.GeomAbs import GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_OffsetSurface
    from OCP.gp import gp_Dir, gp_Pln

    count = 0
    has_freeform = False
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        count += 1
        if count > 80:  # No expensive extrema loop on large/complex assemblies.
            return bounds
        surface = BRepAdaptor_Surface(TopoDS.Face(exp.Current())).GetType()
        has_freeform |= surface in (GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_OffsetSurface)
        exp.Next()
    if not has_freeform or not BRepCheck_Analyzer(shape).IsValid():
        return bounds
    spans = tuple(bounds[i+3] - bounds[i] for i in range(3))
    diag = math.hypot(*spans)
    if not math.isfinite(diag) or diag <= 0.0:
        return bounds
    tol = max(1e-6, diag * 1e-9)
    center = [(bounds[i] + bounds[i+3]) / 2.0 for i in range(3)]
    refined = list(bounds)
    for axis in range(3):
        direction = [0.0, 0.0, 0.0]
        direction[axis] = 1.0
        for high in (False, True):
            p = center.copy()
            index = axis + (3 if high else 0)
            p[axis] = bounds[index] + (diag if high else -diag)
            plane = gp_Pln(gp_Pnt(*p), gp_Dir(*direction))
            face = BRepBuilderAPI_MakeFace(plane, -2*diag, 2*diag, -2*diag, 2*diag).Face()
            dist = BRepExtrema_DistShapeShape(shape, face)
            if not dist.IsDone() or dist.NbSolution() < 1:
                return bounds
            v = dist.Value()
            w = dist.PointOnShape1(1)
            z = dist.PointOnShape2(1)
            xyz, projected = (w.X(), w.Y(), w.Z()), (z.X(), z.Y(), z.Z())
            witness = xyz[axis]
            distance_bound = p[axis] + (-v if high else v)
            if (not all(math.isfinite(x) for x in (*xyz, *projected, v))
                or abs(witness - distance_bound) > tol
                or abs(projected[axis] - p[axis]) > tol
                or any(abs(xyz[k] - projected[k]) > tol for k in range(3) if k != axis)
                or any(xyz[k] < bounds[k]-tol or xyz[k] > bounds[k+3]+tol for k in range(3))):
                return bounds
            refined[index] = witness
    if any(refined[i+3] < refined[i] for i in range(3)):
        return bounds
    return tuple(refined)


def compute_exact_bbox_pyocc(shape: Any, *, optimal: bool = False, refine_trimmed: bool = True) -> Tuple[float, float, float, float, float, float]:
    """Compute BRep bounds. Main drawing extents use tight geometry; inner
    component indexing can use the native optimal envelope without the optional
    expensive six-plane support refinement."""
    with occ_locked():
        bbox = Bnd_Box()
        if optimal:
            BRepBndLib.AddOptimal_s(shape, bbox, False, False)
        else:
            BRepBndLib.Add_s(shape, bbox)
        if bbox.IsVoid():
            if optimal:
                raise ValueError("STEP main model has no geometric bounds; cannot produce a valid drawing.")
            return (0.0, 0.0, 0.0, 100.0, 100.0, 100.0)
        cmin, cmax = bbox.CornerMin(), bbox.CornerMax()
        bounds = (
            float(cmin.X()),
            float(cmin.Y()),
            float(cmin.Z()),
            float(cmax.X()),
            float(cmax.Y()),
            float(cmax.Z()),
        )
        if optimal and refine_trimmed:
            try:
                return _refine_trimmed_surface_bounds(shape, bounds)
            except Exception:
                # Native extrema are optional; do not invent tighter limits.
                _LOG.debug("Trimmed-surface support refinement unavailable", exc_info=True)
        return bounds


def _native_occurrence_bbox(shape: Any, cache: dict) -> Tuple[float, ...]:
    """Reuse an optimal envelope only for the same native TShape and exact
    linear transform. Translation changes its coordinates, not its spans.
    The dict holds strong topology handles; IsPartner checks identity before
    reuse. Rotated/scaled or distinct topology is recalculated.
    """
    try:
        trsf = shape.Location().Transformation()
        matrix = trsf.VectorialPart()
        linear = tuple(matrix.Value(i, j) for i in (1, 2, 3) for j in (1, 2, 3))
        shift = trsf.TranslationPart()
        xyz = (shift.X(), shift.Y(), shift.Z())
        key = (shape.TShape(), linear, shape.Orientation())
        previous = cache.get(key)
        if previous and shape.IsPartner(previous[0]):
            old_xyz, old_bounds = previous[1], previous[2]
            delta = tuple(xyz[i] - old_xyz[i] for i in range(3))
            return tuple(old_bounds[i] + delta[i % 3] for i in range(6))
    except Exception:
        return compute_exact_bbox_pyocc(shape, optimal=True, refine_trimmed=False)
    bounds = compute_exact_bbox_pyocc(shape, optimal=True, refine_trimmed=False)
    cache[key] = (shape, xyz, bounds)
    return bounds


def _occ_volume_mm3(shape: Any) -> float:
    with occ_locked():
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(shape, props)
        return float(props.Mass())


def _native_occurrence_volume(shape: Any, cache: dict) -> float:
    """Same topology, orientation and exact linear transform: translation
    cannot change volume. Never group distinct geometry by rounded dimensions.
    """
    try:
        matrix = shape.Location().Transformation().VectorialPart()
        linear = tuple(matrix.Value(i, j) for i in (1, 2, 3) for j in (1, 2, 3))
        key = (shape.TShape(), linear, shape.Orientation())
        previous = cache.get(key)
        if previous and shape.IsPartner(previous[0]):
            return previous[1]
    except Exception:
        return _occ_volume_mm3(shape)
    volume = _occ_volume_mm3(shape)
    cache[key] = (shape, volume)
    return volume


def _has_valid_faces_or_solids(shape: Any) -> bool:
    with occ_locked():
        if shape is None or shape.IsNull():
            return False
        exp = TopExp_Explorer(shape, TopAbs_FACE)
        return exp.More()


def _extract_solids(main_shape: Any) -> List[Any]:
    solids: List[Any] = []
    with occ_locked():
        exp = TopExp_Explorer(main_shape, TopAbs_SOLID)
        while exp.More():
            solids.append(TopoDS.Solid(exp.Current()))
            exp.Next()
    return solids


def _native_product_labels(document: Any, solids: List[Any]) -> List[Tuple[str, Tuple[str, ...]]]:
    """Associate XCAF product definitions only with exact native occurrences.

    No file-order assumptions: repeated prototype shapes can occupy distinct
    world transforms. An ambiguous same-location duplicate is left unnamed.
    """
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TDF import TDF_Label
    from OCP.TDataStd import TDataStd_Name
    from OCP.TopLoc import TopLoc_Location
    from OCP.collections import Sequence_TDF_Label

    tool = XCAFDoc_DocumentTool.ShapeTool_s(document.Main())
    roots = Sequence_TDF_Label()
    tool.GetFreeShapes(roots)
    records: Dict[int, List[Tuple[Any, str, Tuple[str, ...]]]] = {}

    def visit(label: Any, location: Any, path: Tuple[str, ...], depth: int = 0) -> None:
        if depth > 256:
            return
        if tool.IsReference_s(label):
            referred = TDF_Label()
            if tool.GetReferredShape_s(label, referred):
                visit(referred, location * tool.GetLocation_s(label), path, depth + 1)
            return
        attrib = TDataStd_Name()
        name = attrib.Get().ToExtString().strip() if label.FindAttribute(TDataStd_Name.GetID_s(), attrib) else ""
        next_path = path + (name,) if name else path
        children = Sequence_TDF_Label()
        if tool.GetComponents_s(label, children) and children.Length():
            for idx in range(1, children.Length() + 1):
                visit(children.Value(idx), location, next_path, depth + 1)
            return
        shape = tool.GetShape_s(label)
        if shape.IsNull():
            return
        for solid in _extract_solids(shape.Moved(location)):
            records.setdefault(hash(solid), []).append((solid, name, next_path))

    for idx in range(1, roots.Length() + 1):
        visit(roots.Value(idx), TopLoc_Location(), ())
    native_buckets: Dict[int, List[Any]] = {}
    for solid in solids:
        native_buckets.setdefault(hash(solid), []).append(solid)
    labels = []
    for solid in solids:
        key = hash(solid)
        candidates = [(name, path) for other, name, path in records.get(key, ()) if solid.IsSame(other)]
        native_matches = sum(solid.IsSame(other) for other in native_buckets[key])
        labels.append(candidates[0] if len(candidates) == 1 and native_matches == 1 else ("", ()))
    return labels


def _read_native_with_product_labels(path: Path) -> Tuple[Any, List[Tuple[str, Tuple[str, ...]]]]:
    """One native transfer, keeping its exact shape order and optional XCAF labels."""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString
    reader = STEPCAFControl_Reader()
    for option in ("Color", "Layer", "Props", "GDT", "Meta", "Mat", "SHUO", "View"):
        setter = getattr(reader, f"Set{option}Mode", None)
        if setter is not None:
            setter(False)
    reader.SetNameMode(True)
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        return None, []
    document = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    if not reader.Transfer(document):
        return None, []
    shape = reader.Reader().OneShape()
    if not _has_valid_faces_or_solids(shape):
        return None, []
    try:
        labels = _native_product_labels(document, _extract_solids(shape))
    except Exception:
        _LOG.debug("Unable to associate STEP product labels; preserving native geometry without guessed identities", exc_info=True)
        labels = []
    return shape, labels


def _load_native_occ_shape(path_obj: Path) -> Tuple[Optional[Any], List[Any]]:
    """Transfer native geometry with exact product labels if available.

    External CAD never falls back to guessed text geometry. A CAF metadata/API
    failure can fall back to the original STEPControl transfer, but its source
    names then remain unverified.
    """
    if not HAS_NATIVE_PYOCC:
        return None, []
    tmp_path: Optional[Path] = None

    def read(path: Path) -> Tuple[Any, List[Any]]:
        with occ_locked():
            try:
                shape, labels = _read_native_with_product_labels(path)
                if shape is not None:
                    return shape, labels
            except Exception:
                _LOG.debug("STEP CAF metadata transfer unavailable; using native STEPControl", exc_info=True)
            reader = STEPControl_Reader()
            if reader.ReadFile(str(path)) == IFSelect_RetDone:
                reader.TransferRoots()
                shape = reader.OneShape()
                if _has_valid_faces_or_solids(shape):
                    return shape, []
        return None, []

    try:
        try:
            str(path_obj).encode("ascii")
            path_is_ascii = True
        except UnicodeEncodeError:
            path_is_ascii = False
        if path_is_ascii:
            shape, labels = read(path_obj)
            if shape is not None:
                return shape, labels

        fd, tmp_name = tempfile.mkstemp(suffix=".stp", prefix="step2dxf_occ_")
        import os
        import shutil
        os.close(fd)
        tmp_path = Path(tmp_name)
        shutil.copyfile(path_obj, tmp_path)
        return read(tmp_path)
    except Exception:
        _LOG.debug("Native STEP read/transfer exception", exc_info=True)
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
    return None, []


def _cascade_unit_is_mm() -> bool:
    if not HAS_NATIVE_PYOCC:
        return True
    try:
        from OCP.Interface import Interface_Static
        with occ_locked():
            unit = (Interface_Static.CVal_s("xstep.cascade.unit") or "MM").strip().upper()
        return unit in {"MM", "MILLI", "MILLIMETRE", "MILLIMETER", "MILLIMETRES", "MILLIMETERS"}
    except Exception:
        return True


def _estimate_raw_cartesian_extent(step_text: str) -> Optional[float]:
    xs: List[float] = []
    ys: List[float] = []
    zs: List[float] = []
    for match in _CARTESIAN_COORDS_RE.finditer(step_text or ""):
        nums = [float(v) for v in _NUM_RE.findall(match.group(1))]
        if len(nums) < 3:
            continue
        xs.append(nums[0])
        ys.append(nums[1])
        zs.append(nums[2])
        if len(xs) >= 400:
            break
    if len(xs) < 2:
        return None
    extent = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
    if extent <= 1e-9:
        return None
    return float(extent)


def _scale_topods(shape: Any, factor: float) -> Any:
    if shape is None or abs(factor - 1.0) < 1e-12:
        return shape
    with occ_locked():
        trsf = gp_Trsf()
        trsf.SetScale(gp_Pnt(0.0, 0.0, 0.0), float(factor))
        return BRepBuilderAPI_Transform(shape, trsf, True).Shape()


def _ensure_occ_shape_in_mm(shape: Any, factor: float, step_text: str) -> Any:
    """Scale a freshly-read OCC shape into millimetres only if the reader did not already convert."""
    if shape is None or abs(factor - 1.0) < 1e-9:
        return shape

    raw_extent = _estimate_raw_cartesian_extent(step_text)
    occ_bbox = compute_exact_bbox_pyocc(shape)
    occ_extent = max(occ_bbox[3] - occ_bbox[0], occ_bbox[4] - occ_bbox[1], occ_bbox[5] - occ_bbox[2])
    if raw_extent and occ_extent > 1e-9:
        ratio = occ_extent / raw_extent
        # File units * factor ≈ OCC size  →  the reader already delivered millimetres.
        if abs(ratio - factor) <= max(0.15 * abs(factor), 0.25):
            return shape
        # OCC size still matches the raw file numbers  →  we must convert.
        if abs(ratio - 1.0) <= 0.15:
            return _scale_topods(shape, factor)
        _LOG.warning(
            "OCC length scale is ambiguous (ratio=%.4f, factor=%.4f); leaving the shape unscaled to avoid double-scaling",
            ratio,
            factor,
        )
        return shape

    # No reliable raw extent: if CASCADE's target unit is already mm, do not scale again.
    if _cascade_unit_is_mm():
        return shape
    return _scale_topods(shape, factor)


def _extract_solid_names(step_text: str) -> List[str]:
    if not step_text:
        return []
    return [m.group(1).strip() for m in _MSB_NAME_RE.finditer(step_text)]


def _shape_wrapper(
    occ_shape: Any,
    path_obj: Path,
    solid_seq: int,
    bbox: Optional[Tuple[float, float, float, float, float, float]] = None,
    solid_bboxes: Optional[List[Tuple[float, float, float, float, float, float]]] = None,
    parsed_step: Optional[Dict[str, Any]] = None,
) -> dict:
    wrapper: dict = {
        "occ_shape": occ_shape,
        "path": str(path_obj),
        "solid_seq": solid_seq,
    }
    if bbox is not None:
        wrapper["bbox"] = bbox
    if solid_bboxes is not None:
        wrapper["solid_bboxes"] = solid_bboxes
    if parsed_step is not None:
        wrapper["parsed_step"] = parsed_step
    return wrapper


def _build_model_from_occ(
    path_obj: Path,
    drawing_no: str,
    part_name: str,
    material: str,
    density_kg_mm3: float,
    occ_main: Any,
    factor: float,
    step_text: str,
    source_labels: Optional[List[Tuple[str, Tuple[str, ...]]]] = None,
) -> LoadedStepModel:
    original_shape = occ_main
    occ_main = _ensure_occ_shape_in_mm(occ_main, factor, step_text)
    if not occ_main.IsSame(original_shape):
        source_labels = None
    solids = _extract_solids(occ_main)
    if not solids:
        solids = [occ_main]

    # Generated internal fixtures use their own known textual names. External
    # MANIFOLD_SOLID_BREP record order does not establish occurrence identity.
    names = _extract_solid_names(step_text) if _is_builtin_step_sample(step_text) else []
    source_labels = source_labels if source_labels and len(source_labels) == len(solids) else []
    main_bbox = compute_exact_bbox_pyocc(occ_main, optimal=True)
    # Only run pure-Python regex STEP parsing for built-in generated samples (or tiny non-cylindrical files);
    # real external CAD STEP files already have complete native OpenCASCADE B-Rep geometry.
    is_builtin_sample = _is_builtin_step_sample(step_text)
    parsed = None
    if is_builtin_sample:
        parsed = _try_parse_analytic_geometry(step_text)
    bom: List[SolidPartSpec] = []
    occurrence_bounds_cache: dict = {}
    occurrence_volume_cache: dict = {}
    for idx, solid in enumerate(solids, start=1):
        # Use the original occurrence BRep, not a conservative control-net box.
        # Keep the costly trimmed-support queries for individual detail drawings.
        # Native optimal envelopes may still be conservative on trimmed splines.
        sb = _native_occurrence_bbox(solid, occurrence_bounds_cache)
        dx = round(max(0.0, sb[3] - sb[0]), 3)
        dy = round(max(0.0, sb[4] - sb[1]), 3)
        dz = round(max(0.0, sb[5] - sb[2]), 3)
        dims = sorted([dx, dy, dz])
        volume_mm3 = max(0.0, _native_occurrence_volume(solid, occurrence_volume_cache))
        w_kg = round(volume_mm3 * density_kg_mm3, 2)
        source_name, source_path = source_labels[idx - 1] if source_labels else ("", ())
        # Preserve defined labels of the repository's generated fixtures;
        # external sources never infer names from STEP entity order.
        raw_sname = names[idx - 1] if idx - 1 < len(names) else source_name
        raw_sname = " ".join(raw_sname.split())
        if raw_sname and not raw_sname.startswith("Part_"):
            custom_label = raw_sname
        else:
            custom_label = f"零件{idx}" if len(solids) > 1 else part_name
        part_parsed = _parsed_step_for_solid(parsed, idx - 1, sb) if parsed else None
        bom.append(
            SolidPartSpec(
                seq=idx,
                code=f"{drawing_no}-{idx}",
                name=f"{custom_label} {dims[0]:g}×{dims[1]:g}×{dims[2]:g}",
                thickness=dims[0],
                width=dims[1],
                length=dims[2],
                qty=1,
                material=material,
                unit_weight_kg=w_kg,
                total_weight_kg=w_kg,
                bbox=sb,
                part_shape=_shape_wrapper(solid, path_obj, idx, bbox=sb, parsed_step=part_parsed),
                source_product_name=source_name,
                source_product_path=source_path,
            )
        )

    total_w = round(sum(item.total_weight_kg for item in bom), 2)
    return LoadedStepModel(
        file_path=str(path_obj),
        drawing_no=drawing_no,
        part_name=part_name,
        material=material,
        shape=_shape_wrapper(
            occ_main,
            path_obj,
            0,
            bbox=main_bbox,
            solid_bboxes=[item.bbox for item in bom],
            parsed_step=parsed,
        ),
        bbox_3d=main_bbox,
        bom_items=bom,
        total_weight_kg=total_w,
        solid_index=0,
    )


def load_step_model(
    file_path: str | Path,
    drawing_no: Optional[str] = None,
    part_name: Optional[str] = None,
    material: str = "45钢",
    density_kg_mm3: float = 7.85e-6,
) -> LoadedStepModel:
    """
    Load a 3D STEP (.stp / .step) file via OpenCASCADE (`STEPControl_Reader` + B-Rep topological analyzer),
    automatically extract drawing number and part name from the filename when default placeholders
    are passed, and decompose all constituent solids for BOM and sub-part detail drawings.

    Only explicitly generated internal samples may use the text bridge, including their
    special analytic CIRCLE records. External STEP must establish native geometry;
    an old/missing OCP API or an untransferable file is an explicit error.
    """
    path_obj = Path(file_path)
    if not path_obj.exists():
        raise FileNotFoundError(f"STEP 文件不存在: {path_obj}")

    stem = path_obj.stem
    is_default_dno = (drawing_no is None) or (str(drawing_no).strip() in ("", "GB-0001"))
    is_default_pname = (part_name is None) or (str(part_name).strip() in ("", "机械零件", "工程结构件"))
    if "_" in stem:
        parts = stem.split("_", 1)
        if is_default_dno:
            drawing_no = parts[0].strip() or "GB-0001"
        if is_default_pname:
            part_name = parts[1].strip() or "机械零件"
    else:
        if is_default_dno:
            drawing_no = stem
        if is_default_pname:
            part_name = stem

    drawing_no = str(drawing_no or stem)
    part_name = str(part_name or stem)

    step_text = ""
    try:
        fsize = path_obj.stat().st_size
        if HAS_NATIVE_PYOCC and fsize > 4_000_000:
            # For large real CAD STEP assemblies, read only header + tail for unit detection & metadata
            # instead of decoding tens of MB into Python strings.
            with path_obj.open("rb") as fh:
                head_b = fh.read(131072)
                fh.seek(max(0, fsize - 131072))
                tail_b = fh.read(131072)
            step_text = (head_b + b"\n" + tail_b).decode("utf-8", errors="ignore")
        else:
            from core.font_resolver import read_text_universal
            step_text = read_text_universal(path_obj)
    except Exception:
        step_text = ""

    version = occ_backend_version()
    if HAS_NATIVE_PYOCC and not _is_builtin_step_sample(step_text) and version is not None and not re.match(r"^8\.0\.(?:[1-9][0-9]*)(?:\.|$)", version):
        raise NativeGeometryError("unsupported_native_backend_version",
            f"Installed OCP {version} does not match the supported 8.0.1..8.0.x API. Refusing external text bridge fallback.")
    if HAS_NATIVE_PYOCC:
        occ_main, source_labels = _load_native_occ_shape(path_obj)
        if occ_main is not None:
            factor = parse_step_length_to_mm_factor(step_text)
            return _build_model_from_occ(
                path_obj,
                drawing_no,
                part_name,
                material,
                density_kg_mm3,
                occ_main,
                factor,
                step_text,
                source_labels=source_labels,
            )

    if not _is_builtin_step_sample(step_text):
        version = occ_backend_version()
        if not HAS_NATIVE_PYOCC:
            raise NativeGeometryError("native_backend_unavailable",
                "Native OpenCASCADE backend unavailable; install the supported cadquery-ocp version. External STEP cannot use the internal sample bridge.")
        raise NativeGeometryError("native_step_transfer_failed",
            f"Native STEP import/transfer failed (OCP {version or 'unknown'}). Check the supported OCP API and the source model; no external geometry is guessed.")
    from engine.occ_bridge import load_step_via_occ_bridge
    return load_step_via_occ_bridge(
        path_obj=path_obj,
        drawing_no=drawing_no,
        part_name=part_name,
        material=material,
        density_kg_mm3=density_kg_mm3,
    )

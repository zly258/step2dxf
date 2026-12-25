"""
STEP AP242 PMI Reader (`engine/pmi_reader.py`).

Combines:
  1. A fast, deterministic ISO-10303-21 (STEP Part 21) AP242 entity parser
     supporting multi-line entities, comments, reference resolution, GD&T
     tolerances, dimensional size & plus/minus tolerances, datum features,
     and surface texture representations.
  2. An optional OpenCASCADE XCAF (`XCAFDoc_DimTolTool`) hook when `OCP` or
     `OCC` is installed, gracefully falling back to the STEP text parser
     without ever crashing.
  3. Orthographic projection and view filtering (`map_pmi_to_2d_view`) onto
     `FRONT`, `TOP`, and `LEFT` 2D drawing views.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union


@dataclass
class PmiAnnotation:
    """Normalized representation of a STEP AP242 PMI annotation."""

    pmi_type: str  # "GD&T" | "SIZE_TOL" | "DATUM" | "ROUGHNESS"
    symbol: str
    value_text: str
    datum_refs: List[str] = field(default_factory=list)
    target_view_hint: str = "FRONT"
    position_3d: Optional[Tuple[float, float, float]] = None


# Mapping from ISO-10303-21 GD&T entity keywords to normalized symbols
_GDT_ENTITY_SYMBOLS: Dict[str, str] = {
    "FLATNESS_TOLERANCE": "FLATNESS",
    "PERPENDICULARITY_TOLERANCE": "PERPENDICULARITY",
    "POSITION_TOLERANCE": "POSITION",
    "CONCENTRICITY_TOLERANCE": "CONCENTRICITY",
    "COAXIALITY_TOLERANCE": "CONCENTRICITY",
    "PARALLELISM_TOLERANCE": "PARALLELISM",
    "CYLINDRICITY_TOLERANCE": "CYLINDRICITY",
    "ROUNDNESS_TOLERANCE": "CIRCULARITY",
    "CIRCULARITY_TOLERANCE": "CIRCULARITY",
    "STRAIGHTNESS_TOLERANCE": "STRAIGHTNESS",
    "CIRCULAR_RUNOUT_TOLERANCE": "RUNOUT",
    "TOTAL_RUNOUT_TOLERANCE": "TOTAL_RUNOUT",
    "SYMMETRY_TOLERANCE": "SYMMETRY",
    "SURFACE_PROFILE_TOLERANCE": "PROFILE_SURFACE",
    "LINE_PROFILE_TOLERANCE": "PROFILE_LINE",
    "ANGULARITY_TOLERANCE": "ANGULARITY",
    "GEOMETRIC_TOLERANCE": "GDT",
}

_GDT_WITH_DATUM_REF_KEYWORD = "GEOMETRIC_TOLERANCE_WITH_DATUM_REFERENCE"
_STEP_REF_RE = re.compile(r"#(\d+)")
_STEP_STR_RE = re.compile(r"'((?:[^']|'')*)'")
_STEP_NUM_RE = re.compile(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)


def _strip_step_comments(text: str) -> str:
    return _BLOCK_COMMENT_RE.sub("", text)


def _split_step_statements(data_section: str) -> List[str]:
    """
    Split ISO-10303-21 DATA section into individual `;`-terminated statements,
    handling multi-line entities and ignoring `;` inside single-quoted strings.
    """
    statements: List[str] = []
    buf: List[str] = []
    in_str = False
    i = 0
    n = len(data_section)
    while i < n:
        ch = data_section[i]
        if ch == "'":
            if in_str and i + 1 < n and data_section[i + 1] == "'":
                buf.append("''")
                i += 2
                continue
            in_str = not in_str
            buf.append(ch)
        elif ch == ";" and not in_str:
            stmt = "".join(buf).strip()
            if stmt:
                statements.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    return statements


def _parse_step_entities(step_text: str) -> Dict[int, Tuple[str, str]]:
    """
    Parse `#id = ENTITY_NAME(args);` and complex `#id = ( TYPE1(...) TYPE2(...) );`
    instances into `{entity_id: (primary_type, raw_body)}`.
    """
    cleaned = _strip_step_comments(step_text)
    upper_cleaned = cleaned.upper()
    data_idx = upper_cleaned.find("DATA;")
    if data_idx >= 0:
        body = cleaned[data_idx + 5 :]
        end_idx = body.upper().find("ENDSEC;")
        if end_idx >= 0:
            body = body[:end_idx]
    else:
        body = cleaned

    entities: Dict[int, Tuple[str, str]] = {}
    for stmt in _split_step_statements(body):
        m = re.match(r"^#(\d+)\s*=\s*(.+)$", stmt, re.DOTALL)
        if not m:
            continue
        eid = int(m.group(1))
        rhs = m.group(2).strip()
        if rhs.startswith("("):
            # Complex entity instance: extract all uppercase entity type tokens
            types = re.findall(r"([A-Z][A-Z0-9_]*)\s*\(", rhs.upper())
            primary = "COMPLEX"
            for t in types:
                if t in _GDT_ENTITY_SYMBOLS and t != "GEOMETRIC_TOLERANCE":
                    primary = t
                    break
            if primary == "COMPLEX" and types:
                primary = types[0]
            entities[eid] = (primary, rhs)
        else:
            m_ent = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)$", rhs, re.DOTALL)
            if m_ent:
                entities[eid] = (m_ent.group(1).upper(), m_ent.group(2).strip())
    return entities


def _extract_strings(raw: str) -> List[str]:
    return [s.replace("''", "'").strip() for s in _STEP_STR_RE.findall(raw)]


def _extract_refs(raw: str) -> List[int]:
    return [int(r) for r in _STEP_REF_RE.findall(raw)]


def _extract_measure_value(raw: str, entities: Dict[int, Tuple[str, str]], depth: int = 0) -> Optional[str]:
    """Recursively resolve numeric measure value from STEP measure entities."""
    if depth > 4:
        return None

    # Direct typed measure like LENGTH_MEASURE(0.05) or PLANE_ANGLE_MEASURE(0.5)
    m_typed = re.search(
        r"(?:LENGTH_MEASURE|PLANE_ANGLE_MEASURE|POSITIVE_LENGTH_MEASURE|MEASURE_VALUE)\s*\(\s*([-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?)\s*\)",
        raw,
        re.IGNORECASE,
    )
    if m_typed:
        return m_typed.group(1)

    for ref_id in _extract_refs(raw):
        target = entities.get(ref_id)
        if not target:
            continue
        t_type, t_body = target
        if any(k in t_type for k in ("MEASURE", "TOLERANCE_VALUE", "VALUE_REPRESENTATION")):
            val = _extract_measure_value(t_body, entities, depth + 1)
            if val is not None:
                return val
            nums = _STEP_NUM_RE.findall(_STEP_STR_RE.sub("", _STEP_REF_RE.sub("", t_body)))
            if nums:
                return nums[0]

    # Fallback: bare number outside strings and #refs
    stripped = _STEP_STR_RE.sub("", _STEP_REF_RE.sub("", raw))
    nums = _STEP_NUM_RE.findall(stripped)
    if nums:
        return nums[0]
    return None


def _extract_datum_refs(raw: str, entities: Dict[int, Tuple[str, str]], depth: int = 0) -> List[str]:
    """Resolve datum letters (e.g., `['A', 'B']`) referenced by a GD&T entity."""
    if depth > 5:
        return []
    found: List[str] = []

    def _add(label: str) -> None:
        lbl = label.strip().upper()
        if lbl and lbl not in found:
            found.append(lbl)

    for ref_id in _extract_refs(raw):
        target = entities.get(ref_id)
        if not target:
            continue
        t_type, t_body = target
        if t_type in ("DATUM", "DATUM_FEATURE"):
            strs = [s for s in _extract_strings(t_body) if s]
            # Pick short datum identifier (e.g. 'A', 'B', 'C') if present
            letter = None
            for s in reversed(strs):
                if re.fullmatch(r"[A-Za-z]{1,2}", s):
                    letter = s.upper()
                    break
            if letter:
                _add(letter)
            elif strs:
                m_lbl = re.search(r"\b([A-Z])\b", strs[0].upper())
                _add(m_lbl.group(1) if m_lbl else strs[0])
        elif any(k in t_type for k in ("DATUM_REFERENCE", "DATUM_SYSTEM")):
            for sub in _extract_datum_refs(t_body, entities, depth + 1):
                _add(sub)
    return found


def _extract_position_3d(raw: str, entities: Dict[int, Tuple[str, str]], depth: int = 0) -> Optional[Tuple[float, float, float]]:
    """Resolve an associated 3D CARTESIAN_POINT `(x, y, z)` if referenced."""
    if depth > 4:
        return None
    for ref_id in _extract_refs(raw):
        target = entities.get(ref_id)
        if not target:
            continue
        t_type, t_body = target
        if t_type == "CARTESIAN_POINT":
            m_pt = re.search(r"\(\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*\)", t_body)
            if m_pt:
                return (float(m_pt.group(1)), float(m_pt.group(2)), float(m_pt.group(3)))
        elif t_type in ("AXIS2_PLACEMENT_3D", "ANNOTATION_OCCURRENCE", "DRAUGHTING_CALLOUT", "SHAPE_ASPECT"):
            pt = _extract_position_3d(t_body, entities, depth + 1)
            if pt is not None:
                return pt
    return None


def _infer_view_hint(raw: str, strings: Sequence[str]) -> str:
    """Infer target 2D view hint (`FRONT`, `TOP`, `LEFT`) from strings if explicitly present."""
    combined = " ".join(strings).upper()
    if re.search(r"\bFRONT\b", combined):
        return "FRONT"
    if re.search(r"\bTOP\b", combined):
        return "TOP"
    if re.search(r"\bLEFT\b", combined):
        return "LEFT"
    if re.search(r"\bPLAN\b", combined):
        return "TOP"
    if re.search(r"\bSIDE\b", combined):
        return "LEFT"
    return "FRONT"


def _parse_pmi_from_step_text(step_text: str) -> List[PmiAnnotation]:
    """Deterministic ISO-10303-21 AP242 PMI parser."""
    entities = _parse_step_entities(step_text)
    annotations: List[PmiAnnotation] = []
    consumed_dim_size_ids: set[int] = set()

    # Pass 1: PLUS_MINUS_TOLERANCE (may wrap a DIMENSIONAL_SIZE)
    for eid, (etype, body) in sorted(entities.items()):
        if etype != "PLUS_MINUS_TOLERANCE":
            continue
        refs = _extract_refs(body)
        tol_text = ""
        dim_label = ""
        pos_3d = _extract_position_3d(body, entities)
        for ref_id in refs:
            target = entities.get(ref_id)
            if not target:
                continue
            t_type, t_body = target
            if t_type == "TOLERANCE_VALUE":
                # Extract lower and upper bounds
                bounds: List[str] = []
                for sub_ref in _extract_refs(t_body):
                    val = _extract_measure_value(f"#{sub_ref}", entities)
                    if val is not None:
                        bounds.append(val)
                if not bounds:
                    stripped = _STEP_STR_RE.sub("", _STEP_REF_RE.sub("", t_body))
                    bounds = _STEP_NUM_RE.findall(stripped)
                if len(bounds) >= 2:
                    lo, hi = float(bounds[0]), float(bounds[1])
                    if abs(abs(lo) - abs(hi)) <= 1e-9 and lo < 0 < hi:
                        tol_text = f"±{abs(hi):g}"
                    else:
                        tol_text = f"{hi:+g}/{lo:+g}"
                elif len(bounds) == 1:
                    tol_text = f"±{abs(float(bounds[0])):g}"
            elif t_type == "DIMENSIONAL_SIZE":
                consumed_dim_size_ids.add(ref_id)
                d_strs = [s for s in _extract_strings(t_body) if s]
                if d_strs:
                    dim_label = d_strs[0]
                if pos_3d is None:
                    pos_3d = _extract_position_3d(t_body, entities)

        if not tol_text:
            val = _extract_measure_value(body, entities)
            tol_text = f"±{val}" if val else "±0.1"
        value_text = f"{dim_label} {tol_text}".strip() if dim_label else tol_text
        annotations.append(
            PmiAnnotation(
                pmi_type="SIZE_TOL",
                symbol="±",
                value_text=value_text,
                datum_refs=[],
                target_view_hint=_infer_view_hint(body, _extract_strings(body)),
                position_3d=pos_3d,
            )
        )

    # Pass 2: GD&T, DIMENSIONAL_SIZE, DATUM_FEATURE, SURFACE_TEXTURE_REPRESENTATION
    for eid, (etype, body) in sorted(entities.items()):
        if etype in _GDT_ENTITY_SYMBOLS:
            symbol = _GDT_ENTITY_SYMBOLS[etype]
            strs = [s for s in _extract_strings(body) if s]
            # If generic GEOMETRIC_TOLERANCE, see if name hints a specific GD&T symbol
            if symbol == "GDT" and strs:
                upper_name = strs[0].upper()
                for k_name, sym in _GDT_ENTITY_SYMBOLS.items():
                    base = k_name.replace("_TOLERANCE", "")
                    if base in upper_name:
                        symbol = sym
                        break

            val = _extract_measure_value(body, entities)
            value_text = val if val is not None else (strs[0] if strs else "")
            datum_refs = _extract_datum_refs(body, entities)
            pos_3d = _extract_position_3d(body, entities)
            annotations.append(
                PmiAnnotation(
                    pmi_type="GD&T",
                    symbol=symbol,
                    value_text=value_text,
                    datum_refs=datum_refs,
                    target_view_hint=_infer_view_hint(body, strs),
                    position_3d=pos_3d,
                )
            )

        elif etype == "DIMENSIONAL_SIZE":
            if eid in consumed_dim_size_ids:
                continue
            strs = [s for s in _extract_strings(body) if s]
            val = _extract_measure_value(body, entities)
            value_text = strs[0] if strs else (val or "")
            if val and val not in value_text:
                value_text = f"{value_text} {val}".strip()
            annotations.append(
                PmiAnnotation(
                    pmi_type="SIZE_TOL",
                    symbol="SIZE",
                    value_text=value_text,
                    datum_refs=[],
                    target_view_hint=_infer_view_hint(body, strs),
                    position_3d=_extract_position_3d(body, entities),
                )
            )

        elif etype == "DATUM_FEATURE":
            strs = [s for s in _extract_strings(body) if s]
            datum_letter = ""
            for s in strs:
                if re.fullmatch(r"[A-Za-z]{1,2}", s):
                    datum_letter = s.upper()
                    break
            if not datum_letter and strs:
                m_lbl = re.search(r"\b(?:DATUM\s*)?([A-Z])\b", strs[0].upper())
                datum_letter = m_lbl.group(1) if m_lbl else strs[0]
            datum_letter = datum_letter or "A"
            annotations.append(
                PmiAnnotation(
                    pmi_type="DATUM",
                    symbol="DATUM",
                    value_text=datum_letter,
                    datum_refs=[datum_letter],
                    target_view_hint=_infer_view_hint(body, strs),
                    position_3d=_extract_position_3d(body, entities),
                )
            )

        elif etype == "SURFACE_TEXTURE_REPRESENTATION":
            strs = [s for s in _extract_strings(body) if s]
            # Also look inside referenced representation items for Ra/Rz values
            item_texts: List[str] = list(strs)
            for ref_id in _extract_refs(body):
                target = entities.get(ref_id)
                if target:
                    item_texts.extend(s for s in _extract_strings(target[1]) if s)
            roughness_text = ""
            for t in item_texts:
                if re.search(r"\bR[azq]\s*[\d.]+", t, re.IGNORECASE):
                    roughness_text = t
                    break
            if not roughness_text:
                val = _extract_measure_value(body, entities)
                if val:
                    roughness_text = f"Ra {val}"
                elif item_texts:
                    roughness_text = item_texts[0]
                else:
                    roughness_text = "Ra 3.2"
            annotations.append(
                PmiAnnotation(
                    pmi_type="ROUGHNESS",
                    symbol="Ra",
                    value_text=roughness_text,
                    datum_refs=[],
                    target_view_hint=_infer_view_hint(body, item_texts),
                    position_3d=_extract_position_3d(body, entities),
                )
            )

    return annotations


def _try_extract_xcaf_pmi(step_path: Path) -> List[PmiAnnotation]:
    """
    Optional OpenCASCADE XCAF (`XCAFDoc_DimTolTool`) PMI extraction hook.
    Gracefully returns `[]` if `OCP`/`OCC` XCAF is absent or the file cannot
    be loaded into an XCAF document.
    """
    try:
        try:
            from OCP.STEPCAFControl import STEPCAFControl_Reader
            from OCP.TDocStd import TDocStd_Document
            from OCP.TCollection import TCollection_ExtendedString
            from OCP.XCAFDoc import XCAFDoc_DocumentTool
            from OCP.TDF import TDF_LabelSequence
            from OCP.IFSelect import IFSelect_RetDone
        except ImportError:
            from OCC.Core.STEPCAFControl import STEPCAFControl_Reader  # type: ignore[no-redef]
            from OCC.Core.TDocStd import TDocStd_Document  # type: ignore[no-redef]
            from OCC.Core.TCollection import TCollection_ExtendedString  # type: ignore[no-redef]
            from OCC.Core.XCAFDoc import XCAFDoc_DocumentTool  # type: ignore[no-redef]
            from OCC.Core.TDF import TDF_LabelSequence  # type: ignore[no-redef]
            from OCC.Core.IFSelect import IFSelect_RetDone  # type: ignore[no-redef]

        doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
        reader = STEPCAFControl_Reader()
        reader.SetGDTMode(True)
        status = reader.ReadFile(str(step_path))
        if status != IFSelect_RetDone:
            return []
        if not reader.Transfer(doc):
            return []

        dim_tol_tool = XCAFDoc_DocumentTool.DimTolTool_s(doc.Main())
        results: List[PmiAnnotation] = []

        # Collect GD&T labels
        gdt_labels = TDF_LabelSequence()
        dim_tol_tool.GetGeomToleranceLabels(gdt_labels)
        for idx in range(1, gdt_labels.Length() + 1):
            lbl = gdt_labels.Value(idx)
            results.append(
                PmiAnnotation(
                    pmi_type="GD&T",
                    symbol="GDT",
                    value_text=str(lbl.Tag()),
                    datum_refs=[],
                    target_view_hint="FRONT",
                    position_3d=None,
                )
            )

        # Collect Datum labels
        datum_labels = TDF_LabelSequence()
        dim_tol_tool.GetDatumLabels(datum_labels)
        for idx in range(1, datum_labels.Length() + 1):
            lbl = datum_labels.Value(idx)
            results.append(
                PmiAnnotation(
                    pmi_type="DATUM",
                    symbol="DATUM",
                    value_text=str(lbl.Tag()),
                    datum_refs=[],
                    target_view_hint="FRONT",
                    position_3d=None,
                )
            )

        return results
    except Exception:
        return []


def extract_step_pmi(
    step_path: Union[str, Path],
    use_occt: bool = True,
) -> List[PmiAnnotation]:
    """
    Extract AP242 PMI annotations from a STEP file.

    Runs the deterministic ISO-10303-21 entity parser first, then optionally
    augments with OCCT `XCAFDoc_DimTolTool` when available (gracefully falling
    back without crashing if XCAF is unavailable or the file has no XCAF GDT).
    """
    path = Path(step_path)
    if not path.is_file():
        raise FileNotFoundError(f"STEP file not found: {path}")

    step_text = path.read_text(encoding="utf-8", errors="ignore")
    parsed = _parse_pmi_from_step_text(step_text)

    if use_occt:
        xcaf_items = _try_extract_xcaf_pmi(path)
        if xcaf_items and not parsed:
            parsed.extend(xcaf_items)
        elif xcaf_items:
            existing_sigs = {(p.pmi_type, p.symbol, p.value_text) for p in parsed}
            for item in xcaf_items:
                sig = (item.pmi_type, item.symbol, item.value_text)
                if sig not in existing_sigs:
                    # Only append if XCAF provides a non-generic annotation
                    if item.symbol != "GDT" or item.pmi_type not in {p.pmi_type for p in parsed}:
                        parsed.append(item)
                        existing_sigs.add(sig)

    return parsed


def _project_point_3d_to_view(
    pt: Optional[Tuple[float, float, float]],
    view_name: str,
) -> Optional[Tuple[float, float]]:
    if pt is None:
        return None
    x, y, z = float(pt[0]), float(pt[1]), float(pt[2])
    v = view_name.upper()
    if v == "FRONT":
        return (x, z)
    if v == "TOP":
        return (x, y)
    if v == "LEFT":
        return (y, z)
    return (x, z)


def map_pmi_to_2d_view(
    pmi_list: Sequence[PmiAnnotation],
    view_name: str,
) -> List[Dict[str, Any]]:
    """
    Filter and project `PmiAnnotation` items onto a target 2D orthographic view
    (`"FRONT"`, `"TOP"`, or `"LEFT"`).

    Items whose `target_view_hint` matches `view_name` (case-insensitive) or is
    `"AUTO"` / `"ALL"` / `""` are included with their projected `pos_2d`.
    """
    v_norm = str(view_name or "FRONT").strip().upper()
    if v_norm not in ("FRONT", "TOP", "LEFT"):
        raise ValueError(f"Unsupported view_name '{view_name}'; expected FRONT, TOP, or LEFT")

    mapped: List[Dict[str, Any]] = []
    for item in pmi_list:
        hint = str(item.target_view_hint or "").strip().upper()
        if hint in ("", "AUTO", "ALL", v_norm):
            mapped.append(
                {
                    "annotation": item,
                    "pmi_type": item.pmi_type,
                    "symbol": item.symbol,
                    "value_text": item.value_text,
                    "datum_refs": list(item.datum_refs),
                    "view_name": v_norm,
                    "pos_2d": _project_point_3d_to_view(item.position_3d, v_norm),
                }
            )
    return mapped

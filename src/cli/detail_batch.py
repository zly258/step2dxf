"""Bounded, identity-checked export of original STEP BOM occurrences."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

from core.result_json import result_to_json_dict
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_reader import load_step_model, get_occ_shape, occ_backend_version

_MAX_SELECTION = 100_000
MAX_DETAIL_LIMIT = 100
DEFAULT_DETAIL_LIMIT = 20


def source_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_part_seqs(spec: str) -> list[int]:
    """Positive IDs and ascending inclusive ranges, deduplicated in input order."""
    if not spec or len(spec) > 20_000:
        raise ValueError("Provide a nonempty list of positive original BOM IDs")
    ids: dict[int, None] = {}
    expanded_count = 0
    for token in spec.split(","):
        match = re.fullmatch(r"\s*([0-9]{1,9})\s*(?:-\s*([0-9]{1,9})\s*)?", token)
        if match is None:
            raise ValueError(f"Invalid BOM selection token: {token!r}")
        lo = int(match.group(1))
        hi = int(match.group(2) or lo)
        if lo <= 0 or hi < lo or hi - lo + 1 > _MAX_SELECTION:
            raise ValueError("BOM IDs must be positive and ascending ranges must be bounded")
        expanded_count += hi - lo + 1
        if expanded_count > _MAX_SELECTION:
            raise ValueError("Too many requested BOM IDs")
        for seq in range(lo, hi + 1):
            ids[seq] = None
        if len(ids) > _MAX_SELECTION:
            raise ValueError("Too many requested BOM IDs")
    return list(ids)


def occurrence_signature(model: Any) -> str:
    """Bind original occurrence ordering and source envelopes to the native API."""
    # A source rename has no bearing on occurrence order.
    data = [occ_backend_version(), [[int(it.seq), [round(float(v), 6) for v in it.bbox]]
                                    for it in model.bom_items]]
    return hashlib.sha256(json.dumps(data, separators=(",", ":")).encode()).hexdigest()


def geometry_backend(model: Any) -> dict[str, Any]:
    occ = get_occ_shape(model.shape)
    if occ is None:
        return {"geometry_backend": "internal_sample_bridge", "native_backend_version": occ_backend_version(),
                "source_topology_valid": None, "engineering_status": "reference_internal_sample"}
    from OCP.BRepCheck import BRepCheck_Analyzer
    try:
        valid = bool(BRepCheck_Analyzer(occ).IsValid())
    except Exception:
        valid = None
    return {"geometry_backend": "native_brep", "native_backend_version": occ_backend_version(),
            "source_topology_valid": valid, "engineering_status": "requires_engineering_review" if valid else "reference_only",
            "internal_sample_analytic_records": bool(isinstance(model.shape, dict) and model.shape.get("parsed_step"))}


def missing_part_seqs(payload: dict[str, Any], sha: str, original_ids: set[int],
                      signature: str) -> list[int]:
    """A stale or custom BOM manifest must not choose unrelated geometry."""
    if not isinstance(payload, dict):
        raise ValueError("Overview JSON must be an object")
    if (payload.get("status") != "ok" or payload.get("command") != "convert"
            or payload.get("source_sha256") != sha or payload.get("original_bom") is not True
            or payload.get("geometry_backend") != "native_brep" or payload.get("original_occurrence_signature") != signature
            or payload.get("selected_part_seq") is not None or not payload.get("is_assembly")):
        raise ValueError("Overview must be a successful original-BOM conversion JSON for the same STEP SHA256; regenerate it if needed")
    primary = payload.get("primary_drawing") or {}
    coverage = primary.get("bom_annotation_coverage")
    if not isinstance(coverage, dict):
        raise ValueError("Overview JSON has no BOM annotation coverage")
    annotated = coverage.get("annotated_item_ids")
    missing = coverage.get("unannotated_item_ids")
    if not isinstance(annotated, list) or not isinstance(missing, list):
        raise ValueError("Overview has invalid BOM coverage lists")
    ids = annotated + missing
    if (any(type(i) is not int or i <= 0 for i in ids)
            or len(ids) != len(set(ids)) or set(ids) != original_ids
            or coverage.get("total_bom_items") != len(original_ids)
            or coverage.get("annotated_bom_items") != len(annotated)):
        raise ValueError("Overview coverage does not partition the current original BOM occurrences")
    return missing


def _write_manifest(path: Path, payload: dict[str, Any]) -> None:
    # Replace only the manifest created for this run; a crash retains last checkpoint.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as fp:
        tmp = Path(fp.name)
        json.dump(payload, fp, ensure_ascii=False, indent=2)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def _publish_artifact(src: Path, target: Path) -> None:
    """Never replace a user's existing drawing; isolate incomplete outputs."""
    created = False
    try:
        with src.open("rb") as rf, target.open("xb") as wf:
            created = True
            shutil.copyfileobj(rf, wf)
    except BaseException:
        if created:
            target.unlink(missing_ok=True)
        raise


def run_detail_batch(path: Path, cfg: Any, *, part_seqs: str | None,
                     missing_from: Path | None, offset: int, limit: int, out_dir: Path,
                     manifest_path: Path | None = None, include_dimensions: bool = True,
                     export_png: bool = False, export_color_pdf: bool = False,
                     export_bw_pdf: bool = False, force: bool = False) -> tuple[dict[str, Any], int]:
    if bool(part_seqs is not None) == bool(missing_from is not None):
        raise ValueError("Select either --part-seqs or --missing-from")
    if not path.is_file() or cfg.custom_bom_json_path or cfg.custom_bom_rows:
        raise ValueError("Detail batches require one STEP file and its original BOM, without overrides")
    if offset < 0 or not 1 <= limit <= MAX_DETAIL_LIMIT:
        raise ValueError(f"--detail-offset must be nonnegative and --detail-limit between 1 and {MAX_DETAIL_LIMIT}")
    sha = source_sha256(path)
    # Load original geometry only once; selected details need no global HLR or feature recognition.
    model = load_step_model(path, material=cfg.material_name, density_kg_mm3=cfg.steel_density_kg_mm3)
    if source_sha256(path) != sha:
        raise ValueError("STEP changed while being read")
    backend = geometry_backend(model)
    if backend["geometry_backend"] != "native_brep":
        raise ValueError("Selected original BOM details require native STEP geometry")
    signature = occurrence_signature(model)
    original = {it.seq: it for it in model.bom_items}
    if not model.is_assembly:
        raise ValueError("Selected detail batch needs a multi-occurrence STEP assembly")
    if missing_from is not None:
        overview = json.loads(missing_from.read_text(encoding="utf-8"))
        selected = missing_part_seqs(overview, sha, set(original), signature)
    else:
        selected = parse_part_seqs(part_seqs or "")
    if offset > len(selected) or (offset and offset == len(selected)):
        raise ValueError("Detail offset is beyond the requested selection")
    page = selected[offset:offset + limit]
    next_offset = offset + len(page) if offset + len(page) < len(selected) else None
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = manifest_path or out_dir / f"{path.stem}_details_{offset}_{sha[:8]}.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation protects previously issued result manifests.
    with manifest_path.open("x", encoding="utf-8") as fp:
        fp.write("{}")
    report: dict[str, Any] = {
        "status": "running", "command": "detail_batch", "source_file": str(path),
        "source_sha256": sha, "original_bom": True, "original_occurrence_count": len(original),
        "original_occurrence_signature": signature, **backend,
        "selection": "missing_overview_callouts" if missing_from else "explicit",
        "requested_occurrence_ids": selected, "detail_offset": offset, "detail_limit": limit,
        "page_occurrence_ids": page, "next_offset": next_offset,
        "remaining_after_page": len(selected) - offset - len(page),
        "manifest_file": str(manifest_path), "items": [],
        "engineering_metadata_note": "Exported occurrence detail does not certify manufacturing dimensions or complete assembly callouts.",
    }
    _write_manifest(manifest_path, report)
    # Explicit batch output only. Do not copy these artifacts into project workspaces,
    # or silently overwrite unrelated files from a prior run.
    cfg.use_project_workspace = False
    cfg.enable_hlr_cache = False  # no stale source/occurrence geometry in a fresh bounded batch
    cfg.export_png_on_convert = False
    cfg.export_pdf_on_convert = False
    pipeline = StepToDxfPipeline(cfg)
    for seq in page:
        entry: dict[str, Any] = {"source_part_seq": seq, "status": "failed"}
        part = original.get(seq)
        published: list[Path] = []
        try:
            if part is None or get_occ_shape(part.part_shape) is None:
                raise ValueError(f"Original geometry for BOM seq={seq} is unavailable")
            entry["source_part_code"] = part.code
            label = f"{path.stem}_part_{seq}"
            with tempfile.TemporaryDirectory(prefix=".detail-stage-", dir=out_dir) as stage:
                stage_path = Path(stage)
                temp_dxf = stage_path / f"{label}.dxf"
                temp_png = stage_path / f"{label}_preview.png" if export_png else None
                expected_names = [temp_dxf.name]
                if temp_png:
                    expected_names.append(temp_png.name)
                if export_color_pdf:
                    expected_names.append(f"{label}_color.pdf")
                if export_bw_pdf:
                    expected_names.append(f"{label}_bw.pdf")
                if any((out_dir / name).exists() for name in expected_names):
                    raise FileExistsError("Detail output already exists; use a new output directory or a different page")
                result = pipeline.convert_single_subpart(
                    model, seq, output_dxf_path=temp_dxf, output_preview_png=temp_png,
                    include_dimensions=include_dimensions, force_recalculate_hlr=force,
                    export_color_pdf=export_color_pdf, export_bw_pdf=export_bw_pdf,
                )
                if result.model.solid_index != seq or len(result.model.bom_items) != 1:
                    raise RuntimeError("Selected occurrence identity was not preserved")
                drawing = result_to_json_dict(result)
                drawing.update(geometry_backend(result.model))
                outputs = {}
                for name in expected_names:
                    src = stage_path / name
                    if not src.is_file() or src.stat().st_size == 0:
                        raise RuntimeError(f"Expected artifact missing: {name}")
                    dest = out_dir / name
                    _publish_artifact(src, dest)
                    published.append(dest)
                    outputs[name] = str(dest)
                for key in ("dxf_file", "preview_png", "color_pdf_file", "bw_pdf_file"):
                    if drawing.get(key):
                        drawing[key] = outputs[Path(drawing[key]).name]
                entry.update(status="ok", drawing=drawing, files=list(outputs.values()))
        except Exception as exc:
            # Only remove newly created files belonging to this failed occurrence.
            for dest in published:
                dest.unlink(missing_ok=True)
            entry["error"] = f"{type(exc).__name__}: {exc}"
        report["items"].append(entry)
        _write_manifest(manifest_path, report)
    report["generated_count"] = sum(item["status"] == "ok" for item in report["items"])
    report["failed_count"] = len(page) - report["generated_count"]
    report["status"] = "partial" if report["failed_count"] else "ok"
    _write_manifest(manifest_path, report)
    return report, 1 if report["failed_count"] else 0

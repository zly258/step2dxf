"""
Per-File & Project-Level Engineering Workspace Manager (`core/project_workspace.py`).

Implements the industrial `projects/` directory hierarchy:
  projects/
  ├── _project_templates/                 # Shared project-level templates, symbols & BOM presets
  │   ├── frames/                         # Standard & custom DXF frame templates (*.dxf)
  │   ├── symbols/                        # Standard & custom DXF symbol block templates (*.dxf)
  │   ├── bom_presets/                    # BOM schema & sample BOM import JSON files
  │   └── project_settings.json           # Project-wide default drawing standard & settings
  │
  └── <model_stem>_<pathhash>/            # Isolated workspace folder (legacy <model_stem>/ is reused when it matches)
      ├── source/                         # Copy of the input STEP file (<model_stem>.stp)
      ├── cache_hlr/                      # Model-specific HLR cache (FRONT.json, TOP.json, ISO.json, ...)
      ├── config/                         # Model-specific configuration & annotations
      │   ├── drawing_config.json         # Per-drawing frame, standard, scale & layer config
      │   ├── manual_annotations.json     # Persisted manual dimension drag offsets & user-added dimensions/symbols
      │   └── bom_items.json              # Persisted BOM / Material Table rows (editable & JSON-importable)
      ├── frames/                         # Model-specific frame template overrides
      ├── symbols/                        # Model-specific DXF symbol block overrides
      └── exports/                        # All generated outputs for this model
          ├── dxf/                        # Generated Assembly & Sub-Part DXF files
          ├── pdf/                        # Generated Vector PDF files (<stem>_color.pdf, <stem>_bw.pdf)
          └── previews/                   # Generated high-DPI PNG preview images
"""

from dataclasses import asdict, dataclass
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.app_paths import FRAMES_TEMPLATES_DIR, PROJECTS_DIR, SYMBOLS_TEMPLATES_DIR, resolve_app_resource
from core.models import SolidPartSpec
from core.source_identity import source_sha256


@dataclass
class ModelWorkspacePaths:
    projects_root: Path
    shared_templates_dir: Path
    shared_frames_dir: Path
    shared_symbols_dir: Path
    shared_bom_presets_dir: Path
    model_stem: str
    model_dir: Path
    source_dir: Path
    cache_hlr_dir: Path
    config_dir: Path
    frames_dir: Path
    symbols_dir: Path
    exports_dir: Path
    exports_dxf_dir: Path
    exports_pdf_dir: Path
    exports_previews_dir: Path

    @property
    def drawing_config_json(self) -> Path:
        return self.config_dir / "drawing_config.json"

    @property
    def manual_annotations_json(self) -> Path:
        return self.config_dir / "manual_annotations.json"

    @property
    def bom_items_json(self) -> Path:
        return self.config_dir / "bom_items.json"

    @property
    def primary_dxf_path(self) -> Path:
        return self.exports_dxf_dir / f"{self.model_stem}.dxf"

    @property
    def primary_preview_png(self) -> Path:
        return self.exports_previews_dir / f"{self.model_stem}_preview.png"

    @property
    def color_pdf_path(self) -> Path:
        return self.exports_pdf_dir / f"{self.model_stem}_color.pdf"

    @property
    def bw_pdf_path(self) -> Path:
        return self.exports_pdf_dir / f"{self.model_stem}_bw.pdf"


def resolve_projects_root(projects_root: str | Path | None = None) -> Path:
    """Resolve the projects workspace root.

    The portable default ``projects`` (and ``projects/...``) is always under APP_ROOT.
    Absolute paths are unchanged. Other relative paths are treated as user-provided
    and resolved against the current working directory.
    """
    if projects_root is None or (isinstance(projects_root, str) and not str(projects_root).strip()):
        return PROJECTS_DIR
    p = Path(projects_root)
    if p.is_absolute():
        return p.resolve()
    posix = p.as_posix()
    if posix == "projects" or posix.startswith("projects/"):
        return resolve_app_resource(p)
    return p.resolve()



def copy_missing_template_files(seed_dir: str | Path, dest_dir: str | Path) -> list[Path]:
    """Copy `*.dxf` files from the built-in seed into dest when the dest file is missing.

    Existing files (including user-modified copies) are left untouched. This does not
    generate a second independent builtin set.
    """
    src_root = Path(seed_dir)
    dst_root = Path(dest_dir)
    dst_root.mkdir(parents=True, exist_ok=True)
    copied: list[Path] = []
    if not src_root.exists():
        return copied
    for src in sorted(src_root.glob("*.dxf")):
        dst = dst_root / src.name
        if not dst.exists():
            try:
                shutil.copy2(src, dst)
                copied.append(dst)
            except Exception:
                pass
    return copied


def ensure_project_root_structure(projects_root: str | Path = "projects") -> Path:
    """
    Initialize `projects/_project_templates/{frames,symbols,bom_presets}/`.

    Built-in DXF frames and symbols are generated only under `templates/`. Missing files
    in the shared project-template dirs are copied from that seed; existing copies are
    left alone. BOM JSON presets are written only when missing.
    """
    root = resolve_projects_root(projects_root)
    shared = root / "_project_templates"
    frames_dir = shared / "frames"
    symbols_dir = shared / "symbols"
    bom_dir = shared / "bom_presets"

    for d in (frames_dir, symbols_dir, bom_dir):
        d.mkdir(parents=True, exist_ok=True)

    # 1. Built-in DXF templates are generated only into the seed dirs under templates/.
    from dxf.template_manager import ensure_builtin_dxf_templates
    from dxf.symbol_manager import ensure_builtin_dxf_symbol_templates
    ensure_builtin_dxf_templates(FRAMES_TEMPLATES_DIR)
    ensure_builtin_dxf_symbol_templates(SYMBOLS_TEMPLATES_DIR)

    # 2. Shared project copies are filled from the seed when a file is missing; never overwritten.
    copy_missing_template_files(FRAMES_TEMPLATES_DIR, frames_dir)
    copy_missing_template_files(SYMBOLS_TEMPLATES_DIR, symbols_dir)

    # 3. Write default BOM schema & sample importable BOM JSON if missing
    schema_path = bom_dir / "bom_schema_bill_ct.json"
    if not schema_path.exists():
        schema_data = {
            "style_name": "BILL-CT",
            "columns": [
                {"key": "seq", "header_zh": "序号", "header_en": "Item", "width_mm": 8.0},
                {"key": "code", "header_zh": "代  号", "header_en": "Part No.", "width_mm": 30.0},
                {"key": "name", "header_zh": "名  称", "header_en": "Description", "width_mm": 51.0},
                {"key": "qty", "header_zh": "数量", "header_en": "Qty", "width_mm": 10.0},
                {"key": "material", "header_zh": "材 料", "header_en": "Material", "width_mm": 28.0},
                {"key": "unit_weight_kg", "header_zh": "单重(kg)", "header_en": "Unit(kg)", "width_mm": 16.0},
                {"key": "total_weight_kg", "header_zh": "总重(kg)", "header_en": "Total(kg)", "width_mm": 16.0},
                {"key": "remark", "header_zh": "备 注", "header_en": "Remark", "width_mm": 21.0},
            ],
        }
        schema_path.write_text(json.dumps(schema_data, ensure_ascii=False, indent=2), encoding="utf-8")

    sample_bom = bom_dir / "sample_bom_override.json"
    if not sample_bom.exists():
        sample_items = {
            "drawing_no": "ASM-1001",
            "part_name": "双耳轴承支座总成",
            "items": [
                {"seq": 1, "code": "ASM-1001-1", "name": "底板 20×110×180", "qty": 1, "material": "Q355B", "unit_weight_kg": 3.05, "total_weight_kg": 3.05, "remark": "机加工"},
                {"seq": 2, "code": "ASM-1001-2", "name": "左耳板 30×100×110", "qty": 1, "material": "45钢", "unit_weight_kg": 2.40, "total_weight_kg": 2.40, "remark": "镗孔H7"},
                {"seq": 3, "code": "ASM-1001-3", "name": "右耳板 30×100×110", "qty": 1, "material": "45钢", "unit_weight_kg": 2.40, "total_weight_kg": 2.40, "remark": "镗孔H7"},
                {"seq": 4, "code": "ASM-1001-4", "name": "加强横梁 26×45×120", "qty": 1, "material": "45钢", "unit_weight_kg": 1.05, "total_weight_kg": 1.05, "remark": "焊接件"},
                {"seq": 5, "code": "ASM-1001-5", "name": "背部挡板 16×75×120", "qty": 1, "material": "Q235B", "unit_weight_kg": 1.13, "total_weight_kg": 1.13, "remark": "焊接件"},
            ],
        }
        sample_bom.write_text(json.dumps(sample_items, ensure_ascii=False, indent=2), encoding="utf-8")

    return root


SOURCE_IDENTITY_FILENAME = "source_identity.json"


def _resolved_source_path(step_path: str | Path) -> Path:
    """Return the real STEP path with any ``#part_N`` suffix stripped."""
    return Path(str(step_path).split("#")[0])


def _source_path_hash(resolved_path: Path) -> str:
    return hashlib.sha1(str(resolved_path).encode("utf-8")).hexdigest()[:8]


def _write_source_identity(config_dir: Path, resolved_path: Path, size: int) -> None:
    payload = {
        "resolved_path": str(resolved_path),
        "name": resolved_path.name,
        "size": int(size),
    }
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / SOURCE_IDENTITY_FILENAME).write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _legacy_workspace_matches(legacy_dir: Path, real_stp: Path) -> bool:
    """Return True if an existing un-hashed workspace looks like the same source file."""
    ident = legacy_dir / "config" / SOURCE_IDENTITY_FILENAME
    resolved = ""
    size: Optional[int] = None
    if real_stp.exists() and real_stp.is_file():
        resolved = str(real_stp.resolve())
        size = real_stp.stat().st_size
    if ident.exists():
        try:
            raw = json.loads(ident.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return False
            same_path = (not resolved) or raw.get("resolved_path") == resolved
            same_size = (size is None) or raw.get("size") == size
            return bool(same_path and same_size)
        except Exception:
            return False

    source_dir = legacy_dir / "source"
    if not source_dir.exists():
        return True
    step_copies = [
        c for c in source_dir.iterdir()
        if c.is_file() and c.suffix.lower() in {".stp", ".step"}
    ]
    if not step_copies:
        return True
    name = real_stp.name
    for copy in step_copies:
        if copy.name == name and size is not None and copy.stat().st_size == size:
            try:
                if source_sha256(copy) == source_sha256(real_stp):
                    return True
            except OSError:
                continue
    return False


def _select_model_workspace_dir(root: Path, clean_stem: str, real_stp: Path) -> Path:
    try:
        resolved = real_stp.resolve()
    except Exception:
        resolved = real_stp
    hashed_dir = root / f"{clean_stem}_{_source_path_hash(resolved)}"
    legacy_dir = root / clean_stem
    if hashed_dir.exists():
        return hashed_dir
    if legacy_dir.exists() and _legacy_workspace_matches(legacy_dir, real_stp):
        return legacy_dir
    return hashed_dir


def init_model_workspace(
    step_path: str | Path,
    projects_root: str | Path = "projects",
    copy_source_step: bool = True,
) -> ModelWorkspacePaths:
    """
    Create or open a dedicated per-file workspace with all subdirectories
    (`source/`, `cache_hlr/`, `config/`, `frames/`, `symbols/`, `exports/{dxf,pdf,previews}/`).

    New workspaces use ``projects/<stem>_<sha1[:8]>/`` where the hash is taken from the
    resolved source path (any ``#part_N`` suffix stripped). A pre-existing legacy
    ``projects/<stem>/`` folder is reused when it belongs to the same source file.
    ``model_stem`` stays the original clean stem so exported DXF basenames are unchanged.
    """
    root = ensure_project_root_structure(projects_root)
    shared = root / "_project_templates"
    real_stp = _resolved_source_path(step_path)
    raw_stem = real_stp.stem if real_stp.stem else "Untitled_Model"
    clean_stem = raw_stem.split("#")[0]

    model_dir = _select_model_workspace_dir(root, clean_stem, real_stp)
    source_dir = model_dir / "source"
    cache_hlr_dir = model_dir / "cache_hlr"
    config_dir = model_dir / "config"
    frames_dir = model_dir / "frames"
    symbols_dir = model_dir / "symbols"
    exports_dir = model_dir / "exports"
    exports_dxf_dir = exports_dir / "dxf"
    exports_pdf_dir = exports_dir / "pdf"
    exports_previews_dir = exports_dir / "previews"

    for d in (
        source_dir,
        cache_hlr_dir,
        config_dir,
        frames_dir,
        symbols_dir,
        exports_dxf_dir,
        exports_pdf_dir,
        exports_previews_dir,
    ):
        d.mkdir(parents=True, exist_ok=True)

    # Copy source STEP file into the workspace source/ folder if it exists and isn't already there
    if copy_source_step and real_stp.exists() and real_stp.is_file():
        dst_stp = source_dir / real_stp.name
        if real_stp.resolve() != dst_stp.resolve():
            try:
                if (not dst_stp.exists() or dst_stp.stat().st_size != real_stp.stat().st_size
                        or source_sha256(dst_stp) != source_sha256(real_stp)):
                    shutil.copy2(real_stp, dst_stp)
            except OSError:
                pass
        try:
            _write_source_identity(config_dir, real_stp.resolve(), real_stp.stat().st_size)
        except Exception:
            pass

    # Seed per-model frames/symbols from the built-in seed when a file is missing.
    copy_missing_template_files(FRAMES_TEMPLATES_DIR, frames_dir)
    copy_missing_template_files(SYMBOLS_TEMPLATES_DIR, symbols_dir)

    # Initialize empty manual_annotations.json if missing
    man_json = config_dir / "manual_annotations.json"
    if not man_json.exists():
        man_json.write_text(
            json.dumps({"drag_offsets": {}, "manual_items": []}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    return ModelWorkspacePaths(
        projects_root=root,
        shared_templates_dir=shared,
        shared_frames_dir=shared / "frames",
        shared_symbols_dir=shared / "symbols",
        shared_bom_presets_dir=shared / "bom_presets",
        model_stem=clean_stem,
        model_dir=model_dir,
        source_dir=source_dir,
        cache_hlr_dir=cache_hlr_dir,
        config_dir=config_dir,
        frames_dir=frames_dir,
        symbols_dir=symbols_dir,
        exports_dir=exports_dir,
        exports_dxf_dir=exports_dxf_dir,
        exports_pdf_dir=exports_pdf_dir,
        exports_previews_dir=exports_previews_dir,
    )


def save_bom_items_to_json(bom_items: List[SolidPartSpec], json_path: str | Path, drawing_no: str = "", part_name: str = "") -> Path:
    """Save `bom_items` to a structured JSON file (`projects/<stem>/config/bom_items.json`)."""
    out_p = Path(json_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for it in bom_items:
        rows.append({
            "seq": it.seq,
            "code": it.code,
            "name": it.name,
            "source_product_name": it.source_product_name or None,
            "source_product_path": list(it.source_product_path),
            "qty": it.qty,
            "material": it.material,
            "unit_weight_kg": round(float(it.unit_weight_kg), 3),
            "total_weight_kg": round(float(it.total_weight_kg), 3),
            "thickness": round(float(it.thickness), 2),
            "width": round(float(it.width), 2),
            "length": round(float(it.length), 2),
            "remark": it.remark or "机加工",
            "bbox": list(it.bbox),
        })
    payload = {
        "drawing_no": drawing_no,
        "part_name": part_name,
        "total_weight_kg": round(sum(r["total_weight_kg"] for r in rows), 2),
        "items": rows,
    }
    out_p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_p


def load_bom_items_from_json(json_path: str | Path, existing_bom: Optional[List[SolidPartSpec]] = None) -> List[SolidPartSpec]:
    """
    Load customized or externally imported BOM rows from a JSON file and merge with `existing_bom`
    (preserving 3D `part_shape` and `bbox` when matching `seq` or `code`).
    """
    p = Path(json_path)
    if not p.exists():
        return list(existing_bom or [])
    raw = json.loads(p.read_text(encoding="utf-8"))
    items_list = raw.get("items", raw) if isinstance(raw, dict) else raw
    if not isinstance(items_list, list):
        return list(existing_bom or [])

    by_seq = {it.seq: it for it in (existing_bom or [])}
    by_code = {it.code: it for it in (existing_bom or [])}

    out: List[SolidPartSpec] = []
    for idx, row in enumerate(items_list, start=1):
        seq = int(row.get("seq", idx))
        code = str(row.get("code", f"PART-{seq}"))
        orig = by_seq.get(seq) or by_code.get(code)
        qty = int(row.get("qty", orig.qty if orig else 1))
        unit_w = float(row.get("unit_weight_kg", orig.unit_weight_kg if orig else 0.0))
        tot_w = float(row.get("total_weight_kg", round(unit_w * qty, 2)))
        bbox = tuple(row.get("bbox", orig.bbox if orig else (0.0, 0.0, 0.0, 100.0, 100.0, 100.0)))
        out.append(
            SolidPartSpec(
                seq=seq,
                code=code,
                name=str(row.get("name", orig.name if orig else f"零件 {seq}")),
                qty=qty,
                material=str(row.get("material", orig.material if orig else "45钢")),
                unit_weight_kg=unit_w,
                total_weight_kg=tot_w,
                thickness=float(row.get("thickness", orig.thickness if orig else 0.0)),
                width=float(row.get("width", orig.width if orig else 0.0)),
                length=float(row.get("length", orig.length if orig else 0.0)),
                remark=str(row.get("remark", orig.remark if orig else "")),
                bbox=bbox,  # type: ignore
                part_shape=orig.part_shape if orig else None,
                # Only a current native geometry match can establish provenance;
                # an imported JSON cannot self-assert a verified source name.
                source_product_name=orig.source_product_name if orig else "",
                source_product_path=orig.source_product_path if orig else (),
            )
        )
    return out

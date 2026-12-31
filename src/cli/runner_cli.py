"""
Headless AI-Callable Command-Line Interface (`cli/runner_cli.py`).
Supports two operating modes:
  1. Pure Headless Command Mode (Zero GUI/Qt imports, 100% deterministic & callable by AI Agents / scripts):
     - `python main.py inspect <step_file> --json`
       -> Inspects 3D STEP topology, detects `ASSEMBLY` vs `SINGLE_PART`, returns solid count, 3D bounding box,
          BOM part list, cylindrical holes, and recommended DXF template/scale.
     - `python main.py convert <step_file> [options] --json`
       -> Converts a single part or multi-solid assembly. For an assembly, automatically generates:
          a) 1 Assembly Drawing (`<stem>.dxf`) with Assembly Positioning Dimensions (`dim_mode="ASSEMBLY"`), AND
          b) N Individual Part Detail Drawings (`<code_1>_零件图.dxf` .. `<code_N>_零件图.dxf`) with full
             Part Manufacturing Dimensions (`dim_mode="PART"`).
     - `python main.py templates [--list | --inspect <dxf> | --create <dxf> --width W --height H] --json`
       -> Manages standalone DXF frame templates (`TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK`).
     - `python main.py batch <input_dir> [--out-dir <dir>] --json`
       -> Batch converts all `.stp`/`.step` files in a folder.
     - `python main.py schema` (or `python main.py --ai-schema`)
       -> Emits the machine-readable AI Agent / MCP / Function-Calling JSON Schema and CLI protocol specification.
  2. Desktop GUI Standby Mode (`python main.py` with no arguments, or `python main.py --gui`):
     - Launches the PySide6 desktop engineering workbench in Frame-Only Standby Mode.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.app_paths import (
    DEFAULT_EXPORT_DXF_DIR,
    FRAMES_TEMPLATES_DIR,
    as_app_relative,
    resolve_app_resource,
    resolve_global_config_path,
)
from core.config_manager import STANDARD_SCALES, DrawingConfig
from core.logger import configure_logging
from core.result_json import result_to_json_dict as _result_to_json_dict
from core.progress import ProgressEvent
from dxf.template_manager import (
    BUILTIN_TEMPLATE_SPECS,
    create_dxf_frame_template_file,
    ensure_builtin_dxf_templates,
    parse_dxf_frame_template,
)
from engine.feature_extractor import recognize_3d_features
from engine.hlr_projector import clear_hlr_cache
from engine.pipeline_runner import clear_loaded_model_cache
from engine.pipeline_runner import StepToDxfPipeline
from engine.step_reader import load_step_model, NativeGeometryError, occ_backend_version
from cli.detail_batch import run_detail_batch, source_sha256, occurrence_signature, geometry_backend, DEFAULT_DETAIL_LIMIT


def _resolve_cli_config_path(args: Any = None, explicit: str | Path | None = None) -> Path:
    if explicit is not None:
        return resolve_global_config_path(explicit)
    cfg = getattr(args, "config", None) if args is not None else None
    return resolve_global_config_path(cfg)


def _resolve_cli_log_file(log_file: str | Path | None) -> Path | None:
    """Default logs/ dated files when unset. App-relative logs/ and projects/ paths use APP_ROOT; other relative paths stay cwd-relative."""
    if log_file is None or not str(log_file).strip():
        return None
    p = Path(log_file)
    if p.is_absolute():
        return p
    posix = p.as_posix()
    if posix in ("logs", "projects") or posix.startswith("logs/") or posix.startswith("projects/"):
        return resolve_app_resource(p)
    return p.resolve()


AI_TOOL_SCHEMA: Dict[str, Any] = {
    "tool_name": "step2dxf_cli",
    "version": "3.0.0",
    "description": (
        "Headless 3D STEP (.stp/.step) to 2D GB/T Engineering Drawing DXF (.dxf) & PNG generator. "
        "Automatically detects multi-solid Assemblies vs Single Parts: generates Assembly Drawings with "
        "assembly positioning dimensions (dim_mode=ASSEMBLY) AND decomposes every constituent solid part into "
        "its own standalone Part Detail Drawing with full manufacturing dimensions (dim_mode=PART)."
    ),
    "subcommands": {
        "inspect": {
            "command": "python main.py inspect <input_step> --json",
            "description": "Analyze a 3D STEP file without rendering DXF; returns assembly detection, solid count, 3D bbox, BOM parts, and hole features.",
        },
        "convert": {
            "command": "python main.py convert <input_step> -o <output_dxf> [options] --json",
            "description": "Convert a 3D STEP model (single part or assembly) into 7-layer DXF drawing(s) and optional high-res PNG preview(s).",
            "options": {
                "-o, --output": "Primary output DXF path (for assembly or single part).",
                "--out-dir": "Directory for output DXF files (including decomposed sub-part drawings).",
                "--preview": "Optional PNG preview path for the primary drawing (if set, sub-part PNG previews are also generated).",
                "--export-png": "Automatically generate PNG preview images alongside all generated DXF files.",
                "--mode": "Conversion mode: 'auto' (default: assembly + all sub-parts), 'assembly_only', 'parts_only', 'single_part'.",
                "--part-seq": "Export exactly one original BOM occurrence (positive seq from inspect or overview JSON); cannot be used with batch or BOM override.",
                "--part-seqs": "Export an explicit list or inclusive ranges of original occurrence IDs (e.g. 2,4-6); requires --out-dir.",
                "--missing-from": "Export unannotated original occurrence IDs from a successful same-STEP SHA256 overview JSON; requires --out-dir.",
                "--detail-limit": "Maximum occurrence attempts per page, 1..100 (default 20).",
                "--detail-offset": "Resume from next_offset in a previous detail-batch manifest.",
                "--dim-policy": "Dimensioning policy for primary sheet: 'auto' (default: ASSEMBLY for multi-solid, PART for single-solid), 'assembly', 'part', 'none'.",
                "--views": "Comma-separated views to project (default: 'FRONT,TOP,LEFT,ISO'; supported: FRONT,TOP,LEFT,ISO,RIGHT,BOTTOM).",
                "--template": "Path to standalone DXF frame template file (e.g. 'templates/frames/GB_A3_Horizontal.dxf').",
                "--paper": "Quick paper format selector: A4, A3, A2, A1, A0.",
                "--scale": "Frame scale: 'AUTO' (default: 1:1 views + auto-enlarged frame) or fixed '5:1','2:1','1:1','1:2','1:3','1:4','1:5','1:10','1:20','1:50'.",
                "--precision": "Linear dimension decimal places: 0, 1, 2, 3 (default: 1).",
                "--angle-precision": "Angular dimension decimal places: 0, 1, 2 (default: 1).",
                "--keep-trailing-zeros": "Do not strip trailing zeros on decimal dimensions.",
                "--title-attr": "Override TITLE_BLOCK attribute KEY=VALUE (repeatable, e.g. --title-attr DRAWING_NO=GB-0001 --title-attr MATERIAL=45钢).",
                "--rev-attr": "Override REVISION_BLOCK attribute KEY=VALUE (repeatable, e.g. --rev-attr REV_1_MARK=A).",
                "--sign-attr": "Override SIGN_BLOCK attribute KEY=VALUE (repeatable, e.g. --sign-attr SIGN_1_DEPT=工艺).",
                "--view-pos": "Manual 1:1 view bottom-left coordinates VIEW=X,Y in mm (repeatable, e.g. --view-pos FRONT=85,220).",
                "--no-avoidance": "Disable automatic 2D dimension collision avoidance.",
                "--no-cache": "Bypass HLR projection cache and force fresh calculation.",
                "--json": "Emit structured JSON result manifest to stdout (suppresses human progress bars).",
                "--json-out": "Write structured JSON result manifest to the specified file path.",
            },
        },
        "templates": {
            "command": "python main.py templates [--list | --inspect <dxf> | --create <dxf> --width W --height H] --json",
            "description": "List, inspect, or generate standalone DXF frame templates containing TITLE_BLOCK, REVISION_BLOCK, and SIGN_BLOCK.",
        },
        "batch": {
            "command": "python main.py batch <input_dir> [--out-dir <output_dir>] [--export-png] --json",
            "description": "Batch process all .stp/.step files in a directory.",
        },
        "schema": {
            "command": "python main.py schema",
            "description": "Print this AI Agent JSON tool schema.",
        },
    },
    "exit_codes": {
        "0": "Success",
        "1": "General / runtime error",
        "2": "Invalid CLI arguments or missing input file",
    },
}


def _cli_progress_printer(evt: ProgressEvent) -> None:
    bar_len = 24
    filled = int(round((evt.overall_percent / 100.0) * bar_len))
    bar = "█" * filled + "░" * (bar_len - filled)
    print(
        f"\r  [{bar}] {evt.overall_percent:5.1f}% | {evt.stage.value:<15} | {evt.detail}",
        end="\n" if evt.percent >= 100.0 or evt.stage.value == "STAGE_9_ERROR" else "",
        flush=True,
        file=sys.stderr,
    )


def _parse_kv_pairs(pairs: Optional[List[str]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not pairs:
        return out
    for item in pairs:
        if "=" in item:
            k, v = item.split("=", 1)
            out[k.strip().upper()] = v.strip()
    return out


def _apply_cli_overrides_to_config(cfg: DrawingConfig, args: argparse.Namespace) -> None:
    if getattr(args, "standard", None):
        cfg.apply_drawing_standard(args.standard)
    if getattr(args, "iso_dir", None):
        cfg.iso_view_dir = str(args.iso_dir).upper()
    if getattr(args, "section_ratio", None) is not None:
        cfg.section_aa_ratio = float(args.section_ratio)
    if getattr(args, "detail_scale", None) is not None:
        cfg.detail_b_scale = float(args.detail_scale)
    if getattr(args, "projection", None):
        cfg.projection_standard = args.projection
    if getattr(args, "bom_json", None):
        cfg.custom_bom_json_path = str(args.bom_json)
    if getattr(args, "manual_json", None):
        cfg.manual_annotations_json_path = str(args.manual_json)
    if getattr(args, "projects_dir", None):
        cfg.projects_root_dir = str(args.projects_dir)
    if getattr(args, "template", None):
        cfg.auto_recommend_paper = False
        tpl = Path(args.template)
        if tpl.is_absolute():
            tpl_path = tpl
        elif resolve_app_resource(tpl).exists() or tpl.as_posix().startswith("templates/"):
            tpl_path = resolve_app_resource(tpl)
        else:
            tpl_path = tpl
        cfg.dxf_template_file = as_app_relative(tpl_path)
        meta = parse_dxf_frame_template(cfg.dxf_template_file)
        cfg.paper_format = meta.paper_format
        cfg.paper_width_mm = meta.paper_width_mm
        cfg.paper_height_mm = meta.paper_height_mm
        cfg.paper_margin_left_mm = meta.margin_left_mm
        cfg.paper_margin_other_mm = meta.margin_other_mm
    elif getattr(args, "paper", None):
        cfg.auto_recommend_paper = False
        paper_upper = str(args.paper).upper()
        for spec in BUILTIN_TEMPLATE_SPECS:
            if spec["format"] == paper_upper and spec["orientation"] == "LANDSCAPE":
                cfg.dxf_template_file = f"templates/frames/{spec['filename']}"
                break
        cfg.apply_paper_format(paper_upper)

    if getattr(args, "views", None):
        v_list = [v.strip().upper() for v in str(args.views).split(",") if v.strip()]
        if v_list:
            cfg.enabled_views = v_list
    if getattr(args, "section", False):
        if "SECTION_AA" not in cfg.enabled_views:
            # Replace FRONT with SECTION_AA or append SECTION_AA
            cfg.enabled_views = ["SECTION_AA" if v == "FRONT" else v for v in cfg.enabled_views]
            if "SECTION_AA" not in cfg.enabled_views:
                cfg.enabled_views.insert(0, "SECTION_AA")
    if getattr(args, "detail_view", False) and "DETAIL_B" not in cfg.enabled_views:
        cfg.enabled_views.append("DETAIL_B")
    if getattr(args, "hatch_pattern", None):
        cfg.hatch_pattern = str(args.hatch_pattern).upper()
    if getattr(args, "hatch_angle", None) is not None:
        cfg.hatch_angle_deg = float(args.hatch_angle)
    if getattr(args, "hatch_pitch", None) is not None:
        cfg.hatch_pitch_mm = float(args.hatch_pitch)
    if getattr(args, "no_balloons", False):
        cfg.enable_bom_balloons = False

    if getattr(args, "scale", None):
        sc_str = str(args.scale).strip()
        if sc_str.upper() == "AUTO":
            cfg.auto_view_scale = True
            cfg.auto_dimscale = True
        else:
            cfg.auto_view_scale = False
            cfg.auto_dimscale = False
            sc_norm = sc_str.replace("：", ":")
            cfg.scale_label = sc_norm
            if sc_norm in STANDARD_SCALES:
                cfg.dimscale = STANDARD_SCALES[sc_norm]
            elif ":" in sc_norm:
                try:
                    _sn, _sd = sc_norm.split(":", 1)
                    _nf, _df = float(_sn.strip()), float(_sd.strip())
                    cfg.dimscale = (_df / _nf) if (_nf > 0 and _df > 0) else 1.0
                except Exception:
                    cfg.dimscale = 1.0
            else:
                cfg.dimscale = 1.0

    if getattr(args, "precision", None) is not None:
        cfg.linear_precision = max(0, min(4, int(args.precision)))
    if getattr(args, "angle_precision", None) is not None:
        cfg.angle_precision = max(0, min(4, int(args.angle_precision)))
    if getattr(args, "keep_trailing_zeros", False):
        cfg.strip_trailing_zeros = False
    if getattr(args, "no_avoidance", False):
        cfg.dim_enable_avoidance = False
    if getattr(args, "no_cache", False):
        cfg.enable_hlr_cache = False
        clear_hlr_cache()
        clear_loaded_model_cache()

    title_overrides = _parse_kv_pairs(getattr(args, "title_attr", None))
    if title_overrides:
        cfg.title_block_attrs.update(title_overrides)
        cfg.sync_fields_from_block_attrs()

    rev_overrides = _parse_kv_pairs(getattr(args, "rev_attr", None))
    if rev_overrides:
        cfg.revision_block_attrs.update(rev_overrides)

    sign_overrides = _parse_kv_pairs(getattr(args, "sign_attr", None))
    if sign_overrides:
        cfg.sign_block_attrs.update(sign_overrides)

    view_pos_items = getattr(args, "view_pos", None)
    if view_pos_items:
        for vp in view_pos_items:
            if "=" in vp:
                vn, coords = vp.split("=", 1)
                parts = [float(x.strip()) for x in coords.split(",") if x.strip()]
                if len(parts) >= 2:
                    cfg.custom_view_positions[vn.strip().upper()] = [parts[0], parts[1]]


def _emit_output(payload: Dict[str, Any], as_json: bool, json_out: Optional[str] = None) -> None:
    json_text = json.dumps(payload, ensure_ascii=False, indent=2)
    if json_out:
        out_f = Path(json_out)
        out_f.parent.mkdir(parents=True, exist_ok=True)
        out_f.write_text(json_text, encoding="utf-8")
    if as_json:
        print(json_text)
    else:
        if payload.get("status") == "ok" and "primary_drawing" in payload:
            pd = payload["primary_drawing"]
            print(
                f"[OK] Primary DXF: {pd['dxf_file']} (mode={pd['dim_mode']}, scale={pd['scale']}, "
                f"dims={pd['stats']['dimensions']}, views={','.join(pd['views'])})"
            )
            for p_item in payload.get("part_drawings", []):
                print(
                    f"  -> Sub-Part DXF: {p_item['dxf_file']} ({p_item['drawing_no']} {p_item['part_name']}, "
                    f"scale={p_item['scale']}, dims={p_item['stats']['dimensions']})"
                )
        else:
            print(json_text)


def _add_common_convert_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("-o", "--output", help="Output 2D .dxf file path")
    p.add_argument("--out-dir", help="Output directory for generated DXF files")
    p.add_argument("--preview", help="Optional path to export PNG engineering sheet preview")
    p.add_argument("--export-png", action="store_true", help="Automatically export PNG previews alongside all generated DXFs")
    p.add_argument(
        "--mode",
        choices=["auto", "assembly_and_parts", "assembly_only", "parts_only", "single_part"],
        default="auto",
        help="Conversion mode for assemblies vs single parts (default: auto)",
    )
    p.add_argument(
        "--dim-policy",
        choices=["auto", "assembly", "part", "none"],
        default="auto",
        help="Dimensioning policy: 'auto' (assembly positioning for assemblies, full manufacturing for parts), 'assembly', 'part', 'none'",
    )
    p.add_argument("--views", help="Comma-separated views to project (default: FRONT,TOP,LEFT,ISO; supports SECTION_AA,DETAIL_B)")
    p.add_argument("--section", action="store_true", help="Enable A-A 3D section view (SECTION_AA) with cross-section hatching")
    p.add_argument("--detail-view", action="store_true", help="Enable B (2:1) magnified circular detail view (DETAIL_B)")
    p.add_argument("--hatch-pattern", choices=["ANSI31", "ANSI32", "ANSI37", "ANSI33"], help="Cross-section hatch pattern (default: ANSI31)")
    p.add_argument("--hatch-angle", type=float, help="Base hatch line angle in degrees (default: 45.0)")
    p.add_argument("--hatch-pitch", type=float, help="Hatch line spacing pitch in mm (default: 3.5)")
    selected = p.add_mutually_exclusive_group()
    selected.add_argument("--part-seq", type=int, help="Export only one original BOM occurrence by positive seq (inspect/overview JSON)")
    selected.add_argument("--part-seqs", help="Export original BOM occurrence IDs, e.g. 2,4-6")
    selected.add_argument("--missing-from", help="Export missing original BOM callouts from same-source overview JSON")
    p.add_argument("--detail-limit", type=int, default=DEFAULT_DETAIL_LIMIT, help="Maximum detail attempts per page (1..100, default 20)")
    p.add_argument("--detail-offset", type=int, default=0, help="Detail selection offset (use next_offset from manifest)")
    p.add_argument("--no-balloons", action="store_true", help="Disable automatic assembly part number balloons (1..N)")
    p.add_argument("--standard", choices=["GB", "ISO", "ASME", "DIN"], help="International CAD drawing standard (GB, ISO, ASME, DIN)")
    p.add_argument("--bom-json", help="Import custom BOM / material table from JSON file")
    p.add_argument("--manual-json", help="Load manual dimension drag offsets and custom symbol placements from JSON file")
    p.add_argument("--force-hlr", action="store_true", help="Force fresh HLR calculation and update project HLR cache")
    p.add_argument("--pdf-color", action="store_true", help="Export Color Vector Engineering PDF (<stem>_color.pdf)")
    p.add_argument("--pdf-bw", action="store_true", help="Export Monochrome Black-and-White Print PDF (<stem>_bw.pdf)")
    p.add_argument("--projects-dir", help="Root projects workspace directory (default: projects/)")
    p.add_argument("--template", help="Path to standalone DXF frame template file (e.g. templates/frames/GB_A3_Horizontal.dxf)")
    p.add_argument("--projection", choices=["FIRST_ANGLE", "THIRD_ANGLE"], help="Orthographic projection standard")
    p.add_argument("--paper", choices=["A4", "A3", "A2", "A1", "A0", "CUSTOM"], help="Paper format")
    p.add_argument("--scale", help="Frame scale: AUTO or 1:1, 1:2, 1:5, 1:10, 2:1, etc.")
    p.add_argument("--precision", type=int, help="Linear dimension decimal places (0..4)")
    p.add_argument("--angle-precision", type=int, help="Angular dimension decimal places (0..4)")
    p.add_argument("--keep-trailing-zeros", action="store_true", help="Keep trailing zeros in dimensions")
    p.add_argument("--title-attr", action="append", help="Override TITLE_BLOCK attribute KEY=VALUE (repeatable)")
    p.add_argument("--rev-attr", action="append", help="Override REVISION_BLOCK attribute KEY=VALUE (repeatable)")
    p.add_argument("--sign-attr", action="append", help="Override SIGN_BLOCK attribute KEY=VALUE (repeatable)")
    p.add_argument("--view-pos", action="append", help="Set manual 1:1 view position VIEW=X,Y (repeatable)")
    p.add_argument("--no-avoidance", action="store_true", help="Disable automatic dimension collision avoidance")
    p.add_argument("--no-cache", action="store_true", help="Bypass HLR cache and force fresh projection")
    p.add_argument("--config", default=None, help="Path to JSON configuration file (default: config/drawing_config.json)")
    p.add_argument("--log-file", default=None, help="Path to rotating log file (default: logs/app_YYYY-MM-DD.log)")
    p.add_argument("--json", action="store_true", help="Output structured JSON manifest to stdout (AI Agent mode)")
    p.add_argument("--json-out", help="Write structured JSON manifest to file")
    p.add_argument("--check", action="store_true", help="Run pre-flight drawing quality checks and include report in JSON output")
    p.add_argument("--profile", default=None, help="Path to enterprise .s2dprofile bundle to load before conversion")


def _error_payload(exc: Exception) -> Dict[str, Any]:
    p = {"status": "error", "error": str(exc)}
    if isinstance(exc, NativeGeometryError):
        p.update(error_code=exc.code, geometry_backend="none",
                 native_backend_version=occ_backend_version())
    return p


def run_inspect_command(args: argparse.Namespace) -> int:
    in_p = Path(args.input_step)
    if not in_p.exists():
        _emit_output({"status": "error", "error": f"STEP file not found: {in_p}"}, as_json=True, json_out=args.json_out)
        return 2
    cfg = DrawingConfig.load_json(_resolve_cli_config_path(args))
    try:
        model = load_step_model(in_p, material=cfg.material_name, density_kg_mm3=cfg.steel_density_kg_mm3)
    except NativeGeometryError as exc:
        _emit_output(_error_payload(exc), as_json=True, json_out=args.json_out)
        return 2
    features = recognize_3d_features(model.shape)
    dx, dy, dz = model.size_xyz
    payload = {
        "status": "ok",
        "command": "inspect",
        "step_file": str(in_p),
        "source_sha256": source_sha256(in_p),
        **geometry_backend(model),
        "original_occurrence_signature": occurrence_signature(model),
        "bom_bounds_note": "Native optimal world-axis envelopes; not stock dimensions; trimmed freeform envelopes may remain conservative.",
        "drawing_no": model.drawing_no,
        "part_name": model.part_name,
        "is_assembly": model.is_assembly,
        "solid_count": len(model.bom_items),
        "recommended_dim_mode": "ASSEMBLY" if model.is_assembly else "PART",
        "bbox_3d_mm": list(model.bbox_3d),
        "size_xyz_mm": [dx, dy, dz],
        "total_weight_kg": model.total_weight_kg,
        "holes_count": len(features.holes),
        "holes": [
            {
                "center_mm": list(h.center),
                "axis": list(h.axis),
                "diameter_mm": h.diameter,
            }
            for h in features.holes
        ],
        "bom_parts": [
            {
                "seq": item.seq,
                "code": item.code,
                "name": item.name,
                "source_product_name": item.source_product_name or None,
                "source_product_path": list(item.source_product_path),
                "thickness_mm": item.thickness,
                "width_mm": item.width,
                "length_mm": item.length,
                "qty": item.qty,
                "material": item.material,
                "weight_kg": item.unit_weight_kg,
                "bbox_3d_mm": list(item.bbox),
            }
            for item in model.bom_items
        ],
    }
    _emit_output(payload, as_json=True, json_out=args.json_out)
    return 0


def run_templates_command(args: argparse.Namespace) -> int:
    ensure_builtin_dxf_templates(FRAMES_TEMPLATES_DIR)
    if getattr(args, "create", None):
        out_p = create_dxf_frame_template_file(
            args.create,
            paper_format=f"{args.width:g}×{args.height:g}",
            orientation="PORTRAIT" if args.height > args.width else "LANDSCAPE",
            width_mm=float(args.width),
            height_mm=float(args.height),
        )
        meta = parse_dxf_frame_template(out_p)
        _emit_output({
            "status": "ok",
            "action": "create_template",
            "template_file": str(out_p),
            "paper_format": meta.paper_format,
            "paper_width_mm": meta.paper_width_mm,
            "paper_height_mm": meta.paper_height_mm,
            "blocks": ["TITLE_BLOCK", "REVISION_BLOCK", "SIGN_BLOCK"],
        }, as_json=True)
        return 0

    if getattr(args, "inspect_template", None):
        meta = parse_dxf_frame_template(args.inspect_template)
        _emit_output({
            "status": "ok",
            "action": "inspect_template",
            "template_file": meta.file_path,
            "paper_format": meta.paper_format,
            "orientation": meta.orientation,
            "paper_width_mm": meta.paper_width_mm,
            "paper_height_mm": meta.paper_height_mm,
            "margin_left_mm": meta.margin_left_mm,
            "margin_other_mm": meta.margin_other_mm,
            "title_block_attrs": meta.title_attrs,
            "revision_block_attrs": meta.revision_attrs,
            "sign_block_attrs": meta.sign_attrs,
        }, as_json=True)
        return 0

    tpl_files = sorted(FRAMES_TEMPLATES_DIR.glob("*.dxf"))
    items = []
    for fp in tpl_files:
        m = parse_dxf_frame_template(fp)
        items.append({
            "file": as_app_relative(fp),
            "paper_format": m.paper_format,
            "orientation": m.orientation,
            "width_mm": m.paper_width_mm,
            "height_mm": m.paper_height_mm,
        })
    _emit_output({"status": "ok", "templates": items}, as_json=True)
    return 0


def run_batch_directory(in_dir: Path, args: argparse.Namespace) -> int:
    if any(getattr(args, key, None) is not None for key in ("part_seq", "part_seqs", "missing_from")):
        _emit_output({"status": "error", "error": "Selected details require a single STEP file"}, as_json=True, json_out=getattr(args, "json_out", None))
        return 2
    if not in_dir.exists() or not in_dir.is_dir():
        _emit_output({"status": "error", "error": f"Input directory not found: {in_dir}"}, as_json=True, json_out=getattr(args, "json_out", None))
        return 2
    out_dir_raw = getattr(args, "out_dir", None) or getattr(args, "output", None)
    out_dir = Path(out_dir_raw) if out_dir_raw else DEFAULT_EXPORT_DXF_DIR
    if out_dir.suffix.lower() == ".dxf":
        out_dir = out_dir.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    stp_files = sorted(
        list(in_dir.glob("*.stp"))
        + list(in_dir.glob("*.step"))
        + list(in_dir.glob("*.STP"))
        + list(in_dir.glob("*.STEP"))
    )
    # Deduplicate case-insensitive matches while preserving order
    seen_resolved = set()
    unique_stps = []
    for sp in stp_files:
        rp = str(sp.resolve())
        if rp not in seen_resolved:
            seen_resolved.add(rp)
            unique_stps.append(sp)
    stp_files = unique_stps

    if not stp_files:
        _emit_output({"status": "error", "error": f"No .stp/.step files found in {in_dir}"}, as_json=True, json_out=getattr(args, "json_out", None))
        return 2

    mode = (getattr(args, "mode", None) or "auto").lower()
    policy = (getattr(args, "dim_policy", None) or "auto").upper()
    include_dims = (policy != "NONE")

    results = []
    total_dxf_count = 0
    for idx_b, stp in enumerate(stp_files, start=1):
        cfg = DrawingConfig.load_json(_resolve_cli_config_path(args))
        _apply_cli_overrides_to_config(cfg, args)
        if mode == "auto":
            gen_subparts = bool(cfg.generate_subpart_drawings)
        elif mode in ("assembly_and_parts", "parts_only"):
            gen_subparts = True
        elif mode in ("assembly_only", "single_part"):
            gen_subparts = False
        else:
            gen_subparts = bool(cfg.generate_subpart_drawings)

        eff_policy = "PART" if (mode == "single_part" and policy == "AUTO") else policy
        out_p = out_dir / f"{stp.stem}.dxf"
        preview_p = (out_dir.parent / "previews" / f"{stp.stem}_preview.png") if getattr(args, "export_png", False) else None

        pipe = StepToDxfPipeline(cfg)
        try:
            r = pipe.convert(
                step_path=stp,
                output_dxf_path=out_p,
                output_preview_png=preview_p,
                include_dimensions=include_dims,
                generate_subparts=gen_subparts,
                dim_policy=eff_policy,
                force_recalculate_hlr=bool(getattr(args, "force_hlr", False) or getattr(args, "no_cache", False)),
                export_color_pdf=bool(getattr(args, "pdf_color", False)),
                export_bw_pdf=bool(getattr(args, "pdf_bw", False)),
                custom_bom_json=getattr(args, "bom_json", None),
                batch_index=idx_b,
                batch_total=len(stp_files),
            )
        except NativeGeometryError as exc:
            results.append({"step_file": stp.name, **_error_payload(exc)})
            continue
        total_dxf_count += 1 + len(r.part_drawings)
        results.append({
            "step_file": stp.name,
            "status": "ok",
            **geometry_backend(r.model),
            "is_assembly": r.model.is_assembly,
            "recommended_paper_format": cfg.paper_format,
            "primary_drawing": _result_to_json_dict(r),
            "part_drawings": [_result_to_json_dict(p) for p in r.part_drawings],
            "generated_dxf_count": 1 + len(r.part_drawings),
        })

    failures = sum(item.get("status") == "error" for item in results)
    payload = {
        "status": "partial" if failures else "ok",
        "failed_count": failures,
        "command": "batch",
        "input_dir": str(in_dir),
        "output_dir": str(out_dir),
        "config_file": str(_resolve_cli_config_path(args)),
        "count": len(results),
        "total_generated_dxf_count": total_dxf_count,
        "items": results,
    }
    _emit_output(payload, as_json=True, json_out=getattr(args, "json_out", None))
    return 1 if failures else 0


def run_convert_command(args: argparse.Namespace) -> int:
    in_p = Path(args.input_step)
    if not in_p.exists():
        _emit_output({"status": "error", "error": f"STEP file or directory not found: {in_p}"}, as_json=args.json, json_out=args.json_out)
        return 2
    if in_p.is_dir():
        return run_batch_directory(in_p, args)

    cfg = DrawingConfig.load_json(_resolve_cli_config_path(args))
    _apply_cli_overrides_to_config(cfg, args)

    many_seqs = getattr(args, "part_seqs", None)
    missing_from = getattr(args, "missing_from", None)
    if many_seqs is not None or missing_from is not None:
        try:
            if (not args.out_dir or args.output or args.preview or args.bom_json
                    or cfg.custom_bom_json_path or cfg.custom_bom_rows):
                raise ValueError("Selected details require --out-dir and original BOM; do not use --output, --preview or BOM overrides")
            report, status = run_detail_batch(
                in_p, cfg, part_seqs=many_seqs, missing_from=Path(missing_from) if missing_from is not None else None,
                offset=args.detail_offset, limit=args.detail_limit, out_dir=Path(args.out_dir),
                manifest_path=Path(args.json_out) if args.json_out else None,
                include_dimensions=args.dim_policy != "none", export_png=args.export_png,
                export_color_pdf=args.pdf_color, export_bw_pdf=args.pdf_bw, force=args.no_cache or args.force_hlr)
        except (ValueError, OSError) as exc:
            # Do not overwrite a pre-existing result manifest on rejection.
            _emit_output(_error_payload(exc), as_json=True)
            return 2
        _emit_output(report, as_json=True)
        return status

    selected_seq = getattr(args, "part_seq", None)
    if selected_seq is not None and (selected_seq <= 0 or getattr(args, "bom_json", None) or cfg.custom_bom_json_path or cfg.custom_bom_rows):
        _emit_output({"status": "error", "error": "--part-seq must be positive and refer to the original BOM, without a custom BOM override"}, as_json=args.json, json_out=args.json_out)
        return 2

    mode = getattr(args, "mode", "auto").lower()
    if mode == "auto":
        gen_subparts = bool(cfg.generate_subpart_drawings)
    elif mode in ("assembly_and_parts", "parts_only"):
        gen_subparts = True
    elif mode in ("assembly_only", "single_part"):
        gen_subparts = False
    else:
        gen_subparts = bool(cfg.generate_subpart_drawings)

    policy = getattr(args, "dim_policy", "auto").upper()
    include_dims = (policy != "NONE")
    if mode == "single_part" and policy == "AUTO":
        policy = "PART"

    out_dir = Path(args.out_dir) if getattr(args, "out_dir", None) else (Path(args.output).parent if getattr(args, "output", None) else DEFAULT_EXPORT_DXF_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    default_stem = f"{in_p.stem}_part_{selected_seq}" if selected_seq is not None else in_p.stem
    out_p = Path(args.output) if getattr(args, "output", None) else (out_dir / f"{default_stem}.dxf")

    preview_p: Optional[Path] = None
    if getattr(args, "preview", None):
        preview_p = Path(args.preview)
    elif getattr(args, "export_png", False):
        preview_p = out_dir.parent / "previews" / f"{out_p.stem}_preview.png"

    pipeline = StepToDxfPipeline(cfg)
    cb = None if getattr(args, "json", False) else _cli_progress_printer

    input_sha = source_sha256(in_p)
    try:
        res = pipeline.convert(
            step_path=in_p,
            output_dxf_path=out_p,
            output_preview_png=preview_p,
            include_dimensions=include_dims,
            generate_subparts=gen_subparts,
            part_seq=getattr(args, "part_seq", None),
            dim_policy=policy,
            force_recalculate_hlr=bool(getattr(args, "force_hlr", False) or getattr(args, "no_cache", False)),
            export_color_pdf=bool(getattr(args, "pdf_color", False)),
            export_bw_pdf=bool(getattr(args, "pdf_bw", False)),
            custom_bom_json=getattr(args, "bom_json", None),
            progress_callback=cb,
        )
    except ValueError as exc:
        _emit_output(_error_payload(exc), as_json=args.json, json_out=args.json_out)
        return 2

    payload = {
        "status": "ok",
        "command": "convert",
        "step_file": str(in_p),
        "is_assembly": res.model.is_assembly,
        "solid_count": len(res.model.bom_items),
        "selected_part_seq": selected_seq,
        "source_sha256": input_sha if source_sha256(in_p) == input_sha else None,
        "original_bom": not bool(cfg.custom_bom_json_path or cfg.custom_bom_rows),
        **geometry_backend(res.model),
        "original_occurrence_signature": occurrence_signature(res.model) if selected_seq is None else None,
        "dxf_template": cfg.dxf_template_file,
        "primary_drawing": _result_to_json_dict(res),
        "part_drawings": [_result_to_json_dict(p) for p in res.part_drawings],
        "total_generated_dxf_count": 1 + len(res.part_drawings),
    }
    _emit_output(payload, as_json=getattr(args, "json", False), json_out=getattr(args, "json_out", None))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)

    # 1. Quick check for `--ai-schema` or `schema` subcommand
    if raw_args and raw_args[0] in ("schema", "--ai-schema", "--schema"):
        print(json.dumps(AI_TOOL_SCHEMA, ensure_ascii=False, indent=2))
        return 0

    # 2. Subcommand routing (`inspect`, `convert`, `templates`, `batch`, `gui`)
    if raw_args and raw_args[0] in ("inspect", "convert", "templates", "batch", "gui"):
        sub = raw_args[0]
        sub_argv = raw_args[1:]

        if sub == "gui":
            from gui.pyside_app import launch_pyside_workbench
            return launch_pyside_workbench()

        if sub == "inspect":
            p_ins = argparse.ArgumentParser(prog="step2dxf inspect", description="Inspect a 3D STEP model and output assembly/part metadata.")
            p_ins.add_argument("input_step", help="Path to input .stp / .step file")
            p_ins.add_argument("--config", default=None, help="Path to JSON configuration file (default: config/drawing_config.json)")
            p_ins.add_argument("--json", action="store_true", default=True)
            p_ins.add_argument("--json-out", help="Write JSON output to file")
            ns = p_ins.parse_args(sub_argv)
            return run_inspect_command(ns)

        if sub == "templates":
            p_tpl = argparse.ArgumentParser(prog="step2dxf templates", description="Manage standalone DXF frame templates.")
            p_tpl.add_argument("--list", action="store_true", help="List available DXF frame templates")
            p_tpl.add_argument("--inspect", dest="inspect_template", help="Inspect a DXF frame template file")
            p_tpl.add_argument("--create", help="Create a new DXF frame template file at path")
            p_tpl.add_argument("--width", type=float, default=420.0, help="Paper width in mm for --create")
            p_tpl.add_argument("--height", type=float, default=297.0, help="Paper height in mm for --create")
            p_tpl.add_argument("--json", action="store_true", default=True)
            ns = p_tpl.parse_args(sub_argv)
            return run_templates_command(ns)

        if sub == "convert":
            p_conv = argparse.ArgumentParser(prog="step2dxf convert", description="Convert STEP model (assembly or part) to DXF drawings.")
            p_conv.add_argument("input_step", help="Input .stp / .step file path")
            _add_common_convert_flags(p_conv)
            ns = p_conv.parse_args(sub_argv)
            configure_logging(log_file=_resolve_cli_log_file(ns.log_file), console_output=not ns.json)
            return run_convert_command(ns)

        if sub == "batch":
            p_bat = argparse.ArgumentParser(prog="step2dxf batch", description="Batch convert a folder of STEP files reusing GUI configuration.")
            p_bat.add_argument("batch_dir", help="Input directory containing .stp/.step files")
            _add_common_convert_flags(p_bat)
            ns = p_bat.parse_args(sub_argv)
            configure_logging(log_file=_resolve_cli_log_file(ns.log_file), console_output=not ns.json)
            return run_batch_directory(Path(ns.batch_dir), ns)

    # 3. Direct / legacy argument parser (backward compatible)
    parser = argparse.ArgumentParser(
        prog="step2dxf",
        description="STEP (.stp/.step) -> 2D GB/T Engineering Drawing (.dxf) Tool (Supports Headless AI CLI & Desktop GUI)",
    )
    parser.add_argument("input_step", nargs="?", help="Optional input 3D .stp / .step file path")
    parser.add_argument("--frame-only", action="store_true", help="Generate only the DXF frame template without a STEP model")
    parser.add_argument("--batch-dir", help="Batch convert all .stp/.step files in the specified directory")
    parser.add_argument("--gui", action="store_true", help="Launch the Desktop CAD GUI")
    parser.add_argument("--ai-schema", action="store_true", help="Output the AI Agent JSON tool schema")
    _add_common_convert_flags(parser)

    args = parser.parse_args(raw_args)

    if args.ai_schema:
        print(json.dumps(AI_TOOL_SCHEMA, ensure_ascii=False, indent=2))
        return 0

    if args.gui:
        from gui.pyside_app import launch_pyside_workbench
        return launch_pyside_workbench(
            initial_step=args.input_step,
            config_path=_resolve_cli_config_path(args),
            log_file=_resolve_cli_log_file(args.log_file),
        )

    configure_logging(log_file=_resolve_cli_log_file(args.log_file), console_output=not args.json)
    cfg = DrawingConfig.load_json(_resolve_cli_config_path(args))
    _apply_cli_overrides_to_config(cfg, args)
    pipeline = StepToDxfPipeline(cfg)

    if args.frame_only:
        out_p = Path(args.output) if args.output else DEFAULT_EXPORT_DXF_DIR / f"{cfg.preset_drawing_no}_标准图框.dxf"
        res = pipeline.generate_frame_only(output_dxf_path=out_p, output_preview_png=args.preview)
        _emit_output({"status": "ok", "command": "frame_only", "primary_drawing": _result_to_json_dict(res)}, as_json=args.json, json_out=args.json_out)
        return 0

    if args.batch_dir:
        args.input_step = None
        return main(["batch", args.batch_dir] + [a for a in raw_args if a not in ("--batch-dir", args.batch_dir)])

    if not args.input_step:
        parser.print_help()
        return 2

    return run_convert_command(args)


if __name__ == "__main__":
    raise SystemExit(main())

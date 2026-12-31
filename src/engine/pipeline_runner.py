"""
STEP-to-DXF & PDF Engineering Workspace Pipeline (`engine/pipeline_runner.py`).

Supports:
  1. Per-File Workspace Architecture (`projects/<model_stem>/`):
     - `source/`           : Copy of input STEP model
     - `cache_hlr/`        : Model-specific HLR cache (`FRONT.json`, `TOP.json`, `ISO.json`, `part1_FRONT.json`, ...)
     - `config/`           : `drawing_config.json`, `bom_items.json`
     - `frames/` & `symbols/`: Model-specific DXF frame and symbol block templates
     - `exports/{dxf,pdf,previews}/` : All generated DXFs, Color & B/W Vector PDFs, and PNG previews
  2. Standard Orthographic + Isometric Default Conversion (`auto_split_complex_sheets = False` by default):
     - Automatic conversion generates ONLY standard orthographic views (`FRONT`, `TOP`, `LEFT`, etc.) + `ISO` view.
     - `A-A` Section (`SECTION_AA`) and `B` Detail (`DETAIL_B`) are manual interactive views controlled by user placement.
  3. Instant Section `A-A` & Detail `B` Refresh in `refresh_frame_and_layout()`.
"""

import copy
import shutil
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from core.app_paths import DEFAULT_EXPORT_DXF_DIR, FRAMES_TEMPLATES_DIR
from core.config_manager import DEFAULT_CONFIG, DrawingConfig, ViewName
from core.logger import get_logger
from core.models import (
    ConversionResult,
    LoadedStepModel,
    PlannedDimension,
    ProjectedView2D,
    SheetLayoutResult,
)
from core.progress import (
    PipelineCancelledError,
    PipelineStage,
    ProgressCallback,
    ProgressTracker,
)
from core.project_workspace import (
    ModelWorkspacePaths,
    ensure_project_root_structure,
    init_model_workspace,
    load_bom_items_from_json,
    save_bom_items_to_json,
)
from dxf.auto_dimension import plan_all_dimensions
from dxf.layer_dxf_writer import GbDxfDocumentAdapter, compile_dimensions_to_adapter
from dxf.pdf_exporter import export_drawing_to_pdf
from dxf.template_manager import ensure_builtin_dxf_templates, parse_dxf_frame_template
from dxf.title_bom_block import draw_gb_sheet_border_and_title_block
from dxf.vector_renderer import render_dxf_preview_image
from dxf.hole_table import draw_coordinate_hole_table
from engine.broken_view import apply_broken_view_if_needed
from dxf.view_layout import layout_orthographic_views
from core.locked_lru import LockedLRUCache
from core.source_identity import source_file_identity
from engine.feature_extractor import FeatureSummary3D, recognize_3d_features
from engine.hlr_projector import project_three_views
from engine.section_slicer import build_detail_view_b, build_section_view_aa
from engine.step_reader import load_step_model, get_occ_shape, compute_exact_bbox_pyocc

# Cap of 8 loaded models is enough for an assembly master + a few open parts
# without retaining every STEP opened in a long session.
LOADED_MODEL_CACHE_MAX = 8
_LOADED_MODEL_CACHE_LOCK = threading.RLock()
_LOADED_MODEL_CACHE: LockedLRUCache[tuple, Tuple[LoadedStepModel, FeatureSummary3D]] = LockedLRUCache(
    LOADED_MODEL_CACHE_MAX, lock=_LOADED_MODEL_CACHE_LOCK
)


def compute_loaded_model_cache_key(step_path: str | Path) -> str:
    """Content-aware model key; identical copies still share an identity."""
    return source_file_identity(str(step_path).split("#", 1)[0])


def _clone_loaded_for_source(model: LoadedStepModel, step_path: str | Path) -> LoadedStepModel:
    """Reuse native topology, not another file's workspace or editable BOM objects."""
    result = copy.copy(model)
    result.file_path = str(step_path)

    def bind(shape):
        return {**shape, "path": str(step_path)} if isinstance(shape, dict) else shape

    result.shape = bind(model.shape)
    result.bom_items = []
    for item in model.bom_items:
        cloned = copy.copy(item)
        cloned.part_shape = bind(item.part_shape)
        result.bom_items.append(cloned)
    return result


def clear_loaded_model_cache() -> None:
    """Drop all cached LoadedStepModel / FeatureSummary3D entries."""
    _LOADED_MODEL_CACHE.clear()

def _prune_redundant_views(
    raw_views: Dict[ViewName, ProjectedView2D],
    config: DrawingConfig,
    is_assembly: bool = False,
) -> Dict[ViewName, ProjectedView2D]:
    """
    Commercial-CAD smart redundant-view pruning for single-part drawings.
    Runs only when `auto_prune_redundant_views` is enabled (default True),
    no manual view positions are locked, and the model is a single part.
    Never mutates `config.enabled_views`.
    """
    if is_assembly:
        return dict(raw_views)
    if not getattr(config, "auto_prune_redundant_views", True):
        return dict(raw_views)
    if getattr(config, "custom_view_positions", None):
        return dict(raw_views)

    vf = raw_views.get("FRONT")
    vt = raw_views.get("TOP")
    vl = raw_views.get("LEFT")
    if vf is None or vt is None or vl is None:
        return dict(raw_views)

    fw, fh = float(vf.width), float(vf.height)
    tw, th = float(vt.width), float(vt.height)
    lw, lh = float(vl.width), float(vl.height)
    if min(fw, fh, tw, th, lw, lh) <= 1e-3:
        return dict(raw_views)

    def _close_rel(a: float, b: float, tol: float = 0.02) -> bool:
        return abs(a - b) / max(a, b, 1e-6) <= tol

    # 1. Pure rotational shafts: FRONT & TOP nearly identical (<=2%) and LEFT is circular/concentric
    if (
        _close_rel(fw, tw, 0.02)
        and _close_rel(fh, th, 0.02)
        and _close_rel(lw, lh, 0.02)
        and fw >= fh * 1.15
        and len(vt.circles) <= len(vf.circles)
        and len(vl.circles) >= 2
    ):
        lx0, ly0, lx1, ly1 = vl.bbox_2d
        lcx, lcy = 0.5 * (lx0 + lx1), 0.5 * (ly0 + ly1)
        l_diam = max(lw, lh)
        max_r = max(c.radius for c in vl.circles)
        concentric_tol = max(1.5, 0.03 * l_diam)
        concentric_cnt = sum(
            1 for c in vl.circles
            if abs(c.cx - lcx) <= concentric_tol and abs(c.cy - lcy) <= concentric_tol
        )
        outer_is_circular = abs(2.0 * max_r - l_diam) / l_diam <= 0.03
        if outer_is_circular and concentric_cnt >= 2:
            return {k: v for k, v in raw_views.items() if k != "TOP"}

    # 2. Symmetric flat plates: FRONT & LEFT thin identical rectangles (height < 0.35 * width)
    #    and TOP is square with width == height matching FRONT.width within 2%
    if (
        _close_rel(fw, lw, 0.02)
        and _close_rel(fh, lh, 0.02)
        and _close_rel(tw, th, 0.02)
        and _close_rel(fw, tw, 0.02)
        and fh < 0.35 * fw
        and len(vl.circles) <= len(vf.circles)
        and abs(len(vl.visible_segments) - len(vf.visible_segments)) <= max(2, int(0.15 * max(len(vf.visible_segments), 1)))
    ):
        return {k: v for k, v in raw_views.items() if k != "LEFT"}

    return dict(raw_views)


class StepToDxfPipeline:
    """
    Production CAD Engineering Drawing Orchestrator supporting:
      - Mode 0: `generate_frame_only()` (Standby DXF Template Frame Setup)
      - Mode 1: `refresh_frame_and_layout()` (Instant Frame / Block / Standard / Section A-A / Detail B Refresh — ZERO 3D HLR recalculation)
      - Mode 2: `convert()` (Full Per-File Workspace + HLR Cache + Standard Orthographic + ISO + Sub-Part Decomposition)
      - Mode 3: `convert_single_subpart()` (On-demand detailed manufacturing drawing for any selected assembly part with per-part HLR caching)
    """

    def __init__(self, config: Optional[DrawingConfig] = None) -> None:
        self.config = config or DEFAULT_CONFIG
        self.logger = get_logger("step2dxf.pipeline")
        ensure_builtin_dxf_templates(FRAMES_TEMPLATES_DIR)
        if getattr(self.config, "use_project_workspace", True):
            ensure_project_root_structure(getattr(self.config, "projects_root_dir", "projects"))

    def generate_frame_only(
        self,
        output_dxf_path: Optional[str | Path] = None,
        output_preview_png: Optional[str | Path] = None,
    ) -> ConversionResult:
        tpl_meta = parse_dxf_frame_template(self.config.dxf_template_file)
        self.config.paper_width_mm = tpl_meta.paper_width_mm
        self.config.paper_height_mm = tpl_meta.paper_height_mm
        self.config.paper_margin_left_mm = tpl_meta.margin_left_mm
        self.config.paper_margin_other_mm = tpl_meta.margin_other_mm
        self.config.paper_format = tpl_meta.paper_format
        self.config.dimscale = 1.0

        sheet_w = float(self.config.paper_width_mm)
        sheet_h = float(self.config.paper_height_mm)

        adapter = GbDxfDocumentAdapter(self.config)
        draw_gb_sheet_border_and_title_block(
            adapter,
            sheet_w,
            sheet_h,
            model=None,
            config=self.config,
        )

        out_p = Path(output_dxf_path) if output_dxf_path else DEFAULT_EXPORT_DXF_DIR / f"{self.config.preset_drawing_no}_标准图框.dxf"
        dxf_str = adapter.save_dxf(out_p)

        preview_str = None
        if output_preview_png is not None:
            p_out = render_dxf_preview_image(
                adapter.entities,
                sheet_w,
                sheet_h,
                output_preview_png,
                self.config,
                ezdxf_doc=adapter.ezdxf_doc,
            )
            preview_str = str(p_out)

        placeholder_model = LoadedStepModel(
            file_path="",
            drawing_no=self.config.preset_drawing_no,
            part_name=self.config.preset_part_name,
            material=self.config.material_name,
            shape=None,
            bbox_3d=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
            bom_items=[],
            total_weight_kg=0.0,
        )

        return ConversionResult(
            step_file="",
            dxf_file=str(out_p),
            preview_png=preview_str,
            model=placeholder_model,
            features_3d=FeatureSummary3D(),
            sheet_width_mm=sheet_w,
            sheet_height_mm=sheet_h,
            entities=adapter.entities,
            dimension_blocks=[],
            block_defs=adapter.block_defs,
            block_inserts=adapter.block_inserts,
            dxf_content=dxf_str,
            stats={"visible_lines": 0, "hidden_lines": 0, "circles": 0, "arcs": 0, "hatch_segments": 0, "dimensions": 0},
            elapsed_ms=0.0,
            stage_timings_ms={},
            layer_counts=adapter.count_by_layer(),
            has_dimensions=False,
            hlr_cache_hit=True,
            dim_mode="FRAME_ONLY",
            scale_label=self.config.scale_label or "1:1",
            paper_format=self.config.paper_format,
            dxf_template_file=self.config.dxf_template_file,
            dimscale=float(self.config.dimscale or 1.0),
            paper_width_mm=float(self.config.paper_width_mm),
            paper_height_mm=float(self.config.paper_height_mm),
            paper_margin_left_mm=float(self.config.paper_margin_left_mm),
            paper_margin_other_mm=float(self.config.paper_margin_other_mm),
        )

    def refresh_frame_and_layout(
        self,
        prev_result: ConversionResult,
        include_dimensions: Optional[bool] = None,
    ) -> ConversionResult:
        t0 = time.perf_counter()
        if not prev_result.step_file or not prev_result.raw_views:
            return self.generate_frame_only(output_dxf_path=prev_result.dxf_file)

        use_dims = prev_result.has_dimensions if include_dimensions is None else include_dimensions
        loaded = prev_result.model
        if loaded.solid_index == 0:
            loaded.drawing_no = self.config.preset_drawing_no or loaded.drawing_no
            loaded.part_name = self.config.preset_part_name or loaded.part_name
        loaded.material = self.config.material_name or loaded.material

        if self.config.custom_bom_json_path and Path(self.config.custom_bom_json_path).exists():
            loaded.bom_items = load_bom_items_from_json(self.config.custom_bom_json_path, loaded.bom_items)
            loaded.total_weight_kg = round(sum(it.total_weight_kg for it in loaded.bom_items), 2)

        raw_pool = dict(prev_result.raw_views)
        std_needed = [
            vn for vn in self.config.enabled_views
            if vn in ("FRONT", "TOP", "LEFT", "RIGHT", "BOTTOM", "ISO") and vn not in raw_pool
        ]
        if std_needed and loaded.shape is not None:
            proj_more, _ = project_three_views(
                loaded.shape,
                prev_result.features_3d,
                self.config,
                step_file_path=prev_result.step_file,
                force_recalculate=False,
            )
            for k_m, v_m in proj_more.items():
                if k_m not in raw_pool:
                    raw_pool[k_m] = v_m
        if "SECTION_AA" in self.config.enabled_views:
            front_base = raw_pool.get("FRONT") or raw_pool.get("SECTION_AA") or next(iter(raw_pool.values()))
            raw_pool["SECTION_AA"] = build_section_view_aa(loaded.shape, front_base, self.config, raw_views=raw_pool)
        if "DETAIL_B" in self.config.enabled_views:
            p_key = str(getattr(self.config, "detail_b_parent", "TOP") or "TOP").upper()
            parent_base = raw_pool.get(p_key) or raw_pool.get("TOP") or raw_pool.get("FRONT") or next(iter(raw_pool.values()))
            raw_pool["DETAIL_B"] = build_detail_view_b(parent_base, scale_factor=self.config.detail_b_scale, config=self.config)

        active_raw = {
            k: raw_pool[k] for k in self.config.enabled_views if k in raw_pool
        } or raw_pool
        active_raw = _prune_redundant_views(active_raw, self.config, is_assembly=loaded.is_assembly)

        layout: SheetLayoutResult = layout_orthographic_views(
            active_raw,  # type: ignore
            self.config,
            bom_row_count=len(loaded.bom_items) if loaded.is_assembly else 0,
        )

        eff_dim_mode = prev_result.dim_mode
        if self.config.assembly_dim_policy in ("ASSEMBLY", "PART"):
            eff_dim_mode = self.config.assembly_dim_policy
        elif eff_dim_mode not in ("ASSEMBLY", "PART"):
            eff_dim_mode = "ASSEMBLY" if loaded.is_assembly else "PART"

        planned_dims: List[PlannedDimension] = []
        if use_dims:
            planned_dims = plan_all_dimensions(
                layout,
                prev_result.features_3d,
                self.config,
                drawing_no=loaded.drawing_no,
                model=loaded,
                dim_mode=eff_dim_mode,
            )

        adapter = GbDxfDocumentAdapter(self.config)
        vis_count = 0
        hid_count = 0
        cir_count = 0
        arc_count = 0
        hatch_count = 0

        for _vn, pv in layout.placed_views.items():
            for s in pv.visible_segments:
                lyr = s.layer if s.layer else "VISIBLE"
                if lyr == "SECTION_HATCH":
                    if not self.config.enable_section_hatch:
                        continue
                    hatch_count += 1
                adapter.add_line(s.x1, s.y1, s.x2, s.y2, layer=lyr)
                vis_count += 1
            if _vn == "SECTION_AA" and self.config.enable_section_hatch:
                try:
                    from engine.section_slicer import _build_view_silhouette_polygon
                    vis_only = [s for s in pv.visible_segments if (s.layer or "VISIBLE") == "VISIBLE"]
                    poly = _build_view_silhouette_polygon(vis_only)
                    loops = []
                    if poly is not None and not poly.is_empty:
                        geoms = list(poly.geoms) if hasattr(poly, "geoms") else [poly]
                        for g in geoms:
                            if hasattr(g, "exterior"):
                                loops.append(list(g.exterior.coords))
                    if not loops and pv.bbox_sheet:
                        bx0, by0, bx1, by1 = pv.bbox_sheet
                        loops = [[(bx0, by0), (bx1, by0), (bx1, by1), (bx0, by1)]]
                    if loops:
                        adapter.add_native_hatch(
                            loops,
                            pattern_name=getattr(self.config, "section_hatch_pattern", "ANSI31"),
                            scale=max(0.5, self.config.effective_annot_scale()),
                            angle=45.0,
                            layer="SECTION_HATCH",
                        )
                except Exception:
                    pass
            suppress_asm_hid = (
                bool(getattr(loaded, "is_assembly", False))
                and len(getattr(loaded, "bom_items", []) or []) >= 10
                and not bool(getattr(self.config, "assembly_force_hidden_lines", False))
            )
            if bool(getattr(self.config, "show_hidden_lines", True)) and not suppress_asm_hid:
                for s in pv.hidden_segments:
                    adapter.add_line(s.x1, s.y1, s.x2, s.y2, layer=s.layer or "HIDDEN")
                    hid_count += 1
            for s in pv.center_segments:
                adapter.add_line(s.x1, s.y1, s.x2, s.y2, layer=s.layer or "CENTER")
            for c in pv.circles:
                adapter.add_circle(c.cx, c.cy, c.radius, layer=c.layer or "VISIBLE")
                cir_count += 1
            for a in pv.arcs:
                adapter.add_arc(a.cx, a.cy, a.radius, a.start_angle_deg, a.end_angle_deg, layer=a.layer or "VISIBLE")
                arc_count += 1

        if use_dims and planned_dims:
            compile_dimensions_to_adapter(adapter, planned_dims, self.config)

        orig_bom_flag = self.config.enable_bom_table
        if not loaded.is_assembly and not self.config.custom_bom_rows:
            self.config.enable_bom_table = False
        try:
            draw_gb_sheet_border_and_title_block(
                adapter,
                layout.sheet_width_mm,
                layout.sheet_height_mm,
                loaded,
                self.config,
            )
        finally:
            self.config.enable_bom_table = orig_bom_flag

        out_p = Path(prev_result.dxf_file) if prev_result.dxf_file else DEFAULT_EXPORT_DXF_DIR / f"{loaded.drawing_no}.dxf"
        dxf_str = adapter.save_dxf(out_p)
        elapsed = (time.perf_counter() - t0) * 1000.0

        return ConversionResult(
            step_file=prev_result.step_file,
            dxf_file=str(out_p),
            preview_png=prev_result.preview_png,
            model=loaded,
            features_3d=prev_result.features_3d,
            sheet_width_mm=layout.sheet_width_mm,
            sheet_height_mm=layout.sheet_height_mm,
            entities=adapter.entities,
            dimension_blocks=adapter.dimension_blocks,
            block_defs=adapter.block_defs,
            block_inserts=adapter.block_inserts,
            dxf_content=dxf_str,
            stats={
                "visible_lines": vis_count,
                "hidden_lines": hid_count,
                "circles": cir_count,
                "arcs": arc_count,
                "hatch_segments": hatch_count,
                "dimensions": len(adapter.dimension_blocks),
            },
            elapsed_ms=elapsed,
            stage_timings_ms={"LAYOUT_AND_FRAME": elapsed},
            layer_counts=adapter.count_by_layer(),
            placed_views={k: v for k, v in layout.placed_views.items()},
            raw_views=raw_pool,
            forbidden_zones=layout.forbidden_zones,
            has_dimensions=use_dims,
            hlr_cache_hit=True,
            dim_mode=eff_dim_mode,
            part_drawings=list(prev_result.part_drawings),
            scale_label=layout.scale_label,
            workspace_dir=prev_result.workspace_dir,
            color_pdf_file=prev_result.color_pdf_file,
            bw_pdf_file=prev_result.bw_pdf_file,
            bom_json_file=prev_result.bom_json_file,
            paper_format=self.config.paper_format,
            dxf_template_file=self.config.dxf_template_file,
            dimscale=float(self.config.dimscale or 1.0),
            paper_width_mm=float(self.config.paper_width_mm),
            paper_height_mm=float(self.config.paper_height_mm),
            paper_margin_left_mm=float(self.config.paper_margin_left_mm),
            paper_margin_other_mm=float(self.config.paper_margin_other_mm),
        )

    refresh_layout_and_annotations = refresh_frame_and_layout

    def _convert_loaded_model_single_sheet(
        self,
        loaded: LoadedStepModel,
        step_file_for_cache: str | Path,
        out_p: Path,
        output_preview_png: Optional[str | Path],
        include_dimensions: bool,
        dim_mode: str,
        cfg: DrawingConfig,
        cached_features: Optional[FeatureSummary3D] = None,
        cached_raw_views: Optional[Dict[ViewName, ProjectedView2D]] = None,
        tracker: Optional[ProgressTracker] = None,
        ws_paths: Optional[ModelWorkspacePaths] = None,
        force_recalculate_hlr: bool = False,
        export_color_pdf: Optional[bool] = None,
        export_bw_pdf: Optional[bool] = None,
    ) -> ConversionResult:
        t0 = time.perf_counter()
        features_3d = cached_features or recognize_3d_features(loaded.shape)

        _suppress_asm_hid = (
            bool(getattr(loaded, "is_assembly", False))
            and len(getattr(loaded, "bom_items", []) or []) >= 10
            and not bool(getattr(cfg, "assembly_force_hidden_lines", False))
        )
        _skip_hid = (not bool(getattr(cfg, "show_hidden_lines", True))) or _suppress_asm_hid
        if cached_raw_views and not force_recalculate_hlr and all(v in cached_raw_views for v in cfg.enabled_views):
            raw_views = {k: cached_raw_views[k] for k in cfg.enabled_views if k in cached_raw_views}
            hlr_from_cache = True
        else:
            raw_views, hlr_from_cache = project_three_views(
                loaded.shape,
                features_3d,
                cfg,
                step_file_path=step_file_for_cache,
                cache_dir=ws_paths.cache_hlr_dir if ws_paths else None,
                force_recalculate=force_recalculate_hlr,
                skip_hidden_lines=_skip_hid,
            )

        if loaded.solid_index == 0:
            if loaded.drawing_no not in ("", "GB-0001"):
                cfg.preset_drawing_no = loaded.drawing_no
            if loaded.part_name not in ("", "机械零件", "工程结构件"):
                cfg.preset_part_name = loaded.part_name
            cfg.sync_block_attrs_from_fields()

        bom_rows_cnt = len(loaded.bom_items) if (loaded.is_assembly or cfg.custom_bom_rows) else 0
        active_views = _prune_redundant_views(raw_views, cfg, is_assembly=loaded.is_assembly)
        active_views = apply_broken_view_if_needed(active_views, cfg, is_assembly=loaded.is_assembly, source_size_xyz=loaded.size_xyz)
        # Keep raw_views updated for broken views while preserving unpruned views in raw_views cache
        for _k_av, _v_av in active_views.items():
            raw_views[_k_av] = _v_av
        layout: SheetLayoutResult = layout_orthographic_views(
            active_views,
            cfg,
            bom_row_count=bom_rows_cnt,
        )

        planned_dims: List[PlannedDimension] = []
        if include_dimensions and dim_mode != "NONE":
            planned_dims = plan_all_dimensions(
                layout,
                features_3d,
                cfg,
                drawing_no=loaded.drawing_no,
                model=loaded,
                dim_mode=dim_mode,
            )

        adapter = GbDxfDocumentAdapter(cfg)
        vis_count = 0
        hid_count = 0
        cir_count = 0
        arc_count = 0
        hatch_count = 0

        for _vn, pv in layout.placed_views.items():
            for s in pv.visible_segments:
                lyr = s.layer if s.layer else "VISIBLE"
                if lyr == "SECTION_HATCH":
                    if not cfg.enable_section_hatch:
                        continue
                    hatch_count += 1
                adapter.add_line(s.x1, s.y1, s.x2, s.y2, layer=lyr)
                vis_count += 1
            suppress_asm_hid = (
                bool(getattr(loaded, "is_assembly", False))
                and len(getattr(loaded, "bom_items", []) or []) >= 10
                and not bool(getattr(cfg, "assembly_force_hidden_lines", False))
            )
            if bool(getattr(cfg, "show_hidden_lines", True)) and not suppress_asm_hid:
                for s in pv.hidden_segments:
                    adapter.add_line(s.x1, s.y1, s.x2, s.y2, layer=s.layer or "HIDDEN")
                    hid_count += 1
            for s in pv.center_segments:
                adapter.add_line(s.x1, s.y1, s.x2, s.y2, layer=s.layer or "CENTER")
            for c in pv.circles:
                adapter.add_circle(c.cx, c.cy, c.radius, layer=c.layer or "VISIBLE")
                cir_count += 1
            for a in pv.arcs:
                adapter.add_arc(a.cx, a.cy, a.radius, a.start_angle_deg, a.end_angle_deg, layer=a.layer or "VISIBLE")
                arc_count += 1

        if include_dimensions and planned_dims:
            compile_dimensions_to_adapter(adapter, planned_dims, cfg)
            draw_coordinate_hole_table(
                adapter=adapter,
                placed_views=layout.placed_views,
                forbidden_zones=layout.forbidden_zones,
                sheet_w=layout.sheet_width_mm,
                sheet_h=layout.sheet_height_mm,
                config=cfg,
                is_assembly=loaded.is_assembly,
                planned_dims=planned_dims,
            )

        orig_bom_flag = cfg.enable_bom_table
        if not loaded.is_assembly and not cfg.custom_bom_rows:
            cfg.enable_bom_table = False
        try:
            draw_gb_sheet_border_and_title_block(
                adapter,
                layout.sheet_width_mm,
                layout.sheet_height_mm,
                loaded,
                cfg,
            )
        finally:
            cfg.enable_bom_table = orig_bom_flag

        dxf_str = adapter.save_dxf(out_p)
        if ws_paths is not None:
            ws_dxf_target = ws_paths.exports_dxf_dir / out_p.name
            if ws_dxf_target.resolve() != out_p.resolve():
                try:
                    shutil.copy2(out_p, ws_dxf_target)
                except Exception:
                    pass

        preview_str = None
        if output_preview_png is not None:
            p_out = render_dxf_preview_image(
                adapter.entities,
                layout.sheet_width_mm,
                layout.sheet_height_mm,
                output_preview_png,
                cfg,
                ezdxf_doc=adapter.ezdxf_doc,
            )
            preview_str = str(p_out)
            if ws_paths is not None:
                ws_png_target = ws_paths.exports_previews_dir / Path(output_preview_png).name
                if ws_png_target.resolve() != Path(output_preview_png).resolve():
                    try:
                        shutil.copy2(p_out, ws_png_target)
                    except Exception:
                        pass

        pdf_mode_cfg = str(getattr(cfg, "pdf_export_mode", "BOTH") or "BOTH").upper()
        auto_pdf_enabled = bool(getattr(cfg, "export_pdf_on_convert", False)) and pdf_mode_cfg != "NONE"
        eff_color_pdf = (auto_pdf_enabled and pdf_mode_cfg in ("COLOR", "BOTH")) if export_color_pdf is None else bool(export_color_pdf)
        eff_bw_pdf = (auto_pdf_enabled and pdf_mode_cfg in ("BW", "MONOCHROME", "BOTH")) if export_bw_pdf is None else bool(export_bw_pdf)

        if preview_str is None and getattr(cfg, "export_png_on_convert", False):
            auto_png_p = out_p.with_name(f"{out_p.stem}_preview.png")
            p_out = render_dxf_preview_image(
                adapter.entities,
                layout.sheet_width_mm,
                layout.sheet_height_mm,
                auto_png_p,
                cfg,
                ezdxf_doc=adapter.ezdxf_doc,
            )
            preview_str = str(p_out)

        color_pdf_str: Optional[str] = None
        bw_pdf_str: Optional[str] = None
        if eff_color_pdf:
            pdf_c_out = out_p.with_name(f"{out_p.stem}_color.pdf")
            export_drawing_to_pdf(adapter.entities, layout.sheet_width_mm, layout.sheet_height_mm, pdf_c_out, cfg, color_mode="COLOR")
            color_pdf_str = str(pdf_c_out)
            if ws_paths is not None:
                ws_pdf_c = ws_paths.exports_pdf_dir / pdf_c_out.name
                if ws_pdf_c.resolve() != pdf_c_out.resolve():
                    try:
                        shutil.copy2(pdf_c_out, ws_pdf_c)
                    except Exception:
                        pass
        if eff_bw_pdf:
            pdf_bw_out = out_p.with_name(f"{out_p.stem}_bw.pdf")
            export_drawing_to_pdf(adapter.entities, layout.sheet_width_mm, layout.sheet_height_mm, pdf_bw_out, cfg, color_mode="MONOCHROME")
            bw_pdf_str = str(pdf_bw_out)
            if ws_paths is not None:
                ws_pdf_bw = ws_paths.exports_pdf_dir / pdf_bw_out.name
                if ws_pdf_bw.resolve() != pdf_bw_out.resolve():
                    try:
                        shutil.copy2(pdf_bw_out, ws_pdf_bw)
                    except Exception:
                        pass

        elapsed = (time.perf_counter() - t0) * 1000.0
        return ConversionResult(
            step_file=str(loaded.file_path),
            dxf_file=str(out_p),
            preview_png=preview_str,
            model=loaded,
            features_3d=features_3d,
            sheet_width_mm=layout.sheet_width_mm,
            sheet_height_mm=layout.sheet_height_mm,
            entities=adapter.entities,
            dimension_blocks=adapter.dimension_blocks,
            block_defs=adapter.block_defs,
            block_inserts=adapter.block_inserts,
            dxf_content=dxf_str,
            stats={
                "visible_lines": vis_count,
                "hidden_lines": hid_count,
                "circles": cir_count,
                "arcs": arc_count,
                "hatch_segments": hatch_count,
                "dimensions": len(adapter.dimension_blocks),
            },
            elapsed_ms=elapsed,
            stage_timings_ms={"TOTAL": elapsed},
            layer_counts=adapter.count_by_layer(),
            placed_views={k: v for k, v in layout.placed_views.items()},
            raw_views=raw_views,
            forbidden_zones=layout.forbidden_zones,
            has_dimensions=include_dimensions,
            hlr_cache_hit=hlr_from_cache,
            dim_mode=dim_mode,
            scale_label=layout.scale_label,
            workspace_dir=str(ws_paths.model_dir) if ws_paths else "",
            color_pdf_file=color_pdf_str,
            bw_pdf_file=bw_pdf_str,
            bom_json_file=str(ws_paths.bom_items_json) if ws_paths else None,
            paper_format=cfg.paper_format,
            dxf_template_file=cfg.dxf_template_file,
            dimscale=float(cfg.dimscale or 1.0),
            paper_width_mm=float(cfg.paper_width_mm),
            paper_height_mm=float(cfg.paper_height_mm),
            paper_margin_left_mm=float(cfg.paper_margin_left_mm),
            paper_margin_other_mm=float(cfg.paper_margin_other_mm),
        )

    def convert_single_subpart(
        self,
        assembly_model: LoadedStepModel,
        part_seq: int,
        output_dxf_path: Optional[str | Path] = None,
        force_recalculate_hlr: bool = False,
        output_preview_png: Optional[str | Path] = None,
        include_dimensions: bool = True,
        export_color_pdf: Optional[bool] = None,
        export_bw_pdf: Optional[bool] = None,
    ) -> ConversionResult:
        """
        Generate the detailed manufacturing drawing (`dim_mode = 'PART'`) for a single sub-part (`part_seq`)
        of an assembly, with per-part HLR caching (`part{seq}_FRONT.json`, etc.).
        """
        part_spec = next((it for it in assembly_model.bom_items if it.seq == part_seq), None)
        if part_spec is None:
            raise ValueError(f"Assembly part seq={part_seq} not found in BOM")

        if part_spec.part_shape is None:
            raise ValueError(f"Original geometry for BOM seq={part_seq} is unavailable")
        sub_shape = part_spec.part_shape
        bounds = part_spec.bbox
        occ = get_occ_shape(sub_shape)
        if occ is not None:
            # The assembly BOM uses the native optimal envelope for indexing.
            # Detail drawing may additionally prove trimmed surface extrema.
            bounds = compute_exact_bbox_pyocc(occ, optimal=True)
            if isinstance(sub_shape, dict):
                sub_shape = {**sub_shape, "bbox": bounds}

        # The automatically generated assembly row name includes its
        # indexing envelope. Do not repeat that approximate size on the
        # actual occurrence detail title (e.g. a thin curved washer).
        detail_spec = copy.copy(part_spec)
        detail_spec.bbox = bounds
        detail_spec.part_shape = sub_shape
        prior_suffix = f" {part_spec.thickness:g}×{part_spec.width:g}×{part_spec.length:g}"
        true_dims = sorted(max(0.0, bounds[i+3]-bounds[i]) for i in range(3))
        detail_spec.thickness, detail_spec.width, detail_spec.length = (round(x, 3) for x in true_dims)
        if part_spec.name.endswith(prior_suffix):
            detail_spec.name = part_spec.name[:-len(prior_suffix)] + " " + "×".join(
                f"{x:.3f}".rstrip("0").rstrip(".") for x in true_dims)

        ws_paths: Optional[ModelWorkspacePaths] = None
        if getattr(self.config, "use_project_workspace", True) and assembly_model.file_path:
            ws_paths = init_model_workspace(assembly_model.file_path, self.config.projects_root_dir)

        sub_model = LoadedStepModel(
            file_path=assembly_model.file_path,
            drawing_no=part_spec.code,
            part_name=detail_spec.name,
            material=part_spec.material,
            shape=sub_shape,
            bbox_3d=bounds,
            bom_items=[detail_spec],
            total_weight_kg=part_spec.unit_weight_kg,
            solid_index=part_seq,
        )

        sub_cfg = copy.deepcopy(self.config)
        sub_cfg.preset_drawing_no = part_spec.code
        sub_cfg.preset_part_name = detail_spec.name
        sub_cfg.material_name = part_spec.material
        sub_cfg.enable_bom_table = False
        sub_cfg.enabled_views = [v for v in self.config.enabled_views if v not in ("SECTION_AA", "DETAIL_B")] or ["FRONT", "TOP", "LEFT", "ISO"]
        sub_cfg.custom_view_positions.clear()
        sub_cfg.sync_block_attrs_from_fields()

        safe_name = detail_spec.name.replace("/", "_").replace(" ", "_")
        if output_dxf_path:
            out_p = Path(output_dxf_path)
        elif ws_paths is not None:
            out_p = ws_paths.exports_dxf_dir / f"{part_spec.code}_{safe_name}_零件图.dxf"
        else:
            out_p = DEFAULT_EXPORT_DXF_DIR / f"{part_spec.code}_{safe_name}_零件图.dxf"

        cache_tag = f"{assembly_model.file_path}#part_{part_seq}_{part_spec.code}"
        return self._convert_loaded_model_single_sheet(
            loaded=sub_model,
            step_file_for_cache=cache_tag,
            out_p=out_p,
            output_preview_png=output_preview_png,
            include_dimensions=include_dimensions,
            dim_mode="PART",
            cfg=sub_cfg,
            ws_paths=ws_paths,
            force_recalculate_hlr=force_recalculate_hlr,
            export_color_pdf=export_color_pdf,
            export_bw_pdf=export_bw_pdf,
        )

    def convert(
        self,
        step_path: str | Path,
        output_dxf_path: Optional[str | Path] = None,
        output_preview_png: Optional[str | Path] = None,
        include_dimensions: bool = True,
        generate_subparts: Optional[bool] = None,
        force_recalculate_hlr: bool = False,
        export_color_pdf: Optional[bool] = None,
        export_bw_pdf: Optional[bool] = None,
        custom_bom_json: Optional[str | Path] = None,
        part_seq: int = 0,
        dim_policy: Optional[str] = None,
        cached_model: Optional[LoadedStepModel] = None,
        cached_features: Optional[FeatureSummary3D] = None,
        cached_raw_views: Optional[Dict[ViewName, ProjectedView2D]] = None,
        progress_callback: Optional[ProgressCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        batch_index: int = 1,
        batch_total: int = 1,
    ) -> ConversionResult:
        t_start = time.perf_counter()
        tracker = ProgressTracker(
            callback=progress_callback,
            cancel_event=cancel_event,
            batch_index=batch_index,
            batch_total=batch_total,
        )

        p_stp = Path(step_path)
        ws_paths: Optional[ModelWorkspacePaths] = None
        if getattr(self.config, "use_project_workspace", True) and p_stp.exists():
            ws_paths = init_model_workspace(p_stp, self.config.projects_root_dir)
            self.config.save_json(ws_paths.drawing_config_json)

        tracker.begin_stage(PipelineStage.STEP_IMPORT, f"正在读取 STEP 模型: {p_stp.name}")
        cache_key = None
        use_dno = None if "_" in p_stp.stem else self.config.preset_drawing_no
        use_pname = None if "_" in p_stp.stem else self.config.preset_part_name
        # Source-derived rows depend on these values, even with identical geometry.
        if p_stp.exists():
            cache_key = (compute_loaded_model_cache_key(p_stp), use_dno, use_pname,
                         self.config.material_name, self.config.steel_density_kg_mm3)

        # The GUI may pass a previously displayed model. Its source snapshot
        # must still match before any geometry or raw projections are reused.
        if cached_model is not None and (not cache_key or cached_model.source_identity != cache_key[0]):
            cached_model = None
            cached_features = None
            cached_raw_views = None

        cached_pair = None
        if cache_key and not force_recalculate_hlr and cached_model is None:
            cached_pair = _LOADED_MODEL_CACHE.get(cache_key)

        if cached_model is not None and not force_recalculate_hlr:
            loaded = _clone_loaded_for_source(cached_model, step_path)
            features_3d = cached_features or recognize_3d_features(loaded.shape)
        elif cached_pair is not None:
            loaded_cached, feat_cached = cached_pair
            loaded = _clone_loaded_for_source(loaded_cached, step_path)
            features_3d = feat_cached
        else:
            loaded = load_step_model(
                step_path,
                drawing_no=use_dno,
                part_name=use_pname,
                material=self.config.material_name,
                density_kg_mm3=self.config.steel_density_kg_mm3,
            )
            if cache_key:
                if compute_loaded_model_cache_key(p_stp) != cache_key[0]:
                    raise OSError(f"STEP source changed during native import: {p_stp}")
                loaded.source_identity = cache_key[0]
            tracker.begin_stage(PipelineStage.FEATURE_3D, "正在提取三维特征与 BOM 清单...")
            # A selected-occurrence sheet is independent of assembly-level
            # features. Avoid expensive global recognition in this path.
            if not part_seq:
                features_3d = cached_features or recognize_3d_features(loaded.shape)
                if cache_key:
                    _LOADED_MODEL_CACHE[cache_key] = (_clone_loaded_for_source(loaded, step_path), features_3d)

        bom_override = str(custom_bom_json) if custom_bom_json else self.config.custom_bom_json_path
        if part_seq and (bom_override or self.config.custom_bom_rows):
            raise ValueError("Selected detail must refer to original BOM; custom BOM cannot select a source occurrence")
        if bom_override and Path(bom_override).exists():
            loaded.bom_items = load_bom_items_from_json(bom_override, loaded.bom_items)
            loaded.total_weight_kg = round(sum(it.total_weight_kg for it in loaded.bom_items), 2)
        if ws_paths is not None:
            save_bom_items_to_json(loaded.bom_items, ws_paths.bom_items_json)

        if part_seq and int(part_seq) > 0:
            return self.convert_single_subpart(
                assembly_model=loaded,
                part_seq=int(part_seq),
                output_dxf_path=output_dxf_path,
                force_recalculate_hlr=force_recalculate_hlr,
                output_preview_png=output_preview_png,
                include_dimensions=include_dimensions,
                export_color_pdf=export_color_pdf,
                export_bw_pdf=export_bw_pdf,
            )

        if output_dxf_path is not None:
            out_p = Path(output_dxf_path)
        elif ws_paths is not None:
            out_p = ws_paths.exports_dxf_dir / f"{p_stp.stem}.dxf"
        else:
            out_p = DEFAULT_EXPORT_DXF_DIR / f"{p_stp.stem}.dxf"

        eff_policy = (dim_policy or self.config.assembly_dim_policy or "AUTO").upper()
        if eff_policy == "ASSEMBLY":
            master_dim_mode = "ASSEMBLY"
        elif eff_policy == "PART":
            master_dim_mode = "PART"
        else:
            master_dim_mode = "ASSEMBLY" if loaded.is_assembly else "PART"

        tracker.begin_stage(PipelineStage.HLR_PROJECTION, "正在计算 2D 消隐投影与视图布局...")
        master_res = self._convert_loaded_model_single_sheet(
            loaded=loaded,
            step_file_for_cache=step_path,
            out_p=out_p,
            output_preview_png=output_preview_png,
            include_dimensions=include_dimensions,
            dim_mode=master_dim_mode,
            cfg=self.config,
            cached_features=features_3d,
            cached_raw_views=cached_raw_views,
            tracker=tracker,
            ws_paths=ws_paths,
            force_recalculate_hlr=force_recalculate_hlr,
            export_color_pdf=export_color_pdf,
            export_bw_pdf=export_bw_pdf,
        )

        # Optional Multi-Sheet Splitting (disabled by default; only runs if explicitly enabled by caller/config)
        bx0, by0, bz0, bx1, by1, bz1 = loaded.bbox_3d
        max_span_3d = max(bx1 - bx0, by1 - by0, bz1 - bz0)
        is_very_complex = (
            bool(getattr(self.config, "auto_split_complex_sheets", False))
            and include_dimensions
            and (
                len(loaded.bom_items) >= 8
                or len(self.config.enabled_views) >= 6
                or (loaded.is_assembly and max_span_3d >= 600.0)
            )
        )
        if is_very_complex:
            sheet2_cfg = copy.deepcopy(self.config)
            sheet2_cfg.enabled_views = ["SECTION_AA", "TOP", "DETAIL_B"]
            sheet2_cfg.custom_view_positions.clear()
            sheet2_model = copy.copy(loaded)
            sheet2_model.drawing_no = f"{loaded.drawing_no}-02"
            sheet2_model.part_name = f"{loaded.part_name} (剖视与局部详图)"
            sheet2_cfg.preset_drawing_no = sheet2_model.drawing_no
            sheet2_cfg.preset_part_name = sheet2_model.part_name
            sheet2_cfg.sync_block_attrs_from_fields()
            sheet2_out = out_p.with_name(f"{out_p.stem}_02_剖视与局部详图.dxf")
            sheet2_res = self._convert_loaded_model_single_sheet(
                loaded=sheet2_model,
                step_file_for_cache=f"{step_path}#sheet2_section_detail",
                out_p=sheet2_out,
                output_preview_png=None,
                include_dimensions=True,
                dim_mode=master_dim_mode,
                cfg=sheet2_cfg,
                cached_features=features_3d,
                ws_paths=ws_paths,
                force_recalculate_hlr=force_recalculate_hlr,
                export_color_pdf=export_color_pdf,
                export_bw_pdf=export_bw_pdf,
            )
            master_res.part_drawings.append(sheet2_res)

        do_subparts = self.config.generate_subpart_drawings if generate_subparts is None else generate_subparts
        if loaded.is_assembly and do_subparts and len(loaded.bom_items) > 1:
            for idx, part_spec in enumerate(loaded.bom_items, start=1):
                safe_name = part_spec.name.replace("/", "_").replace(" ", "_")
                part_dxf_path = out_p.with_name(f"{out_p.stem}_零件{idx}_{part_spec.code}_{safe_name}.dxf")
                p_res = self.convert_single_subpart(
                    assembly_model=loaded,
                    part_seq=part_spec.seq,
                    output_dxf_path=part_dxf_path,
                    force_recalculate_hlr=force_recalculate_hlr,
                )
                master_res.part_drawings.append(p_res)

        master_res.elapsed_ms = (time.perf_counter() - t_start) * 1000.0
        tracker.complete(f"出图完成: {out_p.name} ({master_res.elapsed_ms:.0f} ms)")
        return master_res


def convert_step_to_gb_dxf(
    step_path: str | Path,
    output_dxf_path: str | Path,
    output_preview_png: Optional[str | Path] = None,
    drawing_no: str = "GB-0001",
    part_name: str = "机械零件",
    material: str = "45钢",
    config: Optional[DrawingConfig] = None,
    progress_callback: Optional[ProgressCallback] = None,
    cancel_event: Optional[threading.Event] = None,
) -> ConversionResult:
    cfg = copy.deepcopy(config) if config is not None else DrawingConfig()
    cfg.preset_drawing_no = drawing_no
    cfg.preset_part_name = part_name
    cfg.material_name = material
    cfg.sync_block_attrs_from_fields()
    pipeline = StepToDxfPipeline(cfg)
    return pipeline.convert(
        step_path=step_path,
        output_dxf_path=output_dxf_path,
        output_preview_png=output_preview_png,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
    )

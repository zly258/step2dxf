"""Background conversion / export-all helpers extracted from the workbench window."""

import copy
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QThread, Signal

from core.config_manager import DrawingConfig
from core.models import ConversionResult
from dxf.layer_dxf_writer import merge_sheets_horizontally_to_dxf, write_gb_dxf_document
from dxf.pdf_exporter import export_multi_sheet_pdf
from engine.pipeline_runner import StepToDxfPipeline

def _qthread_start_or_run(worker: QThread) -> None:
    """Start a single background QThread so the UI stays responsive and LoadingOverlay animates."""
    started_async = False
    start_fn = getattr(worker, "start", None)
    if callable(start_fn):
        try:
            start_fn()
            is_running = getattr(worker, "isRunning", None)
            if callable(is_running) and bool(is_running()):
                started_async = True
        except Exception:
            started_async = False
    if not started_async:
        worker.run()


def perform_export_all_dxf(
    config: DrawingConfig,
    out_dir: Path,
    master: Optional[ConversionResult],
    subpart_cache: Dict[int, ConversionResult],
    selected_step_path: Optional[Path] = None,
    progress_callback: Optional[Any] = None,
    merge_single_dxf: bool = False,
) -> Tuple[List[Path], ConversionResult, Dict[int, ConversionResult]]:
    """Write the assembly sheet plus every BOM part DXF. Safe to call from a worker or a test."""
    pipeline = StepToDxfPipeline(config)
    if master is None or not master.step_file:
        if selected_step_path is not None and selected_step_path.exists():
            master = pipeline.convert(selected_step_path, include_dimensions=True, generate_subparts=False)
        elif master is None:
            raise ValueError("没有可导出的图纸结果")
    assert master is not None
    if not master.has_dimensions and master.step_file:
        master = pipeline.refresh_frame_and_layout(master, include_dimensions=True)

    cache_out = dict(subpart_cache)
    exported_files: List[Path] = []
    safe_master_name = f"{master.model.drawing_no}_{master.model.part_name}".replace("/", "_").replace(" ", "_")
    master_dxf_path = out_dir / f"{safe_master_name}.dxf"
    master_cfg = copy.deepcopy(config)
    master_cfg.scale_label = master.scale_label
    master_cfg.preset_drawing_no = master.model.drawing_no
    master_cfg.preset_part_name = master.model.part_name
    master_cfg.sync_block_attrs_from_fields()
    write_gb_dxf_document(
        master_dxf_path,
        master.entities,
        master.dimension_blocks,
        master_cfg,
        block_defs=getattr(master, "block_defs", None),
        block_inserts=getattr(master, "block_inserts", None),
    )
    exported_files.append(master_dxf_path)

    for p_res in master.part_drawings:
        if p_res.model.solid_index == 0:
            s_name = f"{p_res.model.drawing_no}_{p_res.model.part_name}".replace("/", "_").replace(" ", "_")
            s_path = out_dir / f"{s_name}.dxf"
            write_gb_dxf_document(
                s_path,
                getattr(p_res, "entities", None) or [],
                getattr(p_res, "dimension_blocks", None) or [],
                master_cfg,
                block_defs=getattr(p_res, "block_defs", None),
                block_inserts=getattr(p_res, "block_inserts", None),
                dxf_text=p_res.dxf_content,
            )
            exported_files.append(s_path)
    for c_key, c_res in sorted(cache_out.items()):
        if c_key >= 2000 and c_res is not None:
            c_name = f"{c_res.model.drawing_no}_{c_res.model.part_name}".replace("/", "_").replace(" ", "_")
            c_path = out_dir / f"{c_name}.dxf"
            write_gb_dxf_document(
                c_path,
                getattr(c_res, "entities", None) or [],
                getattr(c_res, "dimension_blocks", None) or [],
                master_cfg,
                block_defs=getattr(c_res, "block_defs", None),
                block_inserts=getattr(c_res, "block_inserts", None),
                dxf_text=c_res.dxf_content,
            )
            exported_files.append(c_path)

    if master.model.is_assembly and len(master.model.bom_items) > 0:
        total_parts = len(master.model.bom_items)
        for idx, part_spec in enumerate(master.model.bom_items, start=1):
            pct = int(round(15.0 + 85.0 * (idx / max(1, total_parts))))
            detail = f"[{idx}/{total_parts}] 正在生成并导出零件 DXF: {part_spec.code} {part_spec.name}..."
            if progress_callback is not None:
                progress_callback(type("ProgressEvt", (), {"overall_percent": float(pct), "detail": detail})())

            safe_p_name = part_spec.name.replace("/", "_").replace(" ", "_")
            part_file_path = out_dir / f"{part_spec.code}_{safe_p_name}.dxf"
            if part_spec.seq in cache_out:
                sub_res = cache_out[part_spec.seq]
                write_gb_dxf_document(
                    part_file_path,
                    getattr(sub_res, "entities", None) or [],
                    getattr(sub_res, "dimension_blocks", None) or [],
                    master_cfg,
                    block_defs=getattr(sub_res, "block_defs", None),
                    block_inserts=getattr(sub_res, "block_inserts", None),
                    dxf_text=sub_res.dxf_content,
                )
            else:
                sub_res = pipeline.convert_single_subpart(
                    assembly_model=master.model,
                    part_seq=part_spec.seq,
                    output_dxf_path=part_file_path,
                )
                cache_out[part_spec.seq] = sub_res
            exported_files.append(part_file_path)

    if merge_single_dxf:
        all_sheets: List[ConversionResult] = [master]
        for p_res in master.part_drawings:
            if p_res.model.solid_index == 0:
                all_sheets.append(p_res)
        for c_key, c_res in sorted(cache_out.items()):
            if c_key >= 2000 and c_res is not None:
                all_sheets.append(c_res)
        if master.model.is_assembly and len(master.model.bom_items) > 0:
            for part_spec in master.model.bom_items:
                if part_spec.seq in cache_out and cache_out[part_spec.seq] is not None:
                    all_sheets.append(cache_out[part_spec.seq])
        merged_dxf_text = merge_sheets_horizontally_to_dxf(all_sheets, master_cfg, gap_mm=40.0)
        merged_path = out_dir / f"{safe_master_name}_全部合并.dxf"
        write_gb_dxf_document(
            merged_path,
            [],
            [],
            master_cfg,
            dxf_text=merged_dxf_text,
        )
        # Clean up individual files when user requested single merged DXF
        for fp in exported_files:
            if fp != merged_path and fp.exists():
                try:
                    fp.unlink()
                except Exception:
                    pass
        return [merged_path], master, cache_out

    return exported_files, master, cache_out


class StepConvertWorker(QThread):
    """Background QThread running convert, frame refresh, or export-all."""

    progress_signal = Signal(object)
    finished_signal = Signal(object)
    error_signal = Signal(str)

    def __init__(
        self,
        config: DrawingConfig,
        step_path: Path,
        out_dxf_path: Path,
        include_dimensions: bool = True,
        cached_res: Optional[ConversionResult] = None,
        force_hlr: bool = False,
        mode: str = "convert",
        invalidate_raw_views: Optional[Tuple[str, ...]] = None,
        export_dir: Optional[Path] = None,
        subpart_cache: Optional[Dict[int, ConversionResult]] = None,
        refresh_style: str = "frame",
        merge_single_dxf: bool = False,
        lock_sheet_layout: bool = False,
    ) -> None:
        super().__init__()
        self.config = copy.deepcopy(config)
        self.step_path = step_path
        self.out_dxf_path = out_dxf_path
        self.include_dimensions = include_dimensions
        self.cached_res = cached_res
        self.force_hlr = force_hlr
        self.mode = mode
        self.invalidate_raw_views = tuple(invalidate_raw_views or ())
        self.export_dir = export_dir
        self.subpart_cache: Dict[int, ConversionResult] = dict(subpart_cache) if subpart_cache is not None else {}
        self.refresh_style = refresh_style
        self.merge_single_dxf = bool(merge_single_dxf)
        self.lock_sheet_layout = bool(lock_sheet_layout)

    def _apply_locked_sheet_state(self, src: Optional[ConversionResult]) -> None:
        """Lock paper format, template, scale, and placed view positions/scales from `src`
        so annotation generation or drag refreshes NEVER alter manual layout or recalculate scale."""
        self.config.auto_recommend_paper = False
        self.config.auto_view_scale = False
        self.config.auto_dimscale = False
        if src is None:
            return
        src_tpl = str(getattr(src, "dxf_template_file", "") or "")
        src_fmt = str(getattr(src, "paper_format", "") or "")
        if src_fmt:
            self.config.paper_format = src_fmt
        if src_tpl:
            self.config.dxf_template_file = src_tpl
        elif src_fmt == "CUSTOM":
            self.config.dxf_template_file = ""
        if float(getattr(src, "paper_width_mm", 0.0) or 0.0) >= 100.0:
            self.config.paper_width_mm = float(src.paper_width_mm)
        if float(getattr(src, "paper_height_mm", 0.0) or 0.0) >= 100.0:
            self.config.paper_height_mm = float(src.paper_height_mm)
        if float(getattr(src, "paper_margin_left_mm", 0.0) or 0.0) > 0.0:
            self.config.paper_margin_left_mm = float(src.paper_margin_left_mm)
        if float(getattr(src, "paper_margin_other_mm", 0.0) or 0.0) > 0.0:
            self.config.paper_margin_other_mm = float(src.paper_margin_other_mm)
        if src.scale_label:
            self.config.scale_label = src.scale_label
        src_ds = float(getattr(src, "dimscale", 0.0) or 0.0)
        if src_ds > 0.0:
            self.config.dimscale = src_ds
        elif src.scale_label and ":" in src.scale_label:
            try:
                _n, _d = src.scale_label.replace("：", ":").split(":", 1)
                _nf, _df = float(_n.strip()), float(_d.strip())
                if _nf > 0 and _df > 0:
                    self.config.dimscale = _df / _nf
            except Exception:
                pass
        if src.placed_views:
            for pvn, ppv in src.placed_views.items():
                if pvn not in self.config.custom_view_positions:
                    self.config.custom_view_positions[pvn] = [round(float(ppv.min_x), 1), round(float(ppv.min_y), 1)]
                if pvn not in self.config.custom_view_scales and float(getattr(ppv, "view_scale", 1.0) or 1.0) > 0.0:
                    self.config.custom_view_scales[pvn] = float(ppv.view_scale)
        self.config.sync_block_attrs_from_fields()

    def run(self) -> None:
        try:
            if self.mode == "refresh":
                self.finished_signal.emit(self._run_refresh())
            elif self.mode == "export_all":
                self.finished_signal.emit(self._run_export_all())
            else:
                if self.lock_sheet_layout or bool(getattr(self.config, "custom_view_positions", None)):
                    self._apply_locked_sheet_state(self.cached_res)
                pipeline = StepToDxfPipeline(self.config)
                res = pipeline.convert(
                    step_path=self.step_path,
                    output_dxf_path=self.out_dxf_path,
                    output_preview_png=None,
                    include_dimensions=self.include_dimensions,
                    generate_subparts=False,
                    force_recalculate_hlr=self.force_hlr,
                    export_color_pdf=False,
                    export_bw_pdf=False,
                    cached_model=self.cached_res.model if self.cached_res else None,
                    cached_features=self.cached_res.features_3d if self.cached_res else None,
                    cached_raw_views=self.cached_res.raw_views if (self.cached_res and not self.force_hlr) else None,  # type: ignore
                    progress_callback=lambda evt: self.progress_signal.emit(evt),
                )
                self.finished_signal.emit(res)
        except Exception as exc:
            self.error_signal.emit(str(exc))

    def _run_refresh(self) -> ConversionResult:
        src = self.cached_res
        if self.lock_sheet_layout or bool(getattr(self.config, "custom_view_positions", None)):
            # 锁定图幅、模板、比例与全部手动视图位置，彻底防止生成/清除标注或拖拽微调时破坏用户手动布局
            self._apply_locked_sheet_state(src)
        pipeline = StepToDxfPipeline(self.config)
        if src is None:
            return pipeline.generate_frame_only(output_dxf_path=self.out_dxf_path)
        if self.invalidate_raw_views and src.raw_views:
            src = copy.copy(src)
            raw = dict(src.raw_views)
            for vn in self.invalidate_raw_views:
                raw.pop(vn, None)
            src.raw_views = raw
        return pipeline.refresh_frame_and_layout(src, include_dimensions=self.include_dimensions)

    def _run_export_all(self) -> Dict[str, Any]:
        files, master, cache = perform_export_all_dxf(
            self.config,
            Path(self.export_dir) if self.export_dir is not None else Path("."),
            self.cached_res,
            self.subpart_cache,
            selected_step_path=self.step_path,
            progress_callback=lambda evt: self.progress_signal.emit(evt),
            merge_single_dxf=self.merge_single_dxf,
        )
        return {
            "mode": "export_all",
            "files": files,
            "master": master,
            "subpart_cache": cache,
            "out_dir": Path(self.export_dir) if self.export_dir is not None else Path("."),
            "refresh_style": "export_all",
        }


def perform_export_all_pdf(
    config: DrawingConfig,
    output_pdf_path: Path,
    master: Optional[ConversionResult],
    subpart_cache: Dict[int, ConversionResult],
    selected_step_path: Optional[Path] = None,
    color_mode: str = "COLOR",
    progress_callback: Optional[Any] = None,
) -> Tuple[Path, ConversionResult, Dict[int, ConversionResult], int]:
    """Export assembly sheet plus every BOM part sheet merged into ONE multi-page PDF."""
    pipeline = StepToDxfPipeline(config)
    if master is None or not master.step_file:
        if selected_step_path is not None and selected_step_path.exists():
            master = pipeline.convert(selected_step_path, include_dimensions=True, generate_subparts=False)
        elif master is None:
            raise ValueError("没有可导出的图纸结果")
    assert master is not None
    if not master.has_dimensions and master.step_file:
        master = pipeline.refresh_frame_and_layout(master, include_dimensions=True)

    cache_out = dict(subpart_cache)
    master_cfg = copy.deepcopy(config)
    master_cfg.scale_label = master.scale_label

    sheets: List[Tuple[List[Dict[str, Any]], float, float, DrawingConfig]] = [
        (master.entities, master.sheet_width_mm, master.sheet_height_mm, master_cfg)
    ]
    for p_res in master.part_drawings:
        if p_res.model.solid_index == 0:
            p_cfg = copy.deepcopy(config)
            p_cfg.scale_label = p_res.scale_label
            sheets.append((p_res.entities, p_res.sheet_width_mm, p_res.sheet_height_mm, p_cfg))
    for c_key, c_res in sorted(cache_out.items()):
        if c_key >= 2000 and c_res is not None:
            c_cfg = copy.deepcopy(config)
            c_cfg.scale_label = c_res.scale_label
            sheets.append((c_res.entities, c_res.sheet_width_mm, c_res.sheet_height_mm, c_cfg))

    if master.model.is_assembly and len(master.model.bom_items) > 0:
        total_parts = len(master.model.bom_items)
        for idx, part_spec in enumerate(master.model.bom_items, start=1):
            if progress_callback is not None:
                pct = int(round(15.0 + 75.0 * (idx / max(1, total_parts))))
                progress_callback(type("ProgressEvt", (), {"overall_percent": float(pct), "detail": f"[{idx}/{total_parts}] 正在生成零件 PDF: {part_spec.code}..."})())
            if part_spec.seq in cache_out and cache_out[part_spec.seq] is not None:
                sub_res = cache_out[part_spec.seq]
            else:
                sub_res = pipeline.convert_single_subpart(assembly_model=master.model, part_seq=part_spec.seq)
                cache_out[part_spec.seq] = sub_res
            s_cfg = copy.deepcopy(config)
            s_cfg.scale_label = sub_res.scale_label
            sheets.append((sub_res.entities, sub_res.sheet_width_mm, sub_res.sheet_height_mm, s_cfg))

    out_p = export_multi_sheet_pdf(sheets, output_pdf_path, color_mode=color_mode)  # type: ignore[arg-type]
    return out_p, master, cache_out, len(sheets)

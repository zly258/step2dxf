"""
Dedicated Export Controller (`gui/export_controller.py`) extracted from `pyside_app.py`.
Handles single/multi-sheet DXF, Color/B&W PDF, merged PDF, PNG preview, and complete
engineering delivery package (DXF + PDF + BOM CSV/JSON) exports.
"""

from __future__ import annotations

import copy
import csv
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from PySide6.QtWidgets import QFileDialog, QMessageBox

from core.app_paths import OUTPUT_DXF_DIR, OUTPUT_PDF_DIR, OUTPUT_PREVIEWS_DIR
from core.i18n import tr
from dxf.layer_dxf_writer import write_gb_dxf_document
from dxf.pdf_exporter import export_drawing_to_pdf
from dxf.vector_renderer import render_dxf_preview_image
from gui.convert_worker import perform_export_all_dxf, perform_export_all_pdf

if TYPE_CHECKING:
    from gui.pyside_app import Step2DxfPySideWindow


def export_engineering_package(
    win: "Step2DxfPySideWindow",
    out_dir: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Export complete engineering delivery package: assembly + sub-part DXFs, Color/B&W PDFs, and BOM CSV/JSON."""
    if not win.current_result:
        return {"ok": False, "dxf_count": 0, "pdf_count": 0}

    if out_dir is None:
        base_stem = Path(win.current_result.step_file or "drawing").stem
        target_dir = Path(win.current_result.workspace_dir or "output") / f"{base_stem}_工程包"
    else:
        target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    dxf_files: List[str] = []
    pdf_files: List[str] = []

    master_stem = Path(win.current_result.step_file or "master").stem
    master_dxf = target_dir / f"{master_stem}.dxf"
    if win.current_result.dxf_content:
        master_dxf.write_text(win.current_result.dxf_content, encoding="utf-8")
        dxf_files.append(str(master_dxf))
    for is_bw, tag in ((False, "彩色"), (True, "黑白")):
        pdf_out = target_dir / f"{master_stem}_{tag}.pdf"
        try:
            export_drawing_to_pdf(
                win.current_result.entities,
                win.current_result.sheet_width_mm,
                win.current_result.sheet_height_mm,
                pdf_out,
                win.config,
                black_and_white=is_bw,
            )
            if pdf_out.exists():
                pdf_files.append(str(pdf_out))
        except Exception:
            pass

    for idx_p, sub_r in enumerate(getattr(win.current_result, "part_drawings", []) or [], start=1):
        if getattr(sub_r, "dxf_content", ""):
            p_name = getattr(sub_r.model, "drawing_no", f"P{idx_p:02d}") if getattr(sub_r, "model", None) else f"P{idx_p:02d}"
            sub_dxf = target_dir / f"{master_stem}_零件{idx_p:02d}_{p_name}.dxf"
            sub_dxf.write_text(sub_r.dxf_content, encoding="utf-8")
            dxf_files.append(str(sub_dxf))

    bom_items = list(getattr(win.current_result.model, "bom_items", []) or []) if win.current_result.model else []
    bom_csv = target_dir / f"{master_stem}_BOM明细表.csv"
    bom_json = target_dir / f"{master_stem}_BOM明细表.json"
    bom_records = []
    with open(bom_csv, "w", encoding="utf-8-sig", newline="") as f_csv:
        writer = csv.writer(f_csv)
        writer.writerow(["序号", "代号", "名称", "数量", "材料", "单重(kg)", "总重(kg)", "备注"])
        for it in bom_items:
            row = [
                getattr(it, "seq", 1),
                getattr(it, "code", ""),
                getattr(it, "name", ""),
                getattr(it, "qty", 1),
                getattr(it, "material", "45钢"),
                round(float(getattr(it, "unit_weight_kg", 0.0)), 3),
                round(float(getattr(it, "total_weight_kg", 0.0)), 3),
                getattr(it, "remark", ""),
            ]
            writer.writerow(row)
            bom_records.append({
                "seq": row[0], "code": row[1], "name": row[2], "qty": row[3],
                "material": row[4], "unit_weight_kg": row[5], "total_weight_kg": row[6], "remark": row[7],
            })
    bom_json.write_text(json.dumps(bom_records, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "ok": True,
        "output_dir": str(target_dir),
        "dxf_count": len(dxf_files),
        "pdf_count": len(pdf_files),
        "bom_rows": len(bom_records),
        "dxf_files": dxf_files,
        "pdf_files": pdf_files,
        "bom_csv": str(bom_csv),
        "bom_json": str(bom_json),
    }
    win.lbl_status.setText(tr("status_pkg_exported", win.lang, dxf=len(dxf_files), pdf=len(pdf_files), path=target_dir))
    return summary


def export_all_pdf(
    win: "Step2DxfPySideWindow",
    target_pdf: Optional[str | Path] = None,
    color_mode: str = "COLOR",
) -> Optional[Path]:
    win._cancel_scheduled_refresh()
    master = win.master_result or win.current_result
    if master is None and not (win.selected_step_path and win.selected_step_path.exists()):
        win._render_fast_standby_frame_in_memory()
        return None

    programmatic = isinstance(target_pdf, (str, Path)) and str(target_pdf).strip()
    if programmatic:
        out_pdf = Path(target_pdf)  # type: ignore[arg-type]
    else:
        box = QMessageBox(win)
        box.setWindowTitle("导出所有 PDF (合并)" if win.lang == "zh_CN" else "Export All PDF (Merged)")
        box.setText("请选择合并 PDF 的色彩模式：" if win.lang == "zh_CN" else "Select color mode for merged PDF:")
        btn_col = box.addButton("彩色多页 PDF" if win.lang == "zh_CN" else "Color Multi-Page PDF", QMessageBox.AcceptRole)
        btn_bw = box.addButton("黑白打印多页 PDF" if win.lang == "zh_CN" else "B&W Multi-Page PDF", QMessageBox.ActionRole)
        btn_cancel = box.addButton("取消" if win.lang == "zh_CN" else "Cancel", QMessageBox.RejectRole)
        box.setDefaultButton(btn_col)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_cancel or clicked is None:
            return None
        color_mode = "MONOCHROME" if clicked == btn_bw else "COLOR"

        default_stem = f"{master.model.drawing_no}_{master.model.part_name}_全部合并.pdf" if master and master.model else "全部图纸合并.pdf"
        OUTPUT_PDF_DIR.mkdir(parents=True, exist_ok=True)
        save_path, _ = QFileDialog.getSaveFileName(
            win,
            "导出所有 PDF (合并)" if win.lang == "zh_CN" else "Export All PDF (Merged)",
            str(OUTPUT_PDF_DIR / default_stem),
            "PDF Documents (*.pdf)",
        )
        if not save_path:
            return None
        out_pdf = Path(save_path)

    win._sync_ui_to_config(save="never")
    out_p, new_master, cache, page_cnt = perform_export_all_pdf(
        copy.deepcopy(win.config),
        out_pdf,
        master,
        dict(win._subpart_results_cache),
        selected_step_path=win.selected_step_path,
        color_mode=color_mode,
    )
    win.master_result = new_master
    win._subpart_results_cache.update(cache)
    msg = f"已合并导出 {page_cnt} 页 PDF: {out_p}" if win.lang == "zh_CN" else f"Exported {page_cnt}-page merged PDF: {out_p}"
    win._set_status_and_log(msg)
    if not programmatic:
        win._set_status_and_log(msg, level="SUCCESS")
    return out_p


def export_single_pdf(win: "Step2DxfPySideWindow", color_mode: str = "COLOR") -> None:
    if win.current_result is None:
        win._render_fast_standby_frame_in_memory()
    assert win.current_result is not None
    suffix = "color" if color_mode == "COLOR" else "bw"
    stem = Path(win.current_result.dxf_file).stem if win.current_result.dxf_file else win.config.preset_drawing_no
    OUTPUT_PDF_DIR.mkdir(parents=True, exist_ok=True)
    save_path, _ = QFileDialog.getSaveFileName(
        win,
        tr("act_export_pdf_color" if color_mode == "COLOR" else "act_export_pdf_bw", win.lang),
        str(OUTPUT_PDF_DIR / f"{stem}_{suffix}.pdf"),
        "PDF Files (*.pdf)",
    )
    if not save_path:
        return
    out_pdf = export_drawing_to_pdf(
        win.current_result.entities,
        win.current_result.sheet_width_mm,
        win.current_result.sheet_height_mm,
        save_path,
        win.config,
        color_mode=color_mode,  # type: ignore
    )
    win.lbl_status.setText(f"PDF ({color_mode}): {out_pdf}")
    win._show_localized_msg(QMessageBox.Information, "msg_export_ok_title", tr("msg_export_ok_body", win.lang, path=str(out_pdf)))


def export_all_dxf(
    win: "Step2DxfPySideWindow",
    target_dir: Optional[str | Path] = None,
    merge_single_dxf: Optional[bool] = None,
    open_dir_fn=None,
) -> List[Path]:
    win._cancel_scheduled_refresh()
    programmatic = isinstance(target_dir, (str, Path)) and str(target_dir).strip()

    if win.master_result is None and (win.current_result is None or not win.current_result.step_file):
        if not (win.selected_step_path and win.selected_step_path.exists()):
            win._render_fast_standby_frame_in_memory()
            if not programmatic:
                return []

    master = win.master_result or win.current_result
    if programmatic:
        out_dir = Path(target_dir)  # type: ignore[arg-type]
    else:
        if master is None:
            return []
        default_base = (
            Path(master.workspace_dir) / "exports" / "dxf"
            if (master.workspace_dir and Path(master.workspace_dir).exists())
            else (Path(win.config.last_export_dxf_dir) if (win.config.last_export_dxf_dir and Path(win.config.last_export_dxf_dir).exists()) else OUTPUT_DXF_DIR)
        )
        default_base.mkdir(parents=True, exist_ok=True)
        if merge_single_dxf is None:
            box = QMessageBox(win)
            box.setWindowTitle(tr("ui_m_export_all_dxf", win.lang))
            box.setText("请选择多图 DXF 导出方式：")
            btn_merge = box.addButton("合并为一个 DXF（横向排列）", QMessageBox.AcceptRole)
            btn_multi = box.addButton("分别导出为多个 DXF", QMessageBox.ActionRole)
            btn_cancel = box.addButton("取消", QMessageBox.RejectRole)
            box.setDefaultButton(btn_merge)
            box.exec()
            clicked = box.clickedButton()
            if clicked == btn_cancel or clicked is None:
                return []
            merge_single_dxf = (clicked == btn_merge)
        chosen_dir = QFileDialog.getExistingDirectory(
            win,
            tr("ui_m_export_all_dxf", win.lang),
            str(default_base),
        )
        if not chosen_dir:
            return []
        out_dir = Path(chosen_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    win.config.last_export_dxf_dir = str(out_dir)
    win._sync_ui_to_config(save="never")
    win._flush_config_save()

    if programmatic:
        files, new_master, cache = perform_export_all_dxf(
            copy.deepcopy(win.config),
            out_dir,
            win.master_result or win.current_result,
            dict(win._subpart_results_cache),
            selected_step_path=win.selected_step_path,
            merge_single_dxf=bool(merge_single_dxf),
        )
        win.master_result = new_master
        if win.current_result is None or not win.current_result.step_file or (
            hasattr(win, "cmb_active_sheet") and win.cmb_active_sheet.currentIndex() <= 0
        ):
            win.current_result = new_master
            win._populate_sheet_switcher(new_master)
        win._subpart_results_cache.update(cache)
        if callable(open_dir_fn):
            open_dir_fn(out_dir)
        summary_msg = tr("status_exported_all", win.lang, count=len(files), path=out_dir)
        win.lbl_status.setText(summary_msg)
        return files

    win._enqueue_or_start(
        {
            "kind": "export_all",
            "export_dir": out_dir,
            "reuse_cache": True,
            "include_dimensions": True,
            "merge_single_dxf": bool(merge_single_dxf),
        }
    )
    return []


def export_single_dxf(win: "Step2DxfPySideWindow", parse_scale_fn) -> None:
    if win.current_result is None:
        win._render_fast_standby_frame_in_memory()
    assert win.current_result is not None

    default_name = Path(win.current_result.dxf_file).name if win.current_result.dxf_file else f"{win.config.preset_drawing_no}.dxf"
    OUTPUT_DXF_DIR.mkdir(parents=True, exist_ok=True)
    start_dir = win.config.last_export_dxf_dir if (win.config.last_export_dxf_dir and Path(win.config.last_export_dxf_dir).exists()) else str(OUTPUT_DXF_DIR)
    save_path, _ = QFileDialog.getSaveFileName(
        win,
        tr("act_export_dxf", win.lang),
        str(Path(start_dir) / default_name),
        "AutoCAD DXF Files (*.dxf)",
    )
    if not save_path:
        return
    target = Path(save_path)
    win.config.last_export_dxf_dir = str(target.parent)
    win._flush_config_save()

    exp_cfg = copy.deepcopy(win.config)
    if getattr(win.current_result, "scale_label", ""):
        exp_cfg.scale_label = win.current_result.scale_label
        parsed_s = parse_scale_fn(win.current_result.scale_label)
        if parsed_s is not None:
            exp_cfg.dimscale = parsed_s[1]
    write_gb_dxf_document(
        target,
        win.current_result.entities,
        win.current_result.dimension_blocks,
        exp_cfg,
        block_defs=getattr(win.current_result, "block_defs", None),
        block_inserts=getattr(win.current_result, "block_inserts", None),
    )
    win._set_status_and_log(f"已导出 DXF: {target}")
    win._show_localized_msg(QMessageBox.Information, "msg_export_ok_title", tr("msg_export_ok_body", win.lang, path=str(target)))


def export_preview_png(win: "Step2DxfPySideWindow") -> None:
    if win.current_result is None:
        win._render_fast_standby_frame_in_memory()
    assert win.current_result is not None

    default_name = f"{Path(win.current_result.dxf_file).stem}_preview.png"
    OUTPUT_PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)
    start_dir = win.config.last_export_dxf_dir if (win.config.last_export_dxf_dir and Path(win.config.last_export_dxf_dir).exists()) else str(OUTPUT_PREVIEWS_DIR)
    save_path, _ = QFileDialog.getSaveFileName(
        win,
        tr("act_export_png", win.lang),
        str(Path(start_dir) / default_name),
        "PNG Images (*.png)",
    )
    if not save_path:
        return
    target = Path(save_path)
    win.config.last_export_dxf_dir = str(target.parent)
    win._flush_config_save()

    render_dxf_preview_image(
        win.current_result.entities,
        win.current_result.sheet_width_mm,
        win.current_result.sheet_height_mm,
        target,
        win.config,
    )
    win.lbl_status.setText(f"PNG: {target}")
    win._show_localized_msg(QMessageBox.Information, "msg_export_ok_title", tr("msg_export_ok_body", win.lang, path=str(target)))

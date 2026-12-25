"""Batch STEP-to-DXF conversion worker and dialog."""

import copy
import threading
import time
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from core.i18n import tr
from core.app_paths import OUTPUT_DXF_DIR, SAMPLES_DIR, open_directory_in_os
from core.config_manager import DrawingConfig
from core.error_handler import safe_gui_slot
from gui.logo_icon import get_app_icon

class BatchConvertWorker(QThread):
    """
    Background QThread executing directory batch STEP-to-DXF/PDF conversion with live log & progress signals.
    """

    log_signal = Signal(str)
    progress_signal = Signal(int, str)
    finished_signal = Signal(int, int, float)

    def __init__(
        self,
        config: DrawingConfig,
        in_dir: Path,
        out_dir: Path,
        force_hlr: bool = False,
    ) -> None:
        super().__init__()
        self.config = copy.deepcopy(config)
        self.in_dir = in_dir
        self.out_dir = out_dir
        self.force_hlr = force_hlr
        self.cancel_event = threading.Event()

    def request_stop(self) -> None:
        self.cancel_event.set()

    def run(self) -> None:
        from engine.pipeline_runner import StepToDxfPipeline

        t0 = time.perf_counter()
        stp_files = sorted(
            {
                p
                for ext in ("*.stp", "*.step", "*.STP", "*.STEP")
                for p in self.in_dir.rglob(ext)
            }
        )
        total = len(stp_files)
        if total == 0:
            self.log_signal.emit(f"[WARN] 输入目录未找到 .stp / .step 模型文件: {self.in_dir}")
            self.finished_signal.emit(0, 0, 0.0)
            return

        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.log_signal.emit("============================================================")
        self.log_signal.emit(f"[开始批量出图] 输入目录: {self.in_dir}")
        self.log_signal.emit(f"[输出目录]     {self.out_dir}")
        self.log_signal.emit(
            f"[全局配置]     发现 {total} 个 STEP 模型 | 自动推荐图幅={self.config.auto_recommend_paper} "
            f"| 自动拆图={self.config.auto_split_complex_sheets} | 导出PDF={self.config.export_pdf_on_convert}({self.config.pdf_export_mode})"
        )
        self.log_signal.emit("============================================================")

        success_cnt = 0
        fail_cnt = 0

        for idx, stp_p in enumerate(stp_files, start=1):
            if self.cancel_event.is_set():
                self.log_signal.emit(f"[已停止] 用户中止了批量出图任务 ({idx - 1}/{total})")
                break

            base_pct = int(((idx - 1) / total) * 100)
            self.progress_signal.emit(base_pct, f"正在处理 [{idx}/{total}]: {stp_p.name}")
            self.log_signal.emit(f"\n>>> [{idx}/{total}] 开始出图: {stp_p.name}")

            try:
                model_cfg = copy.deepcopy(self.config)
                model_cfg.custom_view_positions.clear()
                pipeline = StepToDxfPipeline(model_cfg)

                out_dxf = self.out_dir / f"{stp_p.stem}.dxf"

                def _on_prog(evt):
                    sub_pct = int(((idx - 1 + evt.overall_percent / 100.0) / total) * 100)
                    self.progress_signal.emit(min(99, sub_pct), f"[{idx}/{total}] {stp_p.name}: {evt.detail}")

                res = pipeline.convert(
                    step_path=stp_p,
                    output_dxf_path=out_dxf,
                    include_dimensions=True,
                    generate_subparts=model_cfg.generate_subpart_drawings,
                    force_recalculate_hlr=self.force_hlr,
                    progress_callback=_on_prog,
                    cancel_event=self.cancel_event,
                    batch_index=idx,
                    batch_total=total,
                )
                success_cnt += 1
                sub_cnt = len(res.part_drawings)
                pdf_info = []
                if res.color_pdf_file:
                    pdf_info.append(Path(res.color_pdf_file).name)
                if res.bw_pdf_file:
                    pdf_info.append(Path(res.bw_pdf_file).name)
                pdf_str = f" | PDF: {', '.join(pdf_info)}" if pdf_info else ""
                self.log_signal.emit(
                    f"    [OK] 主图: {Path(res.dxf_file).name} | 图幅: {model_cfg.paper_format} | 比例: {res.scale_label} "
                    f"| 标注: {res.stats['dimensions']}项 | 拆分/零件子图: {sub_cnt}张{pdf_str} ({res.elapsed_ms:.0f} ms)"
                )
                for p_sub in res.part_drawings:
                    self.log_signal.emit(
                        f"         ├─ 拆分/零件图: {Path(p_sub.dxf_file).name} (比例 {p_sub.scale_label}, 标注 {p_sub.stats['dimensions']}项)"
                    )
            except Exception as exc:
                fail_cnt += 1
                self.log_signal.emit(f"    [ERROR] {stp_p.name} 出图失败: {exc}")

        elapsed_s = time.perf_counter() - t0
        self.progress_signal.emit(100, f"批量出图完成: 成功 {success_cnt} 个, 失败 {fail_cnt} 个 (耗时 {elapsed_s:.1f}s)")
        self.log_signal.emit("\n============================================================")
        self.log_signal.emit(f"[批量出图汇总] 成功: {success_cnt}/{total} | 失败: {fail_cnt} | 总耗时: {elapsed_s:.2f} s")
        self.log_signal.emit("============================================================")
        self.finished_signal.emit(success_cnt, fail_cnt, elapsed_s)


class BatchConvertDialog(QDialog):
    """
    Popup Dialog for Batch STEP-to-DXF/PDF Conversion (`批量出图弹窗`):
      - Top: Input directory selector (`projects/samples`), Output directory selector (`output/dxf`),
        and batch configuration checkboxes
      - Bottom: Real-time scrolling execution log (`QPlainTextEdit`) + live progress bar (`QProgressBar`)
    """

    def __init__(self, config: DrawingConfig, config_path: Path, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.config_path = config_path
        self.lang = config.ui_language
        self.worker: Optional[BatchConvertWorker] = None

        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        self.setWindowTitle(tr("batch_title", self.lang))
        self.resize(800, 580)

        layout = QVBoxLayout(self)

        grp_dirs = QGroupBox(tr("batch_grp_dirs", self.lang))
        grid_dirs = QGridLayout(grp_dirs)

        default_in = self.config.last_open_stp_dir if (self.config.last_open_stp_dir and Path(self.config.last_open_stp_dir).exists()) else str(SAMPLES_DIR)
        default_out = self.config.last_export_dxf_dir if (self.config.last_export_dxf_dir and Path(self.config.last_export_dxf_dir).exists()) else str(OUTPUT_DXF_DIR)

        self.edt_in_dir = QLineEdit(default_in)
        self.edt_in_dir.setClearButtonEnabled(True)
        self.btn_browse_in = QPushButton(tr("batch_btn_browse_in", self.lang))
        self.btn_browse_in.clicked.connect(self._on_browse_in_dir)

        self.edt_out_dir = QLineEdit(default_out)
        self.edt_out_dir.setClearButtonEnabled(True)
        self.btn_browse_out = QPushButton(tr("batch_btn_browse_out", self.lang))
        self.btn_browse_out.clicked.connect(self._on_browse_out_dir)

        self.lbl_found_count = QLabel("")
        self.edt_in_dir.textChanged.connect(self._update_discovered_count)

        grid_dirs.addWidget(QLabel(tr("batch_lbl_in", self.lang)), 0, 0)
        grid_dirs.addWidget(self.edt_in_dir, 0, 1)
        grid_dirs.addWidget(self.btn_browse_in, 0, 2)

        grid_dirs.addWidget(QLabel(tr("batch_lbl_out", self.lang)), 1, 0)
        grid_dirs.addWidget(self.edt_out_dir, 1, 1)
        grid_dirs.addWidget(self.btn_browse_out, 1, 2)
        grid_dirs.addWidget(self.lbl_found_count, 2, 1, 1, 2)

        opt_row1 = QHBoxLayout()
        self.chk_auto_paper = QCheckBox(tr("batch_chk_auto_paper", self.lang))
        self.chk_auto_paper.setChecked(bool(getattr(self.config, "auto_recommend_paper", True)))
        self.chk_auto_split = QCheckBox(tr("batch_chk_auto_split", self.lang))
        self.chk_auto_split.setChecked(bool(getattr(self.config, "auto_split_complex_sheets", True)))
        opt_row1.addWidget(self.chk_auto_paper)
        opt_row1.addWidget(self.chk_auto_split)
        grid_dirs.addLayout(opt_row1, 3, 0, 1, 3)

        opt_row2 = QHBoxLayout()
        self.chk_export_pdf = QCheckBox(tr("batch_chk_export_pdf", self.lang))
        self.chk_export_pdf.setChecked(bool(getattr(self.config, "export_pdf_on_convert", True)))
        self.cmb_pdf_mode = QComboBox()
        for pm_code, pm_lbl in [
            ("BOTH", "彩色 + 黑白双模式 PDF"),
            ("COLOR", "仅彩色 PDF"),
            ("BW", "仅黑白打印 PDF"),
            ("NONE", "不导出 PDF"),
        ]:
            self.cmb_pdf_mode.addItem(pm_lbl, pm_code)
        curr_pm = str(getattr(self.config, "pdf_export_mode", "BOTH") or "BOTH").upper()
        for idx_pm in range(self.cmb_pdf_mode.count()):
            if self.cmb_pdf_mode.itemData(idx_pm) == curr_pm:
                self.cmb_pdf_mode.setCurrentIndex(idx_pm)
                break
        self.chk_force_hlr = QCheckBox(tr("batch_chk_force_hlr", self.lang))
        self.chk_force_hlr.setChecked(False)
        opt_row2.addWidget(self.chk_export_pdf)
        opt_row2.addWidget(self.cmb_pdf_mode, 1)
        opt_row2.addWidget(self.chk_force_hlr)
        grid_dirs.addLayout(opt_row2, 4, 0, 1, 3)

        layout.addWidget(grp_dirs)

        grp_log = QGroupBox(tr("batch_grp_log", self.lang))
        v_log = QVBoxLayout(grp_log)

        self.txt_log = QPlainTextEdit(self)
        self.txt_log.setReadOnly(True)
        self.txt_log.setPlaceholderText("点击下方【开始批量出图】按钮启动批量处理，实时输出每个模型的图幅、比例、拆图与 PDF 导出日志...")
        v_log.addWidget(self.txt_log, 1)

        self.lbl_status = QLabel(tr("batch_status_ready", self.lang))
        v_log.addWidget(self.lbl_status)

        self.progress_bar = QProgressBar(self)

        if hasattr(self.progress_bar, 'setTextVisible'):

            self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        v_log.addWidget(self.progress_bar)

        layout.addWidget(grp_log, 1)

        btn_row = QHBoxLayout()
        self.btn_start = QPushButton(tr("batch_btn_start", self.lang))
        self.btn_start.setMinimumHeight(24)
        self.btn_start.setDefault(True)
        self.btn_start.clicked.connect(self._on_start_batch)

        self.btn_stop = QPushButton(tr("batch_btn_stop", self.lang))
        self.btn_stop.setMinimumHeight(24)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop_batch)

        self.btn_open_out = QPushButton(tr("batch_btn_open_out", self.lang))
        self.btn_open_out.setMinimumHeight(24)
        self.btn_open_out.clicked.connect(lambda: open_directory_in_os(self.edt_out_dir.text().strip() or OUTPUT_DXF_DIR))

        self.btn_close = QPushButton(tr("batch_btn_close", self.lang))
        self.btn_close.setMinimumHeight(24)
        self.btn_close.clicked.connect(self.close)

        btn_row.addWidget(self.btn_start, 2)
        btn_row.addWidget(self.btn_stop, 1)
        btn_row.addWidget(self.btn_open_out, 1)
        btn_row.addStretch(1)
        btn_row.addWidget(self.btn_close, 1)
        layout.addLayout(btn_row)

        self._update_discovered_count()

    def _update_discovered_count(self) -> None:
        in_p = Path(self.edt_in_dir.text().strip())
        if not in_p.exists() or not in_p.is_dir():
            self.lbl_found_count.setText("输入目录不存在，请选择有效的 STEP 目录")
            return
        files = {
            p
            for ext in ("*.stp", "*.step", "*.STP", "*.STEP")
            for p in in_p.rglob(ext)
        }
        self.lbl_found_count.setText(f"已扫描发现 {len(files)} 个 STEP 模型文件 (.stp / .step)")

    def _on_browse_in_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择包含 STEP 模型的输入目录", self.edt_in_dir.text().strip() or str(SAMPLES_DIR))
        if d:
            self.edt_in_dir.setText(d)

    def _on_browse_out_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "选择 DXF/PDF 批量输出目录", self.edt_out_dir.text().strip() or str(OUTPUT_DXF_DIR))
        if d:
            self.edt_out_dir.setText(d)

    def append_log(self, text: str) -> None:
        self.txt_log.appendPlainText(text)
        sb = self.txt_log.verticalScrollBar()
        if sb is not None:
            sb.setValue(sb.maximum())

    @safe_gui_slot("启动批量出图任务", "_on_start_batch")
    def _on_start_batch(self) -> None:
        in_p = Path(self.edt_in_dir.text().strip())
        out_p = Path(self.edt_out_dir.text().strip())
        if not in_p.exists() or not in_p.is_dir():
            self.append_log(f"[ERROR] 输入目录不存在: {in_p}")
            return

        self.config.last_open_stp_dir = str(in_p)
        self.config.last_export_dxf_dir = str(out_p)
        self.config.auto_recommend_paper = self.chk_auto_paper.isChecked()
        self.config.auto_split_complex_sheets = self.chk_auto_split.isChecked()
        self.config.generate_subpart_drawings = self.chk_auto_split.isChecked()
        self.config.export_pdf_on_convert = self.chk_export_pdf.isChecked()
        self.config.pdf_export_mode = str(self.cmb_pdf_mode.currentData() or "BOTH")
        try:
            self.config.save_json(self.config_path)
        except Exception:
            pass

        self.txt_log.setText("")
        self.progress_bar.setValue(0)
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)

        self.worker = BatchConvertWorker(
            self.config,
            in_dir=in_p,
            out_dir=out_p,
            force_hlr=self.chk_force_hlr.isChecked(),
        )
        self.worker.log_signal.connect(self.append_log)
        self.worker.progress_signal.connect(self._on_worker_progress)
        self.worker.finished_signal.connect(self._on_worker_finished)
        self.worker.start()

    def _on_stop_batch(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            self.worker.request_stop()
            self.btn_stop.setEnabled(False)
            self.lbl_status.setText("正在停止批量任务...")

    def _on_worker_progress(self, pct: int, msg: str) -> None:
        self.progress_bar.setValue(max(0, min(100, int(pct))))
        self.lbl_status.setText(msg)

    def _on_worker_finished(self, ok_cnt: int, fail_cnt: int, elapsed_s: float) -> None:
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.progress_bar.setValue(100)
        self.lbl_status.setText(f"批量完成: 成功 {ok_cnt} 个, 失败 {fail_cnt} 个 (耗时 {elapsed_s:.1f}s)")


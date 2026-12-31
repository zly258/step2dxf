import copy
"""
Standardized Desktop Engineering Drawing Workbench (`gui/pyside_app.py`).
Pure PySide6 + OCCT Architecture — Inventor / SolidWorks Style Drawing & Dimensioning Workbench:
  1. Sub-50ms Instant Startup (`_render_fast_standby_frame_in_memory`):
     - Avoids synchronous disk `.dxf` compilation and template rebuilding inside `__init__`,
       rendering the standby frame directly in memory (`< 5 ms`) and deferring background checks via `QTimer`.
  2. Industrial Software Logo (`get_app_icon()`):
     - Applies the dedicated multi-size industrial CAD icon (`assets/icons/step2dxf_logo.ico` / `.png`)
       across the main window, taskbar, and all child dialogs.
  3. Streamlined 2-Tab Engineering Drawing & Annotation Sidebar (`330 px`):
     - Tab 1 (`1. 出图与剖切`): Model selection, sheet switcher, Standard Orthographic + Isometric views (`FRONT`, `TOP`, `LEFT`, `ISO`, `RIGHT`, `BOTTOM`),
       and Manual Interactive Section (`A-A 水平/垂直剖切` + `全剖/半剖/阶梯剖`) & Detail (`B 局部放大图`) placement tools.
     - Tab 2 (`2. 标注与导出`): Smart auto-dimension toggles, one-click collision avoidance recalculation,
       Interactive Engineering Symbol Placement (`粗糙度 Ra`, `形位公差 GD&T`, `基准 A/B`, `沉孔 ⌴/∨`, `孔深 ↧`, `理论尺寸框 [TED]`, `斜度/锥度 ∠/▷`, `焊接 Δ`),
       and DXF / PDF export.
  4. Integrated Dual 2D/3D Viewports (`self.center_tabs`):
     - Tab 1 (`2D 工程图视口 (DXF 出图与交互标注)`): Interactive `NativeCadGraphicsView` supporting view dragging,
       interactive `A-A` cutting plane picking/dragging, interactive `B` detail circle picking/dragging, and symbol placement.
     - Tab 2 (`3D 模型外形视口 (OCCT 三维查看)`): Lightweight `Occ3dViewerWidget` for 3D STEP inspection & part selection linkage.
"""

import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGraphicsEllipseItem,
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)
try:
    from PySide6.QtWidgets import QToolButton
except ImportError:
    QToolButton = QPushButton  # type: ignore
try:
    from PySide6.QtWidgets import QMenu
except ImportError:
    class QMenu:  # type: ignore
        def __init__(self, *args, **kwargs):
            self._actions = []
        def addAction(self, act):
            self._actions.append(act)
            return act
        def addSeparator(self):
            pass

from core.app_paths import (
    CONFIG_DIR,
    DEFAULT_CONFIG_FILE,
    FRAMES_DIR,
    ICONS_DIR,
    LOGS_DIR,
    OUTPUT_DIR,
    OUTPUT_DXF_DIR,
    OUTPUT_PDF_DIR,
    OUTPUT_PREVIEWS_DIR,
    PROJECTS_DIR,
    SAMPLES_DIR,
    TEMPLATES_DIR,
    as_app_relative,
    ensure_standard_app_directories,
    open_directory_in_os,
    resolve_app_resource,
    resolve_global_config_path,
)
from core.config_manager import (
    AUTOCAD_DARK_HEX_MAP,
    STANDARD_SCALES,
    DrawingConfig,
    apply_quick_dim_toggles,
    resolved_last_template_dir,
)
from core.debounce import DebounceController
from core.project_workspace import resolve_projects_root
from core.error_handler import install_global_gui_exception_handler, safe_gui_slot
from core.font_resolver import create_universal_qfont
from core.i18n import tr
from core.logger import configure_logging, get_app_logger
from core.models import ConversionResult, FeatureSummary3D, LoadedStepModel, PlacedView2D
from core.progress import ProgressEvent
from dxf.auto_dimension import estimate_gb_text_width
from dxf.layer_dxf_writer import write_gb_dxf_document
from dxf.pdf_exporter import export_drawing_to_pdf
from dxf.template_manager import ensure_builtin_dxf_templates, parse_dxf_frame_template
from dxf.title_bom_block import build_gb_sheet_frame_and_title, compute_tech_reqs_box_size
from dxf.vector_renderer import render_dxf_preview_image
from engine.hlr_projector import clear_hlr_cache
from engine.pipeline_runner import StepToDxfPipeline, clear_loaded_model_cache
from engine.section_slicer import get_detail_b_focus_and_radius
from gui.dialog_previews import _create_toolbar_action_icon
from gui.frame_dialog import (
    BatchConvertDialog,
    BomCustomizeDialog,
    DimensionSettingsDialog,
    FrameTemplateAndBlockDialog,
    LayerConfigDialog,
)
from gui.fluent_theme import apply_fluent_light_theme, create_loading_overlay
from gui.logo_icon import get_app_icon
from gui.occ_3d_viewer import Occ3dViewerDialog, Occ3dViewerWidget
from gui.cad_canvas_items import (
    DraggableCanvasElementItem,
    DraggableDetailCircleHandleItem,
    DraggableSectionCutHandleItem,
    DraggableViewRectItem,
    NativeCadGraphicsView,
)
from gui.convert_worker import (
    StepConvertWorker,
    _qthread_start_or_run,
    perform_export_all_dxf,
    perform_export_all_pdf,
)
from gui import export_controller as _export_ctrl

STANDARD_VIEW_CODES = ("FRONT", "TOP", "LEFT", "ISO", "RIGHT", "BOTTOM")
ALL_VIEW_CODES = ("FRONT", "TOP", "LEFT", "ISO", "SECTION_AA", "DETAIL_B", "RIGHT", "BOTTOM")

MANUAL_SYMBOL_PRESETS: List[Tuple[str, str, str]] = [
    ("SURFACE_FINISH", "sym_SURFACE_FINISH", "Ra 1.6"),
    ("GDT_FRAME", "sym_GDT_FRAME", "◎|%%c0.02|A"),
    ("DATUM_TARGET", "sym_DATUM_TARGET", "B"),
    ("COUNTERBORE_SYMBOL", "sym_COUNTERBORE_SYMBOL", "Φ20↧12"),
    ("COUNTERSINK_SYMBOL", "sym_COUNTERSINK_SYMBOL", "Φ16×90°"),
    ("DEPTH_SYMBOL", "sym_DEPTH_SYMBOL", "16 EQS"),
    ("THEORETICAL_BOX", "sym_THEORETICAL_BOX", "210"),
    ("TAPER_SLOPE_SYMBOL", "sym_TAPER_SLOPE_SYMBOL", "1:10"),
    ("WELDING_SYMBOL", "sym_WELDING_SYMBOL", "6 Δ"),
]

BUILTIN_DEMO_ITEMS: List[Tuple[str, str]] = [
    ("demo_placeholder", ""),
    ("demo_01", "projects/samples/GB-101_法兰密封端盖.stp"),
    ("demo_04", "projects/samples/GB-104_超狭长数控直线导轨滑座梁.stp"),
    ("demo_05", "projects/samples/GB-105_高压化工三通法兰截止阀体.stp"),
    ("demo_06", "projects/samples/GB-106_五级重型圆柱齿轮传动轴.stp"),
    ("demo_07", "projects/samples/GB-201_双耳液压支座焊接总成.stp"),
    ("demo_08", "projects/samples/GB-202_大型辊道传动轴承座总成.stp"),
    ("demo_09", "projects/samples/GB-203_重型多级减速机箱体总成.stp"),
    ("demo_10", "projects/samples/GB-204_多级离心泵组与底座总成.stp"),
    ("demo_11", "projects/samples/GB-301_龙门式五轴数控加工中心机架总成.stp"),
    ("demo_12", "projects/samples/GB-302_列管式高压换热器与鞍式支座总成.stp"),
    ("demo_13", "projects/samples/GB-303_液压动力站与集成阀块泵组总成.stp"),
    ("demo_14", "projects/samples/GB-304_双工位工业机器人焊接变位机总成.stp"),
    ("demo_15", "projects/samples/GB-305_重型行星齿轮箱与盘式制动驱动总成.stp"),
    ("demo_16", "projects/samples/YM-401_热轧四辊轧机牌坊与轧辊轴承座总成.stp"),
    ("demo_17", "projects/samples/YM-402_连铸机扇形段多辊矫直驱动框架总成.stp"),
    ("demo_18", "projects/samples/YM-403_高炉热风炉高温水冷法兰闸阀总成.stp"),
]

SNAP_TOL_MM = 3.5
MAX_UNDO_STEPS = 40

def resolve_ui_font_family() -> str:
    """Return Microsoft YaHei on Windows with graceful CJK sans-serif fallbacks on macOS/Linux."""
    try:
        from PySide6.QtGui import QFontDatabase
        fams = set(QFontDatabase.families())
        for cand in ("Microsoft YaHei UI", "Microsoft YaHei", "微软雅黑", "PingFang SC", "Hiragino Sans GB", "Noto Sans CJK SC", "WenQuanYi Micro Hei"):
            if cand in fams:
                return cand
    except Exception:
        pass
    return "Microsoft YaHei"



def parse_custom_scale_input(raw_text: str) -> Optional[Tuple[str, float]]:
    """
    Parse user-entered drawing scale text (e.g. '1:15', '1:30', '3:1', '1：8') into
    (normalized_label, dimscale_S). Returns None if invalid or 'AUTO'.
    For a:b scale, drawing scale is a/b and CAD DIMSCALE is b/a.
    """
    txt = str(raw_text or "").strip().replace("：", ":").replace(" ", "")
    if not txt or txt.upper() in ("AUTO", "自动", "自动比例"):
        return None
    if ":" not in txt:
        return None
    parts = txt.split(":")
    if len(parts) != 2:
        return None
    try:
        num = float(parts[0])
        den = float(parts[1])
    except ValueError:
        return None
    if num <= 0.0 or den <= 0.0:
        return None
    def _fmt(v: float) -> str:
        return str(int(round(v))) if abs(v - round(v)) < 1e-6 else f"{v:g}"
    norm_lbl = f"{_fmt(num)}:{_fmt(den)}"
    dimscale = den / num
    return norm_lbl, dimscale


def _rects_collide(a: Tuple[float, float, float, float], b: Tuple[float, float, float, float], pad: float = 2.0) -> bool:
    return not (
        a[2] + pad <= b[0]
        or a[0] - pad >= b[2]
        or a[3] + pad <= b[1]
        or a[1] - pad >= b[3]
    )


REFRESH_DEBOUNCE_MS = 300
CONFIG_SAVE_DEBOUNCE_MS = 800


def _try_make_single_shot_timer(parent, interval_ms: int, callback):
    """Build a restartable single-shot QTimer, or None under Dummy Qt."""
    try:
        if not callable(QTimer):
            return None
        timer = QTimer(parent)
        timer.setSingleShot(True)
        timer.setInterval(int(interval_ms))
        timer.timeout.connect(callback)
        return timer
    except Exception:
        return None


# 画布交互图元与视口类已拆分为独立模块 src/gui/cad_canvas_items.py

class Step2DxfPySideWindow(QMainWindow):
    """
    Inventor / SolidWorks Style PySide6 + OCCT Engineering CAD Workbench with:
      - Sub-50ms Instant Startup (`_render_fast_standby_frame_in_memory`)
      - Minimalist Industrial CAD Software Logo (`get_app_icon()`)
      - Streamlined 2-Tab Left Sidebar (`330 px` width: `1. 出图与剖切`, `2. 标注与导出`)
      - Manual Interactive `A-A` Section (`水平/垂直` + `全剖/半剖/阶梯剖`) & `B` Detail View Placement
      - Interactive 10-Type Engineering Symbol Placement on Canvas
    """

    def __init__(self, config_path: str = "config/drawing_config.json", initial_step: Optional[str] = None) -> None:
        super().__init__()
        t_boot0 = time.perf_counter()
        ensure_standard_app_directories()

        self.config_path = resolve_global_config_path(config_path)
        self.config = DrawingConfig.load_json(self.config_path)

        self.selected_step_path: Optional[Path] = Path(initial_step) if initial_step else None
        self.master_result: Optional[ConversionResult] = None
        self.current_result: Optional[ConversionResult] = None
        self._subpart_results_cache: Dict[int, ConversionResult] = {}
        self._sheet_configs: Dict[int, DrawingConfig] = {}
        self._custom_sheet_counter: int = 1
        self._active_sheet_key: int = 0
        self.worker: Optional[StepConvertWorker] = None
        self._job_busy = False
        self._pending_job: Optional[Dict[str, Any]] = None
        self._refresh_debounce = DebounceController(interval_ms=REFRESH_DEBOUNCE_MS)
        self._save_debounce = DebounceController(interval_ms=CONFIG_SAVE_DEBOUNCE_MS)
        self._refresh_timer = None
        self._save_timer = None
        self.view_checkboxes: Dict[str, QCheckBox] = {}
        self.draggable_view_items: Dict[str, DraggableViewRectItem] = {}
        self.canvas_element_handles: List[DraggableCanvasElementItem] = []
        self.layout_drag_locked: bool = False
        self._preview_overlay_item: Optional[QGraphicsItem] = None
        self._snap_guide_items: List[QGraphicsItem] = []
        self._pending_place_view_code: str = "FRONT"
        self.active_canvas_tool: str = ""
        self.show_canvas_grid: bool = False
        self.enable_ortho_snap: bool = True
        self._undo_stack: List[Tuple[str, Dict[str, Any]]] = []
        self._redo_stack: List[Tuple[str, Dict[str, Any]]] = []
        self._restoring_snapshot: bool = False
        self._first_show = True

        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        if hasattr(self, "setFont"):
            self.setFont(create_universal_qfont("Microsoft YaHei UI", point_size=10))
        if hasattr(self, "setAcceptDrops"):
            self.setAcceptDrops(True)
        try:
            ui_font = app.font() if app is not None else QFont(resolve_ui_font_family())
            if hasattr(self, "setFont"):
                self.setFont(ui_font)
            app_inst = QApplication.instance() if callable(getattr(QApplication, "instance", None)) else None
            if app_inst is not None and hasattr(app_inst, "setFont"):
                app_inst.setFont(ui_font)
        except Exception:
            pass
        self.resize(1520, 920)
        self._build_native_ui()
        self._init_v4_commercial_extensions()
        self._retranslate_ui()

        self._render_fast_standby_frame_in_memory()
        self._refresh_timer = _try_make_single_shot_timer(self, REFRESH_DEBOUNCE_MS, self._on_refresh_debounce_fired)
        self._save_timer = _try_make_single_shot_timer(self, CONFIG_SAVE_DEBOUNCE_MS, self._on_save_debounce_fired)
        boot_ms = (time.perf_counter() - t_boot0) * 1000.0
        get_app_logger().info("GUI 主窗口初始化完成 (耗时 %.1f ms)", boot_ms)
        self._init_startup_notice()

    def _init_startup_notice(self) -> None:
        """初始化启动提示/更新检查控制器（测试或显式关闭时不调度网络检查）。"""
        self._notice_config = None
        self._notice_controller = None
        try:
            import os as _os
            import sys as _sys
            from gui.startup_notice import StartupNoticeController, make_step2dxf_notice_config
            lang = "en" if str(self.config.ui_language).lower().startswith("en") else "zh"
            self._notice_config = make_step2dxf_notice_config(lang)
            self._notice_controller = StartupNoticeController(self._notice_config, self)
            under_tests = (
                ("pytest" in _sys.modules)
                or bool(_os.environ.get("PYTEST_CURRENT_TEST"))
                or bool(_os.environ.get("STEP2DXF_NO_STARTUP_NOTICE"))
            )
            if not under_tests:
                self._notice_controller.schedule_startup_check(1800, parent=self)
        except Exception:
            self._notice_config = None
            self._notice_controller = None

    @property
    def lang(self) -> str:
        return self.config.ui_language

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._first_show:
            self._first_show = False
            QTimer.singleShot(25, self.on_fit_view)
            QTimer.singleShot(80, self._deferred_post_boot_init)

    def _deferred_post_boot_init(self) -> None:
        try:
            ensure_builtin_dxf_templates(FRAMES_DIR)
            if self.selected_step_path and self.selected_step_path.exists():
                self._load_and_convert_step_file(self.selected_step_path)
        except Exception:
            pass

    def _render_fast_standby_frame_in_memory(self) -> None:
        if not str(getattr(self.config, "scale_label", "") or "").strip():
            self.config.scale_label = "1:1"
            self.config.dimscale = 1.0
        saved_dimscale = self.config.dimscale
        self.config.dimscale = 1.0
        self.config.sync_block_attrs_from_fields()
        sheet_w = self.config.paper_width_mm
        sheet_h = self.config.paper_height_mm
        entities, _fz, block_defs, block_inserts = build_gb_sheet_frame_and_title(self.config, model=None)
        self.config.dimscale = saved_dimscale
        empty_model = LoadedStepModel(
            file_path="",
            drawing_no=self.config.preset_drawing_no,
            part_name=self.config.preset_part_name,
            material=self.config.material_name,
            shape=None,
            bbox_3d=(0.0, 0.0, 0.0, 100.0, 100.0, 100.0),
            bom_items=[],
            total_weight_kg=0.0,
        )
        self.current_result = ConversionResult(
            step_file="",
            dxf_file=str(OUTPUT_DXF_DIR / "standby_frame.dxf"),
            preview_png=None,
            model=empty_model,
            features_3d=FeatureSummary3D(),
            dxf_content="",
            raw_views={},
            placed_views={},
            entities=entities,
            dimension_blocks=[],
            sheet_width_mm=sheet_w,
            sheet_height_mm=sheet_h,
            scale_label=str(self.config.scale_label or "1:1"),
            has_dimensions=False,
            hlr_cache_hit=True,
            elapsed_ms=1.0,
            layer_counts={"BORDER_TITLE": len(entities)},
            stats={
                "visible_lines": 0,
                "hidden_lines": 0,
                "center_lines": 0,
                "circles": 0,
                "dimensions": 0,
                "bom_parts": 0,
                "total_entities": len(entities),
            },
            block_defs=block_defs,
            block_inserts=block_inserts,
        )
        self._render_result_to_scene(self.current_result, fit=True, interactive_drag=False)
        self.progress_bar.setVisible(False)
        tpl_name = Path(self.config.dxf_template_file).name
        self.lbl_status.setText(
            tr(
                "status_standby",
                self.lang,
                tpl=tpl_name,
                w=self.config.paper_width_mm,
                h=self.config.paper_height_mm,
            )
        )

    def _show_localized_msg(self, icon: object, title_key: str, body_text: str) -> None:
        box = QMessageBox(self)
        if hasattr(box, "setWindowIcon"):
            box.setWindowIcon(get_app_icon())
        box.setIcon(icon)
        box.setWindowTitle(tr(title_key, self.lang))
        box.setText(body_text)
        btn_ok = box.addButton(tr("ok", self.lang), QMessageBox.AcceptRole)
        box.setDefaultButton(btn_ok)
        box.exec()

    def _wrap_tab_scroll(self, content_widget: QWidget) -> QScrollArea:
        content_widget.setMinimumWidth(292)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(content_widget)
        return scroll

    def _configure_sidebar_combo(self, cmb: QComboBox) -> QComboBox:
        if hasattr(QComboBox, "AdjustToMinimumContentsLengthWithIcon"):
            cmb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        if hasattr(cmb, "setMinimumContentsLength"):
            cmb.setMinimumContentsLength(6)
        if hasattr(cmb, "view") and callable(cmb.view):
            v = cmb.view()
            if v is not None and hasattr(v, "setMinimumWidth"):
                v.setMinimumWidth(320)
        return cmb

    def dragEnterEvent(self, event) -> None:
        if hasattr(event, "mimeData") and event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        if hasattr(event, "mimeData") and event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                local_p = url.toLocalFile() if hasattr(url, "toLocalFile") else ""
                if local_p and self.handle_dropped_file(local_p):
                    event.acceptProposedAction()
                    return
        super().dropEvent(event)

    def handle_dropped_file(self, file_path: str | Path) -> bool:
        p = Path(file_path)
        if not p.exists() or not p.is_file():
            return False
        ext = p.suffix.lower()
        if ext in (".stp", ".step"):
            self._load_and_convert_step_file(p)
            self.lbl_status.setText(tr("status_dropped_step", self.lang, name=p.name))
            return True
        if ext == ".dxf":
            dst = FRAMES_DIR / p.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if p.resolve() != dst.resolve():
                shutil.copyfile(p, dst)
            self.config.dxf_template_file = as_app_relative(dst)
            self.config.auto_recommend_paper = False
            self._sync_config_to_ui()
            self.on_refresh_frame_only()
            return True
        return False

    def _style_muted_hint_label(self, lbl: QLabel) -> None:
        if hasattr(lbl, "setWordWrap"):
            lbl.setWordWrap(True)
        try:
            from PySide6.QtGui import QPalette
            if hasattr(lbl, "setFont"):
                lbl.setFont(create_universal_qfont("Microsoft YaHei UI", point_size=9))
            if hasattr(lbl, "palette") and hasattr(lbl, "setPalette"):
                pal = lbl.palette()
                pal.setColor(QPalette.WindowText, QColor("#64748b"))
                lbl.setPalette(pal)
        except Exception:
            pass

    def _get_scene_qfont(self):
        if getattr(self, "_cached_scene_qfont", None) is None:
            f = create_universal_qfont(self.config.font_family)
            f.setPixelSize(48)
            self._cached_scene_qfont = f
        return self._cached_scene_qfont

    def _build_native_ui(self) -> None:
        # =====================================================================
        # 1. Top Menu Bar (Clean 5-Menu CAD-Standard Structure + Complete Keyboard Shortcuts)
        # =====================================================================
        menubar = self.menuBar()
        self.menu_file = menubar.addMenu("")
        self.menu_view = menubar.addMenu("")
        self.menu_dim = menubar.addMenu("")
        self.menu_settings = menubar.addMenu("")
        self.menu_help = menubar.addMenu("")

        # --- File Menu ---
        self.m_open_stp = QAction(self)
        self.m_open_stp.setShortcut(QKeySequence.Open)
        self.m_open_stp.triggered.connect(self.on_select_step_file)

        self.m_batch_dir = QAction(self)
        self.m_batch_dir.setShortcut(QKeySequence("Ctrl+Shift+B"))
        self.m_batch_dir.triggered.connect(self.on_batch_convert_folder)

        self.m_export_dxf = QAction(self)
        self.m_export_dxf.setShortcut(QKeySequence.Save)
        self.m_export_dxf.triggered.connect(self.on_export_dxf)

        self.m_export_all_dxf = QAction(self)
        self.m_export_all_dxf.setShortcut(QKeySequence("Ctrl+Shift+S"))
        self.m_export_all_dxf.triggered.connect(self.on_export_all_dxf)

        self.m_export_pdf_color = QAction(self)
        self.m_export_pdf_color.setShortcut(QKeySequence("Ctrl+P"))
        self.m_export_pdf_color.triggered.connect(self.on_export_pdf_color)

        self.m_export_pdf_bw = QAction(self)
        self.m_export_pdf_bw.setShortcut(QKeySequence("Ctrl+Alt+P"))
        self.m_export_pdf_bw.triggered.connect(self.on_export_pdf_bw)

        self.m_export_all_pdf = QAction(self)
        self.m_export_all_pdf.setShortcut(QKeySequence("Ctrl+Shift+E"))
        self.m_export_all_pdf.triggered.connect(self.on_export_all_pdf)

        self.m_export_png = QAction(self)
        self.m_export_png.setShortcut(QKeySequence("Ctrl+Shift+P"))
        self.m_export_png.triggered.connect(self.on_export_png)

        self.m_save_cfg = QAction(self)
        self.m_save_cfg.setShortcut(QKeySequence("Ctrl+Alt+S"))
        self.m_save_cfg.triggered.connect(self.on_save_config)

        self.m_exit = QAction(self)
        self.m_exit.setShortcut(QKeySequence.Quit)
        self.m_exit.triggered.connect(self.close)

        self.menu_file.addAction(self.m_open_stp)
        self.menu_file.addAction(self.m_batch_dir)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.m_export_dxf)
        self.menu_file.addAction(self.m_export_all_dxf)
        self.menu_file.addAction(self.m_export_all_pdf)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.m_save_cfg)
        self.menu_file.addSeparator()
        self.menu_file.addAction(self.m_exit)

        # --- View Menu ---
        self.m_undo = QAction(self)
        self.m_undo.setShortcut(QKeySequence("Ctrl+Z"))
        self.m_undo.setEnabled(False)
        self.m_undo.triggered.connect(self.on_undo)

        self.m_redo = QAction(self)
        self.m_redo.setShortcut(QKeySequence("Ctrl+Y"))
        self.m_redo.setEnabled(False)
        self.m_redo.triggered.connect(self.on_redo)

        self.m_switch_2d = QAction(self)
        self.m_switch_2d.setShortcut(QKeySequence("F2"))
        self.m_switch_2d.triggered.connect(lambda: self.center_tabs.setCurrentIndex(0))

        self.m_switch_3d = QAction(self)
        self.m_switch_3d.setShortcut(QKeySequence("F3"))
        self.m_switch_3d.triggered.connect(self.on_switch_to_3d_tab)

        self.m_fit = QAction(self)
        self.m_fit.setShortcut(QKeySequence("F"))
        self.m_fit.triggered.connect(self.on_fit_view)

        self.m_zoom_in = QAction(self)
        self.m_zoom_in.setShortcut(QKeySequence.ZoomIn)
        self.m_zoom_in.triggered.connect(lambda: self.viewport_view.scale(1.2, 1.2))

        self.m_zoom_out = QAction(self)
        self.m_zoom_out.setShortcut(QKeySequence.ZoomOut)
        self.m_zoom_out.triggered.connect(lambda: self.viewport_view.scale(1.0 / 1.2, 1.0 / 1.2))

        self.m_toggle_grid = QAction(self)
        self.m_toggle_grid.setShortcut(QKeySequence("Ctrl+M"))
        self.m_toggle_grid.setCheckable(True)
        self.m_toggle_grid.setChecked(self.show_canvas_grid)
        self.m_toggle_grid.triggered.connect(self.on_toggle_canvas_grid)

        self.m_toggle_snap = QAction(self)
        self.m_toggle_snap.setShortcut(QKeySequence("Ctrl+Shift+M"))
        self.m_toggle_snap.setCheckable(True)
        self.m_toggle_snap.setChecked(self.enable_ortho_snap)
        self.m_toggle_snap.triggered.connect(self.on_toggle_ortho_snap)

        # 暗黑/白纸画布主题切换菜单项
        self.m_toggle_dark_canvas = QAction(self)
        self.m_toggle_dark_canvas.setCheckable(True)
        self.m_toggle_dark_canvas.setChecked(bool(getattr(self.config, "canvas_dark_theme", False)))
        self.m_toggle_dark_canvas.triggered.connect(self.on_toggle_canvas_theme)

        self.m_lock_layout = QAction(self)
        self.m_lock_layout.setCheckable(True)
        self.m_lock_layout.setChecked(bool(getattr(self, "layout_drag_locked", False)))
        self.m_lock_layout.triggered.connect(self.on_toggle_layout_drag_lock)

        self.m_reset_layout = QAction(self)
        self.m_reset_layout.setShortcut(QKeySequence("Ctrl+G"))
        self.m_reset_layout.triggered.connect(self.on_reset_view_positions)

        self.m_del_selected = QAction(self)
        self.m_del_selected.setShortcut(QKeySequence("Del"))
        self.m_del_selected.triggered.connect(self.on_delete_selected_canvas_items)

        self.m_force_hlr = QAction(self)
        self.m_force_hlr.setShortcut(QKeySequence("Ctrl+R"))
        self.m_force_hlr.triggered.connect(self.on_force_recalculate_hlr)

        self.menu_view.addAction(self.m_undo)
        self.menu_view.addAction(self.m_redo)
        self.menu_view.addSeparator()
        self.menu_view.addAction(self.m_fit)
        self.menu_view.addSeparator()
        self.menu_view.addSeparator()
        self.menu_view.addAction(self.m_reset_layout)
        self.menu_view.addAction(self.m_force_hlr)
        self.menu_view.addAction(self.m_del_selected)

        # --- Annotation Menu (Dedicated CAD Dimensioning Menu) ---
        self.m_auto_dim = QAction(self)
        self.m_auto_dim.setShortcut(QKeySequence("F5"))
        self.m_auto_dim.triggered.connect(self.on_finalize_auto_dimensions)

        self.m_clear_dims = QAction(self)
        self.m_clear_dims.setShortcut(QKeySequence("Ctrl+Shift+D"))
        self.m_clear_dims.triggered.connect(self.on_clear_dimensions)
        self.m_clear_dims.setEnabled(False)

        curr_term = str(getattr(self.config, "dim_terminator_style", "ARROW") or "ARROW").upper()
        self.m_term_arrow = QAction(self)
        self.m_term_arrow.setCheckable(True)
        self.m_term_arrow.setChecked(curr_term != "OBLIQUE")
        self.m_term_arrow.triggered.connect(lambda _chk=False: self.on_set_dim_terminator_style("ARROW"))

        self.m_term_oblique = QAction(self)
        self.m_term_oblique.setCheckable(True)
        self.m_term_oblique.setChecked(curr_term == "OBLIQUE")
        self.m_term_oblique.triggered.connect(lambda _chk=False: self.on_set_dim_terminator_style("OBLIQUE"))

        self.m_dlg_dim = QAction(self)
        self.m_dlg_dim.setShortcut(QKeySequence("Ctrl+D"))
        self.m_dlg_dim.triggered.connect(self.on_open_dim_dialog)

        self.menu_dim.addAction(self.m_auto_dim)
        self.menu_dim.addAction(self.m_clear_dims)

        # --- Settings Menu (with BOM & Language submenu) ---
        self.m_dlg_tpl = QAction(self)
        self.m_dlg_tpl.setShortcut(QKeySequence("Ctrl+T"))
        self.m_dlg_tpl.triggered.connect(self.on_open_frame_dialog)

        self.m_dlg_lyr = QAction(self)
        self.m_dlg_lyr.setShortcut(QKeySequence("Ctrl+L"))
        self.m_dlg_lyr.triggered.connect(self.on_open_layer_dialog)

        self.m_dlg_bom = QAction(self)
        self.m_dlg_bom.setShortcut(QKeySequence("Ctrl+B"))
        self.m_dlg_bom.triggered.connect(self.on_open_bom_dialog)

        self.menu_settings.addAction(self.m_dlg_tpl)
        self.menu_settings.addAction(self.m_dlg_dim)
        self.menu_settings.addAction(self.m_dlg_lyr)
        self.menu_settings.addAction(self.m_dlg_bom)
        self.menu_settings.addSeparator()

        self.m_lang_zh = QAction("中文 (简体)", self)
        self.m_lang_zh.setCheckable(True)
        self.m_lang_zh.triggered.connect(lambda: self.on_switch_language("zh_CN"))
        self.m_lang_en = QAction("English", self)
        self.m_lang_en.setCheckable(True)
        self.m_lang_en.triggered.connect(lambda: self.on_switch_language("en_US"))
        self.menu_settings.addAction(self.m_lang_zh)
        self.menu_settings.addAction(self.m_lang_en)

        # --- Help Menu ---
        self.m_user_manual = QAction(self)
        self.m_user_manual.triggered.connect(self.on_show_user_manual_dialog)
        self.m_shortcuts = QAction(self)
        self.m_shortcuts.setShortcut(QKeySequence("F1"))
        self.m_shortcuts.triggered.connect(self.on_show_shortcuts_dialog)
        self.m_about = QAction(self)
        self.m_about.triggered.connect(self.on_show_about_dialog)

        self.m_onboarding = QAction(self)
        self.m_onboarding.triggered.connect(self.on_show_onboarding_dialog)
        self.menu_help.addAction(self.m_user_manual)
        self.menu_help.addSeparator()
        self.menu_help.addAction(self.m_about)

        # =====================================================================
        # 2. Top Toolbar (Core Actions Only — Clean Native Style)
        # =====================================================================
        self.toolbar = QToolBar(self)
        self.toolbar.setMovable(False)
        if hasattr(Qt, "ToolButtonTextOnly") and hasattr(self.toolbar, "setToolButtonStyle"):
            self.toolbar.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(Qt.TopToolBarArea, self.toolbar)

        self.act_open_stp = self.toolbar.addAction("打开模型")
        self.act_open_stp.triggered.connect(self.on_select_step_file)

        self.toolbar.addSeparator()

        self.act_undo = self.toolbar.addAction("撤销")
        self.act_undo.setEnabled(False)
        self.act_undo.triggered.connect(self.on_undo)

        self.act_redo = self.toolbar.addAction("重做")
        self.act_redo.setEnabled(False)
        self.act_redo.triggered.connect(self.on_redo)

        self.toolbar.addSeparator()

        self.act_reset_layout = self.toolbar.addAction("自动排版")
        self.act_reset_layout.triggered.connect(self.on_reset_view_positions)

        self.act_auto_dim = self.toolbar.addAction("生成标注")
        self.act_auto_dim.triggered.connect(self.on_finalize_auto_dimensions)

        self.act_clear_dims = self.toolbar.addAction("清除标注")
        self.act_clear_dims.triggered.connect(self.on_clear_dimensions)
        self.act_clear_dims.setEnabled(False)

        self.toolbar.addSeparator()

        self.act_place_sec = self.toolbar.addAction("剖视 A-A")
        self.act_place_sec.setCheckable(True)
        self.act_place_sec.triggered.connect(self.on_activate_manual_section_tool)

        self.act_place_det = self.toolbar.addAction("放大图 B")
        self.act_place_det.setCheckable(True)
        self.act_place_det.triggered.connect(self.on_activate_manual_detail_tool)

        self.toolbar.addSeparator()

        self.act_lock_layout = self.toolbar.addAction("锁定布局")
        if hasattr(self.act_lock_layout, "setCheckable"):
            self.act_lock_layout.setCheckable(True)
        if hasattr(self.act_lock_layout, "setToolTip"):
            self.act_lock_layout.setToolTip("锁定视图位置防误拖（开启后左键任意处均可平移画布；中键或空格+左键始终支持平移）")
        self.act_lock_layout.triggered.connect(self.on_toggle_layout_drag_lock)

        self.act_fit = self.toolbar.addAction("全屏居中")
        self.act_fit.triggered.connect(self.on_fit_view)

        self.toolbar.addSeparator()

        self.act_export_dxf = QAction("导出当前 DXF", self)
        self.act_export_dxf.triggered.connect(self.on_export_dxf)

        self.act_export_all_dxf = QAction("导出所有 DXF (总成+零件)", self)
        self.act_export_all_dxf.triggered.connect(self.on_export_all_dxf)

        self.act_export_pdf_cur = QAction("导出当前 PDF", self)
        self.act_export_pdf_cur.triggered.connect(self.on_export_pdf_color)

        self.act_export_pdf_all = QAction("导出所有 PDF (合并)", self)
        self.act_export_pdf_all.triggered.connect(self.on_export_all_pdf)

        self.btn_toolbar_export = QToolButton(self.toolbar)
        if hasattr(self.btn_toolbar_export, "setText"):
            self.btn_toolbar_export.setText("导出")
        if hasattr(self.btn_toolbar_export, "setPopupMode") and hasattr(QToolButton, "InstantPopup"):
            self.btn_toolbar_export.setPopupMode(QToolButton.InstantPopup)
        self.menu_toolbar_export = QMenu(self.btn_toolbar_export)
        self.menu_toolbar_export.addAction(self.act_export_dxf)
        self.menu_toolbar_export.addAction(self.act_export_all_dxf)
        self.menu_toolbar_export.addSeparator()
        self.menu_toolbar_export.addAction(self.act_export_pdf_cur)
        self.menu_toolbar_export.addAction(self.act_export_pdf_all)
        self.menu_toolbar_export.addSeparator()
        self.act_export_pkg = QAction("导出工程资料包 (DXF+PDF+BOM)", self)
        self.act_export_pkg.triggered.connect(lambda: self.on_export_engineering_package())
        self.menu_toolbar_export.addAction(self.act_export_pkg)
        if hasattr(self.btn_toolbar_export, "setMenu"):
            self.btn_toolbar_export.setMenu(self.menu_toolbar_export)
        if hasattr(self.toolbar, "addWidget"):
            self.toolbar.addWidget(self.btn_toolbar_export)
        else:
            self.toolbar.addAction(self.act_export_dxf)

        # Keep lightweight non-toolbar actions for programmatic compatibility
        self.act_batch_dir = QAction(self)
        self.act_batch_dir.triggered.connect(self.on_batch_convert_folder)
        self.act_project_views = QAction(self)
        self.act_project_views.triggered.connect(self.on_project_views_for_layout)
        self.act_refresh_frame = QAction(self)
        self.act_refresh_frame.triggered.connect(self.on_refresh_frame_only)
        self.act_toggle_grid = self.m_toggle_grid
        self.act_toggle_snap = self.m_toggle_snap
        self.act_view_3d = self.m_switch_3d
        self.act_custom_frame = self.m_dlg_tpl
        self.act_dim_cfg = self.m_dlg_dim
        self.act_layer_cfg = self.m_dlg_lyr

        # =====================================================================
        # 3. Central Splitter: Resizable Left Sidebar (Persistent Sheet Header + 2 Tabs) + Right 2D/3D Viewports
        # =====================================================================
        splitter = QSplitter(Qt.Horizontal, self)
        if hasattr(splitter, "setChildrenCollapsible"):
            splitter.setChildrenCollapsible(False)
        if hasattr(splitter, "setHandleWidth"):
            splitter.setHandleWidth(4)
        self.setCentralWidget(splitter)

        self.sidebar_container = QWidget(splitter)
        self.sidebar_container.setMinimumWidth(275)
        self.sidebar_container.setMaximumWidth(400)
        v_side = QVBoxLayout(self.sidebar_container)
        v_side.setContentsMargins(6, 6, 6, 6)
        v_side.setSpacing(6)

        # ---------------------------------------------------------------------
        # Persistent Sidebar Header (`grp_model_file`): Model, Samples & Multi-Sheet Switcher
        # (Visible across both Tab 1 and Tab 2 for instant sheet switching)
        # ---------------------------------------------------------------------
        self.grp_model_file = QGroupBox()
        v_mf = QVBoxLayout(self.grp_model_file)
        v_mf.setContentsMargins(8, 8, 8, 8)
        v_mf.setSpacing(5)

        row_file = QHBoxLayout()
        row_file.setSpacing(4)
        self.edt_step_file = QLineEdit()
        self.edt_step_file.setReadOnly(True)
        self.edt_step_file.setMinimumWidth(0)
        try:
            from PySide6.QtWidgets import QSizePolicy as _QSP
            self.edt_step_file.setSizePolicy(_QSP.Ignored, _QSP.Fixed)
        except Exception:
            pass
        if self.selected_step_path:
            self.edt_step_file.setText(Path(self.selected_step_path).name)
            if hasattr(self.edt_step_file, 'setCursorPosition'):
                self.edt_step_file.setCursorPosition(0)
            if hasattr(self.edt_step_file, "setToolTip"):
                self.edt_step_file.setToolTip(str(self.selected_step_path))
        self.btn_browse = QPushButton()
        self.btn_browse.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_browse.clicked.connect(self.on_select_step_file)
        row_file.addWidget(self.edt_step_file, 1)
        if hasattr(self.btn_browse, "setSizePolicy"):
            self.btn_browse.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row_file.addWidget(self.btn_browse)
        v_mf.addLayout(row_file)

        row_demo = QHBoxLayout()
        self.lbl_builtin_demo = QLabel()
        self.btn_load_sample = QPushButton(tr("ui_btn_load_sample", self.lang))
        self.btn_load_sample.clicked.connect(self.on_open_sample_browser)
        row_demo.addWidget(self.lbl_builtin_demo)
        row_demo.addWidget(self.btn_load_sample, 1)
        v_mf.addLayout(row_demo)

        self.lbl_active_sheet = QLabel()
        self.lbl_active_sheet.setVisible(False)
        self.cmb_active_sheet = self._configure_sidebar_combo(QComboBox())
        self.cmb_active_sheet.setVisible(False)
        self.cmb_active_sheet.currentIndexChanged.connect(self.on_active_sheet_changed)

        self.list_sheets = QListWidget()
        self.list_sheets.setMinimumHeight(64)
        self.list_sheets.setMaximumHeight(92)
        if hasattr(self.list_sheets, "itemClicked"):
            self.list_sheets.itemClicked.connect(self.on_sheet_list_item_clicked)
        v_mf.addWidget(self.list_sheets)

        row_sheet_btns = QHBoxLayout()
        self.btn_add_sheet = QPushButton("+ 新增图纸")
        self.btn_add_sheet.setMinimumHeight(24)
        self.btn_add_sheet.clicked.connect(self.on_add_custom_sheet)
        self.btn_del_sheet = QPushButton("- 删除图纸")
        if hasattr(self.btn_del_sheet, "setObjectName"):
            pass  # neutral monochrome (Rule 24)
        self.btn_del_sheet.setMinimumHeight(24)
        self.btn_del_sheet.clicked.connect(self.on_delete_current_sheet)
        self.btn_open_proj_dir = QPushButton("打开项目目录")
        self.btn_open_proj_dir.setMinimumHeight(24)
        self.btn_open_proj_dir.clicked.connect(self.on_open_project_dir)
        self.btn_open_proj_dir.setVisible(False)
        for _b in (self.btn_add_sheet, self.btn_del_sheet):
            if hasattr(_b, "setSizePolicy"):
                _b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row_sheet_btns.addWidget(self.btn_add_sheet)
        row_sheet_btns.addWidget(self.btn_del_sheet)
        row_sheet_btns.addStretch(1)
        v_mf.addLayout(row_sheet_btns)

        self.btn_export_all_dxf_t1 = QPushButton("导出所有DXF (总成+零件)")
        self.btn_export_all_dxf_t1.setMinimumHeight(24)
        self.btn_export_all_dxf_t1.clicked.connect(self.on_export_all_dxf)
        self.btn_export_all_dxf_t1.setVisible(False)

        self.btn_switch_3d = QPushButton("3D 视图")
        self.btn_switch_3d.setVisible(False)
        self.btn_switch_3d.clicked.connect(self.on_switch_to_3d_tab)
        self.btn_popout_3d = QPushButton("独立 3D")
        self.btn_popout_3d.setVisible(False)
        self.btn_force_hlr = QPushButton()
        self.btn_force_hlr.setVisible(False)
        self.btn_force_hlr.clicked.connect(self.on_force_recalculate_hlr)
        v_side.addWidget(self.grp_model_file)

        self.left_tabs = QTabWidget(self.sidebar_container)
        v_side.addWidget(self.left_tabs, 1)

        # ---------------------------------------------------------------------
        # Left Tab 1: `1. 视图与剖切` (Dynamic View Manager, Manual Section A-A / Detail B & Sheet Standards)
        # ---------------------------------------------------------------------
        tab1 = QWidget()
        v_t1 = QVBoxLayout(tab1)
        v_t1.setContentsMargins(6, 6, 6, 6)
        v_t1.setSpacing(8)

        # Group 1B: Dynamic View & Section List Manager + One-Click Auto-Layout
        self.grp_manual_sec = QGroupBox("视图与剖切管理")
        v_ms = QVBoxLayout(self.grp_manual_sec)
        v_ms.setContentsMargins(8, 8, 8, 8)
        v_ms.setSpacing(6)

        self.list_views = QListWidget()
        self.list_views.setMinimumHeight(92)
        self.list_views.setMaximumHeight(130)
        if hasattr(self.list_views, "itemClicked"):
            self.list_views.itemClicked.connect(self.on_view_list_item_clicked)
        v_ms.addWidget(self.list_views)

        self.cmb_add_view_type = self._configure_sidebar_combo(QComboBox())
        for v_code in ALL_VIEW_CODES:
            self.cmb_add_view_type.addItem(v_code, v_code)
        v_ms.addWidget(self.cmb_add_view_type)

        row_add_v = QHBoxLayout()
        row_add_v.setSpacing(6)
        self.btn_add_view_or_sec = QPushButton("+ 放置/添加")
        self.btn_add_view_or_sec.setMinimumHeight(24)
        self.btn_add_view_or_sec.clicked.connect(self.on_add_or_place_view_from_ui)
        self.btn_del_selected_view = QPushButton("- 删除视图")
        if hasattr(self.btn_del_selected_view, "setObjectName"):
            pass  # neutral monochrome (Rule 24)
        self.btn_del_selected_view.setMinimumHeight(24)
        self.btn_del_selected_view.clicked.connect(self.on_delete_selected_view)
        for _b in (self.btn_add_view_or_sec, self.btn_del_selected_view):
            if hasattr(_b, "setSizePolicy"):
                _b.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row_add_v.addWidget(self.btn_add_view_or_sec)
        row_add_v.addWidget(self.btn_del_selected_view)
        row_add_v.addStretch(1)
        v_ms.addLayout(row_add_v)

        row_main_btns = QHBoxLayout()
        self.btn_reset_pos = QPushButton("一键排版对齐")
        self.btn_reset_pos.setMinimumHeight(24)
        self.btn_reset_pos.clicked.connect(self.on_reset_view_positions)
        self.btn_project = QPushButton()
        self.btn_project.setMinimumHeight(24)
        self.btn_project.clicked.connect(self.on_project_views_for_layout)
        self.btn_autodim = QPushButton()
        if hasattr(self.btn_autodim, "setObjectName"):
            pass  # neutral monochrome button (Rule 24)
        self.btn_autodim.setMinimumHeight(24)
        self.btn_autodim.clicked.connect(self.on_finalize_auto_dimensions)
        self.btn_clear_dims = QPushButton()
        self.btn_clear_dims.setMinimumHeight(24)
        self.btn_clear_dims.clicked.connect(self.on_clear_dimensions)
        self.btn_clear_dims.setEnabled(False)
        self.btn_project.setVisible(False)
        self.btn_autodim.setVisible(False)
        self.btn_clear_dims.setVisible(False)
        self.btn_reset_pos.setVisible(False)

        self.btn_place_section_aa = QPushButton("放置 A-A")
        self.btn_place_section_aa.setCheckable(True)
        self.btn_place_section_aa.clicked.connect(self.on_activate_manual_section_tool)
        self.btn_place_section_aa.setVisible(False)
        self.btn_place_detail_b = QPushButton("放置放大 B")
        self.btn_place_detail_b.setCheckable(True)
        self.btn_place_detail_b.clicked.connect(self.on_activate_manual_detail_tool)
        self.btn_place_detail_b.setVisible(False)
        self.btn_remove_sec_det = QPushButton("清除剖切/放大图")
        if hasattr(self.btn_remove_sec_det, "setObjectName"):
            self.btn_remove_sec_det.setObjectName("dangerBtn")
        self.btn_remove_sec_det.setMinimumHeight(24)
        self.btn_remove_sec_det.clicked.connect(self.on_remove_manual_section_and_detail)

        # Collapsible section options (collapsed by default to keep Tab 1 clean)
        self.btn_toggle_sec_adv = QPushButton("剖切参数设置")
        if hasattr(self.btn_toggle_sec_adv, "setCheckable"):
            self.btn_toggle_sec_adv.setCheckable(True)
        if hasattr(self.btn_toggle_sec_adv, "setFlat"):
            self.btn_toggle_sec_adv.setFlat(True)
        self.sec_adv_panel = QWidget()
        v_sec_adv = QVBoxLayout(self.sec_adv_panel)
        v_sec_adv.setContentsMargins(2, 2, 2, 2)
        v_sec_adv.setSpacing(4)
        form_sec = QFormLayout()
        form_sec.setVerticalSpacing(4)
        self.lbl_sec_dir = QLabel("剖切方向:")
        self.cmb_section_dir = self._configure_sidebar_combo(QComboBox())
        self.cmb_section_dir.addItem("水平剖切 (A-A)", "HORIZONTAL")
        self.cmb_section_dir.addItem("垂直剖切 (A-A)", "VERTICAL")
        if getattr(self.config, "section_aa_dir", "HORIZONTAL") == "VERTICAL":
            self.cmb_section_dir.setCurrentIndex(1)
        self.cmb_section_dir.currentIndexChanged.connect(self._on_section_params_changed)

        self.lbl_sec_mode = QLabel("剖切方式:")
        self.cmb_section_mode = self._configure_sidebar_combo(QComboBox())
        self.cmb_section_mode.addItem("全剖视图", "FULL")
        self.cmb_section_mode.addItem("半剖视图", "HALF")
        self.cmb_section_mode.addItem("阶梯剖视", "OFFSET")
        curr_sm = getattr(self.config, "section_aa_mode", "FULL")
        for idx_sm in range(self.cmb_section_mode.count()):
            if self.cmb_section_mode.itemData(idx_sm) == curr_sm:
                self.cmb_section_mode.setCurrentIndex(idx_sm)
                break
        self.cmb_section_mode.currentIndexChanged.connect(self._on_section_params_changed)

        form_sec.addRow(self.lbl_sec_dir, self.cmb_section_dir)
        form_sec.addRow(self.lbl_sec_mode, self.cmb_section_mode)
        v_sec_adv.addLayout(form_sec)
        v_sec_adv.addWidget(self.btn_remove_sec_det)
        self.sec_adv_panel.setVisible(False)
        self.btn_toggle_sec_adv.toggled.connect(
            lambda chk: (
                self.sec_adv_panel.setVisible(bool(chk)),
                self.btn_toggle_sec_adv.setText("收起剖切参数" if chk else "剖切参数设置"),
            )
        )
        if hasattr(self.btn_toggle_sec_adv, "setSizePolicy"):
            self.btn_toggle_sec_adv.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_toggle_sec_adv.setVisible(False)
        row_sec_adv_btn = QHBoxLayout()
        row_sec_adv_btn.setContentsMargins(0, 0, 0, 0)
        row_sec_adv_btn.addWidget(self.btn_toggle_sec_adv)
        row_sec_adv_btn.addStretch(1)
        v_ms.addLayout(row_sec_adv_btn)
        v_ms.addWidget(self.sec_adv_panel)
        self.lbl_hint_view_pan = QLabel()
        self._style_muted_hint_label(self.lbl_hint_view_pan)
        self.lbl_hint_view_pan.setVisible(False)
        v_ms.addWidget(self.lbl_hint_view_pan)
        v_t1.addWidget(self.grp_manual_sec)

        # Group 1C: Sheet Scale & Standard (including visible First/Third Angle Projection)
        self.grp_step = QGroupBox()
        v_step = QVBoxLayout(self.grp_step)
        v_step.setContentsMargins(8, 8, 8, 8)
        v_step.setSpacing(6)
        self.lbl_select_views = QLabel()
        self.lbl_select_views.setVisible(False)
        for v_code in ALL_VIEW_CODES:
            chk = QCheckBox()
            chk.setChecked(v_code in self.config.enabled_views)
            chk.setVisible(False)
            self.view_checkboxes[v_code] = chk

        self.chk_auto_paper = QCheckBox()
        self.chk_auto_paper.setChecked(getattr(self.config, "auto_recommend_paper", True))
        self.chk_auto_paper.toggled.connect(self._on_auto_paper_toggled)
        v_step.addWidget(self.chk_auto_paper)

        form_proj = QFormLayout()
        form_proj.setVerticalSpacing(5)

        self.lbl_manual_paper = QLabel()
        self.cmb_manual_paper = self._configure_sidebar_combo(QComboBox())
        for fmt_code, tpl_rel, lbl_txt in [
            ("A4", "templates/frames/GB_A4_Horizontal.dxf", "A4 (297×210)"),
            ("A3", "templates/frames/GB_A3_Horizontal.dxf", "A3 (420×297)"),
            ("A2", "templates/frames/GB_A2_Horizontal.dxf", "A2 (594×420)"),
            ("A1", "templates/frames/GB_A1_Horizontal.dxf", "A1 (841×594)"),
            ("A0", "templates/frames/GB_A0_Horizontal.dxf", "A0 (1189×841)"),
            ("CUSTOM", "", "自定义图框尺寸 (mm)"),
        ]:
            self.cmb_manual_paper.addItem(lbl_txt, (fmt_code, tpl_rel))
        self._sync_manual_paper_combo_selection()
        self.cmb_manual_paper.setEnabled(not self.chk_auto_paper.isChecked())
        self.cmb_manual_paper.currentIndexChanged.connect(self._on_manual_paper_changed)

        # Custom paper width × height row (shown when manual CUSTOM paper is selected)
        self.custom_paper_row = QWidget()
        h_cp = QHBoxLayout(self.custom_paper_row)
        h_cp.setContentsMargins(0, 0, 0, 0)
        h_cp.setSpacing(4)
        self.spn_paper_w = QDoubleSpinBox()
        if hasattr(self.spn_paper_w, "setDecimals"):
            self.spn_paper_w.setRange(100.0, 3000.0)
            self.spn_paper_w.setDecimals(0)
            self.spn_paper_w.setSingleStep(10.0)
            self.spn_paper_w.setValue(float(getattr(self.config, "paper_width_mm", 420.0) or 420.0))
        self.spn_paper_h = QDoubleSpinBox()
        if hasattr(self.spn_paper_h, "setDecimals"):
            self.spn_paper_h.setRange(100.0, 2000.0)
            self.spn_paper_h.setDecimals(0)
            self.spn_paper_h.setSingleStep(10.0)
            self.spn_paper_h.setValue(float(getattr(self.config, "paper_height_mm", 297.0) or 297.0))
        self.btn_apply_custom_paper = QPushButton("应用")
        self.btn_apply_custom_paper.clicked.connect(self._on_apply_custom_paper_size)
        h_cp.addWidget(QLabel("宽"))
        h_cp.addWidget(self.spn_paper_w, 1)
        h_cp.addWidget(QLabel("×高"))
        h_cp.addWidget(self.spn_paper_h, 1)
        h_cp.addWidget(self.btn_apply_custom_paper)
        self.custom_paper_row.setVisible(False)

        self.chk_auto_scale = QCheckBox("自动比例")
        self.chk_auto_scale.setChecked(bool(getattr(self.config, "auto_view_scale", True)))
        self.chk_auto_scale.toggled.connect(self._on_auto_scale_toggled)

        self.lbl_scale_mode = QLabel()
        self.cmb_scale_mode = self._configure_sidebar_combo(QComboBox())
        if hasattr(self.cmb_scale_mode, "setEditable"):
            self.cmb_scale_mode.setEditable(True)
        if hasattr(self.cmb_scale_mode, "setInsertPolicy") and hasattr(QComboBox, "NoInsert"):
            self.cmb_scale_mode.setInsertPolicy(QComboBox.NoInsert)
        self.cmb_scale_mode.addItem("", "AUTO")
        for s_lbl in STANDARD_SCALES:
            self.cmb_scale_mode.addItem(s_lbl, s_lbl)
        if hasattr(self.cmb_scale_mode, "setToolTip"):
            self.cmb_scale_mode.setToolTip("可下拉选择常用比例，或直接手动输入任意比例（如 1:15、1:30、3:1）后回车")
        self.cmb_scale_mode.currentIndexChanged.connect(self.on_scale_combo_changed)
        if hasattr(self.cmb_scale_mode, "lineEdit") and self.cmb_scale_mode.lineEdit() is not None:
            le_sc = self.cmb_scale_mode.lineEdit()
            if hasattr(le_sc, "setPlaceholderText"):
                le_sc.setPlaceholderText("如 1:2 / 1:15 / 3:1")
            if hasattr(le_sc, "returnPressed"):
                le_sc.returnPressed.connect(self.on_scale_text_edited)
            if hasattr(le_sc, "editingFinished"):
                le_sc.editingFinished.connect(self.on_scale_text_edited)

        self.lbl_cad_std = QLabel()
        self.cmb_cad_std = self._configure_sidebar_combo(QComboBox())
        for std_code, std_lbl_key in [("GB", "std_GB"), ("ISO", "std_ISO"), ("ASME", "std_ASME"), ("DIN", "std_DIN")]:
            self.cmb_cad_std.addItem(tr(std_lbl_key, self.lang), std_code)
        curr_std = getattr(self.config, "drawing_standard", "GB")
        for i_s in range(self.cmb_cad_std.count()):
            if self.cmb_cad_std.itemData(i_s) == curr_std:
                self.cmb_cad_std.setCurrentIndex(i_s)
                break
        self.cmb_cad_std.currentIndexChanged.connect(self._on_cad_standard_changed)

        self.lbl_proj_std = QLabel()
        self.cmb_proj = self._configure_sidebar_combo(QComboBox())
        self.cmb_proj.addItem("", "FIRST_ANGLE")
        self.cmb_proj.addItem("", "THIRD_ANGLE")
        self.cmb_proj.setCurrentIndex(0 if self.config.projection_standard == "FIRST_ANGLE" else 1)
        self.cmb_proj.currentIndexChanged.connect(self._on_proj_std_changed)

        self.lbl_iso_dir = QLabel()
        self.cmb_iso_dir = self._configure_sidebar_combo(QComboBox())
        for iso_code, iso_key in [("SE", "iso_SE"), ("SW", "iso_SW"), ("NE", "iso_NE"), ("NW", "iso_NW")]:
            self.cmb_iso_dir.addItem(tr(iso_key, self.lang), iso_code)
        curr_iso = getattr(self.config, "iso_view_dir", "SE")
        for i_d in range(self.cmb_iso_dir.count()):
            if self.cmb_iso_dir.itemData(i_d) == curr_iso:
                self.cmb_iso_dir.setCurrentIndex(i_d)
                break
        self.cmb_iso_dir.currentIndexChanged.connect(self._on_iso_direction_changed)

        # Scale mode combo already includes "自动"; keep chk_auto_scale hidden for programmatic compatibility
        self.chk_auto_scale.setVisible(False)
        from core.presets import list_engineering_presets
        self.lbl_quick_preset = QLabel()
        self.cmb_quick_preset = self._configure_sidebar_combo(QComboBox())
        curr_preset = str(getattr(self.config, "active_preset", "GB_MACHINING") or "GB_MACHINING").upper()
        for _p in list_engineering_presets():
            self.cmb_quick_preset.addItem(_p.label(self.lang), _p.code)
        for _ip in range(self.cmb_quick_preset.count()):
            if str(self.cmb_quick_preset.itemData(_ip) or "").upper() == curr_preset:
                self.cmb_quick_preset.setCurrentIndex(_ip)
                break
        self.cmb_quick_preset.currentIndexChanged.connect(self._on_sidebar_preset_changed)

        form_proj.addRow(self.lbl_quick_preset, self.cmb_quick_preset)
        form_proj.addRow(self.lbl_manual_paper, self.cmb_manual_paper)
        form_proj.addRow("", self.custom_paper_row)
        form_proj.addRow(self.lbl_scale_mode, self.cmb_scale_mode)
        self.lbl_hlr_mode = QLabel()
        self.cmb_hlr_mode = self._configure_sidebar_combo(QComboBox())
        self.cmb_hlr_mode.addItem("精准 HLR (默认)", "EXACT")
        self.cmb_hlr_mode.addItem("快速 HLR", "FAST")
        _cur_hlr = str(getattr(self.config, "hlr_mode", "EXACT") or "EXACT").upper()
        self.cmb_hlr_mode.setCurrentIndex(1 if _cur_hlr == "FAST" else 0)
        self.cmb_hlr_mode.currentIndexChanged.connect(self._on_hlr_mode_changed)
        form_proj.addRow(self.lbl_hlr_mode, self.cmb_hlr_mode)

        self.lbl_layout_density = QLabel()
        self.cmb_layout_density = self._configure_sidebar_combo(QComboBox())
        self.cmb_layout_density.addItem("紧凑 (高满幅)", "COMPACT")
        self.cmb_layout_density.addItem("标准 (推荐)", "STANDARD")
        self.cmb_layout_density.addItem("宽松 (大留白)", "RELAXED")
        _cur_dens = str(getattr(self.config, "layout_density", "STANDARD") or "STANDARD").upper()
        self.cmb_layout_density.setCurrentIndex(0 if _cur_dens == "COMPACT" else (2 if _cur_dens == "RELAXED" else 1))
        self.cmb_layout_density.currentIndexChanged.connect(self._on_layout_density_changed)
        form_proj.addRow(self.lbl_layout_density, self.cmb_layout_density)
        v_step.addLayout(form_proj)

        # Collapsible low-frequency drawing standard / projection / ISO direction settings
        self.btn_toggle_std_adv = QPushButton("制图标准与视角设置")
        if hasattr(self.btn_toggle_std_adv, "setCheckable"):
            self.btn_toggle_std_adv.setCheckable(True)
        if hasattr(self.btn_toggle_std_adv, "setFlat"):
            self.btn_toggle_std_adv.setFlat(True)
        self.std_adv_panel = QWidget()
        form_std_adv = QFormLayout(self.std_adv_panel)
        form_std_adv.setContentsMargins(2, 2, 2, 2)
        form_std_adv.setVerticalSpacing(4)
        form_std_adv.addRow(self.lbl_cad_std, self.cmb_cad_std)
        form_std_adv.addRow(self.lbl_proj_std, self.cmb_proj)
        form_std_adv.addRow(self.lbl_iso_dir, self.cmb_iso_dir)
        self.std_adv_panel.setVisible(False)
        self.btn_toggle_std_adv.toggled.connect(
            lambda chk: (
                self.std_adv_panel.setVisible(bool(chk)),
                self.btn_toggle_std_adv.setText("收起制图标准" if chk else "制图标准与视角设置"),
            )
        )
        if hasattr(self.btn_toggle_std_adv, "setSizePolicy"):
            self.btn_toggle_std_adv.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_toggle_std_adv.setVisible(False)
        row_std_adv_btn = QHBoxLayout()
        row_std_adv_btn.setContentsMargins(0, 0, 0, 0)
        row_std_adv_btn.addWidget(self.btn_toggle_std_adv)
        row_std_adv_btn.addStretch(1)
        v_step.addLayout(row_std_adv_btn)
        v_step.addWidget(self.std_adv_panel)
        self.lbl_hint_sheet_scale = QLabel()
        self._style_muted_hint_label(self.lbl_hint_sheet_scale)
        self.lbl_hint_sheet_scale.setVisible(False)
        v_step.addWidget(self.lbl_hint_sheet_scale)

        self.chk_gen_subparts = QCheckBox()
        self.chk_gen_subparts.setChecked(self.config.generate_subpart_drawings)
        self.chk_gen_subparts.setVisible(False)
        v_t1.addWidget(self.grp_step)
        v_t1.addStretch(1)

        # ---------------------------------------------------------------------
        # Left Tab 2: `2. 标注与导出` (Smart Dimensioning, Interactive Symbols & Export)
        # ---------------------------------------------------------------------
        tab2 = QWidget()
        v_t2 = QVBoxLayout(tab2)
        v_t2.setContentsMargins(6, 6, 6, 6)
        v_t2.setSpacing(8)

        # Group 2A: Smart Auto-Dimensioning Toggles & Avoidance
        self.grp_smart_dim = QGroupBox("智能尺寸标注与避让控制")
        v_sd = QVBoxLayout(self.grp_smart_dim)
        v_sd.setContentsMargins(8, 8, 8, 8)
        v_sd.setSpacing(6)

        row_term = QHBoxLayout()
        row_term.setSpacing(6)
        self.lbl_dim_terminator = QLabel()
        self.cmb_dim_terminator = self._configure_sidebar_combo(QComboBox())
        self.cmb_dim_terminator.addItem("实心箭头", "ARROW")
        self.cmb_dim_terminator.addItem("45°斜线", "OBLIQUE")
        _init_term = str(getattr(self.config, "dim_terminator_style", "ARROW") or "ARROW").upper()
        self.cmb_dim_terminator.setCurrentIndex(1 if _init_term == "OBLIQUE" else 0)
        self.cmb_dim_terminator.currentIndexChanged.connect(self._on_dim_terminator_combo_changed)
        row_term.addWidget(self.lbl_dim_terminator)
        row_term.addWidget(self.cmb_dim_terminator, 1)
        v_sd.addLayout(row_term)

        grid_dim_chk = QGridLayout()
        grid_dim_chk.setVerticalSpacing(5)
        grid_dim_chk.setHorizontalSpacing(8)
        self.chk_quick_overall = QCheckBox("总体外廓尺寸")
        self.chk_quick_overall.setChecked(self.config.dim_enable_overall)
        self.chk_quick_overall.toggled.connect(self._on_quick_dim_toggled)

        self.chk_quick_steps = QCheckBox("台肩/阶梯尺寸")
        self.chk_quick_steps.setChecked(self.config.dim_enable_steps)
        self.chk_quick_steps.toggled.connect(self._on_quick_dim_toggled)

        self.chk_quick_hole_pos = QCheckBox("孔位坐标链")
        self.chk_quick_hole_pos.setChecked(self.config.dim_enable_hole_pos)
        self.chk_quick_hole_pos.toggled.connect(self._on_quick_dim_toggled)

        self.chk_quick_hole_dia = QCheckBox("孔径/螺纹引线")
        self.chk_quick_hole_dia.setChecked(self.config.dim_enable_hole_dia)
        self.chk_quick_hole_dia.toggled.connect(self._on_quick_dim_toggled)

        self.chk_quick_chamfer = QCheckBox("倒角")
        self.chk_quick_chamfer.setChecked(self.config.dim_enable_chamfer)
        self.chk_quick_chamfer.toggled.connect(self._on_quick_dim_toggled)

        self.chk_quick_radius = QCheckBox("圆角/半径")
        self.chk_quick_radius.setChecked(self.config.dim_enable_radius)
        self.chk_quick_radius.toggled.connect(self._on_quick_dim_toggled)

        self.chk_quick_roughness = QCheckBox("粗糙度")
        self.chk_quick_roughness.setChecked(self.config.enable_roughness_symbols)
        self.chk_quick_roughness.toggled.connect(self._on_quick_dim_toggled)

        self.chk_quick_gdt = QCheckBox("形位公差")
        self.chk_quick_gdt.setChecked(self.config.enable_gdt_annotations)
        self.chk_quick_gdt.toggled.connect(self._on_quick_dim_toggled)

        grid_dim_chk.addWidget(self.chk_quick_overall, 0, 0)
        grid_dim_chk.addWidget(self.chk_quick_steps, 0, 1)
        grid_dim_chk.addWidget(self.chk_quick_hole_pos, 1, 0)
        grid_dim_chk.addWidget(self.chk_quick_hole_dia, 1, 1)
        v_sd.addLayout(grid_dim_chk)

        self.chk_bom_balloons = QCheckBox()
        self.chk_bom_balloons.setChecked(getattr(self.config, "enable_bom_balloons", True))
        self.chk_bom_balloons.toggled.connect(self._on_balloons_toggled)
        v_sd.addWidget(self.chk_bom_balloons)

        # Collapsible secondary dimension toggles (chamfer, radius, roughness, GD&T)
        self.btn_toggle_dim_adv = QPushButton("更多标注项 (倒角/圆角/粗糙度/公差)")
        if hasattr(self.btn_toggle_dim_adv, "setCheckable"):
            self.btn_toggle_dim_adv.setCheckable(True)
        if hasattr(self.btn_toggle_dim_adv, "setFlat"):
            self.btn_toggle_dim_adv.setFlat(True)
        self.dim_adv_panel = QWidget()
        grid_dim_adv = QGridLayout(self.dim_adv_panel)
        grid_dim_adv.setContentsMargins(2, 2, 2, 2)
        grid_dim_adv.setVerticalSpacing(4)
        grid_dim_adv.setHorizontalSpacing(8)
        grid_dim_adv.addWidget(self.chk_quick_chamfer, 0, 0)
        grid_dim_adv.addWidget(self.chk_quick_radius, 0, 1)
        grid_dim_adv.addWidget(self.chk_quick_roughness, 1, 0)
        grid_dim_adv.addWidget(self.chk_quick_gdt, 1, 1)
        self.dim_adv_panel.setVisible(False)
        self.btn_toggle_dim_adv.toggled.connect(
            lambda chk: (
                self.dim_adv_panel.setVisible(bool(chk)),
                self.btn_toggle_dim_adv.setText("收起更多标注项" if chk else "更多标注项 (倒角/圆角/粗糙度/公差)"),
            )
        )
        if hasattr(self.btn_toggle_dim_adv, "setSizePolicy"):
            self.btn_toggle_dim_adv.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.btn_toggle_dim_adv.setVisible(False)
        row_dim_adv_btn = QHBoxLayout()
        row_dim_adv_btn.setContentsMargins(0, 0, 0, 0)
        row_dim_adv_btn.addWidget(self.btn_toggle_dim_adv)
        row_dim_adv_btn.addStretch(1)
        v_sd.addLayout(row_dim_adv_btn)
        v_sd.addWidget(self.dim_adv_panel)

        row_sd_btns = QHBoxLayout()
        # Keep btn_recalc_avoid hidden (toolbar "生成标注" is the single primary trigger)
        self.btn_recalc_avoid = QPushButton("智能重排标注避让")
        self.btn_recalc_avoid.clicked.connect(self.on_finalize_auto_dimensions)
        self.btn_recalc_avoid.setVisible(False)
        self.btn_quick_dim_cfg = QPushButton()
        self.btn_quick_dim_cfg.setMinimumHeight(24)
        self.btn_quick_dim_cfg.clicked.connect(self.on_open_dim_dialog)
        if hasattr(self.btn_quick_dim_cfg, "setSizePolicy"):
            self.btn_quick_dim_cfg.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row_sd_btns.addWidget(self.btn_quick_dim_cfg)
        row_sd_btns.addStretch(1)
        v_sd.addLayout(row_sd_btns)
        self.lbl_hint_dim_term = QLabel()
        self._style_muted_hint_label(self.lbl_hint_dim_term)
        self.lbl_hint_dim_term.setVisible(False)
        v_sd.addWidget(self.lbl_hint_dim_term)
        v_t2.addWidget(self.grp_smart_dim)

        # Group 2B: Compact 2x2 Export Grid (mirrors toolbar Export dropdown)
        self.grp_quick_actions = QGroupBox()
        v_qa = QVBoxLayout(self.grp_quick_actions)
        v_qa.setContentsMargins(8, 8, 8, 8)
        v_qa.setSpacing(6)
        grid_exp = QGridLayout()
        grid_exp.setSpacing(6)

        self.btn_quick_exp_dxf = QPushButton("当前 DXF")
        self.btn_quick_exp_dxf.setMinimumHeight(24)
        self.btn_quick_exp_dxf.clicked.connect(self.on_export_dxf)
        self.btn_export_all_dxf = QPushButton("全部 DXF")
        self.btn_export_all_dxf.setMinimumHeight(24)
        self.btn_export_all_dxf.clicked.connect(self.on_export_all_dxf)
        self.btn_quick_exp_pdf = QPushButton("当前 PDF")
        self.btn_quick_exp_pdf.setMinimumHeight(24)
        self.btn_quick_exp_pdf.clicked.connect(self.on_export_pdf_color)
        self.btn_export_all_pdf = QPushButton("合并 PDF")
        self.btn_export_all_pdf.setMinimumHeight(24)
        self.btn_export_all_pdf.clicked.connect(self.on_export_all_pdf)
        grid_exp.addWidget(self.btn_quick_exp_dxf, 0, 0)
        grid_exp.addWidget(self.btn_export_all_dxf, 0, 1)
        grid_exp.addWidget(self.btn_quick_exp_pdf, 1, 0)
        grid_exp.addWidget(self.btn_export_all_pdf, 1, 1)
        v_qa.addLayout(grid_exp)
        self.lbl_hint_export = QLabel()
        self._style_muted_hint_label(self.lbl_hint_export)
        self.lbl_hint_export.setVisible(False)
        v_qa.addWidget(self.lbl_hint_export)

        self.chk_deliv_pdf = QCheckBox()
        self.chk_deliv_pdf.setChecked(bool(getattr(self.config, "export_pdf_on_convert", False)))
        self.chk_deliv_pdf.setVisible(False)
        self.chk_deliv_pdf.toggled.connect(self._on_delivery_cfg_changed)
        self.cmb_deliv_pdf_mode = self._configure_sidebar_combo(QComboBox())
        for pm_code, pm_lbl in [("BOTH", "彩色+黑白PDF"), ("COLOR", "仅彩色PDF"), ("BW", "仅黑白PDF"), ("NONE", "不导出PDF")]:
            self.cmb_deliv_pdf_mode.addItem(pm_lbl, pm_code)
        self.cmb_deliv_pdf_mode.setVisible(False)
        self.chk_deliv_png = QCheckBox()
        self.chk_deliv_png.setChecked(bool(getattr(self.config, "export_png_on_convert", False)))
        self.chk_deliv_png.setVisible(False)
        self.chk_deliv_png.toggled.connect(self._on_delivery_cfg_changed)
        v_t2.addWidget(self.grp_quick_actions)
        v_t2.addStretch(1)

        self.left_tabs.addTab(self._wrap_tab_scroll(tab1), "1. 视图与剖切")
        self.left_tabs.addTab(self._wrap_tab_scroll(tab2), "2. 标注与导出")

        # ---------------------------------------------------------------------
        # Central Dual Viewport Tabs: `[2D 工程图]` | `[3D 模型]`
        # ---------------------------------------------------------------------
        self.right_splitter = QSplitter(Qt.Vertical, splitter)
        if hasattr(self.right_splitter, "setChildrenCollapsible"):
            self.right_splitter.setChildrenCollapsible(False)

        self.center_tabs = QTabWidget(self.right_splitter)
        self.viewport_view = NativeCadGraphicsView(self, self.center_tabs)
        self.occ_3d_widget = Occ3dViewerWidget(self.center_tabs, allow_popout=False, lang=self.lang)
        self.occ_3d_widget.status_message_changed.connect(lambda msg: self._set_status_and_log(msg))
        if hasattr(self.occ_3d_widget, "part_sheet_requested"):
            self.occ_3d_widget.part_sheet_requested.connect(self.on_jump_to_part_sheet_from_3d)

        self.center_tabs.addTab(self.viewport_view, "2D 工程图")
        self.center_tabs.addTab(self.occ_3d_widget, "3D 模型")
        if hasattr(self.center_tabs, "currentChanged"):
            self.center_tabs.currentChanged.connect(self._on_center_tab_changed)

        # Right-Bottom Log Panel
        self.log_panel = QWidget(self.right_splitter)
        v_log = QVBoxLayout(self.log_panel)
        v_log.setContentsMargins(4, 2, 4, 4)
        v_log.setSpacing(3)
        h_log_hdr = QHBoxLayout()
        h_log_hdr.setContentsMargins(0, 0, 0, 0)
        self.lbl_log_title = QLabel("运行日志")
        self.btn_clear_log = QPushButton("清空日志")
        if hasattr(self.btn_clear_log, "setFlat"):
            self.btn_clear_log.setFlat(True)
        if hasattr(self.btn_clear_log, "setCursor") and hasattr(Qt, "PointingHandCursor"):
            self.btn_clear_log.setCursor(Qt.PointingHandCursor)
        if hasattr(self.btn_clear_log, "setSizePolicy"):
            try:
                self.btn_clear_log.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            except Exception:
                pass
        if hasattr(self.btn_clear_log, "palette") and hasattr(self.btn_clear_log, "setPalette"):
            try:
                from PySide6.QtGui import QPalette as _QPalette
                pal = self.btn_clear_log.palette()
                pal.setColor(_QPalette.ColorRole.ButtonText, pal.color(_QPalette.ColorRole.Link))
                self.btn_clear_log.setPalette(pal)
            except Exception:
                pass
        self._fit_clear_log_button()
        self.btn_clear_log.clicked.connect(self.on_clear_run_log)
        h_log_hdr.addWidget(self.lbl_log_title)
        h_log_hdr.addStretch(1)
        h_log_hdr.addWidget(self.btn_clear_log)
        v_log.addLayout(h_log_hdr)

        self.txt_run_log = QPlainTextEdit(self.log_panel)
        if hasattr(self.txt_run_log, "setReadOnly"):
            self.txt_run_log.setReadOnly(True)
        if hasattr(self.txt_run_log, "setMaximumBlockCount"):
            self.txt_run_log.setMaximumBlockCount(500)
        if hasattr(self.txt_run_log, "setMinimumHeight"):
            self.txt_run_log.setMinimumHeight(90)
        v_log.addWidget(self.txt_run_log, 1)

        self.log_panel.setVisible(False)
        self.right_splitter.addWidget(self.center_tabs)
        self.right_splitter.addWidget(self.log_panel)
        self.right_splitter.setStretchFactor(0, 5)
        self.right_splitter.setStretchFactor(1, 1)
        self.right_splitter.setSizes([865, 0])

        splitter.addWidget(self.sidebar_container)
        splitter.addWidget(self.right_splitter)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 1220])

        status_bar = QStatusBar(self)
        self.setStatusBar(status_bar)
        self.lbl_status = QLabel("")
        self.lbl_coord_status = QLabel("")
        self.lbl_sheet_badge = QLabel("")
        self.lbl_zoom_status = QLabel("")
        for badge_lbl in (self.lbl_coord_status, self.lbl_sheet_badge, self.lbl_zoom_status):
            if hasattr(badge_lbl, "setObjectName"):
                badge_lbl.setObjectName("statusBadge")
        self.progress_bar = QProgressBar(self)
        if hasattr(self.progress_bar, 'setTextVisible'):
            self.progress_bar.setTextVisible(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setFixedWidth(130)
        self.progress_bar.setVisible(False)
        status_bar.addWidget(self.lbl_status, 1)
        status_bar.addPermanentWidget(self.lbl_coord_status)
        status_bar.addPermanentWidget(self.lbl_sheet_badge)
        self.lbl_zoom_status.setVisible(False)
        status_bar.addPermanentWidget(self.progress_bar)
        self.btn_toggle_log = QPushButton("日志")
        if hasattr(self.btn_toggle_log, "setCheckable"):
            self.btn_toggle_log.setCheckable(True)
        if hasattr(self.btn_toggle_log, "setFlat"):
            self.btn_toggle_log.setFlat(True)
        if hasattr(self.btn_toggle_log, "setToolTip"):
            self.btn_toggle_log.setToolTip("展开或收起底部运行日志面板")
        self.btn_toggle_log.toggled.connect(
            lambda chk: (
                self.log_panel.setVisible(bool(chk)),
                self.right_splitter.setSizes([720, 145] if chk else [865, 0]) if hasattr(self.right_splitter, "setSizes") else None,
            )
        )
        status_bar.addPermanentWidget(self.btn_toggle_log)
        self.btn_lang_toggle = QPushButton("中文" if self.lang == "zh_CN" else "EN")
        if hasattr(self.btn_lang_toggle, "setFlat"):
            self.btn_lang_toggle.setFlat(True)
        if hasattr(self.btn_lang_toggle, "setCursor") and hasattr(Qt, "PointingHandCursor"):
            self.btn_lang_toggle.setCursor(Qt.PointingHandCursor)
        if hasattr(self.btn_lang_toggle, "setToolTip"):
            self.btn_lang_toggle.setToolTip("点击切换中/英文界面 (Click to switch 中文 / EN)")
        self.btn_lang_toggle.clicked.connect(self.on_toggle_language_quick)
        status_bar.addPermanentWidget(self.btn_lang_toggle)
        self.loading_overlay = create_loading_overlay(self.center_tabs)

    # =========================================================================
    # Interactive Dynamic View / Section / Detail / TechReqs / Roughness / Symbol Management
    # =========================================================================
    # =========================================================================
    # Undo / Redo Snapshot Stack & Status Bar Live Readouts
    # =========================================================================
    _SNAPSHOT_FIELDS = (
        "enabled_views",
        "custom_view_positions",
        "custom_dim_text_overrides",
        "locked_views",
        "section_aa_parent",
        "section_aa_dir",
        "section_aa_mode",
        "section_aa_ratio",
        "detail_b_parent",
        "detail_b_cx_ratio",
        "detail_b_cy_ratio",
        "enable_tech_reqs",
        "technical_requirements",
        "tech_reqs_custom_xy",
        "enable_roughness_symbols",
        "default_roughness_ra",
        "roughness_gen_custom_xy",
        "manual_annotations",
    )

    def _capture_config_snapshot(self) -> Dict[str, Any]:
        return {k: copy.deepcopy(getattr(self.config, k)) for k in self._SNAPSHOT_FIELDS if hasattr(self.config, k)}

    def _apply_config_snapshot(self, snap: Dict[str, Any]) -> None:
        self._restoring_snapshot = True
        try:
            for k, val in snap.items():
                if hasattr(self.config, k):
                    setattr(self.config, k, copy.deepcopy(val))
            self._sync_config_to_ui()
            if self.current_result and self.current_result.step_file:
                self.on_refresh_frame_only()
            else:
                self._render_fast_standby_frame_in_memory()
            self._refresh_sidebar_lists()
        finally:
            self._restoring_snapshot = False

    def push_undo_snapshot(self, desc: str) -> None:
        if self._restoring_snapshot:
            return
        snap = self._capture_config_snapshot()
        if self._undo_stack and self._undo_stack[-1][1] == snap:
            return
        self._undo_stack.append((str(desc), snap))
        if len(self._undo_stack) > MAX_UNDO_STEPS:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._update_undo_redo_actions()

    def _update_undo_redo_actions(self) -> None:
        has_u = bool(self._undo_stack)
        has_r = bool(self._redo_stack)
        if hasattr(self, "m_undo"):
            self.m_undo.setEnabled(has_u)
        if hasattr(self, "act_undo"):
            self.act_undo.setEnabled(has_u)
        if hasattr(self, "m_redo"):
            self.m_redo.setEnabled(has_r)
        if hasattr(self, "act_redo"):
            self.act_redo.setEnabled(has_r)

    @safe_gui_slot("撤销操作", "Undo Action")
    def on_undo(self) -> None:
        if not self._undo_stack:
            self.lbl_status.setText(tr("status_undo_empty", self.lang))
            return
        desc, prev_snap = self._undo_stack.pop()
        curr_snap = self._capture_config_snapshot()
        self._redo_stack.append((desc, curr_snap))
        self._apply_config_snapshot(prev_snap)
        self._update_undo_redo_actions()
        self.lbl_status.setText(tr("status_undo_applied", self.lang, desc=desc))

    @safe_gui_slot("重做操作", "Redo Action")
    def on_redo(self) -> None:
        if not self._redo_stack:
            self.lbl_status.setText(tr("status_redo_empty", self.lang))
            return
        desc, next_snap = self._redo_stack.pop()
        curr_snap = self._capture_config_snapshot()
        self._undo_stack.append((desc, curr_snap))
        self._apply_config_snapshot(next_snap)
        self._update_undo_redo_actions()
        self.lbl_status.setText(tr("status_redo_applied", self.lang, desc=desc))

    def update_live_cursor_coords(self, paper_x: float, paper_y: float) -> None:
        if hasattr(self, "lbl_coord_status"):
            self.lbl_coord_status.setText(tr("status_coord_live", self.lang, x=paper_x, y=paper_y))

    def update_zoom_readout(self, pct: float) -> None:
        if hasattr(self, "lbl_zoom_status"):
            self.lbl_zoom_status.setText(tr("status_zoom_live", self.lang, pct=pct))

    def update_sheet_badge(self) -> None:
        if hasattr(self, "lbl_sheet_badge"):
            fmt = str(getattr(self.config, "paper_format", "A3") or "A3")
            sc = str(getattr(self.config, "scale_label", "1:1") or "1:1")
            self.lbl_sheet_badge.setText(tr("status_sheet_badge", self.lang, fmt=fmt, scale=sc))

    def on_toggle_canvas_grid(self, checked: Optional[bool] = None) -> None:
        if isinstance(checked, bool):
            self.show_canvas_grid = checked
        else:
            self.show_canvas_grid = not self.show_canvas_grid
        for act_g in (getattr(self, "m_toggle_grid", None), getattr(self, "act_toggle_grid", None)):
            if act_g is not None:
                act_g.blockSignals(True)
                act_g.setChecked(self.show_canvas_grid)
                act_g.blockSignals(False)
        if self.current_result is not None:
            self._render_result_to_scene(
                self.current_result,
                fit=False,
                interactive_drag=(bool(self.current_result.placed_views) and not self.current_result.has_dimensions),
            )

    def on_toggle_canvas_theme(self, dark: Optional[bool] = None) -> bool:
        """始终使用浅色工程白纸画布主题（已禁用暗色模式）。"""
        new_dark = False
        self.config.canvas_dark_theme = False
        act_dark = getattr(self, "m_toggle_dark_canvas", None)
        if act_dark is not None:
            act_dark.blockSignals(True)
            act_dark.setChecked(new_dark)
            act_dark.blockSignals(False)
        if hasattr(self, "viewport_view") and hasattr(self.viewport_view, "apply_canvas_theme"):
            self.viewport_view.apply_canvas_theme(new_dark)
        if self.current_result is not None:
            self._render_result_to_scene(
                self.current_result,
                fit=False,
                interactive_drag=(bool(self.current_result.placed_views) and not self.current_result.has_dimensions),
            )
        if hasattr(self, "lbl_status"):
            self.lbl_status.setText(
                ("已切换为暗黑 CAD 画布主题" if new_dark else "已切换为白纸工程图画布主题")
                if self.lang == "zh_CN"
                else ("Dark CAD canvas theme enabled" if new_dark else "Light paper canvas theme enabled")
            )
        return new_dark

    def on_toggle_ortho_snap(self, checked: Optional[bool] = None) -> None:
        if isinstance(checked, bool):
            self.enable_ortho_snap = checked
        else:
            self.enable_ortho_snap = not self.enable_ortho_snap
        for act_s in (getattr(self, "m_toggle_snap", None), getattr(self, "act_toggle_snap", None)):
            if act_s is not None:
                act_s.blockSignals(True)
                act_s.setChecked(self.enable_ortho_snap)
                act_s.blockSignals(False)

    def _sync_active_tool_buttons(self) -> None:
        tool = self.active_canvas_tool
        for w, expected in [
            (getattr(self, "act_place_sec", None), "PICK_SECTION_AA"),
            (getattr(self, "btn_place_section_aa", None), "PICK_SECTION_AA"),
            (getattr(self, "act_place_det", None), "PICK_DETAIL_B"),
            (getattr(self, "btn_place_detail_b", None), "PICK_DETAIL_B"),
        ]:
            if w is not None and hasattr(w, "setChecked"):
                w.blockSignals(True)
                w.setChecked(tool == expected)
                w.blockSignals(False)

    def cancel_active_canvas_tool(self) -> None:
        self.active_canvas_tool = ""
        self._clear_preview_overlay()
        self._sync_active_tool_buttons()
        self.viewport_view.setCursor(getattr(Qt, "ArrowCursor", Qt.SizeAllCursor))
        self.lbl_status.setText(tr("status_placement_cancelled", self.lang))

    def _clear_preview_overlay(self) -> None:
        if self._preview_overlay_item is not None:
            try:
                self.viewport_view.cad_scene.removeItem(self._preview_overlay_item)
            except Exception:
                pass
            self._preview_overlay_item = None

    def _clear_snap_guides(self) -> None:
        scene = self.viewport_view.cad_scene
        for g_item in list(self._snap_guide_items):
            try:
                scene.removeItem(g_item)
            except Exception:
                pass
        self._snap_guide_items.clear()

    def _compute_ortho_snap_and_guides(
        self,
        moving_vn: str,
        x0: float,
        y0: float,
        vw: float,
        vh: float,
    ) -> Tuple[float, float, bool]:
        self._clear_snap_guides()
        if not self.enable_ortho_snap or not self.current_result or not self.current_result.placed_views:
            return x0, y0, False

        snapped_x, snapped_y = x0, y0
        snap_x_done = False
        snap_y_done = False
        scene = self.viewport_view.cad_scene
        sw = self.current_result.sheet_width_mm
        sh = self.current_result.sheet_height_mm
        guide_pen = QPen(QColor("#06b6d4"), 1.2, Qt.DashLine)
        guide_pen.setCosmetic(True)

        my_xs = (x0, x0 + 0.5 * vw, x0 + vw)
        my_ys = (y0, y0 + 0.5 * vh, y0 + vh)

        for other_vn, opv in self.current_result.placed_views.items():
            if other_vn == moving_vn:
                continue
            if other_vn in self.draggable_view_items:
                ox0, oy0, ox1, oy1 = self.draggable_view_items[other_vn].current_paper_bbox()
            else:
                ox0, oy0, ox1, oy1 = opv.min_x, opv.min_y, opv.max_x, opv.max_y
            other_xs = (ox0, 0.5 * (ox0 + ox1), ox1)
            other_ys = (oy0, 0.5 * (oy0 + oy1), oy1)

            if not snap_x_done:
                for idx_m, mx in enumerate(my_xs):
                    for ox in other_xs:
                        if abs(mx - ox) <= SNAP_TOL_MM:
                            snapped_x = round(ox - (0.0 if idx_m == 0 else (0.5 * vw if idx_m == 1 else vw)), 1)
                            line_x = scene.addLine(ox, 0.0, ox, -sh, guide_pen)
                            self._snap_guide_items.append(line_x)
                            snap_x_done = True
                            break
                    if snap_x_done:
                        break

            if not snap_y_done:
                for idx_m, my in enumerate(my_ys):
                    for oy in other_ys:
                        if abs(my - oy) <= SNAP_TOL_MM:
                            snapped_y = round(oy - (0.0 if idx_m == 0 else (0.5 * vh if idx_m == 1 else vh)), 1)
                            line_y = scene.addLine(0.0, -oy, sw, -oy, guide_pen)
                            self._snap_guide_items.append(line_y)
                            snap_y_done = True
                            break
                    if snap_y_done:
                        break

        return snapped_x, snapped_y, (snap_x_done or snap_y_done)

    def on_dimensioned_view_handle_moving(self, vn: str, raw_x0: float, raw_y0: float) -> None:
        if not self.current_result:
            return
        pv = self.current_result.placed_views.get(vn)
        vw = (pv.max_x - pv.min_x) if pv else 40.0
        vh = (pv.max_y - pv.min_y) if pv else 40.0
        sx, sy, snapped = self._compute_ortho_snap_and_guides(vn, raw_x0, raw_y0, vw, vh)
        snap_tag = tr("status_snap_tag", self.lang) if snapped else ""
        self.lbl_status.setText(tr("status_view_drag_live", self.lang, vn=vn, x=sx, y=sy, snap=snap_tag))

    def _find_nearest_ortho_view(self, paper_x: float, paper_y: float) -> str:
        if not self.current_result or not self.current_result.placed_views:
            return "FRONT"
        hit_vn = "TOP" if "TOP" in self.current_result.placed_views else "FRONT"
        best_dist = float("inf")
        for vn, pv in self.current_result.placed_views.items():
            if vn in ("ISO", "SECTION_AA", "DETAIL_B"):
                continue
            if pv.min_x - 8.0 <= paper_x <= pv.max_x + 8.0 and pv.min_y - 8.0 <= paper_y <= pv.max_y + 8.0:
                return vn
            cx_v = 0.5 * (pv.min_x + pv.max_x)
            cy_v = 0.5 * (pv.min_y + pv.max_y)
            d = (paper_x - cx_v) ** 2 + (paper_y - cy_v) ** 2
            if d < best_dist:
                best_dist = d
                hit_vn = vn
        return hit_vn

    def on_canvas_tool_hover(self, paper_x: float, paper_y: float) -> None:
        tool = self.active_canvas_tool
        if not tool or not self.current_result:
            return
        self._clear_preview_overlay()
        scene = self.viewport_view.cad_scene
        S = self.config.effective_annot_scale()

        if tool == "PICK_SECTION_AA":
            hit_vn = self._find_nearest_ortho_view(paper_x, paper_y)
            pv = self.current_result.placed_views.get(hit_vn)
            if pv is None:
                return
            is_v = (str(self.cmb_section_dir.currentData() or "HORIZONTAL").upper() == "VERTICAL")
            pen = QPen(QColor("#dc2626"), 1.6, Qt.DashDotLine)
            pen.setCosmetic(True)
            fill = QColor(220, 38, 38, 28)
            if is_v:
                cx_clamp = max(pv.min_x + 2.0, min(pv.max_x - 2.0, paper_x))
                w_band = max(8.0 * S, (pv.max_x - pv.min_x) * 0.12)
                rect = QRectF(cx_clamp - 0.5 * w_band, -pv.max_y - 12.0 * S, w_band, (pv.max_y - pv.min_y) + 24.0 * S)
            else:
                cy_clamp = max(pv.min_y + 2.0, min(pv.max_y - 2.0, paper_y))
                h_band = max(8.0 * S, (pv.max_y - pv.min_y) * 0.12)
                rect = QRectF(pv.min_x - 12.0 * S, -cy_clamp - 0.5 * h_band, (pv.max_x - pv.min_x) + 24.0 * S, h_band)
            self._preview_overlay_item = scene.addRect(rect, pen, QBrush(fill))

        elif tool == "PICK_DETAIL_B":
            r_box = max(14.0 * S, float(getattr(self.config, "detail_b_radius_mm", 0.0) or (20.0 * S)))
            pen = QPen(QColor("#a21caf"), 1.6, Qt.DashLine)
            pen.setCosmetic(True)
            fill = QColor(162, 28, 175, 26)
            self._preview_overlay_item = scene.addEllipse(
                QRectF(paper_x - r_box, -paper_y - r_box, 2.0 * r_box, 2.0 * r_box),
                pen,
                QBrush(fill),
            )

        elif tool == "PICK_PLACE_VIEW":
            v_code = self._pending_place_view_code or "FRONT"
            rv = self.current_result.raw_views.get(v_code) if self.current_result.raw_views else None
            sc = 0.72 if v_code == "ISO" else 1.0
            vw = (rv.width * sc) if rv is not None else (80.0 * S)
            vh = (rv.height * sc) if rv is not None else (60.0 * S)
            pen = QPen(QColor("#0284c7"), 1.6, Qt.DashLine)
            pen.setCosmetic(True)
            fill = QColor(2, 132, 199, 24)
            self._preview_overlay_item = scene.addRect(
                QRectF(paper_x - 0.5 * vw, -paper_y - 0.5 * vh, vw, vh),
                pen,
                QBrush(fill),
            )

        elif tool in ("PICK_SYMBOL", "PICK_TECH_REQS", "PICK_GEN_ROUGHNESS"):
            if tool == "PICK_TECH_REQS":
                tw_tr, th_tr = compute_tech_reqs_box_size(self.config, S=S)
                w_p = max(28.0 * S, tw_tr)
                h_p = max(14.0 * S, th_tr)
            else:
                w_p = 18.0 * S
                h_p = 10.0 * S
            pen = QPen(QColor("#0d9488"), 1.4, Qt.DashLine)
            pen.setCosmetic(True)
            fill = QColor(13, 148, 136, 24)
            self._preview_overlay_item = scene.addRect(
                QRectF(paper_x, -paper_y - h_p, w_p, h_p),
                pen,
                QBrush(fill),
            )

    def _refresh_sidebar_lists(self) -> None:
        L = self.lang
        if hasattr(self, "list_views"):
            self.list_views.clear()
            active_vns = list(self.current_result.placed_views.keys()) if (self.current_result and self.current_result.placed_views) else list(self.config.enabled_views)
            for vn in active_vns:
                v_lbl = tr(f"view_{vn}", L)
                it = QListWidgetItem(f"{v_lbl} ({vn})" if vn not in v_lbl else v_lbl)
                if hasattr(it, "setData") and hasattr(Qt, "UserRole"):
                    it.setData(Qt.UserRole, vn)
                self.list_views.addItem(it)

        if hasattr(self, "list_canvas_annotations") and self.list_canvas_annotations is not None:
            if hasattr(self, 'list_canvas_annotations') and self.list_canvas_annotations is not None: self.list_canvas_annotations.clear()
            if self.config.enable_tech_reqs and self.config.technical_requirements:
                txt_tr = tr("sidebar_tech_notes", L, count=len(self.config.technical_requirements))
                it_tr = QListWidgetItem(txt_tr)
                if hasattr(it_tr, "setData") and hasattr(Qt, "UserRole"):
                    it_tr.setData(Qt.UserRole, ("TECH_REQS", 0))
                self.list_canvas_annotations.addItem(it_tr)

            if self.config.enable_roughness_symbols and self.config.default_roughness_ra.strip():
                ra_v = self.config.default_roughness_ra.strip()
                txt_rg = tr("sidebar_gen_ra", L, ra=ra_v)
                it_rg = QListWidgetItem(txt_rg)
                if hasattr(it_rg, "setData") and hasattr(Qt, "UserRole"):
                    it_rg.setData(Qt.UserRole, ("GEN_ROUGHNESS", 0))
                self.list_canvas_annotations.addItem(it_rg)

            for idx_m, m_ann in enumerate(self.config.manual_annotations):
                k_str = m_ann.get("kind", "SYM")
                t_str = m_ann.get("text", "")
                px_m, py_m = m_ann.get("x", 0.0), m_ann.get("y", 0.0)
                lbl_m = tr("sidebar_manual_sym", L, idx=idx_m + 1, kind=k_str, text=t_str, x=px_m, y=py_m)
                it_m = QListWidgetItem(lbl_m)
                if hasattr(it_m, "setData") and hasattr(Qt, "UserRole"):
                    it_m.setData(Qt.UserRole, ("MANUAL_SYM", idx_m))
                self.list_canvas_annotations.addItem(it_m)
        self.update_sheet_badge()

    def on_view_list_item_clicked(self, item) -> None:
        if item is None:
            return
        vn = item.data(Qt.UserRole) if hasattr(item, "data") else None
        if not vn:
            return
        for h_item in self.canvas_element_handles:
            if hasattr(h_item, "setSelected"):
                h_item.setSelected(h_item.element_kind == "VIEW" and str(h_item.target_id) == str(vn))
        self.lbl_status.setText(tr("status_sel_view", self.lang, id=vn))

    def on_annotation_list_item_clicked(self, item) -> None:
        if item is None:
            return
        role_data = item.data(Qt.UserRole) if hasattr(item, "data") else None
        if not (isinstance(role_data, tuple) and len(role_data) == 2):
            return
        k_type, tid = str(role_data[0]), role_data[1]
        for h_item in self.canvas_element_handles:
            if hasattr(h_item, "setSelected"):
                h_item.setSelected(h_item.element_kind == k_type and h_item.target_id == tid)
        self.on_canvas_element_selected(k_type, tid)

    def on_zoom_to_view(self, vn: str) -> bool:
        if not self.current_result or vn not in self.current_result.placed_views:
            return False
        pv = self.current_result.placed_views[vn]
        S = self.config.effective_annot_scale()
        pad = 28.0 * S
        rect = QRectF(pv.min_x - pad, -(pv.max_y + pad), (pv.max_x - pv.min_x) + 2.0 * pad, (pv.max_y - pv.min_y) + 2.0 * pad)
        if hasattr(self.viewport_view, "fitInView"):
            self.viewport_view.fitInView(rect, Qt.KeepAspectRatio)
        self.lbl_status.setText(tr("status_zoomed_view", self.lang, vn=vn))
        return True

    def on_nudge_selected_canvas_item(self, dx_mm: float, dy_mm: float) -> bool:
        if not self.current_result:
            return False
        scene = self.viewport_view.cad_scene
        sel_items = scene.selectedItems() if hasattr(scene, "selectedItems") else []
        target_kind: Optional[str] = None
        target_id: Any = None
        for it in sel_items:
            if isinstance(it, DraggableCanvasElementItem):
                target_kind = it.element_kind
                target_id = it.target_id
                break
            if isinstance(it, DraggableViewRectItem):
                target_kind = "VIEW"
                target_id = it.view_name
                break
        if target_kind is None and hasattr(self, "_last_selected_element") and self._last_selected_element:
            target_kind, target_id = self._last_selected_element
        if target_kind is None and hasattr(self, "list_views") and hasattr(self.list_views, "currentItem"):
            cur_v = self.list_views.currentItem()
            if cur_v is not None and hasattr(cur_v, "data") and cur_v.data(Qt.UserRole):
                target_kind = "VIEW"
                target_id = str(cur_v.data(Qt.UserRole))
        if target_kind is None:
            return False

        step_abs = max(abs(dx_mm), abs(dy_mm))
        self.push_undo_snapshot(f"Nudge {target_kind}")
        S = self.config.dimscale if self.config.dimscale > 0 else 1.0
        ml = self.config.paper_margin_left_mm * S
        mc = self.config.paper_margin_other_mm * S
        sw = self.current_result.sheet_width_mm
        sh = self.current_result.sheet_height_mm
        ix0, iy0, ix1, iy1 = ml + 4.0 * S, mc + 4.0 * S, sw - mc - 4.0 * S, sh - mc - 4.0 * S

        if target_kind == "VIEW":
            vn = str(target_id)
            pv = self.current_result.placed_views.get(vn)
            if pv is None:
                return False
            vw = pv.max_x - pv.min_x
            vh = pv.max_y - pv.min_y
            nx = round(max(ix0, min(ix1 - vw, pv.min_x + dx_mm)), 1)
            ny = round(max(iy0, min(iy1 - vh, pv.min_y + dy_mm)), 1)
            self._pin_all_current_view_positions()
            self.config.custom_view_positions[vn] = [nx, ny]
            if self.current_result.step_file:
                self._schedule_refresh_frame(lock_sheet_layout=True, preserve_dimensions=True)
            self.lbl_status.setText(tr("status_nudged_item", self.lang, target=vn, x=nx, y=ny, step=step_abs))
            return True
        if target_kind == "TECH_REQS":
            base_xy = self.config.tech_reqs_custom_xy if len(self.config.tech_reqs_custom_xy) >= 2 else [sw - 160.0 * S, 90.0 * S]
            nx = round(max(ix0, min(ix1 - 40.0 * S, float(base_xy[0]) + dx_mm)), 1)
            ny = round(max(iy0 + 15.0 * S, min(iy1 - 10.0 * S, float(base_xy[1]) + dy_mm)), 1)
            self.config.tech_reqs_custom_xy = [nx, ny]
            if self.current_result.step_file:
                self.on_refresh_frame_only()
            self.lbl_status.setText(tr("status_nudged_item", self.lang, target=tr("chk_blk_tech", self.lang), x=nx, y=ny, step=step_abs))
            return True
        if target_kind == "GEN_ROUGHNESS":
            base_xy = self.config.roughness_gen_custom_xy if len(self.config.roughness_gen_custom_xy) >= 2 else [sw - 25.0 * S, sh - 18.0 * S]
            nx = round(max(ix0 + 15.0 * S, min(ix1 - 6.0 * S, float(base_xy[0]) + dx_mm)), 1)
            ny = round(max(iy0 + 8.0 * S, min(iy1 - 6.0 * S, float(base_xy[1]) + dy_mm)), 1)
            self.config.roughness_gen_custom_xy = [nx, ny]
            if self.current_result.step_file:
                self.on_refresh_frame_only()
            self.lbl_status.setText(tr("status_nudged_item", self.lang, target="Ra", x=nx, y=ny, step=step_abs))
            return True
        if target_kind == "MANUAL_SYM":
            idx_m = int(target_id)
            if 0 <= idx_m < len(self.config.manual_annotations):
                ann = self.config.manual_annotations[idx_m]
                ann["x"] = round(float(ann.get("x", 0.0)) + dx_mm, 2)
                ann["y"] = round(float(ann.get("y", 0.0)) + dy_mm, 2)
                ann["kx"] = round(float(ann.get("kx", ann["x"] + 6.5 * S)) + dx_mm, 2)
                ann["ky"] = round(float(ann.get("ky", ann["y"] + 6.5 * S)) + dy_mm, 2)
                if self.current_result.step_file:
                    self.on_refresh_frame_only()
                self.lbl_status.setText(tr("status_nudged_item", self.lang, target=f"#{idx_m + 1}", x=ann["x"], y=ann["y"], step=step_abs))
                return True
        return False

    def on_add_or_place_view_from_ui(self) -> None:
        v_code = str(self.cmb_add_view_type.currentData() or "FRONT").upper()
        if v_code == "SECTION_AA":
            self.on_activate_manual_section_tool()
            return
        if v_code == "DETAIL_B":
            self.on_activate_manual_detail_tool()
            return
        self.push_undo_snapshot(f"+ {v_code}")
        self.center_tabs.setCurrentIndex(0)
        if v_code not in self.config.enabled_views:
            self.config.enabled_views.append(v_code)
        if v_code in self.view_checkboxes:
            self.view_checkboxes[v_code].setChecked(True)

        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
            self._pending_place_view_code = v_code
            self.active_canvas_tool = "PICK_PLACE_VIEW"
            self._sync_active_tool_buttons()
            self.viewport_view.setCursor(getattr(Qt, "CrossCursor", Qt.SizeAllCursor))
            self.lbl_status.setText(
                tr(
                    "status_pick_place_view",
                    self.lang,
                    view=tr("view_" + v_code, self.lang),
                    scale=self.config.scale_label,
                    fmt=self.config.paper_format,
                )
            )
        else:
            self._refresh_sidebar_lists()

    def on_delete_selected_view(self) -> None:
        target_vn = None
        if hasattr(self, "list_views") and hasattr(self.list_views, "currentItem"):
            cur_it = self.list_views.currentItem()
            if cur_it is not None and hasattr(cur_it, "data"):
                target_vn = cur_it.data(Qt.UserRole)
        if not target_vn and self.config.enabled_views:
            target_vn = self.config.enabled_views[-1]
        if target_vn:
            self._remove_view_by_code(str(target_vn))

    def _remove_view_by_code(self, vn: str) -> None:
        if len(self.config.enabled_views) <= 1 and vn in self.config.enabled_views:
            self.lbl_status.setText(tr("status_need_one_view", self.lang))
            return
        self.push_undo_snapshot(f"- {vn}")
        if vn in self.view_checkboxes:
            self.view_checkboxes[vn].setChecked(False)
        self.config.enabled_views = [v for v in self.config.enabled_views if v != vn]
        self.config.custom_view_positions.pop(vn, None)
        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
        else:
            self._refresh_sidebar_lists()
        self.lbl_status.setText(tr("status_removed_view", self.lang, vn=vn))

    def on_canvas_element_selected(self, kind: str, target_id: str | int) -> None:
        self._last_selected_element = (kind, target_id)
        if kind == "VIEW":
            if hasattr(self, "list_views") and hasattr(self.list_views, "count"):
                for i in range(self.list_views.count()):
                    try:
                        it = self.list_views.item(i)
                    except TypeError:
                        it = None
                    if it is not None and hasattr(it, "data") and str(it.data(Qt.UserRole)) == str(target_id):
                        if hasattr(self.list_views, "setCurrentRow"):
                            self.list_views.setCurrentRow(i)
                        break
            self.lbl_status.setText(tr("status_sel_view", self.lang, id=target_id))
        elif kind == "TECH_REQS":
            self.lbl_status.setText(tr("status_sel_tech", self.lang))
        elif kind == "GEN_ROUGHNESS":
            self.lbl_status.setText(tr("status_sel_gen_ra", self.lang))
        elif kind == "MANUAL_SYM":
            self.lbl_status.setText(tr("status_sel_manual_sym", self.lang, idx=int(target_id) + 1))

    def on_canvas_element_dragged(self, kind: str, target_id: str | int, new_x0: float, new_y0: float, dx: float, dy: float) -> None:
        if not self.current_result:
            return
        self.push_undo_snapshot(f"Move {kind}")
        S = self.config.dimscale if self.config.dimscale > 0 else 1.0
        ml = self.config.paper_margin_left_mm * S
        mc = self.config.paper_margin_other_mm * S
        sw = self.current_result.sheet_width_mm
        sh = self.current_result.sheet_height_mm
        ix0, iy0, ix1, iy1 = ml + 4.0 * S, mc + 4.0 * S, sw - mc - 4.0 * S, sh - mc - 4.0 * S

        self._pin_all_current_view_positions()
        if kind == "VIEW":
            vn = str(target_id)
            locked = list(getattr(self.config, "locked_views", []) or [])
            if vn in locked:
                self._clear_snap_guides()
                if self.current_result.step_file:
                    self._schedule_refresh_frame(lock_sheet_layout=True, preserve_dimensions=True)
                self.lbl_status.setText(tr("status_view_locked", self.lang, vn=vn))
                return
            pv = self.current_result.placed_views.get(vn)
            vw = (pv.max_x - pv.min_x) if pv else 40.0
            vh = (pv.max_y - pv.min_y) if pv else 40.0
            old_x0 = pv.min_x if pv else new_x0
            old_y0 = pv.min_y if pv else new_y0
            sx, sy, _snapped = self._compute_ortho_snap_and_guides(vn, new_x0, new_y0, vw, vh)
            self._clear_snap_guides()
            clamped_x = round(max(ix0, min(ix1 - vw, sx)), 1)
            clamped_y = round(max(iy0, min(iy1 - vh, sy)), 1)
            self.config.custom_view_positions[vn] = [clamped_x, clamped_y]
            if getattr(self, "enable_ortho_snap", True) and vn == "FRONT":
                eff_dx = clamped_x - old_x0
                eff_dy = clamped_y - old_y0
                for peer_x in ("TOP", "BOTTOM"):
                    if peer_x in self.current_result.placed_views and peer_x not in locked and abs(eff_dx) >= 0.5:
                        ppv = self.current_result.placed_views[peer_x]
                        pw = ppv.max_x - ppv.min_x
                        self.config.custom_view_positions[peer_x] = [round(max(ix0, min(ix1 - pw, ppv.min_x + eff_dx)), 1), round(ppv.min_y, 1)]
                for peer_y in ("LEFT", "RIGHT"):
                    if peer_y in self.current_result.placed_views and peer_y not in locked and abs(eff_dy) >= 0.5:
                        ppv = self.current_result.placed_views[peer_y]
                        ph = ppv.max_y - ppv.min_y
                        self.config.custom_view_positions[peer_y] = [round(ppv.min_x, 1), round(max(iy0, min(iy1 - ph, ppv.min_y + eff_dy)), 1)]
            if self.current_result.step_file:
                self._schedule_refresh_frame(lock_sheet_layout=True, preserve_dimensions=True)
            self.lbl_status.setText(tr("status_dragged_view", self.lang, vn=vn, x=clamped_x, y=clamped_y))
        elif kind == "TECH_REQS":
            tw_tr, _th_tr = compute_tech_reqs_box_size(self.config, S=S)
            max_tr_x = max(ix0, ix1 - max(28.0 * S, tw_tr))
            cx_tr = round(max(ix0, min(max_tr_x, new_x0)), 1)
            cy_tr = round(max(iy0 + 15.0 * S, min(iy1 - 10.0 * S, self.canvas_element_handles_top_y("TECH_REQS", new_y0) + dy)), 1)
            self.config.tech_reqs_custom_xy = [cx_tr, cy_tr]
            self._schedule_refresh_frame(lock_sheet_layout=True, preserve_dimensions=True)
            self.lbl_status.setText(tr("status_dragged_tech", self.lang, x=cx_tr, y=cy_tr))
        elif kind == "GEN_ROUGHNESS":
            cx_rg = round(max(ix0 + 15.0 * S, min(ix1 - 6.0 * S, new_x0 + 12.0 * S)), 1)
            cy_rg = round(max(iy0 + 8.0 * S, min(iy1 - 6.0 * S, new_y0 + 3.0 * S)), 1)
            self.config.roughness_gen_custom_xy = [cx_rg, cy_rg]
            self._schedule_refresh_frame(lock_sheet_layout=True, preserve_dimensions=True)
            self.lbl_status.setText(tr("status_dragged_gen_ra", self.lang, x=cx_rg, y=cy_rg))
        elif kind == "MANUAL_SYM":
            idx_m = int(target_id)
            if 0 <= idx_m < len(self.config.manual_annotations):
                ann = self.config.manual_annotations[idx_m]
                ann["x"] = round(float(ann.get("x", 0.0)) + dx, 2)
                ann["y"] = round(float(ann.get("y", 0.0)) + dy, 2)
                ann["kx"] = round(float(ann.get("kx", ann["x"] + 6.5 * S)) + dx, 2)
                ann["ky"] = round(float(ann.get("ky", ann["y"] + 6.5 * S)) + dy, 2)
                self._schedule_refresh_frame(lock_sheet_layout=True, preserve_dimensions=True)
                self.lbl_status.setText(tr("status_dragged_sym", self.lang, idx=idx_m + 1, x=ann["x"], y=ann["y"]))

    def canvas_element_handles_top_y(self, kind: str, fallback_y: float) -> float:
        for h in self.canvas_element_handles:
            if h.element_kind == kind:
                return h.base_y1
        return fallback_y

    @safe_gui_slot("编辑选中标注或技术要求", "Edit Selected Annotation")
    def on_edit_selected_annotation(
        self,
        kind: Optional[str] = None,
        target_id: Optional[str | int] = None,
        new_text: Optional[str] = None,
    ) -> bool:
        if kind is None:
            if hasattr(self, "list_canvas_annotations") and hasattr(self.list_canvas_annotations, "currentItem"):
                cur_it = self.list_canvas_annotations.currentItem()
                if cur_it is not None and hasattr(cur_it, "data"):
                    role_data = cur_it.data(Qt.UserRole)
                    if isinstance(role_data, tuple) and len(role_data) == 2:
                        kind, target_id = str(role_data[0]), role_data[1]
            if kind is None:
                if self.config.manual_annotations:
                    kind, target_id = "MANUAL_SYM", len(self.config.manual_annotations) - 1
                elif self.config.enable_roughness_symbols:
                    kind, target_id = "GEN_ROUGHNESS", 0
                elif self.config.enable_tech_reqs:
                    kind, target_id = "TECH_REQS", 0
                else:
                    return False

        if kind == "AUTO_DIM":
            dim_key = str(target_id or "")
            if not dim_key:
                return False
            curr_val = dim_key.split(":", 1)[1] if ":" in dim_key else dim_key
            overrides = getattr(self.config, "custom_dim_text_overrides", None)
            if isinstance(overrides, dict) and dim_key in overrides:
                curr_val = str(overrides[dim_key])
            if new_text is None:
                dlg = QDialog(self)
                dlg.setWindowTitle(tr("ctx_edit_dim_tol", self.lang))
                lay = QVBoxLayout(dlg)
                lay.addWidget(QLabel(tr("dlg_edit_ann_label", self.lang)))
                edt = QLineEdit(curr_val)
                lay.addWidget(edt)
                row_b = QHBoxLayout()
                btn_ok = QPushButton(tr("ok", self.lang))
                btn_cancel = QPushButton(tr("cancel", self.lang))
                btn_ok.clicked.connect(dlg.accept)
                btn_cancel.clicked.connect(dlg.reject)
                row_b.addStretch(1)
                row_b.addWidget(btn_ok)
                row_b.addWidget(btn_cancel)
                lay.addLayout(row_b)
                if dlg.exec() != QDialog.Accepted:
                    return False
                new_text = edt.text().strip()
            if not new_text:
                return False
            self.push_undo_snapshot(f"Edit Dim {dim_key}")
            if not isinstance(getattr(self.config, "custom_dim_text_overrides", None), dict):
                self.config.custom_dim_text_overrides = {}
            self.config.custom_dim_text_overrides[dim_key] = new_text
            if self.current_result and self.current_result.step_file:
                self.on_refresh_frame_only()
            self.lbl_status.setText(tr("status_edited_dim", self.lang, val=new_text))
            return True

        if kind == "MANUAL_SYM":
            idx_m = int(target_id or 0)
            if not (0 <= idx_m < len(self.config.manual_annotations)):
                return False
            ann = self.config.manual_annotations[idx_m]
            curr_val = str(ann.get("text", "Ra 1.6"))
            if new_text is None:
                dlg = QDialog(self)
                dlg.setWindowTitle(tr("dlg_edit_ann_title", self.lang))
                lay = QVBoxLayout(dlg)
                lay.addWidget(QLabel(tr("dlg_edit_ann_label", self.lang)))
                edt = QLineEdit(curr_val)
                lay.addWidget(edt)
                row_b = QHBoxLayout()
                btn_ok = QPushButton(tr("ok", self.lang))
                btn_cancel = QPushButton(tr("cancel", self.lang))
                btn_ok.clicked.connect(dlg.accept)
                btn_cancel.clicked.connect(dlg.reject)
                row_b.addStretch(1)
                row_b.addWidget(btn_ok)
                row_b.addWidget(btn_cancel)
                lay.addLayout(row_b)
                if dlg.exec() != QDialog.Accepted:
                    return False
                new_text = edt.text().strip()
            if not new_text:
                return False
            self.push_undo_snapshot(f"Edit Symbol #{idx_m + 1}")
            ann["text"] = new_text
            if ann.get("kind") == "GDT_FRAME" and "|" in new_text:
                parts = [p.strip() for p in new_text.split("|")]
                while len(parts) < 3:
                    parts.append("A")
                ann["gdt_cells"] = parts[:3]
            if self.current_result and self.current_result.step_file:
                self.on_refresh_frame_only()
            else:
                self._render_fast_standby_frame_in_memory()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(tr("status_edited_sym", self.lang, idx=idx_m + 1, val=new_text))
            return True

        if kind == "GEN_ROUGHNESS":
            curr_ra = str(self.config.default_roughness_ra or "6.3")
            if new_text is None:
                dlg = QDialog(self)
                dlg.setWindowTitle(tr("dlg_edit_ann_title", self.lang))
                lay = QVBoxLayout(dlg)
                lay.addWidget(QLabel(tr("dlg_edit_ann_label", self.lang)))
                edt = QLineEdit(curr_ra)
                lay.addWidget(edt)
                row_b = QHBoxLayout()
                btn_ok = QPushButton(tr("ok", self.lang))
                btn_cancel = QPushButton(tr("cancel", self.lang))
                btn_ok.clicked.connect(dlg.accept)
                btn_cancel.clicked.connect(dlg.reject)
                row_b.addStretch(1)
                row_b.addWidget(btn_ok)
                row_b.addWidget(btn_cancel)
                lay.addLayout(row_b)
                if dlg.exec() != QDialog.Accepted:
                    return False
                new_text = edt.text().replace("Ra", "").strip()
            else:
                new_text = new_text.replace("Ra", "").strip()
            if not new_text:
                return False
            self.push_undo_snapshot("Edit General Roughness")
            self.config.default_roughness_ra = new_text
            if self.current_result and self.current_result.step_file:
                self.on_refresh_frame_only()
            else:
                self._render_fast_standby_frame_in_memory()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(tr("status_edited_gen_ra", self.lang, val=new_text))
            return True

        if kind == "TECH_REQS":
            curr_lines = "\n".join(self.config.technical_requirements)
            if new_text is None:
                dlg = QDialog(self)
                dlg.setWindowTitle(tr("dlg_edit_tech_title", self.lang))
                lay = QVBoxLayout(dlg)
                lay.addWidget(QLabel(tr("dlg_edit_tech_label", self.lang)))
                txt_edit = QPlainTextEdit(curr_lines)
                lay.addWidget(txt_edit)
                row_b = QHBoxLayout()
                btn_ok = QPushButton(tr("ok", self.lang))
                btn_cancel = QPushButton(tr("cancel", self.lang))
                btn_ok.clicked.connect(dlg.accept)
                btn_cancel.clicked.connect(dlg.reject)
                row_b.addStretch(1)
                row_b.addWidget(btn_ok)
                row_b.addWidget(btn_cancel)
                lay.addLayout(row_b)
                if dlg.exec() != QDialog.Accepted:
                    return False
                new_text = txt_edit.toPlainText()
            lines_out = [ln.strip() for ln in str(new_text).splitlines() if ln.strip()]
            if not lines_out:
                return False
            self.push_undo_snapshot("Edit Tech Notes")
            self.config.technical_requirements = lines_out
            self.config.enable_tech_reqs = True
            if self.current_result and self.current_result.step_file:
                self.on_refresh_frame_only()
            else:
                self._render_fast_standby_frame_in_memory()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(tr("status_edited_tech", self.lang, count=len(lines_out)))
            return True

        return False

    def _find_dimension_at_paper_xy(self, paper_x: float, paper_y: float) -> Optional[str]:
        if not self.current_result or not self.current_result.dimension_blocks:
            return None
        S = self.config.effective_annot_scale() if hasattr(self.config, "effective_annot_scale") else 1.0
        best_key: Optional[str] = None
        best_d = 12.0 * S
        for b in self.current_result.dimension_blocks:
            txt = str(b.get("text", "") or "")
            tp = b.get("textMidPoint") or {}
            if not txt or "x" not in tp:
                continue
            d = math.hypot(paper_x - float(tp["x"]), paper_y - float(tp["y"]))
            if d < best_d:
                best_d = d
                best_key = str(b.get("blockName") or txt)
        return best_key

    def on_toggle_lock_view(self, vn: str) -> bool:
        if not isinstance(getattr(self.config, "locked_views", None), list):
            self.config.locked_views = []
        if vn in self.config.locked_views:
            self.config.locked_views.remove(vn)
            self.lbl_status.setText(f"{vn} 已解锁" if self.lang == "zh_CN" else f"Unlocked view {vn}")
            return False
        self.config.locked_views.append(vn)
        self.lbl_status.setText(tr("status_view_locked", self.lang, vn=vn))
        return True

    def on_toggle_hidden_lines(self) -> None:
        self.push_undo_snapshot("Toggle Hidden Lines")
        self.config.show_hidden_lines = not bool(getattr(self.config, "show_hidden_lines", True))
        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()

    def _clear_audit_overlays(self) -> None:
        scene = self.viewport_view.cad_scene if hasattr(self, "viewport_view") else None
        for it in getattr(self, "_audit_overlay_items", []):
            try:
                if scene is not None and hasattr(scene, "removeItem"):
                    scene.removeItem(it)
            except Exception:
                pass
        self._audit_overlay_items = []

    def on_run_pre_export_audit(self) -> Dict[str, Any]:
        self._clear_audit_overlays()
        if not self.current_result:
            return {"ok": True, "issues": []}
        res = self.current_result
        S = self.config.dimscale if self.config.dimscale > 0 else 1.0
        ml = self.config.paper_margin_left_mm * S
        mc = self.config.paper_margin_other_mm * S
        fx0, fy0, fx1, fy1 = ml, mc, res.sheet_width_mm - mc, res.sheet_height_mm - mc
        issues: List[Dict[str, Any]] = []

        pvs = list((res.placed_views or {}).items())
        for i, (vn1, pv1) in enumerate(pvs):
            if pv1.min_x < fx0 - 1.0 or pv1.max_x > fx1 + 1.0 or pv1.min_y < fy0 - 1.0 or pv1.max_y > fy1 + 1.0:
                issues.append({"kind": "OUT_OF_FRAME", "label": f"视图 {vn1} 越界", "rect": (pv1.min_x, pv1.min_y, pv1.max_x, pv1.max_y)})
            for j in range(i + 1, len(pvs)):
                vn2, pv2 = pvs[j]
                if pv1.min_x < pv2.max_x and pv1.max_x > pv2.min_x and pv1.min_y < pv2.max_y and pv1.max_y > pv2.min_y:
                    ix0, iy0 = max(pv1.min_x, pv2.min_x), max(pv1.min_y, pv2.min_y)
                    ix1, iy1 = min(pv1.max_x, pv2.max_x), min(pv1.max_y, pv2.max_y)
                    issues.append({"kind": "VIEW_OVERLAP", "label": f"{vn1}/{vn2} 重叠", "rect": (ix0, iy0, ix1, iy1)})

        tboxes = []
        for b in (res.dimension_blocks or []):
            txt = str(b.get("text", "") or "")
            tp = b.get("textMidPoint") or {}
            if not txt or "x" not in tp:
                continue
            k = str(b.get("dimType", ""))
            tx, ty = float(tp["x"]), float(tp["y"])
            h = 3.2 * S
            w = max(h, len(txt.replace("%%c", "D")) * h * 0.58)
            rect = (tx - h * 0.5, ty - w * 0.5, tx + h * 0.5, ty + w * 0.5) if k == "LINEAR_V" else (tx - w * 0.5, ty - h * 0.5, tx + w * 0.5, ty + h * 0.5)
            tboxes.append((txt, rect))
        for i in range(len(tboxes)):
            for j in range(i + 1, len(tboxes)):
                t1, r1 = tboxes[i]
                t2, r2 = tboxes[j]
                if r1[0] < r2[2] and r1[2] > r2[0] and r1[1] < r2[3] and r1[3] > r2[1]:
                    issues.append({"kind": "TEXT_OVERLAP", "label": f"标注 {t1}/{t2} 压字", "rect": (min(r1[0], r2[0]), min(r1[1], r2[1]), max(r1[2], r2[2]), max(r1[3], r2[3]))})

        # 检测 GB/T 4458.4 封闭尺寸链（过约束）
        try:
            from dxf.dimension_rules import detect_closed_dimension_chains
            closed_chains = detect_closed_dimension_chains(
                list(res.planned_dimensions or []), tol_mm=max(0.45, 0.35 * S)
            )
            for ch in closed_chains:
                pv_c = (res.placed_views or {}).get(ch.view_name)
                rect_c = (pv_c.min_x, pv_c.min_y, pv_c.max_x, pv_c.max_y) if pv_c is not None else (fx0, fy0, fx0 + 40.0 * S, fy0 + 20.0 * S)
                issues.append({
                    "kind": "CLOSED_DIM_CHAIN",
                    "label": f"{ch.view_name} 封闭尺寸链: {ch.overall_text} = {'+'.join(ch.segment_texts)}",
                    "rect": rect_c,
                })
        except Exception:
            pass

        scene = self.viewport_view.cad_scene if hasattr(self, "viewport_view") else None
        if scene is not None and hasattr(scene, "addRect"):
            pen = QPen(QColor("#dc2626"), 1.8, Qt.DashLine)
            pen.setCosmetic(True)
            brush = QBrush(QColor(220, 38, 38, 28))
            for iss in issues:
                rx0, ry0, rx1, ry1 = iss["rect"]
                item = scene.addRect(QRectF(rx0 - 2.0, -ry1 - 2.0, max(4.0, rx1 - rx0 + 4.0), max(4.0, ry1 - ry0 + 4.0)), pen, brush)
                self._audit_overlay_items.append(item)

        if not issues:
            self.lbl_status.setText(tr("status_audit_ok", self.lang))
        else:
            summary = "、".join(iss["label"] for iss in issues[:4])
            self.lbl_status.setText(tr("status_audit_issues", self.lang, n=len(issues), summary=summary))
        return {"ok": len(issues) == 0, "issues": issues}

    def _clear_balloon_highlights(self) -> None:
        scene = self.viewport_view.cad_scene if hasattr(self, "viewport_view") else None
        for it in getattr(self, "_balloon_highlight_items", []):
            try:
                if scene is not None and hasattr(scene, "removeItem"):
                    scene.removeItem(it)
            except Exception:
                pass
        self._balloon_highlight_items = []

    def on_highlight_bom_balloon(self, seq_no: int | str) -> bool:
        """Highlight the 2D BOM balloon matching `seq_no` on the active assembly canvas."""
        self._clear_balloon_highlights()
        if not self.current_result or not self.current_result.dimension_blocks:
            return False
        target_s = str(seq_no).strip()
        hit_tp = None
        for b in self.current_result.dimension_blocks:
            if str(b.get("dimType", "")) == "DATUM_SYMBOL" and str(b.get("text", "")).strip() == target_s:
                tp = b.get("textMidPoint") or {}
                if "x" in tp and "y" in tp:
                    hit_tp = (float(tp["x"]), float(tp["y"]))
                    break
        if hit_tp is None:
            return False
        S = self.config.dimscale if self.config.dimscale > 0 else 1.0
        r_hi = 7.5 * S
        scene = self.viewport_view.cad_scene if hasattr(self, "viewport_view") else None
        if scene is not None and hasattr(scene, "addEllipse"):
            pen = QPen(QColor("#0284c7"), 2.0, Qt.SolidLine)
            pen.setCosmetic(True)
            brush = QBrush(QColor(2, 132, 199, 36))
            ring = scene.addEllipse(
                QRectF(hit_tp[0] - r_hi, -hit_tp[1] - r_hi, 2.0 * r_hi, 2.0 * r_hi),
                pen,
                brush,
            )
            self._balloon_highlight_items.append(ring)
        self.lbl_status.setText(tr("status_highlight_balloon", self.lang, seq=target_s))
        return True

    def on_export_engineering_package(self, out_dir: Optional[str | Path] = None) -> Dict[str, Any]:
        return _export_ctrl.export_engineering_package(self, out_dir=out_dir)

    def show_canvas_context_menu(self, paper_x: float, paper_y: float, global_pos=None) -> List[str]:
        L = self.lang
        hit_view: Optional[str] = None
        if self.current_result and self.current_result.placed_views:
            for vn, pv in self.current_result.placed_views.items():
                if pv.min_x <= paper_x <= pv.max_x and pv.min_y <= paper_y <= pv.max_y:
                    hit_view = vn
                    break

        hit_ann: Optional[Tuple[str, Any]] = None
        for h_item in self.canvas_element_handles:
            if h_item.element_kind != "VIEW":
                if h_item.base_x0 <= paper_x <= h_item.base_x1 and h_item.base_y0 <= paper_y <= h_item.base_y1:
                    hit_ann = (h_item.element_kind, h_item.target_id)
                    break

        action_labels: List[str] = []
        try:
            from PySide6.QtWidgets import QMenu as _QMenu
            menu = _QMenu(self)
        except Exception:
            menu = None

        def _add_ctx_action(lbl: str, callback) -> None:
            action_labels.append(lbl)
            if menu is not None and hasattr(menu, "addAction"):
                act = menu.addAction(lbl)
                if hasattr(act, "triggered"):
                    act.triggered.connect(callback)

        hit_dim_key = self._find_dimension_at_paper_xy(paper_x, paper_y)
        if hit_ann is not None:
            k_ann, tid_ann = hit_ann
            _add_ctx_action(tr("ctx_edit_item", L), lambda: self.on_edit_selected_annotation(k_ann, tid_ann))
            _add_ctx_action(tr("ctx_del_item", L), self.on_delete_selected_canvas_items)
        elif hit_dim_key is not None:
            _add_ctx_action(tr("ctx_edit_dim_tol", L), lambda dk=hit_dim_key: self.on_edit_selected_annotation("AUTO_DIM", dk))
            _add_ctx_action(tr("ctx_run_audit", L), self.on_run_pre_export_audit)
        elif hit_view is not None:
            _add_ctx_action(tr("ctx_zoom_view", L), lambda v=hit_view: self.on_zoom_to_view(v))
            is_locked = hit_view in (getattr(self.config, "locked_views", []) or [])
            _add_ctx_action(
                tr("ctx_unlock_view" if is_locked else "ctx_lock_view", L),
                lambda v=hit_view: self.on_toggle_lock_view(v),
            )
            _add_ctx_action(tr("ctx_toggle_hidden", L), self.on_toggle_hidden_lines)
            if hit_view not in ("ISO", "SECTION_AA", "DETAIL_B"):
                _add_ctx_action(tr("ctx_add_sec_aa", L), lambda: self.on_canvas_tool_clicked_direct("PICK_SECTION_AA", paper_x, paper_y))
                _add_ctx_action(tr("ctx_add_det_b", L), lambda: self.on_canvas_tool_clicked_direct("PICK_DETAIL_B", paper_x, paper_y))
            _add_ctx_action(tr("ctx_reset_view_pos", L), lambda: self._reset_single_view_pos(hit_view))
            _add_ctx_action(tr("ctx_del_view", L, vn=hit_view), lambda: self._remove_view_by_code(hit_view))
        else:
            _add_ctx_action(tr("ctx_run_audit", L), self.on_run_pre_export_audit)
            _add_ctx_action(tr("ctx_auto_dim", L), self.on_finalize_auto_dimensions)
            if self.current_result and self.current_result.has_dimensions:
                _add_ctx_action(tr("ctx_clear_dims", L), self.on_clear_dimensions)
            _add_ctx_action(
                "解锁视图拖拽" if self.layout_drag_locked else "锁定布局 (防误拖)",
                lambda: self.on_toggle_layout_drag_lock(not self.layout_drag_locked),
            )
            _add_ctx_action(tr("ctx_reset_all_views", L), self.on_reset_view_positions)
            _add_ctx_action(tr("ctx_toggle_grid", L), self.on_toggle_canvas_grid)
            _add_ctx_action(tr("ctx_fit_view", L), self.on_fit_view)

        if menu is not None and global_pos is not None and hasattr(menu, "exec"):
            try:
                menu.exec(global_pos)
            except Exception:
                pass
        return action_labels

    def on_canvas_tool_clicked_direct(self, tool_name: str, paper_x: float, paper_y: float) -> None:
        self.active_canvas_tool = tool_name
        self.on_canvas_tool_clicked(paper_x, paper_y)

    def _reset_single_view_pos(self, vn: str) -> None:
        if vn in self.config.custom_view_positions:
            self.push_undo_snapshot(f"Reset {vn}")
            self.config.custom_view_positions.pop(vn, None)
            self.on_refresh_frame_only()

    def on_delete_selected_canvas_items(self) -> None:
        scene = self.viewport_view.cad_scene
        sel_items = scene.selectedItems() if hasattr(scene, "selectedItems") else []
        deleted_any = False
        self.push_undo_snapshot("Delete Selected")

        for it in list(sel_items):
            if isinstance(it, DraggableViewRectItem):
                self._remove_view_by_code(it.view_name)
                deleted_any = True
            elif isinstance(it, DraggableSectionCutHandleItem):
                self._remove_view_by_code("SECTION_AA")
                deleted_any = True
            elif isinstance(it, DraggableDetailCircleHandleItem):
                self._remove_view_by_code("DETAIL_B")
                deleted_any = True
            elif isinstance(it, DraggableCanvasElementItem):
                if it.element_kind == "VIEW":
                    self._remove_view_by_code(str(it.target_id))
                    deleted_any = True
                elif it.element_kind == "TECH_REQS":
                    self.config.enable_tech_reqs = False
                    deleted_any = True
                elif it.element_kind == "GEN_ROUGHNESS":
                    self.config.enable_roughness_symbols = False
                    deleted_any = True
                elif it.element_kind == "MANUAL_SYM":
                    idx_m = int(it.target_id)
                    if 0 <= idx_m < len(self.config.manual_annotations):
                        self.config.manual_annotations.pop(idx_m)
                        deleted_any = True

        if not deleted_any and hasattr(self, "list_canvas_annotations") and hasattr(self.list_canvas_annotations, "currentItem"):
            cur_ann = self.list_canvas_annotations.currentItem()
            if cur_ann is not None and hasattr(cur_ann, "data"):
                role_data = cur_ann.data(Qt.UserRole)
                if isinstance(role_data, tuple) and len(role_data) == 2:
                    k_type, idx_v = role_data
                    if k_type == "TECH_REQS":
                        self.config.enable_tech_reqs = False
                        deleted_any = True
                    elif k_type == "GEN_ROUGHNESS":
                        self.config.enable_roughness_symbols = False
                        deleted_any = True
                    elif k_type == "MANUAL_SYM" and 0 <= int(idx_v) < len(self.config.manual_annotations):
                        self.config.manual_annotations.pop(int(idx_v))
                        deleted_any = True

        if deleted_any:
            if self.current_result and self.current_result.step_file:
                self.on_refresh_frame_only()
            else:
                self._render_fast_standby_frame_in_memory()
            self._refresh_sidebar_lists()

    def on_add_or_restore_tech_reqs(self) -> None:
        self.push_undo_snapshot("+ Tech Notes")
        self.config.enable_tech_reqs = True
        if not self.config.technical_requirements:
            self.config.technical_requirements = [
                "1. 未注线性尺寸公差按 GB/T 1804-m 级执行。",
                "2. 未注形位公差按 GB/T 1184-K 级执行。",
                "3. 机加工表面去毛刺，锐角倒钝 C0.5。",
            ]
        self.center_tabs.setCurrentIndex(0)
        self.active_canvas_tool = "PICK_TECH_REQS"
        self._sync_active_tool_buttons()
        self.viewport_view.setCursor(getattr(Qt, "CrossCursor", Qt.SizeAllCursor))
        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
        else:
            self._render_fast_standby_frame_in_memory()
        self._refresh_sidebar_lists()
        self.lbl_status.setText(tr("status_enabled_tech", self.lang))

    def on_add_or_restore_gen_roughness(self) -> None:
        self.push_undo_snapshot("+ General Roughness")
        self.config.enable_roughness_symbols = True
        edt_v = getattr(self, "edt_manual_sym_val", None)
        raw_txt = edt_v.text().replace("Ra", "").strip() if edt_v is not None else ""
        if raw_txt and raw_txt.replace(".", "", 1).isdigit():
            self.config.default_roughness_ra = raw_txt
        elif not self.config.default_roughness_ra.strip():
            self.config.default_roughness_ra = "6.3"
        self.center_tabs.setCurrentIndex(0)
        self.active_canvas_tool = "PICK_GEN_ROUGHNESS"
        self._sync_active_tool_buttons()
        self.viewport_view.setCursor(getattr(Qt, "CrossCursor", Qt.SizeAllCursor))
        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
        else:
            self._render_fast_standby_frame_in_memory()
        self._refresh_sidebar_lists()
        self.lbl_status.setText(tr("status_enabled_gen_ra", self.lang, ra=self.config.default_roughness_ra))

    def _on_section_params_changed(self) -> None:
        self.config.section_aa_dir = str(self.cmb_section_dir.currentData() or "HORIZONTAL")
        self.config.section_aa_mode = str(self.cmb_section_mode.currentData() or "FULL")
        if "SECTION_AA" in self.config.enabled_views and self.current_result and self.current_result.step_file:
            self._schedule_refresh_frame()

    def on_activate_manual_section_tool(self) -> None:
        self.center_tabs.setCurrentIndex(0)
        self.config.section_aa_dir = str(self.cmb_section_dir.currentData() or "HORIZONTAL")
        self.config.section_aa_mode = str(self.cmb_section_mode.currentData() or "FULL")
        if not self.current_result or not self.current_result.placed_views:
            self.view_checkboxes["SECTION_AA"].setChecked(True)
            if "SECTION_AA" not in self.config.enabled_views:
                self.config.enabled_views.append("SECTION_AA")
            self._refresh_sidebar_lists()
            self._sync_active_tool_buttons()
            self.lbl_status.setText(tr("status_sec_pre_enable", self.lang))
            return
        self.active_canvas_tool = "PICK_SECTION_AA"
        self._sync_active_tool_buttons()
        self.viewport_view.setCursor(getattr(Qt, "CrossCursor", Qt.SizeAllCursor))
        dir_lbl = tr("ui_sec_dir_h", self.lang) if self.config.section_aa_dir == "HORIZONTAL" else tr("ui_sec_dir_v", self.lang)
        self.lbl_status.setText(tr("status_sec_hover", self.lang, dir=dir_lbl))

    def on_activate_manual_detail_tool(self) -> None:
        self.center_tabs.setCurrentIndex(0)
        if not self.current_result or not self.current_result.placed_views:
            self.view_checkboxes["DETAIL_B"].setChecked(True)
            if "DETAIL_B" not in self.config.enabled_views:
                self.config.enabled_views.append("DETAIL_B")
            self._refresh_sidebar_lists()
            self._sync_active_tool_buttons()
            self.lbl_status.setText(tr("status_det_pre_enable", self.lang))
            return
        self.active_canvas_tool = "PICK_DETAIL_B"
        self._sync_active_tool_buttons()
        self.viewport_view.setCursor(getattr(Qt, "CrossCursor", Qt.SizeAllCursor))
        self.lbl_status.setText(tr("status_det_hover", self.lang))

    def on_remove_manual_section_and_detail(self) -> None:
        self.push_undo_snapshot("Clear Section/Detail")
        self.cancel_active_canvas_tool()
        self.view_checkboxes["SECTION_AA"].setChecked(False)
        self.view_checkboxes["DETAIL_B"].setChecked(False)
        self.config.enabled_views = [v for v in self.config.enabled_views if v not in ("SECTION_AA", "DETAIL_B")]
        if not self.config.enabled_views:
            self.config.enabled_views = ["FRONT", "TOP", "LEFT", "ISO"]
        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
        self._refresh_sidebar_lists()
        self.lbl_status.setText(tr("status_removed_sec_det", self.lang))

    def _on_manual_sym_kind_changed(self, _idx: int) -> None:
        data = self.cmb_manual_sym_kind.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            _kind, def_val = data
            self.edt_manual_sym_val.setText(str(def_val))

    def on_activate_manual_symbol_tool(self) -> None:
        self.center_tabs.setCurrentIndex(0)
        self.active_canvas_tool = "PICK_SYMBOL"
        self._sync_active_tool_buttons()
        self.viewport_view.setCursor(getattr(Qt, "CrossCursor", Qt.SizeAllCursor))
        data = self.cmb_manual_sym_kind.currentData()
        sym_kind = data[0] if isinstance(data, tuple) else "SURFACE_FINISH"
        sym_val = self.edt_manual_sym_val.text().strip()
        self.lbl_status.setText(tr("status_sym_hover", self.lang, kind=sym_kind, val=sym_val))

    def on_clear_manual_symbols(self) -> None:
        self.push_undo_snapshot("Remove Symbol")
        self.cancel_active_canvas_tool()
        if hasattr(self, "list_canvas_annotations") and hasattr(self.list_canvas_annotations, "currentItem"):
            cur_it = self.list_canvas_annotations.currentItem()
            if cur_it is not None and hasattr(cur_it, "data"):
                role_data = cur_it.data(Qt.UserRole)
                if isinstance(role_data, tuple) and len(role_data) == 2:
                    k_type, idx_v = role_data
                    if k_type == "TECH_REQS":
                        self.config.enable_tech_reqs = False
                    elif k_type == "GEN_ROUGHNESS":
                        self.config.enable_roughness_symbols = False
                    elif k_type == "MANUAL_SYM" and 0 <= int(idx_v) < len(self.config.manual_annotations):
                        self.config.manual_annotations.pop(int(idx_v))
                    if self.current_result and self.current_result.step_file:
                        self.on_refresh_frame_only()
                    else:
                        self._render_fast_standby_frame_in_memory()
                    self._refresh_sidebar_lists()
                    return
        self.config.manual_annotations.clear()
        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
        self._refresh_sidebar_lists()
        self.lbl_status.setText(tr("status_cleared_syms", self.lang))

    def on_canvas_tool_clicked(self, paper_x: float, paper_y: float) -> None:
        tool = self.active_canvas_tool
        keep_continuous = bool(
            tool == "PICK_SYMBOL"
            and hasattr(self, "chk_continuous_sym")
            and self.chk_continuous_sym.isChecked()
        )
        if not keep_continuous:
            self.active_canvas_tool = ""
            self._clear_preview_overlay()
            self._sync_active_tool_buttons()
            self.viewport_view.setCursor(getattr(Qt, "ArrowCursor", Qt.SizeAllCursor))
        if not self.current_result:
            return

        self.push_undo_snapshot(f"Place {tool}")
        hit_vn = self._find_nearest_ortho_view(paper_x, paper_y)
        pv_target = self.current_result.placed_views.get(hit_vn)
        S = self.config.effective_annot_scale()

        if tool == "PICK_PLACE_VIEW":
            v_code = self._pending_place_view_code or "FRONT"
            if v_code not in self.config.enabled_views:
                self.config.enabled_views.append(v_code)
            if v_code in self.view_checkboxes:
                self.view_checkboxes[v_code].setChecked(True)
            rv = self.current_result.raw_views.get(v_code) if self.current_result.raw_views else None
            sc = 0.72 if v_code == "ISO" else 1.0
            vw = (rv.width * sc) if rv is not None else (80.0 * S)
            vh = (rv.height * sc) if rv is not None else (60.0 * S)
            self.config.custom_view_positions[v_code] = [round(paper_x - 0.5 * vw, 1), round(paper_y - 0.5 * vh, 1)]
            self.on_refresh_frame_only()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(tr("status_placed_view", self.lang, x=paper_x, y=paper_y, vn=v_code))
            return

        if tool == "PICK_TECH_REQS":
            self.config.enable_tech_reqs = True
            self.config.tech_reqs_custom_xy = [round(paper_x, 1), round(paper_y, 1)]
            self.on_refresh_frame_only()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(tr("status_placed_tech", self.lang, x=paper_x, y=paper_y))
            return

        if tool == "PICK_GEN_ROUGHNESS":
            self.config.enable_roughness_symbols = True
            self.config.roughness_gen_custom_xy = [round(paper_x, 1), round(paper_y, 1)]
            self.on_refresh_frame_only()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(tr("status_placed_gen_ra", self.lang, x=paper_x, y=paper_y))
            return

        if tool == "PICK_SECTION_AA" and pv_target is not None:
            self.config.section_aa_parent = hit_vn
            self.config.section_aa_dir = str(self.cmb_section_dir.currentData() or "HORIZONTAL")
            self.config.section_aa_mode = str(self.cmb_section_mode.currentData() or "FULL")
            if self.config.section_aa_dir == "VERTICAL":
                vw = max(1.0, pv_target.max_x - pv_target.min_x)
                self.config.section_aa_ratio = round(max(0.05, min(0.95, (paper_x - pv_target.min_x) / vw)), 3)
            else:
                vh = max(1.0, pv_target.max_y - pv_target.min_y)
                self.config.section_aa_ratio = round(max(0.05, min(0.95, (paper_y - pv_target.min_y) / vh)), 3)
            self.view_checkboxes["SECTION_AA"].setChecked(True)
            if "SECTION_AA" not in self.config.enabled_views:
                self.config.enabled_views.append("SECTION_AA")
            self.on_refresh_frame_only()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(
                tr("status_placed_sec", self.lang, vn=hit_vn, ratio=self.config.section_aa_ratio)
            )
        elif tool == "PICK_DETAIL_B" and pv_target is not None:
            self.config.detail_b_parent = hit_vn
            vw = max(1.0, pv_target.max_x - pv_target.min_x)
            vh = max(1.0, pv_target.max_y - pv_target.min_y)
            self.config.detail_b_cx_ratio = round(max(0.05, min(0.95, (paper_x - pv_target.min_x) / vw)), 3)
            self.config.detail_b_cy_ratio = round(max(0.05, min(0.95, (paper_y - pv_target.min_y) / vh)), 3)
            self.view_checkboxes["DETAIL_B"].setChecked(True)
            if "DETAIL_B" not in self.config.enabled_views:
                self.config.enabled_views.append("DETAIL_B")
            self.on_refresh_frame_only()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(
                tr("status_placed_det", self.lang, vn=hit_vn, rx=self.config.detail_b_cx_ratio, ry=self.config.detail_b_cy_ratio)
            )
        elif tool == "PICK_SYMBOL":
            data = self.cmb_manual_sym_kind.currentData()
            sym_kind = data[0] if isinstance(data, tuple) else "SURFACE_FINISH"
            raw_val = self.edt_manual_sym_val.text().strip() or "Ra 1.6"
            gdt_cells = ("◎", "%%c0.02", "A")
            if sym_kind == "GDT_FRAME" and "|" in raw_val:
                parts = [p.strip() for p in raw_val.split("|")]
                while len(parts) < 3:
                    parts.append("A")
                gdt_cells = (parts[0], parts[1], parts[2])
            dir_x, dir_y = 1.0, 1.0
            if pv_target is not None:
                vcx = 0.5 * (pv_target.min_x + pv_target.max_x)
                vcy = 0.5 * (pv_target.min_y + pv_target.max_y)
                dir_x = -1.0 if paper_x < vcx else 1.0
                dir_y = -1.0 if paper_y < vcy else 1.0
            self.config.manual_annotations.append({
                "kind": sym_kind,
                "view_name": hit_vn,
                "text": raw_val,
                "sub_text": "",
                "x": round(paper_x, 2),
                "y": round(paper_y, 2),
                "kx": round(paper_x + dir_x * 6.5 * S, 2),
                "ky": round(paper_y + dir_y * 6.5 * S, 2),
                "gdt_cells": list(gdt_cells),
                "measurement": 0.0,
            })
            self.on_refresh_frame_only()
            self._refresh_sidebar_lists()
            self.lbl_status.setText(tr("status_placed_sym", self.lang, x=paper_x, y=paper_y, kind=sym_kind, val=raw_val))

    def _on_quick_dim_toggled(self, _checked: bool = False) -> None:
        apply_quick_dim_toggles(
            self.config,
            overall=self.chk_quick_overall.isChecked(),
            steps=self.chk_quick_steps.isChecked(),
            hole_pos=self.chk_quick_hole_pos.isChecked(),
            hole_dia=self.chk_quick_hole_dia.isChecked(),
            chamfer=self.chk_quick_chamfer.isChecked(),
            radius=self.chk_quick_radius.isChecked(),
            gdt=self.chk_quick_gdt.isChecked(),
            roughness=self.chk_quick_roughness.isChecked(),
        )
        if self.current_result and self.current_result.step_file and self.current_result.has_dimensions:
            self._pin_all_current_view_positions()
            self._schedule_refresh_frame(lock_sheet_layout=True, preserve_dimensions=True)

    def _sync_dim_terminator_ui(self) -> None:
        style = str(getattr(self.config, "dim_terminator_style", "ARROW") or "ARROW").upper()
        is_oblique = (style == "OBLIQUE")
        if hasattr(self, "m_term_arrow") and hasattr(self.m_term_arrow, "setChecked"):
            self.m_term_arrow.blockSignals(True)
            self.m_term_arrow.setChecked(not is_oblique)
            self.m_term_arrow.blockSignals(False)
        if hasattr(self, "m_term_oblique") and hasattr(self.m_term_oblique, "setChecked"):
            self.m_term_oblique.blockSignals(True)
            self.m_term_oblique.setChecked(is_oblique)
            self.m_term_oblique.blockSignals(False)
        if hasattr(self, "cmb_dim_terminator"):
            self.cmb_dim_terminator.blockSignals(True)
            self.cmb_dim_terminator.setCurrentIndex(1 if is_oblique else 0)
            self.cmb_dim_terminator.blockSignals(False)

    def _on_dim_terminator_combo_changed(self, _idx: int = 0) -> None:
        style = str(self.cmb_dim_terminator.currentData() or "ARROW").upper()
        self.on_set_dim_terminator_style(style)

    def on_set_dim_terminator_style(self, style: str) -> None:
        norm = "OBLIQUE" if str(style or "").upper() == "OBLIQUE" else "ARROW"
        self.config.dim_terminator_style = norm
        self._sync_dim_terminator_ui()
        self._schedule_config_save()
        style_lbl = tr("ui_term_oblique" if norm == "OBLIQUE" else "ui_term_arrow", self.lang)
        if hasattr(self, "lbl_status"):
            self.lbl_status.setText(tr("status_dim_term_changed", self.lang, style=style_lbl))
        if self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
        elif self.current_result is not None:
            self._render_result_to_scene(
                self.current_result,
                fit=False,
                interactive_drag=(bool(self.current_result.placed_views) and not self.current_result.has_dimensions),
            )
        else:
            self._render_fast_standby_frame_in_memory()

    def on_switch_to_3d_tab(self) -> None:
        if self.current_result and self.current_result.model and self.current_result.model.shape is not None:
            if getattr(self.occ_3d_widget, "_pending_step_payload", None) is not None:
                self.occ_3d_widget.flush_pending_model()
            elif self.occ_3d_widget.loaded_model is not self.current_result.model:
                self.occ_3d_widget.load_loaded_step_model(self.current_result.model, step_path=self.current_result.step_file)
        elif self.current_result and self.current_result.step_file:
            self.on_refresh_frame_only()
        elif self.selected_step_path and self.selected_step_path.exists():
            self.occ_3d_widget.load_step_file(self.selected_step_path)
        self.center_tabs.setCurrentIndex(1)

    @safe_gui_slot("从 3D 结构树跳转至零件 2D 工程图", "Jump to Part 2D Sheet from 3D")
    def on_jump_to_part_sheet_from_3d(self, part_seq: int) -> bool:
        self.center_tabs.setCurrentIndex(0)
        for i in range(self.cmb_active_sheet.count()):
            if int(self.cmb_active_sheet.itemData(i) or -1) == int(part_seq):
                self.cmb_active_sheet.setCurrentIndex(i)
                if self._active_sheet_key != int(part_seq):
                    self.on_active_sheet_changed(i)
                self.lbl_status.setText(tr("occ_status_jump_2d", self.lang, seq=part_seq))
                return True
        return False

    def on_open_standalone_3d_viewer(self) -> None:
        model = self.current_result.model if (self.current_result and self.current_result.model and self.current_result.model.shape is not None) else None
        step_p = self.selected_step_path if (self.selected_step_path and self.selected_step_path.exists()) else None
        self._standalone_3d_dlg = Occ3dViewerDialog(parent=self, initial_model=model, initial_step=step_p)
        self._standalone_3d_dlg.show()
        self._standalone_3d_dlg.raise_()

    def _sync_manual_paper_combo_selection(self) -> None:
        self.cmb_manual_paper.blockSignals(True)
        curr_fmt = str(getattr(self.config, "paper_format", "A3") or "A3").upper()
        for idx_p in range(self.cmb_manual_paper.count()):
            data = self.cmb_manual_paper.itemData(idx_p)
            if isinstance(data, tuple) and data[0] == curr_fmt:
                self.cmb_manual_paper.setCurrentIndex(idx_p)
                break
        self.cmb_manual_paper.blockSignals(False)

    def _retranslate_ui(self) -> None:
        L = self.lang
        self.setWindowTitle(tr("app_title", L))

        self.menu_file.setTitle(tr("ui_menu_file", L))
        self.menu_view.setTitle(tr("ui_menu_view", L))
        if hasattr(self, "menu_dim"):
            self.menu_dim.setTitle(tr("ui_menu_dim", L))
        self.menu_settings.setTitle(tr("ui_menu_settings", L))
        self.menu_help.setTitle(tr("ui_menu_help", L))
        self.m_del_selected.setText(tr("ui_m_del_selected", L))
        if hasattr(self, "m_onboarding"):
            self.m_onboarding.setText(tr("ui_m_onboarding", L))
        if hasattr(self, "lbl_quick_preset"):
            self.lbl_quick_preset.setText(tr("ui_lbl_quick_preset", L))
        if hasattr(self, "cmb_quick_preset"):
            from core.presets import list_engineering_presets
            for _idx_p, _pr_item in enumerate(list_engineering_presets()):
                if _idx_p < self.cmb_quick_preset.count():
                    self.cmb_quick_preset.setItemText(_idx_p, _pr_item.label(L))
        self.m_user_manual.setText(tr("ui_m_user_manual", L))
        self.m_shortcuts.setText(tr("ui_m_shortcuts", L))
        self.m_about.setText(tr("ui_m_about", L))

        self.m_open_stp.setText(tr("ui_m_open_stp", L))
        self.m_batch_dir.setText(tr("ui_m_batch_dir", L))
        self.m_export_dxf.setText(tr("ui_m_export_dxf", L))
        self.m_export_all_dxf.setText(tr("ui_m_export_all_dxf", L))
        self.m_export_pdf_color.setText(tr("ui_m_export_pdf_color", L))
        self.m_export_pdf_bw.setText(tr("act_export_pdf_bw", L))
        self.m_export_png.setText(tr("ui_m_export_png", L))
        self.m_save_cfg.setText(tr("ui_m_save_cfg", L))
        self.m_exit.setText(tr("act_exit", L))

        self.m_undo.setText(tr("ui_m_undo", L))
        self.m_redo.setText(tr("ui_m_redo", L))
        self.m_switch_2d.setText(tr("ui_m_switch_2d", L))
        self.m_switch_3d.setText(tr("ui_m_switch_3d", L))
        self.m_fit.setText(tr("act_fit_view", L))
        self.m_zoom_in.setText(tr("act_zoom_in", L))
        self.m_zoom_out.setText(tr("act_zoom_out", L))
        self.m_toggle_grid.setText(tr("ui_m_grid", L))
        self.m_toggle_snap.setText(tr("ui_m_snap", L))
        self.m_toggle_dark_canvas.setText(tr("ui_m_dark_canvas", L))
        self.m_force_hlr.setText(tr("act_force_hlr", L))
        self.m_reset_layout.setText(tr("act_reset_layout", L))
        self.m_auto_dim.setText(tr("ui_act_auto_dim", L))

        self.m_dlg_bom.setText(tr("act_dlg_bom", L))
        self.m_dlg_tpl.setText(tr("act_dlg_template", L))
        self.m_dlg_dim.setText(tr("act_dlg_autodim", L))
        self.m_dlg_lyr.setText(tr("act_dlg_layers", L))
        self.m_clear_dims.setText(tr("ui_m_clear_dims", L))
        if hasattr(self, "m_term_arrow"):
            self.m_term_arrow.setText(tr("ui_m_term_arrow", L))
        if hasattr(self, "m_term_oblique"):
            self.m_term_oblique.setText(tr("ui_m_term_oblique", L))
        if hasattr(self, "m_lock_layout"):
            self.m_lock_layout.setText(tr("ui_m_lock_layout", L))
        if hasattr(self, "act_lock_layout"):
            self.act_lock_layout.setText(tr("ui_act_lock_layout", L))
            if hasattr(self.act_lock_layout, "setToolTip"):
                self.act_lock_layout.setToolTip(tr("tip_act_lock_layout", L))
        if hasattr(self, "btn_toolbar_export") and hasattr(self.btn_toolbar_export, "setText"):
            self.btn_toolbar_export.setText(tr("ui_btn_toolbar_export", L))


        self.m_lang_zh.setChecked(L == "zh_CN")
        self.m_lang_en.setChecked(L == "en_US")
        if self.current_result is None and hasattr(self, "lbl_status"):
            tpl_n = str(getattr(self.config, "frame_template_name", "GB_A3_Horizontal.dxf"))
            pw = int(round(float(getattr(self.config, "paper_width_mm", 420.0))))
            ph = int(round(float(getattr(self.config, "paper_height_mm", 297.0))))
            self.lbl_status.setText(tr("status_ready_idle", L, tpl=tpl_n, w=pw, h=ph))
        if hasattr(self, "btn_lang_toggle"):
            self.btn_lang_toggle.setText(tr("ui_lang_toggle_btn", L))
        if hasattr(self, "m_export_all_pdf"):
            self.m_export_all_pdf.setText(tr("ui_m_export_all_pdf", L))
        if hasattr(self, "btn_export_all_pdf"):
            self.btn_export_all_pdf.setText(tr("ui_btn_export_all_pdf", L))
        if hasattr(self, "lbl_log_title"):
            self.lbl_log_title.setText(tr("ui_lbl_log_title", L))
        if hasattr(self, "btn_clear_log"):
            self.btn_clear_log.setText(tr("ui_btn_clear_log", L))
            self._fit_clear_log_button()
        if hasattr(self, "chk_auto_scale"):
            self.chk_auto_scale.setText(tr("ui_chk_auto_scale", L))

        self.act_open_stp.setText(tr("ui_act_open_stp", L))
        self.act_undo.setText(tr("ui_act_undo", L))
        self.act_redo.setText(tr("ui_act_redo", L))
        self.act_batch_dir.setText(tr("ui_act_batch_dir", L))
        self.act_project_views.setText(tr("ui_act_project_views", L))
        self.act_auto_dim.setText(tr("ui_act_auto_dim", L))
        self.act_clear_dims.setText(tr("ui_act_clear_dims", L))
        self.act_toggle_grid.setText(tr("ui_act_grid", L))
        self.act_toggle_snap.setText(tr("ui_act_snap", L))
        self.act_view_3d.setText(tr("ui_act_view_3d", L))
        self.act_refresh_frame.setText(tr("tb_refresh_frame", L))
        self.act_reset_layout.setText(tr("tb_reset_layout", L))
        self.act_custom_frame.setText(tr("tb_dlg_template", L))
        self.act_dim_cfg.setText(tr("tb_dlg_autodim", L))
        self.act_layer_cfg.setText(tr("tb_dlg_layers", L))
        self.act_fit.setText(tr("ui_act_fit", L))
        self.act_export_dxf.setText(tr("ui_act_export_dxf", L))
        self.act_export_all_dxf.setText(tr("ui_act_export_all_dxf", L))
        if hasattr(self, "act_pre_export_audit"):
            self.act_pre_export_audit.setText(tr("ui_act_audit", L))
        if hasattr(self, "act_export_pkg"):
            self.act_export_pkg.setText(tr("ui_act_export_pkg", L))

        if self.left_tabs.count() >= 2:
            self.left_tabs.setTabText(0, tr("ui_tab_views_section", L))
            self.left_tabs.setTabText(1, tr("ui_tab_dims_export", L))

        if self.center_tabs.count() >= 2:
            self.center_tabs.setTabText(0, tr("ui_tab_2d_drawing", L))
            self.center_tabs.setTabText(1, tr("ui_tab_3d_model", L))

        self.grp_model_file.setTitle(tr("ui_grp_model_file", L))
        self.grp_step.setTitle(tr("ui_grp_step", L))
        self.edt_step_file.setPlaceholderText(tr("ph_no_step", L))
        self.btn_browse.setText(tr("btn_browse", L))
        self.lbl_builtin_demo.setText(tr("ui_lbl_builtin_demo", L))
        if hasattr(self, "btn_load_sample"):
            self.btn_load_sample.setText(tr("ui_btn_load_sample", L))

        self.lbl_select_views.setText(tr("ui_lbl_select_views", L))
        for v_code, chk in self.view_checkboxes.items():
            chk.setText(tr(f"view_{v_code}", L))

        self.chk_auto_paper.setText(tr("ui_chk_auto_paper", L))
        self.lbl_manual_paper.setText(tr("ui_lbl_manual_paper", L))
        self.lbl_cad_std.setText(tr("lbl_cad_standard", L))
        for i_s, std_key in enumerate(["std_GB", "std_ISO", "std_ASME", "std_DIN"]):
            self.cmb_cad_std.setItemText(i_s, tr(std_key, L))

        self.lbl_proj_std.setText(tr("lbl_proj_std", L))
        self.cmb_proj.setItemText(0, tr("proj_first", L))
        self.cmb_proj.setItemText(1, tr("proj_third", L))

        self.lbl_iso_dir.setText(tr("ui_lbl_iso_dir", L))
        for i_d, iso_key in enumerate(["iso_SE", "iso_SW", "iso_NE", "iso_NW"]):
            self.cmb_iso_dir.setItemText(i_d, tr(iso_key, L))

        self.lbl_scale_mode.setText(tr("ui_lbl_scale_mode", L))
        if hasattr(self, "lbl_hlr_mode"):
            self.lbl_hlr_mode.setText(tr("ui_lbl_hlr_mode", L))
            self.cmb_hlr_mode.setItemText(0, tr("ui_hlr_exact", L))
            self.cmb_hlr_mode.setItemText(1, tr("ui_hlr_fast", L))
        if hasattr(self, "lbl_layout_density"):
            self.lbl_layout_density.setText(tr("ui_lbl_layout_density", L))
            self.cmb_layout_density.setItemText(0, tr("ui_density_compact", L))
            self.cmb_layout_density.setItemText(1, tr("ui_density_standard", L))
            self.cmb_layout_density.setItemText(2, tr("ui_density_relaxed", L))
        self.cmb_scale_mode.setItemText(0, tr("ui_scale_auto", L))

        self.chk_gen_subparts.setText(tr("chk_gen_subparts", L))
        self.chk_bom_balloons.setText(tr("ui_chk_bom_balloons", L))
        self.lbl_active_sheet.setText(tr("ui_lbl_active_sheet", L))
        self.btn_project.setText(tr("ui_btn_project", L))
        self.btn_autodim.setText(tr("ui_act_auto_dim", L))
        self.btn_clear_dims.setText(tr("ui_btn_clear_dims", L))
        if hasattr(self.btn_project, "setToolTip"):
            self.btn_project.setToolTip(tr("tip_btn_project", L))
            self.btn_autodim.setToolTip(tr("tip_btn_autodim", L))
            self.btn_clear_dims.setToolTip(tr("tip_btn_clear_dims", L))
            self.act_auto_dim.setToolTip(tr("tip_btn_autodim", L))
            self.act_clear_dims.setToolTip(tr("tip_btn_clear_dims", L))
            self.act_project_views.setToolTip(tr("tip_btn_project", L))
            self.act_undo.setToolTip(tr("tip_act_undo", L))
            self.act_redo.setToolTip(tr("tip_act_redo", L))
            self.act_toggle_grid.setToolTip(tr("tip_act_grid", L))
            self.act_toggle_snap.setToolTip(tr("tip_act_snap", L))
        self.btn_force_hlr.setText(tr("btn_force_hlr", L))
        self.btn_reset_pos.setText(tr("ui_btn_reset_pos_tmp", L))
        self.btn_open_proj_dir.setText(tr("ui_btn_open_proj_dir", L))
        self.btn_export_all_dxf_t1.setText(tr("ui_act_export_all_dxf", L))

        self.grp_manual_sec.setTitle(tr("ui_grp_manual_sec", L))
        self.grp_smart_dim.setTitle(tr("ui_grp_smart_dim", L))
        self.grp_quick_actions.setTitle(tr("ui_grp_quick_actions", L))

        self.btn_add_sheet.setText(tr("ui_btn_add_sheet", L))
        self.btn_del_sheet.setText(tr("ui_btn_del_sheet", L))
        self.btn_add_view_or_sec.setText(tr("ui_btn_add_view_or_sec", L))
        self.btn_del_selected_view.setText(tr("ui_btn_del_selected_view", L))
        self.btn_reset_pos.setText(tr("ui_btn_reset_pos", L))
        self.lbl_sec_dir.setText(tr("ui_lbl_sec_dir", L))
        self.lbl_sec_mode.setText(tr("ui_lbl_sec_mode", L))
        self.cmb_section_dir.setItemText(0, tr("ui_sec_dir_h", L))
        self.cmb_section_dir.setItemText(1, tr("ui_sec_dir_v", L))
        self.cmb_section_mode.setItemText(0, tr("ui_sec_mode_full", L))
        self.cmb_section_mode.setItemText(1, tr("ui_sec_mode_half", L))
        self.cmb_section_mode.setItemText(2, tr("ui_sec_mode_offset", L))
        self.btn_place_section_aa.setText(tr("ui_btn_place_section_aa", L))
        self.btn_place_detail_b.setText(tr("ui_btn_place_detail_b", L))
        self.btn_remove_sec_det.setText(tr("ui_btn_remove_sec_det", L))
        self.act_place_sec.setText(tr("ui_act_place_sec", L))
        self.act_place_det.setText(tr("ui_act_place_det", L))

        for idx_v, vc in enumerate(ALL_VIEW_CODES):
            if idx_v < self.cmb_add_view_type.count():
                self.cmb_add_view_type.setItemText(idx_v, tr(f"view_{vc}", L))

        self.chk_quick_overall.setText(tr("ui_chk_quick_overall", L))
        self.chk_quick_steps.setText(tr("ui_chk_quick_steps", L))
        self.chk_quick_hole_pos.setText(tr("ui_chk_quick_hole_pos", L))
        self.chk_quick_hole_dia.setText(tr("ui_chk_quick_hole_dia", L))
        self.chk_quick_chamfer.setText(tr("ui_chk_quick_chamfer", L))
        self.chk_quick_radius.setText(tr("ui_chk_quick_radius", L))
        self.chk_quick_roughness.setText(tr("ui_chk_quick_roughness", L))
        self.chk_quick_gdt.setText(tr("ui_chk_quick_gdt", L))
        self.btn_recalc_avoid.setText(tr("ui_btn_recalc_avoid", L))
        if hasattr(self, "lbl_dim_terminator"):
            self.lbl_dim_terminator.setText(tr("ui_lbl_dim_terminator", L))
        if hasattr(self, "cmb_dim_terminator") and self.cmb_dim_terminator.count() >= 2:
            self.cmb_dim_terminator.setItemText(0, tr("ui_term_arrow", L))
            self.cmb_dim_terminator.setItemText(1, tr("ui_term_oblique", L))
        if hasattr(self, "lbl_hint_view_pan"):
            self.lbl_hint_view_pan.setText(tr("ui_hint_view_pan", L))
        if hasattr(self, "lbl_hint_sheet_scale"):
            self.lbl_hint_sheet_scale.setText(tr("ui_hint_sheet_scale", L))
        if hasattr(self, "lbl_hint_dim_term"):
            self.lbl_hint_dim_term.setText(tr("ui_hint_dim_term", L))
        if hasattr(self, "lbl_hint_export"):
            self.lbl_hint_export.setText(tr("ui_hint_export", L))

        self.chk_deliv_pdf.setText(tr("ui_chk_deliv_pdf", L))
        self.chk_deliv_png.setText(tr("ui_chk_deliv_png", L))
        self.btn_quick_dim_cfg.setText(tr("ui_btn_quick_dim_cfg", L))
        self.btn_quick_exp_dxf.setText(tr("ui_act_export_dxf", L))
        self.btn_export_all_dxf.setText(tr("ui_btn_export_all_dxf", L))
        self.btn_quick_exp_pdf.setText(tr("ui_btn_quick_exp_pdf", L))

        self.lbl_coord_status.setText(tr("status_coord_idle", L))
        self.update_sheet_badge()
        self.update_zoom_readout(getattr(self.viewport_view, "_zoom_factor", 1.0) * 100.0)

        if hasattr(self, "occ_3d_widget") and hasattr(self.occ_3d_widget, "retranslate_ui"):
            self.occ_3d_widget.retranslate_ui(L)
        self._refresh_sidebar_lists()

    def on_toggle_language_quick(self) -> None:
        next_lang = "en_US" if self.lang == "zh_CN" else "zh_CN"
        self.on_switch_language(next_lang)

    def on_switch_language(self, new_lang: str) -> None:
        self.config.ui_language = new_lang
        self.config.save_json(self.config_path)
        self._retranslate_ui()
        if self.current_result:
            self._render_result_to_scene(
                self.current_result,
                fit=False,
                interactive_drag=(bool(self.current_result.placed_views) and not self.current_result.has_dimensions),
            )

    def _on_balloons_toggled(self, checked: bool) -> None:
        self.config.enable_bom_balloons = checked
        if self.current_result and self.current_result.step_file:
            self._schedule_refresh_frame()

    def _on_proj_std_changed(self, _idx: int = 0) -> None:
        self.config.projection_standard = str(self.cmb_proj.currentData() or "FIRST_ANGLE")
        if self.current_result and self.current_result.step_file:
            self._schedule_refresh_frame()

    def _on_iso_direction_changed(self) -> None:
        self.config.iso_view_dir = str(self.cmb_iso_dir.currentData() or "SE")
        self._schedule_refresh_frame(invalidate_raw_views=("ISO",))

    def on_section_aa_handle_dragged(self, new_ratio: float) -> None:
        self.push_undo_snapshot("Drag Section A-A")
        self.config.section_aa_ratio = round(new_ratio, 3)
        self._schedule_refresh_frame()

    def snap_point_to_view_geometry(
        self, paper_x: float, paper_y: float
    ) -> Tuple[float, float, str, bool]:
        """Snap a canvas click (paper_x, paper_y) to the nearest visible endpoint or circle center."""
        res = self.current_result
        if res is None or not res.placed_views:
            return paper_x, paper_y, "FRONT", False
        S = self.config.effective_annot_scale()
        snap_tol = max(4.0, 6.0 * S)
        best_dist = snap_tol
        best_pt = (paper_x, paper_y)
        best_vn = "FRONT"
        snapped = False
        for vn, pv in res.placed_views.items():
            if vn == "ISO":
                continue
            bx0, by0, bx1, by1 = pv.bbox_sheet
            if (bx0 - 20.0 * S) <= paper_x <= (bx1 + 20.0 * S) and (by0 - 20.0 * S) <= paper_y <= (by1 + 20.0 * S):
                best_vn = vn
                for c in pv.circles:
                    d = math.hypot(c.cx - paper_x, c.cy - paper_y)
                    if d < best_dist:
                        best_dist = d
                        best_pt = (float(c.cx), float(c.cy))
                        snapped = True
                for seg in pv.visible_segments:
                    if seg.layer == "SECTION_HATCH":
                        continue
                    for px, py in ((seg.x1, seg.y1), (seg.x2, seg.y2)):
                        d = math.hypot(px - paper_x, py - paper_y)
                        if d < best_dist:
                            best_dist = d
                            best_pt = (float(px), float(py))
                            snapped = True
        return best_pt[0], best_pt[1], best_vn, snapped


    def on_detail_b_handle_dragged(self, rx: float, ry: float) -> None:
        self.push_undo_snapshot("Drag Detail B")
        self.config.detail_b_cx_ratio = round(rx, 3)
        self.config.detail_b_cy_ratio = round(ry, 3)
        self._schedule_refresh_frame()

    def append_log(self, msg: str, level: str = "INFO") -> None:
        """Append a timestamped line to the right-bottom run log panel."""
        txt_w = getattr(self, "txt_run_log", None)
        if txt_w is None or not hasattr(txt_w, "appendPlainText"):
            return
        from datetime import datetime
        ts = datetime.now().strftime("%H:%M:%S")
        clean_msg = str(msg or "").strip()
        if not clean_msg:
            return
        txt_w.appendPlainText(f"[{ts}] [{level}] {clean_msg}")

    def _set_status_and_log(self, msg: str, level: str = "INFO") -> None:
        if hasattr(self, "lbl_status") and self.lbl_status is not None:
            self.lbl_status.setText(str(msg))
        self.append_log(msg, level=level)

    def on_clear_run_log(self) -> None:
        txt_w = getattr(self, "txt_run_log", None)
        if txt_w is not None and hasattr(txt_w, "clear"):
            txt_w.clear()

    def _on_layout_density_changed(self, _idx: int) -> None:
        dens = str(self.cmb_layout_density.currentData() or "STANDARD").upper()
        if dens not in ("COMPACT", "STANDARD", "RELAXED"):
            dens = "STANDARD"
        if getattr(self.config, "layout_density", "STANDARD") == dens:
            return
        self.config.layout_density = dens
        self.config.custom_view_positions.clear()
        self.config.custom_view_scales.clear()
        try:
            self.config.save_json(self.config_path)
        except Exception:
            pass
        if self.current_result and self.current_result.step_file:
            self._schedule_refresh_frame()

    def _on_hlr_mode_changed(self, _idx: int) -> None:
        mode = str(self.cmb_hlr_mode.currentData() or "EXACT").upper()
        if mode not in ("EXACT", "FAST"):
            mode = "EXACT"
        if getattr(self.config, "hlr_mode", "EXACT") == mode:
            return
        self.config.hlr_mode = mode
        try:
            self.config.save_json(self.config_path)
        except Exception:
            pass
        if self.selected_step_path and self.selected_step_path.exists():
            self._start_worker(include_dimensions=bool(self.current_result and self.current_result.has_dimensions), reuse_cache=False, force_hlr=True)

    def _on_auto_scale_toggled(self, checked: bool) -> None:
        self.config.auto_view_scale = bool(checked)
        self.config.auto_dimscale = bool(checked)
        self.config.custom_view_positions.clear()
        self.cmb_scale_mode.blockSignals(True)
        if checked:
            self.cmb_scale_mode.setCurrentIndex(0)
        elif self.cmb_scale_mode.currentIndex() == 0:
            self.cmb_scale_mode.setCurrentIndex(1)
        self.cmb_scale_mode.blockSignals(False)
        self.append_log("已切换为自动比例" if checked else f"已切换为手动比例: {self.cmb_scale_mode.currentText()}")
        if self.current_result and self.current_result.step_file:
            self._schedule_refresh_frame()

    def on_scale_combo_changed(self) -> None:
        idx = self.cmb_scale_mode.currentIndex()
        is_auto = (idx == 0 and self.cmb_scale_mode.itemData(0) == "AUTO")
        if hasattr(self, "chk_auto_scale"):
            self.chk_auto_scale.blockSignals(True)
            self.chk_auto_scale.setChecked(is_auto)
            self.chk_auto_scale.blockSignals(False)
        self.config.custom_view_positions.clear()
        self.append_log("绘图比例: 自动" if is_auto else f"绘图比例已设为 {self.cmb_scale_mode.currentText()}")
        if self.current_result and self.current_result.step_file:
            self._schedule_refresh_frame()

    def on_scale_text_edited(self) -> None:
        raw_txt = self.cmb_scale_mode.currentText() if hasattr(self.cmb_scale_mode, "currentText") else ""
        parsed = parse_custom_scale_input(raw_txt)
        if parsed is None:
            if str(raw_txt).strip() in ("", "自动", "自动比例", "AUTO", "Auto"):
                self._on_auto_scale_toggled(True)
            return
        norm_lbl, dim_s = parsed
        if hasattr(self, "chk_auto_scale"):
            self.chk_auto_scale.blockSignals(True)
            self.chk_auto_scale.setChecked(False)
            self.chk_auto_scale.blockSignals(False)
        self.config.auto_view_scale = False
        self.config.auto_dimscale = False
        self.config.scale_label = norm_lbl
        self.config.dimscale = dim_s
        self.config.custom_view_positions.clear()
        if hasattr(self.cmb_scale_mode, "setEditText"):
            self.cmb_scale_mode.blockSignals(True)
            self.cmb_scale_mode.setEditText(norm_lbl)
            self.cmb_scale_mode.blockSignals(False)
        self.append_log(f"手动输入比例生效: {norm_lbl} (DIMSCALE={dim_s:g})")
        if self.current_result and self.current_result.step_file:
            self._schedule_refresh_frame()

    @safe_gui_slot("切换自动/手动图幅")
    def _on_auto_paper_toggled(self, checked: bool) -> None:
        if hasattr(self, "chk_auto_paper") and self.chk_auto_paper.isChecked() != bool(checked):
            self.chk_auto_paper.blockSignals(True)
            self.chk_auto_paper.setChecked(bool(checked))
            self.chk_auto_paper.blockSignals(False)
        self.config.auto_recommend_paper = bool(checked)
        self.config.custom_view_positions.clear()
        self.cmb_manual_paper.setEnabled(not checked)
        if hasattr(self, "custom_paper_row"):
            d = self.cmb_manual_paper.currentData()
            is_cust = isinstance(d, tuple) and len(d) >= 1 and d[0] == "CUSTOM"
            self.custom_paper_row.setVisible((not checked) and is_cust)
        if not checked:
            self._apply_manual_paper_from_combo()
        self.config.save_json(self.config_path)
        self.update_sheet_badge()
        self.append_log("已切换为自动推荐图幅" if checked else f"已切换为手动图幅: {self.config.paper_format} ({self.config.paper_width_mm:.0f}×{self.config.paper_height_mm:.0f} mm)")
        self._schedule_refresh_frame()

    @safe_gui_slot("切换手动图幅规格")
    def _on_manual_paper_changed(self, _idx: int) -> None:
        if self.chk_auto_paper.isChecked():
            return
        self.config.custom_view_positions.clear()
        self._apply_manual_paper_from_combo()
        self.config.save_json(self.config_path)
        self.update_sheet_badge()
        self.append_log(f"手动图幅已更新: {self.config.paper_format} ({self.config.paper_width_mm:.0f}×{self.config.paper_height_mm:.0f} mm)")
        self._schedule_refresh_frame()

    def _on_apply_custom_paper_size(self) -> None:
        if self.chk_auto_paper.isChecked():
            self.chk_auto_paper.setChecked(False)
        self.config.custom_view_positions.clear()
        w = float(self.spn_paper_w.value()) if hasattr(self, "spn_paper_w") else 420.0
        h = float(self.spn_paper_h.value()) if hasattr(self, "spn_paper_h") else 297.0
        self.config.paper_format = "CUSTOM"
        self.config.dxf_template_file = ""
        self.config.paper_width_mm = w
        self.config.paper_height_mm = h
        self.config.paper_margin_left_mm = 25.0
        self.config.paper_margin_other_mm = 10.0 if max(w, h) >= 500.0 else 5.0
        self.config.save_json(self.config_path)
        self.update_sheet_badge()
        self.append_log(f"自定义图框尺寸已应用: {w:.0f}×{h:.0f} mm")
        self._schedule_refresh_frame()

    def _apply_manual_paper_from_combo(self) -> None:
        data = self.cmb_manual_paper.currentData()
        if isinstance(data, tuple) and len(data) == 2:
            fmt_code, tpl_rel = data
            if fmt_code == "CUSTOM":
                if hasattr(self, "custom_paper_row"):
                    self.custom_paper_row.setVisible(not self.chk_auto_paper.isChecked())
                w = float(self.spn_paper_w.value()) if hasattr(self, "spn_paper_w") else self.config.paper_width_mm
                h = float(self.spn_paper_h.value()) if hasattr(self, "spn_paper_h") else self.config.paper_height_mm
                self.config.paper_format = "CUSTOM"
                self.config.dxf_template_file = ""
                self.config.paper_width_mm = w
                self.config.paper_height_mm = h
                self.config.paper_margin_left_mm = 25.0
                self.config.paper_margin_other_mm = 10.0 if max(w, h) >= 500.0 else 5.0
                return
            if hasattr(self, "custom_paper_row"):
                self.custom_paper_row.setVisible(False)
            self.config.paper_format = fmt_code
            self.config.dxf_template_file = tpl_rel
            meta = parse_dxf_frame_template(tpl_rel)
            self.config.paper_width_mm = meta.paper_width_mm
            self.config.paper_height_mm = meta.paper_height_mm
            self.config.paper_margin_left_mm = meta.margin_left_mm
            self.config.paper_margin_other_mm = meta.margin_other_mm

    def _sync_ui_to_config(self, save: str = "debounce") -> None:
        self.config.projection_standard = self.cmb_proj.currentData()
        self.config.iso_view_dir = str(self.cmb_iso_dir.currentData() or "SE")
        self.config.section_aa_dir = str(self.cmb_section_dir.currentData() or "HORIZONTAL")
        self.config.section_aa_mode = str(self.cmb_section_mode.currentData() or "FULL")

        prev_aux = [v for v in self.config.enabled_views if v in ("SECTION_AA", "DETAIL_B")]
        enabled = [v for v, chk in self.view_checkboxes.items() if chk.isChecked()]
        for aux_v in prev_aux:
            if aux_v not in enabled:
                enabled.append(aux_v)
        self.config.enabled_views = enabled if enabled else ["FRONT", "TOP", "LEFT", "ISO"]

        raw_sc_txt = self.cmb_scale_mode.currentText() if hasattr(self.cmb_scale_mode, "currentText") else ""
        parsed_custom_sc = parse_custom_scale_input(raw_sc_txt)
        is_auto_chk = hasattr(self, "chk_auto_scale") and self.chk_auto_scale.isChecked()
        scale_data = self.cmb_scale_mode.currentData()
        if is_auto_chk or (parsed_custom_sc is None and scale_data == "AUTO"):
            self.config.auto_view_scale = True
            self.config.auto_dimscale = True
        elif parsed_custom_sc is not None:
            self.config.auto_view_scale = False
            self.config.auto_dimscale = False
            self.config.scale_label = parsed_custom_sc[0]
            self.config.dimscale = parsed_custom_sc[1]
        else:
            self.config.auto_view_scale = False
            self.config.auto_dimscale = False
            self.config.scale_label = str(scale_data or "1:1")
            self.config.dimscale = STANDARD_SCALES.get(self.config.scale_label, 1.0)

        self.config.generate_subpart_drawings = self.chk_gen_subparts.isChecked()
        self.config.enable_bom_balloons = self.chk_bom_balloons.isChecked()
        if hasattr(self, "cmb_dim_terminator"):
            self.config.dim_terminator_style = str(self.cmb_dim_terminator.currentData() or "ARROW").upper()
        self.config.auto_recommend_paper = self.chk_auto_paper.isChecked()
        if not self.config.auto_recommend_paper:
            self._apply_manual_paper_from_combo()
        self.config.export_pdf_on_convert = self.chk_deliv_pdf.isChecked()
        self.config.pdf_export_mode = str(self.cmb_deliv_pdf_mode.currentData() or "BOTH")
        self.config.export_png_on_convert = self.chk_deliv_png.isChecked()
        self.config.sync_block_attrs_from_fields()
        if save == "now":
            self._flush_config_save()
        elif save == "debounce":
            self._schedule_config_save()

    def _sync_config_to_ui(self) -> None:
        for v, chk in self.view_checkboxes.items():
            chk.setChecked(v in self.config.enabled_views)
        self.chk_auto_paper.blockSignals(True)
        self.chk_auto_paper.setChecked(self.config.auto_recommend_paper)
        self.chk_auto_paper.blockSignals(False)
        self.cmb_manual_paper.setEnabled(not self.config.auto_recommend_paper)
        self._sync_manual_paper_combo_selection()
        self.chk_gen_subparts.setChecked(self.config.generate_subpart_drawings)
        self.chk_bom_balloons.setChecked(self.config.enable_bom_balloons)
        self.chk_deliv_pdf.setChecked(self.config.export_pdf_on_convert)
        self.chk_deliv_png.setChecked(self.config.export_png_on_convert)
        self._sync_dim_terminator_ui()
        for chk_w, val_b in [
            (self.chk_quick_overall, self.config.dim_enable_overall),
            (self.chk_quick_steps, self.config.dim_enable_steps),
            (self.chk_quick_hole_pos, self.config.dim_enable_hole_pos),
            (self.chk_quick_hole_dia, self.config.dim_enable_hole_dia),
            (self.chk_quick_chamfer, self.config.dim_enable_chamfer),
            (self.chk_quick_radius, self.config.dim_enable_radius),
            (self.chk_quick_roughness, self.config.enable_roughness_symbols),
            (self.chk_quick_gdt, self.config.enable_gdt_annotations),
        ]:
            chk_w.blockSignals(True)
            chk_w.setChecked(val_b)
            chk_w.blockSignals(False)

    @safe_gui_slot('导入图框 DXF 模板', 'Import DXF Template')
    def on_import_dxf_template(self) -> None:
        last_tpl_dir = resolved_last_template_dir(self.config)
        start_dir = str(last_tpl_dir) if last_tpl_dir.exists() else str(FRAMES_DIR)
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("act_import_template", self.lang),
            start_dir,
            "DXF Frame Templates (*.dxf *.DXF)",
        )
        if not file_path:
            return
        src = Path(file_path)
        self.config.last_template_dir = str(src.parent)
        self.config.save_json(self.config_path)

        dst_dir = FRAMES_DIR
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / src.name
        if src.resolve() != dst.resolve():
            shutil.copyfile(src, dst)
        self.config.dxf_template_file = as_app_relative(dst)
        self.config.auto_recommend_paper = False
        self._sync_config_to_ui()
        self.on_refresh_frame_only()

    @safe_gui_slot('显示标准图框', 'Show Frame Only')
    def on_show_frame_only(self) -> None:
        self._sync_ui_to_config()
        self.config.custom_view_positions.clear()
        self._render_fast_standby_frame_in_memory()

    @safe_gui_slot('刷新图框与排版', 'Refresh Frame & Layout')
    def _schedule_config_save(self) -> None:
        self._save_debounce.schedule(True)
        if self._save_timer is not None:
            try:
                self._save_timer.stop()
                self._save_timer.start()
            except Exception:
                pass

    def _flush_config_save(self) -> None:
        if self._save_timer is not None:
            try:
                self._save_timer.stop()
            except Exception:
                pass
        self._save_debounce.cancel()
        try:
            self.config.save_global_preferences_json(self.config_path)
        except Exception:
            pass

    def _on_save_debounce_fired(self) -> None:
        if self._save_debounce.take() is None:
            return
        try:
            self.config.save_global_preferences_json(self.config_path)
        except Exception:
            pass

    def _sync_result_sheet_state_to_config(self, res: Optional[ConversionResult]) -> None:
        """Sync the worker-resolved paper format, template, dimensions, and scale back to self.config
        so subsequent locked refreshes (e.g. clicking Auto-Dimension) use the exact active sheet."""
        if res is None:
            return
        res_fmt = str(getattr(res, "paper_format", "") or "")
        res_tpl = str(getattr(res, "dxf_template_file", "") or "")
        if res_fmt:
            self.config.paper_format = res_fmt
        if res_tpl:
            self.config.dxf_template_file = res_tpl
        elif res_fmt == "CUSTOM":
            self.config.dxf_template_file = ""
        if float(getattr(res, "paper_width_mm", 0.0) or 0.0) >= 100.0:
            self.config.paper_width_mm = float(res.paper_width_mm)
        if float(getattr(res, "paper_height_mm", 0.0) or 0.0) >= 100.0:
            self.config.paper_height_mm = float(res.paper_height_mm)
        if float(getattr(res, "paper_margin_left_mm", 0.0) or 0.0) > 0.0:
            self.config.paper_margin_left_mm = float(res.paper_margin_left_mm)
        if float(getattr(res, "paper_margin_other_mm", 0.0) or 0.0) > 0.0:
            self.config.paper_margin_other_mm = float(res.paper_margin_other_mm)
        if res.scale_label:
            self.config.scale_label = res.scale_label
        res_ds = float(getattr(res, "dimscale", 0.0) or 0.0)
        if res_ds > 0.0:
            self.config.dimscale = res_ds
        elif res.scale_label and ":" in res.scale_label:
            try:
                _n, _d = res.scale_label.replace("：", ":").split(":", 1)
                _nf, _df = float(_n.strip()), float(_d.strip())
                if _nf > 0 and _df > 0:
                    self.config.dimscale = _df / _nf
            except Exception:
                pass
        self.config.sync_block_attrs_from_fields()

    def _pin_all_current_view_positions(self) -> None:
        """Snapshot every currently placed view's exact live (min_x, min_y) and scale into
        custom_view_positions / custom_view_scales so manually dragging or clicking Auto-Dimension
        NEVER causes views to auto-relayout or resize."""
        if getattr(self, "draggable_view_items", None):
            for pvn, item in self.draggable_view_items.items():
                try:
                    pos = item.pos()
                    self.config.custom_view_positions[pvn] = [round(float(pos.x()), 1), round(float(-pos.y()), 1)]
                    if getattr(item, "pv", None) is not None and float(getattr(item.pv, "view_scale", 1.0) or 1.0) > 0.0:
                        self.config.custom_view_scales[pvn] = float(item.pv.view_scale)
                except Exception:
                    pass
        if not (self.current_result and self.current_result.placed_views):
            return
        for pvn, ppv in self.current_result.placed_views.items():
            if pvn not in self.config.custom_view_positions:
                self.config.custom_view_positions[pvn] = [round(float(ppv.min_x), 1), round(float(ppv.min_y), 1)]
            if pvn not in self.config.custom_view_scales and float(getattr(ppv, "view_scale", 1.0) or 1.0) > 0.0:
                self.config.custom_view_scales[pvn] = float(ppv.view_scale)

    def _schedule_refresh_frame(
        self,
        invalidate_raw_views: Tuple[str, ...] = (),
        lock_sheet_layout: bool = False,
        preserve_dimensions: bool = False,
    ) -> None:
        self._sync_ui_to_config()
        if not (self.current_result and self.current_result.step_file):
            self._render_fast_standby_frame_in_memory()
            return
        existing = self._refresh_debounce.pending if isinstance(self._refresh_debounce.pending, dict) else {}
        merged_inv = tuple(
            dict.fromkeys(
                list((existing or {}).get("invalidate_raw_views") or ()) + list(invalidate_raw_views)
            )
        )
        inc_dims = bool(self.current_result.has_dimensions) if preserve_dimensions else False
        job = {
            "kind": "refresh",
            "include_dimensions": inc_dims,
            "reuse_cache": True,
            "force_hlr": False,
            "invalidate_raw_views": merged_inv,
            "refresh_style": "autodim" if inc_dims else "frame",
            "lock_sheet_layout": bool(lock_sheet_layout or (existing or {}).get("lock_sheet_layout", False)),
        }
        self._refresh_debounce.schedule(job)
        if self._refresh_timer is not None:
            try:
                self._refresh_timer.stop()
                self._refresh_timer.start()
            except Exception:
                pass

    def _cancel_scheduled_refresh(self) -> None:
        self._refresh_debounce.cancel()
        if self._refresh_timer is not None:
            try:
                self._refresh_timer.stop()
            except Exception:
                pass

    def _on_refresh_debounce_fired(self) -> None:
        job = self._refresh_debounce.take()
        if not job:
            return
        self._sync_ui_to_config()
        if not (self.current_result and self.current_result.step_file):
            return
        if isinstance(job, dict):
            # Preserve include_dimensions when requested (e.g. dragging elements or toggling dims in dimensioned mode)
            job["include_dimensions"] = bool(job.get("include_dimensions", False))
            self._enqueue_or_start(job)

    def _enqueue_or_start(self, job: Dict[str, Any]) -> None:
        if self._job_busy:
            w_cur = getattr(self, "worker", None)
            is_running_fn = getattr(w_cur, "isRunning", None)
            if w_cur is None or (callable(is_running_fn) and not bool(is_running_fn())):
                self._job_busy = False
        if self._job_busy:
            if job.get("kind") == "refresh" and self._pending_job and self._pending_job.get("kind") == "refresh":
                merged = dict(job)
                merged["invalidate_raw_views"] = tuple(
                    dict.fromkeys(
                        list(self._pending_job.get("invalidate_raw_views") or ())
                        + list(job.get("invalidate_raw_views") or ())
                    )
                )
                self._pending_job = merged
            else:
                self._pending_job = job
            return
        self._start_job(job)

    def _set_pipeline_buttons_enabled(self, enabled: bool) -> None:
        self.btn_project.setEnabled(enabled)
        self.btn_autodim.setEnabled(enabled)
        has_dims = bool(enabled and self.current_result and self.current_result.has_dimensions)
        if hasattr(self, "btn_clear_dims"):
            self.btn_clear_dims.setEnabled(has_dims)
        if hasattr(self, "act_clear_dims"):
            self.act_clear_dims.setEnabled(has_dims)
        if hasattr(self, "m_clear_dims"):
            self.m_clear_dims.setEnabled(has_dims)

    def _release_worker_and_start_pending(self) -> None:
        self._job_busy = False
        if getattr(self, "loading_overlay", None) is not None:
            self.loading_overlay.hide_loading()
        if hasattr(self, "progress_bar"):
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setVisible(False)
        self._set_pipeline_buttons_enabled(True)
        pending = self._pending_job
        self._pending_job = None
        if pending:
            self._start_job(pending)

    def _start_job(self, job: Dict[str, Any]) -> None:
        kind = str(job.get("kind") or "convert")
        self._sync_ui_to_config(save="never")
        self._flush_config_save()

        step_path = self.selected_step_path
        if (step_path is None or not step_path.exists()) and self.current_result and self.current_result.step_file:
            cand = Path(str(self.current_result.step_file).split("#")[0])
            if cand.exists():
                step_path = cand
        if kind != "refresh" and (step_path is None or not step_path.exists()):
            self._show_localized_msg(QMessageBox.Information, "msg_select_step_title", tr("msg_select_step_body", self.lang))
            return
        if kind == "refresh" and not (self.current_result and self.current_result.step_file):
            self._render_fast_standby_frame_in_memory()
            return

        OUTPUT_DXF_DIR.mkdir(parents=True, exist_ok=True)
        out_dxf = OUTPUT_DXF_DIR / f"{(step_path or Path('drawing')).stem}.dxf"

        self._set_pipeline_buttons_enabled(False)
        if kind in ("convert", "export_all"):
            self.progress_bar.setRange(0, 0)
            self.progress_bar.setVisible(True)
            if getattr(self, "loading_overlay", None) is not None:
                is_zh = (self.lang == "zh_CN")
                hlr_m = str(getattr(self.config, "hlr_mode", "EXACT") or "EXACT").upper()
                msg_ld = "正在读取模型并计算 2D 投影..." if is_zh else "Loading model & computing 2D HLR..."
                sub_ld = (
                    "当前为精准 HLR 模式，复杂曲面模型可切换「快速 HLR」"
                    if (is_zh and hlr_m == "EXACT")
                    else ("当前为快速 HLR 模式" if is_zh else f"Mode: {hlr_m} HLR")
                )
                self.loading_overlay.show_loading(msg_ld, sub_ld)

        reuse_cache = bool(job.get("reuse_cache", True))
        if kind == "export_all":
            cached = self.master_result or self.current_result
        elif kind == "refresh" or reuse_cache:
            cached = self.current_result
        else:
            cached = None

        worker = StepConvertWorker(
            copy.deepcopy(self.config),
            step_path or Path("."),
            out_dxf,
            include_dimensions=bool(job.get("include_dimensions", True)),
            cached_res=cached,
            force_hlr=bool(job.get("force_hlr", False)),
            mode=kind if kind in ("convert", "refresh", "export_all") else "convert",
            invalidate_raw_views=tuple(job.get("invalidate_raw_views") or ()),
            export_dir=Path(job["export_dir"]) if job.get("export_dir") else None,
            subpart_cache=dict(self._subpart_results_cache) if kind == "export_all" else None,
            refresh_style=str(job.get("refresh_style") or "frame"),
            merge_single_dxf=bool(job.get("merge_single_dxf", False)),
            lock_sheet_layout=bool(job.get("lock_sheet_layout", False)),
        )
        self._job_busy = True
        self.worker = worker
        worker.progress_signal.connect(self._on_worker_progress)
        if kind == "export_all":
            worker.finished_signal.connect(self._on_export_all_finished)
        elif kind == "refresh":
            worker.finished_signal.connect(self._on_refresh_finished)
        else:
            worker.finished_signal.connect(self._on_worker_finished)
        worker.error_signal.connect(self._on_worker_error)
        try:
            _qthread_start_or_run(worker)
        except Exception as exc:
            self._on_worker_error(str(exc))

    def on_toggle_layout_drag_lock(self, checked: Optional[bool] = None) -> None:
        if checked is None:
            checked = not self.layout_drag_locked
        self._set_layout_drag_locked(bool(checked))
        msg_key = "status_layout_locked" if self.layout_drag_locked else "status_layout_unlocked"
        self.lbl_status.setText(tr(msg_key, self.lang))

    def _fit_clear_log_button(self) -> None:
        btn = getattr(self, "btn_clear_log", None)
        if btn is None:
            return
        try:
            txt = btn.text() if hasattr(btn, "text") else ""
            if hasattr(btn, "fontMetrics"):
                w = btn.fontMetrics().horizontalAdvance(txt) + 8
                btn.setMinimumWidth(0)
                btn.setMaximumWidth(max(32, w))
            if hasattr(btn, "adjustSize"):
                btn.adjustSize()
        except Exception:
            pass

    def notify_layout_locked_drag_attempt(self, view_name: str = "") -> None:
        """Show a non-blocking tooltip & status hint when the user tries to drag a locked view."""
        import time as _t
        now = _t.monotonic()
        last = float(getattr(self, "_last_lock_hint_ts", 0.0) or 0.0)
        v_zh = f"视图（{view_name}）" if view_name else "视图"
        v_en = f"view ({view_name})" if view_name else "view"
        if self.lang == "en_US":
            msg = f"Layout is locked — cannot drag {v_en}. Uncheck 'Lock Layout' on the toolbar or right-click → 'Unlock View Drag'."
        else:
            msg = f"当前已锁定布局，无法拖动{v_zh}；请点击工具栏「锁定布局」取消勾选，或右键选择「解锁视图拖拽」"
        if hasattr(self, "lbl_status"):
            self.lbl_status.setText(msg)
        if now - last >= 0.8:
            self._last_lock_hint_ts = now
            try:
                from PySide6.QtCore import QRect
                from PySide6.QtGui import QCursor
                from PySide6.QtWidgets import QToolTip
                QToolTip.showText(QCursor.pos(), msg, self.viewport_view, QRect(), 2600)
            except Exception:
                pass

    def _set_layout_drag_locked(self, locked: bool) -> None:
        self.layout_drag_locked = bool(locked)
        if hasattr(self, "act_lock_layout") and hasattr(self.act_lock_layout, "setChecked"):
            self.act_lock_layout.blockSignals(True)
            self.act_lock_layout.setChecked(self.layout_drag_locked)
            self.act_lock_layout.blockSignals(False)
        if hasattr(self, "m_lock_layout") and hasattr(self.m_lock_layout, "setChecked"):
            self.m_lock_layout.blockSignals(True)
            self.m_lock_layout.setChecked(self.layout_drag_locked)
            self.m_lock_layout.blockSignals(False)
        for v_it in getattr(self, "draggable_view_items", {}).values():
            if hasattr(v_it, "set_movable"):
                v_it.set_movable(not self.layout_drag_locked)
        for h_it in getattr(self, "canvas_element_handles", []):
            if getattr(h_it, "element_kind", "") == "VIEW" and hasattr(h_it, "set_movable"):
                h_it.set_movable(not self.layout_drag_locked)

    def on_refresh_frame_only(self) -> None:
        self._cancel_scheduled_refresh()
        self._sync_ui_to_config()
        if self.current_result and self.current_result.step_file:
            keep_dims = bool(self.current_result.has_dimensions)
            if keep_dims:
                self._pin_all_current_view_positions()
            self._enqueue_or_start(
                {
                    "kind": "refresh",
                    "include_dimensions": keep_dims,
                    "reuse_cache": True,
                    "force_hlr": False,
                    "refresh_style": "autodim" if keep_dims else "frame",
                    "lock_sheet_layout": keep_dims or bool(self.config.custom_view_positions),
                }
            )
        else:
            self._render_fast_standby_frame_in_memory()

    @safe_gui_slot('选择三维 STEP 模型', 'Select STEP Model')
    def on_select_step_file(self) -> None:
        start_dir = self.config.last_open_stp_dir if (self.config.last_open_stp_dir and Path(self.config.last_open_stp_dir).exists()) else str(SAMPLES_DIR)
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            tr("act_open_stp", self.lang),
            start_dir,
            "STEP 3D Models (*.stp *.step *.STP *.STEP);;All Files (*.*)",
        )
        if not file_path:
            return
        self._load_and_convert_step_file(Path(file_path))

    def _load_and_convert_step_file(self, p: Path) -> None:
        self.selected_step_path = p
        self.config.last_open_stp_dir = str(p.parent)
        self.edt_step_file.setText(Path(p).name)
        if hasattr(self.edt_step_file, 'setCursorPosition'):
            self.edt_step_file.setCursorPosition(0)
        if hasattr(self.edt_step_file, "setToolTip"):
            self.edt_step_file.setToolTip(str(p))
        self.config.reset_transient_model_state()
        self._subpart_results_cache.clear()
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._update_undo_redo_actions()
        target_views = [v for v in self.config.enabled_views if v in STANDARD_VIEW_CODES] or ["FRONT", "TOP", "LEFT", "ISO"]
        self.config.enabled_views = target_views
        for vc, chk in self.view_checkboxes.items():
            chk.blockSignals(True)
            chk.setChecked(vc in target_views)
            chk.blockSignals(False)

        if "_" in p.stem:
            d_no, p_name = p.stem.split("_", 1)
            self.config.preset_drawing_no = d_no
            self.config.preset_part_name = p_name
        else:
            self.config.preset_part_name = p.stem
        self.config.sync_block_attrs_from_fields()
        self.config.save_json(self.config_path)

        self.progress_bar.setVisible(False)
        self._set_status_and_log(tr("status_step_layout_only", self.lang, name=p.name))
        self._start_worker(include_dimensions=False, reuse_cache=False)

    def on_clear_hlr_cache(self) -> None:
        clear_hlr_cache()
        clear_loaded_model_cache()
        self.lbl_status.setText(tr("status_cache_cleared", self.lang))

    @safe_gui_slot('重置视图位置', 'Reset View Positions')
    def on_reset_view_positions(self) -> None:
        """Auto-layout ONLY the orthographic/ISO views on the current sheet without altering
        Technical Requirements, General Roughness, Title Block, or paper format."""
        self.push_undo_snapshot("Reset Layout")
        self.config.custom_view_positions.clear()
        self.config.custom_view_scales.clear()
        if (
            self.current_result
            and self.current_result.step_file
            and self.current_result.raw_views
            and all(v in self.current_result.raw_views for v in self.config.enabled_views)
        ):
            self._cancel_scheduled_refresh()
            self._sync_ui_to_config()
            # Keep current sheet format & scale locked while re-arranging ONLY views
            saved_auto_paper = bool(self.config.auto_recommend_paper)
            saved_auto_scale = bool(self.config.auto_view_scale)
            try:
                self.config.auto_recommend_paper = False
                self.config.auto_view_scale = False
                pipeline = StepToDxfPipeline(self.config)
                new_res = pipeline.refresh_frame_and_layout(
                    prev_result=self.current_result,
                    include_dimensions=bool(self.current_result.has_dimensions),
                )
                self.current_result = new_res
                self._refresh_sidebar_lists()
                self._render_result_to_scene(new_res)
                self.lbl_status.setText(tr("status_layout_ready", self.lang))
            finally:
                self.config.auto_recommend_paper = saved_auto_paper
                self.config.auto_view_scale = saved_auto_scale
        elif self.selected_step_path and self.selected_step_path.exists():
            self.on_project_views_for_layout()
        else:
            self._render_fast_standby_frame_in_memory()

    @safe_gui_slot('生成视图布局', 'Generate View Layout')
    def on_project_views_for_layout(self) -> None:
        reuse = (
            self.current_result is not None
            and self.current_result.step_file == str(self.selected_step_path)
        )
        self._start_worker(include_dimensions=False, reuse_cache=reuse)

    @safe_gui_slot('生成自动标注', 'Generate Auto Dimensions')
    def on_finalize_auto_dimensions(self) -> None:
        self._cancel_scheduled_refresh()
        if (
            self.current_result is not None
            and bool(self.current_result.step_file)
            and bool(self.current_result.raw_views)
        ):
            # 生成标注前先锁定当前画布上所有视图坐标、缩放与图幅比例，避免破坏用户手动调整的布局
            self._sync_result_sheet_state_to_config(self.current_result)
            self._pin_all_current_view_positions()
            self._sync_ui_to_config()
            self._enqueue_or_start(
                {
                    "kind": "refresh",
                    "include_dimensions": True,
                    "reuse_cache": True,
                    "force_hlr": False,
                    "refresh_style": "autodim",
                    "lock_sheet_layout": True,
                }
            )
            return

        self._start_worker(
            include_dimensions=True,
            reuse_cache=True,
            lock_sheet_layout=bool(self.config.custom_view_positions),
        )

    @safe_gui_slot('清除标注', 'Clear Dimensions')
    def on_clear_dimensions(self) -> None:
        if not (self.current_result and self.current_result.step_file and self.current_result.has_dimensions):
            self.lbl_status.setText(tr("status_nothing_to_clear", self.lang))
            return
        self._cancel_scheduled_refresh()
        # 清除标注时同样保持当前手动视图布置不变
        self._pin_all_current_view_positions()
        self._sync_ui_to_config()
        self._enqueue_or_start(
            {
                "kind": "refresh",
                "include_dimensions": False,
                "reuse_cache": True,
                "force_hlr": False,
                "refresh_style": "clear_dims",
                "lock_sheet_layout": True,
            }
        )

    def _start_worker(
        self,
        include_dimensions: bool,
        reuse_cache: bool,
        force_hlr: bool = False,
        lock_sheet_layout: bool = False,
    ) -> None:
        if not self.selected_step_path or not self.selected_step_path.exists():
            self._show_localized_msg(QMessageBox.Information, "msg_select_step_title", tr("msg_select_step_body", self.lang))
            return
        self._cancel_scheduled_refresh()
        self._enqueue_or_start(
            {
                "kind": "convert",
                "include_dimensions": include_dimensions,
                "reuse_cache": reuse_cache,
                "force_hlr": force_hlr,
                "lock_sheet_layout": bool(lock_sheet_layout),
            }
        )

    def _localize_progress_detail(self, detail: str) -> str:
        s = str(detail or "")
        if self.lang != "zh_CN":
            return s
        repls = (
            ("Reading STEP model:", "正在读取 STEP 模型:"),
            ("Extracting 3D features & BOM", "正在识别三维特征与 BOM"),
            ("Computing 2D HLR projections & layout", "正在计算 2D 工程图投影与布局"),
            ("Generating dimensions", "正在生成工程图尺寸标注"),
            ("Writing DXF", "正在生成 DXF 图纸"),
            ("Completed:", "已完成:"),
        )
        for en_p, zh_p in repls:
            if en_p in s:
                s = s.replace(en_p, zh_p)
        return s

    def _on_worker_progress(self, evt: ProgressEvent) -> None:
        self.progress_bar.setVisible(True)
        pct = int(round(evt.overall_percent))
        if pct >= 100:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
        detail_loc = self._localize_progress_detail(evt.detail)
        self.lbl_status.setText(f"[{pct}%] {detail_loc}")
        if getattr(self, "loading_overlay", None) is not None and self.loading_overlay.isVisible():
            self.loading_overlay._lbl_msg.setText(f"{detail_loc} ({pct}%)")

    @safe_gui_slot('打开内置案例库', 'Open Built-in Sample Browser')
    def on_open_sample_browser(self) -> None:
        from gui.sample_browser_dialog import SampleBrowserDialog

        dlg = SampleBrowserDialog(SAMPLES_DIR, lang=self.lang, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected_path is not None and dlg.selected_path.exists():
            self._load_and_convert_step_file(dlg.selected_path)

    def _on_delivery_cfg_changed(self) -> None:
        self.config.export_pdf_on_convert = self.chk_deliv_pdf.isChecked()
        self.config.pdf_export_mode = str(self.cmb_deliv_pdf_mode.currentData() or "BOTH")
        self.config.export_png_on_convert = self.chk_deliv_png.isChecked()
        try:
            self.config.save_json(self.config_path)
        except Exception:
            pass

    @safe_gui_slot('打开批量出图弹窗', 'Open Batch Convert Dialog')
    def on_batch_convert_folder(self) -> None:
        self._sync_ui_to_config()
        dlg = BatchConvertDialog(self.config, self.config_path, parent=self)
        dlg.exec()
        self._sync_config_to_ui()

    def _sync_sheet_list_from_combo(self) -> None:
        if not hasattr(self, "list_sheets"):
            return
        self.list_sheets.clear()
        curr_idx = self.cmb_active_sheet.currentIndex()
        for i in range(self.cmb_active_sheet.count()):
            lbl = self.cmb_active_sheet.itemText(i) if hasattr(self.cmb_active_sheet, 'itemText') else str(i)
            key_id = self.cmb_active_sheet.itemData(i)
            it = QListWidgetItem(lbl)
            if hasattr(it, "setData") and hasattr(Qt, "UserRole"):
                it.setData(Qt.UserRole, (i, key_id))
            self.list_sheets.addItem(it)
            if i == curr_idx and hasattr(it, "setSelected"):
                it.setSelected(True)

    def on_sheet_list_item_clicked(self, item) -> None:
        if item is None:
            return
        role_val = item.data(Qt.UserRole) if hasattr(item, "data") else None
        if isinstance(role_val, tuple) and len(role_val) == 2:
            cmb_idx, _key_id = role_val
            self.cmb_active_sheet.setCurrentIndex(int(cmb_idx))

    @safe_gui_slot('新增自定义附图', 'Add Custom Drawing Sheet')
    def on_add_custom_sheet(self) -> None:
        base_res = self.master_result or self.current_result
        if base_res is None:
            return
        self._sheet_configs[self._active_sheet_key] = copy.deepcopy(self.config)
        self._custom_sheet_counter += 1
        sheet_no = self._custom_sheet_counter
        new_key = 2000 + sheet_no

        new_cfg = copy.deepcopy(self.config)
        new_cfg.enabled_views = ["FRONT", "TOP"]
        new_cfg.custom_view_positions.clear()
        new_cfg.manual_annotations.clear()

        if base_res.step_file:
            pipeline = StepToDxfPipeline(new_cfg)
            new_res = copy.copy(base_res)
            new_model = copy.copy(base_res.model)
            new_model.drawing_no = f"{base_res.model.drawing_no}-S{sheet_no:02d}"
            new_model.part_name = f"{base_res.model.part_name} (附图{sheet_no:02d})"
            new_res.model = new_model
            new_res.dxf_file = str(Path(base_res.dxf_file).with_name(f"{new_model.drawing_no}_{base_res.model.part_name}.dxf"))
            new_res = pipeline.refresh_frame_and_layout(new_res, include_dimensions=base_res.has_dimensions)
        else:
            new_res = copy.copy(base_res)

        self._subpart_results_cache[new_key] = new_res
        self._sheet_configs[new_key] = new_cfg
        lbl = f"附图 {sheet_no:02d} · {new_res.model.drawing_no} ({new_res.scale_label})"
        self.cmb_active_sheet.addItem(lbl, new_key)
        self.cmb_active_sheet.setCurrentIndex(self.cmb_active_sheet.count() - 1)
        self._sync_sheet_list_from_combo()
        self.lbl_status.setText(tr("status_added_sheet", self.lang, lbl=lbl))

    @safe_gui_slot('删除当前自定义附图', 'Delete Custom Drawing Sheet')
    def on_delete_current_sheet(self) -> None:
        idx = self.cmb_active_sheet.currentIndex()
        if idx <= 0:
            self.lbl_status.setText(tr("status_cannot_del_main", self.lang))
            return
        key_id = int(self.cmb_active_sheet.itemData(idx) or 0)
        if key_id < 2000:
            self.lbl_status.setText(tr("status_cannot_del_part", self.lang))
            return
        self._subpart_results_cache.pop(key_id, None)
        self._sheet_configs.pop(key_id, None)
        self.cmb_active_sheet.removeItem(idx)
        self.cmb_active_sheet.setCurrentIndex(0)
        self._sync_sheet_list_from_combo()
        self.lbl_status.setText(tr("status_deleted_sheet", self.lang))

    def _populate_sheet_switcher(self, master: ConversionResult) -> None:
        self.cmb_active_sheet.blockSignals(True)
        self.cmb_active_sheet.clear()
        self._subpart_results_cache.clear()
        self._sheet_configs.clear()
        self._custom_sheet_counter = 1
        self._active_sheet_key = 0
        self._sheet_configs[0] = copy.deepcopy(self.config)

        if master.model.is_assembly:
            self.cmb_active_sheet.addItem(
                f"{master.model.drawing_no} {master.model.part_name} ({master.scale_label})",
                0,
            )
            for idx_p, p_res in enumerate(master.part_drawings, start=1):
                key_id = p_res.model.solid_index if p_res.model.solid_index > 0 else (1000 + idx_p)
                self._subpart_results_cache[key_id] = p_res
                if p_res.model.solid_index == 0:
                    self.cmb_active_sheet.addItem(
                        f"02 · {p_res.model.drawing_no} {p_res.model.part_name} ({p_res.scale_label})",
                        key_id,
                    )
            for part_spec in master.model.bom_items:
                self.cmb_active_sheet.addItem(
                    f"{part_spec.code} {part_spec.name}",
                    part_spec.seq,
                )
        else:
            self.cmb_active_sheet.addItem(
                f"{master.model.drawing_no} {master.model.part_name} ({master.scale_label})",
                0,
            )
            for idx_p, p_res in enumerate(master.part_drawings, start=1):
                key_id = 1000 + idx_p
                self._subpart_results_cache[key_id] = p_res
                self.cmb_active_sheet.addItem(
                    f"{idx_p + 1:02d} · {p_res.model.drawing_no} {p_res.model.part_name} ({p_res.scale_label})",
                    key_id,
                )
        self.cmb_active_sheet.setCurrentIndex(0)
        self.cmb_active_sheet.blockSignals(False)
        self._sync_sheet_list_from_combo()
        self._refresh_sidebar_lists()

    @safe_gui_slot('切换当前图纸/零件图', 'Switch Active Sheet')
    def on_active_sheet_changed(self, idx: int) -> None:
        if not self.master_result or idx < 0:
            return
        self._sheet_configs[self._active_sheet_key] = copy.deepcopy(self.config)
        part_seq = int(self.cmb_active_sheet.itemData(idx) or 0)
        self._active_sheet_key = part_seq
        if part_seq in self._sheet_configs:
            saved_cfg = self._sheet_configs[part_seq]
            self.config.enabled_views = list(saved_cfg.enabled_views)
            self.config.custom_view_positions = copy.deepcopy(saved_cfg.custom_view_positions)
            self.config.manual_annotations = copy.deepcopy(saved_cfg.manual_annotations)
            self._sync_config_to_ui()

        if part_seq == 0:
            self.current_result = self.master_result
        elif part_seq in self._subpart_results_cache:
            self.current_result = self._subpart_results_cache[part_seq]
        elif self.master_result.model.is_assembly:
            self._sync_ui_to_config()
            pipeline = StepToDxfPipeline(self.config)
            sub_res = pipeline.convert_single_subpart(
                assembly_model=self.master_result.model,
                part_seq=part_seq,
            )
            self._subpart_results_cache[part_seq] = sub_res
            self.current_result = sub_res
        self._sync_sheet_list_from_combo()

        if self.current_result:
            self._sync_result_sheet_state_to_config(self.current_result)
            self.config.preset_drawing_no = self.current_result.model.drawing_no
            self.config.preset_part_name = self.current_result.model.part_name
            self.config.sync_block_attrs_from_fields()
            self._sync_manual_paper_combo_selection()
            self.update_sheet_badge()
            self._render_result_to_scene(
                self.current_result,
                fit=True,
                interactive_drag=(bool(self.current_result.placed_views) and not self.current_result.has_dimensions),
            )
            if self.current_result.model and self.current_result.model.shape is not None:
                if hasattr(self, "center_tabs") and self.center_tabs.currentIndex() == 1:
                    self.occ_3d_widget.load_loaded_step_model(self.current_result.model, step_path=self.current_result.step_file)
                    if 0 < part_seq < 1000 and hasattr(self.occ_3d_widget, "_select_keys"):
                        self.occ_3d_widget._select_keys([f"PART_{part_seq}"], fit=True, source="view")
                elif hasattr(self.occ_3d_widget, "queue_loaded_step_model"):
                    self.occ_3d_widget.queue_loaded_step_model(self.current_result.model, step_path=self.current_result.step_file)
            self.lbl_status.setText(
                tr(
                    "status_done",
                    self.lang,
                    name=Path(self.current_result.dxf_file).name,
                    scale=self.current_result.scale_label,
                    vis=self.current_result.stats["visible_lines"],
                    hid=self.current_result.stats["hidden_lines"],
                    dims=self.current_result.stats["dimensions"],
                    ms=self.current_result.elapsed_ms,
                    cache="HIT" if self.current_result.hlr_cache_hit else "NEW",
                )
            )

    def _on_refresh_finished(self, res: ConversionResult) -> None:
        style = getattr(self.worker, "refresh_style", "frame") if self.worker is not None else "frame"
        self.current_result = res
        if (not hasattr(self, "cmb_active_sheet")) or self.cmb_active_sheet.currentIndex() <= 0:
            self.master_result = res
        self._sync_result_sheet_state_to_config(res)
        self._sync_manual_paper_combo_selection()
        self.update_sheet_badge()
        self.progress_bar.setVisible(False)
        if style == "autodim":
            # 生成标注后自动开启布局锁定，防止平移画布时误拖视图
            self._set_layout_drag_locked(True)
            self._render_result_to_scene(res, fit=False, interactive_drag=False)
            self.lbl_status.setText(
                tr(
                    "status_done",
                    self.lang,
                    name=Path(res.dxf_file).name,
                    scale=self.config.scale_label,
                    vis=res.stats["visible_lines"],
                    hid=res.stats["hidden_lines"],
                    dims=res.stats["dimensions"],
                    ms=res.elapsed_ms,
                    cache="HIT",
                )
            )
        else:
            interactive = not res.has_dimensions
            if style == "clear_dims":
                self._set_layout_drag_locked(False)
            self._render_result_to_scene(res, fit=True, interactive_drag=interactive)
            if style == "clear_dims":
                self.lbl_status.setText(tr("status_dims_cleared", self.lang))
            else:
                self.lbl_status.setText(tr("status_layout_ready", self.lang))
        self._release_worker_and_start_pending()

    def _on_export_all_finished(self, outcome: Any) -> None:
        files = list(outcome.get("files") or [])
        master = outcome.get("master")
        cache = outcome.get("subpart_cache") or {}
        out_dir = Path(outcome.get("out_dir") or ".")
        if master is not None:
            self.master_result = master
            if (not hasattr(self, "cmb_active_sheet")) or self.cmb_active_sheet.currentIndex() <= 0 or self.current_result is None:
                self.current_result = master
                self._populate_sheet_switcher(master)
        self._subpart_results_cache.update(cache)
        self.progress_bar.setVisible(False)
        open_directory_in_os(out_dir)
        summary_msg = tr("status_exported_all", self.lang, count=len(files), path=out_dir)
        self.lbl_status.setText(summary_msg)
        self._set_status_and_log(summary_msg, level="SUCCESS")
        self._release_worker_and_start_pending()

    def _on_center_tab_changed(self, idx: int) -> None:
        if idx == 1 and hasattr(self, "occ_3d_widget") and hasattr(self.occ_3d_widget, "flush_pending_model"):
            try:
                self.occ_3d_widget.flush_pending_model()
            except Exception as exc_3d:
                self._set_status_and_log(f"3D 预览更新警告: {exc_3d}", level="WARNING")

    def _on_worker_finished(self, res: ConversionResult) -> None:
        try:
            self.master_result = res
            self.current_result = res
            self._sync_result_sheet_state_to_config(res)
            self._populate_sheet_switcher(res)
            self._sync_manual_paper_combo_selection()
            self.update_sheet_badge()
            self.progress_bar.setValue(100)
            self.progress_bar.setVisible(False)

            interactive = not res.has_dimensions
            self._set_layout_drag_locked(bool(res.has_dimensions))
            self._render_result_to_scene(res, fit=True, interactive_drag=interactive)
            if res.model and res.model.shape is not None:
                try:
                    if hasattr(self, "center_tabs") and self.center_tabs.currentIndex() == 1:
                        self.occ_3d_widget.load_loaded_step_model(res.model, step_path=res.step_file)
                    elif hasattr(self.occ_3d_widget, "queue_loaded_step_model"):
                        self.occ_3d_widget.queue_loaded_step_model(res.model, step_path=res.step_file)
                    else:
                        self.occ_3d_widget.load_loaded_step_model(res.model, step_path=res.step_file)
                except Exception as exc_3d:
                    self._set_status_and_log(f"3D 预览更新警告: {exc_3d}", level="WARNING")

            cache_lbl = "HIT" if res.hlr_cache_hit else "NEW"

            if interactive:
                self.lbl_status.setText(tr("status_layout_ready", self.lang))
            else:
                self.lbl_status.setText(
                    tr(
                        "status_done",
                        self.lang,
                        name=Path(res.dxf_file).name,
                        scale=self.config.scale_label,
                        vis=res.stats["visible_lines"],
                        hid=res.stats["hidden_lines"],
                        dims=self.current_result.stats["dimensions"],
                        ms=res.elapsed_ms,
                        cache=cache_lbl,
                    )
                )
        finally:
            self._release_worker_and_start_pending()

    def _on_worker_error(self, err_msg: str) -> None:
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        self._set_status_and_log(f"{tr('msg_error_title', self.lang)}: {err_msg}", level="ERROR")
        self._show_localized_msg(QMessageBox.Critical, "msg_error_title", err_msg)
        self._release_worker_and_start_pending()

    def on_view_item_dragged(self, moved_item: DraggableViewRectItem) -> None:
        self._pin_all_current_view_positions()
        vn = moved_item.view_name
        pos = moved_item.pos()
        raw_x = float(pos.x())
        raw_y = float(-pos.y())
        vw = moved_item.pv.max_x - moved_item.pv.min_x
        vh = moved_item.pv.max_y - moved_item.pv.min_y
        snapped_x, snapped_y, did_snap = self._compute_ortho_snap_and_guides(vn, raw_x, raw_y, vw, vh)
        new_min_x = round(snapped_x, 1)
        new_min_y = round(snapped_y, 1)
        if did_snap:
            moved_item._syncing_peer = True
            moved_item.setPos(new_min_x, -new_min_y)
            moved_item._syncing_peer = False
        self.config.custom_view_positions[vn] = [new_min_x, new_min_y]

        if self.config.ortho_lock_drag and vn != "ISO":
            if vn == "FRONT":
                for peer_vn in ("TOP", "BOTTOM"):
                    if peer_vn in self.draggable_view_items:
                        peer = self.draggable_view_items[peer_vn]
                        peer._syncing_peer = True
                        peer.setPos(new_min_x, peer.pos().y())
                        peer._syncing_peer = False
                        self.config.custom_view_positions[peer_vn] = [new_min_x, round(float(-peer.pos().y()), 1)]
                for peer_vn in ("LEFT", "RIGHT"):
                    if peer_vn in self.draggable_view_items:
                        peer = self.draggable_view_items[peer_vn]
                        peer._syncing_peer = True
                        peer.setPos(peer.pos().x(), -new_min_y)
                        peer._syncing_peer = False
                        self.config.custom_view_positions[peer_vn] = [round(float(peer.pos().x()), 1), new_min_y]
            elif vn in ("TOP", "BOTTOM") and "FRONT" in self.draggable_view_items:
                front = self.draggable_view_items["FRONT"]
                front._syncing_peer = True
                front.setPos(new_min_x, front.pos().y())
                front._syncing_peer = False
                self.config.custom_view_positions["FRONT"] = [new_min_x, round(float(-front.pos().y()), 1)]
            elif vn in ("LEFT", "RIGHT") and "FRONT" in self.draggable_view_items:
                front = self.draggable_view_items["FRONT"]
                front._syncing_peer = True
                front.setPos(front.pos().x(), -new_min_y)
                front._syncing_peer = False
                self.config.custom_view_positions["FRONT"] = [round(float(front.pos().x()), 1), new_min_y]

        self._check_all_view_collisions()
        snap_tag = tr("status_snap_tag", self.lang) if did_snap else ""
        self.lbl_status.setText(tr("status_view_drag_live", self.lang, vn=vn, x=new_min_x, y=new_min_y, snap=snap_tag))

    def _check_all_view_collisions(self) -> None:
        if not self.current_result:
            return
        forbidden = self.current_result.forbidden_zones
        S = self.config.dimscale if self.config.dimscale > 0 else 1.0
        ml = self.config.paper_margin_left_mm * S
        mc = self.config.paper_margin_other_mm * S
        sw = self.current_result.sheet_width_mm
        sh = self.current_result.sheet_height_mm
        ix0, iy0, ix1, iy1 = ml, mc, sw - mc, sh - mc

        bboxes = {vn: item.current_paper_bbox() for vn, item in self.draggable_view_items.items()}
        for vn, item in self.draggable_view_items.items():
            b = bboxes[vn]
            coll = (b[0] < ix0 + 2.0) or (b[1] < iy0 + 2.0) or (b[2] > ix1 - 2.0) or (b[3] > iy1 - 2.0)
            if not coll:
                for fz in forbidden:
                    if _rects_collide(b, fz, pad=2.0):
                        coll = True
                        break
            if not coll:
                for other_vn, ob in bboxes.items():
                    if other_vn != vn and _rects_collide(b, ob, pad=4.0):
                        coll = True
                        break
            item.update_border_style(colliding=coll)

    def _on_cad_standard_changed(self) -> None:
        std_code = str(self.cmb_cad_std.currentData() or "GB")
        self.config.apply_drawing_standard(std_code)
        self.cmb_proj.blockSignals(True)
        self.cmb_proj.setCurrentIndex(0 if self.config.projection_standard == "FIRST_ANGLE" else 1)
        self.cmb_proj.blockSignals(False)
        self._schedule_refresh_frame()

    @safe_gui_slot('强制重算消隐 (HLR)', 'Force Recalculate HLR')
    def on_force_recalculate_hlr(self) -> None:
        if not self.selected_step_path or not self.selected_step_path.exists():
            self._show_localized_msg(QMessageBox.Information, "msg_select_step_title", tr("msg_select_step_body", self.lang))
            return
        self._start_worker(include_dimensions=False, reuse_cache=False, force_hlr=True)

    def _current_workspace_config_dir(self) -> Path:
        if self.current_result and self.current_result.workspace_dir:
            return Path(self.current_result.workspace_dir) / "config"
        stem = self.selected_step_path.stem if self.selected_step_path else "default"
        d = resolve_projects_root(self.config.projects_root_dir) / stem / "config"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @safe_gui_slot('打开材料明细表编辑', 'Open BOM Editor')
    def on_open_bom_dialog(self) -> None:
        self._sync_ui_to_config()
        bom_items = self.current_result.model.bom_items if (self.current_result and self.current_result.model) else []
        bom_json = str(self._current_workspace_config_dir() / "bom_items.json")
        dlg = BomCustomizeDialog(self.config, bom_items, workspace_bom_json=bom_json, parent=self)
        if dlg.exec() == BomCustomizeDialog.Accepted:
            dlg.apply_to_config()
            self.on_refresh_frame_only()

    @safe_gui_slot('导入材料明细表 JSON', 'Import BOM JSON')
    def on_import_bom_json_quick(self) -> None:
        import json
        start_dir = str(self._current_workspace_config_dir())
        fp, _ = QFileDialog.getOpenFileName(self, tr("act_import_bom_json", self.lang), start_dir, "BOM JSON (*.json)")
        if not fp:
            return
        raw = json.loads(Path(fp).read_text(encoding="utf-8"))
        items = raw.get("items", raw) if isinstance(raw, dict) else raw
        if isinstance(items, list):
            self.config.custom_bom_rows = items
            self.config.custom_bom_json_path = str(fp)
            self.on_refresh_frame_only()

    @safe_gui_slot('导出彩色 PDF', 'Export Color PDF')
    def on_export_pdf_color(self) -> None:
        _export_ctrl.export_single_pdf(self, color_mode="COLOR")

    @safe_gui_slot('导出黑白打印 PDF', 'Export B&W PDF')
    def on_export_pdf_bw(self) -> None:
        _export_ctrl.export_single_pdf(self, color_mode="MONOCHROME")

    @safe_gui_slot('导出全部 PDF（合并）', 'Export All PDF (Merged)')
    def on_export_all_pdf(self, target_pdf: Optional[str | Path] = None, color_mode: str = "COLOR") -> Optional[Path]:
        return _export_ctrl.export_all_pdf(self, target_pdf=target_pdf, color_mode=color_mode)

    def _export_pdf_common(self, color_mode: str = "COLOR") -> None:
        _export_ctrl.export_single_pdf(self, color_mode=color_mode)

    @safe_gui_slot('打开图框与标题栏设置', 'Open Frame & Title Block Dialog')
    def on_open_frame_dialog(self) -> None:
        self._sync_ui_to_config()
        dlg = FrameTemplateAndBlockDialog(self.config, self)
        if dlg.exec() == FrameTemplateAndBlockDialog.Accepted:
            dlg.apply_to_config()
            self._sync_config_to_ui()
            self.on_refresh_frame_only()

    @safe_gui_slot('打开标注与符号设置', 'Open Dimension & Symbol Settings')
    def on_open_dim_dialog(self) -> None:
        self._sync_ui_to_config()
        dlg = DimensionSettingsDialog(self.config, self)
        if dlg.exec() == DimensionSettingsDialog.Accepted:
            dlg.apply_to_config()
            self._sync_config_to_ui()
            if self.current_result and self.current_result.step_file:
                self.on_refresh_frame_only()
            else:
                self._render_fast_standby_frame_in_memory()


    @safe_gui_slot('打开图层设置', 'Open Layer Configuration')
    def on_open_layer_dialog(self) -> None:
        self._sync_ui_to_config()
        dlg = LayerConfigDialog(self.config, self)
        if dlg.exec() == LayerConfigDialog.Accepted:
            dlg.apply_to_config()
            self._sync_config_to_ui()
            if self.current_result is not None:
                self._render_result_to_scene(
                    self.current_result,
                    fit=False,
                    interactive_drag=(bool(self.current_result.placed_views) and not self.current_result.has_dimensions),
                )

    @safe_gui_slot('保存默认配置', 'Save Default Config')
    def on_save_config(self) -> None:
        self._sync_ui_to_config()
        self.config.save_json(self.config_path)
        self._show_localized_msg(QMessageBox.Information, "msg_save_cfg_title", tr("msg_save_cfg_body", self.lang))

    def on_fit_view(self) -> None:
        if self.center_tabs.currentIndex() == 1:
            self.occ_3d_widget._set_standard_view("fit")
        elif self.current_result is not None:
            self.viewport_view.fit_drawing(self.current_result.sheet_width_mm, self.current_result.sheet_height_mm)

    @safe_gui_slot('打开当前项目目录', 'Open Current Project Directory')
    def on_open_project_dir(self) -> Path:
        target_dir = PROJECTS_DIR
        if self.master_result and self.master_result.workspace_dir and Path(self.master_result.workspace_dir).exists():
            target_dir = Path(self.master_result.workspace_dir)
        elif self.current_result and self.current_result.workspace_dir and Path(self.current_result.workspace_dir).exists():
            target_dir = Path(self.current_result.workspace_dir)
        elif self.selected_step_path:
            cand = resolve_projects_root(self.config.projects_root_dir) / self.selected_step_path.stem
            if cand.exists():
                target_dir = cand
            elif self.selected_step_path.parent.exists():
                target_dir = self.selected_step_path.parent
        target_dir.mkdir(parents=True, exist_ok=True)
        open_directory_in_os(target_dir)
        self.lbl_status.setText(tr("status_opened_proj_dir", self.lang, path=target_dir))
        return target_dir

    @safe_gui_slot('导出所有 DXF 图纸 (含装配与全部零件)', 'Export All DXF Drawings (Assembly & All Parts)')
    def on_export_all_dxf(self, target_dir: Optional[str | Path] = None, merge_single_dxf: Optional[bool] = None) -> List[Path]:
        return _export_ctrl.export_all_dxf(self, target_dir=target_dir, merge_single_dxf=merge_single_dxf, open_dir_fn=open_directory_in_os)

    def on_export_dxf(self) -> None:
        _export_ctrl.export_single_dxf(self, parse_scale_fn=parse_custom_scale_input)

    @safe_gui_slot('导出 PNG 预览图', 'Export PNG Preview')
    def on_export_png(self) -> None:
        _export_ctrl.export_preview_png(self)

    def _add_scaled_text_to_scene(
        self,
        scene: QGraphicsScene,
        txt: str,
        px: float,
        py: float,
        h: float,
        wf: float,
        rot: float,
        halign: str,
        color: QColor,
        parent_item: Optional[QGraphicsItem] = None,
    ) -> None:
        font = self._get_scene_qfont()
        t_item = scene.addSimpleText(txt, font)
        if parent_item is not None:
            t_item.setParentItem(parent_item)
        t_item.setBrush(QBrush(color))
        br = t_item.boundingRect()
        if br.height() > 1e-3 and br.width() > 1e-3:
            sy = (h * 1.72) / br.height()
            sx = sy * wf
            w_scaled = br.width() * sx
            h_scaled = br.height() * sy
            dx_local = -0.5 * w_scaled if halign == "CENTER" else (-w_scaled if halign == "RIGHT" else 0.0)
            dy_local = -0.5 * h_scaled

            tr_mat = QTransform()
            tr_mat.translate(px, py)
            if abs(rot) > 0.1:
                tr_mat.rotate(-rot)
            tr_mat.translate(dx_local, dy_local)
            tr_mat.scale(sx, sy)
            t_item.setTransform(tr_mat)

    def _make_layer_pen(self, lyr_name: str) -> Tuple[Optional[QPen], QColor]:
        spec = self.config.layers.get(lyr_name)
        if spec and not spec.visible:
            return None, QColor("#0f172a")
        raw_hex = spec.hex_color if spec else "#1e3a5f"
        if raw_hex in ("#000000", "#0f172a"):
            raw_hex = "#1e3a5f" if lyr_name == "VISIBLE" else "#334155"
        color = QColor(raw_hex)
        lw_px = 1.15 if lyr_name == "VISIBLE" else (0.95 if lyr_name == "BORDER_TITLE" else (0.65 if lyr_name == "SECTION_HATCH" else 0.80))
        pen = QPen(color, lw_px)
        pen.setCosmetic(True)
        if spec and spec.linetype in ("DASHED", "DASHED2"):
            pen.setStyle(Qt.DashLine)
        elif spec and spec.linetype in ("CENTER", "CENTER2"):
            pen.setStyle(Qt.DashDotLine)
        return pen, color

    def _draw_entities_batched(
        self,
        scene: QGraphicsScene,
        entities: List[Dict],
        parent_item: Optional[QGraphicsItem] = None,
        allowed_layers: Optional[set] = None,
    ) -> None:
        layer_paths: Dict[str, QPainterPath] = {}
        layer_pens: Dict[str, Tuple[QPen, QColor]] = {}

        for e in entities:
            lyr_name = e.get("layer", "VISIBLE")
            if allowed_layers is not None and lyr_name not in allowed_layers:
                continue
            if lyr_name not in layer_pens:
                pen_obj, col_obj = self._make_layer_pen(lyr_name)
                if pen_obj is None:
                    continue
                layer_pens[lyr_name] = (pen_obj, col_obj)
            pen, color = layer_pens[lyr_name]

            kind = e["kind"]
            if kind == "LINE":
                path = layer_paths.get(lyr_name)
                if path is None:
                    path = QPainterPath()
                    layer_paths[lyr_name] = path
                path.moveTo(e["start"]["x"], -e["start"]["y"])
                path.lineTo(e["end"]["x"], -e["end"]["y"])
            elif kind == "CIRCLE":
                path = layer_paths.get(lyr_name)
                if path is None:
                    path = QPainterPath()
                    layer_paths[lyr_name] = path
                cx, cy, r = e["center"]["x"], -e["center"]["y"], e["radius"]
                if hasattr(path, "addEllipse"):
                    path.addEllipse(QRectF(cx - r, cy - r, 2.0 * r, 2.0 * r))
                else:
                    rect = QRectF(cx - r, cy - r, 2.0 * r, 2.0 * r)
                    path.arcMoveTo(rect, 0.0)
                    path.arcTo(rect, 0.0, 360.0)
            elif kind == "ARC":
                path = layer_paths.get(lyr_name)
                if path is None:
                    path = QPainterPath()
                    layer_paths[lyr_name] = path
                cx, cy, r = e["center"]["x"], -e["center"]["y"], e["radius"]
                a0 = e["startAngleDeg"]
                a1 = e["endAngleDeg"]
                span = a1 - a0
                if span < 0:
                    span += 360.0
                rect = QRectF(cx - r, cy - r, 2.0 * r, 2.0 * r)
                path.arcMoveTo(rect, a0)
                path.arcTo(rect, a0, span)
            else:
                self._draw_single_entity(scene, e, parent_item=parent_item)

        for lyr_name, path in layer_paths.items():
            pen, _color = layer_pens[lyr_name]
            it = scene.addPath(path, pen)
            if parent_item is not None:
                it.setParentItem(parent_item)

    def _render_result_to_scene(
        self,
        res: ConversionResult,
        fit: bool = False,
        interactive_drag: bool = False,
    ) -> None:
        if hasattr(self.viewport_view, "setUpdatesEnabled"):
            self.viewport_view.setUpdatesEnabled(False)
        try:
            scene = self.viewport_view.cad_scene
            scene.clear()
            self.draggable_view_items.clear()
            self.canvas_element_handles.clear()
            self._preview_overlay_item = None

            sw = res.sheet_width_mm
            sh = res.sheet_height_mm
            S = self.config.dimscale if self.config.dimscale > 0 else 1.0

            is_dark = False  # Light engineering sheet only
            if hasattr(self.viewport_view, "apply_canvas_theme"):
                self.viewport_view.apply_canvas_theme(is_dark)

            shadow_pen = QPen(QColor(148, 163, 184, 0), 0.0)
            shadow_pen.setCosmetic(True)
            shadow_col = QColor(0, 0, 0, 110) if is_dark else QColor(100, 116, 139, 48)
            scene.addRect(2.6 * S, -sh + 2.6 * S, sw, sh, shadow_pen, QBrush(shadow_col))

            sheet_pen = QPen(QColor("#475569" if is_dark else "#64748b"), 1.2)
            sheet_pen.setCosmetic(True)
            sheet_bg = QColor("#1e222a") if is_dark else QColor("#ffffff")
            scene.addRect(0.0, -sh, sw, sh, sheet_pen, QBrush(sheet_bg))

            if getattr(self, "show_canvas_grid", False):
                minor_pen = QPen(QColor(71, 85, 105, 110) if is_dark else QColor(226, 232, 240, 150), 0.6)
                minor_pen.setCosmetic(True)
                major_pen = QPen(QColor(100, 116, 139, 160) if is_dark else QColor(203, 213, 225, 200), 0.9)
                major_pen.setCosmetic(True)
                step_minor = max(10.0, round(10.0 * S))
                step_major = step_minor * 5.0
                gx = step_minor
                while gx < sw:
                    is_maj = abs((gx % step_major)) < 1e-2 or abs((gx % step_major) - step_major) < 1e-2
                    scene.addLine(gx, 0.0, gx, -sh, major_pen if is_maj else minor_pen)
                    gx += step_minor
                gy = step_minor
                while gy < sh:
                    is_maj = abs((gy % step_major)) < 1e-2 or abs((gy % step_major) - step_major) < 1e-2
                    scene.addLine(0.0, -gy, sw, -gy, major_pen if is_maj else minor_pen)
                    gy += step_minor

            if interactive_drag and res.placed_views:
                self._draw_entities_batched(
                    scene,
                    res.entities,
                    parent_item=None,
                    allowed_layers={"BORDER_TITLE", "LEADER_GDT"},
                )

                fz_pen = QPen(QColor("#d97706"), 1.0, Qt.DotLine)
                fz_pen.setCosmetic(True)
                for fx0, fy0, fx1, fy1 in res.forbidden_zones:
                    scene.addRect(fx0, -fy1, fx1 - fx0, fy1 - fy0, fz_pen)

                for vn, pv in res.placed_views.items():
                    v_item = DraggableViewRectItem(vn, pv, self)
                    scene.addItem(v_item)
                    self.draggable_view_items[vn] = v_item

                    self._add_scaled_text_to_scene(
                        scene,
                        f"{vn} {tr('drag_hint', self.lang)}",
                        (pv.max_x - pv.min_x) * 0.5,
                        -(pv.max_y - pv.min_y) - 3.2 * S,
                        3.2 * S,
                        0.8,
                        0.0,
                        "CENTER",
                        QColor("#0284c7"),
                        parent_item=v_item,
                    )

                    pv_ents: List[Dict] = []
                    for seg_list in (pv.visible_segments, pv.hidden_segments, pv.center_segments):
                        for s in seg_list:
                            pv_ents.append({
                                "kind": "LINE",
                                "layer": s.layer,
                                "start": {"x": s.x1 - pv.min_x, "y": s.y1 - pv.min_y},
                                "end": {"x": s.x2 - pv.min_x, "y": s.y2 - pv.min_y},
                            })
                    for c in pv.circles:
                        pv_ents.append({
                            "kind": "CIRCLE",
                            "layer": c.layer,
                            "center": {"x": c.cx - pv.min_x, "y": c.cy - pv.min_y},
                            "radius": c.radius,
                        })
                    for a in pv.arcs:
                        pv_ents.append({
                            "kind": "ARC",
                            "layer": a.layer,
                            "center": {"x": a.cx - pv.min_x, "y": a.cy - pv.min_y},
                            "radius": a.radius,
                            "startAngleDeg": a.start_angle_deg,
                            "endAngleDeg": a.end_angle_deg,
                        })
                    self._draw_entities_batched(scene, pv_ents, parent_item=v_item)
                self._check_all_view_collisions()
            else:
                self._draw_entities_batched(scene, res.entities, parent_item=None)

                if "SECTION_AA" in res.placed_views:
                    p_vn = str(getattr(self.config, "section_aa_parent", "TOP") or "TOP").upper()
                    tv = res.placed_views.get(p_vn) or res.placed_views.get("TOP") or res.placed_views.get("FRONT")
                    if tv is not None:
                        aa_r = float(getattr(self.config, "section_aa_ratio", 0.0) or 0.0)
                        is_v = str(getattr(self.config, "section_aa_dir", "HORIZONTAL") or "HORIZONTAL").upper() == "VERTICAL"
                        if is_v:
                            c_cut = (tv.min_x + aa_r * (tv.max_x - tv.min_x)) if (0.02 <= aa_r <= 0.98) else (
                                tv.circles[0].cx if tv.circles else 0.5 * (tv.min_x + tv.max_x)
                            )
                        else:
                            c_cut = (tv.min_y + aa_r * (tv.max_y - tv.min_y)) if (0.02 <= aa_r <= 0.98) else (
                                tv.circles[0].cy if tv.circles else 0.5 * (tv.min_y + tv.max_y)
                            )
                        cut_handle = DraggableSectionCutHandleItem(tv, c_cut, S, self, is_vertical=is_v)
                        scene.addItem(cut_handle)

                if "DETAIL_B" in res.placed_views:
                    d_vn = str(getattr(self.config, "detail_b_parent", "TOP") or "TOP").upper()
                    parent_v = res.placed_views.get(d_vn) or res.placed_views.get("TOP") or res.placed_views.get("FRONT")
                    raw_parent = res.raw_views.get(d_vn) or res.raw_views.get("TOP") or res.raw_views.get("FRONT")
                    if parent_v is not None and raw_parent is not None:
                        fx, fy, r_src, _sc = get_detail_b_focus_and_radius(raw_parent, self.config)
                        det_handle = DraggableDetailCircleHandleItem(parent_v, parent_v.min_x + fx, parent_v.min_y + fy, r_src, self)
                        scene.addItem(det_handle)

                # Selectable & Draggable View Handles in dimensioned mode (support drag & Delete key)
                for vn, pv in res.placed_views.items():
                    vh_item = DraggableCanvasElementItem(
                        kind="VIEW",
                        target_id=vn,
                        x0_sheet=pv.min_x,
                        y0_sheet=pv.min_y,
                        x1_sheet=pv.max_x,
                        y1_sheet=pv.max_y,
                        window_ref=self,
                        color_hex="#0284c7",
                        fill_alpha=4,
                    )
                    scene.addItem(vh_item)
                    self.canvas_element_handles.append(vh_item)

            # Interactive handles for Technical Requirements, Top-Right Roughness, and Manual Symbols
            for tag_kind, col_h in [("TECH_REQS", "#7c3aed"), ("GEN_ROUGHNESS", "#0d9488")]:
                tagged_ents = [e for e in res.entities if e.get("custom_tag") == tag_kind]
                if tagged_ents:
                    txs, tys = [], []
                    for te in tagged_ents:
                        if te["kind"] == "LINE":
                            txs.extend([te["start"]["x"], te["end"]["x"]])
                            tys.extend([te["start"]["y"], te["end"]["y"]])
                        elif te["kind"] == "TEXT":
                            px_t = float(te["position"]["x"])
                            py_t = float(te["position"]["y"])
                            th_t = float(te.get("height", 3.5 * S))
                            wf_t = float(te.get("widthFactor", getattr(self.config, "text_width_factor", 0.80)))
                            txt_val = str(te.get("text", ""))
                            # 用 Qt 实际字体度量与估算宽度取较大值，确保技术要求选框完整包住全部文字绝不溢出
                            est_w = estimate_gb_text_width(txt_val, th_t, wf_t) * 1.28
                            qt_w = est_w
                            try:
                                _tmp_fm_item = QGraphicsSimpleTextItem(txt_val)
                                _tmp_fm_item.setFont(self._get_scene_qfont())
                                _br = _tmp_fm_item.boundingRect()
                                if _br.height() > 1e-3 and _br.width() > 1e-3:
                                    qt_w = _br.width() * ((th_t * 1.72) / _br.height()) * wf_t
                            except Exception:
                                pass
                            tw_t = max(8.0 * S, est_w, qt_w)
                            halign_t = str(te.get("halign", "LEFT")).upper()
                            if halign_t == "CENTER":
                                txs.extend([px_t - 0.5 * tw_t, px_t + 0.5 * tw_t])
                            elif halign_t == "RIGHT":
                                txs.extend([px_t - tw_t, px_t])
                            else:
                                txs.extend([px_t, px_t + tw_t])
                            tys.extend([py_t - th_t * 0.6, py_t + th_t * 0.8])
                    if txs and tys:
                        h_tag = DraggableCanvasElementItem(
                            kind=tag_kind,
                            target_id=tag_kind,
                            x0_sheet=min(txs) - 2.0 * S,
                            y0_sheet=min(tys) - 2.0 * S,
                            x1_sheet=max(txs) + 2.0 * S,
                            y1_sheet=max(tys) + 2.0 * S,
                            window_ref=self,
                            color_hex=col_h,
                            fill_alpha=14,
                        )
                        scene.addItem(h_tag)
                        self.canvas_element_handles.append(h_tag)

            for idx_m, m_ann in enumerate(self.config.manual_annotations):
                mx = float(m_ann.get("x", 0.0))
                my = float(m_ann.get("y", 0.0))
                mkx = float(m_ann.get("kx", mx + 8.0 * S))
                mky = float(m_ann.get("ky", my + 8.0 * S))
                h_sym = DraggableCanvasElementItem(
                    kind="MANUAL_SYM",
                    target_id=idx_m,
                    x0_sheet=min(mx, mkx) - 4.0 * S,
                    y0_sheet=min(my, mky) - 4.0 * S,
                    x1_sheet=max(mx, mkx) + 18.0 * S,
                    y1_sheet=max(my, mky) + 8.0 * S,
                    window_ref=self,
                    color_hex="#0284c7",
                    fill_alpha=16,
                )
                scene.addItem(h_sym)
                self.canvas_element_handles.append(h_sym)

            self._refresh_sidebar_lists()
            if fit:
                self.viewport_view.fit_drawing(sw, sh)
        finally:
            if hasattr(self.viewport_view, "setUpdatesEnabled"):
                self.viewport_view.setUpdatesEnabled(True)

    def _draw_single_entity(
        self,
        scene: QGraphicsScene,
        e: Dict,
        parent_item: Optional[QGraphicsItem] = None,
    ) -> None:
        lyr_name = e.get("layer", "VISIBLE")
        spec = self.config.layers.get(lyr_name)
        if spec and not spec.visible:
            return

        raw_hex = spec.hex_color if spec else "#1e3a5f"
        if raw_hex in ("#000000", "#0f172a"):
            raw_hex = "#1e3a5f" if lyr_name == "VISIBLE" else "#334155"
        color = QColor(raw_hex)
        lw_px = 1.15 if lyr_name == "VISIBLE" else (0.95 if lyr_name == "BORDER_TITLE" else (0.65 if lyr_name == "SECTION_HATCH" else 0.80))
        pen = QPen(color, lw_px)
        pen.setCosmetic(True)
        if spec and spec.linetype in ("DASHED", "DASHED2"):
            pen.setStyle(Qt.DashLine)
        elif spec and spec.linetype in ("CENTER", "CENTER2"):
            pen.setStyle(Qt.DashDotLine)

        kind = e["kind"]
        if kind == "LINE":
            x1, y1 = e["start"]["x"], -e["start"]["y"]
            x2, y2 = e["end"]["x"], -e["end"]["y"]
            it = scene.addLine(x1, y1, x2, y2, pen)
            if parent_item is not None:
                it.setParentItem(parent_item)
        elif kind == "CIRCLE":
            cx, cy, r = e["center"]["x"], -e["center"]["y"], e["radius"]
            it = scene.addEllipse(cx - r, cy - r, 2 * r, 2 * r, pen)
            if parent_item is not None:
                it.setParentItem(parent_item)
        elif kind == "ARC":
            cx, cy, r = e["center"]["x"], -e["center"]["y"], e["radius"]
            a0 = e["startAngleDeg"]
            a1 = e["endAngleDeg"]
            span = a1 - a0
            if span < 0:
                span += 360.0
            path = QPainterPath()
            rect = QRectF(cx - r, cy - r, 2 * r, 2 * r)
            path.arcMoveTo(rect, a0)
            path.arcTo(rect, a0, span)
            it = scene.addPath(path, pen)
            if parent_item is not None:
                it.setParentItem(parent_item)
        elif kind == "SOLID":
            poly = QPolygonF([
                QPointF(e["p1"]["x"], -e["p1"]["y"]),
                QPointF(e["p2"]["x"], -e["p2"]["y"]),
                QPointF(e["p3"]["x"], -e["p3"]["y"]),
            ])
            it = scene.addPolygon(poly, pen, QBrush(color))
            if parent_item is not None:
                it.setParentItem(parent_item)
        elif kind == "TEXT":
            txt = str(e.get("text", "")).replace("\u2316", "\u2295")
            if not txt:
                return
            px, py = float(e["position"]["x"]), -float(e["position"]["y"])
            h = max(1.8, float(e.get("height", 3.5)))
            wf = float(e.get("widthFactor", 0.8))
            rot = float(e.get("rotationDeg", 0.0))
            halign = e.get("hAlign", "CENTER")
            self._add_scaled_text_to_scene(scene, txt, px, py, h, wf, rot, halign, color, parent_item=parent_item)


    @safe_gui_slot('打开使用手册', 'Show User Manual')
    def _on_sidebar_preset_changed(self, _idx: int = 0) -> None:
        code = str(self.cmb_quick_preset.currentData() or "GB_MACHINING")
        self.on_apply_quick_preset(code)

    def on_apply_quick_preset(self, code: str) -> None:
        from core.presets import apply_engineering_preset
        preset = apply_engineering_preset(self.config, code)
        if hasattr(self, "cmb_quick_preset"):
            self.cmb_quick_preset.blockSignals(True)
            for i_p in range(self.cmb_quick_preset.count()):
                if str(self.cmb_quick_preset.itemData(i_p) or "").upper() == preset.code:
                    self.cmb_quick_preset.setCurrentIndex(i_p)
                    break
            self.cmb_quick_preset.blockSignals(False)
        if hasattr(self, "chk_auto_paper"):
            self.chk_auto_paper.blockSignals(True)
            self.chk_auto_paper.setChecked(bool(self.config.auto_recommend_paper))
            self.chk_auto_paper.blockSignals(False)
        if hasattr(self, "lbl_status"):
            self.lbl_status.setText(
                f"已应用预设：{preset.label(self.lang)}"
                if self.lang == "zh_CN"
                else f"Applied preset: {preset.label(self.lang)}"
            )

    def on_show_onboarding_dialog(self) -> None:
        from gui.onboarding_dialog import QuickStartGuideDialog

        def _load_first_sample() -> None:
            if hasattr(self, "cmb_samples") and self.cmb_samples.count() > 1:
                self.cmb_samples.setCurrentIndex(1)

        dlg = QuickStartGuideDialog(
            self.config,
            on_apply_preset=self.on_apply_quick_preset,
            on_load_sample=_load_first_sample,
            parent=self,
        )
        dlg.exec()
        try:
            self.config.save_json(self.config_path)
        except Exception:
            pass

    def on_show_user_manual_dialog(self) -> None:
        from PySide6 import QtWidgets as _QtW
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        doc_name = "USER_GUIDE.md" if self.lang == "en_US" else "使用手册.md"
        manual_path = resolve_app_resource(f"docs/{doc_name}")
        if not manual_path.is_file():
            manual_path = resolve_app_resource("docs/使用手册.md")
        if not manual_path.is_file():
            manual_path = resolve_app_resource("docs/USER_GUIDE.md")
        if not manual_path.is_file():
            # Standalone slim distribution intentionally omits the docs tree.
            # Only the user's Help menu action triggers this browser link.
            from core.app_paths import online_user_manual_url
            online = online_user_manual_url(self.lang)
            if not QDesktopServices.openUrl(QUrl(online)):
                QMessageBox.information(self, tr("dlg_manual_title", self.lang), online)
            return

        md_text = manual_path.read_text(encoding="utf-8", errors="replace")
        dlg = QDialog(self)
        if hasattr(dlg, "setWindowIcon"):
            dlg.setWindowIcon(get_app_icon())
        dlg.setWindowTitle(tr("dlg_manual_title", self.lang))
        if hasattr(dlg, "resize"):
            dlg.resize(920, 680)

        lay = QVBoxLayout(dlg)
        BrowserCls = getattr(_QtW, "QTextBrowser", None) or getattr(_QtW, "QTextEdit", QLabel)
        viewer = BrowserCls(dlg)
        if hasattr(viewer, "setReadOnly"):
            viewer.setReadOnly(True)
        if hasattr(viewer, "setOpenExternalLinks"):
            viewer.setOpenExternalLinks(True)
        if hasattr(viewer, "setMarkdown"):
            viewer.setMarkdown(md_text)
        elif hasattr(viewer, "setPlainText"):
            viewer.setPlainText(md_text)
        elif hasattr(viewer, "setText"):
            viewer.setText(md_text)
        lay.addWidget(viewer)

        btn_row = QHBoxLayout()
        btn_ext = QPushButton(tr("btn_open_external_manual", self.lang), dlg)
        btn_ext.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(manual_path))))
        btn_close = QPushButton(tr("btn_close_dialog", self.lang), dlg)
        btn_close.clicked.connect(dlg.accept)
        btn_row.addStretch()
        btn_row.addWidget(btn_ext)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)
        dlg.exec()

    @safe_gui_slot('打开快捷键说明', 'Show Keyboard Shortcuts')
    def on_show_shortcuts_dialog(self) -> None:
        title = tr("dlg_shortcuts_title", self.lang)
        body = tr("dlg_shortcuts_body", self.lang)
        box = QMessageBox(self)
        if hasattr(box, "setWindowIcon"):
            box.setWindowIcon(get_app_icon())
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(title)
        box.setText(body)
        box.exec()

    @safe_gui_slot('打开关于窗口', 'Show About Dialog')
    def on_show_about_dialog(self) -> None:
        # 优先使用新的「关于」对话框（版本/链接/下载/启动提示设置/赞助二维码）
        try:
            from gui.startup_notice import make_step2dxf_notice_config, show_about_dialog
            lang = "en" if str(self.lang).lower().startswith("en") else "zh"
            cfg = make_step2dxf_notice_config(lang)
            ctrl = getattr(self, "_notice_controller", None)
            if ctrl is None:
                from gui.startup_notice import StartupNoticeController
                ctrl = StartupNoticeController(cfg, self)
                self._notice_controller = ctrl
            ctrl.cfg = cfg
            show_about_dialog(cfg, ctrl, parent=self)
            return
        except Exception:
            pass
        # 回退：原生信息框（若新关于窗口不可用）
        title = tr("dlg_about_title", self.lang)
        body = tr("dlg_about_body", self.lang)
        box = QMessageBox(self)
        if hasattr(box, "setWindowIcon"):
            box.setWindowIcon(get_app_icon())
        box.setIcon(QMessageBox.Information)
        box.setWindowTitle(title)
        if hasattr(box, "setTextFormat") and hasattr(Qt, "RichText"):
            box.setTextFormat(Qt.RichText)
        if hasattr(box, "setTextInteractionFlags") and hasattr(Qt, "TextBrowserInteraction"):
            box.setTextInteractionFlags(Qt.TextBrowserInteraction)
        box.setText(body)
        box.exec()


    # =========================================================================
    # v4.0 Commercial CAD Extensions: Checker Dock, Manual Dim & Enterprise Profile
    # =========================================================================
    def _init_v4_commercial_extensions(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QDockWidget
        from gui.checker_panel import DrawingCheckerPanel
        from gui.manual_dim_controller import ManualDimController

        from gui.fluent_theme import polish_window_tree
        polish_window_tree(self)
        if hasattr(self, "view") and hasattr(self.view, "setFocus"):
            self.view.setFocus()
        self.manual_dim_controller = ManualDimController()

        self.checker_panel = DrawingCheckerPanel(self)
        self.checker_panel.recheckRequested.connect(self.on_run_drawing_checker)
        self.checker_panel.issueActivated.connect(self._on_checker_issue_activated)

        self.checker_dock = QDockWidget(
            "出图质检" if self.lang == "zh_CN" else "Drawing Checker", self
        )
        self.checker_dock.setObjectName("drawingCheckerDock")
        self.checker_dock.setWidget(self.checker_panel)
        self.checker_dock.setAllowedAreas(
            Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.checker_dock)
        self.checker_dock.hide()

        if hasattr(self, "menu_dim") and self.menu_dim is not None:
            self.menu_dim.addSeparator()
            self.act_run_checker = QAction(
                "出图前自动质检" if self.lang == "zh_CN" else "Pre-flight Drawing Check", self
            )
            self.act_run_checker.triggered.connect(self.on_run_drawing_checker)
            self.menu_dim.addAction(self.act_run_checker)

        if hasattr(self, "menu_settings") and self.menu_settings is not None:
            self.menu_settings.addSeparator()
            self.act_export_profile = QAction(
                "导出企业标准包 (.s2dprofile)..." if self.lang == "zh_CN" else "Export Enterprise Profile...", self
            )
            self.act_export_profile.triggered.connect(self.on_export_enterprise_profile)

            self.act_import_profile = QAction(
                "导入企业标准包 (.s2dprofile)..." if self.lang == "zh_CN" else "Import Enterprise Profile...", self
            )
            self.act_import_profile.triggered.connect(self.on_import_enterprise_profile)

    def on_run_drawing_checker(self):
        from dxf.drawing_checker import run_drawing_checks

        dims = []
        view_boxes = {}
        frame_bounds = (0.0, 0.0, 420.0, 297.0)
        title_meta = {}
        holes = []

        sheet = getattr(self, "_current_sheet_record", None)
        res = None
        if isinstance(sheet, dict):
            res = sheet.get("result") or sheet.get("res")
        if res is None:
            res = getattr(self, "last_result", None)

        if res is not None:
            dims = list(getattr(res, "dimensions", []) or [])
            vp = getattr(res, "view_positions_mm", None) or {}
            if isinstance(vp, dict):
                for vn, box in vp.items():
                    if isinstance(box, dict) and {"min_x", "min_y", "max_x", "max_y"} <= set(box.keys()):
                        view_boxes[vn] = (box["min_x"], box["min_y"], box["max_x"], box["max_y"])
            sw = float(getattr(res, "sheet_width_mm", 420.0) or 420.0)
            sh = float(getattr(res, "sheet_height_mm", 297.0) or 297.0)
            frame_bounds = (0.0, 0.0, sw, sh)
            title_meta = {
                "drawing_no": getattr(res, "drawing_no", "") or "",
                "part_name": getattr(res, "part_name", "") or "",
                "material": getattr(res, "material", "") or "",
                "scale": getattr(res, "scale", "") or "",
            }

        issues = run_drawing_checks(
            dims, view_boxes, frame_bounds, title_block_meta=title_meta, holes=holes
        )
        if hasattr(self, "checker_panel") and self.checker_panel is not None:
            self.checker_panel.set_issues(issues)
        if hasattr(self, "checker_dock") and self.checker_dock is not None:
            self.checker_dock.show()
            self.checker_dock.raise_()
        return issues

    def _on_checker_issue_activated(self, paper_x: float, paper_y: float, view_name: str) -> None:
        try:
            view = getattr(self, "canvas_view", None) or getattr(self, "view", None)
            if view is not None and hasattr(view, "centerOn"):
                view.centerOn(float(paper_x), -float(paper_y))
            if hasattr(self, "statusBar") and self.statusBar() is not None:
                self.statusBar().showMessage(
                    f"已定位至 {view_name or '图纸'} ({paper_x:.1f}, {paper_y:.1f} mm)", 3000
                )
        except Exception:
            pass

    def on_export_enterprise_profile(self) -> None:
        from dataclasses import asdict
        from PySide6.QtWidgets import QFileDialog
        from core.profile_packager import export_enterprise_profile

        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出企业标准配置包" if self.lang == "zh_CN" else "Export Enterprise Profile",
            "enterprise_standard.s2dprofile",
            "STEP2DXF Profile (*.s2dprofile)",
        )
        if not path:
            return
        cfg_dict = asdict(self.config) if hasattr(self, "config") else {}
        export_enterprise_profile(path, cfg_dict, profile_name="STEP2DXF Enterprise Standard")
        if hasattr(self, "statusBar") and self.statusBar() is not None:
            self.statusBar().showMessage(f"已导出企业标准包: {path}", 4000)

    def on_import_enterprise_profile(self) -> None:
        from PySide6.QtWidgets import QFileDialog
        from core.profile_packager import import_enterprise_profile

        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入企业标准配置包" if self.lang == "zh_CN" else "Import Enterprise Profile",
            "",
            "STEP2DXF Profile (*.s2dprofile)",
        )
        if not path:
            return
        data = import_enterprise_profile(path)
        cfg_in = data.get("config", {})
        if isinstance(cfg_in, dict) and hasattr(self, "config"):
            for k, v in cfg_in.items():
                if hasattr(self.config, k):
                    try:
                        setattr(self.config, k, v)
                    except Exception:
                        pass
        if hasattr(self, "statusBar") and self.statusBar() is not None:
            self.statusBar().showMessage(f"已导入企业标准包: {path}", 4000)

def launch_pyside_workbench(
    initial_step: Optional[str] = None,
    config_path: str = "config/drawing_config.json",
    log_file: Optional[str] = None,
) -> int:
    ensure_standard_app_directories()
    resolved_log = None
    if log_file:
        log_p = Path(log_file)
        resolved_log = log_p if log_p.is_absolute() else resolve_app_resource(log_p)
    configure_logging(log_file=resolved_log)
    try:
        if hasattr(QApplication, "setHighDpiScaleFactorRoundingPolicy") and hasattr(Qt, "HighDpiScaleFactorRoundingPolicy"):
            QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass
    app = QApplication.instance() or QApplication(sys.argv)
    from core.i18n import detect_system_language
    from gui.fluent_theme import apply_fluent_light_theme
    try:
        from gui.startup_notice import apply_light_color_scheme
        apply_light_color_scheme(app)
    except Exception:
        pass
    apply_fluent_light_theme(app, lang=detect_system_language())
    if hasattr(app, "setWindowIcon"):
        app.setWindowIcon(get_app_icon())
    win = Step2DxfPySideWindow(config_path=config_path, initial_step=initial_step)
    install_global_gui_exception_handler(lambda: win)
    win.show()
    if initial_step is None and bool(getattr(win.config, 'show_onboarding_on_startup', True)):
        QTimer.singleShot(180, win.on_show_onboarding_dialog)
    return app.exec()

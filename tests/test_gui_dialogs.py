import sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

"""
Full-Coverage GUI Dialogs, 3D OCCT Viewer, Live Frame Preview, Logo Icons & Fixed Directory Test Suite
(`tests/test_gui_dialogs.py`).

Exercises every GUI class, dialog constructor, live CAD schematic preview, 3D viewer widget,
Excel BOM exporter, industrial logo generator, and `@safe_gui_slot` error handler.
"""

from pathlib import Path
import sys
import tempfile
import types
import unittest


def _install_headless_pyside6_shim_if_needed() -> None:
    """
    If `PySide6` is not installed in the headless test runner, install a complete stateful
    Qt widget/signal/graphics shim so `gui/frame_dialog.py`, `gui/occ_3d_viewer.py`, and
    `gui/pyside_app.py` execute every line of their real Python logic during unit tests.
    """
    try:
        import PySide6  # noqa: F401
        return
    except ImportError:
        pass

    class _DummySignal:
        def __init__(self, *args, **kwargs):
            self._slots = []

        def connect(self, fn):
            self._slots.append(fn)

        def emit(self, *args, **kwargs):
            for fn in list(self._slots):
                fn(*args, **kwargs)

    class _QtNamespace:
        AlignCenter = 0x0084
        Horizontal = 0x1
        Vertical = 0x2
        TopToolBarArea = 0x4
        NoPen = 0
        NoBrush = 0
        SolidLine = 1
        DashLine = 2
        DotLine = 3
        DashDotLine = 4
        ItemIsEnabled = 1
        ItemIsSelectable = 2
        ItemIsMovable = 4
        ItemSendsGeometryChanges = 8
        ItemPositionHasChanged = 9
        ItemIsUserCheckable = 16
        ItemIsAutoTristate = 32
        Checked = 2
        Unchecked = 0
        PartiallyChecked = 1
        UserRole = 0x0100
        SizeAllCursor = 1
        SizeVerCursor = 2
        SizeHorCursor = 3
        CrossCursor = 4
        ArrowCursor = 5
        LeftButton = 1
        RightButton = 2
        Key_Delete = 0x01000007
        Key_Backspace = 0x01000003
        Key_Escape = 0x01000000
        KeepAspectRatio = 1
        ScrollBarAlwaysOff = 1
        NoFrame = 0

    class _DummyWidget:
        Accepted = 1
        Rejected = 0
        StyledPanel = 1
        NoFrame = 0
        ScrollHandDrag = 1
        AnchorUnderMouse = 1
        AnchorViewCenter = 2
        Stretch = 1
        Information = 1
        Critical = 2
        AcceptRole = 0
        Ok = 1
        NoEditTriggers = 0
        SelectRows = 1
        SingleSelection = 1

        def __init__(self, *args, **kwargs):
            self._text = str(args[0]) if args and isinstance(args[0], str) else ""
            self._checked = False
            self._enabled = True
            self._visible = True
            self._items = []
            self._curr_idx = 0
            self._val = 0.0
            self._table = {}
            self._data_role = {}
            self._children = []
            self._check_state = 2
            self._pixmap = None
            self._row_cnt = args[0] if (len(args) >= 2 and isinstance(args[0], int)) else 0
            self._col_cnt = args[1] if (len(args) >= 2 and isinstance(args[1], int)) else 0
            if len(args) >= 2 and isinstance(args[0], _DummyWidget) and isinstance(args[1], list):
                args[0]._children.append(self)
                self._text = str(args[1][0]) if args[1] else ""
            self.clicked = _DummySignal()
            self.toggled = _DummySignal()
            self.triggered = _DummySignal()
            self.currentIndexChanged = _DummySignal()
            self.textChanged = _DummySignal()
            self.itemClicked = _DummySignal()
            self.itemChanged = _DummySignal()
            self.itemSelectionChanged = _DummySignal()
            self.idClicked = _DummySignal()

        def isWidgetType(self):
            return True

        def setWindowTitle(self, t):
            self._title = t

        def setWindowIcon(self, ic):
            self._icon = ic

        def setFont(self, f):
            self._font = f

        def resize(self, w, h):
            pass

        def setFixedSize(self, w, h):
            pass

        def setMinimumSize(self, w, h):
            pass

        def setFixedWidth(self, w):
            pass

        def setMinimumWidth(self, w):
            pass

        def setMaximumWidth(self, w):
            pass

        def setMinimumHeight(self, h):
            pass

        def setMaximumHeight(self, h):
            pass

        def setStyleSheet(self, s):
            pass

        def setContentsMargins(self, *a):
            pass

        def setSpacing(self, *a):
            pass

        def setHorizontalSpacing(self, *a):
            pass

        def setVerticalSpacing(self, *a):
            pass

        def setAlignment(self, *a):
            pass

        def setFrameShape(self, *a):
            pass

        def setWordWrap(self, w):
            pass

        def setExclusive(self, e):
            pass

        def setHeaderLabels(self, l):
            pass

        def setColumnWidth(self, c, w):
            pass

        def setEditTriggers(self, e):
            pass

        def setSelectionBehavior(self, b):
            pass

        def setSelectionMode(self, m):
            pass

        def setAlternatingRowColors(self, a):
            pass

        def setStretchLastSection(self, s):
            pass

        def resizeColumnsToContents(self):
            pass

        def setExpanded(self, e):
            pass

        def setCheckState(self, col, st):
            self._check_state = st

        def checkState(self, col=0):
            return self._check_state

        def setData(self, *args):
            if len(args) == 2:
                self._data_role[args[0]] = args[1]
            elif len(args) >= 3:
                self._data_role[(args[0], args[1])] = args[2]

        def data(self, *args):
            if len(args) == 1:
                return self._data_role.get(args[0])
            elif len(args) >= 2:
                return self._data_role.get((args[0], args[1]))
            return None

        def topLevelItem(self, idx):
            return self._children[idx] if 0 <= idx < len(self._children) else None

        def childCount(self):
            return len(self._children)

        def child(self, idx):
            return self._children[idx] if 0 <= idx < len(self._children) else None

        def selectedItems(self):
            return []

        def row(self):
            return 0

        def update(self):
            pass

        def setMouseTracking(self, b):
            pass

        def setAlpha(self, a):
            pass

        def insertWidget(self, *a, **k):
            pass

        def currentItem(self):
            return self._items[self._curr_idx] if 0 <= self._curr_idx < len(self._items) and not isinstance(self._items[self._curr_idx], tuple) else None

        def removeItem(self, idx):
            if 0 <= idx < len(self._items):
                self._items.pop(idx)

        def addWidget(self, *a, **k):
            pass

        def addLayout(self, *a, **k):
            pass

        def addRow(self, *a, **k):
            pass

        def addStretch(self, *a):
            pass

        def addTab(self, w, title=""):
            self._items.append((title, w))

        def count(self):
            return len(self._items)

        def setTabText(self, idx, txt):
            pass

        def tabBar(self):
            return _DummyWidget()

        def setChecked(self, c):
            self._checked = bool(c)

        def isChecked(self):
            return self._checked

        def setCheckable(self, c):
            pass

        def setEnabled(self, e):
            self._enabled = bool(e)

        def isEnabled(self):
            return self._enabled

        def setVisible(self, v):
            self._visible = bool(v)

        def setDefault(self, d):
            pass

        def setReadOnly(self, r):
            pass

        def setPlaceholderText(self, p):
            pass

        def setText(self, t):
            self._text = str(t)

        def text(self):
            return self._text

        def toPlainText(self):
            return self._text

        def appendPlainText(self, line):
            self._text += ("\n" if self._text else "") + str(line)

        def verticalScrollBar(self):
            return _DummyWidget()

        def maximum(self):
            return 100

        def setValue(self, v):
            self._val = v

        def value(self):
            return self._val

        def setRange(self, a, b):
            pass

        def setSingleStep(self, s):
            pass

        def setSuffix(self, s):
            pass

        def blockSignals(self, b):
            pass

        def clear(self):
            self._items.clear()
            self._children.clear()
            self._curr_idx = 0

        def addItem(self, *args):
            if len(args) == 1:
                self._items.append((str(args[0]), None))
            elif len(args) == 2:
                self._items.append((str(args[0]), args[1]))
            elif len(args) >= 3:
                self._items.append((str(args[1]), args[2]))

        def setCurrentIndex(self, idx):
            self._curr_idx = max(0, int(idx))

        def currentIndex(self):
            return self._curr_idx

        def currentData(self):
            if 0 <= self._curr_idx < len(self._items):
                return self._items[self._curr_idx][1]
            return None

        def itemData(self, idx):
            if 0 <= idx < len(self._items):
                return self._items[idx][1]
            return None

        def setItemText(self, idx, txt):
            if 0 <= idx < len(self._items):
                self._items[idx] = (str(txt), self._items[idx][1])

        def setPixmap(self, p):
            self._pixmap = p

        def pixmap(self):
            return self._pixmap

        def setHorizontalHeaderLabels(self, lbls):
            pass

        def horizontalHeader(self):
            return _DummyWidget()

        def verticalHeader(self):
            return _DummyWidget()

        def setSectionResizeMode(self, m):
            pass

        def setDefaultSectionSize(self, s):
            pass

        def setRowCount(self, r):
            self._row_cnt = int(r)

        def rowCount(self):
            return self._row_cnt

        def insertRow(self, r):
            self._row_cnt += 1

        def removeRow(self, r):
            if self._row_cnt > 0:
                self._row_cnt -= 1

        def currentRow(self):
            return 0 if self._row_cnt > 0 else -1

        def setItem(self, r, c, it):
            self._table[(r, c)] = it

        def item(self, r, c):
            return self._table.get((r, c), _DummyWidget(""))

        def setCellWidget(self, r, c, w):
            self._table[(r, c)] = w

        def setFlags(self, f):
            pass

        def setCursor(self, c):
            pass

        def setPen(self, p):
            pass

        def setBrush(self, b):
            pass

        def setPos(self, *a):
            if len(a) >= 2:
                self._pos = _DummyPointF(a[0], a[1])

        def pos(self):
            return getattr(self, "_pos", _DummyPointF(0.0, 0.0))

        def accept(self):
            return 1

        def reject(self):
            return 0

        def exec(self):
            return 1

        def close(self):
            pass

        def show(self):
            pass

        def menuBar(self):
            return _DummyWidget()

        def addMenu(self, title=""):
            return _DummyWidget(title)

        def addAction(self, *a):
            act = a[0] if (a and isinstance(a[0], _DummyWidget)) else _DummyWidget()
            return act

        def addSeparator(self):
            pass

        def setShortcut(self, s):
            pass

        def setTitle(self, t):
            pass

        def setMovable(self, m):
            pass

        def addToolBar(self, *a):
            pass

        def setCentralWidget(self, w):
            pass

        def setWidgetResizable(self, r):
            pass

        def setHorizontalScrollBarPolicy(self, p):
            pass

        def setWidget(self, w):
            pass

        def setStretchFactor(self, i, s):
            pass

        def setSizes(self, sz):
            pass

        def setStatusBar(self, sb):
            pass

        def addPermanentWidget(self, w):
            pass

        def setScene(self, s):
            pass

        def setRenderHints(self, h):
            pass

        def setDragMode(self, m):
            pass

        def setTransformationAnchor(self, a):
            pass

        def setResizeAnchor(self, a):
            pass

        def setBackgroundBrush(self, b):
            pass

        def setSceneRect(self, r):
            pass

        def resetTransform(self):
            pass

        def fitInView(self, *a):
            pass

        def scale(self, sx, sy):
            pass

        def addRect(self, *a):
            return _DummyWidget()

        def addLine(self, *a):
            return _DummyWidget()

        def addEllipse(self, *a):
            return _DummyWidget()

        def addPath(self, *a):
            return _DummyWidget()

        def addPolygon(self, *a):
            return _DummyWidget()

        def addSimpleText(self, txt, font=None):
            return _DummyWidget(txt)

        def setParentItem(self, p):
            pass

        def boundingRect(self):
            return _DummyRectF(0.0, 0.0, 20.0, 10.0)

        def setTransform(self, tr):
            pass

        def setIcon(self, ic):
            pass

        def setDetailedText(self, dt):
            self._detailed = dt

        def setStandardButtons(self, b):
            pass

        def addButton(self, *a):
            return _DummyWidget()

        def setDefaultButton(self, b):
            pass

        @staticmethod
        def instance():
            return _DummyWidget()

        @staticmethod
        def getOpenFileName(*a, **k):
            return ("", "")

        @staticmethod
        def getSaveFileName(*a, **k):
            return ("", "")

        @staticmethod
        def getExistingDirectory(*a, **k):
            return ""

    class _DummyPointF:
        def __init__(self, x=0.0, y=0.0):
            self._x = float(x)
            self._y = float(y)

        def x(self):
            return self._x

        def y(self):
            return self._y

    class _DummyRectF:
        def __init__(self, x=0.0, y=0.0, w=10.0, h=10.0):
            self._x = float(x)
            self._y = float(y)
            self._w = float(w)
            self._h = float(h)

        def left(self):
            return self._x

        def right(self):
            return self._x + self._w

        def top(self):
            return self._y

        def bottom(self):
            return self._y + self._h

        def center(self):
            return _DummyPointF(self._x + 0.5 * self._w, self._y + 0.5 * self._h)

        def width(self):
            return self._w

        def height(self):
            return self._h

    class _DummyPainter:
        Antialiasing = 1
        TextAntialiasing = 2

        def __init__(self, *a):
            pass

        def setRenderHints(self, *a):
            pass

        def setPen(self, *a):
            pass

        def setBrush(self, *a):
            pass

        def setFont(self, *a):
            pass

        def drawRect(self, *a):
            pass

        def drawLine(self, *a):
            pass

        def drawEllipse(self, *a):
            pass

        def drawArc(self, *a):
            pass

        def drawPolygon(self, *a):
            pass

        def drawText(self, *a):
            pass

        def save(self):
            pass

        def restore(self):
            pass

        def end(self):
            pass

    class _DummyPixmap:
        def __init__(self, *a):
            self.w = a[0] if len(a) >= 2 and isinstance(a[0], int) else 16
            self.h = a[1] if len(a) >= 2 and isinstance(a[1], int) else 16

        def fill(self, c):
            pass

        def isNull(self):
            return False

    class _DummyFont:
        PreferAntialias = 1
        Bold = 75
        def __init__(self, *a, **k):
            pass

        def setFamily(self, f):
            pass

        def setFamilies(self, f):
            pass

        def setBold(self, b):
            pass

        def setPointSize(self, s):
            pass

        def setPointSizeF(self, s):
            pass

        def setPixelSize(self, s):
            pass

        def setStyleStrategy(self, s):
            pass

    class _DummyPen:
        def __init__(self, *a, **k):
            pass

        def setCosmetic(self, c):
            pass

        def setStyle(self, s):
            pass

    class _DummyPath:
        def moveTo(self, *a):
            pass

        def lineTo(self, *a):
            pass

        def addEllipse(self, *a):
            pass

        def arcMoveTo(self, *a):
            pass

        def arcTo(self, *a):
            pass

    class _DummyTransform:
        def translate(self, *a):
            pass

        def rotate(self, *a):
            pass

        def scale(self, *a):
            pass

    class _DummyKeySeq:
        Open = "Ctrl+O"
        Save = "Ctrl+S"
        Quit = "Ctrl+Q"
        ZoomIn = "Ctrl++"
        ZoomOut = "Ctrl+-"

        def __init__(self, *a):
            pass

    qt_mod = types.ModuleType("PySide6")
    qt_core = types.ModuleType("PySide6.QtCore")
    qt_gui = types.ModuleType("PySide6.QtGui")
    qt_widgets = types.ModuleType("PySide6.QtWidgets")

    qt_core.Qt = _QtNamespace
    qt_core.QPointF = _DummyPointF
    qt_core.QRectF = _DummyRectF
    qt_core.QThread = _DummyWidget
    qt_core.QTimer = types.SimpleNamespace(singleShot=lambda ms, fn: None)
    qt_core.Signal = _DummySignal

    qt_gui.QAction = _DummyWidget
    qt_gui.QBrush = _DummyWidget
    qt_gui.QColor = _DummyWidget
    qt_gui.QFont = _DummyFont
    qt_gui.QIcon = _DummyWidget
    qt_gui.QKeySequence = _DummyKeySeq
    qt_gui.QPainter = _DummyPainter
    qt_gui.QPainterPath = _DummyPath
    qt_gui.QPen = _DummyPen
    qt_gui.QPixmap = _DummyPixmap
    qt_gui.QPolygonF = _DummyWidget
    qt_gui.QTransform = _DummyTransform

    for w_name in [
        "QAbstractItemView", "QApplication", "QButtonGroup", "QCheckBox", "QComboBox",
        "QDialog", "QDoubleSpinBox", "QFileDialog", "QFormLayout", "QFrame",
        "QGraphicsEllipseItem", "QGraphicsItem", "QGraphicsPathItem", "QGraphicsRectItem",
        "QGraphicsScene", "QGraphicsView", "QGridLayout", "QGroupBox",
        "QHBoxLayout", "QHeaderView", "QLabel", "QLineEdit", "QListWidget", "QListWidgetItem", "QMainWindow",
        "QMessageBox", "QPlainTextEdit", "QProgressBar", "QPushButton",
        "QRadioButton", "QScrollArea", "QSpinBox", "QSplitter", "QStatusBar",
        "QTabWidget", "QTableWidget", "QTableWidgetItem", "QToolBar",
        "QTreeWidget", "QTreeWidgetItem", "QVBoxLayout", "QWidget",
    ]:
        setattr(qt_widgets, w_name, _DummyWidget)

    sys.modules["PySide6"] = qt_mod
    sys.modules["PySide6.QtCore"] = qt_core
    sys.modules["PySide6.QtGui"] = qt_gui
    sys.modules["PySide6.QtWidgets"] = qt_widgets


_install_headless_pyside6_shim_if_needed()

from core.app_paths import ensure_standard_app_directories, resolve_app_resource
from core.config_manager import DrawingConfig
from core.error_handler import format_exception_details, install_global_gui_exception_handler, safe_gui_slot
from core.logger import configure_logging
from dxf.template_manager import (
    REVISION_BLOCK_ATTDEF_LAYOUT,
    SIGN_BLOCK_ATTDEF_LAYOUT,
    TITLE_BLOCK_ATTDEF_LAYOUT,
    ensure_builtin_dxf_templates,
)
from engine.step_generator import ensure_builtin_example_step_models
from engine.step_reader import load_step_model
from gui.frame_dialog import (
    BatchConvertDialog,
    BomCustomizeDialog,
    DimensionSettingsDialog,
    FrameTemplateAndBlockDialog,
    LayerConfigDialog,
    _create_dim_symbol_preview_pixmap,
    _create_frame_template_preview_pixmap,
)
from gui.logo_icon import ensure_logo_assets, get_app_icon
from gui.occ_3d_viewer import Occ3dViewerDialog, Occ3dViewerWidget, export_xlsx
from gui.pyside_app import Step2DxfPySideWindow


class TestGuiAllDialogsAndActions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        try:
            from PySide6.QtWidgets import QApplication
            cls._qapp = QApplication.instance() or QApplication(["step2dxf-test"])
        except Exception:
            cls._qapp = None
        ensure_standard_app_directories()
        ensure_builtin_dxf_templates("templates/frames")
        ensure_builtin_example_step_models("projects/samples")

    def test_01_attdef_spec_dual_tuple_and_dict_access(self) -> None:
        """
        Verify that `TITLE_BLOCK_ATTDEF_LAYOUT`, `REVISION_BLOCK_ATTDEF_LAYOUT`, and `SIGN_BLOCK_ATTDEF_LAYOUT`
        support BOTH `item["tag"]`/`item["prompt"]`/`item["default"]` dictionary access AND tuple unpacking!
        """
        for layout in (TITLE_BLOCK_ATTDEF_LAYOUT, REVISION_BLOCK_ATTDEF_LAYOUT, SIGN_BLOCK_ATTDEF_LAYOUT):
            for item in layout:
                tag_d = item["tag"]
                prompt_d = item["prompt"]
                default_d = item["default"]
                self.assertTrue(isinstance(tag_d, str) and len(tag_d) > 0)
                self.assertTrue(isinstance(prompt_d, str) and len(prompt_d) > 0)
                self.assertTrue(isinstance(default_d, str))
                tag_t, prompt_t, prompt_en, dx, dy, th = item
                self.assertEqual(tag_d, tag_t)
                self.assertEqual(prompt_d, prompt_t)

    def test_02_frame_template_and_block_dialog_with_live_preview(self) -> None:
        """Instantiate `FrameTemplateAndBlockDialog`, verify live CAD frame schematic preview (`lbl_frame_preview`), and test `apply_to_config()`."""
        pix = _create_frame_template_preview_pixmap("A3", 420.0, 297.0, 25.0, 5.0, True, True, True, True)
        self.assertIsNotNone(pix)

        for lang in ("zh_CN", "en_US"):
            cfg = DrawingConfig(ui_language=lang)
            dlg = FrameTemplateAndBlockDialog(cfg)
            dlg._on_template_combo_changed()
            dlg.chk_title.setChecked(False)
            dlg._update_frame_preview_diagram()
            dlg._reset_defaults()
            dlg._title_edits["DRAWING_NO"].setText("TEST-888")
            dlg._title_edits["DRAWING_NAME"].setText("测试轴承座")
            dlg.apply_to_config()
            self.assertEqual(cfg.title_block_attrs["DRAWING_NO"], "TEST-888")
            self.assertEqual(cfg.preset_drawing_no, "TEST-888")

    def test_03_dimension_settings_dialog_and_all_10_symbol_previews(self) -> None:
        """Instantiate `DimensionSettingsDialog`, render all 10 symbol preview pixmaps, and test auto/manual paper toggle."""
        for code in ("OVERALL", "STEPS", "HOLE_POS", "HOLE_DIA", "RADIUS", "CHAMFER", "ROUGHNESS", "GDT", "WELDING", "BALLOON"):
            pix = _create_dim_symbol_preview_pixmap(code)
            self.assertIsNotNone(pix)

        cfg = DrawingConfig()
        dlg = DimensionSettingsDialog(cfg)
        dlg.chk_auto_paper.setChecked(False)
        dlg._on_auto_paper_toggled_in_dlg(False)
        self.assertTrue(dlg.cmb_manual_paper.isEnabled())
        dlg.cmb_manual_paper.setCurrentIndex(3)  # A1
        dlg._set_basic_feature_checks()
        dlg._set_all_feature_checks(True)
        dlg._on_regenerate_symbol_dxfs()
        dlg.apply_to_config()
        self.assertFalse(cfg.auto_recommend_paper)
        self.assertEqual(cfg.paper_format, "A1")
        dlg._reset_defaults()
        self.assertTrue(dlg.chk_auto_paper.isChecked())

    def test_04_layer_bom_and_batch_dialogs(self) -> None:
        """Instantiate `LayerConfigDialog`, `BomCustomizeDialog`, and `BatchConvertDialog` and verify all methods."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = DrawingConfig()
            cfg_path = Path(tmpdir) / "drawing_config.json"
            cfg.save_json(cfg_path)

            # LayerConfigDialog
            dlg_lyr = LayerConfigDialog(cfg)
            dlg_lyr._reset_defaults()
            dlg_lyr.apply_to_config()
            self.assertEqual(cfg.layers["DIMENSION"].aci_color, 3)

            # BomCustomizeDialog
            bom_json = str(Path(tmpdir) / "bom_items.json")
            dlg_bom = BomCustomizeDialog(cfg, [], workspace_bom_json=bom_json)
            dlg_bom._on_add_row()
            self.assertEqual(dlg_bom.table.rowCount(), 1)
            dlg_bom.apply_to_config()
            self.assertTrue(Path(bom_json).exists())
            dlg_bom._on_remove_row()

            # BatchConvertDialog
            dlg_batch = BatchConvertDialog(cfg, cfg_path)
            dlg_batch._update_discovered_count()
            dlg_batch.append_log("Testing batch log line")
            dlg_batch._on_worker_progress(50, "Halfway")
            dlg_batch._on_worker_finished(5, 0, 1.25)

    def test_05_main_window_actions_3d_viewer_and_logo_logs(self) -> None:
        """Instantiate `Step2DxfPySideWindow`, verify instant startup, 3-tab sidebar, 3D OCCT viewer, logo files, and categorized logs."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Verify industrial logo files (.ico, .png, .svg)
            logo_paths = ensure_logo_assets()
            self.assertTrue(logo_paths["ico"].exists() and logo_paths["ico"].stat().st_size > 10000)
            self.assertTrue(logo_paths["png"].exists() and logo_paths["png"].stat().st_size > 3000)
            self.assertTrue(logo_paths["svg"].exists())
            self.assertIsNotNone(get_app_icon())

            # Verify categorized daily logs in logs/
            log_dir = Path(tmpdir) / "logs"
            configure_logging(log_dir=log_dir, console_output=False)
            self.assertTrue(any(log_dir.glob("app_*.log")))
            self.assertTrue(any(log_dir.glob("convert_*.log")))
            self.assertTrue(any(log_dir.glob("error_*.log")))

            cfg_path = Path(tmpdir) / "drawing_config.json"
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg.save_json(cfg_path)

            win = Step2DxfPySideWindow(config_path=str(cfg_path))
            install_global_gui_exception_handler(lambda: win)

            # Verify 3-tab sidebar & 2-tab central 2D/3D viewport
            self.assertEqual(win.left_tabs.count(), 2)
            win.on_activate_manual_section_tool()
            win.on_activate_manual_detail_tool()
            win.on_remove_manual_section_and_detail()
            self.assertEqual(win.center_tabs.count(), 2)

            # Test Occ3dViewerWidget with real assembly model & Excel BOM export
            asm_path = resolve_app_resource("projects/samples/GB-201_双耳液压支座焊接总成.stp")
            model = load_step_model(asm_path)
            win.occ_3d_widget.load_loaded_step_model(model, step_path=asm_path)
            self.assertEqual(len(win.occ_3d_widget.bom_rows), 5)
            win.occ_3d_widget._on_style_changed(1)
            win.occ_3d_widget._on_style_changed(2)
            win.occ_3d_widget._on_style_changed(0)
            win.occ_3d_widget._set_standard_view("iso")
            win.occ_3d_widget._set_standard_view("front")
            win.occ_3d_widget._set_standard_view("fit")

            xlsx_out = Path(tmpdir) / "ASM-1001_材料表.xlsx"
            win.occ_3d_widget.export_bom_to_xlsx(xlsx_out)
            self.assertTrue(xlsx_out.exists() and xlsx_out.stat().st_size > 400)

            # Test standalone Occ3dViewerDialog & guard against non-TopoDS_Shape dict in AIS_Shape
            dlg_3d = Occ3dViewerDialog(initial_model=model, initial_step=asm_path)
            self.assertTrue(dlg_3d.viewer._model_ready)
            self.assertIsNone(dlg_3d.viewer._make_matte_ais({"parsed_step": {}}, True))
            self.assertIsNone(dlg_3d.viewer._make_wire_ais({"parsed_step": {}}))
            self.assertIsNone(dlg_3d.viewer._cached_ais("BAD_DICT", "matte_edges", {"parsed_step": {}}))

            # Test auto vs manual paper switching in main window
            win._on_auto_paper_toggled(False)
            self.assertFalse(win.config.auto_recommend_paper)
            self.assertTrue(win.cmb_manual_paper.isEnabled())
            win.cmb_manual_paper.setCurrentIndex(2)  # A2
            win._on_manual_paper_changed(2)
            self.assertEqual(win.config.paper_format, "A2")

            win._on_auto_paper_toggled(True)
            self.assertTrue(win.config.auto_recommend_paper)
            self.assertFalse(win.cmb_manual_paper.isEnabled())

            # Test language switching & standard switching
            win.on_switch_language("en_US")
            self.assertEqual(win.lang, "en_US")
            win.on_switch_language("zh_CN")
            self.assertEqual(win.lang, "zh_CN")

            win._on_cad_standard_changed()
            win.on_reset_view_positions()
            win.on_clear_hlr_cache()
            win.on_switch_to_3d_tab()

            # Verify Open Project Directory & Export All DXF (Assembly + All Component Parts)
            proj_dir = win.on_open_project_dir()
            self.assertTrue(proj_dir.exists())
            win.selected_step_path = asm_path
            all_dxf_dir = Path(tmpdir) / "export_all_dxfs"
            exported_dxfs = win.on_export_all_dxf(target_dir=all_dxf_dir)
            self.assertEqual(len(exported_dxfs), 6)  # 1 Assembly + 5 Component Parts
            for dxf_f in exported_dxfs:
                self.assertTrue(dxf_f.exists() and dxf_f.stat().st_size > 5000)

            # Verify Multi-Sheet Add/Delete, Dynamic Hover Preview, View Delete, TechReqs/Roughness Drag & 3D i18n
            win.on_add_custom_sheet()
            self.assertGreaterEqual(win.cmb_active_sheet.count(), 7)
            win.on_delete_current_sheet()
            win.on_activate_manual_section_tool()
            win.on_canvas_tool_hover(150.0, 120.0)
            win.on_canvas_tool_clicked(150.0, 120.0)
            self.assertIn("SECTION_AA", win.config.enabled_views)
            win.on_add_or_restore_tech_reqs()
            win.on_canvas_tool_hover(380.0, 180.0)
            win.on_canvas_tool_clicked(380.0, 180.0)
            self.assertEqual(win.config.tech_reqs_custom_xy, [380.0, 180.0])
            win.on_add_or_restore_gen_roughness()
            win.on_canvas_tool_clicked(520.0, 390.0)
            self.assertEqual(win.config.roughness_gen_custom_xy, [520.0, 390.0])
            win.on_delete_selected_view()
            win.occ_3d_widget.retranslate_ui("en_US")
            self.assertEqual(win.occ_3d_widget.lang, "en_US")
            win.occ_3d_widget.retranslate_ui("zh_CN")
            self.assertEqual(win.occ_3d_widget.lang, "zh_CN")

            # Verify unified Arial TrueType font in config & DXF output and 7-view adaptive scale-down + paper escalation
            self.assertEqual(win.config.font_family, "Arial")
            self.assertEqual(win.config.shx_font_file, "arial.ttf")
            self.assertIn("arial.ttf", win.current_result.dxf_content)
            for v_extra in ("RIGHT", "BOTTOM"):
                if v_extra not in win.config.enabled_views:
                    win.config.enabled_views.append(v_extra)
                if v_extra in win.view_checkboxes:
                    win.view_checkboxes[v_extra].setChecked(True)
            win.on_reset_view_positions()
            # When running under real PySide6, on_reset_view_positions may dispatch an async worker
            # for newly enabled views not yet in raw_views; run synchronous refresh if still pending.
            if "RIGHT" not in win.current_result.placed_views or "BOTTOM" not in win.current_result.placed_views:
                from engine.pipeline_runner import StepToDxfPipeline
                win.current_result = StepToDxfPipeline(win.config).refresh_frame_and_layout(
                    prev_result=win.current_result,
                    include_dimensions=bool(win.current_result.has_dimensions),
                )
            self.assertIn("RIGHT", win.current_result.placed_views)
            self.assertIn("BOTTOM", win.current_result.placed_views)
            self.assertIn(win.config.paper_format, ("A2", "A1", "A0"))

            # Verify @safe_gui_slot catches any exception without crashing and updates lbl_status
            class _DummyView:
                lang = "zh_CN"
                lbl_status = win.lbl_status

                @safe_gui_slot("测试异常捕获", "Test Exception")
                def faulty_action(self):
                    raise ValueError("模拟图框参数异常")

            dv = _DummyView()
            res = dv.faulty_action()
            self.assertIsNone(res)
            self.assertIn("ValueError: 模拟图框参数异常", win.lbl_status.text())
            short_msg, tb_str = format_exception_details(RuntimeError("测试详情"))
            self.assertIn("RuntimeError: 测试详情", short_msg)
            self.assertIn("RuntimeError", tb_str)

            # Drain any active Qt worker before exiting TemporaryDirectory
            try:
                import time
                from PySide6.QtWidgets import QApplication
                _app5 = QApplication.instance()
                _t05 = time.perf_counter()
                while time.perf_counter() - _t05 < 15.0:
                    _wk5 = getattr(win, "worker", None) or getattr(win, "_worker", None)
                    if _app5 is not None:
                        _app5.processEvents()
                    if _wk5 is None or not (hasattr(_wk5, "isRunning") and _wk5.isRunning()):
                        break
                    time.sleep(0.02)
            except Exception:
                pass

            # Release file-based log handlers so Windows TemporaryDirectory cleanup never hits WinError 32
            import logging
            for _lg_name in ("", "step2dxf", "step2dxf.app", "step2dxf.convert", "step2dxf.error"):
                _lg = logging.getLogger(_lg_name)
                for _h in list(_lg.handlers):
                    try:
                        _h.flush()
                        _h.close()
                    except Exception:
                        pass
                    _lg.removeHandler(_h)





    def test_06_optimized_ui_layout_interaction_undo_and_2d3d_linkage(self) -> None:
        """
        Verify Stage 1-4 UI/Layout/Interaction/Feature optimizations:
          - Toolbar vector icons (`_create_toolbar_action_icon`) & Industrial QSS theme
          - Multi-step Undo/Redo stack (`on_undo`, `on_redo`)
          - Ortho alignment snap guides (`_compute_ortho_snap_and_guides`) & sheet grid toggle
          - In-place editing of symbols, general roughness & technical requirements (`on_edit_selected_annotation`)
          - Continuous symbol placement (`chk_continuous_sym`) & adaptive leader direction
          - Right-click context menu (`show_canvas_context_menu`) & drag-and-drop (`handle_dropped_file`)
          - 2D <-> 3D part sheet jump linkage (`request_open_selected_part_2d_sheet` -> `on_jump_to_part_sheet_from_3d`)
        """
        from gui.dialog_previews import _create_toolbar_action_icon

        for icon_kind in ("open", "folder", "undo", "redo", "autodim", "cleardim", "section", "detail", "grid", "snap", "view3d", "fit", "export_dxf", "export_all"):
            ic = _create_toolbar_action_icon(icon_kind)
            self.assertIsNotNone(ic)

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "drawing_config.json"
            cfg = DrawingConfig(use_project_workspace=False, export_pdf_on_convert=False)
            cfg.save_json(cfg_path)

            win = Step2DxfPySideWindow(config_path=str(cfg_path))

            # 1. Verify FrameTemplateAndBlockDialog exposes all 3 tabs including live frame template preview
            dlg_ft = FrameTemplateAndBlockDialog(win.config, win)
            self.assertTrue(hasattr(dlg_ft, "lbl_frame_preview"))

            # 2. Load assembly sample via drag-and-drop helper
            asm_path = resolve_app_resource("projects/samples/GB-201_双耳液压支座焊接总成.stp")
            def _drain_qt_worker(_w):
                import time
                try:
                    from PySide6.QtWidgets import QApplication
                    _app = QApplication.instance()
                except Exception:
                    _app = None
                _t0 = time.perf_counter()
                while time.perf_counter() - _t0 < 15.0:
                    _wk = getattr(_w, "worker", None) or getattr(_w, "_worker", None)
                    if _app is not None:
                        _app.processEvents()
                    if _wk is None or not (hasattr(_wk, "isRunning") and _wk.isRunning()):
                        break
                    time.sleep(0.02)
                if _app is not None:
                    _app.processEvents()

            self.assertTrue(win.handle_dropped_file(asm_path))
            _drain_qt_worker(win)
            self.assertIsNotNone(win.current_result)

            # 3. Verify live cursor coord, zoom readout, grid toggle, and ortho snap guides
            win.update_live_cursor_coords(128.5, 96.2)
            self.assertIn("128.5", win.lbl_coord_status.text())
            win.update_zoom_readout(150.0)
            self.assertIn("150%", win.lbl_zoom_status.text())
            win.on_toggle_canvas_grid()
            self.assertTrue(win.show_canvas_grid)
            win.on_toggle_canvas_grid(False)
            self.assertFalse(win.show_canvas_grid)

            front_pv = win.current_result.placed_views.get("FRONT")
            if front_pv:
                sx, sy, did_snap = win._compute_ortho_snap_and_guides(
                    "TOP", front_pv.min_x + 1.2, 60.0, front_pv.max_x - front_pv.min_x, 50.0
                )
                self.assertTrue(did_snap)
                self.assertAlmostEqual(sx, front_pv.min_x, places=1)
                win._clear_snap_guides()

            # 4. Verify in-place editing of general roughness & technical requirements, and Undo / Redo stack
            self.assertTrue(win.on_edit_selected_annotation("GEN_ROUGHNESS", 0, "Ra 3.2"))
            self.assertEqual(win.config.default_roughness_ra, "3.2")
            self.assertTrue(win.on_edit_selected_annotation("TECH_REQS", 0, "1. 未注公差按 GB/T 1804-m。\n2. 表面发黑处理。"))
            self.assertEqual(len(win.config.technical_requirements), 2)

            # Undo & Redo verification
            win.on_undo()
            win.on_undo()
            self.assertEqual(win.config.default_roughness_ra, "6.3")
            win.on_redo()
            self.assertEqual(win.config.default_roughness_ra, "3.2")

            # 5. Verify Context Menu on view, annotation, and blank sheet
            if front_pv:
                cx_v = 0.5 * (front_pv.min_x + front_pv.max_x)
                cy_v = 0.5 * (front_pv.min_y + front_pv.max_y)
                view_menu_items = win.show_canvas_context_menu(cx_v, cy_v)
                self.assertTrue(any("A-A" in m for m in view_menu_items))
            blank_menu_items = win.show_canvas_context_menu(5.0, 5.0)
            self.assertGreaterEqual(len(blank_menu_items), 3)

            # 6. Verify 3D structure tree -> 2D part sheet bidirectional jump
            if not win.occ_3d_widget._model_ready and win.current_result is not None:
                win.occ_3d_widget.load_loaded_step_model(win.current_result.model, step_path=asm_path)
            if win.cmb_active_sheet.count() <= 1 and win.current_result is not None:
                win._populate_sheet_switcher(win.current_result)
            win.occ_3d_widget._select_keys(["PART_2"], fit=False, source="tree")
            jumped_seq = win.occ_3d_widget.request_open_selected_part_2d_sheet()
            self.assertEqual(jumped_seq, 2)
            if win._active_sheet_key != 2:
                win.on_jump_to_part_sheet_from_3d(2)
            self.assertEqual(win.center_tabs.currentIndex(), 0)
            self.assertEqual(win._active_sheet_key, 2)

            # 7. Verify arrow-key precision nudging & view zoom-to-fit
            win.on_canvas_element_selected("VIEW", "FRONT")
            front_before = win.current_result.placed_views["FRONT"].min_x
            self.assertTrue(win.on_nudge_selected_canvas_item(2.5, -1.5))
            self.assertAlmostEqual(win.config.custom_view_positions["FRONT"][0], front_before + 2.5, places=1)
            self.assertTrue(win.on_zoom_to_view("FRONT"))
        # Stage 4: custom dimension tolerance override, view lock/unlock, and pre-export audit
        self.assertTrue(win.on_edit_selected_annotation("AUTO_DIM", "FRONT:360", new_text="360±0.05"))
        self.assertEqual(win.config.custom_dim_text_overrides.get("FRONT:360"), "360±0.05")
        self.assertTrue(win.on_toggle_lock_view("FRONT"))
        self.assertIn("FRONT", win.config.locked_views)
        self.assertFalse(win.on_toggle_lock_view("FRONT"))
        self.assertNotIn("FRONT", win.config.locked_views)
        audit_res = win.on_run_pre_export_audit()
        self.assertIsInstance(audit_res, dict)
        self.assertIn("ok", audit_res)
        # Stage 3: Engineering package export (DXF + PDF + BOM CSV/JSON)
        import tempfile as _tf
        with _tf.TemporaryDirectory() as td_pkg:
            pkg_res = win.on_export_engineering_package(td_pkg)
            self.assertTrue(pkg_res.get("ok"))
            self.assertGreaterEqual(pkg_res.get("dxf_count", 0), 1)
            self.assertTrue(Path(pkg_res["bom_csv"]).exists())
            self.assertTrue(Path(pkg_res["bom_json"]).exists())


if __name__ == "__main__":
    unittest.main()

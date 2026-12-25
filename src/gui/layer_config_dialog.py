"""Layer color, linetype, lineweight, and live visual swatch configuration dialog."""

from typing import Dict, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.config_manager import (
    ACI_COLOR_SWATCHES,
    DEFAULT_LAYERS,
    STANDARD_LINETYPE_CHOICES,
    STANDARD_LINEWEIGHT_CHOICES,
    DrawingConfig,
    aci_to_hex_color,
)
from core.error_handler import safe_gui_slot
from core.i18n import tr
from gui.dialog_previews import LayerSwatchWidget, _create_color_swatch_icon
from gui.logo_icon import get_app_icon

_LAYER_ROLE_LABELS: Dict[str, Tuple[str, str]] = {
    "VISIBLE": ("可见轮廓实线", "Visible Contour"),
    "HIDDEN": ("不可见虚线", "Hidden Edges"),
    "CENTER": ("对称轴 / 中心线", "Centerlines"),
    "SECTION_HATCH": ("剖面填充线", "Section Hatch"),
    "DIMENSION": ("线性尺寸标注", "Dimensions"),
    "LEADER_GDT": ("引线与形位公差", "Leaders & GD&T"),
    "BORDER_TITLE": ("图框与标题栏", "Border & Title Block"),
}


def _safe_connect(widget, signal_name: str, slot) -> None:
    sig = getattr(widget, signal_name, None)
    if sig is not None and hasattr(sig, "connect"):
        sig.connect(slot)


class LayerConfigDialog(QDialog):
    """
    Native PySide6 Dialog for configuring the 7 standard GB/T DXF layers with live line-style previews.
    """

    def __init__(self, config: DrawingConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.lang = config.ui_language
        is_zh = self.lang == "zh_CN"
        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        self.setWindowTitle(tr("dlg_layer_title", self.lang))
        self.resize(1100, 480)
        self.setMinimumSize(940, 440)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)



        # Quick Color Presets Row
        preset_row = QHBoxLayout()
        preset_lbl = QLabel(tr("lyr_preset_label", self.lang))
        btn_preset_acad = QPushButton(tr("lyr_preset_acad", self.lang))
        btn_preset_acad.clicked.connect(self._reset_defaults)
        btn_preset_cyan = QPushButton(tr("lyr_preset_cyan", self.lang))
        btn_preset_cyan.clicked.connect(self._apply_cyan_yellow_preset)
        btn_preset_bw = QPushButton(tr("lyr_preset_bw", self.lang))
        btn_preset_bw.clicked.connect(self._apply_monochrome_preset)
        preset_row.addWidget(preset_lbl)
        preset_row.addWidget(btn_preset_acad)
        preset_row.addWidget(btn_preset_cyan)
        preset_row.addWidget(btn_preset_bw)
        preset_row.addStretch(1)
        layout.addLayout(preset_row)

        # 7-Column Table (Logic Layer, DXF Name, Color, Linetype, Lineweight, Live Preview, Visible)
        self.table = QTableWidget(len(self.config.layers), 7, self)
        if hasattr(self.table, 'verticalHeader') and self.table.verticalHeader() is not None:
            self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels([
            tr("col_logic_layer", self.lang),
            tr("col_dxf_layer", self.lang),
            tr("col_aci_color", self.lang),
            tr("col_linetype", self.lang),
            tr("col_lineweight", self.lang),
            "线型预览" if is_zh else "Line Preview",
            tr("col_visible", self.lang),
        ])
        hdr = self.table.horizontalHeader()
        hdr.setStretchLastSection(False)
        for _col, _mode in (
            (0, QHeaderView.ResizeMode.ResizeToContents),
            (1, QHeaderView.ResizeMode.ResizeToContents),
            (2, QHeaderView.ResizeMode.Stretch),
            (3, QHeaderView.ResizeMode.Stretch),
            (4, QHeaderView.ResizeMode.ResizeToContents),
            (5, QHeaderView.ResizeMode.Fixed),
            (6, QHeaderView.ResizeMode.ResizeToContents),
        ):
            if _col < self.table.columnCount():
                hdr.setSectionResizeMode(_col, _mode)
        if self.table.columnCount() > 5:
            self.table.setColumnWidth(5, 96)
        self.table.verticalHeader().setDefaultSectionSize(34)

        self._layer_keys = list(self.config.layers.keys())
        self._color_combos: Dict[int, QComboBox] = {}
        self._linetype_combos: Dict[int, QComboBox] = {}
        self._lineweight_combos: Dict[int, QComboBox] = {}
        self._swatches: Dict[int, LayerSwatchWidget] = {}
        self._vis_checkboxes: Dict[int, QCheckBox] = {}

        for row, k in enumerate(self._layer_keys):
            spec = self.config.layers[k]

            role_zh, role_en = _LAYER_ROLE_LABELS.get(k, (k, k))
            lbl_logic = f"{k} ({role_zh})" if is_zh else f"{k} ({role_en})"
            item_k = QTableWidgetItem(lbl_logic)
            item_k.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(row, 0, item_k)

            self.table.setItem(row, 1, QTableWidgetItem(spec.custom_dxf_name))

            cmb_col = QComboBox()
            sel_c_idx = 0
            for idx_c, (aci_code, lbl_zh, lbl_en, hex_c) in enumerate(ACI_COLOR_SWATCHES):
                cmb_col.addItem(_create_color_swatch_icon(hex_c), lbl_zh if is_zh else lbl_en, aci_code)
                if aci_code == int(spec.aci_color):
                    sel_c_idx = idx_c
            cmb_col.setCurrentIndex(sel_c_idx)
            self._color_combos[row] = cmb_col
            self.table.setCellWidget(row, 2, cmb_col)

            cmb_lt = QComboBox()
            sel_lt_idx = 0
            for idx_lt, (lt_code, lt_zh, lt_en) in enumerate(STANDARD_LINETYPE_CHOICES):
                cmb_lt.addItem(lt_zh if is_zh else lt_en, lt_code)
                if lt_code == spec.linetype.upper():
                    sel_lt_idx = idx_lt
            cmb_lt.setCurrentIndex(sel_lt_idx)
            self._linetype_combos[row] = cmb_lt
            self.table.setCellWidget(row, 3, cmb_lt)

            cmb_lw = QComboBox()
            sel_lw_idx = 0
            for idx_lw, (lw_code, lw_lbl) in enumerate(STANDARD_LINEWEIGHT_CHOICES):
                cmb_lw.addItem(lw_lbl, lw_code)
                if lw_code == int(spec.lineweight_100th_mm):
                    sel_lw_idx = idx_lw
            cmb_lw.setCurrentIndex(sel_lw_idx)
            self._lineweight_combos[row] = cmb_lw
            self.table.setCellWidget(row, 4, cmb_lw)

            sw_wrap = QWidget()
            sw_lay = QHBoxLayout(sw_wrap)
            sw_lay.setContentsMargins(4, 2, 4, 2)
            sw_lay.setAlignment(Qt.AlignCenter)
            swatch = LayerSwatchWidget(
                hex_color=aci_to_hex_color(int(spec.aci_color), spec.hex_color),
                linetype=spec.linetype,
                lineweight_100th_mm=int(spec.lineweight_100th_mm),
                visible=bool(spec.visible),
                width=92,
                height=22,
            )
            sw_lay.addWidget(swatch)
            self._swatches[row] = swatch
            self.table.setCellWidget(row, 5, sw_wrap)

            chk_wrap = QWidget()
            chk_lay = QHBoxLayout(chk_wrap)
            chk_lay.setContentsMargins(0, 0, 0, 0)
            chk_lay.setAlignment(Qt.AlignCenter)
            chk_v = QCheckBox()
            chk_v.setChecked(spec.visible)
            chk_lay.addWidget(chk_v)
            self._vis_checkboxes[row] = chk_v
            self.table.setCellWidget(row, 6, chk_wrap)

            # Live swatch refresh when any row setting changes
            _safe_connect(cmb_col, "currentIndexChanged", lambda *_a, r=row: self._refresh_row_swatch(r))
            _safe_connect(cmb_lt, "currentIndexChanged", lambda *_a, r=row: self._refresh_row_swatch(r))
            _safe_connect(cmb_lw, "currentIndexChanged", lambda *_a, r=row: self._refresh_row_swatch(r))
            _safe_connect(chk_v, "toggled", lambda *_a, r=row: self._refresh_row_swatch(r))

        layout.addWidget(self.table, 1)



        btn_row = QHBoxLayout()
        btn_reset = QPushButton(tr("restore_defaults", self.lang))
        btn_reset.clicked.connect(self._reset_defaults)
        btn_row.addWidget(btn_reset)
        btn_row.addStretch(1)

        self.btn_ok = QPushButton(tr("ok", self.lang))
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        self.btn_cancel = QPushButton(tr("cancel", self.lang))
        self.btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(self.btn_ok)
        btn_row.addWidget(self.btn_cancel)
        layout.addLayout(btn_row)

    def _refresh_row_swatch(self, row: int) -> None:
        if row not in self._swatches:
            return
        k = self._layer_keys[row]
        spec = self.config.layers[k]
        aci_val = int(self._color_combos[row].currentData() or spec.aci_color)
        hex_c = aci_to_hex_color(aci_val, spec.hex_color)
        lt = str(self._linetype_combos[row].currentData() or spec.linetype)
        lw = int(self._lineweight_combos[row].currentData() or spec.lineweight_100th_mm)
        vis = bool(self._vis_checkboxes[row].isChecked())
        self._swatches[row].update_swatch(hex_c, lt, lw, vis)

    def _apply_aci_map(self, aci_map: Dict[str, int]) -> None:
        for row, k in enumerate(self._layer_keys):
            if k in aci_map:
                cmb_c = self._color_combos[row]
                target_aci = aci_map[k]
                for i in range(cmb_c.count()):
                    if cmb_c.itemData(i) == target_aci:
                        cmb_c.setCurrentIndex(i)
                        break
                self._refresh_row_swatch(row)

    def _apply_cyan_yellow_preset(self) -> None:
        self._apply_aci_map({
            "VISIBLE": 7, "HIDDEN": 6, "CENTER": 1, "SECTION_HATCH": 8,
            "DIMENSION": 4, "LEADER_GDT": 2, "BORDER_TITLE": 7,
        })

    def _apply_monochrome_preset(self) -> None:
        self._apply_aci_map({
            "VISIBLE": 7, "HIDDEN": 7, "CENTER": 7, "SECTION_HATCH": 8,
            "DIMENSION": 7, "LEADER_GDT": 7, "BORDER_TITLE": 7,
        })

    def _reset_defaults(self) -> None:
        for row, k in enumerate(self._layer_keys):
            d = DEFAULT_LAYERS[k]
            self.table.item(row, 1).setText(d.custom_dxf_name)
            cmb_c = self._color_combos[row]
            for i in range(cmb_c.count()):
                if cmb_c.itemData(i) == d.aci_color:
                    cmb_c.setCurrentIndex(i)
                    break
            cmb_lt = self._linetype_combos[row]
            for i in range(cmb_lt.count()):
                if cmb_lt.itemData(i) == d.linetype:
                    cmb_lt.setCurrentIndex(i)
                    break
            cmb_lw = self._lineweight_combos[row]
            for i in range(cmb_lw.count()):
                if cmb_lw.itemData(i) == d.lineweight_100th_mm:
                    cmb_lw.setCurrentIndex(i)
                    break
            self._vis_checkboxes[row].setChecked(True)
            self._refresh_row_swatch(row)

    @safe_gui_slot('应用配置项', 'apply_to_config')
    def apply_to_config(self) -> None:
        for row, k in enumerate(self._layer_keys):
            spec = self.config.layers[k]
            spec.custom_dxf_name = self.table.item(row, 1).text().strip() or k
            aci_val = int(self._color_combos[row].currentData())
            spec.aci_color = aci_val
            spec.hex_color = aci_to_hex_color(aci_val, spec.hex_color)
            spec.linetype = str(self._linetype_combos[row].currentData())
            spec.lineweight_100th_mm = int(self._lineweight_combos[row].currentData())
            spec.visible = self._vis_checkboxes[row].isChecked()

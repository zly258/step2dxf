"""BOM / material-table customize dialog."""

from pathlib import Path
from typing import Dict, List

from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.app_paths import OUTPUT_BOM_DIR
from core.config_manager import DrawingConfig
from core.error_handler import safe_gui_slot
from core.i18n import tr
from gui.logo_icon import get_app_icon
from gui.occ_3d_viewer import export_xlsx

class BomCustomizeDialog(QDialog):
    """
    Dialog for viewing, editing, customizing, and importing/exporting the 8-column `BILL-CT`
    BOM / Material Table (`序号 | 代号 | 名称 | 数量 | 材料 | 单重(kg) | 总重(kg) | 备注`) via JSON or Excel (`.xlsx`).
    """

    def __init__(self, config: DrawingConfig, bom_items: List, workspace_bom_json: str = "", parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.lang = config.ui_language
        self.workspace_bom_json = workspace_bom_json
        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        self.setWindowTitle(tr("dlg_bom_title", self.lang))
        self.resize(860, 480)

        layout = QVBoxLayout(self)

        top_row = QHBoxLayout()
        btn_imp = QPushButton(tr("bom_btn_import_json", self.lang))
        btn_imp.clicked.connect(self._on_import_json)
        btn_exp = QPushButton(tr("bom_btn_export_json", self.lang))
        btn_exp.clicked.connect(self._on_export_json)
        btn_exp_xlsx = QPushButton(tr("bom_btn_export_xlsx", self.lang))
        btn_exp_xlsx.clicked.connect(self._on_export_excel)
        btn_add = QPushButton(tr("bom_btn_add_row", self.lang))
        btn_add.clicked.connect(self._on_add_row)
        btn_del = QPushButton(tr("bom_btn_del_row", self.lang))
        btn_del.clicked.connect(self._on_remove_row)
        top_row.addWidget(btn_imp)
        top_row.addWidget(btn_exp)
        top_row.addWidget(btn_exp_xlsx)
        top_row.addStretch(1)
        top_row.addWidget(btn_add)
        top_row.addWidget(btn_del)
        layout.addLayout(top_row)

        self.table = QTableWidget(0, 8, self)
        if hasattr(self.table, 'verticalHeader') and self.table.verticalHeader() is not None:
            self.table.verticalHeader().setVisible(False)
        self.table.setHorizontalHeaderLabels([
            tr("bom_col_seq", self.lang),
            tr("bom_col_code", self.lang),
            tr("bom_col_name", self.lang),
            tr("bom_col_qty", self.lang),
            tr("bom_col_material", self.lang),
            tr("bom_col_unit_kg", self.lang),
            tr("bom_col_total_kg", self.lang),
            tr("bom_col_remark", self.lang),
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        layout.addWidget(self.table, 1)

        rows_src = []
        if self.config.custom_bom_rows:
            rows_src = self.config.custom_bom_rows
        elif bom_items:
            for it in bom_items:
                rows_src.append({
                    "seq": it.seq,
                    "code": it.code,
                    "name": it.name,
                    "qty": it.qty,
                    "material": it.material,
                    "unit_weight_kg": f"{it.unit_weight_kg:.2f}",
                    "total_weight_kg": f"{it.total_weight_kg:.2f}",
                    "remark": getattr(it, "remark", "") or ("焊接件" if len(bom_items) > 1 else "机加工"),
                })
        self._load_rows_into_table(rows_src)

        btn_row = QHBoxLayout()
        btn_reset = QPushButton(tr("restore_defaults", self.lang))
        btn_reset.clicked.connect(self._on_reset_to_model)
        btn_row.addWidget(btn_reset)
        btn_group_std = QPushButton("标准件归类" if self.lang == "zh_CN" else "Group Std Parts")
        btn_group_std.clicked.connect(self._on_group_standard_parts)
        btn_row.addWidget(btn_group_std)
        btn_imp_bom = QPushButton("导入 CSV/Excel" if self.lang == "zh_CN" else "Import BOM")
        btn_imp_bom.clicked.connect(self._on_import_bom_file)
        btn_row.addWidget(btn_imp_bom)
        btn_exp_bom = QPushButton("导出 Excel/CSV" if self.lang == "zh_CN" else "Export BOM")
        btn_exp_bom.clicked.connect(self._on_export_bom_file)
        btn_row.addWidget(btn_exp_bom)
        btn_row.addStretch(1)
        btn_ok = QPushButton(tr("ok", self.lang))
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton(tr("cancel", self.lang))
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_ok)
        btn_row.addWidget(btn_cancel)
        layout.addLayout(btn_row)

    def _load_rows_into_table(self, rows: List[Dict]) -> None:
        self.table.setRowCount(len(rows))
        keys = ["seq", "code", "name", "qty", "material", "unit_weight_kg", "total_weight_kg", "remark"]
        for r_idx, rdict in enumerate(rows):
            for c_idx, k in enumerate(keys):
                val = str(rdict.get(k, ""))
                self.table.setItem(r_idx, c_idx, QTableWidgetItem(val))

    def _read_rows_from_table(self) -> List[Dict]:
        keys = ["seq", "code", "name", "qty", "material", "unit_weight_kg", "total_weight_kg", "remark"]
        out: List[Dict] = []
        for r in range(self.table.rowCount()):
            row_d: Dict[str, str] = {}
            for c, k in enumerate(keys):
                it = self.table.item(r, c)
                row_d[k] = it.text().strip() if it else ""
            if any(row_d.values()):
                out.append(row_d)
        return out

    def _on_add_row(self) -> None:
        r = self.table.rowCount()
        self.table.insertRow(r)
        defaults = [str(r + 1), f"PART-{r + 1}", "新增零件", "1", self.config.material_name, "1.00", "1.00", ""]
        for c, val in enumerate(defaults):
            self.table.setItem(r, c, QTableWidgetItem(val))

    def _on_remove_row(self) -> None:
        curr = self.table.currentRow()
        if curr >= 0:
            self.table.removeRow(curr)

    def _on_reset_to_model(self) -> None:
        self.config.custom_bom_rows.clear()
        self.config.custom_bom_json_path = ""
        self.accept()

    @safe_gui_slot('导入材料表 JSON', '_on_import_json')
    def _on_import_json(self) -> None:
        import json
        start_dir = str(Path(self.workspace_bom_json).parent) if self.workspace_bom_json else str(OUTPUT_BOM_DIR)
        fp, _ = QFileDialog.getOpenFileName(self, "Import BOM JSON", start_dir, "BOM JSON Files (*.json)")
        if not fp:
            return
        raw = json.loads(Path(fp).read_text(encoding="utf-8"))
        items = raw.get("items", raw) if isinstance(raw, dict) else raw
        if isinstance(items, list):
            self._load_rows_into_table(items)
            self.config.custom_bom_json_path = str(fp)

    @safe_gui_slot('导出材料表 JSON', '_on_export_json')
    def _on_export_json(self) -> None:
        import json
        OUTPUT_BOM_DIR.mkdir(parents=True, exist_ok=True)
        start_path = self.workspace_bom_json or str(OUTPUT_BOM_DIR / f"{self.config.preset_drawing_no}_bom.json")
        fp, _ = QFileDialog.getSaveFileName(self, "Export BOM JSON", start_path, "BOM JSON Files (*.json)")
        if not fp:
            return
        rows = self._read_rows_from_table()
        Path(fp).write_text(json.dumps({"items": rows}, ensure_ascii=False, indent=2), encoding="utf-8")

    @safe_gui_slot('导出材料表 Excel', '_on_export_excel')
    def _on_export_excel(self) -> None:
        OUTPUT_BOM_DIR.mkdir(parents=True, exist_ok=True)
        start_path = str(OUTPUT_BOM_DIR / f"{self.config.preset_drawing_no}_材料明细表.xlsx")
        fp, _ = QFileDialog.getSaveFileName(self, "导出材料明细表为 Excel (.xlsx)", start_path, "Excel 工作簿 (*.xlsx)")
        if not fp:
            return
        if not fp.lower().endswith(".xlsx"):
            fp += ".xlsx"
        headers = ["序号", "代号", "名称", "数量", "材料", "单重(kg)", "总重(kg)", "备注"]
        rows_dict = self._read_rows_from_table()
        keys = ["seq", "code", "name", "qty", "material", "unit_weight_kg", "total_weight_kg", "remark"]
        rows = [[r.get(k, "") for k in keys] for r in rows_dict]
        export_xlsx(fp, headers, rows)

    @safe_gui_slot('应用配置项', 'apply_to_config')
    def apply_to_config(self) -> None:
        import json
        rows = self._read_rows_from_table()
        self.config.custom_bom_rows = rows
        if self.workspace_bom_json:
            p = Path(self.workspace_bom_json)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps({"items": rows}, ensure_ascii=False, indent=2), encoding="utf-8")


    def _on_group_standard_parts(self):
        from dxf.assembly_enhancements import group_standard_parts_bom
        rows = self._read_rows_from_table()
        grouped = group_standard_parts_bom(rows)
        self._load_rows_into_table(grouped)

    def _on_import_bom_file(self):
        from PySide6.QtWidgets import QFileDialog
        from dxf.assembly_enhancements import import_bom_csv, import_bom_xlsx
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入 BOM 明细表" if self.lang == "zh_CN" else "Import BOM",
            "",
            "BOM Files (*.xlsx *.csv);;All Files (*)",
        )
        if not path:
            return
        rows = import_bom_xlsx(path) if path.lower().endswith(".xlsx") else import_bom_csv(path)
        if rows:
            self._load_rows_into_table(rows)

    def _on_export_bom_file(self):
        from PySide6.QtWidgets import QFileDialog
        from dxf.assembly_enhancements import export_bom_csv, export_bom_xlsx
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出 BOM 明细表" if self.lang == "zh_CN" else "Export BOM",
            "bom_items.xlsx",
            "Excel (*.xlsx);;CSV (*.csv)",
        )
        if not path:
            return
        rows = self._read_rows_from_table()
        if path.lower().endswith(".xlsx"):
            export_bom_xlsx(rows, path)
        else:
            export_bom_csv(rows, path)

"""Frame template, paper/margin settings, title/sign block attributes, and technical requirements dialog."""

import shutil
from pathlib import Path
from typing import Dict

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.app_paths import FRAMES_DIR, as_app_relative
from core.config_manager import (
    STANDARD_PAPER_FORMATS,
    DrawingConfig,
    resolved_dxf_template_file,
)
from core.error_handler import safe_gui_slot
from core.i18n import tr
from dxf.template_manager import (
    REVISION_BLOCK_ATTDEF_LAYOUT,
    SIGN_BLOCK_ATTDEF_LAYOUT,
    TITLE_BLOCK_ATTDEF_LAYOUT,
    create_dxf_frame_template_file,
    ensure_builtin_dxf_templates,
    parse_dxf_frame_template,
)
from gui.dialog_previews import (
    FramePreviewWidget,
    _create_frame_module_mini_icon,
    _unpack_attdef_item,
)
from gui.logo_icon import get_app_icon


def _safe_connect(widget, signal_name: str, slot) -> None:
    sig = getattr(widget, signal_name, None)
    if sig is not None and hasattr(sig, "connect"):
        sig.connect(slot)


def _safe_set_decimals(spinbox, decimals: int) -> None:
    if hasattr(spinbox, "setDecimals"):
        spinbox.setDecimals(decimals)


def _make_helper_label(text: str) -> QLabel:
    lbl = QLabel(text)
    if hasattr(lbl, "setWordWrap"):
        lbl.setWordWrap(True)
    if hasattr(lbl, "setVisible"):
        lbl.setVisible(False)
    if hasattr(lbl, "setProperty"):
        lbl.setProperty("fluentRole", "muted")
    return lbl


def _wrap_in_scroll(widget: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QFrame.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    scroll.setWidget(widget)
    return scroll


class FrameTemplateAndBlockDialog(QDialog):
    """
    Visually Guided 3-Tab Dialog for managing standalone DXF Frame Templates (`templates/frames/*.dxf`),
    paper/margin/title-block geometry, block attributes (`TITLE_BLOCK`, `REVISION_BLOCK`, `SIGN_BLOCK`),
    technical requirements, and live GB/T Sheet Zone Map preview (`lbl_frame_preview`).
    """

    def __init__(self, config: DrawingConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.lang = config.ui_language
        is_zh = self.lang == "zh_CN"
        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        self.setWindowTitle(tr("dlg_template_title", self.lang))
        self.resize(1080, 650)
        if hasattr(self, "setMinimumSize"):
            self.setMinimumSize(960, 580)

        ensure_builtin_dxf_templates(FRAMES_DIR)
        self.config.sync_block_attrs_from_fields()

        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(10)

        body_split = QHBoxLayout()
        body_split.setSpacing(12)

        tabs = QTabWidget(self)
        body_split.addWidget(tabs, 1)

        # =====================================================================
        # Tab 1: 图幅与图框模板 (Sheet Format & DXF Frame Template)
        # =====================================================================
        tab_tpl_inner = QWidget()
        lay_tpl = QVBoxLayout(tab_tpl_inner)
        lay_tpl.setSpacing(10)

        # Group A: 图框模板选择与导入
        grp_sel = QGroupBox(tr("frame_grp_select", self.lang))
        v_sel = QVBoxLayout(grp_sel)
        v_sel.setSpacing(6)
        v_sel.addWidget(_make_helper_label(
            "选择内置国标图框 DXF 或导入企业标准图框模板；系统自动解析图幅尺寸、装订边与属性块字段。"
            if is_zh
            else "Choose a built-in GB/T DXF frame or import a custom company template; sheet size, margins, and ATTDEFs are parsed automatically."
        ))

        form_sel = QFormLayout()
        form_sel.setVerticalSpacing(8)
        row_combo = QHBoxLayout()
        self.cmb_tpl = QComboBox()
        self.btn_browse_tpl = QPushButton(tr("btn_import_tpl", self.lang))
        self.btn_browse_tpl.clicked.connect(self._on_browse_dxf_template)
        row_combo.addWidget(self.cmb_tpl, 1)
        row_combo.addWidget(self.btn_browse_tpl)

        self.lbl_parsed_format = QLabel()
        self.lbl_parsed_size = QLabel()
        self.lbl_parsed_margins = QLabel()

        form_sel.addRow(tr("lbl_dxf_template", self.lang), row_combo)
        form_sel.addRow(tr("lbl_template_size", self.lang), self.lbl_parsed_size)
        form_sel.addRow(tr("frame_lbl_margins", self.lang), self.lbl_parsed_margins)
        v_sel.addLayout(form_sel)
        lay_tpl.addWidget(grp_sel)

        # Group B: 图幅方向、边距与标题栏尺寸
        grp_geom = QGroupBox("图幅参数、边距与标题栏尺寸" if is_zh else "Paper Format, Margins && Title Block Size")
        v_geom = QVBoxLayout(grp_geom)
        v_geom.setSpacing(6)
        v_geom.addWidget(_make_helper_label(
            "微调标准图幅、横竖装方向、装订边/其余边框宽度以及右下角标题栏宽高（符合 GB/T 14689）。"
            if is_zh
            else "Adjust paper size, orientation, binding/border margins, and title-block dimensions (GB/T 14689)."
        ))

        grid_geom = QGridLayout()
        grid_geom.setHorizontalSpacing(10)
        grid_geom.setVerticalSpacing(8)

        self.cmb_paper_format = QComboBox()
        for fmt_k in ("A4", "A3", "A2", "A1", "A0", "CUSTOM"):
            if fmt_k in STANDARD_PAPER_FORMATS:
                pw, ph, _ml, _mo = STANDARD_PAPER_FORMATS[fmt_k]
                self.cmb_paper_format.addItem(f"{fmt_k} ({pw:g}×{ph:g} mm)", fmt_k)
            else:
                self.cmb_paper_format.addItem("自定义 (CUSTOM)" if is_zh else "Custom (CUSTOM)", "CUSTOM")
        cur_fmt = str(getattr(self.config, "paper_format", "A3") or "A3").upper()
        for idx_f in range(self.cmb_paper_format.count()):
            if self.cmb_paper_format.itemData(idx_f) == cur_fmt:
                self.cmb_paper_format.setCurrentIndex(idx_f)
                break

        self.cmb_orientation = QComboBox()
        self.cmb_orientation.addItem("横装 (LANDSCAPE)" if is_zh else "Landscape", "LANDSCAPE")
        self.cmb_orientation.addItem("竖装 (PORTRAIT)" if is_zh else "Portrait", "PORTRAIT")
        cur_ori = str(getattr(self.config, "paper_orientation", "LANDSCAPE") or "LANDSCAPE").upper()
        self.cmb_orientation.setCurrentIndex(1 if cur_ori == "PORTRAIT" else 0)

        self.spn_margin_left = QDoubleSpinBox()
        self.spn_margin_left.setRange(5.0, 50.0)
        self.spn_margin_left.setSingleStep(1.0)
        self.spn_margin_left.setValue(float(getattr(self.config, "paper_margin_left_mm", 25.0) or 25.0))
        self.spn_margin_left.setSuffix(" mm")

        self.spn_margin_other = QDoubleSpinBox()
        self.spn_margin_other.setRange(3.0, 30.0)
        self.spn_margin_other.setSingleStep(1.0)
        self.spn_margin_other.setValue(float(getattr(self.config, "paper_margin_other_mm", 5.0) or 5.0))
        self.spn_margin_other.setSuffix(" mm")

        self.spn_tb_width = QDoubleSpinBox()
        self.spn_tb_width.setRange(100.0, 240.0)
        self.spn_tb_width.setSingleStep(5.0)
        self.spn_tb_width.setValue(float(getattr(self.config, "title_block_width_mm", 180.0) or 180.0))
        self.spn_tb_width.setSuffix(" mm")

        self.spn_tb_height = QDoubleSpinBox()
        self.spn_tb_height.setRange(24.0, 80.0)
        self.spn_tb_height.setSingleStep(2.0)
        self.spn_tb_height.setValue(float(getattr(self.config, "title_block_height_mm", 36.0) or 36.0))
        self.spn_tb_height.setSuffix(" mm")

        grid_geom.addWidget(QLabel("标准图幅:" if is_zh else "Paper Format:"), 0, 0)
        grid_geom.addWidget(self.cmb_paper_format, 0, 1)
        grid_geom.addWidget(QLabel("排版方向:" if is_zh else "Orientation:"), 0, 2)
        grid_geom.addWidget(self.cmb_orientation, 0, 3)

        grid_geom.addWidget(QLabel("左装订边:" if is_zh else "Binding Margin:"), 1, 0)
        grid_geom.addWidget(self.spn_margin_left, 1, 1)
        grid_geom.addWidget(QLabel("其余边框:" if is_zh else "Other Margins:"), 1, 2)
        grid_geom.addWidget(self.spn_margin_other, 1, 3)

        grid_geom.addWidget(QLabel("标题栏宽:" if is_zh else "Title Width:"), 2, 0)
        grid_geom.addWidget(self.spn_tb_width, 2, 1)
        grid_geom.addWidget(QLabel("标题栏高:" if is_zh else "Title Height:"), 2, 2)
        grid_geom.addWidget(self.spn_tb_height, 2, 3)

        v_geom.addLayout(grid_geom)
        lay_tpl.addWidget(grp_geom)

        # Group C: 自定义尺寸图框生成
        grp_gen = QGroupBox(tr("frame_grp_generate", self.lang))
        v_gen = QVBoxLayout(grp_gen)
        v_gen.setSpacing(6)
        v_gen.addWidget(_make_helper_label(
            "按自定义宽高快速生成并保存新的标准 DXF 图框模板文件到 templates/frames/。"
            if is_zh
            else "Generate and save a new custom-sized DXF frame template under templates/frames/."
        ))
        form_gen = QFormLayout()
        form_gen.setVerticalSpacing(8)
        self.edt_new_name = QLineEdit("GB_Custom_Frame.dxf")
        row_wh = QHBoxLayout()
        self.spn_new_w = QDoubleSpinBox()
        self.spn_new_w.setRange(150.0, 2000.0)
        self.spn_new_w.setValue(float(getattr(self.config, "paper_width_mm", 420.0) or 420.0))
        self.spn_new_w.setSuffix(tr("frame_spn_w_suffix", self.lang))
        self.spn_new_h = QDoubleSpinBox()
        self.spn_new_h.setRange(150.0, 1500.0)
        self.spn_new_h.setValue(float(getattr(self.config, "paper_height_mm", 297.0) or 297.0))
        self.spn_new_h.setSuffix(tr("frame_spn_h_suffix", self.lang))
        btn_gen_save = QPushButton(tr("frame_btn_gen_save", self.lang))
        btn_gen_save.clicked.connect(self._on_create_custom_template)
        row_wh.addWidget(self.spn_new_w, 1)
        row_wh.addWidget(self.spn_new_h, 1)
        row_wh.addWidget(btn_gen_save)
        form_gen.addRow(tr("frame_lbl_new_name", self.lang), self.edt_new_name)
        form_gen.addRow(tr("frame_lbl_custom_size", self.lang), row_wh)
        v_gen.addLayout(form_gen)
        lay_tpl.addWidget(grp_gen)
        lay_tpl.addStretch(1)

        tabs.addTab(_wrap_in_scroll(tab_tpl_inner), "1. 图幅与图框模板" if is_zh else "1. Sheet && Template")

        # =====================================================================
        # Tab 2: 标题栏与签字信息 (Title Block, Revision & Countersign Attributes)
        # =====================================================================
        tab_title_inner = QWidget()
        v_title = QVBoxLayout(tab_title_inner)
        v_title.setSpacing(10)

        grp_tb = QGroupBox("标题栏属性 (TITLE_BLOCK)" if is_zh else "Title Block Attributes (TITLE_BLOCK)")
        v_tb = QVBoxLayout(grp_tb)
        v_tb.setSpacing(6)
        v_tb.addWidget(_make_helper_label(
            "填写图号、零件名称、材料、阶段、重量及设计/审核/工艺/标准化/批准签字信息（自动写入 DXF 标题栏块 ATTRIB）。"
            if is_zh
            else "Edit drawing number, part name, material, stage, weight, and sign-off fields written to DXF TITLE_BLOCK ATTRIBs."
        ))

        grid_title = QGridLayout()
        grid_title.setHorizontalSpacing(10)
        grid_title.setVerticalSpacing(7)
        self._title_edits: Dict[str, QLineEdit] = {}
        for idx_t, item in enumerate(TITLE_BLOCK_ATTDEF_LAYOUT):
            tag, prompt_str, def_val = _unpack_attdef_item(item, self.lang)
            val = self.config.title_block_attrs.get(tag, def_val)
            edt = QLineEdit(val)
            self._title_edits[tag] = edt
            r = idx_t // 2
            c = (idx_t % 2) * 2
            grid_title.addWidget(QLabel(f"{prompt_str}:"), r, c)
            grid_title.addWidget(edt, r, c + 1)

        # Material density (for automatic weight calculation)
        self.spn_density = QDoubleSpinBox()
        self.spn_density.setRange(0.5, 25.0)
        self.spn_density.setSingleStep(0.05)
        _safe_set_decimals(self.spn_density, 2)
        cur_dens_g_cm3 = float(getattr(self.config, "steel_density_kg_mm3", 7.85e-6) or 7.85e-6) * 1e6
        self.spn_density.setValue(round(cur_dens_g_cm3, 2))
        self.spn_density.setSuffix(" g/cm³")
        next_r = (len(TITLE_BLOCK_ATTDEF_LAYOUT) + 1) // 2
        grid_title.addWidget(QLabel("材料密度:" if is_zh else "Material Density:"), next_r, 0)
        grid_title.addWidget(self.spn_density, next_r, 1)
        v_tb.addLayout(grid_title)
        v_title.addWidget(grp_tb)

        grp_r = QGroupBox(tr("tab_blk_rev", self.lang))
        v_r = QVBoxLayout(grp_r)
        v_r.setSpacing(6)
        grid_r = QGridLayout()
        grid_r.setHorizontalSpacing(10)
        grid_r.setVerticalSpacing(6)
        self._rev_edits: Dict[str, QLineEdit] = {}
        for idx_r, item in enumerate(REVISION_BLOCK_ATTDEF_LAYOUT):
            tag, prompt_str, def_val = _unpack_attdef_item(item, self.lang)
            val = self.config.revision_block_attrs.get(tag, def_val)
            edt = QLineEdit(val)
            self._rev_edits[tag] = edt
            r = idx_r // 2
            c = (idx_r % 2) * 2
            grid_r.addWidget(QLabel(f"{prompt_str}:"), r, c)
            grid_r.addWidget(edt, r, c + 1)
        v_r.addLayout(grid_r)
        v_title.addWidget(grp_r)

        grp_s = QGroupBox(tr("tab_blk_sign", self.lang))
        v_s = QVBoxLayout(grp_s)
        v_s.setSpacing(6)
        grid_s = QGridLayout()
        grid_s.setHorizontalSpacing(10)
        grid_s.setVerticalSpacing(6)
        self._sign_edits: Dict[str, QLineEdit] = {}
        for idx_s, item in enumerate(SIGN_BLOCK_ATTDEF_LAYOUT):
            tag, prompt_str, def_val = _unpack_attdef_item(item, self.lang)
            val = self.config.sign_block_attrs.get(tag, def_val)
            edt = QLineEdit(val)
            self._sign_edits[tag] = edt
            r = idx_s // 2
            c = (idx_s % 2) * 2
            grid_s.addWidget(QLabel(f"{prompt_str}:"), r, c)
            grid_s.addWidget(edt, r, c + 1)
        v_s.addLayout(grid_s)
        v_title.addWidget(grp_s)
        v_title.addStretch(1)

        tabs.addTab(_wrap_in_scroll(tab_title_inner), "2. 标题栏与签字信息" if is_zh else "2. Title && Sign-Off")

        # =====================================================================
        # Tab 3: 技术要求与附加栏 (Tech Requirements & Sheet Add-On Blocks)
        # =====================================================================
        tab_tech_inner = QWidget()
        lay_tech = QVBoxLayout(tab_tech_inner)
        lay_tech.setSpacing(10)

        grp_vis = QGroupBox("图框附加栏与标注模块开关" if is_zh else "Sheet Modules && Add-On Blocks")
        v_vis = QVBoxLayout(grp_vis)
        v_vis.setSpacing(6)
        v_vis.addWidget(_make_helper_label(
            "勾选需要显示的图框模块，右侧 GB/T 图幅分区示意图将即时高亮启用区域。"
            if is_zh
            else "Toggle sheet modules on or off; the GB/T zone map on the right updates live."
        ))

        grid_vis = QGridLayout()
        grid_vis.setHorizontalSpacing(10)
        grid_vis.setVerticalSpacing(6)

        self.chk_title = QCheckBox(tr("chk_blk_title", self.lang))
        self.chk_title.setChecked(self.config.enable_title_block)
        self.chk_bom = QCheckBox("BOM 明细表 (装配图自动生成)" if is_zh else "BOM Table (Auto for Assemblies)")
        self.chk_bom.setChecked(bool(getattr(self.config, "enable_bom_table", True)))
        self.chk_rev = QCheckBox(tr("chk_blk_rev", self.lang))
        self.chk_rev.setChecked(self.config.enable_revision_table)
        self.chk_sign = QCheckBox(tr("chk_blk_sign", self.lang))
        self.chk_sign.setChecked(self.config.enable_countersign_bar)
        self.chk_centering = QCheckBox("图框四边对中符号 (GB/T 14689)" if is_zh else "Centering Marks (GB/T 14689)")
        self.chk_centering.setChecked(bool(getattr(self.config, "enable_centering_marks", False)))
        self.chk_tech = QCheckBox(tr("chk_blk_tech", self.lang))
        self.chk_tech.setChecked(self.config.enable_tech_reqs)

        for idx_m, (m_code, chk_w, desc_txt) in enumerate([
            ("TITLE", self.chk_title, tr("frame_mod_desc_title", self.lang)),
            ("BOM", self.chk_bom, "位于标题栏正上方，自动汇总装配体零件" if is_zh else "Directly above Title Block for assemblies"),
            ("REV", self.chk_rev, tr("frame_mod_desc_rev", self.lang)),
            ("SIGN", self.chk_sign, tr("frame_mod_desc_sign", self.lang)),
            ("CENTER", self.chk_centering, "内框四边中点伸出 5mm 对中短粗线" if is_zh else "Four mid-edge alignment ticks"),
            ("TECH", self.chk_tech, tr("frame_mod_desc_tech", self.lang)),
        ]):
            card = QFrame()
            if hasattr(card, "setObjectName"):
                card.setObjectName("subCard")
            h_c = QHBoxLayout(card)
            h_c.setContentsMargins(6, 4, 6, 4)
            h_c.setSpacing(8)
            lbl_ic = QLabel()
            lbl_ic.setPixmap(_create_frame_module_mini_icon(m_code, 54, 28))
            lbl_ic.setFixedSize(54, 28)
            h_c.addWidget(lbl_ic)
            h_c.addWidget(chk_w, 1)
            grid_vis.addWidget(card, idx_m // 2, idx_m % 2)
            chk_w.toggled.connect(self._update_frame_preview_diagram)

        v_vis.addLayout(grid_vis)
        lay_tech.addWidget(grp_vis)

        # General Roughness (其余 Ra)
        grp_ra = QGroupBox("图纸右上角「其余表面粗糙度」" if is_zh else "Top-Right General Roughness (Ra)")
        v_ra = QVBoxLayout(grp_ra)
        v_ra.setSpacing(6)
        v_ra.addWidget(_make_helper_label(
            "统一标注在图框右上角（例如「其余 Ra 6.3」），表示图样中未单独注明的表面粗糙度要求。"
            if is_zh
            else "Placed at the top-right corner of the sheet for all surfaces not individually specified."
        ))
        row_ra = QHBoxLayout()
        self.cmb_gen_roughness = QComboBox()
        for ra_val, ra_lbl_zh, ra_lbl_en in [
            ("1.6", "Ra 1.6 (精车 / 精铣配合面)", "Ra 1.6 (Fine Machined)"),
            ("3.2", "Ra 3.2 (半精加工 / 常见贴合面)", "Ra 3.2 (Semi-Finish)"),
            ("6.3", "Ra 6.3 (常规机械加工默认)", "Ra 6.3 (Standard Machined)"),
            ("12.5", "Ra 12.5 (粗加工 / 非配合面)", "Ra 12.5 (Rough Machined)"),
            ("25", "Ra 25 (铸件 / 锻件毛坯面)", "Ra 25 (Cast / Forged)"),
        ]:
            self.cmb_gen_roughness.addItem(ra_lbl_zh if is_zh else ra_lbl_en, ra_val)
        cur_ra = str(getattr(self.config, "default_roughness_ra", "6.3") or "6.3").strip()
        for i_ra in range(self.cmb_gen_roughness.count()):
            if self.cmb_gen_roughness.itemData(i_ra) == cur_ra:
                self.cmb_gen_roughness.setCurrentIndex(i_ra)
                break
        _safe_connect(self.cmb_gen_roughness, "currentIndexChanged", self._update_frame_preview_diagram)
        row_ra.addWidget(QLabel("其余 Ra 默认值:" if is_zh else "General Ra Value:"))
        row_ra.addWidget(self.cmb_gen_roughness, 1)
        v_ra.addLayout(row_ra)
        lay_tech.addWidget(grp_ra)

        # Technical Requirements Text Editor
        grp_t = QGroupBox(tr("chk_blk_tech", self.lang))
        v_t = QVBoxLayout(grp_t)
        v_t.setSpacing(6)
        v_t.addWidget(_make_helper_label(
            "每行一条技术要求，自动按序号排版在图纸右侧空白区；留空则沿用默认国标未注公差条款。"
            if is_zh
            else "Enter one technical requirement per line; placed automatically in the sheet's tech-notes zone."
        ))
        self.txt_tech = QPlainTextEdit("\n".join(self.config.technical_requirements))
        self.txt_tech.setMinimumHeight(120)
        v_t.addWidget(self.txt_tech)
        lay_tech.addWidget(grp_t)
        lay_tech.addStretch(1)

        tabs.addTab(_wrap_in_scroll(tab_tech_inner), "3. 技术要求与附加栏" if is_zh else "3. Tech Notes && Blocks")

        # =====================================================================
        # Persistent Right Panel: Live Annotated GB/T Sheet Zone Map Preview
        # =====================================================================
        right_panel = QFrame()
        if hasattr(right_panel, "setObjectName"):
            right_panel.setObjectName("panelCard")
        right_panel.setFixedWidth(300)
        v_right = QVBoxLayout(right_panel)
        v_right.setContentsMargins(10, 10, 10, 10)
        v_right.setSpacing(8)

        lbl_prev_title = QLabel("图幅布局示意" if is_zh else "Sheet Layout Preview")
        if hasattr(lbl_prev_title, "setProperty"):
            lbl_prev_title.setProperty("fluentRole", "title")
        v_right.addWidget(lbl_prev_title)

        # Keep attribute name `lbl_frame_preview` for full compatibility with tests
        self.lbl_frame_preview = FramePreviewWidget(width=342, height=240, lang=self.lang, parent=right_panel)
        v_right.addWidget(self.lbl_frame_preview, 0, Qt.AlignCenter)
        v_right.addStretch(1)

        body_split.addWidget(right_panel, 0)
        main_layout.addLayout(body_split, 1)

        # Bottom Dialog Buttons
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
        main_layout.addLayout(btn_row)

        self._populate_template_list()
        self.cmb_tpl.currentIndexChanged.connect(self._on_template_combo_changed)
        _safe_connect(self.cmb_paper_format, "currentIndexChanged", self._on_paper_format_changed)
        _safe_connect(self.cmb_orientation, "currentIndexChanged", self._update_frame_preview_diagram)
        _safe_connect(self.spn_margin_left, "valueChanged", self._update_frame_preview_diagram)
        _safe_connect(self.spn_margin_other, "valueChanged", self._update_frame_preview_diagram)
        _safe_connect(self.spn_new_w, "valueChanged", self._update_frame_preview_diagram)
        _safe_connect(self.spn_new_h, "valueChanged", self._update_frame_preview_diagram)
        self._on_template_combo_changed()

    def _populate_template_list(self) -> None:
        self.cmb_tpl.blockSignals(True)
        self.cmb_tpl.clear()
        tpl_dir = FRAMES_DIR
        files = sorted(tpl_dir.glob("*.dxf")) if tpl_dir.exists() else []
        curr = resolved_dxf_template_file(self.config)
        if curr.exists() and curr not in files:
            files.append(curr)

        sel_idx = 0
        for idx, fp in enumerate(files):
            meta = parse_dxf_frame_template(fp)
            self.cmb_tpl.addItem(f"{fp.name}  [{meta.paper_format} {meta.paper_width_mm:g}×{meta.paper_height_mm:g}mm]", as_app_relative(fp))
            if fp.name.lower() == curr.name.lower():
                sel_idx = idx
        self.cmb_tpl.setCurrentIndex(sel_idx)
        self.cmb_tpl.blockSignals(False)

    def _on_paper_format_changed(self, *_args) -> None:
        fmt = str(self.cmb_paper_format.currentData() or "A3").upper()
        if fmt in STANDARD_PAPER_FORMATS:
            pw, ph, ml, mo = STANDARD_PAPER_FORMATS[fmt]
            self.spn_new_w.setValue(pw)
            self.spn_new_h.setValue(ph)
            self.spn_margin_left.setValue(ml)
            self.spn_margin_other.setValue(mo)
        self._update_frame_preview_diagram()

    def _update_frame_preview_diagram(self, *_args) -> None:
        path_str = self.cmb_tpl.currentData() or self.config.dxf_template_file
        meta = parse_dxf_frame_template(path_str)
        pw = float(self.spn_new_w.value()) if float(self.spn_new_w.value()) > 0 else meta.paper_width_mm
        ph = float(self.spn_new_h.value()) if float(self.spn_new_h.value()) > 0 else meta.paper_height_mm
        ori = str(self.cmb_orientation.currentData() or meta.orientation or "LANDSCAPE").upper()
        if ori == "PORTRAIT" and pw > ph:
            pw, ph = ph, pw
        elif ori == "LANDSCAPE" and ph > pw:
            pw, ph = ph, pw
        fmt_lbl = str(self.cmb_paper_format.currentData() or meta.paper_format or "A3")
        ml = float(self.spn_margin_left.value()) if float(self.spn_margin_left.value()) > 0 else meta.margin_left_mm
        mo = float(self.spn_margin_other.value()) if float(self.spn_margin_other.value()) > 0 else meta.margin_other_mm
        ra_str = str(self.cmb_gen_roughness.currentData() or getattr(self.config, "default_roughness_ra", "6.3"))
        self.lbl_frame_preview.update_preview(
            paper_format=fmt_lbl,
            paper_w=pw,
            paper_h=ph,
            margin_left=ml,
            margin_other=mo,
            show_title=self.chk_title.isChecked(),
            show_rev=self.chk_rev.isChecked(),
            show_sign=self.chk_sign.isChecked(),
            show_tech=self.chk_tech.isChecked(),
            show_bom=self.chk_bom.isChecked(),
            show_centering=self.chk_centering.isChecked(),
            roughness_ra=ra_str,
            lang=self.lang,
        )

    def _on_template_combo_changed(self) -> None:
        path_str = self.cmb_tpl.currentData() or self.config.dxf_template_file
        meta = parse_dxf_frame_template(path_str)
        self.lbl_parsed_format.setText(meta.paper_format)
        self.lbl_parsed_size.setText(f"{meta.paper_format} ({meta.paper_width_mm:g} × {meta.paper_height_mm:g} mm, {meta.orientation})")
        self.lbl_parsed_margins.setText(f"Left={meta.margin_left_mm:g} mm, Top/Right/Bottom={meta.margin_other_mm:g} mm")

        self.cmb_paper_format.blockSignals(True)
        for idx_f in range(self.cmb_paper_format.count()):
            if self.cmb_paper_format.itemData(idx_f) == str(meta.paper_format).upper():
                self.cmb_paper_format.setCurrentIndex(idx_f)
                break
        self.cmb_paper_format.blockSignals(False)
        self.cmb_orientation.blockSignals(True)
        self.cmb_orientation.setCurrentIndex(1 if str(meta.orientation).upper() == "PORTRAIT" else 0)
        self.cmb_orientation.blockSignals(False)
        self.spn_new_w.setValue(float(meta.paper_width_mm))
        self.spn_new_h.setValue(float(meta.paper_height_mm))
        self.spn_margin_left.setValue(float(meta.margin_left_mm))
        self.spn_margin_other.setValue(float(meta.margin_other_mm))

        for tag, def_val in meta.title_attdefs.items():
            if tag in self._title_edits and not self._title_edits[tag].text().strip():
                self._title_edits[tag].setText(def_val)
        for tag, def_val in meta.rev_attdefs.items():
            if tag in self._rev_edits and not self._rev_edits[tag].text().strip():
                self._rev_edits[tag].setText(def_val)
        for tag, def_val in meta.sign_attdefs.items():
            if tag in self._sign_edits and not self._sign_edits[tag].text().strip():
                self._sign_edits[tag].setText(def_val)
        self._update_frame_preview_diagram()

    @safe_gui_slot('导入自定义图框模板', '_on_browse_dxf_template')
    def _on_browse_dxf_template(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            tr("act_import_template", self.lang),
            str(FRAMES_DIR),
            "DXF Frame Templates (*.dxf *.DXF)",
        )
        if not fp:
            return
        src = Path(fp)
        dst = FRAMES_DIR / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.resolve() != dst.resolve():
            shutil.copyfile(src, dst)
        self.config.dxf_template_file = as_app_relative(dst)
        self._populate_template_list()
        self._on_template_combo_changed()

    @safe_gui_slot('新建保存自定义图框模板', '_on_create_custom_template')
    def _on_create_custom_template(self) -> None:
        name = self.edt_new_name.text().strip() or "GB_Custom_Frame.dxf"
        if not name.lower().endswith(".dxf"):
            name += ".dxf"
        out_p = FRAMES_DIR / name
        w = float(self.spn_new_w.value())
        h = float(self.spn_new_h.value())
        ml = float(self.spn_margin_left.value()) or 25.0
        mo = float(self.spn_margin_other.value()) or 10.0
        create_dxf_frame_template_file(
            output_path=out_p,
            paper_format="CUSTOM",
            width_mm=w,
            height_mm=h,
            margin_left_mm=ml,
            margin_other_mm=mo,
        )
        self.config.dxf_template_file = as_app_relative(out_p)
        self._populate_template_list()
        self._on_template_combo_changed()

    def _reset_defaults(self) -> None:
        self.config.dxf_template_file = "templates/frames/GB_A3_Horizontal.dxf"
        self.chk_title.setChecked(True)
        self.chk_bom.setChecked(True)
        self.chk_rev.setChecked(True)
        self.chk_sign.setChecked(True)
        self.chk_centering.setChecked(False)
        self.chk_tech.setChecked(True)
        self.spn_tb_width.setValue(180.0)
        self.spn_tb_height.setValue(36.0)
        self.spn_density.setValue(7.85)
        for i_ra in range(self.cmb_gen_roughness.count()):
            if self.cmb_gen_roughness.itemData(i_ra) == "6.3":
                self.cmb_gen_roughness.setCurrentIndex(i_ra)
                break
        for item in TITLE_BLOCK_ATTDEF_LAYOUT:
            tag, _p, def_val = _unpack_attdef_item(item, self.lang)
            if tag in self._title_edits:
                self._title_edits[tag].setText(def_val)
        for item in REVISION_BLOCK_ATTDEF_LAYOUT:
            tag, _p, def_val = _unpack_attdef_item(item, self.lang)
            if tag in self._rev_edits:
                self._rev_edits[tag].setText(def_val)
        for item in SIGN_BLOCK_ATTDEF_LAYOUT:
            tag, _p, def_val = _unpack_attdef_item(item, self.lang)
            if tag in self._sign_edits:
                self._sign_edits[tag].setText(def_val)
        self._populate_template_list()
        self._on_template_combo_changed()

    @safe_gui_slot('应用配置项', 'apply_to_config')
    def apply_to_config(self) -> None:
        tpl_path = self.cmb_tpl.currentData() or self.config.dxf_template_file
        self.config.dxf_template_file = as_app_relative(tpl_path)
        meta = parse_dxf_frame_template(tpl_path)
        self.config.paper_format = str(self.cmb_paper_format.currentData() or meta.paper_format)
        self.config.paper_width_mm = float(self.spn_new_w.value()) or meta.paper_width_mm
        self.config.paper_height_mm = float(self.spn_new_h.value()) or meta.paper_height_mm
        self.config.paper_margin_left_mm = float(self.spn_margin_left.value()) or meta.margin_left_mm
        self.config.paper_margin_other_mm = float(self.spn_margin_other.value()) or meta.margin_other_mm
        self.config.paper_orientation = str(self.cmb_orientation.currentData() or meta.orientation)
        self.config.title_block_width_mm = float(self.spn_tb_width.value()) or 180.0
        self.config.title_block_height_mm = float(self.spn_tb_height.value()) or 36.0
        self.config.steel_density_kg_mm3 = float(self.spn_density.value()) * 1e-6

        self.config.enable_title_block = self.chk_title.isChecked()
        self.config.enable_bom_table = self.chk_bom.isChecked()
        self.config.enable_revision_table = self.chk_rev.isChecked()
        self.config.enable_countersign_bar = self.chk_sign.isChecked()
        self.config.enable_centering_marks = self.chk_centering.isChecked()
        self.config.enable_tech_reqs = self.chk_tech.isChecked()
        self.config.default_roughness_ra = str(self.cmb_gen_roughness.currentData() or "6.3")

        for tag, edt in self._title_edits.items():
            self.config.title_block_attrs[tag] = edt.text().strip()
        for tag, edt in self._rev_edits.items():
            self.config.revision_block_attrs[tag] = edt.text().strip()
        for tag, edt in self._sign_edits.items():
            self.config.sign_block_attrs[tag] = edt.text().strip()

        self.config.sync_fields_from_block_attrs()
        lines = [ln.strip() for ln in self.txt_tech.toPlainText().splitlines() if ln.strip()]
        if lines:
            self.config.technical_requirements = lines


FrameCustomizeDialog = FrameTemplateAndBlockDialog

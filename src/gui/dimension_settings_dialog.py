"""Dimension, style, auto-dimensioning rules, and export settings dialog."""

import shutil
from pathlib import Path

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
    QHeaderView,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.app_paths import FRAMES_DIR, SYMBOLS_DIR, open_directory_in_os
from core.config_manager import DrawingConfig
from core.error_handler import safe_gui_slot
from core.i18n import tr
from core.presets import apply_engineering_preset, list_engineering_presets
from dxf.symbol_manager import (
    BUILTIN_SYMBOL_TEMPLATES,
    ensure_builtin_dxf_symbol_templates,
    write_dxf_symbol_template_file,
)
from dxf.template_manager import ensure_builtin_dxf_templates, parse_dxf_frame_template
from gui.dialog_previews import (
    DimensionPreviewWidget,
    _create_dim_symbol_preview_pixmap,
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


class DimensionSettingsDialog(QDialog):
    """
    Visually Guided 3-Tab Dialog for Dimension Styling, Auto-Dimensioning Rules & Export Settings:
      - Tab 1: 样式与符号 (Style & Terminators) — ARROW / OBLIQUE terminators, extension lines,
               base/track spacing, text height/width/gap, and precision.
      - Tab 2: 自动标注规则 (Auto-Dimensioning Rules) — basic dimension & symbol cards,
               max dims/avoidance, PCD, hole table, broken view, closed-chain, fit tolerance,
               assembly policy, and redundant-view pruning.
      - Tab 3: 字体与导出格式 (Fonts & Export) — DXF R12/R2010, font presets, paper space viewport,
               color scheme, paper/layout ratios, PDF/PNG delivery, and DXF symbol templates.
      - Persistent right-hand live annotated `DimensionPreviewWidget` + legend.
    """

    def __init__(self, config: DrawingConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.lang = config.ui_language
        is_zh = self.lang == "zh_CN"
        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        self.setWindowTitle(tr("dlg_dim_title", self.lang))
        self.resize(1080, 650)
        if hasattr(self, "setMinimumSize"):
            self.setMinimumSize(960, 580)

        ensure_builtin_dxf_templates(FRAMES_DIR)
        ensure_builtin_dxf_symbol_templates(SYMBOLS_DIR)

        main_lay = QVBoxLayout(self)
        main_lay.setSpacing(10)

        # One-click Engineering Presets Bar
        preset_bar = QHBoxLayout()
        preset_bar.setSpacing(6)
        lbl_pb = QLabel("快速套用预设:" if is_zh else "Quick Presets:")
        if hasattr(lbl_pb, "setProperty"):
            lbl_pb.setProperty("fluentRole", "title")
        preset_bar.addWidget(lbl_pb)
        for _pr in list_engineering_presets():
            _btn_p = QPushButton(_pr.label(self.lang))
            if hasattr(_btn_p, "setToolTip"):
                _btn_p.setToolTip(_pr.description(self.lang))
            _btn_p.clicked.connect(lambda _chk=False, _c=_pr.code: self._apply_quick_preset(_c))
            preset_bar.addWidget(_btn_p)
        preset_bar.addStretch(1)
        main_lay.addLayout(preset_bar)

        body_split = QHBoxLayout()
        body_split.setSpacing(12)

        tabs = QTabWidget(self)
        body_split.addWidget(tabs, 1)

        # =====================================================================
        # Tab 1: 样式与符号 (Style & Terminators)
        # =====================================================================
        tab_style_inner = QWidget()
        lay_style = QVBoxLayout(tab_style_inner)
        lay_style.setSpacing(10)

        # Group A: 起止符号与几何
        grp_term = QGroupBox("起止符号与几何" if is_zh else "Terminators && Dimension Geometry")
        v_term = QVBoxLayout(grp_term)
        v_term.setSpacing(6)


        grid_term = QGridLayout()
        grid_term.setHorizontalSpacing(8)
        grid_term.setVerticalSpacing(6)
        if hasattr(grid_term, 'setColumnStretch'):
            grid_term.setColumnStretch(1, 1)
            grid_term.setColumnStretch(3, 1)

        self.cmb_terminator_style = QComboBox()
        self.cmb_terminator_style.addItem(
            "实心闭合箭头 (ARROW)" if is_zh else "Filled Closed Arrow (ARROW)", "ARROW"
        )
        self.cmb_terminator_style.addItem(
            "45° 短斜线 (OBLIQUE)" if is_zh else "45° Oblique Tick (OBLIQUE)", "OBLIQUE"
        )
        cur_term = str(getattr(self.config, "dim_terminator_style", "ARROW") or "ARROW").upper()
        self.cmb_terminator_style.setCurrentIndex(1 if cur_term == "OBLIQUE" else 0)

        self.spn_arrow_len = QDoubleSpinBox()
        self.spn_arrow_len.setRange(1.5, 10.0)
        self.spn_arrow_len.setSingleStep(0.2)
        _safe_set_decimals(self.spn_arrow_len, 2)
        self.spn_arrow_len.setValue(float(getattr(self.config, "arrow_length_mm", 4.2) or 4.2))
        self.spn_arrow_len.setSuffix(" mm")

        self.spn_arrow_w = QDoubleSpinBox()
        self.spn_arrow_w.setRange(0.5, 4.0)
        self.spn_arrow_w.setSingleStep(0.1)
        _safe_set_decimals(self.spn_arrow_w, 2)
        self.spn_arrow_w.setValue(float(getattr(self.config, "arrow_width_mm", 1.25) or 1.25))
        self.spn_arrow_w.setSuffix(" mm")

        self.cmb_ext_line_mode = QComboBox()
        self.cmb_ext_line_mode.addItem(
            "延伸到模型轮廓 (贴合 TOUCH)" if is_zh else "Extend to Contour (TOUCH)", "TOUCH"
        )
        self.cmb_ext_line_mode.addItem(
            "距模型轮廓留间隙 (国标 GAP)" if is_zh else "Gap from Contour (GAP)", "GAP"
        )
        cur_em = str(getattr(self.config, "dim_ext_line_mode", "TOUCH") or "TOUCH").upper()
        self.cmb_ext_line_mode.setCurrentIndex(1 if cur_em == "GAP" else 0)

        self.spn_ext_off = QDoubleSpinBox()
        self.spn_ext_off.setRange(0.0, 5.0)
        self.spn_ext_off.setSingleStep(0.5)
        self.spn_ext_off.setValue(float(getattr(self.config, "ext_line_offset_mm", 1.5)))
        self.spn_ext_off.setSuffix(" mm")

        self.spn_ext_extend = QDoubleSpinBox()
        self.spn_ext_extend.setRange(0.5, 6.0)
        self.spn_ext_extend.setSingleStep(0.5)
        self.spn_ext_extend.setValue(float(getattr(self.config, "ext_line_extend_mm", 2.0) or 2.0))
        self.spn_ext_extend.setSuffix(" mm")

        self.spn_base_off = QDoubleSpinBox()
        self.spn_base_off.setRange(6.0, 22.0)
        self.spn_base_off.setSingleStep(0.5)
        self.spn_base_off.setValue(float(getattr(self.config, "dim_base_offset_mm", 10.0) or 10.0))
        self.spn_base_off.setSuffix(" mm")

        self.spn_track_step = QDoubleSpinBox()
        self.spn_track_step.setRange(5.0, 16.0)
        self.spn_track_step.setSingleStep(0.5)
        self.spn_track_step.setValue(float(getattr(self.config, "dim_track_step_mm", 9.0) or 9.0))
        self.spn_track_step.setSuffix(" mm")

        self.spn_centerline_overshoot = QDoubleSpinBox()
        self.spn_centerline_overshoot.setRange(1.0, 10.0)
        self.spn_centerline_overshoot.setSingleStep(0.5)
        self.spn_centerline_overshoot.setValue(float(getattr(self.config, "centerline_overshoot_mm", 3.0) or 3.0))
        self.spn_centerline_overshoot.setSuffix(" mm")

        grid_term.addWidget(QLabel("标注起止符号:" if is_zh else "Terminator Style:"), 0, 0)
        grid_term.addWidget(self.cmb_terminator_style, 0, 1, 1, 3)

        grid_term.addWidget(QLabel("箭头/斜线长度:" if is_zh else "Arrow/Tick Length:"), 1, 0)
        grid_term.addWidget(self.spn_arrow_len, 1, 1)
        grid_term.addWidget(QLabel("箭头宽度:" if is_zh else "Arrow Width:"), 1, 2)
        grid_term.addWidget(self.spn_arrow_w, 1, 3)

        grid_term.addWidget(QLabel("尺寸界线模式:" if is_zh else "Ext Line Mode:"), 2, 0)
        grid_term.addWidget(self.cmb_ext_line_mode, 2, 1, 1, 3)

        grid_term.addWidget(QLabel(tr("lbl_ext_offset", self.lang)), 3, 0)
        grid_term.addWidget(self.spn_ext_off, 3, 1)
        grid_term.addWidget(QLabel("界线超出量:" if is_zh else "Ext Overshoot:"), 3, 2)
        grid_term.addWidget(self.spn_ext_extend, 3, 3)

        grid_term.addWidget(QLabel(tr("lbl_base_offset", self.lang)), 4, 0)
        grid_term.addWidget(self.spn_base_off, 4, 1)
        grid_term.addWidget(QLabel(tr("lbl_track_step", self.lang)), 4, 2)
        grid_term.addWidget(self.spn_track_step, 4, 3)

        grid_term.addWidget(QLabel("中心线超出量:" if is_zh else "Centerline Overshoot:"), 5, 0)
        grid_term.addWidget(self.spn_centerline_overshoot, 5, 1)

        v_term.addLayout(grid_term)
        lay_style.addWidget(grp_term)

        # Group B: 文字与精度
        grp_text = QGroupBox("文字与精度" if is_zh else "Typography && Precision")
        v_text = QVBoxLayout(grp_text)
        v_text.setSpacing(6)


        grid_text = QGridLayout()
        grid_text.setHorizontalSpacing(8)
        grid_text.setVerticalSpacing(6)
        if hasattr(grid_text, 'setColumnStretch'):
            grid_text.setColumnStretch(1, 1)
            grid_text.setColumnStretch(3, 1)

        self.spn_dim_font = QDoubleSpinBox()
        self.spn_dim_font.setRange(2.5, 6.5)
        self.spn_dim_font.setSingleStep(0.5)
        self.spn_dim_font.setValue(float(getattr(self.config, "text_height_mm", 4.8) or 4.8))
        self.spn_dim_font.setSuffix(" mm")
        # Preserve alias `spn_text_h` alongside `spn_dim_font`
        self.spn_text_h = self.spn_dim_font

        self.spn_title_font = QDoubleSpinBox()
        self.spn_title_font.setRange(2.5, 6.5)
        self.spn_title_font.setSingleStep(0.5)
        self.spn_title_font.setValue(float(getattr(self.config, "title_text_height_mm", 4.6) or 4.6))
        self.spn_title_font.setSuffix(" mm")

        self.spn_tech_font = QDoubleSpinBox()
        self.spn_tech_font.setRange(2.5, 6.5)
        self.spn_tech_font.setSingleStep(0.5)
        self.spn_tech_font.setValue(float(getattr(self.config, "tech_text_height_mm", 4.0) or 4.0))
        self.spn_tech_font.setSuffix(" mm")

        self.spn_text_width_factor = QDoubleSpinBox()
        self.spn_text_width_factor.setRange(0.5, 1.2)
        self.spn_text_width_factor.setSingleStep(0.05)
        _safe_set_decimals(self.spn_text_width_factor, 2)
        self.spn_text_width_factor.setValue(float(getattr(self.config, "text_width_factor", 0.80) or 0.80))

        self.spn_text_gap = QDoubleSpinBox()
        self.spn_text_gap.setRange(0.2, 3.0)
        self.spn_text_gap.setSingleStep(0.1)
        _safe_set_decimals(self.spn_text_gap, 2)
        self.spn_text_gap.setValue(float(getattr(self.config, "text_gap_mm", 0.70) or 0.70))
        self.spn_text_gap.setSuffix(" mm")

        self.cmb_lin_prec = QComboBox()
        for p_idx, p_lbl in [(0, tr("dimset_prec_int", self.lang)), (1, "0.1"), (2, "0.01"), (3, "0.001")]:
            self.cmb_lin_prec.addItem(p_lbl, p_idx)
        self.cmb_lin_prec.setCurrentIndex(max(0, min(3, int(self.config.linear_precision))))

        self.cmb_ang_prec = QComboBox()
        for p_idx, p_lbl in [(0, "0°"), (1, "0.1°"), (2, "0.01°")]:
            self.cmb_ang_prec.addItem(p_lbl, p_idx)
        self.cmb_ang_prec.setCurrentIndex(max(0, min(2, int(self.config.angle_precision))))

        self.chk_strip_zeros = QCheckBox(tr("chk_strip_zeros", self.lang))
        self.chk_strip_zeros.setChecked(self.config.strip_trailing_zeros)

        grid_text.addWidget(QLabel("基准字高 (H):" if is_zh else "Base Text Height:"), 0, 0)
        grid_text.addWidget(self.spn_dim_font, 0, 1)
        grid_text.addWidget(QLabel("字宽系数:" if is_zh else "Width Factor:"), 0, 2)
        grid_text.addWidget(self.spn_text_width_factor, 0, 3)

        grid_text.addWidget(QLabel("标题栏字高:" if is_zh else "Title Text Height:"), 1, 0)
        grid_text.addWidget(self.spn_title_font, 1, 1)
        grid_text.addWidget(QLabel("技术要求字高:" if is_zh else "Tech Text Height:"), 1, 2)
        grid_text.addWidget(self.spn_tech_font, 1, 3)

        grid_text.addWidget(QLabel("文字间隙:" if is_zh else "Text Gap:"), 2, 0)
        grid_text.addWidget(self.spn_text_gap, 2, 1)
        grid_text.addWidget(self.chk_strip_zeros, 2, 2, 1, 2)

        grid_text.addWidget(QLabel(tr("lbl_linear_prec", self.lang)), 3, 0)
        grid_text.addWidget(self.cmb_lin_prec, 3, 1)
        grid_text.addWidget(QLabel(tr("lbl_angle_prec", self.lang)), 3, 2)
        grid_text.addWidget(self.cmb_ang_prec, 3, 3)

        v_text.addLayout(grid_text)
        lay_style.addWidget(grp_text)
        lay_style.addStretch(1)

        tabs.addTab(_wrap_in_scroll(tab_style_inner), "1. 样式与符号" if is_zh else "1. Style && Terminators")

        # =====================================================================
        # Tab 2: 自动标注规则 (Auto-Dimensioning Rules)
        # =====================================================================
        tab_rules_inner = QWidget()
        lay_rules = QVBoxLayout(tab_rules_inner)
        lay_rules.setSpacing(10)

        # Group A: 基础尺寸项
        grp_feat = QGroupBox("基础尺寸项与工程符号" if is_zh else "Basic Dimensions && Symbols")
        v_feat = QVBoxLayout(grp_feat)
        v_feat.setSpacing(6)

        top_sel_row = QHBoxLayout()
        lbl_feat_desc = _make_helper_label(
            "勾选自动提取的尺寸类型与工程符号；可根据零件复杂度限制每视图最大标注数并开启智能避让。"
            if is_zh
            else "Select dimension categories and engineering symbols to auto-generate, plus per-view limits and collision avoidance."
        )
        btn_sel_all = QPushButton(tr("dimset_btn_sel_all", self.lang))
        btn_sel_all.clicked.connect(lambda: self._set_all_feature_checks(True))
        btn_sel_basic = QPushButton(tr("dimset_btn_sel_basic", self.lang))
        btn_sel_basic.clicked.connect(self._set_basic_feature_checks)
        top_sel_row.addWidget(lbl_feat_desc, 1)
        top_sel_row.addWidget(btn_sel_all)
        top_sel_row.addWidget(btn_sel_basic)
        v_feat.addLayout(top_sel_row)

        grid_feat = QGridLayout()
        grid_feat.setHorizontalSpacing(10)
        grid_feat.setVerticalSpacing(6)

        self.chk_overall = QCheckBox(tr("chk_dim_overall", self.lang))
        self.chk_overall.setChecked(self.config.dim_enable_overall)
        self.chk_steps = QCheckBox(tr("chk_dim_steps", self.lang))
        self.chk_steps.setChecked(self.config.dim_enable_steps)
        self.chk_hole_pos = QCheckBox(tr("chk_dim_hole_pos", self.lang))
        self.chk_hole_pos.setChecked(self.config.dim_enable_hole_pos)
        self.chk_hole_dia = QCheckBox(tr("chk_dim_hole_dia", self.lang))
        self.chk_hole_dia.setChecked(self.config.dim_enable_hole_dia)
        self.chk_radius = QCheckBox(tr("chk_dim_radius", self.lang))
        self.chk_radius.setChecked(self.config.dim_enable_radius)
        self.chk_chamfer = QCheckBox(tr("chk_dim_chamfer", self.lang))
        self.chk_chamfer.setChecked(self.config.dim_enable_chamfer)
        self.chk_roughness = QCheckBox(tr("dimset_chk_roughness", self.lang))
        self.chk_roughness.setChecked(getattr(self.config, "enable_roughness_symbols", True))
        self.chk_gdt = QCheckBox(tr("dimset_chk_gdt", self.lang))
        self.chk_gdt.setChecked(getattr(self.config, "enable_gdt_annotations", False))
        self.chk_welding = QCheckBox(tr("dimset_chk_welding", self.lang))
        self.chk_welding.setChecked(getattr(self.config, "enable_welding_symbols", False))
        self.chk_balloons = QCheckBox(tr("dimset_chk_balloons", self.lang))
        self.chk_balloons.setChecked(getattr(self.config, "enable_bom_balloons", True))

        feature_cards = [
            ("OVERALL", self.chk_overall),
            ("STEPS", self.chk_steps),
            ("HOLE_POS", self.chk_hole_pos),
            ("HOLE_DIA", self.chk_hole_dia),
            ("RADIUS", self.chk_radius),
            ("CHAMFER", self.chk_chamfer),
            ("ROUGHNESS", self.chk_roughness),
            ("GDT", self.chk_gdt),
            ("WELDING", self.chk_welding),
            ("BALLOON", self.chk_balloons),
        ]
        for idx_f, (k_code, chk_w) in enumerate(feature_cards):
            card = QFrame()
            if hasattr(card, "setObjectName"):
                card.setObjectName("subCard")
            h_card = QHBoxLayout(card)
            h_card.setContentsMargins(6, 4, 6, 4)
            h_card.setSpacing(8)
            lbl_pix = QLabel()
            lbl_pix.setPixmap(_create_dim_symbol_preview_pixmap(k_code, 68, 34))
            lbl_pix.setFixedSize(68, 34)
            h_card.addWidget(lbl_pix)
            h_card.addWidget(chk_w, 1)
            grid_feat.addWidget(card, idx_f // 2, idx_f % 2)

        v_feat.addLayout(grid_feat)

        row_avoid_lim = QHBoxLayout()
        row_avoid_lim.setSpacing(10)
        self.spn_max_dims = QSpinBox()
        self.spn_max_dims.setRange(4, 50)
        self.spn_max_dims.setValue(int(self.config.dim_max_per_view))
        self.chk_avoidance = QCheckBox(tr("chk_avoidance", self.lang))
        self.chk_avoidance.setChecked(self.config.dim_enable_avoidance)
        self.chk_keep_in_frame = QCheckBox(tr("chk_keep_in_frame", self.lang))
        self.chk_keep_in_frame.setChecked(self.config.dim_keep_in_frame)
        row_avoid_lim.addWidget(QLabel(tr("lbl_max_dims", self.lang)))
        row_avoid_lim.addWidget(self.spn_max_dims)
        row_avoid_lim.addWidget(self.chk_avoidance)
        row_avoid_lim.addWidget(self.chk_keep_in_frame)
        row_avoid_lim.addStretch(1)
        v_feat.addLayout(row_avoid_lim)

        lay_rules.addWidget(grp_feat)

        # Group B: 进阶特征与装配策略
        grp_adv = QGroupBox("进阶特征与装配策略" if is_zh else "Advanced Features && Assembly Policy")
        v_adv = QVBoxLayout(grp_adv)
        v_adv.setSpacing(6)
        v_adv.addWidget(_make_helper_label(
            "针对法兰分度圆、多孔板、细长轴及装配总图的高级自动化规则，减少人工整理时间。"
            if is_zh
            else "Smart rules for bolt-circle PCD, multi-hole tables, slender broken views, tolerance chains, and assemblies."
        ))

        grid_adv = QGridLayout()
        grid_adv.setHorizontalSpacing(12)
        grid_adv.setVerticalSpacing(7)

        self.chk_pcd_callout = QCheckBox(
            "自动识别 PCD 分度圆与均布孔" if is_zh else "Auto PCD Bolt-Circle Callout"
        )
        self.chk_pcd_callout.setChecked(bool(getattr(self.config, "enable_pcd_callout", True)))

        self.chk_hole_table = QCheckBox(
            "多孔零件自动生成坐标孔表 (≥4孔)" if is_zh else "Auto Coordinate Hole Table (>=4 holes)"
        )
        self.chk_hole_table.setChecked(bool(getattr(self.config, "enable_hole_table", True)))

        self.chk_broken_view = QCheckBox(
            "超细长件自动折断视图 (Broken View)" if is_zh else "Auto Broken View for Slender Parts"
        )
        self.chk_broken_view.setChecked(bool(getattr(self.config, "enable_broken_view", True)))

        self.spn_broken_min_aspect = QDoubleSpinBox()
        self.spn_broken_min_aspect.setRange(3.0, 25.0)
        self.spn_broken_min_aspect.setSingleStep(0.5)
        self.spn_broken_min_aspect.setValue(float(getattr(self.config, "broken_view_min_aspect", 8.0) or 8.0))
        self.spn_broken_min_aspect.setSuffix(":1")

        self.chk_closed_chain_check = QCheckBox(tr("chk_closed_chain_check", self.lang))
        self.chk_closed_chain_check.setChecked(bool(getattr(self.config, "enable_closed_chain_check", False)))

        self.chk_auto_fit_tolerance = QCheckBox(tr("chk_auto_fit_tolerance", self.lang))
        self.chk_auto_fit_tolerance.setChecked(bool(getattr(self.config, "enable_auto_fit_tolerance", False)))

        self.cmb_assembly_dim_policy = QComboBox()
        for pol_code, pol_zh, pol_en in [
            ("AUTO", "自动（外形 + 安装接口尺寸）", "Auto (Overall + Interface)"),
            ("OVERALL_ONLY", "仅标外形总尺寸（简洁总图）", "Overall Envelope Only"),
            ("FULL", "完整标注（含内部装配特征）", "Full Assembly Dimensions"),
        ]:
            self.cmb_assembly_dim_policy.addItem(pol_zh if is_zh else pol_en, pol_code)
        cur_pol = str(getattr(self.config, "assembly_dim_policy", "AUTO") or "AUTO").upper()
        for i_pol in range(self.cmb_assembly_dim_policy.count()):
            if self.cmb_assembly_dim_policy.itemData(i_pol) == cur_pol:
                self.cmb_assembly_dim_policy.setCurrentIndex(i_pol)
                break

        self.chk_auto_prune_views = QCheckBox(
            "自动精简冗余投影视图（对称回转体等）" if is_zh else "Auto-Prune Redundant Projection Views"
        )
        self.chk_auto_prune_views.setChecked(bool(getattr(self.config, "auto_prune_redundant_views", False)))

        grid_adv.addWidget(self.chk_pcd_callout, 0, 0, 1, 2)
        grid_adv.addWidget(self.chk_hole_table, 0, 2, 1, 2)

        grid_adv.addWidget(self.chk_broken_view, 1, 0, 1, 2)
        grid_adv.addWidget(QLabel("最小长径比:" if is_zh else "Min Aspect Ratio:"), 1, 2)
        grid_adv.addWidget(self.spn_broken_min_aspect, 1, 3)

        grid_adv.addWidget(self.chk_closed_chain_check, 2, 0, 1, 4)
        grid_adv.addWidget(self.chk_auto_fit_tolerance, 3, 0, 1, 4)

        grid_adv.addWidget(QLabel("装配图标注策略:" if is_zh else "Assembly Dim Policy:"), 4, 0)
        grid_adv.addWidget(self.cmb_assembly_dim_policy, 4, 1, 1, 3)
        grid_adv.addWidget(self.chk_auto_prune_views, 5, 0, 1, 4)

        v_adv.addLayout(grid_adv)
        lay_rules.addWidget(grp_adv)
        lay_rules.addStretch(1)

        tabs.addTab(_wrap_in_scroll(tab_rules_inner), "2. 自动标注规则" if is_zh else "2. Auto-Dimensioning")

        # =====================================================================
        # Tab 3: 字体与导出格式 (Fonts & Export)
        # =====================================================================
        tab_exp_inner = QWidget()
        lay_exp = QVBoxLayout(tab_exp_inner)
        lay_exp.setSpacing(10)

        # Group A: DXF 版本、字体与配色
        grp_dxf = QGroupBox("DXF 格式、字体与配色" if is_zh else "DXF Version, Fonts && Color Scheme")
        v_dxf = QVBoxLayout(grp_dxf)
        v_dxf.setSpacing(6)
        v_dxf.addWidget(_make_helper_label(
            "选择目标 CAD 软件兼容的 DXF 版本与字体编码；R2010 支持原生可编辑标注与图纸空间视口。"
            if is_zh
            else "Select DXF compatibility version, font encoding preset, paper space viewport, and output color scheme."
        ))

        form_dxf = QFormLayout()
        form_dxf.setVerticalSpacing(8)

        self.cmb_dxf_export_mode = QComboBox()
        self.cmb_dxf_export_mode.addItem(
            "通用兼容模式 (DXF R12)" if is_zh else "Universal Compatible (DXF R12)", "COMPAT_R12"
        )
        self.cmb_dxf_export_mode.addItem(
            "AutoCAD / 中望原生可编辑 (R2010)" if is_zh else "AutoCAD/ZWCAD Native Editable (R2010)", "NATIVE_R2010"
        )
        cur_dm = str(getattr(self.config, "dxf_export_mode", "COMPAT_R12") or "COMPAT_R12").upper()
        self.cmb_dxf_export_mode.setCurrentIndex(1 if cur_dm == "NATIVE_R2010" else 0)

        self.cmb_dxf_font_preset = QComboBox()
        self.cmb_dxf_font_preset.addItem(
            "Arial 跨平台无乱码 (TrueType)" if is_zh else "Arial Cross-Platform (TrueType)", "TRUETYPE_ARIAL"
        )
        self.cmb_dxf_font_preset.addItem(
            "国标 SHX + 大字体 (gbenor + gbcbig)" if is_zh else "GB SHX + BigFont (gbenor+gbcbig)", "GB_SHX_BIGFONT"
        )
        self.cmb_dxf_font_preset.addItem(
            "宋体 TrueType (SimSun)" if is_zh else "SimSun TrueType", "TRUETYPE_SIMSUN"
        )
        cur_fp = str(getattr(self.config, "dxf_font_preset", "TRUETYPE_ARIAL") or "TRUETYPE_ARIAL").upper()
        self.cmb_dxf_font_preset.setCurrentIndex(
            1 if cur_fp == "GB_SHX_BIGFONT" else (2 if cur_fp == "TRUETYPE_SIMSUN" else 0)
        )

        self.chk_paper_space_viewport = QCheckBox(tr("chk_paper_space_viewport", self.lang))
        self.chk_paper_space_viewport.setChecked(bool(getattr(self.config, "dxf_enable_paper_space_viewport", False)))

        self.cmb_color_scheme = QComboBox()
        self.cmb_color_scheme.addItem(
            "按图层工程配色 (LAYER_COLOR)" if is_zh else "By-Layer Engineering Colors", "LAYER_COLOR"
        )
        self.cmb_color_scheme.addItem(
            "黑白打印模式 (MONOCHROME_PRINT)" if is_zh else "Monochrome Print", "MONOCHROME_PRINT"
        )
        cur_cs = str(getattr(self.config, "color_scheme", "LAYER_COLOR") or "LAYER_COLOR").upper()
        self.cmb_color_scheme.setCurrentIndex(1 if cur_cs == "MONOCHROME_PRINT" else 0)

        form_dxf.addRow("DXF 导出版本:" if is_zh else "DXF Version:", self.cmb_dxf_export_mode)
        form_dxf.addRow("CAD 字体预设:" if is_zh else "Font Preset:", self.cmb_dxf_font_preset)
        form_dxf.addRow("配色方案:" if is_zh else "Color Scheme:", self.cmb_color_scheme)
        form_dxf.addRow("图纸空间:" if is_zh else "Paper Space:", self.chk_paper_space_viewport)
        v_dxf.addLayout(form_dxf)
        lay_exp.addWidget(grp_dxf)

        # Group B: 图幅排版与 PDF/PNG 输出
        grp_smart = QGroupBox("图幅排版与 PDF / PNG 输出" if is_zh else "Sheet Layout && PDF/PNG Export")
        v_smart = QVBoxLayout(grp_smart)
        v_smart.setSpacing(6)
        v_smart.addWidget(_make_helper_label(
            "设置自动/手动图幅、视图占空比与转换时顺带输出的 PDF/PNG 交付件。"
            if is_zh
            else "Configure auto/manual paper format, view fill ratio, inner padding, and accompanying PDF/PNG exports."
        ))

        form_smart = QFormLayout()
        form_smart.setVerticalSpacing(8)

        row_paper = QHBoxLayout()
        self.chk_auto_paper = QCheckBox(tr("dimset_chk_auto_paper", self.lang))
        self.chk_auto_paper.setChecked(getattr(self.config, "auto_recommend_paper", True))
        self.chk_auto_paper.toggled.connect(self._on_auto_paper_toggled_in_dlg)

        self.cmb_manual_paper = QComboBox()
        for fmt_code, tpl_rel, lbl_txt in [
            ("A4", "templates/frames/GB_A4_Horizontal.dxf", "A4 横装 (297×210 mm)"),
            ("A3", "templates/frames/GB_A3_Horizontal.dxf", "A3 横装 (420×297 mm)"),
            ("A2", "templates/frames/GB_A2_Horizontal.dxf", "A2 横装 (594×420 mm)"),
            ("A1", "templates/frames/GB_A1_Horizontal.dxf", "A1 横装 (841×594 mm)"),
            ("A0", "templates/frames/GB_A0_Horizontal.dxf", "A0 横装 (1189×841 mm)"),
        ]:
            self.cmb_manual_paper.addItem(lbl_txt, (fmt_code, tpl_rel))
        curr_fmt = str(getattr(self.config, "paper_format", "A3") or "A3").upper()
        for idx_p in range(self.cmb_manual_paper.count()):
            if self.cmb_manual_paper.itemData(idx_p)[0] == curr_fmt:
                self.cmb_manual_paper.setCurrentIndex(idx_p)
                break
        self.cmb_manual_paper.setEnabled(not self.chk_auto_paper.isChecked())
        row_paper.addWidget(self.chk_auto_paper)
        row_paper.addWidget(QLabel(tr("dimset_lbl_manual_paper", self.lang)))
        row_paper.addWidget(self.cmb_manual_paper, 1)

        self.chk_auto_split = QCheckBox(tr("dimset_chk_auto_split", self.lang))
        self.chk_auto_split.setChecked(getattr(self.config, "auto_split_complex_sheets", False))

        row_layout_pad = QHBoxLayout()
        self.spn_fill_ratio = QSpinBox()
        self.spn_fill_ratio.setRange(60, 90)
        self.spn_fill_ratio.setSingleStep(5)
        self.spn_fill_ratio.setValue(int(round(float(getattr(self.config, "view_fill_ratio", 0.75) or 0.75) * 100)))
        self.spn_fill_ratio.setSuffix(tr("dimset_spn_fill_suffix", self.lang))

        self.spn_inner_pad = QDoubleSpinBox()
        self.spn_inner_pad.setRange(10.0, 35.0)
        self.spn_inner_pad.setSingleStep(1.0)
        self.spn_inner_pad.setValue(float(getattr(self.config, "inner_border_pad_mm", 15.0) or 15.0))
        self.spn_inner_pad.setSuffix(tr("dimset_spn_pad_suffix", self.lang))
        row_layout_pad.addWidget(self.spn_fill_ratio, 1)
        row_layout_pad.addWidget(self.spn_inner_pad, 1)

        row_pdf_cfg = QHBoxLayout()
        self.chk_auto_pdf = QCheckBox(tr("dimset_chk_auto_pdf", self.lang))
        self.chk_auto_pdf.setChecked(bool(getattr(self.config, "export_pdf_on_convert", False)))
        self.cmb_pdf_mode = QComboBox()
        for pm_code, pm_lbl in [
            ("BOTH", tr("dimset_pdf_both", self.lang)),
            ("COLOR", tr("dimset_pdf_color", self.lang)),
            ("BW", tr("dimset_pdf_bw", self.lang)),
            ("NONE", tr("dimset_pdf_none", self.lang)),
        ]:
            self.cmb_pdf_mode.addItem(pm_lbl, pm_code)
        curr_pm = str(getattr(self.config, "pdf_export_mode", "BOTH") or "BOTH").upper()
        for idx_pm in range(self.cmb_pdf_mode.count()):
            if self.cmb_pdf_mode.itemData(idx_pm) == curr_pm:
                self.cmb_pdf_mode.setCurrentIndex(idx_pm)
                break
        self.chk_auto_png = QCheckBox(tr("dimset_chk_auto_png", self.lang))
        self.chk_auto_png.setChecked(bool(getattr(self.config, "export_png_on_convert", False)))
        row_pdf_cfg.addWidget(self.chk_auto_pdf)
        row_pdf_cfg.addWidget(self.cmb_pdf_mode, 1)
        row_pdf_cfg.addWidget(self.chk_auto_png)

        self.lbl_scale_sync_hint = QLabel(
            tr(
                "dimset_scale_hint",
                self.lang,
                dimscale=self.config.dimscale,
                paper_format=self.config.paper_format,
                paper_scale_factor=self.config.paper_scale_factor(),
                effective=self.config.text_height_mm * self.config.effective_annot_scale(),
            )
        )
        if hasattr(self.lbl_scale_sync_hint, "setWordWrap"):
            self.lbl_scale_sync_hint.setWordWrap(True)
        self.lbl_scale_sync_hint.setVisible(False)

        form_smart.addRow(tr("dimset_lbl_paper_mode", self.lang), row_paper)
        form_smart.addRow(tr("dimset_lbl_auto_split", self.lang), self.chk_auto_split)
        form_smart.addRow(tr("dimset_lbl_fill_pad", self.lang), row_layout_pad)
        form_smart.addRow(tr("dimset_lbl_delivery", self.lang), row_pdf_cfg)
        v_smart.addLayout(form_smart)
        lay_exp.addWidget(grp_smart)

        # Group C: 工程符号 DXF 模板库 (preserved for symbol management & tests)
        grp_sym = QGroupBox("工程符号 DXF 模板库" if is_zh else "Engineering Symbol DXF Templates")
        v_sym = QVBoxLayout(grp_sym)
        v_sym.setSpacing(6)
        v_sym.addWidget(_make_helper_label(
            "管理内置及自定义 DXF 工程符号块（粗糙度、焊接、形位公差、件号等），存放于 templates/symbols/。"
            if is_zh
            else "Manage built-in and custom DXF engineering symbol blocks stored in templates/symbols/."
        ))

        self.tbl_symbols = QTableWidget(len(BUILTIN_SYMBOL_TEMPLATES), 5, self)
        self.tbl_symbols.setHorizontalHeaderLabels([
            tr("dimset_sym_col_preview", self.lang),
            tr("dimset_sym_col_name", self.lang),
            tr("dimset_sym_col_block", self.lang),
            tr("dimset_sym_col_tags", self.lang),
            tr("dimset_sym_col_file", self.lang),
        ])
        self.tbl_symbols.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.tbl_symbols.verticalHeader().setDefaultSectionSize(38)
        self.tbl_symbols.setMaximumHeight(165)

        sym_preview_map = {
            "SURFACE_FINISH": "ROUGHNESS",
            "WELDING_SYMBOL": "WELDING",
            "GDT_FRAME": "GDT",
            "DATUM_TARGET": "DATUM_TARGET",
            "PART_BALLOON": "PART_BALLOON",
            "COUNTERBORE_SYMBOL": "COUNTERBORE_SYMBOL",
            "COUNTERSINK_SYMBOL": "COUNTERSINK_SYMBOL",
            "DEPTH_SYMBOL": "DEPTH_SYMBOL",
            "THEORETICAL_BOX": "THEORETICAL_BOX",
            "TAPER_SLOPE_SYMBOL": "TAPER_SLOPE_SYMBOL",
        }
        for row_idx, (s_key, spec) in enumerate(BUILTIN_SYMBOL_TEMPLATES.items()):
            pix_wrap = QWidget()
            h_pw = QHBoxLayout(pix_wrap)
            h_pw.setContentsMargins(4, 2, 4, 2)
            h_pw.setAlignment(Qt.AlignCenter)
            lbl_p = QLabel()
            lbl_p.setPixmap(_create_dim_symbol_preview_pixmap(sym_preview_map.get(s_key, "ROUGHNESS"), 66, 30))
            h_pw.addWidget(lbl_p)
            self.tbl_symbols.setCellWidget(row_idx, 0, pix_wrap)

            it_title = QTableWidgetItem(spec.title_zh if is_zh else spec.title_en)
            it_title.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.tbl_symbols.setItem(row_idx, 1, it_title)

            it_blk = QTableWidgetItem(spec.block_name)
            it_blk.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.tbl_symbols.setItem(row_idx, 2, it_blk)

            tags_str = ", ".join(a[0] for a in spec.attdefs)
            it_tags = QTableWidgetItem(tags_str)
            it_tags.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.tbl_symbols.setItem(row_idx, 3, it_tags)

            it_file = QTableWidgetItem(f"templates/symbols/{spec.filename}")
            it_file.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            self.tbl_symbols.setItem(row_idx, 4, it_file)

        v_sym.addWidget(self.tbl_symbols)

        row_sym_btns = QHBoxLayout()
        btn_imp_sym = QPushButton(tr("dimset_btn_import_sym", self.lang))
        btn_imp_sym.clicked.connect(self._on_import_custom_symbol_dxf)
        btn_regen_sym = QPushButton(tr("dimset_btn_regen_sym", self.lang))
        btn_regen_sym.clicked.connect(self._on_regenerate_symbol_dxfs)
        btn_open_sym_dir = QPushButton(tr("dimset_btn_open_sym_dir", self.lang))
        btn_open_sym_dir.clicked.connect(lambda: open_directory_in_os(SYMBOLS_DIR))
        row_sym_btns.addWidget(btn_imp_sym)
        row_sym_btns.addWidget(btn_regen_sym)
        row_sym_btns.addWidget(btn_open_sym_dir)
        row_sym_btns.addStretch(1)
        v_sym.addLayout(row_sym_btns)
        lay_exp.addWidget(grp_sym)
        lay_exp.addStretch(1)

        tabs.addTab(_wrap_in_scroll(tab_exp_inner), "3. 字体与导出格式" if is_zh else "3. Fonts && Export")

        # =====================================================================
        # Persistent Right Panel: Live Annotated Dimension Schematic + Legend
        # =====================================================================
        right_panel = QFrame()
        if hasattr(right_panel, "setObjectName"):
            right_panel.setObjectName("panelCard")
        right_panel.setFixedWidth(354)
        v_right = QVBoxLayout(right_panel)
        v_right.setContentsMargins(10, 10, 10, 10)
        v_right.setSpacing(8)

        lbl_prev_title = QLabel("标注示意图" if is_zh else "Dimension Preview")
        if hasattr(lbl_prev_title, "setProperty"):
            lbl_prev_title.setProperty("fluentRole", "title")
        v_right.addWidget(lbl_prev_title)

        self.dim_preview = DimensionPreviewWidget(width=330, height=230, lang=self.lang, parent=right_panel)
        v_right.addWidget(self.dim_preview, 0, Qt.AlignCenter)
        v_right.addStretch(1)

        body_split.addWidget(right_panel, 0)
        main_lay.addLayout(body_split, 1)

        # Bottom Dialog Buttons
        btn_row = QHBoxLayout()
        btn_reset = QPushButton(tr("restore_defaults", self.lang))
        btn_reset.clicked.connect(self._reset_defaults)
        btn_row.addWidget(btn_reset)
        btn_row.addStretch(1)

        btn_ok = QPushButton(tr("ok", self.lang))
        btn_ok.setDefault(True)
        btn_ok.clicked.connect(self.accept)
        btn_cancel = QPushButton(tr("cancel", self.lang))
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_ok)
        btn_row.addWidget(btn_cancel)
        main_lay.addLayout(btn_row)

        # Wire live preview updates (guarded for headless stubs)
        _safe_connect(self.cmb_terminator_style, "currentIndexChanged", self._update_dim_preview)
        _safe_connect(self.cmb_ext_line_mode, "currentIndexChanged", self._update_dim_preview)
        for spn in (
            self.spn_arrow_len,
            self.spn_arrow_w,
            self.spn_ext_off,
            self.spn_ext_extend,
            self.spn_base_off,
            self.spn_track_step,
            self.spn_centerline_overshoot,
            self.spn_dim_font,
        ):
            _safe_connect(spn, "valueChanged", self._update_dim_preview)
        self._update_dim_preview()

    def _update_dim_preview(self, *_args) -> None:
        self.dim_preview.update_preview(
            terminator_style=str(self.cmb_terminator_style.currentData() or "ARROW"),
            text_height_mm=float(self.spn_dim_font.value()),
            arrow_length_mm=float(self.spn_arrow_len.value()),
            arrow_width_mm=float(self.spn_arrow_w.value()),
            ext_line_mode=str(self.cmb_ext_line_mode.currentData() or "TOUCH"),
            ext_line_offset_mm=float(self.spn_ext_off.value()),
            ext_line_extend_mm=float(self.spn_ext_extend.value()),
            dim_base_offset_mm=float(self.spn_base_off.value()),
            dim_track_step_mm=float(self.spn_track_step.value()),
            centerline_overshoot_mm=float(self.spn_centerline_overshoot.value()),
            lang=self.lang,
        )

    def _on_auto_paper_toggled_in_dlg(self, checked: bool) -> None:
        self.cmb_manual_paper.setEnabled(not checked)

    def _set_all_feature_checks(self, state: bool) -> None:
        for chk in (
            self.chk_overall, self.chk_steps, self.chk_hole_pos, self.chk_hole_dia,
            self.chk_radius, self.chk_chamfer, self.chk_roughness, self.chk_gdt,
            self.chk_welding, self.chk_balloons,
        ):
            chk.setChecked(state)

    def _set_basic_feature_checks(self) -> None:
        for chk in (self.chk_overall, self.chk_steps, self.chk_hole_pos, self.chk_hole_dia, self.chk_radius, self.chk_chamfer):
            chk.setChecked(True)
        for chk in (self.chk_roughness, self.chk_gdt, self.chk_welding):
            chk.setChecked(False)
        self.chk_balloons.setChecked(True)

    @safe_gui_slot('导入自定义工程符号 DXF', '_on_import_custom_symbol_dxf')
    def _on_import_custom_symbol_dxf(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self,
            "导入自定义工程符号 DXF 模板",
            str(SYMBOLS_DIR),
            "DXF Symbol Templates (*.dxf *.DXF)",
        )
        if not fp:
            return
        src = Path(fp)
        dst_dir = SYMBOLS_DIR
        dst_dir.mkdir(parents=True, exist_ok=True)
        dst = dst_dir / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)

    @safe_gui_slot('重新生成标准工程符号库', '_on_regenerate_symbol_dxfs')
    def _on_regenerate_symbol_dxfs(self) -> None:
        sdir = SYMBOLS_DIR
        sdir.mkdir(parents=True, exist_ok=True)
        for spec in BUILTIN_SYMBOL_TEMPLATES.values():
            write_dxf_symbol_template_file(sdir / spec.filename, spec)

    def _apply_quick_preset(self, code: str) -> None:
        preset = apply_engineering_preset(self.config, code)
        term_u = str(getattr(self.config, "dim_terminator_style", "ARROW") or "ARROW").upper()
        for i_t in range(self.cmb_terminator.count()):
            if str(self.cmb_terminator.itemData(i_t) or "").upper() == term_u:
                self.cmb_terminator.setCurrentIndex(i_t)
                break
        self.spn_base_off.setValue(float(getattr(self.config, "dim_base_offset_mm", 10.0)))
        self.spn_track_step.setValue(float(getattr(self.config, "dim_track_step_mm", 9.0)))
        self.spn_dim_font.setValue(float(getattr(self.config, "text_height_mm", 4.8)))
        self.spn_max_dims.setValue(int(getattr(self.config, "dim_max_per_view", 18)))
        self.chk_overall.setChecked(bool(getattr(self.config, "dim_enable_overall", True)))
        self.chk_steps.setChecked(bool(getattr(self.config, "dim_enable_steps", True)))
        self.chk_hole_pos.setChecked(bool(getattr(self.config, "dim_enable_hole_pos", True)))
        self.chk_hole_dia.setChecked(bool(getattr(self.config, "dim_enable_hole_dia", True)))
        self.chk_radius.setChecked(bool(getattr(self.config, "dim_enable_radius", True)))
        self.chk_chamfer.setChecked(bool(getattr(self.config, "dim_enable_chamfer", True)))
        self.chk_rough.setChecked(bool(getattr(self.config, "enable_roughness_symbols", False)))
        self.chk_gdt.setChecked(bool(getattr(self.config, "enable_gdt_annotations", False)))
        self.chk_weld.setChecked(bool(getattr(self.config, "enable_welding_symbols", False)))
        self.chk_balloon.setChecked(bool(getattr(self.config, "enable_bom_balloons", False)))
        self._update_dim_preview()

    def _reset_defaults(self) -> None:
        self.cmb_terminator_style.setCurrentIndex(0)
        self.spn_arrow_len.setValue(4.2)
        self.spn_arrow_w.setValue(1.25)
        self.cmb_ext_line_mode.setCurrentIndex(0)
        self.spn_ext_off.setValue(1.5)
        self.spn_ext_extend.setValue(2.0)
        self.spn_base_off.setValue(10.0)
        self.spn_track_step.setValue(9.0)
        self.spn_centerline_overshoot.setValue(3.0)
        self.spn_dim_font.setValue(4.8)
        self.spn_title_font.setValue(4.6)
        self.spn_tech_font.setValue(4.0)
        self.spn_text_width_factor.setValue(0.80)
        self.spn_text_gap.setValue(0.70)
        self.cmb_lin_prec.setCurrentIndex(1)
        self.cmb_ang_prec.setCurrentIndex(1)
        self.chk_strip_zeros.setChecked(True)
        self._set_all_feature_checks(True)
        self.chk_gdt.setChecked(False)
        self.chk_welding.setChecked(False)
        self.chk_pcd_callout.setChecked(True)
        self.chk_hole_table.setChecked(True)
        self.chk_broken_view.setChecked(True)
        self.spn_broken_min_aspect.setValue(8.0)
        self.chk_closed_chain_check.setChecked(False)
        self.chk_auto_fit_tolerance.setChecked(False)
        self.cmb_assembly_dim_policy.setCurrentIndex(0)
        self.chk_auto_prune_views.setChecked(False)
        self.cmb_dxf_export_mode.setCurrentIndex(0)
        self.cmb_dxf_font_preset.setCurrentIndex(0)
        self.chk_paper_space_viewport.setChecked(False)
        self.cmb_color_scheme.setCurrentIndex(0)
        self.chk_auto_paper.setChecked(True)
        self.cmb_manual_paper.setEnabled(False)
        self.chk_auto_split.setChecked(False)
        self.spn_fill_ratio.setValue(75)
        self.spn_inner_pad.setValue(15.0)
        self.chk_auto_pdf.setChecked(False)
        self.cmb_pdf_mode.setCurrentIndex(0)
        self.chk_auto_png.setChecked(False)
        self.chk_avoidance.setChecked(True)
        self.chk_keep_in_frame.setChecked(True)
        self.spn_max_dims.setValue(18)
        self._update_dim_preview()

    def get_config(self) -> DrawingConfig:
        """Return the active DrawingConfig instance."""
        return self.config

    @safe_gui_slot('应用配置项', 'apply_to_config')
    def apply_to_config(self) -> None:
        self.config.dim_terminator_style = str(self.cmb_terminator_style.currentData() or "ARROW")
        self.config.arrow_length_mm = float(self.spn_arrow_len.value())
        self.config.arrow_width_mm = float(self.spn_arrow_w.value())
        self.config.dim_ext_line_mode = str(self.cmb_ext_line_mode.currentData() or "TOUCH")
        self.config.ext_line_offset_mm = float(self.spn_ext_off.value())
        self.config.ext_line_extend_mm = float(self.spn_ext_extend.value())
        self.config.dim_base_offset_mm = float(self.spn_base_off.value())
        self.config.dim_track_step_mm = float(self.spn_track_step.value())
        self.config.centerline_overshoot_mm = float(self.spn_centerline_overshoot.value())

        self.config.text_height_mm = float(self.spn_dim_font.value())
        self.config.title_text_height_mm = float(self.spn_title_font.value())
        self.config.tech_text_height_mm = float(self.spn_tech_font.value())
        self.config.text_width_factor = float(self.spn_text_width_factor.value())
        self.config.text_gap_mm = float(self.spn_text_gap.value())
        self.config.linear_precision = int(self.cmb_lin_prec.currentData())
        self.config.angle_precision = int(self.cmb_ang_prec.currentData())
        self.config.strip_trailing_zeros = self.chk_strip_zeros.isChecked()

        self.config.dim_enable_overall = self.chk_overall.isChecked()
        self.config.dim_enable_steps = self.chk_steps.isChecked()
        self.config.dim_enable_hole_pos = self.chk_hole_pos.isChecked()
        self.config.dim_enable_hole_dia = self.chk_hole_dia.isChecked()
        self.config.dim_enable_radius = self.chk_radius.isChecked()
        self.config.dim_enable_chamfer = self.chk_chamfer.isChecked()
        self.config.enable_roughness_symbols = self.chk_roughness.isChecked()
        self.config.enable_gdt_annotations = self.chk_gdt.isChecked()
        self.config.enable_welding_symbols = self.chk_welding.isChecked()
        self.config.enable_bom_balloons = self.chk_balloons.isChecked()
        self.config.dim_enable_avoidance = self.chk_avoidance.isChecked()
        self.config.dim_keep_in_frame = self.chk_keep_in_frame.isChecked()
        self.config.dim_max_per_view = int(self.spn_max_dims.value())

        self.config.enable_pcd_callout = self.chk_pcd_callout.isChecked()
        self.config.enable_hole_table = self.chk_hole_table.isChecked()
        self.config.enable_broken_view = self.chk_broken_view.isChecked()
        self.config.broken_view_min_aspect = float(self.spn_broken_min_aspect.value())
        self.config.enable_closed_chain_check = self.chk_closed_chain_check.isChecked()
        self.config.enable_auto_fit_tolerance = self.chk_auto_fit_tolerance.isChecked()
        self.config.assembly_dim_policy = str(self.cmb_assembly_dim_policy.currentData() or "AUTO")
        self.config.auto_prune_redundant_views = self.chk_auto_prune_views.isChecked()

        self.config.dxf_export_mode = str(self.cmb_dxf_export_mode.currentData() or "COMPAT_R12")
        self.config.apply_font_preset(str(self.cmb_dxf_font_preset.currentData() or "TRUETYPE_ARIAL"))
        self.config.dxf_enable_paper_space_viewport = self.chk_paper_space_viewport.isChecked()
        self.config.color_scheme = str(self.cmb_color_scheme.currentData() or "LAYER_COLOR")

        self.config.auto_recommend_paper = self.chk_auto_paper.isChecked()
        if not self.config.auto_recommend_paper:
            p_data = self.cmb_manual_paper.currentData()
            if isinstance(p_data, tuple) and len(p_data) == 2:
                fmt_code, tpl_rel = p_data
                self.config.paper_format = fmt_code
                self.config.dxf_template_file = tpl_rel
                meta = parse_dxf_frame_template(tpl_rel)
                self.config.paper_width_mm = meta.paper_width_mm
                self.config.paper_height_mm = meta.paper_height_mm
                self.config.paper_margin_left_mm = meta.margin_left_mm
                self.config.paper_margin_other_mm = meta.margin_other_mm
        self.config.auto_split_complex_sheets = self.chk_auto_split.isChecked()
        self.config.generate_subpart_drawings = self.chk_auto_split.isChecked()
        self.config.view_fill_ratio = round(float(self.spn_fill_ratio.value()) / 100.0, 2)
        self.config.inner_border_pad_mm = float(self.spn_inner_pad.value())
        self.config.export_pdf_on_convert = self.chk_auto_pdf.isChecked()
        self.config.pdf_export_mode = str(self.cmb_pdf_mode.currentData() or "BOTH")
        self.config.export_png_on_convert = self.chk_auto_png.isChecked()

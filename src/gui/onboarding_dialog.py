"""Clean 3-step Fluent Light quick-start onboarding dialog for new step2dxf users."""

from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from core.presets import list_engineering_presets
from gui.logo_icon import get_app_icon


class QuickStartGuideDialog(QDialog):
    """Minimalist 3-step onboarding guide with one-click preset & sample launch."""

    def __init__(
        self,
        config,
        on_apply_preset: Optional[Callable[[str], None]] = None,
        on_load_sample: Optional[Callable[[], None]] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.config = config
        self.lang = getattr(config, "ui_language", "zh_CN")
        self._on_apply_preset = on_apply_preset
        self._on_load_sample = on_load_sample
        is_zh = str(self.lang) != "en_US"

        if hasattr(self, "setWindowIcon"):
            self.setWindowIcon(get_app_icon())
        self.setWindowTitle("快速上手引导" if is_zh else "Quick Start Guide")
        self.resize(620, 440)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 14)
        root.setSpacing(12)

        # Header
        lbl_title = QLabel(
            "3 步完成三维 STEP 模型到国标工程图" if is_zh else "3 Steps from 3D STEP to GB/T Engineering Drawing"
        )
        if hasattr(lbl_title, "setProperty"):
            lbl_title.setProperty("fluentRole", "title")
        root.addWidget(lbl_title)

        # 3 clean step cards
        steps = (
            [
                ("1", "导入三维模型", "点击工具栏「打开模型」或直接拖入 .stp / .step 文件，也可使用内置标准案例快速体验。"),
                ("2", "选择出图预设与排版", "选择下方预设即可一键配置图幅、比例与标注规则；画布中可直接拖动视图，右键支持剖视与放大图。"),
                ("3", "生成标注并导出", "点击「生成标注」自动完成尺寸与引线排布，通过「导出」输出 AutoCAD DXF 或打印级 PDF。"),
            ]
            if is_zh
            else [
                ("1", "Import 3D Model", "Click 'Open Model', drag-and-drop a .stp/.step file, or load a built-in showcase sample."),
                ("2", "Pick Preset & Arrange Views", "Choose a preset below to configure sheet, scale, and dimensions; drag views directly on canvas."),
                ("3", "Auto-Dimension & Export", "Click 'Auto-Dim' for GB/T dimensions, then export to AutoCAD DXF or print-ready PDF."),
            ]
        )

        for num, heading, desc in steps:
            card = QFrame()
            if hasattr(card, "setObjectName"):
                card.setObjectName("stepCard")
            row = QHBoxLayout(card)
            row.setContentsMargins(12, 9, 12, 9)
            row.setSpacing(12)

            badge = QLabel(num)
            if hasattr(badge, "setFixedSize"):
                badge.setFixedSize(26, 26)
            if hasattr(badge, "setAlignment"):
                badge.setAlignment(Qt.AlignCenter)
            if hasattr(badge, "setObjectName"):
                badge.setObjectName("stepBadge")
            row.addWidget(badge, 0, Qt.AlignTop)

            v_txt = QVBoxLayout()
            v_txt.setSpacing(2)
            lbl_h = QLabel(heading)
            if hasattr(lbl_h, "setProperty"):
                lbl_h.setProperty("fluentRole", "title")
            lbl_d = QLabel(desc)
            if hasattr(lbl_d, "setWordWrap"):
                lbl_d.setWordWrap(True)
            if hasattr(lbl_d, "setProperty"):
                lbl_d.setProperty("fluentRole", "muted")
            v_txt.addWidget(lbl_h)
            v_txt.addWidget(lbl_d)
            row.addLayout(v_txt, 1)
            root.addWidget(card)

        # Quick Preset selector card
        preset_card = QFrame()
        if hasattr(preset_card, "setObjectName"):
            preset_card.setObjectName("presetCard")
        v_pre = QVBoxLayout(preset_card)
        v_pre.setContentsMargins(12, 10, 12, 10)
        v_pre.setSpacing(6)

        row_pre = QHBoxLayout()
        row_pre.setSpacing(8)
        lbl_pre = QLabel("默认出图预设:" if is_zh else "Drawing Preset:")
        if hasattr(lbl_pre, "setProperty"):
            lbl_pre.setProperty("fluentRole", "title")
        self.cmb_preset = QComboBox()
        curr_code = str(getattr(config, "active_preset", "GB_MACHINING") or "GB_MACHINING").upper()
        cur_idx = 0
        for idx, p in enumerate(list_engineering_presets()):
            self.cmb_preset.addItem(p.label(self.lang), p.code)
            if p.code == curr_code:
                cur_idx = idx
        self.cmb_preset.setCurrentIndex(cur_idx)
        row_pre.addWidget(lbl_pre)
        row_pre.addWidget(self.cmb_preset, 1)
        v_pre.addLayout(row_pre)

        self.lbl_preset_desc = QLabel()
        if hasattr(self.lbl_preset_desc, "setWordWrap"):
            self.lbl_preset_desc.setWordWrap(True)
        if hasattr(self.lbl_preset_desc, "setProperty"):
            self.lbl_preset_desc.setProperty("fluentRole", "muted")
        v_pre.addWidget(self.lbl_preset_desc)
        root.addWidget(preset_card)

        self.cmb_preset.currentIndexChanged.connect(self._sync_preset_desc)
        self._sync_preset_desc()

        root.addStretch(1)

        # Bottom controls
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.chk_dont_show = QCheckBox("下次启动时不再显示" if is_zh else "Don't show again on startup")
        self.chk_dont_show.setChecked(not bool(getattr(config, "show_onboarding_on_startup", True)))
        bottom.addWidget(self.chk_dont_show)
        bottom.addStretch(1)

        if self._on_load_sample is not None:
            btn_sample = QPushButton("载入示例体验" if is_zh else "Try Sample Model")
            btn_sample.clicked.connect(self._handle_try_sample)
            bottom.addWidget(btn_sample)

        btn_start = QPushButton("开始使用" if is_zh else "Get Started")
        if hasattr(btn_start, "setObjectName"):
            pass  # neutral monochrome button (Rule 24)
        btn_start.setDefault(True)
        btn_start.clicked.connect(self._handle_start)
        bottom.addWidget(btn_start)
        root.addLayout(bottom)

    def _sync_preset_desc(self) -> None:
        presets = list_engineering_presets()
        idx = max(0, min(len(presets) - 1, int(self.cmb_preset.currentIndex())))
        self.lbl_preset_desc.setText(presets[idx].description(self.lang))

    def _commit_choices(self) -> None:
        code = str(self.cmb_preset.currentData() or "GB_MACHINING")
        if hasattr(self.config, "show_onboarding_on_startup"):
            self.config.show_onboarding_on_startup = not self.chk_dont_show.isChecked()
        if self._on_apply_preset is not None:
            self._on_apply_preset(code)

    def _handle_start(self) -> None:
        self._commit_choices()
        self.accept()

    def _handle_try_sample(self) -> None:
        self._commit_choices()
        self.accept()
        if self._on_load_sample is not None:
            self._on_load_sample()

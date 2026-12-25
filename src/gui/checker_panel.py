"""
Classic CAD Fluent Light Pre-flight Drawing Checker Panel (`gui/checker_panel.py`).

Strictly follows the Classic CAD Fluent Light design guidelines:
  - Zero inline `setStyleSheet` calls (inherits global application QSS).
  - Zero hardcoded font sizes (keeps native OS/Qt default font & size).
  - Neutral monochrome buttons with spring-protected fixed sizing.
  - Crisp `QTreeWidget` with severity filter (`全部/错误/警告/提示`),
    `"重新检查"` button, and `issueActivated(paper_x, paper_y, view_name)` signal.
"""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from dxf.drawing_checker import CheckIssue, CheckSeverity

try:
    from gui.fluent_theme import auto_fit_combo
except Exception:  # pragma: no cover - fallback when imported standalone
    auto_fit_combo = None


_FILTER_OPTIONS = (
    ("全部", ""),
    ("错误", CheckSeverity.ERROR.value),
    ("警告", CheckSeverity.WARNING.value),
    ("提示", CheckSeverity.INFO.value),
)

_SEVERITY_LABELS = {
    CheckSeverity.ERROR: "错误",
    CheckSeverity.WARNING: "警告",
    CheckSeverity.INFO: "提示",
}


class DrawingCheckerPanel(QWidget):
    """Dockable pre-flight engineering drawing checker panel."""

    issueActivated = Signal(float, float, str)
    recheckRequested = Signal()

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        recheck_callback: Optional[Callable[[], Sequence[CheckIssue]]] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("drawingCheckerPanel")
        self._all_issues: List[CheckIssue] = []
        self._visible_issues: List[CheckIssue] = []
        self._recheck_callback = recheck_callback

        self._build_ui()
        self._update_summary()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Compact spring-protected toolbar bar separated by a 1px #DCE2EA hairline (Rule 27)
        toolbar_bar = QFrame(self)
        toolbar_bar.setObjectName("dockToolbarBar")
        toolbar = QHBoxLayout(toolbar_bar)
        toolbar.setContentsMargins(8, 5, 8, 5)
        toolbar.setSpacing(6)

        filter_label = QLabel("级别", self)
        filter_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        toolbar.addWidget(filter_label)

        self.filter_combo = QComboBox(self)
        self.filter_combo.setObjectName("checkerSeverityFilter")
        for label, sev_val in _FILTER_OPTIONS:
            self.filter_combo.addItem(label, sev_val)
        self.filter_combo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if auto_fit_combo is not None:
            auto_fit_combo(self.filter_combo)
        self.filter_combo.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.filter_combo)

        self.summary_label = QLabel("", self)
        self.summary_label.setObjectName("checkerSummaryLabel")
        self.summary_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        toolbar.addWidget(self.summary_label)

        toolbar.addStretch(1)

        self.recheck_button = QPushButton("重新检查", self)
        self.recheck_button.setObjectName("checkerRecheckBtn")
        self.recheck_button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.recheck_button.clicked.connect(self._on_recheck_clicked)
        toolbar.addWidget(self.recheck_button)

        root.addWidget(toolbar_bar)

        # Crisp flat tree view of issues
        self.issue_tree = QTreeWidget(self)
        self.issue_tree.setObjectName("checkerIssueTree")
        self.issue_tree.setColumnCount(4)
        self.issue_tree.setHeaderLabels(["级别", "问题", "视图", "说明"])
        self.issue_tree.setRootIsDecorated(False)
        self.issue_tree.setAlternatingRowColors(False)
        self.issue_tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.issue_tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.issue_tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.issue_tree.setUniformRowHeights(True)

        header = self.issue_tree.header()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

        self.issue_tree.itemClicked.connect(self._on_item_activated)
        self.issue_tree.itemDoubleClicked.connect(self._on_item_activated)
        root.addWidget(self.issue_tree, 1)

    def set_recheck_callback(self, callback: Optional[Callable[[], Sequence[CheckIssue]]]) -> None:
        self._recheck_callback = callback

    def set_issues(self, issues: Sequence[CheckIssue]) -> None:
        self._all_issues = list(issues)
        self._refresh_tree()

    def clear(self) -> None:
        self.set_issues([])

    def issues(self) -> List[CheckIssue]:
        return list(self._all_issues)

    def visible_issues(self) -> List[CheckIssue]:
        return list(self._visible_issues)

    def set_severity_filter(self, severity_or_label: str | CheckSeverity | None) -> None:
        if severity_or_label is None or severity_or_label == "" or severity_or_label == "全部":
            self.filter_combo.setCurrentIndex(0)
            return
        target_val = (
            severity_or_label.value
            if isinstance(severity_or_label, CheckSeverity)
            else str(severity_or_label).strip()
        )
        for idx in range(self.filter_combo.count()):
            data = str(self.filter_combo.itemData(idx) or "")
            text = self.filter_combo.itemText(idx)
            if target_val == text or target_val.upper() == data.upper():
                self.filter_combo.setCurrentIndex(idx)
                return

    def _selected_severity(self) -> Optional[CheckSeverity]:
        data = self.filter_combo.currentData()
        if not data:
            return None
        if isinstance(data, CheckSeverity):
            return data
        try:
            return CheckSeverity(str(data))
        except ValueError:
            return None

    def _on_filter_changed(self, _index: int) -> None:
        self._refresh_tree()

    def _on_recheck_clicked(self) -> None:
        self.recheckRequested.emit()
        if self._recheck_callback is not None:
            new_issues = self._recheck_callback()
            if new_issues is not None:
                self.set_issues(new_issues)

    def _refresh_tree(self) -> None:
        target_sev = self._selected_severity()
        self.issue_tree.clear()
        self._visible_issues = []

        for issue in self._all_issues:
            sev = issue.severity if isinstance(issue.severity, CheckSeverity) else CheckSeverity(str(issue.severity))
            if target_sev is not None and sev != target_sev:
                continue
            self._visible_issues.append(issue)
            row = QTreeWidgetItem(
                [
                    _SEVERITY_LABELS.get(sev, sev.value),
                    issue.title,
                    issue.view_name or "-",
                    issue.detail,
                ]
            )
            row.setData(0, Qt.ItemDataRole.UserRole, issue)
            row.setToolTip(3, issue.detail)
            self.issue_tree.addTopLevelItem(row)

        self._update_summary()

    def _update_summary(self) -> None:
        err_cnt = sum(1 for i in self._all_issues if i.severity == CheckSeverity.ERROR)
        warn_cnt = sum(1 for i in self._all_issues if i.severity == CheckSeverity.WARNING)
        info_cnt = sum(1 for i in self._all_issues if i.severity == CheckSeverity.INFO)
        self.summary_label.setText(
            f"共 {len(self._all_issues)} 项（错误 {err_cnt} / 警告 {warn_cnt} / 提示 {info_cnt}）"
        )

    def _on_item_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        if item is None:
            return
        issue = item.data(0, Qt.ItemDataRole.UserRole)
        if isinstance(issue, CheckIssue):
            self.issueActivated.emit(float(issue.paper_x), float(issue.paper_y), str(issue.view_name))


__all__ = ["DrawingCheckerPanel"]

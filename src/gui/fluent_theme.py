"""Minimal global Qt Fusion theme setup (all custom QSS stylesheets removed).

Keeps lightweight UI helpers (`get_global_ui_font_family`, `auto_fit_combo`,
`auto_fit_spinbox`, `install_no_wheel_guard`, `install_qt_zh_cn_translator`,
`save_window_state`, `restore_window_state`, `create_loading_overlay`,
`polish_window_tree`) for backwards compatibility while using pure Qt Fusion.
"""

from __future__ import annotations

from typing import Any, Optional


def get_global_ui_font_family() -> str:
    """Return native Windows system font family (Microsoft YaHei UI)."""
    return "Microsoft YaHei UI"


def auto_fit_combo(cmb: Any, extra_px: int = 38, max_width: int = 340) -> None:
    """Prevent QComboBox dropdown arrow from clipping item text."""
    try:
        from PySide6.QtWidgets import QComboBox

        if hasattr(cmb, "setSizeAdjustPolicy") and hasattr(QComboBox, "SizeAdjustPolicy"):
            cmb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        if hasattr(cmb, "fontMetrics") and hasattr(cmb, "count"):
            fm = cmb.fontMetrics()
            widest = 0
            for i in range(cmb.count()):
                txt = str(cmb.itemText(i) or "")
                widest = max(widest, fm.horizontalAdvance(txt))
            if widest > 0:
                cmb.setMinimumWidth(min(max_width, max(84, widest + extra_px)))
    except Exception:
        pass


def auto_fit_spinbox(spin: Any, extra_px: int = 36, max_width: int = 220) -> None:
    """Ensure QSpinBox / QDoubleSpinBox has enough room for value + prefix/suffix."""
    try:
        if hasattr(spin, "fontMetrics") and hasattr(spin, "text"):
            fm = spin.fontMetrics()
            samples = [str(spin.text() or "")]
            if hasattr(spin, "maximum") and hasattr(spin, "prefix") and hasattr(spin, "suffix"):
                samples.append(f"{spin.prefix()}{spin.maximum()}{spin.suffix()}")
            widest = max((fm.horizontalAdvance(s) for s in samples), default=0)
            if widest > 0:
                spin.setMinimumWidth(min(max_width, max(84, widest + extra_px)))
    except Exception:
        pass


def build_fluent_light_qss() -> str:
    """All custom QSS stylesheets have been cleared; use global Qt Fusion style."""
    return ""


def install_no_wheel_guard(app: Any) -> Optional[Any]:
    """Install application-wide event filter blocking accidental wheel edits on unfocused inputs."""
    try:
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QSlider

        class _NoWheelGuard(QObject):
            def eventFilter(self, obj, event):  # noqa: N802
                if event.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox, QSlider)):
                    if not obj.hasFocus():
                        event.ignore()
                        return True
                return super().eventFilter(obj, event)

        guard = _NoWheelGuard(app)
        app.installEventFilter(guard)
        app._fluent_no_wheel_guard = guard
        return guard
    except Exception:
        return None


def install_qt_zh_cn_translator(app: Any) -> Optional[Any]:
    """Load Qt built-in Simplified Chinese translations for standard dialog buttons."""
    try:
        from PySide6.QtCore import QLibraryInfo, QTranslator

        trans = QTranslator(app)
        t_dir = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if trans.load("qtbase_zh_CN", t_dir) or trans.load("qt_zh_CN", t_dir):
            app.installTranslator(trans)
            app._fluent_zh_translator = trans
            return trans
    except Exception:
        pass
    return None


def apply_fluent_light_theme(app: Any, lang: str = "zh_CN") -> None:
    """Apply clean global Qt Fusion style with zero custom QSS stylesheets."""
    if app is None:
        return

    try:
        if hasattr(app, "setStyle"):
            app.setStyle("Fusion")
    except Exception:
        pass

    try:
        if hasattr(app, "setStyleSheet"):
            app.setStyleSheet("")
    except Exception:
        pass

    install_no_wheel_guard(app)
    if str(lang).lower().startswith("zh"):
        install_qt_zh_cn_translator(app)


def polish_window_tree(root: Any) -> None:
    """No-op styling hook kept for compatibility (pure global Fusion style)."""
    return


def save_window_state(window: Any, org: str = "step2dxf", app_name: str = "step2dxf") -> None:
    """Persist main window geometry, dock layout, and splitter sizes via QSettings."""
    try:
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QMainWindow, QSplitter

        settings = QSettings(org, app_name)
        if hasattr(window, "saveGeometry"):
            settings.setValue("window/geometry", window.saveGeometry())
        if isinstance(window, QMainWindow) and hasattr(window, "saveState"):
            settings.setValue("window/state", window.saveState())
        for idx, sp in enumerate(window.findChildren(QSplitter)):
            key = sp.objectName() or f"splitter_{idx}"
            settings.setValue(f"splitters/{key}", sp.saveState())
    except Exception:
        pass


def restore_window_state(window: Any, org: str = "step2dxf", app_name: str = "step2dxf") -> None:
    """Restore main window geometry, dock layout, and splitter sizes via QSettings."""
    try:
        from PySide6.QtCore import QSettings
        from PySide6.QtWidgets import QMainWindow, QSplitter

        settings = QSettings(org, app_name)
        geom = settings.value("window/geometry")
        if geom is not None and hasattr(window, "restoreGeometry"):
            window.restoreGeometry(geom)
        state = settings.value("window/state")
        if state is not None and isinstance(window, QMainWindow) and hasattr(window, "restoreState"):
            window.restoreState(state)
        for idx, sp in enumerate(window.findChildren(QSplitter)):
            key = sp.objectName() or f"splitter_{idx}"
            st = settings.value(f"splitters/{key}")
            if st is not None:
                sp.restoreState(st)
    except Exception:
        pass


def create_loading_overlay(parent: Any) -> Optional[Any]:
    """Create a lightweight Fusion-compatible LoadingOverlay bound to `parent` viewport."""
    try:
        from PySide6.QtCore import QEvent, QRectF, Qt, QTimer
        from PySide6.QtGui import QColor, QPainter, QPen
        from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget
    except Exception:
        return None

    class _SimpleSpinner(QWidget):
        def __init__(self, p=None, diameter: int = 28):
            super().__init__(p)
            self._angle = 0
            self.setFixedSize(diameter, diameter)
            self._timer = QTimer(self)
            self._timer.setInterval(40)
            self._timer.timeout.connect(self._tick)

        def _tick(self) -> None:
            self._angle = (self._angle + 18) % 360
            self.update()

        def start(self) -> None:
            if not self._timer.isActive():
                self._timer.start()

        def stop(self) -> None:
            if self._timer.isActive():
                self._timer.stop()

        def paintEvent(self, _evt) -> None:  # noqa: N802
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            m = 3.0
            rect = QRectF(m, m, self.width() - 2 * m, self.height() - 2 * m)
            track_pen = QPen(QColor(200, 205, 212), 2.5)
            track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(track_pen)
            p.drawEllipse(rect)
            arc_pen = QPen(QColor(43, 108, 176), 2.5)
            arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(arc_pen)
            p.drawArc(rect, int((90 - self._angle) * 16), -110 * 16)
            p.end()

    class LoadingOverlay(QWidget):
        def __init__(self, p=None):
            super().__init__(p)
            self.setVisible(False)
            outer = QVBoxLayout(self)
            outer.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card = QFrame(self)
            card.setFrameShape(QFrame.Shape.StyledPanel)
            card.setAutoFillBackground(True)
            card_lay = QVBoxLayout(card)
            card_lay.setContentsMargins(18, 14, 18, 14)
            card_lay.setSpacing(6)
            card_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._spinner = _SimpleSpinner(card, diameter=28)
            self._lbl_msg = QLabel("正在计算 2D 投影...", card)
            self._lbl_msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._lbl_sub = QLabel("", card)
            self._lbl_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            card_lay.addWidget(self._spinner, 0, Qt.AlignmentFlag.AlignCenter)
            card_lay.addWidget(self._lbl_msg, 0, Qt.AlignmentFlag.AlignCenter)
            card_lay.addWidget(self._lbl_sub, 0, Qt.AlignmentFlag.AlignCenter)
            outer.addWidget(card)
            if p is not None:
                p.installEventFilter(self)

        def eventFilter(self, obj, event):  # noqa: N802
            if obj is self.parent() and event.type() == QEvent.Type.Resize:
                self.setGeometry(obj.rect())
            return super().eventFilter(obj, event)

        def paintEvent(self, _evt) -> None:  # noqa: N802
            p = QPainter(self)
            p.fillRect(self.rect(), QColor(240, 240, 240, 150))
            p.end()

        def show_loading(self, message: str, subtitle: str = "") -> None:
            self._lbl_msg.setText(message)
            self._lbl_sub.setText(subtitle)
            self._lbl_sub.setVisible(bool(subtitle))
            if self.parent() is not None:
                self.setGeometry(self.parent().rect())
            self.raise_()
            self.setVisible(True)
            self._spinner.start()

        def hide_loading(self) -> None:
            self._spinner.stop()
            self.setVisible(False)

    return LoadingOverlay(parent)

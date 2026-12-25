"""
Unified GUI & CLI Exception Handling, Logging & User-Friendly Error Prompt Module (`core/error_handler.py`).

Provides:
  1. `format_exception_details(exc)` — Formats a concise error summary + full Python traceback string.
  2. `show_exception_dialog(parent, title, exc, context_hint)` — Pops up a native `QMessageBox.Critical` dialog
     with a clear human-readable message and an expandable `DetailedText` box containing the full traceback,
     while also logging the error to `logs/error_YYYY-MM-DD.log`.
  3. `@safe_gui_slot(context_zh, context_en)` — Decorator for PySide6 methods/slots so any unexpected exception
     inside a button click, menu action, or dialog callback is caught, logged, and displayed in a popup dialog
     instead of crashing or failing silently.
  4. `install_global_gui_exception_handler(window_getter)` — Hooks `sys.excepthook` and `threading.excepthook`
     to catch any unhandled exceptions globally.
"""

from functools import wraps
import sys
import threading
import traceback
from typing import Any, Callable, Optional, Tuple

from core.logger import get_logger

_ERR_LOGGER = get_logger("step2dxf.error_handler")


def format_exception_details(exc: BaseException) -> Tuple[str, str]:
    """Return `(short_summary, full_traceback_str)` for `exc`."""
    exc_type = type(exc).__name__
    short_msg = f"{exc_type}: {exc}"
    tb_str = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return short_msg, tb_str


def show_exception_dialog(
    parent: Any = None,
    title: str = "操作执行异常 / Execution Error",
    exc: Optional[BaseException] = None,
    context_hint: str = "",
) -> None:
    """
    Log the full traceback to `step2dxf.log` and display a `QMessageBox.Critical` dialog
    with expandable stack trace details if a Qt `QApplication` is active.
    """
    if exc is None:
        _t, exc_val, _tb = sys.exc_info()
        exc = exc_val or RuntimeError("Unknown error")

    short_msg, tb_str = format_exception_details(exc)
    prefix = f"[{context_hint}] " if context_hint else ""
    _ERR_LOGGER.error("%s%s\n%s", prefix, short_msg, tb_str)

    try:
        if parent is not None and hasattr(parent, "lbl_status"):
            parent.lbl_status.setText(f"错误: {short_msg}")
    except Exception:
        pass

    try:
        from PySide6.QtWidgets import QApplication, QMessageBox

        import os
        app = QApplication.instance()
        _is_headless_or_test = (
            os.environ.get("QT_QPA_PLATFORM", "").lower() in ("offscreen", "minimal")
            or os.environ.get("STEP2DXF_NO_MODAL_DIALOGS") == "1"
            or ("unittest" in sys.modules and getattr(parent, "isVisible", lambda: False)() is False)
        )
        if app is not None and not _is_headless_or_test:
            qt_parent = parent if hasattr(parent, "isWidgetType") else None
            box = QMessageBox(qt_parent)
            box.setIcon(QMessageBox.Critical)
            box.setWindowTitle(title)
            body = f"执行过程中发生异常：\n{short_msg}"
            if context_hint:
                body = f"功能模块：{context_hint}\n\n{body}"
            body += "\n\n可点击下方“显示详细信息 (Show Details...)”查看完整错误堆栈，或查看 logs/error_YYYY-MM-DD.log。"
            box.setText(body)
            box.setDetailedText(tb_str)
            box.setStandardButtons(QMessageBox.Ok)
            box.exec()
    except Exception:
        sys.stderr.write(f"\n[GUI Error Dialog] {title} - {prefix}{short_msg}\n{tb_str}\n")


def safe_gui_slot(context_zh: str = "界面操作", context_en: str = "GUI Action") -> Callable:
    """
    Decorator wrapping any GUI method/slot so exceptions are caught, logged, and presented
    via `show_exception_dialog` without crashing the application.
    """
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(self_obj: Any, *args: Any, **kwargs: Any) -> Any:
            try:
                try:
                    return func(self_obj, *args, **kwargs)
                except TypeError as te:
                    if args and not kwargs and "positional argument" in str(te):
                        return func(self_obj)
                    raise
            except Exception as exc:
                lang = getattr(self_obj, "lang", "zh_CN")
                title = "功能执行异常提示" if lang == "zh_CN" else "Execution Error"
                hint = context_zh if lang == "zh_CN" else context_en
                parent_w = self_obj
                show_exception_dialog(parent=parent_w, title=title, exc=exc, context_hint=hint)
                return None

        return wrapper

    return decorator


def install_global_gui_exception_handler(window_getter: Optional[Callable[[], Any]] = None) -> None:
    """
    Install global `sys.excepthook` and `threading.excepthook` handlers so any uncaught exception
    anywhere in the application is logged and displayed in a friendly error popup.
    """
    def _custom_excepthook(exc_type: Any, exc_value: BaseException, exc_tb: Any) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        parent = window_getter() if window_getter is not None else None
        show_exception_dialog(
            parent=parent,
            title="系统未捕获异常 / Unhandled Exception",
            exc=exc_value,
            context_hint="Global Exception Hook",
        )

    def _custom_thread_excepthook(args: Any) -> None:
        if issubclass(args.exc_type, KeyboardInterrupt):
            return
        tb_str = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        _ERR_LOGGER.error("[Background Thread Exception] %s: %s\n%s", args.exc_type.__name__, args.exc_value, tb_str)

    sys.excepthook = _custom_excepthook
    threading.excepthook = _custom_thread_excepthook

"""
Multi-File Categorized Industrial Logging System (`core/logger.py`).

Writes structured UTF-8 logs into the fixed `logs/` directory:
  1. `logs/app_YYYY-MM-DD.log`     : Application startup, UI actions, and configuration changes
  2. `logs/convert_YYYY-MM-DD.log` : 3D STEP import, OCCT HLR projection, layout, and DXF/PDF export
  3. `logs/error_YYYY-MM-DD.log`   : Dedicated WARNING / ERROR / CRITICAL traceback log
"""

import logging
import queue
import sys
from dataclasses import dataclass
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from core.app_paths import LOGS_DIR, ensure_standard_app_directories, resolve_app_resource


@dataclass
class GuiLogRecord:
    timestamp: str
    level: str
    stage: str
    message: str
    formatted: str


class QueueLogHandler(logging.Handler):
    def __init__(self, log_queue: "queue.Queue[GuiLogRecord]") -> None:
        super().__init__()
        self.log_queue = log_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            ts = datetime.fromtimestamp(record.created).strftime("%H:%M:%S.%f")[:-3]
            stage = getattr(record, "stage", "SYSTEM")
            msg = record.getMessage()
            formatted = f"[{ts}] [{record.levelname:<7}] [{stage:<14}] {msg}"
            self.log_queue.put_nowait(
                GuiLogRecord(
                    timestamp=ts,
                    level=record.levelname,
                    stage=str(stage),
                    message=msg,
                    formatted=formatted,
                )
            )
        except Exception:
            self.handleError(record)


class StageLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        if not hasattr(record, "stage"):
            record.stage = "SYSTEM"
        return super().format(record)


class _ConversionFilter(logging.Filter):
    """Filter records belonging to conversion/HLR/DXF pipeline stages."""
    def filter(self, record: logging.LogRecord) -> bool:
        stage = str(getattr(record, "stage", "SYSTEM")).upper()
        name = str(record.name).lower()
        return (
            stage not in ("SYSTEM", "GUI", "UI")
            or any(k in name for k in ("engine", "dxf", "pipeline", "hlr", "cli"))
        )


def configure_logging(
    log_file: Optional[str | Path] = None,
    log_dir: Optional[str | Path] = None,
    level: int = logging.INFO,
    gui_queue: Optional["queue.Queue[GuiLogRecord]"] = None,
    console_output: bool = True,
) -> logging.Logger:
    ensure_standard_app_directories()
    if log_dir:
        target_dir = Path(log_dir)
        target_dir = target_dir.resolve() if target_dir.is_absolute() else resolve_app_resource(target_dir)
    else:
        target_dir = LOGS_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now().strftime("%Y-%m-%d")

    if log_file:
        log_p = Path(log_file)
        app_log_path = log_p.resolve() if log_p.is_absolute() else resolve_app_resource(log_p)
    else:
        app_log_path = (target_dir / f"app_{date_tag}.log").resolve()
    conv_log_path = (app_log_path.parent / f"convert_{date_tag}.log").resolve()
    err_log_path = (app_log_path.parent / f"error_{date_tag}.log").resolve()

    logger = logging.getLogger("step2dxf")
    logger.setLevel(level)
    logger.propagate = False

    fmt = StageLogFormatter(
        fmt="%(asctime)s.%(msecs)03d | %(levelname)-7s | %(stage)-14s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    logger.handlers = [
        h for h in logger.handlers
        if isinstance(h, (RotatingFileHandler, QueueLogHandler))
    ]
    if console_output:
        console_h = logging.StreamHandler(sys.stderr)
        console_h.setLevel(level)
        console_h.setFormatter(fmt)
        logger.addHandler(console_h)

    existing_files = {
        Path(getattr(h, "baseFilename", "")).resolve()
        for h in logger.handlers
        if isinstance(h, RotatingFileHandler)
    }

    # 1. Main Application Log (`logs/app_YYYY-MM-DD.log`)
    if app_log_path not in existing_files:
        app_log_path.parent.mkdir(parents=True, exist_ok=True)
        fh_app = RotatingFileHandler(str(app_log_path), maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        fh_app.setLevel(level)
        fh_app.setFormatter(fmt)
        logger.addHandler(fh_app)

    # 2. Pipeline Conversion Log (`logs/convert_YYYY-MM-DD.log`)
    if conv_log_path not in existing_files:
        fh_conv = RotatingFileHandler(str(conv_log_path), maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        fh_conv.setLevel(level)
        fh_conv.setFormatter(fmt)
        fh_conv.addFilter(_ConversionFilter())
        logger.addHandler(fh_conv)

    # 3. Dedicated Error & Warning Log (`logs/error_YYYY-MM-DD.log`)
    if err_log_path not in existing_files:
        fh_err = RotatingFileHandler(str(err_log_path), maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        fh_err.setLevel(logging.WARNING)
        fh_err.setFormatter(fmt)
        logger.addHandler(fh_err)

    if gui_queue is not None and not any(isinstance(h, QueueLogHandler) for h in logger.handlers):
        qh = QueueLogHandler(gui_queue)
        qh.setLevel(level)
        logger.addHandler(qh)

    return logger


def get_app_logger() -> logging.Logger:
    logger = logging.getLogger("step2dxf")
    if not logger.handlers:
        return configure_logging()
    return logger


def get_logger(stage: str = "SYSTEM") -> logging.LoggerAdapter:
    return logging.LoggerAdapter(get_app_logger(), {"stage": stage})

"""Single source of truth for STEP2DXF application version (`core/version.py`)."""

from __future__ import annotations

import re
from pathlib import Path

_FALLBACK_VERSION = "4.0.11"


def _read_pyproject_version() -> str:
    try:
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        if pyproject.is_file():
            text = pyproject.read_text(encoding="utf-8")
            m = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
            if m:
                return m.group(1).strip()
    except Exception:
        pass
    return _FALLBACK_VERSION


APP_VERSION: str = _read_pyproject_version()


def get_app_version() -> str:
    """Return the active STEP2DXF semantic version string (e.g. '4.0.11')."""
    return APP_VERSION

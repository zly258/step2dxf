"""
Centralized Fixed Directory & Path Registry (`core/app_paths.py`).

Enforces a clean, predictable industrial directory layout at the application root:
  step2dxf/
  ├── assets/icons/           # Application EXE/window icons (step2dxf_logo.ico, .png, .svg)
  ├── config/                 # Global configuration files (drawing_config.json)
  ├── logs/                   # Categorized runtime logs (app_YYYYMMDD.log, convert_YYYYMMDD.log, error_YYYYMMDD.log)
  ├── output/                 # Default output folders (dxf/, pdf/, previews/, bom/)
  ├── projects/               # Per-model project workspaces & built-in samples (projects/samples/)
  └── templates/              # DXF frame templates (frames/) & symbol block templates (symbols/)
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Dict

if getattr(sys, "frozen", False):
    APP_ROOT_DIR: Path = Path(sys.executable).resolve().parent
else:
    APP_ROOT_DIR: Path = Path(__file__).resolve().parent.parent.parent

ASSETS_DIR: Path = APP_ROOT_DIR / "assets"
ICONS_DIR: Path = ASSETS_DIR / "icons"
LOGO_ICO_PATH: Path = ICONS_DIR / "step2dxf_logo.ico"
LOGO_PNG_PATH: Path = ICONS_DIR / "step2dxf_logo.png"
LOGO_SVG_PATH: Path = ICONS_DIR / "step2dxf_logo.svg"

CONFIG_DIR: Path = APP_ROOT_DIR / "config"
DEFAULT_CONFIG_JSON: Path = CONFIG_DIR / "drawing_config.json"
DEFAULT_LLM_CONFIG_JSON: Path = CONFIG_DIR / "llm_config.json"

LOGS_DIR: Path = APP_ROOT_DIR / "logs"

OUTPUT_DIR: Path = APP_ROOT_DIR / "output"
OUTPUT_DXF_DIR: Path = OUTPUT_DIR / "dxf"
OUTPUT_PDF_DIR: Path = OUTPUT_DIR / "pdf"
OUTPUT_PREVIEWS_DIR: Path = OUTPUT_DIR / "previews"
OUTPUT_BOM_DIR: Path = OUTPUT_DIR / "bom"

PROJECTS_DIR: Path = APP_ROOT_DIR / "projects"
SAMPLES_DIR: Path = PROJECTS_DIR / "samples"
LEGACY_PROJECTS_CONFIG: Path = PROJECTS_DIR / "drawing_config.json"
DEFAULT_EXPORT_DXF_DIR: Path = PROJECTS_DIR / "exports" / "dxf"
DEFAULT_HLR_CACHE_DIR: Path = PROJECTS_DIR / ".hlr_cache"
PROJECT_TEMPLATES_DIR: Path = PROJECTS_DIR / "_project_templates"

TEMPLATES_DIR: Path = APP_ROOT_DIR / "templates"
FRAMES_TEMPLATES_DIR: Path = TEMPLATES_DIR / "frames"
SYMBOLS_TEMPLATES_DIR: Path = TEMPLATES_DIR / "symbols"


def resolve_app_resource(path: str | Path | None = None, *default_parts: str | Path) -> Path:
    """Resolve an application resource path against APP_ROOT_DIR, never against cwd.

    Relative paths are always rooted at APP_ROOT_DIR. Absolute paths are returned resolved.
    Empty/None uses APP_ROOT.joinpath(*default_parts), or APP_ROOT if no parts are given.
    """
    if path is None or (isinstance(path, str) and not str(path).strip()):
        return APP_ROOT_DIR.joinpath(*default_parts) if default_parts else APP_ROOT_DIR
    p = Path(path)
    if p.is_absolute():
        return p.resolve()
    return (APP_ROOT_DIR / p).resolve()


def as_app_relative(path: str | Path) -> str:
    """If path is under APP_ROOT, return a posix relative string; otherwise return posix form."""
    p = Path(path)
    resolved = p.resolve() if p.is_absolute() else (APP_ROOT_DIR / p).resolve()
    try:
        return resolved.relative_to(APP_ROOT_DIR.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def migrate_legacy_global_config() -> Path:
    """Copy projects/drawing_config.json to config/ if the latter is missing. Do not delete the legacy file."""
    ensure_standard_app_directories()
    if not DEFAULT_CONFIG_JSON.exists() and LEGACY_PROJECTS_CONFIG.exists():
        DEFAULT_CONFIG_JSON.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LEGACY_PROJECTS_CONFIG, DEFAULT_CONFIG_JSON)
    return DEFAULT_CONFIG_JSON


def resolve_global_config_path(explicit: str | Path | None = None) -> Path:
    """Resolve the shared global config path, migrating the legacy file when needed."""
    if explicit is not None and str(explicit).strip():
        resolved = resolve_app_resource(explicit)
        if resolved.resolve() == DEFAULT_CONFIG_JSON.resolve():
            migrate_legacy_global_config()
            return DEFAULT_CONFIG_JSON
        return resolved
    return migrate_legacy_global_config()


def ensure_standard_app_directories(root: Path | None = None) -> Dict[str, Path]:
    """Ensure all fixed application directories exist on disk."""
    base = Path(root) if root is not None else APP_ROOT_DIR
    dirs = {
        "root": base,
        "assets_icons": base / "assets" / "icons",
        "config": base / "config",
        "logs": base / "logs",
        "output": base / "output",
        "output_dxf": base / "output" / "dxf",
        "output_pdf": base / "output" / "pdf",
        "output_previews": base / "output" / "previews",
        "output_bom": base / "output" / "bom",
        "projects": base / "projects",
        "samples": base / "projects" / "samples",
        "templates_frames": base / "templates" / "frames",
        "templates_symbols": base / "templates" / "symbols",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def open_directory_in_os(folder_path: str | Path) -> bool:
    """Open a fixed directory in Windows Explorer, macOS Finder, or Linux file manager."""
    p = Path(folder_path).resolve()
    p.mkdir(parents=True, exist_ok=True)
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
            subprocess.Popen(["xdg-open", str(p)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False

# Convenient short aliases
FRAMES_DIR: Path = FRAMES_TEMPLATES_DIR
SYMBOLS_DIR: Path = SYMBOLS_TEMPLATES_DIR
DEFAULT_CONFIG_FILE: Path = DEFAULT_CONFIG_JSON


def online_user_manual_url(lang: str) -> str:
    from urllib.parse import quote
    filename = "USER_GUIDE.md" if lang == "en_US" else "使用手册.md"
    return "https://github.com/zly258/step2dxf/blob/master/docs/" + quote(filename)

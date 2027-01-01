#!/usr/bin/env python3
"""
Simplified Release Packaging Script (`scripts/build_release.py`).
Strictly packaging-only: NEVER executes unit tests.

Packaging Policy:
- Cleans caches/build artifacts and optional temporary outputs while preserving
  all showcase assets under `projects/samples/` (`.stp`/`.step`, `manifest.csv`, `thumbs/`).
- Bundles ZERO `.dxf` files; standard GB/T templates regenerate automatically on first launch.
- Supports portable source `.zip`, standalone Windows EXE `.7z`/`.zip`, and Linux `.tar.xz` builds.
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
for _p in (str(SRC_DIR), str(ROOT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _read_version() -> str:
    pyproject = ROOT_DIR / "pyproject.toml"
    if pyproject.is_file():
        m = re.search(r'^version\s*=\s*["\']([^"\']+)["\']', pyproject.read_text(encoding="utf-8"), re.MULTILINE)
        if m:
            return m.group(1).strip()
    return "0.0.0"


def _default_archive_name(version: str, exe: bool, archive_format: str) -> str:
    if not exe:
        return f"dist/step2dxf_v{version}_release.zip"
    if archive_format == "7z" or (archive_format == "auto" and sys.platform.startswith("win")):
        return f"dist/step2dxf_v{version}_win64.7z"
    if archive_format == "tar.xz":
        return f"dist/step2dxf_v{version}_linux64.tar.xz"
    if archive_format == "tar.gz":
        return f"dist/step2dxf_v{version}_linux64.tar.gz"
    if archive_format == "zip":
        return f"dist/step2dxf_v{version}_release.zip"
    plat = "linux64" if sys.platform.startswith("linux") else "win64"
    suffix = ".tar.xz" if plat == "linux64" else ".7z"
    return f"dist/step2dxf_v{version}_{plat}{suffix}"


OBSOLETE_ROOT_DIRS = ("models", "examples", "out", ".cache", "build", "dist")
EXCLUDE_DIR_NAMES = {"__pycache__", ".git", ".pytest_cache", ".mypy_cache", "dist", "build", ".cache", "logs", ".venv", "venv", ".tmp"}


def _detect_preferred_occt_backend() -> str:
    """Detect whether the `cadquery-ocp` (`OCP`) OCCT backend is installed."""
    return "OCP" if importlib.util.find_spec("OCP") is not None else "NONE"


def clean_temp_artifacts(root: Path, clean_outputs: bool = False) -> None:
    """Remove caches, obsolete folders, and optional output deliverables without deleting sample assets."""
    for folder in OBSOLETE_ROOT_DIRS:
        target = root / folder
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)

    for p in list(root.rglob("*")):
        if p.is_dir() and p.name in ("__pycache__", ".pytest_cache", ".mypy_cache", "build"):
            shutil.rmtree(p, ignore_errors=True)
        elif p.is_file() and (p.suffix in (".pyc", ".pyo") or p.name.startswith("_tmp_")):
            p.unlink(missing_ok=True)

    if clean_outputs and (root / "projects").exists():
        for child in (root / "projects").iterdir():
            if child.name != "samples":
                if child.is_dir():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
        # Keep .stp/.step, manifest.csv, and thumbs/*.png inside projects/samples; strip only stray .dxf/.pdf
        samples_dir = root / "projects" / "samples"
        if samples_dir.is_dir():
            for f in samples_dir.rglob("*"):
                if f.is_file() and f.suffix.lower() in (".dxf", ".pdf"):
                    f.unlink(missing_ok=True)

    if clean_outputs and (root / "output").exists():
        for sub in (root / "output").rglob("*"):
            if sub.is_file() and not sub.name.startswith("."):
                sub.unlink(missing_ok=True)

    for sub_name in ("dxf", "pdf", "previews", "bom"):
        d = root / "output" / sub_name
        d.mkdir(parents=True, exist_ok=True)
        (d / ".gitkeep").write_text("", encoding="utf-8")


def _reset_config_if_needed(root: Path, reset_config: bool) -> None:
    cfg_path = root / "config" / "drawing_config.json"
    if not reset_config and cfg_path.exists():
        return
    from core.config_manager import DrawingConfig
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    DrawingConfig().save_global_preferences_json(cfg_path)


def package_portable_zip(root: Path, out_zip_path: Path) -> Path:
    """Create a clean portable source `.zip` under `step2dxf/` with ZERO `.dxf` files."""
    out_zip_path.parent.mkdir(parents=True, exist_ok=True)
    if out_zip_path.exists():
        out_zip_path.unlink()

    with zipfile.ZipFile(out_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for fp in sorted(root.rglob("*")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(root)
            parts = rel.parts
            if any(part in EXCLUDE_DIR_NAMES for part in parts):
                continue
            if fp.suffix.lower() in (".pyc", ".pyo", ".dxf"):
                continue
            if parts[0] == "projects":
                if len(parts) < 3 or parts[1] != "samples":
                    continue
                if fp.suffix.lower() in (".dxf", ".pdf"):
                    continue
            if parts[0] == "output" and fp.name != ".gitkeep":
                continue
            zf.write(fp, arcname=f"step2dxf/{rel.as_posix()}")

        for keep_rel in ("templates/frames/.gitkeep", "templates/symbols/.gitkeep"):
            zf.writestr(f"step2dxf/{keep_rel}", "")

    return out_zip_path


PYINSTALLER_EXCLUDES = (
    "vtk", "vtkmodules", "ocp_vscode", "cadquery", "llvmlite", "numba",
    "scipy", "pandas", "wx", "tkinter", "_tkinter", "pytest", "IPython",
    "jupyter", "notebook", "PyQt5", "PyQt6", "cryptography", "lxml",
    "sqlalchemy", "tornado", "zmq", "bokeh", "sympy",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.Qt3DInput",
    "PySide6.Qt3DLogic", "PySide6.Qt3DExtras", "PySide6.QtCharts",
    "PySide6.QtDataVisualization", "PySide6.QtSql", "PySide6.QtTest",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtSensors",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning",
    "PySide6.QtLocation", "PySide6.QtSerialPort", "PySide6.QtRemoteObjects",
    "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtPdf", "PySide6.QtPdfWidgets",
)


def build_pyinstaller_exe(root: Path, backend: str) -> int:
    """Build standalone executable via PyInstaller."""
    ico_path = root / "assets" / "icons" / "step2dxf_logo.ico"
    print(f"[PyInstaller] Active OCCT backend: {backend}")
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--windowed",
        "--name=step2dxf",
        "--paths=src",
        "--hidden-import=gui.export_controller",
        "--hidden-import=gui.cad_canvas_items",
        "--hidden-import=gui.convert_worker",
        "--hidden-import=gui.fluent_theme",
        "--hidden-import=gui.onboarding_dialog",
        "--hidden-import=gui.checker_panel",
        "--hidden-import=gui.manual_dim_controller",
        "--hidden-import=gui.viewer_3d_tools",
        "--hidden-import=dxf.drawing_checker",
        "--hidden-import=dxf.ordinate_and_dedup",
        "--hidden-import=dxf.assembly_enhancements",
        "--hidden-import=engine.advanced_section",
        "--hidden-import=engine.thread_recognizer",
        "--hidden-import=engine.pmi_reader",
        "--hidden-import=engine.parallel_hlr",
        "--hidden-import=core.presets",
        "--hidden-import=core.associativity_engine",
        "--hidden-import=core.profile_packager",
        "--hidden-import=PySide6.QtSvg",
        "--hidden-import=gui.startup_notice",
        "--hidden-import=ezdxf",
        "--hidden-import=shapely",
        "--collect-data=ezdxf",
    ]
    if sys.platform.startswith("linux"):
        # cadquery-ocp 8.x ships the OCP bindings as a package with hundreds of
        # generated submodules plus a sibling cadquery_ocp.libs/ directory;
        # collect them all explicitly so the frozen bundle can import OCP.
        cmd.append("--collect-all=OCP")
    if sys.platform.startswith("win") and ico_path.is_file():
        cmd.append(f"--icon={ico_path}")
    _gui_assets = root / "src" / "gui" / "assets"
    if _gui_assets.is_dir():
        cmd.append(f"--add-data={_gui_assets}{os.pathsep}gui/assets")
    dynamic_excludes = list(PYINSTALLER_EXCLUDES) + ["PIL.AvifImagePlugin", "OCC"]
    for mod in dynamic_excludes:
        cmd.append(f"--exclude-module={mod}")
    cmd.append(str(root / "main.py"))
    return subprocess.call(cmd, cwd=str(root))


def _prune_dist_dir(exe_dir: Path, backend: str, keep_sw_opengl: bool = False) -> None:
    internal = exe_dir / "_internal"
    if not internal.is_dir():
        return

    remove_dirs = [
        internal / "vtk", internal / "vtkmodules", internal / "vtk.libs",
        internal / "PySide6" / "qml", internal / "PySide6" / "Qt" / "qml",
        internal / "matplotlib" / "mpl-data" / "sample_data",
        internal / "matplotlib" / "tests", internal / "numpy" / "tests",
        internal / "ezdxf" / "tests", internal / "shapely" / "tests",
    ]
    remove_dirs.append(internal / "OCC")

    # Windows 布局：_internal/PySide6/plugins；Linux 布局：_internal/PySide6/Qt/plugins。
    for qt_plugins in (internal / "PySide6" / "plugins", internal / "PySide6" / "Qt" / "plugins"):
        if not qt_plugins.is_dir():
            continue
        for p_name in (
            "qmltooling", "scenegraph", "multimedia", "sqldrivers", "webview",
            "position", "sensors", "texttospeech", "virtualkeyboard", "geoservices",
            "canbus", "designer", "assetimporters", "geometryloaders", "renderers",
            "renderplugins", "sceneparsers", "networkinformation",
        ):
            remove_dirs.append(qt_plugins / p_name)

    for d in remove_dirs:
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)

    qt_dir = internal / "PySide6"
    qt_globs = [
        "Qt6Quick*.dll", "Qt6Qml*.dll", "Qt6Pdf*.dll", "Qt6ShaderTools*.dll",
        "Qt6VirtualKeyboard*.dll", "Qt6Multimedia*.dll", "Qt6WebEngine*.dll",
        "Qt6Designer*.dll", "Qt6Sql*.dll", "Qt6Charts*.dll", "Qt63D*.dll",
        "Qt6Test*.dll", "Qt6Help*.dll", "Qt6Sensors*.dll", "Qt6Bluetooth*.dll",
        "Qt6Nfc*.dll", "Qt6Positioning*.dll", "Qt6Location*.dll", "Qt6SerialPort*.dll",
        "Qt6RemoteObjects*.dll", "Qt6WebChannel*.dll", "Qt6WebSockets*.dll",
        "Qt6Scxml*.dll", "Qt6StateMachine*.dll", "Qt6TextToSpeech*.dll",
        "QtQuick*.pyd", "QtQml*.pyd", "QtPdf*.pyd", "QtMultimedia*.pyd",
        "Qt3D*.pyd", "QtCharts*.pyd", "QtSql*.pyd", "QtTest*.pyd",
    ]
    # Linux 共享库：与 Windows 侧同名模块一一对应（PySide6 钩子会把它们一起拖入）
    qt_globs += [
        "libQt6Quick*.so*", "libQt6Qml*.so*", "libQt6Pdf*.so*",
        "libQt6ShaderTools*.so*", "libQt6VirtualKeyboard*.so*",
        "libQt6Multimedia*.so*", "libQt6WebEngine*.so*", "libQt6Designer*.so*",
        "libQt6Sql*.so*", "libQt6Charts*.so*", "libQt63D*.so*",
        "libQt6Test*.so*", "libQt6Help*.so*", "libQt6Sensors*.so*",
        "libQt6Bluetooth*.so*", "libQt6Nfc*.so*", "libQt6Positioning*.so*",
        "libQt6Location*.so*", "libQt6SerialPort*.so*",
        "libQt6RemoteObjects*.so*", "libQt6WebChannel*.so*",
        "libQt6WebSockets*.so*", "libQt6Scxml*.so*", "libQt6StateMachine*.so*",
        "libQt6TextToSpeech*.so*",
        # Linux 虚拟键盘插件（platforminputcontexts/libqtvirtualkeyboardplugin.so）
        "libqtvirtualkeyboard*.so*",
        # 仅被 GTK3 平台主题插件（platformthemes/libqgtk3.so）间接拖入的 GTK 栈
        "libgtk-3.so*", "libgdk-3.so*", "libatk-1.0.so*", "libatk-bridge-2.0.so*",
        "libgdk_pixbuf-2.0.so*", "libepoxy.so*", "libatspi.so*",
    ]
    if not keep_sw_opengl:
        qt_globs.append("opengl32sw.dll")
    qt_lib_dirs = [
        d for d in (
            internal,
            qt_dir,
            qt_dir / "Qt" / "lib",
            qt_dir / "Qt" / "plugins" / "platformthemes",
            qt_dir / "Qt" / "plugins" / "platforminputcontexts",
        )
        if d.is_dir()
    ]
    for lib_dir in qt_lib_dirs:
        for f in list(lib_dir.rglob("*")):
            if f.is_file() and any(fnmatch.fnmatch(f.name, pat) for pat in qt_globs):
                f.unlink(missing_ok=True)
    # GTK3 平台主题插件通常落在 _internal 或 _internal/PySide6/Qt/plugins/platformthemes
    gtk_globs = (
        "libqgtk3.so*", "libqgtk4.so*", "libgtk-3.so*", "libgdk-3.so*",
        "libatk-1.0.so*", "libatk-bridge-2.0.so*", "libgdk_pixbuf-2.0.so*",
        "libepoxy.so*", "libatspi.so*",
    )
    for base in (internal, qt_dir):
        if not base.is_dir():
            continue
        for f in list(base.rglob("*")):
            if f.is_file() and any(fnmatch.fnmatch(f.name, pat) for pat in gtk_globs):
                f.unlink(missing_ok=True)
    if qt_dir.is_dir():
        tr_dir = qt_dir / "translations"
        if tr_dir.is_dir():
            for qm in list(tr_dir.glob("*.qm")):
                if not any(tag in qm.name.lower() for tag in ("zh_cn", "zh_tw", "_en.")):
                    qm.unlink(missing_ok=True)

    pil_dir = internal / "PIL"
    if pil_dir.is_dir():
        for pat in ("_avif*.pyd", "_avif*.so", "_webp*.pyd", "_webp*.so"):
            for f in pil_dir.glob(pat):
                f.unlink(missing_ok=True)

    for f in list(internal.glob("vtk*.dll")):
        f.unlink(missing_ok=True)

    # Strip any README / docs / markdown files inside _internal
    for f in list(internal.rglob("*")):
        if f.is_file() and (f.name.lower().startswith("readme") or f.suffix.lower() == ".md"):
            f.unlink(missing_ok=True)


_DIST_FORBIDDEN_DIRS = ("src", "scripts", "tests", "docs", ".git", "__pycache__")
_DIST_FORBIDDEN_ROOT_FILES = (
    "README.md", "README.txt", "README", "main.py", "pyproject.toml",
    "requirements.txt", "environment.yml", "start.ps1", "package.ps1",
)
_PROJECT_PKG_NAMES = {"core", "dxf", "engine", "gui", "cli"}


def _enforce_clean_dist_dir(exe_dir: Path) -> None:
    """Guarantee dist/step2dxf contains ZERO README/docs and ZERO project source files."""
    if not exe_dir.is_dir():
        return

    # 1. Remove forbidden source/doc directories at dist root and inside _internal
    for base in (exe_dir, exe_dir / "_internal"):
        if not base.is_dir():
            continue
        for dname in _DIST_FORBIDDEN_DIRS:
            d = base / dname
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
        # Remove any loose project package .py source files if ever copied into dist/_internal
        for pkg in _PROJECT_PKG_NAMES:
            pkg_dir = base / pkg
            if pkg_dir.is_dir():
                for pyf in list(pkg_dir.rglob("*.py")):
                    pyf.unlink(missing_ok=True)

    # 2. Remove forbidden root files (README, main.py, scripts, configs for dev)
    for fname in _DIST_FORBIDDEN_ROOT_FILES:
        f = exe_dir / fname
        if f.is_file():
            f.unlink(missing_ok=True)

    # 3. Remove any stray README*, *.md, or loose *.py at dist root or projects/
    for f in list(exe_dir.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(exe_dir)
        name_low = f.name.lower()
        if name_low.startswith("readme") or f.suffix.lower() == ".md":
            f.unlink(missing_ok=True)
        elif f.suffix.lower() == ".py" and (len(rel.parts) == 1 or rel.parts[0] != "_internal"):
            f.unlink(missing_ok=True)


def _stage_ocp_runtime_libs(exe_dir: Path) -> None:
    """Stage cadquery_ocp.libs next to _internal so OCP.so's $ORIGIN RPATH resolves."""
    if not sys.platform.startswith("linux"):
        return
    spec = importlib.util.find_spec("OCP")
    if not spec or not spec.origin:
        return
    pkg_parent = Path(spec.origin).resolve().parent.parent
    candidates = list(pkg_parent.glob("*ocp*.libs")) + [pkg_parent / "OCP.libs"]
    for cand in candidates:
        if not cand.is_dir():
            continue
        dst = exe_dir / "_internal" / cand.name
        if dst.exists():
            shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(cand, dst)
        print(f"[OCP] staged {cand.name} -> {dst.relative_to(exe_dir)} ({len(list(dst.iterdir()))} files)")


def _stage_exe_runtime_files(root: Path, exe_dir: Path) -> None:
    for folder_name in ("assets", "config"):
        src_dir = root / folder_name
        dst_dir = exe_dir / folder_name
        if src_dir.exists():
            if dst_dir.exists():
                shutil.rmtree(dst_dir, ignore_errors=True)
            shutil.copytree(src_dir, dst_dir)

    # Stage projects/samples (keep .stp/.step, manifest.csv, thumbs/)
    samples_src = root / "projects" / "samples"
    samples_dst = exe_dir / "projects" / "samples"
    if samples_dst.exists():
        shutil.rmtree(samples_dst, ignore_errors=True)
    if samples_src.exists():
        shutil.copytree(
            samples_src,
            samples_dst,
            ignore=shutil.ignore_patterns("*.dxf", "*.pdf", "__pycache__"),
        )

    for sub_rel in ("output/dxf", "output/pdf", "output/previews", "output/bom", "templates/frames", "templates/symbols"):
        d = exe_dir / sub_rel
        d.mkdir(parents=True, exist_ok=True)
        (d / ".gitkeep").write_text("", encoding="utf-8")

    # Enforce strict policy: ZERO README/docs and ZERO project source code in dist/
    _enforce_clean_dist_dir(exe_dir)


def _find_7z_executable() -> str | None:
    for cand in ("7z", "7za", r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        found = shutil.which(cand) if not Path(cand).is_absolute() else (cand if Path(cand).exists() else None)
        if found:
            return found
    return None


def package_dir_to_7z(src_dir: Path, out_7z_path: Path, arc_root_name: str = "step2dxf") -> Path:
    out_7z_path.parent.mkdir(parents=True, exist_ok=True)
    if out_7z_path.exists():
        out_7z_path.unlink()

    seven_z = _find_7z_executable()
    if seven_z:
        cmd = [seven_z, "a", "-t7z", "-m0=lzma2", "-mx=9", "-mfb=64", "-md=64m", "-ms=on", "-mmt=on", str(out_7z_path.resolve()), src_dir.name]
        rc = subprocess.call(cmd, cwd=str(src_dir.parent))
        if rc == 0 and out_7z_path.exists():
            return out_7z_path

    try:
        import py7zr  # type: ignore
        with py7zr.SevenZipFile(out_7z_path, "w") as archive:
            archive.writeall(src_dir, arcname=arc_root_name)
        return out_7z_path
    except ImportError as exc:
        raise RuntimeError("未检测到 7-Zip (7z.exe) 或 py7zr，请安装 7-Zip 或运行 pip install py7zr。") from exc


def package_dir_to_tar_gz(src_dir: Path, out_tar_path: Path, arc_root_name: str = "step2dxf") -> Path:
    """Compress the standalone Linux bundle into .tar.gz preserving the executable bit."""
    out_tar_path.parent.mkdir(parents=True, exist_ok=True)
    if out_tar_path.exists():
        out_tar_path.unlink()
    exe = src_dir / "step2dxf"
    if exe.is_file():
        exe.chmod(exe.stat().st_mode | 0o111)
    with tarfile.open(out_tar_path, "w:gz") as tf:
        tf.add(str(src_dir), arcname=arc_root_name)
    return out_tar_path


def package_dir_to_tar_xz(src_dir: Path, out_tar_path: Path, arc_root_name: str = "step2dxf") -> Path:
    """Compress the standalone Linux bundle into .tar.xz preserving the executable bit."""
    out_tar_path.parent.mkdir(parents=True, exist_ok=True)
    if out_tar_path.exists():
        out_tar_path.unlink()
    exe = src_dir / "step2dxf"
    if exe.is_file():
        exe.chmod(exe.stat().st_mode | 0o111)
    with tarfile.open(out_tar_path, "w:xz", preset=6) as tf:
        tf.add(str(src_dir), arcname=arc_root_name)
    return out_tar_path


def strip_linux_binaries(exe_dir: Path) -> None:
    """Run `strip --strip-unneeded` over ELF shared libraries inside the Linux bundle."""
    if not sys.platform.startswith("linux"):
        return
    internal = exe_dir / "_internal"
    if not internal.is_dir():
        return
    strip_bin = shutil.which("strip")
    if not strip_bin:
        print("[strip] strip not found, skipped")
        return
    targets = []
    for f in internal.rglob("*"):
        if not f.is_file() or ".so" not in f.name:
            continue
        try:
            with f.open("rb") as fh:
                if fh.read(4) != b"\x7fELF":
                    continue
        except OSError:
            continue
        targets.append(f)
    if not targets:
        return
    ok = 0
    for start in range(0, len(targets), 64):
        chunk = targets[start:start + 64]
        rc = subprocess.run(
            [strip_bin, "--strip-unneeded", *[str(t) for t in chunk]],
            capture_output=True,
        ).returncode
        if rc == 0:
            ok += len(chunk)
            continue
        for t in chunk:
            r = subprocess.run([strip_bin, "--strip-unneeded", str(t)], capture_output=True)
            if r.returncode == 0:
                ok += 1
    print(f"[strip] stripped {ok}/{len(targets)} shared libraries")


def package_exe_zip(exe_dir: Path, out_zip_path: Path) -> Path:
    out_zip_path.parent.mkdir(parents=True, exist_ok=True)
    if out_zip_path.exists():
        out_zip_path.unlink()
    with zipfile.ZipFile(out_zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        _enforce_clean_dist_dir(exe_dir)
        for fp in sorted(exe_dir.rglob("*")):
            if not fp.is_file():
                continue
            if fp.suffix.lower() in (".dxf", ".md") or fp.name.lower().startswith("readme"):
                continue
            zf.write(fp, arcname=f"step2dxf/{fp.relative_to(exe_dir).as_posix()}")
    return out_zip_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean and package step2dxf release archive (no tests).")
    parser.add_argument("--out", default=None, help="Output archive path (defaults to platform/version based name)")
    parser.add_argument("--clean-outputs", action="store_true", help="Clean temporary workspaces and output deliverables")
    parser.add_argument("--reset-config", action="store_true", help="Reset config/drawing_config.json to defaults")
    parser.add_argument("--exe", action="store_true", help="Build standalone executable via PyInstaller")
    parser.add_argument("--format", choices=("auto", "zip", "7z", "tar.xz", "tar.gz"), default="auto", help="Archive format")
    parser.add_argument("--keep-sw-opengl", action="store_true", help="Keep PySide6 opengl32sw.dll software OpenGL fallback")
    args = parser.parse_args()

    version = _read_version()
    out_arg = args.out or _default_archive_name(version, bool(args.exe), args.format)
    out_path = Path(out_arg)
    if not out_path.is_absolute():
        out_path = ROOT_DIR / out_path

    backend = _detect_preferred_occt_backend()

    print("=== [1/3] 清理临时缓存与冗余目录 ===")
    clean_temp_artifacts(ROOT_DIR, clean_outputs=bool(args.clean_outputs))
    _reset_config_if_needed(ROOT_DIR, reset_config=bool(args.reset_config))

    out_lower = str(out_path).lower()
    use_tar_xz = (args.format == "tar.xz") or (args.format == "auto" and out_lower.endswith((".tar.xz", ".txz")))
    use_tar_gz = (args.format == "tar.gz") or (args.format == "auto" and out_lower.endswith((".tar.gz", ".tgz")))
    use_7z = (args.format == "7z") or (args.format == "auto" and out_lower.endswith(".7z"))

    if args.exe:
        print("=== [2/3] 构建独立 EXE（不执行测试） ===")
        rc = build_pyinstaller_exe(ROOT_DIR, backend=backend)
        if rc != 0:
            print(f"[ERROR] PyInstaller 构建失败 (退出码: {rc})", file=sys.stderr)
            return rc
        exe_dir = ROOT_DIR / "dist" / "step2dxf"
        _prune_dist_dir(exe_dir, backend=backend, keep_sw_opengl=bool(args.keep_sw_opengl))
        _stage_ocp_runtime_libs(exe_dir)
        _stage_exe_runtime_files(ROOT_DIR, exe_dir)
        strip_linux_binaries(exe_dir)

        print("=== [3/3] 压缩 EXE 发布包 ===")
        if use_tar_xz:
            out_arc = package_dir_to_tar_xz(exe_dir, out_path)
        elif use_tar_gz:
            out_arc = package_dir_to_tar_gz(exe_dir, out_path)
        elif use_7z:
            out_arc = package_dir_to_7z(exe_dir, out_path)
        else:
            out_arc = package_exe_zip(exe_dir, out_path)
        print(f"[OK] 打包完成: {out_arc} ({out_arc.stat().st_size / (1024 * 1024):.2f} MB)")
        return 0

    print("=== [2/3] 跳过 EXE 构建（源码便携模式） ===")
    print("=== [3/3] 压缩源码发布包（不执行测试） ===")
    out_zip = package_portable_zip(ROOT_DIR, out_path)
    print(f"[OK] 打包完成: {out_zip} ({out_zip.stat().st_size / (1024 * 1024):.2f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

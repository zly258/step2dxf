# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_data_files

datas = []
datas += collect_data_files('ezdxf')
_gui_assets = os.path.join('src', 'gui', 'assets')
for _name in ('alipay_qr.png', 'check_white.png'):
    _p = os.path.join(_gui_assets, _name)
    if os.path.isfile(_p):
        datas.append((_p, 'gui/assets'))


a = Analysis(
    ['D:/workspace/inventor/step2dxf/main.py'],
    pathex=['src'],
    binaries=[],
    datas=datas,
    hiddenimports=['gui.startup_notice', 'gui.export_controller', 'gui.cad_canvas_items', 'gui.convert_worker', 'gui.fluent_theme', 'gui.onboarding_dialog', 'gui.checker_panel', 'gui.manual_dim_controller', 'gui.viewer_3d_tools', 'dxf.drawing_checker', 'dxf.ordinate_and_dedup', 'dxf.assembly_enhancements', 'engine.advanced_section', 'engine.thread_recognizer', 'engine.pmi_reader', 'engine.parallel_hlr', 'core.presets', 'core.associativity_engine', 'core.profile_packager', 'PySide6.QtSvg', 'ezdxf', 'shapely'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['vtk', 'vtkmodules', 'ocp_vscode', 'cadquery', 'llvmlite', 'numba', 'scipy', 'pandas', 'wx', 'tkinter', '_tkinter', 'pytest', 'IPython', 'jupyter', 'notebook', 'PyQt5', 'PyQt6', 'cryptography', 'lxml', 'sqlalchemy', 'tornado', 'zmq', 'bokeh', 'sympy', 'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick', 'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtMultimedia', 'PySide6.QtMultimediaWidgets', 'PySide6.Qt3DCore', 'PySide6.Qt3DRender', 'PySide6.Qt3DInput', 'PySide6.Qt3DLogic', 'PySide6.Qt3DExtras', 'PySide6.QtCharts', 'PySide6.QtDataVisualization', 'PySide6.QtSql', 'PySide6.QtTest', 'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtSensors', 'PySide6.QtBluetooth', 'PySide6.QtNfc', 'PySide6.QtPositioning', 'PySide6.QtLocation', 'PySide6.QtSerialPort', 'PySide6.QtRemoteObjects', 'PySide6.QtWebChannel', 'PySide6.QtWebSockets', 'PySide6.QtPdf', 'PySide6.QtPdfWidgets', 'PIL.AvifImagePlugin'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='step2dxf',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['D:/workspace/inventor/step2dxf/assets/icons/step2dxf_logo.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='step2dxf',
)

"""
Pure Native PySide6 + OCCT GUI Package (`gui/__init__.py`).
Uses PEP 562 lazy attribute loading so headless CLI & icon build scripts can import
`gui.logo_icon` without eagerly loading `PySide6`.
"""

__all__ = ["Step2DxfPySideWindow", "launch_pyside_workbench"]


def __getattr__(name: str):
    if name in ("Step2DxfPySideWindow", "launch_pyside_workbench"):
        from .pyside_app import Step2DxfPySideWindow, launch_pyside_workbench
        return Step2DxfPySideWindow if name == "Step2DxfPySideWindow" else launch_pyside_workbench
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

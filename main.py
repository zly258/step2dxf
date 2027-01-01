#!/usr/bin/env python3
"""
Main Entry Point (`main.py`) for the `step2dxf` 3D STEP -> 2D Engineering DXF/PDF System.
- Running `python main.py` with no arguments launches the native PySide6 Desktop GUI.
- Running `python main.py convert <input.stp> -o <output.dxf>` or `python main.py batch <in_dir> --out-dir <out_dir>` runs the CLI.
"""

import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for _stream in (sys.stdout, sys.stderr):
        if _stream is not None and hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

ROOT_DIR = Path(__file__).resolve().parent
SRC_DIR = ROOT_DIR / "src"
for p in (str(SRC_DIR), str(ROOT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from cli.runner_cli import main


if __name__ == "__main__":
    if len(sys.argv) == 1:
        raise SystemExit(main(["--gui"]))
    raise SystemExit(main())

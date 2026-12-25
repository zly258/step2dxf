"""step2dxf automated test suite."""
import sys
from pathlib import Path as _Path
_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

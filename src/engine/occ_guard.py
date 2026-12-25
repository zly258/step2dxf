"""Process-wide serialization for native OpenCASCADE API calls.

OCC is not thread-safe. The convert/refresh worker and the 3D viewer may both
enter STEPControl_Reader, HLR, B-Rep, or AIS at the same time. Hold this RLock
only around those native entry points — never across ezdxf / Shapely / text
STEP parsing or ordinary file I/O.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

OCC_LOCK = threading.RLock()


def occ_lock() -> threading.RLock:
    """Return the process-wide OCC RLock (tests may assert it exists)."""
    return OCC_LOCK


@contextmanager
def occ_locked() -> Iterator[None]:
    with OCC_LOCK:
        yield

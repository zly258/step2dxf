"""Content-aware identity for STEP imports and persisted HLR caches."""
from __future__ import annotations

import hashlib
from pathlib import Path


def source_sha256(path: str | Path) -> str:
    """Hash all source bytes in bounded memory, not only metadata or STEP headers."""
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_file_identity(path: str | Path) -> str:
    """Keep copy-compatible names, but never equate different source contents.

    Do not memoize from size/mtime: revisions can preserve both on disk.
    """
    path = Path(path)
    before = path.stat()
    digest = source_sha256(path)
    after = path.stat()
    stamp = lambda st: (st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_dev)
    if stamp(before) != stamp(after):
        raise OSError(f"STEP source changed while computing its identity: {path}")
    return f"{path.name}::{after.st_size}::{after.st_mtime_ns}::{digest}"

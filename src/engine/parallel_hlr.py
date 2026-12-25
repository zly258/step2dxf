"""
Multi-Core Parallel HLR Dispatcher & Content-Hash Disk Cache (`engine/parallel_hlr.py`).

Provides:
- ``compute_geometry_hash``: deterministic SHA-256 cache key over STEP content,
  target view names, and canonicalized configuration signature.
- ``DiskHlrCache``: thread-safe, atomic gzip-JSON disk cache with deterministic LRU eviction.
- ``run_parallel_hlr_jobs``: concurrent HLR dispatcher supporting
  ``ThreadPoolExecutor`` / ``ProcessPoolExecutor`` with automatic safe fallback
  to sequential execution when ``worker_fn`` is non-picklable or ``len(jobs) <= 1``,
  returning results in deterministic input order plus timing and cache-hit telemetry.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
import gzip
import hashlib
import json
import os
from pathlib import Path
import pickle
import re
import tempfile
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple, Union

_SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_HASH_DOMAIN_PREFIX = b"step2dxf:hlr:v1\x00"


def _canonical_json(obj: Any) -> str:
    if hasattr(obj, "__dataclass_fields__"):
        obj = asdict(obj)
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def compute_geometry_hash(
    step_bytes_or_path: Union[bytes, bytearray, memoryview, str, os.PathLike[str]],
    view_names: Union[str, Iterable[str]],
    config_sig: Any,
) -> str:
    """Compute a deterministic SHA-256 hex digest for STEP geometry, view set, and config.

    Parameters
    ----------
    step_bytes_or_path:
        Raw STEP bytes or path to an existing STEP file on disk.
    view_names:
        Single view name or iterable of view names (order-independent, case-insensitive).
    config_sig:
        Configuration string, dict, dataclass, or JSON-serializable signature.
    """
    hasher = hashlib.sha256()
    hasher.update(_HASH_DOMAIN_PREFIX)

    if isinstance(step_bytes_or_path, (bytes, bytearray, memoryview)):
        raw_bytes = bytes(step_bytes_or_path)
        hasher.update(f"bytes:{len(raw_bytes)}\x00".encode("utf-8"))
        hasher.update(raw_bytes)
    else:
        path = Path(step_bytes_or_path)
        if not path.is_file():
            raise FileNotFoundError(f"STEP file not found for hashing: {path}")
        size = path.stat().st_size
        hasher.update(f"bytes:{size}\x00".encode("utf-8"))
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                hasher.update(chunk)

    hasher.update(b"\x00views:")
    if isinstance(view_names, str):
        norm_views = [view_names.strip().upper()]
    else:
        norm_views = sorted({str(v).strip().upper() for v in view_names if str(v).strip()})
    hasher.update(_canonical_json(norm_views).encode("utf-8"))

    hasher.update(b"\x00config:")
    if isinstance(config_sig, str):
        cfg_bytes = config_sig.encode("utf-8")
    else:
        cfg_bytes = _canonical_json(config_sig).encode("utf-8")
    hasher.update(cfg_bytes)

    return hasher.hexdigest()


class DiskHlrCache:
    """Atomic gzip-compressed JSON disk cache with deterministic LRU eviction."""

    _INDEX_FILENAME = ".lru_index.json"

    def __init__(self, cache_dir: Union[str, os.PathLike[str]], max_entries: int = 200) -> None:
        if max_entries < 1:
            raise ValueError(f"max_entries must be >= 1, got {max_entries}")
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_entries = int(max_entries)
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._lru_order: List[str] = self._load_or_rebuild_index()

    def _validate_key(self, key: str) -> str:
        clean = str(key).strip()
        if not _SAFE_KEY_RE.match(clean) or clean in (".", "..") or ".." in clean:
            return hashlib.sha256(clean.encode("utf-8")).hexdigest()
        return clean

    def _entry_path(self, safe_key: str) -> Path:
        return self.cache_dir / f"{safe_key}.json.gz"

    @property
    def _index_path(self) -> Path:
        return self.cache_dir / self._INDEX_FILENAME

    def _atomic_write_bytes(self, target: Path, payload: bytes) -> None:
        fd, tmp_name = tempfile.mkstemp(dir=self.cache_dir, prefix=f".{target.name}.", suffix=".tmp")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_path, target)
        except Exception:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _load_or_rebuild_index(self) -> List[str]:
        disk_entries: Dict[str, float] = {}
        for p in self.cache_dir.glob("*.json.gz"):
            if p.is_file():
                key = p.name[: -len(".json.gz")]
                try:
                    disk_entries[key] = p.stat().st_mtime
                except OSError:
                    continue

        ordered: List[str] = []
        if self._index_path.is_file():
            try:
                loaded = json.loads(self._index_path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    for k in loaded:
                        if isinstance(k, str) and k in disk_entries and k not in ordered:
                            ordered.append(k)
            except (OSError, ValueError):
                ordered = []

        # Append any untracked disk entries sorted by mtime (oldest first)
        remaining = [k for k in disk_entries if k not in ordered]
        remaining.sort(key=lambda k: disk_entries[k])
        ordered.extend(remaining)
        return ordered

    def _save_index(self) -> None:
        payload = json.dumps(self._lru_order, separators=(",", ":")).encode("utf-8")
        self._atomic_write_bytes(self._index_path, payload)

    def _touch_mru(self, safe_key: str) -> None:
        if safe_key in self._lru_order:
            self._lru_order.remove(safe_key)
        self._lru_order.append(safe_key)

    def _evict_if_needed(self) -> None:
        while len(self._lru_order) > self.max_entries:
            oldest_key = self._lru_order.pop(0)
            try:
                self._entry_path(oldest_key).unlink(missing_ok=True)
            except OSError:
                pass
            self._evictions += 1

    def get(self, key: str) -> Optional[Any]:
        """Retrieve a cached value by key, updating LRU recency on hit."""
        safe_key = self._validate_key(key)
        with self._lock:
            path = self._entry_path(safe_key)
            if not path.is_file():
                self._misses += 1
                return None
            try:
                with gzip.open(path, "rb") as gz:
                    data = json.loads(gz.read().decode("utf-8"))
            except (OSError, ValueError, EOFError):
                # Corrupt or truncated cache entry: clean up and treat as miss
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                if safe_key in self._lru_order:
                    self._lru_order.remove(safe_key)
                    self._save_index()
                self._misses += 1
                return None

            try:
                os.utime(path, None)
            except OSError:
                pass
            self._touch_mru(safe_key)
            self._save_index()
            self._hits += 1
            return data

    def put(self, key: str, value: Any) -> Path:
        """Atomically write a JSON-serializable value to disk and enforce LRU capacity."""
        safe_key = self._validate_key(key)
        raw_json = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        compressed = gzip.compress(raw_json, compresslevel=6)

        with self._lock:
            target = self._entry_path(safe_key)
            self._atomic_write_bytes(target, compressed)
            self._touch_mru(safe_key)
            self._evict_if_needed()
            self._save_index()
            return target

    def delete(self, key: str) -> bool:
        safe_key = self._validate_key(key)
        with self._lock:
            path = self._entry_path(safe_key)
            existed = path.is_file()
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            if safe_key in self._lru_order:
                self._lru_order.remove(safe_key)
                self._save_index()
            return existed

    def clear(self) -> int:
        with self._lock:
            removed = 0
            for p in self.cache_dir.glob("*.json.gz"):
                try:
                    p.unlink(missing_ok=True)
                    removed += 1
                except OSError:
                    pass
            self._lru_order.clear()
            self._save_index()
            return removed

    def __len__(self) -> int:
        with self._lock:
            return len(self._lru_order)

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        safe_key = self._validate_key(key)
        with self._lock:
            return self._entry_path(safe_key).is_file()

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return {
                "entries": len(self._lru_order),
                "max_entries": self.max_entries,
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
            }


@dataclass
class ParallelHlrResult:
    """Deterministic ordered outputs and execution telemetry from ``run_parallel_hlr_jobs``."""

    results: List[Any] = field(default_factory=list)
    telemetry: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"results": self.results, "telemetry": self.telemetry}


def _extract_cache_key(job: Any, cache_key_fn: Optional[Callable[[Any], Optional[str]]]) -> Optional[str]:
    if cache_key_fn is not None:
        return cache_key_fn(job)
    if isinstance(job, dict):
        key = job.get("cache_key") or job.get("key")
        return str(key) if key else None
    key = getattr(job, "cache_key", None)
    return str(key) if key else None


def _is_picklable(obj: Any) -> bool:
    try:
        pickle.dumps(obj)
        return True
    except Exception:
        return False


def _timed_call(worker_fn: Callable[[Any], Any], job: Any) -> Tuple[Any, float]:
    t0 = time.perf_counter()
    res = worker_fn(job)
    return res, (time.perf_counter() - t0) * 1000.0


def run_parallel_hlr_jobs(
    jobs: Sequence[Any],
    worker_fn: Callable[[Any], Any],
    max_workers: Optional[int] = None,
    disk_cache: Optional[DiskHlrCache] = None,
    *,
    prefer_processes: bool = False,
    cache_key_fn: Optional[Callable[[Any], Optional[str]]] = None,
) -> ParallelHlrResult:
    """Execute HLR projection jobs concurrently with optional disk caching and deterministic ordering.

    Parameters
    ----------
    jobs:
        Sequence of job payloads passed to ``worker_fn(job)``.
    worker_fn:
        Callable processing a single job.
    max_workers:
        Maximum concurrency (defaults to ``min(len(jobs), os.cpu_count() or 1)``).
    disk_cache:
        Optional ``DiskHlrCache`` instance. Jobs with a resolvable cache key (via
        ``cache_key_fn``, ``job["cache_key"]``, or ``job.cache_key``) are served from
        cache on hit and persisted on miss.
    prefer_processes:
        When ``True``, attempts ``ProcessPoolExecutor`` and automatically falls back
        to sequential execution if ``worker_fn`` or any job is non-picklable.
        When ``False`` (default), uses ``ThreadPoolExecutor`` (ideal for C++/OCC HLR
        that releases the GIL and supports closures/lambdas).
    cache_key_fn:
        Optional callable returning a cache key string for a given job.
    """
    t_start = time.perf_counter()
    job_list = list(jobs)
    total_jobs = len(job_list)

    if total_jobs == 0:
        return ParallelHlrResult(
            results=[],
            telemetry={
                "total_jobs": 0,
                "cache_hits": 0,
                "cache_misses": 0,
                "cache_hit_rate": 0.0,
                "executor": "sequential",
                "fallback_reason": None,
                "max_workers": 0,
                "elapsed_ms": 0.0,
                "per_job_ms": [],
            },
        )

    results: List[Any] = [None] * total_jobs
    per_job_ms: List[float] = [0.0] * total_jobs
    cache_keys: List[Optional[str]] = [
        _extract_cache_key(job, cache_key_fn) if disk_cache is not None else None for job in job_list
    ]

    cache_hits = 0
    cache_misses = 0
    pending_indices: List[int] = []

    # 1. Check disk cache before dispatching workers
    for idx, key in enumerate(cache_keys):
        if disk_cache is not None and key is not None:
            t_c0 = time.perf_counter()
            cached = disk_cache.get(key)
            if cached is not None:
                results[idx] = cached
                per_job_ms[idx] = round((time.perf_counter() - t_c0) * 1000.0, 3)
                cache_hits += 1
                continue
            cache_misses += 1
        pending_indices.append(idx)

    cpu_count = os.cpu_count() or 1
    effective_workers = (
        max(1, min(int(max_workers), len(pending_indices)))
        if max_workers is not None
        else max(1, min(cpu_count, len(pending_indices)))
    ) if pending_indices else 0

    executor_used = "cache_only"
    fallback_reason: Optional[str] = None

    # 2. Execute uncached jobs
    if pending_indices:
        use_sequential = len(pending_indices) <= 1 or effective_workers <= 1

        if use_sequential:
            executor_used = "sequential"
            if total_jobs <= 1:
                fallback_reason = "single_job"
        elif prefer_processes:
            if not _is_picklable(worker_fn) or not all(_is_picklable(job_list[i]) for i in pending_indices):
                executor_used = "sequential"
                fallback_reason = "non_picklable_worker_or_job"
                use_sequential = True
            else:
                executor_used = "process"
        else:
            executor_used = "thread"

        if use_sequential:
            for idx in pending_indices:
                res, elapsed = _timed_call(worker_fn, job_list[idx])
                results[idx] = res
                per_job_ms[idx] = round(elapsed, 3)
                _store_in_cache(disk_cache, cache_keys[idx], res)
        elif executor_used == "process":
            try:
                with ProcessPoolExecutor(max_workers=effective_workers) as pool:
                    future_map = {
                        pool.submit(worker_fn, job_list[idx]): (idx, time.perf_counter())
                        for idx in pending_indices
                    }
                    for fut in as_completed(future_map):
                        idx, t0 = future_map[fut]
                        res = fut.result()
                        results[idx] = res
                        per_job_ms[idx] = round((time.perf_counter() - t0) * 1000.0, 3)
                        _store_in_cache(disk_cache, cache_keys[idx], res)
            except (pickle.PicklingError, TypeError, AttributeError, OSError) as exc:
                # Safe automatic fallback to sequential execution
                executor_used = "sequential"
                fallback_reason = f"process_pool_error:{type(exc).__name__}"
                for idx in pending_indices:
                    if results[idx] is None:
                        res, elapsed = _timed_call(worker_fn, job_list[idx])
                        results[idx] = res
                        per_job_ms[idx] = round(elapsed, 3)
                        _store_in_cache(disk_cache, cache_keys[idx], res)
        else:
            with ThreadPoolExecutor(max_workers=effective_workers) as pool:
                future_map = {
                    pool.submit(_timed_call, worker_fn, job_list[idx]): idx for idx in pending_indices
                }
                for fut in as_completed(future_map):
                    idx = future_map[fut]
                    res, elapsed = fut.result()
                    results[idx] = res
                    per_job_ms[idx] = round(elapsed, 3)
                    _store_in_cache(disk_cache, cache_keys[idx], res)

    elapsed_ms = round((time.perf_counter() - t_start) * 1000.0, 3)
    cache_lookups = cache_hits + cache_misses
    hit_rate = round(cache_hits / cache_lookups, 4) if cache_lookups > 0 else 0.0

    return ParallelHlrResult(
        results=results,
        telemetry={
            "total_jobs": total_jobs,
            "cache_hits": cache_hits,
            "cache_misses": cache_misses,
            "cache_hit_rate": hit_rate,
            "executor": executor_used,
            "fallback_reason": fallback_reason,
            "max_workers": effective_workers,
            "elapsed_ms": elapsed_ms,
            "per_job_ms": per_job_ms,
        },
    )


def _store_in_cache(disk_cache: Optional[DiskHlrCache], key: Optional[str], value: Any) -> None:
    if disk_cache is None or key is None:
        return
    try:
        disk_cache.put(key, value)
    except TypeError:
        # Non-JSON-serializable worker result: skip disk persistence gracefully
        pass

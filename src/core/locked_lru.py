"""Thread-safe LRU mapping used by in-memory HLR and loaded-model caches."""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Iterable, Iterator, MutableMapping
from typing import Generic, List, Optional, Tuple, TypeVar

K = TypeVar("K")
V = TypeVar("V")


class LockedLRUCache(MutableMapping, Generic[K, V]):
    """Dict-like LRU cache. Reads, writes and clears are guarded by an RLock.

    Getting or setting a key marks it as most-recently used. Inserting past
    ``maxsize`` evicts the oldest entry.
    """

    def __init__(self, maxsize: int, lock: Optional[threading.RLock] = None) -> None:
        if int(maxsize) < 1:
            raise ValueError("maxsize must be >= 1")
        self.maxsize = int(maxsize)
        self.lock = lock if lock is not None else threading.RLock()
        self._data: "OrderedDict[K, V]" = OrderedDict()

    def __getitem__(self, key: K) -> V:
        with self.lock:
            value = self._data[key]
            self._data.move_to_end(key)
            return value

    def get(self, key: K, default: Optional[V] = None) -> Optional[V]:  # type: ignore[override]
        with self.lock:
            if key not in self._data:
                return default
            self._data.move_to_end(key)
            return self._data[key]

    def __setitem__(self, key: K, value: V) -> None:
        with self.lock:
            if key in self._data:
                self._data[key] = value
                self._data.move_to_end(key)
            else:
                self._data[key] = value
                self._data.move_to_end(key)
                while len(self._data) > self.maxsize:
                    self._data.popitem(last=False)

    def __delitem__(self, key: K) -> None:
        with self.lock:
            del self._data[key]

    def __iter__(self) -> Iterator[K]:
        with self.lock:
            keys = list(self._data.keys())
        return iter(keys)

    def __len__(self) -> int:
        with self.lock:
            return len(self._data)

    def __contains__(self, key: object) -> bool:
        with self.lock:
            return key in self._data

    def clear(self) -> None:
        with self.lock:
            self._data.clear()

    def keys(self) -> List[K]:  # type: ignore[override]
        with self.lock:
            return list(self._data.keys())

    def items(self) -> List[Tuple[K, V]]:  # type: ignore[override]
        with self.lock:
            return list(self._data.items())

    def values(self) -> List[V]:  # type: ignore[override]
        with self.lock:
            return list(self._data.values())

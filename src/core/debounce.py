"""Pure debounce / coalesce helper used by the GUI refresh and config-save schedulers.

QTimer may be a no-op under Dummy Qt in tests, so the scheduler is unit-tested
here without depending on Qt firing.
"""

from __future__ import annotations

import time
from typing import Any, Optional


def coalesce_latest(pending: Any, new_job: Any) -> Any:
    """Keep only the newest request. Repeated schedule calls collapse to one job."""
    return new_job


class DebounceController:
    """Record rapid ``schedule()`` calls and expose only the latest pending job."""

    def __init__(self, interval_ms: int = 300) -> None:
        self.interval_ms = int(interval_ms)
        self.pending: Any = None
        self.schedule_count = 0
        self.fire_count = 0
        self._last_schedule_mono: Optional[float] = None

    def schedule(self, job: Any = True) -> Any:
        self.pending = coalesce_latest(self.pending, job)
        self.schedule_count += 1
        self._last_schedule_mono = time.monotonic()
        return self.pending

    def elapsed_ms(self, now: Optional[float] = None) -> float:
        if self._last_schedule_mono is None:
            return 0.0
        current = time.monotonic() if now is None else now
        return (current - self._last_schedule_mono) * 1000.0

    def ready(self, now: Optional[float] = None) -> bool:
        if self.pending is None:
            return False
        return self.elapsed_ms(now) >= self.interval_ms

    def has_pending(self) -> bool:
        return self.pending is not None

    def take(self) -> Any:
        job = self.pending
        self.pending = None
        self._last_schedule_mono = None
        if job is not None:
            self.fire_count += 1
        return job

    def cancel(self) -> None:
        self.pending = None
        self._last_schedule_mono = None

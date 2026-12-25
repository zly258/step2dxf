"""Phase 4: config isolation, cache lock/LRU, and refresh debounce coalescing."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core.config_manager import DrawingConfig
from core.debounce import DebounceController, coalesce_latest
from core.models import ProjectedView2D
from engine.hlr_projector import (
    HLR_MEMORY_CACHE_MAX,
    _HLR_CACHE_LOCK,
    _HLR_MEMORY_CACHE,
    clear_hlr_cache,
    get_cached_hlr_view,
    save_cached_hlr_view,
)
from engine.pipeline_runner import (
    LOADED_MODEL_CACHE_MAX,
    _LOADED_MODEL_CACHE,
    _LOADED_MODEL_CACHE_LOCK,
    clear_loaded_model_cache,
)


def _dummy_view(name: str = "FRONT") -> ProjectedView2D:
    return ProjectedView2D(view_name=name, bbox_2d=(0.0, 0.0, 10.0, 10.0))  # type: ignore[arg-type]


class TestPhase4Threads(unittest.TestCase):
    def test_worker_holds_deep_copy_of_config(self) -> None:
        # Official system python3 has no PySide6; the GUI test shim provides Dummy Qt.
        import tests.test_gui_dialogs  # noqa: F401
        from gui.pyside_app import StepConvertWorker

        cfg = DrawingConfig(scale_label="1:1", dim_enable_overall=True)
        worker = StepConvertWorker(cfg, Path("dummy.stp"), Path("dummy.dxf"), include_dimensions=True)
        self.assertIsNot(worker.config, cfg)
        cfg.scale_label = "1:5"
        cfg.dim_enable_overall = False
        self.assertEqual(worker.config.scale_label, "1:1")
        self.assertTrue(worker.config.dim_enable_overall)

    def test_hlr_memory_lru_evicts_oldest_and_clear_empties(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            _HLR_MEMORY_CACHE.clear()
            self.assertEqual(len(_HLR_MEMORY_CACHE), 0)
            self.assertTrue(hasattr(_HLR_MEMORY_CACHE, "lock"))
            self.assertIs(_HLR_MEMORY_CACHE.lock, _HLR_CACHE_LOCK)
            self.assertTrue(_HLR_CACHE_LOCK.acquire(timeout=1.0))
            _HLR_CACHE_LOCK.release()

            first_sig = "sig-oldest"
            save_cached_hlr_view(first_sig, "FRONT", _dummy_view(), cache_dir=cache_dir)
            self.assertIsNotNone(get_cached_hlr_view(first_sig, "FRONT", cache_dir=cache_dir))

            for i in range(HLR_MEMORY_CACHE_MAX):
                save_cached_hlr_view(f"sig-{i}", "FRONT", _dummy_view(), cache_dir=cache_dir)

            self.assertLessEqual(len(_HLR_MEMORY_CACHE), HLR_MEMORY_CACHE_MAX)
            self.assertNotIn((first_sig, "FRONT"), _HLR_MEMORY_CACHE)
            # Newest insertion is still present.
            self.assertIn((f"sig-{HLR_MEMORY_CACHE_MAX - 1}", "FRONT"), _HLR_MEMORY_CACHE)

            # Disk file for the evicted memory entry may remain; memory clear still empties RAM.
            clear_hlr_cache(cache_dir)
            self.assertEqual(len(_HLR_MEMORY_CACHE), 0)
            self.assertIsNone(get_cached_hlr_view("sig-0", "FRONT", cache_dir=cache_dir))

    def test_loaded_model_lru_evicts_oldest_and_clear_empties(self) -> None:
        clear_loaded_model_cache()
        self.assertEqual(len(_LOADED_MODEL_CACHE), 0)
        self.assertTrue(hasattr(_LOADED_MODEL_CACHE, "lock"))
        self.assertIs(_LOADED_MODEL_CACHE.lock, _LOADED_MODEL_CACHE_LOCK)
        self.assertTrue(_LOADED_MODEL_CACHE_LOCK.acquire(timeout=1.0))
        _LOADED_MODEL_CACHE_LOCK.release()

        _LOADED_MODEL_CACHE["oldest"] = (object(), object())  # type: ignore[assignment]
        for i in range(LOADED_MODEL_CACHE_MAX):
            _LOADED_MODEL_CACHE[f"k{i}"] = (object(), object())  # type: ignore[assignment]

        self.assertLessEqual(len(_LOADED_MODEL_CACHE), LOADED_MODEL_CACHE_MAX)
        self.assertNotIn("oldest", _LOADED_MODEL_CACHE)
        self.assertIn(f"k{LOADED_MODEL_CACHE_MAX - 1}", _LOADED_MODEL_CACHE)

        # Touch an older remaining key so it is no longer the eviction candidate.
        # After filling, keys are k0..k7 if max=8; k0 is oldest.
        # Just verify clear empties everything, including after a get/save sequence.
        hit = _LOADED_MODEL_CACHE.get(f"k{LOADED_MODEL_CACHE_MAX - 1}")
        self.assertIsNotNone(hit)
        clear_loaded_model_cache()
        self.assertEqual(len(_LOADED_MODEL_CACHE), 0)
        self.assertIsNone(_LOADED_MODEL_CACHE.get("k0"))

    def test_debounce_collapses_rapid_schedules_to_one(self) -> None:
        self.assertEqual(coalesce_latest("a", "b"), "b")
        gate = DebounceController(interval_ms=300)
        t0 = 1000.0
        gate.schedule("r1")
        gate._last_schedule_mono = t0
        gate.schedule("r2")
        gate._last_schedule_mono = t0 + 0.05
        gate.schedule("r3")
        gate._last_schedule_mono = t0 + 0.10
        self.assertEqual(gate.schedule_count, 3)
        self.assertFalse(gate.ready(t0 + 0.20))
        self.assertTrue(gate.ready(t0 + 0.10 + 0.301))
        self.assertEqual(gate.take(), "r3")
        self.assertEqual(gate.fire_count, 1)
        self.assertIsNone(gate.take())
        self.assertFalse(gate.has_pending())


if __name__ == "__main__":
    unittest.main()

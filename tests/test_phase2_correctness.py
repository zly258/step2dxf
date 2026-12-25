import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path as _Path
from unittest.mock import patch

_ROOT = _Path(__file__).resolve().parent.parent
_SRC = _ROOT / "src"
for _p in (str(_SRC), str(_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.config_manager import DrawingConfig, apply_quick_dim_toggles
from core.models import ProjectedView2D
from core.project_workspace import init_model_workspace
from engine.hlr_projector import (
    _HLR_MEMORY_CACHE,
    _compute_step_file_signature,
    clear_hlr_cache,
    get_cached_hlr_view,
    save_cached_hlr_view,
)
from engine.occ_bridge import detect_cad_xy_front
from engine.pipeline_runner import (
    _LOADED_MODEL_CACHE,
    clear_loaded_model_cache,
    compute_loaded_model_cache_key,
)


def _load_build_release():
    path = _ROOT / "scripts" / "build_release.py"
    spec = importlib.util.spec_from_file_location("step2dxf_build_release", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _dummy_view(name: str = "FRONT") -> ProjectedView2D:
    return ProjectedView2D(view_name=name, bbox_2d=(0.0, 0.0, 10.0, 10.0))


class TestLoadJsonCorruptAndMissing(unittest.TestCase):
    def test_corrupt_json_returns_default_and_leaves_bytes_unchanged(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = _Path(td) / "drawing_config.json"
            original = b"{this is not json"
            bad.write_bytes(original)
            cfg = DrawingConfig.load_json(bad)
            self.assertIsInstance(cfg, DrawingConfig)
            self.assertEqual(cfg.view_fill_ratio, 0.75)
            self.assertEqual(bad.read_bytes(), original)

            listed = _Path(td) / "listed.json"
            listed.write_text("[1, 2, 3]", encoding="utf-8")
            cfg2 = DrawingConfig.load_json(listed)
            self.assertIsInstance(cfg2, DrawingConfig)
            self.assertEqual(listed.read_text(encoding="utf-8"), "[1, 2, 3]")

    def test_missing_json_creates_default_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = _Path(td) / "nested" / "drawing_config.json"
            self.assertFalse(missing.exists())
            cfg = DrawingConfig.load_json(missing)
            self.assertTrue(missing.is_file())
            data = json.loads(missing.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)
            self.assertEqual(data.get("view_fill_ratio"), cfg.view_fill_ratio)


class TestHlrAndModelCache(unittest.TestCase):
    def setUp(self) -> None:
        _HLR_MEMORY_CACHE.clear()
        clear_loaded_model_cache()

    def tearDown(self) -> None:
        _HLR_MEMORY_CACHE.clear()
        clear_loaded_model_cache()

    def test_hlr_cache_requires_matching_file_sig(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache_dir = _Path(td) / "cache_hlr"
            cache_dir.mkdir()
            named = cache_dir / "FRONT.json"
            named.write_text(json.dumps({"view_name": "FRONT", "bbox_2d": [0, 0, 10, 10],
                                         "visible_segments": [], "hidden_segments": [],
                                         "center_segments": [], "circles": [], "arcs": []}), encoding="utf-8")
            self.assertIsNone(get_cached_hlr_view("sig-match", "FRONT", cache_dir=cache_dir))

            save_cached_hlr_view("sig-match", "FRONT", _dummy_view(), cache_dir=cache_dir)
            _HLR_MEMORY_CACHE.clear()
            hit = get_cached_hlr_view("sig-match", "FRONT", cache_dir=cache_dir)
            self.assertIsNotNone(hit)
            self.assertEqual(hit.view_name, "FRONT")

            _HLR_MEMORY_CACHE.clear()
            self.assertIsNone(get_cached_hlr_view("sig-other", "FRONT", cache_dir=cache_dir))

    def test_signature_and_model_cache_key_ignore_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d1 = _Path(td) / "one"
            d2 = _Path(td) / "two"
            d1.mkdir()
            d2.mkdir()
            payload = b"ISO-10303-21;DUMMY-STEP-BYTES"
            src = d1 / "model.stp"
            src.write_bytes(payload)
            dst = d2 / "model.stp"
            shutil.copy2(src, dst)
            self.assertEqual(src.stat().st_size, dst.stat().st_size)
            os.utime(dst, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns))

            cfg = DrawingConfig()
            sig1 = _compute_step_file_signature(src, cfg)
            sig2 = _compute_step_file_signature(dst, cfg)
            self.assertEqual(sig1, sig2)
            self.assertEqual(compute_loaded_model_cache_key(src), compute_loaded_model_cache_key(dst))

            dst.write_bytes(payload + b"X")
            os.utime(dst, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns))
            self.assertNotEqual(_compute_step_file_signature(dst, cfg), sig1)
            self.assertNotEqual(compute_loaded_model_cache_key(dst), compute_loaded_model_cache_key(src))

            shutil.copy2(src, dst)
            os.utime(dst, ns=(src.stat().st_atime_ns, src.stat().st_mtime_ns + 1_000_000))
            self.assertNotEqual(_compute_step_file_signature(dst, cfg), sig1)
            self.assertNotEqual(compute_loaded_model_cache_key(dst), compute_loaded_model_cache_key(src))

    def test_clear_hlr_cache_no_args_clears_workspace_and_memory(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_projects = _Path(td) / "projects"
            ws_cache = fake_projects / "dummy_ws" / "cache_hlr"
            ws_cache.mkdir(parents=True)
            stale = ws_cache / "FRONT.json"
            stale.write_text("{}", encoding="utf-8")
            default_cache = fake_projects / ".hlr_cache"
            default_cache.mkdir()
            default_file = default_cache / "TOP.json"
            default_file.write_text("{}", encoding="utf-8")
            _HLR_MEMORY_CACHE[("sig", "FRONT")] = _dummy_view()
            _LOADED_MODEL_CACHE["k"] = (object(), object())  # type: ignore[assignment]

            with patch("engine.hlr_projector.PROJECTS_DIR", fake_projects), patch(
                "engine.hlr_projector.DEFAULT_HLR_CACHE_DIR", default_cache
            ):
                clear_hlr_cache()

            self.assertFalse(stale.exists())
            self.assertFalse(default_file.exists())
            self.assertEqual(len(_HLR_MEMORY_CACHE), 0)
            # model cache is cleared by a separate helper (no circular import)
            clear_loaded_model_cache()
            self.assertEqual(len(_LOADED_MODEL_CACHE), 0)


class TestQuickDimHelper(unittest.TestCase):
    def test_chamfer_radius_gdt_roughness_are_independent(self) -> None:
        cfg = DrawingConfig()
        apply_quick_dim_toggles(
            cfg,
            overall=True,
            steps=True,
            hole_pos=False,
            hole_dia=True,
            chamfer=True,
            radius=False,
            gdt=False,
            roughness=True,
        )
        self.assertTrue(cfg.dim_enable_chamfer)
        self.assertFalse(cfg.dim_enable_radius)
        self.assertFalse(cfg.enable_gdt_annotations)
        self.assertTrue(cfg.enable_roughness_symbols)
        self.assertFalse(cfg.dim_enable_hole_pos)
        self.assertTrue(cfg.dim_enable_hole_dia)

        apply_quick_dim_toggles(
            cfg,
            overall=False,
            steps=False,
            hole_pos=True,
            hole_dia=False,
            chamfer=False,
            radius=True,
            gdt=True,
            roughness=False,
        )
        self.assertFalse(cfg.dim_enable_chamfer)
        self.assertTrue(cfg.dim_enable_radius)
        self.assertTrue(cfg.enable_gdt_annotations)
        self.assertFalse(cfg.enable_roughness_symbols)


class TestPublishScriptSafety(unittest.TestCase):
    def test_default_preserves_workspace_and_config_flags_clean_or_reset(self) -> None:
        build_release = _load_build_release()
        with tempfile.TemporaryDirectory() as td:
            root = _Path(td)
            ws = root / "projects" / "dummy_workspace"
            ws.mkdir(parents=True)
            keep = ws / "user.txt"
            keep.write_text("keep-me", encoding="utf-8")
            samples = root / "projects" / "samples"
            samples.mkdir(parents=True)
            (samples / "sample.stp").write_text("sample", encoding="utf-8")
            cfg = root / "config" / "drawing_config.json"
            cfg.parent.mkdir(parents=True)
            custom_cfg = '{"custom": true}'
            cfg.write_text(custom_cfg, encoding="utf-8")
            out_file = root / "output" / "dxf" / "part.dxf"
            out_file.parent.mkdir(parents=True)
            out_file.write_text("dxf", encoding="utf-8")
            frames = root / "templates" / "frames"
            frames.mkdir(parents=True)
            custom_frame = frames / "MY_CUSTOM.dxf"
            custom_frame.write_text("custom-frame", encoding="utf-8")
            dist = root / "dist"
            dist.mkdir()
            (dist / "old.zip").write_text("x", encoding="utf-8")
            pycache = root / "src" / "__pycache__"
            pycache.mkdir(parents=True)
            (pycache / "mod.pyc").write_text("x", encoding="utf-8")

            build_release.clean_temp_artifacts(root, clean_workspaces=False)
            self.assertTrue(keep.is_file())
            self.assertEqual(cfg.read_text(encoding="utf-8"), custom_cfg)
            self.assertTrue(out_file.is_file())
            self.assertTrue(custom_frame.is_file())
            self.assertFalse(dist.exists())
            self.assertFalse(pycache.exists())

            with patch.object(build_release, "ensure_logo_assets"), patch.object(
                build_release, "ensure_builtin_dxf_templates"
            ), patch.object(build_release, "ensure_builtin_dxf_symbol_templates"), patch.object(
                build_release, "ensure_builtin_example_step_models"
            ), patch.object(build_release, "configure_logging"):
                build_release.prepare_builtin_assets(root, reset_config=False, reset_templates=False)

            self.assertEqual(cfg.read_text(encoding="utf-8"), custom_cfg)
            self.assertTrue(custom_frame.is_file())
            self.assertFalse((root / "projects" / "drawing_config.json").exists())
            self.assertTrue(keep.is_file())

            build_release.clean_temp_artifacts(root, clean_workspaces=True)
            self.assertFalse(ws.exists())
            self.assertTrue(samples.exists())
            self.assertTrue((samples / "sample.stp").is_file())
            self.assertTrue(cfg.is_file())
            self.assertEqual(cfg.read_text(encoding="utf-8"), custom_cfg)
            self.assertFalse(out_file.exists())

            with patch.object(build_release, "ensure_logo_assets"), patch.object(
                build_release, "ensure_builtin_dxf_templates"
            ), patch.object(build_release, "ensure_builtin_dxf_symbol_templates"), patch.object(
                build_release, "ensure_builtin_example_step_models"
            ), patch.object(build_release, "configure_logging"):
                build_release.prepare_builtin_assets(root, reset_config=True, reset_templates=False)

            data = json.loads(cfg.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)
            self.assertIn("view_fill_ratio", data)
            self.assertNotEqual(cfg.read_text(encoding="utf-8"), custom_cfg)
            self.assertFalse((root / "projects" / "drawing_config.json").exists())
            self.assertTrue(custom_frame.is_file())


class TestDetectCadXyFront(unittest.TestCase):
    def test_detect_cad_xy_front_header_cases(self) -> None:
        tagged = (
            "ISO-10303-21;\nHEADER;\n"
            "FILE_DESCRIPTION(('STEP AP214 Solid Model GB-0001 CAD_XY_FRONT'), '2;1');\n"
            "FILE_NAME('GB-0001.stp', '2026-11-16T00:00:00', (''), (''), 'STEP AP214 Generator', 'step2dxf', '');\n"
        )
        self.assertTrue(detect_cad_xy_front(tagged))

        generator_only = (
            "ISO-10303-21;\nHEADER;\n"
            "FILE_DESCRIPTION(('STEP AP214 Solid Model GB-0001'), '2;1');\n"
            "FILE_NAME('GB-0001.stp', '2026-11-16T00:00:00', (''), (''), 'STEP AP214 Generator', 'step2dxf', '');\n"
        )
        self.assertFalse(detect_cad_xy_front(generator_only))

        generic = (
            "ISO-10303-21;\nHEADER;\n"
            "FILE_DESCRIPTION(('External CAD export'), '2;1');\n"
            "FILE_NAME('part.stp', '2024-01-01T00:00:00', ('User'), ('Co'), 'SolidWorks', 'SW', '');\n"
        )
        self.assertFalse(detect_cad_xy_front(generic))


class TestWorkspaceNaming(unittest.TestCase):
    def test_hashed_dirs_reuse_and_legacy_match(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = _Path(td)
            projects = tmp / "projects"
            d1 = tmp / "dir_a"
            d2 = tmp / "dir_b"
            d1.mkdir()
            d2.mkdir()
            f1 = d1 / "same_stem.stp"
            f2 = d2 / "same_stem.stp"
            f1.write_bytes(b"ISO-10303-21;FILE-A")
            f2.write_bytes(b"ISO-10303-21;FILE-B-DIFFERENT")

            ws1 = init_model_workspace(f1, projects)
            ws2 = init_model_workspace(f2, projects)
            self.assertNotEqual(ws1.model_dir.resolve(), ws2.model_dir.resolve())
            self.assertTrue(ws1.model_dir.name.startswith("same_stem_"))
            self.assertTrue(ws2.model_dir.name.startswith("same_stem_"))
            self.assertEqual(ws1.model_stem, "same_stem")
            self.assertEqual(ws2.model_stem, "same_stem")

            ws1b = init_model_workspace(f1, projects)
            self.assertEqual(ws1.model_dir.resolve(), ws1b.model_dir.resolve())

            legacy_stem = "legacy_part"
            legacy_src_file = tmp / "incoming" / f"{legacy_stem}.stp"
            legacy_src_file.parent.mkdir()
            legacy_src_file.write_bytes(b"LEGACY-STEP-BYTES")
            legacy_dir = projects / legacy_stem
            (legacy_dir / "source").mkdir(parents=True)
            shutil.copy2(legacy_src_file, legacy_dir / "source" / legacy_src_file.name)
            ws_legacy = init_model_workspace(legacy_src_file, projects)
            self.assertEqual(ws_legacy.model_dir.resolve(), legacy_dir.resolve())
            self.assertEqual(ws_legacy.model_stem, legacy_stem)

            other = tmp / "other" / f"{legacy_stem}.stp"
            other.parent.mkdir()
            other.write_bytes(b"TOTALLY-DIFFERENT-SOURCE-CONTENT")
            ws_other = init_model_workspace(other, projects)
            self.assertNotEqual(ws_other.model_dir.resolve(), legacy_dir.resolve())
            self.assertTrue(ws_other.model_dir.name.startswith(f"{legacy_stem}_"))
            self.assertTrue(legacy_dir.exists())


if __name__ == "__main__":
    unittest.main()

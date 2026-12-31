"""Cache correctness: same metadata does not imply identical source geometry."""
import os
import shutil
import tempfile
from pathlib import Path
from unittest.mock import patch

from core.config_manager import DrawingConfig
from core.project_workspace import init_model_workspace
from core.source_identity import source_sha256
from engine.hlr_projector import _compute_step_file_signature, _HLR_MEMORY_CACHE
from engine.pipeline_runner import (StepToDxfPipeline, clear_loaded_model_cache,
                                    compute_loaded_model_cache_key)
from engine.step_generator import write_valid_ap214_step_file


def test_same_name_size_timestamp_different_source_and_true_copy():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        files = [root / label / 'part.step' for label in ('a', 'b', 'copy')]
        for p in files:
            p.parent.mkdir()
        for p, width in zip(files[:2], (30.0, 80.0)):
            write_valid_ap214_step_file(p, part_name='cache fixture', drawing_no='CACHE',
                                       boxes=[(0., 0., 0., width, 20., 10.)], holes=[])
        size = max(p.stat().st_size for p in files[:2])
        for p in files[:2]:
            with p.open('ab') as fh:
                fh.write(b' ' * (size - p.stat().st_size))
            os.utime(p, ns=(1700000000000000000, 1700000000000000000))
        shutil.copy2(files[0], files[2])
        assert files[0].stat().st_size == files[1].stat().st_size
        assert files[0].stat().st_mtime_ns == files[1].stat().st_mtime_ns
        assert source_sha256(files[0]) != source_sha256(files[1])
        assert compute_loaded_model_cache_key(files[0]) != compute_loaded_model_cache_key(files[1])
        assert compute_loaded_model_cache_key(files[0]) == compute_loaded_model_cache_key(files[2])
        clear_loaded_model_cache(); _HLR_MEMORY_CACHE.clear()

        def convert(p, name, material='steel', density=7.85e-6, **kwargs):
            cfg = DrawingConfig(); cfg.use_project_workspace = True
            cfg.projects_root_dir = str(root / 'projects')
            cfg.material_name = material; cfg.steel_density_kg_mm3 = density
            return StepToDxfPipeline(cfg).convert(p, root / (name+'.dxf'),
                                                generate_subparts=False, **kwargs)

        first = convert(files[0], 'first')
        assert first.model.size_x == 30.
        second = convert(files[1], 'second', cached_model=first.model,
                         cached_features=first.features_3d, cached_raw_views=first.raw_views)
        assert not second.hlr_cache_hit
        assert second.model.size_x == 80.
        assert second.raw_views['FRONT'].width == 80.
        # Cross-directory byte-identical copies reuse topology and HLR while
        # each result/BOM shape is bound to the current source path.
        with patch('engine.pipeline_runner.load_step_model', side_effect=AssertionError('unexpected reimport')):
            copied = convert(files[2], 'copy')
        assert copied.hlr_cache_hit and copied.model.size_x == 30.
        assert copied.model.file_path == str(files[2])
        assert copied.model.shape['path'] == str(files[2])
        assert copied.model.bom_items[0].part_shape['path'] == str(files[2])
        assert first.model.bom_items[0] is not copied.model.bom_items[0]

        changed_metadata = convert(files[0], 'metadata', material='Al', density=2.7e-6)
        assert changed_metadata.model.material == 'Al'
        assert changed_metadata.model.bom_items[0].material == 'Al'
        assert changed_metadata.model.total_weight_kg < first.model.total_weight_kg
        # Same-file revision with identical length and mtime invalidates both
        # caches and refreshes the managed source copy.
        shutil.copy2(files[1], files[0])
        replaced = convert(files[0], 'replaced')
        assert replaced.model.size_x == 80.
        ws = init_model_workspace(files[0], root / 'projects')
        assert (ws.source_dir / files[0].name).read_bytes() == files[1].read_bytes()
        clear_loaded_model_cache(); _HLR_MEMORY_CACHE.clear()


def test_geometry_configuration_changes_do_not_reuse_hlr_signature():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / 'source.step'; p.write_bytes(b'identity')
        cfg = DrawingConfig(); base = _compute_step_file_signature(p, cfg)
        cfg.visible_overkill_buffer_mm += 0.000001
        assert _compute_step_file_signature(p, cfg) != base
        second = _compute_step_file_signature(p, cfg)
        cfg.centerline_overshoot_mm += 0.000001
        assert _compute_step_file_signature(p, cfg) != second
        assert _compute_step_file_signature(None, cfg) == ''
        assert _compute_step_file_signature(p.with_name('missing.step'), cfg) == ''


def test_legacy_workspace_same_size_different_content_is_not_reused():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td); projects = root / 'projects'
        source = root / 'part.step'; source.write_bytes(b'actual-source')
        legacy = projects / 'part' / 'source'; legacy.mkdir(parents=True)
        (legacy / source.name).write_bytes(b'wrong--source')
        assert (legacy / source.name).stat().st_size == source.stat().st_size
        ws = init_model_workspace(source, projects)
        assert ws.model_dir != legacy.parent
        assert (legacy / source.name).read_bytes() == b'wrong--source'

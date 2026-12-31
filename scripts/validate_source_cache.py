#!/usr/bin/env python3
"""Reproduce same-name/size/mtime cache collisions with two supplied real STEP files.

Run this script from a separate working directory; --repo points to the checkout
under test (old or current). Source copies receive only trailing whitespace.
Calls the real CLI in one process (as GUI/batch shared caches do), independently
reopens its DXFs and keeps all outputs in an initially empty result directory.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
from pathlib import Path
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=Path, help='First original STEP')
    parser.add_argument('second', type=Path, help='Different original STEP')
    parser.add_argument('--repo', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--out-dir', type=Path, required=True, help='New, empty result directory')
    args = parser.parse_args()
    dest = args.out_dir.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    if any(dest.iterdir()):
        parser.error('--out-dir must be empty to isolate this test from prior caches and files')
    originals = [p.resolve() for p in (args.first, args.second)]
    repo = args.repo.resolve()
    sys.path.insert(0, str(repo / 'scripts'))
    sys.path.insert(0, str(repo / 'src'))
    from cli.runner_cli import main as cli
    from core.config_manager import DrawingConfig
    from engine.pipeline_runner import clear_loaded_model_cache
    from engine import hlr_projector
    from validate_native_occurrence_dxf import audit, source_info

    src = [source_info(p) for p in originals]
    if src[0]['sha256'] == src[1]['sha256']:
        parser.error('Source STEP files must differ')
    size = max(p.stat().st_size for p in originals)
    inputs = {}
    for label, index in [('a', 0), ('b', 1), ('copy', 0)]:
        p = dest / 'inputs' / label / 'shared.step'
        p.parent.mkdir(parents=True)
        payload = originals[index].read_bytes()
        p.write_bytes(payload + b' ' * (size - len(payload)))
        os.utime(p, ns=(1700000000000000000, 1700000000000000000))
        actual = source_info(p)
        for key in ('bbox','native_solids','native_faces','valid_brep','occurrence_bounds'):
            if actual[key] != src[index][key]:
                raise RuntimeError(f'Padding changed independently read source geometry: {label} {key}')
        inputs[label] = p, actual

    cfg = DrawingConfig.load_json(repo / 'config' / 'drawing_config.json')
    cfg.dxf_export_mode = 'NATIVE_R2010'
    cfg.use_project_workspace = False
    cfg.enable_hlr_cache = True
    cfg.auto_recommend_paper = True
    cfg.enable_tech_reqs = False
    cfg.auto_prune_redundant_views = False
    conf = dest / 'config.json'
    cfg.save_json(conf)
    hlr_projector.DEFAULT_HLR_CACHE_DIR = dest / 'hlr_cache'
    clear_loaded_model_cache(); hlr_projector._HLR_MEMORY_CACHE.clear()
    result = {'originals': src, 'collision_bytes': size, 'mtime_ns': 1700000000000000000,
              'collision_inputs': {k: v[1]['sha256'] for k, v in inputs.items()}, 'runs': []}
    seq = [('a_cold','a'),('a_warm','a'),('b_after_a','b'),('a_copy','copy'),
           ('b_cold','b'),('a_after_b_disk','a')]
    for label, folder in seq:
        if label in ('b_cold','a_after_b_disk'):
            clear_loaded_model_cache(); hlr_projector._HLR_MEMORY_CACHE.clear()
        p, native = inputs[folder]
        out = dest / label
        out.mkdir()
        argv = ['convert', str(p), '--config', str(conf), '--mode', 'assembly_only',
                '--standard', 'GB', '--json', '--json-out', str(out/'out.json'),
                '-o', str(out/'out.dxf'), '--preview', str(out/'out.png'),
                '--log-file', str(out/'convert.log')]
        if label in ('a_cold','b_cold'):
            argv.append('--force-hlr')
        start = time.perf_counter()
        with (out/'stdout.txt').open('w', encoding='utf-8') as log, contextlib.redirect_stdout(log):
            rc = cli(argv)
        row = {'label': label, 'exit': rc, 'elapsed_seconds': time.perf_counter()-start}
        if rc == 0:
            a = audit(out, native)
            (out/'audit.json').write_text(json.dumps(a, indent=2), encoding='utf-8')
            data = json.loads((out/'out.json').read_text(encoding='utf-8'))['primary_drawing']
            row.update({'source_spans_mm': native['spans_mm'], 'reported_spans_mm': data['size_xyz_mm'],
                        'hlr_cache_hit': data['hlr_cache_hit'], 'audit_errors': a['dxf_audit_errors'],
                        'native_dims': a['native_linear_dims'], 'verified_dims': a['linear_verified'],
                        'max_projection_delta_mm': max((max(v['abs_delta']) for v in a['orthographic_readback'] if 'abs_delta' in v), default=None),
                        'visible_entity_count': a['visible_entity_count'], 'bom_occurrence_count': a['bom_occurrence_count'],
                        'source_solids': native['native_solids']})
        result['runs'].append(row)
        (dest/'summary.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        print(json.dumps(row), flush=True)
    # Return a distinct nonzero code when a structurally readable DXF is wrong-source.
    return int(any(r['exit'] != 0 or r.get('bom_occurrence_count') != r.get('source_solids') or
                   any(abs(x-y) > 0.001 for x,y in zip(r.get('source_spans_mm', []),r.get('reported_spans_mm', [])))
                   for r in result['runs']))


if __name__ == '__main__':
    raise SystemExit(main())

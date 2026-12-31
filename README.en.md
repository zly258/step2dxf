<h1 align="center">STEP2DXF</h1>

<p align="center"><b>Turn STEP models into editable 2D engineering drawings with exact hidden-line removal, multiple views, automatic dimensioning and assembly BOM; export DXF, vector PDF and PNG.</b></p>

<p align="center">
  <a href="./README.md">简体中文</a> | <a href="./README.en.md">English</a>
</p>

<p align="center"><a href="./LICENSE"><img alt="License: GPL v3" src="https://img.shields.io/badge/License-GPLv3-22C55E?style=flat-square"></a> <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square"> <img alt="Platform: Windows | Linux" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-4B5563?style=flat-square"> <img alt="OpenCASCADE: cadquery-ocp 8.x" src="https://img.shields.io/badge/OpenCASCADE-cadquery--ocp%208.x-3776AB?style=flat-square"> <img alt="PySide6 6.x" src="https://img.shields.io/badge/PySide6-6.x-3776AB?style=flat-square"> <img alt="ezdxf 1.x" src="https://img.shields.io/badge/ezdxf-1.x-3776AB?style=flat-square"> <img alt="Version 4.0.11" src="https://img.shields.io/badge/Version-4.0.11-F59E0B?style=flat-square"></p>

<p align="center"><a href="./docs/images/social-preview-en.png"><img src="./docs/images/social-preview-en.png" width="820" alt="STEP2DXF actual generated part and assembly drawings"></a></p>

<p align="center"><b><a href="https://github.com/zly258/step2dxf/releases/latest">Download Windows build</a> · <a href="./docs/showcase/">Try real drawing samples</a> · <a href="./docs/USER_GUIDE.md">User guide</a></b></p>

**STEP2DXF** turns STEP parts and assemblies into editable engineering drawings using OpenCASCADE hidden-line removal, orthographic and isometric views, automatic dimensions, and assembly bills of materials. Use the desktop workbench or batch-convert models through the CLI.

**Independent public engineering validation:** [Final report, sources and limitations](./docs/VALIDATION_REPORT.en.md). Covers public CAD across building facilities, HVAC, piping, electrical and mechanical equipment, including hundreds-solid assemblies, trimmed freeform bounds and selected occurrence drawings. Compare source geometry with actual drawings, native-DXF readback and annotation diagnostics; failures and partial BOM callout coverage are disclosed. Native product identity and source-visible callouts; full source fingerprints fix wrong-model cache collisions (actual fan span discrepancy 37.4 mm → 0.0000002 mm). Remaining precision limits, omitted labels and large-model timeouts are disclosed.

## Real output: from model to drawing

| 37-hole tube sheet (part) | Four-column precision die set (assembly) |
|---|---|
| [<img src="./projects/samples/thumbs/40_37孔高压换热器管板_D240.png" width="240" alt="Tube sheet STEP model">](./projects/samples/thumbs/40_37孔高压换热器管板_D240.png) | [<img src="./projects/samples/thumbs/56_四柱精密冲压模架总成_7件.png" width="240" alt="Die set STEP assembly">](./projects/samples/thumbs/56_四柱精密冲压模架总成_7件.png) |
| [<img src="./docs/showcase/tube-sheet-drawing.jpg" width="360" alt="Generated tube sheet drawing">](./docs/showcase/tube-sheet-drawing.jpg) | [<img src="./docs/showcase/die-set-drawing.jpg" width="360" alt="Generated die set drawing">](./docs/showcase/die-set-drawing.jpg) |
| 1 solid, 11 native dimension entities | 7 solids, 19 native dimension entities, BOM |

Both drawings were produced by the unmodified v4.0.11 CLI and independently read back with ezdxf (zero audit errors). [Download actual DXF files and validation JSON](./docs/showcase/drawing-samples.zip) · [Reproduce the examples](./docs/showcase/README.md).

## Explore more engineering samples

| Multistage pump assembly | Shell-and-tube heat exchanger | Two-stage gearbox |
|---|---|---|
| [<img src="./projects/samples/thumbs/49_多级离心泵组总成_6件.png" width="240" alt="Multistage pump">](./projects/samples/thumbs/49_多级离心泵组总成_6件.png) | [<img src="./projects/samples/thumbs/50_列管式换热器总成_8件.png" width="240" alt="Heat exchanger">](./projects/samples/thumbs/50_列管式换热器总成_8件.png) | [<img src="./projects/samples/thumbs/51_二级直齿减速箱总成_7件.png" width="240" alt="Gearbox">](./projects/samples/thumbs/51_二级直齿减速箱总成_7件.png) |

These thumbnails are existing input models in the [STEP sample library](./projects/samples), not additional verified drawing outputs. Review automatic dimensions, material data, tolerances and layout before using any output as a manufacturing drawing.

## Highlights

| Highlight | Details |
|---|---|
| Exact 3D to 2D HLR | Three-dimensional hidden-line removal via OCP `HLRBRep`; falls back to a pure-Python B-Rep planar-intersection engine when OCP is unavailable |
| Views and sections | First/third-angle orthographic views plus isometric, section A-A (4 industrial hatch patterns), detail B, and broken views for slender parts |
| Multi-standard dimensioning | GB/T, ISO, ASME, and DIN switching; up to three dimension lanes with collision avoidance, radial short leaders, pitch-circle and coordinate hole tables |
| Assembly and BOM | Automatic assembly-vs-part detection, assembly sheets with per-part decomposition; title block, revision/sign-off blocks, and an 8-column auto-fitting BOM table |
| AutoCAD-compatible export | Native R2010 (`AC1024`) DXF via `ezdxf` with `audit()` validation, optionally merged into one horizontally arranged file; vector PDF (color/mono) and PNG preview |
| Desktop and CLI | Native PySide6 workbench with an embedded OCP 3D viewport and structure-tree linkage; the same engine is driven via `convert`/`batch`/`inspect` and `--json` manifests |

## Architecture

```mermaid
flowchart TB
    Input["STEP model"]
    Entry["Desktop UI / CLI"]
    HLR["OCP exact hidden-line removal"]
    Feature["Feature extraction"]
    Draw["View layout, dimensions and BOM"]
    Output["DXF / PDF / PNG"]
    Entry --> Input
    Input --> HLR
    HLR --> Feature
    Feature --> Draw
    Draw --> Output
```

## Installation

Requirement: Python 3.10+. External engineering STEP requires supported native `cadquery-ocp>=8.0.1,<8.1` (install with pip; no conda). An incompatible, missing or failed native backend explicitly errors rather than falling back to the internal sample text bridge.

```bash
pip install -r requirements.txt
```

Key dependencies: `cadquery-ocp` (OpenCASCADE OCCT 8.x bindings), `PySide6`, `ezdxf`, `shapely`. Optional: `matplotlib` (PDF fallback for PNG preview) and `pytest` (development).

Windows users can also download the standalone EXE package `step2dxf_v4.0.11_win64.7z` from [GitHub Releases](https://github.com/zly258/step2dxf/releases) and run `step2dxf\step2dxf.exe` after extraction.

## Quick Start

Launch the desktop workbench:

```bash
python main.py
```

Convert a single STEP file to DXF:

```bash
python main.py convert "projects/samples/01_平焊法兰_DN50_PN16.stp" -o output/flange.dxf
```

The output is an `audit()`-validated R2010 DXF. Add `--json` for a structured result manifest and `--export-png` to also emit preview images.

## CLI

| Command | Purpose |
|---|---|
| `python main.py` | Launch the PySide6 desktop workbench (same as `--gui`) |
| `python main.py convert <input.stp> -o <out.dxf>` | Convert one model to DXF (`--mode`, `--views`, `--paper`, `--pdf-color`/`--pdf-bw`, `--json`, and more) |
| `python main.py convert assembly.step --part-seq 38 -o detail.dxf --json` | Generate exactly one original BOM occurrence detail (use inspect or overview JSON to identify it) |
| `python main.py convert assembly.step --part-seqs 2,4-6 --out-dir details --export-png` | Export selected original BOM IDs/ranges, with per-occurrence results and pagination |
| `python main.py convert assembly.step --missing-from overview.json --out-dir missing --detail-limit 20` | Resolve missing overview callouts using source SHA and original BOM ordering; continue using `next_offset` |
| `python main.py batch <input_dir> --out-dir <output_dir>` | Batch-convert every STEP file in a directory |
| `python main.py inspect <input.stp> --json` | Analyze only (assembly detection, solid count, 3D bbox, BOM, hole features) without rendering DXF |
| `python main.py --ai-schema` | Print the JSON tool schema for AI agents |

See `python main.py convert --help` for the full option set.

## Testing

```bash
python -m pytest tests/ -q
```

## Documentation

| Document | Contents | Link |
|---|---|---|
| User Guide (English) | Manual and configuration reference | [docs/USER_GUIDE.md](docs/USER_GUIDE.md) |
| 使用手册（中文） | UI, shortcuts, options and configuration | [docs/使用手册.md](docs/使用手册.md) |
| 项目架构（中文） | System architecture and customization | [docs/项目架构文档.md](docs/项目架构文档.md) |
| Architecture and layout | Source modules and standard directory layout | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |

## Sponsorship

If this tool is useful, consider sponsoring the author to support ongoing maintenance. **Completely voluntary, no features are restricted.**

<p align="center">
  <img src="./src/gui/assets/alipay_qr.png" width="150" alt="Sponsor via Alipay QR code">
</p>
<p align="center"><b>Scan with Alipay to sponsor</b> ｜ <a href="https://ifdian.net/order/create?user_id=3db8e630e6dc11f1b37452540025c377">Sponsor via Afdian</a> ｜ <a href="https://ifdian.net/a/zhangly1403">Creator page</a></p>

- **Feedback**: [zhangly1403@qq.com](mailto:zhangly1403@qq.com) ｜ [GitHub Issues](https://github.com/zly258/step2dxf/issues)
- **Startup notice rules**: the sponsor prompt appears on first run and at most once every 7 days; checking "Don't show sponsor prompt again" only hides the sponsor prompt while update notices still appear; re-enable it or check manually from the About dialog; only the GitHub Release API is queried, no telemetry.

## License

This project is released under the **GNU General Public License v3.0 (GPL-3.0-or-later)**. See [LICENSE](./LICENSE).

Copyright (c) 2026 zhangly1403 · [zhangly1403@qq.com](mailto:zhangly1403@qq.com)

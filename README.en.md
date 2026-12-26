<h1 align="center">STEP2DXF</h1>

<p align="center">A 3D STEP to 2D engineering drawing tool for mechanical and non-standard automation design: OCP exact hidden-line removal, GB/T·ISO·ASME·DIN dimensioning, assembly BOM, and AutoCAD-compatible DXF/PDF export.</p>

<p align="center">
  <a href="./README.md">简体中文</a> | <a href="./README.en.md">English</a>
</p>

<p align="center"><a href="./LICENSE"><img alt="License: GPL v3" src="https://img.shields.io/badge/License-GPLv3-22C55E?style=flat-square"></a> <img alt="Python 3.10+" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square"> <img alt="Platform: Windows | Linux" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-4B5563?style=flat-square"> <img alt="OpenCASCADE: cadquery-ocp 8.x" src="https://img.shields.io/badge/OpenCASCADE-cadquery--ocp%208.x-3776AB?style=flat-square"> <img alt="PySide6 6.x" src="https://img.shields.io/badge/PySide6-6.x-3776AB?style=flat-square"> <img alt="ezdxf 1.x" src="https://img.shields.io/badge/ezdxf-1.x-3776AB?style=flat-square"> <img alt="Version 4.0.11" src="https://img.shields.io/badge/Version-4.0.11-F59E0B?style=flat-square"></p>

## Overview

STEP2DXF turns 3D STEP (ISO-10303-21 AP203/AP214) parts and assemblies into 2D engineering drawings: it performs exact hidden-line removal (HLR), multi-view and isometric projection, section A-A and detail B views, hole-feature recognition, and lays out views and dimensions to the GB/T, ISO, ASME, and DIN standards before exporting AutoCAD-compatible R2010 DXF plus vector PDF/PNG. It ships both a native PySide6 desktop workbench and a headless CLI; the geometry kernel is cadquery-ocp (OpenCASCADE OCCT 8.x) with a pure-Python B-Rep fallback engine when it is unavailable.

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
flowchart LR
    subgraph Entry["Entry"]
        CLI["CLI<br/>convert / batch / inspect"]
        GUI["PySide6 workbench<br/>+ OCP 3D viewport"]
    end
    subgraph Engine["engine: parsing and HLR projection"]
        SR["step_reader<br/>STEP AP203/AP214 parse"]
        HLR["hlr_projector + occ_bridge<br/>OCP HLRBRep exact HLR"]
        FE["feature_extractor<br/>holes / arcs / features"]
    end
    subgraph Drawing["dxf: layout, dimensioning and export"]
        LAY["view_layout + auto_dimension"]
        TB["title_bom_block"]
        WR["layer_dxf_writer (ezdxf)"]
        OUT["DXF / merged DXF / PDF / PNG"]
    end
    CLI --> SR
    GUI --> SR
    GUI --> HLR
    SR --> HLR --> FE --> LAY --> TB --> WR --> OUT
```

## Installation

Requirement: Python 3.10+. The geometry kernel `cadquery-ocp` installs from pip; no conda is required.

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

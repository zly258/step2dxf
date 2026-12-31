# STEP2DXF User & Configuration Manual

> Version: v4.0.11+  
> Author: zly258 (GitHub: https://github.com/zly258 | Email: zhangly1403@qq.com)  
> License: GNU GPL v3 (see `LICENSE` in the repository root)

---

## 1. Overview & Directory Layout

**STEP2DXF** converts 3D STEP (`ISO-10303-21 AP203/AP214`) parts and assemblies into 2D engineering drawings with exact Hidden Line Removal (HLR), section views (`SECTION_AA`), detail views (`DETAIL_B`), GB/ISO/ASME/DIN automatic dimensioning, assembly BOM tables & balloons, coordinate hole tables, broken views for slender parts, AutoCAD-ready DXF export (single or merged multi-sheet), and vector PDF/PNG export.

```text
step2dxf/
├── step2dxf.exe / main.py   # GUI & CLI entry point
├── assets/icons/            # Application icons (.ico / .png / .svg)
├── config/drawing_config.json  # Global default preferences
├── docs/                    # Manuals (使用手册.md / USER_GUIDE.md)
├── logs/                    # Daily categorized logs (app / convert / error)
├── output/                  # Default export folders (dxf / pdf / previews / bom)
├── projects/                # Per-model workspaces & built-in samples/
└── templates/               # DXF frame & symbol block templates
```

---

## 2. Launch, CLI & Packaging

### 2.1 Running from Source
```bash
pip install -r requirements.txt
# Required native OpenCASCADE kernel for external engineering STEP:
pip install "cadquery-ocp>=8.0.1,<8.1"

python main.py
python main.py convert projects/samples/GB-105_高压化工三通法兰截止阀体.stp -o output/dxf/valve.dxf
python main.py batch projects/samples --out-dir output/dxf/batch
```

For a dense assembly, inspect the original BOM sequence or read the overview JSON unannotated IDs, then export just one original occurrence:

```bash
python main.py convert assembly.step --part-seq 38 -o detail.dxf --preview detail.png --json
```

The source occurrence number is recorded in JSON. It must be positive and exist in the original BOM; do not use a custom BOM override or batch folder. The detail title and bounds are computed from the actual selected source shape. This is not automatic full subassembly grouping.

Batch original ID lists/ranges, or select the missing callouts from a new overview:

```bash
python main.py convert assembly.step --mode assembly_only --json --json-out overview.json -o assembly.dxf
python main.py convert assembly.step --part-seqs 2,4-6 --out-dir selected_details --export-png
python main.py convert assembly.step --missing-from overview.json --out-dir missing_details --detail-limit 20 --detail-offset 0
```

Default page size 20, allowed 1–100. The manifest provides `page_occurrence_ids`, `next_offset`, `remaining_after_page` and a status per occurrence; continue the same selection using the returned next offset. Missing-item selection requires a native same-SHA overview, the original ordered BOM fingerprint and a complete coverage partition; regenerate pre-fingerprint JSON. Existing outputs/manifests are not overwritten. Use `--json-out` for a new manifest path or the default paginated filename. A partial failure returns exit 1 and continues other occurrences; invalid input returns 2. PNG/PDF must be explicitly requested. No implicit workspace copies. BOM sizes are world-axis source envelopes, not stock cut sizes or true wall thickness. Detail sheets require engineering review.

External CAD requires the supported native kernel; incompatible/missing OCP or failed native STEP import is an explicit error. The text bridge is reserved for marked internal generated samples, not automatic replacement geometry for external engineering STEP.

### 2.2 Building Standalone EXE + `.7z` Release
Run `scripts\build_exe_7z.bat` on Windows, or:
```bash
python scripts/build_release.py --exe --format 7z --out dist/step2dxf_v4.0.11_win64.7z
```
Packaging does not run tests. By default, existing workspaces and exports are preserved; `--clean-outputs` (PowerShell `-CleanOutputs`) is an explicit opt-in. The slim EXE archive contains `assets/`, `config/`, `templates/`, and `projects/samples/`, not loose documentation, DXF or project source. Help opens the language-specific online manual in the slim build; the source archive retains the offline manuals.

### 2.3 About dialog, startup notice and sponsor

- **About** (`Help -> About STEP2DXF...`) is a dedicated dialog showing the app icon and version, project homepage (GitHub), Gitee mirror, license (GNU GPL v3), feedback email, and download channels (GitHub Releases | Baidu Netdisk, code `dnwm`). It also offers:
  - **Startup notices & updates**: toggles for "Check for updates on startup" and "Show sponsor prompt (at most once a week)", plus a "Check now" button.
  - **Sponsor**: an Alipay QR code and an "Afdian" (爱发电) sponsor button with the creator page link.
- **Startup notice**: shown once on first run (combined with update notes if a new version is found in the same window). After checking "Don't show sponsor prompt again" the sponsor block stops popping up automatically (re-enable from the About dialog). Update checks hit GitHub Releases at most once every 24 hours; the same version is not re-notified within 24 hours and can be skipped.
- **State file**: `%AppData%\step2dxf\startup-notice.json` (or `~/.config/step2dxf/` on non-Windows).
- **Disable startup prompts**: set environment variable `STEP2DXF_NO_STARTUP_NOTICE=1` to disable the automatic update/sponsor scheduling (manual "Check now" in the About dialog still works).
- Offline / timeout / rate-limited requests are silently ignored and never block startup; only the GitHub API is queried, with no telemetry.

---

## 3. Canvas Navigation & UI Controls

- **Pan Canvas**: Hold **Middle Mouse Button** or **Space + Left Mouse Drag** (never triggers accidental view dragging).
- **Zoom**: Mouse wheel around cursor; press `F` to fit all views.
- **Move Views**: Drag any view by >2 mm with Left Mouse Button when layout is unlocked. Toggle **Orthographic Snap (`Ctrl+Shift+M`)** to maintain Front/Top and Front/Left projection alignment.
- **Lock Layout**: Click **Lock Layout** on the toolbar (auto-enabled after `Generate Dimensions (F5)`) to prevent accidental drags.
- **Context Menu**: Right-click any view, dimension text, or blank canvas area to lock/unlock views, edit dimension text, switch dimension orientation, delete items, or trigger auto-layout/dimensioning.
- **Toolbar Export Menu (`Export ▾`)**: Quick access to Current DXF, All DXFs (single merged or separate), Color PDF, B&W PDF, PNG Preview, and Full Engineering Package.

---

## 4. Keyboard Shortcuts

| Action | Shortcut | Action | Shortcut |
| :--- | :--- | :--- | :--- |
| Open STEP Model | `Ctrl+O` | Auto Layout Views | `Ctrl+G` |
| Batch Convert Folder | `Ctrl+Shift+B` | Generate Dimensions | `F5` |
| Export Current DXF | `Ctrl+S` | Clear Dimensions | `Ctrl+Shift+D` |
| Export All DXFs | `Ctrl+Shift+S` | Force Recalculate HLR | `Ctrl+R` |
| Export Color / B&W PDF | `Ctrl+P` / `Ctrl+Alt+P` | 2D Drawing / 3D Model | `F2` / `F3` |
| Export PNG Preview | `Ctrl+Shift+P` | Fit / Zoom | `F` / `Ctrl+=` / `Ctrl+-` |
| Save Global Config | `Ctrl+Alt+S` | Grid / Ortho Snap | `Ctrl+M` / `Ctrl+Shift+M` |
| Title Block / Dim / Layers / BOM | `Ctrl+T` / `Ctrl+D` / `Ctrl+L` / `Ctrl+B` | Undo / Redo / Delete | `Ctrl+Z` / `Ctrl+Y` / `Del` |

---

## 5. Key Workflows & Configuration Reference (`config/drawing_config.json`)

Global preferences live in `config/drawing_config.json`, while per-model transient state (`custom_view_positions`, `custom_view_scales`, `custom_dim_text_overrides`, `locked_views`, `manual_annotations`, `tech_reqs_custom_xy`, `roughness_gen_custom_xy`, section/detail coordinates) is isolated inside `projects/<model>/` so opening a new model never inherits old coordinates.

- **Paper & Scale**: Uncheck *Auto Paper* to pick `A4–A0` or `CUSTOM` (`width × height` mm). Uncheck *Auto Scale* to choose or type any scale (e.g. `1:15`, `2:1`). Generating dimensions (`F5`) preserves manual view positions, paper format, and scale.
- **ISO View Scale**: ISO views stay at `1:1` relative to orthographic views whenever space permits, using the Row 2 right-hand bay if needed.
- **Adaptive Typography**: `paper_text_scale_factor()` scales `text_height_mm` (`4.2 mm` base) and arrows across sheet sizes (`A4: 1.00`, `A3: 1.08`, `A2: 1.24`, `A1: 1.48`, `A0: 1.72`) and applies it consistently to `$DIMTXT`, dimension styles, balloons, and general roughness callouts.
- **Major Config Groups**:
  - *Standard & Projection*: `ui_language`, `drawing_standard`, `projection_standard`, `iso_view_dir`.
  - *Sheet & Layout*: `auto_recommend_paper`, `paper_format`, `paper_width_mm`, `paper_height_mm`, `auto_view_scale`, `scale_label`, `view_spacing_mm`, `ortho_lock_drag`.
  - *Dimensions & Annotations*: `dim_enable_overall`, `dim_enable_steps`, `dim_enable_hole_pos`, `dim_enable_hole_dia`, `dim_enable_radius`, `dim_enable_chamfer`, `dim_enable_avoidance`, `dim_max_per_view`, `enable_pcd_callout`, `enable_hole_table`, `enable_broken_view`, `enable_auto_fit_tolerance`, `assembly_dim_policy`.
  - *Typography & Export*: `dxf_export_mode` (`COMPAT_R12`/`R2010`), `dxf_font_preset` (`TRUETYPE_ARIAL`/`GB_SHX_BIGFONT`), `dxf_enable_paper_space_viewport`, `text_height_mm`, `text_width_factor`, `arrow_length_mm`, `layers` (7 GB/T layers: `VISIBLE`, `HIDDEN`, `CENTER`, `DIMENSION`, `HATCH`, `BORDER_TITLE`, `LEADER_GDT`).
